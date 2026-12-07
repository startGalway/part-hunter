# 嘉立创 FA 商城（www.jlcfa.com）站内检索接口逆向报告

- 站点：https://www.jlcfa.com （嘉立创 FA，工业零部件）
- 出网：本地 mihomo 专口 `http://127.0.0.1:9904`，出口 IP **103.151.172.84**（`whoami('jlcfa')` → `{"ip":"103.151.172.84","geo":"Hong Kong/.../IP Transit","leak":false}`）
- 结论：**verified**——纯 HTTP JSON 接口，无需浏览器、无需登录、响应明文，可直接复现。
- 交付客户端：`code/jlcfa_client.py`（`search(keyword, page=1, size=20)`）

---

## 1. 接口一句话

```
POST https://www.jlcfa.com/api/fa-platform/web/search-page/products
Content-Type: application/json
secretkey: 64656661756c744b65794964
X-XSRF-TOKEN: <cookie XSRF-TOKEN>
```

前端位置：Next.js App Router 站点（`x-powered-by: Next.js`），检索页 `/search?q=螺丝` 是客户端渲染壳，首屏数据由该 XHR 拉取。
接口定义出自 `assets.jlcfa.com/.../chunks/fa-shared-*.js` 模块 34207（`Uy = dJ.post('/fa-platform/web/search-page/products')`），axios 实例 `baseURL: "/api"`（模块 25446）。

## 2. 请求体参数（JSON）

| 字段 | 值 | 说明 |
|---|---|---|
| searchKeyWord | "螺丝" | 关键词 |
| pageNum | 1 | 从 1 开始 |
| pageSize | 20 | 每页条数（实测 500 也不截断） |
| frontendCategoryBizKey | "" | 小类筛选（分类树 bizKey） |
| secondFrontCategoryBizKey | "" | 二级类目 |
| secondFrontIsCheckAll | false | 二级类目全选 |
| checkAll | false | 类目全选 |
| brandIds | [] | 品牌 ID 数组 |
| serialConditionSelectVos | [] | 规格筛选（属性多选的结构化条件） |
| priceSort | 省略 / "price_asc" / "price_desc" | 价格排序 |
| inStock | true | 仅看有货 |
| onlyPromotion | true | 仅看促销 |

最小可用体：

```json
{"searchKeyWord":"螺丝","frontendCategoryBizKey":"","brandIds":[],"secondFrontCategoryBizKey":"","secondFrontIsCheckAll":false,"serialConditionSelectVos":[],"checkAll":false,"pageNum":1,"pageSize":20}
```

## 3. 请求头与令牌（关键）

| 头 | 值 | 必需 | 来源 |
|---|---|---|---|
| Content-Type | application/json | ✔ | — |
| Accept-Encoding | **identity** | ✔ | 见坑点 1 |
| Origin | https://www.jlcfa.com | 建议 | — |
| Referer | https://www.jlcfa.com/search | 建议 | — |
| X-Requested-With | XMLHttpRequest | 建议 | axios 不自动带，但服务端不强制 |
| **secretkey** | 64656661756c744b65794964 | ✔ | `POST /api/faMall/secret/update` 返回的 `data.keyId`；实测为常量（hex 解码 = "defaultKeyId"） |
| **X-XSRF-TOKEN** | cookie `XSRF-TOKEN` 的值 | ✔ | 会话内任意 `/api` GET（如 querySuggestKeywordAggregate）或 secret/update 的 Set-Cookie 下发 |

- 缺 `X-XSRF-TOKEN` → **403** `{"timestamp":"...","status":403,"error":"Forbidden","path":"/fa-platform/web/search-page/products"}`（Spring Security CSRF，axios 浏览器端会自动把同名 cookie 回填成头）。
- 缺 `secretkey` → 同样 403。
- 无需登录、无 `vid`/`token`/`sign` 字段、无时间戳签名。

## 4. 签名/加密：无（仅有 SM2 可选通道）

