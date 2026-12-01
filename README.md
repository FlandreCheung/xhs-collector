# 小红书笔记采集工具

## Step 1 · 前端模拟页面

页面可以配置采集条件、预览任务 JSON、观察模拟进度和取消任务。表单保存在当前浏览器中，登录卡片固定显示「未登录」。

在项目根目录运行以下命令。使用 Node.js 22.12+（22 系列）或 Node.js 20.19+（20 系列）。

```sh
cd frontend
npm install
npm run dev
```

在浏览器打开终端显示的地址，默认 `http://localhost:5173`。

可以用「露营」、20 篇、最多点赞、图文、一周内试跑一次。页面中的概率以百分数填写，预览 JSON 中以 0 到 1 的小数表示。

### 构建和浏览器自验

以下命令在 `frontend` 目录执行。已安装 Google Chrome 时可通过 `XHS_TEST_BROWSER=chrome npm test` 使用现有浏览器（PowerShell 可先运行 `$env:XHS_TEST_BROWSER='chrome'`）。

```sh
npm run build
npx playwright install chromium
npm test
```
