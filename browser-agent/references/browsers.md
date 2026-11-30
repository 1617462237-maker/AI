# 浏览器支持与安装

引擎基于 Playwright，命令中的 `browser` 参数映射到如下引擎/通道：

| 参数值 | 引擎 | 说明 |
|--------|------|------|
| `chromium` | Playwright 自带 Chromium | 默认；与 Chrome/Edge 同内核，兼容性最好 |
| `chrome` | Chromium + `channel="chrome"` | 调用**系统已安装**的 Google Chrome |
| `edge` | Chromium + `channel="msedge"` | 调用**系统已安装**的 Microsoft Edge |
| `firefox` | Playwright 自带 Firefox | 火狐 |
| `webkit` | Playwright 自带 WebKit | Safari 引擎（用于兼容 Safari 验证） |

> `chrome` / `edge` 依赖本机已安装对应浏览器；`chromium`/`firefox`/`webkit` 由 Playwright 管理二进制。

## 首次安装（一次性）

使用 WorkBuddy 托管的 Python 创建隔离虚拟环境，避免污染系统：

```bash
PY="C:/Users/A/.workbuddy/binaries/python/versions/3.13.12/python.exe"
VENV="C:/Users/A/.workbuddy/binaries/python/envs/default"
"$PY" -m venv "$VENV"
"$VENV/Scripts/pip.exe" install -r requirements.txt
"$VENV/Scripts/playwright.exe" install chromium   # 主用
# 如需其它浏览器，再执行：
"$VENV/Scripts/playwright.exe" install firefox
"$VENV/Scripts/playwright.exe" install webkit
```

Windows 上 Chromium 基本自包含；WebKit/Firefox 偶需系统运行库，报错时按 Playwright 提示安装即可。

## 登录态保持（持久化 Profile / 存储状态）

很多任务需要登录。三种做法，按"最省事 → 最可移植"排序：

1. **复用持久化 Profile（最省事）**：用 `launch` 时传 `profile` 指向一个固定目录，
   首次手动登录后，后续复用该目录即可保持登录态（cookie + 缓存都在目录内）。
   ```json
   {"browser":"chromium","headless":false,"profile":"C:/Users/A/.browser_profiles/default"}
   ```
   首次用 `headless:false` 打开，人工完成登录；之后可改回 `headless:true` 复用。

2. **storage_state 整体导出/恢复（推荐，可移植）**：登录后调 `save_state` 导出
   cookie + localStorage 到一个 JSON 文件，之后每次 `launch` 用 `storage_state` 参数整体注入，
   免登录且跨机器/跨工具可用。详见 `recipes.md` 1.1 与 `SKILL.md` 登录态复用小节。
   ```json
   {"browser":"chromium","headless":true,"storage_state":"C:/Users/A/.state/login_state.json"}
   ```

3. **单独管理 cookie**：`save_cookies` 导出纯 cookie 数组，`add_cookies` 注入
   （支持内联数组或读取文件），`get_cookies` 读取当前 cookie。适合从浏览器扩展、
   抓包工具导出的 cookie 直接喂给引擎。
   ```json
   {"file":"cookies.json"}
   ```

> 注意：注入的 cookie 其 `domain` 必须与目标站点一致，否则浏览器会拒绝写入；
> 若站点登录依赖 localStorage，请选用方式 2 的 `storage_state` 而非仅注入 cookie。

## 无头 / 有头

- 自动化批量任务用 `headless:true`（更快、无界面）。
- 调试、需要人工介入（如验证码）时用 `headless:false`，并可配合 `profile` 保持状态。

## 代理

`launch` 支持 `proxy`，例如 `{"proxy":"http://127.0.0.1:7890"}`，可用于访问受限站点或隔离网络环境。
