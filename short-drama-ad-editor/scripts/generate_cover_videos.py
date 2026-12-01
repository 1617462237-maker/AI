#!/usr/bin/env python3
"""
AI 图生视频封面素材生成器 (v1.0)

协调 ImageGen + video-fx → CTA 智能避让 → 命名交付的完整流程。

用法:
  # 步骤 1：输出 10 组生成参数（ImageGen prompts + video-fx 模板）
  python generate_cover_videos.py spec --drama "剧名" --output spec.json

  # 步骤 2：在 WorkBuddy 对话中逐个执行 ImageGen + video-fx
  #         （此步骤需要手动在对话中调用，详见 spec 输出）

  # 步骤 3：对生成的视频叠加 CTA 并命名
  python generate_cover_videos.py apply-cta --spec spec.json --voiceover <音轨路径> \
      --output-dir <渲染目录> --date 2026.12.01 --abbr SYY

步骤 1 和 3 可自动化；步骤 2 需要在 WorkBuddy 对话中调用 ImageGen / VideoGen 工具。
"""

import json
import sys
import subprocess
import shutil
import tempfile
import os
from pathlib import Path
from datetime import datetime


# ── 10 组封面风格定义 ────────────────────────────────────────────────────
# 每组包含：ImageGen prompt（英文，基于剧情关键元素）+ video-fx 模板

COVER_STYLES = [
    {
        "id": 1,
        "style_name": "电影海报风 (Cinematic Poster)",
        "image_prompt": (
            "Vertical movie poster style, 720x1280, dramatic lighting, "
            "cinematic composition. A blind girl with a golden retriever guide dog, "
            "but the dog's shadow shows a wolf silhouette. Dark atmosphere, "
            "high contrast chiaroscuro, film grain texture. Text-free."
        ),
        "fx_template": "zoomin",
        "fx_prompt": "Slow dramatic zoom in on the poster, cinematic motion",
    },
    {
        "id": 2,
        "style_name": "暗黑悬疑风 (Dark Suspense)",
        "image_prompt": (
            "Dark suspense thriller style, 720x1280, noir aesthetic. "
            "A young girl standing alone in a dim hallway, her shadow stretching "
            "unnaturally long. Faint glowing eyes in the darkness behind her. "
            "Cold blue and deep black color palette. No text."
        ),
        "fx_template": "windonface",
        "fx_prompt": "Gentle wind effect, hair and fabric slightly moving, eerie atmosphere",
    },
    {
        "id": 3,
        "style_name": "浪漫唯美风 (Romantic Ethereal)",
        "image_prompt": (
            "Soft romantic aesthetic, 720x1280, dreamy bokeh background. "
            "Two sisters embracing in a field of flowers, warm golden hour light, "
            "one sister's eyes closed (blind), the other looking protectively at her. "
            "Pastel tones, lens flare. No text."
        ),
        "fx_template": "fuzzy",
        "fx_prompt": "Soft dreamy blur effect, romantic atmosphere, ethereal glow",
    },
    {
        "id": 4,
        "style_name": "宫廷奢华风 (Royal Opulence)",
        "image_prompt": (
            "Royal palace luxury style, 720x1280, ornate golden details. "
            "A grand staircase with a golden retriever wearing a jeweled collar, "
            "sitting at the top like a throne. Rich burgundy and gold color scheme. "
            "Baroque ornamentation. No text."
        ),
        "fx_template": "picmotion",
        "fx_prompt": "Subtle portrait motion, the dog slightly turning its head, regal presence",
    },
    {
        "id": 5,
        "style_name": "现代都市风 (Modern Urban)",
        "image_prompt": (
            "Modern city style, 720x1280, sleek urban backdrop. "
            "A contemporary apartment, a girl peering through blinds at a guide dog "
            "on the street below. Tension in her expression. Cool blue tones, "
            "clean lines. No text."
        ),
        "fx_template": "zoomout",
        "fx_prompt": "Slow zoom out from the window, revealing more of the urban scene",
    },
    {
        "id": 6,
        "style_name": "手绘插画风 (Hand-Drawn Illustration)",
        "image_prompt": (
            "Beautiful hand-drawn illustration, 720x1280, watercolor and ink style. "
            "A golden retriever with a subtle, unsettling smile, painted in warm "
            "watercolors with ink linework. Storybook illustration aesthetic. "
            "Soft edges, artistic brush strokes. No text."
        ),
        "fx_template": "animelive",
        "fx_prompt": "Anime-style live effect, subtle animation of the illustration",
    },
    {
        "id": 7,
        "style_name": "科幻炫光风 (Cyberpunk Neon)",
        "image_prompt": (
            "Cyberpunk aesthetic, 720x1280, neon lights and holographic elements. "
            "A futuristic guide dog with LED collar and cybernetic eye enhancement, "
            "standing guard in a neon-lit alley. Purple and cyan color palette, "
            "rain-slicked surfaces. No text."
        ),
        "fx_template": "cyber",
        "fx_prompt": "Cyberpunk transformation effect, neon glow animation",
    },
    {
        "id": 8,
        "style_name": "复古胶片风 (Vintage Film)",
        "image_prompt": (
            "Vintage film photography style, 720x1280, grainy analog aesthetic. "
            "A nostalgic scene of a girl and her guide dog walking down a tree-lined "
            "path, shot on vintage Kodak film. Warm sepia tones, light leaks, "
            "film grain. No text."
        ),
        "fx_template": "livephoto",
        "fx_prompt": "Live photo effect, subtle motion like a memory coming alive",
    },
    {
        "id": 9,
        "style_name": "极简剪影风 (Minimalist Silhouette)",
        "image_prompt": (
            "Minimalist silhouette art, 720x1280, stark contrast. "
            "A girl's silhouette facing a dog's silhouette, the dog's shape "
            "slightly wrong and unsettling. Split lighting, half warm half cold. "
            "Clean geometric composition, negative space. No text."
        ),
        "fx_template": "cartoonlive",
        "fx_prompt": "Cartoon live effect, subtle animation bringing the silhouettes to life",
    },
    {
        "id": 10,
        "style_name": "漫画分镜风 (Comic Panel)",
        "image_prompt": (
            "Manga comic panel style, 720x1280, dynamic composition. "
            "Multiple overlapping panels showing: a blind girl reading braille, "
            "a guide dog's paw print turning into something sinister, "
            "a younger sister's desperate face. Dramatic screentone shading, "
            "speed lines. No text."
        ),
        "fx_template": "onestory",
        "fx_prompt": "Continuous story effect, panels flowing into each other",
    },
]


