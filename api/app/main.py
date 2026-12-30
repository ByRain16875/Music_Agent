from __future__ import annotations

from datetime import datetime, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from fastapi.concurrency import run_in_threadpool
from psycopg.types.json import Jsonb
from pydantic import BaseModel, Field

from . import catalog, covers, lyrics, metadata, music_portrait, playlist_agent, recommendations, tag_jobs
from .accounts import check_account, netease_uid, database, desktop, owner, router, rows, user_scope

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
    netease_id: str | None = None
    playable: bool
    availability: str
    duration_ms: int | None
    color: str = "#6c8cff"


PlatformId = Annotated[str, Field(pattern=r"^[1-9][0-9]{0,19}$")]
PlatformLabels = Annotated[list[Annotated[str, Field(max_length=500)]], Field(max_length=32)]
PlatformNumber = Annotated[int, Field(ge=0, le=9007199254740991, strict=True)]


class SongMetadata(BaseModel):
    mark: PlatformNumber | None = None
    originCoverType: PlatformNumber | None = None
    alia: PlatformLabels | None = None
    artist_ids: list[PlatformId] | None = Field(None, max_length=100)
    album_id: PlatformId | None = None
    publishTime: PlatformNumber | None = None
    pop: PlatformNumber | None = None


class PlatformSong(BaseModel):
    metadata: SongMetadata | None = None
    external_id: str = Field(min_length=1, max_length=128, pattern=r"^[\w-]+$")
    title: str = Field(min_length=1, max_length=500)
    artist: str = Field(min_length=1, max_length=500)
    album: str = Field(min_length=1, max_length=500)
    duration_ms: int | None = Field(None, gt=0, le=2147483647)
    cover_url: str | None = Field(None, max_length=1024,
                                  pattern=r"^https://([\w-]+\.music\.126\.net|y\.gtimg\.cn|imge(ssl)?\.kugou\.com)/[^?#]*$")


class PlatformPage(BaseModel):
    provider: Literal["netease", "qq", "kugou"]
    songs: list[PlatformSong] = Field(max_length=100)


class QueuePayload(BaseModel):
    track_ids: list[str] = Field(max_length=50000)


class CommentCreate(BaseModel):
    content: str = Field(min_length=1, max_length=1000)
    parent_id: str | None = None


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)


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
    ids = filters.get("ids")
    if ids and len(cards) < len(ids) and owner.get(None):
        # A queue may mix catalog and private online entries. Keep its order.
        by_id = {str(c["id"]): c for c in cards}
        missing = [key for key in ids if key not in by_id]
        for row in rows("""SELECT id,title,artist,album,duration_ms,provider,
                            CASE WHEN provider='netease' THEN external_id END AS netease_id,
                            false AS playable,'metadata' AS availability,
                            cover_url,NULL AS cover_fallback
                            FROM accounts.platform_tracks WHERE user_id=%s AND id=ANY(%s::uuid[])""",
                        owner.get(), missing):
            by_id[str(row["id"])] = row
        cards = [by_id[key] for key in ids if key in by_id]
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
                           provider=row["provider"], netease_id=row.get("netease_id"),
                           playable=row["playable"], availability=row["availability"],
                           color="#317e72" if row["playable"] else "#49536a"))
    return items


def require_track(track_id: str) -> Track:
    items = fetch_tracks(ids=[track_id])
    if not items:
        raise HTTPException(404, "歌曲不存在")
    return items[0]


app = FastAPI(title="Music Agent API", version="0.2.0")
app.add_api_route("/api/covers/{key}", covers.serve, methods=["GET"])
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173", "musicapp://desktop"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="music-agent-api", timestamp=datetime.now(timezone.utc))


app.include_router(router)
private = APIRouter(dependencies=[Depends(user_scope)])


def canonical_netease_ids(ids):
    # A recording card has one canonical NetEase ID. Other releases need their
    # own private card so a saved UUID never resolves to the wrong file.
    return {r["original_id"]: str(r["id"]) for r in rows("""
        SELECT s.original_id, coalesce(m.recording_id,s.id) AS id
        FROM catalog.source_tracks s LEFT JOIN catalog.source_matches m
          ON m.source_id=s.id AND m.status='confirmed'
        WHERE s.provider='netease' AND s.original_id=ANY(%s)
          AND NOT EXISTS (
            SELECT 1 FROM catalog.source_matches other
            JOIN catalog.source_tracks alt ON alt.id=other.source_id
            WHERE other.recording_id=m.recording_id AND other.status='confirmed'
              AND alt.provider='netease' AND alt.original_id ~ '^[0-9]+$'
              AND alt.original_id < s.original_id
          )""", ids)}


