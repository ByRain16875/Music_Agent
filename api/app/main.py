from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.exceptions import RequestValidationError
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.responses import JSONResponse
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import catalog, covers, lyrics, metadata
from .accounts import database, desktop, owner, router, rows, user_scope
from .player import Command, player

Mood = Literal["focus", "evening", "energy", "chill"]


class Credit(BaseModel):
    id: UUID
    name: str
    join: str = ""


class Track(BaseModel):
    id: str
    title: str
    artist: str
    album: str
    artists: list[Credit] = Field(default_factory=list)
    release_id: UUID | None = None
    slot_id: UUID | None = None
    disc: int | None = None
    position: int | None = None
    duration: str
    mood: Mood | None = None
    cover_url: str | None = None
    cover_fallback: str | None = None
    provider: str
    playable: bool
    availability: str
    duration_ms: int | None
    color: str = "#6c8cff"
    liked: bool = False


class PlaybackEvent(BaseModel):
    track_id: str
    action: Literal["play", "resume", "pause", "complete", "seek"] = "play"
    position: float = Field(default=0, ge=0, allow_inf_nan=False)


class QueuePayload(BaseModel):
    track_ids: list[str]


class PlaylistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    description: str = ""
    is_public: bool = False


class PlaylistUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80, pattern=r"\S")
    description: str | None = None
    is_public: bool | None = None


class PlaylistImport(BaseModel):
    name: str = Field(min_length=1, max_length=80, pattern=r"\S")
    description: str = ""
    is_public: bool = False
    track_ids: list[str] = Field(default_factory=list)


class CommentCreate(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    parent_id: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


class ProfileUpdate(BaseModel):
    display_name: str | None = Field(default=None, max_length=60)
    bio: str | None = Field(default=None, max_length=300)
    avatar_url: str | None = None


class SettingsUpdate(BaseModel):
    quality: Literal["standard", "high", "lossless"] | None = None
    theme: Literal["dark", "light", "system"] | None = None
    cache_directory: str | None = None
    autoplay: bool | None = None
    crossfade_seconds: int | None = Field(default=None, ge=0, le=12)


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    timestamp: datetime


COMMENTS: dict[tuple[UUID, str], list[dict]] = {}


SETTINGS = {"quality": "high", "theme": "dark", "cache_directory": "", "autoplay": True, "crossfade_seconds": 3}


class DirectoryItem(BaseModel):
    kind: Literal["artist", "album"]
    id: UUID
    name: str
    description: str | None
    category: str | None
    country: str | None
    date: str | None
    artist: str | None
    total: int
    cover_url: str | None
    cover_fallback: str | None


class DirectoryDetail(BaseModel):
    item: DirectoryItem
    info: metadata.MusicInfo
    related: list[DirectoryItem]
    tracks: list[Track]


def directory_item(row):
    primary, fallback = covers.urls(row["cover_url"], row["cover_fallback"])
    return DirectoryItem(**{**row, "cover_url": primary, "cover_fallback": fallback})


def fetch_tracks(**filters) -> list[Track]:
    items = []
    cards = catalog.cards(**filters)
    liked = set()
    if cards and owner.get(None):
        liked = {str(r["track_id"]) for r in rows(
            "SELECT track_id FROM accounts.likes WHERE user_id=%s AND track_id=ANY(%s::uuid[])",
            owner.get(), [c["id"] for c in cards])}
    for row in cards:
        key = str(row["id"])
        ms = row["duration_ms"]
        seconds = (ms or 0) // 1000
        cover, fallback = covers.urls(row["cover_url"], row["cover_fallback"])
        items.append(Track(id=key, title=row.get("slot_title") or row["title"], artist=row["artist"] or "未知歌手",
                           artists=row.get("artists") or [], release_id=row.get("release_id"),
                           slot_id=row.get("slot_id"), disc=row.get("disc"), position=row.get("position"),
                           album=row["album"] or "未知专辑", duration_ms=ms,
                           duration=f"{seconds//60}:{seconds%60:02d}" if ms is not None else "--:--",
                           cover_url=cover, cover_fallback=fallback,
                           provider=row["provider"], playable=row["playable"], availability=row["availability"],
                           color="#317e72" if row["playable"] else "#49536a", liked=key in liked))
    return items


def require_track(track_id: str) -> Track:
    items = fetch_tracks(ids=[track_id])
    if not items:
        raise HTTPException(404, "歌曲不存在")
    return items[0]


app = FastAPI(title="Music Agent API", version="0.2.0")
app.add_api_route("/api/covers/{key}", covers.serve, methods=["GET"])
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "musicapp://desktop"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    # FastAPI includes rejected inputs in validation errors, including raw passwords.
    if request.url.path.rstrip("/") in {"/api/auth/login", "/api/auth/register"}:
        return JSONResponse({"detail": "用户名需 2–40 位字母、数字、中文或 _ . -，密码需 8–128 位"}, 422)
    return await request_validation_exception_handler(request, exc)


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="music-agent-api", timestamp=datetime.now(timezone.utc))


