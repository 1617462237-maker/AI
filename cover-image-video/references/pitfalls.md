# 已验证的技术坑与经验（改脚本前先读）

## OpenCV warpAffine 语义（最危险）

- **OpenCV 5.x（本机 5.1.0）默认把 warpAffine 的 M 当正向矩阵（src→dst）解释**，与 4.x 惯例（dst→src 逆映射）相反。
- 本技能脚本的 M 全部按 dst→src 逆映射构造，因此**必须显式加 `cv2.WARP_INVERSE_MAP`**，否则文字层 warp 后全 0。
- `WARP_INVERSE_MAP` 在 4.x 下语义一致，显式加它即可同时兼容 4.x/5.x。删掉该 flag 会在 5.x 上静默出黑图/空层，且难以排查。

## cv2 中文路径

- `cv2.imread/imwrite` 对中文/特殊字符路径不可靠。统一用：
  - 读：`np.fromfile(path, np.uint8)` + `cv2.imdecode(data, cv2.IMREAD_UNCHANGED)`
  - 写：`cv2.imencode(ext, img)[1].tofile(str(path))`
- RapidOCR 传路径字符串是安全的（内部用 PIL）。
- ffmpeg 子进程传路径用 `str(path)` 列表参数（不经 shell），中文安全。

## RapidOCR 检测局限（门禁"假 FAIL"三大来源）

1. **高饱和金色文字检测失败**：DBNet 检测器内部对 RGB 通道互换，R 通道高的金字互换后变青、与蓝天背景融合。→ 文字本体用香槟白/亮色 + 深色描边，金色只允许做光晕/边缘染色。
2. **小字号+描边副标题检不出**：渲染完全正常（灰度/ASCII 可视化可证），纯属检测器局限。→ 副标题区域单独裁剪放大、Otsu 二值化再测；仍失败时用灰度统计+ASCII 可视化作为渲染证据，不因此反复重做。
3. **入场半透明帧检不出**：文字 alpha 淡入期（<0.95）检测失败。→ 入场期缩短（约 0.4s）并整体调亮一档；门禁判定可跳过入场帧（如 t≥入场完成后再抽帧），但稳定期每帧必须检出。

## 门禁的正确姿势

- baseline 取封面原图 OCR（conf≥0.4，norm 后长度≥3）；成片每 0.5s 抽帧，帧内 ≥1 处与基线匹配（SequenceMatcher≥0.55 或子串关系）判"基线存在"；检出不匹配文字判"新增字幕失败"。
- 抽帧用 ffmpeg `-ss`（关键帧容忍）+ `-q:v 3` jpg；不要用视频帧索引直接切片（编码 GOP 会漂移）。

## 跟随运动参数经验

- 文字块近全宽（如 663/720）且参考位贴边时，全量跟随会被"完整可见"clamp 吞掉位移，视觉=静止。→ `--base-scale 0.85` 让出活动空间 + `--k-follow 0.6` 取运动比例 + `--ema-a 0.30` 帧间 EMA（把模型瞬间跳变转成约 1s 缓动）。
- 缩放 clamp 上限 `s_max = min((W-8)/text_w, (H-8)/text_h)`；中心 clamp 保留 4px 边距。
- 运动估计：ORB 4000 特征、knn 0.78、good≥15 才用 RANSAC；失败相位相关兜底（中上区域 `[:768,:]`）；boxcar 7 平滑；0.1s 采样上限 `dur-0.05`（否则超片尾 FileNotFoundError）。

## 残迹修复

- 模型裁字后留下漂移白色高亮扭曲残迹。修复框 = 参考文字框四角经**真实运动矩阵**（非贴字矩阵）映射到当前帧；框内白高亮 mask ∪ 该处原生文字 alpha warp 区，膨胀 (7,7)，`cv2.inpaint(TELEA, r=5)`。
- 文字 alpha 的 warp 必须与修复 mask 用同一逆映射矩阵 M_a（图层坐标→参考坐标(X0,Y0)→真实运动），同样带 WARP_INVERSE_MAP。

## 流式合成

- ffmpeg rawvideo 管道（bgr24）逐帧处理，输出侧 `-map 0:v -map 1:a -c:a copy -shortest` 保留原音轨；`proc_in.stdout.read(frame_size)` 不足即结束。
- 输出 `-r 30` 强制 30fps 规范；`-crf 18 -preset medium -pix_fmt yuv420p`。

## 生成时长容差（2026-12-03 首次实战发现）

- wan3.0-video 请求 duration=6 时**约一半概率返回 5.0s 成片**（上一批效果01-10 中 01/03/05/07/09 均为 5s 且已按用户 5-6 秒规格正常交付）。
- 因此 gen_cover_video.py 的 QC 时长门禁取 `[请求-1.0, 请求+0.5]`（请求 6 → 允许 5.0~6.5），分辨率仍严格 720×1280。不要收窄回 ±0.5，否则会把合法 5s 成片误杀。
- 联系表与 OCR 门禁均按**实际时长**取帧，与容差无关。

## QC 续跑幂等（2026-12-03 首次实战发现）

- 状态文件写盘原则：**提交/轮询产物**（request.json、poll_*.json、submission_response.json）用 `exclusive=True` 防覆写；**QC 派生产物**（ffprobe.json、contact_6frames.jpg、ocr_frame_*.jpg）必须可覆盖，否则 QC 中途失败后重跑会 FileExistsError。
- 联系表 ffmpeg 用 `-y`（不是 `-n`），同理。

## Python 路径格式化优先级坑（2026-12-03 首次实战发现）

- `tmp / 'm_%.2f.png' % t` 会被解析成 `(tmp / 'm_%.2f.png') % t`（`/` 与 `%` 同级左结合）→ TypeError。必须写 `tmp / ('m_%.2f.png' % t)`。凡 pathlib 路径拼接带 `%` 格式化的地方都要加括号。

## 短片尾抽帧边界（2026-12-03 首次实战发现）

- 残迹复查等"固定时刻抽帧"逻辑不能写死 5.0/5.5/5.9 秒——模型返回 5.0s 成片时直接 seek 到片尾外，ffmpeg 报错（exit 4294967274）。统一按实际时长比例取帧：`t = min(dur*frac, dur-0.15)`。

## 历史教训（2026-12-03 记录，勿重蹈）

- 文字"动效"路线（静态→跟随位移→粒子/扫光→电影感 4 版）全部被用户否决，最终认可的是**镂空文字跟随运动+全程保留**。任何"让文字更有动感/更高级"的提议都不再尝试。
- 提示词无法让模型保留文字（两次实测 3.2s 后裁字），不要重试。
- wan3.0 成功状态在 `output.task_status`（脚本已递归处理，别再只看顶层）。
