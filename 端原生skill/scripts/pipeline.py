# -*- coding: utf-8 -*-
"""端原生主流水（可断点续跑）—— 从任务表一路做到网盘成品。

用法：
    python pipeline.py --tasks tasks_xxx.json --phase crop   --budget 600
    python pipeline.py --tasks tasks_xxx.json --phase finish --budget 900
    python pipeline.py --tasks tasks_xxx.json --phase status

任务表（JSON 数组）每条：
    {i, title, taskName, taskId, dirName, tail, tail_static, mids(源素材id), lang,
     crop:{ok,clips}, out_mids, out_names, finish:{...}}

设计要点（都是实跑踩出来的）：
- 状态全落在任务表里 → 任何一步都能重跑，不会重复推送；
- 裁剪和收尾**分成两个阶段**：平台分析会挤占渲染，一起干会把渲染饿死；
- 推送只补缺号 → 不会产生 ' (2)' 副本；
- 命名一律 force_names 强制成 <taskName>-N，不信 outputs_save 的返回；
- 批次日期在任务表里定死，跨零点也不换目录。
"""
import argparse, json, os, sys, threading, time
from concurrent.futures import ThreadPoolExecutor

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browser_crop  # noqa: E402
import ec_api  # noqa: E402
import feishu_fill  # noqa: E402


records_cache = []


def log_factory(path):
    def log(m):
        s = "[%s] %s" % (time.strftime("%H:%M:%S"), m)
        print(s, flush=True)
        try:
            with open(path, "a", encoding="utf-8") as f:
                f.write(s + "\n")
        except Exception:
            pass
    return log


def load_tasks(path):
    d = json.load(open(path, encoding="utf-8"))
    return d if isinstance(d, list) else [d]


_SAVE_LOCK = threading.Lock()


def save_tasks(path, tasks):
    """原子写：先写 tmp 再替换，多线程并行时不会写坏任务表"""
    with _SAVE_LOCK:
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


def update_task(path, tasks, task, **fields):
    """并行安全：改自己那条 + 落盘都在锁内完成（避免 json.dumps 撞上别的线程改 dict）"""
    with _SAVE_LOCK:
        task.update(fields)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(tasks, f, ensure_ascii=False, indent=1)
        os.replace(tmp, path)


def phase_crop(tasks, path, log, budget):
    browser_crop.ensure_browser(ec_api.token(), log=log)
    t0 = time.time()
    n = 0
    for t in tasks:
        if (t.get("crop") or {}).get("ok") or (t.get("finish") or {}).get("nums_ok"):
            continue
        if time.time() - t0 > budget:
            log("裁剪预算到，剩 %d 部" % len([x for x in tasks if not (x.get("crop") or {}).get("ok")]))
            break
        d, hf = ec_api.task_detail(t["taskId"])
        if d.get("status") != "awaiting_review" or not (hf.get("markers") or []):
            continue
        eps = len(hf.get("episodes") or [])
        need = eps if not t.get("tail") else 2 * eps
        if len(hf.get("clips") or []) >= need > 0:
            t["crop"] = {"ok": True, "clips": len(hf.get("clips") or [])}
            save_tasks(path, tasks)
            continue
        r = browser_crop.crop(t["taskId"], head=0.3, tail=t.get("tail") or 0, episodes=eps, log=log)
        if not r.get("ok"):
            t["crop"] = {"ok": False, "error": r.get("error")}
            log("裁剪失败 %s：%s" % (t["title"][:26], r.get("error")))
            save_tasks(path, tasks)
            continue
        c2 = 0
        for _ in range(8):
            _, hf2 = ec_api.task_detail(t["taskId"])
            c2 = len(hf2.get("clips") or [])
            if c2 >= need:
                break
            time.sleep(5)
        t["crop"] = {"ok": c2 >= need, "clips": c2, "expect": need}
        save_tasks(path, tasks)
        log("裁剪 %s clips=%d/%d tail=%s" % (t["title"][:26], c2, need, t.get("tail")))
        n += 1
    return n


