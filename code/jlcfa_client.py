
#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
jlcfa_client.py — 嘉立创 FA 商城 (www.jlcfa.com) 站内检索客户端

逆向结论（2026-12 实测，出口 IP 103.151.172.84，经本地 mihomo 127.0.0.1:9904）:
  * 检索接口: POST https://www.jlcfa.com/api/fa-platform/web/search-page/products
  * 必需头:   secretkey: <keyId>   (来自 POST /api/faMall/secret/update)
              X-XSRF-TOKEN: <cookie XSRF-TOKEN>  (Spring Security CSRF, axios 自动带)
  * 必需 cookie: acw_tc / XSRF-TOKEN (secret/update 会话里自动落)
  * 响应为明文 JSON（无需 SM2 解密）；服务端若返回 {secret} 前缀则需用 privateHexKey 解，
    但 search-page/products 实测不加密。
  * 关键坑: 必须 Accept-Encoding: identity（或 gzip），否则 volc-dcdn 回 br，
    httpx 未装 brotli 时拿到的是压缩二进制。

用法:
    from jlcfa_client import search, search_page, detail
    search("螺丝")                      # -> list[dict]
    search_page("螺丝", page=2, size=20) # -> {"total":..,"items":[...]}
    detail("https://www.jlcfa.com/serial/2061015885654.html")
                                        # -> {title,intro,cover,images,download,extra}

CLI:
    python code/jlcfa_client.py 螺丝 [页码] [每页]
