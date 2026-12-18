---
name: drama-title-sync
description: 用飞书《漫剧分销每日剧目》的「每日新剧剧目（海外新表格）」同步裂变导出目录的剧名。适用于用户给一个…/裂变导出目录（内含按剧分好的文件夹和「视频裂变衍生-手法-剧名-日期-SYY-序号-国内/国外.mp4」）并要求「读取飞书表更新文件名称和素材名称」「按表里的中文剧名/改名后改名」「文件夹和视频名一致」。流程：读飞书记录 → 匹配剧名 → 生成 mapping.json（默认预览）→ --apply 改名。只改名不改内容，不重编号，不覆盖。触发词：读取飞书表更新名称、按飞书剧名改名、剧名同步、素材名称更新、文件夹和视频名称一致。
agent_created: true
---

# 剧名同步（飞书表 → 裂变导出目录）

把裂变成片的文件夹名与文件名里的**剧名段**换成飞书表里的官方名称，其余段一律不动。

## 什么时候用

- 用户给 `…/裂变导出` 目录，说「读取飞书表更新文件名称和素材名称」「按表里的名称补齐/改名」「文件夹和视频名称要一样」。
- 目录结构是：`<剧名>/{国内,国外}/视频裂变衍生-<手法>-<剧名>-<日期>-SYY-<序号>-<地区>.mp4`。
- 只要改剧名段，**不要**重编号、不要重编码、不要动手法/日期/地区。

不适用：
- 同剧异名合并、序号重排 → 用 `drama-name-unifier`。
- 从零建文件夹、拷素材 → `short-drama-folders` / `short-drama-copy`。
- 出片（裂变本身）→ `video-fission-derivative`。

## 数据源

飞书知识库《漫剧分销每日剧目》里的子表 **每日新剧剧目（海外新表格）**：

- base（bitable app_token）：`AEyqbPw70aJgyEsTpk4cKRjYnqI`
- table_id：`tblhPG0s5zFKmBgS`
- 表里取三列：`中文剧名`、`改名后`、`原剧名`；另可看 `语种`、`record_id` 追溯。

读写飞书统一走 `lark-base` / `lark-sheets` skill 的 `lark-cli`，身份 `--as user`（用户个人资源，bot 会看到空表）。

## 命名规则（用户口径）

1. 新剧名段 = **`<英文 / 改名后><中文剧名>`**，英文在前、中文紧跟，中间不留空格。
2. `改名后` 有值就用它；为空则保留文件夹原有的英文段（不要硬塞 `原剧名`，除非用户点名要原名）。
3. 中文段优先 `中文剧名`；为空才用文件夹原有中文。
4. **英文太长要压短**：超过约 40 字符只留第一主句（切在 `—`、` - `、`, ` 处），中文保留全名。
   例：`They Mocked My Weight—Then I Took Back the Empire I Built for Him被嘲胖如今是亿万富翁` → `They Mocked My Weight被嘲胖如今是亿万富翁`。
5. 文件夹名与文件名里的剧名段**逐字一致**。
6. Windows 非法字符 `\ / : * ? " < > |` 一律**直接删掉**（问号不要换成全角，用户明确否过）。逗号、破折号、省略号、`'` 保留。
7. 只改剧名段。`视频裂变衍生-`、手法（如 `加速+抽帧+调色`）、`-<日期>-SYY-`、`-<序号>-`、`-国内/国外` 全部原样。
8. `国内/国外` 子文件夹结构保留。

## 流程

### 1. 看清目录

```bash
python - <<'PY'
from pathlib import Path
root = Path(r"…/裂变导出")
for d in sorted(x for x in root.iterdir() if x.is_dir()):
    fs = list(d.rglob("*.mp4"))
    print(len(fs), d.name, [c.name for c in d.iterdir() if c.is_dir()])
PY
```

先确认：日期段是什么（如 `-261217-SYY`）、每个文件夹几个视频、有没有非 mp4 文件、有没有已经按新规则改过的。

### 2. 拉飞书记录

