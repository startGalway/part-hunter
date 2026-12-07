#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
yhdfa_client.py —— 怡合达（www.yhdfa.com）站内商品检索客户端

结论（详见 recon/yhdfa.md）：
  * 站内检索页是 Nuxt SSR：GET https://www.yhdfa.com/product/search/{关键词}
    返回**服务端渲染的 HTML**，其中直接含商品卡片（标题 / 型号链接 / 属性表 / 总数）。
  * 站点前置阿里云 WAF（Tengine + acw_sc__v2 挑战），所有 HTML/JSON 请求都会先返回
    23682 字节的 JS 挑战页，必须算出 acw_sc__v2 才能取到数据。
    该挑战的 JS 是逐站点混淆的变体，纯 Python/Node 复算出的值服务端不认
    （实测），所以这里用**无头 Chromium + CDP** 让真浏览器自己算，再把 cookie 交给
    netkit 发真正的数据请求（数据请求仍然 100% 走 netkit 代理链）。
  * 翻页（第 2 页起）由前端调用加密接口
    POST /apiFAServer/faSearchFront/fa/search/front/v3/0/search/list
    （body 为 AES 密文 + 头部 nonce/timestamp/signature 签名），本客户端不做，
    见 recon/yhdfa.md「未解部分」。

用法：
    ./.venv/bin/python code/yhdfa_client.py 螺丝
    ./.venv/bin/python code/yhdfa_client.py 轴承 --json
    from yhdfa_client import search
    search("联轴器")            # -> list[dict]

环境变量：
    YHD_COOKIE  直接指定 acw_sc__v2 cookie（形如 "acw_sc__v2=xxx; acw_tc=yyy"），
                跳过浏览器；适合已手工拿到 cookie 的场景。
    YHD_CHROME  指定 Chromium/Chrome 可执行文件路径。
