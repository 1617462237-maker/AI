---
name: video-fission-derivative
description: 视频裂变衍生（唯一正式版 v2.11）一条龙。当用户要把一条或多条视频批量裂变成多个差异化副本，并按剧名自动归入文件夹时使用。默认 8 种手法随机组合（画面锐化、缩放画面、视频加速、随机抽帧、掐头去尾、智能调色、噪点注入、音频重构），另有可选的「开头钩子」需显式点名（会改时长）；覆盖像素、时序、颜色、音频、结构五个层面，调色幅度按原片 ±10% 封顶，不含动感扫光。成片尺寸固定 720x1280、SAR=1:1，不跟源片尺寸走。命名格式为「类型-手法-剧名-日期-缩写-序号」（例：视频裂变衍生-加速+抽帧-Stop Pretending停止伪装，这个男人是我的-261214-SYY-19.mp4），剧名里的空格就是空格（下划线一律还原，不用符号替代），裂变后按剧名建文件夹整理。整理环节不备份，支持断点续跑。并内置本地语种识别（whisper.cpp 离线转写），可把成片按印尼语/泰语/英语/西班牙语等语种自动分进子文件夹，不联网不上传。触发词：视频裂变衍生、裂变N条、批量生成不同版本、按剧名整理视频、去重伪原创视频、一鱼多吃、按语种分类、分语种归档、这是什么语种、语言分类。
agent_created: true
---

# 视频裂变衍生

把源视频批量裂变成多个差异化副本，并按剧名自动整理进子文件夹。
一条命令完成两步：裂变 → 整理。核心是每份副本的像素/时序指纹不同而观感正常、音画同步。

## 本版定位

这是唯一正式版 **v2.11（2026-12-14 定版）**。旧版（v1 七手法含调色、v2.0 六手法含动感扫光、v2.1 命名带下划线、v2.2 无音频层、v2.3 无语言层、v2.4 文件名不带手法、v2.5 尺寸不统一、v2.6 批内手法可能撞车、v2.8 短暂试过英文缩写、v2.9 无内置归并、v2.10 旧段序命名、前身 video-random-fission）都已淘汰，不要再找它们。