@private.post("/api/library/platform-tracks", dependencies=[Depends(desktop)])
def platform_tracks(payload: PlatformPage) -> list[Track]:
    # Use the exact platform ID only. A title/artist match cannot establish playback rights.
    if not payload.songs:
        return []
    songs = {s.external_id: s.model_dump(exclude_none=True) for s in payload.songs}
    resolved = {}
    if payload.provider == "netease":
        if any(not s.external_id.isascii() or not s.external_id.isdecimal()
               or s.external_id.startswith("0") or len(s.external_id) > 20 for s in payload.songs):
            raise HTTPException(422, "无效的网易云歌曲编号")
        resolved = canonical_netease_ids(list(songs))
    # Preserve private source attributes even when playback resolves to a catalog UUID.
    result = rows("""
            INSERT INTO accounts.platform_tracks(user_id,provider,external_id,title,artist,album,duration_ms,cover_url,metadata)
            SELECT %s,%s,s.* FROM jsonb_to_recordset(%s) AS s(
                external_id text,title text,artist text,album text,duration_ms integer,cover_url text,metadata jsonb)
            ORDER BY external_id
            ON CONFLICT(user_id,provider,external_id) DO UPDATE
            SET title=excluded.title,artist=excluded.artist,album=excluded.album,duration_ms=excluded.duration_ms,
                cover_url=coalesce(excluded.cover_url,platform_tracks.cover_url),
                metadata=coalesce(platform_tracks.metadata,'{}') || coalesce(excluded.metadata,'{}')
            RETURNING id,external_id""", owner.get(), payload.provider, Jsonb(list(songs.values())))
    for row in result:
        resolved.setdefault(row["external_id"], str(row["id"]))
    return validated_tracks([resolved[s.external_id] for s in payload.songs])


class ListSummary(BaseModel):
    id: str = Field(pattern=r"^[0-9]{1,20}$")
    name: str = Field(min_length=1, max_length=500)
    version: str = Field(default="", max_length=100)
    owned: bool
    editable: bool = False
    liked_list: bool = False
    count: int | None = Field(None, ge=0, le=2147483647)
    cover: str | None = Field(None, max_length=1024, pattern=r"^https://[\w-]+\.music\.126\.net/[^?#]*$")


class ListIndex(BaseModel):
    account: str = Field(pattern=r"^[0-9]{1,20}$")
    lists: list[ListSummary] = Field(max_length=50000)
    invalidate: str = Field("", pattern=r"^(?:[0-9]{1,20}|[*])?$")


class ListSnapshot(BaseModel):
    tags: PlatformLabels | None = None
    account: str = Field(pattern=r"^[0-9]{1,20}$")
    id: str = Field(pattern=r"^[0-9]{1,20}$")
    version: str = Field(max_length=100)
    track_ids: list[UUID] = Field(max_length=50000)


@private.get("/api/library/netease")
def cloud_lists(account: str = Query(pattern=r"^[0-9]{1,20}$")):
    check_account(account)
    lists = rows("""SELECT remote_id AS id,name,version,owned,editable,liked_list,track_count AS count,cover
                   FROM accounts.netease_lists WHERE user_id=%s AND account=%s AND active
                   ORDER BY ordinal, updated_at DESC""", owner.get(), account)
    return [{**item, "cover": covers.register(item["cover"])} for item in lists]


@private.get("/api/library/netease/{list_id}")
def cloud_snapshot(list_id: str, account: str = Query(pattern=r"^[0-9]{1,20}$")):
    check_account(account)
    result = rows("""SELECT snapshot_version AS version,track_ids,tags FROM accounts.netease_lists
                     WHERE user_id=%s AND account=%s AND remote_id=%s AND active
                     AND snapshot_version IS NOT NULL""", owner.get(), account, list_id)
    return result[0] if result else None


