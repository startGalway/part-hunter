# 6 站检索接口技术报告

> 抓取时间：2026-12-07 | 执行方式：6 个子代理并行侦察 + 主代理集成验收
> 出网：全部经独立 mihomo 代理（每站一个独立香港出口 IP），本机 IP 未暴露
> 结论：**6/6 站点检索链路打通**，其中 3 站为 JSON 接口、3 站为服务端渲染 HTML（已封装成同构返回）

---

## 0. 总表

| # | 站点 | 检索入口 | 方法 | 鉴权 | 分页 | 返回 | 反爬强度 | 结论 |
|---|---|---|---|---|---|---|---|---|
| 1 | 怡合达 yhdfa.com | `/product/search/{kw}` | GET | WAF cookie | 20/页，仅第1页 | HTML | ★★★★ | 单页可用，翻页需逆加密接口 |
| 2 | 嘉立创FA jlcfa.com | `/api/fa-platform/web/search-page/products` | POST | secretkey + XSRF | pageNum/pageSize ≤500 | JSON | ★★ | 最佳，全量可取 |
| 3 | 米思米 misumi.com.cn | `apihosts.misumi.com.cn/appsearch/app_search` | GET | X-API-KEY | page/pageSize ≤100 | JSON | ★ | 最佳，key 可自动刷新 |
| 4 | 沐风网 mfcad.com | `m.mfcad.com/search/?keyword=` | GET | 无 | 40/页 | HTML | ★★ | 可用（桌面线被 CF 封） |
| 5 | 懒石网 lazystones.com | `/project?search={kw}&page=` | GET | 无 | 40/页 | HTML | ★ | 可用但慢 |
| 6 | 迪威 3dwhere.com | `so.3dwhere.com/search.ashx?k=` | GET | 无 | 24/页（写死） | JSON | ☆ | 最干净，直接 JSON |

出网出口（实测 whoami，leak=false）：

| 站点 | 出口 IP | 归属 | 本地代理口 |
|---|---|---|---|
| yhdfa | 103.151.172.93 | 香港 IP Transit | 9912 |
| jlcfa | 103.151.172.84 | 香港 IP Transit | 9904 |
| misumi | 103.151.172.72 | 香港 IP Transit | 9898 |
| mfcad | 103.151.172.31 | 香港 IP Transit | 9902 |
| lazystones | 43.243.192.91 | 香港 中通电信 | 9906 |
| 3dwhere | 43.243.192.92 | 香港 中通电信 | 9908 |

---

## 1. 怡合达 yhdfa.com（HTML + 阿里云 WAF）

**入口**：`GET https://www.yhdfa.com/product/search/{kw}`（kw 在 path 段，需 percent-encode）

**请求要点**
- Header：`Cookie: acw_tc=...; acw_sc__v2=...`、`Accept-Encoding: identity`、`Referer: https://www.yhdfa.com/`
- 无签名、无 token；`page/size` 参数对 SSR 无效（只渲染第 1 页、固定 20 条）

**反爬（本报告里最强的站）**
1. 阿里云 WAF `acw_sc__v2` JS 挑战：首访返回 23682 字节挑战页，脚本逐站点混淆（`aliyunwaf_<hash>`）。
2. 用 Node + VM 纯算出的 cookie **服务端不认**（实测尾部随机分量差 3 hex），必须真浏览器执行。
3. 另有 `acw_tc`（30min）、神策 `sensorsdata` / `ssxmod_itna` 设备指纹。
4. 下一层：AJAX 请求体 AES 加密 + `nonce/timestamp/signature` 头 + `SOURCE:PC`。

**分页**：SSR 20 条/页；第 2 页起走 `POST /apiFAServer/faSearchFront/fa/search/front/v3/0/search/list`（body 为 `{"data":"<AES密文>"}`），响应是明文 JSON（`total/goodsList/selectBrand`）——**要全量必须逆这个 AES**。

