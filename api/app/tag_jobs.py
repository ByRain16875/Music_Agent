"""One Celery delivery per model call. Redis receives only an opaque job ID."""
import asyncio
import hashlib
import os
import threading
import time
from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from celery import Celery
from celery.signals import worker_ready, worker_shutdown
from dotenv import dotenv_values
from fastapi import HTTPException
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field
from redis import Redis, RedisError
from redis.backoff import NoBackoff
from redis.retry import Retry

from . import playlist_model as model
from .accounts import database, rows
from .catalog import ENV

broker = os.getenv("REDIS_URL") or dotenv_values(ENV, encoding="utf-8-sig").get("REDIS_URL") or "redis://127.0.0.1:6379/0"
if os.name == "nt" and broker.startswith("redis://localhost:"):
    # The portable Windows server binds to IPv4 only. Avoid the ::1 timeout on each connection.
    broker = broker.replace("redis://localhost:", "redis://127.0.0.1:", 1)
celery = Celery("playlist_tags", broker=broker)
celery.conf.update(task_ignore_result=True, worker_concurrency=1, worker_prefetch_multiplier=1,
                   task_default_queue="playlist_tags", task_publish_retry=False,
                   broker_transport_options={"socket_connect_timeout": 2, "socket_timeout": 3,
                                             "max_retries": 0, "visibility_timeout": 180})


# A solo worker cannot answer control.ping while it waits for the model.
HEARTBEAT = "music-agent:playlist_tags:worker"
shutdown = threading.Event()


def redis_client():
    return Redis.from_url(broker, socket_connect_timeout=1, socket_timeout=1,
                          retry=Retry(NoBackoff(), 0), single_connection_client=True)


def queue_status():
    try:
        with redis_client() as client:
            return {"redis": True, "celery": bool(client.exists(HEARTBEAT))}
    except (RedisError, OSError, ValueError):
        return {"redis": False, "celery": False}


@worker_ready.connect
def report_ready(sender, **kwargs):
    if sender.app is not celery or "playlist_tags" not in {q.name for q in sender.task_consumer.queues}:
        return
    shutdown.clear()

    def pulse():
        while not shutdown.is_set():
            try:
                with redis_client() as client:
                    client.set(HEARTBEAT, "1", ex=15)
            except (RedisError, OSError, ValueError):
                pass
            shutdown.wait(5)

    threading.Thread(target=pulse, daemon=True, name="playlist-worker-heartbeat").start()


@worker_shutdown.connect
def stop_reporting(**kwargs):
    shutdown.set()


class Command(BaseModel):
    action: Literal["start", "pause", "resume", "retry_failed", "retry_unknown"]
    budget: int = Field(default=3, ge=1, le=5000, strict=True)


def destination(config):
    return hashlib.sha256(f"{config.url}\n{config.model}".encode()).hexdigest()


STALE = """EXISTS (SELECT 1 FROM jsonb_each_text(j.targets) t
    LEFT JOIN accounts.song_profiles p ON p.user_id=j.user_id AND p.provider='netease'
        AND p.external_id=t.key AND p.revision=t.value::uuid
    WHERE p.external_id IS NULL)"""


def latest(user, account, list_id, version):
    result = rows(f"""SELECT j.state,j.budget,j.calls,j.tokens,j.usage_reports,j.elapsed_ms,j.notice,j.destination,
                    CASE WHEN j.state IN ('paused','budget','error') THEN {STALE} ELSE false END AS stale,
                    (SELECT count(*) FROM jsonb_object_keys(j.targets)) AS total
                FROM accounts.tag_jobs j JOIN accounts.netease_lists l USING(user_id,account,remote_id)
                WHERE j.user_id=%s AND j.account=%s AND j.remote_id=%s AND j.version=%s
                  AND j.snapshot_time=l.updated_at AND l.active AND l.version=j.version
                  AND l.snapshot_version=j.version
                ORDER BY j.created_at DESC LIMIT 1""", user, account, list_id, version)
    if not result:
        return None
    job = result[0]
    same_model = job.pop("destination") == destination(model.settings())
    stale = job.pop("stale")
    job["can_resume"] = (job["state"] in ("paused", "budget", "error") and same_model and not stale
                         and job["calls"] < 5000)
    if stale:
        job["notice"] = "歌曲资料已更新，请按当前缺失项重新发起补全。"
    elif not same_model and job["state"] in ("paused", "budget", "error"):
        job["notice"] = "模型配置已变化，请重新发起补全。"
    return job


