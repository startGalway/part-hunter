# yhdfa.com（怡合达）站内检索接口逆向报告

- 出口 IP：**103.151.172.93**（whoami("yhdfa")，leak=false，香港/旺角 IP Transit）
- 代理：本地 mihomo 独立实例 `127.0.0.1:9912`；全部请求经 `code/netkit.py`
- 结论：**verified** —— 关键词 → 真实商品列表（title / 型号 / 详情链接 / 属性表 / 总数）
- 产出：`code/yhdfa_client.py`、`recon/yhdfa.json`、`artifacts/yhdfa/*.html`

---

## 1. 接口

| 项 | 值 |
|---|---|
| 方法 | `GET` |
| URL 模板 | `https://www.yhdfa.com/product/search/{kw}` |
| kw 位置 | **URL path 段**，必须 percent-encode（`螺丝` → `%E8%9E%BA%E4%B8%9D`） |
| 返回 | `text/html`，Nuxt SSR 渲染好的检索结果页（约 1.2 MB） |
| 必需 cookie | `acw_sc__v2`（阿里云 WAF 挑战值）、`acw_tc`（会话票，Max-Age 1800） |
| 必需头 | `Accept-Encoding: identity`（netkit 默认带 br/gzip 但不会解压，必须改）、`Referer: https://www.yhdfa.com/` |
| 签名 | SSR 页**无签名**；只要 WAF cookie |

### 参数表

| 参数 | 位置 | 是否生效 | 说明 |
|---|---|---|---|
| `kw` | path | 是 | 关键词；支持中文与英文型号（ENG/ENJ/C01C35_1…） |
| `page` | query | 否 | SSR 忽略，永远第 1 页 |
| `current` / `pageNum` / `pn` | query | 否 | 实测均无效 |
| `size` | query | 否 | 固定 20 条/页 |

### 请求头（Python 客户端实测可复现）

```http
GET /product/search/%E8%9E%BA%E4%B8%9D HTTP/1.1
Host: www.yhdfa.com
User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
Accept-Language: zh-CN,zh;q=0.9,en;q=0.8
Accept-Encoding: identity
Referer: https://www.yhdfa.com/
Cookie: acw_tc=784e2cb9...; acw_sc__v2=1234cf0d46-315a5a792a0b3a...
```

---

## 2. 反爬：阿里云 WAF（本站唯一门槛）

首访任意 HTML/JSON 路径都返回 **23682 字节**的挑战页（HTTP 200，`Server: Tengine`）：

```html
<textarea id="renderData" style="display:none">{"l1":"var arg1='5c3b7e...';", "l2":"GET"}</textarea>
<meta name="aliyun_waf_aa" content="1adb65ab...">
<script name="aliyunwaf_6a6f5ea8">(function xXRQBR(){...})()</script>
```

- 挑战 JS 读 `renderData.l1` → `arg1 = l1.slice(10,60)`，算完写 `acw_sc__v2` cookie 再 `location.reload()`。
- 脚本是**逐站点混淆变体**（`aliyunwaf_<hash>`，18 KB 混淆代码 + 字符串数组解密）。
- 放行例外：`/robots.txt`、`/sitemap.xml`、静态 CDN（`pic.yhdfa.com` / `image.yhdfa.com`）不需要 cookie。

### 试过但不可用的纯算法路线

| 方法 | 结果 |
|---|---|
| Node + `vm` 模拟 DOM 执行挑战 JS（含 crypto / UMD / 定时器全套 shim） | 能算出 `1234cf0d46-…`（格式与浏览器一致：10 hex + `-` + 55~58 hex），但**服务端不认**，同会话 3 次重试仍被重新挑战 |
| 经典 acw_sc__v2 `unsbox + hexXor` 固定表 | 不适用（本站是混淆变体，长度都对不上） |
| 换 UA（Googlebot / iPhone）、`Accept: application/json`、`X-Requested-With` | 全部照旧被挑战 |
| 让浏览器算、把 cookie 交给 Python | 可行，已产品化 |

### 可用方案（已写进客户端）

1. 起无头 Chromium（`--headless=new`），`--proxy-server=http://127.0.0.1:9912`，走**同一个出口代理**；
2. 用 CDP（`Page.navigate` + `Network.getAllCookies`）让真浏览器执行挑战，拿到 `acw_sc__v2`；
3. 把 cookie 交给 netkit 发真正的数据请求（数据请求 100% 走 netkit，不直连）；
4. cookie 缓存 30 分钟（`artifacts/yhdfa/.waf_cookie.json`），失效自动重算。

