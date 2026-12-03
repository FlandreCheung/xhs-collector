# 小红书笔记采集工具

## 本机启动

需要 Python 3.11+ 与 Node.js 20.19+（20 系列）或 22.12+。在项目根目录运行：

```sh
./start.sh
```

Windows 可在项目根目录运行 `start.bat`。首次启动会安装 Python 和前端依赖。启动脚本构建前端，由 FastAPI 在 `http://127.0.0.1:8000/` 托管网页和接口。端口被占用时可运行 `./start.sh --port 8001`（Windows 为 `start.bat --port 8001`）。

页面上的采集任务由后端模拟运行，进度和日志通过 SSE 推送。SQLite 文件位于 `data/app.db`，重启后可在任务列表里点开之前的任务。重启时，已在运行的模拟任务记录为失败并保留进度，排队中的任务会继续排队。

### Step 3 · 扫码登录

1. 安装桌面版 Google Chrome，打开工具页面，在「小红书账号」卡片点击「登录」。
2. 在弹出的 Chrome 窗口用小红书 App 扫码，按小红书页面提示确认。工具检测到小红书页面的个人主页入口后会显示「已登录」。
3. 登录后关闭窗口，可以在账号卡片点击「打开 Chrome」，用同一份登录配置重新打开小红书。
4. 停止并重启服务。已验证的登录会保存在 `data/chrome-profile/`。服务会打开此 Chrome 窗口检查上次的登录状态。
5. 点击卡片中的「退出」，清除工具专用 Chrome 配置里的登录数据。重新点击「登录」可再次扫码。扫码前直接关闭窗口，卡片应恢复为「未登录」。

### Step 4 · 候选搜索

登录小红书后，输入关键词和目标篇数，点击「搜索候选」。运行进度和任务列表会显示实际找到的候选数量，候选不足会在日志里说明。任务将候选 ID、标题、类型和完整链接写入 `data/app.db` 的 `candidates` 表。

### Step 5 · 搜索筛选

「搜索候选」将排序依据、笔记类型、发布时间、搜索范围和位置距离应用到小红书搜索页。任务参数 JSON 会保留五类筛选，日志会显示已确认的选项。选项缺失、状态不匹配或页面刷新失败时，任务会显示失败原因。互动概率用于「开始采集」的模拟任务。

「同城」和「附近」需要在启动前设置 `XHS_LATITUDE`（纬度）和 `XHS_LONGITUDE`（经度）。例如在 macOS 终端用以下命令启动，示例为上海市中心，使用时替换为你所在城市的坐标。

```sh
XHS_LATITUDE=31.2304 XHS_LONGITUDE=121.4737 ./start.sh
```

Windows PowerShell 可先设置 `$env:XHS_LATITUDE` 和 `$env:XHS_LONGITUDE`，再运行 `./start.bat`。工具仅在运行距离筛选时向小红书搜索页提供配置的坐标。位置距离为「不限」时可直接启动。

### Step 2 · 任务功能验收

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

已安装 Google Chrome 时可直接运行 `XHS_TEST_BROWSER=chrome npm --prefix frontend test`。运行 `XHS_TEST_CHROME=1 .venv/bin/python -m unittest discover -s backend/tests -v` 可同时用真实 Chrome 和本地测试页验证扫码后的状态、持久化和退出。在 Windows 使用 `.venv\Scripts\python.exe`，PowerShell 中用 `$env:XHS_TEST_BROWSER='chrome'` 选择 Chrome。

开发前端时，可先用启动脚本运行后端，再在另一个终端执行 `npm --prefix frontend run dev`。Vite 会把 `/api` 请求代理到默认的后端端口 `8000`。