def control(user, account, list_id, version, ids, command, snapshot_time):
    config = model.settings()
    if command.action != "pause" and not config.url:
        raise HTTPException(409, "请先配置模型")
    with database() as db:
        key = (user, account, list_id)
        current = db.execute("""SELECT updated_at FROM accounts.netease_lists
            WHERE user_id=%s AND account=%s AND remote_id=%s AND active AND version=%s
            AND snapshot_version=version AND updated_at=%s FOR UPDATE""", (*key, version, snapshot_time)).fetchone()
        if not current:
            raise HTTPException(409, "歌单已更新，请刷新后重试")
        db.execute("""UPDATE accounts.tag_jobs SET state='finished'
            WHERE user_id=%s AND account=%s AND remote_id=%s AND state='running'
              AND (snapshot_time<>%s OR version<>%s)""", (*key, snapshot_time, version))
        previous = db.execute("""SELECT * FROM accounts.tag_jobs WHERE user_id=%s AND account=%s
            AND remote_id=%s AND version=%s AND snapshot_time=%s ORDER BY created_at DESC LIMIT 1 FOR UPDATE""",
                              (*key, version, snapshot_time)).fetchone()
        if command.action == "pause":
            if previous:
                db.execute("UPDATE accounts.tag_jobs SET state='paused' WHERE id=%s AND state='running'",
                           (previous["id"],))
            return
        if previous and previous["state"] == "running":
            return
        if command.action == "resume":
            if not previous or previous["state"] not in ("paused", "budget", "error"):
                raise HTTPException(409, "没有可继续的任务")
            if previous["destination"] != destination(config):
                raise HTTPException(409, "模型配置已变化，请重新发起补全")
            job_id = previous["id"]
            if db.execute(f"SELECT 1 FROM accounts.tag_jobs j WHERE id=%s AND {STALE}", (job_id,)).fetchone():
                raise HTTPException(409, "歌曲资料已更新，请重新发起补全")
            extra = command.budget if previous["calls"] >= previous["budget"] else 0
            if extra + previous["budget"] > 5000:
                raise HTTPException(409, "单任务上限为 5000 次，请另行发起补全")
            db.execute("""UPDATE accounts.tag_jobs SET state='running',budget=budget+%s,notice='',updated_at=now()
                          WHERE id=%s""", (extra, job_id))
        else:
            states = {"start": ["pending", "processing"], "retry_failed": ["failed"],
                      "retry_unknown": ["unknown"]}[command.action]
            targets = {p["external_id"]: str(p["revision"]) for p in db.execute("""
                SELECT external_id,revision FROM accounts.song_profiles WHERE user_id=%s AND provider='netease'
                AND external_id=ANY(%s) AND state=ANY(%s) ORDER BY external_id FOR UPDATE""", (user, ids, states))}
            if not targets:
                raise HTTPException(409, "没有相应的待补全歌曲，请更新分析结果")
            if command.action != "start":
                db.execute("""UPDATE accounts.song_profiles SET state='pending',attempts=0
                    WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s)""", (user, list(targets)))
            job_id = db.execute("""INSERT INTO accounts.tag_jobs
                (user_id,account,remote_id,version,snapshot_time,destination,targets,state,budget)
                VALUES (%s,%s,%s,%s,%s,%s,%s,'running',%s) RETURNING id""",
                (*key, version, snapshot_time, destination(config), Jsonb(targets), command.budget)).fetchone()["id"]
    dispatch(str(job_id))


def dispatch(job_id, delay=0):
    try:
        status = queue_status()
        if not status["redis"]:
            stop(job_id, "Redis 不可用，请启动 Redis 后继续。")
            return
        if not status["celery"]:
            stop(job_id, "未检测到 Celery 工作进程，请启动 playlist_tags 队列后继续。")
            return
        process.apply_async(args=[job_id], countdown=delay, retry=False)
    except Exception:
        stop(job_id, "无法投递任务，请检查 Redis 和 Celery 后继续。")


def stop(job_id, notice):
    rows("""UPDATE accounts.tag_jobs SET state='error',notice=%s,updated_at=now()
            WHERE id=%s AND state='running'""", notice, job_id)


# Sharing a revision is safe only within the same account. Claim rows under lock
# and commit before HTTP. A late response cannot write through a replaced claim.
TARGETS = """FROM accounts.song_profiles p JOIN jsonb_each_text(%s) t
             ON p.external_id=t.key AND p.revision=t.value::uuid
             WHERE p.user_id=%s AND p.provider='netease'"""


