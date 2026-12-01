from fastapi import APIRouter, HTTPException, Request
from playwright.async_api import Error as PlaywrightError

from backend.core.auth import AuthState, LoginRequired

router = APIRouter(prefix="/auth", tags=["auth"])


def require_local_action(request: Request) -> None:
    if request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(status_code=403, detail="请从本机工具页面操作。")
    origin = request.headers.get("origin")
    if origin and origin != f"{request.url.scheme}://{request.url.netloc}":
        raise HTTPException(status_code=403, detail="请从本机工具页面操作。")


@router.get("/status", response_model=AuthState)
async def status(request: Request):
    return request.app.state.auth.state


@router.post("/login", response_model=AuthState)
async def login(request: Request):
    require_local_action(request)
    return await request.app.state.auth.login()


@router.post("/open", response_model=AuthState)
async def open_window(request: Request):
    require_local_action(request)
    try:
        return await request.app.state.auth.open_window()
    except LoginRequired as error:
        raise HTTPException(status_code=409, detail="请先登录小红书。") from error
    except (PlaywrightError, OSError) as error:
        raise HTTPException(status_code=503, detail="无法打开 Chrome 窗口，请重试。") from error


@router.post("/logout", response_model=AuthState)
async def logout(request: Request):
    require_local_action(request)
    try:
        return await request.app.state.auth.logout()
    except (PlaywrightError, OSError) as error:
        raise HTTPException(status_code=503, detail="清除本地登录状态失败，请重试退出。") from error
