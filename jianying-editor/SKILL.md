---
name: jianying-editor
display_name: 剪映草稿自动生成
display_name_en: JianYing Draft Automator
description: 直接生成并加密剪映专业版草稿文件（draft_info.json），剪映打开即可预览导出，不模拟任何界面点击。仅当用户明确要求"生成/新建剪映草稿""把文案加素材做成剪映草稿""给草稿导入字幕或换素材批量出草稿"时使用；只是聊到剪映、问剪辑技巧、要教程或要成片建议时不要加载。支持剪映 5 至 11+（含 6+ 加密草稿），自动铺时间轴、字幕、转场、背景音乐与多音轨。
description_zh: 一句话让 AI 生成剪映草稿：时间轴、字幕、转场、BGM、多音轨全自动铺好，打开剪映微调即可导出，兼容剪映 5~11+ 及 6+ 加密草稿。剪映装在哪个盘、版本多少、该用哪个 Python，全部自动探测，无需手动配路径。
description_en: Generates and encrypts JianYing Pro draft files (draft_info.json) directly, with no UI clicking, so the draft opens straight in JianYing for preview and export. Use ONLY when the user explicitly asks to generate or create a JianYing draft, turn a script plus footage into a JianYing draft, or import subtitles into / batch-regenerate drafts. Do NOT load for casual mentions of JianYing, editing-tip questions, tutorials or creative advice. Supports JianYing 5 to 11+ including encrypted drafts, laying out timeline, subtitles, transitions, BGM and multiple audio tracks automatically.
version: "1.0.2"
license: CC-BY-NC-4.0
category: productivity
author: 飞来非曲
agent_created: true
examples_zh:
  - "把 D:/素材 里的片子拼成一条 30 秒的剪映草稿，加字幕和 BGM"
  - "帮我把这段文案做成剪映草稿，一句一屏字幕"
  - "给我的剪映草稿导入这个 srt 字幕文件"
examples_en:
  - "Stitch the clips in D:/footage into a 30s JianYing draft with subtitles and BGM"
  - "Turn this script into a JianYing draft, one sentence per caption"
  - "Import this srt into my JianYing draft"
metadata:
  author: 飞来非曲
---

# 剪映草稿自动生成（jianying-editor）

核心原理：**不模拟点击界面，直接操作剪映的草稿文件**。每个草稿是
`%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft\<草稿名>` 下的一个文件夹。
**剪映 6+ 的草稿主文件是 `draft_info.json`**（旧版为 `draft_content.json`），且内容已加密。
用 Python 库 `pyJianYingDraft`（aoguai 分支）生成草稿并自动加密后，剪映首页刷新即可看到并打开
新草稿，人工微调后导出。

## 运行前必读（30 秒，缺一条就跑不通）

1. **Windows 电脑 + 本机装了剪映专业版 5.x ~ 11.x**，并且至少打开过一次（否则没有草稿目录）。
2. **一个装了 `pyJianYingDraft`（aoguai 分支，≥0.3.0）的 Python 3.8+**。官方原版不支持剪映 6+
   的草稿加密，装错版本生成的草稿剪映读不出来。
3. **素材是本机真实存在的文件**（Windows 绝对路径），路径不存在会直接报错，不会生成坏草稿。

**不需要手动配任何路径。** 剪映装在哪个盘、版本号多少、草稿目录在哪、该用哪个 Python 解释器，
全部由 `scripts/env_check.py` 现场探测（会扫 `%LOCALAPPDATA%`、`Program Files`、C~J 各盘）。

- 适用平台：Windows（依赖 `%LOCALAPPDATA%\JianyingPro` 与 `videoeditor.dll`）
- 本文中 `<SKILL_DIR>` 指本文件所在目录；`<PYTHON>` 指 `env_check.py` 输出的 `python.path`

## 环境准备（每台新机器一次）

### 1. 安装依赖（已有可用环境可跳过）

优先使用隔离 venv，避免污染系统环境：

```bash
<PYTHON> -m venv <SKILL_DIR>/.venv
<SKILL_DIR>/.venv/Scripts/python.exe -m pip install -U pip
<SKILL_DIR>/.venv/Scripts/python.exe -m pip install "pyJianYingDraft>=0.3.0"
```

装好后自查加密模块（剪映 6+ 必需）：

```bash
<SKILL_DIR>/.venv/Scripts/python.exe -c "from pyJianYingDraft.draft_crypto import encrypt_draft_file; print('crypto ok')"
```

可选（做解说/BGM 时用到）：`pip install edge-tts mutagen`。

