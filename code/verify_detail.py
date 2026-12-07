import sys, json, time
sys.path.insert(0, "/Users/mac/Desktop/pcb_api_recon/code")
import httpx
from netkit import client

CASES = [
    ("yhdfa", "C01C35_1"),
    ("jlcfa", "2061015885654"),
    ("misumi", "110300239070"),
    ("mfcad", "589827"),
    ("lazystones", "8476"),
    ("3dwhere", "b1onbt0a0c5ht55s"),
]

def cover_status(site, url):
    if not url:
        return "-"
    try:
        with client(site, timeout=25) as c:
            r = c.get(url, headers={"Range": "bytes=0-2048"})
        return "%s %s" % (r.status_code, (r.headers.get("content-type") or "")[:18])
    except Exception as e:
        return "ERR " + type(e).__name__

out = []
for site, key in CASES:
    t0 = time.time()
    try:
        mod = __import__(site + "_client")
        d = mod.detail(key)
    except Exception as e:
        print("%-11s DETAIL-ERR %s: %s" % (site, type(e).__name__, str(e)[:80])); continue
    cov = d.get("cover") or ""
    dl = d.get("download") or {}
    row = {
        "site": site, "title": (d.get("title") or "")[:26],
        "intro_len": len(d.get("intro") or ""),
        "cover": cov[:60], "cover_ok": cover_status(site, cov),
        "dl_req": dl.get("requires"), "sec": round(time.time() - t0, 1),
    }
    out.append(row)
    print("%-11s | %-26s | intro %3d字 | %-22s | %s | dl=%s | %ss" % (
        site, row["title"], row["intro_len"], row["cover_ok"], ("cover ok" if row["cover_ok"].startswith("206") or row["cover_ok"].startswith("200") else "cover FAIL"), row["dl_req"], row["sec"]))
json.dump(out, open("/Users/mac/Desktop/pcb_api_recon/recon/_detail_verify.json", "w"), ensure_ascii=False, indent=1)
print("\n结果已存 recon/_detail_verify.json")
