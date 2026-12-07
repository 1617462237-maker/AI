# -*- coding: utf-8 -*-
"""脚本导演裁决流水线：生成三版候选 → 对照帧序列裁决 → 输出定稿脚本。

v1.1 两条硬改造：
  ① 优化点逐条可校验——导演必须输出 optimization_items 数组，每项含
     frame / fact / draft_error / fix 四个字段 + 分号分隔的 optimization_point。
     逐条与原稿比对，条目被丢弃或 fix 不在定稿中则判不合格并重试。
  ② 动作证据带——导演除稀疏关键帧外，额外收到该镜的连续帧序列（密集帧），
     并须先写 motion_track 动作证据，再据动作方向比对候选稿；
     用于修正「相拥写成分开」「剑举起写成落下」这类动作反转。

用法:
  python judge_pipeline.py candidates  <工作目录> <场景描述文件> <抽帧帧号列表> [--models a,b,c]
  python judge_pipeline.py judge        <工作目录> <抽帧帧号列表> [--seq 帧号列表]
  python judge_pipeline.py review       <工作目录>
  python judge_pipeline.py run          <工作目录> <场景描述文件> <抽帧帧号列表> [--models ...]

产物（存于工作目录）:
  candidates.json     三版候选脚本（来源模型/观察视角/脚本正文）
  judge_result.json   裁决结果（判定类型/best索引/导演理由/优化点/动作证据/定稿脚本/自检）
  final_script.txt    定稿脚本（供下一步生成使用）
"""
import base64
import json
import os
import re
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

# ---------------- v1.1 动作证据带 ----------------
# 导演只看稀疏关键帧时，帧间运动信息会丢失（举起/落下、靠近/推开无法区分）。
# 因此把该镜的连续帧序列一并送入，并强制导演先写 motion_track 再裁决。
SEQ_MAX_FRAMES = 16      # 连续帧上限，避免多模态请求过大
SEQ_MIN_FRAMES = 4       # 少于 4 帧无法判断动作方向，退回关键帧模式
SEQ_RANGE_FPS = 5        # 抽帧帧率，用于把帧号换算成原片秒数


def _sniff(s):
    """判断字符串是否含可核验的实质内容（中文/英文/数字）。"""
    return bool(re.search(r"[0-9A-Za-z\u4e00-\u9fff]", s or ""))


def _bigrams(s):
    """去标点后取相邻双字组，用于宽松判断「该写法是否已进入定稿」。"""
    t = re.sub(r"[\s，。、；：！？“”\"'‘’（）()\[\]｜|—…·,.;:!?]", "", s or "")
    return {t[i:i + 2] for i in range(len(t) - 1)} if len(t) > 1 else ({t} if t else set())


def _overlap(a, b):
    """a 的二元组有多大比例出现在 b 里（0~1）。"""
    ga = _bigrams(a)
    if not ga:
        return 0.0
    return len(ga & _bigrams(b)) / float(len(ga))


def validate_items(items, final_script, min_overlap=0.34):
    """逐条校验导演的 optimization_items 是否真的落到了定稿里。

    返回 (ok, problems)。不合格的两类：
      - 空壳条目：frame/fact/draft_error/fix 任一为空或只有标点；
      - 被丢弃：该条的 fix 在定稿中的双字组覆盖率 < min_overlap，
        说明导演提了优化点却没有照改（上一版「只改一处就交付」的漏洞）。
    """
    problems = []
    empty_idx = []
    for i, it in enumerate(items or [], 1):
        fields = [str(it.get(k, "")).strip() for k in ("frame", "fact", "draft_error", "fix")]
        if not all(_sniff(f) for f in fields):
            empty_idx.append(i)
            continue
        cov = _overlap(fields[3], final_script)
        if cov < min_overlap:
            problems.append("第%d条优化点未落地到定稿（覆盖率 %.0f%%）：fix=「%s」"
                            % (i, cov * 100, fields[3][:40]))
    if empty_idx:
        problems.append("第%s条优化点字段缺失（frame/fact/draft_error/fix 须全部填写）"
                        % "、".join(str(x) for x in empty_idx))
    return (not problems), problems


