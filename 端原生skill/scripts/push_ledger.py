# -*- coding: utf-8 -*-
"""端原生推送台账（单版本，无国内/国外）

规则：
- 每 20 个 materialId = 1 个 push task；一个 task 只属于「一部剧 + 一个目标目录」
- 端原生只有一版，不存在区域互斥；不同剧可任意并发（建议 4~6 线程）
- 每次 push 都落台账 push_ledger.jsonl，核对只认台账（taskId → 目标目录 → 文件数）

依赖：同目录（或 ec_probe 目录）下的 mcp.py 提供 call(tool, args)。
用法：
    import sys; sys.path.insert(0, r"C:/Users/HP/WorkBuddy/spaces/2026_11_27_14-39-00/ec_probe")
    from push_ledger import PushManager
    pm = PushManager("push_ledger.jsonl")
    pm.run([("剧A", "/海外漫剧/端原生原片/网眼/261222AI/剧A/", mids_a),
            ("剧B", "/海外漫剧/端原生原片/网眼/261222AI/剧B/", mids_b)], workers=4)
    pm.verify_folder("/海外漫剧/端原生原片/网眼/261222AI/剧A/", expect=80, date="261222")
"""
import json
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor

try:
    from mcp import call
except ImportError:  # 允许显式注入
    call = None


def _call(tool, args):
    if call is None:
        raise RuntimeError("需要 mcp.call：把 ec_probe 目录加入 sys.path，或直接 from push_ledger import call 前先设置")
    return call(tool, args)


class PushManager:
    def __init__(self, ledger_path="push_ledger.jsonl", batch_size=20, batch_gap=15):
        self.ledger = ledger_path
        self.batch_size = batch_size
        self.batch_gap = batch_gap
        self._mu = threading.Lock()

    # ---------- 台账 ----------
    def _write(self, rec):
        with self._mu:
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def records(self):
        if not os.path.exists(self.ledger):
            return []
        with open(self.ledger, encoding="utf-8") as f:
            return [json.loads(l) for l in f if l.strip()]

    # ---------- 推送 ----------
    def push(self, drama, target, mids):
        """一部剧一个目录：按 20/批提交并逐个 taskId 等 success"""
        tids = []
        for i in range(0, len(mids), self.batch_size):
            b = mids[i:i + self.batch_size]
            r = _call("post_adint_push", {"materialIds": b, "targetDir": target,
                                          "appendPusherSuffix": False})
            tid = str(r.get("taskId")) if isinstance(r, dict) and r.get("taskId") else None
            rec = {"type": "push", "drama": drama, "folder": target,
                   "batch_no": i // self.batch_size + 1,
                   "materialIds": [int(x) for x in b], "taskId": tid,
                   "status": "submitted", "at": time.strftime("%F %T")}
            self._write(rec)
            if tid:
                tids.append((tid, rec))
            time.sleep(self.batch_gap)

        ok = True
        for _ in range(60):
            pend = []
            for tid, rec in tids:
                st = _call("get_task_task_id", {"task_id": tid}).get("status")
                if st == "success":
                    rec["status"] = "success"
                    rec["checkedAt"] = time.strftime("%F %T")
                    self._write({"type": "push_update", **rec})
                else:
                    pend.append(tid)
            if not pend:
                break
            time.sleep(10)
        else:
            ok = False
        return ok

    def run(self, plan, workers=4):
        """plan: [(drama, targetDir, mids)]"""
        res = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(self.push, *p) for p in plan]
            for f, p in zip(futs, plan):
                try:
                    res.append((p[0], f.result()))
                except Exception as e:  # noqa: BLE001
                    res.append((p[0], "ERR " + str(e)[:80]))
        return res

    # ---------- 核对 ----------
    def verify_folder(self, folder, expect=None, date=None):
        """只认 AI剪- 前缀 + -SYY-<date>- 的文件；下划线/区域字样都算错"""
        names = []
        for p in range(1, 4):
            r = _call("get_adint_entries", {"path": folder, "kinds": "file",
                                            "pageNum": p, "pageSize": 100})
            rows = r.get("rows") or []
            names += [(x.get("name") or "") for x in rows]
            if len(rows) < 100:
                break
        mine = [n for n in names if n.startswith("AI剪-") and "-SYY-" in n
                and (date is None or ("-SYY-%s-" % date) in n)]
        uniq = sorted(set(mine))
        return {
            "folder": folder,
            "count": len(uniq),
            "expect": expect,
            "ok_count": (expect is None or len(uniq) == expect),
            "underscore": sum(1 for n in uniq if "_" in n),
            "wrong_region": sum(1 for n in uniq if ("-国内-" in n or "-国外-" in n)),
            "others": len(names) - len(uniq),
        }

    def verify_dirs(self, root, expect_names=None):
        """目录核对：每剧一个目录、无子目录、无国内/国外、无多余"""
        r = _call("get_adint_entries", {"path": root, "kinds": "dir",
                                        "pageNum": 1, "pageSize": 100})
        dirs = [x.get("name") or "" for x in (r.get("rows") or [])]
        bad_subs = []
        for d in dirs:
            sub = _call("get_adint_entries", {"path": root.rstrip("/") + "/" + d + "/",
                                              "kinds": "dir", "pageNum": 1, "pageSize": 100})
            n = len(sub.get("rows") or [])
            if n:
                bad_subs.append((d, n))
        out = {
            "root": root,
            "dir_count": len(dirs),
            "region_dirs": [d for d in dirs if d in ("国内", "国外")],
            "with_subdirs": bad_subs,
        }
        if expect_names is not None:
            exp = set(expect_names)
            got = set(dirs)
            out["missing"] = sorted(exp - got)
            out["extra"] = sorted(got - exp)
            out["ok"] = not out["missing"] and not out["extra"] and not out["region_dirs"] and not bad_subs
        return out
