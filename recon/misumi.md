# 米思米（中国）misumi.com.cn 检索接口逆向报告

- 站点：`https://www.misumi.com.cn`（米思米中国，工业品电商）
- 出口 IP：**103.151.172.72**（whoami 实测，leak=false，香港 IP Transit）
- 结论：**verified** —— 找到真正的 JSON 检索接口，凭 `code/misumi_client.py` 可复现真实商品列表

## 1. 接口

| 项 | 值 |
|---|---|
| 方法 | `GET` |
| URL | `https://apihosts.misumi.com.cn/appsearch/app_search` |
| Content-Type | `application/json;charset=UTF-8` |
| 鉴权 | 请求头 `X-API-KEY`（唯一凭证，无签名/无时间戳/无 Cookie 依赖） |

## 2. 参数表

| 参数 | 必填 | 说明 |
|---|---|---|
| `keyword` | 是 | 关键词；中文（螺丝/轴承/弹簧）、英文（bolt）、型号（CBM6-20）均可 |
| `page` | 否 | 页码，1-based，默认 1 |
| `pageSize` | 否 | 每页条数，默认 10，实测 1..100 生效；**>100 静默回退 10** |

## 3. 请求头 / 令牌

```
X-API-KEY: rPpnr4TCGS4X75pu6MQzB6jTPxtjLj4yNSG4VYtb
Referer:   https://www.misumi.com.cn/
Origin:    https://www.misumi.com.cn
Accept:    application/json, text/plain, */*
```

**签名算法：无。** key 来源是站点首页 Nuxt SSR 下发的运行时配置
`runtimeConfig.public.ecconfig.apikey.appSearchApiKey`，在首页 HTML 里明文可见：

```bash
grep -oE 'appSearchApiKey:"[^"]+"' home.html
```

key 会随发版轮换，客户端已内置「403 → 回首页重新抓 key」的自动刷新逻辑（也可用环境变量 `MISUMI_APPSEARCH_KEY` 覆盖）。

## 4. 响应结构（节选）

```json
{"status":1,"message":"success","data":{
  "totalCount": 2831,
  "seriesList": [{
    "seriesCode": "110300239070",
    "seriesName": "内六角螺栓 钢制・单品销售",
    "seriesUrl": "https://www.misumi.com.cn/vona2/detail/110300239070",
    "brandName": "米思米(MISUMI)", "brandCode": "MSM1",
    "categoryName": "内六角螺栓（盖螺栓）", "categoryCode": "M3301110000",
    "RoHSFlag": "1", "minStandardDaysToShip": 0, "seriesStatus": "1",
    "productImageList": [{"type":"2","url":"//content.misumi.com.cn/image/upload/v1/p/cn/product/series/110300239070/110300239070_20201112120732.jpg"}]
  }],
  "brandList": [...], "categoryList": [...], "daysToShipList": [...], "cadTypeList": [...]
}}
```

- 列表字段：`data.seriesList[]`，字段映射 → title=`seriesName`、sku=`seriesCode`、url=`seriesUrl`、image=`productImageList[0].url`（补 `https:`）
- 聚合面板：`brandList / categoryList / daysToShipList / cadTypeList` 各含 `seriesCount`，可做二次过滤
- **价格不在响应里**（`displayStandardPriceFlag=0`，价格需登录/询价），故客户端 `price=None`

## 5. 分页与频控实测

- `page=1` vs `page=2`（pageSize=20）：首条 sku 110300239070 → 110300248260，两页 **零重叠**，分页真实有效
- `pageSize=60` → 60 条；`pageSize=100` → 100 条；`pageSize=200` → **只有 10 条**（回退默认值）
- 节流 1.0~1.3s 连发 20+ 次（含 100 条/页、~250KB 响应）：全部 200，无 429、无验证码、无封禁
- 全程约 47 次请求（含 whoami 与首页预热），低于 80 次上限

## 6. 反爬情况

