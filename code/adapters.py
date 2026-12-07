#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
adapters.py — 站点客户端适配覆盖表（统一 CLI 的接线配置）

当某站客户端返回结构不统一时，在这里指定入口、total 字段与后处理，
避免去改各站点自己的 client 文件。

字段:
  method      客户端里用哪个函数（search_page / search / search_raw / ...）
  total_key   dict 里取总数的字段名
  strip_html  标题含高亮 HTML 片段时是否清洗
  url_tpl     用条目字段拼详情页 URL，如 "https://www.3dwhere.com/models/{fcode}"
  id_key      url_tpl 里用的字段名
"""

import re

_TAG = re.compile(r"<[^>]+>")
_WS = re.compile(r"\s+")

ADAPTERS = {
    "3dwhere": {
        "method": "search_raw",
        "total_key": "totalcount",
        "strip_html": True,
        "url_tpl": "https://www.3dwhere.com/models/{fcode}",
        "id_key": "fcode",
    },
}


def post(items, ad):
    """按适配表清洗条目"""
    if not ad:
        return items
    out = []
    for it in items:
        if not isinstance(it, dict):
            continue
        it = dict(it)
        if ad.get("strip_html"):
            for k in ("title", "name", "info"):
                if isinstance(it.get(k), str):
                    it[k] = _WS.sub(" ", _TAG.sub("", it[k])).strip()
        tpl, key = ad.get("url_tpl"), ad.get("id_key")
        if tpl and key and it.get(key) and not it.get("url"):
            it["url"] = tpl.replace("{%s}" % key, str(it[key]))
        out.append(it)
    return out
