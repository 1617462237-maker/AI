---
name: browser-agent
version: "1.0.0"
display_name: 浏览器智能控制 Agent
display_name_en: Browser Control Agent
description: Agent 式浏览器自动化控制技能。当需要让 AI 自主操作网页、自动完成多步骤页面任务（登录、搜索、填表、抓取、点击流程等）时使用。基于 Playwright，支持 Chromium/Chrome/Edge/Firefox/WebKit(Safari) 等主流浏览器，提供"观察→决策→执行→验证"的闭环控制。当用户要求"自动操作网页""用浏览器完成 XX""agent 自动填表/下单/采集""控制 Chrome/Edge 打开网站并..."时优先加载本技能。
description_zh: 基于 Playwright 的 Agent 式浏览器自动化控制技能。让 AI 像人一样自主操作网页，自动完成登录、搜索、表单填写与提交、数据抓取、批量点击等多步骤页面任务。支持 Chromium、Chrome、Edge、Firefox、WebKit(Safari) 等主流浏览器，内置"观察→决策→执行→验证"闭环，并支持登录态复用（storage_state 免登录）与 Cookie 注入。
description_en: An agentic browser-automation skill built on Playwright. Lets the AI drive web pages like a human to complete multi-step tasks — login, search, form filling and submission, data scraping, and batch clicking. Supports mainstream browsers (Chromium, Chrome, Edge, Firefox, WebKit/Safari) with a built-in observe→decide→act→verify loop, plus login-state reuse (storage_state for passwordless sessions) and cookie injection.
---

# Browser Agent — 让 Agent 自主操控浏览器完成页面任务

本技能把浏览器变成 Agent 的"手"。它不只是一组点击命令，而是一套 **观察 → 决策 → 执行 → 验证** 的闭环方法论，让 AI 能像人一样在网页上逐步推进目标。

底层引擎：`scripts/browser_agent.py`（基于 Playwright 的常驻服务 + JSON-RPC 指令）。
详细参考：`references/browsers.md`（浏览器支持/安装）、`references/selectors.md`（元素定位）、`references/recipes.md`（常见任务模板）。

## 适用场景

- 自动登录后台 / 自动填写并提交表单
- 在搜索引擎或电商网站完成"搜索 → 筛选 → 操作"流程
- 批量抓取页面数据（表格、列表、详情）
- 任何"打开某个网站，然后做一系列操作"的任务
- 跨主流浏览器的兼容性验证

> 仅用于用户拥有权限或合法授权的网站。不要用于绕过验证码、突破反爬限制或任何违规操作。

## 运行环境准备

引擎依赖 Playwright（Python）。首次使用前确保已安装（详见 `references/browsers.md`）：

```bash
PY="C:/Users/A/.workbuddy/binaries/python/versions/3.13.12/python.exe"
VENV="C:/Users/A/.workbuddy/binaries/python/envs/default"
"$VENV/Scripts/pip.exe" install playwright
"$VENV/Scripts/playwright.exe" install chromium   # 或 firefox / webkit
```

## 核心用法：先起服务，再发指令

浏览器进程必须在多次命令间保持存活，因此采用 **常驻服务 + 指令调用** 模式。

**第 1 步：后台启动服务**（用 Bash 工具的"后台运行"，服务会一直存活）：

```bash
VENV="C:/Users/A/.workbuddy/binaries/python/envs/default"
"$VENV/Scripts/python.exe" "C:/Users/A/WorkBuddy/2026-09-12-10-49-03/.workbuddy/skills/browser-agent/scripts/browser_agent.py" serve --port 8753 --browser chromium --headless true
```

**第 2 步起：用 `call` 发指令**（每条命令独立，返回单行 JSON）：

```bash
AG="C:/Users/A/WorkBuddy/2026-09-12-10-49-03/.workbuddy/skills/browser-agent/scripts/browser_agent.py"
VENV="C:/Users/A/.workbuddy/binaries/python/envs/default"
PY="$VENV/Scripts/python.exe"

"$PY" "$AG" call launch  '{"browser":"chromium","headless":true}'
"$PY" "$AG" call goto    '{"url":"https://www.bing.com"}'
"$PY" "$AG" call snapshot '{}'          # 读取页面，拿到元素 ref
"$PY" "$AG" call fill    '{"ref":"e3","text":"playwright"}'
"$PY" "$AG" call click   '{"ref":"e5"}'
"$PY" "$AG" call screenshot '{"path":"shot.png"}'
"$PY" "$AG" call close   '{}'
```

## Agent 闭环工作流（关键）

完成一个页面任务，按以下循环推进，而不是一次性堆砌命令：

1. **观察**：`goto` 后立刻 `snapshot`。从返回的 `elements` 列表找目标（看 `tag`/`text`/`attrs`/`visible`），记下 `ref`。
2. **决策**：基于当前页面状态，决定下一步动作（fill / click / select / scroll / press）。
3. **执行**：用 `ref` 调用对应动作。引擎会自动等待元素可点击/可填。
4. **验证**：再次 `snapshot` 或 `extract` 或 `screenshot`，确认上一步生效、页面已变化。
5. **推进/纠错**：若目标未出现，先 `scroll` 或重新 `snapshot`；若 ref 失效（页面重渲染），用 `extract`/`eval` 按 `selector` 兜底，或重新 `snapshot` 获取新 ref。

每步都基于**上一次 snapshot 的真实结果**做判断——这是"agent 自动完成"与"机械脚本"的本质区别。

## 指令速查