- 主站 `www.misumi.com.cn`：**Tengine + 阿里云盾**。首页下发 `acw_tc` cookie；`/vona2/result/`（人读检索页）返回 **`acw_sc__v2` JS 挑战**：23KB 挑战页 + `<meta name="aliyun_waf_aa">` + `renderData` 里 50 位 hex `arg1`，算法是高度混淆的 JS VM（非经典 40 位 unsbox/hexXor），逆向成本高 → **不走 HTML 路线**
- JSON 接口域 `apihosts.misumi.com.cn`：无 WAF 挑战，只校验 `X-API-KEY`；缺失或错误统一 `403 {"message":"Forbidden"}`
- 同域其它 `/api/v1/*`（partNumber/suggest、keyword/search…）用 appSearch/hotword 两个 key 均 403，需要各自 ktype key 或登录 session

## 7. 可直接复制的 curl

```bash
curl -x http://127.0.0.1:9898 -sS \
  'https://apihosts.misumi.com.cn/appsearch/app_search?keyword=%E8%9E%BA%E4%B8%9D&page=1&pageSize=20' \
  -H 'X-API-KEY: rPpnr4TCGS4X75pu6MQzB6jTPxtjLj4yNSG4VYtb' \
  -H 'Referer: https://www.misumi.com.cn/' \
  -H 'Origin: https://www.misumi.com.cn' \
  -H 'Accept: application/json, text/plain, */*' | head -c 400
```

## 8. 客户端

```bash
cd /Users/mac/Desktop/pcb_api_recon && ./.venv/bin/python code/misumi_client.py 螺丝
# keyword=螺丝  http=200  total=2831  returned=20
#  1. 内六角螺栓 钢制・单品销售   | sku=110300239070 | 米思米(MISUMI)
```

```python
from misumi_client import search, search_all, last_total
rows = search("轴承", page=1, size=20)     # -> list[dict]（title/sku/url/image/price/brand/category/...）
total, rows = search_all("弹簧", max_items=100)
```

## 9. 坑点

1. **别用长连接 client 连续打**：同一个 httpx client 复用 keep-alive 偶发 `RemoteProtocolError: Server disconnected without sending a response`；每请求新建 netkit client + 重试即稳定。
2. **pageSize>100 会静默回退 10 条**，容易误以为接口每页只给 10 条。
3. **X-API-KEY 来自首页明文配置、会随发版轮换**；失效表现为 403 而非 401，需回首页重抓 `appSearchApiKey`（客户端已内置）。
4. 检索页 `/vona2/result/?Keyword=` 有阿里云 acw_sc__v2 JS 挑战，别浪费时间在 HTML 上。

## 10. 备选方案（拿不到 JSON 时）

- `https://www.misumi.com.cn/sitemap1.txt`（robots.txt 声明，全站商品 URL）
- 分类页翻页：`https://www.misumi.com.cn/vona2/result/tech_view/?kw=` 同样受 WAF 保护
- 关键词聚合：接口自带 `brandList/categoryList` 可做分类维度扩召回

## 11. 产出与证据

- `recon/misumi.json` 机读接口清单
- `code/misumi_client.py` 可运行客户端
- `artifacts/misumi/home_*.html` 首页（含 runtimeConfig，key 出处）
- `artifacts/misumi/app_search_raw_luosi.json` 螺丝 原始响应（2831 条命中）
- `artifacts/misumi/result_luosi_*.html` acw_sc__v2 挑战页证据

---

## 详情页与下载

> 详情页 HTML 走不通（acw_sc__v2），**全部数据改走 `api.cn.misumi.com.cn` 的 ec 网关**，
> 只靠前端明文 `applicationId` 鉴权，无 sign / 无 Cookie。
> 客户端实现：`code/misumi_client.py::detail(url_or_sku)`；命令：`./.venv/bin/python code/detail.py misumi <详情URL>`。

### D1. 四要素来源

| 字段 | 来源 | 是否需要登录 |
|---|---|---|
| title | `series/search?field=@detail` → `seriesList[0].seriesName` | 否 |
| intro | 同接口 `productDescriptionHtml`（HTML → 纯文本）；不足 40 字回退 `specificationsHtml`，再回退"标题+品牌+类目" | 否 |
| cover / images | `productImageList[].url`（`//content.misumi.com.cn/...`，按页面顺序，最多 10 张，过滤 logo/icon） | 否 |
| download | `/api/v1/cad/download`（CAD 图纸/模型）**需登录**；`digitalBookPdfUrl`（产品目录 PDF）**免登录** | CAD=是，PDF=否 |

### D2. 详情接口（全部 GET，Query 必带 applicationId/lang/suppressResponseCode）