v2.4 相对 v2.3 只加了一件事：**本地语种识别与归档**。用 Vibe 自带的 `vibe-server.exe`（whisper.cpp 内核，`%LOCALAPPDATA%\vibe\`）把成片音轨转写成文字，再判语种，自动分进「印尼语 / 泰语 / 英语 / 西班牙语 …」子文件夹。识别全程本地，不联网、不调 API。详见 `references/language-detection.md`。

v2.5 相对 v2.4 改的是命名：**文件名里带上本条实际用的裂变手法**（当时是中文短名 `锐化+缩放`），投放时不用翻清单就能区分每条用了什么。旧批次可用 `scripts/tag_existing_names.py` 按清单批量补名。

v2.6 相对 v2.5 修的是尺寸：**所有成片硬性 720x1280、SAR=1:1**。之前 1080x1920 的源片裂变后还是 1080x1920，zoom 的 scale+crop 又会写出 993:992 这类补偿性 SAR，播放器实际显示尺寸不对。现在滤镜链在 trim 之后先做一次尺寸归一，链尾再锁一次 SAR。

v2.7 相对 v2.6 修的是**批内手法多样性**：以前每条独立随机抽手法，60 条里只能凑出 51 种、最多一组撞 3 次；现在改为**整批先枚举全部组合再打乱轮发**（8 手法、每条 2~3 种时组合池 84 种），同一批内组合不重复，且每条至少 2 种手法。批内条数超过组合池才会循环复用，脚本会打印提示。

v2.9 定的是**手法段写法**：用**中文短名、`+` 连接**，例 `剧名-261214-视频裂变衍生-SYY-锐化+缩放+调色-01.mp4`。v2.8 曾把这段改成英文单字母缩写（SZC 之类），用户明确否掉，不要再用；旧缩写批次用 `scripts/rename_effect_cn.py <目录> --apply` 换回中文（默认只预览，会同步清单）。

v2.10 相对 v2.9 的变化：**把剧名归并收进本 skill 内部**。原 `drama-name-unifier` 的 `drama_unifier.py` 复制为 `scripts/unify_drama.py`，pipeline 加 `--unify` / `--unify-plan`，裂变整理完自动做同剧异名合并 + 双语短名 + 01..N 重编号 + 清单同步 + check。`drama-name-unifier` skill 保留，用于单独对已有目录做归并（两处规则必须一致，改一处要同步另一处）。

v2.11 相对 v2.10 改的是**文件名段序**（2026-12-14 用户定版）：
`类型-手法-剧名-日期-缩写-序号.mp4`，例 `视频裂变衍生-加速+抽帧+音频重构-Stop Pretending停止伪装，这个男人是我的-261214-SYY-19.mp4`。
- `--variant-tag "视频裂变衍生-SYY"` 按第一个 `-` 拆开：`类型` 放最前、`缩写` 放日期后
- 段序变更影响三处解析，已同步：`naming.py` 的 `build_stem/parse_stem`（唯一实现，新旧格式都认）、
  `organize_by_drama.py`、`unify_drama.py`；`extract_drama` 也能识别新格式的自家成片
- 旧格式（剧名-日期-标识-手法-序号）只在解析里兼容，新生成一律走新格式
- 旧辅助脚本 `rename_effect_cn.py` / `tag_existing_names.py` 已加保护，遇到新格式跳过不动

v2.3 相对 v2.2 补上了音频层与噪声层（用户 2026-12-11 要求"把网上查到的其余手法全部并进来"）：
- 默认 8 种手法：画面锐化 / 缩放画面 / 视频加速 / 随机抽帧 / 掐头去尾 / 智能调色 / **噪点注入** / **音频重构**。
- 可选手法 1 种：**开头钩子（hook）**，会改变时长与叙事顺序，默认不启用，只有 `--effects` 显式点名才参与。
- **动感扫光（sweep）已彻底移除**：代码、参数、文档全部删除，`--effects sweep` 会报未知手法。不要再加回来，除非用户明确要求。
- 智能调色（color）是默认手法之一，**成品**亮度变化硬限原片 ±10%：脚本先探测原片**全片逐帧**平均亮度（不能用前几十帧，片头黑场会让基准偏 30%），再按 eq 公式估算 gamma/contrast/brightness 的复合偏移，调色自身预算 7%（缩放/裁剪/掐头去尾本身带来 ±2.3% 内容亮度变化，留 3% 余量）。超预算就收缩 brightness，gamma+contrast 自己也超就拉回中性。contrast 0.93~1.07、saturation 0.90~1.10、gamma 0.95~1.05。
- 噪点注入（noise）实测强度：alls=10 时 PSNR 44.6dB（视觉无损），alls=18 时 38.8dB 开始可见颗粒。三档压在 6~16，即 PSNR 稳定在 40dB 以上——只扰动像素指纹，不牺牲画质。
- 音频重构（audio_remix）四段串联：EQ 低频与中高频**反向**增益（改频谱包络不改响度）、20~48ms 极短混响、变调不变速（`asetrate` + `aresample` + `atempo` 反向补偿，±0.3%~1.5% 约 5~26 音分）、叠 pink 底噪（-44~-49dBFS），末尾接软限幅防削波。实测响度变化 ≤0.5dB、峰值未破 0dB。无音轨素材自动跳过该手法，不占名额。
- 缩放（zoom）有 35% 概率走非对称：X/Y 各自偏 1.5%，让 pHash 的网格重采样错位；肉眼只看到轻微拉伸。
- 不点名 `--effects` 时，8 种手法每条抽 2~3 种（**每条至少 2 种**）。用户如需排除某手法，把要用的写进 `--effects`。
- **同一批里不允许所有成片用同一套手法**（用户 2026-12-11 定）：脚本会先枚举 `C(n,2)+C(n,3)…` 的全部组合、打乱成分配表，再按顺序分给每个变体，批内组合不重复（8 手法 max3 = 84 种，够 84 条以内全不重样）。条数超过组合池才循环复用，运行时会打印「本次 N 条 > 可用组合 M 种」的提示。
  验收方式：读 `fission_manifest.json`，`effects` 不同组合数应等于条数（或等于组合池上限）

## 何时使用

- 用户要把一条/一批视频生成 N 个"不一样"的版本，并要按剧名归档
- 用户提到视频裂变衍生、裂变 N 条、去重、伪原创、矩阵差异化
- 用户要求按剧名建文件夹整理裂变成品

## 前置检查

1. 确认 `ffmpeg` 和 `ffprobe` 可用（`ffmpeg -version`）。不可用则提示用户安装，不要自行安装系统软件。
2. 要做**语种归档**时，确认 `%LOCALAPPDATA%\vibe\vibe-server.exe` 和 `ggml-*.bin` 模型在位
   （模型默认在 `C://Users//<你>//whispercpp//`，脚本自动找；缺模型会给出 `vibe-server pull` 的补法）。
