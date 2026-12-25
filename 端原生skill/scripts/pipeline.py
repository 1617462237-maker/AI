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
import argparse, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import browser_crop  # noqa: E402
import ec_api  # noqa: E402
import feishu_fill  # noqa: E402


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


def save_tasks(path, tasks):
    json.dump(tasks, open(path, "w", encoding="utf-8"), ensure_ascii=False, indent=1)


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


def phase_finish(tasks, path, log, budget, root, sub_dir=False):
    root = ec_api.net_path(root)          # 修正 Git Bash 传参造成的路径串
    records = feishu_fill.dump_records()
    t0 = time.time()
    for t in tasks:
        if (t.get("finish") or {}).get("nums_ok") or not (t.get("crop") or {}).get("ok"):
            continue
        if time.time() - t0 > budget:
            log("收尾预算到，剩 %d 部" % len([x for x in tasks if not (x.get("finish") or {}).get("nums_ok")]))
            break
        d, hf = ec_api.task_detail(t["taskId"])
        outs = ec_api.outputs_of(hf)
        if not outs:
            continue
        log("收尾 %s 出片 %d" % (t["title"][:26], len(outs)))
        ec_api.save_outputs(t["taskId"], [o["outputId"] for o in outs], t["taskName"])
        mids, names, fixed = ec_api.force_names(t["taskName"], outs, log=log)
        t["out_mids"], t["out_names"], t["renamed"] = mids, names, fixed
        save_tasks(path, tasks)
        rid = feishu_fill.find_record(t["title"], records)
        if rid:
            fr = feishu_fill.fill(rid, root.rstrip("/") + "/" + t["dirName"])
            t["feishu_ok"] = bool(fr.get("ok"))
            log("飞书 %s %s" % (t["title"][:22], "ok" if fr.get("ok") else "失败"))
        else:
            log("飞书找不到记录：%s" % t["title"][:26])
        save_tasks(path, tasks)
        nums, cnt, extra = ec_api.push_missing(mids, names, root, t["dirName"] if sub_dir else None, log=log)
        ok = nums >= set(range(1, len(mids) + 1)) and extra == 0
        t["finish"] = {"title": t["title"], "saved": len(mids), "folder": cnt, "uniq": len(nums),
                       "extra": extra, "nums_ok": ok}
        save_tasks(path, tasks)
        log("完成 %s %s" % (t["title"][:22], json.dumps(t["finish"], ensure_ascii=False)))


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
    ap.add_argument("--log", default="")
    a = ap.parse_args()
    log = log_factory(a.log or (os.path.dirname(os.path.abspath(a.tasks)) + "/pipeline.log"))
    tasks = load_tasks(a.tasks)
    log("==== pipeline phase=%s 任务 %d 个 ====" % (a.phase, len(tasks)))
    if a.phase == "crop":
        phase_crop(tasks, a.tasks, log, a.budget)
    elif a.phase == "finish":
        phase_finish(tasks, a.tasks, log, a.budget, a.root, a.sub_dir)
    else:
        phase_status(tasks, log)
    ok = sum(1 for t in tasks if (t.get("finish") or {}).get("nums_ok"))
    log("完成 %d / %d" % (ok, len(tasks)))