```
https://api.cn.misumi.com.cn/api/v1/series/search
  seriesCode=110300239070 & page=1 & pageSize=10 & field=@detail
  & lang=CHN & suppressResponseCode=true
  & applicationId=77f56fb2-4165-4116-b82f-e495838bb6e1
```

- `field=@detail` 是关键：不加它只回 6~8 个检索字段，加了才回 `productDescriptionHtml / specificationsHtml /
  productImageList / digitalBookPdfUrl / digitalBookList / cadTypeList / cadDownloadButtonType / cad3DPreviewFlag / contact`。
- 对比实测：`@detail` 响应 59KB（螺丝），裸调用 2.2KB。
- 只给 `seriesCode` 即可定位（详情页 URL 里那串 13 位数字就是 seriesCode）。

### D3. 下载入口（含完整调用序列）

**① CAD 图纸 / 3D 模型 —— 需登录会员**

```
1) GET https://api.cn.misumi.com.cn/api/v1/partNumber/search
     ?field=@search&allSpecFlag=1&page=1&pageSize=1&sort=1&specSortFlag=0
     &seriesCode=<SERIES_CODE>&lang=CHN&suppressResponseCode=true&applicationId=<APP_ID>
   → partNumberList[0].partNumber（真实型号）、cadIdList[]（图纸变体，如 D1/F1…）、
     cadTypeList[]（2D/3D）、totalCount（型号数）

2) GET https://api.cn.misumi.com.cn/api/v1/cad/download
     ?seriesCode=<SERIES_CODE>&partNumber=<PART_NUMBER>&cadId=<CAD_ID>
     &sessionId=<登录 cookie GACCESSTOKENKEY 的值>
     &lang=CHN&suppressResponseCode=true&applicationId=<APP_ID>
   → { dynamic3DCadList[].parameterMap{ cgi2dviewUrl, web2cadUrl, mexUrl, cadName, cadGenerationTime },
       cadSiteType, fileTypeList }
   cadSiteType=1 → cadenas(partcommunity) CGI：parameterMap 的 cgi2dviewUrl + format 拼上即出 ZIP
   cadSiteType=2 → POST https://mex.misumi.com.cn/sinus/api/v1/cad/download → { path: <直链> }
                   （返回 JSON 的 path 就是可直接 302/200 取包的 URL）

3) 可选：GET /api/v1/cad/preview?seriesCode=&partNumber=<PN>&cadId=<ID>（匿名可用）
   → dynamic3DCadPreviewList[].parameterMap（预览参数，不含文件本体）
```

**匿名实测（未登录，出口 103.151.172.72）**

| 调用 | 结果 |
|---|---|
| `cad/download` 不带 sessionId | 200 + body `{"status":400,"errorCode":"API000100","errorMessage":"sessionId为必须输入项"}` |
| `cad/download` 带 `sessionId=bogus` | 200 + body `{"status":403,"errorCode":"API000208","errorMessage":"无此权限"}` |
| `mex.misumi.com.cn/sinus/api/v1/cad/download` POST 匿名 | `{"status":"400","errorCode":"ERR400000"}` |
| `cad/preview` 匿名（真实 PN + CAD_ID） | 200，有参数（cadName=3111 / prj=/metric/27_screws_nuts/cb_fa.prj） |

**② 产品目录 PDF —— 免登录直链（可 200/206 取）**

```
GET https://www.misumi.com.cn/pdf/fa/2018/p1861.pdf        # 来自 digitalBookPdfUrl
Range: bytes=0-1023 → 206  content-type: application/pdf  content-range: bytes 0-1023/2791212  (2.7 MB)
```

> 静态资源（`/_nuxt/*.js`、`/pdf/*.pdf`、`content.misumi.com.cn` 图片）**不受 acw_sc__v2 保护**，
> 只有 `/vona2/*` 的 HTML 路由被挡 —— 这也是能逆出整套接口的原因。

### D4. 所需条件与带 Cookie 的方式

| 目标 | requires | 说明 |
|---|---|---|
| title / intro / cover / images | free | 只要 applicationId |
| 产品目录 PDF | free | 直链可下 |
| CAD 图纸 / 3D 模型（DWG/STEP） | **login** | 必须有米思米会员登录态 |

带自己的登录态取 CAD：

