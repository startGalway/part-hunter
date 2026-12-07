# 3DWhere（迪威模型 3dwhere.com）站内检索接口逆向报告

- 站点：https://www.3dwhere.com （3D 模型下载站，ASP.NET，ICP 鲁ICP备09007355号）
- 出口 IP（whoami）：**43.243.192.92**，leak=false，代理 127.0.0.1:9908
- 结论：**verified** —— 有公开 JSON 检索接口，无签名、无令牌、无 WAF 挑战
- 时间：2026-12-07

---

## 1. 探索路径（怎么找到的）

1. 首页 `https://3dwhere.com/` → 301 到 `https://www.3dwhere.com/`，176KB，`Server: nginx`，
   `x-aspnet-version: 4.0.30319`，无 Set-Cookie、无任何风控 cookie。
2. 首页搜索表单不含 name 提交逻辑，是纯 JS 跳转：
   `onsubmit` → `location.href = '/search?k=' + encodeURIComponent(query)`（input id=`k`、`main-keyword`）。
3. 抓 `/search?k=椅子`（65KB）→ 发现关键内联脚本：
   ```js
   window.diweiSearchUrl = "https://so.3dwhere.com/";   // 独立检索子域！
   ```
4. 搜索页 `searchBody()` 组件里的 `goSearch()`：
   ```js
   let surl = this.sourl + 'search.ashx' + url.search;   // 把当前页 ? 后面的参数原样透传
   let response = await axios.get(surl);
   this.List = response.data.list;
   this.pagehtml = response.data.pagehtml;
   ... response.data.totalcount ...
   ```
   → 接口即为 `https://so.3dwhere.com/search.ashx?k=...&field=...&order=...&page=...`
5. 另有 `loadHotList()`：`axios.get(sourl + 'hot.ashx?k=' + keyword + '&field=full')`（联想/热词）。
6. `/api/config.ashx` 暴露 `window.diweiApiBaseUrl = "https://api.3dwhere.com"`；
   `/loong/js/common.js` 用 `Authorization: Bearer <cookie jwtToken>` 调 `api.3dwhere.com`
   —— 那是用户/账号域接口（/account/getuserweb），**检索不需要它**。

## 2. 接口规格

| 项 | 值 |
|---|---|
| Method | **GET** |
| URL | `https://so.3dwhere.com/search.ashx?k={kw}&field=full&order=like&page={page}` |
| Content-Type | `application/json; charset=utf-8` |
| 鉴权 | **无**（无 cookie、无 token、无签名） |
| 必需头 | 无（实测无 Referer/无 UA 特殊值也 200；建议带浏览器 UA + Referer 更稳） |
| 每页 | **固定 24 条**（服务端硬编码） |

### 参数表

| 参数 | 必填 | 取值 | 说明 |
|---|---|---|---|
| `k` | 否 | 任意关键词 | 缺省时返回全站条目（total≈2979） |
| `field` | 否 | `full` / `title` / `info` | 全文 / 仅标题 / 仅说明，默认 `full` |
| `order` | 否 | `like` / `downcount` | 相似度 / 最多下载，默认 `like` |
| `page` | 否 | 1..N | 1-based；越界自动回落末页 |
| `filetype` | 否 | `STEP,Solidworks,IGES,CATIA,UG,PROE,Inventor,Parasolid,SolidEdge,AutoCAD,Rhino,...` | 逗号分隔，CAD 格式过滤 |
| `downtype` | 否 | `free` / `pay` | 免费/付费 |
| `cid` | 否 | ClassId 整数（见 `api.3dwhere.com/public/classlist`） | 分类过滤（实测会改变 total，如 机械 2994→2874(cid=2)/2931(cid=20)；语义未在前端使用，谨慎用） |
| `size`/`pagesize`/`pageSize`/`top` | — | — | **全部无效**，返回仍 24 条 |

### 返回结构

