import asyncio
import logging

from sqlalchemy.engine import Engine
from sqlmodel import Session, select

from backend.core.auth import AuthManager
from backend.storage.models import TERMINAL_STATUSES, Task, TaskStatus

from .candidate_search import run_candidate_search

logger = logging.getLogger(__name__)
STAGES = (
    (15, "模拟搜索已完成，正在收集候选笔记。"),
    (35, "候选列表已准备，开始模拟逐篇采集。"),
    (60, "已处理部分候选，模拟采集继续。"),
    (85, "正在汇总模拟结果。"),
    (100, "模拟采集完成。"),
)


def recover_queue(engine: Engine, queue: asyncio.Queue[int]) -> None:
    with Session(engine) as session:
        for task in session.exec(select(Task).where(Task.status == TaskStatus.RUNNING)):
            task.finish(TaskStatus.FAILED, "服务在任务运行期间停止，任务已结束。")
        queued_ids = list(session.exec(select(Task.id).where(Task.status == TaskStatus.QUEUED).order_by(Task.id)))
        session.commit()
    for task_id in queued_ids:
        queue.put_nowait(task_id)


async def simulate_task(engine: Engine, task_id: int, delay: float) -> None:
    with Session(engine) as session:
        task = session.get(Task, task_id)
        if task is None or task.status != TaskStatus.QUEUED:
            return
        task.status = TaskStatus.RUNNING
        task.append_log("开始模拟采集。")
        session.commit()

    for progress, message in STAGES:
        await asyncio.sleep(delay)
        with Session(engine) as session:
            task = session.get(Task, task_id)
            if task is None or task.status != TaskStatus.RUNNING:
                return
            task.progress = progress
            if progress == 100:
                task.success_count = task.target_count
                task.finish(TaskStatus.COMPLETED, message)
            else:
                task.append_log(message)
            session.commit()


async def run_worker(engine: Engine, queue: asyncio.Queue[int], delay: float, auth: AuthManager) -> None:
    while True:
        task_id = await queue.get()
        try:
            with Session(engine) as session:
                task = session.get(Task, task_id)
                if task is None:
                    continue
                mode = task.mode
            if mode == "candidate_search":
                await run_candidate_search(engine, task_id, auth)
            else:
                await simulate_task(engine, task_id, delay)
        except Exception:
            logger.exception("Could not run task %s", task_id)
            with Session(engine) as session:
                task = session.get(Task, task_id)
                if task is not None and task.status not in TERMINAL_STATUSES:
                    task.finish(TaskStatus.FAILED, "任务执行失败，请查看服务日志。")
                    session.commit()
        finally:
            queue.task_done()
