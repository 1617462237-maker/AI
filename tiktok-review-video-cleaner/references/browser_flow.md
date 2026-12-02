# 浏览器自动化流程（无 API Token 时的兜底路径）

适用：没有 TikTok Marketing API 权限，但本机浏览器（Playwright 持久化 profile）保留着 ads.tiktok.com 登录态。

前置：先加载 `browser-agent` 技能，按该技能说明启动常驻服务（Playwright chromium，复用用户数据目录 `user-data-dir`，确保已登录 TikTok Ads Manager）。

## 0. 总体原则

- 每一步动作后立即 snapshot/screenshot 验证结果，再决定下一步。
- 任何「删除」动作前先截图留证，删除后刷新页面确认素材消失。
- 选择器（CSS）失效时，一律改用 JS 文本匹配兜底（见 §5）。
- UI 模式下拿不到「审核中」广告的创建时间 → **只处理明确拒审的广告**；若页面能看到时间列，再按 `stuck_hours` 开启超时判定。

## 1. 进入广告列表

1. 打开：`https://ads.tiktok.com/i18n/manage/campaign?aadvid=<广告主ID>`（广告主 ID 取自 URL `aadvid=`，用户当前账号 `7711274679440490497`）。
2. 等待表格渲染：等待出现包含「Campaign / 广告」文本的表格区，或等待 `.campaign-table` 类元素（不同版本类名可能变化，以文本兜底为准）。
3. 若出现地域/语言选择或账号切换页，按当前已登录账号继续即可。

## 2. 筛选卡审广告

1. 找到状态筛选器（通常表头「Status / 状态」旁有筛选按钮），勾选：
   - 「未通过 / Disapproved / Rejected / 拒审」（处理）
   - 「审核中 / In Review / Auditing」（仅当能读取创建时间时纳入超时判定）
2. 若 UI 没有明确的拒审筛选项，退化为：加载完整广告列表，逐行用文本匹配查找状态徽标文本（`Disapproved`、`Rejected`、`未通过`、`拒审`）。
3. 逐条提取：广告 ID（行内可见或通过行链接 `.../ad/<ad_id>` 解析）、广告名、状态、创建时间（如有）。
4. 汇总成候选清单（本地 JSON），格式与 API 路径报告一致（`ad_id, ad_name, reason=REJECTED` 等）。

## 3. 提取广告引用的视频

对每条候选广告：

1. 点击进入广告编辑/详情页，定位视频素材组件。
2. 从视频组件中读取视频文件名；若有「素材库 ID / video_id」直接记录，否则记录文件名作为匹配键。
3. 关闭详情页回到列表，处理下一条。
4. 若详情页过重难以自动化，可跳过素材定位，改为在素材库页按「被拒审广告使用」间接定位（见 §4 兜底）。

## 4. 到素材库删除视频

1. 进入素材库：`https://ads.tiktok.com/i18n/manage/creative?aadvid=<广告主ID>`（或后台「Assets → Videos」菜单）。
2. 用素材名/文件名搜索目标视频（优先用从广告详情提取的文件名）。
3. **删除前检查**：确认该视频只被卡审广告引用。若素材库行上有「被 N 个广告使用」提示且 N>1，或不确定引用关系 → 跳过该视频，在报告中记 `SKIPPED_IN_USE_UNCERTAIN`。
4. 勾选目标视频（单条或多条，**每批 ≤ 50**），点击删除（Delete / 删除）。
5. 确认弹窗：截图留证 → 点击确认。
6. 刷新素材库，确认目标视频已消失；仍在则记 `FAILED` 并截图。
7. 批间等待 ≥ 3 秒，避免风控。

## 5. 选择器失效的兜底

TikTok 后台改版频繁，CSS 选择器经常失效。统一策略：

1. 首选 CSS 选择器；
2. 失败 → 用 `page.evaluate` + JS 遍历 DOM，按 `innerText` 精确/包含匹配目标文本（按钮文案、状态文案、文件名），返回元素信息（tag、text、坐标）；
3. 再失败 → 全页 snapshot（截图 + 可访问性树文本），人工判断当前页面状态后重新规划；
4. 连续 3 次无法定位 → 停止，把卡点写入报告，不要盲试（避免误点危险按钮）。

## 6. 产物

- 每次执行写报告到 `~/.workbuddy/tiktok-cleaner/reports/browser_YYYYMMDD_HHMMSS.json`：
  - 每行：`video_id_or_name, reason, referencing_ad_ids, action`（`DELETED` / `SKIPPED_IN_USE_UNCERTAIN` / `FAILED`），附每步截图路径。
- 删除成功的素材名记入 `~/.workbuddy/tiktok-cleaner/state/processed.json` 的 `deleted`（键为素材名/ID，幂等）。

## 7. 安全红线（浏览器路径同样适用）

- 只在素材库删视频，不碰广告/广告组/广告系列的任何开关或删除按钮。
- 不确定引用关系 → 跳过，不删除。
- 弹窗内容必须截图；确认按钮文案必须匹配（确认/Delete/删除），误点即事故。
- 无 token 时无法调用 API 做精确引用检查，因此「被 N 个广告使用」任何 N≥1 的不确定性都按跳过处理，除非素材库明确显示使用数为 0 或只显示单个已拒审广告。
