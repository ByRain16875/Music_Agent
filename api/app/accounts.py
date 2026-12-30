"""Application accounts and desktop session checks."""
import hashlib
import os
import secrets
from contextlib import contextmanager
from contextvars import ContextVar
from uuid import UUID, uuid4

import psycopg
from dotenv import dotenv_values
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from psycopg.rows import dict_row
from pydantic import BaseModel, Field

from .catalog import ENV

router = APIRouter(prefix="/api/auth")
owner = ContextVar[UUID]("owner")


def database_error(code: str, message: str):
    return HTTPException(503, message, headers={"X-Music-Database-Error": code})


@contextmanager
def database():
    url = os.getenv("DATABASE_URL") or dotenv_values(ENV, encoding="utf-8-sig").get("DATABASE_URL")
    if not url:
        raise database_error("config", "未配置 DATABASE_URL")
    try:
        with psycopg.connect(url, connect_timeout=4, row_factory=dict_row) as db:
            yield db
    except psycopg.errors.UniqueViolation:
        raise HTTPException(409, "账号绑定冲突，请重新登录") from None
    except (psycopg.errors.UndefinedTable, psycopg.errors.UndefinedColumn, psycopg.errors.InvalidSchemaName):
        raise database_error("schema", "数据库缺少表或字段，请检查目标库并运行 api/migration/init_db.py") from None
    except psycopg.OperationalError:
        raise database_error("connection", "无法连接 PostgreSQL，请检查数据库是否已启动以及 DATABASE_URL 配置") from None
    except psycopg.Error:
        raise database_error("query", "用户数据库操作失败，请检查数据库权限及服务日志") from None


def rows(sql, *params):
    with database() as db:
        result = db.execute(sql, params)
        return result.fetchall() if result.description else []


class NetEaseProfile(BaseModel):
    id: str = Field(pattern=r"^[1-9][0-9]{0,19}$")
    name: str = Field(min_length=1, max_length=500)
    bio: str = Field(default="", max_length=500)
    avatar: str | None = Field(default=None, max_length=1024, pattern=r"^https://[\w-]+\.music\.126\.net/[^?#]*$")


def digest(token):
    return hashlib.sha256(token.encode()).digest()


def issue_session(db, user_id):
    token = secrets.token_urlsafe(32)
    db.execute("DELETE FROM accounts.user_sessions WHERE user_id=%s AND expires_at<=now()", (user_id,))
    db.execute("INSERT INTO accounts.user_sessions(token_hash,user_id) VALUES (%s,%s)",
               (digest(token), user_id))
    return {"token": token}


netease_uid = ContextVar[str]("netease_uid")


def current_user(auth: HTTPAuthorizationCredentials | None = Depends(HTTPBearer(auto_error=False))):
    sessions = auth and rows("""SELECT s.user_id,b.netease_id FROM accounts.user_sessions s
                            JOIN accounts.netease_bindings b ON s.user_id=b.user_id
                            WHERE s.token_hash=%s AND s.expires_at>now()""", digest(auth.credentials))
    if not sessions:
        raise HTTPException(401, "登录会话已过期")
    return sessions[0]


async def user_scope(user=Depends(current_user)):
    reset = owner.set(user["user_id"])
    uid = netease_uid.set(user["netease_id"])
    try:
        yield
    finally:
        netease_uid.reset(uid)
        owner.reset(reset)


def check_account(account: str):
    if account != netease_uid.get():
        raise HTTPException(403, "网易云账号不匹配")


@router.post("/logout", status_code=204)
def logout(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    rows("DELETE FROM accounts.user_sessions WHERE token_hash=%s", digest(auth.credentials))


def desktop(request: Request):
    if not request.client or request.client.host not in ("127.0.0.1", "::1"):
        raise HTTPException(403, "仅支持本机请求")
    if request.headers.get("X-Music-Desktop") != "1":
        raise HTTPException(403, "需要桌面请求")


def device_key(auth: HTTPAuthorizationCredentials = Depends(HTTPBearer())):
    # Only Electron holds the random per-account device key. No NetEase cookies reach this API.
    if len(auth.credentials) != 64 or any(c not in "0123456789abcdef" for c in auth.credentials):
        raise HTTPException(400, "无效的设备密钥")
    return digest("netease:" + auth.credentials)


@router.put("/netease/profile", status_code=204, dependencies=[Depends(desktop)])
def sync_profile(profile: NetEaseProfile, key: bytes = Depends(device_key)):
    updated = rows("""UPDATE accounts.users u SET display_name=%s,bio=%s,avatar_url=%s
                      FROM accounts.netease_bindings b WHERE u.id=b.user_id AND b.key_hash=%s
                      AND b.netease_id=%s RETURNING u.id""", profile.name, profile.bio, profile.avatar, key, profile.id)
    if not updated:
        raise HTTPException(403, "网易云账号不匹配")


@router.post("/netease", dependencies=[Depends(desktop)])
def bind_netease(profile: NetEaseProfile, response: Response, key: bytes = Depends(device_key)):
    response.headers["Cache-Control"] = "no-store"
    with database() as db:
        db.execute("SELECT pg_advisory_xact_lock(%s)", (int.from_bytes(key[:8], signed=True),))
        row = db.execute("SELECT user_id,netease_id FROM accounts.netease_bindings WHERE key_hash=%s",
                         (key,)).fetchone()
        if row:
            if row["netease_id"] != profile.id:
                raise HTTPException(403, "设备密钥已绑定其他网易云账号")
            user_id = row["user_id"]
            db.execute("UPDATE accounts.users SET display_name=%s,bio=%s,avatar_url=%s WHERE id=%s",
                       (profile.name, profile.bio, profile.avatar, user_id))
        else:
            user_id = uuid4()
            db.execute("""INSERT INTO accounts.users(id,username,password_hash,display_name,bio,avatar_url)
                          VALUES (%s,%s,'!',%s,%s,%s)""",
                       (user_id, "netease:" + str(user_id), profile.name, profile.bio, profile.avatar))
            db.execute("INSERT INTO accounts.netease_bindings(key_hash,user_id,netease_id) VALUES (%s,%s,%s)",
                       (key, user_id, profile.id))
        return {**issue_session(db, user_id), "owner": user_id}
