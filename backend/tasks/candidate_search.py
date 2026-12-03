from playwright.async_api import Error as PlaywrightError
from sqlalchemy.engine import Engine
from sqlmodel import Session

from backend.core.auth import AuthManager
from backend.core.search import NoteCard, SearchError, collect_candidates
from backend.storage.models import Candidate, Filters, Task, TaskStatus


class SearchCancelled(Exception):
    pass


async def run_candidate_search(engine: Engine, task_id: int, auth: AuthManager) -> None:
    with Session(engine) as session:
        task = session.get(Task, task_id)
        if task is None or task.status != TaskStatus.QUEUED:
            return
        task.status = TaskStatus.RUNNING
        keyword, target_count = task.keyword, task.target_count
        filters = Filters.model_validate(task.filters)
        task.append_log("正在搜索小红书候选笔记。")
        session.commit()

    def save_batch(cards: list[NoteCard]) -> None:
        with Session(engine) as session:
            task = session.get(Task, task_id)
            if task is None or task.status != TaskStatus.RUNNING:
                raise SearchCancelled
            if not cards:
                return
            for position, note in enumerate(cards, start=task.candidate_count + 1):
                session.add(Candidate(
                    task_id=task_id, note_id=note.note_id, title=note.title,
                    type=note.type, url=note.url, position=position,
                ))
            task.candidate_count += len(cards)
            task.progress = min(99, task.candidate_count * 100 // task.target_count)
            task.append_log(f"已收集 {task.candidate_count} 条候选。")
            session.commit()

    def log(message: str) -> None:
        with Session(engine) as session:
            task = session.get(Task, task_id)
            if task is None or task.status != TaskStatus.RUNNING:
                raise SearchCancelled
            task.append_log(message)
            session.commit()

    try:
        async with auth.search_page(distance=filters.distance) as page:
            result = await collect_candidates(
                page, auth.browser.home_url, keyword, target_count, save_batch, filters=filters, log=log,
            )
        count = len(result.candidates)
        message = f"搜索完成，实际找到 {count} 条候选，目标 {target_count} 条。"
        if count < target_count and result.reason:
            message += f"{result.reason}。"
        final_status = TaskStatus.COMPLETED
    except SearchCancelled:
        return
    except SearchError as error:
        message, final_status = str(error), TaskStatus.FAILED
    except PlaywrightError:
        message, final_status = "搜索时无法访问 Chrome 页面，请检查窗口后重试。", TaskStatus.FAILED

    with Session(engine) as session:
        task = session.get(Task, task_id)
        if task is not None and task.status == TaskStatus.RUNNING:
            if final_status == TaskStatus.COMPLETED:
                task.progress = 100
            task.finish(final_status, message)
            session.commit()