耗时：冷启动约 7~14 s（含浏览器启动），缓存命中后单次检索约 3~5 s。
> 也可手工把 cookie 塞进 `YHD_COOKIE="acw_sc__v2=...; acw_tc=..."` 环境变量，跳过浏览器。

---

## 3. 解析（SSR HTML）

```python
total  = 共 <span class="blue">372</span> 件产品     # 或 el-pagination__total 的 “共 372 条”
卡片   = <a href="/products/C01C35_1" target="_blank"> … </a>
标题   = <div title="装饰螺钉用垫圈/装饰螺钉" class="name">
属性   = <li><span>主体材质：</span> <span>SUS304/黄铜/SUS303</span></li>
分页   = <span class="blue">1</span>/<span>19</span>   # 372 条 / 20 = 19 页
```

归一化字段：`title / sku / url / image / price / brand / attrs`

- `sku`：详情 URL 末段（`C01C35_1`，站内型号）
- `url`：`https://www.yhdfa.com/products/C01C35_1`
- `price`：**列表页没有**（需登录 / 详情页）
- `image`：列表页 SSR **不含 img src**，图片走加密批量接口
- `attrs`：`主体材质 / 主体表面处理 / 品名 / 分类 / 种类 / 标准号 …`

---

## 4. 分页与频控

- **每页固定 20 条**，SSR 只给第 1 页；`page/current/pageNum/pn` 全部无效，`/product/search/{kw}/2` 直接回到挑战页。
- 第 2 页起由前端调用**加密接口**：

```http
POST https://www.yhdfa.com/apiFAServer/faSearchFront/fa/search/front/v3/0/search/list
Content-Type: application/json
SOURCE: PC
nonce: signature_1796645960670m0.614084249560114920.8796109923215603y0.8051292533168835...
timestamp: 1796645960670
signature: Dor5K1pJZbW73tQa0MM0Mnc0Fs2JfWCPeyEPsHl9kvzPe3mJ5u17BmFZRMTrdupTxlC3wWhrnE1KYUCaUBqc22K3avA2T5Eb99bn+0MLhEuBrSp9DK5uzOy+Jkkfq2fmoKVTaAD6EPV4gUWhMCvaMOGkQ0yHpfhtgl49eU9HcWU=
x-correlation-id: eb2fb16f-47e2-40db-9f36-9b250bd9e1a8

{"data":"iHKcpIrjtDrkYI6e5nuuYjys4v8Z8g2sIRAF+5OQWrX31IJCliwSxU6xbYvRFOvGWfflVqIjZmrfwEdgeW69UQhyuhBp6ZXitJreab4se9oIjWGz41EYUwq7o/QWlUn312qfURxT+rk8Ixvn74BoWxxO8czLKNkpOS4mszHLQ1E="}
```

响应是**明文 JSON**（`type/selectBrand/goodsList/total`），但请求体 AES 加密 + 头签名，未逆（见 §6）。

- 频控：实测 1.05 s 间隔、累计约 55 次请求，**未出现 429 / 封 IP**；单页 1.2 MB，别并发。
- 检索结果**排序会在两次请求间变化**（服务端千人千面/随机），`total` 稳定，第 1 条可能不同。

---

## 5. 可直接复制的 curl

```bash
# 1) 先取 WAF cookie（用本项目客户端最省事）
cd /Users/mac/Desktop/pcb_api_recon
./.venv/bin/python code/yhdfa_client.py 螺丝      # 跑一次就会缓存 cookie
CK=$(python3 -c "import json;d=json.load(open('artifacts/yhdfa/.waf_cookie.json'))['cookies'];print('acw_tc=%s; acw_sc__v2=%s'%(d.get('acw_tc',''),d['acw_sc__v2']))")

# 2) 用 cookie 打检索页（必须 -x 走 9912 代理）
curl -x http://127.0.0.1:9912 -s \
  -H "Accept-Encoding: identity" \
  -H "Referer: https://www.yhdfa.com/" \
  -H "Cookie: $CK" \
  "https://www.yhdfa.com/product/search/%E8%9E%BA%E4%B8%9D" \
  | grep -oE '<div title="[^"]*" class="name"' | head -5

# 3) 命令行直用
./.venv/bin/python code/yhdfa_client.py 轴承 --json
```

