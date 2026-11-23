# 短剧分镜脚本 · 使用说明

> WorkBuddy 开放平台技能包 ｜ 技能标识 `short-drama-storyboard` ｜ 展示名「短剧分镜脚本」
> 知识库时效锚点：2026-09（核验日期 2026-09-19）
> 本说明可随时导出为 PDF / Word / HTML 等主流格式。

## 一、这个技能解决什么

把剧本、场次大纲或一句话需求，变成**剧组各工种能直接开机的分镜表**。

| 用户的真问题 | 本技能的解法 |
| --- | --- |
| 不知道分镜表该有哪些栏位 | 21 字段标准表头，一次成表 |
| 写出来摄影看不懂、美术要返工 | 每个字段都有可执行口径（动作给幅度速度、光线给四要素、道具联动道具单） |
| 交付后开拍才发现拍不了 | 可拍摄性门禁：五问 + 一镜一义 + 场地相容 + 连续性 + 风险登记 |
| 剪辑接不上、时长对不齐 | 时长三因子模型 + 剪辑对齐表 + 可切点与素材余量声明 |
| 竖屏短剧节奏不对 | 前 3 秒钩子律、单镜时长分布、卡点信息断点专项核查 |
| 一份表要给五拨人看 | 五工种视图：镜号与时长严格一致，只增删栏位 |

## 二、包结构（zip root 直铺，解压即用）

```
SKILL.md               技能主文件（frontmatter 七件套 + 九阶段工作流）
README.md              本说明
references/            30 件知识库（时效锚点 2026-09）
scripts/               26 个零依赖脚本（全部支持 --self-test）
templates/             12 套交付模板
assets/                知识卡（速查摘要）
```

## 三、三种典型用法

### 用法 1：给一份剧本，要完整分镜表
1. `python scripts/shotlist_builder.py --input 剧本.txt --out 分镜骨架.md`
2. 按 `references/01-shotlist-spec-and-fields.md` 逐镜落笔
3. `python scripts/duration_estimator.py --input 分镜脚本.md --table`
4. `python scripts/shotlist_score.py --input 分镜脚本.md --detail`
5. `python scripts/shootability_gate.py --input 分镜脚本.md`
6. `python scripts/compliance_gate.py --input 分镜脚本.md`

### 用法 2：已有的分镜表要体检与改法
```
python scripts/shotlist_score.py --input 分镜脚本.md --detail    # 128 维得分与失分维度
python scripts/shotlist_diagnosis.py --input 分镜脚本.md --out 诊断报告.md
```
诊断报告含「定位 / 问题 / 改法 / 成本」四要素清单与可直接投喂大模型的自动优化提示词。

### 用法 3：一份底表派生出各工种文档
```
python scripts/crew_variants.py --input 分镜脚本.md --out 视图目录
python scripts/platform_adapter.py --platform 红果 --input 分镜脚本.md
```
再按 `templates/05-美术道具单模板.md`、`06-剪辑对齐表模板.md`、`08-拍摄通告单模板.md` 派生现场文档。

## 四、门禁与验收

| 门禁 | 判据 | 不通过的处理 |
| --- | --- | --- |
| 176 维评分门禁 | 469 分制，门禁线 92%（431.48 分） | 走诊断器只修 P0/P1 后重评；三次不过回炉 |
| 可拍摄性门禁 | 结论须为 PASS（WARN 可接受但需说明） | 按 [PLAN] 建议替换不可执行镜 |
| 合规门禁 | 红线零命中 + 标识齐备，无硬失败项 | 补标识、脱敏、删违规内容后重跑 |

包内自检：

```
python scripts/self_test.py          # 25 个脚本自检（汇总脚本自身不入子进程）
python scripts/e2e_acceptance.py     # 端到端 20 项验收
python scripts/shotlist_score.py --align-doc   # 评分维度表与文档双向对齐
python scripts/library_index.py --verify       # 知识件数量与时效体检
```

## 五、上传开放平台

1. 登录 **open.workbuddy.cn** → 技能 → 上传技能包（上传 `short-drama-storyboard.zip`）
2. 等待解析确认（本包为 root 直铺：`SKILL.md` / `README.md` 在 zip 根，`references` / `scripts` / `templates` / `assets` 为根下一级）
3. 表单类目建议勾选 **工具 > 办公**；本技能属 AI 文本生成类，**建议加选「深度生成 > AI创作」**（该子类目仅对企业开发者开放，个人主体须先完成企业认证）
4. 提交审核（实操口径约 7 个工作日）→ 发布 → 按下载量 / 更新频率 / 评价三因子运营

> 若平台报「解析失败：未找到 SKILL.md」——请使用本交付包原样上传（包内无包裹目录）。
> 若平台报「检测到路径穿越」——本包已在打包期前置拦截，原样上传即可。
> 若被驳回「类目不符」——按第 3 步勾选类目，并把 `version` 递增后重传（平台拒收同版本重传）。

## 六、本地安装位置

- 技能安装目录：`C:\Users\Administrator\.workbuddy\skills\short-drama-storyboard\`
- 安装后在 WorkBuddy 客户端「我的技能」中可见；**需重启客户端生效**。
- 本地安装（自己用，免审核）与开放平台上架（全网可用，需审核）是两件事。

## 七、时效与自动进化

- 知识库时效锚点 **2026-09**；政策与平台参数以当期公告为准。
- 每月 1 号 00:00–01:00 执行 `python scripts/monthly_evolution.py --check`：
  审计 → 联网核验（T1 平台规格每月、T2 时长与门禁每季、T3 手法清单每半年）→ 更新锚点 → 追加 changelog → 复验 → bump 版本重新打包。
- 记录型文件 `references/21-changelog.md` 不参与滞后判定。

## 八、合规声明

- 本技能不联网亦可完整交付；脚本零第三方依赖，仅用标准库。
- 不生成违法、侵权、恶意内容；不内置任何密钥或第三方服务依赖。
- 产出分镜脚本属 AI 辅助生成内容，交付物内置显式 AI 标识话术与隐式 `AIGC` 元数据声明，
  并附十一类红线自检、原创与授权自检、真实机构脱敏与分类备案口径提示。
- 政策依据：《互联网信息服务深度合成管理规定》《人工智能生成合成内容标识办法》
  （2025-09-01 施行）及配套强制性国标；落地前请以官方当期公告复核。