```json
{
  "list": [
    {
      "title": "<span style='color:red;'>椅子</span>",
      "info": "<span style='color:red;'>椅子</span>",
      "imgurl": "https://v1.3dwhere.com/d/files/2019-04/21lwve2kgoc5wul2/1427nel2ug52mwsh_1.avif",
      "fcode": "1427nel2ug52mwsh",
      "price": 0,
      "filetype": "<span class=\"label label-type\">IGES</span><span class=\"label label-type\">STEP</span>",
      "id": 22578,
      "downcount": 647
    }
  ],
  "totalcount": 2945,
  "pagehtml": "<div class=\"PageNumbers clearfix\">...<div class='pagecount'>前2945条记录 页次1/123</div></div>"
}
```

- `title` / `info` / `filetype` 是 **HTML 片段**，必须去标签（title/info 去高亮 span，filetype 提取 label 文本）。
- 详情页：`https://www.3dwhere.com/models/{fcode}` （实测 200，133KB）。
- `price` 语义：0=免费；实测存在 `100`、`200` 的付费项。

## 3. 签名 / 令牌

**无**。没有 `sign`、`md5`、`timestamp`、`nonce`、`X-*` 头；JS 里唯一的 Authorization 是
`callAPI`（api.3dwhere.com）用的 `Bearer <cookie jwtToken>`，只影响账号接口，检索链路完全不校验。
会话也不需要预热（cookies 为空），首次请求即可拿数据。

## 4. 分页与频控（实测）

- 每页 24 条；`椅子` total=2945 → 123 页；`page=2` 正常递进，`page=9999` 自动给末页 17 条（2945 = 122×24 + 17）。
- 频控：同出口 IP 以 **1.05s** 间隔连续 30+ 次请求，全部 200，无 403/412/429，无限流迹象。
  保守建议 ≥1s/次；本客户端内置 1.05s 节流。
- 代理链路偶发 `SSL: UNEXPECTED_EOF_WHILE_READING`（mihomo 节点抖动），需重试——netkit 的 `get()`
  会换节点（会变出口 IP），本客户端改用**同节点重试**保住 43.243.192.92。

## 5. 反爬情况

- 无 WAF、无 acw_sc__v2 / `__jsluid` / TDC / Cloudflare 挑战；`Server: nginx` 直出。
- 无需 cookie 会话、无需 Referer 校验（都实测过）。
- 页面挂了百度统计（`hm.baidu.com/hm.js?b0984530...`）、SweetAlert2、Alpine.js——纯统计/UI，无校验逻辑。
- 唯一"门槛"是结果字段为 HTML 片段 + 每页 24 条的硬上限。

## 6. 可直接复制的 curl

```bash
# 检索「椅子」第 1 页（必须带 -x 代理，否则直连违规）
curl -s -x http://127.0.0.1:9908 \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  -H 'Referer: https://www.3dwhere.com/search' \
  'https://so.3dwhere.com/search.ashx?k=%E6%A4%85%E5%AD%90&field=full&order=like&page=1'

# 中文直接写也行（curl 会自动编码）
curl -s -x http://127.0.0.1:9908 'https://so.3dwhere.com/search.ashx?k=齿轮&page=1'

# 只要 STEP 格式 + 按下载量排序
curl -s -x http://127.0.0.1:9908 \
  'https://so.3dwhere.com/search.ashx?k=螺丝&field=full&order=downcount&filetype=STEP&page=1'

# 搜索联想（12 条热词）
curl -s -x http://127.0.0.1:9908 'https://so.3dwhere.com/hot.ashx?k=机械&field=full'

# 分类树 / CAD 格式清单（api.3dwhere.com，公开）
curl -s -x http://127.0.0.1:9908 'https://api.3dwhere.com/public/classlist'
curl -s -x http://127.0.0.1:9908 'https://api.3dwhere.com/public/cadtypes'
```

## 7. 客户端

`code/3dwhere_client.py`：

```bash
./.venv/bin/python code/3dwhere_client.py 螺丝          # 直接跑，打印真实条目
./.venv/bin/python code/3dwhere_client.py 齿轮 -s 30 --json
```

