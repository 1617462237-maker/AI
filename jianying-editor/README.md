# 剪映草稿自动生成 · jianying-editor

让 AI 直接写剪映草稿：**不模拟鼠标点击，直接生成/加密剪映的草稿文件**，打开剪映就能看到一条已经铺好
时间轴、字幕、转场、BGM 的完整成片草稿，微调后一键导出。

- 作者：**飞来非曲**
- 版本：**1.0.2**
- 平台：Windows（剪映专业版 5.x ~ 11.x+）
- 许可：**CC BY-NC 4.0**（署名 + 禁止商用）

## 它能做什么

| 能力 | 说明 |
| --- | --- |
| 自动铺时间轴 | 视频/图片片段按 start/dur 顺序落位，支持音量、变速、转场 |
| 字幕导入 | 一键导入 SRT 到独立字幕轨，支持整体时间偏移 |
| 多音轨 | 解说轨 + BGM 轨分离，各自音量、淡入淡出，可用 `track` 指定轨道名 |
| 加密兼容 | 剪映 6+ 的密文草稿自动调用本机 `videoeditor.dll` 加密并往返校验 |
| 批量出片 | spec 是纯 JSON，可由脚本批量生成，一个模板出 N 条视频 |
| 跨机器自适应 | 剪映装在哪个盘、版本多少、用哪个 Python，全部自动探测 |

## 安装

### 方式一：作为本地技能使用

把整个 `jianying-editor/` 目录放到：

```
%USERPROFILE%\.workbuddy\skills\jianying-editor\
```

然后在 WorkBuddy 里说"生成剪映草稿""把这段文案和素材做成剪映草稿"即可触发。

### 方式二：安装依赖后手动调用脚本

```bash
python -m venv .venv
.venv/Scripts/python.exe -m pip install -U pip
.venv/Scripts/python.exe -m pip install "pyJianYingDraft>=0.3.0"

# 可选：解说 TTS 与音频时长检测
.venv/Scripts/python.exe -m pip install edge-tts mutagen
```

> 必须使用 **aoguai 分支**的 pyJianYingDraft（PyPI 上的 `pyJianYingDraft` 即该分支，≥0.3.0）。
> 官方原版不支持剪映 6+ 的草稿加密，生成的草稿剪映读不出来。

## 快速上手

### 1. 环境自检

```bash
.venv/Scripts/python.exe scripts/env_check.py --human
```

会打印解释器、依赖、草稿目录、剪映版本目录、本机草稿是否加密。任一项 `ok: false` 都会给出
可直接复制的修复命令。**末尾会告诉你后续该用哪个解释器**（`python.path`），照着用就行。

不想看人话版就去掉 `--human`，输出 JSON 给 AI 解析。

### 2. 写一个 spec

```json
{
  "name": "我的混剪",
  "video": [
    {"src": "D:/素材/a.mp4", "start": "0s", "dur": "4s"},
    {"src": "D:/素材/b.mp4", "start": "4s", "dur": "3s", "transition": "叠化"}
  ],
  "audio": [
    {"src": "D:/素材/解说.mp3", "start": "0s", "dur": "7s", "track": "解说"},
    {"src": "D:/素材/bgm.mp3", "start": "0s", "dur": "7s", "volume": 0.6, "track": "BGM"}
  ],
  "srt": {"path": "D:/素材/字幕.srt", "offset": 0}
}
```

完整字段见 `templates/example_spec.json` 与 `SKILL.md`。

### 3. 生成草稿

```bash
.venv/Scripts/python.exe scripts/create_draft.py --spec spec.json
```

输出 `{"ok": true, "draft_name": ..., "draft_path": ..., "encrypted": true}` 后，打开剪映即可看到
该草稿（剪映已在运行时，进入任意草稿再退出即可刷新列表）。

可选参数：`--draft-dir` 指定草稿目录，`--encrypt` 强制加密，`--no-encrypt` 强制不加密。

## 目录结构

```
jianying-editor/
├── SKILL.md                     # 技能主文件（AI 读取的工作流与踩坑）
├── README.md                    # 本文件
├── LICENSE
├── requirements.txt
├── scripts/
│   ├── env_check.py             # 环境自检（跨机器自适应）
│   └── create_draft.py          # 按 spec 生成草稿 + 自动加密
├── references/
│   └── api_notes.md             # pyJianYingDraft API 速查、转场/关键帧/模板模式
└── templates/
    └── example_spec.json        # spec 完整示例
```

目录只使用开放平台允许的三类子目录：`scripts/`（可执行脚本）、`references/`（知识资料）、
`templates/`（模板文件）。

## 环境变量（可选）

| 变量 | 作用 |
| --- | --- |
| `JY_DRAFT_ROOT` | 指定草稿根目录（剪映设置里改过草稿位置时用） |
| `WORKBUDDY_PYTHON` | 指定用哪个 Python 解释器 |

