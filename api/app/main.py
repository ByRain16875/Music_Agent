from __future__ import annotations

from datetime import datetime, timezone
from typing import Literal
from uuid import uuid4

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field


Mood = Literal["focus", "evening", "energy", "chill"]


class Track(BaseModel):
    id: str
    title: str
    artist: str
    album: str
    duration: str
    mood: Mood
    color: str = "#6c8cff"
    liked: bool = False


class PlaybackEvent(BaseModel):
    track_id: str
    action: Literal["play", "pause", "complete", "seek"] = "play"
    position: float = Field(default=0, ge=0)


class QueuePayload(BaseModel):
    track_ids: list[str]


class PlaylistCreate(BaseModel):
    name: str = Field(min_length=1, max_length=80)
    description: str = ""
    is_public: bool = False


class PlaylistUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=80)
    description: str | None = None
    is_public: bool | None = None


class PlaylistImport(BaseModel):
    name: str = Field(min_length=1, max_length=80)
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


TRACKS: dict[str, Track] = {
    "m83-midnight-city": Track(id="m83-midnight-city", title="Midnight City", artist="M83", album="Hurry Up, We're Dreaming", duration="4:03", mood="evening", color="#ff8a65"),
    "radiohead-right-place": Track(id="radiohead-right-place", title="Everything In Its Right Place", artist="Radiohead", album="Kid A", duration="4:11", mood="focus", color="#6c8cff"),
    "petit-biscuit-sunset": Track(id="petit-biscuit-sunset", title="Sunset Lover", artist="Petit Biscuit", album="Presence", duration="3:58", mood="evening", color="#f2bd5c"),
    "the-xx-intro": Track(id="the-xx-intro", title="Intro", artist="The xx", album="xx", duration="2:07", mood="chill", color="#7bc7b1"),
}
RECENT_IDS = ["m83-midnight-city", "radiohead-right-place", "petit-biscuit-sunset"]
LIKED_IDS: set[str] = set()
QUEUE_IDS = list(TRACKS)
PLAYLISTS: dict[str, dict] = {}
COMMENTS: dict[str, list[dict]] = {track_id: [] for track_id in TRACKS}
PLAYBACK_EVENTS: list[dict] = []
PROFILE = {"id": "me", "display_name": "林默", "bio": "个人空间", "avatar_url": None}
SETTINGS = {"quality": "high", "theme": "dark", "cache_directory": "", "autoplay": True, "crossfade_seconds": 3}


def track_with_state(track: Track) -> Track:
    return track.model_copy(update={"liked": track.id in LIKED_IDS})


def require_track(track_id: str) -> Track:
    track = TRACKS.get(track_id)
    if not track:
        raise HTTPException(status_code=404, detail="Track not found")
    return track