**实测**：`螺丝` 200 / total 372 / 20 条；`轴承` 452；`联轴器` 118；`垫圈` 119；无结果词 0。
同关键词两次请求排序会变（千人千面），**total 稳定，去重请用 sku**。

**坑**
- netkit 默认 `Accept-Encoding: br`，httpx 不解压自定义 br → 必须显式传 `identity`，否则连 sitemap 都是乱码。
- `acw_tc` 在多子域同名，必须取 `www` 主域那个，否则 WAF 反复挑战。
- 列表页无价格、无图片（价格需登录/详情页）。

**代码**：`code/yhdfa_client.py` —— 无头 Chromium（playwright 自带 Chromium，经同一代理口 `--proxy-server`）+ CDP `Network.getAllCookies` 取 cookie，缓存 30min；冷启 ~10s，命中 ~3s。

---

## 2. 嘉立创 FA jlcfa.com（JSON，最佳之一）

**入口**：`POST https://www.jlcfa.com/api/fa-platform/web/search-page/products`

**请求**
    POST /api/fa-platform/web/search-page/products
    Content-Type: application/json
    secretkey: 64656661756c744b65794964
    X-XSRF-TOKEN: <会话内 /api GET 下发的同名 cookie>
    Origin: https://www.jlcfa.com
    Referer: https://www.jlcfa.com/search
    Accept-Encoding: identity        ← 关键

    {"searchKeyWord":"螺丝","frontendCategoryBizKey":"","brandIds":[],
     "secondFrontCategoryBizKey":"","secondFrontIsCheckAll":false,
     "serialConditionSelectVos":[],"checkAll":false,
     "pageNum":1,"pageSize":20}

**鉴权**：无签名。`secretkey` 是常量 `hex("defaultKeyId")`（也可从 `POST /api/faMall/secret/update` 取）；CSRF 头取会话 cookie（30min 过期，客户端自动重建）。

**返回**：`data.totalRows / totalPages / productSerialVOList[]`，条目含 `serialName`（带高亮 span）、`recommendSalesInfo.price/warehouseStock`、`serialBizKey` → `/serial/{id}.html`。
注意：`item.price` 恒为 null，**价格在 `recommendSalesInfo.price`**。

**分页**：pageNum 1 起；`pageSize` 实测 ≤500 无硬上限（size=500 一次拿全 238 条）。

