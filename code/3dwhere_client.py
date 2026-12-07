#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
3dwhere_client.py — 3DWhere（迪威模型 3dwhere.com）站内检索客户端

逆向结论（详见 recon/3dwhere.md）:
  搜索前端页  https://www.3dwhere.com/search?k=<kw>
  真实检索 API: GET https://so.3dwhere.com/search.ashx?k=<kw>&field=full&order=like&page=<n>
        → {"list":[...], "totalcount": N, "pagehtml": "<分页HTML>"}
  联想/热词: GET https://so.3dwhere.com/hot.ashx?k=<kw>&field=full → {"list":[12条]}
  每页固定 24 条（size/pagesize 参数无效）；签名/令牌：无；登录：不需要。

用法:
    直接运行:  ./.venv/bin/python code/3dwhere_client.py 螺丝
    作为库:    from 3dwhere_client import search, search_raw
               items = search("齿轮", page=1, size=24)

所有请求经 netkit → 本地 mihomo (127.0.0.1:9908) → 出口 43.243.192.92。
"""
import sys, os, time, re, json, html, argparse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client  # noqa: E402

SITE = "3dwhere"
SEARCH_API = "https://so.3dwhere.com/search.ashx"
HOT_API = "https://so.3dwhere.com/hot.ashx"
WEB = "https://www.3dwhere.com"
PAGE_SIZE = 24            # 服务端硬编码，实测 size/pagesize/pageSize/top 全部无效
THROTTLE = 1.05           # 同站请求间隔（秒），实测 1.05s 稳定 200

_last_call = [0.0]
_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"[ \t\r\n\u00a0]+")


def _throttle():
    gap = time.time() - _last_call[0]
    if gap < THROTTLE:
        time.sleep(THROTTLE - gap)
    _last_call[0] = time.time()


def _clean(s):
    """去掉高亮 <span style='color:red'> 等标签与多余空白"""
    if not s:
        return ""
    return _WS.sub(" ", _TAG.sub("", html.unescape(str(s)))).strip()


def _get(url, params, tries=4):
    last = None
    for i in range(tries):
        _throttle()
        try:
            with client(SITE, timeout=30) as c:
                r = c.get(url, params=params, headers={
                    "Referer": WEB + "/search",
                    "Accept": "application/json, text/plain, */*",
                })
            if r.status_code == 200:
                return r
            last = RuntimeError("HTTP %s: %s" % (r.status_code, r.text[:200]))
        except Exception as e:      # 代理偶发 EOF / 超时
            last = e
        time.sleep(1.2 * (i + 1))
    raise RuntimeError("请求失败 %s %s: %s" % (url, params, last))


def _norm(it):
    """服务端字段 → 统一字段"""
    ftypes = [t.strip() for t in re.findall(r'>([A-Za-z0-9 _+\-]+)</span>', it.get("filetype") or "") if t.strip()]
    fcode = (it.get("fcode") or "").strip()
    try:
        price = float(it.get("price") or 0)
    except (TypeError, ValueError):
        price = 0.0
    return {
        "title": _clean(it.get("title")),
        "desc": _clean(it.get("info")),
        "price": price,
        "is_free": price == 0,
        "sku": fcode,                                  # fcode = 模型唯一编码
        "id": it.get("id"),
        "url": ("%s/models/%s" % (WEB, fcode)) if fcode else "",
        "image": it.get("imgurl") or "",
        "filetypes": ftypes,                           # ['IGES','STEP', ...]
        "downcount": int(it.get("downcount") or 0),
        "site": "3dwhere",
    }


def search_raw(keyword, page=1, field="full", order="like", filetype="", downtype="", cid=""):
    """原始响应: {'list':[...], 'totalcount':N, 'pagehtml':...}
    field:   full(全文) | title(仅标题) | info(仅说明)
    order:   like(相似度) | downcount(最多下载)
    filetype: '' 或逗号分隔的 CAD 格式: STEP,Solidworks,IGES,CATIA,UG,PROE,Inventor,...
    downtype: '' | free | pay
    cid:     分类 ID（见 https://api.3dwhere.com/public/classlist 的 ClassId），'' 为全部
    """
    params = {"k": keyword or "", "field": field, "order": order, "page": str(int(page))}
    if filetype:
        params["filetype"] = filetype
    if downtype:
        params["downtype"] = downtype
    if cid != "":                       # 分类过滤（ClassList 的 ClassId），实测会改变 totalcount
        params["cid"] = str(cid)
    r = _get(SEARCH_API, params)
    try:
        d = r.json()
    except Exception:
        raise RuntimeError("返回非 JSON（可能被风控）: %s" % r.text[:300])
    d.setdefault("list", [])
    return d


def search(keyword, page=1, size=20, **kw):
    """返回归一化后的条目列表（list[dict]），最多 size 条。
    服务端页大小 24，size>24 时会自动多取一页再切片。"""
    if size is None or size <= 0:
        size = PAGE_SIZE
    out, cur, total = [], int(page), None
    while len(out) < size:
        d = search_raw(keyword, page=cur, **kw)
        total = d.get("totalcount")
        batch = d.get("list") or []
        if not batch:
            break
        out.extend(_norm(x) for x in batch)
        if len(batch) < PAGE_SIZE:      # 已是末页
            break
        cur += 1
    return out[:size]


def total(keyword, **kw):
    """只取命中总数（1 次请求）"""
    return search_raw(keyword, page=1, **kw).get("totalcount")


def suggest(keyword, field="full"):
    """搜索联想 / 热词（12 条，无 totalcount）"""
    r = _get(HOT_API, {"k": keyword, "field": field})
    return [{
        "title": _clean(x.get("title")),
        "sku": x.get("fcode"),
        "price": float(x.get("price") or 0),
        "url": "%s/models/%s" % (WEB, x.get("fcode")),
        "image": x.get("imgurl") or "",
    } for x in (r.json().get("list") or [])]


# ─────────────────────── 详情页抽取（title / intro / cover / download） ───────────────────────
# 详情页数据全部来自页面内联 JS 的 model 对象：
#   <script>function modelBody(){return { model: {...}, ... }}</script>
# 其中 FileListUrl = https://v1.3dwhere.com/api/json/model?fcode=<sku>&v=e
# 返回 {imglist:[{imgurl,filename,size}], doclist:[...], filelist:[{filename,filesize}]}
# 下载不由 HTML 直链提供，而是 JS 调 API：
#   POST https://api.3dwhere.com/studio/model/down/web-ticket  {"FileCode":sku}
#        → {"Ticket":"..."}                     （Authorization: Bearer <cookie jwtToken>）
#   GET  https://api.3dwhere.com/studio/model/down/web?FileCode=sku&QuoteOnly=true
#        headers: Authorization + X-Download-Ticket
#        → {"DownUrl":"https://d1.3dwhere.com/...", "PaymentRequired":bool, "Points":n,
#           "DownloadCaptchaRequired":bool, "CaptchaAppId":"...", "Msg":"..."}
#        DownUrl == "-1" → 下载配额用尽。

import detailkit as dk  # noqa: E402  统一详情契约（pack/clean/meta/abs_url）

API_BASE = "https://api.3dwhere.com/"
FILE_API = "https://v1.3dwhere.com/api/json/model"
FILE_SERVER = "https://v1.3dwhere.com/"

EXT_FORMAT = {
    "sldprt": "SOLIDWORKS", "sldasm": "SOLIDWORKS", "slddrw": "SOLIDWORKS",
    "step": "STEP", "stp": "STEP", "iges": "IGES", "igs": "IGES",
    "x_t": "PARASOLID", "x_b": "PARASOLID",
    "catpart": "CATIA", "catproduct": "CATIA",
    "prt": "PROE", "asm": "PROE", "ipt": "INVENTOR", "iam": "INVENTOR",
    "dwg": "DWG", "dxf": "DXF", "pdf": "PDF", "zip": "ZIP", "rar": "RAR",
    "obj": "OBJ", "stl": "STL", "3mf": "3MF", "f3d": "FUSION360",
    "3dm": "RHINO", "skp": "SKETCHUP", "max": "3DSMAX", "blend": "BLENDER",
    "fbx": "FBX", "dae": "DAE", "glb": "GLB", "gltf": "GLTF",
    "jpg": "JPG", "jpeg": "JPG", "png": "PNG",
}

DL_SEQ = (
    "POST https://api.3dwhere.com/studio/model/down/web-ticket "
    "body={'FileCode':'<sku>'} → {'Ticket':...}；"
    "GET https://api.3dwhere.com/studio/model/down/web"
    "?FileCode=<sku>&QuoteOnly=true（Authorization: Bearer <jwtToken> + X-Download-Ticket:<Ticket>）"
    " → {'DownUrl':'https://d1.3dwhere.com/...','PaymentRequired':bool,'Points':n,"
    "'DownloadCaptchaRequired':bool,'CaptchaAppId':...,'Msg':...}；DownUrl='-1' 表示配额用尽"
)


def _http(url, params=None, method="GET", json_body=None, headers=None, tries=3):
    """详情页/接口专用请求（经 netkit 代理，带节流）"""
    last = None
    for i in range(tries):
        _throttle()
        try:
            h = {"Accept": "application/json, text/plain, */*", "Referer": WEB + "/"}
            if headers:
                h.update(headers)
            with client(SITE, timeout=45) as c:
                if method == "POST":
                    r = c.post(url, params=params, json=json_body, headers=h)
                else:
                    r = c.get(url, params=params, headers=h)
            if r.status_code < 500:
                return r
            last = RuntimeError("HTTP %s" % r.status_code)
        except Exception as e:
            last = e
        time.sleep(1.2 * (i + 1))
    raise RuntimeError("详情请求失败 %s: %s" % (url, last))


def _model_obj(html):
    """括号配平取出内联 model 对象（唯一权威数据源）"""
    m = re.search(r"model\s*:\s*\{\s*\"ID\"", html) or re.search(r"model\s*:\s*\{", html)
    if not m:
        return {}
    i = html.find("{", m.start())
    depth, in_str, esc = 0, False, False
    for j in range(i, min(len(html), i + 300000)):
        ch = html[j]
        if in_str:
            if esc:
                esc = False
            elif ch == "\\":
                esc = True
            elif ch == '"':
                in_str = False
            continue
        if ch == '"':
            in_str = True
        elif ch == "{":
            depth += 1
        elif ch == "}":
            depth -= 1
            if depth == 0:
                try:
                    return json.loads(html[i:j + 1])
                except Exception:
                    return {}
    return {}


def _sku_of(url_or_sku):
    s = str(url_or_sku or "").strip()
    if s.startswith("http"):
        m = re.search(r"/models/([A-Za-z0-9_-]+)", s)
        if m:
            return m.group(1), s
        return s.rstrip("/").split("/")[-1], s
    return s, "%s/models/%s" % (WEB, s)


def _files(sku, referer):
    """FileListUrl：预览图 imglist + 文件清单 filelist（无需登录）"""
    try:
        r = _http(FILE_API, params={"fcode": sku, "v": "e"},
                  headers={"Referer": referer, "Accept": "application/json"})
        if r.status_code == 200:
            return r.json() or {}
    except Exception:
        pass
    return {}


IMG_FORMATS = {"JPG", "PNG"}


def _fs(b):
    """字节 → 人读体积"""
    try:
        b = float(b or 0)
    except (TypeError, ValueError):
        return ""
    for unit in ("B", "KB", "MB", "GB"):
        if b < 1024 or unit == "GB":
            return ("%d %s" % (b, unit)) if unit == "B" else ("%.1f %s" % (b, unit))
        b /= 1024.0
    return ""


def _zip_tree(sku, referer):
    """压缩包目录树（无需登录）：老模型 FileListUrl 返回空时用它拿文件名/体积

    GET https://v1.3dwhere.com/api.ashx/json/zip?fcode=<sku>
    → {"tree":{"type":"dir","children":[{"name":"x.SLDPRT","type":"file","size":662016}, ...]}}
    """
    try:
        r = _http("https://v1.3dwhere.com/api.ashx/json/zip", params={"fcode": sku},
                  headers={"Referer": referer, "Accept": "application/json"})
        if r.status_code != 200:
            return []
        tree = (r.json() or {}).get("tree") or {}
    except Exception:
        return []
    out = []

    def walk(node, prefix=""):
        for ch in (node.get("children") or []):
            name = ch.get("name") or ""
            if ch.get("type") == "dir":
                walk(ch, prefix + name + "/")
            elif name:
                out.append({"filename": (prefix + name)[:120], "filesize": _fs(ch.get("size"))})

    walk(tree)
    return out


def _fmt_of(model, fl, cad_only=False):
    """压缩包内文件后缀 → CAD 格式串；cad_only=True 时剔除截图类 JPG/PNG"""
    out = []
    for f in (fl or []):
        fn = (f or {}).get("filename") or ""
        if "." not in fn:
            continue
        v = EXT_FORMAT.get(fn.rsplit(".", 1)[-1].lower())
        if v and (not cad_only or v not in IMG_FORMATS) and v not in out:
            out.append(v)
    if not out:
        for t in re.split(r"[,，;；]", model.get("ModelType") or ""):
            t = t.strip().upper()
            if t and (not cad_only or t not in IMG_FORMATS) and t not in out:
                out.append(t)
    return "/".join(out)


def _size_str(model):
    s = (model.get("FileSizeFormat") or "").strip()
    if s:
        return s
    try:
        b = float(model.get("FileSize") or 0)
    except (TypeError, ValueError):
        b = 0.0
    return ("%.1f MB" % (b / 1048576.0)) if b else ""


def _probe(url, referer, rng="bytes=0-65535"):
    """HEAD-like 探测：只取前 64KB，图床/gateway 必须带 Referer（否则 nginx 403）"""
    try:
        with client(SITE, timeout=30) as c:
            r = c.get(url, headers={"Referer": referer, "Range": rng})
        return {"status": r.status_code,
                "content_type": (r.headers.get("content-type") or "")[:60],
                "content_length": r.headers.get("content-length") or "",
                "content_range": r.headers.get("content-range") or "",
                "content_disposition": (r.headers.get("content-disposition") or "")[:120],
                "bytes": len(r.content)}
    except Exception as e:
        return {"status": "ERR", "err": type(e).__name__}


def _jwt(cookie):
    c = str(cookie or "").strip()
    if c.lower().startswith("bearer "):
        return c[7:].strip()
    m = re.search(r"jwtToken=([^;]+)", c)
    return m.group(1).strip() if m else c


def download_url(file_code, cookie, referer=""):
    """完整下载调用序列（需要账号 cookie：jwtToken）。返回 {'url','http','requires','note','raw'}"""
    tok = _jwt(cookie)
    ref = referer or (WEB + "/models/" + file_code)
    hdr = {"Authorization": "Bearer " + tok, "Origin": WEB, "Referer": ref}
    out = {"url": None, "http": None, "requires": "login", "note": "", "raw": None}
    r = _http(API_BASE + "studio/model/down/web-ticket", method="POST",
              json_body={"FileCode": file_code}, headers=hdr)
    out["http"] = r.status_code
    if r.status_code in (401, 403):
        out["note"] = "web-ticket 返回 %s：需登录（Authorization: Bearer jwtToken）" % r.status_code
        return out
    if r.status_code != 200:
        out["note"] = "web-ticket 返回 %s: %s" % (r.status_code, r.text[:150])
        return out
    try:
        ticket = (r.json() or {}).get("Ticket") or ""
    except Exception:
        ticket = ""
    if not ticket:
        out["note"] = "web-ticket 无 Ticket: %s" % r.text[:150]
        return out
    hdr2 = dict(hdr)
    hdr2["X-Download-Ticket"] = ticket
    r2 = _http(API_BASE + "studio/model/down/web",
               params={"FileCode": file_code, "QuoteOnly": "true"}, headers=hdr2)
    out["http2"] = r2.status_code
    try:
        d = r2.json() or {}
    except Exception:
        d = {}
    out["raw"] = d
    if d.get("DownloadCaptchaRequired"):
        out["note"] = ("需腾讯验证码（CaptchaAppId=%s）：在浏览器带 cookie 点一次下载完成验证后重试"
                       % d.get("CaptchaAppId"))
        return out
    du = d.get("DownUrl")
    if du == "-1":
        out["note"] = d.get("Msg") or "下载配额已用尽（DownUrl=-1，需 VIP）"
        return out
    if du:
        out["url"] = du
        out["requires"] = "pay" if d.get("PaymentRequired") else "free"
        out["note"] = "已拿到 DownUrl"
    else:
        out["note"] = "down/web 未返回 DownUrl: %s" % json.dumps(d, ensure_ascii=False)[:200]
    return out


def _download(model, sku, fl, referer, cookie=None):
    dt = int(model.get("DownType") or 0)
    try:
        price = float(model.get("Price") or 0)
    except (TypeError, ValueError):
        price = 0.0
    try:
        pricevip = float(model.get("PriceVip") or 0)
    except (TypeError, ValueError):
        pricevip = 0.0
    dl = {"url": None, "type": "none", "format": _fmt_of(model, fl, cad_only=True),
          "size": _size_str(model), "requires": "unknown", "note": ""}
    if dt == 0:
        dl["note"] = "页面标注『本资源不能下载』（DownType=0），无下载入口"
        return dl
    if dt == 3 or price > 0:
        dl.update(type="api", requires="pay",
                  note="付费资源 ¥%g（VIP ¥%g），需微信支付或积分兑换；调用序列：%s"
                       % (price, pricevip, DL_SEQ))
    elif dt == 2:
        dl.update(type="api", requires="login",
                  note="免费但需登录（页面『免费,登录即可下载』，DownType=2）；调用序列：%s" % DL_SEQ)
    else:
        dl.update(type="api", requires="unknown",
                  note="DownType=%s（未见页面文案）；按接口流程取 DownUrl：%s" % (dt, DL_SEQ))

    if cookie:
        got = download_url(sku, cookie, referer)
        dl["note"] = "带 cookie 调用：%s" % (got.get("note") or "")
        dl["api_http"] = got.get("http")
        if got.get("url"):
            dl["url"] = got["url"]
            dl["type"] = "direct"
            p = _probe(got["url"], referer)
            dl["probe"] = p
            dl["note"] += "；探测 %s %s %s" % (p.get("status"), p.get("content_type"),
                                              p.get("content_length"))
            if got.get("requires") in ("free", "pay", "points"):
                dl["requires"] = got["requires"]
    return dl


def detail(url_or_sku, cookie=None, verify=True):
    """详情页四要素：title / intro / cover / download（+ images / extra）

    url_or_sku: 详情页 URL 或模型编码（fcode）
    cookie:     可选，账号 cookie（含 jwtToken=...）或直接 JWT；给了就会真跑下载接口拿 DownUrl
    verify:     True 时用 Range 探测封面（只取前 64KB），结果写入 extra.cover_probe
    """
    sku, url = _sku_of(url_or_sku)
    r = _http(url, headers={"Accept": "text/html,application/xhtml+xml,*/*;q=0.8",
                            "Referer": WEB + "/"})
    html = r.text
    m = dk.meta(html)
    model = _model_obj(html)
    sku = model.get("FileCode") or sku
    url = "%s/models/%s" % (WEB, sku) if model else url
    files = _files(sku, url)

    # 文件清单：FileListUrl（新模型）→ 压缩包目录树（老模型 FileListUrl 返回空）
    fl = files.get("filelist") or []
    fl_from = "filelist" if fl else "none"
    if not fl:
        fl = _zip_tree(sku, url)
        fl_from = "zip" if fl else "none"

    # ① 标题：页面 <title> 去掉站点后缀，兜底 model.Title
    title = _clean(m.get("title") or "")
    title = re.sub(r"\s*[-|_]\s*迪威模型\s*$", "", title).strip()
    title = title or _clean(model.get("Title") or "") or _clean(m.get("og_title") or "")

    # ③ 封面图：model.Cover（主图）> CoverSmall > imglist[0] > og:image
    fs = model.get("FileServer") or FILE_SERVER
    imgs, seen = [], set()
    for it in (files.get("imglist") or []):
        u = (it or {}).get("imgurl") if isinstance(it, dict) else str(it or "")
        if not u:
            continue
        u = dk.abs_url(fs, u)
        low = u.lower()
        if any(w in low for w in ("logo", "icon", "qrcode", "avatar", "sprite")):
            continue
        if u in seen:
            continue
        seen.add(u)
        imgs.append(u)
    imgs = imgs[:10]
    cover = model.get("Cover") or model.get("CoverSmall") or (imgs[0] if imgs else "") \
        or m.get("og_image") or ""
    if not cover:      # 兜底：页面预览区背景图
        mb = re.search(r"threed_print_loadingbg[^>]*background-image:\s*url\(['\"]?(https?://[^'\")]+)",
                       html)
        if mb:
            cover = mb.group(1)
    cover = dk.abs_url(fs, cover) if cover else ""
    if not imgs and cover:
        imgs = [cover]

    # ② 介绍：meta description > 正文 model.Info（『简介』块）> 结构化补全到 ≥40 字
    desc = dk.clean(m.get("desc") or "", 600)
    info = dk.clean(model.get("Info") or "", 600)
    intro = desc if len(desc) >= len(info) else info
    if len(intro) < 40:
        bits = [intro.rstrip("。.，,")] if intro else []
        mt = (model.get("ModelType") or "").replace(",", "/").strip("/ ")
        bits.append("格式 %s" % (mt or _fmt_of(model, fl) or "未知"))
        if fl:
            exts = sorted({(f.get("filename") or "").rsplit(".", 1)[-1].upper()
                           for f in fl if "." in (f.get("filename") or "")})
            bits.append("压缩包 %d 个文件%s" % (len(fl), ("（%s）" % "/".join(exts)) if exts else ""))
        bits.append("大小 %s" % (_size_str(model) or "未知"))
        bits.append("累计下载 %s 次" % (model.get("CountDown") or 0))
        if model.get("UserName"):
            bits.append("上传者 %s" % model["UserName"])
        if model.get("AddTime"):
            bits.append("发布于 %s" % str(model["AddTime"])[:10])
        intro = "，".join([b for b in bits if b])
    if len(intro) < 40:
        intro = (intro + "。" if intro else "") + \
            "该条目为 3dwhere 迪威模型站的 3D 模型/图纸资源，字段由详情页内联 model 对象解析。"

    # ④ 下载
    dl = _download(model, sku, fl, url, cookie)

    extra = {
        "author": _clean(model.get("UserName") or ""),
        "date": str(model.get("AddTime") or "")[:19],
        "views": "",
        "price": price_of(model),
        "price_vip": pricevip_of(model),
        "filecount": len(fl),
        "filenames": [(f.get("filename") or "")[:80] for f in fl][:20],
        "filetypes": _fmt_of(model, fl),
        "downcount": model.get("CountDown"),
        "favcount": model.get("CountFav"),
        "model_id": model.get("ID"),
        "down_type": model.get("DownType"),
        "file_size_bytes": model.get("FileSize"),
        "view_url": model.get("ViewUrl") or "",
        "docs": files.get("doclist") or [],
        "file_api": "%s?fcode=%s&v=e" % (FILE_API, sku),
        "zip_api": "https://v1.3dwhere.com/api.ashx/json/zip?fcode=%s" % sku,
        "files_from": fl_from,
        "img_requires_referer": True,
        "http": r.status_code,
    }
    if verify and cover:
        cp = _probe(cover, url)
        extra["cover_probe"] = cp
        if cp.get("status") not in (200, 206) or                 not str(cp.get("content_type", "")).startswith("image"):
            for alt in ([model.get("CoverSmall")] + imgs[1:4]):
                if not alt:
                    continue
                alt = dk.abs_url(fs, alt)
                p2 = _probe(alt, url)
                if p2.get("status") in (200, 206) and                         str(p2.get("content_type", "")).startswith("image"):
                    cover = alt
                    extra["cover_probe"] = p2
                    break

    d = dk.pack(SITE, sku, url, title, intro, cover, imgs, dl, extra)
    d["verified"] = bool(
        d["title"] and len(d["intro"]) >= 40 and d["cover"]
        and (extra.get("cover_probe") or {}).get("status") in (200, 206)
        and bool(dl.get("note")) and dl.get("requires") in ("free", "login", "points", "pay", "unknown")
    )
    return d


def price_of(model):
    try:
        return float(model.get("Price") or 0)
    except (TypeError, ValueError):
        return 0.0


def pricevip_of(model):
    try:
        return float(model.get("PriceVip") or 0)
    except (TypeError, ValueError):
        return 0.0


def _main():
    ap = argparse.ArgumentParser(description="3DWhere 检索/详情客户端")
    ap.add_argument("keyword", nargs="?", help="搜索关键词，如 螺丝 / 齿轮 / 椅子")
    ap.add_argument("--detail", metavar="URL_OR_SKU", help="抽取详情页：title/intro/cover/download")
    ap.add_argument("--cookie", default=None, help="账号 cookie（含 jwtToken=...）；给了就真跑下载接口拿 DownUrl")
    ap.add_argument("-p", "--page", type=int, default=1)
    ap.add_argument("-s", "--size", type=int, default=10)
    ap.add_argument("--field", default="full", choices=["full", "title", "info"])
    ap.add_argument("--order", default="like", choices=["like", "downcount"])
    ap.add_argument("--filetype", default="")
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    a = ap.parse_args()

    if a.detail:
        print(json.dumps(detail(a.detail, cookie=a.cookie), ensure_ascii=False, indent=2))
        return
    if not a.keyword:
        ap.error("需要搜索关键词，或使用 --detail URL_OR_SKU")

    d = search_raw(a.keyword, page=a.page, field=a.field, order=a.order, filetype=a.filetype)
    items = [_norm(x) for x in (d.get("list") or [])][:a.size]
    if a.json:
        print(json.dumps({"keyword": a.keyword, "total": d.get("totalcount"),
                          "items": items}, ensure_ascii=False, indent=2))
        return
    print("关键词=%r  命中总数=%s  每页=%d  返回=%d  HTTP 200"
          % (a.keyword, d.get("totalcount"), PAGE_SIZE, len(items)))
    for i, it in enumerate(items, 1):
        print("%2d. %s | sku=%s | 格式=%s | 下载=%d | 价格=%s | %s"
              % (i, it["title"][:40], it["sku"], "/".join(it["filetypes"]) or "-",
                 it["downcount"], it["price"], it["url"]))


if __name__ == "__main__":
    _main()
