"""Dependency FastAPI cho đăng nhập: `current_user` (401 khi chưa đăng nhập) và `require_admin` (403)."""

from fastapi import Depends, HTTPException, Request, Response

from ..db import repository
from .settings import settings

COOKIE_NAME = "session"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(COOKIE_NAME, token, max_age=repository.SESSION_DAYS * 86400, httponly=True,
                        samesite="lax", secure=settings.SESSION_COOKIE_SECURE, path="/")


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(COOKIE_NAME, path="/")


def current_user(request: Request) -> dict:
    token = request.cookies.get(COOKIE_NAME)
    user = repository.session_user(token) if token else None
    if user is None:
        raise HTTPException(status_code=401, detail="Cần đăng nhập")
    return user


def require_admin(user: dict = Depends(current_user)) -> dict:
    if user["role"] != "admin":
        raise HTTPException(status_code=403, detail="Chỉ dành cho quản trị viên")
    return user
