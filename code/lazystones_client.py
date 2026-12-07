#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
lazystones_client.py — 懒石网 (lazystones.com) 站内关键词检索客户端

逆向结论摘要
------------
* 站点为 PHP 服务端渲染（SSR），无公开 JSON 检索接口：
    - 首页搜索框（input[name=home_search]）点击「搜索」直接跳转
      /project?search=<kw>（图纸）或 /engineer?search=<kw>（工程师）
    - 结果页 /project?search=<kw>&page=<n> 服务端直出 40 条/页的 HTML，
      「滚动加载更多」只是用 $.ajax 再取下一页 HTML 片段后注入
      .home-drawing-more 容器（见页面内联 JS loadMoreDrawings()），并非 JSON API
    - /api/* 下确有项目列表控制器，但受登录中间件保护，匿名访问返回
      HTTP 401 {"code":401,"msg":"请登录后操作"}（探针 /api/project/getList、
      /api/project/list、/api/project/index 均 401；不存在的方法返回 404
      {"code":404,"msg":"An error occurred"}）→ 登录墙，因此走 SSR HTML 方案
* 无签名、无 token、无 WAF 挑战：匿名请求不需要 token 头、不带 Cookie 也能拿到结果
  （JS 里的 commonHeader={token:getCookie('token')} 为空串即可）
* 分页：page 从 1 开始，每页固定 40 条，size 参数不存在（传 size=20/40/100 直接 400）
* 总数：结果页内被注释掉的模板 <span>共N份图纸</span> 仍由服务端填充，
  可直接正则取出；站内总数上限 10000（超过的类目一律显示 10000）
* 排序：无显式 sort 参数，默认即站内排序；筛选参数见 FILTERS

用法
----
    python code/lazystones_client.py 螺丝
    python code/lazystones_client.py 椅子 --page 2
    python code/lazystones_client.py 螺丝 --software STEP --json
"""
from __future__ import annotations

import argparse
import html as _html
import json
import os
import re
import sys
import time

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(_HERE), "code"))
sys.path.insert(0, _HERE)

from netkit import client  # noqa: E402  统一代理出网（强制 127.0.0.1:9906）

SITE = "lazystones"
BASE = "https://www.lazystones.com"
SEARCH_URL = BASE + "/project"          # 图纸检索（服务端渲染）
ENGINEER_URL = BASE + "/engineer"       # 工程师/作者检索
PAGE_SIZE = 40                          # 服务端固定 40 条/页，不可调
TOTAL_CAP = 10000                       # 站内 total 显示上限
MIN_INTERVAL = 1.2                      # 同站节流（>=1s 硬约束）
DEFAULT_TIMEOUT = 45                    # 站点较慢，超时给足
_last_ts = [0.0]

# 站点支持的筛选参数（取自结果页筛选条的真实 href）
FILTERS = {
    "category_type": None,   # mechanical_equipment / equipment_components / ...
    "drawing_type": None,    # free / original / recommend / charge / show / download
    "software": None,        # SOLIDWORKS / AutoCAD / PROE / UG / CATIA / SolidEdge / Inventor / Sketchup / Parasolid / STEP / IGES
}


def _throttle(interval: float = MIN_INTERVAL) -> None:
    """同站请求节流：保证相邻请求间隔 >= interval 秒。"""
    delta = time.time() - _last_ts[0]
    if delta < interval:
        time.sleep(interval - delta)
    _last_ts[0] = time.time()


def _strip(s: str) -> str:
    return _html.unescape(re.sub(r"<[^>]+>", "", s or "")).strip()


def _int(s: str) -> int:
    m = re.search(r"\d+", s or "")
    return int(m.group(0)) if m else 0


def _absolute(u: str) -> str:
    if not u:
        return ""
    if u.startswith("//"):
        return "https:" + u
    if u.startswith("/"):
        return BASE + u
    return u


def fetch_html(keyword: str, page: int = 1, timeout: int = DEFAULT_TIMEOUT,
               tries: int = 3, **filters) -> str:
    """取检索结果页 HTML（带节流 + 失败换节点重试）。

    失败重试已经由 netkit.get 内部按 rotate 换节点完成；这里再包一层，
    因为该站偶发 45s 读超时，需要额外的整轮重试。
    """
    params = {"search": keyword}
    if page and int(page) > 1:
        params["page"] = int(page)
    for k, v in filters.items():
        if v:
            params[k] = v

    last_err = None
    for attempt in range(3):
        _throttle()
        try:
            with client(SITE, timeout=timeout) as c:
                r = c.get(SEARCH_URL, params=params, timeout=timeout,
                          headers={"Referer": BASE + "/",
                                   "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"})
            if r.status_code == 200:
                return r.content.decode("utf-8", "replace")
            if r.status_code == 404:          # 页码越界
                return ""
            last_err = "HTTP %d" % r.status_code
        except Exception as e:                # 读超时 / 连接重置
            last_err = "%s: %s" % (type(e).__name__, str(e)[:120])
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("lazystones 检索失败(%s) keyword=%r page=%s" % (last_err, keyword, page))


# ---------------------------------------------------------------- 解析
_TOTAL_RE = re.compile(r"共\s*(\d+)\s*份图纸")
_TITLE_RE = re.compile(r'<h2 class="title[^"]*">(.*?)</h2>', re.S)
_PID_RE = re.compile(r'data-project_id="(\d+)"')
_HREF_RE = re.compile(r'<a class="toPage" href="([^"]+)"')
_IMG_RE = re.compile(r'<img class="img"[^>]*src="([^"]+)"')
_EYE_RE = re.compile(r'<div class="eye">\s*([\d,]+)')
_LOVE_RE = re.compile(r'<div class="love collect_button"[^>]*>\s*([\d,]+)')
_DOWN_RE = re.compile(r'<div class="down">\s*([\d,]+)')
_GOLD_RE = re.compile(r'<div class="gold_coin">\s*([\d,]+)')
_SOFT_RE = re.compile(r'<div class="con-t">\s*([^<]*)</div>')
_DATE_RE = re.compile(r'<div class="date">\s*([^<]*)</div>')
_AUTHOR_RE = re.compile(r'class="vip_avatar"[^>]*alt="([^"]*)"')


def parse_items(html_text: str) -> list[dict]:
    """从结果页 HTML 中抽取条目（最多 40 条/页），字段已归一化。"""
    if not html_text:
        return []
    box = html_text.find('id="list_project_box"')
    if box < 0:
        return []
    tail = html_text[box:]
    end = tail.find('<div class="home-drawing-more')
    if end > 0:
        tail = tail[:end]

    items: list[dict] = []
    for block in tail.split('<div class="lis">')[1:]:
        pid = _PID_RE.search(block)
        title = _TITLE_RE.search(block)
        if not (pid or title):
            continue
        href = _HREF_RE.search(block)
        img = _IMG_RE.search(block)
        author = _AUTHOR_RE.search(block)
        soft = _SOFT_RE.search(block)
        date = _DATE_RE.search(block)
        gold = _GOLD_RE.search(block)
        project_id = pid.group(1) if pid else ""
        items.append({
            # --- 归一化字段（统一命名）---
            "title": _strip(title.group(1)) if title else "",
            "price": _int(gold.group(1)) if gold else 0,      # 金币价，0=免费
            "sku": project_id,                               # 站点无 SKU，用 project_id
            "url": _absolute(href.group(1)) if href else (BASE + "/project/" + project_id if project_id else ""),
            "image": _absolute(img.group(1)) if img else "",
            # --- 站点原始字段 ---
            "project_id": project_id,
            "views": _int(_EYE_RE.search(block).group(1)) if _EYE_RE.search(block) else 0,
            "collects": _int(_LOVE_RE.search(block).group(1)) if _LOVE_RE.search(block) else 0,
            "downloads": _int(_DOWN_RE.search(block).group(1)) if _DOWN_RE.search(block) else 0,
            "software": _strip(soft.group(1)) if soft else "",
            "date": _strip(date.group(1)) if date else "",
            "author": _strip(author.group(1)) if author else "",
        })
    return items


def parse_total(html_text: str) -> int:
    m = _TOTAL_RE.search(html_text or "")
    return int(m.group(1)) if m else 0



# ================================================================ 详情页抽取
# 结论（2026-12 实测，URL 样例 /project/8476）:
#  * 详情页为 PHP SSR 单页，标题/简介/封面/图集/文件表/金币价全部在 HTML 里，
#    同时页面底部还有一段 schema.org JSON-LD（CreativeWork + 3DModel），
#    含 name/description/datePublished/image[]/encodingFormat/about(软件)/author。
#  * 「下载」按钮是 <div class="down downFile" data-project_id="8476"
#    data-download-cost="0" data-list-gold="0">，点击走前端 checkLoginAndLogin()，
#    未登录直接弹登录框 → 匿名拿不到直链。
#  * 真实取链序列（页面内联 JS executeProjectDownload）:
#      POST /api/project/downloadCheck  {project_id}  -> 校验次数/是否本人/是否已下载
#      POST /api/project/download       {project_id}  -> {"code":1,"data":{"link":"<OSS 签名直链>"}}
#    匿名实测两接口均为 401 {"code":401,"msg":"请登录后操作"} (application/json)。
#  * 因此 detail() 默认给出 type="api" + requires="login|points" + 接口形态；
#    传入登录 cookie（token=...）时会真的调接口取出 link 并 head_probe 验证。
DL_CHECK_API = BASE + "/api/project/downloadCheck"
DL_LINK_API = BASE + "/api/project/download"

_EXT_FORMAT = {
    "sldprt": "SOLIDWORKS", "sldasm": "SOLIDWORKS", "slddrw": "SOLIDWORKS",
    "step": "STEP", "stp": "STEP", "igs": "IGES", "iges": "IGES",
    "x_t": "Parasolid", "x_b": "Parasolid",
    "prt": "PROE/UG", "asm": "PROE/UG",
    "catpart": "CATIA", "catproduct": "CATIA",
    "ipt": "Inventor", "iam": "Inventor", "skp": "Sketchup",
    "dwg": "DWG", "dxf": "DXF", "pdf": "PDF", "zip": "ZIP", "rar": "RAR",
    "obj": "OBJ", "stl": "STL", "3ds": "3DS", "max": "3ds Max", "jt": "JT",
    "3dm": "Rhino", "x3d": "X3D",
}
_IMG_SKIP = ("logo", "icon", "qrcode", "avatar", "banner", "sprite", "loading", "ad_")
_LD_RE = re.compile(r'<script[^>]+type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_H1_RE = re.compile(r'<h1[^>]*class="[^"]*title[^"]*"[^>]*>(.*?)</h1>', re.S)
_INTRO_RE = re.compile(r'<div class="(?:des|explain-des|project-desc)"[^>]*>(.*?)</div>', re.S)
_FILE_ROW_RE = re.compile(r"<tr>\s*<td[^>]*>\s*\d+\s*</td>\s*<td[^>]*>(.*?)</td>\s*<td[^>]*>(.*?)</td>\s*</tr>", re.S)
_DLBTN_RE = re.compile(r'<div[^>]*class="[^"]*downFile[^"]*"[^>]*>', re.I)


def _detail_url(key) -> str:
    """SKU/ID/URL 归一化成详情页 URL"""
    s = str(key or "").strip()
    if s.startswith("http"):
        return s
    m = re.search(r"(\d+)", s)
    if not m:
        raise ValueError("lazystones.detail 需要 project_id 或详情页 URL: %r" % key)
    return BASE + "/project/" + m.group(1)


def _fetch_detail(url: str, timeout: int = 90, cookie: str = "") -> str:
    """取详情页 HTML：绑定节点优先，失败换节点重试（站点偶发 45s+ 读超时）"""
    last = None
    headers = {"Referer": BASE + "/",
               "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"}
    if cookie:
        headers["Cookie"] = cookie
    for attempt in range(4):
        _throttle()
        try:
            with client(SITE, rotate=attempt, timeout=timeout, headers=headers) as c:
                r = c.get(url)
            if r.status_code == 200 and len(r.content) > 2000:
                return r.content.decode("utf-8", "replace")
            last = "HTTP %d len=%d" % (r.status_code, len(r.content))
            if r.status_code in (404, 410):
                break
        except Exception as e:
            last = "%s: %s" % (type(e).__name__, str(e)[:100])
        time.sleep(1.5 * (attempt + 1))
    raise RuntimeError("lazystones 详情页失败(%s) url=%s" % (last, url))


def _ld_objects(html_text: str) -> list:
    """页面内 application/ld+json -> 扁平对象列表"""
    out = []
    for raw in _LD_RE.findall(html_text):
        try:
            obj = json.loads(raw.strip())
        except Exception:
            continue
        items = obj.get("@graph") if isinstance(obj, dict) else obj
        if not isinstance(items, list):
            items = [obj]
        for it in items:
            if isinstance(it, dict):
                out.append(it)
    return out


def _ld_main(objs) -> dict:
    for o in objs:
        if o.get("@type") in ("CreativeWork", "3DModel", "Product", "ImageObject"):
            return o
    return {}


def _gallery(html_text: str) -> list:
    """主图集：id=img-v 里每个 slide 的原图 href（退回 img src，兼容 data-original）"""
    start = html_text.find('id="img-v"')
    if start < 0:
        return []
    end = html_text.find('<div class="swiper">', start)
    block = html_text[start:end if end > 0 else start + 40000]
    out, seen = [], set()
    for m in re.finditer(r"<a[^>]+href=[\"']([^\"']+)[\"'][^>]*>\s*<img", block, re.I):
        u = _absolute(_html.unescape(m.group(1)))
        if u not in seen:
            seen.add(u); out.append(u)
    for m in re.finditer(r"<img[^>]+(?:data-original|data-src|src)=[\"']([^\"']+)[\"']", block, re.I):
        u = _absolute(_html.unescape(m.group(1)))
        if u not in seen:
            seen.add(u); out.append(u)
    return out


def _clean_images(urls, limit: int = 10) -> list:
    out, seen = [], set()
    for u in urls:
        if not u:
            continue
        low = u.lower()
        if any(w in low for w in _IMG_SKIP):
            continue
        if not re.search(r"\.(jpg|jpeg|png|webp|avif|gif)(\?|$)", low):
            continue
        k = low.split("?")[0]
        if k in seen:
            continue
        seen.add(k); out.append(u)
        if len(out) >= limit:
            break
    return out


def _file_table(html_text: str) -> list:
    """「文件列表」tab 的 <table> -> [{name, size, bytes}]"""
    start = html_text.find('id="templatefn"')
    if start < 0:
        return []
    end = html_text.find("</tbody>", start)
    block = html_text[start:end if end > 0 else start + 20000]
    out = []
    for name, size in _FILE_ROW_RE.findall(block):
        nm = _strip(name)
        if not nm:
            continue
        out.append({"name": nm, "size": _strip(size), "bytes": _size_bytes(size)})
    return out


def _size_bytes(s) -> int:
    m = re.search(r"([\d.]+)\s*([KMG]?)", str(s or ""), re.I)
    if not m:
        return 0
    v = float(m.group(1))
    return int(v * {"": 1, "K": 1024, "M": 1024 ** 2, "G": 1024 ** 3}[m.group(2).upper()])


def _human_size(n: int) -> str:
    for unit in ("B", "K", "M", "G"):
        if n < 1024 or unit == "G":
            return ("%d%s" % (n, unit)) if unit == "B" else ("%.2f%s" % (n, unit))
        n /= 1024.0
    return ""


def _dl_button(html_text: str) -> dict:
    """下载按钮上的 project_id / 金币数"""
    m = _DLBTN_RE.search(html_text)
    tag = m.group(0) if m else ""
    def _attr(n):
        mm = re.search(r'data-%s="([^"]*)"' % n.replace("_", "[-_]?"), tag, re.I)
        return mm.group(1) if mm else ""
    cost = _int(_attr("download_cost") or _attr("download-cost"))
    list_gold = _int(_attr("list_gold") or _attr("list-gold"))
    return {"tag": tag,
            "project_id": _attr("project_id") or _attr("project-id"),
            "cost": cost, "list_gold": list_gold,
            "label": _strip(re.sub(r"<[^>]+>", "", html_text[m.end():m.end() + 40])) if m else ""}


_SKIP_EXT = {"jpg", "jpeg", "png", "gif", "webp", "bmp", "svg", "txt", "docx",
             "bak", "dwf", "xdw", "tmp", "db", "lnk", "url"}


def _formats(files) -> tuple:
    """文件表 -> (CAD 格式串, 文件数)。

    只认 CAD/文档主格式：先取已知扩展名；一个都没有时才退回大写扩展名。
    图片附件(jpg/png)、备份/垃圾文件(bak/xdw)不计入格式。
    """
    known, generic, seen = [], [], set()
    for f in files:
        ext = f["name"].rsplit(".", 1)[-1].lower() if "." in f["name"] else ""
        if not ext or ext in _SKIP_EXT:
            continue
        fmt = _EXT_FORMAT.get(ext)
        if fmt:
            if fmt not in seen:
                seen.add(fmt); known.append(fmt)
        elif ext.upper() not in seen:
            seen.add(ext.upper()); generic.append(ext.upper())
    order = known or generic
    return ("/".join(order[:3]), len(files))


def _probe(site: str, url: str, rng: str = "bytes=0-65535", timeout: int = 20,
           tries: int = 5, referer: str = "") -> dict:
    """Range 探测（只取前 64KB），绑定节点失败时按 rotate 换节点重试。

    实测：绑定节点(rotate=0) 到图片 CDN html.lazystones.com 常报
    SSL UNEXPECTED_EOF，换 1~4 号节点即可 206 image/jpeg，所以这里必须轮换。
    """
    last = {"status": "ERR", "err": "no-attempt"}
    h = {"Range": rng, "Referer": referer or (BASE + "/"),
         "Accept": "image/avif,image/webp,image/*,*/*;q=0.8"}
    order = []
    if site in _IMG_ROT:
        order.append(_IMG_ROT[site])
    order += [r for r in (0, 1, 4, 2, 3, 5) if r not in order]
    for attempt in order[:tries]:
        _throttle(0.6)
        try:
            with client(site, rotate=attempt, timeout=timeout) as c:
                r = c.get(url, headers=h)
            out = {"status": r.status_code,
                   "content_type": (r.headers.get("content-type") or "")[:60],
                   "content_length": r.headers.get("content-length") or "",
                   "content_disposition": (r.headers.get("content-disposition") or "")[:100],
                   "bytes": len(r.content)}
            try:
                from netkit import site_node
                nd = site_node(site, rotate=attempt)
                out["node"] = nd.get("node"); out["exit_ip"] = nd.get("exit_ip")
            except Exception:
                pass
            if r.status_code in (200, 206):
                _IMG_ROT[site] = attempt
                return out
            last = out
        except Exception as e:
            last = {"status": "ERR", "err": "%s(rot=%d)" % (type(e).__name__, attempt)}
        time.sleep(0.6)
    return last


