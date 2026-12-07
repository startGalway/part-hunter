#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
search.py — 6 站统一检索 CLI（全部经代理，不暴露本地 IP）

    python code/search.py misumi 螺丝
    python code/search.py jlcfa 轴承 --page 2 --size 60
    python code/search.py --all 椅子 --json results.jsonl

接口清单来源: recon/<site>.json（由各站点侦察产出）。
若 <site> 已有 code/<site>_client.py 且提供 search()，优先用客户端实现。
"""
import argparse, importlib, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client, get, post, whoami  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
RECON = os.path.join(ROOT, "recon")

ITEM_KEYS = ["list", "items", "records", "rows", "data", "result", "products",
             "goods", "docs", "hits", "content", "models", "dataList", "resultList"]
TOTAL_KEYS = ["total", "totalCount", "totalcount", "count", "totalNum", "numFound",
              "totalElements", "allCount", "totalRows"]


def load_registry(site):
    p = os.path.join(RECON, "%s.json" % site)
    if not os.path.exists(p):
        raise SystemExit("缺少接口清单: %s（先跑侦察）" % p)
    return json.load(open(p, encoding="utf-8"))


def sites():
    """recon/ 下的站点清单（排除 _smoke、*_detail 等辅助文件）"""
    out = []
    for f in sorted(os.listdir(RECON)):
        if not f.endswith(".json"):
            continue
        key = f[:-5]
        if key.startswith("_") or key.endswith("_detail"):
            continue
        out.append(key)
    return out


def fill(tpl, kw, page, size):
    """把模板里的占位符替换成实际值"""
    if not isinstance(tpl, str):
        return tpl
    return (tpl.replace("{kw}", str(kw)).replace("{keyword}", str(kw))
               .replace("{page}", str(page)).replace("{size}", str(size))
               .replace("{offset}", str((page - 1) * size)))


def dig(obj, keys, depth=0):
    """在任意层级的 JSON 里找第一个命中 key 的列表/数值"""
    if depth > 5:
        return None
    if isinstance(obj, list):
        return obj if all(isinstance(x, (dict, str)) for x in obj[:3]) and obj else None
    if isinstance(obj, dict):
        for k in keys:
            if k in obj and isinstance(obj[k], list) and obj[k]:
                return obj[k]
        for k in keys:
            if k in obj and isinstance(obj[k], (int, float)):
                return obj[k]
        for v in obj.values():
            r = dig(v, keys, depth + 1)
            if r is not None:
                return r
    return None


def pick(d, names, default=""):
    for n in names:
        if isinstance(d, dict) and d.get(n) not in (None, ""):
            return d[n]
    return default


def normalize(items):
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        out.append({
            "title": pick(it, ["title", "name", "goodsName", "productName", "skuName", "cnName", "model"]),
            "price": pick(it, ["price", "salePrice", "priceStr", "unitPrice", "minPrice"]),
            "sku": pick(it, ["sku", "skuCode", "code", "partNo", "itemCode", "id", "goodsId", "productId"]),
            "url": pick(it, ["url", "link", "detailUrl", "href", "goodsUrl"]),
            "image": pick(it, ["image", "img", "pic", "thumb", "cover", "imgUrl"]),
        })
    return out


def from_client(site):
    """优先使用站点专属客户端"""
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "%s_client.py" % site)
    if not os.path.exists(p):
        return None
    try:
        m = importlib.import_module("%s_client" % site)
        fn = getattr(m, "search", None)
        return (m, fn) if callable(fn) else None
    except Exception as e:
        print("[warn] 客户端加载失败 %s: %s" % (site, e), file=sys.stderr)
        return None


def generic_search(site, kw, page=1, size=20, timeout=30, retries=2):
    reg = load_registry(site)
    s = reg.get("search") or {}
    if not s.get("url"):
        raise SystemExit("[%s] 清单里没有可用的 search.url（confidence=%s）" % (site, s.get("confidence")))
    url = fill(s["url"], kw, page, size)
    method = (s.get("method") or "GET").upper()
    headers = dict(s.get("headers") or {})
    params = {k: fill(v, kw, page, size) for k, v in (s.get("params") or {}).items()}
    body = s.get("body")
    if isinstance(body, dict):
        body = {k: fill(v, kw, page, size) for k, v in body.items()}

    last = None
    for i in range(retries + 1):
        try:
            if method == "GET":
                r = get(site, url, params=params, headers=headers, timeout=timeout, tries=1)
            else:
                ct = (s.get("content_type") or "").lower()
                if "json" in ct:
                    r = post(site, url, json=body, params=params, headers=headers, timeout=timeout, tries=1)
                else:
                    r = post(site, url, data=body, params=params, headers=headers, timeout=timeout, tries=1)
            if r.status_code == 200:
                break
            last = r
        except Exception as e:
            last = e
        time.sleep(1.2)
    if isinstance(last, Exception):
        raise last

    ctype = (r.headers.get("content-type") or "").lower()
    if "json" in ctype or r.text.lstrip().startswith(("{", "[")):
        data = r.json()
        items = dig(data, ITEM_KEYS) or []
        total = dig(data, TOTAL_KEYS) or 0
    else:
        raise SystemExit("[%s] 返回非 JSON（%s），该站需 HTML 解析或浏览器方案" % (site, ctype))
    return {"site": site, "keyword": kw, "page": page, "http": r.status_code,
            "total": total, "items": normalize(items[:size])}


def module_total(m, items):
    """客户端模块里约定的 total 变量（支持 int / [int] 两种写法）"""
    for name in ("last_total", "LAST_TOTAL", "TOTAL"):
        v = getattr(m, name, None)
        if isinstance(v, (list, tuple)):
            v = v[0] if v else None
        try:
            v = int(v)
            if v > 0:
                return v
        except Exception:
            continue
    return len(items)


TOTAL_ANY = ["totalcount", "totalCount", "totalRows", "totalrows", "total",
             "count", "totalNum", "numFound", "totalElements", "allCount"]


def looks_normalized(items):
    return bool(items) and isinstance(items[0], dict) and ("title" in items[0] or "url" in items[0])


def pack(site, kw, page, items, total, http=200, ad=None):
    items = list(items or [])
    if ad:
        from adapters import post
        items = post(items, ad)
    if not looks_normalized(items):
        items = normalize(items)
    return {"site": site, "keyword": kw, "page": page, "http": http,
            "total": int(total or len(items)), "items": items}


def run(site, kw, page, size):
    """客户端优先（search_page / search_raw / search 依次尝试），失败回退通用适配器"""
    mod = from_client(site)
    if mod:
        m, _ = mod
        try:
            from adapters import ADAPTERS
        except Exception:
            ADAPTERS = {}
        ad = ADAPTERS.get(site) or {}
        order = [ad["method"]] if ad.get("method") else ["search_page", "search", "search_raw"]
        for name in order:
            f = getattr(m, name, None)
            if not callable(f):
                continue
            import inspect
            kwargs = {}
            try:
                # 只传函数显式声明的形参，避免 **filters 客户端把 size 当成业务过滤条件
                params = inspect.signature(f).parameters
                if "page" in params:
                    kwargs["page"] = page
                if "size" in params:
                    kwargs["size"] = size
            except Exception:
                kwargs = {"page": page, "size": size}
            try:
                res = f(kw, **kwargs)
            except Exception as e:
                print("[warn] %s_client.%s 失败(%s)" % (site, name, e), file=sys.stderr)
                continue
            if isinstance(res, dict):
                items = dig(res, ITEM_KEYS) or []
                tkey = ad.get("total_key")
                total = (res.get(tkey) if tkey else None) or dig(res, TOTAL_ANY) or module_total(m, items)
                try:
                    total = int(total)
                except Exception:
                    total = len(items)
                return pack(site, kw, page, items, total, ad=ad)
            if isinstance(res, list):
                return pack(site, kw, page, res, module_total(m, res), ad=ad)
        print("[warn] %s 客户端无可用结果，回退通用适配器" % site, file=sys.stderr)
    return generic_search(site, kw, page, size)


def main():
    ap = argparse.ArgumentParser(description="6 站统一检索（强制代理）")
    ap.add_argument("site", nargs="?", help="站点 key，或 --all")
    ap.add_argument("keyword", nargs="?", help="关键词")
    ap.add_argument("--all", action="store_true", help="跑全部站点")
    ap.add_argument("--page", type=int, default=1)
    ap.add_argument("--size", type=int, default=20)
    ap.add_argument("--json", dest="json_out", help="结果写入 jsonl")
    ap.add_argument("--whoami", action="store_true", help="只打印出口 IP")
    a = ap.parse_args()

    targets = sites() if a.all else [a.site]
    if a.whoami:
        for t in targets:
            if t:
                print(t, json.dumps(whoami(t), ensure_ascii=False))
        return
    if not a.keyword:
        raise SystemExit("用法: python code/search.py <site>|--all <keyword> [--page N] [--size N]")

    fh = open(a.json_out, "a", encoding="utf-8") if a.json_out else None
    for t in targets:
        if not t:
            continue
        try:
            res = run(t, a.keyword, a.page, a.size)
        except SystemExit as e:
            print("[%s] %s" % (t, e)); continue
        except Exception as e:
            print("[%s] 失败: %s: %s" % (t, type(e).__name__, e)); continue
        _items = (res.get("items") or [])[:a.size]
        print("\n=== %s | %s | total=%s | 返回 %d 条（显示 %d）" % (
            t, a.keyword, res.get("total"), len(res.get("items") or []), len(_items)))
        for i, it in enumerate(_items, 1):
            print("  %2d. %-46s | %-10s | %s" % (i, str(it.get("title"))[:46], str(it.get("price"))[:10], str(it.get("url"))[:60]))
        if fh:
            fh.write(json.dumps(res, ensure_ascii=False) + "\n")
    if fh:
        fh.close()


if __name__ == "__main__":
    main()