def build_seq_indexes(work, key_indexes):
    """构造连续帧序列：以关键帧为锚，每秒取 2 帧（抽帧维度隔点），上限 SEQ_MAX_FRAMES。

    key_indexes 外的回退：若帧号不足 4 帧，返回空列表，调用方退回关键帧模式。
    """
    lo, hi = min(key_indexes), max(key_indexes)
    span = list(range(lo, hi + 1, 2))
    if len(span) < SEQ_MIN_FRAMES:
        span = list(range(lo, hi + 1))
    if len(span) > SEQ_MAX_FRAMES:
        step = (len(span) - 1) / float(SEQ_MAX_FRAMES - 1)
        span = sorted({span[int(round(i * step))] for i in range(SEQ_MAX_FRAMES)})
    # 剔除磁盘上不存在的帧，避免整条流水线因缺帧中断
    exist = []
    for n in span:
        p1 = os.path.join(work, FRAME_DIR, "small", "f_%03d.jpg" % n)
        p2 = os.path.join(work, FRAME_DIR, "f_%03d.jpg" % n)
        if os.path.exists(p1) or os.path.exists(p2):
            exist.append(n)
    return exist if len(exist) >= SEQ_MIN_FRAMES else []


def frames_to_datauri_marked(work, indexes):
    """编码帧并在每帧前标注时间码（秒），供导演判断动作方向。"""
    out = []
    for idx, uri in frames_to_datauri(work, indexes):
        sec = (idx - 1) / float(SEQ_RANGE_FPS)
        out.append((idx, sec, uri))
    return out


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


def image_content(work, indexes, text, with_timecode=False):
    content = [{"type": "text", "text": text}]
    if with_timecode:
        for idx, sec, uri in frames_to_datauri_marked(work, indexes):
            content.append({"type": "text", "text": "[帧 %d｜%.1f秒]" % (idx, sec)})
            content.append({"type": "image_url", "image_url": {"url": uri}})
        return [{"role": "user", "content": content}]
    for idx, uri in frames_to_datauri(work, indexes):
        content.append({"type": "text", "text": "[帧 %d]" % idx})
        content.append({"type": "image_url", "image_url": {"url": uri}})
    return [{"role": "user", "content": content}]


def _brief_dirs(work):
    """`work` 可能是单镜目录 judge/shotN，按 RC_WORK → 本目录 → 上级 → 上上级 逐层查找基准文件"""
    cands = []
    if os.environ.get("RC_WORK"):
        cands.append(os.environ["RC_WORK"])
    cands += [work, os.path.dirname(work), os.path.dirname(os.path.dirname(work))]
    return [os.path.abspath(p) for p in cands if p]


def _brief_path(work):
    for d in _brief_dirs(work):
        p = os.path.join(d, "replace_brief.md")
        if os.path.exists(p):
            return p
    return ""


def _forbid_terms(work):
    """从 replace_brief.md 的 `FORBID:` 行读取禁止残留的原片长相词（逗号分隔的字面量）"""
    p = _brief_path(work)
    if not p:
        return []
    for line in open(p, encoding="utf-8"):
        if line.strip().upper().startswith("FORBID:"):
            return [x.strip() for x in line.split(":", 1)[1].split(",") if x.strip()]
    return []


def _forbidden_hits(work, script):
    terms = _forbid_terms(work)
    return [t for t in terms if t and t in (script or "")]


def _replace_brief(work):
    """读取人物替换规则（任务根目录 replace_brief.md 优先，其次 ref.json 的 replace 名单）。
    返回给候选/导演共用的说明文本；没有替换需求时返回空串。"""
    p = _brief_path(work)
    if p:
        txt = open(p, encoding="utf-8").read().strip()
        if txt:
            return txt
    for d in _brief_dirs(work):
        try:
            ref = json.load(open(os.path.join(d, "ref.json"), encoding="utf-8"))
        except Exception:
            continue
        names = [str(x) for x in (ref.get("replace") or [])]
        if names:
            return ("需要替换的角色：%s。该角色的发型、脸型、五官、肤色、体型一律以参考图为准，"
                    "服装鞋袜以原片为准。" % "、".join(names))
    return ""