def _one_finish(t, root, sub_dir, records, path, tasks, log):
    """单部收尾：入库 → 强制命名 → 飞书 → 按号补推 → 核对（幂等，可重复跑）"""
    ec_api.save_outputs(t["taskId"], [o["outputId"] for o in t["_outs"]], t["taskName"])
    mids, names, fixed = ec_api.force_names(t["taskName"], t["_outs"], log=log)
    update_task(path, tasks, t, out_mids=mids, out_names=names, renamed=fixed)
    log("入库 %s %d 条，改名 %d" % (t["title"][:24], len(mids), fixed))
    rid = feishu_fill.find_record(t["title"], records)
    if rid:
        fr = feishu_fill.fill(rid, root.rstrip("/") + "/" + t["dirName"])
        update_task(path, tasks, t, feishu_ok=bool(fr.get("ok")), record_id=rid)
    else:
        log("飞书找不到记录：%s" % t["title"][:26])
    nums, cnt, extra = ec_api.push_missing(mids, names, root, t["dirName"] if sub_dir else None, log=log)
    ok = nums >= set(range(1, len(mids) + 1)) and extra == 0
    update_task(path, tasks, t, finish={"title": t["title"], "saved": len(mids), "folder": cnt,
                                       "uniq": len(nums), "extra": extra, "nums_ok": ok})
    # 推送台账（每部一行，便于事后核查，不依赖内存）
    try:
        with open(os.path.join(os.path.dirname(path), "push_ledger.jsonl"), "a", encoding="utf-8") as f:
            f.write(json.dumps({"ts": time.strftime("%F %T"), "title": t["title"], "taskId": t["taskId"],
                                "dir": t["dirName"], "saved": len(mids), "uniq": len(nums),
                                "extra": extra, "nums_ok": ok}, ensure_ascii=False) + "\n")
    except Exception:
        pass
    log("完成 %s %s" % (t["title"][:22], json.dumps(t.get("finish"), ensure_ascii=False)))
    t.pop("_outs", None)
    return ok


def phase_finish(tasks, path, log, budget, root, sub_dir=False, workers=1):
    """收尾阶段：**可并行**。易创每部剧是独立任务、独立目录，互不影响；
    并行的前提是任务表原子写 + 每部幂等（按号补推），所以重跑不会重复推。"""
    root = ec_api.net_path(root)
    if not records_cache:
        records_cache.extend(feishu_fill.dump_records())
    records = list(records_cache)
    t0 = time.time()
    cand = []
    for t in tasks:
        if (t.get("finish") or {}).get("nums_ok") or not (t.get("crop") or {}).get("ok"):
            continue
        d, hf = ec_api.task_detail(t["taskId"])
        outs = ec_api.outputs_of(hf)
        if not outs:
            continue
        if time.time() - t0 > budget:
            break
        t["_outs"] = outs
        cand.append(t)
    if not cand:
        log("本次没有可收尾的（出片未到）")
        return 0
    log("并行收尾 %d 部，workers=%d" % (len(cand), workers))
    ok = 0
    if workers <= 1:
        for t in cand:
            try:
                ok += 1 if _one_finish(t, root, sub_dir, records, path, tasks, log) else 0
            except Exception as e:  # noqa: BLE001
                log("异常 %s：%s" % (t["title"][:24], str(e)[:140]))
    else:
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = {ex.submit(_one_finish, t, root, sub_dir, records, path, tasks, log): t for t in cand}
            for f in futs:
                try:
                    ok += 1 if f.result() else 0
                except Exception as e:  # noqa: BLE001
                    log("异常 %s：%s" % (futs[f]["title"][:24], str(e)[:140]))
    return ok


def phase_status(tasks, log):
    for t in tasks:
        d, hf = ec_api.task_detail(t["taskId"])
        outs = ec_api.outputs_of(hf)
        log("%02d %-30s %-15s markers=%-4d clips=%-3d outs=%-3d %s" % (
            t.get("i", 0), t["title"][:30], d.get("status"), len(hf.get("markers") or []),
            len(hf.get("clips") or []), len(outs),
            json.dumps(t.get("finish") or {}, ensure_ascii=False)[:80]))


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--tasks", required=True)
    ap.add_argument("--phase", default="status", choices=["crop", "finish", "status"])
    ap.add_argument("--budget", type=float, default=600)
    ap.add_argument("--root", default="")
    ap.add_argument("--sub-dir", action="store_true", help="推送时用 subDir 自动建目录（易投未登录时用）")
    ap.add_argument("--workers", type=int, default=1, help="收尾并行度（易创任务彼此独立，建议 4~6）")
    ap.add_argument("--log", default="")
    a = ap.parse_args()
    log = log_factory(a.log or (os.path.dirname(os.path.abspath(a.tasks)) + "/pipeline.log"))
    tasks = load_tasks(a.tasks)
    log("==== pipeline phase=%s 任务 %d 个 ====" % (a.phase, len(tasks)))
    if a.phase == "crop":
        phase_crop(tasks, a.tasks, log, a.budget)
    elif a.phase == "finish":
        phase_finish(tasks, a.tasks, log, a.budget, a.root, a.sub_dir, a.workers)
    else:
        phase_status(tasks, log)
    ok = sum(1 for t in tasks if (t.get("finish") or {}).get("nums_ok"))
    log("完成 %d / %d" % (ok, len(tasks)))
