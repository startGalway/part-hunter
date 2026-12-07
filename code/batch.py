#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
batch.py — 批量自动化检索（多关键词 × 多站点，去重落盘）

    python code/batch.py 轴承 齿轮 --sites misumi,3dwhere --pages 2 --size 50
    python code/batch.py --kw-file kws.txt --all --pages 3 --out data/results.jsonl

    # 带详情页三件套（标题/介绍/封面/下载链接）
    python code/batch.py 螺丝 --all --detail --detail-limit 5

输出: out(.jsonl) 每条 = 一次检索结果；dedup(.csv) 按 site+sku 去重汇总（--detail 时含 intro/cover/下载列）。
"""
import argparse, csv, json, os, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from search import run, sites as all_sites  # noqa: E402


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("keywords", nargs="*", help="关键词列表")
    ap.add_argument("--kw-file", help="每行一个关键词")
    ap.add_argument("--sites", help="逗号分隔站点，默认全部")
    ap.add_argument("--all", action="store_true")
    ap.add_argument("--pages", type=int, default=1)
    ap.add_argument("--size", type=int, default=50)
    ap.add_argument("--out", default="data/results.jsonl")
    ap.add_argument("--dedup", default="data/dedup.csv")
    ap.add_argument("--detail", action="store_true", help="对每条结果补详情页（标题/介绍/封面/下载链接）")
    ap.add_argument("--detail-limit", type=int, default=5, help="每个 站点×关键词 最多补几条详情")
    a = ap.parse_args()

    detail_one = None
    if a.detail:
        from detail import one as detail_one_impl
        detail_one = detail_one_impl

    kws = list(a.keywords)
    if a.kw_file:
        kws += [l.strip() for l in open(a.kw_file, encoding="utf-8") if l.strip()]
    if not kws:
        raise SystemExit("用法: python code/batch.py 轴承 齿轮 [--sites misumi,3dwhere]")
    targets = all_sites() if (a.all or not a.sites) else [s.strip() for s in a.sites.split(",")]

    os.makedirs(os.path.dirname(a.out) or ".", exist_ok=True)
    fh = open(a.out, "a", encoding="utf-8")
    seen, rows = set(), []
    t0 = time.time()

    for kw in kws:
        for site in targets:
            for page in range(1, a.pages + 1):
                try:
                    res = run(site, kw, page, a.size)
                except SystemExit as e:
                    print("[%s/%s] %s" % (site, kw, e)); break
                except Exception as e:
                    print("[%s/%s] 失败 %s: %s" % (site, kw, type(e).__name__, e)); break
                fh.write(json.dumps(res, ensure_ascii=False) + "\n"); fh.flush()
                n_new = 0
                for it in res.get("items") or []:
                    key = (site, str(it.get("sku") or it.get("url") or it.get("title")))
                    if key in seen:
                        continue
                    seen.add(key); n_new += 1
                    row = {"site": site, "keyword": kw, "page": page,
                           "title": it.get("title"), "price": it.get("price"),
                           "sku": it.get("sku"), "url": it.get("url"),
                           "image": it.get("image")}
                    if detail_one and it.get("url") and n_new <= a.detail_limit:
                        try:
                            d = detail_one(site, it["url"])
                            dl = d.get("download") or {}
                            row.update({"intro": d.get("intro"), "cover": d.get("cover"),
                                        "download_url": dl.get("url"),
                                        "download_type": dl.get("type"),
                                        "download_format": dl.get("format"),
                                        "download_requires": dl.get("requires"),
                                        "download_note": dl.get("note")})
                        except Exception as e:
                            row["detail_err"] = "%s: %s" % (type(e).__name__, e)
                    rows.append(row)
                print("[%-11s] %-8s p%d  total=%-7s 本页 %2d 新增 %2d" % (
                    site, kw, page, res.get("total"), len(res.get("items") or []), n_new))
                if n_new == 0 and page > 1:
                    break
                time.sleep(0.2)   # 客户端内部已有 ≥1s 节流，这里只做微间隔

    fh.close()
    os.makedirs(os.path.dirname(a.dedup) or ".", exist_ok=True)
    with open(a.dedup, "w", newline="", encoding="utf-8-sig") as f:
        fields = ["site", "keyword", "page", "title", "price", "sku", "url", "image"]
        if a.detail:
            fields += ["intro", "cover", "download_url", "download_type", "download_format",
                       "download_requires", "download_note", "detail_err"]
        w = csv.DictWriter(f, fieldnames=fields, extrasaction="ignore")
        w.writeheader(); w.writerows(rows)
    print("\n去重后 %d 条，耗时 %.1fs" % (len(rows), time.time() - t0))
    print("明细: %s  |  汇总: %s" % (a.out, a.dedup))


if __name__ == "__main__":
    main()