_ANON_DL = {}
_IMG_ROT = {}          # 图片 CDN 可用节点缓存（绑定节点到 html.lazystones.com 会 SSL EOF）


def _anon_probe(project_id: str) -> dict:
    """匿名探一次下载接口（进程内缓存），用于证据记录，避免每次 detail 都打接口"""
    if "v" not in _ANON_DL:
        _ANON_DL["v"] = _dl_api(project_id, "")
    return _ANON_DL["v"]


def _dl_api(project_id: str, cookie: str, timeout: int = 45) -> dict:
    """带登录 cookie 时真正调接口换直链：downloadCheck -> download -> data.link"""
    out = {"tried": True, "cookie": bool(cookie), "check": None, "link": None, "hint": ""}
    h = {"Referer": BASE + "/project/" + str(project_id),
         "X-Requested-With": "XMLHttpRequest", "Origin": BASE,
         "Accept": "application/json, text/javascript, */*; q=0.01"}
    if cookie:
        h["Cookie"] = cookie
    try:
        with client(SITE, timeout=timeout, headers=h) as c:
            rc = c.post(DL_CHECK_API, data={"project_id": project_id})
            out["check"] = {"status": rc.status_code,
                            "body": rc.text[:300]}
            if rc.status_code == 200:
                rl = c.post(DL_LINK_API, data={"project_id": project_id})
                out["link_status"] = rl.status_code
                out["link_body"] = rl.text[:300]
                try:
                    j = rl.json()
                except Exception:
                    j = {}
                out["code"] = j.get("code")
                out["hint"] = str(j.get("msg") or "")[:120]
                link = ((j.get("data") or {}) or {}).get("link") if isinstance(j.get("data"), dict) else None
                if link:
                    out["link"] = link
    except Exception as e:
        out["err"] = "%s: %s" % (type(e).__name__, str(e)[:100])
    return out


