# 小红书笔记采集工具

## Step 2 · 本机启动

需要 Python 3.11+ 与 Node.js 20.19+（20 系列）或 22.12+。在项目根目录运行：

```sh
./start.sh
```

Windows 可在项目根目录运行 `start.bat`。首次启动会安装 Python 和前端依赖。启动脚本构建前端，由 FastAPI 在 `http://127.0.0.1:8000/` 托管网页和接口。端口被占用时可运行 `./start.sh --port 8001`（Windows 为 `start.bat --port 8001`）。

页面上的采集任务由后端模拟运行，进度和日志通过 SSE 推送。账号状态显示「未登录」。SQLite 文件位于 `data/app.db`，重启后可在任务列表里点开之前的任务。重启时，已在运行的模拟任务记录为失败并保留进度，排队中的任务会继续排队。

### 手动验收

1. 填写「露营」、20 篇，选「最多点赞 / 图文 / 一周内」，点击「开始采集」。核对任务列表和参数 JSON。
2. 观察日志和进度条，进度约 4 秒到 100%。再提交一个任务并点击「取消采集」，检查进度停止。
3. 尝试留空关键词或填写 101 篇，确认页面拦截。后端也会独立校验请求，返回 HTTP 422。
4. 用 Ctrl+C 停止服务，再次运行启动脚本。确认先前的任务、参数、进度和日志仍可查看。

健康检查位于 `/api/health`，交互式接口文档位于 `/docs`。

### 自动验收

启动脚本完成依赖安装和构建后，在另一个终端的项目根目录执行以下命令。测试服务会使用独立的临时 SQLite 文件。

```sh
.venv/bin/python -m unittest discover -s backend/tests -v
npm --prefix frontend exec -- playwright install chromium
npm --prefix frontend test
```

已安装 Google Chrome 时可直接运行 `XHS_TEST_BROWSER=chrome npm --prefix frontend test`。在 Windows 使用 `.venv\Scripts\python.exe`，PowerShell 中用 `$env:XHS_TEST_BROWSER='chrome'` 选择 Chrome。

开发前端时，可先用启动脚本运行后端，再在另一个终端执行 `npm --prefix frontend run dev`。Vite 会把 `/api` 请求代理到默认的后端端口 `8000`。
