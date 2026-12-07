#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yhdfa_3d.py — 怡合达 3D 模型下载链路探测（驱动本机已登录的 Edge，AppleScript JS 桥）

已确认的链路（2026-12 实测）：
  1) 产品页 /products/<SKU> → 逐个选择「请选择」参数（=选型）
  2) 选型完成后「3D模型」tab 由 disableBtn 变为可点
  3) 点开 3D 预览，页面会内嵌 iframe：
       https://yiheda-embedded.partcommunity.com/3d-cad-models?catalog=yiheda&part=<选型型号>&...
     即 3D 模型本体在 CADENAS PARTcommunity，用「选型型号」定位零件
  4) 点「下载CAD模型」→ 302 到 https://www.yhdfa.com/member/verifyAccount?redirectTo=...
     ← 站点级闸门：必须做一次「账号验证 / 短信验证」，通过后才回跳 partcommunity
  5) partcommunity 是 JSF 应用（jakarta.faces.ViewState + _csrf + cwid），
     下载按钮是 JSF submit，不是 REST 接口

用法:
    python code/yhdfa_3d.py C01C10_1          # 自动选型并打印 partcommunity URL
    python code/yhdfa_3d.py C01C10_1 --click-download   # 继续点「下载CAD模型」，看落到哪
"""
import argparse, json, subprocess, sys, time

sys.path.insert(0, __import__("os").path.dirname(__import__("os").path.abspath(__file__)))
from edge_applejs import osa_js


def nav(url, wait=9):
    subprocess.run(["osascript", "-e",
                    'tell application "Microsoft Edge" to set URL of active tab of front window to "%s"' % url],
                   capture_output=True)
    time.sleep(wait)


def fill_selects(max_rounds=10, verbose=True):
    """把所有 placeholder=请选择 的 el-select 选上第一个可选项"""
    first = '''(()=>{var ins=[].slice.call(document.querySelectorAll("input")).filter(function(i){return i.placeholder==="请选择" && i.offsetParent!==null;});if(!ins.length)return "none";ins[0].click();return "open "+ins.length;})()'''
    pick = '''(()=>{var its=[].slice.call(document.querySelectorAll(".el-select-dropdown__item")).filter(function(e){return e.offsetParent!==null;});if(!its.length)return "no-option";var t=(its[0].innerText||"").trim();its[0].click();return "pick:"+t.slice(0,20);})()'''
    picked = []
    for i in range(max_rounds):
        a = osa_js(first, timeout=20)
        if a.startswith("none"):
            break
        time.sleep(0.9)
        b = osa_js(pick, timeout=20)
        if verbose:
            print("  选型 %d: %s -> %s" % (i + 1, a, b))
        if b.startswith("pick:"):
            picked.append(b[5:])
        time.sleep(0.7)
    return picked


def open_3d_tab():
    js = '''(()=>{var el=null;[].forEach.call(document.querySelectorAll(".btnBox div"),function(e){if((e.innerText||"").trim()==="3D模型")el=e;});
if(!el)return "no-tab"; if(el.classList.contains("disableBtn"))return "disabled"; el.click(); return "clicked";})()'''
    return osa_js(js, timeout=25)


def get_part_urls():
    js = '''(()=>{var r=[];[].forEach.call(document.querySelectorAll("iframe"),function(f){var s=f.src||"";if(s.indexOf("partcommunity")>=0)r.push(s);});
return JSON.stringify(r);})()'''
    return json.loads(osa_js(js, timeout=25) or "[]")


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("sku")
    ap.add_argument("--click-download", action="store_true")
    a = ap.parse_args()

    print("1) 打开产品页 %s" % a.sku)
    nav("https://www.yhdfa.com/products/%s" % a.sku)
    print("   title:", osa_js("document.title", timeout=20)[:60])

    print("2) 选型（逐个下拉取第一项）")
    picked = fill_selects()
    print("   已选:", picked)

    print("3) 打开 3D模型 tab")
    st = open_3d_tab()
    print("   tab:", st)
    time.sleep(5)

    print("4) 抓 partcommunity 内嵌地址")
    urls = get_part_urls()
    for u in urls[:2]:
        print("   ", u[:200])
    if urls:
        import urllib.parse as up
        q = up.parse_qs(up.urlparse(urls[0]).query)
        print("   catalog:", q.get("catalog"), "| part:", q.get("part"))

    if a.click_download:
        print("5) 点「下载CAD模型」（会触发账户验证闸门）")
        js = '''(()=>{var el=null;[].forEach.call(document.querySelectorAll("button,a,div[role=button]"),function(e){
var t=(e.innerText||"").trim(); if(t.indexOf("下载CAD模型")>=0) el=e;});
if(!el)return "no-btn"; el.click(); return "clicked";})()'''
        print("   click:", osa_js(js, timeout=25))
        time.sleep(6)
        print("   now:", osa_js("location.href", timeout=25)[:160])


if __name__ == "__main__":
    main()
