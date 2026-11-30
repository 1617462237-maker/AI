#!/usr/bin/env python3
"""
MoHub Image Generator — 统一图生通道
将 MoHub 的全部图生模型封装为一个命令行工具，以后生成图片优先走这里。

用法:
    mohub-image-gen "一只可爱的橘猫"                          # 默认用最优模型
    mohub-image-gen "赛博朋克城市" -m qwen-image-3.0         # 指定模型
    mohub-image-gen "星空" -s 1792x1024 -o ~/Desktop         # 指定尺寸和输出目录
    mohub-image-gen --list-models                             # 列出可用模型

默认模型优先级: seedream-5.0-pro > qwen-image-3.0 > gpt-image-2 > seedream-4.0-pro
"""

import os
import sys
import json
import time
import argparse
import urllib.request
import urllib.error
from pathlib import Path
from datetime import datetime

# ─── 配置 ─────────────────────────────────────────────
API_BASE = "https://nxxt.adsl.cn/v1"
API_KEY_ENV = "COPILOT_PROVIDER_API_KEY"
OUTPUT_DIR_DEFAULT = os.path.join(os.path.expanduser("~"), "WorkBuddy", "generated-images")

# 图生模型优先级（从高到低）
IMAGE_MODELS = [
    {
        "id": "doubao-seedream-5-0-pro",
        "name": "Seedream 5.0 Pro",
        "vendor": "字节豆包",
        "default_size": "1024x1024",
        "sizes": ["1024x1024", "1024x1536", "1536x1024", "2048x2048"],
        "note": "旗舰画质，推荐首选"
    },
    {
        "id": "qwen-image-3.0",
        "name": "Qwen Image 3.0",
        "vendor": "阿里通义",
        "default_size": "1024x1024",
        "sizes": ["1024x1024"],
        "note": "中文理解强"
    },
    {
        "id": "gpt-image-2",
        "name": "GPT Image 2",
        "vendor": "OpenAI",
        "default_size": "1024x1024",
        "sizes": ["1024x1024", "1024x1536", "1536x1024"],
        "note": "原生图生"
    },
    {
        "id": "doubao-seedream-5-0-lite",
        "name": "Seedream 5.0 Lite",
        "vendor": "字节豆包",
        "default_size": "1024x1024",
        "sizes": ["1024x1024"],
        "note": "快速轻量版"
    },
    {
        "id": "doubao-seedream-5-0-flash",
        "name": "Seedream 5.0 Flash",
        "vendor": "字节豆包",
        "default_size": "1024x1024",
        "sizes": ["1024x1024"],
        "note": "极速版"
    },
    {
        "id": "doubao-seedream-4-0",
        "name": "Seedream 4.0",
        "vendor": "字节豆包",
        "default_size": "1024x1024",
        "sizes": ["1024x1024"],
        "note": "上一代"
    },
]


def get_api_key():
    key = os.environ.get(API_KEY_ENV)
    if not key:
        # fallback: try loading from .zshrc
        zshrc = os.path.expanduser("~/.zshrc")
        if os.path.exists(zshrc):
            with open(zshrc) as f:
                for line in f:
                    if f"export {API_KEY_ENV}=" in line:
                        key = line.split("=", 1)[1].strip().strip('"').strip("'")
                        break
    if not key:
        print(f"❌ 未找到 API Key。请设置环境变量 {API_KEY_ENV}", file=sys.stderr)
        sys.exit(1)
    return key


def find_model(model_id):
    for m in IMAGE_MODELS:
        if m["id"] == model_id:
            return m
    return None