def parse_detail(html_text: str, url: str, cookie: str = "",
                 probe: bool = True) -> dict:
    """纯解析：把已取到的详情页 HTML 转成 detailkit 契约结构（不联网取页）。"""
    import detailkit as dk

    meta = dk.meta(html_text)
    objs = _ld_objects(html_text)
    ld = _ld_main(objs)
    btn = _dl_button(html_text)
    files = _file_table(html_text)
    pid = btn.get("project_id") or (re.search(r"/project/(\d+)", url).group(1)
                                   if re.search(r"/project/(\d+)", url) else "")

    # ---- 标题：h1 > ld.name > og:title > <title>（去掉站点后缀）
    h1 = _H1_RE.search(html_text)
    title = _strip(h1.group(1)) if h1 else ""
    if not title:
        title = _strip(ld.get("name") or "")
    if not title:
        title = meta.get("og_title") or meta.get("title") or ""
    title = re.sub(r"\s*[–\-|]\s*懒石网\s*$", "", title).strip()

    # ---- 介绍：meta description > og:description > ld.description > 正文块 > 兜底拼装
    intro = ""
    for cand in (meta.get("desc"), meta.get("og_description"),
                 _strip(ld.get("description") or "")):
        if cand and len(_strip(cand)) >= 40:
            intro = _strip(cand)
            break
    if not intro:
        m = _INTRO_RE.search(html_text)
        if m and len(_strip(m.group(1))) >= 40:
            intro = _strip(m.group(1), 500)
    if not intro:
        fmt_hint, nfile = _formats(files)
        intro = _strip(" ".join(x for x in [
            title, str(ld.get("about") or ""), "3D模型/工程图",
            ("属于 " + _strip(str(ld.get("genre")))) if ld.get("genre") else "",
            ("提供 %s 文件" % fmt_hint) if fmt_hint else "",
            ("共 %d 个文件" % nfile) if nfile else "",
            "可在线预览，供设计参考。"] if x))[:400]

    # ---- 图集 / 封面（只取本条目：gallery -> JSON-LD image -> og:image；最后才兜底全页 img）
    gal = _clean_images(_gallery(html_text), limit=10)
    ld_imgs = [_absolute(u) for u in (ld.get("image") if isinstance(ld.get("image"), list) else [])]
    if gal:
        imgs = _clean_images(gal + ld_imgs, limit=10)
    else:
        imgs = _clean_images([meta.get("og_image") or ""] + ld_imgs, limit=10)
        if not imgs:
            imgs = _clean_images(dk.images(html_text, BASE), limit=10)
    cover = meta.get("og_image") or (imgs[0] if imgs else "")
    cover = _absolute(cover)

    # ---- 下载：金币/文件格式/接口形态
    fmt_hint, nfile = _formats(files)
    size_sum = sum(f["bytes"] for f in files)
    size = _human_size(size_sum) if size_sum else ""
    m_size = re.search(r"大小\s*([\d.]+\s*[KMG]?B?)",
                       (meta.get("desc") or meta.get("og_description") or ""))
    size_meta = m_size.group(1) if m_size else ""
    if not size:
        size = size_meta
    cost, list_gold = btn.get("cost", 0), btn.get("list_gold", 0)
    if cost > 0:
        requires = "points"
        note = ("需登录且消耗 %d 金币（标价 %d）；匿名请求 /api/project/download 返回 "
                "401 请登录后操作。取链序列：POST %s {project_id:%s} → POST %s "
                "{project_id:%s} → data.link（OSS 签名直链，短时有效）"
                % (cost, list_gold or cost, DL_CHECK_API, pid, DL_LINK_API, pid))
    else:
        requires = "login"
        note = ("免费（0 金币）但仍需登录：页面 checkLoginAndLogin() 在点击时拦截，"
                "匿名 POST /api/project/download 返回 401 请登录后操作。取链序列："
                "POST %s {project_id:%s} → POST %s {project_id:%s} → data.link"
                % (DL_CHECK_API, pid, DL_LINK_API, pid))

    api_info = _dl_api(pid, cookie) if cookie else (_anon_probe(pid) if probe else {})
    dl = {"url": None, "type": "api", "format": fmt_hint, "size": size,
          "requires": requires, "note": note}

    if cookie and api_info.get("link"):
        link = api_info["link"]
        p = _probe(SITE, link, timeout=20, referer=url) if probe else {}
        dl.update({"url": link, "type": "direct",
                   "note": ("带 cookie 取链成功：POST /api/project/download → data.link；"
                            "Range 探测 %s %s %s" % (p.get("status"), p.get("content_type"),
                                                     p.get("content_length")))})
    elif cookie:
        dl["note"] += "；本次带 cookie 取链未拿到 link（%s）" % (
            api_info.get("hint") or api_info.get("err") or "code=%s" % api_info.get("code"))
    else:
        dl["note"] += "；带 Cookie 调用方式：detail(url, cookie='token=xxx')"

    # ---- 封面校验（content-type 必须 image/*）
    verified = False
    cover_probe = {}
    if probe and cover:
        cover_probe = _probe(SITE, cover, timeout=20, referer=url)
        verified = (cover_probe.get("status") in (200, 206) and
                    str(cover_probe.get("content_type", "")).startswith("image/"))

    extra = {
        "project_id": pid,
        "author": _strip(ld.get("author", {}).get("name") if isinstance(ld.get("author"), dict)
                         else (ld.get("author") or "")),
        "author_url": (ld.get("author", {}) or {}).get("url", "") if isinstance(ld.get("author"), dict) else "",
        "date": _strip(ld.get("datePublished") or ""),
        "views": _int(re.search(r'<div class="eye">\s*([\d,]+)', html_text).group(1))
                 if re.search(r'<div class="eye">\s*([\d,]+)', html_text) else 0,
        "downloads": _int(re.search(r'<div class="down download_num">\s*([\d,]+)', html_text).group(1))
                     if re.search(r'<div class="down download_num">\s*([\d,]+)', html_text) else 0,
        "collects": _int(re.search(r'<div class="love[^"]*">\s*([\d,]+)', html_text).group(1))
                    if re.search(r'<div class="love[^"]*">\s*([\d,]+)', html_text) else 0,
        "price": cost,
        "price_label": "免费" if cost == 0 else "%d 金币" % cost,
        "filecount": nfile,
        "size_meta": size_meta,
        "files": files[:20],
        "software": _strip(ld.get("about") or ""),
        "category": _strip(ld.get("genre") or ""),
        "intro_len": len(intro),
        "cover_source": "og:image" if meta.get("og_image") else ("gallery[0]" if imgs else ""),
        "cover_probe": cover_probe,
        "download_api": {"check": "POST " + DL_CHECK_API + " {project_id}",
                         "link": "POST " + DL_LINK_API + " {project_id} -> data.link",
                         "anonymous": api_info.get("check", {}).get("status") if isinstance(api_info.get("check"), dict) else None,
                         "shape": "{\"code\":1,\"data\":{\"link\":\"https://...signed...\"}}"},
        "ld_type": ld.get("@type", ""),
        "verified_cover": verified,
        "http": 200,
    }

    d = dk.pack(SITE, pid, url, title, intro, cover, imgs, dl, extra)
    d["verified"] = bool(verified)
    return d


