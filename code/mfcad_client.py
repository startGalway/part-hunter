#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
mfcad_client.py — 沐风网 (mfcad.com) 站内检索客户端
------------------------------------------------
实测结论（2026-12-07，出口 103.151.172.31）：
  * 桌面搜索 my.mfcad.com/Tuzhi/Sou/index -> 302 -> e.mfcad.com/tuzhi/search -> Cloudflare 403（整站 host 封禁，换 IP 不可，约束绑定）
  * 可用检索入口：移动站 m.mfcad.com/search/ （服务端渲染 HTML，UTF-8，40 条/页，#total 给总数）
  * 无签名、无 token；仅需普通浏览器 UA + Referer；无 WAF 挑战 cookie
用法：
    ./venv/bin/python code/mfcad_client.py 螺丝
    from mfcad_client import search, search_full
    items = search("螺丝", page=1, size=20)
"""
import os
import re
import sys
import time
import json
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client  # noqa: E402  统一代理出口（禁止直连）

SITE = "mfcad"
BASE = "https://m.mfcad.com"
SEARCH_URL = BASE + "/search/"
PER_PAGE = 40          # 服务端固定每页 40 条（size 参数被忽略）
MIN_INTERVAL = 1.05    # 站点节流 >= 1s
TIMEOUT = 45
HEADERS = {
    "Referer": "https://m.mfcad.com/",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_last_req = 0.0


def _throttle():
    global _last_req
    wait = MIN_INTERVAL - (time.time() - _last_req)
    if wait > 0:
        time.sleep(wait)
    _last_req = time.time()


def _fetch(url, tries=3):
    """同一会话预热后请求；失败退避重试（static/CDN 偶发 SSL EOF）"""
    last = None
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, timeout=TIMEOUT) as c:
                r = c.get(url, headers=HEADERS, timeout=TIMEOUT)
            if r.status_code == 200:
                return r
            last = RuntimeError("HTTP %s" % r.status_code)
        except Exception as e:  # noqa: BLE001
            last = e
        time.sleep(1.2 * (i + 1))
    raise last


def _text(s):
    s = re.sub(r"<[^>]+>", "", s or "")
    return re.sub(r"\s+", " ", s).replace("&nbsp;", " ").strip()


ITEM_RE = re.compile(r'<li class="mui-table-view-cell mui-media">(.*?)</li>', re.S)
TOTAL_RE = re.compile(r'<input type="hidden" value="(\d+)" id="total">')
PAGE_RE = re.compile(r'<input type="hidden" value="(\d+)" id="page">')
HREF_RE = re.compile(r'href="([^"]+)"')
IMG_RE = re.compile(r'<img[^>]+src="([^"]+)"')
TITLE_RE = re.compile(r'<div class="tuzhititle">(.*?)</div>', re.S)
SPAN_RE = re.compile(r'<span class="tit-span">(.*?)</span>', re.S)
COIN_RE = re.compile(r'<span class="colmfb">(.*?)</span>', re.S)


def parse(html):
    """解析搜索页 -> (items, total, page)"""
    total = int(TOTAL_RE.search(html).group(1)) if TOTAL_RE.search(html) else 0
    page = int(PAGE_RE.search(html).group(1)) if PAGE_RE.search(html) else 0
    items = []
    for block in ITEM_RE.findall(html):
        m_url = HREF_RE.search(block)
        url = m_url.group(1) if m_url else ""
        if url.startswith("//"):
            url = "https:" + url
        sku = ""
        m_id = re.search(r"show_(\d+)\.html", url or "")
        if m_id:
            sku = m_id.group(1)
        m_img = IMG_RE.search(block)
        img = m_img.group(1) if m_img else ""
        if img.startswith("//"):
            img = "https:" + img
        m_title = TITLE_RE.search(block)
        title = _text(m_title.group(1)) if m_title else ""
        spans = [_text(s) for s in SPAN_RE.findall(block)]
        software = spans[0] if spans else ""
        tags = [s for s in spans[1:] if s]
        m_coin = COIN_RE.search(block)
        coin = _text(m_coin.group(1)) if m_coin else ""
        price = ""
        m_p = re.match(r"(\d+)", coin)
        if m_p:
            price = m_p.group(1)
        items.append({
            "sku": sku,
            "title": title,
            "price": price,               # 沐风币数量，字符串
            "price_raw": coin,            # 原始 "15个/沐风币"
            "currency": "沐风币",
            "url": url,
            "image": img,
            "software": software,         # Solidworks2016 / UG NX10.0 ...
            "tags": tags,
            "type": "drawing",
        })
    return items, total, page


def search_full(keyword, page=1):
    """返回 {'keyword','page','total','items'}"""
    kw = urllib.parse.quote(keyword)
    url = "%s?keyword=%s&page=%d" % (SEARCH_URL, kw, page)
    r = _fetch(url)
    items, total, real_page = parse(r.text)
    return {"keyword": keyword, "page": real_page or page, "total": total,
            "per_page": PER_PAGE, "items": items, "url": url}


def search_page(keyword, page=1):
    """adapter 友好别名（与 code/adapters.py 约定一致：method=search_page, total_key=total）"""
    return search_full(keyword, page=page)


def search(keyword, page=1, size=20):
    """给关键词+页码，返回归一化条目列表（最多 size 条，服务端单页上限 40）"""
    data = search_full(keyword, page=page)
    return data["items"][:max(1, min(size or PER_PAGE, PER_PAGE))]


def key_rank():
    """辅助接口：沐风网热词榜（JSON，无需签名）
    GET https://www.mfcad.com/tuzhi/index.php?m=search&c=index&a=key_rank
    -> {"message":[{"id","keyword","num"}]}"""
    url = "https://www.mfcad.com/tuzhi/index.php?m=search&c=index&a=key_rank"
    _throttle()
    with client(SITE, timeout=TIMEOUT) as c:
        r = c.get(url, headers={"Referer": "https://www.mfcad.com/",
                                "X-Requested-With": "XMLHttpRequest"}, timeout=TIMEOUT)
    return r.json().get("message", [])


# ============================================================================
# 详情页抽取（task-10）：title / intro / cover / images / download
# ----------------------------------------------------------------------------
# 实测（2026-12-07，出口 103.151.172.31）：
#   * 详情页主源：https://m.mfcad.com/tuzhi/show_{id}.html（UTF-8，服务端渲染）
#     内含 h1 标题、meta description、swiper 预览图（images.mfcad.com/...@!water）、
#     参数区（图纸ID/文件大小/发布时间/软件分类/图纸格式）、附件 data-name/size/ext、作者/浏览/收藏
#   * 桌面详情页：https://www.mfcad.com/tuzhi/{分类slug}/{id}.html（GBK）
#     show_{id}.html 在 www 上是 404，桌面路径必须带分类 slug；slug 可从手机页“图纸分类”链接取，
#     也可从下载入口 302 Location 的 refer 参数反推
#   * 下载入口（均要求登录）：
#       GET https://www.mfcad.com/tuzhi/index.php?m=content&c=down&a_k={id}
#           -> 302 https://ck.mfcad.com/Mem/Login/index?class=1&refer=<桌面详情页>
#       GET https://ck.mfcad.com/tuzhi/downhigh/download/?a_k={id}      (手机高权重大文件)
#       GET https://ck.mfcad.com/tuzhi/Down/mobileDown?tuid={id}&device_type=mobile&openid=&type=2&callback=cb
#           -> 匿名 302 登录；JSONP 体 {"status":-5,"msg":"缺少参数2"}
#   * 免登录元数据接口：
#       GET https://m.mfcad.com/mannexJson?tuid={id} -> {"status":10000,"data":[{name,file_size,ext,filepath,png}]}
#       GET https://m.mfcad.com/getuserfortuzhi?tuid={id} -> 匿名 {"status":20000,"data":[]}
# ============================================================================
DESKTOP_BASE = "https://www.mfcad.com"
DETAIL_MOBILE = "https://m.mfcad.com/tuzhi/show_%s.html"
DOWNLOAD_GATE = DESKTOP_BASE + "/tuzhi/index.php?m=content&c=down&a_k=%s"
DOWNLOAD_MOBILE_GATE = "https://ck.mfcad.com/tuzhi/downhigh/download/?a_k=%s"
DOWNLOAD_MOBILE_API = ("https://ck.mfcad.com/tuzhi/Down/mobileDown"
                       "?tuid=%s&device_type=mobile&openid=&type=2&callback=cb")
ANNEX_API = "https://m.mfcad.com/mannexJson?tuid=%s"
USER_API = "https://m.mfcad.com/getuserfortuzhi?tuid=%s"

# 扩展名 -> 归一化格式名
EXT_FORMAT = {
    "sldprt": "SOLIDWORKS", "sldasm": "SOLIDWORKS", "slddrw": "SOLIDWORKS",
    "step": "STEP", "stp": "STEP", "igs": "IGES", "iges": "IGES",
    "x_t": "PARASOLID", "x_b": "PARASOLID", "xt": "PARASOLID",
    "prt": "PROE/CREO", "asm": "PROE/CREO",
    "catpart": "CATIA", "catproduct": "CATIA",
    "ipt": "INVENTOR", "iam": "INVENTOR",
    "dwg": "DWG", "dxf": "DXF", "pdf": "PDF",
    "zip": "ZIP", "rar": "ZIP", "7z": "ZIP",
    "stl": "STL", "obj": "OBJ", "3ds": "3DS", "f3d": "FUSION360",
    "skp": "SKETCHUP", "max": "3DSMAX", "jt": "JT", "3dxml": "3DXML",
}

_SKU_PATS = (r"show_(\d+)\.html", r"/tuzhi/(?:[a-z0-9_\-]+/)*(\d{3,})\.html", r"^\s*(\d{3,})\s*$")


def _sku_of(x):
    """从详情 URL / show_{id}.html / 纯数字里取图纸 ID"""
    s = str(x or "").strip()
    for p in _SKU_PATS:
        m = re.search(p, s, re.I)
        if m:
            return m.group(1)
    return ""


def _get(url, follow=True, tries=3, ref=None):
    """不强制 200 的取页（302/403 也要，用于探测下载入口）"""
    last = None
    h = dict(HEADERS)
    if ref:
        h["Referer"] = ref
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, timeout=TIMEOUT, follow=follow) as c:
                return c.get(url, headers=h, timeout=TIMEOUT)
        except Exception as e:  # noqa: BLE001
            last = e
            time.sleep(1.2 * (i + 1))
    raise last


def _unhtml(s):
    return _text(s).replace("&amp;", "&").replace("&quot;", '"').replace("&#39;", "'")


def _params(html):
    """解析 <span class="spantit">标签：</span> 值 的参数表"""
    out = {}
    for m in re.finditer(r'<span class="spantit">(.*?)</span>', html, re.S):
        label = _unhtml(m.group(1)).rstrip("：: ").strip()
        end = html.find("</div>", m.end())
        if end == -1:
            end = min(len(html), m.end() + 400)
        val = _unhtml(html[m.end():end])
        if label and val and label not in out:
            out[label] = val
    return out


SLIDER_RE = re.compile(r'<div class="swiper-slide">\s*<img[^>]+src="([^"]+)"', re.S)
ANNEX_RE = re.compile(
    r'data-name="([^"]*)"\s+data-size="([^"]*)"\s+data-ext="([^"]*)"', re.S)


def _fmt_of(exts):
    seen, out = set(), []
    for e in exts:
        e = (e or "").lower().lstrip(".")
        f = EXT_FORMAT.get(e)
        if f and f not in seen:
            seen.add(f)
            out.append(f)
    return "/".join(out)


def _title_from_page_title(t):
    t = _text(t or "")
    t = re.sub(r"\s*-\s*沐风网\s*$", "", t)
    t = re.sub(r"图纸下载.*$", "", t)
    t = re.sub(r"图纸$", "", t)
    return t.strip()


def detail(url_or_sku, verify=True, want_images=10):
    """详情页四要素：标题 / 介绍 / 封面 / 下载入口（全部经 netkit 代理）

    detail("https://m.mfcad.com/tuzhi/show_589827.html")
    detail("589827")
    detail("https://www.mfcad.com/tuzhi/luosiji/589827.html")
    """
    import detailkit as dk  # 延迟导入，避免影响 search 用法

    sku = _sku_of(url_or_sku)
    if not sku:
        raise ValueError("无法从 %r 解析图纸 ID（期望 show_{id}.html 或纯数字）" % (url_or_sku,))

    url = DETAIL_MOBILE % sku
    r = _get(url, ref="https://m.mfcad.com/")
    if r.status_code != 200:
        raise RuntimeError("详情页 HTTP %s: %s" % (r.status_code, url))
    html = r.text

    meta = dk.meta(html)
    base = "https://m.mfcad.com"

    # ---- 标题 ----
    m = re.search(r'<h1 class="title">(.*?)</h1>', html, re.S)
    if m:
        inner = re.sub(r'<span class="tit-span">.*?</span>', " ", m.group(1), flags=re.S)
        title = re.sub(r"\s+", " ", _unhtml(inner)).strip()
    else:
        title = _title_from_page_title(meta.get("title"))
    # h1 里常内嵌一遍分类词（如 "注塑模具 模具"），尾部重复词去掉
    _parts = title.split()
    if len(_parts) > 1 and _parts[-1] and _parts[-1] in _parts[0]:
        title = _parts[0]

    # ---- 介绍：meta description -> 正文 desc -> 简介 ----
    intro = meta.get("desc") or ""
    m = re.search(r'<div class="desc">(.*?)</div>', html, re.S)
    desc = _unhtml(m.group(1)) if m else ""
    m = re.search(r'<div class="jianjie">(.*?)</div>', html, re.S)
    jianjie = _unhtml(m.group(1)) if m else ""
    if len(intro) < 40 and desc:
        intro = (intro + " " + desc).strip()
    if len(intro) < 40 and jianjie:
        intro = (intro + " " + jianjie).strip()

    # ---- 预览图 / 封面 ----
    imgs, seen = [], set()
    for u in SLIDER_RE.findall(html):
        u = dk.abs_url(base, u)
        if u in seen:
            continue
        seen.add(u)
        imgs.append(u)
    if not imgs:  # 兜底：页面里的 images.mfcad.com 图，排除推荐位/图标
        for u in dk.images(html, base):
            low = u.lower()
            if "thumb-w285" in low or "static.mfcad.com" in low:
                continue
            if u in seen:
                continue
            seen.add(u)
            imgs.append(u)
    imgs = imgs[:max(1, want_images)]

    def _probe_img(u, tries=3):
        """head_probe 单次偶发失败（CDN 抖动），重试几次直到 image/*"""
        p = {"status": "ERR"}
        for i in range(tries):
            p = dk.head_probe(SITE, u)
            if str(p.get("status")) in ("200", "206") and "image/" in str(p.get("content_type", "")):
                return p
            time.sleep(1.0 * (i + 1))
        return p

    cover = dk.abs_url(base, meta.get("og_image")) if meta.get("og_image") else ""
    cover_probe = None
    if verify:
        cands = ([cover] if cover else []) + imgs
        for c in cands:
            if not c:
                continue
            p = _probe_img(c)
            if str(p.get("status")) in ("200", "206") and "image/" in str(p.get("content_type", "")):
                cover, cover_probe = c, p
                break
        if cover_probe is None:
            cover = cover or (imgs[0] if imgs else "")
    elif not cover:
        cover = imgs[0] if imgs else ""

    # ---- 参数区 ----
    kv = _params(html)
    size = kv.get("文件大小", "")
    date = kv.get("发布时间", "")
    software = [s for s in kv.get("软件分类", "").split(" ") if s]

    # ---- 价格 / 沐风币 ----
    m = re.search(r'id="readpoint"\s+value="(\d+)"', html)
    price = m.group(1) if m else ""
    if not price:
        m = re.search(r"所需积分[^0-9]{0,40}(\d+)", html)
        price = m.group(1) if m else "0"
    try:
        price_num = int(price or 0)
    except ValueError:
        price_num = 0

    # ---- 附件清单（页面内 data-*，免登录） ----
    annex = [{"name": n, "size": s, "ext": e} for n, s, e in ANNEX_RE.findall(html)]
    m = re.search(r"图纸附件[:：]\s*(\d+)", html)
    filecount = int(m.group(1)) if m else len(annex)
    exts = sorted({(a["ext"] or "").strip().lstrip(".").lower()
                   for a in annex if (a["ext"] or "").strip().strip(".")})
    if not exts:
        exts = [e.strip().lstrip(".").lower()
                for e in re.split(r"[、,，/\s]+", kv.get("图纸格式", "")) if e.strip()]
    exts = [e for e in exts if e]
    fmt = _fmt_of(exts)
    if not fmt:
        fmt = "UNKNOWN"

    # ---- 作者 / 浏览 / 收藏 ----
    m = re.search(r'<a[^>]*class="username"[^>]*>(.*?)</a>', html, re.S)
    author = _unhtml(m.group(1)) if m else ""
    m = re.search(r"/author/(\d+)\.html", html)
    author_id = m.group(1) if m else ""
    m = re.search(r"已被浏览[:：]\s*(\d+)\s*次[，,]\s*收藏\s*(\d+)\s*次", html)
    views = m.group(1) if m else ""
    favorites = m.group(2) if m else ""

    # ---- 下载入口探测（匿名必 302 登录） ----
    gate = DOWNLOAD_GATE % sku
    desktop_url = ""
    probe = {"url": gate, "status": "ERR"}
    if verify:
        try:
            g = _get(gate, follow=False, ref=url)
            loc = g.headers.get("location") or ""
            ct = (g.headers.get("content-type") or "").split(";")[0]
            probe = {"url": gate, "status": g.status_code, "location": loc[:300],
                     "content_type": ct, "content_length": g.headers.get("content-length") or "",
                     "content_disposition": (g.headers.get("content-disposition") or "")[:100]}
            m = re.search(r"[?&]refer=([^&]+)", loc)
            if m:
                from urllib.parse import unquote
                desktop_url = unquote(m.group(1)).replace("http://", "https://")
        except Exception as e:  # noqa: BLE001
            probe = {"url": gate, "status": "ERR", "err": type(e).__name__}
    if not desktop_url:
        m = re.search(r'<a href="https://m\.mfcad\.com/tuzhi/([a-z0-9_]+)/">[^<]*</a>', html)
        if m:
            desktop_url = "%s/tuzhi/%s/%s.html" % (DESKTOP_BASE, m.group(1), sku)

    # ---- 结论：所需条件 ----
    if price_num > 0:
        requires = "points"
        cond = "需登录 + 扣 %d 沐风币" % price_num
    else:
        requires = "login"
        cond = "免费图纸，仅需登录"
    st = str(probe.get("status"))
    if st in ("200",) and "octet-stream" in str(probe.get("content_type", "")):
        requires = "free"
        cond = "匿名直出文件流"
    note = ("%s。下载入口 %s 匿名请求 -> HTTP %s%s。"
            "带登录 cookie（ck.mfcad.com 域下的登录态）后请求该入口，服务端 302 到文件服务器直链"
            "（Content-Disposition 给文件名）；移动端等价接口：%s"
            % (cond, gate, st,
               ("（Location: %s）" % probe.get("location", "")[:180]) if probe.get("location") else "",
               DOWNLOAD_MOBILE_API % sku))

    dl = {"url": gate, "type": "page", "format": fmt, "size": size,
          "requires": requires, "note": note}

    extra = {
        "page_title": meta.get("title", ""),
        "desktop_url": desktop_url,
        "author": author,
        "author_id": author_id,
        "date": date,
        "views": views,
        "favorites": favorites,
        "price": price,
        "price_raw": ("%s个/沐风币" % price) if price else "",
        "filecount": filecount,
        "software": software,
        "category": kv.get("图纸分类", ""),
        "params": kv.get("图纸参数", ""),
        "formats": exts,
        "annex": annex[:10],
        "download_gate_mobile": DOWNLOAD_MOBILE_GATE % sku,
        "download_api": DOWNLOAD_MOBILE_API % sku,
        "annex_api": ANNEX_API % sku,
        "user_api": USER_API % sku,
        "probe": probe,
        "cover_probe": cover_probe,
        "http": r.status_code,
    }

    out = dk.pack(SITE, sku, url, title, intro, cover, imgs, dl, extra)
    out["verified"] = bool(
        out["title"] and len(out["intro"] or "") >= 40 and out["cover"]
        and cover_probe and str(cover_probe.get("status")) in ("200", "206")
        and requires in ("free", "login", "points", "pay")
    )
    return out


def detail_cli(argv):
    """python code/mfcad_client.py --detail <url|id>"""
    key = argv[0] if argv else "589827"
    d = detail(key)
    dl = d["download"]
    print("── %s | sku=%s | %s" % (d["site"], d["sku"], d["url"]))
    print("   标题 : %s" % d["title"])
    print("   介绍 : %s" % (d["intro"] or "")[:160])
    print("   封面 : %s" % d["cover"])
    print("   下载 : %s [%s/%s/%s/%s]" % (dl["url"], dl["type"], dl["format"],
                                         dl["size"], dl["requires"]))
    print("   备注 : %s" % dl["note"])
    print("   图片 : %d 张  %s" % (len(d["images"]), d["images"][:2]))
    print("   扩展 : %s" % json.dumps({k: d["extra"].get(k) for k in
                                      ("desktop_url", "author", "date", "views",
                                       "price", "filecount")}, ensure_ascii=False))


def main():
    if sys.argv[1:2] == ["--detail"]:
        return detail_cli(sys.argv[2:])
    kw = sys.argv[1] if len(sys.argv) > 1 else "螺丝"
    page = int(sys.argv[2]) if len(sys.argv) > 2 else 1
    data = search_full(kw, page=page)
    print("keyword=%s page=%d total=%d per_page=%d url=%s"
          % (kw, data["page"], data["total"], PER_PAGE, data["url"]))
    for it in data["items"]:
        print("%-9s %-46s %-14s %-5s %s"
              % (it["sku"], it["title"][:44], it["software"], it["price"], it["url"]))


if __name__ == "__main__":
    main()
