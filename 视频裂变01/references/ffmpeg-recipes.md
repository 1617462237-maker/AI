# 视频裂变手法的 FFmpeg 实现参考（默认 8 种 + 可选 1 种，v2.3）

本文件供 SKILL.md 按需加载。记录每种手法的原理、命令、参数边界和坑。
所有手法目标一致：改变视频的像素/时序/音频指纹，但保持观感正常、音画同步。

**默认 8 种手法**：锐化 / 缩放 / 加速 / 抽帧 / 掐头去尾 / 智能调色 / 噪点注入 / 音频重构。
**可选手法 1 种**：开头钩子（hook），会改时长，默认不启用。
动感扫光（sweep）已于 2026-12-10 按用户要求彻底移除（代码、参数、文档全删），不要再实现。
频域扰乱（FFT 相位扰动）经评估不纳入：ffmpeg 无视频二维 FFT 滤镜，numpy 逐帧跑批量不现实。

## 1. 画面锐化 (sharpen)

原理：unsharp 掩膜锐化，轻微提升清晰度指纹。

```bash
ffmpeg -i in.mp4 -vf "unsharp=5:5:0.8:5:5:0.3" out.mp4
```

格式：`unsharp=lx:ly:la:cx:cy:ca`，l=亮度，c=色度，a=强度（负值为模糊）。
- 亮度强度 0.3 ~ 1.4，色度 0.1 ~ 0.6
- 过大会出现白边/噪点放大，宁小勿大
- 备选 `cas=0.5`（对比度自适应锐化），更自然但控制维度少

## 2. 缩放画面 (zoom)

原理：先放大 2%~14%，再裁回 720x1280。画面内容轻微推近，尺寸不变，指纹改变。

```bash
ffmpeg -i in.mp4 -vf "scale=762:1354,crop=720:1280:30:33,setsar=1" out.mp4
```

脚本里用确定性像素值而非表达式，避免浮点取整问题：
`scale=SW:SH,crop=720:1280:X:Y,setsar=1`，其中 SW/SH 为偶数且 >= 目标尺寸，
X/Y 在 [0, SW-720]/[0, SH-1280] 内随机。

坑：
- **必须带 `setsar=1`**：不带的话 ffmpeg 会为了"保持显示宽高比"写入补偿性 SAR
  （实测 748:1330 裁回 720:1280 后写出 SAR=993:992）。像素是 720x1280，但播放器
  按 DAR 显示就不是 720x1280，投放后台按显示尺寸校验会判不合规
- 宽高必须是偶数（H.264 yuv420p 要求），用 `//2*2` 取整
- 裁切偏移不能超界，否则黑边
- **非对称变体**（v2.3 新增）：35% 概率让 X/Y 用两个不同的缩放比例（各偏 1.5%），
  再各自裁回原尺寸。画面只是轻微横向或纵向拉伸，肉眼察觉不到，但 pHash 的
  网格重采样结果完全不同——对称缩放对 pHash 的扰动会被"缩放到同一网格"抵消掉大半

## 3. 视频加速 (speed)

原理：改时间戳加速画面，音频必须用 atempo 同步，否则音画错位。

```bash
ffmpeg -i in.mp4 -vf "setpts=PTS/1.08" -af "atempo=1.08" out.mp4
```

- 倍率 1.03 ~ 1.20（超过 1.2 观感明显变快）
- atempo 单段合法范围 0.5~2.0，本场景远在范围内
- 若需更大倍率，串联多个 atempo（如 1.8*1.8=3.24）

## 4. 随机抽帧 (frame_drop)

原理：按帧序号删掉少量帧，再用 setpts=N/FRAME_RATE/TB 重排时间戳。

```bash
ffmpeg -i in.mp4 -vf "select='not(eq(mod(n\,20)\,3))',setpts=N/FRAME_RATE/TB" -af "atempo=1.0526" out.mp4
```