def detail(url_or_sku, cookie: str = "", probe: bool = True,
           timeout: int = 45) -> dict:
    """详情页三件套 + 图集 + 下载（字段契约见 code/detailkit.py）。

    url_or_sku : 详情页 URL 或 project_id（如 "8476"）
    cookie     : 可选登录 Cookie（形如 "token=xxx"）。带上后走
                 POST /api/project/download 真取 OSS 签名直链；
                 不带则只给接口形态（requires=login/points）。
    probe      : 是否用 Range 探测封面图 / 直链（只取前 64KB，不整包下载）

    返回 detailkit.pack 标准结构 + extra。
    """
    url = _detail_url(url_or_sku)
    html_text = _fetch_detail(url, timeout=timeout, cookie=cookie)
    return parse_detail(html_text, url, cookie=cookie, probe=probe)


# ---------------------------------------------------------------- 对外接口
def search_page(keyword: str, page: int = 1, **filters) -> dict:
    """取整页结果：{"keyword","page","total","items"}。"""
    text = fetch_html(keyword, page=page, **filters)
    return {"keyword": keyword, "page": page, "total": parse_total(text),
            "items": parse_items(text)}


def search(keyword: str, page: int = 1, size: int = 20, **filters) -> list[dict]:
    """站内关键词检索。

    keyword: 关键词（中文/英文均可，空格分词由服务端处理）
    page   : 页码，从 1 开始
    size   : 期望条数（服务端固定 40 条/页，此处按 size 截断，最大 40）
    返回   : [{title, price, sku, url, image, project_id, views, collects,
               downloads, software, date, author}, ...]
    """
    size = max(1, min(int(size or PAGE_SIZE), PAGE_SIZE))
    data = search_page(keyword, page=page, **filters)
    return data["items"][:size]