3. 手法所需滤镜：`unsharp scale crop setpts atempo select trim atrim eq noise
   equalizer aecho anoisesrc asetrate aresample amix alimiter`（ffmpeg ≥5.1，
   因为 `amix` 需要 `normalize=0`；本机 9.0.2 已满足）。

## 标准工作流

### 第 1 步：确认参数

向用户确认（能从上下文推断的不要重复问）：
- 源视频路径（文件或目录）
- 每条裂变几条（默认 5）
- 日期段 `--date-tag`（如 261209）和衍生标识 `--variant-tag`（默认"视频裂变衍生-SYY"）
- 输出目录
- 是否需要固定种子 `--seed`、指定手法 `--effects`、强度 `--strength`

### 第 2 步：一条龙执行

```bash
python <skill目录>/scripts/pipeline.py <源目录或文件> -o <导出目录> -n 5 \
  --date-tag 261209 --variant-tag "视频裂变衍生-SYY" --jobs 4
```

pipeline 依次做三件事（第三步可选）：
1. 调用 `video_fission.py`：按每条素材实际剧名命名（`类型-手法-剧名-日期-缩写-序号.mp4`），
   同一剧名的多条素材编号连续累加（如 Saya 3 条 → 01..15），避免重名覆盖。
2. 调用 `organize_by_drama.py`：按剧名建子文件夹，分批（每批 10 个）移动并逐批核验。
   移动后会把 `fission_manifest.json` 里的 `output` 路径改写进 `剧名/` 子文件夹
   （`apply_moves`），清单与实际文件始终对得上。
3. **剧名归并（加 `--unify` 才跑，2026-12-14 内置）**：调用 `unify_drama.py`，
   scan → 自动 apply → check。合并规则与 skill `drama-name-unifier` 完全一致：
   同剧异名并成一个文件夹、统一中英双语短名、按 01..N 重编号、手法段原样保留、同步清单。
   只自动执行**高置信组**（中文段完全相同、或短名 ≥6 字且被包含）；
   纯中文 vs 纯英文这种字面判不了的，留在 `drama_plan_<导出目录名>.json` 等人工确认，
   确认后加 `--unify-plan <plan.json>` 重跑即可。

```bash
# 一次性全自动（推荐）
python <skill目录>/scripts/pipeline.py <源目录> -o <导出目录> -n 5   --date-tag 261214 --variant-tag "视频裂变衍生-SYY" --jobs 4 --skip-existing --unify
```

归并器 `scripts/unify_drama.py` 从 `drama-name-unifier` 并入，也可单独用：
`scan <目录>` / `apply <目录> --plan <计划> [--apply]` / `check <目录>`。

**命名规范（用户 2026-12-10 定）**：视频文件名和文件夹名里，该是空格的地方就用空格，
不用下划线或任何符号替代。`naming.py` 是唯一实现，规则：
- 源文件名里的 `_` 一律还原成空格，如 `Gorda_y_Traicionada_Volvi_a_Ganar` → `Gorda y Traicionada Volvi a Ganar`
- 连续空白压成一个空格，去首尾空白
- Windows 非法字符 `\ / : * ? " < > |` 换成空格（不引入其他替代符号）
- 去掉结尾的点和空格
- 出现在两处：生成时的文件名、整理时的文件夹名，两者必须一致

