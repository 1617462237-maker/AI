---
name: ejcop-asset-upload
description: 把本地短剧视频上传到易投（adinte.ejcop.com）素材库的指定目录，按用户给的映射表归位到「剧名/国内|国外」子目录，上传后逐剧核验文件数量并补传缺失项。当用户提到上传素材到易投、漫剧素材库、成材明星组、adinte.ejcop.com、把视频传到网站时使用。
agent_created: true
---

# 易投素材库上传

把本地视频批量上传到 `https://adinte.ejcop.com/asset/drive`，落到用户指定的目录，上传后核验，报告成功/缺失。

## 何时使用

- 用户说「上传素材」「传到易投/漫剧素材库」「传到成材明星组」
- 用户给一个本地文件夹 + 一张「本地剧名 → 网站目录」映射表

## 铁律（不可绕过）

1. **只动用户本次明确给出的文件。** 网站写操作（上传、移动、回收）的目标必须是用户指定的路径，或用文件名关键字精确筛出的文件。绝不按目录全选、绝不操作他人素材、绝不重命名或删除原有内容。
2. **先解析路径，再动手。** 目标目录不存在就停下报告，不自动新建、不猜目录名。
3. **移动/回收前必须核对数量。** 筛出的文件数与预期不符时跳过该剧，只报告不动手。
4. **上传面板路径必须校验。** 面板内显示的「上传到 …」不等于目标路径时，禁止注入文件。
5. 传错位置只允许「移动」回正确目录，不删除。

## 前置条件
1. 浏览器控制服务在跑：
   `python <browser_agent.py> serve --port 8753 --browser chromium --headless false`
2. 浏览器已用持久化 profile 启动并登录：
   `launch {"browser":"chromium","headless":false,"profile":"C:/Users/HP/.browser_profiles/adinte"}`
3. 打开素材库：`goto {"url":"https://adinte.ejcop.com/asset/drive","wait":"domcontentloaded"}`
4. `browser_agent.py` 必须支持 `upload_files` 方法（点击按钮并注入本地文件）。若 `call upload_files` 报 unknown method，按 `references/browser-agent-patch.md` 补上。

登录态排障顺序（2026-12-17 补，2026-12-18 加一条）：`logged_in=false` 先别急着叫人登录——① 若页面停在别的域名（`ec.adsl.cn`、`/tiktok/report/dashboard`、`/login`），**再 `goto` 一次素材库**，launch 后第一次跳转常是过渡页，第二次才落位，别急着判掉登录；② 仍判未登录就用 `call close` 关掉浏览器、再 `launch` 同一 profile，cookie 会重新加载，多数情况可恢复；③ 只有 cookie 里确实没有 `International-Admin-Token` 时才让用户在那个浏览器窗口手动登录一次，不索取也不代填账号密码。

## 输入

每次需要用户提供两样东西：

**1. 本地路径**：待上传文件所在文件夹（可含多个剧子文件夹）。

**2. 映射表**（每次由用户给出，不自动猜本地剧名与网站目录的对应关系）：

```json
[
  {"local": "C:/苏月圆/0海外/小独家/12.08/00导出/她知道答案",
   "target": "/海外漫剧/成材明星组/261208/二轮剧6部/她知道答案/国外"}
]
```

- `local`：单个文件或文件夹（文件夹取其中的 `--ext` 文件）
- `target`：网站上的完整绝对路径，以 `/` 开头，且必须已存在
- 用户未特别指定时，目标默认是 `<剧目录>/国外`

## 执行流程

先检查会话：

```bash
python scripts/ejcop.py session
```

`logged_in` 与 `tree` 都为 true 才继续。

### 第 0 步 建目录（仅在用户要求新建时）

用户给一批剧名、要求建「剧名/国内|国外」结构时，先把剧名写成 JSON 数组文件，再一次批量建完：

```bash
python scripts/ejcop.py mkdramas --parent "/海外漫剧/成材明星组/261210/月圆" --names names.json
# 先预演，不写入
python scripts/ejcop.py mkdramas --parent "..." --names names.json --dry-run
```

