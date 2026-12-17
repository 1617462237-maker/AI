---
name: buddy-gas-station
version: 1.3.7
author: "格子衫"
examples_zh:
- "每天提醒我去加油站领 100 积分，别让我断签"
- "喵喵旅行什么时候派、什么时候收？帮我记一下"
- "成长计划有哪些任务值得做？能量够开盲盒了吗"
examples_en:
- "Remind me daily to claim 100 credits at the check-in station"
- "When should I send Buddy on a trip and collect the reward? Keep track for me"
- "Which growth tasks are worth doing? Do I have enough energy for a blind box"
display_name: 每日签到任务助手
display_name_en: Daily Check-in Task Assistant
description: 每日签到、喵喵旅行与成长任务提醒助手。当用户提到"加油站签到""每日领100积分""领取今日礼包""喵喵旅行""派猫猫旅行""成长计划任务""开盲盒""能量""连签/断签""每日积分"或希望每天不错过领取时，应使用本 skill。提供领取路径引导、喵喵旅行早派晚收提醒、成长任务清单与能量/盲盒记录、连签状态、断签预警与每日定时提醒，帮助用户手动完成领取。
description_zh: 每日签到、喵喵旅行与成长任务提醒助手，提供领取路径引导、喵喵旅行早派晚收提醒、成长任务清单、能量与盲盒记录、连签记录、断签预警与每日定时提醒，帮助用户每天手动领取积分。当用户提到加油站签到、每日领100积分、喵喵旅行、成长计划任务、开盲盒、能量、连签或断签时应使用。
description_en: A reminder and tracker for daily check-in, cat travel and growth tasks. Provides claim guidance, morning-send/evening-collect travel reminders, task checklists, energy and blind-box tracking, streak tracking, break warnings and daily reminders, helping users manually claim credits. Use when the user mentions daily check-in, 100 credits, cat travel, growth tasks, energy, blind boxes, or sign-in streaks.
agent_created: true
---

# Buddy 加油站签到提醒

## Overview

Buddy 加油站是 WorkBuddy 客户端内的每日签到活动，喵喵旅行（派猫猫旅行 / 派 Buddy 去旅行）和成长计划任务是成长计划里的每日玩法。本 skill 是一个**提醒与记录助手**：告诉用户去哪里手动领取、记录领取日期、计算连签天数、预警断签、提醒喵喵早派晚收、列出成长任务清单、记录能量并提醒开盲盒，并可设置每日定时提醒。

**定位边界**：所有领取动作（签到、派喵喵、接喵喵领奖、做任务领奖、开盲盒）都由用户在客户端内手动完成，本 skill 只负责"提醒 + 记录 + 引导"，不代替领取、不模拟点击、不访问账号凭据、不调用任何非公开接口、不读取客户端内部数据（任务列表与能量数值均需用户自行查看后告知）。

## 核心原则（必读）

- **只提醒，不代领**：签到、派喵喵、接喵喵领奖、做任务领奖、开盲盒都必须由用户在 WorkBuddy 客户端内手动完成。本 skill 不执行任何自动化领取动作。
- **不接触账号信息**：不读取、不保存任何登录状态或账号凭证，不访问客户端内部数据。任务列表、能量数值等客户端内数据由用户自行查看后告知，本 skill 只做本地记录。
- **规则以客户端为准**：活动分期，入口、奖励、节点可能调整。对外说明时始终提示"以客户端当天实际显示为准"。
- **台账是本地记录**：`scripts/checkin_tracker.py` 只在本地记录用户申报的签到、旅行、能量数据，用于统计和提醒，不影响客户端真实积分/能量。

## Workflow Decision Tree

- 用户要"每天提醒我签到 / 别让我忘" → **Task 3：设置每日提醒**
- 用户问"喵喵旅行 / 派猫猫怎么玩 / 什么时候收" → **Task 4：喵喵旅行引导**
- 用户问"成长计划有哪些任务 / 做什么任务划算 / 任务清单" → **Task 5：成长任务引导**（读 @references/rules.md）
- 用户问"有多少能量 / 能开几次盲盒 / 盲盒怎么开" → **Task 5 + Task 2**：先读能量记录，引导用户去客户端查看，再按需录入
- 用户要"查连签几天 / 有没有断签 / 喵喵派没派" → **Task 2：查看台账状态**
- 用户要"今天领了 / 派了 / 接了 / 能量变了，记一下" → **Task 2：记录**
- 用户要"怎么手动领 / 入口在哪 / 积分规则" → **Task 1：领取引导**（读 @references/rules.md）
- 用户问其他积分渠道、有效期 → 读 @references/rules.md 直接解答

