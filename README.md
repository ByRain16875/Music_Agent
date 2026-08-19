# 声线 · AI 音乐工作台

基于 Electron 43、React 19、Vite 7、TypeScript 和 FastAPI 的 AI Agent 音乐平台初始骨架。

## 启动前端

```powershell
cd app
npm install
npm run dev
```

`npm run dev` 会启动 Vite 并自动打开 Electron 桌面窗口，页面不会在浏览器中打开。构建和类型检查分别使用 `npm run build`、`npm run typecheck`。

## 启动后端

参见 [api/README.md](api/README.md)。PostgreSQL 与 Redis 可通过 `docker compose up -d` 启动。
