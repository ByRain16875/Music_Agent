# Music Agent API

FastAPI service for the desktop client. From the repository root:

```powershell
cd api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --reload --port 8000
```

You can also complete the environment setup with `uv`, here is the `cmd` example:

```cmd
cd api
uv sync
.venv/Scripts/activate.bat
uv run uvicorn app.main:app --reload --port 8000
```

The API is intentionally backed by an in-memory repository in this scaffold, so it works without PostgreSQL or Redis. The resource boundaries are ready to replace with database repositories.

Core resources:

- `GET /api/home`, `/api/recommendations`, `/api/search`
- `GET /api/tracks`, `/api/tracks/{id}`
- `GET|POST|DELETE /api/library/likes/{id}`, `/api/library/recent`, `/api/library/local`, `/api/library/downloads`
- `GET|PUT /api/playback/queue`, `POST /api/playback/events`
- `GET|POST|PATCH|DELETE /api/playlists` and playlist track/import/export routes
- `GET|POST /api/tracks/{id}/comments`, comment like/report routes
- `POST /api/ai/chat`
- `GET|PATCH /api/profile`, `/api/profile/stats`, `/api/settings`
- `GET /api/account/export`, `DELETE /api/account/data`

Interactive OpenAPI documentation is available at `/docs` when the server is running.

```

```