---

## 6. 未解部分（明确的边界）

1. **翻页 / 筛选 / 排序**：只存在于 `POST …/search/list`，请求体是 `{"data": AES密文}`，并带 `nonce/timestamp/signature`（88 字符 base64，疑似 RSA/HMAC 签名）。要破需从 76 个 Nuxt chunk 里找 crypto 模块 + 签名 salts，本轮未做。当前每关键词只能拿 20 条 + 总数。
2. **价格**：列表页不含，详情页 `/products/{code}` 也需登录才给价。
3. **图片**：走 `goods/collect/image/all`（同样加密）；图片 CDN 直链形如 `https://image.yhdfa.com/Image/Goods/<hash>_middle.jpg`，无法从列表页推出。

### 替代方案（能立刻补足覆盖面）

- `GET /sitemap.xml`（**无 WAF**，5789 条 URL）：离线把 `/product/{分类}/{子类}` 与 `/products/{code}` 全量抓下来建库，再用关键词在本地做全文匹配；
- 分类页第 1 页 + 多级子类（A01/A02…）足以覆盖主要 SKU；
- 若要价格，绕开站点：走公开 B2B 平台（1688 / 京东工业）的同型号检索。

---

## 7. 坑点

1. **`Accept-Encoding`**：netkit 的 BASE_HEADERS 写死 `gzip, deflate, br`，而 httpx 在用户自定义该头时**不会解压**，必须显式传 `identity`，否则整页二进制乱码——连 `robots.txt` / `sitemap.xml` 都是乱码。
2. **`acw_tc` 有多个同名**：浏览器里同时存在 `www.yhdfa.com` 与其它子域的两个 `acw_tc`，取错那个 WAF 会一直重新挑战；必须挑 `www` 主域的。
3. **纯算 cookie 不算数**：挑战值带随机分量，Node 侧算出的前缀一致、尾部差 3 个 hex，服务端直接拒；别在纯算法上耗时间，用浏览器。
4. **排序不稳定**：同一关键词两次请求顺序不同，断点续抓/去重请用 `sku` 做锚点。

---

## 8. 验证记录

| 关键词 | HTTP | total | 本页 | 首条 |
|---|---|---|---|---|
| 螺丝 | 200 | 372 | 20 | 装饰螺钉用垫圈/装饰螺钉 `C01C35_1` |
| 轴承 | 200 | 452 | 20 | 怡合达 经济型 包胶轴承 聚氨酯/硅橡胶 圆柱型 外螺纹型 `F01F5_10` |
| 联轴器 | 200 | 118 | 20 | 链杆式联轴器 法兰连接型 `F03F29_1` |
| 垫圈 | 200 | 119 | 20 | 方垫圈 SUS304材质 `C02C1_1` |
| zzqqxx | 200 | 0 | 0 | —（无结果对照） |

`search("螺丝")` 实跑输出（`./.venv/bin/python code/yhdfa_client.py 螺丝`）：

```text
关键词: 螺丝 | total=372 | 本页 20 条 | 7.1s
 1. 装饰螺钉用垫圈/装饰螺钉                               C01C35_1
    https://www.yhdfa.com/products/C01C35_1
 2. 十字槽大扁头螺钉 SUS304材质/SWCH材质 全牙 粗牙             C01C10_1
 3. 内六角圆柱头螺钉 标准型 SUS316材质/SUS316L材质/黄铜材质 全牙 粗牙 C01C1_29
 ...
```

收工自检：`whoami("yhdfa")` → `{"ip": "103.151.172.93", "leak": false}`

---

## 详情页与下载

> 实现：`code/yhdfa_client.py::detail(url_or_sku)`（字段契约见 `code/detailkit.py`）
> CLI：`./.venv/bin/python code/detail.py yhdfa https://www.yhdfa.com/products/C01C35_1`
> 产物：`recon/yhdfa_detail.json`（3 条真实样例，均 verified=true）

### 1. 详情页数据从哪来（不用打接口）

`GET https://www.yhdfa.com/products/{goodsCode}` → 200，约 1.0 MB **Nuxt SSR HTML**
（同样要带 `acw_sc__v2` cookie）。整页数据在 `<script>window.__NUXT__=(function(a,b,…){return{…}})(…)`
里，是变量别名压缩的 JS 字面量，正则不可靠，客户端用 `node -e eval` 求值（无 node 时退回正则兜底）。
关键路径 `__NUXT__.data[0].fa.productDetail`：