def generate_spec(drama_name: str, output_dir: str) -> dict:
    """生成 10 组封面视频的 ImageGen + video-fx 参数规格。"""
    spec = {
        "drama_name": drama_name,
        "generated_at": datetime.now().isoformat(),
        "total_count": len(COVER_STYLES),
        "output_size": "720x1280",
        "fps": 30,
        "duration_seconds": 10,
        "cover_videos": []
    }

    for style in COVER_STYLES:
        spec["cover_videos"].append({
            "id": style["id"],
            "global_index": 200 + style["id"],  # 序号 201-210
            "style_name": style["style_name"],
            "image_prompt": style["image_prompt"],
            "fx_template": style["fx_template"],
            "fx_prompt": style["fx_prompt"],
            "image_output": None,   # 由 ImageGen 返回
            "video_output": None,   # 由 video-fx 返回
            "final_output": None,   # 叠加 CTA 后的最终文件
            "cta_decision": None,   # smart_cta_placement 检测结果
        })

    spec_path = Path(output_dir)
    if spec_path.is_dir():
        spec_path = spec_path / "cover_video_spec.json"
    spec_path.parent.mkdir(parents=True, exist_ok=True)
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)

    print(f"✅ 已生成 10 组封面视频参数规格: {spec_path}")
    print(f"   共 {len(COVER_STYLES)} 组 (ImageGen prompt + video-fx template)")
    return spec


