---
name: tiktok-ads-master
description: |
  TikTok（TK / 海外抖音）投流统一入口。用户做 TK 广告投放、TikTok Shop 小店、TK 素材制作或短剧海外投放时，先用本 Skill 按意图路由到正确的能力，不要直接凭印象作答或误用国内投流 Skill。
  触发词：TK、tiktok、TikTok、TikTok Shop、TK 小店、TK 投流、TK 广告、TK 达人、TK 挂车、GMV Max、Spark Ads、卡审、拒审视频、暂停键片尾、旋转加载圈、TK 缓冲界面、海外短剧投流、TK 素材。
  覆盖五类工作流：投放策略与规划、账户诊断与建计划、素材与创意、卡审与账号清理、短剧海外批量投放。
  边界：本 Skill 只做 TK；巨量引擎/千川（ocean-watch）与国内抖音电商投流（short-video-ads-master）不适用 TK；Meta 广告库（meta-ads-library）是 Meta 平台，不是 TK。
---

# TikTok 投流总控 · TK Ads Master

> 这是 TK 场景的**路由入口**，本身不替子技能干活。收到 TK 相关请求，先在本表定位工作流，加载对应能力，再按子技能的规则执行。
> 目的：让分散在多个 Skill 套件里的 TK 能力有一次统一调度，避免漏用、误用到国内平台 Skill，或忽略外部依赖。

## 激活与路由原则

1. 只要问题涉及 TikTok / TK（含海外短剧投放），先加载本 Skill 做路由判断。
2. **先判断依赖是否就绪**——需要 MCP 或 Token 的能力，未连接时如实说明阻塞，不编造账户/竞品数据，不拿本地模拟数据冒充实盘。
3. 一个请求可能跨多个工作流（如"诊断掉量并补素材"），按顺序逐段路由，段间说明。
4. 子技能分两类，调用方式不同，见下方"依赖图例"。

## 依赖图例

| 标记 | 含义 | 调用方式 |
| --- | --- | --- |
| 🟢 本地可用 | 纯策略或本地脚本，当前会话即可执行，无需外部连接 | 独立 Skill 用 Skill 工具加载；套件内子技能读其 `SKILL.md` |
| 🟡 需凭据 | 需本机 Access Token 或浏览器登录态 | 独立 Skill 用 Skill 工具加载，按其路径准备凭据 |
| 🔴 需 MCP | 需连接 GoMarble MCP（且账号在 TK beta 内） | 读 gomarble 子技能 `SKILL.md`，未连接先报阻塞 |

## 工作流路由表

### 一、投放策略与规划（🟢 本地可用）

| 用户要做什么 | 加载的能力 | 位置 |
| --- | --- | --- |
| TK 投放策略、给谁看/出多少钱/预算怎么分/创意方向 | `paid-ads` 的 TK 部分 | `marketing-skill-hub/skills/paid-ads/SKILL.md` + `references/tiktok-ads.md` |
| 从零起步、冷启动、小预算测试、扩量、再营销、Spark Ads 策略 | 同上 | 同上 |
| TikTok Shop 开店、履约时效、listing 优化、店铺评分 SPS | `tiktok-shop` | `marketing-skill-hub/skills/tiktok-shop/SKILL.md` |
| 达人带货、寄样、佣金梯度、挂车视频、直播、GMV Max | `tiktok-shop` | 同上 `references/affiliate-and-content.md` |
| TK 自然流量、账号运营、内容日历 | `social-media` 的 TK 部分 | `marketing-skill-hub/skills/social-media/SKILL.md` + `references/tiktok.md` |
| 3 秒冲突钩子脚本、UGC 视频脚本、达人 brief | `ugc-video` | `marketing-skill-hub/skills/ugc-video/SKILL.md` |
| 英文广告文案与多角度变体 | `ad-copy` | `marketing-skill-hub/skills/ad-copy/SKILL.md` |

策略类统一按"给谁看 → 出多少钱 → 预算怎么分 → 创意方向"四问输出，不虚构花费与效果数据。首次使用询问是否把产品价格、毛利、客户、证明点记录到 `.agents/product-context.md`。

### 二、账户诊断与建计划（🔴 需 GoMarble MCP）

| 用户要做什么 | 加载的能力 | 位置 |
| --- | --- | --- |
| TK 账户掉量、ROAS/CPA 异常、按账户→系列→广告组→素材逐层定位 | `tiktok-ads` | `gomarble/skills/tiktok-ads/SKILL.md` |
| 查 TK 消耗、转化、受众分层、审核状态、余额与配额、变更历史 | `tiktok-ads` | 同上 |
| 预算/出价/状态/定向的调整建议（dry-run 验证） | `tiktok-ads` | 同上 |
| 新建广告系列/广告组/广告、Smart+、商品目录广告 | `tiktok-create-master-skill` | `gomarble/skills/tiktok-create-master-skill/SKILL.md` |

硬约束（来自 GoMarble，必须遵守）：
- TikTok 改动**当前无法通过 connector 实际应用**，只能 dry-run 校验，然后给出在 TikTok Ads Manager 里手动执行的精确步骤；`mode:"live"` 会返回 606 权限错，不要重试。
- 全部新建默认**暂停**（DISABLE）后再由用户审核启用；分析默认只读。
- 账号需在 GoMarble 的 TK beta 内，否则相关工具不可见；遇到未知工具如实说明，不猜参数。
- 未连接 MCP 时先报阻塞，不编造账户数据。

