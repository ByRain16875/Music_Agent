"""Offline Electron smoke server backed by a disposable PostgreSQL instance."""
import os

from app import main


if __name__ == "__main__":
    import uvicorn

    os.environ["TOKENHUB_API_KEY"] = ""
    os.environ["OPENAI_BASE_URL"] = ""

    url = os.environ["CATALOG_TEST_DATABASE_URL"]
    if not url or os.environ.get("DATABASE_URL") != url or ":59538/" not in url:
        raise SystemExit("Set DATABASE_URL and CATALOG_TEST_DATABASE_URL to the smoke database on port 59538")
    uvicorn.run(main.app, host="127.0.0.1", port=59539, access_log=False)