**命名段序（v2.11，用户 2026-12-14 定版）**：
`类型-手法-剧名-日期-缩写-序号.mp4`，例：`视频裂变衍生-加速+抽帧+音频重构-Stop Pretending停止伪装，这个男人是我的-261214-SYY-19.mp4`

- 类型 + 缩写来自 `--variant-tag "视频裂变衍生-SYY"`（第一个 `-` 前=类型放最前，后=缩写放日期后）
- 手法段用**中文短名**，多个用 `+` 连接，顺序即实际执行顺序；编号始终在最后
- 对照：锐化 / 缩放 / 加速 / 抽帧 / 掐头去尾 / 调色 / 噪点 / 音频重构 / 钩子（`video_fission.py` 的 `EFFECT_TAG`）
- 不用英文缩写（v2.8 试过被否）；不要手法段加 `--no-effect-tag`；换连接符 `--effect-sep`
- 唯一实现：`naming.py` 的 `build_stem()` / `parse_stem()`（新旧两种段序都能解析）
- 断点续跑按「含剧名段 + 结尾编号」找已有成品，换了 seed 也不会重复生成

**剧名提取兜底（2026-12-11 补）**：`extract_drama()` 对不规范命名不再生成垃圾文件夹——
- `上传人-drama-<编号>-...` → `drama-<编号>`（如 `黄楚楚-drama-12` → `drama-12`，原来会退化成 `12`）
- `上传人-<32位哈希>.mp4` → `上传人-哈希前8位`（如 `黄楚楚-5db79ccb8cb8…` → `黄楚楚-5db79ccb`）
- 第 3 段是纯数字且后面找不到剧名段时，依次回退到第 2 段、上传人名

选项：
- `--seed N`：固定随机种子，可复现
- `--effects sharpen,zoom,speed,frame_drop,trim,color,noise,audio_remix`：指定手法
  （默认全 8 种）。可另加 `hook`（开头钩子，默认不参与，会改时长与顺序）
- `--max-effects N`：单条最多叠加手法数（默认 3，下限 2）
- `--strength mild|normal|strong`：手法幅度（默认 normal）
- `--no-organize`：只裂变不整理
- `--no-effect-tag`：文件名不带手法标记（默认带）；`--effect-sep` 换手法连接符（默认 `+`）
- `--dry-run`：只打印命令不执行
- `--skip-existing`：断点续跑，目标文件已存在且能正常解码就跳过（大批量分次跑、或中途中断后接着跑必用）
  （pipeline 已把此参数透传给裂变引擎，一条龙也能续跑）
- `--classify-lang`：第 3 步按语种归档（本地 ASR 识别，见下）
- `--lang-default 印尼语`：配合 `--classify-lang`，证据不足时的兜底语种

若只需裂变、不需按剧名整理，可直接调 `scripts/video_fission.py`，支持上面所有选项。

大批量经验：44 条素材 × 5 = 220 条（30~45 秒长片）单次前台跑会超时被杀。
用后台任务跑，并加 `--skip-existing`，中断后重跑同一命令即可接着生成，不重复做已完成的。
被强杀时个别正在写的文件会损坏，续跑前先用 ffprobe 扫一遍把损坏文件删掉。

### 第 3 步：核验与汇报

1. 核对输出总数 = 源视频数 × 裂变条数
2. 按剧名分组核对数量，根目录无散落视频
3. 抽查 1~2 条：ffprobe 核对时长/分辨率/音轨
含调色的批次跑完后必须做亮度体检，超限的自动闭环修正：

```bash
python <skill目录>/scripts/fix_color_luma.py <导出目录>            # 体检+修正，默认阈值 9%
python <skill目录>/scripts/fix_color_luma.py <导出目录> --dry-run  # 只体检
```

脚本对每条含调色的成品：全片逐帧测原片与成品的 YAVG 均值，|变化| > 阈值就把 eq brightness
按实际偏差反向补偿后重编码，最多 3 轮。实测一轮可收敛到 ±1%。

4. 确认手法符合本批要求（清单里不应出现"动感扫光"）；含调色的批次必须复核成品亮度：对源片和成品**全片**跑 `signalstats` 求 YAVG 均值，变化须 ≤10%（只测前几十帧会因掐头去尾/加速采样错位而误判）
5. 含音频重构的批次抽查 2~3 条响度：`ffmpeg -i X -af volumedetect -f null -`，
   mean_volume 相对原片变化须 ≤1dB，max_volume 不得 ≥0dB（削波听得出破音）。
   脚本已内置 `alimiter` 兜底，抽查是为了确认没有漏配