### 三、素材与创意制作（🟢 本地可用，脚本类）

| 用户要做什么 | 加载的能力 | 备注 |
| --- | --- | --- |
| TK 暂停键 / 旋转加载圈片尾、片尾定格补时长 | `short-video-freeze-ui`（独立 Skill） | Node 18+ 与 FFmpeg；默认对半分配，长于目标时长报错不裁剪 |
| 封面图生成 TK 竖版动态视频、封面文字全程保留 | `cover-image-video`（独立 Skill） | 用自备 nxxt key；文字特效已被用户否决，禁止再尝试 |
| 素材诊断四维打分（3秒卖点/钩子/转化点/真人感） | `short-video-ads-master` 仅借其**通用创意框架** | 该 Skill 主体是国内抖音电商视角，TK 只用框架、不用其平台操作部分 |

### 四、卡审与账号清理（🟡 需凭据）

| 用户要做什么 | 加载的能力 | 依赖 |
| --- | --- | --- |
| TK 卡审/拒审视频扫描与清理、审核超时视频 | `tiktok-review-video-cleaner`（独立 Skill） | API 路径需 Access Token；无 Token 走 Playwright 浏览器路径（复用登录态） |

安全铁律（来自该 Skill）：默认只扫描出报告，删除必须 `--confirm`；只删视频素材，绝不删广告/广告组/广告系列；投放中广告引用的视频跳过；分批限速、清单留痕；Token 只存本地配置，不写入会被备份的位置。真实环境连续风控要长冷却，不要反复重试。

### 五、短剧海外批量投放（🟢 本地可用，遵循用户长期规则）

TK 短剧投流量大、物料成批，使用以下能力时必须遵守用户长期规则（见本文件"TK 短剧硬规则"）。

| 用户要做什么 | 加载的能力 |
| --- | --- |
| 批量广告物料主流程（200 高光 + 封面 + 多语种 CTA）、断点续跑、多剧并行 | `short-drama-ad-editor`（独立 Skill） |
| 从剧集提炼 3–8 秒竖屏高光、200 条看点排名、奇偶分流 | `xiexiu-10s-video-material-v1`（独立 Skill） |
| 封面无切镜短视频、引导字幕、同语种男声口播与 BGM 压混 | `short-drama-cover-cta`（独立 Skill） |
| 从共享盘拷贝指定剧集素材 | `short-drama-copy`（独立 Skill） |
| 按中英剧名批量建/改文件夹 | `short-drama-folders`（独立 Skill） |
| 竖屏短剧分镜脚本 | `short-drama-storyboard`（独立 Skill） |

## TK 短剧硬规则（用户长期约定，不可违背）

1. 完整交付 210 条：动态片尾 100 + 暂停键 50 + 旋转加载圈 50 + 额外 AI 封面视频 10（序号 201–210）。封面须实际制作，不能只给规格或漏交。
2. 按素材文件夹的语言标注选择 CTA 语言，**无标注默认英语**。动态片尾与封面"后续剧集免费看"文字及男声口播须同步本地化（如泰语、印尼语）；语种隔离缓存，禁止非英语批次复用英语口播。其他语言先备好译文、音频、字体、时长校验；**不擅自翻译原剧对白**。
3. AI 封面全文 CTA："点击视频里面的链接即可免费观看这部剧，还可以有更多的免费短剧任你观看。"，字幕与配音按目录语种同步；每剧 10 条（男 5 女 5），均激昂有感染力。封面成片不固定 10 秒，以 0.5 秒进入后实际说话结束再留 1 秒为上限裁掉多余尾画面；原片无多余则沿用，绝不截断口播。此全文不覆盖旧动态尾短 CTA；暂停/旋转尾仍静音无 CTA。
4. 交付汇报：不用 Markdown 表格，也不单独做交付清单 md 文件，直接在对话框用文字提示结果。
5. 用户说"只优化"时不生成媒体。

## 不适用本 Skill 的相邻能力

| 能力 | 为什么不用于 TK |
| --- | --- |
| `ocean-watch` | 只对接巨量引擎（营销/千川/星图），明确不做 TikTok |
| `short-video-ads-master`（平台操作部分） | 内容是国内抖音电商投流（千川、5A、GTA），与 TK 后台不通用；仅借用创意四维与学习期等通用心法 |
| `meta-ads-library` | 调研的是 Meta（Facebook/Instagram）广告库，不是 TikTok |
| `meta-ads-audit` / `google-*` 等 gomarble  audit 子技能 | 分别是 Meta / Google 渠道，TK 请用 `tiktok-ads` |

## 硬规则

1. 先路由再执行；TK 请求不得直接套用国内抖音/巨量引擎的平台操作结论。
2. 依赖未就绪时如实报阻塞并说明如何接入，不编造数据、不用模拟数据冒充实盘。
3. 所有账户写操作（含 gomarble dry-run、卡审清理删除）先预览清单、经用户确认；删除类严格按子技能安全铁律。
4. 不虚构花费、转化、竞品数据；缺失数据明说。
5. 短剧物料遵守上方"TK 短剧硬规则"，尤其是语种本地化与交付格式。

---

来源：本地已装 Skill 的统一编目。路由目标：tiktok-review-video-cleaner、short-video-freeze-ui、cover-image-video、short-drama-* 系列（用户级独立 Skill）；marketing-skill-hub 的 tiktok-shop / paid-ads / social-media / ugc-video / ad-copy；gomarble 的 tiktok-ads / tiktok-create-master-skill。
