# 输出样例（WorkBuddy积分助手）

本文件给出各运行模式的真实输出片段，供 AI 理解技能产出格式。

> **样例基准：2026-12-29 实测第 10 期**（Buddy加油站 / 第10期，账号累计记录 84 天、49 次旅行）。
> 第 8 期旧样例保留在第 6 节，供对照字段演进。

---

## 1. 查询模式（默认，弹通知、不写 HTML）

```
== WorkBuddy积分助手 · 每日播报 ==
积分余额（总积分）：8400
今日记录：已记录（今日可得 100 分）
活跃地图（本月）：本月已记录 0 天，累计 84 天
  （后端本期未返回逐日日历明细，本月天数无法逐日展示；累计天数以 cumulative_days 为准）
本周进度：接口未提供逐日明细（后端本期 week_progress 恒为空，无法计算满勤缺口）
连续登录：连续 84 天；连续奖励累计积分接口未提供
连续奖励分档（与官方页面一致）：7天+50积分+3能量+1补登卡+1抽奖（累计发放） · 官方页面 tooltip / 14天+100积分+4能量+1补登卡+1抽奖（累计发放） · 脚本推断·待校准 / 28天+150积分+5能量+1补登卡+1抽奖（主动兑换） · 官方页面 tooltip
  已连续 84 天，超过当前分档表最高节点 28 天，无更高档位缺口
本期活动：Buddy应用（Buddy加油站 / 第10期）[进行中]
  活动周期：2026-09-30 00:00:00 ~ 2026-12-31 23:59:59
  活动剩余：2 天；若全勤预计再得 200 分
  活动期已过 91 天，已记录 84 天，缺记 7 天
领取状态：立即领取
活动入口：体验Buddy应用 -> workbuddy://home?openBuddySwitcher=true

成长计划：
  成长等级：1
  成长进度：1 / 6
  当前 Buddy：金算喵（R 级）
  成长任务：
    · 关注「腾讯 WorkBuddy」公众号与视频号（奖励 50 积分）
    · 体验 WorkBuddy 「发现应用」（奖励 50 积分）
    · 领取一只 Buddy（奖励 300 积分）

派猫猫旅行：
  旅行状态：已到达（待领取）
  当前地点：商场店铺
  可领积分：8 分
  能量余额：8
  开启 Buddy 盲盒需 10 能量，当前 8 能量（可开 5 只）
  可选地点：职场的朋友演播厅、咖啡馆、商场店铺、健身房、古镇客栈
  （各地点时长 / 积分完全相同：随机 1-4 小时，5-10 积分）
  今日派遣：已达上限，明日再来

旅行积分账（独立池，不计入上方总积分余额）：
  累计旅行 49 次，已领取 49 次，未领取 0 次
  旅行累计获得 385 积分
  说明：总积分余额仅统计签到积分（= 累计记录天数 × 每日积分），旅行奖励单独记账，故领取后余额不会即时变化

暂不支持：兑换 / 抽奖条件（无可用只读接口）；签到积分的逐日流水（后端本期未返回 checkin_dates 明细，但旅行积分账已通过 records 接口完整统计）。本助手只做已验证字段的只读查询，不编造上述数据。
```

### 各段的触发条件

| 播报段 | 何时出现 / 如何解读 |
|---|---|
| 活跃地图「本月已记录 N 天」 | 后端第 10 期起 `checkin_dates` 恒空 → 本月逐日天数**拿不到**，显示 0 并附说明；**累计天数取 `cumulative_days`（真实值）** |
| 本周进度 | 后端 `week_progress` 恒全 false → 标注「接口未提供逐日明细」，不再谎报 0/7 |
| 连续登录 | `streak_days` 有效（实测 84）；`streak_bonus_*` 后端已停用 → 标注「连续奖励累计积分接口未提供」 |
| 连续奖励分档 | 已超最高节点（28 天）时改说「超过当前分档表最高节点 28 天，无更高档位缺口」 |
| 活动期已过 N 天 / 缺记 K 天 | **新增衍生指标**，补上逐日明细缺失的缺口信息（K 即可用补登卡数） |
| 旅行积分账 | **新增区块**，默认开启（`--no-travel-history` 可关）；说明两本账的关系 |
| 开启 Buddy 盲盒需 10 能量 | 能量余额不足以开盲盒时给出提示（`cost_per_open` 来自 quota 接口） |