6. **尺寸核查**：每条成片必须是 720x1280 且 SAR=1:1，用 ffprobe 批量核：
   `ffprobe -v error -select_streams v:0 -show_entries stream=width,height,sample_aspect_ratio -of csv=p=0 X.mp4`
   输出必须严格是 `720,1280,1:1`。出现别的尺寸或 `993:992` 这类 SAR 就是没走尺寸归一，重编码修正
7. 命名核查：文件名和文件夹名里不应出现 `_` 或其他替代空格的符号；每条文件名里的手法段必须与清单 `effects` 一致
8. 纯文字汇报（不用 Markdown 表格，不单独建清单 md 文件）

**修正已有批次的命名**（一次性，新批次不需要）：

```bash
python <skill目录>/scripts/normalize_names.py <导出目录> --dry-run  # 预览
python <skill目录>/scripts/normalize_names.py <导出目录>            # 执行
```

只改视频/字幕文件与文件夹名，不动 `fission_manifest.json` 本身，改完把清单里的 `output` 路径同步成新名。

**给旧批次补手法标记**（2026-12-11 之前的批次文件名没有手法段）：

```bash
python <skill目录>/scripts/tag_existing_names.py <导出目录>          # 预览
python <skill目录>/scripts/tag_existing_names.py <导出目录> --apply  # 执行
```

按清单里记录的 `effects` 改名，已带手法段的自动跳过，撞名/缺失会列出来；改完同步清单 `output`。

### 第 4 步（可选）：按语种归档

一批素材里混着印尼语、泰语、西班牙语时，先出报告再动文件：

```bash
python <skill目录>/scripts/classify_by_language.py <成片目录>                    # 只出报告, 不动文件
python <skill目录>/scripts/classify_by_language.py <成片目录> --apply            # 确认后归档(移动)
python <skill目录>/scripts/classify_by_language.py <成片目录> --apply --default-lang 印尼语
python <skill目录>/scripts/classify_by_language.py <某个.mp4>                    # 单条试判
```

也可以在一条龙里带上：`pipeline.py ... --classify-lang --lang-default 印尼语`。

规则（细节见 `references/language-detection.md`）：
- 判定顺序：**字形优先**（泰/中/日/韩/阿/俄/高棉/缅甸…）→ 越南语声调符 → 拉丁词典打分（英/西/葡/印尼/马来/越/法/德）
- **印尼语 vs 马来语**：两门语言共用 70%+ 词汇，只按语族定论。除非马来语专属词够硬
  （`tak/kerana/boleh/wang/filem/pautan/isteri…` 得分 ≥3 且高于印尼语 1.3 倍），否则**一律算印尼语**（用户 2026-12-11 口径）
- 静音封面、纯 BGM、只有一句台词的素材判 `未识别`，**不硬猜**；要结果就加 `--default-lang`，报告里 method 会标 `no-speech` / `low-conf->default`
- 已在 `印尼语/`、`印尼语-xxx/` 里的文件自动跳过；默认 dry-run，`--apply` 才动，默认移动、`--copy` 改复制；重名自动加 ` (1)`
- 归档根目录会留两个文件：`.lang_cache.json`（判定缓存）、`language_report.json`（含每条转写前 300 字，抽查复核用）
- `.lang_cache.json` 按 `文件名|大小|mtime` 缓存，同一批重跑只算新文件

## 关键约束

- **批内手法必须多样**（2026-12-11 用户定）：同一批不能全用同一套手法，至少要有多种组合并存；每条仍需 ≥2 种。分配由 `build_combo_schedule` 统一排表，不靠随机撞运气
- **调色幅度硬限 ±10%**：亮度按原片平均亮度折算相对比例（暗片不会被提亮过头），不得超出；每条视频仍必须至少 2 种手法
- **音频重构不许降音量**：`amix` 必须带 `normalize=0`，否则原声会被压到一半、人声明显变小；
  末尾必须接 `alimiter=limit=0.97:level=false`，否则 EQ 正增益会让高响度素材削波破音
