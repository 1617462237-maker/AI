---
name: tiktok-review-video-cleaner
agent_created: true
description: TikTok 信息流广告卡审视频自动清理技能。当用户需要扫描或自动删除 TikTok 广告后台中因审核拒审（违规/未通过）或长时间卡在审核中的广告所引用的违规视频素材时使用。触发词包括：TikTok 卡审、违规视频、拒审视频、审核不通过、清理视频素材、删除违规视频、清理 TikTok 广告、广告审核超时等。支持两条路径：TikTok Marketing API（推荐，需 Access Token）和浏览器自动化（Playwright 操作 ads.tiktok.com，复用登录态）。判定规则：拒审（REJECT）+ 审核中超时（默认 24 小时，可配置）均视为卡审；只删除视频素材本身，被其他广告引用的视频自动跳过并在报告中说明；默认先扫描出报告，确认后再执行删除，也可配置自动删除配合定时任务。
---

# TikTok 卡审视频自动清理

自动发现 TikTok 广告后台中「卡审」的广告，并删除它们引用的违规视频素材。

**卡审定义（核心判定）**：广告满足以下任一条件即视为卡审——
1. **拒审/违规**：`operation_status == REJECT`（UI 显示「未通过 / 拒审 / Disapproved / Rejected」）
2. **审核卡住**：`operation_status == AUDIT`（审核中）且广告创建时间超过 `stuck_hours`（默认 24 小时）

**删除范围**：只删除视频素材本身（素材库中的视频）。绝不删除广告/广告组/广告系列本身，也绝不删除任何「投放中」广告引用的视频。被其他未删除广告引用的视频一律**跳过并在报告中列出引用它的广告 ID**。

## 何时使用

- 用户说「清理 TikTok 卡审视频 / 删除违规视频 / 扫描拒审广告」等
- 用户配置了定时任务，让本技能周期性巡检并清理
- 用户明确针对 ads.tiktok.com 广告账号操作视频素材库

## 安全铁律（必须遵守）

1. **默认只扫描**：`scan` 模式只生成报告，绝不删除。执行删除必须满足：`clean` 命令带 `--confirm` 参数，或配置 `auto_delete: true`。
2. **只删视频**：唯一允许的破坏性操作是删除视频素材（`file/video/ad/delete/` 或 UI 素材库删除）。禁止动广告、广告组、广告系列。
3. **不删投放中视频**：候选广告若 `operation_status == ENABLE` 且正在投放（primary_status 为投放类），其视频不得删除。
4. **引用检查**：删除前依赖平台保护——视频被广告引用时删除接口会报错，报错一律跳过并记录，不得尝试删除引用它的广告（除非用户另行明确要求）。
5. **分批限速**：每批 ≤ 50 个 video_id，批间 sleep（默认 3 秒），避免触发风控。
6. **删除清单留痕**：每次执行把待删/已删 video_id 清单写入报告目录（CSV+JSON），删除后 state 文件记录，保证幂等可追溯。
7. **Token 不入库**：Access Token 只存放在本地 `~/.workbuddy/tiktok-cleaner/config.json`，不要写入 skill 目录或任何会被备份/共享的位置。

## 路径选择

| 条件 | 使用路径 |
|------|----------|
| 配置了 `access_token` | **API 路径（推荐）**：`scripts/tiktok_cleaner.py`，稳定、可定时无人值守 |
| 无 API 权限、有浏览器登录态 | **浏览器路径**：加载 `browser-agent` 技能，按 `references/browser_flow.md` 操作 UI |

## API 路径（推荐）

### 1. 准备配置

首次运行前创建 `~/.workbuddy/tiktok-cleaner/config.json`（模板见 `assets/config.example.json`）：

- `advertiser_id`：广告主 ID（从 TikTok 后台 URL 的 `aadvid=` 参数获取，用户当前账号为 `7711274679440490497`）
- `access_token`：TikTok Marketing API 长时令牌（获取方式见 `references/tiktok_api.md`，需开发者应用 + 广告主授权）
- 环境变量 `TIKTOK_ACCESS_TOKEN` 优先级高于配置文件

### 2. 巡检（只报告，不删除）

```bash
python "<skill目录>/scripts/tiktok_cleaner.py" scan
```

输出到报告目录：`scan_YYYYMMDD_HHMMSS.csv`（每个候选视频一行：video_id、卡审原因、引用它的违规广告 ID/名称、创建时间、建议动作）和同名 `.json`。控制台打印汇总。