> 今日未记录时，播报会在「记录催办」段提示：⏰ 今日尚未完成对话，去 Buddy 加油站完成一次对话即可记录登录 1 天。

---

## 2. 自动签到模式（`checkin`）

```
== WorkBuddy积分助手 · 自动签到 ==
签到结果：今日已签到，无需重复打卡 ✓

== WorkBuddy积分助手 · 每日播报 ==
（下方为同查询模式的全量播报，此处略）
```

签到成功示例：`签到结果：✅ 签到成功！OK`；失败：`签到结果：❌ 失败 - <原因>`。

---

## 3. `--travel-auto` 模式（派猫猫旅行全自动闭环）

在查询模式基础上，旅行区块多出「自动执行」日志，逐条列出领取 / 派遣 / 跳过原因。

**场景 A：领取成功但今日已达派遣上限**

```
派猫猫旅行：
  旅行状态：旅行中
  当前地点：商场店铺
  到达倒计时：4 小时 0 分
  今日派遣：已达上限，明日再来
  自动执行：
    · ✅ 已领取旅行奖励 +6 积分
    · 今日派遣次数已用完，跳过派遣
```

**场景 B：已到达 → 先领取 → 再派出（完整闭环）**

```
派猫猫旅行：
  旅行状态：旅行中
  当前地点：健身房
  到达倒计时：2 小时 15 分
  自动执行：
    · ✅ 已领取旅行奖励 +9 积分
    · 🚀 已派出 Buddy 前往【健身房】
```

**场景 C：旅行中（不派遣，仅展示倒计时）**

```
派猫猫旅行：
  旅行状态：旅行中
  当前地点：咖啡馆
  到达倒计时：3 小时 40 分
  能量余额：2
  自动执行：
    · Buddy 正在旅行中，无需派遣
```

> 可与签到组合：`checkin --travel-auto`（一次运行完成签到 + 旅行闭环）。
> 「✅ 已领取旅行奖励 +X 积分」中的 X 计入**旅行积分独立池**，不会让总积分余额变化——这是正常口径，不是记账延迟。

---

## 4. `--html` 模式（桌面报告）

- 终端文字播报照常输出；脚本在 `~/Desktop/WorkBuddy积分播报.html` 生成一份藏蓝科技风单文件（覆盖更新），并在 stderr 打印 `[desktop] 已生成桌面报告：<路径>`。
- 同时尝试弹一次系统通知（Windows / macOS / Linux 跨平台，失败静默降级）。
- HTML 结构（单文件，内联样式，无外部资源，双击即开）：
  - 顶部统计卡：积分余额 / 连续登录(天) / 今日记录
  - 卡片区：签到结果（若有）、活跃地图、本周进度、本期活动、成长计划、**派猫猫旅行**、**旅行积分账**、记录催办、领取/活动入口
  - 连续奖励分档表（7 / 14 / 28 节点状态：已达成 ✓ / 还差 N 天）
  - 页脚：暂不支持项说明 + 版本号（3.2.0）+ 安全声明
- 派猫猫旅行卡片内容与文字播报一致；带 `--travel-auto` 时同样展示「自动执行」日志。

---

## 5. `--json` 模式（机器可读，不触发展示）

输出 JSON，含以下顶层字段（签到模式额外含 `checkin_result`）：

