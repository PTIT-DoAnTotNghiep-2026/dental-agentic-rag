from fastapi import APIRouter, Depends, HTTPException, Request, Response

from ..core import security
from ..core.auth import COOKIE_NAME, clear_session_cookie, current_user, set_session_cookie
from ..db import repository
from ..schemas.chat import Credentials

router = APIRouter(prefix="/api/auth", tags=["Auth"])

BAD_LOGIN = "Tên đăng nhập hoặc mật khẩu không đúng"


def _public(user: dict) -> dict:
    return {"id": user["id"], "username": user["username"], "role": user["role"]}


@router.post("/register")
def register(body: Credentials, response: Response):
    username = security.normalize_username(body.username)
    if not security.USERNAME_RE.match(username):
        raise HTTPException(422, "Tên đăng nhập gồm 3–64 ký tự: chữ thường không dấu, số hoặc . _ - + @ (có thể dùng email)")
    if len(body.password) < security.MIN_PASSWORD_LEN:
        raise HTTPException(422, f"Mật khẩu cần ít nhất {security.MIN_PASSWORD_LEN} ký tự")
    user = repository.create_user(username, body.password)
    if user is None:
        raise HTTPException(409, "Tên đăng nhập đã được dùng")
    set_session_cookie(response, repository.create_session(user["id"]))
    return _public(user)


@router.post("/login")
def login(body: Credentials, response: Response):
    user = repository.find_user(security.normalize_username(body.username))
    if user is None or not security.verify_password(body.password, user["password_hash"]):
        raise HTTPException(401, BAD_LOGIN)
    set_session_cookie(response, repository.create_session(user["id"]))
    return _public(user)


@router.post("/logout")
def logout(request: Request, response: Response):
    token = request.cookies.get(COOKIE_NAME)
    if token:
        repository.delete_session(token)
    clear_session_cookie(response)
    return {"ok": True}


@router.get("/me")
def me(user: dict = Depends(current_user)):
    return _public(user)