**本机已有装好依赖的 Python（系统 Python 或别的 venv 都行）就直接复用，不必重建**——
下一步的自检会告诉你该用哪个解释器。

### 2. 环境自检

```bash
<PYTHON> <SKILL_DIR>/scripts/env_check.py --human   # 给人看
<PYTHON> <SKILL_DIR>/scripts/env_check.py           # JSON，给 AI 解析
```

输出草稿目录、剪映版本目录（含 `videoeditor.dll`）、`pyJianYingDraft` 与加密模块状态、
本机草稿是否密文（`encrypted_era`）。看两件事：

- `ok` 为 `true` 就继续；为 `false` 时按 `fixes` 里的命令修完再重跑（`fixes` 是可复制的完整命令）。
- **记下 `python.path`**，后面生成草稿必须用这个解释器。

## 跨机器适配（换电脑 / 别人安装本技能）

脚本里没有任何写死的用户名、盘符或版本号。需要覆盖时用环境变量：

| 变量 | 作用 | 什么时候用 |
| --- | --- | --- |
| `JY_DRAFT_ROOT` | 指定草稿根目录（指向 `...\com.lveditor.draft`） | 用户在剪映设置里把草稿位置改到了别的盘 |
| `WORKBUDDY_PYTHON` | 指定用哪个 Python 解释器 | 机器上有多个 Python，想固定用某一个 |

- 剪映装在非系统盘 / `Program Files` / 绿色版：都不用配，脚本会扫 C~J 盘。
- 剪映升级（如 11.5 → 11.6）：不用改任何文件，重跑 `env_check.py` 即自动取最新版本目录。
- 卸载重装导致 `videoeditor.dll` 路径变化：重跑 `env_check.py`。

## 工作流程

### 1. 编写剪辑 spec

写一个 JSON spec 文件（时间用 `"1.5s"`、`"0.5m"` 字符串，或秒数）：

```json
{
  "name": "我的混剪",
  "width": 1920, "height": 1080, "fps": 30,
  "video": [
    {"src": "D:/素材/a.mp4", "start": "0s", "dur": "4s", "volume": 1.0},
    {"src": "D:/素材/b.mp4", "start": "4s", "dur": "3s", "transition": "叠化"}
  ],
  "audio": [
    {"src": "D:/素材/bgm.mp3", "start": "0s", "dur": "7s", "volume": 0.6, "fade_in": "1s", "fade_out": "2s"}
  ],
  "text": [
    {"text": "标题文字", "start": "0s", "dur": "2.5s", "font_size": 10}
  ],
  "srt": {"path": "D:/素材/字幕.srt", "offset": 0}
}
```

字段说明：

| 字段 | 说明 |
| --- | --- |
| `name` | 草稿名（同名会覆盖，覆盖前先提醒用户） |
| `width`/`height`/`fps` | 画布，默认 1920x1080 / 30fps |
| `video[]` | `src` 必填；`start`/`dur`；可选 `volume`、`speed`、`transition`（转场名）、`track`（轨道名） |
| `audio[]` | 同上，另支持 `fade_in`/`fade_out` |
| `text[]` | `text`/`start`/`dur`，可选 `font_size`、`color`（0~1 的 RGB 三元组）、`track` |
| `srt` | `path` 指向 SRT 文件，`offset` 为整体时间偏移（秒），`track` 为字幕轨名 |

完整示例见 @templates/example_spec.json。

### 2. 生成草稿

```bash
<PYTHON> <SKILL_DIR>/scripts/create_draft.py --spec spec.json
```

脚本会：创建草稿 → 按顺序铺视频主轨/音频轨/文本轨 → 导入 SRT 字幕 → 保存 → **自动判定并应用加密**
（按剪映主版本号 ≥ 6 判定为加密时代，调用本机 `videoeditor.dll` 加密并做往返校验）。

成功后 stdout 输出 JSON：`{"ok": true, "draft_name": ..., "draft_path": ..., "encrypted": ...}`。
随后告知用户："草稿已生成，打开剪映即可看到《草稿名》，微调后导出"。

可用参数：

| 参数 | 用途 |
| --- | --- |
| `--draft-dir <路径>` | 覆盖草稿根目录（默认自动探测） |
| `--encrypt` | 强制加密（剪映版本号读不出、又需要密文草稿时兜底） |
| `--no-encrypt` | 强制不加密（剪映 5.x 及以下） |

### 3. 生成前的策划要点（AI 负责的部分）

- **时间轴计算**：文案按句切分估算每条字幕时长（约 0.25~0.35 秒/字），素材片段时长与之对齐，
  全部换算成毫秒口径的字符串。