| 字段 | 用途 |
|---|---|
| `goodsCode` / `goodsName` | sku / 标题 |
| `pdfPath` | **PDF 图纸直链**（免登录）|
| `imageResponseList[]` | `bigImagePath` / `fileUrl` / `smallImagePath`（+`sort`）→ 封面/预览图 |
| `drawStatus` | `enabled` = 该系列有 3D 模型（可预览/下载）|
| `classificationList[]` | 分类路径 `紧固件 > 螺钉 > 装饰螺钉` |
| `brandName` / `createdDate` | 品牌、上架时间 |
| `seoInfoResponseVO.description` | **站级通用文案**（每条商品都一样，不能当简介）|
| `goodsInformation.detailModuleList[]` | 技术图档：材质图/参数图（OSS 签名 `.txt`，`Expires`≈15 min）|

`__NUXT__.state.product.filterParamList[]` 给出可选参数名（代码/d/M/L…），用来拼简介。

### 2. 下载入口（重点）

**(a) PDF 技术图纸 — 免登录直链（本客户端默认输出）**

```
GET https://image.yhdfa.com/Image/Goods/<hash>.pdf
# hash 就在详情页 __NUXT__.data[0].fa.productDetail.pdfPath 里，
# 页面上的「PDF下载」按钮是 <a href=该URL download="model.pdf">
```

实测（`Range: bytes=0-65535`，只取 64 KB）：

| SKU | HTTP | content-type | 体积 |
|---|---|---|---|
| C01C35_1 | 206 | application/pdf | 2.2 MB |
| F01F1_8 | 206 | application/pdf | 1.4 MB |
| F03F29_1 | 206 | application/pdf | 1.0 MB |

PDF 含该系列**全部规格**的尺寸图纸 → 就是「完整图纸」。CDN 直链，无 cookie、无积分、无登录。

**(b) 3D 模型 — 需登录 + 加密请求体**

```
POST https://www.yhdfa.com/apiFAServer/faProductCenter/product/center/v3/0/model/download
Content-Type: application/json
SOURCE: PC
Authorization: Bearer <登录 token>          # 未登录时该头不出现，服务端直接拒
nonce / timestamp / signature: <由前端 paramEncrypt 生成>

# 线上 IS_ENCRYPT=true，body 不是明文 JSON，而是：
{"data": "<密文>"}        # a46a2df.js: new qt(pr,pu).encryptFunc({params,urlParam,type:1,timeStampParam})
# 明文参数（加密前）：
{"productCode":"F01F5_10","productModel":"F01F5_10"}
```

响应：`{"rt_code":0,"data":{"type":"local|online","modelUrl":"<文件直链|在线预览URL>"}}`
（前端逻辑：只有 `type=local` 才把它当下载地址；`online` 走在线 3D 预览）
另有 `…/model/preview`、`…/model/three/dimensional/gallery` 同形接口。

实测结论（无账号，直接打）：
- 明文 body + cookie 打 `/model/preview`、`/drawing/code/info` → `{"rt_code":400001,"data":"签名入参错误"}`
- 带 `SOURCE/Origin/Referer` 的明文 body 打 `/model/download` → `{"rt_code":100001,"data":"认证失败!"}`（**先卡登录**）

所以 `requires=login`；带自己的 token 后把 body 换成 `paramEncrypt` 的密文 + 三个头即可取到 `modelUrl`。

**(c) 2D 图纸 / 技术图档**

```
POST …/product/center/v3/0/drawing/code/info              # 选型图纸信息
POST …/product/center/v3/0/drawing/code/export/pdf/file   # responseType=arraybuffer，直接回 PDF 字节
POST …/product/center/v3/0/drawing/code/selection/parameter/svg
POST …/product/center/v3/0/technical/documentation/product/page
```
同属「加密 + 登录」组，接口形态一致（body `{productCode, productModel}`）。

**(d) 页面按钮的真实语义**（别按 class 判断有没有模型）

- 「3D模型」按钮 SSR 里**恒为** `class="model disableBtn"`，Vue 模板是
  `class:['model',{disableBtn:!productModel}]` —— 能否点击取决于**用户是否已选型**，不是有无模型；