## Task 1：签到领取引导

用户问入口或怎么领时，按 @references/rules.md 说明：

1. 入口：WorkBuddy 左下角**头像** → **Buddy 加油站**（部分版本叫「领取今日礼包」）。注意不在「个人中心」页面里。
2. 动作：点「领取今日礼包 / 立即领取」，积分即时到账。
3. 规则：每天基础 100 积分，0 点刷新当天不领作废；连签满 7 天额外奖励（以客户端显示为准）；断签可能重置。
4. 末尾提醒：活动分期，具体奖励和入口以客户端当天显示为准。

## Task 2：台账与断签预警

台账脚本：`scripts/checkin_tracker.py`，只做本地日期记录与统计。

```bash
# 签到部分
python3 scripts/checkin_tracker.py status          # 综合状态（签到+旅行+能量）、连签天数、断签预警
python3 scripts/checkin_tracker.py checkin         # 记录今日签到已领（用户确认已手动领取后）
python3 scripts/checkin_tracker.py undo            # 撤销今日签到记录
python3 scripts/checkin_tracker.py history         # 签到历史明细
python3 scripts/checkin_tracker.py backfill 2026-12-05 2026-12-06  # 补记历史签到（拒绝未来日期）

# 喵喵旅行部分
python3 scripts/checkin_tracker.py travel-status   # 旅行状态与待办提醒
python3 scripts/checkin_tracker.py travel-send     # 记录今日已派喵喵出门
python3 scripts/checkin_tracker.py travel-back     # 记录今日已接喵喵并领奖

# 能量 / 盲盒部分（数值由用户从客户端查看后录入）
python3 scripts/checkin_tracker.py energy-status   # 查看能量与盲盒进度
python3 scripts/checkin_tracker.py energy-set 18   # 录入当前能量值
python3 scripts/checkin_tracker.py energy-add 5    # 能量增加 5
python3 scripts/checkin_tracker.py energy-open     # 记录开了一次盲盒（能量-10）
```

- 用户说"今天签到了 / 派了喵喵 / 接回来了" → 先确认其确已在客户端手动操作，再执行对应的 `checkin` / `travel-send` / `travel-back`。
- 用户说"我现在有 X 能量 / 能量加了 5 / 开了个盲盒" → 其从客户端查看后告知，再执行 `energy-set` / `energy-add` / `energy-open`。
- 用户问状态 → 执行 `status`，把连签天数、距下个 7 天节点还差几天、断签预警、旅行待办、能量/盲盒进度一并汇报。
- 用户说"前几天忘了记 / 补一下 X 号的签到" → 用 `backfill YYYY-MM-DD [...]` 补记历史日期（仅补过去、拒绝未来，重复自动跳过）；补记会影响连签统计，仅按用户申报登记。
- 台账文件默认在 `~/.workbuddy/buddy-gas-station/checkin_log.json`，可用环境变量 `BUDDY_CHECKIN_LOG` 覆盖。脚本对损坏 JSON 与非法日期做容错，脏日期项会被跳过而非报错。

## Task 3：设置每日提醒

用定时任务能力设置**每日提醒**（不是自动领取）。建议两段时间，覆盖签到和喵喵旅行：

**早场提醒（建议 8:00）**：

> 提醒用户：①去 WorkBuddy 左下角头像 → Buddy 加油站 → 领取今日礼包（每天 100 积分）；②去 头像 → 成长计划 → 派猫猫旅行，点「派出去」。运行 `python3 scripts/checkin_tracker.py status` 汇报连签天数、断签预警和旅行状态。只做提醒和记录，不要代替用户领取或派猫。

**晚场提醒（建议 21:00）**：

> 提醒用户：喵喵旅行约 1~4 小时回来，请去 成长计划 → 派猫猫旅行 接喵喵并手动领奖；若今天还没签到，也去 Buddy 加油站补领。运行 `python3 scripts/checkin_tracker.py status` 汇报状态。只做提醒和记录，不要代替用户操作。