def generate_image(prompt, model_id, size, output_dir, quality=None, n=1):
    """调用 MoHub /v1/images/generations 生成图片"""
    api_key = get_api_key()
    model = find_model(model_id)
    if not model:
        print(f"❌ 未知模型: {model_id}", file=sys.stderr)
        return None

    print(f"🎨 模型: {model['name']} ({model['vendor']})")
    print(f"📝 提示词: {prompt}")
    print(f"📐 尺寸: {size}")
    print(f"⏳ 生成中...", end="", flush=True)

    payload = {
        "model": model_id,
        "prompt": prompt,
        "n": n,
        "size": size,
    }

    req = urllib.request.Request(
        f"{API_BASE}/images/generations",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
    )

    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            result = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as e:
        body = e.read().decode("utf-8", errors="replace")
        print(f"\r❌ HTTP {e.code}: {body[:300]}", file=sys.stderr)
        return None
    except Exception as e:
        print(f"\r❌ 请求失败: {e}", file=sys.stderr)
        return None

    # 解析结果
    images = []
    if "data" in result:
        for item in result["data"]:
            url = item.get("url") or item.get("b64_json")
            if url:
                images.append(url)

    if not images:
        print(f"\r❌ 响应中无图片 URL:\n{json.dumps(result, ensure_ascii=False)[:500]}", file=sys.stderr)
        return None

    print(f"\r✅ 生成成功！共 {len(images)} 张")

    # 下载图片
    os.makedirs(output_dir, exist_ok=True)
    saved_paths = []

    for i, url in enumerate(images):
        ts = datetime.now().strftime("%Y%m%d-%H%M%S")

        # Determine if it's a data URL, raw base64, or HTTP URL
        if url.startswith("data:"):
            # base64 data URL — decode and save
            ext = ".png"
            if "image/jpeg" in url[:50]:
                ext = ".jpg"
            elif "image/png" in url[:50]:
                ext = ".png"
            elif "image/webp" in url[:50]:
                ext = ".webp"

            filename = f"mohub-{model_id}-{ts}-{i+1}{ext}"
            filepath = os.path.join(output_dir, filename)

            print(f"📥 解码 base64 data URL 第 {i+1}/{len(images)} 张", end="", flush=True)
            try:
                header, b64data = url.split(",", 1)
                import base64
                raw = base64.b64decode(b64data)
                with open(filepath, "wb") as f:
                    f.write(raw)
                size_kb = len(raw) // 1024
                print(f"\r📥 第 {i+1} 张已保存 ({size_kb} KB): {filepath}")
                saved_paths.append(filepath)
            except Exception as e:
                print(f"\r❌ 解码失败: {e}", file=sys.stderr)
            continue

        if url.startswith("http://") or url.startswith("https://"):
            # HTTP URL — download
            ext = ".png" if ".png" in url.split("?")[0] else ".jpg"
            filename = f"mohub-{model_id}-{ts}-{i+1}{ext}"
            filepath = os.path.join(output_dir, filename)

            print(f"📥 下载第 {i+1}/{len(images)} 张 → {filepath}", end="", flush=True)
            try:
                urllib.request.urlretrieve(url, filepath)
                size_kb = os.path.getsize(filepath) // 1024
                print(f"\r📥 第 {i+1} 张已保存 ({size_kb} KB): {filepath}")
                saved_paths.append(filepath)
            except Exception as e:
                print(f"\r❌ 下载失败: {e}", file=sys.stderr)
            continue

        # Fallback: raw base64 string (no prefix) — e.g., GPT Image 2 returns this
        # Detect by checking if it looks like base64 (no http, no data:)
        ext = ".png"  # default to PNG for raw base64
        filename = f"mohub-{model_id}-{ts}-{i+1}{ext}"
        filepath = os.path.join(output_dir, filename)

        print(f"📥 解码 raw base64 第 {i+1}/{len(images)} 张", end="", flush=True)
        try:
            import base64
            raw = base64.b64decode(url)
            with open(filepath, "wb") as f:
                f.write(raw)
            size_kb = len(raw) // 1024
            print(f"\r📥 第 {i+1} 张已保存 ({size_kb} KB): {filepath}")
            saved_paths.append(filepath)
        except Exception as e:
            print(f"\r❌ 解码失败: {e}", file=sys.stderr)

    return saved_paths


def list_models():
    print("🎨 MoHub 可用图生模型:\n")
    print(f"{'序号':<4} {'模型 ID':<32} {'厂商':<10} {'默认尺寸':<12} {'备注'}")
    print("-" * 80)
    for i, m in enumerate(IMAGE_MODELS, 1):
        star = " ⭐" if i == 1 else ""
        print(f"{i:<4} {m['id']:<32} {m['vendor']:<10} {m['default_size']:<12} {m['note']}{star}")
    print(f"\n默认使用: {IMAGE_MODELS[0]['id']} (序号 1)")


def main():
    parser = argparse.ArgumentParser(
        description="MoHub 统一图生通道 — 生成图片优先走 MoHub 模型",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
示例:
  %(prog)s "一只可爱的橘猫在窗台上"
  %(prog)s "赛博朋克夜景" -m qwen-image-3.0
  %(prog)s "宽幅风景" -s 1792x1024
  %(prog)s --list-models
        """,
    )
    parser.add_argument("prompt", nargs="?", help="图片描述提示词")
    parser.add_argument("-m", "--model", default=IMAGE_MODELS[0]["id"],
                        help=f"模型 ID (默认: {IMAGE_MODELS[0]['id']})")
    parser.add_argument("-s", "--size", help="图片尺寸，如 1024x1024")
    parser.add_argument("-o", "--output", default=OUTPUT_DIR_DEFAULT,
                        help=f"输出目录 (默认: {OUTPUT_DIR_DEFAULT})")
    parser.add_argument("-n", "--count", type=int, default=1, help="生成张数 (默认: 1)")
    parser.add_argument("--list-models", action="store_true", help="列出所有可用图生模型")
    parser.add_argument("-q", "--quality", choices=["low", "medium", "high"], default="high")

    args = parser.parse_args()

    if args.list_models:
        list_models()
        return

    if not args.prompt:
        parser.print_help()
        return

    model = find_model(args.model)
    if not model:
        print(f"❌ 未知模型: {args.model}\n用 --list-models 查看可用模型", file=sys.stderr)
        sys.exit(1)

    size = args.size or model["default_size"]

    paths = generate_image(
        prompt=args.prompt,
        model_id=args.model,
        size=size,
        output_dir=args.output,
        quality=args.quality,
        n=args.count,
    )

    if paths:
        print(f"\n🎉 完成！输出文件:")
        for p in paths:
            print(f"   {p}")
    else:
        sys.exit(1)


if __name__ == "__main__":
    main()