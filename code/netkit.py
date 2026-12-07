#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
netkit.py — 统一代理出网工具（强制走本地 mihomo 独立实例，不在本机暴露真实 IP）

设计要点:
  * 所有请求经 http://127.0.0.1:<port> 进入独立 mihomo 实例 (proxy/mihomo-crawl.yaml)
  * transport local_address="0.0.0.0" 强制 IPv4，避免本机 IPv6 (2409:*) 泄漏
  * trust_env=False，杜绝环境变量里的直连/系统代理干扰
  * 每个站点绑定一个独立出口 IP（proxy/assign.json），失败自动换节点重试
用法:
  from netkit import client, get, post, whoami, save
  with client("misumi") as c:
      r = c.get("https://www.misumi.com.cn/")
"""
import json, os, time, random, logging, httpx

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROXY_DIR = os.path.join(ROOT, "proxy")

# 默认直连（公司网络下本机 IP 暴露无所谓）；需要走代理时设环境变量 PART_HUNTER_PROXY=1
USE_PROXY = os.environ.get("PART_HUNTER_PROXY", "0").lower() in ("1", "true", "yes", "on")
LOG_DIR = os.path.join(ROOT, "logs")
ART_DIR = os.path.join(ROOT, "artifacts")
for d in (LOG_DIR, ART_DIR, os.path.join(ROOT, "recon"), os.path.join(ROOT, "code")):
    os.makedirs(d, exist_ok=True)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
BASE_HEADERS = {
    "User-Agent": UA,
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
    "Accept-Encoding": "gzip, deflate, br",
    "Connection": "keep-alive",
    "Upgrade-Insecure-Requests": "1",
}
# 本机真实出口（禁止出现在任何代理响应的 whoami 里）
LOCAL_LEAK_IPS = {"2409:8a1b:440:c850:d4b:d05c:ada7:3a37"}

_health = None
_assign = None


def nodes():
    """所有节点健康信息 (proxy/health.json)"""
    global _health
    if _health is None:
        p = os.path.join(PROXY_DIR, "health.json")
        _health = json.load(open(p)) if os.path.exists(p) else []
    return _health


def alive_nodes():
    return [n for n in nodes() if n.get("ok")]


def assignments():
    global _assign
    if _assign is None:
        p = os.path.join(PROXY_DIR, "assign.json")
        _assign = {a["site"]: a for a in json.load(open(p))} if os.path.exists(p) else {}
    return _assign


def site_node(site, rotate=0):
    """返回站点绑定的节点；rotate>0 时按健康节点轮换（换出口 IP）"""
    a = assignments().get(site)
    if a and rotate == 0:
        return a
    pool = [n for n in alive_nodes() if n.get("exit_ip") not in LOCAL_LEAK_IPS]
    pool.sort(key=lambda n: n.get("ms", 9999))
    used = {x.get("exit_ip") for x in assignments().values()}
    cand = [n for n in pool if n.get("exit_ip") not in used] or pool
    n = cand[rotate % len(cand)]
    return {"site": site, "node": n["id"], "port": n["port_in"], "exit_ip": n["exit_ip"]}


def proxy_url(port):
    return "http://127.0.0.1:%d" % int(port)


def client(site=None, port=None, rotate=0, headers=None, timeout=30, follow=True, http2=False):
    """构造 httpx.Client：默认直连（IPv4 only）；PART_HUNTER_PROXY=1 时走本地 mihomo 代理"""
    proxy = None
    if USE_PROXY:
        if port is None:
            if site is None:
                raise ValueError("需要 site 或 port")
            port = site_node(site, rotate)["port"]
        proxy = proxy_url(port)
    h = dict(BASE_HEADERS)
    if headers:
        h.update(headers)
    tr = httpx.HTTPTransport(local_address="0.0.0.0", retries=2, http2=http2)
    return httpx.Client(proxy=proxy, transport=tr, headers=h,
                        timeout=timeout, follow_redirects=follow, trust_env=False,
                        verify=False)


def get(site, url, tries=3, **kw):
    """带换节点重试的 GET，返回 httpx.Response"""
    last = None
    for i in range(tries):
        try:
            with client(site, rotate=i, **{k: v for k, v in kw.items() if k in
                       ("headers", "timeout", "follow", "http2")}) as c:
                r = c.request("GET", url, params=kw.get("params"))
                if r.status_code < 500:
                    return r
                last = r
        except Exception as e:
            last = e
        time.sleep(0.8 * (i + 1))
    if isinstance(last, Exception):
        raise last
    return last


def post(site, url, tries=3, **kw):
    last = None
    for i in range(tries):
        try:
            with client(site, rotate=i, **{k: v for k, v in kw.items() if k in
                       ("headers", "timeout", "follow", "http2")}) as c:
                r = c.request("POST", url, params=kw.get("params"), data=kw.get("data"),
                              json=kw.get("json"))
                if r.status_code < 500:
                    return r
                last = r
        except Exception as e:
            last = e
        time.sleep(0.8 * (i + 1))
    if isinstance(last, Exception):
        raise last
    return last


def whoami(site=None, port=None):
    """确认出口 IP 与代理链路（用于泄漏自检）"""
    with client(site, port=port, timeout=20) as c:
        ip = c.get("https://api.ipify.org").text.strip()
        geo = ""
        try:
            g = c.get("http://ip-api.com/json/%s?fields=country,regionName,city,isp" % ip, timeout=15).json()
            geo = "%s/%s/%s/%s" % (g.get("country"), g.get("regionName"), g.get("city"), g.get("isp"))
        except Exception:
            pass
    leak = ip in LOCAL_LEAK_IPS
    return {"ip": ip, "geo": geo, "leak": leak, "mode": "proxy" if USE_PROXY else "direct"}


def save(site, name, resp, subdir=""):
    """落盘响应（原始字节），返回路径"""
    d = os.path.join(ART_DIR, site, subdir) if subdir else os.path.join(ART_DIR, site)
    os.makedirs(d, exist_ok=True)
    ext = "json" if "json" in (resp.headers.get("content-type") or "") else "html"
    fn = "%s_%d.%s" % (name.replace("/", "_")[:60], int(time.time()), ext)
    p = os.path.join(d, fn)
    open(p, "wb").write(resp.content)
    return p


def log(site, msg):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.info("[%s] %s", site, msg)


if __name__ == "__main__":
    import sys
    s = sys.argv[1] if len(sys.argv) > 1 else None
    print(json.dumps(whoami(s), ensure_ascii=False))
