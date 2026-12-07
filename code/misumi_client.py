#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
misumi_client.py — 米思米（中国）站内关键词检索客户端

接口: GET https://apihosts.misumi.com.cn/appsearch/app_search
鉴权: 仅需请求头 X-API-KEY（= 前端 runtimeConfig.public.ecconfig.apikey.appSearchApiKey）
      无 sign / nonce / timestamp / Cookie 依赖。
所有请求强制经 netkit（本地 mihomo 代理，站点独立出口 IP），不直连。

用法:
    ./.venv/bin/python code/misumi_client.py 螺丝
    from misumi_client import search
    rows = search("轴承", page=1, size=20)
"""
import os
import re
import sys
import time
import json

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client  # noqa: E402
import detailkit as dk  # noqa: E402

SITE = "misumi"
API_URL = "https://apihosts.misumi.com.cn/appsearch/app_search"
HOME = "https://www.misumi.com.cn/"
# 前端 Nuxt runtimeConfig 里的 appSearchApiKey（2026-12-07 抽取，实测可用）
DEFAULT_KEY = "rPpnr4TCGS4X75pu6MQzB6jTPxtjLj4yNSG4VYtb"
MAX_SIZE = 100          # 实测上限：pageSize=100 正常，200 会回退默认值 10
MIN_INTERVAL = 1.0      # 节流：同一站点 >= 1s
_last_call = [0.0]
_key_cache = [os.environ.get("MISUMI_APPSEARCH_KEY") or DEFAULT_KEY]
last_total = [0]


def _throttle():
    dt = time.time() - _last_call[0]
    if dt < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - dt)
    _last_call[0] = time.time()


def _headers(key):
    return {
        "X-API-KEY": key,
        "Accept": "application/json, text/plain, */*",
        "Referer": HOME,
        "Origin": "https://www.misumi.com.cn",
        "Accept-Language": "zh-CN,zh;q=0.9",
        "Accept-Encoding": "gzip, deflate",
    }


def _refresh_key():
    """接口 key 失效时：回首页从 Nuxt 配置里重新挖 appSearchApiKey"""
    if _key_cache[1-1] and os.environ.get("MISUMI_APPSEARCH_KEY"):
        return _key_cache[0]
    _throttle()
    with client(SITE) as c:
        r = c.get(HOME)
    m = re.search(r'appSearchApiKey:"([^"]+)"', r.text)
    if m:
        _key_cache[0] = m.group(1)
    return _key_cache[0]


def _get(params, tries=3):
    last = None
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, rotate=i) as c:      # rotate>0 换出口节点重试
                r = c.get(API_URL, params=params, headers=_headers(_key_cache[0]))
            if r.status_code == 200:
                return r.json()
            if r.status_code == 403:               # key 失效/被轮换
                _refresh_key()
                continue
            last = "HTTP %s: %s" % (r.status_code, r.text[:120])
        except Exception as e:                     # 代理抖动 / 连接被断
            last = e
        time.sleep(1.0 + i)
    raise RuntimeError("misumi search failed: %s" % last)


def _norm(it):
    imgs = it.get("productImageList") or []
    img = ""
    if imgs:
        img = imgs[0].get("url") or ""
        if img.startswith("//"):
            img = "https:" + img
    return {
        "title": it.get("seriesName"),
        "sku": it.get("seriesCode"),
        "url": it.get("seriesUrl"),
        "image": img,
        "price": None,                       # 站内价格需登录询价（displayStandardPriceFlag=0）
        "brand": it.get("brandName"),
        "brand_code": it.get("brandCode"),
        "category": it.get("categoryName"),
        "category_code": it.get("categoryCode") or it.get("searchCategoryCode"),
        "rohs": it.get("RoHSFlag") == "1",
        "min_days_to_ship": it.get("minStandardDaysToShip"),
        "series_status": it.get("seriesStatus"),
        "raw": it,
    }


def search(keyword, page=1, size=20):
    """关键词检索，返回归一化列表（title/sku/url/image/price/...）。"""
    keyword = (keyword or "").strip()
    if not keyword:
        return []
    page = max(1, int(page))
    size = max(1, min(int(size), MAX_SIZE))
    data = _get({"keyword": keyword, "page": page, "pageSize": size})
    if data.get("status") != 1:
        raise RuntimeError("misumi API status=%s message=%s" % (data.get("status"), data.get("message")))
    d = data.get("data") or {}
    last_total[0] = d.get("totalCount") or 0
    return [_norm(x) for x in (d.get("seriesList") or [])]


def search_all(keyword, max_items=100, size=100):
    """翻页抓取（受 max_items 限制），返回 (total, rows)。"""
    rows, page = [], 1
    while len(rows) < max_items:
        batch = search(keyword, page=page, size=min(size, max_items - len(rows)))
        if not batch:
            break
        rows.extend(batch)
        if len(batch) < size:
            break
        page += 1
    return last_total[0], rows[:max_items]


# ══════════════════════════════════════════════════════════════════════════
# 详情页抽取（detail）：标题 / 介绍 / 封面图 / 图片 / 下载链接
#
# 为什么不用 HTML：/vona2/detail/<sku> 被阿里云 WAF 的 acw_sc__v2 JS 挑战挡住，
# 匿名请求只回 ~23KB 挑战页（<title> 为空）。真正的详情数据在前端 Nuxt 的
# rpc 接口里，已全部逆出并在此复用（无 sign / 无 Cookie 依赖，只要 applicationId）：
#   series/search?field=@detail     → 标题 / 图片 / 介绍 HTML / 目录 PDF / CAD 能力
#   partNumber/search              → 具体 partNumber + cadIdList（CAD 下载入参）
#   cad/preview                    → 3D 预览参数（匿名可用）
#   cad/download                   → CAD 包直取（**需登录**，见 note）
# ══════════════════════════════════════════════════════════════════════════
import html as _html

DETAIL_API = "https://api.cn.misumi.com.cn/api/v1/series/search"
PN_API = "https://api.cn.misumi.com.cn/api/v1/partNumber/search"
CAD_PREVIEW_API = "https://api.cn.misumi.com.cn/api/v1/cad/preview"
CAD_DOWNLOAD_API = "https://api.cn.misumi.com.cn/api/v1/cad/download"
SINUS_DOWNLOAD_API = "https://mex.misumi.com.cn/sinus/api/v1/cad/download"
# 前端 runtimeConfig.public.ecconfig.applicationId（www 首页 __NUXT__ 明文，2026-12-07 抽取）
APP_ID = "77f56fb2-4165-4116-b82f-e495838bb6e1"
# 登录态 cookie 名（前端 Re() 读 GACCESSTOKENKEY），CAD 下载的 sessionId 就是它的值
SESSION_COOKIE = "GACCESSTOKENKEY"
DETAIL_URL_TPL = "https://www.misumi.com.cn/vona2/detail/%s"
_IMG_SKIP = ("logo", "icon", "avatar", "qrcode", "sprite", "banner", "loading", "placeholder")


def _app_headers(sku=""):
    h = {
        "Accept": "application/json, text/plain, */*",
        "Content-Type": "application/json; charset=UTF-8",
        "Origin": "https://www.misumi.com.cn",
        "Referer": (DETAIL_URL_TPL % sku) if sku else HOME,
    }
    return h


def _app_params(extra):
    p = {"lang": "CHN", "suppressResponseCode": "true", "applicationId": APP_ID}
    if extra:
        p.update(extra)
    return p


def _api_get(url, params, sku="", tries=3):
    """打 api.cn.misumi.com.cn 的 ec 网关（applicationId 鉴权，无 API-KEY）"""
    last = None
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, rotate=i, timeout=45) as c:
                r = c.get(url, params=params, headers=_app_headers(sku))
            if r.status_code == 200:
                try:
                    return r.json()
                except Exception:
                    last = "non-json: %s" % r.text[:120]
            else:
                last = "HTTP %s: %s" % (r.status_code, r.text[:120])
        except Exception as e:                       # 代理抖动 / 连接被断
            last = e
        time.sleep(1.0 + i)
    raise RuntimeError("misumi api failed (%s): %s" % (url.rsplit("/", 1)[-1], last))


def _abs(u, base="https://www.misumi.com.cn"):
    if not u:
        return ""
    u = str(u).strip()
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("http"):
        return u
    return base.rstrip("/") + "/" + u.lstrip("/")


def _text(h, limit=600):
    """HTML → 纯文本（去 style/script、实体、空白）"""
    if not h:
        return ""
    s = re.sub(r"(?is)<(script|style)[^>]*>.*?</\1>", " ", str(h))
    s = re.sub(r"(?i)<br\s*/?>", " ", s)
    s = re.sub(r"(?i)</p>", " ", s)
    s = re.sub(r"<[^>]+>", " ", s)
    s = _html.unescape(s).replace("\xa0", " ")
    s = re.sub(r"[\ufeff\u200b\u200c\u200d\u2060]", "", s)   # BOM / 零宽字符
    s = re.sub(r"[ \t\r\n]+", " ", s)
    s = re.sub(r"\s{2,}", " ", s)
    return s.strip()[:limit]


def _human(n):
    try:
        n = float(n)
    except Exception:
        return ""
    for u in ("B", "KB", "MB", "GB"):
        if n < 1024 or u == "GB":
            return ("%d %s" % (n, u)) if u == "B" else ("%.1f %s" % (n, u))
        n /= 1024.0
    return ""


def _head(u, rng="bytes=0-1023"):
    """Range GET（只取前 1KB）探测直链：http / type / size / disposition"""
    try:
        with client(SITE, timeout=30, headers={"Range": rng}) as c:
            r = c.get(u)
        cr = r.headers.get("content-range") or ""
        total = cr.split("/")[-1].strip() if "/" in cr else ""
        if not total:
            total = r.headers.get("content-length") or ""
        return {
            "status": r.status_code,
            "content_type": (r.headers.get("content-type") or "")[:60],
            "content_length": r.headers.get("content-length") or "",
            "content_range": cr,
            "content_disposition": (r.headers.get("content-disposition") or "")[:100],
            "total_bytes": total,
            "size": _human(total) if total else "",
            "bytes": len(r.content),
        }
    except Exception as e:
        return {"status": "ERR", "err": type(e).__name__}


def sku_of(x):
    """URL / 纯 SKU → 13 位 seriesCode"""
    s = str(x or "").strip()
    m = re.search(r"(\d{9,14})", s)
    if m:
        return m.group(1)
    raise ValueError("无法从 %r 解析 seriesCode" % x)


def _pn_info(sku):
    """取一个具体 partNumber + cadIdList + 型号总数"""
    try:
        d = _api_get(PN_API, _app_params({
            "field": "@search", "allSpecFlag": 1, "page": 1, "pageSize": 1,
            "sort": 1, "specSortFlag": 0, "seriesCode": sku}), sku=sku)
    except Exception as e:
        return {"partNumber": "", "cadIds": [], "total": 0, "err": str(e)[:80]}
    pns = d.get("partNumberList") or []
    return {
        "partNumber": (pns[0].get("partNumber") if pns else "") or "",
        "cadIds": [c for c in (d.get("cadIdList") or []) if isinstance(c, str)],
        "total": d.get("totalCount") or 0,
    }


def _cad_download(sku, pn, cad_id, cad_types):
    """组织 CAD 下载结论（需登录；把接口形态直接给出）"""
    fmts = []
    for t in cad_types:
        disp = (t.get("cadTypeDisp") or "").upper()
        if disp == "2D":
            fmts.append("DWG")
        elif disp == "3D":
            fmts.append("STEP")
    fmt = "/".join(dict.fromkeys(fmts)) or ""
    q = ("seriesCode=%s&partNumber=%s&cadId=%s&sessionId=<%s>"
         "&applicationId=%s&lang=CHN" % (sku, pn or "<PART_NUMBER>",
                                         cad_id or "<CAD_ID>", SESSION_COOKIE, APP_ID))
    url = CAD_DOWNLOAD_API + "?" + q
    note = ("CAD 图纸/3D 模型需登录会员：GET " + CAD_DOWNLOAD_API +
            " 需带 sessionId（= 登录 cookie " + SESSION_COOKIE + " 的值）；"
            "匿名返回 {status:400,errorCode:API000100,sessionId为必须输入项}，"
            "sessionId 无效返回 {status:403,errorCode:API000208,无此权限}。"
            "入参 seriesCode/partNumber/cadId 由 partNumber/search 拿 cadIdList(如 D1)，"
            "响应 dynamic3DCadList[].parameterMap 给出 cgi2dviewUrl/web2cadUrl/mexUrl + fileTypeList，"
            "cadSiteType=1 走 cadenas(partcommunity) CGI 出包，=2 走 "
            + SINUS_DOWNLOAD_API + " POST 返回 {path: 直链}。")
    return {
        "url": url,
        "type": "api",
        "format": fmt,
        "size": "",
        "requires": "login",
        "note": note,
    }


def detail(url_or_sku, cover_probe=True, pdf_probe=True):
    """详情页抽取：返回 detailkit.pack 契约 dict。

    detail("110300239070") 或 detail("https://www.misumi.com.cn/vona2/detail/110300239070")
    """
    sku = sku_of(url_or_sku)
    url = DETAIL_URL_TPL % sku

    d = _api_get(DETAIL_API, _app_params({
        "seriesCode": sku, "page": 1, "pageSize": 10, "field": "@detail"}), sku=sku)
    arr = d.get("seriesList") or []
    if not arr:
        raise RuntimeError("misumi detail: seriesCode=%s 无数据" % sku)
    s = arr[0]

    # ── 标题 / 介绍 ────────────────────────────────────────────────
    title = s.get("seriesName") or ""
    intro = _text(s.get("productDescriptionHtml"))
    if len(intro) < 40:
        alt = _text(s.get("specificationsHtml"), 600)
        intro = (intro + " " + alt).strip() if intro else alt
    if len(intro) < 40:
        secs = " / ".join(s.get("standardSpecValueList") or []) if isinstance(
            s.get("standardSpecValueList"), list) else ""
        intro = ("%s（%s，%s）%s" % (title, s.get("brandName") or "",
                                    s.get("categoryName") or "", secs)).strip()

    # ── 图片 / 封面 ────────────────────────────────────────────────
    imgs, seen = [], set()
    for it in (s.get("productImageList") or []):
        u = _abs(it.get("url"))
        if not u or any(w in u.lower() for w in _IMG_SKIP) or u in seen:
            continue
        seen.add(u)
        imgs.append(u)
    for it in (s.get("pictList") or []):
        u = _abs(it if isinstance(it, str) else (it.get("url") or ""))
        if u and u not in seen and not any(w in u.lower() for w in _IMG_SKIP):
            seen.add(u)
            imgs.append(u)
    imgs = imgs[:10]
    cover = imgs[0] if imgs else ""

    # ── CAD / 下载 ─────────────────────────────────────────────────
    pn = _pn_info(sku)
    cad_types = [t for t in (s.get("cadTypeList") or []) if t.get("hiddenFlag") != "1"]
    cad_ok = bool(cad_types) and str(s.get("cadDownloadButtonType", "1")) != "0"
    if cad_ok:
        dl = _cad_download(sku, pn["partNumber"], (pn["cadIds"] or [""])[0], cad_types)
    else:
        dl = {"url": None, "type": "none", "format": "", "size": "",
              "requires": "unknown" if not cad_types else "login",
              "note": "该系列未见 CAD 下载能力（cadTypeList 为空或按钮关闭）"}

    extra = {
        "brand": s.get("brandName"),
        "category": s.get("categoryName"),
        "category_code": s.get("categoryCode"),
        "part_number": pn["partNumber"],
        "part_number_count": pn["total"],
        "cad_ids": pn["cadIds"][:24],
        "cad_id_count": len(pn["cadIds"]),
        "cad_types": [t.get("cadTypeDisp") for t in cad_types],
        "cad_3d_preview": s.get("cad3DPreviewFlag") == "1",
        "rohs": s.get("standardRohs"),
        "status": s.get("seriesStatus"),
        "days_to_ship": [s.get("minStandardDaysToShip"), s.get("maxStandardDaysToShip")],
        "author": s.get("brandName") or "",
        "date": "",
        "views": "",
        "price": None,                      # displayStandardPriceFlag=0，价格需登录
        "filecount": len(imgs),
    }

    # 免费目录 PDF（digitalBookPdfUrl → 免登录直链，做 probes 佐证）
    pdf = _abs(s.get("digitalBookPdfUrl"))
    if pdf:
        pdf_info = {"url": pdf, "type": "direct", "format": "PDF",
                    "requires": "free", "note": "产品目录 PDF（免登录）"}
        if pdf_probe:
            pr = _head(pdf)
            pdf_info["probe"] = pr
            pdf_info["size"] = pr.get("size") or ""
        extra["catalog_pdf"] = pdf_info
    extra["digital_books"] = s.get("digitalBookList") or []
    extra["download_options"] = ([
        {"kind": "cad", "format": dl.get("format"), "url": dl.get("url"),
         "requires": "login", "note": "CAD 图纸/3D 模型（需登录）"},
        {"kind": "catalog_pdf", "format": "PDF", "url": pdf,
         "requires": "free", "note": "产品目录 PDF（免登录）"},
    ] if pdf else [{"kind": "cad", "format": dl.get("format"), "url": dl.get("url"),
                    "requires": "login", "note": "CAD 图纸/3D 模型（需登录）"}])

    if cover_probe and cover:
        extra["cover_probe"] = _head(cover)

    out = dk.pack(SITE, sku, url, title, intro, cover, imgs, dl, extra)
    out["http"] = 200
    return out


if __name__ == "__main__":
    arg = sys.argv[1] if len(sys.argv) > 1 else "螺丝"
    if arg.startswith("http") or arg.isdigit():
        o = detail(arg)
        print("SKU  : %s" % o["sku"])
        print("标题 : %s" % o["title"])
        print("介绍 : %s" % (o["intro"] or "")[:200])
        print("封面 : %s" % o["cover"])
        print("图片 : %d 张" % len(o["images"]))
        d = o["download"]
        print("下载 : %s [%s/%s/%s]" % (d["url"], d["type"], d["format"], d["requires"]))
        print("备注 : %s" % d["note"][:200])
        print("目录PDF: %s" % ((o["extra"].get("catalog_pdf") or {}).get("url") or "无"))
        print(json.dumps(o["extra"].get("cover_probe"), ensure_ascii=False))
    else:
        rows = search(arg, page=1, size=20)
        print("keyword=%s  http=200  total=%d  returned=%d" % (arg, last_total[0], len(rows)))
        for i, r in enumerate(rows[:10], 1):
            print("%2d. %-34s | sku=%-12s | %s" % (i, (r["title"] or "")[:34], r["sku"], (r["brand"] or "")))
        if rows:
            print("\nfirst url:", rows[0]["url"])
            print("first img:", rows[0]["image"][:100])