"""
import sys, os, re, json, time, html, random, argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client  # 统一代理出网，禁止直连
import detailkit as dk  # 详情页字段契约 + meta/pack/head_probe 工具

SITE = "jlcfa"
BASE = "https://www.jlcfa.com"
API_KEY = BASE + "/api/faMall/secret/update"
API_SEARCH = BASE + "/api/fa-platform/web/search-page/products"
STATIC = "https://static.jlcfa.com/"

HEADERS = {
    "Accept": "application/json, text/plain, */*",
    "Accept-Encoding": "identity",          # 关键：避开 br
    "Content-Type": "application/json",
    "X-Requested-With": "XMLHttpRequest",
    "Origin": BASE,
    "Referer": BASE + "/search",
}

MIN_INTERVAL = 1.0          # 站点节流 ≥1s
_last_call = [0.0]

# 会话缓存（同一进程内复用 keyId + XSRF）
_state = {"client": None, "key_id": None, "xsrf": None, "born": 0.0}
_KEY_TTL = 1500             # 服务端 keypair 缓存 30min，这里保守 25min

# /faMall/secret/update 返回的 keyId 是固定值（hex("defaultKeyId")），
# 服务端 500 时可直接用常量兜底；实测 403 仅在缺 X-XSRF-TOKEN 时出现。
DEFAULT_KEY_ID = "64656661756c744b65794964"
API_XSRF_BOOT = BASE + "/api/fa-platform/search/queryKeyWord"


def _throttle():
    dt = time.time() - _last_call[0]
    if dt < MIN_INTERVAL:
        time.sleep(MIN_INTERVAL - dt + random.uniform(0, 0.2))
    _last_call[0] = time.time()


def _grab_xsrf(c, resp=None):
    for ck in c.cookies.jar:
        if ck.name == "XSRF-TOKEN":
            return ck.value
    sc = (resp.headers.get("set-cookie") if resp is not None else "") or ""
    m = re.search(r"XSRF-TOKEN=([^;]+)", sc)
    return m.group(1) if m else None


def _new_session():
    """建会话：优先取 keypair，失败则用常量 keyId + 任意 API GET 拿 XSRF-TOKEN"""
    c = client(SITE, headers=HEADERS, timeout=40)
    key_id, xsrf = None, None
    _throttle()
    try:
        r = c.post(API_KEY, json={}, timeout=30)
        if r.status_code == 200:
            d = r.json() or {}
            if d.get("code") == 200:
                key_id = (d.get("data") or {}).get("keyId")
            xsrf = _grab_xsrf(c, r)
    except Exception:
        pass
    if not key_id or not xsrf:
        _throttle()
        r = c.get(API_XSRF_BOOT, params={"searchKeyWord": "螺丝"}, timeout=30)
        xsrf = xsrf or _grab_xsrf(c, r)
        key_id = key_id or DEFAULT_KEY_ID
    if not xsrf:
        raise RuntimeError("拿不到 XSRF-TOKEN，无法通过 CSRF 校验")
    _state.update(client=c, key_id=key_id, xsrf=xsrf, born=time.time())
    return _state


def _ensure_session():
    if _state["client"] is None or not _state["key_id"] or time.time() - _state["born"] > _KEY_TTL:
        if _state["client"] is not None:
            try:
                _state["client"].close()
            except Exception:
                pass
        _new_session()
    return _state


def _post(url, payload, tries=3):
    """带节流 + 重试的 POST；403/429 时刷新会话重试"""
    last = None
    for i in range(tries):
        st = _ensure_session()
        h = {"secretkey": st["key_id"]}
        if st["xsrf"]:
            h["X-XSRF-TOKEN"] = st["xsrf"]
        _throttle()
        try:
            r = st["client"].post(url, json=payload, headers=h, timeout=40)
        except Exception as e:
            last = e
            time.sleep(1.0 + i)
            _state["client"] = None      # 断链 → 下轮重建
            continue
        if r.status_code == 200:
            return r
        last = r
        if r.status_code in (401, 403, 419, 429, 500, 502, 503):
            _state["client"] = None      # 会话/风控失效 → 重试
            time.sleep(1.2 + i)
            continue
        break
    if isinstance(last, Exception):
        raise last
    return last


_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")


def _clean(s, limit=None):
    if not s:
        return ""
    s = _WS.sub(" ", html.unescape(_TAG.sub("", str(s)))).strip()
    return s[:limit] if limit else s


def _item_url(it):
    if it.get("linkUrl"):
        u = it["linkUrl"]
        return u if u.startswith("http") else BASE + u
    if it.get("productType") == 2 and it.get("modelBizKey"):
        return "%s/item/%s.html" % (BASE, it["modelBizKey"])
    if it.get("serialBizKey"):
        return "%s/serial/%s.html" % (BASE, it["serialBizKey"])
    return ""


def _image(it):
    p = it.get("serialPicturePublicReadPath")
    if p:
        return p if p.startswith("http") else STATIC + p.lstrip("/")
    for f in (it.get("showViewFileList") or []):
        paths = f.get("publicReadFilePaths") or []
        if paths:
            p = paths[0]
            return p if p.startswith("http") else STATIC + p.lstrip("/")
    return ""


def _normalize(it):
    sales = it.get("recommendSalesInfo") or {}
    price = sales.get("price")
    if price is None:
        price = it.get("price")
    if price is None:
        price = it.get("promotionPrice")
    attrs = {}
    for a in (it.get("attributeList") or []):
        if a.get("attrName"):
            attrs[a["attrName"]] = a.get("attrValue")
    return {
        "title": _clean(it.get("serialName")),
        "sku": it.get("recommendProductCode") or it.get("productCode") or "",
        "model": it.get("recommendProductModel") or "",
        "price": price,
        "price_tax_incl": price,
        "tax_excluded_price": sales.get("taxExcludedPrice") or it.get("taxExcludedPrice"),
        "brand": it.get("brandProductBrandName") or it.get("skuBrandName") or "",
        "stock": sales.get("warehouseStock") if sales.get("warehouseStock") is not None else it.get("warehouseStock"),
        "serial_code": it.get("serialCode") or "",
        "category_code": it.get("categoryCode") or "",
        "url": _item_url(it),
        "image": _image(it),
        "delivery": ((sales.get("showDeliveryTime") or {}).get("deliveryDesc") or it.get("showDeliveryTime") or ""),
        "attributes": attrs,
        "raw_id": it.get("serialBizKey") or it.get("modelBizKey"),
    }


def search_page(keyword, page=1, size=20):
    """返回 {"total": int, "page": int, "size": int, "items": [dict, ...]}；分页最大 100/页"""
    payload = {
        "searchKeyWord": keyword,
        "frontendCategoryBizKey": "",
        "brandIds": [],
        "secondFrontCategoryBizKey": "",
        "secondFrontIsCheckAll": False,
        "serialConditionSelectVos": [],
        "checkAll": False,
        "pageNum": int(page),
        "pageSize": int(size),
    }
    r = _post(API_SEARCH, payload)
    if r.status_code != 200:
        raise RuntimeError("search HTTP %s: %s" % (r.status_code, (r.text or "")[:200]))
    body = r.json() or {}
    if body.get("code") != 200:
        raise RuntimeError("search 业务错误 code=%s msg=%s" % (body.get("code"), body.get("message")))
    data = body.get("data") or {}
    items = [_normalize(x) for x in (data.get("productSerialVOList") or [])]
    return {
        "total": data.get("totalRows") or 0,
        "total_pages": data.get("totalPages") or 0,
        "page": int(page),
        "size": int(size),
        "items": items,
    }


def search(keyword, page=1, size=20):
    """检索并返回归一化条目列表（BRIEF 约定签名）"""
    return search_page(keyword, page=page, size=size)["items"]

# ─────────────────────────── 详情页抽取（detail） ───────────────────────────
# 2026-12 实测结论：
#   * 详情页 HTML 只有「带 .html 后缀」的 URL 会触发阿里云 acw_sc__v2 JS 挑战；
#     去掉 .html 的等价路径（/serial/<key>）直接 SSR；本模块统一走无后缀 URL。
#   * 详情数据在 SSR 的 flight 流（self.__next_f.push）里，字段与
#     POST /api/fa-platform/web/detail-page/serial/detail-core 同构。
#   * 图档：pdfPublicReadPath -> static.jlcfa.com 直链 PDF（免登录，Range 可用）。
#   * 3D 模型：/api/faMall/threed/requestModel -> getStatus -> modelDownload，
#     页面代码先判 isLogin 再调，匿名 modelDownload 实测 500（需登录会话）。
#   * 注意：本代理节点访问 static.jlcfa.com 的 443 握手超时，静态资源统一用 http。

STATIC_BASE = "http://static.jlcfa.com/"
DETAIL_ACCEPT = {
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Encoding": "identity",
    "Referer": BASE + "/",
}
CAD_FILE_TYPES = ["sldasm", "sldprt", "step", "stl", "igs", "ifc", "wrl", "dwg", "dxf"]


def _norm_detail_url(key):
    """URL / serialBizKey / 带 .html 的链接 -> 无后缀详情页 URL（绕开 WAF）"""
    k = str(key or "").strip()
    if k.startswith("http"):
        u = k
    elif re.match(r"^\d+$", k):
        u = "%s/serial/%s" % (BASE, k)
    else:
        u = "%s/serial/%s" % (BASE, k.split("/")[-1].replace(".html", ""))
    return re.sub(r"\.html(?=$|[?#])", "", u)


def _sku_of(url):
    m = re.search(r"/(?:serial|item|drawing)/([0-9A-Za-z]+)", url)
    return m.group(1) if m else ""


def _static(path):
    p = (path or "").strip()
    if not p or p == "null":
        return ""
    if p.startswith("http"):
        return p.replace("https://static.jlcfa.com/", STATIC_BASE)
    return STATIC_BASE + p.lstrip("/")


def _styled(path):
    """static 原图直链已被 OSS 拒绝（403 Forbidden access to the original image），
    必须带图片处理样式后缀 !style_1212 才能 200；站点自身的 og:image 也是这么写的。"""
    u = _static(path)
    if not u or "!" in u:
        return u
    return u + "!style_1212"


def _first(pat, text, default=""):
    m = re.search(pat, text or "", re.S)
    return m.group(1).strip() if m else default


def _human(n):
    try:
        n = int(n)
    except Exception:
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if n < 1024 or unit == "GB":
            return ("%d B" % n) if unit == "B" else ("%.1f %s" % (n, unit))
        n /= 1024.0
    return ""


def _html_get(url, tries=3):
    """取详情页 HTML（无后缀 URL，自动避开 acw_sc__v2 挑战）"""
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, headers=DETAIL_ACCEPT, timeout=40) as c:
                r = c.get(url)
            txt = r.text
            if r.status_code == 200 and "acw_sc__v2" not in txt:
                return txt, r.status_code
        except Exception:
            pass
        time.sleep(1.0 + i)
    return "", 0


def _flight_text(html):
    """把 Next.js 流式 flight（self.__next_f.push([1,"..."])）拼成等价 JSON 文本

    详情页 SSR 数据被切成多个 <script> 片段，直接对整页做正则会被
    `])</script><script>self.__next_f.push([1,"` 截断，必须先拼回。
    """
    parts = re.findall(r'self\.__next_f\.push\(\[\s*1\s*,\s*("(?:[^"\\]|\\.)*")\s*\]\)',
                       html or "", re.S)
    out = []
    for p in parts:
        try:
            out.append(json.loads(p))
        except Exception:
            continue
    if out:
        return "".join(out)
    return (html or "").replace('\\"', '"')


def _detail_core(sku):
    """HTML 被 WAF 拦时的兜底：详情核心接口（同构 JSON）"""
    try:
        st = _ensure_session()
        h = {"secretkey": st["key_id"]}
        if st["xsrf"]:
            h["X-XSRF-TOKEN"] = st["xsrf"]
        _throttle()
        r = st["client"].post(BASE + "/api/fa-platform/web/detail-page/serial/detail-core",
                              json={"serialBizKey": int(sku) if str(sku).isdigit() else sku},
                              headers=h, timeout=40)
        return (r.json() or {}).get("data") or {}
    except Exception:
        return {}


def _probe_dl(url, cap=65536):
    """探测直链：先 Range GET，CDN 拒绝 Range（图片常见 403）再退回普通 GET。

    两种都只读到 cap（64KB）就断流，绝不整包下载。
    """
    try:
        with client(SITE, timeout=30) as c:
            r = None
            for hdrs in ({"Range": "bytes=0-%d" % (cap - 1)}, {}):
                req = c.build_request("GET", url, headers=hdrs)
                r = c.send(req, stream=True)
                if r.status_code < 400:
                    break
                r.close()
                r = None
            if r is None:
                return {"status": 403, "content_type": "", "size": "", "bytes": 0}
            got = 0
            for chunk in r.iter_bytes(8192):
                got += len(chunk)
                if got >= cap:
                    break
            r.close()
        cr = r.headers.get("content-range") or ""
        m = re.search(r"/(\d+)\s*$", cr)
        size = _human(m.group(1)) if m else _human(r.headers.get("content-length") or "")
        return {"status": r.status_code,
                "content_type": (r.headers.get("content-type") or "")[:60],
                "size": size,
                "content_disposition": (r.headers.get("content-disposition") or "")[:100],
                "bytes": got}
    except Exception as e:
        return {"status": "ERR", "err": type(e).__name__}


def detail(url_or_sku):
    """详情页四件套：title / intro / cover / download（+ images / extra）"""
    url = _norm_detail_url(url_or_sku)
    sku = _sku_of(url)
    html, http = _html_get(url)
    src = "html" if html else "api"
    core = {}

    if html:
        flat = _flight_text(html)
    else:
        core = _detail_core(sku)
        flat = json.dumps(core, ensure_ascii=False)

    m = dk.meta(html) if html else {}

    # 标题：serialName 最干净，其次 og:title / <title>（去掉站点后缀）
    name = _first(r'"serialName":"([^"]+)"', flat) or core.get("serialName") or ""
    title = _clean(name) or m.get("og_title") or m.get("title") or ""
    for sep in ("｜参数选型", " | 嘉立创FA", "｜嘉立创FA"):
        title = title.split(sep)[0].strip()

    attrs = {}
    for an, av in re.findall(r'"attrName":"([^"]+)","attrValue":"([^"]+)"', flat):
        attrs.setdefault(_clean(an, 40), _clean(av, 60))

    # 介绍：meta description 优先，其次接口描述 / 正文首段（≥40 字）
    intro = m.get("desc") or ""
    if len(_clean(intro)) < 40:
        alt = _first(r'"serialDescription":"([^"]{20,})"', flat) or (core.get("serialDescription") or "")
        if alt and alt != "null":
            intro = alt
    if len(_clean(intro)) < 40 and html:
        p = re.search(r"<p[^>]*>(.{40,400}?)</p>", html, re.S)
        if p:
            intro = _clean(p.group(1))
    intro = _clean(intro, 600)
    if len(intro) < 40:
        # 兜底：用标题 + 属性 + 编码拼一段 ≥40 字的简介
        bits = [title]
        if attrs:
            bits.append("；".join("%s：%s" % (k, v) for k, v in list(attrs.items())[:6]))
        sc = _first(r'"serialCode":"([^"]+)"', flat) or core.get("serialCode") or ""
        if sc:
            bits.append("物料编码/系列 %s" % sc)
        bits.append("嘉立创FA 提供在线选型、CAD 模型与图纸下载、库存查询及在线采购服务。")
        intro = "。".join(x for x in bits if x)

    # 图片：og:image 优先作封面（自带 !style_xxx），其余预览图按页面顺序加 !style_1212
    paths = re.findall(r'"((?:original/)?Serial/[^"]+?\.(?:png|jpe?g|webp))"', flat, re.I)
    og = m.get("og_image") or ""
    main = _first(r'"serialPicturePublicReadPath":"([^"]+)"', flat) or (core.get("serialPicturePublicReadPath") or "")
    cands = []
    if og:
        cands.append(_static(og))
    if main:
        cands.append(_styled(main))
    cover, cp = "", {}
    for u in cands[:2]:
        cp = _probe_dl(u)
        if cp.get("status") in (200, 206) and (cp.get("content_type") or "").startswith("image/"):
            cover = u
            break
    if not cover and cands:
        cover = cands[0]
    imgs = []
    for p in paths:
        u = _styled(p)
        if u not in imgs:
            imgs.append(u)
    imgs = ([cover] if cover else []) + [u for u in imgs if u != cover]
    imgs = imgs[:10]

    # 下载：PDF 图档直链（免登录）
    pdf = _first(r'"pdfPublicReadPath":"([^"]+)"', flat) or (core.get("pdfPublicReadPath") or "")
    pdf = "" if pdf in ("null", "None") else pdf
    pdf_url = _static(pdf)
    verified = False
    if pdf_url:
        pr = _probe_dl(pdf_url)
        verified = pr.get("status") in (200, 206) and "pdf" in (pr.get("content_type") or "")
        dl = {"url": pdf_url, "type": "direct", "format": "PDF",
              "size": pr.get("size") or "",
              "requires": "free",
              "note": "PDF 规格书/图档直链，免登录；HTTP %s %s %s" % (
                  pr.get("status"), pr.get("content_type"), pr.get("size") or "")}
    else:
        dl = {"url": None, "type": "api", "format": "STEP", "size": "",
              "requires": "login",
              "note": "无 PDF 直链；3D 模型走 /api/faMall/threed/requestModel → getStatus → modelDownload，需登录会话"}

    cover_ok = bool(cp.get("status") in (200, 206) and (cp.get("content_type") or "").startswith("image/"))

    extra = {
        "serialCode": _first(r'"serialCode":"([^"]+)"', flat) or core.get("serialCode") or "",
        "pdfName": _first(r'"pdfName":"([^"]+)"', flat) or core.get("pdfName") or "",
        "brand": "嘉立创FA",
        "attributes": attrs,
        "http": http,
        "source": src,
        "cover_probe": {k: cp.get(k) for k in ("status", "content_type", "size")} if cp else {},
        "cad": {
            "requires": "login",
            "file_types": CAD_FILE_TYPES,
            "flow": [
                "POST /api/faMall/threed/requestModel body={serialBizKey,serialCode,productCode,productModel,fileType}"
                " -> data.requestKey / data.tokenKey",
                "GET  /api/faMall/threed/getStatus?requestKey=<requestKey> -> data.status / data.built_file",
                "GET  /api/faMall/threed/modelDownload?requestKey=<requestKey>&fileType=step -> 文件流(blob)",
            ],
            "evidence": "页面代码 isLogin 为假时只弹登录框不下载；匿名 modelDownload 实测 HTTP 500；"
                        "getStatus 匿名可用（返回 built_file / external_param）",
            "headers": {"secretkey": "<keyId>", "X-XSRF-TOKEN": "<cookie XSRF-TOKEN>",
                        "Cookie": "<登录后 session cookie>"},
        },
    }
    out = dk.pack(SITE, sku, url, title, intro, cover, imgs, dl, extra)
    out["verified"] = bool(cover_ok and (verified or not pdf_url))
    return out


def main():
    ap = argparse.ArgumentParser(description="嘉立创FA 站内检索")
    ap.add_argument("keyword")
    ap.add_argument("page", nargs="?", type=int, default=1)
    ap.add_argument("size", nargs="?", type=int, default=20)
    ap.add_argument("--json", action="store_true", help="输出完整 JSON")
    a = ap.parse_args()
    res = search_page(a.keyword, page=a.page, size=a.size)
    if a.json:
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return
    print("关键词 %r  total=%s  total_pages=%s  page=%s  size=%s  返回条目=%d"
          % (a.keyword, res["total"], res["total_pages"], res["page"], res["size"], len(res["items"])))
    for i, it in enumerate(res["items"], 1):
        print("%2d. %s | sku=%s | model=%s | price=%s | stock=%s | %s"
              % (i, it["title"][:46], it["sku"], it["model"], it["price"], it["stock"], it["url"]))


if __name__ == "__main__":
    main()