@private.put("/api/library/netease/index", dependencies=[Depends(desktop)])
def reconcile_lists(index: ListIndex):
    check_account(index.account)
    # A complete directory refresh never replaces a previously downloaded track list.
    data = [{**item.model_dump(), "ordinal": n} for n, item in enumerate(index.lists)]
    ids = [item.id for item in index.lists]
    if len(set(ids)) != len(ids):
        raise HTTPException(422, "歌单编号重复")
    with database() as db:
        db.execute("""UPDATE accounts.netease_lists SET active=false
                      WHERE user_id=%s AND account=%s AND active AND NOT (remote_id=ANY(%s::text[]))""",
                   (owner.get(), index.account, ids))
        db.execute("""INSERT INTO accounts.netease_lists AS old
                      (user_id,account,remote_id,name,version,owned,editable,liked_list,track_ids,cover,track_count,ordinal)
                      SELECT %s,%s,id,name,version,owned,owned AND editable AND NOT liked_list,owned AND liked_list,'{}',cover,count,ordinal
                      FROM jsonb_to_recordset(%s) AS items(id text,name text,version text,owned boolean,
                          editable boolean,liked_list boolean,cover text,count integer,ordinal integer)
                      ON CONFLICT(user_id,account,remote_id) DO UPDATE SET
                      active=true,name=excluded.name,version=excluded.version,owned=excluded.owned,
                      editable=excluded.editable,liked_list=excluded.liked_list,cover=excluded.cover,track_count=excluded.track_count,
                      ordinal=excluded.ordinal,snapshot_version=CASE
                          WHEN %s IN ('*',old.remote_id) AND old.snapshot_version IS NOT NULL THEN ''
                          ELSE old.snapshot_version END""", (owner.get(), index.account, Jsonb(data), index.invalidate))
    return cloud_lists(index.account)


@private.put("/api/library/netease", dependencies=[Depends(desktop)])
def store_cloud_list(item: ListSnapshot):
    check_account(item.account)
    tracks = validated_tracks(list(map(str, item.track_ids)))
    if any(not t.netease_id for t in tracks):
        raise HTTPException(409, "歌单中存在非网易云曲目")
    updated = rows("""UPDATE accounts.netease_lists SET track_ids=%s::uuid[],tags=%s,snapshot_version=version,updated_at=now()
                      WHERE user_id=%s AND account=%s AND remote_id=%s AND version=%s AND active
                      AND (track_count IS NULL OR track_count=%s) RETURNING remote_id""",
                   item.track_ids, item.tags, owner.get(), item.account, item.id, item.version, len(tracks))
    if not updated:
        raise HTTPException(409, "歌单目录已变化或歌曲不完整，请刷新后重试")
    return {"count": len(tracks)}


@private.post("/api/library/resolve")
def resolve_tracks(payload: QueuePayload) -> list[Track]:
    return fetch_tracks(ids=payload.track_ids)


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


@private.get("/api/playback/queue", response_model=list[Track])
def queue() -> list[Track]:
    ids = rows("SELECT queue_ids FROM accounts.users WHERE id=%s", owner.get())[0]["queue_ids"]
    return [t for t in fetch_tracks(ids=list(map(str, ids))) if t.netease_id]


def validated_tracks(ids):
    tracks = fetch_tracks(ids=ids)
    if len(tracks) != len(ids):
        raise HTTPException(404, "歌曲不存在")
    return tracks


@private.put("/api/playback/queue", response_model=list[Track])
def update_queue(payload: QueuePayload) -> list[Track]:
    tracks = validated_tracks(payload.track_ids)
    if any(not t.netease_id for t in tracks):
        raise HTTPException(409, "目前仅支持网易云歌曲入队")
    rows("UPDATE accounts.users SET queue_ids=%s::uuid[] WHERE id=%s", payload.track_ids, owner.get())
    return tracks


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


