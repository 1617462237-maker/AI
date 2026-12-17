# pyJianYingDraft API 速查（aoguai 分支）

环境：装好 aoguai 分支 `pyJianYingDraft` 的 Python（见 SKILL.md「环境准备」）

## 基本结构

```python
import pyJianYingDraft as draft
folder = draft.DraftFolder(r"%LOCALAPPDATA%\JianyingPro\User Data\Projects\com.lveditor.draft")
script = folder.create_draft("草稿名", 1920, 1080, fps=30, allow_replace=True)
script.append_track(draft.TrackSpec(draft.TrackType.video))  # 轨道用 append_track + TrackSpec
script.add_segment(seg)                   # 片段加入默认轨道；script.add_segment(seg, track=ref)
script.save()                             # 保存（明文 draft_info.json）；之后按需加密
```

时间：`trange("0s", "4.2s")` 起点+时长；`trange(seg.end, "1s")` 接着上一片段。支持 "1.5s"/"0.5m"/秒数。

## 片段

- 视频：`draft.VideoSegment("路径.mp4", trange("0s","4s"), volume=1.0, speed=1.5, clip_settings=draft.ClipSettings(alpha=0.5))`
  - 背景填充：`vs.add_background_filling("blur", 0.0625)`
  - 关键帧：`vs.add_keyframe(draft.PropetyChannelEnum.alpha_x, "0s", 0.0)`
- 音频：`draft.AudioSegment("bgm.mp3", trange(...), volume=0.6)`
  - 淡入淡出一次调用：`asg.add_fade("1s", "2s")`（参数为 fade_in, fade_out；不能拆两次调用，会报"已存在淡入淡出效果"）
  - 音色/场景音：`asg.add_effect(draft.ToneEffectType.猴哥)`
- 文本：`draft.TextSegment("文字", trange(...), style=draft.TextStyle(size=8, color=(1,1,0)), font=draft.FontType.文轩体)`
  - TextStyle 的 color 仅在显式给出时传入（None 会报错）；颜色是 0~1 的 RGB 元组
  - 描边/背景/阴影：`TextBorder`/`TextBackground`/`TextShadow`
  - 字幕：`script.import_srt("sub.srt", "字幕", time_offset=0, style_reference=某个TextSegment)`

## 转场（加在"前一个"片段上）

`vs.add_transition(draft.TransitionType["叠化"])` —— **按名称用方括号索引**，不是构造传值。
共 453 个枚举，中文名如：叠化、闪黑、白光快闪、雾化、推近…
可用 `[t.name for t in draft.TransitionType]` 列出全部；用 try/except KeyError 兜底。

## 动画

`vs.add_animation(draft.IntroType.斜切)` / `OutlineType`（循环）/ `OutroType`（出场）。

## 模板模式（复用既有草稿的复杂特性）

```python
df = draft.Draft_folder("<草稿根目录>")
script = df.duplicate_as_template("模板草稿", "新草稿")
# 替换素材/文本：script.replace_material_by_name / replace_text 等；script.save()
```

注意：模板必须来自未加密草稿（剪映 5.9 及以下生成的，或本库早期生成的明文草稿）。

## 加密（剪映 6+ 必需）

```python
from pyJianYingDraft.draft_crypto import encrypt_draft_file, decrypt_draft_bytes
encrypt_draft_file(主文件路径, output_path=同路径, jy_install_dir=剪映版本目录, validate_roundtrip=True)
```

- **剪映 6+ 主文件是 `draft_info.json`**；若草稿夹里还有旧式 `draft_content.json` 也一并加密
- jy_install_dir：`%LOCALAPPDATA%\JianyingPro\Apps\<最新版本>\`（需含 videoeditor.dll）
- isolated=True（默认）在子进程调 DLL，防止 ABI 不匹配导致崩溃；子进程失败再考虑 isolated=False
- validate_roundtrip=True 会自动验证"密文→解密→明文"一致
- 判断是否需要加密：读本机最新草稿主文件首字节，`{`= 明文时代，否则需加密

## 已知坑

1. 草稿名含中文 OK；但素材路径必须真实存在，否则生成坏草稿。
   多条同类轨道时，`add_segment(seg, track="轨道名")` 必须带 track 名，否则报"存在多个接受该片段的轨道"。
2. `ScriptFile` 无 `add_track`，用 `add_track(TrackType.video)`（0.3.x 为 `add_track`/`append_track`，按实际签名调整）。
3. 剪映运行中生成草稿可能不立刻显示：进任意草稿再退出即可刷新。
4. 每个片段/素材 id 由库自动生成（uuid），无需手工保证唯一。
5. 自动导出（jianying_controller）只支持剪映 6 以下；新版剪映导出必须人工完成。