def cmd_candidates(work, desc_file, indexes, models):
    models_cfg = load_models()
    desc = open(desc_file, encoding="utf-8").read()
    brief = _replace_brief(work)
    candidates = []
    used_models = set()
    for i, (angle_name, angle_desc) in enumerate(ANGLES):
        mid = models[i] if i < len(models) else models[-1]
        prompt = (
            "你是视频复刻脚本导演助理。下面是某镜头/场景的原始设定以及该场景的%d张连续抽帧画面。\n\n"
            "【场景设定】\n%s\n\n"
            "%s"
            "【本次写作视角：%s】%s\n"
            "%s\n"
            "请基于抽帧画面与场景设定，写一条可直接用于视频生成的分镜脚本（中文）。要求：\n"
            "1. 开头一行写：景别｜机位｜时长X秒；\n"
            "2. 正文按时间顺序描述画面：人物及服装颜色、动作、场景、光线、机位；\n"
            "3. 严格依据抽帧画面事实，不臆造画面中没有的人物或物体；\n"
            "4. 只输出脚本正文，不要解释、不要代码块标记。"
            % (len(indexes), desc,
               ("【人物替换（优先于画面事实）】\n%s\n凡该角色的发型/脸型/五官/肤色，一律按替换后造型写，"
                "不要照抄原片人物的长相；服装鞋袜仍照原片写。\n\n" % brief) if brief else "",
               angle_name, angle_desc, RESTORE_RULES)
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


def cmd_judge(work, indexes, seq_indexes=None):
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
    # ---- 动作证据带：连续帧序列 + 强制 motion_track ----
    seq_indexes = seq_indexes or build_seq_indexes(work, indexes)
    seq_on = len(seq_indexes) >= SEQ_MIN_FRAMES
    if seq_on:
        frames_summary = ("关键帧 %d 张（用于画面事实）+ 连续帧序列 %d 张（用于动作方向，每帧带原片秒数）"
                          % (len(indexes), len(seq_indexes)))
        motion_directive = (
            "【第0步：动作证据（在写事实清单之前必须先做）】\n"
            "只依据带秒数的连续帧序列，按时间顺序写出 motion_track：每个动作主体的起始姿态→中间姿态→结束姿态，"
            "并明确方向（例如「左手由下向上抬起」「身体由分开转向贴合」「由远景推向近景」）。\n"
            "特别警惕三类动作反转：抬起/落下、靠近/分开、进入/离开。这三个方向一旦写反，画面意思就完全变了。\n"
            "比对候选稿时，动作方向必须与 motion_track 一致，不一致即为事实错误。\n\n"
        )
    else:
        frames_summary = "关键帧 %d 张（连续帧序列不可用，动作方向只能依据相邻关键帧推断，不确定处标注「不确定」）" % len(indexes)
        motion_directive = (
            "【第0步：动作证据】连续帧序列不可用。请依据现有关键帧写出 motion_track，"
            "凡两帧之间无法确定动作方向的，必须写「不确定」，不得猜测。\n\n"
        )

    brief = _replace_brief(work)
    replace_block = ""
    if brief:
        replace_block = (
            "【人物替换规则（最高优先级，与画面事实冲突时以本规则为准）】\n"
            "%s\n"
            "执行方式：\n"
            "1. 该角色的**发型、脸型、五官、肤色、体型**属于「待替换项」。候选稿写成替换后的造型是**正确**的，"
            "**不得判为事实错误，不得改回原片人物的长相**；即使原片帧里是另一种发色发型，也不许据此纠正。\n"
            "2. 该角色的**服装、鞋袜、动作、位置、朝向、道具**仍以原片帧为准，这些照常校验、照常纠错。\n"
            "3. 定稿里必须明确写出替换后造型（至少发型与脸型各一处），否则视为不合格。\n"
            "4. 其余人物（未被替换的角色）一律照原片写，不受本规则影响。\n\n"
        )

    directive = (
        "你是本片导演，必须亲自介入终审，不存在跳过你的情况。\n"
        "【一致性提示】%s\n\n"
        "%s"
        "@@REPLACE_BLOCK@@"
        "【终审四步，必须全部走完】\n"
        "1. 先不看候选稿，自己对着画面逐帧列出画面事实：人物数量与服装、动作起止、场景、道具、光线、景别机位。\n"
        "2. 拿这份事实清单逐条比对各候选稿，标出「画面有但某版漏了」「画面没有但某版编了」的项目。\n"
        "3. 选出一版作为底稿——判据只有一个：谁更接近原片，不是谁写得更漂亮、更有感染力。\n"
        "4. 在底稿上修正事实错误，输出定稿。**每一处事实错误都必须改完，不许只改一处就交付。**\n\n"
        "【优化点强制格式：逐条可核验】\n"
        "optimization_items 是数组，每一条事实错误对应一个对象，四个字段缺一不可：\n"
        '  {"frame":"帧号","fact":"该帧原片可见的事实","draft_error":"原稿错在哪（写明哪一版、原文怎么写的）","fix":"修正后应写成什么"}'
        "\n"
        "例：{\"frame\":\"帧3\",\"fact\":\"女子右手竖握发光短剑，剑尖朝下贴脸\","
        "\"draft_error\":\"候选2 写成『斜持长矛』\",\"fix\":\"发光短剑竖握贴脸、剑尖朝下\"}\n"
        "不要写成「一开场就举起剑」——开场姿态与结束姿态必须分开写清。\n"
        "optimization_point 是同一批优化点的展示文本，用分号「；」连接，条数与 optimization_items 必须一致。\n"
        "若画面事实无误、可原样复刻，两处都留空（optimization_items 为 []，optimization_point 为空字符串）。\n"
        "禁止写「建议加强情绪」「可以优化运镜」这类创作性建议。\n"
        "**你写的每一条 fix，必须真的出现在 final_script 里，否则视为不合格。**"
        % (sim_note, motion_directive)
    ).replace("@@REPLACE_BLOCK@@", replace_block)
    prompt = (
        "你是资深影视导演，负责视频复刻的脚本终审。以下是该场景的画面与三个候选脚本。\n\n"
        "【画面】%s，按时间顺序排列。\n"
        "【候选脚本】\n%s\n\n"
        "【你的任务】\n%s\n\n"
        "输出严格 JSON（不要代码块标记、不要其他文字）：\n"
        '{"motion_track":"动作证据（按秒数写方向）","best":候选序号整数,"reason":"裁决理由（含画面依据）",'
        '"optimization_items":[{"frame":"","fact":"","draft_error":"","fix":""}],'
        '"optimization_point":"分号连接的优化点","final_script":"最终脚本全文"}'
        % (frames_summary, listing, directive)
    )
    send_indexes = sorted(set(indexes) | set(seq_indexes)) if seq_on else indexes
    messages = image_content(work, send_indexes, prompt, with_timecode=seq_on)

    # 最多 3 轮：不合格就带着问题清单让导演重做，绝不静默放行
    data = None
    checks = []
    last_err = None
    for round_no in range(3):
        text = None
        for mid in ["doubao-seed-2-0-pro", "qwen4-max", "qwen3.8-max"]:
            try:
                text = call_chat(mid, models_cfg, messages, max_tokens=4000, temperature=0.3)
                break
            except Exception as e:
                last_err = str(e)[:150]
        if text is None:
            print("导演裁决调用失败: %s" % last_err)
            sys.exit(1)
        d = _parse_json(text)
        if not d or "best" not in d:
            print("导演输出解析失败（第%d轮），原始返回: %s" % (round_no + 1, text[:400]))
            messages = messages + [
                {"role": "assistant", "content": text[:1500]},
                {"role": "user", "content": "上面不是合法 JSON。只输出 JSON，不要任何解释或代码块标记。"},
            ]
            continue
        items = d.get("optimization_items") or []
        final_script = d.get("final_script") or ""
        ok, problems = validate_items(items, final_script)
        if items and not final_script.strip():
            ok, problems = False, ["输出为空 final_script"]
        # 人物替换硬校验：定稿里不许残留原片人物的长相词（光靠提示词，导演会改回去）
        if final_script.strip():
            hits = _forbidden_hits(work, final_script)
            if hits:
                ok = False
                problems = problems + ["定稿残留原片人物长相：%s（该角色已替换成参考图人物，必须改成替换后造型）"
                                       % "、".join(sorted(set(hits)))]
        checks.append({"round": round_no + 1, "items": len(items), "ok": ok, "problems": problems})
        if ok:
            data = d
            if round_no > 0:
                print("第%d轮校验通过（前 %d 轮被退回）" % (round_no + 1, round_no))
            break
        print("第%d轮校验不合格：%s" % (round_no + 1, " | ".join(problems)[:300]))
        messages = messages + [
            {"role": "assistant", "content": text[:2000]},
            {"role": "user", "content":
                "你的输出有硬伤，必须重做：\n- " + "\n- ".join(problems) +
                "\n\n要求：每条 optimization_items 的 fix 必须完整出现在 final_script 正文中；"
                "所有事实错误一次改完；optimization_point 用分号连接、条数与数组一致。"
                "重新输出完整 JSON。"},
        ]
    if data is None:
        print("导演三轮仍不合格，中止该镜裁决。校验记录：%s" % json.dumps(checks, ensure_ascii=False))
        sys.exit(1)

    best = int(data.get("best", 1))
    if best < 1 or best > len(cands):
        best = 1
    if not data.get("final_script"):
        data["final_script"] = cands[best - 1]["script"]
    result = {
        "verdict": verdict,
        "best_index": best,
        "director_used": True,
        "same_pairs": [[i + 1, j + 1] for i, j in same_pairs],
        "reason": data.get("reason", ""),
        "motion_track": data.get("motion_track", ""),
        "seq_frames": seq_indexes if seq_on else [],
        "optimization_items": data.get("optimization_items") or [],
        "optimization_point": data.get("optimization_point", ""),
        "final_script": data["final_script"],
        "checks": checks,
    }
    print("判定：%s → 导演选定第%d版（导演必经）" % (verdict, result["best_index"]))
    print("动作证据：%s" % (result["motion_track"][:120] or "（无）"))
    print("优化点 %d 条，逐条校验通过" % len(result["optimization_items"]))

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
    if d.get("motion_track"):
        print("动作证据:", d["motion_track"])
    if d.get("seq_frames"):
        print("连续帧:", ",".join(str(x) for x in d["seq_frames"]))
    items = d.get("optimization_items") or []
    if items:
        print("优化点 %d 条（逐条已核验落地）:" % len(items))
        for i, it in enumerate(items, 1):
            print("  %d) [%s] 事实：%s ｜ 原稿错在：%s ｜ 改为：%s"
                  % (i, it.get("frame", ""), it.get("fact", ""),
                     it.get("draft_error", ""), it.get("fix", "")))
    else:
        print("优化点: 无（导演判定画面事实无误，原样复刻）")
    ck = d.get("checks") or []
    if ck:
        print("自检轮次:", " / ".join("第%d轮 %s" % (c["round"], "通过" if c["ok"] else "退回")
                                    for c in ck))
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
        # judge <工作目录> <帧号列表> [--seq 帧号列表]
        indexes = [int(x) for x in sys.argv[3].split(",")]
        seq = None
        if "--seq" in sys.argv:
            seq = [int(x) for x in sys.argv[sys.argv.index("--seq") + 1].split(",")]
        cmd_judge(work, indexes, seq)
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
        # RC_KEEP_CANDIDATES=1 且已有候选时，跳过候选生成只重跑裁决（改提示词后复用候选，省一次生成）
        keep = os.environ.get("RC_KEEP_CANDIDATES") == "1"
        if not (keep and os.path.exists(os.path.join(work, "candidates.json"))):
            cmd_candidates(work, desc_file, indexes, models)
        else:
            print("复用已有 candidates.json（RC_KEEP_CANDIDATES=1），只重跑裁决", flush=True)
        seq = None
        if "--seq" in sys.argv:
            seq = [int(x) for x in sys.argv[sys.argv.index("--seq") + 1].split(",")]
        cmd_judge(work, indexes, seq)
        cmd_review(work)