**反爬**：HTML 页有 `acw_sc__v2`（子代理已用 node+vm 解出），但 **/api/* 不触发**；火山 `volc-dcdn` 会把 `br` 压回来（不解压会误判成"加密"）。

**实测**：`螺丝` 83 / `轴承` 238 / `气缸` 191（首条 亚德客 SC 系列 142.13）。

**代码**：`code/jlcfa_client.py`（`search_page()` 返回 dict 带 total；403 自动重建会话）。

---

## 3. 米思米 misumi.com.cn（JSON，最佳）

**入口**：`GET https://apihosts.misumi.com.cn/appsearch/app_search?keyword={kw}&page={page}&pageSize={size}`

**鉴权**：仅请求头 `X-API-KEY: rPpnr4TCGS4X75pu6MQzB6jTPxtjLj4yNSG4VYtb`。
来源：首页 Nuxt SSR 明文配置 `runtimeConfig.public.ecconfig.apikey.appSearchApiKey`，正则可重挖：`grep -oE 'appSearchApiKey:"[^"]+"' home.html`。**发版会轮换，按周~月看**，客户端 403 时自动回首页刷新。

**返回**：`data.totalCount` + `data.seriesList[]`（`seriesCode/seriesName/seriesUrl/productImageList/brandName/categoryName/RoHSFlag`），另带 `brandList/categoryList/daysToShipList` 聚合面板。**无价格**（`displayStandardPriceFlag=0`，需登录）。

**分页**：`page` 1 起；`pageSize` 1..100 生效，**>100 静默回退 10 条**（易误判）。

**反爬**：主站 `/vona2/*` 有 acw_sc__v2 挑战（50 位 hex + 混淆 VM）；**`apihosts` 子域无 WAF**，只校验 X-API-KEY，缺失统一 403 `{"message":"Forbidden"}`。同域 `/api/v1/*` 其它接口用该 key 均 403（各自需要 ktype key）。

**实测**：`螺丝` 2831 / `轴承` 1526 / `弹簧` 1335 / 型号直搜 `CBM6-20` 492。

**坑**：长连接 keep-alive 复用偶发 `Server disconnected`，**每请求新建 client + 重试**即稳定。

**代码**：`code/misumi_client.py`（`last_total` 暴露总数）。

---

## 4. 沐风网 mfcad.com（HTML，桌面线被封）

**入口**：`GET https://m.mfcad.com/search/?keyword={kw}&page={page}`（移动站，UTF-8）
- 必需头仅 `Referer: https://m.mfcad.com/` + 浏览器 UA；无 Cookie、无登录、无签名
- 返回 HTML，总数在 `<input id="total">`，每页固定 40 条；`page` 越界返回 200 空列表

**关键发现**：桌面搜索链路 `my.mfcad.com/Tuzhi/Sou/index → e.mfcad.com/tuzhi/search` 被 **Cloudflare 按 IP 全站 403**（根路径也 403，cf-ray HKG；换节点/HTTP2/Referer 全无效）→ 只能走移动站。

**无 JSON 接口**：`/search/ajax`、`/search/index` 404；`json=1` 返回同页 HTML。唯一 JSON 是热词榜 `www.mfcad.com/tuzhi/index.php?m=search&c=index&a=key_rank`（必须裸调）。

**实测**：`螺丝` 13083 / `模具` 76520 / `齿轮` 42136 / 无结果词 0。

**坑**：phpcms 面是 GBK（传参须 GBK），移动站 UTF-8；标题含 `<font color=red>` 高亮必须 strip。

**代码**：`code/mfcad_client.py`（`search_page()` 带 total）。

---

## 5. 懒石网 lazystones.com（HTML，无 JSON）

**入口**：`GET https://www.lazystones.com/project?search={kw}&page={page}`
- 可选筛选：`software`（SOLIDWORKS/STEP/IGES/…）、`drawing_type`（free/original/charge/…）、`category_type`
- 头仅 UA + Referer；无 cookie、无 WAF（`Server: nginx`）

**无 JSON**：`/api/project/*` 路由存在但被登录中间件挡成 401（不存在的方法才 404）→ 只能解析 SSR HTML。

**分页**：固定 40 条/页；**`size` 参数不存在，传了直接 400**；`page` 越界返回 **404**（不是空列表）。
`total` 在页面被注释的模板里：`<span>共N份图纸</span>`，正则 `共\s*(\d+)\s*份图纸`，站内上限 10000。

**实测**：`螺丝` 9184 / `椅子` 3393 / `机械` 10000（上限）/ `轴承座` 3607。

**坑**：站点极慢（0.2s~47s），偶发 ReadTimeout → 45s 超时 + 重试；某些无结果关键词会退化成全站列表且 total=10000，需用「标题是否含关键词」二次过滤。

**代码**：`code/lazystones_client.py`（`search_page()` 带 total）。

---

## 6. 迪威 3dwhere.com（JSON，最干净）

**入口**：`GET https://so.3dwhere.com/search.ashx?k={kw}&field=full&order=like&page={page}`
- 参数：`k`（词）、`field`（full/title/info）、`order`（like/downcount）、`filetype`（STEP,Solidworks,IGES,…）、`downtype`（free/pay）、`cid`（分类）
- 头：无必需（无 Referer 也 200），建议带 UA + `Referer: https://www.3dwhere.com/search`
- 联想词：`GET https://so.3dwhere.com/hot.ashx?k={kw}&field=full` → 12 条

**返回**：`{"list":[...],"totalcount":N,"pagehtml":"..."}`，条目 `title/info/imgurl/fcode/price/filetype/id/downcount`；详情页 `https://www.3dwhere.com/models/{fcode}`。

**反爬**：无 WAF、无 cookie 会话、无签名，首次请求即出数据（nginx + ASP.NET）。

**分页**：**固定 24 条/页**，`size/pagesize/pageSize/top` 全部无效；`page` 越界自动回落末页。

**实测**：`螺丝` 2972 / `椅子` 2945 / `齿轮` 2998 / `机械` 2994。

**坑**：检索接口在独立子域 `so.3dwhere.com`，`www` 的 `/search` HTML 里一条结果都没有（线索是内联 `window.diweiSearchUrl`）；`title/info` 含高亮 HTML 需清洗；`price=0` 才是免费。

**代码**：`code/3dwhere_client.py` + `code/adapters.py` 里配了 `strip_html / url_tpl(fcode)`。

---

## 7. 横向判断：能不能真做自动化

| 能力 | 站点 |
|---|---|
| 有原生 JSON 接口、可拿全量 | jlcfa、misumi、3dwhere |
| 只有 HTML，但可稳定解析 | mfcad（40/页）、lazystones（40/页） |
| 受 WAF 限制，需浏览器过挑战 | yhdfa（且翻页加密未解） |
| 需令牌但可自动续期 | misumi（首页挖 key）、jlcfa（XSRF cookie） |
| 无结果/边界行为反常，需特殊处理 | lazystones（越界 404、total 封顶 10000）、mfcad（越界 200 空） |

**推荐自动化架构**

1. **调度层**：每站独立任务、独立节流（≥1s）、单站并发 ≤2；
2. **出网层**：`netkit` 统一走 `127.0.0.1:98xx`，每站绑独立出口 IP；命中 429/403 自动 `rotate.py` 换 IP 重试；
3. **适配层**：每站 `recon/<site>.json` 声明接口，`adapters.py` 声明字段差异，统一输出 `{title, price, sku, url, image}`；
4. **存储层**：按 `site + sku` 去重（yhdfa 排序会漂移，绝不能用「第 N 条」做主键）；
5. **增量策略**：JSON 站按 total 变化 + 时间窗翻页；HTML 站按页数上限（lazystones 10000 封顶意味着只能取前 250 页）；
6. **失败兜底**：yhdfa 单页模式、lazystones 慢站超时重试、mfcad 只走移动站。

**风险点**
- misumi 的 `X-API-KEY` 与 jlcfa 的 `secretkey` 都是前端可见常量，站点发版可能轮换 → 客户端已内置「403 自动重新挖取」。
- yhdfa 的加密翻页接口（AES + 签名）是拿全量的唯一正路，需要进一步逆混淆 JS。
- 三站 HTML 解析依赖页面结构，改版即失效 → 解析函数集中在各 `*_client.py` 顶部正则，改版时只需动一处。

---

## 8. 代理与不暴露本机 IP

详见 `docs/PROXY.md`。要点：

- 系统 Clash 是 **rule 模式**，境内站走 DIRECT 会带出本机 IPv6 `2409:8a1b:...` → 因此**另起独立 mihomo 实例**（9789 混合口 + 9890-9950 每节点专口），只监听 127.0.0.1；
- 客户端 `local_address="0.0.0.0"` 强制 IPv4 + 内核 `ipv6: false` + `trust_env=False`，三层防泄漏；
- 每站一个独立出口（6 个不同 IP），节点池 61 个中 49 存活、**39 个不同出口 IP** 可轮换；
- 每次开工/收工跑 `whoami` 反查，`leak: false` 才算合格。

---

## 9. 验收记录

    $ ./.venv/bin/python code/smoke_all.py
    === yhdfa       exit=103.151.172.93   PASS
    === jlcfa       exit=103.151.172.84   PASS
    === misumi      exit=103.151.172.72   PASS
    === mfcad       exit=103.151.172.31   PASS
    === lazystones  exit=43.243.192.91    PASS
    === 3dwhere     exit=43.243.192.92    PASS
    通过 6/6

---

## 10. 产出清单

| 文件 | 说明 |
|---|---|
| `recon/<site>.json` ×6 | 机读接口清单（URL/参数/头/鉴权/分页/频控/反爬/samples） |
| `recon/<site>.md` ×6 | 人读报告（含可复制 curl 与坑点） |
| `code/<site>_client.py` ×6 | 站点客户端，统一 `search(keyword,page,size)` |
| `code/netkit.py` | 代理出网 + 泄漏自检 |
| `code/search.py` | 统一 CLI（6 站一个入口） |
| `code/adapters.py` | 返回结构适配 |
| `code/health_check.py` / `rotate.py` / `start_proxy.sh` | 代理运维三件套 |
| `code/batch.py` | 批量自动化检索（多词 × 多站，去重出 csv） |
| `code/smoke_all.py` | 端到端验收 |
| `code/detailkit.py` / `code/detail.py` | 详情页四要素抽取工具 + CLI |
| `docs/PROXY.md` / `docs/DETAIL.md` / `docs/curl_cookbook.sh` / `docs/接口清单.xlsx` | 架构说明 / 详情页说明 / curl 速查 / 表格清单 |
---

## 11. 详情页：标题 / 介绍 / 封面 / 下载链接

6 站全部实现 detail(url_or_sku)，统一契约见 code/detailkit.py，CLI 为 code/detail.py。

| 站点 | 标题 | 介绍 | 封面 | 匿名可下的文件 | 需要的条件 |
|---|---|---|---|---|---|
| yhdfa | ✅ NUXT goodsName | ✅ 结构化拼装 105~121 字 | ✅ imageResponseList | **PDF 图纸**（image.yhdfa.com，1.0~2.2MB） | 免登录 |
| jlcfa | ✅ serialName | ✅ meta 90~106 字 | ✅ og:image + !style | **PDF 图档**（static.jlcfa.com，227KB~4.5MB） | 免登录 |
| misumi | ✅ seriesList | ✅ 概述段 | ✅ productImageList | **目录 PDF**（部分系列，2.7MB） | CAD 需会员 |
| mfcad | ✅ h1.title | ✅ meta 71~80 字 | ✅ swiper 首图 @!water | 无 | 登录 + 沐风币 15/20/65 |
| lazystones | ✅ h1.title | ✅ meta 78~89 字 | ✅ og:image / #img-v | 无 | 登录（金币件需积分） |
| 3dwhere | ✅ title | ✅ model.Info | ✅ model.Cover（需 Referer） | 无 | 登录 + 验证码；付费 ¥200 |

**下载取链形态**
- yhdfa：productDetail.pdfPath 直链；3D/2D 走 /apiFAServer/.../model/download（AES 加密体 + Bearer token，未逆）
- jlcfa：PDF 直链；STEP 走 requestModel → getStatus → modelDownload（匿名 500）
- misumi：/api/v1/cad/download?sessionId=<GACCESSTOKENKEY>，响应给 cadenas CGI 或 mex API 两条出包路径
- mfcad：302 登录门 tuzhi/index.php?m=content&c=down&a_k={id}
- lazystones：/api/project/downloadCheck → /api/project/download 返回 OSS 签名链（401 需登录）
- 3dwhere：web-ticket → down/web?QuoteOnly=true 返回 DownUrl（401 需 jwtToken）

**结论**：标题/介绍/封面 **6/6 免登录可抓**；完整图纸下载 **3/6 免登录**（yhdfa、jlcfa 是 PDF，misumi 是目录 PDF），其余 3 站必须带自己的账号 cookie —— 代码已支持 detail(url, cookie=...) / --cookie 直接接入。

详见 docs/DETAIL.md。

