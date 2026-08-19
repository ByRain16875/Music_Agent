from datetime import datetime, timezone
from typing import Literal

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel


class Track(BaseModel):
    id: str
    title: str
    artist: str
    album: str
    duration: str
    mood: Literal["focus", "evening", "energy"]


class HealthResponse(BaseModel):
    status: Literal["ok"]
    service: str
    timestamp: datetime


RECOMMENDATIONS = [
    Track(id="m83-midnight-city", title="Midnight City", artist="M83", album="Hurry Up, We’re Dreaming", duration="4:03", mood="evening"),
    Track(id="radiohead-right-place", title="Everything In Its Right Place", artist="Radiohead", album="Kid A", duration="4:11", mood="focus"),
    Track(id="petit-biscuit-sunset", title="Sunset Lover", artist="Petit Biscuit", album="Presence", duration="3:58", mood="evening"),
]

app = FastAPI(title="Music Agent API", version="0.1.0")
app.add_middleware(CORSMiddleware, allow_origins=["http://localhost:5173"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])


@app.get("/api/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok", service="music-agent-api", timestamp=datetime.now(timezone.utc))


@app.get("/api/recommendations", response_model=list[Track])
def recommendations() -> list[Track]:
    return RECOMMENDATIONS
