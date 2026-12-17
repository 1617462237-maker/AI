# 平台经验与备注

> 标注【已验证】的条目在本机实际走通过（2026-09-12）；未标注的为通用规律或待验证经验，按顺序尝试即可。

## 好看视频 haokan.baidu.com【已验证】

- yt-dlp / you-get 均不支持；老接口 `/videoui/api/videourl`、`/videoui/page/pc/videourl` 已 404 下线。
- 页面 HTML（含移动端 UA、爬虫 UA 变体）均无内嵌直链，视频信息走 XHR 且接口带 `hk_sign` 加密参数——纯 HTTP 模拟不可行。
- **直接用 `scripts/extract_video_url.js`**，可拿到形如：
  `https://vdept3.bdstatic.com/mda-*/mda-*.mp4?...auth_key=<时效签名>...`
- 下载要求：`curl -e "https://haokan.baidu.com/" -A "<浏览器UA>"`，缺 Referer 可能被防盗链拒绝。
- 直链带时效签名（auth_key），**提取后立即下载**，过期需重新提取。
- 页面元信息含视频时长（videoTime 秒），可用于校验下载完整性。

## 通用 CDN 规律【已验证】

- 国内 CDN（百度系 bdstatic 等）普遍要求 `Referer` 头；通用兜底写法：`-e "<视频所在页面URL>"`。
- UA 建议固定用一个真实浏览器 UA（脚本已内置 Chrome 131 UA，下载时保持一致）。

## yt-dlp 直接支持的平台（优先走 yt-dlp）

- YouTube、Bilibili（B站）、Twitter/X、Instagram、TikTok、Twitter、Vimeo、抖音（部分场景）、微博视频（部分）等。
- 流程：`yt-dlp -F <url>` 看格式 → `yt-dlp -f <id> -o "<文件名>.mp4" <url>`。
- 注意：B站部分视频音视频分离，yt-dlp 会自动合并（需 ffmpeg，本机若无则选仅视频格式或安装 ffmpeg）。

## 需浏览器提取兜底的平台（yt-dlp 失败时）

- 好看视频、百家号视频页、部分微信生态视频页、站点自研播放器的小平台。
- 步骤：`npm install playwright-core`（纯 JS 包，无需下载浏览器）→ 跑 `scripts/extract_video_url.js` → 从 `candidates` 取第一个 `.mp4` → curl 带 Referer 下载。
- 若 `.m3u8` 是唯一直链：优先安装 ffmpeg 用 `ffmpeg -i <m3u8> -c copy out.mp4` 合并；或 `yt-dlp <m3u8>` 也能处理。

## 下载后校验清单

1. 文件大小 > 0（curl `-w "%{http_code} %{size_download}"` 记录到日志文件）。
2. 文件头校验：前 12 字节应为 `xx xx xx xx 66 74 79 70`（`....ftyp`，MP4 标准）。
3. 时长校验（可选）：与页面标注时长对比（如 haokan 的 videoTime）。
4. 播放抽帧校验（可选）：`ffmpeg -i file.mp4 -frames:v 1 thumb.jpg` 看首帧是否正常。
