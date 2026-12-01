import asyncio
from time import monotonic

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from sqlmodel import Session, select

from backend.storage.models import TERMINAL_STATUSES, Task, TaskCreate, TaskRead, TaskStatus

router = APIRouter(prefix="/tasks", tags=["tasks"])


def require_task(session: Session, task_id: int) -> Task:
    task = session.get(Task, task_id)
    if task is None:
        raise HTTPException(status_code=404, detail="任务不存在")
    return task


@router.post("", response_model=TaskRead, status_code=201)
async def create_task(params: TaskCreate, request: Request):
    with Session(request.app.state.engine) as session:
        task = Task(**params.model_dump())
        task.append_log(f"已创建模拟任务，目标 {task.target_count} 篇。")
        session.add(task)
        session.commit()
        session.refresh(task)
        snapshot = TaskRead.model_validate(task)
    request.app.state.queue.put_nowait(snapshot.id)
    return snapshot


@router.get("", response_model=list[TaskRead])
async def list_tasks(request: Request):
    with Session(request.app.state.engine) as session:
        tasks = session.exec(select(Task).order_by(Task.id.desc()))
        return [TaskRead.model_validate(task) for task in tasks]


@router.get("/{task_id}", response_model=TaskRead)
async def get_task(task_id: int, request: Request):
    with Session(request.app.state.engine) as session:
        return TaskRead.model_validate(require_task(session, task_id))


@router.post("/{task_id}/cancel", response_model=TaskRead)
async def cancel_simulation(task_id: int, request: Request):
    with Session(request.app.state.engine) as session:
        task = require_task(session, task_id)
        if task.status not in TERMINAL_STATUSES:
            task.finish(TaskStatus.CANCELLED, "已取消模拟采集。")
            session.commit()
            session.refresh(task)
        return TaskRead.model_validate(task)


@router.get("/{task_id}/events")
async def task_events(task_id: int, request: Request):
    engine = request.app.state.engine
    with Session(engine) as session:
        require_task(session, task_id)

    async def stream():
        previous = ""
        last_sent = monotonic()
        while True:
            with Session(engine) as session:
                task = TaskRead.model_validate(require_task(session, task_id))
            snapshot = task.model_dump_json()
            if snapshot != previous:
                yield f"event: task\ndata: {snapshot}\n\n"
                previous = snapshot
                last_sent = monotonic()
            if task.status in TERMINAL_STATUSES:
                return
            if monotonic() - last_sent >= 10:
                yield ": keep-alive\n\n"
                last_sent = monotonic()
            await asyncio.sleep(0.2)

    return StreamingResponse(stream(), media_type="text/event-stream", headers={"Cache-Control": "no-cache"})
