#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
detail.py — 详情页抽取 CLI：标题 / 介绍 / 封面图 / 下载链接（全部经代理）

    python code/detail.py 3dwhere https://www.3dwhere.com/models/cyjdpk08n3t31vip
    python code/detail.py misumi 110300239070
    python code/detail.py --from data/results.jsonl --limit 10 --out data/details.jsonl
    python code/detail.py --all-samples          # 每站 recon 里的 1 条样本各跑一遍

站点优先用 <site>_client.detail(url_or_sku)，没有则走通用 HTML 抽取。
"""
import argparse, importlib, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import detailkit as dk  # noqa: E402
from search import load_registry  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def site_detail_fn(site):
    p = os.path.join(os.path.dirname(os.path.abspath(__file__)), "%s_client.py" % site)
    if not os.path.exists(p):
        return None
    try:
        m = importlib.import_module("%s_client" % site)
        fn = getattr(m, "detail", None)
        return fn if callable(fn) else None
    except Exception as e:
        print("[warn] 加载 %s_client 失败: %s" % (site, e), file=sys.stderr)
        return None


def guess_url(site, key):
    """给 SKU/ID 时按各站规则拼详情页 URL"""
    if str(key).startswith("http"):
        return key
    rules = {
        "misumi": "https://www.misumi.com.cn/vona2/detail/%s",
        "jlcfa": "https://www.jlcfa.com/serial/%s.html",
        "3dwhere": "https://www.3dwhere.com/models/%s",
        "mfcad": "https://m.mfcad.com/tuzhi/show_%s.html",
        "lazystones": "https://www.lazystones.com/project/%s",
        "yhdfa": "https://www.yhdfa.com/products/%s",
    }
    tpl = rules.get(site)
    if not tpl:
        raise SystemExit("不知道 %s 的详情页规则，请直接给完整 URL" % site)
    return tpl % str(key)


def generic(site, url):
    """无专属实现时的兜底：meta + 图片 + 下载锚点"""
    r = dk.fetch(site, url)
    html, base = r.text, "https://" + url.split("//")[1].split("/")[0]
    m = dk.meta(html)
    imgs = dk.images(html, base)
    dls = dk.anchors(html, base, r"(?i)(download|down|xia_zai|xiazai|attach|file)")
    dl = {"url": None, "type": "none", "format": "", "size": "",
          "requires": "unknown", "note": "通用抽取：页面未发现直链" if not dls else ""}
    if dls:
        dl.update({"url": dls[0]["href"], "type": "page", "note": "锚点：" + dls[0]["text"][:40]})
    return dk.pack(site, "", url, m.get("og_title") or m.get("title"), m.get("desc"),
                   m.get("og_image") or "", imgs, dl, {"http": r.status_code})


def one(site, key):
    fn = site_detail_fn(site)
    url = guess_url(site, key)
    if fn:
        try:
            d = fn(url)
            if isinstance(d, dict) and d.get("title") is not None:
                return d
        except Exception as e:
            print("[warn] %s.detail 失败(%s)，走通用抽取" % (site, e), file=sys.stderr)
    return generic(site, url)


def show(d):
    dl = d.get("download") or {}
    print("── %s | %s" % (d.get("site"), d.get("url")))
    print("   标题 : %s" % d.get("title"))
    print("   介绍 : %s" % (d.get("intro") or "")[:160])
    print("   封面 : %s" % (d.get("cover") or ""))
    print("   下载 : %s [%s/%s/%s]" % (dl.get("url") or "无", dl.get("type"), dl.get("format"), dl.get("requires")))
    if dl.get("note"):
        print("   备注 : %s" % dl.get("note"))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("site", nargs="?")
    ap.add_argument("key", nargs="?", help="详情页 URL 或 SKU/ID")
    ap.add_argument("--from", dest="src", help="从 search 结果 jsonl 批量取 url")
    ap.add_argument("--limit", type=int, default=10)
    ap.add_argument("--out", default="data/details.jsonl")
    ap.add_argument("--all-samples", action="store_true")
    a = ap.parse_args()

    jobs = []
    if a.all_samples:
        for f in sorted(os.listdir(os.path.join(ROOT, "recon"))):
            if not f.endswith(".json") or f.startswith("_"):
                continue
            reg = json.load(open(os.path.join(ROOT, "recon", f), encoding="utf-8"))
            items = (reg.get("search") or {}).get("url")
            s = reg.get("site") or f[:-5]
            if items:
                try:
                    from search import run
                    r = run(s, reg.get("samples", [{}])[0].get("keyword", "螺丝"), 1, 1)
                    it = (r.get("items") or [{}])[0]
                    if it.get("url"):
                        jobs.append((s, it["url"]))
                except Exception as e:
                    print("[warn] 取样失败 %s: %s" % (s, e), file=sys.stderr)
    elif a.src:
        for line in open(a.src, encoding="utf-8"):
            try:
                res = json.loads(line)
            except Exception:
                continue
            for it in (res.get("items") or [])[:a.limit]:
                if it.get("url"):
                    jobs.append((res["site"], it["url"]))
    else:
        if not (a.site and a.key):
            raise SystemExit(__doc__)
        jobs.append((a.site, a.key))

    out = open(a.out, "a", encoding="utf-8") if a.out else None
    for site, key in jobs[: a.limit * 8]:
        try:
            d = one(site, key)
        except Exception as e:
            print("[%s] 失败 %s: %s" % (site, type(e).__name__, e)); continue
        show(d)
        if out:
            out.write(json.dumps(d, ensure_ascii=False) + "\n"); out.flush()
        time.sleep(0.2)
    if out:
        out.close()
        print("\n已写入 %s（%d 条）" % (a.out, len(jobs)))


if __name__ == "__main__":
    main()