- **素材匹配**：扫描用户给的素材目录，按文件名/内容关键词匹配文案；缺素材时用 ImageGen 生成
  占位图作为图片片段素材。
- **转场**：`transition` 可选值见 @references/api_notes.md；不加也行，剪映打开后手动加。
- **先小后大**：首次给某用户/某类任务出片，先用 1 个素材 + 1 句字幕的最小 spec 试跑成功，
  再上完整工程。

## 硬性约束与坑（必须遵守）

1. **素材路径必须是本机真实存在的文件**，且为 Windows 绝对路径；不存在的路径会生成坏草稿
   （`create_draft.py` 会在生成前校验并直接报错退出）。
2. **剪映正在运行时**，新草稿可能不会立即出现在列表——生成成功后让用户"进入任意草稿再退出"
   或重启剪映刷新。
3. **草稿名重复**默认报错；脚本用 `allow_replace=True` 覆盖同名草稿（会丢旧草稿，需先提醒用户）。
4. **加密依赖本机剪映**：加密调用剪映版本目录下的 `videoeditor.dll`（位置现场探测，
   可能在 `%LOCALAPPDATA%`、`Program Files` 或其它盘）；卸载剪映或目录变化后需重跑 `env_check.py`。
5. **不要手工编辑加密后的 `draft_info.json` / `draft_content.json`**；改内容走"重新生成草稿"。
6. **导出必须由用户在剪映中手动完成**（或 `jianying_controller` 自动导出，仅支持剪映 6 以下，
   新版勿用）。
7. 平台规则：禁止任何自动上传/发布行为。

## 实战踩坑补充（剪映 11.x + aoguai 分支 0.3.0 实测）

1. **时间必须传字符串**（如 `"42.5s"`）：`trange()` 收到 float 会把它当作**微秒整数**截断
   （`42.5` → 42µs、`8.5s` → 8µs），导致片段边界错位、莫名 SegmentOverlap。字符串 `"42.5s"`
   才会精确解析成 42500000µs。spec 里所有 start/dur 一律写 `"X.Xs"` 字符串。
2. **多条音频轨必须指定轨道名**：`append_track(TrackSpec(TrackType.audio, name="解说"))` 建多条
   音频轨后，`add_segment(asg, track="解说")` 必须带 track 名，否则报
   "存在多个接受 AudioSegment 的轨道"。
3. **音频截取范围不能超过素材实际时长**：spec 里给的 dur 若比 mp3/wav 实际时长长哪怕 0.1s
   都会报 `截取的素材时间范围超出了素材时长`。生成音频后先用 mutagen/wave 测实际时长，
   dur 用 `min(spec值, 实际时长)` 钳制。
4. **解说 + BGM 双轨方案**：解说 TTS（edge-tts，`zh-CN-YunjianNeural`，rate +12%）铺"解说"轨，
   合成鼓点 BGM（numpy 直出 wav，120BPM、kick 每拍/clap 2-4 拍/hat 反拍+低音线，音量 0.28
   带淡入淡出）铺"BGM"轨；图片片段时长 = TTS 时长 + 0.7s 间隙向上取整到 0.5s，即可实现
   120BPM 卡点对齐。
5. **SAPI TTS 在受控环境不可用**（Add-Type 被拦），改用 `pip install edge-tts`，
   `asyncio.run(edge_tts.Communicate(text, voice, rate=...).save(path))` 即可，中文效果自然。
6. **加密偶发时序失败**：草稿刚保存时主文件可能尚未落盘，脚本已内置轮询等待；若仍报文件不存在，
   重跑一次生成即可。
7. **加密判定必须在生成之前**：`create_draft.py` 先按剪映主版本号决定是否加密，再创建草稿。
   若颠倒顺序，会把刚写出的明文草稿当成"本机是明文时代"的证据，导致剪映 6+ 打不开草稿。

## 更多 API（转场枚举、文字样式、关键帧、模板模式等）

需要高级功能（文字花字/气泡、关键帧动画、贴纸、特效、模板复用）时，
读取 @references/api_notes.md，内含 pyJianYingDraft 常用 API 与写法示例。

## 权限与隐私说明

- **读取**：剪映安装目录（仅版本号与 `videoeditor.dll` 是否存在）、草稿目录（列表与主文件首字节）、
  spec 里声明的素材文件（仅校验是否存在，不读取内容）。
- **写入**：只在剪映草稿目录下创建或覆盖**本技能命名**的草稿文件夹，不改动用户已有草稿。
- **联网**：技能本身不联网；仅在缺依赖时由用户手动执行 `pip install`。
- **不收集**：不读取、不记录、不外传任何素材内容与用户路径信息。