def apply_cta_to_video(spec_path: str, voiceover_path: str,
                       output_dir: str, date_str: str,
                       abbr: str = "SYY") -> list:
    """
    对生成的封面视频叠加 CTA 文字（智能避让）并命名。

    前置条件：spec JSON 中每条 cover_video 的 video_output 字段已填入生成视频路径。
    """
    with open(spec_path, "r", encoding="utf-8") as f:
        spec = json.load(f)

    drama_name = spec["drama_name"]
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    # 导入智能CTA检测
    script_dir = Path(__file__).parent
    sys.path.insert(0, str(script_dir))

    results = []
    for cv in spec["cover_videos"]:
        video_path = cv.get("video_output")
        if not video_path or not Path(video_path).exists():
            print(f"⚠️  序号 {cv['global_index']}: video_output 缺失或文件不存在，跳过")
            continue

        # Step 1: 智能 CTA 检测
        try:
            from smart_cta_placement import analyze_frame, extract_keyframe
            frame_path = extract_keyframe(video_path)
            cta_result = analyze_frame(frame_path)
            cv["cta_decision"] = cta_result["decision"]
            print(f"   [{cv['global_index']}] CTA检测: {cta_result['decision']['placement']} "
                  f"→ {cta_result['decision']['reason']}")
        except Exception as e:
            print(f"   [{cv['global_index']}] CTA检测失败: {e}, 使用默认底部")
            cv["cta_decision"] = {"placement": "bottom", "cta_y_px": 1050}

        # Step 2: 命名
        out_name = (
            f"{drama_name}-{date_str}-10秒封面素材-{abbr}-{cv['global_index']}.mp4"
        )
        out_path = output_dir / out_name

        # Step 3: 叠加 CTA + 口播（调用 FFmpeg）
        cta_y = cv["cta_decision"]["cta_y_px"]
        placement = cv["cta_decision"]["placement"]

        if placement == "skip_text":
            # 仅叠加口播，不叠加文字
            ffmpeg_cta_cmd = _build_ffmpeg_cta(
                video_path, voiceover_path, out_path,
                add_text=False, cta_y=cta_y
            )
        else:
            # 叠加文字 + 口播
            ffmpeg_cta_cmd = _build_ffmpeg_cta(
                video_path, voiceover_path, out_path,
                add_text=True, cta_y=cta_y
            )

        print(f"   [{cv['global_index']}] 渲染: {out_name}")
        result = subprocess.run(ffmpeg_cta_cmd, capture_output=True, text=True)
        if result.returncode == 0:
            cv["final_output"] = str(out_path)
            results.append(str(out_path))
            print(f"   [{cv['global_index']}] ✅ 完成")
        else:
            print(f"   [{cv['global_index']}] ❌ 失败: {result.stderr[-200:]}")

    # 更新 spec
    with open(spec_path, "w", encoding="utf-8") as f:
        json.dump(spec, f, ensure_ascii=False, indent=2)

    print(f"\n✅ apply-cta 完成: {len(results)}/10 条")
    return results


def _build_ffmpeg_cta(video_path, voiceover_path, output_path,
                      add_text=True, cta_y=1050):
    """构建 FFmpeg CTA 叠加命令。"""
    # 文字滤镜
    text_filter = ""
    if add_text:
        text_filter = (
            f",drawtext=text='Watch the next episodes':"
            f"fontsize=28:fontcolor=white:borderw=2:bordercolor=black:"
            f"x=(w-text_w)/2:y={cta_y - 60}:enable='gte(t,0.5)':"
            f"fontfile=/Windows/Fonts/arial.ttf,"
            f"drawtext=text='for':"
            f"fontsize=24:fontcolor=white:borderw=2:bordercolor=black:"
            f"x=(w-text_w)/2:y={cta_y - 15}:enable='gte(t,0.5)':"
            f"fontfile=/Windows/Fonts/arial.ttf,"
            f"drawtext=text='FREE':"
            f"fontsize=36:fontcolor=yellow:borderw=3:bordercolor=black:"
            f"x=(w-text_w)/2:y={cta_y + 30}:enable='gte(t,0.5)':"
            f"fontfile=/Windows/Fonts/arial.ttf"
        )

    # 音轨混合（原视频音轨 + 口播）
    return [
        "ffmpeg", "-y",
        "-i", str(video_path),
        "-i", str(voiceover_path),
        "-filter_complex",
        f"[0:v]{text_filter}[v];"
        f"[1:a]adelay=500|500[a1];"
        f"[0:a][a1]amix=inputs=2:duration=first:dropout_transition=2[a]",
        "-map", "[v]",
        "-map", "[a]",
        "-c:v", "libx264", "-preset", "fast", "-crf", "20",
        "-c:a", "aac", "-b:a", "128k",
        "-r", "30",
        str(output_path)
    ]


# ── CLI ──────────────────────────────────────────────────────────────────
if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="AI 图生视频封面素材生成器"
    )
    subparsers = parser.add_subparsers(dest="command")

    # spec 子命令
    spec_parser = subparsers.add_parser("spec", help="生成 ImageGen + video-fx 参数规格")
    spec_parser.add_argument("--drama", required=True, help="剧名")
    spec_parser.add_argument("--output", default="cover_video_spec.json", help="输出 spec JSON 路径")

    # apply-cta 子命令
    apply_parser = subparsers.add_parser("apply-cta", help="对生成的视频叠加 CTA 并命名")
    apply_parser.add_argument("--spec", required=True, help="spec JSON 路径")
    apply_parser.add_argument("--voiceover", required=True, help="口播音轨路径 (AAC/MP3)")
    apply_parser.add_argument("--output-dir", required=True, help="最终输出目录")
    apply_parser.add_argument("--date", required=True, help="日期 YYYY.MM.DD")
    apply_parser.add_argument("--abbr", default="SYY", help="人名缩写")

    args = parser.parse_args()

    if args.command == "spec":
        generate_spec(args.drama, Path(args.output).parent)
    elif args.command == "apply-cta":
        apply_cta_to_video(args.spec, args.voiceover, args.output_dir,
                           args.date, args.abbr)
    else:
        parser.print_help()