- 每 K 帧删 1 帧：K=12~45，删帧比例约 2%~8%
- 用 `eq(mod(n,K), phase)` 的 phase 随机化起点，让不同副本掉帧位置不同
- **关键陷阱**：`not(mod(n,K))` 是"每 K 帧只留 1 帧"（画面几乎全丢），不是抽帧！
  正确删 1 帧的写法是 `not(eq(mod(n,K),phase))`
- 视频链末尾必须 `setpts=N/FRAME_RATE/TB` 重排时间戳，否则播放器会出现卡顿/时长异常
- 音频必须配 `atempo=K/(K-1)` 提速，否则音画错位；若同时有视频加速，倍率相乘
  （如 speed=1.08 且 K=20，则 atempo=1.08*1.0526≈1.137）

坑：
- select 表达式中的逗号必须转义为 `\,`，否则被当成滤镜分隔符
- 掉帧过多会卡顿，K 不要小于 10

## 5. 掐头去尾 (trim)

原理：切掉开头和结尾少量帧，时间戳归零。音频同步裁剪。

```bash
ffmpeg -i in.mp4 -vf "trim=start=0.2:end=9.7,setpts=PTS-STARTPTS" \
  -af "atrim=start=0.2:end=9.7,asetpts=PTS-STARTPTS" out.mp4
```

- 开头 0.08~0.8s，结尾 0.08~1.0s
- 必须保证 end-start > 0.3s，否则输出过短
- 视频和音频的 start/end 必须完全一致，否则音画错位

## 6. 智能调色 (color)

原理：整体微调亮度/对比度/饱和度/gamma，改变颜色指纹。

```bash
ffmpeg -i in.mp4 -vf "eq=brightness=0.05:contrast=1.06:saturation=0.94:gamma=0.95" out.mp4
```

参数边界（用户 2026-12-10 定：以原片为基准 ±10% 封顶，脚本固定取强档、不受 --strength 影响）：
- brightness（加减量）: 按原片全片平均亮度换算，目标相对亮度 ±5%~7%（实测加法量约 ±0.02~0.04）
- contrast（乘数）: 0.93 ~ 1.07
- saturation（乘数）: 0.90 ~ 1.10
- gamma（乘数）: 0.95 ~ 1.05

**复合亮度预算（重要）**：四个参数分别守界不代表叠加后守界。ffmpeg eq 的亮度近似为
`L' = L^(1/gamma)*contrast + 0.5*(1-contrast) + brightness`；对暗片（L≈0.35），
gamma 1.03 + contrast 0.94 + brightness +7.6% 叠加实测可达 +11%，破 10% 红线。
因此脚本在生成参数时先按此公式估算总偏移，超出内控预算 7% 就把 brightness 收缩到剩余额度，
若 gamma+contrast 本身已超预算则两者拉回中性（1.0/1.0），只保留 brightness。

**基准亮度必须测全片**：`probe` 早期只测前 30 帧，长片片头黑场会让基准比全片均值低 30%
（实测一条原片前 30 帧 100、全片 74.5），导致按错基准给预算，成品实际变化 -19.7%。
现在 `probe` 对全片逐帧跑 signalstats 求均值。复核成品时也必须全片测，不能只看前 N 帧——
掐头去尾/加速后采样点已经错位。
预算 7%（不是 9% 或 10%）的原因：缩放/裁剪/掐头去尾本身会带来 ±2.3% 的内容亮度变化（实测 12 条无调色对照组），再留测量误差。

坑：
- eq 的 brightness 是加法（0~1 全范围），不是百分比。**不要直接写 ±0.08**：对暗片（均值 80）等于 +25% 亮度，会明显发灰。必须先测原片平均亮度 YAVG，再按 `brightness = 相对比例 * YAVG/255` 换算
- 四个参数同时随机时可能叠加出比单项更大的观感差异：必须走复合亮度预算（见上），不能只限制单项
- 验证方法：`ffmpeg -i out.mp4 -vf "signalstats,metadata=print:key=lavfi.signalstats.YAVG:file=-" -frames:v 3 -f null -` 对比原片

## 7. 噪点注入 (noise)

原理：给每个像素叠一层随时间抖动的随机噪声。像素值全变，但幅度控制在视觉无损区，
对人眼是"压缩质感"，对逐帧像素哈希是降维打击。