```python
# 作为库用（文件名以数字开头，需 importlib 加载）
import importlib.util
spec = importlib.util.spec_from_file_location("d3w", "code/3dwhere_client.py")
m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
items = m.search("齿轮", page=1, size=24)   # -> list[dict]: title/desc/price/is_free/sku/url/image/filetypes/downcount/id/site
m.total("机械")            # -> 2994
m.suggest("机械")          # -> 12 条联想
m.search_raw("机械", field="title", order="downcount", filetype="STEP", downtype="free")
```

实测输出（`python code/3dwhere_client.py 螺丝`）：

```
关键词='螺丝'  命中总数=2972  每页=24  返回=10  HTTP 200
 1. 螺丝 | sku=cyjdpk08n3t31vip | 格式=SOLIDWORKS | 下载=89 | 价格=0.0 | https://www.3dwhere.com/models/cyjdpk08n3t31vip
 ...
 9. 螺丝 | sku=isy49pk3f3zo3c0r  | 格式=SOLIDWORKS | 下载=73 | 价格=100.0 | https://www.3dwhere.com/models/isy49pk3f3zo3c0r
```

## 8. 样例命中

| 关键词 | HTTP | totalcount | 返回条数 | 首条 |
|---|---|---|---|---|
| 椅子 | 200 | **2945** | 24 | 椅子 / sku=1427nel2ug52mwsh / IGES,STEP / 下载 647 / 免费 |
| 齿轮 | 200 | **2998** | 24 | 齿轮 / sku=b1onbt0a0c5ht55s / SOLIDWORKS / 下载 318 |
| 机械 | 200 | **2994** | 24 | 机械的 / sku=4tigg86u93d302jm / STEP / 下载 2 |
| 螺丝 | 200 | **2972** | 24 | 螺丝 / sku=cyjdpk08n3t31vip / SOLIDWORKS / 下载 89 |

## 9. 坑点

1. **接口在独立子域 `so.3dwhere.com`，不在 `www` 也不在 `api`**——只抓 www 的 /search HTML 会以为结果是服务端渲染，
   实际 HTML 里一条结果都没有；关键在那段 `window.diweiSearchUrl` + `url.search` 透传的 JS。
2. **每页 24 条写死**，`size/pagesize/pageSize/top` 全被忽略（容易误判成"翻页失效"）；要更多只能 `page` 累加。
   `page` 越界不报错而是回落到末页，取全量时靠 `len(list) < 24` 判断结束。
3. **字段是 HTML 片段**：`title`/`info` 带 `<span style='color:red'>` 高亮，`filetype` 是 `<span class="label label-type">` 拼接，
   直接入库会把标签带进去；且 `price` 是数字型，0≠免费的不全是——存在 100/200 的付费条目。

## 10. 证据文件（artifacts/3dwhere/）

- `home.html` — 首页 176,750 B
- `search_chair.html` — `/search?k=椅子` 原始页（含 goSearch/hot 调用逻辑）
- `search_ashx_chair.json` — search.ashx 原始 JSON 响应（9,350 B）
- `probe1..12.py` — 各步探测脚本

## 11. 收工 whoami

```
{'ip': '43.243.192.92', 'geo': 'Hong Kong/Kowloon/Hong Kong/ZhongTong Telcommunications (HK) Limited', 'leak': False}
```

---

## 12. 详情页与下载（detail()）

实现：`code/3dwhere_client.py::detail(url_or_sku, cookie=None, verify=True)`
样例产出：`recon/3dwhere_detail.json`（3 条，关键词 齿轮 / 椅子 / 机械(付费)）

### 12.1 数据源：页面内联 model 对象

详情页 HTML（~128KB）末尾有：

    <script>function modelBody() { return { model: {"ID":144274,...,"FileCode":"cyjdpk08n3t31vip",...}, ... } }</script>

`model` 是唯一权威数据源，用括号配平 + json 解析（`_model_obj`）。关键字段：

