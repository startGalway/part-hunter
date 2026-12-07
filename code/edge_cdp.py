#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
edge_cdp.py — 通过 CDP 远程调试本机 Microsoft Edge，取指定域名的登录态（cookie / localStorage / token）

    python code/edge_cdp.py status                 # 9222 是否可用 + 列出标签页
    python code/edge_cdp.py launch                 # 关掉 Edge 并以 --remote-debugging-port=9222 重启（同一 profile，登录态不丢）
    python code/edge_cdp.py grab yhdfa.com         # 取 cookie + localStorage + sessionStorage，落到 proxy/tokens/
    python code/edge_cdp.py eval yhdfa.com "document.title"     # 在该站点页面上下文里执行 JS（自带登录态）
    python code/edge_cdp.py grab yhdfa.com --full  # 不脱敏打印

说明：只用 127.0.0.1:9222 本地回环，不经过代理；浏览器本身仍是本机直连。
"""
import argparse, json, os, re, subprocess, sys, time, urllib.request, urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from yhdfa_client import _CDP  # 复用已有极简 WebSocket/CDP 实现

EDGE = "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge"
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKENS = os.path.join(ROOT, "proxy", "tokens")


def http_get(path, port=9222, method="GET"):
    req = urllib.request.Request("http://127.0.0.1:%d%s" % (port, path), method=method)
    with urllib.request.urlopen(req, timeout=6) as r:
        return json.loads(r.read().decode("utf-8", "replace"))


def probe(port=9222):
    try:
        v = http_get("/json/version", port)
        return {"ok": True, **v}
    except Exception as e:
        return {"ok": False, "err": "%s: %s" % (type(e).__name__, e)}


def targets(port=9222):
    try:
        return http_get("/json/list", port)
    except Exception:
        return []


def cmd_status(a):
    v = probe(a.port)
    if not v["ok"]:
        print("CDP 不可用：%s" % v["err"])
        print("→ 运行: python code/edge_cdp.py launch")
        return 1
    print("CDP 可用：%s" % v.get("Browser"))
    for t in targets(a.port):
        if t.get("type") == "page":
            print("  [%s] %s" % (t.get("id", "")[:8], (t.get("url") or "")[:100]))
    return 0


def cmd_launch(a):
    print("1) 退出 Edge（同一 profile，登录态保留）…")
    subprocess.run(["osascript", "-e", 'tell application "Microsoft Edge" to quit'],
                   capture_output=True, timeout=30)
    for _ in range(40):
        p = subprocess.run(["pgrep", "-f", "Microsoft Edge$"], capture_output=True, text=True)
        if not p.stdout.strip():
            break
        time.sleep(0.5)
    else:
        print("   Edge 未能完全退出，强制 kill")
        subprocess.run(["pkill", "-f", "Microsoft Edge"], capture_output=True)

    print("2) 以调试端口 %d 重启…" % a.port)
    subprocess.Popen([EDGE, "--remote-debugging-port=%d" % a.port,
                      "--remote-allow-origins=*"],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    for _ in range(40):
        time.sleep(0.5)
        v = probe(a.port)
        if v["ok"]:
            print("   就绪：%s" % v.get("Browser"))
            return 0
    print("   启动超时，检查是否被安全软件拦截")
    return 1


def new_tab(port=9222, url="about:blank", wait=6.0):
    """新建标签页并导航（PUT /json/new 只会开空白页，必须再 Page.navigate）"""
    try:
        t = http_get("/json/new", port, method="PUT")
    except Exception as e:
        print("  新建标签页失败: %s" % e)
        return None
    if url and url != "about:blank":
        try:
            cdp = _CDP(t["webSocketDebuggerUrl"])
            cdp.call("Page.enable", timeout=10)
            cdp.call("Page.navigate", {"url": url}, timeout=25)
            cdp.close()
            time.sleep(wait)
            t["url"] = url
        except Exception as e:
            print("  导航失败: %s" % e)
    return t


def pick_page(domain, port=9222, make=True, nav=True, wait=3.0):
    """找该域名标签页；没有就新建（必要时导航）"""
    pages = [t for t in targets(port) if t.get("type") == "page"]
    for t in pages:
        if domain in (t.get("url") or ""):
            return t
    if make:
        t = new_tab(port, "https://%s/" % domain, wait=max(wait, 6.0))
        if t:
            return t
    url = "https://%s/" % domain
    if make:
        for method in ("PUT", "GET"):
            try:
                return http_get("/json/new?url=%s" % urllib.parse.quote(url, safe=""), port, method=method)
            except Exception:
                continue
    if not nav:
        return None
    # 兜底：把第一个标签页导航过去
    t = pages[0] if pages else None
    if not t:
        return None
    try:
        cdp = _CDP(t["webSocketDebuggerUrl"])
        cdp.call("Page.enable", timeout=10)
        cdp.call("Page.navigate", {"url": url}, timeout=20)
        cdp.close()
        time.sleep(wait)
    except Exception as e:
        print("  导航失败: %s" % e)
        return None
    for x in targets(port):
        if domain in (x.get("url") or ""):
            return x
    return t


MASK = re.compile(r"(?i)(token|ticket|secret|session|auth|jwt|cookie|sid|key)")


def mask_val(k, v):
    if isinstance(v, str):
        if MASK.search(k) and len(v) > 12:
            return v[:6] + "…" + v[-4:] + "(%d)" % len(v)
        return v if len(v) <= 120 else v[:117] + "..."
    return v


def cmd_grab(a):
    v = probe(a.port)
    if not v["ok"]:
        print("CDP 不可用：%s\n→ 先跑 python code/edge_cdp.py launch" % v["err"])
        return 1
    out = {"domain": a.domain, "at": time.strftime("%Y-%m-%dT%H:%M:%S"), "cookies": [], "storage": {}}

    # 浏览器级：所有 cookie（含 httpOnly，已解密）
    try:
        cdp = _CDP(v["webSocketDebuggerUrl"])
        try:
            r = cdp.call("Storage.getCookies", timeout=20)
        except Exception:
            r = cdp.call("Network.getAllCookies", timeout=20)
        for c in r.get("cookies", []):
            d = (c.get("domain") or "").lstrip(".")
            if d.endswith(a.domain):
                out["cookies"].append({"name": c.get("name"), "value": c.get("value"),
                                       "domain": c.get("domain"), "path": c.get("path"),
                                       "httpOnly": c.get("httpOnly"), "secure": c.get("secure"),
                                       "expires": c.get("expires")})
        cdp.close()
    except Exception as e:
        print("取 cookie 失败: %s" % e)

    # 页面级：localStorage / sessionStorage / 常见全局 token
    t = pick_page(a.domain, a.port, wait=a.wait)
    if t:
        print("   标签页: %s | %s" % (t.get("id", "")[:8], (t.get("url") or "")[:80]))
        time.sleep(a.wait)
        try:
            cdp = _CDP(t["webSocketDebuggerUrl"])
            expr = """(() => {
              const dump = (s) => { const o = {}; for (let i=0;i<s.length;i++){const k=s.key(i); o[k]=s.getItem(k);} return o; };
              const g = {};
              ['token','access_token','Authorization','userInfo','loginInfo','__NUXT__'].forEach(k => {
                 try { if (window[k] !== undefined) g[k] = (typeof window[k] === 'object') ? JSON.stringify(window[k]).slice(0,4000) : String(window[k]).slice(0,4000);} catch(e){}
              });
              return JSON.stringify({local: (()=>{try{return dump(localStorage)}catch(e){return {}}})(),
                                     session: (()=>{try{return dump(sessionStorage)}catch(e){return {}}})(),
                                     globals: g, url: location.href, title: document.title});
            })()"""
            r = cdp.call("Runtime.evaluate", {"expression": expr, "returnByValue": True,
                                              "awaitPromise": True}, timeout=30)
            val = (r.get("result") or {}).get("value")
            if val:
                out["storage"] = json.loads(val)
            cdp.close()
        except Exception as e:
            print("取 storage 失败: %s" % e)
    else:
        print("   没有该域名的标签页，只取到 cookie")

    os.makedirs(TOKENS, exist_ok=True)
    p = os.path.join(TOKENS, "%s.json" % a.domain.replace("*", "_"))
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.chmod(p, 0o600)

    print("\n=== %s  页面：%s" % (a.domain, (out["storage"] or {}).get("title", "")))
    print("--- Cookie（%d 条）" % len(out["cookies"]))
    for c in out["cookies"]:
        print("  %-28s %s" % (c["name"], c["value"] if a.full else mask_val(c["name"], c["value"])))
    st = out.get("storage") or {}
    for scope in ("local", "session"):
        d = st.get(scope) or {}
        if d:
            print("--- %sStorage（%d 项）" % ("local" if scope == "local" else "session", len(d)))
            for k, val in d.items():
                print("  %-28s %s" % (k, val if a.full else mask_val(k, val)))
    g = st.get("globals") or {}
    if g:
        print("--- window 全局（%d 项）" % len(g))
        for k, val in g.items():
            print("  %-28s %s" % (k, val if a.full else mask_val(k, val)))
    print("\n已保存: %s (chmod 600)" % p)
    return 0


def cmd_eval(a):
    v = probe(a.port)
    if not v["ok"]:
        print("CDP 不可用，先 launch")
        return 1
    t = pick_page(a.domain, a.port, wait=a.wait)
    if not t:
        print("没有该域名标签页")
        return 1
    cdp = _CDP(t["webSocketDebuggerUrl"])
    r = cdp.call("Runtime.evaluate", {"expression": a.js, "returnByValue": True, "awaitPromise": True}, timeout=60)
    cdp.close()
    res = r.get("result") or {}
    if res.get("value") is not None:
        print(res["value"] if isinstance(res["value"], str) else json.dumps(res["value"], ensure_ascii=False, indent=1))
    else:
        print(json.dumps(r, ensure_ascii=False)[:1500])
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["status", "launch", "grab", "eval"])
    ap.add_argument("domain", nargs="?")
    ap.add_argument("js", nargs="?")
    ap.add_argument("--port", type=int, default=9222)
    ap.add_argument("--full", action="store_true", help="不脱敏打印")
    ap.add_argument("--wait", type=float, default=3.0, help="打开标签页后等待秒数")
    a = ap.parse_args()
    if a.cmd == "status":
        return cmd_status(a)
    if a.cmd == "launch":
        return cmd_launch(a)
    if a.cmd == "grab":
        if not a.domain:
            raise SystemExit("用法: grab <domain>")
        return cmd_grab(a)
    if a.cmd == "eval":
        if not (a.domain and a.js):
            raise SystemExit("用法: eval <domain> \"<js>\"")
        return cmd_eval(a)


if __name__ == "__main__":
    sys.exit(main())
