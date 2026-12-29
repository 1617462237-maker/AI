---
name: drama-spend-monitor
description: 每天监测易投（adinte.ejcop.com）素材消耗监控报表，按剧聚合消耗、标记新起量与再起量的剧，维护一份标准剧名登记表，并把起量剧回填到飞书《漫剧分销每日剧目》→「每日端原生剧目」表。当用户提到「监测素材消耗」「新起量的剧」「剧名登记」「回填飞书每日端原生剧目」「重新剪辑登记」时使用。
agent_created: true
---

# 起量剧监测与登记

一条链路：抓易投报表 → 落快照 → 按剧聚合 → 判新起量/再起量 → 更新剧名登记表 → 回填飞书表。

## 何时使用

- 「监测今天的素材消耗」「哪些剧新起量了」
- 「把起量的剧名登记出来」「以后用这个剧名」
- 「填到飞书每日端原生剧目」「备注写重新剪辑」

## 数据源

报表页（页内嵌 `window.REPORT_DATA`，服务端定时生成，约每小时一次）：

```
https://adinte.ejcop.com/prod-api/open/html?url=<OBS 模板 index.html 地址>
```

数据含：今日、昨日、前 2~6 日共 **7 个素材消耗 Top 榜**，每条含 `name / video_id / spend / y_spend / upload_time`，另有账户与日级汇总。**不需要登录**，直接 GET。

## 两条命令（都在本 skill 目录下执行）

```bash
PY="C:/Users/HP/.workbuddy/binaries/python/envs/default/Scripts/python.exe"
SK="C:/Users/HP/.workbuddy/skills/drama-spend-monitor"

"$PY" "$SK/scripts/spend_monitor.py"                      # 抓今天 + 判起量 + 更新登记表
"$PY" "$SK/scripts/feishu_backfill.py"                    # 预览要写飞书什么（不写）
"$PY" "$SK/scripts/feishu_backfill.py" --apply            # 真写飞书
```

可选参数：

- `spend_monitor.py --no-fetch` 用本地快照重算，不联网
- `spend_monitor.py --min-spend 0.1` 起量门槛（默认 0.1 美元）
- `spend_monitor.py --re-rise-min 1.0` 再起量的绝对额下限
- `feishu_backfill.py --date YYYY-MM-DD` 指定监测日，默认快照最新日

## 口径（2026-12-29 用户定，别改）

| 项 | 规则 |
|---|---|
| 起量门槛 | 剧级**单日**消耗 ≥ **$0.1** |
| 新起量 | 窗口内首次达标日落在**最近 2 天**（今天/昨天） |
| 再起量 | 早已起量的剧，**昨天 vs 前天**翻倍且 ≥ $1（今天数据不完整，不参与） |
| 金额口径 | 「起量当天」的消耗（=首日=峰值），不是今天实时、不是窗口累计 |
| 运行方式 | **只手动跑**，不建定时自动化 |

按剧聚合，不按单条素材：同剧几十条裂变变体的消耗要加起来。

## 剧名解析

- 裂变衍生：`<剧名>_<素材ID5+位>_<YYMMDD>_<序号>(.mp4)` → 取 `<剧名>`
- 端原生：`AI剪-<剧名>-SYY-<YYMMDD>-<序号>.mp4` → 取 `<剧名>`
- 其余格式原样记录，`fmt` 标「未解析」

## 产物

- `data/snapshots/<YYYY-MM-DD>.json` 每日快照（同一天重跑覆盖为最新）
- `data/drama_registry.json` 剧名登记表（第一次达标即登记，持续更新峰值/累计）
- `data/剧名登记表.csv` 人可读清单，按峰值消耗降序
- 可用 `DRAMA_SPEND_STORE` 环境变量改数据目录

## 飞书回填

目标表：Wiki《漫剧分销每日剧目》→ 子表「每日端原生剧目」

- wiki `ZG5wwqZeyioegrke5WbcznVKnEe` / sheet `hoVhc2`
- base `AEyqbPw70aJgyEsTpk4cKRjYnqI` / table `tblBgTEzArMeAFQY`

每条新起量剧**新增一行**，只填 3 列：

| 列 | 值 |
|---|---|
| 剧目新增时间 | **起量日**（不是运行日），格式 `YYYY-MM-DDT00:00:00+08:00` |
| 原剧名 | 完整剧名（原样，不改写） |
| 备注 | `重新剪辑，$8.80`（`重新剪辑，$` + 起量当天消耗两位小数） |

其他列（语言、剪辑人员、是否完成剪辑、易投素材库目录、小组等）**一律不填**，不替别人做决定。

**判重**：全表搜完整剧名（归一化：去空格、小写、全角冒号转半角、弯引号转直引号），只要同剧名**任一行备注非空**就跳过——表里还有其他人在填，已有备注即视为已登记。同剧名的旧日期行（备注为空）保留不动，只新增当天行。

写入前必跑预览，确认「待新增 / 跳过」清单再 `--apply`。写完自动回读逐条核对。

## 坑（都踩过）

1. **报表只保留 7 天**，隔天不跑，中间那天消耗数据永久丢失，快照补不回来。
2. **今天的数据永远不完整**（早上 11 点全站可能才 $1），所以新起量看「今天+昨天」，再起量只认「昨天 vs 前天」。
3. 报表每天只给 **Top50**；当前每天 7~30 条，远未触顶，但爆发日要留意截断。
4. 字符串判重时 **`原剧名` 为空的记录会全命中**，必须先排除空值（表里有 55 条 12-17 的空名记录）。
5. `lark-cli` 是 npm wrapper，Windows 下用 `node <...>/node_modules/@larksuite/cli/scripts/run.js` 调用（脚本已内置探测）；`--output` 只接受相对 cwd 的路径且必须加 `--overwrite`。
6. `lark-cli` 必须 `--as user`，`--as bot` 看不到用户资源。
7. 剧名里有半角冒号（如 `Lethal Collar: The Mafia Boss's Assassin`），登记表保留原文；**本地 Windows 文件名不能带冒号**，做文件名时自行替换。

## 汇报格式

不用表格，直接文字：窗口、新起量几部（剧名+金额+起量日）、再起量几部、登记表累计多少部、飞书新增几条/跳过几条（写明跳过原因）。
