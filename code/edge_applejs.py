#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
edge_applejs.py — 通过 AppleScript 在"你自己已登录的 Edge"里执行 JS（无需 CDP、不动 profile）

前置：Edge 菜单 开发/Develop → 允许来自 Apple 事件的 JavaScript（本机已开启）
用法：
    python code/edge_applejs.py js "document.cookie"
    python code/edge_applejs.py grab yhdfa.com          # 取 cookie + 两个 storage
    python code/edge_applejs.py grab yhdfa.com --full   # 不脱敏
"""
import argparse, json, os, re, subprocess, sys, time

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
TOKENS = os.path.join(ROOT, "proxy", "tokens")
MASK = re.compile(r"(?i)(token|ticket|secret|session|auth|jwt|cookie|sid)")


def osa_js(js, tab="active tab of front window", timeout=30):
    esc = js.replace("\\", "\\\\").replace('"', '\\"').replace("\n", " ")
    script = ('tell application "Microsoft Edge"\n'
              '  set t to execute (%s) javascript "%s"\n'
              '  return t\n'
              'end tell' % (tab, esc))
    p = subprocess.run(["osascript", "-e", script], capture_output=True, text=True, timeout=timeout)
    if p.returncode != 0:
        raise RuntimeError((p.stderr or "").strip()[:400])
    return (p.stdout or "").rstrip("\n")


def mask_val(k, v):
    v = str(v)
    if MASK.search(k) and len(v) > 12:
        return v[:8] + "…" + v[-4:] + " (%dB)" % len(v)
    return v if len(v) <= 160 else v[:157] + "..."


def grab(domain, full=False):
    out = {"domain": domain, "at": time.strftime("%Y-%m-%dT%H:%M:%S")}
    dump = r"""(()=>{const d=s=>{const o={};for(let i=0;i<s.length;i++){const k=s.key(i);o[k]=s.getItem(k);}return o;};
    return JSON.stringify({url:location.href,title:document.title,cookie:document.cookie,
    local:d(localStorage),session:d(sessionStorage)});})()"""
    st = json.loads(osa_js(dump))
    if domain not in (st.get("url") or ""):
        raise SystemExit("当前标签页不是 %s（现在是 %s），先切到该站点" % (domain, st.get("url")))
    out.update(st)
    out["cookies"] = {}
    for kv in (st.get("cookie") or "").split("; "):
        if "=" in kv:
            k, _, v = kv.partition("=")
            out["cookies"][k] = v

    os.makedirs(TOKENS, exist_ok=True)
    p = os.path.join(TOKENS, "apple_%s.json" % domain)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(out, f, ensure_ascii=False, indent=1)
    os.chmod(p, 0o600)

    print("页面：%s\nURL ：%s" % (st.get("title"), st.get("url")))
    print("--- document.cookie（%d 项）" % len(out["cookies"]))
    for k, v in out["cookies"].items():
        print("  %-30s %s" % (k, v if full else mask_val(k, v)))
    for scope in ("local", "session"):
        d = st.get(scope) or {}
        if d:
            print("--- %sStorage（%d 项）" % (scope, len(d)))
            for k, v in d.items():
                print("  %-30s %s" % (k, v if full else mask_val(k, v)))
    print("\n已保存: %s" % p)
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["js", "grab", "tabs"])
    ap.add_argument("arg", nargs="?")
    ap.add_argument("--full", action="store_true")
    a = ap.parse_args()
    if a.cmd == "js":
        print(osa_js(a.arg or "1+1"))
    elif a.cmd == "tabs":
        n = osa_js("String(window.length)")
        print("当前标签页：", n)
    else:
        if not a.arg:
            raise SystemExit("用法: grab <domain>")
        grab(a.arg, a.full)


if __name__ == "__main__":
    main()