```bash
ffmpeg -i in.mp4 -vf "noise=alls=10:allf=t+u:all_seed=12345" out.mp4
```

- `alls`：强度 0~100。**实测校准**（576x1024、crf 23 重编码基准 46.9dB）：
  alls=5 → 45.9dB，alls=10 → 44.6dB，alls=18 → 38.8dB，alls=30 → 31.2dB
- 三档取 6~9 / 9~12 / 12~16，PSNR 稳定在 40dB 以上，肉眼看不出颗粒
- `allf=t+u`：t=时间维抖动（每帧不同），u=空间均匀。必须带 t，否则是固定噪点图案，
  等于给视频盖了个"指纹印章"，反而更容易被匹配
- `all_seed` 随机化，让不同副本的噪声序列不同

坑：
- 强度超过 18 就能看出颗粒，投流素材会被判画质低劣，不要为了"改得狠"往上加
- 噪点会显著增加码率（crf 固定时文件更大），批量场景注意磁盘
- 这个手法对 pHash（DCT 低频）几乎无效，它打的是像素级/帧级哈希。不要指望它躲语义层

## 8. 音频重构 (audio_remix)

原理：平台把音频指纹（频谱峰值对）单独作为一路比对。只做画面处理时，
音频指纹一个字节没变。这个手法从四个维度同时改：频谱包络、衰减尾巴、基频、底噪。

```bash
ffmpeg -i in.mp4 -filter_complex \
"[0:a]asetrate=44432,aresample=44100,atempo=0.992536,\
equalizer=f=120:t=q:w=0.7:g=2.5,\
equalizer=f=3600:t=q:w=1:g=-1.5,\
aecho=0.8:0.85:37:0.18,\
alimiter=limit=0.97:level=false[abase];\
anoisesrc=d=40:c=pink:r=44100:a=0.005[nz];\
[abase][nz]amix=inputs=2:duration=first:normalize=0[aout]" \
-map 0:v -map "[aout]" out.mp4
```

四段的作用：
1. **变调不变速**：`asetrate=SR*k` 改"采样率标签"使音高变化，`aresample=SR` 拉回原采样率，
   `atempo=1/k` 反向补偿时长。k=1.003~1.015（5~26 音分），听不出跑调，但频谱峰值整体位移
2. **EQ 反向增益**：低频（120Hz）与中高频（3600Hz）一个提一个降，改频谱包络不改响度。
   单边只提的话整体响度会涨 0.5~1dB，平台做响度归一化时会被拉回去，等于白改
3. **极短混响**：`aecho=0.8:0.85:delay:decay`，delay 20~48ms、decay 0.10~0.28。
   只加"房间感"，不加"空旷回音"。decay 超过 0.35 人声开始发糊
4. **pink 底噪**：`anoisesrc a=0.003~0.009` 约 -44~-49dBFS，SNR 约 40dB。
   作用是把静音段的频谱峰值淹没，让"静音区间"不再能直接对齐

两个必须项：
- `amix` 必须 `normalize=0`。默认 normalize=1 会按输入数平分，原声直接降到一半，人声明显变小
- 末尾必须 `alimiter=limit=0.97:level=false`。EQ 正增益会把峰值顶上去，
  原片峰值本来就高（-1dB 左右）的素材会削波，听感是破音。`level=false` 表示不做自动增益

实测（30 秒 44.1kHz 素材，原片 mean -18.6dB / max -1.6dB）：含音频重构的成品
mean -18.1~-18.3dB、max -0.7~-0.8dB，响度偏差 ≤0.5dB，无削波，时长不变。

坑：
- `asetrate` 用整数采样率，会有 0.5% 以内的音分误差，可忽略
- `aecho` 输出比输入长几十毫秒（回声尾巴），`amix duration=first` 以混音前的流为准，
  最终音频可能比视频长 50~100ms，播放器按视频时长走，不影响观感
- 无音轨素材不要选这个手法，等于白占一个名额。脚本会自动从池子里剔除