```bash
lark-cli base +record-list --base-token 'AEyqbPw70aJgyEsTpk4cKRjYnqI' \
  --table-id 'tblhPG0s5zFKmBgS' --format ndjson \
  --output ./records.ndjson --overwrite --as user
```

`--output` 只接受 cwd 下相对路径。记录会越来越多（2026-12 时 1400+ 条），不要读进上下文，全部落盘交给脚本过滤。

### 3. 生成映射（只读）

```bash
python <skill>/scripts/build_mapping.py --records ./records.ndjson \
  --root "…/裂变导出" --date-tag -261217-SYY --out mapping.json
```

- 按中文全等 > 中文包含 > 英文命中 打分；`已匹配(高)` 可信，`已匹配(需复核)` 要人看，`未匹配` 必须手工补。
- 自动把过长的英文压到 `--en-limit`（默认 40）字符。
- 输出 `mapping.json`：`{date_tag, root, items:[{old,new,en,zh,改名后,原剧名,中文剧名,record_id,status,note}]}`。

**必须人工过一遍 mapping.json**：`old` 不能有错配，`new` 不能有重复，特殊剧（去掉 `原片-`/`-SYY`/`BS-01` 这类非剧名标记）手工确认。

### 4. 预览再执行

```bash
python <skill>/scripts/apply_mapping.py --root "…/裂变导出" --mapping mapping.json            # 预览
python <skill>/scripts/apply_mapping.py --root "…/裂变导出" --mapping mapping.json --apply    # 执行
```

- 先改文件、后改文件夹；已改过的自动跳过，可重复跑。
- 目标已存在 / 剧名段与文件夹名对不上 → 直接中止或跳过并列出，不覆盖、不猜。
- 执行完自带校验：每个文件夹内所有文件的剧名段都必须等于文件夹名。

### 5. 生成对应的汇总表（必做）

改完名一定要出一份对应的 xlsx，这是交付的一部分，别只口头汇报：

```bash
python <skill>/scripts/make_summary.py --root "…/裂变导出" --mapping mapping.json \
  --out "26MMDD裂变素材名称汇总.xlsx"
```

三个 sheet：`剧名汇总`（序号/英文·原名/中文名/语言/视频数/国内/国外/原文件夹名/匹配）、`中英文清单`、`全部视频文件`（所属剧名/文件名/手法/序号/地区）。语言取飞书「语种」，`西语` 自动转「西班牙语」。依赖 `openpyxl`，缺就装：`python -m pip install openpyxl`——**要用运行脚本的同一个解释器**（本机 PATH 的 python 与 WorkBuddy 内置 env 可能是两个，装错地方会继续报 ModuleNotFoundError）。

落点放工作区，不要塞进交付目录；生成后 `present_files` 给用户看。

### 6. 汇报

不用表格清单文件，直接在对话里说清楚：改了几个文件夹、几个视频、哪几个没动、哪些是特殊处理（缩写、去掉非剧名标记、改名后为空沿用原英文），以及汇总表路径。

## 坑

- **别拿旧表对账**：飞书表每天在增，先重新 `record-list`，不要用上次的 ndjson。
- **老剧不在「每日新剧剧目」**：查不到时先在该表搜中文/原剧名；仍没有就去同空间其他表（`老剧衍生裂变表` tbl6LZuDJ2SMw05H、`海外剪辑表格（新表）` tblNAy5IBmj0AEWj、`端原生剧目` tbl0QyKXajTK2EBJ 等）模糊搜，拿到中文名要标注来源与置信度，别当成官方。
- **`改名后` 大量为空**：这是常态，不是漏抓。为空就沿用原英文，别瞎编英文名。
- **只有印尼/西语原名的剧**：英文列可以填原名（列头本来就是「英文 / 原名」），但要在汇报里说明不是英文。
- **超长路径**：Windows MAX_PATH 260，改名后路径超 240 字符先算一遍，必要时让用户缩短剧名。
- **别重编号**：序号是投放对应关系，动一下就全乱。本 skill 只换剧名段。
- **别删「国内/国外」**：两套文件内容相同只差后缀，投放要分开用。
