#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
cookie_decrypt.py — 不启动浏览器，直接从 Edge/Chrome 的 Cookies 库解密出明文（含 httpOnly）

原理：macOS 上 Chromium 用 Keychain 里的 "<Browser> Safe Storage" 作为密码，
      PBKDF2-HMAC-SHA1(salt='saltysalt', iter=1003, 16B) 得 AES-128 密钥，IV=16 个空格，
      密文前缀 v10；明文前 32 字节是 host 的 SHA256，需要剥掉。

    python code/cookie_decrypt.py yhdfa.com
    python code/cookie_decrypt.py yhdfa.com --browser edge|chrome
    python code/cookie_decrypt.py yhdfa.com --show-empty
"""
import argparse, base64, hashlib, os, sqlite3, subprocess, sys, json

BROWSERS = {
    "edge": ("Microsoft Edge", "~/Library/Application Support/Microsoft Edge"),
    "chrome": ("Google Chrome", "~/Library/Application Support/Google/Chrome"),
    "brave": ("Brave", "~/Library/Application Support/BraveSoftware/Brave-Browser"),
}


def keychain_pw(service):
    p = subprocess.run(["security", "find-generic-password", "-w", "-s", service],
                       capture_output=True, text=True, timeout=25)
    if p.returncode != 0:
        return None, p.stderr.strip()[:200]
    return p.stdout.strip(), None


def derive(pw):
    return hashlib.pbkdf2_hmac("sha1", pw.encode(), b"saltysalt", 1003, 16)


def aes_decrypt(key, blob):
    ct = blob[3:]
    p = subprocess.run(["openssl", "enc", "-d", "-aes-128-cbc", "-nopad",
                        "-K", key.hex(), "-iv", (b" " * 16).hex()],
                       input=ct, capture_output=True)
    out = p.stdout
    if not out:
        return None
    pad = out[-1]
    if 0 < pad <= 16:
        out = out[:-pad]
    return out


def decrypt_value(key, enc, host_key=""):
    if not enc:
        return ""
    if enc[:3] in (b"v10", b"v11"):
        raw = aes_decrypt(key, enc)
        if raw is None:
            return None
        # 新版明文 = 32 字节 host 的 SHA256 + 真实值；空值就只有这 32 字节
        if len(raw) >= 32 and hashlib.sha256(host_key.encode()).digest() == raw[:32]:
            raw = raw[32:]
        return raw.decode("utf-8", "replace")
    return enc.decode("utf-8", "replace")


def dump(browser, domain, show_empty=False):
    name, base = BROWSERS[browser]
    base = os.path.expanduser(base)
    db = os.path.join(base, "Default", "Cookies")
    if not os.path.exists(db):
        raise SystemExit("找不到 Cookies 库: %s" % db)
    pw, err = keychain_pw("%s Safe Storage" % name)
    if not pw:
        raise SystemExit("读 Keychain 失败: %s" % err)
    key = derive(pw)

    con = sqlite3.connect("file:%s?mode=ro" % db, uri=True)
    rows = con.execute(
        "select host_key,name,path,expires_utc,is_httponly,is_secure,encrypted_value,value "
        "from cookies where host_key like ? order by host_key,name", ("%" + domain + "%",)).fetchall()
    con.close()

    out, hits = [], []
    for host, nm, path, exp, ho, sec, enc, val in rows:
        plain = decrypt_value(key, enc, host) if enc else (val or "")
        rec = {"host": host, "name": nm, "path": path, "httpOnly": bool(ho), "secure": bool(sec),
               "value": plain, "len": len(plain or "")}
        out.append(rec)
        if plain and any(k in nm.lower() for k in ("token", "auth", "session", "jwt", "sid")):
            hits.append(rec)
    return out, hits


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("domain")
    ap.add_argument("--browser", default="edge", choices=list(BROWSERS))
    ap.add_argument("--show-empty", action="store_true")
    ap.add_argument("--json")
    a = ap.parse_args()

    out, hits = dump(a.browser, a.domain, a.show_empty)
    print("cookie 共 %d 条（%s / %s）" % (len(out), a.browser, a.domain))
    for r in out:
        v = r["value"] or ""
        empty = not v
        if empty and not a.show_empty:
            mark = "(空)"
        else:
            mark = v if len(v) <= 40 else v[:16] + "..." + v[-8:] + " (%dB)" % len(v)
        flag = " [httpOnly]" if r["httpOnly"] else ""
        print("  %-22s %-30s %s%s" % (r["host"], r["name"], mark, flag))
    print("")
    if hits:
        print("★ 疑似鉴权字段 %d 个:" % len(hits))
        for r in hits:
            print("   %s.%s = %s" % (r["host"], r["name"], r["value"]))
    else:
        print("★ 没找到非空的 token/auth/session 字段 —— 说明当前未登录")
    if a.json:
        json.dump(out, open(a.json, "w"), ensure_ascii=False, indent=1)
        os.chmod(a.json, 0o600)
        print("saved", a.json)


if __name__ == "__main__":
    main()