def playlist_snapshot(list_id: str, version: str):
    found = rows("""SELECT track_ids,version,snapshot_version,track_count,tags,updated_at FROM accounts.netease_lists
                    WHERE user_id=%s AND account=%s AND remote_id=%s AND active""",
                 owner.get(), netease_uid.get(), list_id)
    if not found:
        raise HTTPException(404, "歌单不可用，请刷新歌单目录")
    item = found[0]
    ids = list(map(str, item["track_ids"]))
    if (item["version"] != version or item["snapshot_version"] != version
            or item["track_count"] not in (None, len(ids))):
        raise HTTPException(409, "歌单尚未加载完成或已更新，请刷新曲目后重试")
    if not ids:
        raise HTTPException(409, "歌单暂无歌曲")
    return ids, item


def playlist_tracks(list_id: str, version: str):
    ids, item = playlist_snapshot(list_id, version)
    return validated_tracks(ids), item


class WikiEntry(BaseModel):
    id: PlatformId
    language: str | None = Field(None, max_length=100)
    genres: PlatformLabels
    mood: PlatformLabels | None = None


@private.get("/api/ai/playlists/{list_id}/wiki", dependencies=[Depends(desktop)])
def wiki_plan(list_id: str, version: str = Query(max_length=100)):
    tracks, _ = playlist_tracks(list_id, version)
    job = tag_jobs.latest(owner.get(), netease_uid.get(), list_id, version)
    # Updating evidence would invalidate the revisions of a running model job.
    if job and job["state"] == "running":
        return {"ids": [], "running": True}
    ids = list(dict.fromkeys(t.netease_id for t in tracks))
    cached = {r["external_id"] for r in rows("""SELECT external_id FROM accounts.platform_tracks
        WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s) AND metadata ? 'wiki'""",
                                            owner.get(), ids)}
    return {"ids": sorted(ids, key=cached.__contains__), "running": False}


@private.put("/api/ai/playlists/{list_id}/wiki", dependencies=[Depends(desktop)])
def save_wiki(list_id: str, payload: Annotated[list[WikiEntry], Field(max_length=20)],
              version: str = Query(max_length=100)):
    ids, _ = playlist_snapshot(list_id, version)
    requested = {entry.id for entry in payload}
    if len(requested) != len(payload):
        raise HTTPException(409, "百科条目重复")
    # Most snapshots use private track UUIDs. Avoid rebuilding thousands of
    # display cards for each batch. Catalog-backed UUIDs need canonical resolution.
    direct = rows("""SELECT external_id FROM accounts.platform_tracks
        WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s) AND id=ANY(%s::uuid[])""",
                  owner.get(), list(requested), ids)
    if len(direct) != len(requested):
        allowed = {t.netease_id for t in validated_tracks(ids)}
        if not requested.issubset(allowed):
            raise HTTPException(409, "百科条目不属于当前歌单")
    return store_wiki(payload)


def store_wiki(payload):
    entries = [{k: v for k, v in e.model_dump().items() if v} for e in payload]
    saved = rows("""UPDATE accounts.platform_tracks p
        SET metadata=coalesce(p.metadata,'{}') || jsonb_build_object('wiki',
            coalesce(p.metadata->'wiki','{}') || (e.value-'id'))
        FROM jsonb_array_elements(%s) e WHERE p.user_id=%s AND provider='netease'
        AND p.external_id=e.value->>'id' RETURNING p.external_id""", Jsonb(entries), owner.get())
    return {"count": len(saved)}


@private.get("/api/ai/recommendations", dependencies=[Depends(desktop)])
def recommendation_settings():
    config = recommendations.model.settings()
    return {"configured": bool(config.url), "provider": config.provider or "", "name": config.model,
            "notice": config.notice}


@private.post("/api/ai/recommendations/plan", dependencies=[Depends(desktop)])
async def recommendation_plan(query: recommendations.Query):
    intent, online, notice = await recommendations.interpret(query, recommendations.model.settings())
    pool = await run_in_threadpool(recommendations.plan, owner.get(), query, intent)
    return {**pool, "intent": intent, "online": online, "notice": notice}


@private.put("/api/ai/recommendations/wiki", dependencies=[Depends(desktop)])
def recommendation_wiki(payload: Annotated[list[WikiEntry], Field(max_length=recommendations.LOOKUPS)]):
    ids = {item.id for item in payload}
    owned = rows("""SELECT external_id FROM accounts.platform_tracks
        WHERE user_id=%s AND provider='netease' AND external_id=ANY(%s::text[])""", owner.get(), list(ids))
    if len(owned) != len(payload):
        raise HTTPException(409, "百科条目重复或不属于当前曲库")
    return store_wiki(payload)