- **噪点强度上限 16**：超过就出现可见颗粒、画质肉眼变差。这个手法的目标是扰动像素指纹，不是"加风格"
- **开头钩子默认关闭**：它会让成品比原片长 1.2~2.6 秒且打乱叙事，只在对结构层有要求时才显式点名；
  钩子段必须落在主体区间内部（避开片头黑场和片尾字幕），脚本已按此约束生成
- **不做动感扫光**：该手法已从引擎删除，不要用第二路 lavfi 输入 + blend 的方式加回来
- **不做频域扰乱（FFT 相位扰动）**：ffmpeg 没有视频二维 FFT 滤镜，用 numpy 逐帧做逆变换
  对 30~120 秒的片子单条要十几分钟，批量不现实。网上把这招吹得很神，但它不适合本 skill 的批量场景
- **不做镜像/加边框/加滤镜**：这些 2023 年就被平台判重算法覆盖，纯属心理安慰，且镜像会让文字反写
- **空格就是空格**：文件名和文件夹名里不得用下划线或其他符号代替空格，统一走 `naming.normalize_name`
- **语种只判语族、不硬猜**：印尼语/马来语共用词汇太多，没有马来语专属词就当印尼语；纯音乐封面判 `未识别`，
  除非显式给了 `--default-lang`。语种结论必须能回溯到转写文本（报告里有），不接受"看着像"
- **尺寸固定 720x1280**（2026-12-11 用户定）：不跟源片走、不留黑边、不拉伸，统一走
  `setsar=1,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1`。
  `setsar=1` 不能省——zoom 的 scale+crop 会让 ffmpeg 写入 993:992 这种补偿性 SAR，
  像素虽然还是 720x1280，但播放器按 DAR 显示就不是，投放后台会判不合规
- **手法必须写进文件名**：`类型-手法-剧名-日期-缩写-序号`，手法是短名组合（锐化+缩放+调色），
  用来让投放一眼分清各条差异；不允许为了省事统一写成"多手法"或省略
- **整理不备份**：按用户要求，整理环节直接移动源文件，不做备份副本。
  移动采用每批 ≤10 个、逐批核验（源文件消失 + 目标存在 + 大小一致），出错即停。
- 不覆盖源文件：裂变输出写入独立新目录；整理只在新目录内移动
- 不处理用户未指定的视频：扫描到无关素材先停下来确认
- 音画同步是硬要求：加速配 atempo，抽帧配 atempo=K/(K-1)，掐头去尾音视频同步裁剪
- 输出分辨率与原片一致；宽高取偶数（H.264 yuv420p）
- 每份副本手法组合与参数都随机，seed 相同则结果可复现

## 资源

- `scripts/pipeline.py`：一条龙入口（裂变 + 整理）
- `scripts/video_fission.py`：裂变引擎（8 默认手法 + 可选 hook，探测、随机方案、ffmpeg 命令、并行、清单）
- `scripts/naming.py`：命名规范的唯一实现（下划线还原空格、非法字符处理、清单路径同步）
- `scripts/organize_by_drama.py`：按剧名整理（无备份，分批核验，同时规范化文件名）
- `scripts/normalize_names.py`：已有批次的一次性改名工具（把下划线统一成空格）
- `scripts/fix_color_luma.py`：调色亮度体检 + 闭环修正（含调色批次必跑）
- `scripts/tag_existing_names.py`：按清单给旧批次补手法标记（默认只预览，`--apply` 才改）
- `scripts/langid.py`：本地语种识别内核（抽音轨 → vibe-server 转写 → 字形/词典打分），可单独 `python langid.py <文件>` 自测
- `scripts/classify_by_language.py`：按语种归档（默认只出报告，`--apply` 才移动/复制）
- `references/ffmpeg-recipes.md`：各手法的命令、参数边界、音画同步原则与坑
- `references/platform-detection.md`：平台六层判重原理与各手法的实际覆盖层，判断"值不值得加"时看它
- `references/language-detection.md`：语种识别的工具链、判定顺序、印尼/马来拆分规则、阈值、采样与踩过的坑