- 请求侧无签名、无 nonce、无 timestamp。
- `/api/faMall/secret/update` 会下发 SM2 密钥对 `{keyId, privateHexKey, publicHexKey}`，前端拦截器对**部分**接口（订阅、下单等，`config.encrypt: true`）用 SM2 加密 body，并在响应里以 `{secret}` 前缀返回密文，前端用 `privateHexKey` 解（国密 SM2，C1C3C2）。
- **本检索接口不加密**：body 明文、响应明文 JSON，不需要任何 SM2 实现。
- secret/update 偶发 `500 {"code":500,"message":"系统异常"}`（同一 IP 调用多次后更明显），但 keyId 是常量，直接写死即可，不影响检索。

## 5. 响应结构（节选）

```json
{"success":true,"code":200,"data":{
  "totalRows":83,"totalPages":5,"totalViewRows":83,
  "productSerialVOList":[{
    "serialName":"十字精密电子小<span style=\"color:#0f95ec;\">螺丝</span> 碳钢/不锈钢",
    "serialCode":"ELSV","productCode":"ELSV-S1W","recommendProductCode":"ELSV-S1W",
    "recommendProductModel":"ELSV-S1W-M1.4-L3-S2.5",
    "serialBizKey":"2061015885654","productType":1,
    "serialPicturePublicReadPath":"Serial/E02/ELSV/389214737621123073.png",
    "attributeList":[{"attrName":"主体材质","attrValue":"SUS304,碳钢"}, ...],
    "recommendSalesInfo":{"price":0.01875,"taxExcludedPrice":0.016593,"warehouseStock":19640,
                          "showDeliveryTime":{"deliveryDesc":"预计明天发货"}},
    "minimumOrderNum":null,"showViewFileList":[...]
  }]
}}
```

字段映射（客户端已归一化）：

| 归一化字段 | 来源 |
|---|---|
| title | `serialName`，去掉 `<span style="color:#0f95ec">` 高亮标签 + HTML 反转义 |
| sku | `recommendProductCode` → 兜底 `productCode` |
| model | `recommendProductModel` |
| price | `recommendSalesInfo.price` → 兜底 `price`/`promotionPrice`（**注意：item.price 基本为 null**） |
| stock | `recommendSalesInfo.warehouseStock` |
| url | `productType==1` → `https://www.jlcfa.com/serial/{serialBizKey}.html`；`productType==2` → `/item/{modelBizKey}.html` |
| image | `https://static.jlcfa.com/` + `serialPicturePublicReadPath`（或 showViewFileList[].publicReadFilePaths[0]） |
| brand / delivery / attributes | `brandProductBrandName` / `recommendSalesInfo.showDeliveryTime.deliveryDesc` / `attributeList` |

## 6. 分页与频控实测

- 参数是 `pageNum`（1 起）+ `pageSize`；响应回 `totalRows` / `totalPages`（服务端按 size 重算）。
- 实测（关键词“螺丝”，totalRows=83）：size=20 → 5 页；size=5 → 17 页；size=100 → 83 条 1 页；size=500 → 83 条 1 页。
- 实测（关键词“轴承”，totalRows=238）：size=100 → 返回 100 条 / 3 页；size=500 → 返回 238 条 / 1 页（**≤500 未见硬上限**）。
- 频控：整个过程约 55 次请求、1s 节流，未遇到 429/412/521；仅 secret/update 多次调用后出现 500。建议保持 ≥1s 间隔。

## 7. 反爬与坑点

1. **Brotli 陷阱（最坑）**：直接沿用默认请求头 `Accept-Encoding: gzip, deflate, br`，volc-dcdn 会回 br；httpx 未装 `brotli` 时拿到的是**二进制乱码**（content-type 却是 application/json），会误判为“加密响应”。改成 `Accept-Encoding: identity` 即得明文。
2. **CSRF 403**：不带 `X-XSRF-TOKEN` 头一律 403。先做一次任意 `/api` GET（如 `/api/fa-platform/search/querySuggestKeywordAggregate?searchKeyWord=x`）拿 `XSRF-TOKEN` cookie，再把同名值放到头里。cookie 30 分钟过期，失败要重建会话。
3. **HTML 页有阿里云 WAF**：`/search?q=...` 返回 `acw_sc__v2` 挑战页（`aliyunwaf_*` 混淆 JS、超时 3 次重试）。该挑战**只挡 HTML**，JSON API 完全不需要；若确实要抓 HTML，可用 node+vm 沙箱跑挑战脚本（`artifacts/jlcfa/waf_solve.js`，实测可算出 `acw_sc__v2`，3 次内通过）。
4. secret/update 会 500，但 keyId 恒定；不要因为它失败就放弃。