- 点击逻辑 `threeModelDownload`：`productModel` 为空 → 提示「请先筛选参数，生成产品型号」；
  有模型 → 弹窗预览/下载；`drawStatus != enabled` → 「该型号暂无 3D 模型」；
- 「3D图库」按钮 → `window.open(MODEL_3D_DOWNLOAD_LINK)` = `/information/6c652ce57d954d6080c9998917206029`
  （资讯页「2026-V2.0 版全新 3D 模型库上线啦」，正文由前端渲染，SSR 无内容）。

### 3. 封面图来源规则

1. `__NUXT__.…productDetail.imageResponseList[]` → 按 `sort` 升序，每项取
   `bigImagePath` > `fileUrl` > `smallImagePath`（**大图优先**）；
2. 老商品只有 `fileUrl`，形如 `https://image.yhdfa.com/Uploads/Picture/Code/E07_02/E-BAN01-A.jpg`
   （没有 `_big` 后缀），本身即原图；
3. **页面没有 `og:image`**，`<img>` 里混着 base64 图标与页脚二维码，不能直接取第一张；
4. 用 Range GET 校验 `content-type: image/*`，主图失败自动顺延下一张；
5. 实测：3/3 封面 206 + `image/jpeg`。

### 4. 坑点

1. `og:image` 不存在，`meta description` 是**站级通用文案**（"怡合达专业从事自动化零部件研发…"），
   所有商品一致 → intro 只能「商品名 + 分类 + 品牌 + 货号 + 参数名 + 图纸说明」拼（实测 105~121 字）。
2. PDF 直链在 `image.yhdfa.com`（CDN），**不需要 WAF cookie**；`www` 域名下的一切都需要。
3. `pdfPath` 可能为空（无图纸商品）→ 此时 `download` 降级为 `type=api/requires=login`。
4. 商品中心接口的 body 是 `{"data":"<密文>"}` 包装，**不是**明文 JSON；还要
   `nonce/timestamp/signature` 三个头，`IS_ENCRYPT` 写死在 `d9867fb.js`（`!0`），没有开关。
5. `Accept-Encoding` 必须是 `identity`，否则 httpx 不解 br，JSON/HTML 全变二进制乱码（本轮踩过）。
6. 价格永远拿不到：页面只渲染 `--`，需登录且接口加密。
7. 技术图档（材质图/参数图）是 OSS 签名 URL，`Expires` 约 15 分钟，落库要记抓取时间。

### 5. 三条真实样例（关键词各取首条，全部 verified）

| 关键词 | SKU | 标题 | 封面 | 图纸 PDF | 体积 | 3D |
|---|---|---|---|---|---|---|
| 螺丝 | C01C35_1 | 装饰螺钉用垫圈/装饰螺钉 | `…/d1a0c9ac…_big.jpg` | `…/95bc0ef8….pdf` | 2.2 MB | 无（drawStatus=disabled）|
| 轴承 | F01F1_8 | 怡合达 外螺纹轴承 单轴承 | `…/d82b2091…_big.jpg` | `…/3b0f0d7a….pdf` | 1.4 MB | 有（enabled，5 张预览图）|
| 联轴器 | F03F29_1 | 链杆式联轴器 法兰连接型 | `…/f2233702…_big.jpg` | `…/2501b24e….pdf` | 1.0 MB | 无 |

```
$ ./.venv/bin/python code/detail.py yhdfa https://www.yhdfa.com/products/C01C35_1
── yhdfa | https://www.yhdfa.com/products/C01C35_1
   标题 : 装饰螺钉用垫圈/装饰螺钉
   介绍 : 装饰螺钉用垫圈/装饰螺钉；分类：紧固件 > 螺钉 > 装饰螺钉；品牌：怡合达；货号 C01C35_1；…
   封面 : https://image.yhdfa.com/Image/Goods/d1a0c9ac5d924c3399e9127e4a250a92_big.jpg
   下载 : https://image.yhdfa.com/Image/Goods/95bc0ef80ff477e106acb6a9bb5a1886.pdf [direct/PDF/free]
   备注 : 该系列全套规格尺寸图纸 PDF，免登录直链（Range 探测 206 / application/pdf / 2.2 MB）；…
```

请求成本：每条 = 1 次详情页（~1 MB）+ 2 次 Range 探测（各 64 KB），节流 1.05 s。

收工自检：`whoami("yhdfa")` → `{"ip": "103.151.172.93", "leak": false}`