app.include_router(router)
private = APIRouter(dependencies=[Depends(user_scope)])


@private.get("/api/tracks", response_model=list[Track])
def tracks(mood: Mood | None = None, limit: int = Query(50, ge=1, le=100),
           offset: int = Query(0, ge=0)) -> list[Track]:
    return [] if mood else fetch_tracks(limit=limit, offset=offset)


@private.get("/api/tracks/{track_id}", response_model=Track)
def track(track_id: str) -> Track:
    return require_track(track_id)


@private.get("/api/tracks/{track_id}/metadata")
def track_metadata(track_id: UUID) -> metadata.MusicInfo:
    return metadata.lookup("recording", track_id)


@private.get("/api/recommendations", response_model=list[Track])
def recommendations(limit: int = Query(default=20, ge=1, le=100)) -> list[Track]:
    return fetch_tracks(limit=limit, playable_only=True)


@private.get("/api/home")
def home() -> dict:
    return {"recommendations": recommendations(20), "recent": recent(), "moods": [{"id": "focus", "name": "专注时刻"}, {"id": "evening", "name": "夜晚漫游"}, {"id": "energy", "name": "活力充电"}, {"id": "chill", "name": "轻松片刻"}]}


@private.get("/api/search", response_model=list[Track])
def search(q: str = Query("", max_length=120), mood: Mood | None = None,
           artist: str = Query("", max_length=80), album: str = Query("", max_length=120),
           lyric: str = Query("", max_length=120), limit: int = Query(50, ge=1, le=100),
           offset: int = Query(0, ge=0), playable_only: bool = False) -> list[Track]:
    if lyric or mood:
        return []
    return fetch_tracks(q=q, playable_only=playable_only, artist=artist, album=album, limit=limit, offset=offset)


@private.get("/api/directory")
def directory(q: str = Query(..., min_length=1, max_length=120)) -> list[DirectoryItem]:
    return [directory_item(row) for row in catalog.directory(q)]


@private.get("/api/directory/{kind}/{key}")
def directory_detail(kind: Literal["artist", "album"], key: UUID) -> DirectoryDetail:
    item = directory_item(catalog.entry(kind, key))
    linked = [directory_item(row) for row in catalog.related(kind, key)]
    if kind == "album":
        songs = fetch_tracks(release_id=key)
        for song in songs:
            song.album, song.release_id = item.name, item.id
            song.cover_url, song.cover_fallback = item.cover_url, item.cover_fallback
    else:
        songs = fetch_tracks(artist_id=key)
    return DirectoryDetail(item=item, info=metadata.lookup(kind, key), related=linked, tracks=songs)


@private.get("/api/library/likes", response_model=list[Track])
def likes() -> list[Track]:
    return fetch_tracks(ids=[str(r["track_id"]) for r in rows(
        "SELECT track_id FROM accounts.likes WHERE user_id=%s ORDER BY created_at DESC", owner.get())])


@private.post("/api/library/likes/{track_id}", response_model=Track)
def like(track_id: str) -> Track:
    item = require_track(track_id)
    rows("INSERT INTO accounts.likes(user_id,track_id) VALUES (%s,%s) ON CONFLICT DO NOTHING",
         owner.get(), item.id)
    return item.model_copy(update={"liked": True})


@private.delete("/api/library/likes/{track_id}", response_model=Track)
def unlike(track_id: str) -> Track:
    item = require_track(track_id)
    rows("DELETE FROM accounts.likes WHERE user_id=%s AND track_id=%s", owner.get(), item.id)
    return item.model_copy(update={"liked": False})


@private.get("/api/library/recent", response_model=list[Track])
def recent() -> list[Track]:
    return fetch_tracks(ids=[str(r["track_id"]) for r in rows(
        "SELECT track_id FROM accounts.playback_events WHERE user_id=%s AND action='play' "
        "GROUP BY track_id ORDER BY max(created_at) DESC LIMIT 20", owner.get())])


@private.get("/api/library/local", response_model=list[Track])
def local_library() -> list[Track]:
    return []


@private.get("/api/library/downloads", response_model=list[Track])
def downloads() -> list[Track]:
    return []


@private.get("/api/playback/queue", response_model=list[Track])
def queue() -> list[Track]:
    ids = rows("SELECT queue_ids FROM accounts.users WHERE id=%s", owner.get())[0]["queue_ids"]
    return [t for t in fetch_tracks(ids=list(map(str, ids))) if t.playable]


