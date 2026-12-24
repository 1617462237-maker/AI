---
name: ejcop-run-material
description: 从易投（adinte.ejcop.com）按日期窗口采集「跑量素材」——拉素材指标报表、合并消耗 ≥ 阈值筛出爆量视频、按单日消耗峰值归入对应日期子目录、用 coverUrl 里的 fileId 在素材库精确定位并下载、最后只在窗口内按文件名去重。当用户提到跑量素材、消耗过百素材、下载爆量素材、近三天素材整理时使用。
agent_created: true
---

# 易投跑量素材采集

从 `https://adinte.ejcop.com` 的数据报表 → 素材指标里，按用户给的日期窗口筛出「消耗过阈值」的视频，从素材库下载到本地，按消耗峰值日分目录，只在窗口内按文件名去重。

## 何时使用

- 用户说「整理跑量素材」「下载消耗 100 以上的素材」「收集近三天素材」
- 用户给一个日期窗口 + 一个本地落地目录

## 口径（重要，别自作聪明）

1. **筛选**：窗口内**合并消耗 ≥ 阈值**（默认 100），不是单日。
2. **归档**：归到「单日消耗最高」的那一天子目录，如 `12.11/12.09`。每条只出现一次。
3. **查重只在这个窗口内、按文件名**。绝不跨批次、绝不跨项目目录，绝不用内容哈希判重。名字不同内容一样的不算重复。
4. **命名**：`f-<源素材ID>-<原视频名>.mp4`（素材指标页行内「下载」按钮给浏览器的保存名，例 `f-111211-old-126659-drama-1208-5.mp4`）。2026-12-24 用户定版；旧的 `U<上传人ID>-...` / 素材库原名口径作废。报表名尾巴的 `_08100840` 之类广告编号不保留。
5. **精准定位**：报表 `coverUrl` 形如 `/previews/<租户>/<fileId>/<hash>/x.jpg`，第 3 段是素材库 `fileId`。必须按 fileId 匹配，光按文件名会拿错同名文件。
6. 已存在且大小一致的文件跳过，不覆盖、不重下。
7. **不加「上传时间」筛选**（2026-12-24 用户定：上传时间限制不需要了）。列表接口只带 `startDate/endDate`（指标日）查即可；实测 12.24 带/不带 `uploadStartDate/uploadEndDate` 结果逐条一致（全量 939 条、≥50 的 7 条完全相同）。

## 前置：登录态

站点用 cookie `International-Admin-Token`，会过期（接口返回 401）。

```bash
python scripts/refresh_token.py --state ./ejcop_state_live.json
```

脚本用 Playwright 带持久化 profile 打开站点，cookie 通常自动续期，然后把完整状态写进 `--state`。若仍 401，让用户在打开的浏览器窗口里手动登录一次，再跑一遍该脚本。**不索取、不代填账号密码。**

> 坑：本机 `pip install playwright` 的版本可能和已下载的 chromium 不匹配（例如要 1259 但只有 1255）。脚本已做自动探测，直接用 `ms-playwright/chromium-*/chrome-win64/chrome.exe` 启动，不需要 `playwright install`。

## 执行

```bash
python scripts/run_material.py \
  --start 2026-12-09 --end 2026-12-11 \
  --out "C:/苏月圆/0海外/小独家/12.11" \
  --threshold 100 \
  --state ./ejcop_state_live.json
```

常用参数：

| 参数 | 说明 |
|---|---|
| `--start` / `--end` | 日期窗口，含首尾，格式 `YYYY-MM-DD` |
| `--out` | 落地根目录，脚本在其下按 `MM.DD` 建子目录 |
| `--threshold` | 合并消耗阈值，默认 100 |
| `--dry-run` | 只算不下载，打印命中清单 |
| `--force` | 已存在的同名同大小文件也重下 |
| `--dedupe-apply` | 窗口内同名重复时，把非峰值日的旧副本挪到 `<out>/_重复`（默认只报告不动） |
| `--manifest` | 清单输出路径，默认 `<out>/manifest.json` |
| `--profile` | 下载用浏览器持久化 profile，默认 `C:/Users/HP/.browser_profiles/adinte` |
| `--no-browser` | 不用浏览器上下文，回退旧的文件级下载接口（文件名会变回 `U<上传人ID>-...`） |