"""
import json
import os
import re
import shutil
import socket
import base64
import struct
import subprocess
import sys
import time
import html as _html
import urllib.parse
from http.client import HTTPConnection

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client, save, site_node  # noqa: E402

SITE = "yhdfa"
BASE = "https://www.yhdfa.com"
SEARCH_TPL = BASE + "/product/search/{kw}"
# 前端翻页用的加密接口（未逆向，仅记录）
AJAX_SEARCH = BASE + "/apiFAServer/faSearchFront/fa/search/front/v3/0/search/list"

CACHE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
                     "artifacts", SITE, ".waf_cookie.json")
THROTTLE = 1.05          # 站点要求 >=1s
_LAST_HIT = [0.0]

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")


class YhdfaError(RuntimeError):
    pass


# --------------------------------------------------------------------------
# 极简 WebSocket 客户端（只为实现 CDP，不引入额外依赖）
# --------------------------------------------------------------------------
class _WS:
    def __init__(self, url, timeout=30):
        m = re.match(r"ws://([^:/]+):(\d+)(/.*)$", url)
        if not m:
            raise YhdfaError("bad ws url: %s" % url)
        host, port, path = m.group(1), int(m.group(2)), m.group(3)
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.sock.settimeout(timeout)
        key = base64.b64encode(os.urandom(16)).decode()
        req = ("GET %s HTTP/1.1\r\nHost: %s:%d\r\nUpgrade: websocket\r\n"
               "Connection: Upgrade\r\nSec-WebSocket-Key: %s\r\n"
               "Sec-WebSocket-Version: 13\r\n\r\n" % (path, host, port, key))
        self.sock.sendall(req.encode())
        buf = b""
        while b"\r\n\r\n" not in buf:
            buf += self.sock.recv(4096)
        if b"101" not in buf.split(b"\r\n")[0]:
            raise YhdfaError("ws handshake failed: %r" % buf[:120])

    def send(self, text):
        data = text.encode()
        head = bytearray([0x81])
        n = len(data)
        if n < 126:
            head.append(0x80 | n)
        elif n < 65536:
            head.append(0x80 | 126)
            head += struct.pack(">H", n)
        else:
            head.append(0x80 | 127)
            head += struct.pack(">Q", n)
        mask = os.urandom(4)
        head += mask
        masked = bytes(b ^ mask[i % 4] for i, b in enumerate(data))
        self.sock.sendall(bytes(head) + masked)

    def _recv_exact(self, n):
        buf = b""
        while len(buf) < n:
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise YhdfaError("ws closed")
            buf += chunk
        return buf

    def recv(self):
        while True:
            b1, b2 = self._recv_exact(2)
            opcode = b1 & 0x0F
            ln = b2 & 0x7F
            if ln == 126:
                ln = struct.unpack(">H", self._recv_exact(2))[0]
            elif ln == 127:
                ln = struct.unpack(">Q", self._recv_exact(8))[0]
            payload = self._recv_exact(ln) if ln else b""
            if opcode == 0x8:
                raise YhdfaError("ws close frame")
            if opcode == 0x9:            # ping -> pong
                self._pong(payload)
                continue
            if opcode in (0x1, 0x2, 0x0):
                return payload.decode("utf-8", "replace")

    def _pong(self, payload):
        head = bytearray([0x8A])
        n = len(payload)
        head.append(0x80 | n)
        mask = os.urandom(4)
        head += mask
        self.sock.sendall(bytes(head) + bytes(b ^ mask[i % 4] for i, b in enumerate(payload)))

    def close(self):
        try:
            self.sock.close()
        except Exception:
            pass


class _CDP:
    def __init__(self, ws_url):
        self.ws = _WS(ws_url)
        self.id = 0

    def call(self, method, params=None, timeout=40):
        self.id += 1
        mid = self.id
        self.ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
        t0 = time.time()
        while time.time() - t0 < timeout:
            msg = json.loads(self.ws.recv())
            if msg.get("id") == mid:
                if "error" in msg:
                    raise YhdfaError("cdp %s: %s" % (method, msg["error"]))
                return msg.get("result", {})
        raise YhdfaError("cdp timeout: %s" % method)

    def close(self):
        self.ws.close()


# --------------------------------------------------------------------------
# WAF cookie 获取（无头 Chromium 计算 acw_sc__v2）
# --------------------------------------------------------------------------
def _chrome_binary():
    env = os.environ.get("YHD_CHROME")
    if env and os.path.exists(env):
        return env
    home = os.path.expanduser("~")
    cands = []
    pw = os.path.join(home, "Library/Caches/ms-playwright")
    if os.path.isdir(pw):
        for d in sorted(os.listdir(pw), reverse=True):
            p = os.path.join(pw, d, "chrome-mac/Chromium.app/Contents/MacOS/Chromium")
            if os.path.exists(p):
                cands.append(p)
    cands += [
        "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
        "/Applications/Chromium.app/Contents/MacOS/Chromium",
        "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
        "/usr/bin/chromium", "/usr/bin/google-chrome",
    ]
    for c in cands:
        if os.path.exists(c):
            return c
    raise YhdfaError("未找到 Chromium/Chrome，可用 YHD_CHROME 指定路径，"
                     "或设置 YHD_COOKIE 直接给 cookie")


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def _http_local(port, method, path, timeout=5):
    c = HTTPConnection("127.0.0.1", port, timeout=timeout)
    c.request(method, path)
    r = c.getresponse()
    body = r.read()
    c.close()
    return body


def solve_waf_cookie(proxy_port=None, warm_url=None, timeout=45):
    """用无头 Chromium 访问站点让 WAF 挑战 JS 自行执行，返回 {name: value} 的 acw_* / 站点 cookie。
    proxy_port 为空或未启用代理时直连（公司网络下无所谓）。"""
    chrome = _chrome_binary()
    port = _free_port()
    profile = "/tmp/yhd_chrome_%d" % port
    shutil.rmtree(profile, ignore_errors=True)
    args = [chrome, "--headless=new", "--remote-debugging-port=%d" % port]
    try:
        from netkit import USE_PROXY
    except Exception:
        USE_PROXY = False
    if USE_PROXY and proxy_port:
        args.append("--proxy-server=http://127.0.0.1:%d" % int(proxy_port))
    args += ["--user-data-dir=%s" % profile, "--no-first-run", "--no-default-browser-check",
             "--disable-gpu", "--disable-dev-shm-usage", "--disable-extensions",
             "--window-size=1280,900", "about:blank"]
    proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        # 等 CDP 起来
        ver = None
        for _ in range(100):
            try:
                ver = json.loads(_http_local(port, "GET", "/json/version") or b"{}")
                if ver.get("webSocketDebuggerUrl"):
                    break
            except Exception:
                pass
            time.sleep(0.2)
        if not ver:
            raise YhdfaError("Chromium CDP 未就绪")
        tgt = json.loads(_http_local(port, "PUT", "/json/new?about:blank"))
        cdp = _CDP(tgt["webSocketDebuggerUrl"])
        try:
            cdp.call("Network.enable")
            cdp.call("Page.enable")
            cdp.call("Page.navigate", {"url": warm_url or (BASE + "/")})
            cookies = {}
            t0 = time.time()
            while time.time() - t0 < timeout:
                time.sleep(0.6)
                res = cdp.call("Network.getAllCookies")
                got = {}
                for c in res.get("cookies", []):
                    dom = c.get("domain", "")
                    if not dom.endswith("yhdfa.com"):
                        continue
                    # 同名 cookie 优先取 www 主域的（acw_tc 可能同时存在多个）
                    if c["name"] in got and "www" not in dom:
                        continue
                    got[c["name"]] = c["value"]
                if got.get("acw_sc__v2"):
                    cookies = got
                    break
            if not cookies.get("acw_sc__v2"):
                raise YhdfaError("浏览器未能获得 acw_sc__v2（超时）")
            return cookies
        finally:
            cdp.close()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=8)
        except Exception:
            proc.kill()


def _cookie_header(ck):
    keep = []
    for k in ("acw_tc", "acw_sc__v2"):
        if ck.get(k):
            keep.append("%s=%s" % (k, ck[k]))
    return "; ".join(keep)


def get_cookie(force=False):
    """优先 env -> 缓存(30min) -> 浏览器计算。返回 cookie 字典。"""
    env = os.environ.get("YHD_COOKIE")
    if env:
        d = {}
        for part in env.split(";"):
            if "=" in part:
                k, v = part.split("=", 1)
                d[k.strip()] = v.strip()
        return d
    if not force and os.path.exists(CACHE):
        try:
            c = json.load(open(CACHE))
            if time.time() - c.get("ts", 0) < 1800 and c.get("cookies", {}).get("acw_sc__v2"):
                return c["cookies"]
        except Exception:
            pass
    try:
        from netkit import USE_PROXY
    except Exception:
        USE_PROXY = False
    port = site_node(SITE)["port"] if USE_PROXY else None
    cookies = solve_waf_cookie(port, warm_url=SEARCH_TPL.format(kw=urllib.parse.quote("螺丝")))
    os.makedirs(os.path.dirname(CACHE), exist_ok=True)
    json.dump({"ts": time.time(), "cookies": cookies}, open(CACHE, "w"))
    return cookies


# --------------------------------------------------------------------------
# 抓取 + 解析
# --------------------------------------------------------------------------
def _throttle():
    dt = time.time() - _LAST_HIT[0]
    if dt < THROTTLE:
        time.sleep(THROTTLE - dt)
    _LAST_HIT[0] = time.time()


def _is_challenge(content):
    return b'<textarea id="renderData"' in content and b"aliyun_waf" in content


def _fetch(url, cookie, tries=3):
    last = None
    for i in range(tries):
        _throttle()
        try:
            with client(SITE) as c:
                r = c.get(url, headers={
                    "Cookie": _cookie_header(cookie),
                    "Accept-Encoding": "identity",
                    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
                    "Referer": BASE + "/",
                }, timeout=40)
            if _is_challenge(r.content):
                # cookie 失效 -> 重新解一次
                if i == 0:
                    cookie = get_cookie(force=True)
                    continue
                last = YhdfaError("WAF 挑战未通过")
                continue
            if r.status_code == 200:
                return r
            last = YhdfaError("HTTP %s" % r.status_code)
        except Exception as e:  # 网络/代理异常换节点重试
            last = e
        time.sleep(1.0 * (i + 1))
    raise last if isinstance(last, Exception) else YhdfaError("fetch failed")


_ATTR_RE = re.compile(r"<li[^>]*><span[^>]*>([^<]{1,30}?)：</span>\s*<span[^>]*>([^<]{0,200}?)</span></li>")
_TITLE_RE = re.compile(r'<div title="([^"]*)" class="name"')
_LINK_RE = re.compile(r'<a href="(/products/[^"]+)" target="_blank"')


def _clean(s):
    return _html.unescape(re.sub(r"\s+", " ", s or "")).strip()


def parse_search_html(html):
    """把 SSR 检索页解析成 {total, items:[{title,sku,url,attrs,...}]}"""
    total = None
    m = re.search(r"共\s*(?:<span[^>]*>)?\s*(\d+)\s*(?:</span>\s*)?件产品", html)
    if m:
        total = int(m.group(1))
    else:
        m = re.search(r'el-pagination__total">共\s*(\d+)\s*条', html)
        if m:
            total = int(m.group(1))

    links = list(_LINK_RE.finditer(html))
    items = []
    for idx, lm in enumerate(links):
        start = lm.end()
        end = links[idx + 1].start() if idx + 1 < len(links) else min(len(html), start + 6000)
        seg = html[start:end]
        href = lm.group(1)
        code = href.rsplit("/", 1)[-1]
        tm = _TITLE_RE.search(seg)
        title = _clean(tm.group(1)) if tm else ""
        attrs = {}
        for k, v in _ATTR_RE.findall(seg):
            attrs[_clean(k)] = _clean(v)
        if not title:
            continue
        items.append({
            "title": title,
            "sku": code,
            "url": BASE + href,
            "image": None,          # 列表页 SSR 不含图片地址（前端用加密接口补图）
            "price": None,          # 列表页不含价格（需登录/详情页）
            "brand": "怡合达",
            "attrs": attrs,
        })
    if total is None and not items:
        total = 0          # 无结果页：既无 "共 N 件产品" 也无卡片
    return {"total": total, "items": items}


def search(keyword, page=1, size=20, cookie=None):
    """站内关键词检索 -> list[dict]（title/sku/url/attrs/...）

    说明：SSR 检索页只渲染第 1 页（固定 20 条）；page>1 需要加密翻页接口，
    本函数对 page>1 直接返回 []，请改用更精确的关键词收敛结果。
    """
    if not keyword or not keyword.strip():
        raise YhdfaError("keyword 不能为空")
    if page != 1:
        sys.stderr.write("[yhdfa] 警告：服务端只 SSR 第 1 页；page=%s 无数据返回。\n" % page)
        return []
    ck = cookie or get_cookie()
    kw = urllib.parse.quote(keyword.strip())
    r = _fetch(SEARCH_TPL.format(kw=kw), ck)
    data = parse_search_html(r.text)
    items = data["items"][:size or 20]
    return items


def search_page(keyword, cookie=None):
    """返回 {keyword, total, page1_count, items}，保留 total 供报告/校验"""
    ck = cookie or get_cookie()
    kw = urllib.parse.quote(keyword.strip())
    r = _fetch(SEARCH_TPL.format(kw=kw), ck)
    d = parse_search_html(r.text)
    d["keyword"] = keyword
    d["page1_count"] = len(d["items"])
    return d



# --------------------------------------------------------------------------
# 详情页抽取：标题 / 介绍 / 封面 / 图纸·3D 模型下载（detailkit 契约）
# --------------------------------------------------------------------------
import detailkit as _dk  # noqa: E402

DETAIL_TPL = BASE + "/products/{sku}"
IMG_BASE = "https://image.yhdfa.com"

# 商品中心 API（POST JSON；生产 IS_ENCRYPT=true，body 会被替换成
# {"data": <密文>} 并附 nonce/timestamp/signature 头；详见 recon/yhdfa.md）
API_PC = BASE + "/apiFAServer/faProductCenter/product/center/v3/0"
API_GOODS_DETAIL = API_PC + "/goods/detail"
API_MODEL_DOWNLOAD = API_PC + "/model/download"
API_MODEL_PREVIEW = API_PC + "/model/preview"
API_MODEL_GALLERY = API_PC + "/model/three/dimensional/gallery"
API_DRAWING_INFO = API_PC + "/drawing/code/info"
API_DRAWING_PDF = API_PC + "/drawing/code/export/pdf/file"
API_TECH_DOC = API_PC + "/technical/documentation/product/page"

# 站点级通用 seo description（每条商品都一样，不能当商品简介用）
_GENERIC_DESC = "怡合达专业从事自动化零部件研发、生产和销售"

_SKU_RE = re.compile(r"/(?:products?|product/detail[^/]*)/([A-Za-z0-9_.\-]+)")


def sku_of(url_or_sku):
    """从详情页 URL 或裸 SKU 里取商品编码"""
    s = (url_or_sku or "").strip()
    m = _SKU_RE.search(s)
    if m:
        return m.group(1)
    m = re.search(r"[?&](?:code|goodsCode|sku)=([A-Za-z0-9_.\-]+)", s)
    if m:
        return m.group(1)
    return s.rstrip("/").rsplit("/", 1)[-1]


# ---------- NUXT 服务端数据 -------------------------------------------------
_NODE_EVAL = (
    "const fs=require('fs');"
    "const c=fs.readFileSync(process.argv[1],'utf8');"
    "let d;try{d=eval('('+c+')')}catch(e){process.exit(3)}"
    "process.stdout.write(JSON.stringify(d));"
)


def _nuxt_code(html):
    """截出 window.__NUXT__=... 的 JS 表达式"""
    i = html.find("window.__NUXT__=")
    if i < 0:
        return ""
    j = html.find("</script>", i)
    code = html[i + len("window.__NUXT__="):j if j > 0 else len(html)]
    return code.strip().rstrip(";").strip()


def _nuxt_payload(html, sku_hint=""):
    """把 __NUXT__ 求值成 dict。优先 node（页面数据是变量别名压缩的 JS 字面量），
    没有 node 时退回正则抽取关键字段。"""
    code = _nuxt_code(html)
    if not code:
        return {}
    try:
        import json as _json
        import subprocess as _sp
        import tempfile
        fd, tmp = tempfile.mkstemp(suffix=".js", text=True)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(code)
        try:
            out = _sp.run(["node", "-e", _NODE_EVAL, tmp],
                          capture_output=True, timeout=25)
            if out.returncode == 0 and out.stdout:
                return _json.loads(out.stdout.decode("utf-8", "replace"))
        finally:
            try:
                os.remove(tmp)
            except OSError:
                pass
    except Exception:
        pass
    return _nuxt_regex(html, sku_hint)


def _nuxt_regex(html, sku_hint=""):
    """无 node 的兜底：正则抓 productDetail 的关键字段"""
    d = {"_fallback": True}

    def s1(pat, default=""):
        m = re.search(pat, html, re.S)
        return _html.unescape(m.group(1)).replace("\\u002F", "/") if m else default

    pd = {}
    # 货号可能是压缩后的变量别名（goodsCode:fi），只接受带下划线的真实货号
    gc = s1(r'goodsCode:"([^"]*)"') or s1(r'goodsCode:([A-Za-z0-9]+_[A-Za-z0-9]+)')
    pd["goodsCode"] = gc or sku_hint
    pd["drawStatus"] = s1(r'drawStatus:"?(\w+)"?')
    pd["pdfPath"] = s1(r'pdfPath:"(https:[^"]+)"')
    pd["brandName"] = s1(r'brandName:"([^"]*)"')
    pd["createdDate"] = s1(r'createdDate:"([^"]*)"')
    imgs = []
    for m in re.finditer(r'imageResponseList:\[(.*?)\]', html, re.S):
        seg = m.group(1)
        rec = {}
        for key in ("fileUrl", "smallImagePath", "bigImagePath"):
            mm = re.search(key + r':"(https:[^"]+)"', seg)
            if mm:
                rec[key] = mm.group(1)
        if rec:
            imgs.append(rec)
    pd["imageResponseList"] = imgs
    cats = re.findall(r'catName:"([^"]*)"', html)
    pd["classificationList"] = [{"catName": c} for c in cats[:6]]
    title = s1(r"<title[^>]*>(.*?)</title>")
    desc = s1(r'name=["\']description["\'][^>]*content=["\']([^"\']*)')
    pd["seoInfoResponseVO"] = {"title": title, "description": desc}
    pd["goodsInformation"] = {"detailModuleList": []}
    pd["goodsName"] = s1(r'goodsName:"([^"]*)"') or title
    d["product"] = pd
    return d


def _pd_of(nuxt):
    """从 NUXT payload 里取 productDetail；兼容 node/正则两种结果"""
    if not nuxt:
        return {}
    if "_fallback" in nuxt:
        return nuxt.get("product") or {}
    try:
        return nuxt["data"][0]["fa"]["productDetail"] or {}
    except Exception:
        return {}


def _state_product(nuxt):
    if not nuxt or "_fallback" in nuxt:
        return {}
    try:
        return nuxt["state"]["product"] or {}
    except Exception:
        return {}


# ---------- 探测 -------------------------------------------------------------
def _probe(url, timeout=25, rng="bytes=0-65535"):
    """Range-GET 探测（只取前 64KB），顺带解析总大小"""
    try:
        _throttle()
        with client(SITE) as c:
            r = c.get(url, headers={"Range": rng, "Accept-Encoding": "identity",
                                    "Referer": BASE + "/"}, timeout=timeout)
        size = ""
        m = re.search(r"/(\d+)$", r.headers.get("content-range") or "")
        if m:
            n = int(m.group(1))
            size = "%.1f MB" % (n / 1048576.0) if n >= 1048576 else "%.0f KB" % (n / 1024.0)
        return {"status": r.status_code,
                "content_type": (r.headers.get("content-type") or "").split(";")[0].strip(),
                "content_length": r.headers.get("content-length") or "",
                "content_range": (r.headers.get("content-range") or "")[:80],
                "size": size,
                "bytes": len(r.content)}
    except Exception as e:
        return {"status": "ERR", "err": type(e).__name__, "size": ""}


def _abs_img(u):
    if not u:
        return ""
    u = str(u).replace("\\u002F", "/").strip()
    return _dk.abs_url(IMG_BASE, u)


def _collect_images(pd, limit=10):
    """imageResponseList -> 大图优先，按页面 sort 顺序"""
    out, seen = [], set()
    rows = pd.get("imageResponseList") or []
    try:
        rows = sorted(rows, key=lambda x: x.get("sort") or 0)
    except Exception:
        pass
    for rec in rows:
        for key in ("bigImagePath", "fileUrl", "middleImagePath", "smallImagePath"):
            u = _abs_img(rec.get(key))
            if u and u not in seen:
                seen.add(u)
                out.append(u)
                break
        if len(out) >= limit:
            break
    return out


def _intro(pd, cats, attrs, brand):
    """介绍：优先商品级 seo description；站点 description 是通用文案则按页面数据拼"""
    seo = pd.get("seoInfoResponseVO") or {}
    desc = _dk.clean(seo.get("description") or "", 600)
    if len(desc) >= 40 and _GENERIC_DESC not in desc:
        return desc
    name = _dk.clean(pd.get("goodsName") or "", 120)
    parts = [name] if name else []
    if cats:
        parts.append("分类：" + " > ".join(cats))
    if brand:
        parts.append("品牌：" + brand)
    code = pd.get("goodsCode") or ""
    if code:
        parts.append("货号 " + code)
    if attrs:
        parts.append("可选参数：" + "、".join(attrs[:8]))
    parts.append("本站该商品页提供 PDF 技术图纸直接下载，3D 模型（STEP 等）需登录后取")
    txt = "；".join(parts)
    if len(txt) < 40:
        txt = (name or code or "怡合达商品") + "，怡合达（YHD）工厂自动化零部件；" + txt
    return txt


# ---------- 主函数 -----------------------------------------------------------
def detail(url_or_sku, cookie=None, verify=True):
    """详情页抽取 -> dict（字段契约见 code/detailkit.py）

        detail("https://www.yhdfa.com/products/C01C35_1")
        detail("C01C35_1")
    """
    sku = sku_of(url_or_sku)
    url = url_or_sku if str(url_or_sku).startswith("http") else DETAIL_TPL.format(sku=sku)
    ck = cookie or get_cookie()
    r = _fetch(url, ck)
    html = r.text
    nuxt = _nuxt_payload(html, sku)
    pd = _pd_of(nuxt)
    st = _state_product(nuxt)
    sku = pd.get("goodsCode") or sku

    mt = _dk.meta(html)
    title = _dk.clean(pd.get("goodsName") or
                      (pd.get("seoInfoResponseVO") or {}).get("title") or
                      mt.get("title") or "", 200)

    cats = [c.get("catName") for c in (pd.get("classificationList") or []) if c.get("catName")]
    brand = _dk.clean(pd.get("brandName") or "", 40)
    attrs = [p.get("parameterName") for p in (st.get("filterParamList") or [])
             if p.get("parameterName")]
    intro = _intro(pd, cats, attrs, brand)

    imgs = _collect_images(pd)
    if not imgs:                      # 兜底：页面 img 标签
        imgs = [u for u in _dk.images(html, IMG_BASE) if "image.yhdfa.com" in u][:10]

    cover = imgs[0] if imgs else _abs_img(mt.get("og_image"))
    cover_probe = _probe(cover) if (verify and cover) else {}
    if verify and cover and not str(cover_probe.get("content_type", "")).startswith("image/"):
        for u in imgs[1:4]:           # 主图挂了就顺延
            p = _probe(u)
            if str(p.get("content_type", "")).startswith("image/"):
                cover, cover_probe = u, p
                break

    # ---- 下载：PDF 图纸直链（免登录）+ 3D 模型接口（需登录）----
    pdf = _abs_img(pd.get("pdfPath") or "")
    if not pdf:
        m = re.search(r'href="(https?://[^"]+\.pdf)"', html)
        pdf = m.group(1) if m else ""

    pdf_probe = _probe(pdf) if (verify and pdf) else {}
    pdf_ok = bool(pdf) and (pdf_probe.get("status") in (200, 206) or
                            "pdf" in str(pdf_probe.get("content_type", "")))
    draw = (pd.get("drawStatus") or "unknown")

    if pdf_ok:
        download = {
            "url": pdf,
            "type": "direct",
            "format": "PDF",
            "size": pdf_probe.get("size") or "",
            "requires": "free",
            "note": ("该系列全套规格尺寸图纸 PDF，免登录直链（Range 探测 %s / %s / %s）；"
                     "3D 模型需登录，接口见 extra.model3d"
                     % (pdf_probe.get("status"), pdf_probe.get("content_type"),
                        pdf_probe.get("size") or "?")),
        }
    else:
        download = {
            "url": API_MODEL_DOWNLOAD,
            "type": "api",
            "format": "STEP",
            "size": "",
            "requires": "login",
            "note": ("该商品无 PDF 图纸直链；3D 模型需 POST 商品中心接口并带登录 token"
                     "（Authorization: Bearer …），未登录返回 rt_code=100001 认证失败"),
        }

    tech_docs = []
    for mod in ((pd.get("goodsInformation") or {}).get("detailModuleList") or []):
        for col in (mod.get("detailModuleColumnList") or []):
            u = _abs_img(col.get("richText") or "")
            if u:
                tech_docs.append({"name": col.get("columnName") or "", "url": u,
                                  "note": "OSS 签名链接，Expires 约 15 分钟"})

    extra = {
        "brand": brand,
        "category": " > ".join(cats),
        "date": pd.get("createdDate") or "",
        "views": "",
        "price": "",                  # 价格需登录，页面只给 "--"
        "author": brand or "怡合达",
        "filecount": len(imgs),
        "goods_code": sku,
        "draw_status": draw,
        "cover_probe": cover_probe,
        "pdf_probe": pdf_probe,
        "model3d": {
            "likely_exists": draw == "enabled",
            "endpoint": API_MODEL_DOWNLOAD,
            "preview_endpoint": API_MODEL_PREVIEW,
            "gallery_endpoint": API_MODEL_GALLERY,
            "method": "POST",
            "body": {"productCode": sku, "productModel": sku},
            "headers": {"SOURCE": "PC", "Content-Type": "application/json",
                        "Authorization": "Bearer <登录 token>",
                        "nonce/timestamp/signature": "由 a46a2df.js paramEncrypt 生成（IS_ENCRYPT=true）"},
            "requires": "login",
            "evidence": ("无 token 直接 POST 返回 {rt_code:100001, data:'认证失败!'}；"
                         "同组接口明文 body 返回 400001 签名入参错误"),
            "note": ("返回 {rt_code:0, data:{type:'local|online', modelUrl:'<直链>|在线预览 URL'}}，"
                     "前端只在 type=local 时才给下载地址"),
        },
        "drawing2d": {
            "info_endpoint": API_DRAWING_INFO,
            "pdf_endpoint": API_DRAWING_PDF,
            "body": {"productCode": sku, "productModel": sku},
            "requires": "login",
            "note": "2D 图纸（选型图纸 / PDF 导出）同样走商品中心加密接口",
        },
        "tech_docs": tech_docs,
        "attr_options": attrs,
        "http": r.status_code,
        "html_bytes": len(r.content),
        "verified": bool(pdf_ok and cover_probe and
                         str(cover_probe.get("content_type", "")).startswith("image/")),
    }

    return _dk.pack("yhdfa", sku, url, title, intro, cover, imgs, download, extra)


def main():
    argv = [a for a in sys.argv[1:] if not a.startswith("--")]
    as_json = "--json" in sys.argv
    if not argv:
        print("用法: python yhdfa_client.py <关键词> [--json]")
        return 2
    kw = argv[0]
    t0 = time.time()
    page = search_page(kw)
    dt = time.time() - t0
    if as_json:
        print(json.dumps(page, ensure_ascii=False, indent=2))
        return 0
    print("关键词: %s | total=%s | 本页 %d 条 | %.1fs"
          % (kw, page["total"], page["page1_count"], dt))
    for i, it in enumerate(page["items"][:10], 1):
        print("%2d. %-42s %s" % (i, it["title"][:42], it["sku"]))
        print("    %s" % it["url"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
