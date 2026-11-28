# 执行与许可检查

- 本技能专注已有素材的后期；生成新画面时加载当前可用的视频生成技能，核对模型与费用后生成。不要将任何私有网关、密钥或一次性任务编号写进技能。
- 用户已确认资产 `assets/approved-cta-voice.mp3` 由 en-US-GuyNeural 合成；口播英文为 `Watch the next episodes for free!`。若今后更换文案/音色，先单独生成试听，确认后再替换资产。语音为独立素材，不自带背景音乐。
- 原视频 5.04 秒、口播 2.69 秒；2.0 秒进入、4.69 秒结束，尾部仍有 0.35 秒余量。脚本检验时长，不让最后一个词被截断。
- BGM 仅采用可证明可用于目标平台/用途的音乐；上一次使用的是 Mixkit《Epical Drums 01》（Grigoriy Nuzhny），来源 https://mixkit.co/free-stock-music/mood/dramatic/ ，许可目录 https://mixkit.co/license/#musicFree 。它不等于 TikTok 当前热门歌曲。若用户发布渠道或广告投放限制变化，重新核验授权条件。技能包不包含该第三方音乐。
- 先检查输入已经有引导字幕；没有的话先加字幕再混音。脚本只混音、不烧字幕，也不改写原视频图像。
- 视频素材和输出均留在项目目录，不能默认覆盖。用 FFmpeg 抽取 3 秒帧验证标题/CTA 未被遮挡；测量综合响度和 true peak，检查口播段有声音、音乐压低约 10–14 dB。无法亲耳听到时仅称为“技术检查通过”，让用户判断听感。
- 参考指令：`python scripts/example.py --input VIDEO --output PROJECT/edit/CTA.mp4`。首次运行前确认 `imageio_ffmpeg` 或系统 FFmpeg 可用，且输出目录已存在。