| 指令 | 参数 | 说明 |
|------|------|------|
| `launch` | `browser`, `headless`, `profile`, `viewport`, `proxy`, `storage_state` | 启动浏览器；`storage_state` 可整体恢复登录态 |
| `goto` | `url`, `wait`(load/domcontentloaded/networkidle), `wait_selector` | 导航 |
| `snapshot` | — | 返回可交互元素清单 + 页面文本摘要，自动分配 `eN` ref |
| `click` | `ref` 或 `selector` | 点击 |
| `fill` | `ref`/`selector`, `text` | 清空并填入 |
| `type` | `ref`/`selector`, `text` | 逐字符输入（保留 placeholder/触发事件） |
| `select` | `ref`, `value` 或 `label` | 下拉选择 |
| `hover` | `ref`/`selector` | 悬停 |
| `scroll` | `ref`/`selector` 或 `to:top/bottom` | 滚动 |
| `press` | `key`(如 Enter/Tab) | 键盘按键 |
| `screenshot` | `path`, `full` | 截图 |
| `extract` | `ref`/`selector`, `attr`(可选) | 读取文本/属性 |
| `eval` | `js` | 执行任意页面 JS，返回 JSON |
| `get_cookies` | `url`(可选) | 读取当前上下文 cookie |
| `add_cookies` | `cookies`(数组) 或 `file`(路径) | 注入 cookie（支持内联数组或读取文件） |
| `save_cookies` | `path`(可选) | 导出纯 cookie 数组到 JSON 文件 |
| `save_state` | `path`(可选) | 导出完整登录态（cookie + localStorage）到 storage_state JSON |
| `back` / `forward` | — | 历史导航 |
| `close` | — | 关闭浏览器 |

参数可以是 JSON 字符串，也可以是 `@文件路径.json`（从文件读取，便于复杂参数）。

## 选择器与兜底（详见 `references/selectors.md`）

- 优先用 `snapshot` 返回的 `ref`，最稳。
- 若页面动态变化导致 ref 失效：用 `extract`/`click` 直接传 `selector`（CSS 或 XPath 写法 `xpath=...`）。
- 文本匹配：`eval` 执行 `document.querySelector(...)` 或 `Array.from(document.querySelectorAll('a')).find(a=>a.innerText.includes('下一页'))`。

## 常见任务模板（详见 `references/recipes.md`）

登录、搜索、表单提交、表格抓取、弹窗/验证码处理、分页遍历——都有可直接套用的步骤序列。

## 验证安装

安装完成后（见 `references/browsers.md`），运行离线冒烟测试，确认引擎与浏览器可用：

```bash
VENV="C:/Users/A/.workbuddy/binaries/python/envs/default"
"$VENV/Scripts/python.exe" "C:/Users/A/WorkBuddy/2026-09-12-10-49-03/.workbuddy/skills/browser-agent/scripts/_smoke_test.py"
```

测试会启动无头 Chromium，对本地 `scripts/_test_page.html` 执行
**快照 → 填写 → 下拉选择 → 点击 → 提取验证 → 截图**，并覆盖 HTTP `serve`+`call` 路径，
全部通过会打印 `全部冒烟测试通过 ✅`。

登录态 / cookie 能力可单独验证：

```bash
"$VENV/Scripts/python.exe" "C:/Users/A/WorkBuddy/2026-09-12-10-49-03/.workbuddy/skills/browser-agent/scripts/_cookie_test.py"
```

它会启动本地 http 服务，依次验证 **注入 cookie → 读取 → 导出 → 用 storage_state 免登录复用 → 从文件再注入**，
全部通过会打印 `COOKIE_TEST_PASSED`。

## 登录态复用与 Cookie 注入

很多任务（后台、爬虫、需登录的站点）不希望每次都重新登录。本技能提供**两种方式**复用登录态：

### 方式一：storage_state 整体恢复（推荐，含 localStorage）

首次人工或自动登录后，把登录态导出成文件，之后每次 `launch` 时直接带进去即可免登录：

```bash
AG=".../scripts/browser_agent.py"; PY="$VENV/Scripts/python.exe"

# 1) 登录一次后，导出完整登录态（cookie + localStorage）
"$PY" "$AG" call save_state '{"path":"C:/Users/A/.state/login_state.json"}'
#   -> {"ok":true,"path":".../login_state.json","cookies":12}

# 2) 下次直接带着登录态启动，无需再登录
"$PY" "$AG" call launch '{"browser":"chromium","headless":true,"storage_state":"C:/Users/A/.state/login_state.json"}'
"$PY" "$AG" call goto   '{"url":"https://需要登录的站点"}'   # 已处于登录态
```

### 方式二：cookie 单独注入 / 导出

适合从浏览器扩展、抓包工具导出的 cookie 直接喂给引擎：

```bash
# 导出当前 cookie 数组到文件
"$PY" "$AG" call save_cookies '{"path":"cookies.json"}'

# 从文件（或内联数组）注入 cookie
"$PY" "$AG" call add_cookies '{"file":"cookies.json"}'
"$PY" "$AG" call add_cookies '{"cookies":[{"name":"sessionid","value":"abc","domain":"example.com","path":"/"}]}'

# 读取当前 cookie
"$PY" "$AG" call get_cookies '{}'
```

> 注入第三方 cookie 时，务必保证 `domain` 与目标站点一致，否则浏览器会拒绝写入。
> `storage_state` 文件还能被 Playwright 其它脚本复用，跨工具共享登录态。

## 收尾

任务完成后务必 `call close '{}'`，释放浏览器资源。若服务不再需要，可在后台任务中停止 `serve` 进程。
