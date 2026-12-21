# -*- coding: utf-8 -*-
"""推送台账模板（易创）

规则：
- 每 20 个 materialId = 1 个 push task；一个 task 只属于「一部剧 + 一个目标目录」
- 同一部剧的 国内/国外 互斥（共用素材名）；不同剧可任意交叉并发
- 每次 push / rename 都写 push_ledger.jsonl，核对只认台账

用法（示例）：
    from push_ledger import PushManager
    pm = PushManager("push_ledger.jsonl")
    plan = [("剧A", "国内", "/海外漫剧/新剧/261218/剧A文件夹/国内/", mids_a),
            ("剧B", "国内", ".../剧B文件夹/国内/", mids_b)]
    pm.run(plan, workers=6)

    # 之后补国外（同一部剧必须国内推完才可开始）
    plan2 = [("剧A", "国外", ".../剧A文件夹/国外/", mids_a)]
    pm.run(plan2, workers=6)
"""
import json, os, threading, time
from concurrent.futures import ThreadPoolExecutor
from mcp import call

SIDE_ORDER = {"国内": 0, "国外": 1}


class PushManager:
    def __init__(self, ledger_path="push_ledger.jsonl", batch_size=20, batch_gap=15):
        self.ledger = ledger_path
        self.batch_size = batch_size
        self.batch_gap = batch_gap
        self._locks = {}
        self._mu = threading.Lock()

    # ---------- 台账 ----------
    def _write(self, rec):
        with self._mu:
            with open(self.ledger, "a", encoding="utf-8") as f:
                f.write(json.dumps(rec, ensure_ascii=False) + "\n")

    def records(self):
        if not os.path.exists(self.ledger):
            return []
        return [json.loads(l) for l in open(self.ledger, encoding="utf-8") if l.strip()]

    def done_sides(self, drama):
        return {r["side"] for r in self.records()
                if r.get("type") == "push" and r.get("drama") == drama and r.get("status") == "success"}

    # ---------- 锁 ----------
    def _lock(self, drama):
        with self._mu:
            return self._locks.setdefault(drama, threading.Lock())

    # ---------- 动作 ----------
    def _get_mat(self, mid):
        d = call("get_material_material_id", {"material_id": int(mid)})
        return d.get("data") if isinstance(d.get("data"), dict) else d

    def rename(self, drama, mids, to_frg):
        for mid in mids:
            d = self._get_mat(mid)
            cur = d.get("name") or ""
            tgt = cur.replace("-国内-", "-国外-") if to_frg else cur.replace("-国外-", "-国内-")
            if cur == tgt:
                continue
            call("put_material", {"materialId": int(mid), "version": d.get("version") or 0, "name": tgt})
            self._write({"type": "rename", "drama": drama, "materialId": int(mid),
                         "from": cur, "to": tgt, "at": time.strftime("%F %T")})
            time.sleep(0.12)

    def push_side(self, drama, side, target, mids):
        """推一侧：按 20/批提交，逐个 taskId 记账并等待 success"""
        with self._lock(drama):
            done = self.done_sides(drama)
            if "国外" in done and side == "国内":
                raise RuntimeError("%s 已推过国外，不能再推国内" % drama)
            if side == "国外":
                self.rename(drama, mids, True)
            tids = []
            for i in range(0, len(mids), self.batch_size):
                b = mids[i:i + self.batch_size]
                r = call("post_adint_push", {"materialIds": b, "targetDir": target, "appendPusherSuffix": False})
                tid = str(r.get("taskId")) if isinstance(r, dict) and r.get("taskId") else None
                rec = {"type": "push", "drama": drama, "side": side, "folder": target,
                       "batch_no": i // self.batch_size + 1, "materialIds": [int(x) for x in b],
                       "taskId": tid, "status": "submitted", "at": time.strftime("%F %T")}
                self._write(rec)
                if tid:
                    tids.append((tid, rec))
                time.sleep(self.batch_gap)
            ok = True
            for _ in range(60):
                pend = []
                for tid, rec in tids:
                    st = call("get_task_task_id", {"task_id": tid}).get("status")
                    if st == "success":
                        rec["status"] = "success"; rec["checkedAt"] = time.strftime("%F %T")
                        self._write({"type": "push_update", **rec})
                    else:
                        pend.append(tid)
                if not pend:
                    break
                time.sleep(10)
            else:
                ok = False
            if side == "国外":
                self.rename(drama, mids, False)
            return ok

    def run(self, plan, workers=6):
        """plan: [(drama, side, target, mids)]；同剧按 国内→国外 顺序，跨剧并发"""
        plan = sorted(plan, key=lambda x: (x[0], SIDE_ORDER.get(x[1], 9)))
        res = []
        with ThreadPoolExecutor(max_workers=workers) as ex:
            futs = [ex.submit(self.push_side, *p) for p in plan]
            for f, p in zip(futs, plan):
                try:
                    res.append((p[0], p[1], f.result()))
                except Exception as e:
                    res.append((p[0], p[1], "ERR " + str(e)[:80]))
        return res

    # ---------- 核对 ----------
    def verify(self, drama, side, folder, expect):
        names = []
        for p in range(1, 4):
            r = call("get_adint_entries", {"path": folder, "kinds": "file", "pageNum": p, "pageSize": 100})
            rows = r.get("rows") or []
            names += [x.get("name") for x in rows if "SYY-" in (x.get("name") or "")]
            if len(rows) < 100:
                break
        uniq = set(names)
        bad = sum(1 for n in uniq if ("-%s-" % side) not in n)
        und = sum(1 for n in uniq if "_" in n)
        return {"drama": drama, "side": side, "count": len(uniq), "expect": expect, "wrong_side": bad, "underscore": und}
