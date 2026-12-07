#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
detailkit.py — 详情页三件套抽取工具（标题 / 介绍 / 封面图 / 下载链接）

统一字段契约（各站 detail() 必须返回）:
{
  "site": "3dwhere",
  "sku": "cyjdpk08n3t31vip",
  "url": "https://www.3dwhere.com/models/cyjdpk08n3t31vip",
  "title": "螺丝 Solidworks 3D模型下载",
  "intro": "meta description 或正文简介",
  "cover": "https://.../xxx.avif",
  "images": ["https://..."],
  "download": {
      "url": "https://.../download/xxx",     # 直链；拿不到则 null
      "type": "direct|page|api|none",        # 直链 / 需跳转页 / 需调接口 / 无
      "format": "STEP|SOLIDWORKS|ZIP|PDF|",
      "size": "12.3 MB",                     # 可探测到时
      "requires": "free|login|points|pay|unknown",
      "note": "免费直下 / 需登录 / 需 15 沐风币 ..."
  },
  "extra": {"author": "", "date": "", "views": "", "price": ""}
}
"""
import re, json, os, time

from netkit import client, ART_DIR

TAG = re.compile(r"<[^>]+>")
WS = re.compile(r"[ \t\r\n\u00a0]+")


def clean(s, limit=400):
    if not s:
        return ""
    s = TAG.sub(" ", str(s))
    s = WS.sub(" ", s).strip()
    return s[:limit]


def abs_url(base, u):
    if not u:
        return u
    u = str(u).strip().strip("\"'")
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return base.rstrip("/") + u
    if u.startswith("http"):
        return u
    return base.rstrip("/") + "/" + u.lstrip("/")


def fetch(site, url, timeout=45):
    """经 netkit 代理取页面（强制 IPv4）"""
    with client(site, timeout=timeout) as c:
        r = c.get(url)
        return r


def meta(html):
    """抽取 title / og / meta description / canonical"""
    d = {}
    m = re.search(r"<title[^>]*>(.*?)</title>", html, re.S | re.I)
    d["title"] = clean(m.group(1), 200) if m else ""
    for k, pat in [
        ("og_title", r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']*)'),
        ("og_image", r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']*)'),
        ("desc", r'<meta[^>]+name=["\']description["\'][^>]+content=["\']([^"\']*)'),
        ("keywords", r'<meta[^>]+name=["\']keywords["\'][^>]+content=["\']([^"\']*)'),
        ("canonical", r'<link[^>]+rel=["\']canonical["\'][^>]+href=["\']([^"\']*)'),
    ]:
        m = re.search(pat, html, re.S | re.I)
        d[k] = clean(m.group(1), 600) if m else ""
    return d


IMG_ATTR = re.compile(
    r'<img[^>]+(?:data-original|data-src|data-lazy-src|src)=["\']([^"\']+\.(?:jpg|jpeg|png|webp|avif|gif)[^"\']*)["\']',
    re.I)


def images(html, base, skip_words=("logo", "icon", "qrcode", "avatar", "banner", "ad_", "sprite", "loading")):
    """按出现顺序提取图片，过滤 logo/图标类"""
    out, seen = [], set()
    for u in IMG_ATTR.findall(html):
        u = abs_url(base, u)
        low = u.lower()
        if any(w in low for w in skip_words):
            continue
        if u in seen:
            continue
        seen.add(u)
        out.append(u)
    return out


LINK_ATTR = re.compile(r'<a[^>]+href=["\']([^"\']+)["\'][^>]*>(.*?)</a>', re.S | re.I)


def anchors(html, base, pattern):
    """按 pattern 匹配 a 标签的 href 或文本，返回 [{href, text}]"""
    rx = re.compile(pattern, re.I)
    out = []
    for href, text in LINK_ATTR.findall(html):
        t = clean(text, 60)
        if rx.search(href) or rx.search(t):
            out.append({"href": abs_url(base, href), "text": t})
    dedup, seen = [], set()
    for a in out:
        if a["href"] in seen:
            continue
        seen.add(a["href"]); dedup.append(a)
    return dedup


SCRIPT_SRC = re.compile(r'<script[^>]+src=["\']([^"\']+)["\']', re.I)


def scripts(html, base):
    return [abs_url(base, s) for s in SCRIPT_SRC.findall(html)]


def json_blobs(html, min_len=200):
    """页面内联 JSON（__NEXT_DATA__ / window.__INITIAL_STATE__ 等）"""
    out = []
    for m in re.finditer(r"<script[^>]*>(.*?)</script>", html, re.S | re.I):
        s = m.group(1).strip()
        if len(s) < min_len:
            continue
        if s.startswith("{") or s.startswith("["):
            out.append(s)
            continue
        for pat in (r"__NEXT_DATA__\s*=\s*(\{.*\})", r"__INITIAL_STATE__\s*=\s*(\{.*?\})\s*[;<]",
                    r"window\.__DATA__\s*=\s*(\{.*?\})\s*[;<]", r"var\s+\w+\s*=\s*(\{.*?\});"):
            mm = re.search(pat, s, re.S)
            if mm:
                out.append(mm.group(1))
    return out


def head_probe(site, url, timeout=30, rng="bytes=0-65535"):
    """用 Range 探测下载直链是否可用（不整包下载）"""
    try:
        with client(site, timeout=timeout) as c:
            r = c.get(url, headers={"Range": rng})
        return {"status": r.status_code,
                "content_type": (r.headers.get("content-type") or "")[:60],
                "content_length": r.headers.get("content-length") or "",
                "content_disposition": (r.headers.get("content-disposition") or "")[:100],
                "bytes": len(r.content)}
    except Exception as e:
        return {"status": "ERR", "err": type(e).__name__}


def pack(site, sku, url, title="", intro="", cover="", imgs=None, download=None, extra=None):
    return {
        "site": site, "sku": sku, "url": url,
        "title": clean(title, 200),
        "intro": clean(intro, 600),
        "cover": cover or ((imgs or [""])[0] if imgs else ""),
        "images": imgs or [],
        "download": download or {"url": None, "type": "none", "format": "",
                                 "size": "", "requires": "unknown", "note": ""},
        "extra": extra or {},
        "fetched_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
    }


def save(site, obj, name="detail"):
    d = os.path.join(ART_DIR, site, "detail")
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "%s_%s.json" % (name, int(time.time())))
    json.dump(obj, open(p, "w"), ensure_ascii=False, indent=1)
    return p