## 8. 可直接复制的 curl（必须走代理）

第一次拿 XSRF cookie（同时验证连通性）：

```bash
curl -s -x http://127.0.0.1:9904 -c /tmp/jlcfa.jar \
  -H 'Accept: application/json' -H 'Accept-Encoding: identity' \
  -H 'Origin: https://www.jlcfa.com' -H 'Referer: https://www.jlcfa.com/search' \
  'https://www.jlcfa.com/api/fa-platform/search/querySuggestKeywordAggregate?searchKeyWord=%E8%9E%BA%E4%B8%9D'
```

检索（XSRF 值从 jar 里取）：

```bash
XSRF=$(awk '/XSRF-TOKEN/{print $7}' /tmp/jlcfa.jar)
curl -s -x http://127.0.0.1:9904 -b /tmp/jlcfa.jar \
  -H 'Accept: application/json' -H 'Accept-Encoding: identity' \
  -H 'Content-Type: application/json' -H 'Origin: https://www.jlcfa.com' \
  -H 'Referer: https://www.jlcfa.com/search' -H 'X-Requested-With: XMLHttpRequest' \
  -H 'secretkey: 64656661756c744b65794964' -H "X-XSRF-TOKEN: $XSRF" \
  -d '{"searchKeyWord":"螺丝","frontendCategoryBizKey":"","brandIds":[],"secondFrontCategoryBizKey":"","secondFrontIsCheckAll":false,"serialConditionSelectVos":[],"checkAll":false,"pageNum":1,"pageSize":20}' \
  'https://www.jlcfa.com/api/fa-platform/web/search-page/products'
```

## 9. 客户端用法

```bash
cd /Users/mac/Desktop/pcb_api_recon
./.venv/bin/python code/jlcfa_client.py 螺丝            # 第 1 页 20 条
./.venv/bin/python code/jlcfa_client.py 轴承 2 50       # 第 2 页 50 条
./.venv/bin/python code/jlcfa_client.py 气缸 1 20 --json
```

```python
import sys; sys.path.insert(0, "code")
from jlcfa_client import search, search_page
items = search("螺丝")                       # list[dict]，字段 title/sku/model/price/stock/url/image/...
page  = search_page("螺丝", page=2, size=50)  # {"total": 83, "total_pages": 2, "items": [...]}
```

## 10. 备选/辅助接口（均实测 200）

| 接口 | 方法 | 用途 |
|---|---|---|
| /api/fa-platform/search/querySuggestKeywordAggregate?searchKeyWord={kw} | GET | 下拉聚合提示、热词、活动词条；顺带拿 XSRF |
| /api/fa-platform/search/queryKeyWord?searchKeyWord={kw} | GET | 热词/公告 |
| /api/fa-platform/search/frontend-category/search/filters | POST | 结果页属性筛选（主体材质/种类等） |
| /api/fa-platform/web/category-page/products | POST | 分类页商品列表（同构分页） |
| /api/fa-platform/recommend/queryHotRecommendProductInfo?sceneId=homepage_hot_recommend | GET | 首页热推，兜底数据源 |
| /api/faMall/secret/update | POST | SM2 keypair（可跳过） |

## 11. 证据文件

