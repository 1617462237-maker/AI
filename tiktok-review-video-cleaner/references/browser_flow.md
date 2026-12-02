# 浏览器路径详细流程（多账号）

驱动脚本：`scripts/tiktok_browser_cleaner.py`（基于 Playwright `launch_persistent_context`，
每个账号一个独立 Profile 目录，登录态互不干扰）。

依赖：Playwright 已安装的 Python 环境（如 `~/.workbuddy/binaries/python/envs/default`），
首次需 `playwright install chromium`。

## 0. 账号模型

`~/.workbuddy/tiktok-cleaner/accounts.json`：

```json
{
  "accounts": [
    {"name": "账号1", "advertiser_id": "7711274679440490497",
     "profile": "C:/Users/HP/.workbuddy/tiktok-cleaner/profiles/account_1",
     "login_done": false, "note": ""}
  ]
}
```

- `name`：账号别名（中文/英文均可，用于报告与截图目录）
- `advertiser_id`：后台 URL `aadvid=` 参数值；init 登录成功后会自动核对修正
- `profile`：持久化目录。**一个账号一个目录**，绝对不要复用（复用会串号）
- `login_done`：init 成功登录后置 true

新增账号流程：在 `accounts` 数组追加一条（profile 用 `account_N` 递增）→ 跑 `init` 登录一次 → 完成。

## 1. init：首次登录（有头窗口）

```
python tiktok_browser_cleaner.py init [--account 账号名] [--login-timeout 300]
```

每个未登录账号依次弹出可见浏览器窗口 → 人工登录 → 脚本检测登录成功
（页面出现广告后台特征文本且非登录页）→ 核对 aadvid → 标记 login_done。

登录超时（默认 300s/账号）未完成时跳过该账号，可重跑 init 补登录。

## 2. scan：巡检（无头，只读）

```
python tiktok_browser_cleaner.py scan [--account X] [--visible]
```

流程：打开 `https://ads.tiktok.com/i18n/manage/campaign?aadvid=<ID>` →
等待 SPA 渲染 → 尝试切到 Ads 层（文本兜底）→ JS 遍历 `table tr / [role="row"]` →
按状态文本分类 → 翻页（Next 按钮文本兜底，最多 20 页）→ 写报告 + 全页截图。

状态判定（`classify_row`，大小写不敏感）：

| 命中文本 | 分类 |
|----------|------|
| Disapproved / Rejected / 未通过 / 拒审 | **REJECTED（候选）** |
| In review / Auditing / 审核中 | AUDITING（候选，需人工确认超时） |
| Active / Delivering / 投放中 | ACTIVE（不动） |
| Paused / 暂停 | PAUSED（不动） |
| Draft / 草稿 | DRAFT（不动） |

UI 路径拿不到审核中广告的创建时间，因此**审核超时判定降级为「列出 + 人工确认」**；
`clean` 只处理明确拒审的广告。

## 3. clean：删除（必须 --confirm）

```
python tiktok_browser_cleaner.py clean --account X --confirm
```

对每条拒审候选：

1. 从广告行文本提取素材文件名（正则 `[\w.\-]+\.(mp4|mov|avi|webm|m4v)`）
2. 素材库 `https://ads.tiktok.com/i18n/manage/creative?aadvid=<ID>` 搜索框填入素材名并回车
3. 定位素材行，解析引用数：
   - `Used in N` / `被 N 个广告使用`，N≥1 → `SKIPPED_IN_USE`（跳过）
   - 解析不到 → `SKIPPED_UNCERTAIN`（跳过，安全优先）
   - N=0 → 继续删除
4. 勾选该行 checkbox → 点 Delete → **确认弹窗截图**（`screenshots/<账号>/confirm_*.png`）
   → 点确认按钮（定位顺序：confirm/确认 → 弹窗容器内 delete → DOM 末尾 delete）
5. reload 素材库 → 重搜素材名 → 消失则 `DELETED`，仍在则 `FAILED_VERIFY`（截图留证）
6. 结果写 state（`deleted`/`skipped` 两个表，幂等），重复运行全部 `ALREADY_PROCESSED`

## 4. 选择器失效兜底策略

TikTok 后台改版频繁，脚本所有交互都以「文本匹配 JS」兜底：

1. 首选 CSS 选择器（搜索框 `input[placeholder*=earch]` 等）
2. 失败 → `page.evaluate` + JS 遍历 DOM，按 `innerText` 精确/包含匹配目标文本
3. 再失败 → 全页截图写入报告，人工判断
4. 连续 3 次无法定位 → 停止，把卡点写入报告，不盲试（避免误点危险按钮）

## 5. 本地演练（mock UI）

`scripts/mock_tiktok_ui.py` 模拟广告列表 + 素材库（含勾选→Delete→Confirm→行消失→持久化）：

```
python scripts/mock_tiktok_ui.py --port 18766     # 终端 1
python tiktok_browser_cleaner.py scan  --base-url http://127.0.0.1:18766   # 终端 2
python tiktok_browser_cleaner.py clean --confirm --base-url http://127.0.0.1:18766
```

预期结果：拒审且未引用 → DELETED；拒审但被 3 个广告引用 → SKIPPED_IN_USE；
正常/暂停 → 不出现。重跑 → 全部 ALREADY_PROCESSED。

## 6. 产物

- 报告：`~/.workbuddy/tiktok-cleaner/reports/browser_scan_*.csv/json`、`browser_clean_*.csv/json`
- 截图：`~/.workbuddy/tiktok-cleaner/screenshots/<账号>/scan_*.png`（扫描留证）、`confirm_*.png`（删除弹窗留证）
- 状态：`~/.workbuddy/tiktok-cleaner/state/browser_processed.json`（`deleted`/`skipped` 幂等表）

## 7. 多账号批量注意事项

- 多账号串行处理（一个账号完成后再下一个），避免并发触发风控
- 每个账号独立 Profile 目录 + 独立截图子目录 + 报告带 `account` 列
- 账号登录态可能过期：scan 时若检测到未登录，会在报告中记 `LOGIN_REQUIRED`，
  重跑 `init` 补登录即可，**绝不绕过登录检测直接操作**
- 不同账号若需要不同代理 IP（防关联），可在后续版本给账号登记加 `proxy` 字段