- 两段式原因：喵喵旅行奖励有 1~4 小时延迟，早上派、晚上收才能当天领全。
- 提醒内容要说明路径，因为用户点开提醒时未必记得入口。

## Task 4：喵喵旅行引导

用户问喵喵旅行怎么玩时，按 @references/rules.md 说明：

1. **入口**：左下角头像 → **成长计划** → 找到 Buddy 形象页 → 点「**派猫猫旅行**」（部分版本叫「派 Buddy 去旅行」）。
2. **玩法**：每天点一次「派出去」，喵喵出发采风；过 1~4 小时回来，再点一次手动领取奖励。奖励 = 积分（一次几个到约 10 分）+ 盲盒。
3. **早派晚收**：旅行时间不固定（1~4 小时），回来还需手动领，所以建议早上派、晚上收，避免漏领。
4. **稀有度决定收益**：R 级约 5~6 分，SR 高于 R，SSR 更高，UR（暴富喵 / 大圣喵）约 8~10 分；单次 10 分基本是天花板。有多只 Buddy 时优先派稀有度最高的。
5. **盲盒**：成长计划任务攒能量，每 10 能量开一次盲盒，可开积分、周边、限定 Buddy 形象。
6. **合规口径**：这是应用内手动玩法，本助手只做提醒和记录，不代为派遣或领取；活动规则与数值以客户端当天显示为准。

## Task 5：成长任务与能量/盲盒引导

**任务查询**：本 skill 无法读取客户端内的真实任务列表（那需要访问应用内部数据）。用户问"有哪些任务"时：

1. 先说明：任务以客户端当期显示为准，本助手只提供常见清单底稿和路径引导。
2. 入口：左下角头像 → **成长计划**。常见任务类型（以客户端为准）：体验专家/新功能、关注官方公众号、召唤专家团若干次、和 AI 聊天若干次、使用模板等，**通常每条约 100 Credits + 5 能量**。
3. 收益分层：限时任务（如体验新专家）收益更高，每日限量、0 点刷新，优先做；日常任务细水长流。
4. 三个高频坑（务必提醒）：① 先点任务右侧「去完成」再操作，否则不计进度；② 进度满后要回页面手动点「领取奖励」，不领不到账；③ 带「限时」标签的优先做，过期不候。
5. 引导语结尾固定加："具体任务、奖励和截止时间以客户端当天显示为准。"

**能量与盲盒查询**：能量数值同样在客户端内，本 skill 不读取。做法是：

1. 用户问"我有多少能量 / 能开几次盲盒" → 先看本地记录 `energy-status`，同时**明确提示这是本地录入值、可能过期，请去 成长计划 页面查看实时数值**。
2. 用户告知当前能量后 → 用 `energy-set N` 录入；之后每次变化可用 `energy-add N` 增减。
3. 判断规则：每 **10 能量开一次盲盒**。脚本会显示"可开约 N 次"或"距下次还差 N 点"。
4. 开盲盒引导：去 成长计划 → 开盲盒，可开出积分、周边、限定 Buddy 形象；开完让用户告知，用 `energy-open` 记录（-10）。
5. 盲盒 Buddy 稀有度（公开口径，以客户端为准）：R 约 60%、SR 约 25%、SSR 约 12%、UR（暴富喵/大圣喵）约 3%；UR 旅行收益最高。

**合规口径**：任务由用户自己在客户端做、奖励自己领、盲盒自己开；本助手只提供清单、路径、能量台账和提醒，不代为操作、不读取应用内部数据。

## 合规说明

- 本 skill 不自动领取积分、不代替派猫收猫/做任务/开盲盒、不访问账号凭据、不读取客户端内部数据、不调用任何非公开接口，仅提供提醒与本地记录。
- 任何声称能"自动领分/刷积分"的外部工具都可能违反平台规则，不建议使用。
- 积分与能量以客户端实时显示为准，本地台账仅供参考。
- 积分有有效期，提醒用户领了尽快用。

## 参考文件

- @references/rules.md — 活动规则、入口、喵喵旅行详解、成长任务与能量/盲盒说明、其他积分渠道与避坑清单。
- `scripts/checkin_tracker.py` — 本地台账脚本（status / checkin / undo / history / backfill / travel-status / travel-send / travel-back / energy-status / energy-set / energy-add / energy-open）。
