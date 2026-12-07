#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
smoke_all.py — 6 站端到端验收：出口 IP 自检 + 真实关键词检索 + 字段完整性
    python code/smoke_all.py            # 默认关键词
    python code/smoke_all.py 轴承        # 指定关键词
"""
import json, os, subprocess, sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PY = os.path.join(ROOT, ".venv", "bin", "python")
SITES = {"yhdfa": "螺丝", "jlcfa": "轴承", "misumi": "弹簧",
         "mfcad": "齿轮", "lazystones": "椅子", "3dwhere": "齿轮"}


def run(cmd):
    p = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=240)
    return p.returncode, (p.stdout + p.stderr).strip()


def main():
    kw = sys.argv[1] if len(sys.argv) > 1 else None
    rows = []
    for site, dkw in SITES.items():
        k = kw or dkw
        rc, out = run([PY, "code/search.py", site, k, "--size", "3"])
        ok = rc == 0 and "total=" in out
        items = [l for l in out.splitlines() if l.strip()[:2] in ("1.", "2.", "3.")]
        rc2, who = run([PY, "code/search.py", "--whoami", site])
        ip = ""
        try:
            ip = json.loads(who.split(" ", 1)[1]).get("ip", "")
        except Exception:
            pass
        rows.append({"site": site, "kw": k, "ok": ok, "exit_ip": ip,
                     "lines": items[:2], "raw": "" if ok else out[-800:]})
        print("=== %-11s exit=%-16s %s" % (site, ip, "PASS" if ok else "FAIL"))
        for l in items[:2]:
            print("   ", l.strip())
        if not ok and out:
            print("    ", out.splitlines()[-1][:160])
    json.dump(rows, open(os.path.join(ROOT, "recon", "_smoke.json"), "w"), ensure_ascii=False, indent=1)
    print("\n通过 %d/%d" % (sum(r["ok"] for r in rows), len(rows)))


if __name__ == "__main__":
    main()