```bash
# 浏览器登录后，取 .misumi.com.cn 的 cookie GACCESSTOKENKEY 值 = <TOKEN>
curl -x http://127.0.0.1:9898 \
  'https://api.cn.misumi.com.cn/api/v1/cad/download?seriesCode=110300239070&partNumber=CB2-4&cadId=D1&sessionId=<TOKEN>&lang=CHN&suppressResponseCode=true&applicationId=77f56fb2-4165-4116-b82f-e495838bb6e1' \
  -H 'Cookie: GACCESSTOKENKEY=<TOKEN>' \
  -H 'Referer: https://www.misumi.com.cn/vona2/detail/110300239070' \
  -H 'Origin: https://www.misumi.com.cn'
```

> 前端 `Re()` 就是读 `GACCESSTOKENKEY`，并把它作为 `sessionId` 加到每个请求上；
> 只带 Cookie 不带 `sessionId` 参数同样 400，两者要一起给。
> 没有积分/付费路径 —— 米思米 CAD 是"注册会员即免费"，不存在积分墙。

### D5. 封面图规则

1. `og:image` 不可用（详情页 HTML 被 WAF 挡），改从接口取：
   `productImageList[].url` 的 `//content.misumi.com.cn/image/upload/v1/p/cn/product/series/<seriesCode>/*.jpg`。
2. `//` 补 `https:`；按数组顺序取，首张即主图 → cover。
3. 过滤 `logo | icon | avatar | qrcode | sprite | banner | loading | placeholder`。
4. `pictList` 目前为空数组，留作补充位（若有会追加）。
5. 用 `Range: bytes=0-1023` 验证：实测全部 206 / image/jpeg（如 5.7 KB）。

### D6. 3 条真实样例（`recon/misumi_detail.json`，均 verified=true）

| 关键词 | seriesCode | 标题 | 图 | CAD | 目录 PDF |
|---|---|---|---|---|---|
| 螺丝 | 110300239070 | 内六角螺栓 钢制・单品销售 | 6 | DWG/STEP（login, CB2-4 / D1） | 2.7 MB 有 |
| 轴承 | 110310366929 | 经济型 轴承 小径滚珠 | 4 | DWG/STEP（login, C-E602ZZ / D1） | 无 |
| 弹簧 | 110310295019 | 经济型压缩弹簧 外径基准/不锈钢型/轻载型 | 3 | STEP（login, C-UL2-5 / D1） | 无 |

### D7. 坑点

1. **别去解 acw_sc__v2**：`/vona2/detail/<sku>` 匿名只回 23KB 挑战页（title 为空）。数据在
   `api.cn.misumi.com.cn`（ec 网关，认 `applicationId` query），**不是** `apihosts.misumi.com.cn`
   （检索域，认 `X-API-KEY` header）。两套网关鉴权方式不同，混用必 403。
2. `series/search` 不带 `field` 时字段极少，容易误判成"接口没有简介"；必须 `field=@detail`。
3. `field` 取值 `@search` / `@detail` / `seriesList.templateType`，可逗号混用。
4. `cadIdList` 可能是大数组（轴承系列 61 个 F1…F60），每个 CAD_ID 对应一套图纸变体，别只试 D1。
5. CAD 下载响应是 **HTTP 200 + body 里 status=400/403**，只看 r.status_code 会误判成成功。
6. `digitalBookPdfUrl` 只有部分系列有（螺丝有，经济型轴承/弹簧为空），要判空。
7. 描述 HTML 混有 `&nbsp;` 与 BOM，要 unescape + 去零宽字符再截断。
8. 价格依旧拿不到：`displayStandardPriceFlag=0`，详情接口也不回价格。

### D8. 证据文件

- `artifacts/misumi/detail/seriesdetail_110300239070.json` —— `field=@detail` 原始响应（59KB）
- `artifacts/misumi/detail/pn_110300239070.json` —— partNumber / cadIdList 原始响应
- `artifacts/misumi/detail/cadpreview_110300239070.json` —— CAD 预览参数（匿名可用）
- `artifacts/misumi/detail/useCad.r4Ex37Q-.js` / `_seriesCode_.Nm2SC_gO.js` —— 前端 CAD / 详情逻辑
- `artifacts/misumi/detail/raw_*.html` —— 23KB acw_sc__v2 挑战页（说明为何不走 HTML）