app = FastAPI(title="Music Agent API", version="0.2.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173", "http://127.0.0.1:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="music-agent-api", timestamp=datetime.now(timezone.utc))


@app.get("/api/tracks", response_model=list[Track])
def tracks(mood: Mood | None = None, limit: int = Query(default=50, ge=1, le=100)) -> list[Track]:
    items = [track_with_state(t) for t in TRACKS.values() if mood is None or t.mood == mood]
    return items[:limit]


@app.get("/api/tracks/{track_id}", response_model=Track)
def track(track_id: str) -> Track:
    return track_with_state(require_track(track_id))


@app.get("/api/recommendations", response_model=list[Track])
def recommendations(limit: int = Query(default=20, ge=1, le=100)) -> list[Track]:
    return [track_with_state(TRACKS[i]) for i in RECENT_IDS[:limit] if i in TRACKS]


@app.get("/api/home")
def home() -> dict:
    return {"recommendations": recommendations(20), "recent": recent(), "moods": [{"id": "focus", "name": "专注时刻"}, {"id": "evening", "name": "夜晚漫游"}, {"id": "energy", "name": "活力充电"}, {"id": "chill", "name": "轻松片刻"}]}


@app.get("/api/search", response_model=list[Track])
def search(q: str = Query(default="", max_length=120), mood: Mood | None = None, artist: str = Query(default="", max_length=80), album: str = Query(default="", max_length=120), lyric: str = Query(default="", max_length=120), limit: int = Query(default=50, ge=1, le=100)) -> list[Track]:
    needle = q.strip().casefold() if isinstance(q, str) else ""
    artist_value = artist if isinstance(artist, str) else ""
    album_value = album if isinstance(album, str) else ""
    lyric_value = lyric if isinstance(lyric, str) else ""
    max_results = limit if isinstance(limit, int) else 50
    result = [t for t in TRACKS.values() if (not needle or needle in f"{t.title} {t.artist} {t.album}".casefold()) and (not artist_value or artist_value.casefold() in t.artist.casefold()) and (not album_value or album_value.casefold() in t.album.casefold()) and (not lyric_value or lyric_value.casefold() in t.title.casefold()) and (mood is None or t.mood == mood)]
    return [track_with_state(t) for t in result[:max_results]]


@app.get("/api/library/likes", response_model=list[Track])
def likes() -> list[Track]:
    return [track_with_state(TRACKS[i]) for i in TRACKS if i in LIKED_IDS]


@app.post("/api/library/likes/{track_id}", response_model=Track)
def like(track_id: str) -> Track:
    require_track(track_id)
    LIKED_IDS.add(track_id)
    return track_with_state(TRACKS[track_id])


@app.delete("/api/library/likes/{track_id}", response_model=Track)
def unlike(track_id: str) -> Track:
    require_track(track_id)
    LIKED_IDS.discard(track_id)
    return track_with_state(TRACKS[track_id])


@app.get("/api/library/recent", response_model=list[Track])
def recent() -> list[Track]:
    return [track_with_state(TRACKS[i]) for i in RECENT_IDS if i in TRACKS]


@app.get("/api/library/local", response_model=list[Track])
def local_library() -> list[Track]:
    return []


@app.get("/api/library/downloads", response_model=list[Track])
def downloads() -> list[Track]:
    return []


@app.get("/api/playback/queue", response_model=list[Track])
def queue() -> list[Track]:
    return [track_with_state(TRACKS[i]) for i in QUEUE_IDS if i in TRACKS]


@app.put("/api/playback/queue", response_model=list[Track])
def update_queue(payload: QueuePayload) -> list[Track]:
    for track_id in payload.track_ids:
        require_track(track_id)
    QUEUE_IDS[:] = payload.track_ids
    return queue()


@app.post("/api/playback/events")
def playback_event(payload: PlaybackEvent) -> dict:
    require_track(payload.track_id)
    event = {"id": str(uuid4()), **payload.model_dump(), "created_at": datetime.now(timezone.utc).isoformat()}
    PLAYBACK_EVENTS.append(event)
    if payload.action == "play":
        RECENT_IDS[:] = [payload.track_id, *[i for i in RECENT_IDS if i != payload.track_id]][:20]
    return event


@app.get("/api/playlists")
def playlists() -> list[dict]:
    return list(PLAYLISTS.values())


@app.post("/api/playlists", status_code=201)
def create_playlist(payload: PlaylistCreate) -> dict:
    playlist = {"id": str(uuid4()), **payload.model_dump(), "track_ids": [], "created_at": datetime.now(timezone.utc).isoformat()}
    PLAYLISTS[playlist["id"]] = playlist
    return playlist


@app.get("/api/playlists/{playlist_id}")
def playlist(playlist_id: str) -> dict:
    item = PLAYLISTS.get(playlist_id)
    if not item:
        raise HTTPException(404, "Playlist not found")
    return {**item, "tracks": [track_with_state(TRACKS[i]) for i in item["track_ids"] if i in TRACKS]}


@app.patch("/api/playlists/{playlist_id}")
def update_playlist(playlist_id: str, payload: PlaylistUpdate) -> dict:
    if playlist_id not in PLAYLISTS:
        raise HTTPException(404, "Playlist not found")
    PLAYLISTS[playlist_id].update(payload.model_dump(exclude_none=True))
    return PLAYLISTS[playlist_id]


@app.delete("/api/playlists/{playlist_id}", status_code=204)
def delete_playlist(playlist_id: str) -> None:
    if PLAYLISTS.pop(playlist_id, None) is None:
        raise HTTPException(404, "Playlist not found")


@app.get("/api/playlists/{playlist_id}/export")
def export_playlist(playlist_id: str) -> dict:
    item = PLAYLISTS.get(playlist_id)
    if not item:
        raise HTTPException(404, "Playlist not found")
    return {**item, "tracks": item["track_ids"]}


@app.post("/api/playlists/import", status_code=201)
def import_playlist(payload: PlaylistImport) -> dict:
    for track_id in payload.track_ids:
        require_track(track_id)
    playlist = {"id": str(uuid4()), "name": payload.name, "description": payload.description, "is_public": payload.is_public, "track_ids": payload.track_ids, "created_at": datetime.now(timezone.utc).isoformat()}
    PLAYLISTS[playlist["id"]] = playlist
    return playlist


@app.post("/api/playlists/{playlist_id}/tracks/{track_id}")
def add_to_playlist(playlist_id: str, track_id: str) -> dict:
    require_track(track_id)
    if playlist_id not in PLAYLISTS:
        raise HTTPException(404, "Playlist not found")
    if track_id not in PLAYLISTS[playlist_id]["track_ids"]:
        PLAYLISTS[playlist_id]["track_ids"].append(track_id)
    return playlist(playlist_id)


@app.delete("/api/playlists/{playlist_id}/tracks/{track_id}")
def remove_from_playlist(playlist_id: str, track_id: str) -> dict:
    if playlist_id not in PLAYLISTS:
        raise HTTPException(404, "Playlist not found")
    PLAYLISTS[playlist_id]["track_ids"] = [i for i in PLAYLISTS[playlist_id]["track_ids"] if i != track_id]
    return playlist(playlist_id)


@app.get("/api/tracks/{track_id}/comments")
def comments(track_id: str) -> list[dict]:
    require_track(track_id)
    return COMMENTS[track_id]


@app.post("/api/tracks/{track_id}/comments", status_code=201)
def add_comment(track_id: str, payload: CommentCreate) -> dict:
    require_track(track_id)
    comment = {"id": str(uuid4()), "track_id": track_id, "author": PROFILE["display_name"], **payload.model_dump(), "likes": 0, "created_at": datetime.now(timezone.utc).isoformat()}
    COMMENTS[track_id].append(comment)
    return comment


@app.post("/api/comments/{comment_id}/like")
def like_comment(comment_id: str) -> dict:
    for values in COMMENTS.values():
        for comment in values:
            if comment["id"] == comment_id:
                comment["likes"] += 1
                return comment
    raise HTTPException(404, "Comment not found")


@app.post("/api/comments/{comment_id}/report")
def report_comment(comment_id: str) -> dict:
    if not any(c["id"] == comment_id for values in COMMENTS.values() for c in values):
        raise HTTPException(404, "Comment not found")
    return {"status": "received", "comment_id": comment_id}


@app.post("/api/ai/chat")
def ai_chat(payload: ChatRequest) -> dict:
    text = payload.message.casefold()
    matches = search(q=payload.message, mood=None, limit=50)
    if matches:
        answer = f"我找到了 {len(matches)} 首相关歌曲，已按你的描述整理。"
    elif "歌单" in text:
        answer = "可以为你创建歌单。请告诉我主题、心情或想加入的歌曲。"
    else:
        answer = "我会根据你的心情、歌手、专辑或歌词片段来找歌。"
    return {"id": str(uuid4()), "message": payload.message, "answer": answer, "tracks": matches, "requires_confirmation": False}


@app.get("/api/profile")
def profile() -> dict:
    return PROFILE


@app.get("/api/profile/stats")
def profile_stats() -> dict:
    return {"minutes_listened": sum(int(event.get("position", 0)) // 60 for event in PLAYBACK_EVENTS), "plays": len([event for event in PLAYBACK_EVENTS if event.get("action") == "play"]), "liked_tracks": len(LIKED_IDS), "playlists": len(PLAYLISTS)}


@app.patch("/api/profile")
def update_profile(payload: ProfileUpdate) -> dict:
    PROFILE.update(payload.model_dump(exclude_none=True))
    return PROFILE


@app.get("/api/settings")
def settings() -> dict:
    return SETTINGS


@app.patch("/api/settings")
def update_settings(payload: SettingsUpdate) -> dict:
    SETTINGS.update(payload.model_dump(exclude_none=True))
    return SETTINGS


@app.get("/api/account/export")
def export_account() -> dict:
    return {"profile": PROFILE, "settings": SETTINGS, "liked_track_ids": list(LIKED_IDS), "playlists": list(PLAYLISTS.values())}


@app.delete("/api/account/data")
def delete_account_data() -> dict:
    LIKED_IDS.clear()
    PLAYLISTS.clear()
    PLAYBACK_EVENTS.clear()
    for values in COMMENTS.values():
        values.clear()
    return {"status": "deleted"}