def validated_tracks(ids):
    tracks = fetch_tracks(ids=ids)
    if len(tracks) != len(ids):
        raise HTTPException(404, "歌曲不存在")
    return tracks


@private.put("/api/playback/queue", response_model=list[Track])
def update_queue(payload: QueuePayload) -> list[Track]:
    tracks = validated_tracks(payload.track_ids)
    if any(not t.playable for t in tracks):
        raise HTTPException(409, "队列中存在不可播放的歌曲")
    rows("UPDATE accounts.users SET queue_ids=%s::uuid[] WHERE id=%s", payload.track_ids, owner.get())
    return tracks


@private.post("/api/playback/control")
def control(command: Command, request: Request) -> dict:
    desktop(request)
    state = player.execute(command, owner.get())
    if command.action in ("play", "pause", "resume", "seek") and state["status"] != "stopped":
        record_event(PlaybackEvent(track_id=command.track_id, action=command.action,
                                   position=state["position"]))
    return state


@private.post("/api/playback/events")
def playback_event(payload: PlaybackEvent) -> dict:
    require_track(payload.track_id)
    return record_event(payload)


def record_event(payload: PlaybackEvent) -> dict:
    return rows("INSERT INTO accounts.playback_events(user_id,track_id,action,position) "
                "VALUES (%s,%s,%s,%s) RETURNING id,track_id,action,position,created_at",
                owner.get(), payload.track_id, payload.action, payload.position)[0]


FIELDS = "id,name,description,is_public,track_ids,created_at"


def owned_playlist(result):
    if not result:
        raise HTTPException(404, "歌单不存在")
    return result[0]


@private.get("/api/playlists")
def playlists() -> list[dict]:
    return rows(f"SELECT {FIELDS} FROM accounts.playlists WHERE user_id=%s ORDER BY created_at", owner.get())


@private.post("/api/playlists", status_code=201)
def create_playlist(payload: PlaylistCreate) -> dict:
    return import_playlist(PlaylistImport(**payload.model_dump()))


@private.post("/api/playlists/import", status_code=201)
def import_playlist(payload: PlaylistImport) -> dict:
    ids = list(dict.fromkeys(t.id for t in validated_tracks(payload.track_ids)))
    return rows("INSERT INTO accounts.playlists(user_id,name,description,is_public,track_ids) "
                f"VALUES (%s,%s,%s,%s,%s::uuid[]) RETURNING {FIELDS}",
                owner.get(), payload.name, payload.description, payload.is_public, ids)[0]


def with_tracks(item):
    return {**item, "tracks": fetch_tracks(ids=list(map(str, item["track_ids"])))}


def get_playlist(playlist_id):
    return owned_playlist(rows(f"SELECT {FIELDS} FROM accounts.playlists WHERE user_id=%s AND id=%s",
                               owner.get(), playlist_id))


@private.get("/api/playlists/{playlist_id}")
def playlist(playlist_id: UUID) -> dict:
    return with_tracks(get_playlist(playlist_id))


@private.patch("/api/playlists/{playlist_id}")
def update_playlist(playlist_id: UUID, payload: PlaylistUpdate) -> dict:
    return owned_playlist(rows("UPDATE accounts.playlists SET name=coalesce(%s,name),"
        "description=coalesce(%s,description),is_public=coalesce(%s,is_public) "
        f"WHERE user_id=%s AND id=%s RETURNING {FIELDS}",
        payload.name, payload.description, payload.is_public, owner.get(), playlist_id))


@private.delete("/api/playlists/{playlist_id}", status_code=204)
def delete_playlist(playlist_id: UUID) -> None:
    owned_playlist(rows("DELETE FROM accounts.playlists WHERE user_id=%s AND id=%s RETURNING id",
                        owner.get(), playlist_id))


@private.get("/api/playlists/{playlist_id}/export")
def export_playlist(playlist_id: UUID) -> dict:
    item = get_playlist(playlist_id)
    return {**item, "tracks": item["track_ids"]}


@private.post("/api/playlists/{playlist_id}/tracks/{track_id}")
def add_to_playlist(playlist_id: UUID, track_id: UUID) -> dict:
    require_track(str(track_id))
    return with_tracks(owned_playlist(rows(
        "UPDATE accounts.playlists SET track_ids=CASE WHEN %s=ANY(track_ids) THEN track_ids "
        f"ELSE array_append(track_ids,%s) END WHERE user_id=%s AND id=%s RETURNING {FIELDS}",
        track_id, track_id, owner.get(), playlist_id)))


@private.delete("/api/playlists/{playlist_id}/tracks/{track_id}")
def remove_from_playlist(playlist_id: UUID, track_id: UUID) -> dict:
    return with_tracks(owned_playlist(rows(
        "UPDATE accounts.playlists SET track_ids=array_remove(track_ids,%s) "
        f"WHERE user_id=%s AND id=%s RETURNING {FIELDS}", track_id, owner.get(), playlist_id)))


