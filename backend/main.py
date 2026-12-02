import asyncio
import os
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import APIRouter, FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from .api.auth import router as auth_router
from .api.tasks import router as tasks_router
from .core.auth import AuthManager
from .storage.database import open_database
from .tasks.worker import recover_queue, run_worker

ROOT = Path(__file__).resolve().parent.parent


def create_app(db_path: Path | None = None, stage_delay: float = 0.8, auth: AuthManager | None = None) -> FastAPI:
    if db_path is None:
        db_path = Path(os.environ.get("XHS_DB_PATH", ROOT / "data" / "app.db"))

    if auth is None:
        auth = AuthManager(db_path.parent / "chrome-profile")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = open_database(db_path)
        queue: asyncio.Queue[int] = asyncio.Queue()
        app.state.engine = engine
        app.state.queue = queue
        app.state.auth = auth
        worker = None
        try:
            recover_queue(engine, queue)
            worker = asyncio.create_task(run_worker(engine, queue, stage_delay, auth))
            auth.restore()
            yield
        finally:
            if worker is not None:
                worker.cancel()
                with suppress(asyncio.CancelledError):
                    await worker
            try:
                await auth.close()
            finally:
                engine.dispose()

    app = FastAPI(title="小红书笔记采集工具", lifespan=lifespan)
    @app.exception_handler(RequestValidationError)
    async def validation_error(_request: Request, exc: RequestValidationError):
        detail = [{name: error[name] for name in ("loc", "msg", "type")} for error in exc.errors()]
        return JSONResponse(status_code=422, content={"detail": detail})

    api = APIRouter(prefix="/api")

    @api.get("/health")
    async def health():
        return {"status": "ok", "mode": "mock"}

    api.include_router(tasks_router)
    api.include_router(auth_router)
    app.include_router(api)
    dist = ROOT / "frontend" / "dist"
    if dist.is_dir():
        app.mount("/", StaticFiles(directory=dist, html=True), name="frontend")
    return app


app = create_app()
