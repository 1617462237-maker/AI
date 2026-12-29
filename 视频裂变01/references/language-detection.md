# 语种识别与归档（本地 ASR）

用来回答一个具体问题：**这批素材到底是什么语种，该扔进哪个语种文件夹。**
全程本地跑，不联网、不调 API、不上传任何素材。

## 工具链

| 组件 | 位置 | 说明 |
|---|---|---|
| `vibe-server.exe` | `%LOCALAPPDATA%\vibe\vibe-server.exe` | Vibe 3.4.0 桌面端自带的 CLI，whisper.cpp 内核，支持 Vulkan GPU |
| `ggml-small.bin` | `C:\Users\HP\whispercpp\ggml-small.bin`（488 MB） | 多语种模型，判语种够用；大模型放同目录会优先被选中 |
| `ffmpeg` / `ffprobe` | 系统 PATH | 抽音轨、测时长 |

`vibe-server transcribe <模型> <音频> --language auto --threads 6` 输出纯文本。
模型按 `large-v3 > large-v2 > medium > small > base > tiny` 优先级自动挑，也可 `--model` 指定。

## 为什么不用 `--detect-language`

vibe-server 3.4 的 `transcribe` 有 `--detect-language` 参数，但**实测 stdout 只返回一个空行**，
语言代码和概率没有从 Rust 层透出来（stderr 也只有 Vulkan 初始化日志）。
所以走"用 `--language auto` 转写 → 对转写文本判语种"这条路：whisper 自己会挑最可能的语言，
文本本身就是证据，而且能顺带留档复核。

## 判定顺序

1. **字形优先**（最可靠，不看词）
   泰文 / 老挝文 / 缅甸文 / 高棉文 / 阿拉伯文 / 希伯来文 / 西里尔文 / 天城文 / 泰米尔文 / 泰卢固文 / 孟加拉文 / 韩文 / 日文假名 / 汉字。
   有假名就是日语（汉字不算数）；汉字占比 ≥25% 判中文。占比 ≥25% 才作数，避免零星噪声字符误判。
2. **越南语声调符**：`ă â đ ê ô ơ ư` 加五组声调符，命中 ≥2 个即越南语。
3. **拉丁词典打分**：英/西/葡/印尼/马来/越/法/德，每个词有权重（1.0 普通、1.3~1.6 专属）。
   印尼语和马来语额外做**轻量词干还原**（`menonton→tonton`、`tautannya→tautan`），否则词表覆盖不住。

## 印尼语 vs 马来语

这两门语言共用 70%+ 词汇，光看一句话分不开。规则是**先判语族、再拆**：

- 先在 id、ms 两张表上分别打分，取 `fam = id + ms`，语族置信度 = `fam / 全部得分`。
- 只有**马来语专属词够硬**才拆成马来语：`ms ≥ 3.0` 且 `ms > id × 1.3` 且命中 ≥2 个词。
  专属词表：`tak / kerana / boleh / awak / wang / filem / pautan / cakap / hendak / isteri / polis / hospital / je / kot / takkan`。
- 其余情况一律算**印尼语**（用户 2026-12-11 定的口径）。
- `tonton`、`menonton`、`suka`、`sudah`、`belum`、`mereka`、`sangat` 两边都用，**不给马来语记分**，
  否则一句 "klik tautan di bawah untuk menonton" 会被判成马来语。

## 阈值与兜底

- 置信度门槛 `--min-conf 0.55`，特征词至少 `--min-evidence 2` 个。
- 例外：只命中 1 个词但权重 ≥1.4（如 `anakku`、`astaga`、`nyonya`），也认。
- 静音 / 纯 BGM / 只有一句 "Tolong" 的封面素材 → 判 `未识别`，**不硬猜**；
  批量场景加 `--default-lang 印尼语` 兜底，报告里 method 会标 `no-speech` / `low-conf->default`，方便回头抽查。

## 采样策略

- 时长 ≤17 秒：整段抽（避开最后 0.2 秒）。
- 更长：取 12%、45% 两个位置各 15 秒；第一段就有把握（字形占比 ≥50%，或词典置信度 ≥72% 且证据够）就停，不抽第二段。
- 两段都没台词（纯音乐封面）：再补一段中间 30 秒，仍空则判 `未识别`。
- 抽样点固定按比例（不是随机），同一素材重跑结果一致。

## 归档规则

- 只动 `mp4/mov/mkv/avi/flv/wmv/m4v/ts`。
- 已经在 `印尼语/`、`印尼语-东南亚小剧场+封面裂变/` 这类目录里的文件**自动跳过**，不重复归档。
- 默认 **dry-run 只出报告**；`--apply` 才动文件，默认**移动**，`--copy` 改复制。
- 目标重名自动加 ` (1)`、` (2)`，不覆盖已有文件；移动后核对大小一致。
- 落在归档根目录的两份文件：`.lang_cache.json`（按 `文件名|大小|mtime` 缓存判定结果）和 `language_report.json`（每条含语种、置信度、method、转写前 300 字、打分）。

## 性能与并发

- 本机（RTX 4060 / Vulkan）：每条 11~30 秒素材 1~2 秒出结果；60 条 3 并发约 35 秒。
- 每并发独立起一个 `vibe-server.exe` 进程、各自加载模型，`--jobs` 超过 4 收益递减（抢显存）。

## 踩过的坑

1. **Git Bash 直接把中文路径喂给 ffmpeg 会报 `Illegal byte sequence`**，`Exists` 都过不了。
   必须用 Python `subprocess` 传参（Windows 下走 Unicode），或先把素材复制到 ASCII 临时目录。
   脚本内部统一抽到 `%TEMP%\langid_*` 再转写。
2. **whisper 会打非语音标记**：`[suara air]`、`[_TT_100]`、`(suara menarik)`、`*Bukit*`、`(gunshots)`。
   不清掉会污染词典打分（`bukit` 这种还是真词）。`clean_text()` 只删括号内**全由非语音词构成**的片段。
3. **裂变成品常把一句台词循环 6 遍**（抽调后时长不够就重复填充），同一个词最多按 2 次计，
   否则一句话就能刷到满分。
4. **短素材证据天然少**：10~14 秒的片子常只有一句台词（`Tolong, selamatkan anakku.`），
   早期把门槛设成 3 个特征词，60 条里 18 条被判未识别；降到 2 并补台词高频词后只剩 1 条（真静音）。
5. **`--language` 不能传 `-l`**：vibe-server 用的是 clap，`-l` 只在 `--language` 上有定义，
   但 `-t`/`-l` 这种短参在 `transcribe` 子命令里没注册，只能用长参 `--threads`、`--language`。
6. **模型缺失**时报错要说清怎么补：`vibe-server pull <直链> -o <目录>`，或把 `ggml-*.bin` 丢进
   `%LOCALAPPDATA%\vibe\models`、`C:\Users\<你>\whispercpp`。

## 复核建议

抽 3~5 条 `method` 为 `low-conf->default` 或 `lexicon` 且 `ev` 很小的，看报告里的 `text` 字段是否真是该语种。
`未识别` 全部要人工看一遍，别直接当英语处理。
