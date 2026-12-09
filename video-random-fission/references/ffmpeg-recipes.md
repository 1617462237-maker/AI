# 视频裂变 7 种手法的 FFmpeg 实现参考

本文件供 SKILL.md 按需加载。记录每种手法的原理、命令、参数边界和坑。
所有手法目标一致：改变视频的像素/时序指纹，但保持观感正常、音画同步。

## 1. 智能调色 (color)

原理：微调亮度/对比度/饱和度/gamma，落在人眼不易察觉但哈希已变的范围。

```bash
ffmpeg -i in.mp4 -vf "eq=brightness=0.02:contrast=1.05:saturation=1.08:gamma=0.98" out.mp4
```

参数边界（用户 2026-12-09 要求：对比原片变化不超过 10%）：
- brightness（加减量）: -0.08 ~ 0.08（±8%）
- contrast（乘数）: 0.92 ~ 1.08（±8%，mild ±3% / normal ±5% / strong ±8%）
- saturation（乘数）: 0.92 ~ 1.08（同上）
- gamma（乘数）: 0.92 ~ 1.08（同上）
严禁原来的大幅区间（如 saturation 0.82/1.22、contrast 0.88/1.14 已废弃）。

进阶：需要更"智能"的自动配色时用 `colorbalance`（阴影/中间调/高光分别调）或 `curves`。
但裂变场景 `eq` 足够，且计算快。

## 2. 画面锐化 (sharpen)

原理：unsharp 掩膜锐化，轻微提升清晰度指纹。

```bash
ffmpeg -i in.mp4 -vf "unsharp=5:5:0.8:5:5:0.3" out.mp4
```

格式：`unsharp=lx:ly:la:cx:cy:ca`，l=亮度，c=色度，a=强度（负值为模糊）。
- 亮度强度 0.3 ~ 1.4，色度 0.1 ~ 0.6
- 过大会出现白边/噪点放大，宁小勿大
- 备选 `cas=0.5`（对比度自适应锐化），更自然但控制维度少

## 3. 缩放画面 (zoom)

原理：先放大 2%~14%，再裁回原尺寸。画面内容轻微推近，尺寸不变，指纹改变。

```bash
ffmpeg -i in.mp4 -vf "scale=iw*1.05:ih*1.05,crop=iw/1.05:ih/1.05:x:y" out.mp4
```

脚本里用确定性像素值而非表达式，避免浮点取整问题：
`scale=SW:SH,crop=W:H:X:Y`，其中 SW/SH 为偶数且 >= W/H，X/Y 在 [0, SW-W]/[0, SH-H] 内随机。

坑：
- 宽高必须是偶数（H.264 yuv420p 要求），用 `//2*2` 取整
- 裁切偏移不能超界，否则黑边

## 4. 视频加速 (speed)

原理：改时间戳加速画面，音频必须用 atempo 同步，否则音画错位。

```bash
ffmpeg -i in.mp4 -vf "setpts=PTS/1.08" -af "atempo=1.08" out.mp4
```

- 倍率 1.03 ~ 1.20（超过 1.2 观感明显变快）
- atempo 单段合法范围 0.5~2.0，本场景远在范围内
- 若需更大倍率，串联多个 atempo（如 1.8*1.8=3.24）

## 5. 随机抽帧 (frame_drop)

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

## 6. 掐头去尾 (trim)

原理：切掉开头和结尾少量帧，时间戳归零。音频同步裁剪。

```bash
ffmpeg -i in.mp4 -vf "trim=start=0.2:end=9.7,setpts=PTS-STARTPTS" \
  -af "atrim=start=0.2:end=9.7,asetpts=PTS-STARTPTS" out.mp4
```

- 开头 0.08~0.8s，结尾 0.08~1.0s
- 必须保证 end-start > 0.3s，否则输出过短
- 视频和音频的 start/end 必须完全一致，否则音画错位

## 7. 动感扫光 (sweep)

原理：生成一层随时间旋转的黑白线性渐变，用 blend=screen 叠加到原画面。
亮带扫过时像素值改变，观感上是柔和的扫光/明暗流动。

```bash
ffmpeg -i in.mp4 \
  -f lavfi -i "gradients=s=1080x1920:r=30:d=10:c0=black:c1=white:nb_colors=2:type=linear:speed=0.03" \
  -filter_complex "[0:v][1:v]blend=all_mode=screen:all_opacity=0.12[vout]" \
  -map "[vout]" out.mp4
```

- all_opacity: 0.06~0.25，越大扫光越明显；过大画面发白
- speed: 0.01~0.08，渐变旋转速度
- gradients 是 source filter，无输入；尺寸/帧率必须与原视频一致
- blend 要求两路输入同尺寸同像素格式，输出前统一 `format=yuv420p`
- 无音轨时 `-an`；有音轨时音频原样映射（扫光只动画面）

备选更"硬"的扫光：用 geq 写移动光带（`geq=lum='lum(X,Y)+A*...'`），
但逐像素表达式非常慢，且易出错；批量裂变不建议。

## 组合与音画同步总原则

- 视频滤镜链顺序：trim → frame_drop → speed → zoom → color → sharpen → sweep
  （先动时序，再动画面；sweep 因需第二输入放最后用 filter_complex 单独接）
- 音频链：atrim（对应 trim）→ atempo（对应 speed）；frame_drop/zoom/color/sharpen/sweep 不动音频
- 输出统一：`libx264 -crf 23 -preset veryfast -movflags +faststart -pix_fmt yuv420p`
- 每个变体**必须至少 2 种手法**（用户 2026-12-09 要求），最多 max_effects 种（默认 3）；
  只启用 1 种手法或 `--max-effects 1` 时脚本自动补齐并提示