- `artifacts/jlcfa/home.html` 首页（254KB）
- `artifacts/jlcfa/search_luosi3.html` 过 WAF 后的 /search 壳页（85KB）
- `artifacts/jlcfa/chal_1..3.html` acw_sc__v2 挑战页；`artifacts/jlcfa/waf_solve.js` node 求解器
- `artifacts/jlcfa/js/` 下载的 Next.js chunks（fa-shared / 2508 / app_search_page 等）
- `artifacts/jlcfa/search_api3.json` 原始检索响应（67KB）
- `artifacts/jlcfa/pagination_tests.json`、`sample_100.json`、`sample_500.json` 分页实测

## 12. 详情页与下载（2026-12 实测）

### 12.1 详情页 URL 与 WAF

| 形态 | 结果 |
|---|---|
| `https://www.jlcfa.com/serial/2061015885654.html` | **200 但返回 acw_sc__v2 JS 挑战页**（阿里云 WAF，23KB，含 renderData/arg1） |
| `https://www.jlcfa.com/serial/2061015885654`（去 .html） | **200 真页面，SSR 直出 225KB**，无挑战 |
| `https://www.jlcfa.com/item/<modelBizKey>` | 品牌商品详情，同样去 .html 可直取 |
| `https://www.jlcfa.com/serial/<key>/drawing`（等价 `/drawing/<key>.html`） | 图纸页，同样支持无后缀 |

结论：**WAF 只按 `.html` 后缀拦 HTML**，去掉后缀即命中同一路由（rewrites: `/serial/:key.html -> /serial/:key`）。
`code/jlcfa_client.py` 的 `detail()` 统一把入参归一成无后缀 URL。

### 12.2 页面数据结构（SSR flight）

详情数据在 RSC 流 `self.__next_f.push([1,"..."])[1]` 的字符串里，
**被切成多个 script 片段**（切点正好在 `serialName` 中间），必须先把所有片段
JSON 解码后拼回再正则，否则标题只剩半截。已实现 `_flight_text(html)`。

关键字段：`serialName` / `serialCode` / `serialPicturePublicReadPath` /
`showViewFileList[].publicReadFilePaths`（预览图）/ `pdfPublicReadPath` / `pdfName` /
`attributeList` / `drawingSelectionEnabled`。

HTML 被拦时的等价兜底接口（匿名可用，明文 JSON）：
```
POST https://www.jlcfa.com/api/fa-platform/web/detail-page/serial/detail-core
body: {"serialBizKey": 2061015885654}
-> data.serialName / serialPicturePublicReadPath / showViewFileList / pdfPublicReadPath / pdfName
```
（同族还有 `detail-tabs`、`detail-promotion`、`recommend`、`profile-attribute`、
`selection/serial-lite`；品牌商品走 `/detail-page/brand-product/detail-core`。）

### 12.3 下载入口（PDF 图档，免登录直链）

```
pdfPublicReadPath = Serial/E02/ELSV/610777465300418562.pdf
直链 = http://static.jlcfa.com/{pdfPublicReadPath}
```
实测（Range GET bytes=0-65535）：

| 样例 | HTTP | Content-Type | 体积 | Content-Disposition |
|---|---|---|---|---|
| 螺丝 ELSV | 206 | application/pdf | 227.4 KB | inline;filename=ELSV.pdf |
| 气缸 SC | 206 | application/pdf | 4.5 MB | — |

免登录、无 token、无限速；`Accept-Ranges: bytes`，可直接断点/分片。

### 12.4 3D 模型（STEP/SLDPRT…）下载：**需登录**

接口（全部要 `secretkey` + `X-XSRF-TOKEN`，与检索同）：

