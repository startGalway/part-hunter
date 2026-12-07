#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
setup_proxy.py — 从本机 Clash/Clash Verge 订阅里生成 part-hunter 专用的 mihomo 配置（可选功能）

默认直连不需要它。只有想「每站绑一个独立出口 IP」时才跑：

    python proxy/setup_proxy.py
    python proxy/setup_proxy.py --profiles-dir "/path/to/clash/profiles"

生成：proxy/mihomo-crawl.yaml + proxy/nodes.json
之后：bash code/start_proxy.sh && export PART_HUNTER_PROXY=1
"""
import argparse, json, os, sys
from collections import Counter

try:
    import yaml
except ImportError:
    sys.exit("需要 pyyaml：./.venv/bin/pip install pyyaml")

HERE = os.path.dirname(os.path.abspath(__file__))
DEFAULT_DIRS = [
    os.path.expanduser("~/Library/Application Support/io.github.clash-verge-rev.clash-verge-rev/profiles"),
    os.path.expanduser("~/.config/clash"),
    os.path.expanduser("~/.config/mihomo"),
]
KEEP = ("ss", "vmess", "vless", "hysteria2", "trojan", "tuic")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--profiles-dir")
    ap.add_argument("--max-nodes", type=int, default=80)
    a = ap.parse_args()

    dirs = [a.profiles_dir] if a.profiles_dir else [d for d in DEFAULT_DIRS if os.path.isdir(d)]
    if not dirs:
        sys.exit("找不到 Clash 配置目录，用 --profiles-dir 指定")

    pool, meta, seen = [], [], set()
    for d in dirs:
        for fn in sorted(os.listdir(d)):
            if not fn.endswith((".yaml", ".yml")):
                continue
            try:
                cfg = yaml.safe_load(open(os.path.join(d, fn), encoding="utf-8", errors="ignore")) or {}
            except Exception:
                continue
            for x in (cfg.get("proxies") or []):
                if x.get("type") not in KEEP:
                    continue
                key = (x.get("type"), str(x.get("server")), str(x.get("port")), str(x.get("password") or x.get("uuid")))
                if key in seen:
                    continue
                seen.add(key)
                nid = "n%03d" % (len(pool) + 1)
                y = dict(x); y["name"] = nid
                pool.append(y)
                meta.append({"id": nid, "source": fn, "orig": x.get("name"), "type": x.get("type"),
                             "server": x.get("server"), "port": x.get("port")})
                if len(pool) >= a.max_nodes:
                    break
            if len(pool) >= a.max_nodes:
                break
        if len(pool) >= a.max_nodes:
            break

    if not pool:
        sys.exit("没有解析到任何节点")

    listeners = [{"name": "L" + m["id"][1:], "type": "mixed", "port": 9890 + i,
                  "listen": "127.0.0.1", "proxy": m["id"]} for i, m in enumerate(meta)]
    for i, m in enumerate(meta):
        m["port_in"] = 9890 + i

    cfg = {
        "mixed-port": 9789, "allow-lan": False, "bind-address": "127.0.0.1",
        "mode": "global", "log-level": "warning", "ipv6": False,
        "external-controller": "127.0.0.1:9099", "secret": "crawl-secret",
        "unified-delay": True, "tcp-concurrent": True,
        "profile": {"store-selected": False, "store-fake-ip": False},
        "dns": {"enable": False, "ipv6": False},
        "proxies": pool,
        "proxy-groups": [
            {"name": "CRAWL", "type": "select", "proxies": [m["id"] for m in meta]},
            {"name": "AUTO", "type": "url-test", "proxies": [m["id"] for m in meta],
             "url": "http://cp.cloudflare.com/generate_204", "interval": 300, "tolerance": 50},
        ],
        "rules": ["MATCH,CRAWL"],
        "listeners": listeners,
    }
    out_yaml = os.path.join(HERE, "mihomo-crawl.yaml")
    yaml.safe_dump(cfg, open(out_yaml, "w", encoding="utf-8"), allow_unicode=True, sort_keys=False)
    json.dump(meta, open(os.path.join(HERE, "nodes.json"), "w"), ensure_ascii=False, indent=1)
    print("节点 %d 个（%s）" % (len(pool), Counter([m["type"] for m in meta])))
    print("配置:", out_yaml)
    print("下一步: bash code/start_proxy.sh && ./.venv/bin/python code/health_check.py --assign")
    print("然后: export PART_HUNTER_PROXY=1")


if __name__ == "__main__":
    main()