@private.post("/api/ai/recommendations", dependencies=[Depends(desktop)])
async def recommend_songs(query: recommendations.Selection):
    result = await recommendations.recommend(owner.get(), query)
    picks = result["picks"]
    if picks:
        canonical = await run_in_threadpool(canonical_netease_ids, [p["netease_id"] for p in picks])
        ids = [canonical.get(p["netease_id"], p["id"]) for p in picks]
        tracks = await run_in_threadpool(validated_tracks, ids)
        for pick, track in zip(picks, tracks, strict=True):
            del pick["id"], pick["netease_id"]
            pick["track"] = track
    return result


@private.get("/api/ai/queue", dependencies=[Depends(desktop)])
def queue_status():
    return tag_jobs.queue_status()


@private.get("/api/ai/playlists/{list_id}/job", dependencies=[Depends(desktop)])
def job_status(list_id: str, version: str = Query(max_length=100)):
    return tag_jobs.latest(owner.get(), netease_uid.get(), list_id, version)


@private.post("/api/ai/playlists/{list_id}/job", dependencies=[Depends(desktop)])
def change_job(list_id: str, command: tag_jobs.Command, version: str = Query(max_length=100)):
    tracks, item = playlist_tracks(list_id, version)
    tag_jobs.control(owner.get(), netease_uid.get(), list_id, version,
                     [t.netease_id for t in tracks], command, item["updated_at"])
    return job_status(list_id, version)


@private.post("/api/ai/playlists/{list_id}/chat", dependencies=[Depends(desktop)])
async def playlist_chat(list_id: str, question: playlist_agent.Question,
                        version: str = Query(max_length=100)):
    tracks, item = await run_in_threadpool(playlist_tracks, list_id, version)
    result = await playlist_agent.analyze(tracks, str(owner.get()), question, item["tags"])
    await run_in_threadpool(music_portrait.record, owner.get(), netease_uid.get(), list_id, version,
                            item["updated_at"], [t.netease_id for t in tracks])
    result["job"] = await run_in_threadpool(job_status, list_id, version)
    return result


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
    return {**rows("SELECT id,display_name,bio,avatar_url FROM accounts.users WHERE id=%s", owner.get())[0],
            "netease_id": netease_uid.get()}


@private.get("/api/profile/music", dependencies=[Depends(desktop)])
def music_profile():
    return music_portrait.read(owner.get(), netease_uid.get())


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
    return {"profile": profile(), "settings": settings(),
            "netease_lists": rows("SELECT account,remote_id,name,version,snapshot_version,track_count,owned,editable,liked_list,track_ids,tags,analysis_ids "
                                  "FROM accounts.netease_lists WHERE user_id=%s", user),
            "song_profiles": rows("SELECT provider,external_id,local_tags,model_tags,state,updated_at "
                                  "FROM accounts.song_profiles WHERE user_id=%s", user),
            "platform_tracks": rows("SELECT id,provider,external_id,title,artist,album,duration_ms,cover_url,metadata "
                                    "FROM accounts.platform_tracks WHERE user_id=%s", user),
            "queue": rows("SELECT queue_ids FROM accounts.users WHERE id=%s", user)[0]["queue_ids"]}


@private.delete("/api/account/data")
def delete_account_data() -> dict:
    with database() as db:
        for table in ("playback_events", "netease_lists", "platform_tracks", "song_profiles"):
            db.execute(f"DELETE FROM accounts.{table} WHERE user_id=%s", (owner.get(),))
        db.execute("UPDATE accounts.users SET queue_ids='{}' WHERE id=%s", (owner.get(),))
    for values in personal_comments():
        values.clear()
    return {"status": "deleted"}


class LyricsInput(BaseModel):
    lrc: str = Field(default="", max_length=500000)
    tlyric: str = Field(default="", max_length=500000)
    romalrc: str = Field(default="", max_length=500000)


@private.post("/api/lyrics/parse", dependencies=[Depends(desktop)])
def parse_lyrics(data: LyricsInput):
    try:
        return {"lines": lyrics.extract(data.model_dump())}
    except ValueError:
        raise HTTPException(422, "歌词格式无效") from None


app.include_router(private)