```
GET  /api/faMall/threed/getFileTypeList
  -> ["sldasm","sldprt","step","stl","igs","ifc","wrl","dwg","dxf"]

POST /api/faMall/threed/requestModel
  body: {"serialBizKey":2061015885654, "serialCode":"ELSV",
         "productCode":"ELSV-S1W", "productModel":"ELSV-S1W-M1.4-L3-S2.5",
         "fileType":"step"}
  -> 200 {"data":{"requestKey":"5E34CBE5A72CE51147980B7E2731D390",
                  "tokenKey":"467acc1ce0d8e5bd292a93bb8b9cc1e8","showType":1}}
  （缺 productModel/serialCode 时返回 code=499 NEED_ENQUIRY，与"需询价"共用一个码）

GET  /api/faMall/threed/getStatus?requestKey=<requestKey>
  -> 200 {"data":{"status":1,"buildConsumeTime":8368,
                  "built_file":{"file_type":"glb","url":"https://attachment.forface3d.com/.../Metadata.f3d?...",...},
                  "external_param":"{...productCodeKeyId,productCodeAccessId,accessId...}",
                  "drawingFiles":[]}}
  （参数名是 requestKey，不是 tokenKey；缺参回 498 "参数校验失败: requestKey"）

GET  /api/faMall/threed/modelDownload?requestKey=<requestKey>&fileType=step
  -> 匿名实测 HTTP 500 {"code":500,"message":"系统异常"}，补 accessId/productCodeAccessId 仍 500
```

页面侧证据：`app/serial/[key]/page-*.js` 里下载按钮
`if(!isLogin){ 弹登录框; return } handleThreeDDownloadMain()`，
即 **未登录只弹登录，不下载**。`recon` 结论：`requires=login`（免费但需账号）。
带自己 cookie 时把 `Cookie: <登录 session>` + `secretkey` + `X-XSRF-TOKEN` 一起带上，
按上面三步即可拿到 STEP 文件流（`responseType: blob`）。

2D 图纸选择接口（部分品类才有内容，本例为空）：
```
POST /api/faMall/selection/drawingSelection  body: {"serialBizKey":...}
-> {"data":{"totalDrawingCount":0,"drawingList":[]}}
```

### 12.5 封面图来源与坑

1. 首选 `og:image`（示例：`https://static.jlcfa.com/Serial/E02/ELSV/389214737621123073.png!style_1212`），
   其次 `serialPicturePublicReadPath`，再加 `!style_1212`。
2. **原图直链会被 OSS 拒绝**：`GET /Serial/..png`（不带样式）返回
   `403 application/xml`，body 为 `AccessDenied / Forbidden access to the original image`。
   必须带图片处理样式后缀 `!style_1212`（站点自身也是这么用的）→ 200 `image/webp`。
   实测三例：56.4 KB / 87.2 KB / 29.7 KB，均 206 + image/webp。
3. `srcset` / 懒加载不用管：列表图在 SSR 里已是成品 URL。
4. **本代理节点到 static.jlcfa.com 的 443 握手超时**（curl/https 均 `SSL_ERROR_SYSCALL`/
   `UNEXPECTED_EOF`），所以模块内静态资源统一用 `http://static.jlcfa.com/...`（实测 200）。
   PDF 与图片都走 http 可正常取。

### 12.6 坑点清单

- `.html` 后缀 = WAF 挑战；无后缀 = SSR 直出。这是本页最关键的一条。
- flight 流被切成多段，正则必须作用在"拼回来的文本"上，否则 title/intro 会被截断。
- `serialName` 里可能带高亮 `<span>`（检索接口），详情页 SSR 是纯文本；统一再 `_clean()`。
- 3D 模型 499 不等于"未登录"，是 NEED_ENQUIRY（参数不全/需询价）；登录判断在 499 之外。
- `getStatus` 与 `modelDownload` 的参数名不同（requestKey vs tokenKey 混用过），以 requestKey 为准。
- 图片必须带 `!style_*`；PDF 不需要。
- 图片 CDN 对 `Range` 请求会 403（PDF 不会），探测逻辑要能退回普通 GET 且只读 64KB。

### 12.7 验收

```bash
cd /Users/mac/Desktop/pcb_api_recon
./.venv/bin/python code/detail.py jlcfa https://www.jlcfa.com/serial/2061015885654.html
./.venv/bin/python code/detail.py jlcfa https://www.jlcfa.com/serial/1675814070739.html
./.venv/bin/python code/detail.py jlcfa https://www.jlcfa.com/item/1240937609365.html
```
3 条真实样例（不同关键词）结果落在 `recon/jlcfa_detail.json`，均 `verified: true`。