| 字段 | 含义 |
|---|---|
| FileCode | SKU，详情页 /models/{FileCode} |
| Title / Info | 标题 / 简介（meta description 同 Info） |
| Cover / CoverSmall | 封面原图 / 缩略图（.avif） |
| FileServer | 图床前缀，一般是 https://v1.3dwhere.com/ |
| FileListUrl | https://v1.3dwhere.com/api/json/model?fcode={sku}&v=e |
| FileSize / FileSizeFormat | 压缩包字节数 / "1MB" |
| DownType | **0=不能下载 2=免费但需登录 3=付费** |
| Price / PriceVip | 现价 / VIP 价（元） |
| CountDown / CountFav | 下载次数 / 收藏数 |
| ModelType | Solidworks / Rhino / ... |
| AddTime / UserName | 发布 / 上传者 |
| ViewUrl | 3D 预览（htmlpreview.ashx，带 exp+sig 时效签名） |

文件清单两条路（都免登录）：

1. `GET https://v1.3dwhere.com/api/json/model?fcode={sku}&v=e`
   → `{"imglist":[{"imgurl","filename","size"}], "doclist":[], "filelist":[{"filename","filesize"}]}`
2. 老模型上面返回 `filelist:null / imglist:[]`，改用压缩包目录树：
   `GET https://v1.3dwhere.com/api.ashx/json/zip?fcode={sku}`
   → `{"tree":{"children":[{"name","type":file|dir,"size"}]}}`（递归展开；实测齿轮/椅子/机械轴都走这条）

`detail()` 自动降级（`extra.files_from = filelist|zip|none`）。

### 12.2 下载入口：没有直链，必须调 API

HTML 里**没有**任何 `<a href>` 直链，按钮 `x-on:click="downModel"` 走 JS。
真实调用序列（`code/3dwhere_client.py::download_url()` 已封装）：

    ① POST https://api.3dwhere.com/studio/model/down/web-ticket
       Authorization: Bearer <cookie jwtToken>
       Content-Type: application/json
       {"FileCode":"<sku>"}
       → {"Ticket":"..."}

    ② GET https://api.3dwhere.com/studio/model/down/web?FileCode=<sku>&QuoteOnly=true
       Authorization: Bearer <cookie jwtToken>
       X-Download-Ticket: <Ticket>
       → {"DownUrl":"https://d1.3dwhere.com/...",
          "PaymentRequired":false, "Points":0,
          "DownloadCaptchaRequired":false, "CaptchaAppId":"...",
          "PayUrl":"...", "Msg":"..."}

    ③ DownUrl 即直链；JS 里还会做 downurl.replace("d1.3dwhere.com","v1.3dwhere.com:446") 作为备用通道

无 cookie 实测（出口 43.243.192.92）：

    POST /studio/model/down/web-ticket  → 401（空 body）

curl 复现：

    curl -sS -x http://127.0.0.1:9908 -i \
      -X POST 'https://api.3dwhere.com/studio/model/down/web-ticket' \
      -H 'Authorization: Bearer $JWT' -H 'Content-Type: application/json' \
      -H 'Origin: https://www.3dwhere.com' \
      --data '{"FileCode":"cyjdpk08n3t31vip"}'

**验证结果**：直链在未登录态拿不到（401），因此 `download.url = null`、`type = api`，`requires` 见下表；
带 cookie 时 `detail(url, cookie=...)` 会自动跑完 ①② 并把 DownUrl 写进 `download.url`，再用 Range 探测 http/type/size。

### 12.3 所需条件（requires 判定）

| DownType | 页面文案 | requires | 说明 |
|---|---|---|---|
| 2 | 免费,登录即可下载 | `login` | 免费模型也要登录；登录后还要过**腾讯验证码**（DownloadCaptchaRequired→CaptchaAppId），一次验证后可重复下载 |
| 3 / Price>0 | 价格块 | `pay` | 微信支付或积分（PaymentRequired + Points）；VIP 价另计 |
| 0 | 本资源不能下载 | `unknown` | 无下载入口 |

- 下载配额由账号决定，用尽时接口返回 `DownUrl: "-1"` + `Msg`（如"您的下载次数已用完"，提示开通 VIP）。
- 传 cookie 的三种方式：
  - `detail(url, cookie="jwtToken=eyJ...; other=1")`（自动提取 jwtToken）
  - `detail(url, cookie="eyJ...")`（直接给 JWT）
  - CLI：`./.venv/bin/python code/3dwhere_client.py --detail <sku> --cookie "jwtToken=eyJ..."`

