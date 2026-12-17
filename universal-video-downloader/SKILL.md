---
name: universal-video-downloader
display_name: 视频下载助手
display_name_en: Video Downloader
description: 通用视频抓取与下载技能。当用户提供任意平台的视频页面链接并要求下载、保存或提取视频直链时使用（好看视频、B站、YouTube、抖音、快手、Twitter/X、微博及各类自研播放器站点）。策略为先试 yt-dlp，不支持的平台（如好看视频等加密站点）用 playwright-core 驱动本机 Edge 无头浏览器提取真实播放地址，再带防盗链头下载并校验文件完整性。触发词包括下载视频、保存视频、视频直链、抓取视频、download video、haokan、好看视频、yt-dlp。
description_en: Download videos or extract direct stream links from any platform. Tries yt-dlp first (Bilibili, YouTube, Twitter/X, etc.); for encrypted players (e.g. Baidu Haokan) it drives the local Edge browser headlessly via playwright-core to capture the real video URL, then downloads with anti-hotlink headers and verifies file integrity.
description_zh: 提供视频链接，自动下载完整视频文件。B站、YouTube 等常规平台直接下载；好看视频等加密播放器平台通过本机无头浏览器提取真实地址后下载。
category: 效率工具
version: 1.0.0
author: 徐文军
agent_created: true
---

# Video Downloader（通用视频抓取/下载）

## 目的

从任意平台的视频页面下载完整视频文件。核心策略：**普通站点走 yt-dlp；yt-dlp 不支持的站点（加密播放器、私有接口）用 playwright-core 驱动本机 Edge 无头浏览器提取真实直链**，再带防盗链头下载。

## 工作流程

### Step 1 — yt-dlp 优先尝试

```powershell
yt-dlp -F "<视频页URL>" > "$env:TEMP\ytdlp_fmt.txt" 2>&1
```

- 有格式列表 → `yt-dlp -f <格式id> -o "<保存路径>.mp4" "<URL>"`，跳到 Step 4。
- 报 Unsupported URL / 报错 → 走 Step 2。
- 本机 yt-dlp 位置：scoop shims（2026.07.04）。

### Step 2 — 浏览器提取直链

先确认依赖（纯 JS 包，几秒装完，无需下载浏览器）：

```powershell
Set-Location "<会话工作目录>"; npm install playwright-core
```

运行提取脚本（多 frame 检测、自动点播放、网络请求捕获）：

```powershell
node "C:\Users\文军\.workbuddy\skills\video-downloader\scripts\extract_video_url.js" "<视频页URL>" "<会话工作目录>\video_extract_result.json" > "$env:TEMP\extract.log" 2>&1
```

- node 用托管路径：`C:\Users\文军\.workbuddy\binaries\node\versions\22.22.2-3\node.exe`（经 Start-Process 或直接调用均可）。
- 必须在装了 playwright-core 的目录下运行（脚本按 cwd → 脚本目录顺序解析依赖）。
- 退出码：0=拿到直链；2=缺 playwright-core；1=没提取到（读 JSON 的 errors 字段排查）。

### Step 3 — 选择直链

读结果 JSON，按优先级取：

1. `candidates[0]`（已按 mp4 优先排序：video 元素地址 > 网络捕获地址）。
2. 只有 `.m3u8` 时：`ffmpeg -i "<m3u8>" -c copy out.mp4` 合并（或 yt-dlp 处理 m3u8）。
3. **直链常带时效签名（如 auth_key）→ 提取后立即下载，过期重新跑 Step 2。**

### Step 4 — 下载（必须带防盗链头）

```powershell
curl.exe -sS -L --max-time 600 --retry 2 `
  -A "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36" `
  -e "<视频所在页面URL>" `
  -o "<保存路径>.mp4" -w "%{http_code} %{size_download}" `
  "<直链URL>" > "$env:TEMP\dl.log" 2>&1
```

- Referer 用视频页面 URL；百度系 CDN 用 `https://haokan.baidu.com/` 类站点根也可。
- 记录 HTTP 码与字节数到日志文件（见环境须知第 1 条）。

### Step 5 — 校验

1. 大小 > 0 且 HTTP 200。
2. 文件头：前 12 字节含 `66-74-79-70`（"ftyp"）→ 合法 MP4。
3. 有页面时长元数据时对比（如好看视频 videoTime）。
4. 可疑文件可用 `ffmpeg -i file.mp4 -frames:v 1 thumb.jpg` 抽首帧确认。

### 收尾

- 用 present_files 呈现下载好的视频文件。
- 文件命名用「标题关键词-平台.mp4」，存会话工作目录。

## 环境须知（本机实测坑，必读）

1. **PowerShell 标准输出常捕获为空** → 所有命令结果重定向到文件，再用 Read 读取。
2. **bash shim 的 PATH 损坏**（ls/head 等不可用）→ 全部用 PowerShell 工具。
3. **agent-browser 的守护进程在沙箱内会被杀**（启动浏览器即崩宿主进程）→ 不要用 agent-browser，直接 playwright-core 驱动 Edge。
4. 本机浏览器：`C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe`（脚本已内置多个候选路径，可用环境变量 BROWSER_PATH 覆盖）。
5. 平台专项经验（好看视频细节、各平台速查、校验清单）→ 见 `references/platform-notes.md`。

## 资源清单

- `scripts/extract_video_url.js` — 直链提取脚本（核心工具，接受 URL / 输出路径 / --wait / --timeout 参数）。
- `references/platform-notes.md` — 分平台经验与下载校验清单。