## 已知限制

1. **导出需手动**：新版剪映（6+）不支持脚本自动导出，草稿生成后在剪映里点导出。自动导出工具仅支持 6 以下。
2. **不绕过剪映本体**：加密依赖本机安装的剪映（含 `videoeditor.dll` 的版本目录）。
3. **素材必须本机存在**：spec 里的 `src` 必须指向真实文件，路径写错会生成坏草稿（脚本已做前置校验）。
4. **同名草稿会被覆盖**：`allow_replace=True`，覆盖前请确认。
5. **不做上传发布**：技能只生成草稿，禁止任何自动上传/发布行为。

## 常见问题

- **剪映里看不到新草稿？** 剪映正在运行时草稿列表是缓存的，进入任意草稿再退出，或重启剪映。
- **剪映打开草稿报损坏？** 多半是没有加密（剪映 6+ 必须密文）。用 `--encrypt` 强制加密重跑。
- **提示缺少 pyJianYingDraft？** 你用的 Python 里没装库。跑 `scripts/env_check.py`，它会给出
  该用哪个解释器、以及可复制的安装命令。
- **剪映装在 D 盘 / Program Files 能用吗？** 能，脚本会自动扫 C~J 盘与常见安装位置。
- **剪映升级到新版本要改配置吗？** 不用，版本号是现场读的，重跑一次自检即可。
- **报"截取的素材时间范围超出了素材时长"？** spec 里的 `dur` 比音频实际时长长，用
  `mutagen`/`wave` 测出真实时长后再写，或按 `min(spec值, 实际时长)` 钳制。
- **多音轨报"存在多个接受 AudioSegment 的轨道"？** 给片段加 `track` 字段指定轨道名。

## 更新日志

### 1.0.2

- **按开放平台审核规范整改结构**：`assets/` 不在官方允许目录内（只允许 `references/`、`scripts/`、
  `templates/`），已改名为 `templates/`，包内不再出现规范外目录。
- **补 `examples_zh` / `examples_en`**：开放平台详情页的「试试这样用」读这个字段，之前是空的，
  现在各 3 条。
- **references 改用 `@` 引用**：SKILL.md 里改为 `@references/api_notes.md`、`@templates/example_spec.json`，
  加载时会把内容直接注入，不再依赖模型自己去找文件。
- **沙箱复测全通**：干净目录解压后跑 14 项（加密、SRT 导入、三种错误路径、空格+中文路径、
  与真实剪映草稿字段比对），全部通过；`draft_info.json` 与剪映自建草稿同为 29 个字段、完全一致。
- 功能与生成的草稿内容无任何变更，纯结构整改。

### 1.0.1

- **修复：剪映 6+ 用户生成的草稿不加密**。原逻辑在生成草稿之后才判断是否需要加密，会读到刚写出的
  明文草稿并误判为"明文时代"，导致剪映 11.x 打不开生成的草稿；且只查 `draft_content.json`，
  漏掉 6+ 的 `draft_info.json`。现改为**生成前**按剪映主版本号（≥6）判定，并同时兼容两个主文件名。
- **环境探测跨机器自适应**：剪映安装目录不再写死 `%LOCALAPPDATA%\JianyingPro\Apps`，改为扫
  `%LOCALAPPDATA%`、`Program Files` 与 C~J 各盘；草稿目录同样多路径探测。
- **`env_check.py` 自动挑选解释器**：在多个候选 Python 中找出真正装好 `pyJianYingDraft` 且带
  加密模块的那个，输出 `python.path` 与可复制的 `fixes` 命令；新增 `--human` 人话输出。
- **触发边界收紧**：description 去掉"自动剪辑/混剪/批量出片"等泛化触发词，明确只在用户要求
  生成草稿时加载，减少无意义调用。
- 新增 `JY_DRAFT_ROOT` / `WORKBUDDY_PYTHON` 两个环境变量覆盖入口。
- 许可由 MIT 调整为 **CC BY-NC 4.0**（署名 + 禁止商用）：自用、修改、二次分发均可，禁止打包售卖。

### 1.0.0

- 首个发布版本：spec → 草稿生成、SRT 导入、多音轨、转场、剪映 6+ 自动加密。

## 许可

**CC BY-NC 4.0**（Creative Commons 署名—非商业性使用 4.0 国际）。

- **可以**：自用、修改、二次分发、放进自己的免费工作流，只要保留作者署名（飞来非曲）并注明是否改动。
- **不可以**：直接售卖本包，或把它打包进付费课程、付费社群、付费软件、代做服务里。
- 需要商用授权请单独联系作者。

完整条款见 `LICENSE`，或访问 https://creativecommons.org/licenses/by-nc/4.0/
