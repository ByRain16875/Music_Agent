# Music Agent API

Run from the repository root in Windows CMD after [database setup](../docs/MUSIC_CATALOG.md).

```cmd
uv sync --project api
call api\.venv\Scripts\activate.bat
python -m uvicorn app.main:app --app-dir api --host 127.0.0.1 --port 8000
```

The music catalog requires PostgreSQL 18 and DATABASE_URL. Likes, recent plays, playlists, comments and settings still use process memory. Run one local worker for desktop playback. See [batch collection and playback](../docs/CATALOG_IMPORT.md).

Core resources:

- `GET /api/home`, `/api/recommendations`, `/api/search`
- `GET /api/tracks`, `/api/tracks/{id}`
- `GET|POST|DELETE /api/library/likes/{id}`, `/api/library/recent`, `/api/library/local`, `/api/library/downloads`
- `GET|PUT /api/playback/queue`, `POST /api/playback/events`, `POST /api/playback/control`
- `GET|POST|PATCH|DELETE /api/playlists` and playlist track/import/export routes
- `GET|POST /api/tracks/{id}/comments`, comment like/report routes
- `POST /api/ai/chat`
- `GET|PATCH /api/profile`, `/api/profile/stats`, `/api/settings`
- `GET /api/account/export`, `DELETE /api/account/data`

Interactive OpenAPI documentation is available at `/docs` when the server is running.

## PostgreSQL 18 music catalog

See [database setup](../docs/MUSIC_CATALOG.md) and [collection, ranking, import and cache warmup](../docs/CATALOG_IMPORT.md). The desktop client loads cover thumbnails from `GET /api/covers/{key}`.
