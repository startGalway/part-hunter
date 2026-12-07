#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
health_check.py — 探测 proxy/mihomo-crawl.yaml 里所有节点的可用性与出口 IP
产出: proxy/health.json；--assign 时按「每站一个独立出口 IP」重写 proxy/assign.json

    python code/health_check.py            # 只要健康数据
    python code/health_check.py --assign   # 顺带分配 6 站出口
"""
import argparse, concurrent.futures as cf, json, os, sys, time
import httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PXY = os.path.join(ROOT, "proxy")
SITES = ["yhdfa", "jlcfa", "misumi", "mfcad", "lazystones", "3dwhere"]
LOCAL_LEAK = {"2409:8a1b:440:c850:d4b:d05c:ada7:3a37"}


def alive_ip(node, timeout=10):
    t0 = time.time()
    try:
        with httpx.Client(proxy="http://127.0.0.1:%d" % node["port_in"], timeout=timeout,
                          trust_env=False, verify=False,
                          transport=httpx.HTTPTransport(local_address="0.0.0.0", retries=1)) as c:
            r = c.get("https://api.ipify.org")
            ip = r.text.strip()
            if r.status_code == 200 and ip:
                return {**node, "exit_ip": ip, "ok": True, "ms": int((time.time() - t0) * 1000)}
    except Exception as e:
        return {**node, "ok": False, "err": type(e).__name__, "ms": int((time.time() - t0) * 1000)}
    return {**node, "ok": False, "err": "empty", "ms": int((time.time() - t0) * 1000)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--assign", action="store_true")
    ap.add_argument("--workers", type=int, default=24)
    a = ap.parse_args()

    meta = json.load(open(os.path.join(PXY, "nodes.json")))
    meta = [m for m in meta if m.get("port_in")]
    with cf.ThreadPoolExecutor(max_workers=a.workers) as ex:
        res = list(ex.map(alive_ip, meta))
    json.dump(res, open(os.path.join(PXY, "health.json"), "w"), ensure_ascii=False, indent=1)

    ok = [r for r in res if r.get("ok") and r["exit_ip"] not in LOCAL_LEAK]
    ips = {}
    for r in ok:
        ips.setdefault(r["exit_ip"], []).append(r["id"])
    print("节点 %d，存活 %d，独立出口 IP %d" % (len(res), len(ok), len(ips)))

    if a.assign:
        ok.sort(key=lambda r: r["ms"])
        picked, used = [], set()
        for r in ok:
            if r["exit_ip"] in used:
                continue
            used.add(r["exit_ip"]); picked.append(r)
            if len(picked) == len(SITES):
                break
        assign = [{"site": s, "node": p["id"], "port": p["port_in"], "exit_ip": p["exit_ip"]}
                  for s, p in zip(SITES, picked)]
        json.dump(assign, open(os.path.join(PXY, "assign.json"), "w"), ensure_ascii=False, indent=1)
        print(json.dumps(assign, ensure_ascii=False, indent=1))


if __name__ == "__main__":
    main()