@private.get("/api/tracks/{track_id}/comments")
def comments(track_id: str) -> list[dict]:
    require_track(track_id)
    return COMMENTS.setdefault((owner.get(), track_id), [])


@private.post("/api/tracks/{track_id}/comments", status_code=201)
def add_comment(track_id: str, payload: CommentCreate) -> dict:
    require_track(track_id)
    comment = {"id": str(uuid4()), "track_id": track_id, "author": profile()["display_name"], **payload.model_dump(), "likes": 0, "created_at": datetime.now(timezone.utc).isoformat()}
    COMMENTS.setdefault((owner.get(), track_id), []).append(comment)
    return comment


def personal_comments():
    return [items for (user, _), items in COMMENTS.items() if user == owner.get()]


@private.post("/api/comments/{comment_id}/like")
def like_comment(comment_id: str) -> dict:
    for values in personal_comments():
        for comment in values:
            if comment["id"] == comment_id:
                comment["likes"] += 1
                return comment
    raise HTTPException(404, "Comment not found")


@private.post("/api/comments/{comment_id}/report")
def report_comment(comment_id: str) -> dict:
    if not any(c["id"] == comment_id for values in personal_comments() for c in values):
        raise HTTPException(404, "Comment not found")
    return {"status": "received", "comment_id": comment_id}


@private.post("/api/ai/chat")
def ai_chat(payload: ChatRequest) -> dict:
    text = payload.message.casefold()
    matches = fetch_tracks(q=payload.message, limit=50, playable_only=True)
    if matches:
        answer = f"我找到了 {len(matches)} 首相关歌曲，已按你的描述整理。"
    elif "歌单" in text:
        answer = "可以为你创建歌单。请告诉我主题、心情或想加入的歌曲。"
    else:
        answer = "我会根据你的心情、歌手、专辑或歌词片段来找歌。"
    return {"id": str(uuid4()), "message": payload.message, "answer": answer, "tracks": matches, "requires_confirmation": False}


@private.get("/api/profile")
def profile() -> dict:
    return rows("SELECT id,display_name,bio,avatar_url FROM accounts.users WHERE id=%s", owner.get())[0]


@private.get("/api/profile/stats")
def profile_stats() -> dict:
    user = owner.get()
    return rows("""SELECT (SELECT count(*) FROM accounts.likes WHERE user_id=%s) AS liked_tracks,
        (SELECT count(*) FROM accounts.playlists WHERE user_id=%s) AS playlists,
        count(*) FILTER (WHERE action='play') AS plays,
        floor(coalesce(sum(position) FILTER (WHERE action='complete'),0)/60) AS minutes_listened
        FROM accounts.playback_events WHERE user_id=%s""", user, user, user)[0]


@private.patch("/api/profile")
def update_profile(payload: ProfileUpdate) -> dict:
    rows("UPDATE accounts.users SET display_name=coalesce(%s,display_name),bio=coalesce(%s,bio),"
         "avatar_url=coalesce(%s,avatar_url) WHERE id=%s",
         payload.display_name, payload.bio, payload.avatar_url, owner.get())
    return profile()


@private.get("/api/settings")
def settings() -> dict:
    return {**SETTINGS, **rows("SELECT settings FROM accounts.users WHERE id=%s", owner.get())[0]["settings"]}


@private.patch("/api/settings")
def update_settings(payload: SettingsUpdate) -> dict:
    rows("UPDATE accounts.users SET settings=settings || %s WHERE id=%s",
         Jsonb(payload.model_dump(exclude_none=True)), owner.get())
    return settings()


@private.get("/api/account/export")
def export_account() -> dict:
    user = owner.get()
    return {"profile": profile(), "settings": settings(), "playlists": playlists(),
            "liked_track_ids": [r["track_id"] for r in rows(
                "SELECT track_id FROM accounts.likes WHERE user_id=%s", user)],
            "queue": rows("SELECT queue_ids FROM accounts.users WHERE id=%s", user)[0]["queue_ids"],
            "events": rows("SELECT id,track_id,action,position,created_at FROM accounts.playback_events "
                           "WHERE user_id=%s ORDER BY created_at", user)}


@private.delete("/api/account/data")
def delete_account_data() -> dict:
    with database() as db:
        for table in ("likes", "playlists", "playback_events"):
            db.execute(f"DELETE FROM accounts.{table} WHERE user_id=%s", (owner.get(),))
        db.execute("UPDATE accounts.users SET queue_ids='{}' WHERE id=%s", (owner.get(),))
    for values in personal_comments():
        values.clear()
    return {"status": "deleted"}


private.include_router(lyrics.router)
app.include_router(private)