脚本输出：命中条数、新增下载数、跳过数、迁移数、失败数，以及每个日期目录的文件数。

## 下载方式（2026-12-24 改：与人工点击下载一致）

- 每条素材的下载走「素材指标」报表行内『下载』按钮背后的同一个接口：
  `POST /prod-api/ad/tiktok/report/material-metric/download-access {"videoId": ...}`
  → 返回 `data.fileName`（`f-<源素材ID>-<原视频名>.mp4`，就是人工点击下载时浏览器保存的名字）和 `data.url`（`/assets/drive/download/<id>`）。
- **坑 1**：下载链接有风控，urllib 直接 GET 一律 403（带 Authorization / Cookie / 全套浏览器头都不行）。必须用 Playwright 持久化 profile 的 `ctx.request.get(url)` 取字节。
- **坑 2**：`download-access` 和下载链接必须**同一个浏览器会话**——用 HTTP 接口拿的链接、换到浏览器上下文去下也是 403。所以 `BrowserFetcher.access(videoId)` 在上下文里调接口，`BrowserFetcher.get(url)` 在同一个上下文里下。
- profile 默认 `C:/Users/HP/.browser_profiles/adinte`（`--profile` 可改）。未登录时脚本自动点登录页的「登录」按钮（profile 里存了 `ad_username/ad_password` 记住的账号，页面已回填，**不代填密码**）；仍不行再跑 `refresh_token.py` 或让用户手动登录一次。
- `refresh_token.py` 同步加了自动点登录（2026-12-24）：token 是会话 cookie，关浏览器就掉，state 里的旧 token 还会 401。
- 回退：`--no-browser` 走旧的文件级接口（`/assets/drive/files/<fileId>/download-access`），只在浏览器不可用时用。
- 实测（261224 批次 23 条）：全部下成 `f-...` 名，字节数与历史批次同名视频一致；人工点击下载与接口结果 MD5 一致（`old-126659-drama-1208-5`）。

## 每日一条龙（daily_auto.py，2026-12-16 新增）

用户 2026-12-16 定的当天目录结构和全流程，一个命令跑完：

```bash
python scripts/daily_auto.py                # 跑今天
python scripts/daily_auto.py --date 261216  # 指定日期
python scripts/daily_auto.py --skip-download  # 已下好素材，只跑裂变
python scripts/daily_auto.py --skip-report    # 不导出下载数据 CSV（默认会出）
```

1. 建目录：`<base>/<YYMMDD>/裂变/下载素材/`、`<base>/<YYMMDD>/裂变/裂变导出/`（base 默认 `C:/苏月圆/0海外/WorkBuddy视频复刻`）
2. 下载（滚动口径）：前 2 天消耗 >=100 + 当天消耗 >=50；个别失败不中断
3. 把下载素材硬链接到 `<base>/<YYMMDD>/_待裂变/` 当裂变源（避免输出目录混进扫描）
3.5 **导出下载数据 CSV**（2026-12-17 用户定，并入每日任务）：`scripts/export_download_report.py`
   输出 `<下载素材>/下载视频数据_<YYMMDD>.csv`，字段：清单日 / 实际位置 / 文件 / 上传人 / 消耗金额 /
   消耗按天 / 宽 / 高 / 时长秒 / MB / 码率kbps / fps / SAR；控制台同步打印合计消耗、合计 MB、
   按日条数、分辨率分布、时长区间、上传人分布，并列出清单有记录但文件缺失 / 磁盘无清单记录的异常。
   `daily_auto.py` 默认自动调用，`--skip-report` 可跳过；也可单跑：
   `python scripts/export_download_report.py <下载素材目录> [--out 路径]`。
   数据源是 `manifest_*.json`，清单目录找不到文件时按文件名在下载目录兜底（跨天同名会被归到后一天目录）。