### 3. 执行删除

```bash
python "<skill目录>/scripts/tiktok_cleaner.py" clean --confirm
```

- 先做与 scan 相同的判定 → 生成清单 → 逐批调用删除接口
- 「视频被广告引用」等平台报错 → 跳过并在报告 `skipped_reason` 注明引用它的广告；若平台整批拒绝且无逐条明细，自动逐条重试以精确定位（避免同批无辜视频被连累）
- 执行后输出 `clean_YYYYMMDD_HHMMSS.csv/json`，state 文件记录已删除视频，重复运行不会二次处理
- `doctor` 子命令可校验 token 有效性并预览当前拒审/审核中广告数量
- 演练模式：`clean --confirm --dry-run` 走完完整流程（判定→引用检查→批处理→去重）但**不发任何删除请求**，输出 `clean_dryrun_*.csv`（action=WOULD_DELETE）供人工核对

### 4. 常用参数

`--stuck-hours 12`（卡审阈值）、`--config <路径>`、`--report-dir <路径>`、`--limit 50`（最多处理 50 条广告，适合试运行）、`--include-frozen`（把封禁广告也算卡审，默认关闭）。

### 5. 无 Token 时的本地演练（mock）

没有真实 Access Token 时，可用内置 mock 服务器验证全流程（模拟数据含拒审/审核超时/审核中/正常/暂停/被引用共 7 条广告）：

```bash
# 终端 1：启动模拟 API（记录所有删除请求到审计日志）
python "<skill目录>/scripts/mock_tiktok_api.py" --port 18765 \
  --log-file ~/.workbuddy/tiktok-cleaner/mock-log/delete_log.json

# 终端 2：三步验证（--base-url 指向 mock；advertiser_id 保持与 mock 内一致）
python "<skill目录>/scripts/tiktok_cleaner.py" doctor --base-url http://127.0.0.1:18765 --advertiser-id 7711274679440490497 --token mock-token
python "<skill目录>/scripts/tiktok_cleaner.py" scan   --base-url http://127.0.0.1:18765 --advertiser-id 7711274679440490497 --token mock-token
python "<skill目录>/scripts/tiktok_cleaner.py" clean --confirm --base-url http://127.0.0.1:18765 --advertiser-id 7711274679440490497 --token mock-token
```

- 参数在子命令**之后**书写；`--base-url` 也可用环境变量 `TIKTOK_BASE_URL` 或 config `base_url` 提供
- 演练结束后查看 `delete_log.json` 审计：所有删除请求只应包含违规候选视频，非违规素材（审核中未超时/正常/暂停）不得出现
- 真实生产环境**不要**设置 base_url（默认走官方 business-api.tiktok.com）

## 浏览器路径（无 Token 时）

1. 先加载 `browser-agent` 技能，按其说明启动常驻服务（Playwright chromium）。
2. 严格按 `references/browser_flow.md` 执行：登录态复用 → 打开广告列表 → 按状态筛选（拒审 / 审核中）→ 提取广告与视频 → 到素材库勾选删除 → 确认弹窗 → 刷新验证。
3. UI 模式下拿不到「审核中」广告的提交时间时，卡审超时判定默认关闭，只处理明确拒审；发现可用时间列时再开启。
4. 每次动作后 snapshot/screenshot 验证；选择器失效时用文本匹配 JS 兜底（详见 browser_flow.md）。

## 定时自动运行

用户要求定时巡检时，创建 automation，prompt 内容要点（自包含）：

- 加载本技能；读取 `~/.workbuddy/tiktok-cleaner/config.json`
- 有 token → 运行 `scripts/tiktok_cleaner.py clean`（要求配置 `auto_delete: true` 或 prompt 中写明使用 `--confirm`）
- 无 token → 按浏览器路径执行，浏览器不可用时跳过并在输出中说明
- 完成后把本次报告路径与摘要写入输出；不重复处理 state 中已记录的视频

## 报告解读与后续

- 报告 `action` 列：`DELETED`（已删除）/ `SKIPPED_IN_USE`（被广告引用跳过，附 referencing_ad_ids）/ `SKIPPED_NOT_FOUND`（素材库中已不存在）/ `FAILED`（其他错误，附原因）。
- 被引用的视频若确需删除，需用户明确同意后先删除引用它的违规广告，再重跑本技能。
- 接口细节、错误码、认证步骤见 `references/tiktok_api.md`；UI 步骤与选择器见 `references/browser_flow.md`。