**查重规则（默认开启，重复的跳过）**：两级判定——① 目录全名完全一致；② 把目录名里所有中文抽出来拼成键，中文相同即视为同一剧。因此**中英顺序、短横分隔符、外文前缀写法不同都能认出重复**，例如 `我的身份被揭穿-Si Bos yang Diejek` 与 `我的身份被揭穿Si Bos yang Diejek` 判为同一剧；`Kembali Setelah 20 Tahun超级千金回归豪门` 与 `Totally Different Prefix超级千金回归豪门` 也判为同一剧。输出里 `matched_by` 为 `exact` 或 `cn`，`skipped` 数量即跳过的重复项。

跳过不等于什么都不做：已存在的剧目录仍会补齐缺失的 `国内`/`国外` 子目录，已存在的子目录标记 `exists` 不重复创建。格式不同但中文相同的目录一律跳过，**不新建、不改名**。

单建一层目录用 `mkdir --parent <路径|ID> --name <名称>`。建完必须 `ls --dirs-only` 复核：剧目录数、每剧是否恰好含 `国内`/`国外`。建目录属于写操作，只在用户明确指定的父目录下进行，不新建、不改动其他目录。

**剧目录命名规则（2026-12-15 用户改定，以此为准）**：`中文名+外文名` 直接拼接，不加分隔符。例：`我的身份被揭穿Si Bos yang Diejek`、`不和睦的年夜饭Usai Makan Malam, Aku Cerai`。此前「外文名+中文名」的规则作废，不再重排。用户给两列时，按 `中文 + 外文` 原样拼接。

若目标父目录下已有「中文-外文」带短横的同类目录（如 `新剧/261215` 下），视为同一部剧、直接跳过，不要新建也不要改名。用户原话：「如果发现有相同的文件，就不需要建立文件夹」——「相同」按中文剧名判断，不按完整字符串判断。

**外文名过长必须缩短**（2026-12-11 用户要求）：只保留前半句核心，砍掉逗号/破折号之后的剧情补充，破折号本身一并去掉。示例：`Abandoned at 280 Pounds, She Came Back and Made Her Mother Beg` → `Abandoned at 280 Pounds`。没有分隔符的长句按语义取前半段，保留最抓人的钩子。

已建好的目录要改英文名，用 `renamedramas` 按旧名精确匹配批量改（旧名必须与网站当前名称完全一致）：

```bash
python scripts/ejcop.py renamedramas --parent "/海外漫剧/成材明星组/261211" --map rename.json
```

`rename.json` 是 `{"旧名":"新名"}` 的映射。单条改动用 `rename --id <userFileId> --name <新名>`。改完必须重新 `ls --dirs-only` 复核名字和子目录。

### 第 1 步 逐个解析目标目录

先 `ls <父目录> --dirs-only` 把同级目录列出来，再做模糊比对：站上目录常和本地剧名中英顺序颠倒（本地 `The Knife...这位厨师惊艳全场` ↔ 站上 `这位厨师惊艳全场The Knife...`），也可能英文名多个逗号/单词（`Stop Pretending, You Slut, the Boy Is Mine`）。中文核心词或英文核心词任一命中即可认定，两边都对不上就问用户，**不要新建目录、不要猜**。

```bash
python scripts/ejcop.py dirid "/海外漫剧/成材明星组/261208/二轮剧6部/她知道答案/国外"
```

返回 `{"ok": true, "id": "129876", ...}`。任何一条 `not found` 就跳过该条，最后统一报告，不要替换成近似目录。

### 第 2 步 上传

```bash
python scripts/ejcop.py upload \
  --target "/海外漫剧/成材明星组/261208/二轮剧6部/她知道答案/国外" \
  --local "C:/苏月圆/0海外/小独家/12.08/00导出/她知道答案"
```

脚本内部顺序：切目录 → 打开上传面板 → 校验面板路径 → 注入文件 → **点「开始上传」** → 轮询队列清零。
`state.q`、`state.u` 都为 0 表示队列走完；`state.f` 大于 0 表示有失败，需要补传。

