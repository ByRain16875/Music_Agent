# 声线桌面端

在 Windows 上使用 Node.js 22.12+、npm 和 Electron 43。开始前先[启动本机 API](../api/README.md)。如果是空数据库，先按[曲库操作手册](../docs/CATALOG_IMPORT.md)导入一批歌曲。

## 开发运行

在项目根目录的另一个 CMD 窗口执行。首次安装或锁文件变化后执行 `npm ci`，日常启动只需在 `app` 下运行 `npm run dev`。

```cmd
cd app
npm ci
npm run dev
```

开发脚本启动 `127.0.0.1:5173` 的 Vite 服务并打开 Electron。只调试网页时可用 `npm run dev:web`。API 默认地址为 `http://127.0.0.1:8000`，如需修改，可在启动或构建前设置环境变量 `VITE_API_URL`。

## 构建与验证

在 `app` 目录执行。`npm run build` 生成 `dist` 静态资源，`npm run electron` 通过 `musicapp://desktop` 加载本地构建。当前未生成 Windows 安装包。

```cmd
npm run typecheck
npm run build
npm run electron
```

首次进入时注册或登录声线账号。客户端先检查本机网易云授权，缺少授权时用网易云音乐 App 扫码。退出声线账号保留本机网易云会话。

- **首页和探索**显示曲库。取消“仅显示可播放歌曲”可查看待确认或缺少音源的录音。
- **点击播放栏封面**打开歌词详情页。悬停顶部进度条可预览时间，拖动可定位。按 Esc 先收起队列，再收起详情页。
- **播放模式**依次切换单次播放、列表循环和单曲循环。队列顺序按账号保存，重新登录后不会自动开始播放。

## 代码入口

| 模块 | 文件 |
|---|---|
| 窗口、自定义协议、Windows 任务栏 | [main.cjs](electron/main.cjs)、[icon.cjs](electron/icon.cjs) |
| 登录与授权 | [Access.tsx](src/Access.tsx) |
| 页面、音乐库与播放状态 | [App.tsx](src/App.tsx)、[api.ts](src/api.ts) |
| 播放栏、歌词与封面倒影 | [PlayerBar.tsx](src/PlayerBar.tsx)、[AlbumScene.tsx](src/AlbumScene.tsx)、[player.css](src/player.css) |

静态标志使用 [ShengXian.png](public/ShengXian.png)，登录页使用 [ShengXian.gif](public/ShengXian.gif)。Windows 启动时将 PNG 转成多尺寸 ICO 并缓存到 Electron 用户数据目录。若任务栏保留旧快捷方式图标，先取消固定，再从正在运行的声线窗口重新固定。
