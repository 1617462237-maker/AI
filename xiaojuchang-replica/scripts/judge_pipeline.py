# -*- coding: utf-8 -*-
"""脚本导演裁决流水线：生成三版候选 → 对照抽帧图裁决 → 输出定稿脚本。

用法:
  python judge_pipeline.py candidates  <工作目录> <场景描述文件> <抽帧帧号列表,如 1,6,11> [--models qwen4-max,qwen3.8-max,doubao-seed-2-0-pro]
  python judge_pipeline.py judge        <工作目录> <抽帧帧号列表,如 1,6,11>
  python judge_pipeline.py review       <工作目录>              # 打印裁决结果与定稿脚本
  python judge_pipeline.py run          <工作目录> <场景描述文件> <抽帧帧号列表> [--models ...]   # candidates+judge 一次跑完

产物（存于工作目录）:
  candidates.json     三版候选脚本（每版含来源模型/提示视角/脚本正文）
  judge_result.json   裁决结果（判定类型/best索引/导演理由/优化点/定稿脚本）
  final_script.txt    定稿脚本（供下一步生成使用）
"""
import base64
import json
import os
import sys
import time
import urllib.error
import urllib.request

MODELS_PATH = r"C:/Users/HP/.workbuddy/models.json"
FRAME_DIR = "frames"   # 本 Skill 抽帧目录；可设环境变量 RC_FRAME_DIR 覆盖
# 默认视觉模型通道。已知 qwen4-max / qwen3.8-max 稳定支持图；
# 第三通道可换其他 supportsImages=true 模型，失败时自动降级为同一模型换提示视角。
DEFAULT_MODELS = ["qwen4-max", "qwen3.8-max", "qwen4-max"]
# 三种提示视角：让三版产出有实质差异，便于比对裁决
ANGLES = [
    ("忠实还原", "严格忠实原片画面：只描述抽帧图中肉眼可见的人物、动作、场景、机位，不添加任何想象元素。"),
    ("情绪强化", "在忠实画面的基础上，强化人物情绪、光线氛围与节奏感，让脚本更有感染力，但不得改变画面事实。"),
    ("镜头语言", "以专业摄影/剪辑视角写脚本：明确景别、机位、运镜、转场与画面构图，动作描述精炼，画面事实优先。"),
]


def _init_frame_dir():
    global FRAME_DIR
    FRAME_DIR = os.environ.get("RC_FRAME_DIR") or FRAME_DIR


def load_models():
    with open(MODELS_PATH, encoding="utf-8") as f:
        return json.load(f)


def model_entry(mid, models):
    for m in models:
        if m["id"] == mid:
            return m
    raise KeyError(mid)


def call_chat(mid, models, messages, max_tokens=2500, temperature=0.7, timeout=300):
    m = model_entry(mid, models)
    payload = {
        "model": m["id"],
        "messages": messages,
        "max_tokens": max_tokens,
        "temperature": temperature,
    }
    req = urllib.request.Request(
        m["url"],
        data=json.dumps(payload).encode("utf-8"),
        headers={"Authorization": "Bearer " + m["apiKey"], "Content-Type": "application/json"},
    )
    with urllib.request.urlopen(req, timeout=timeout) as r:
        resp = json.loads(r.read().decode("utf-8"))
    return resp["choices"][0]["message"]["content"]


def frames_to_datauri(work, indexes):
    """把抽帧帧编码为 base64 data URI。优先 frames5/small/，其次 frames5/。"""
    out = []
    for idx in indexes:
        name = "f_%03d.jpg" % idx
        p = os.path.join(work, FRAME_DIR, "small", name)
        if not os.path.exists(p):
            p = os.path.join(work, FRAME_DIR, name)
        with open(p, "rb") as f:
            out.append((idx, "data:image/jpeg;base64," + base64.b64encode(f.read()).decode("ascii")))
    return out


def image_content(work, indexes, text):
    content = [{"type": "text", "text": text}]
    for idx, uri in frames_to_datauri(work, indexes):
        content.append({"type": "text", "text": "[帧 %d]" % idx})
        content.append({"type": "image_url", "image_url": {"url": uri}})
    return [{"role": "user", "content": content}]