新版面板（2026-12 之后）选完文件**不会自动开始**，必须点面板里的「开始上传」；脚本已处理。
上传是否成功**以 `verify` 为准**：小文件可能几秒传完，队列计数看漏了不代表失败。

一次只跑一个剧，不要并发（同一浏览器会话不能并行操作）。

### 第 3 步 核验

```bash
python scripts/ejcop.py verify \
  --target "/海外漫剧/成材明星组/261208/二轮剧6部/她知道答案/国外" \
  --local "C:/苏月圆/0海外/小独家/12.08/00导出/她知道答案"
```

输出 `missing_count` 与 `missing` 列表。退出码 3 表示有缺失。

### 第 4 步 补传缺失

对 `missing` 里的文件重新走第 2 步（`--local` 直接给单个文件路径）。网站对含括号的文件名（如 `...-10(1)-...`）可能过滤，补传两轮仍缺时如实报告，不伪造成功。

### 第 5 步 纠错（仅在确认传错目录时）

先按精确条件筛出文件 ID，再移动：

```bash
python scripts/ejcop.py ls "<错放的目录路径>" --files-only
python scripts/ejcop.py move \
  --target "/海外漫剧/成材明星组/261208/二轮剧6部/她知道答案/国外" \
  --ids "123456,123457"
```

筛选条件必须同时满足：文件名含本批次关键字、扩展名为目标格式、非文件夹、（必要时）上传时间为当天。
移动前打印待移动清单与数量，与预期一致才执行。

## 汇报格式

不用表格、不生成清单文件，直接在对话里给文字结果：

- 每剧一行：剧名 → 目标路径 → 上传数量 / 核验结果（missing=0 或缺失文件名）
- 失败或跳过项单列并说明原因
- 结尾说明「网站其他素材未触碰」

## 已知坑

- **Git Bash 会改写 `/` 开头的参数**（变成 `.../PortableGit/海外漫剧/...`）。脚本已内置还原逻辑，但传参时最好加 `MSYS_NO_PATHCONV=1`：
  `MSYS_NO_PATHCONV=1 python scripts/ejcop.py dirid "/海外漫剧/..."`
- 列表接口 `pageSize=200` 会返回 500，固定用 `pageSize=100` 并翻页。
- 文件名不含扩展名，扩展名在 `extendName` 字段；核验时按「去扩展名」比对。
- 路径跳转是异步的，必须等 2.5 秒后再检测目标路径，否则误判失败；新版页面路径在 `.drive-main-head` 面包屑里，面板文案是「保存到」不是「上传到」。
- 上传对话框不关会残留并串路径，每轮开始前先关闭；页面刷新后残留面板会显示「本页未持有原文件」，这类僵死任务会让队列永远显示「上传中」，必须刷新页面清掉，否则脚本一直等。
- 判断面板是否可见别用 `offsetParent`（fixed 定位恒为 null），用 `getClientRects().length`。
- 目录 ID 字段是 `userFileId`（不是 `id`）。
- 鉴权：cookies 里的 `International-Admin-Token`，同时作为请求头发送同名头和 `Authorization: Bearer <token>`。
- 服务进程会被清理；`session` 报连不上时先重启 serve，再 launch 恢复登录态（profile 已存）。
- 含括号的文件名（`...-10(1)-...`）可能被网站过滤，补传两轮仍缺就如实上报。

## 命令速查

| 命令 | 作用 |
|---|---|
| `ejcop.py session` | 检查服务与登录态 |
| `ejcop.py dirid <path>` | 路径 → 目录 ID |
| `ejcop.py ls <path\|id>` | 列目录（`--dirs-only` / `--files-only`） |
| `ejcop.py upload --target --local` | 上传并等队列完成 |
| `ejcop.py verify --target --local` | 核验缺失 |
| `ejcop.py move --target --ids` | 批量移动指定 ID |
| `ejcop.py mkdir --parent --name` | 新建一层目录 |
| `ejcop.py mkdramas --parent --names` | 批量建「剧/国内·国外」目录树 |
| `ejcop.py rename --id --name` | 重命名单个文件/目录 |
| `ejcop.py renamedramas --parent --map` | 按「旧名→新名」映射批量重命名 |
