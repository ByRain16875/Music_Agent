"""Platform sessions and the local desktop's official NetEase authorization."""
import hashlib
import os
import secrets
import subprocess
from contextlib import contextmanager
from contextvars import ContextVar
from threading import Lock
from uuid import UUID

import psycopg
from dotenv import dotenv_values
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from pydantic import BaseModel, Field, SecretStr

from .catalog import ENV
from .player import ncm

router = APIRouter(prefix="/api/auth")
owner = ContextVar[UUID]("owner")
login_lock = Lock()


@contextmanager
def database():
    url = os.getenv("DATABASE_URL") or dotenv_values(ENV).get("DATABASE_URL")
    if not url:
        raise HTTPException(503, "未配置 DATABASE_URL")
    try:
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as db:
            yield db
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "用户名已注册") from None
    except psycopg.Error:
        raise HTTPException(503, "用户数据库不可用，请检查 PostgreSQL 和 002 迁移") from None


def rows(sql, *params):
    with database() as db:
        result = db.execute(sql, params)
        return result.fetchall() if result.description else []


class Credentials(BaseModel):
    username: str = Field(min_length=2, max_length=40, pattern=r"^[\p{L}\p{N}_.-]+$")
    password: SecretStr = Field(min_length=8, max_length=128)


def derive(password, salt):
    return hashlib.scrypt(password.encode(), salt=bytes.fromhex(salt), n=2**15,
                          r=8, p=3, maxmem=64*1024*1024).hex()


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def authenticate(payload, register=False):
    name = payload.username.casefold()
    password = payload.password.get_secret_value()
    salt = secrets.token_hex(16)
    if not register:
        users = rows("SELECT id,password_hash FROM accounts.users WHERE username=%s", name)
        if users:
            salt, expected = users[0]["password_hash"].split(":")
    actual = derive(password, salt)
    token = secrets.token_urlsafe(32)
    with database() as db:
        if register:
            user = db.execute("INSERT INTO accounts.users(username,password_hash,display_name) "
                              "VALUES (%s,%s,%s) RETURNING id",
                              (name, salt + ":" + actual, payload.username)).fetchone()
        else:
            if not users or not secrets.compare_digest(actual, expected):
                raise HTTPException(401, "用户名或密码错误")
            user = users[0]
        db.execute("DELETE FROM accounts.user_sessions WHERE user_id=%s AND expires_at<=now()", (user["id"],))
        db.execute("INSERT INTO accounts.user_sessions(token_hash,user_id) VALUES (%s,%s)",
                   (digest(token), user["id"]))
    return {"token": token}


@router.post("/register", status_code=201)
def register(payload: Credentials, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return authenticate(payload, True)


@router.post("/login")
def login(payload: Credentials, response: Response):
    response.headers["Cache-Control"] = "no-store"
    return authenticate(payload)


def current_user(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    sessions = auth and rows("SELECT user_id FROM accounts.user_sessions "
                             "WHERE token_hash=%s AND expires_at>now()", digest(auth.credentials))
    if not sessions:
        raise HTTPException(401, "请重新登录")
    return sessions[0]["user_id"]


async def user_scope(user=Depends(current_user)):
    # FastAPI propagates the request context to synchronous handlers and their helpers.
    reset = owner.set(user)
    try:
        yield
    finally:
        owner.reset(reset)


@router.post("/logout", status_code=204)
def logout(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    rows("DELETE FROM accounts.user_sessions WHERE token_hash=%s", digest(auth.credentials))


def desktop(request: Request):
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "仅支持本机请求")
    if request.headers.get("X-Music-Desktop") != "1":
        raise HTTPException(403, "需要桌面请求")


@router.post("/netease", dependencies=[Depends(current_user), Depends(desktop)])
def netease(response: Response, start: bool = False):
    response.headers["Cache-Control"] = "no-store"
    with login_lock:
        try:
            run = ncm.client()
            if ncm.logged_in(run):
                return {"authorized": True}
            if not start:
                return {"authorized": False}
            result = run("获取二维码", "login", "--background", "--output", "json")
            url = result.get("qrCodeUrl") if isinstance(result, dict) else None
            if isinstance(url, str) and url.startswith(("https://", "http://")):
                return {"authorized": False, "qr": url}
            raise HTTPException(502, "网易云未返回有效二维码")
        except PermissionError:
            raise HTTPException(503, "无法读取网易云授权目录，请使用原扫码的 Windows 用户启动后端并检查目录权限") from None
        except (RuntimeError, OSError, ValueError, subprocess.TimeoutExpired):
            raise HTTPException(502, "网易云授权检查失败，请检查网络、ncm-cli 和应用凭证") from None
