# -*- coding: utf-8 -*-
"""脚本导演裁决流水线：生成三版候选 → 对照抽帧图裁决 → 输出定稿脚本。

用法:
  python judge_pipeline.py candidates  <工作目录> <场景描述文件> <抽帧帧号列表,如 1,6,11> [--models qwen4-max,doubao-seed-2-0-pro,qwen3.8-max]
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
# 三版候选必须来自三家不同厂商的视觉模型，避免同源模型"同错"。
# 实测支持图像输入(2026-12-07)：qwen4-max(3.4s) / doubao-seed-2-0-pro(10.9s) / qwen3.8-max(11.6s) / doubao-seed-2-1-pro(53.9s)
# 实测不支持图像：glm-5.2（仅文本）、qwen3.7-max（content 结构不符）、deepseek-flash（图能读但答案是思维链，易截断）
DEFAULT_MODELS = ["qwen4-max", "doubao-seed-2-0-pro", "qwen3.8-max"]
# 降级池：按顺序尝试，绝不重复使用已在其他通道用过的模型
FALLBACK_POOL = ["doubao-seed-2-0-lite", "doubao-seed-2-1-pro", "qwen4-max", "qwen3.8-max"]
# 只出 reasoning_content 不出 content 的模型，需要单独提取
REASONING_ONLY_MODELS = {"deepseek-flash"}
# 三版视角统一锚定「还原原片」：三版的差异只能来自模型对画面的观察粒度，
# 不允许任何一版改写原片的情绪、色调、镜头语言——那是创作，不是复刻。
# 三版差异通过「侧重观察维度」实现，全部以画面事实为唯一依据。
ANGLES = [
    ("还原-人物动作",
     "严格忠实原片画面，观察重点放在人物与动作：画面里有几个人、各自服装颜色与款式、"
     "具体肢体动作的起止姿态、人物之间的相对位置与距离、面部朝向。"),
    ("还原-场景道具",
     "严格忠实原片画面，观察重点放在场景与道具：环境空间类型、建筑/地形/材质、"
     "关键道具的形状与位置、光源方向与色温、背景层次与景深。"),
    ("还原-机位构图",
     "严格忠实原片画面，观察重点放在机位与构图：景别、机位高度与角度、画面主体在画幅中的位置、"
     "构图分割线与透视关系、镜头是否运动及其方向。"),
]
# 三版共用的还原铁律，三段提示都必须附加，防止模型把复刻写成再创作
RESTORE_RULES = (
    "\n【复刻铁律，优先级高于一切】\n"
    "1. 你是在为「一比一还原原片」写分镜，不是在创作新片。\n"
    "2. 只能写抽帧画面中肉眼可见的事实；画面里没有的人物、物体、动作、光线一律不得出现。\n"
    "3. 不得强化情绪、不得改色调、不得加运镜设计、不得改节奏——原片是什么样，就写什么样。\n"
    "4. 画面看不清楚的地方，写「画面不清晰，按原片保留」，不要用想象填补。\n"
)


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
    last_err = None
    for attempt in range(3):
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                resp = json.loads(r.read().decode("utf-8"))
            break
        except Exception as e:
            last_err = e
            time.sleep(5 * (attempt + 1))
    else:
        raise RuntimeError("%s 调用失败: %s" % (mid, str(last_err)[:120]))
    msg = resp["choices"][0]["message"]
    text = (msg.get("content") or "").strip()
    reasoning = msg.get("reasoning_content") or ""
    if mid in REASONING_ONLY_MODELS or (not text and reasoning):
        # 这类模型思维链写在 reasoning_content，content 可能为空或被截断
        text = _strip_reasoning(reasoning, max_tokens=max_tokens)
    if not text:
        raise RuntimeError("%s 返回空内容" % mid)
    return text


def _strip_reasoning(raw, max_tokens=2500):
    """从思维链文本里提取最终答案。

    思维链模型常常在分析阶段就耗尽 max_tokens，拿不到正式答案，
    但分析文本里的「草稿/最终」段落通常已含可用描述，这里按优先级抽取。
    """
    import re
    if not raw:
        return ""
    # 1) 优先取最后一个代码块
    blocks = re.findall(r"```(?:\w+)?\s*\n(.*?)```", raw, re.S)
    if blocks:
        return blocks[-1].strip()
    # 2) 找「最终脚本」「最终版本」「定稿」等标记之后的内容
    for kw in ["最终脚本", "最终版本", "定稿", "正式脚本", "输出脚本"]:
        idx = raw.rfind(kw)
        if idx > 0:
            seg = raw[idx + len(kw):].lstrip(" ：:*\n")
            seg = seg.strip()
            if len(seg) > 80:
                return seg
    # 3) 找最后一个「景别…」开头的成段正文
    m = list(re.finditer(r"(景别|特写|中景|全景|近景)[^\n]{0,60}\n", raw))
    if m:
        return raw[m[-1].start():].strip()
    # 4) 兜底：取最后 40 行
    lines = [l.rstrip() for l in raw.strip().splitlines()]
    return "\n".join(lines[-40:]).strip()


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
    used_models = set()
    for i, (angle_name, angle_desc) in enumerate(ANGLES):
        mid = models[i] if i < len(models) else models[-1]
        prompt = (
            "你是视频复刻脚本导演助理。下面是某镜头/场景的原始设定以及该场景的%d张连续抽帧画面。\n\n"
            "【场景设定】\n%s\n\n"
            "【本次写作视角：%s】%s\n"
            "%s\n"
            "请基于抽帧画面与场景设定，写一条可直接用于视频生成的分镜脚本（中文）。要求：\n"
            "1. 开头一行写：景别｜机位｜时长X秒；\n"
            "2. 正文按时间顺序描述画面：人物及服装颜色、动作、场景、光线、机位；\n"
            "3. 严格依据抽帧画面事实，不臆造画面中没有的人物或物体；\n"
            "4. 只输出脚本正文，不要解释、不要代码块标记。"
            % (len(indexes), desc, angle_name, angle_desc, RESTORE_RULES)
        )
        messages = image_content(work, indexes, prompt)
        # 依次尝试：指定模型 → 降级池；已用过的模型跳过，保证三版不同源
        queue = [mid] + [x for x in FALLBACK_POOL if x != mid]
        last_err = None
        got = None
        for attempt_mid in queue:
            if attempt_mid in used_models:
                continue
            try:
                text = call_chat(attempt_mid, models_cfg, messages, temperature=0.7)
                if text and text.strip():
                    got = (attempt_mid, text.strip())
                    last_err = None
                    break
            except Exception as e:
                last_err = str(e)[:150]
        if got:
            used_models.add(got[0])
            candidates.append({
                "index": i + 1,
                "model": got[0],
                "angle": angle_name,
                "script": got[1],
            })
            print("候选%d 生成成功 (%s/%s)" % (i + 1, got[0], angle_name), flush=True)
        else:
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

    # 判定三/两版是否一致（阈值 0.82）——只作为给导演的「风险提示」，不作为跳过导演的依据。
    # 两版相同最危险（同一处错误被锁死），必须让导演对照抽帧图再复核一遍。
    sims = []
    for i in range(len(cands)):
        for j in range(i + 1, len(cands)):
            sims.append((i, j, similarity(cands[i]["script"], cands[j]["script"])))
    same_pairs = [(i, j) for i, j, s in sims if s >= 0.82]
    all_same = len(same_pairs) == len(sims)
    two_same = bool(same_pairs) and not all_same

    if all_same:
        verdict = "all_same_with_optimization"
    elif two_same:
        verdict = "two_same_one_diff"
    else:
        verdict = "all_different"

    # 一致性只用来生成朝向导演的提示，不改变「导演必经」这一条
    if all_same:
        sim_note = "三版高度相似（字符级 Jaccard ≥ 0.82），三个模型很可能在同一个地方一起看错，务必逐项比对抽帧图。"
    elif two_same:
        pair = same_pairs[0]
        sim_note = ("第%d版与第%d版高度相似（Jaccard ≥ 0.82），相同的两版最可能一起看错，"
                    "**不得因为两版一致就直接采信**，必须对照抽帧图核验这两版共有的每个画面事实。"
                    % (pair[0] + 1, pair[1] + 1))
    else:
        sim_note = "三版各不相同，逐版比对抽帧图。"

    listing = "\n\n".join(
        "=== 候选%d（%s / %s）===\n%s" % (c["index"], c["model"], c["angle"], c["script"])
        for c in cands
    )
    directive = (
        "你是本片导演，必须亲自介入终审，不存在跳过你的情况。\n"
        "【一致性提示】%s\n\n"
        "【终审四步，必须全部走完】\n"
        "1. 先不看候选稿，自己对着抽帧画面逐帧列出画面事实：人物数量与服装、动作起止、场景、道具、光线、景别机位。\n"
        "2. 拿这份事实清单逐条比对各候选稿，标出「画面有但某版漏了」「画面没有但某版编了」的项目。\n"
        "3. 选出一版作为底稿——判据只有一个：谁更接近原片，不是谁写得更漂亮、更有感染力。\n"
        "4. 在底稿上修正事实错误，输出定稿。\n\n"
        "【优化点写法强制格式】\n"
        "optimization_point 必须写成：先陈述原片可见事实（帧号 + 看到什么），再写原稿怎么错、改成什么。\n"
        "例：「帧3 女子右手握着发光短剑，剑尖朝下；候选2 写成『长矛』，改为『发光短剑』」。\n"
        "若无事实错误、可原样复刻，写空字符串。禁止写「建议加强情绪」「可以优化运镜」这类创作性建议。"
        % sim_note
    )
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
    for mid in ["doubao-seed-2-0-pro", "qwen4-max", "qwen3.8-max"]:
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
        "same_pairs": [[i + 1, j + 1] for i, j in same_pairs],
        "reason": data.get("reason", ""),
        "optimization_point": data.get("optimization_point", ""),
        "final_script": data.get("final_script") or cands[int(data.get("best", 1)) - 1]["script"],
    }
    print("判定：%s → 导演选定第%d版（导演必经）" % (verdict, result["best_index"]))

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
