# Music Agent API

需要 Python 3.12+。从仓库根目录运行：

```powershell
cd api
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e .
uvicorn app.main:app --reload --port 8000
```

接口：`GET /api/health`、`GET /api/recommendations`。