4. 调 `video-fission-derivative/scripts/pipeline.py ... --skip-existing --unify`：
   n=5、date-tag=YYMMDD、variant-tag=视频裂变衍生-SYY（自动出 国内/国外 两份 + 子文件夹）
5. 成功后删 `_待裂变`，打印下载条数 / 裂变条数 / 剧文件夹数

- 登录态过期会先自动试 `refresh_token.py`（需要带 playwright 的解释器，脚本里已候选 `envs/default/Scripts/python.exe`）；失败再提示手动。
- 裂变完如需人工归并修正（合并同剧异名、把「印尼素材 / 印尼素材1212」这类被自动合并的拆回），用 `unify_drama.py apply`。

## 整周口径 --whole-window（2026-12-19 新增，重要）

- **坑**：报表页有「搜索自定义列」筛选。网页上默认按 statDate 展示，而数据行的 `statDate` 全是 null；只有把自定义列改成「上传时间」才会按 `uploadTime` 查全。脚本直接调 list 接口时，`startDate=endDate` 按天查几乎全空（12.14 只 34 条/24.25），但 `startDate<>endDate` 整周一次拉能返回 2503 条、uploadTime 全落在本周。
- **接口限制**：`pageSize` 必须 <=100，传 500/2000 直接返回空。
- **正确做法**：查一段日期窗口的消耗时，用 `--whole-window`：整周一次拉取，每条消耗归到它自己的 `uploadTime` 那天，peakDay 也按 uploadTime。命中数和网页「上传时间」口径一致。
- 本次实测：12.14–12.19 整周，--threshold 100 命中 23 条；按天查只有 3~34 条/天、命中 0。
- 用法：`python scripts/run_material.py --start ... --end ... --threshold 100 --whole-window --out ...`

## 结果核对

1. 每个子目录条目数 + 总大小，和脚本摘要对得上。
2. 窗口内同名文件应只有 1 份：脚本末尾会检查，`--dedupe-apply` 时把旧副本挪到 `<out>/_重复`，不直接删。
3. 抽查 2~3 个文件字节数与接口 `fileSize` 一致、文件头含 `ftyp`。

## 两个已知坑（脚本已处理）

- **峰值日会随数据变化**：同一条素材今天冲高，峰值日就从 12.10 变 12.11，重跑时会在新目录再下一份、旧目录还留着。脚本按文件名判重，`--dedupe-apply` 保留峰值日那份，旧的进 `_重复`。
- **同内容换名**：素材库里同一条片子可能有两个名字（`Nora…国内-syl-8` 与 `…国外-syl-3`、`drama-12` 与它的哈希名）。脚本下完会先在窗口内按大小+MD5 找同内容文件，命中就只保留一份（把它迁到峰值日目录），不会重复下载。注意这是「避免重复下载」，不是内容去重删除。
- **2026-12-18 修复的坑**：`find_same_content()` 曾把正在下载的 `.part` 临时文件当成同内容副本，删掉后素材丢失；现在扫描时跳过 `.part`。迁移时的目标文件名改用原视频名，不再沿用来源文件可能带的 `.part` 后缀。

## 2026-12-24 修正记录

- 旧脚本自己拼 `U<上传人ID>-<视频名>` 当文件名（用户点名 `U666257559-old-126659-drama-1208-5` 不对）：网站人工点击下载给的是 `f-<源素材ID>-<原名>.mp4`。已改成 `BrowserFetcher` 走素材指标下载接口，文件名直接用接口返回的 `fileName`。
- 修复当天已下载的 23 条：`work/yt_dl/fix_261224_names.py`（用 skill 的 `BrowserFetcher` 重下 f- 名并替换 U 名、同步 manifest）。

## 报告给用户

不用表格。直接说：窗口、命中几条、新增几条、跳过几条、每个日期目录几条、总大小；有失败就逐条列原因（登录过期 / 库里找不到 / 下载不完整）。