def search_all(keyword: str, max_pages: int = 3, **filters) -> list[dict]:
    """翻页聚合（默认最多 3 页 = 120 条，控制请求数）。"""
    out: list[dict] = []
    for p in range(1, max_pages + 1):
        data = search_page(keyword, page=p, **filters)
        if not data["items"]:
            break
        out.extend(data["items"])
        if len(out) >= data["total"]:
            break
    return out


# ---------------------------------------------------------------- CLI
def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="懒石网 lazystones.com 关键词检索 / 详情页抽取（经代理）")
    ap.add_argument("keyword", help="检索关键词，如 螺丝 / 椅子；或详情页 URL / project_id")
    ap.add_argument("--detail", action="store_true", help="按详情页模式跑（keyword 可为 URL 或 project_id）")
    ap.add_argument("--cookie", default="", help="详情页模式：登录 Cookie，如 token=xxx")
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--size", type=int, default=20)
    ap.add_argument("--software", default="", choices=[""] + [v for v in (
        "SOLIDWORKS", "AutoCAD", "PROE", "UG", "CATIA", "SolidEdge",
        "Inventor", "Sketchup", "Parasolid", "STEP", "IGES")])
    ap.add_argument("--drawing_type", default="",
                    choices=["", "free", "original", "recommend", "charge", "show", "download"])
    ap.add_argument("--json", action="store_true", help="输出 JSON")
    args = ap.parse_args(argv)

    if args.detail or str(args.keyword).startswith("http"):
        d = detail(args.keyword, cookie=args.cookie)
        if args.json:
            print(json.dumps(d, ensure_ascii=False, indent=2))
            return 0
        dl = d["download"]
        print("标题 : %s" % d["title"])
        print("介绍 : %s" % d["intro"])
        print("封面 : %s  (verified=%s)" % (d["cover"], d["verified"]))
        print("图集 : %d 张" % len(d["images"]))
        print("下载 : %s [%s/%s/%s/%s]" % (dl["url"] or "无", dl["type"], dl["format"],
                                          dl["size"], dl["requires"]))
        print("备注 : %s" % dl["note"])
        return 0

    filters = {}
    if args.software:
        filters["software"] = args.software
    if args.drawing_type:
        filters["drawing_type"] = args.drawing_type

    data = search_page(args.keyword, page=args.page, **filters)
    items = data["items"][: max(1, min(args.size, PAGE_SIZE))]

    if args.json:
        print(json.dumps({"keyword": args.keyword, "page": args.page,
                          "total": data["total"], "count": len(items),
                          "items": items}, ensure_ascii=False, indent=2))
        return 0

    print("关键词: %s | 页码: %d | total: %d | 本页: %d" % (
        args.keyword, args.page, data["total"], len(items)))
    for i, it in enumerate(items, 1):
        print("%2d. %-40s id=%-7s 金币=%-3d %-14s %s" % (
            i, it["title"][:40], it["sku"], it["price"], it["software"], it["date"]))
        print("    %s" % it["url"])
    if not items:
        print("（无结果：total=0 或页码越界）")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