```json
{
  "total_credits": 8400,
  "streak_days": 84,
  "today_checked_in": true,
  "cumulative_days": 84,
  "checkin_dates_total": 84,
  "checkin_dates_total_source": "cumulative_days",
  "checkin_dates_this_month": [],
  "week_checkin_days": 0,
  "week_progress_done": null,
  "week_progress_total": 7,
  "week_remaining": null,
  "daily_credit": 100,
  "today_credit": 100,
  "is_streak_day": false,
  "next_streak_day": 0,
  "streak_gap": null,
  "streak_bonus_days": 0,
  "streak_bonus_credit": 0,
  "streak_schedule": [],
  "activity": {
    "active": true,
    "status": "进行中",
    "theme_name": "Buddy加油站",
    "season": 10,
    "activity_name": "Buddy应用",
    "start_time": "2026-09-30 00:00:00",
    "end_time": "2026-12-31 23:59:59",
    "remaining_days": 2,
    "elapsed_days": 91,
    "record_gap": 7,
    "full_attendance_estimate": 200
  },
  "claim": {
    "claim_button_text": "立即领取",
    "action_button": {"show": true, "text": "体验Buddy应用", "action": "workbuddy://home?openBuddySwitcher=true"}
  },
  "remind_checkin": false,
  "growth": {
    "available": true,
    "tasks": [
      {"title": "关注「腾讯 WorkBuddy」公众号与视频号", "reward_credit": 50, "status": null},
      {"title": "体验 WorkBuddy 「发现应用」", "reward_credit": 50, "status": null},
      {"title": "领取一只 Buddy", "reward_credit": 300, "status": null}
    ],
    "profile": {"level": 1, "progress": 1, "total": 6},
    "buddy": {"name": "金算喵", "tier": "R"}
  },
  "travel": {
    "available": true,
    "state": "arrived",
    "state_text": "已到达（待领取）",
    "location_name": "商场店铺",
    "reward_credit": 8,
    "remaining_seconds": null,
    "remaining_text": null,
    "daily_limit_reached": true,
    "record_id": 133030833,
    "energy": 8,
    "energy_cost_per_open": 10,
    "buddy_open_affordable": 0,
    "buddy_open_max_count": 5,
    "locations": [
      {"id": 11, "code": "zhichang_pengyou_v2", "name": "职场的朋友演播厅", "duration_min": 1, "duration_max": 4, "reward_min": 5, "reward_max": 10},
      {"id": 1, "code": "coffee", "name": "咖啡馆", "duration_min": 1, "duration_max": 4, "reward_min": 5, "reward_max": 10},
      {"id": 2, "code": "mall", "name": "商场店铺", "duration_min": 1, "duration_max": 4, "reward_min": 5, "reward_max": 10},
      {"id": 3, "code": "gym", "name": "健身房", "duration_min": 1, "duration_max": 4, "reward_min": 5, "reward_max": 10},
      {"id": 4, "code": "ancient_town", "name": "古镇客栈", "duration_min": 1, "duration_max": 4, "reward_min": 5, "reward_max": 10}
    ]
  },
  "travel_history": {
    "available": true,
    "trips": 49,
    "claimed_trips": 49,
    "unclaimed_trips": 0,
    "total_reward_credit": 385,
    "total_reward_energy": 0,
    "api_total": 49
  }
}
```

- 不弹通知、不写 HTML，保持机器输出干净。
- `growth.available` 标识成长计划是否可取；`False` 时 `tasks` / `profile` / `buddy` 为 `null`。
- `travel.available` 标识派猫猫旅行数据是否可取；`False` 时旅行只读接口全部失败（脚本静默降级，不影响主结果）。
- `travel_history.available` 标识旅行历史是否可取；加 `--no-travel-history` 时为 `False`。
- `checkin_dates_total_source` 标明累计天数取自哪个字段（`cumulative_days` / `checkin_dates` / `null`）。
- 带 `--travel-auto` 时，`travel` 内额外出现 `auto_log`（字符串数组，逐条记录领取 / 派遣 / 跳过原因）。

---

## 6. 旧版样例（第 8 期，字段演进对照）

第 8 期时后端仍返回逐日明细，本版本已改为「接口未提供时如实标注」。以下为当时形态，**仅供理解字段语义**：

```
活跃地图（本月）：本月已记录 3 天，累计 3 天
  本月已记录日：2026-09-03、2026-09-02、2026-09-01
本周进度：已完成 3 / 7 天（还差 4 天满勤）
连续登录：今日为连续登录日；下一连续奖励节点 7 天，还差 4 天；连续奖励累计 0 分（0 天）
连续奖励分档（与官方页面一致）：7天+50积分+3能量+1补登卡+1抽奖（累计发放） / 14天+100积分+4能量+1补登卡+1抽奖（累计发放·脚本推断·待校准） / 28天+150积分+5能量+1补登卡+1抽奖（主动兑换）
  下一档：7 天（还差 4 天）
```

对应 JSON 字段：`checkin_dates_this_month` 非空、`week_progress_done` 为数字、`streak_schedule` 非空。
第 10 期起这些字段分别变成：空数组 / `null` / `[]`（`streak_schedule` 为空是因为 `streak_days` 已超过最高档 28 天）。
