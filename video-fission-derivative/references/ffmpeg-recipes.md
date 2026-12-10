# 视频裂变手法的 FFmpeg 实现参考（默认 6 种，v2.1）

本文件供 SKILL.md 按需加载。记录每种手法的原理、命令、参数边界和坑。
所有手法目标一致：改变视频的像素/时序指纹，但保持观感正常、音画同步。

**默认 6 种手法**：锐化 / 缩放 / 加速 / 抽帧 / 掐头去尾 / 智能调色。
动感扫光（sweep）已于 2026-12-10 按用户要求彻底移除（代码、参数、文档全删），不要再实现。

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

原理：先放大 2%~14%，再裁回原尺寸。画面内容轻微推近，尺寸不变，指纹改变。

```bash
ffmpeg -i in.mp4 -vf "scale=iw*1.05:ih*1.05,crop=iw/1.05:ih/1.05:x:y" out.mp4
```

脚本里用确定性像素值而非表达式，避免浮点取整问题：
`scale=SW:SH,crop=W:H:X:Y`，其中 SW/SH 为偶数且 >= W/H，X/Y 在 [0, SW-W]/[0, SH-H] 内随机。

坑：
- 宽高必须是偶数（H.264 yuv420p 要求），用 `//2*2` 取整
- 裁切偏移不能超界，否则黑边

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

## 组合与音画同步总原则

- 视频滤镜链顺序：trim → frame_drop → speed → zoom → color → sharpen
  （先动时序，再动画面；调色放在锐化之前，避免锐化后的噪点被调色放大）
- 音频链：atrim（对应 trim）→ atempo（对应 speed）；frame_drop/zoom/color/sharpen 不动音频
- 输出统一：`libx264 -crf 23 -preset veryfast -movflags +faststart -pix_fmt yuv420p`
- 每个变体**必须至少 2 种手法**（共 6 种可选）（用户 2026-12-09 要求），最多 max_effects 种（默认 3）；  只启用 1 种手法或 `--max-effects 1` 时脚本自动补齐并提示