### 12.4 封面图来源规则

优先级：`model.Cover` → `model.CoverSmall` → `imglist[0]` → `og:image`（该站无 og:image）
→ 兜底页面 `threed_print_loadingbg` 的 `background-image:url(...)`。

- **图床必须带 Referer**：`https://v1.3dwhere.com/...avif` 不带 Referer 直接 nginx **403**，
  带 `Referer: https://www.3dwhere.com/models/<sku>` 才 200/206 image/avif。
  `detailkit.head_probe` 不带 Referer，故客户端另写 `_probe(url, referer)`。
- 图片走 `FileServer + imgurl` 拼接（imgurl 为相对路径 `e/files/...` 或 `d/files/...`）。
- 缩略图：原图 `x.avif` → `x.avif_s.avif`；png 图 → `x.png_s.png`。
- `imglist` 只有**新模型**才有（如 螺丝 cyjdpk08n3t31vip 有 8 张）；老模型 imglist 为空，页面实际也只有封面 1 张，
  此时 `images = [cover]`，如实反映而非编造。

### 12.5 坑点

1. **图床 403**：不带 Referer 的 avif 一律 403 —— 最容易误判"封面挂了"。
2. **avif 格式**，老工具/预览器可能打不开；缩略图是 `_s.avif` 后缀叠加。
3. **FileListUrl 对老模型返回空**（`{"imglist":[],"doclist":[],"filelist":null}`，v=e/v=a/无 v 都一样），
   别据此认为模型没文件 —— 用 `api.ashx/json/zip` 目录树兜底。
4. **DownUrl 可能来自 d1.3dwhere.com**，主备通道：`d1.3dwhere.com` ↔ `v1.3dwhere.com:446`。
5. **验证码**：免费下载也要腾讯防水墙验证，纯脚本拿不到 DownUrl；需在浏览器完成一次验证或复用已通过验证的 cookie。
6. **配额**：接口返回 `DownUrl:"-1"` + `Msg` 即配额用尽，别当成链接错误。
7. **付费判定别只看 Price**：以 `DownType` 为准（3=付费），`PriceVip` 是 VIP 价（机械轴 ¥200 / VIP ¥180）。
8. 详情页标题含站点后缀 ` - 迪威模型`，已清洗；`intro` 原始 Info 常常只有 2~13 字，
   不足 40 字时用真实字段（格式/文件数/体积/下载次数/作者/日期）结构化补全，**不编造内容**。
9. `verify=False` 可关掉封面探测（省 1 次请求）。

### 12.6 三条真实样例（出口 43.243.192.92，whoami leak=false）

| 关键词 | sku | 标题 | 封面探测 | 下载 | requires |
|---|---|---|---|---|---|
| 齿轮 | b1onbt0a0c5ht55s | 齿轮 Solidworks 3D模型下载 | 206 image/avif 21,937B | 调用序列（url=null） | login（免费需登录） |
| 椅子 | 1427nel2ug52mwsh | 椅子 IGES STEP 3D模型下载 | 206 image/avif 14,673B | 调用序列（url=null） | login（免费需登录） |
| 机械 | eccj6jd9jqz95yvr | 机械轴 Rhino 3D模型下载 | 206 image/avif 22,689B | 调用序列（url=null） | pay（¥200/VIP¥180） |

用法：

    ./.venv/bin/python code/detail.py 3dwhere https://www.3dwhere.com/models/eccj6jd9jqz95yvr
    ./.venv/bin/python code/3dwhere_client.py --detail b1onbt0a0c5ht55s
    ./.venv/bin/python -c "import sys;sys.path.insert(0,'code');import 3dwhere_client as c;print(c.detail('cyjdpk08n3t31vip', cookie='jwtToken=eyJ...'))"

### 12.7 收工 whoami

    {'ip': '43.243.192.92', 'geo': 'Hong Kong/Kowloon/Hong Kong/ZhongTong Telcommunications (HK) Limited', 'leak': False}

