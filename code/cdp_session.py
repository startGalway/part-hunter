#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cdp_session.py — 用「真实 profile 的副本」跑真 CDP，取指定域名的全部 cookie（含 httpOnly）+ storage

为什么是副本：Edge 158 禁止对默认 profile 开调试端口（策略层），macOS 又保护 profile 目录；
拿到「完全磁盘访问」后，复制一份 → 副本路径合法 + CDP 可用 + 登录态跟着副本走，原 profile 一字不动。

    python code/cdp_session.py yhdfa.com            # 复制 + 起 CDP + 取会话
    python code/cdp_session.py yhdfa.com --no-copy  # 复用已有副本，只重启 CDP 实例
    python code/cdp_session.py yhdfa.com --keep     # 取完不关实例
"""
import argparse, json, os, shutil, subprocess, sys, time, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yhdfa_client import _CDP

EDGE = "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
SRC = os.path.expanduser("~/Library/Application Support/Microsoft Edge")
DST = "/tmp/edge-cdp-profile"
PORT = 9222
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKENS = os.path.join(ROOT, "proxy", "tokens")

SKIP = ["Cache", "Code Cache", "GPUCache", "DawnCache", "GrShaderCache", "ShaderCache",
        "GraphiteDawnCache", "Service Worker", "Crashpad", "component_crx_cache",
        "extensions_crx_cache", "File System", "IndexedDB", "blob_storage"]


def copy_profile():
    if os.path.exists(DST):
        shutil.rmtree(DST, ignore_errors=True)
    os.makedirs(os.path.join(DST, "Default"), exist_ok=True)
    shutil.copy2(os.path.join(SRC, "Local State"), DST)
    cmd = ["rsync", "-a"] + sum([["--exclude", x] for x in SKIP], []) + \
          [os.path.join(SRC, "Default") + "/", os.path.join(DST, "Default") + "/"]
    subprocess.run(cmd, check=True, capture_output=True)
    return subprocess.run(["du", "-sh", DST], capture_output=True, text=True).stdout.split()[0]


def kill_cdp():
    subprocess.run(["pkill", "-f", "user-data-dir=" + DST], capture_output=True)
    time.sleep(1.5)


def start_cdp():
    subprocess.Popen([EDGE, "--user-data-dir=" + DST, "--remote-debugging-port=%d" % PORT,
                      "--no-first-run", "--no-default-browser-check",
                      "--remote-allow-origins=*", "about:blank"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    for _ in range(40):
        time.sleep(0.5)
        try:
            v = json.loads(urllib.request.urlopen("http://127.0.0.1:%d/json/version" % PORT, timeout=3).read())
            return v
        except Exception:
            continue
    raise SystemExit("CDP 未就绪")


def open_tab(url, wait=6):
    req = urllib.request.Request("http://127.0.0.1:%d/json/new" % PORT, method="PUT")
    t = json.loads(urllib.request.urlopen(req, timeout=6).read())
    c = _CDP(t["webSocketDebuggerUrl"])
    c.call("Page.enable")
    c.call("Page.navigate", {"url": url}, timeout=25)
    time.sleep(wait)
    return c, t


def dump(domain, wait=6):
    c, t = open_tab("https://%s/" % domain, wait)
    try:
        expr = ("(()=>{const d=s=>{const o={};for(let i=0;i<s.length;i++){const k=s.key(i);o[k]=s.getItem(k);}return o;};"
                "return JSON.stringify({url:location.href,title:document.title,local:d(localStorage),session:d(sessionStorage)});})()")
        r = c.call("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True}, timeout=30)
        storage = json.loads((r.get("result") or {}).get("value") or "{}")
    except Exception as e:
        storage = {"err": str(e)}
    cookies = c.call("Storage.getCookies", timeout=25).get("cookies", [])
    c.close()
    mine = [x for x in cookies if domain in (x.get("domain") or "")]
    out = {"domain": domain, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "cookies": mine, "storage": storage}
    os.makedirs(TOKENS, exist_ok=True)
    p = os.path.join(TOKENS, "cdp_%s.json" % domain)
    json.dump(out, open(p, "w"), ensure_ascii=False, indent=1)
    os.chmod(p, 0o600)
    return out, p


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("domain")
    ap.add_argument("--no-copy", action="store_true")
    ap.add_argument("--keep", action="store_true")
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()

    if not a.no_copy:
        size = copy_profile()
        print("profile 已复制: %s (%s)" % (DST, size))
    kill_cdp()
    v = start_cdp()
    print("CDP 就绪: %s" % v.get("Browser"))

    out, p = dump(a.domain)
    ck = out["cookies"]
    print("页面: %s" % (out["storage"] or {}).get("title", ""))
    print("cookie 共 %d 条（其中 httpOnly %d 条，JS 读不到）" % (len(ck), sum(1 for x in ck if x.get("httpOnly"))))
    for x in sorted(ck, key=lambda y: (y["domain"], y["name"])):
        val = x.get("value") or ""
        show = val if a.full else (val if len(val) <= 30 else val[:12] + "..." + val[-6:] + " (%dB)" % len(val))
        flag = " [httpOnly]" if x.get("httpOnly") else ""
        print("  %-20s %-26s %s%s" % (x["domain"], x["name"], show, flag))
    print("")
    print("已保存:", p)
    if not a.keep:
        kill_cdp()
        print("已关闭 CDP 实例")


if __name__ == "__main__":
    main()
