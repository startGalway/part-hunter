#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hunt.py — 一句话需求 → 6 站检索 → 详情(标题/简介/封面) → 打分 → XLSX(内嵌封面图)/CSV

    python code/hunt.py --query "找 M3 内六角螺丝的 SolidWorks 模型"
    python code/hunt.py --query "联轴器" --sites misumi,jlcfa --per-site 3
    python code/hunt.py --rebuild data/hunt/demo-6site     # 只按已有 results.jsonl 重出报表

产物（默认 data/hunt/<时间戳>/）：
    results.xlsx   封面图直接嵌进单元格，另带可点击的详情/下载超链接
    results.csv    纯数据（封面列给 URL，不含本地路径）
    results.jsonl  全量结构
    images/        封面原图（也用于二次处理）
    thumbs/        Excel 用的缩略图
"""
import argparse, csv, concurrent.futures as cf, json, os, re, subprocess, sys, time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from netkit import client as proxy_client, whoami  # noqa: E402
from search import run as search_run, sites as all_sites  # noqa: E402
from detail import one as detail_one  # noqa: E402
from synonyms import CANON_WORDS, canon as _canon, normalize as _normalize  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

SLOW = {"mfcad": 1, "lazystones": 1}      # 单条详情 80~215s，默认只取 1 条
DEFAULT_PER_SITE = 5
FILE_WORDS = ("3D模型", "图纸", "模型", "下载", "工程图", "零件图")
THUMB_PX = 118

STOP = set("""找 帮我 需要 一个 一下 的 了 和 与 或 请 我 你 要 想 能 可以 有 没有 吗 呢
for the a an of to in on and or with make find me please need want
模型 图纸 下载 免费 最好 推荐 相关 类似 产品 零件 零件图 3D 3d CAD cad""".split())


# ---------------------------------------------------------------- 关键词 / 打分
def norm(s):
    return _normalize((s or "").lower())


def health():
    """连通性自检：默认直连（公司网络无所谓本机 IP）；PART_HUNTER_PROXY=1 时才校验代理"""
    try:
        w = whoami("misumi")
        mode = w.get("mode", "direct")
        if mode == "proxy" and w.get("leak"):
            return False, "代理出口泄漏本机 IP（leak=true）"
        return True, "%s模式，出口 %s" % ("代理" if mode == "proxy" else "直连", w.get("ip"))
    except Exception as e:
        return False, "网络不可达：%s: %s（若用代理请先 bash code/start_proxy.sh）" % (type(e).__name__, str(e)[:80])


def keywords_of(query, extra=None):
    """中文词 + 子词(2~3字) + 英文词 + 型号串；同义词归一；复合词拆掉文件后缀"""
    kws = []
    if extra:
        kws += [x.strip() for x in re.split(r"[,，\s]+", extra) if x.strip()]
    q = _normalize(re.sub(r"^(请|帮我|帮忙|需要|想要|我要|想找|寻找|找|有没有|给我|麻烦|要|想|求|求购)+", "", query or ""))
    toks = re.findall(r"[A-Za-z]{1,6}\d[A-Za-z0-9._-]*|[A-Za-z]{2,}|[\u4e00-\u9fa5]{2,8}", q)
    toks = [re.sub(r"[的地得了吗呢啊]+$", "", t) for t in toks]
    split = []
    for t in toks:
        for w in FILE_WORDS:
            if t.endswith(w) and len(t) > len(w):
                t = t[: -len(w)]
                break
        split.append(t)
    for t in split:
        if not t or t.lower() in STOP or t in STOP:
            continue
        if t not in kws:
            kws.append(t)
        if re.fullmatch(r"[\u4e00-\u9fa5]{4,8}", t):
            for n in (2, 3):
                for i in range(len(t) - n + 1):
                    sub = t[i:i + n]
                    if sub in STOP or sub in kws:
                        continue
                    if sub[0] in "的地得了吗呢" or sub[-1] in "的地得了吗呢":
                        continue
                    kws.append(sub)
    return kws or [query]


def pick_search_kw(kws):
    """选"最像零件名"的词检索：规范词或 ≥4 字完整术语，型号只做打分"""
    cn = []
    for k in kws:
        if not re.fullmatch(r"[\u4e00-\u9fa5]{2,10}", k) or k in STOP:
            continue
        for w in FILE_WORDS:
            if k.endswith(w) and len(k) > len(w):
                k = k[: -len(w)]
        for w in ("系列", "型号"):
            if k.startswith(w) and len(k) > len(w):
                k = k[len(w):]
        if len(k) >= 2 and k not in cn:
            cn.append(k)
    if cn:
        cand = [k for k in cn if k in CANON_WORDS or len(k) >= 4]
        return max(cand or cn, key=len)
    for k in kws:
        if re.search(r"[\u4e00-\u9fa5]", k) and len(k) >= 2:
            return k
    return kws[0]


def score(item, kws):
    title, intro = norm(item.get("title")), norm(item.get("intro"))
    hit, t_hit = [], 0
    for k in kws:
        kk = norm(_canon(k))
        if not kk:
            continue
        if kk in title:
            t_hit += 1; hit.append(k)
        elif kk in intro:
            hit.append(k)
    s = 0.6 * (t_hit / max(1, len(kws))) + 0.3 * (len(hit) / max(1, len(kws)))
    for k in kws:
        if re.search(r"\d", k) and norm(k) in title:
            s += 0.15
    if item.get("download_requires") == "free":
        s += 0.1
    if not any(re.search(r"[\u4e00-\u9fa5]", h) for h in hit):
        s *= 0.4
    return round(min(1.0, s), 2), hit


# ---------------------------------------------------------------- 封面
def sniff_ext(content):
    if not content:
        return ".bin"
    if content[:3] == b"\xff\xd8\xff":
        return ".jpg"
    if content[:8] == b"\x89PNG\r\n\x1a\n":
        return ".png"
    if content[:6] in (b"GIF87a", b"GIF89a"):
        return ".gif"
    if content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return ".webp"
    if b"ftypavif" in content[:40] or b"ftypavis" in content[:40]:
        return ".avif"
    return ".bin"


def grab_cover(site, url, outdir, name):
    if not url:
        return ""
    hdrs = {"Referer": "https://www.%s/" % ("3dwhere.com" if site == "3dwhere" else site + ".com")}
    try:
        with proxy_client(site, timeout=30) as c:
            r = c.get(url, headers=hdrs)
        if r.status_code in (200, 206) and r.content:
            ext = sniff_ext(r.content)
            path = os.path.join(outdir, name + ext)
            open(path, "wb").write(r.content)
            if ext == ".avif":      # read_image / Excel 都不认 avif，转 jpg
                jpg = os.path.join(outdir, name + ".jpg")
                rc = subprocess.run(["sips", "-s", "format", "jpeg", path, "--out", jpg],
                                    capture_output=True)
                if rc.returncode == 0 and os.path.exists(jpg):
                    os.remove(path)
                    return jpg
            return path
    except Exception:
        pass
    return ""


def make_thumb(src, thumbdir, name, px=THUMB_PX):
    os.makedirs(thumbdir, exist_ok=True)
    dst = os.path.join(thumbdir, name + ".jpg")
    try:
        from PIL import Image
        im = Image.open(src)
        im = im.convert("RGB")
        im.thumbnail((px, px))
        im.save(dst, "JPEG", quality=85)
        return dst
    except Exception:
        return ""


# ---------------------------------------------------------------- 报表
CSV_COLS = ["site", "score", "cover_url", "title", "intro", "url", "download_url",
            "download_requires", "download_format", "sku", "hits", "keyword", "at"]

XLSX_HEAD = ["站点", "相关度", "封面", "标题", "简介", "详情页", "下载直链", "下载门槛", "格式", "SKU", "命中词"]
XLSX_WIDTH = [10, 7, 19, 32, 55, 38, 36, 11, 14, 16, 16]


def write_reports(rows, outdir):
    """CSV（纯数据，封面只给 URL）+ XLSX（封面图直接嵌进单元格）"""
    os.makedirs(outdir, exist_ok=True)
    jsonl = os.path.join(outdir, "results.jsonl")
    with open(jsonl, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    csvp = os.path.join(outdir, "results.csv")
    with open(csvp, "w", newline="", encoding="utf-8-sig") as f:
        w = csv.DictWriter(f, fieldnames=CSV_COLS, extrasaction="ignore")
        w.writeheader()
        for r in rows:
            rr = dict(r); rr["hits"] = "/".join(rr.get("hits") or [])
            w.writerow({k: rr.get(k, "") for k in CSV_COLS})

    xlsx = os.path.join(outdir, "results.xlsx")
    try:
        from openpyxl import Workbook
        from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
        from openpyxl.drawing.image import Image as XLImage
        from openpyxl.utils import get_column_letter

        thumbdir = os.path.join(outdir, "thumbs")
        wb = Workbook(); ws = wb.active; ws.title = "候选"
        ws.append(XLSX_HEAD)
        fill = PatternFill("solid", fgColor="1F4E78")
        thin = Side(style="thin", color="D9D9D9")
        for c in ws[1]:
            c.font = Font(bold=True, color="FFFFFF"); c.fill = fill
            c.alignment = Alignment(vertical="center", horizontal="center", wrap_text=True)

        for r in rows:
            ws.append([r["site"], r["score"], "", r["title"], (r["intro"] or "")[:600],
                       r["url"], r["download_url"], r["download_requires"],
                       r["download_format"], r["sku"], "/".join(r.get("hits") or [])])
            i = ws.max_row
            for col, val in ((6, r["url"]), (7, r["download_url"])):
                if val:
                    cell = ws.cell(row=i, column=col)
                    cell.hyperlink = val
                    cell.value = val
                    cell.font = Font(color="0563C1", underline="single", size=9)
            # 封面：图直接塞进 C 列
            cf = r.get("cover_file") or ""
            abs_src = cf if os.path.isabs(cf) else os.path.join(ROOT, cf)
            img_path = ""
            if abs_src and os.path.exists(abs_src):
                img_path = make_thumb(abs_src, thumbdir, re.sub(r"[^A-Za-z0-9._-]", "_",
                                                                "%s_%s" % (r["site"], r.get("sku") or i)))
            if img_path:
                try:
                    im = XLImage(img_path)
                    ws.add_image(im, "C%d" % i)
                    ws.row_dimensions[i].height = THUMB_PX * 0.78
                except Exception:
                    ws.cell(row=i, column=3).value = "（图片插入失败）"
            else:
                ws.cell(row=i, column=3).value = "无图"
                ws.row_dimensions[i].height = 30
            for c in ws[i]:
                if c.column != 3:
                    c.alignment = Alignment(vertical="top", wrap_text=True)
                c.border = Border(bottom=thin)

        for idx, wd in enumerate(XLSX_WIDTH, 1):
            ws.column_dimensions[get_column_letter(idx)].width = wd
        ws.freeze_panes = "D2"
        ws.auto_filter.ref = "A1:K%d" % ws.max_row
        wb.save(xlsx)
    except Exception as e:
        print("[warn] xlsx 生成失败: %s" % e)
        xlsx = "-"

    return csvp, xlsx, jsonl


# ---------------------------------------------------------------- 主流程
def run_hunt(a):
    ok, msg = health()
    print("[health] %s" % msg)
    if not ok:
        return 2

    kws = keywords_of(a.query, a.keywords)
    print("[keywords] %s" % kws)
    targets = [s.strip() for s in a.sites.split(",")] if a.sites else all_sites()

    outdir = a.out or os.path.join(ROOT, "data", "hunt", time.strftime("%Y%m%d-%H%M%S"))
    imgdir = os.path.join(outdir, "images")
    os.makedirs(imgdir, exist_ok=True)
    t0 = time.time()

    def work(site):
        limit = min(a.per_site, SLOW.get(site, a.per_site))
        kw = pick_search_kw(kws)
        out, t_site = [], time.time()
        try:
            res = search_run(site, kw, 1, max(limit, 3))
        except Exception as e:
            print("[%-11s] 检索失败 %s" % (site, type(e).__name__))
            return out
        items = (res.get("items") or [])[:limit]
        print("[%-11s] 检索 total=%-7s 取 %d 条" % (site, res.get("total"), len(items)))
        for it in items:
            url = it.get("url")
            if not url:
                continue
            rec = {"site": site, "keyword": kw, "sku": it.get("sku") or "",
                   "title": it.get("title") or "", "intro": "", "cover_url": "",
                   "cover_file": "", "url": url, "download_url": "", "download_requires": "",
                   "download_format": "", "at": time.strftime("%Y-%m-%d %H:%M:%S")}
            try:
                d = detail_one(site, url)
                rec["title"] = d.get("title") or rec["title"]
                rec["intro"] = d.get("intro") or ""
                rec["cover_url"] = d.get("cover") or ""
                dl = d.get("download") or {}
                rec["download_url"] = dl.get("url") or ""
                rec["download_requires"] = dl.get("requires") or ""
                rec["download_format"] = dl.get("format") or ""
            except Exception as e:
                rec["intro"] = "（详情抓取失败：%s）" % type(e).__name__
            rec["score"], rec["hits"] = score(rec, kws)
            if not a.no_images and rec["cover_url"]:
                safe = re.sub(r"[^A-Za-z0-9._-]", "_", "%s_%s" % (site, rec["sku"] or abs(hash(url)) % 10 ** 8))
                rec["cover_file"] = grab_cover(site, rec["cover_url"], imgdir, safe)
            out.append(rec)
            print("   [%-11s] %-4s %-28s 封面:%s 下载:%s" % (
                site, rec["score"], rec["title"][:28], "OK" if rec["cover_file"] else "-",
                rec["download_requires"] or "-"))
        print("[%-11s] 站完成，用时 %.0fs" % (site, time.time() - t_site))
        return out

    rows = []
    with cf.ThreadPoolExecutor(max_workers=min(6, len(targets))) as ex:
        for site_rows in ex.map(work, targets):
            rows.extend(site_rows)

    rows.sort(key=lambda r: (-r["score"], r["site"]))
    csvp, xlsx, jsonl = write_reports(rows, outdir)

    print("")
    print("完成 %d 条，用时 %.0fs" % (len(rows), time.time() - t0))
    print("XLSX（封面已内嵌）: %s" % xlsx)
    print("CSV （纯数据）    : %s" % csvp)
    print("图片目录          : %s" % imgdir)
    print("JSONL             : %s" % jsonl)
    return 0


def rebuild(path):
    p = os.path.join(path, "results.jsonl") if os.path.isdir(path) else path
    rows = [json.loads(l) for l in open(p, encoding="utf-8") if l.strip()]
    # 修正可能失效的封面路径（扩展名被纠正过的情况）
    fixed = 0
    for r in rows:
        cf = r.get("cover_file") or ""
        if cf:
            ap = cf if os.path.isabs(cf) else os.path.join(ROOT, cf)
            if not os.path.exists(ap):
                stem = os.path.splitext(ap)[0]
                for ext in (".jpg", ".jpeg", ".png", ".webp", ".avif", ".gif"):
                    if os.path.exists(stem + ext):
                        r["cover_file"] = stem + ext; fixed += 1; break
                else:
                    r["cover_file"] = ""
    print("记录 %d 条，修正封面路径 %d 条" % (len(rows), fixed))
    csvp, xlsx, jsonl = write_reports(rows, os.path.dirname(p) or ".")
    print("重建完成:")
    print("  XLSX（封面已内嵌）: %s" % xlsx)
    print("  CSV （纯数据）    : %s" % csvp)
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--query")
    ap.add_argument("--keywords", help="手动指定关键词，逗号分隔")
    ap.add_argument("--sites", help="逗号分隔，默认 6 站全跑")
    ap.add_argument("--per-site", type=int, default=DEFAULT_PER_SITE)
    ap.add_argument("--out", help="输出目录")
    ap.add_argument("--no-images", action="store_true", help="不下封面（Excel 里就没有图了）")
    ap.add_argument("--rebuild", help="只按已有 results.jsonl 重出报表（封面内嵌）")
    a = ap.parse_args()
    if a.rebuild:
        return rebuild(a.rebuild)
    if not a.query:
        ap.error("需要 --query 或 --rebuild")
    return run_hunt(a)


if __name__ == "__main__":
    sys.exit(main())