def claim_batch(job_id, config):
    with database() as db:
        job = db.execute("""SELECT j.* FROM accounts.tag_jobs j
            JOIN accounts.netease_lists l USING(user_id,account,remote_id)
            WHERE j.id=%s AND j.state='running' AND l.active AND l.version=j.version
              AND l.snapshot_version=j.version AND l.updated_at=j.snapshot_time FOR UPDATE OF j""",
                         (job_id,)).fetchone()
        if not job:
            return None
        if not config.url or destination(config) != job["destination"]:
            db.execute("""UPDATE accounts.tag_jobs SET state='error',notice='模型配置已变化，请重新授权'
                          WHERE id=%s""", (job_id,))
            return None
        params = (Jsonb(job["targets"]), job["user_id"])
        db.execute("""UPDATE accounts.song_profiles AS p SET state='failed',claim=NULL,lease_until=NULL
                      FROM jsonb_each_text(%s) t WHERE p.external_id=t.key AND p.revision=t.value::uuid
                      AND p.user_id=%s AND p.provider='netease' AND p.state='processing'
                      AND p.lease_until<now()""", params)
        batch = db.execute("SELECT p.* " + TARGETS + """
            AND p.state='pending' ORDER BY p.attempts DESC,p.external_id LIMIT %s FOR UPDATE OF p SKIP LOCKED""",
                           (*params, model.BATCH)).fetchall()
        if not batch or job["calls"] >= job["budget"]:
            waiting = db.execute("SELECT 1 " + TARGETS + " AND p.state IN ('pending','processing') LIMIT 1",
                                 params).fetchone()
            if waiting and not batch:
                return "wait"
            db.execute("UPDATE accounts.tag_jobs SET state=%s,updated_at=now() WHERE id=%s",
                       ("budget" if waiting else "finished", job_id))
            return None
        # Retry only invalid/transient rows, without mixing in new songs.
        batch = [row for row in batch if row["attempts"] == batch[0]["attempts"]]
        claim = uuid4()
        db.execute("""UPDATE accounts.song_profiles SET state='processing',claim=%s,
            lease_until=now()+interval '90 seconds',attempts=attempts+1,updated_at=now()
            WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s)""",
                   (claim, job["user_id"], [r["external_id"] for r in batch]))
        db.execute("UPDATE accounts.tag_jobs SET calls=calls+1,updated_at=now() WHERE id=%s", (job_id,))
        return claim, batch


def step(job_id):
    config = model.settings()
    work = claim_batch(job_id, config)
    if not work or work == "wait":
        return 3 if work else None
    claim, batch = work
    start = time.monotonic()
    notice, retryable, parsed, tokens = "", True, {}, None
    try:
        parsed, tokens = asyncio.run(model.annotate(config, batch))
        if len(parsed) < len(batch):
            notice = "部分结果格式异常，已保留有效标签。"
    except model.ModelRequestError as exc:
        notice = str(exc)
        retryable = isinstance(exc, model.TemporaryError)
    elapsed = round((time.monotonic() - start) * 1000)
    delay = 0
    with database() as db:
        for index, row in enumerate(batch):
            tags = {}
            if index in parsed:
                for field in model.missing(row["local_tags"]):
                    values = parsed[index][field]
                    if values:
                        tags[field] = {"values": values, "source": "模型推测", "confidence": "low",
                                       "version": config.model, "evidence": "曲名、艺人、专辑与已核实属性",
                                       "updated_at": datetime.now(timezone.utc).isoformat()}
                state = "completed" if tags else "unknown"
            elif retryable and row["attempts"] < 2:
                state = "pending"
                delay = 2 ** (row["attempts"] + 1)
            else:
                state = "failed"
            db.execute("""UPDATE accounts.song_profiles SET model_tags=model_tags || %s,state=%s,
                claim=NULL,lease_until=NULL,updated_at=now()
                WHERE user_id=%s AND provider='netease' AND external_id=%s AND claim=%s""",
                       (Jsonb(tags), state, row["user_id"], row["external_id"], claim))
        db.execute("""UPDATE accounts.tag_jobs SET elapsed_ms=elapsed_ms+%s,tokens=tokens+%s,
            usage_reports=usage_reports+%s,notice=%s,updated_at=now(),
            state=CASE WHEN state='running' AND %s THEN 'error' ELSE state END WHERE id=%s""",
                   (elapsed, tokens or 0, int(tokens is not None), notice, not retryable, job_id))
    return delay if retryable else None


@celery.task(acks_late=True, reject_on_worker_lost=True)
def process(job_id):
    try:
        delay = step(job_id)
    except Exception:
        stop(job_id, "任务异常中断，请检查数据库或工作进程后继续。")
        return
    if delay is not None:
        dispatch(job_id, delay)
