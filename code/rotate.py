#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
rotate.py — 给站点换一个出口 IP（被风控/限流时用），并回写 proxy/assign.json

    python code/rotate.py misumi          # 换到下一个健康节点（IP 不重复）
    python code/rotate.py misumi --list   # 只看候选
"""
import argparse, json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import nodes, alive_nodes, assignments, whoami, LOCAL_LEAK_IPS  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
P = os.path.join(ROOT, "proxy", "assign.json")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("site")
    ap.add_argument("--list", action="store_true")
    a = ap.parse_args()

    a_ = json.load(open(P))
    cur = {x["site"]: x for x in a_}.get(a.site)
    used = {x["exit_ip"] for x in a_ if x["site"] != a.site}
    pool = [n for n in alive_nodes()
            if n.get("exit_ip") not in LOCAL_LEAK_IPS and n.get("exit_ip") not in used]
    pool.sort(key=lambda n: n.get("ms", 9999))
    if a.list or not pool:
        print("候选:"); [print("  %s port=%s ip=%s %sms" % (n["id"], n["port_in"], n["exit_ip"], n["ms"])) for n in pool[:10]]
        if not pool:
            print("无可用候选（节点都跑完了），可复用旧 IP")
        return
    pick = pool[0]
    # 实测该出口
    w = whoami(port=pick["port_in"])
    if w["leak"]:
        raise SystemExit("出口泄漏，放弃该节点")
    for x in a_:
        if x["site"] == a.site:
            x.update({"node": pick["id"], "port": pick["port_in"], "exit_ip": w["ip"]})
            break
    else:
        a_.append({"site": a.site, "node": pick["id"], "port": pick["port_in"], "exit_ip": w["ip"]})
    json.dump(a_, open(P, "w"), indent=1, ensure_ascii=False)
    print("已切换 %s: %s -> node %s port %s (%s)" % (
        a.site, (cur or {}).get("exit_ip"), pick["id"], pick["port_in"], w.get("geo")))


if __name__ == "__main__":
    main()