def cmd_candidates(work, desc_file, indexes, models):
    models_cfg = load_models()
    desc = open(desc_file, encoding="utf-8").read()
    candidates = []
    for i, (angle_name, angle_desc) in enumerate(ANGLES):
        mid = models[i] if i < len(models) else models[-1]
        prompt = (
            "你是视频复刻脚本导演助理。下面是某镜头/场景的原始设定以及该场景的%d张连续抽帧画面。\n\n"
            "【场景设定】\n%s\n\n"
            "【本次写作视角：%s】%s\n\n"
            "请基于抽帧画面与场景设定，写一条可直接用于视频生成的分镜脚本（中文）。要求：\n"
            "1. 开头一行写：景别｜机位｜时长X秒；\n"
            "2. 正文按时间顺序描述画面：人物及服装颜色、动作、场景、光线、机位；\n"
            "3. 严格依据抽帧画面事实，不臆造画面中没有的人物或物体；\n"
            "4. 只输出脚本正文，不要解释、不要代码块标记。"
            % (len(indexes), desc, angle_name, angle_desc)
        )
        messages = image_content(work, indexes, prompt)
        last_err = None
        for attempt in range(2):
            try:
                text = call_chat(mid, models_cfg, messages, temperature=0.7)
                if text and text.strip():
                    candidates.append({
                        "index": i + 1,
                        "model": mid,
                        "angle": angle_name,
                        "script": text.strip(),
                    })
                    print("候选%d 生成成功 (%s/%s)" % (i + 1, mid, angle_name), flush=True)
                    last_err = None
                    break
            except Exception as e:
                last_err = str(e)[:150]
                # 失败时降级到 qwen4-max 换提示视角
                mid = "qwen4-max"
        if last_err:
            print("候选%d 失败: %s" % (i + 1, last_err), flush=True)
    if len(candidates) < 2:
        print("候选不足2版，无法裁决")
        sys.exit(1)
    json.dump(candidates, open(os.path.join(work, "candidates.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    print("已写入 candidates.json，共%d版" % len(candidates))


def normalize(s):
    import re
    s = re.sub(r"[\s，。、；：！？“”\"'‘’（）()\[\]｜|]", "", s)
    return s


def similarity(a, b):
    """字符级 Jaccard 相似度。"""
    sa, sb = set(normalize(a)), set(normalize(b))
    if not sa and not sb:
        return 1.0
    return len(sa & sb) / float(len(sa | sb))


def cmd_judge(work, indexes):
    models_cfg = load_models()
    cands = json.load(open(os.path.join(work, "candidates.json"), encoding="utf-8"))
    if len(cands) < 2:
        print("候选不足")
        sys.exit(1)

    # 判定三/两版是否一致（阈值 0.82）
    sims = []
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            sims.append((i, j, similarity(cands[i]["script"], cands[j]["script"])))
    same_pairs = [(i, j) for i, j, s in sims if s >= 0.82]
    all_same = len(same_pairs) == len(sims)
    two_same = bool(same_pairs) and not all_same

    if two_same:
        # 取两个相同的那条脚本（取序号靠前的代表）
        i, j = same_pairs[0]
        picked = cands[i]
        result = {
            "verdict": "two_same_one_diff",
            "same_pair": [i + 1, j + 1],
            "best_index": i + 1,
            "director_used": False,
            "reason": "两版脚本高度一致，按规则取相同的两版之一，无需导演裁决。",
            "optimization_point": "",
            "final_script": picked["script"],
        }
        print("判定：两同一异 → 取第%d版" % (i + 1))
    else:
        # 三个都不同 或 三个都相同 → 交导演 Skill 对照抽帧图裁决/优化
        listing = "\n\n".join(
            "=== 候选%d（%s / %s）===\n%s" % (c["index"], c["model"], c["angle"], c["script"])
            for c in cands
        )
        if all_same:
            directive = (
                "三版脚本内容相同或高度相似。作为导演，请先对照抽帧画面，"
                "从三版中选出最贴合画面的一版，然后提出**恰好一个**具体优化点（必须基于抽帧画面中可见的事实，"
                "例如某个人物动作/某个道具/光线/机位被脚本遗漏或写错），并给出按该优化点修订后的最终脚本。"
            )
            verdict = "all_same_with_optimization"
        else:
            directive = (
                "三版脚本各不相同。作为导演，请对照抽帧画面逐版评估，选出最忠实于画面、"
                "最适合生成复刻的一版，并说明理由。不要提出优化点，直接输出该版脚本作为最终脚本。"
            )
            verdict = "all_different"
        prompt = (
            "你是资深影视导演，负责视频复刻的脚本终审。下面是%d张该场景的连续抽帧画面，以及三个候选脚本。\n\n"
            "【抽帧画面】共%d帧，按时间顺序排列。\n"
            "【候选脚本】\n%s\n\n"
            "【你的任务】\n%s\n\n"
            "输出严格 JSON（不要代码块标记、不要其他文字）：\n"
            '{"best":候选序号整数,"reason":"裁决理由（含画面依据）",'
            '"optimization_point":"优化点（无则空字符串）","final_script":"最终脚本全文"}'
            % (len(indexes), len(indexes), listing, directive)
        )
        messages = image_content(work, indexes, prompt)
        text = None
        last_err = None
        for mid in ["qwen4-max", "qwen3.8-max"]:
            try:
                text = call_chat(mid, models_cfg, messages, max_tokens=3500, temperature=0.3)
                break
            except Exception as e:
                last_err = str(e)[:150]
        if text is None:
            print("导演裁决调用失败: %s" % last_err)
            sys.exit(1)
        data = _parse_json(text)
        if not data or "best" not in data:
            print("导演输出解析失败，原始返回: %s" % text[:500])
            sys.exit(1)
        result = {
            "verdict": verdict,
            "best_index": int(data.get("best", 1)),
            "director_used": True,
            "reason": data.get("reason", ""),
            "optimization_point": data.get("optimization_point", ""),
            "final_script": data.get("final_script") or cands[int(data.get("best", 1)) - 1]["script"],
        }
        print("判定：%s → 导演选定第%d版" % (verdict, result["best_index"]))

    json.dump(result, open(os.path.join(work, "judge_result.json"), "w", encoding="utf-8"),
              ensure_ascii=False, indent=1)
    open(os.path.join(work, "final_script.txt"), "w", encoding="utf-8").write(result["final_script"])
    print("已写入 judge_result.json 与 final_script.txt")


def _parse_json(text):
    import re
    m = re.search(r"\{.*\}", text, re.S)
    if not m:
        return None
    try:
        return json.loads(m.group(0))
    except Exception:
        return None


def cmd_review(work):
    p = os.path.join(work, "judge_result.json")
    if not os.path.exists(p):
        print("无裁决结果")
        sys.exit(1)
    d = json.load(open(p, encoding="utf-8"))
    print("判定类型:", d["verdict"])
    print("选定版本:", d["best_index"])
    print("导演参与:", d["director_used"])
    print("理由:", d["reason"])
    if d.get("optimization_point"):
        print("优化点:", d["optimization_point"])
    print("-" * 40)
    print(d["final_script"])


if __name__ == "__main__":
    if len(sys.argv) < 3:
        print(__doc__)
        sys.exit(1)
    cmd, work = sys.argv[1], sys.argv[2]
    work = os.path.abspath(work)
    _init_frame_dir()
    if cmd == "review":
        cmd_review(work)
        sys.exit(0)
    if cmd == "judge":
        # judge <工作目录> <帧号列表>
        indexes = [int(x) for x in sys.argv[3].split(",")]
        cmd_judge(work, indexes)
        sys.exit(0)
    if cmd not in ("candidates", "run"):
        print(__doc__)
        sys.exit(1)
    # candidates/run <工作目录> <场景描述文件> <帧号列表>
    desc_file = sys.argv[3]
    indexes = [int(x) for x in sys.argv[4].split(",")]
    models = DEFAULT_MODELS
    if "--models" in sys.argv:
        models = sys.argv[sys.argv.index("--models") + 1].split(",")
    if cmd == "candidates":
        cmd_candidates(work, desc_file, indexes, models)
    else:
        cmd_candidates(work, desc_file, indexes, models)
        cmd_judge(work, indexes)
        cmd_review(work)