## 9. 开头钩子 (hook，可选，默认不启用)

原理：把片子中段的一小段提到最前面当作"预告钩子"，改写视频的结构特征
（首帧、前 3 秒内容、整体节奏），这是语义层唯一能碰到的地方。

```bash
ffmpeg -i in.mp4 -filter_complex \
"[0:v]trim=start=0:end=30,setpts=PTS-STARTPTS[vmain];\
[0:v]trim=start=9.5:end=11.5,setpts=PTS-STARTPTS[vhook];\
[vhook][vmain]concat=n=2:v=1:a=0[vcat];\
[0:a]atrim=start=0:end=30,asetpts=PTS-STARTPTS[amain];\
[0:a]atrim=start=9.5:end=11.5,asetpts=PTS-STARTPTS[ahook];\
[ahook][amain]concat=n=2:v=0:a=1[acat]" \
-map "[vcat]" -map "[acat]" out.mp4
```

- 钩子位置：主体区间的 15%~40% 处，长度 1.2~2.6 秒（不超过主体 25%）
- 位置必须落在主体内部，避开片头黑场（前 1 秒常是纯黑）和片尾字幕
- 拼接顺序是 `[钩子][主体]`，主体保持完整，钩子内容会在后面重复出现——这是投流常规做法
  （预告式前置），不是 bug
- 成品比原片长 1.2~2.6 秒，如果用户要求总时长必须一致，不要启用这个手法

坑：
- 自动抽的钩子段不一定"高能"，抽到静止画面反而更差。需要精准钩子时应该人工挑片段，
  不该指望随机
- 同时开 trim 时，钩子段从 trim 后的主体区间里取，不能取到被裁掉的区间
- 视频和音频的 concat 必须用同样的时间点，否则音画错位

## 组合与音画同步总原则

- 视频滤镜链顺序：hook 拼接 → trim → **尺寸归一(720x1280, setsar=1)** → frame_drop → speed → zoom → color → sharpen → noise
- **尺寸归一放在 trim 之后**：只处理保留下来的帧。`setsar=1,scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1`，
  先把源片铺满 9:16 再居中裁切（不拉伸、无黑边），缩放算法用默认 bicubic
  （先定结构，再动时序，再动画面；调色放在锐化之前避免噪点被放大；噪点最后加，
  否则锐化会把噪点也锐化一遍，颗粒变明显）
- 音频链：hook 拼接 → atrim（对应 trim）→ atempo（对应 speed 与抽帧）→
  [音频重构：asetrate+aresample+atempo → equalizer×2 → aecho → alimiter] → amix 底噪
- 音频重构必须排在 atempo 之后：先让音画对齐，再改音色。顺序反了会叠加两个 atempo 造成音高漂移
- frame_drop/zoom/color/sharpen/noise 不动音频；audio_remix 不动画面
- 输出统一：`libx264 -crf 23 -preset veryfast -movflags +faststart -pix_fmt yuv420p`
- 每个变体**必须至少 2 种手法**（8 种默认 + 1 种可选）（用户 2026-12-09 要求），
  最多 max_effects 种（默认 3）；只启用 1 种手法或 `--max-effects 1` 时脚本自动补齐并提示

## 各手法实际覆盖哪一层判重

平台判重大致六层：文件哈希 → 关键帧 pHash → 帧序列 → 音频指纹 → 语义向量 → 结构特征。

- 锐化 / 缩放（含非对称）/ 调色 / 噪点：第 1~3 层。缩放的非对称变体对 pHash 的网格重采样有实质影响
- 加速 / 抽帧 / 掐头去尾：第 3 层。改帧序列与时序对齐
- 音频重构：第 4 层。这是原先完全空白的一层
- 开头钩子：第 6 层。唯一能碰到结构特征的手法
- 第 5 层（语义向量，CNN/CLIP 余弦相似度）**任何画面手法都打不过**。只改像素不改内容，
  相似度仍在 0.9 以上。要真正过这一层只能改内容本身（换开头、改剧情、换配音），
  这不是裂变 skill 的职责范围

