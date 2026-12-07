# 懒石网 lazystones.com 站内检索接口逆向报告

- 站点：懒石网 / lazystones.com（机械图纸、三维模型分享平台）
- 出口 IP：43.243.192.91（mihomo 专口 127.0.0.1:9906），全程 netkit 代理，leak=false
- 结论：**verified** —— 关键词检索可用，但返回的是**服务端渲染 HTML**（站点没有公开的 JSON 检索接口）
- 客户端：`code/lazystones_client.py`，`search(kw, page, size)` 直接返回结构化 list

---

## 1. 接口地址

| 项 | 值 |
|---|---|
| 图纸检索（主接口） | `GET https://www.lazystones.com/project?search={kw}&page={page}` |
| 工程师检索 | `GET https://www.lazystones.com/engineer?search={kw}` |
| 详情页（补字段） | `GET https://www.lazystones.com/project/{project_id}` |
| 响应类型 | `text/html; charset=utf-8`（SSR 结果页，40 条/页，需 HTML 解析） |
| 鉴权 | 无。匿名可用，不需要 Cookie / token / 签名 |

首页搜索框走的就是这条路：`input[name=home_search]` + 搜索按钮 →

```js
$('.home_search_button').on('click', function () {
    var home_type = $('.switch_search_value').html();   // 图纸 / 工程师
    var search_value = $('.home_search_input').val();
    if (home_type === '工程师') window.location.href = "/engineer" + '?search=' + search_value;
    else                       window.location.href = "/project"  + '?search=' + search_value;
});
```

`/search` 是 **AI 以图搜图**页面（`/api/search/image`、`getProgress`、`getResult`），
不是关键词检索，未启用。

---

## 2. 参数表

| 参数 | 必需 | 说明 |
|---|---|---|
| `search` | 是 | 关键词，中文/英文均可；空格分词由服务端处理（`螺丝 螺母` → 命中 10000） |
| `page` | 否 | 页码，从 1 开始；1 可省略。固定 40 条/页 |
| `software` | 否 | 软件筛选：SOLIDWORKS / AutoCAD / PROE / UG / CATIA / SolidEdge / Inventor / Sketchup / Parasolid / STEP / IGES |
| `drawing_type` | 否 | 图纸类型：free / original / recommend / charge / show / download |
| `category_type` | 否 | 分类：mechanical_equipment / equipment_components / transportation / construction_facilities / living_and_office / power_meter / digital_appliances / military_equipment / sports_entertainment / creative_design / dress_up / man_and_nature |
| ~~`size`~~ | — | **不存在**，传 `size=20/40/100` 一律返回 **HTTP 400** |

> 注意：page 越界（如 `椅子&page=999`）返回 **HTTP 404**，不是空列表。

---

## 3. 请求头 / 令牌 / 签名

- **无签名、无 token**。JS 里 `request.js` 定义 `commonHeader = {token: getCookie('token')}`，
  匿名时 cookie 里没有 `token`，请求头 `token: ''` 即可；检索接口甚至不走 ajax。
- `crypto.js` 里的 3DES（key/iv = `md5('123456789')`）只用于登录等业务字段，**与检索无关**。
- 必需头：普通浏览器 UA + `Referer: https://www.lazystones.com/`。仅此而已。

---

## 4. 分页与频控实测

- 分页：`page=1..N`，每页 **固定 40 条**，`page=1` 与 `page=2` 结果 **0 重叠**（已验证）。
- 总数：结果页里有一段被 HTML 注释掉的模板
  `<!--<span>关键词“螺丝”</span><span>共9184份图纸</span>-->`，
  数字仍由服务端填好，正则 `共(d+)份图纸` 即可取 total。
- **total 上限 10000**：螺丝 9184、椅子 3393、轴承座 3607、机械 10000、螺丝 螺母 10000。
- 「滚动加载更多」= `$.ajax` 取 `?search=kw&page=N+1` 的**整页 HTML**，
  再 `innerHTML` 替换 `.home-drawing-more` 容器（见内联 `loadMoreDrawings()`），并非 JSON XHR。
- 频控：约 45 次匿名请求未触发限流/验证码/封禁；但站点**慢且不稳**，单请求 0.2s~47s，
  首包偶发 ReadTimeout。客户端设 45s 超时 + 3 轮重试 + 1.2s 节流。

---

## 5. 反爬

| 层 | 实测 |
|---|---|
| CDN/WAF | 仅 `Server: nginx`，无 acw_sc__v2 / __jsluid / TDC / CF 挑战 |
| Cookie | 首页、结果页均**不下发任何 Set-Cookie** |
| 登录墙 | `/api/project/getList` 等路由存在（非 404）但匿名返回 `401 请登录后操作` |
| 图片热链 | 缩略图在 `html.lazystones.com`，可直接引用 |
| 埋点 | `api/project/deductExposure`（浏览扣曝光），可忽略 |

```
GET /api/project/getList?search=螺丝&page=1   → 401 {"code":401,"msg":"请登录后操作"}   # 路由存在，被登录中间件挡
GET /api/search/index?keyword=螺丝            → 404 {"code":404,"msg":"An error occurred"}  # 路由不存在
```

---

## 6. 可直接复制的 curl（必须带 -x 代理）

```bash
# 关键词检索第 1 页
curl -x http://127.0.0.1:9906 -sS --compressed \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  -H 'Referer: https://www.lazystones.com/' \
  'https://www.lazystones.com/project?search=%E8%9E%BA%E4%B8%9D&page=1' | grep -oE '共[0-9]+份图纸'

# 第 2 页 + 软件筛选
curl -x http://127.0.0.1:9906 -sS --compressed \
  -H 'User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36' \
  -H 'Referer: https://www.lazystones.com/' \
  'https://www.lazystones.com/project?search=%E8%9E%BA%E4%B8%9D&software=STEP&page=2'
```

Python（唯一推荐路径，走 netkit）：

```bash
cd /Users/mac/Desktop/pcb_api_recon && ./.venv/bin/python code/lazystones_client.py 螺丝
cd /Users/mac/Desktop/pcb_api_recon && ./.venv/bin/python code/lazystones_client.py 螺丝 --software STEP --page 2 --json
```

---

## 7. 字段解析（HTML 结构）

每条结果在 `#list_project_box` 内、以 `<div class="lis">` 分块：

| 字段 | 选择器/正则 |
|---|---|
| 标题 | `<h2 class="title ellipsis1">` |
| 详情 URL | `<a class="toPage" href="…/project/{id}">` |
| 缩略图 | `<img class="img" src="…">` |
| project_id | `data-project_id="(d+)"`（客户端映射为 sku） |
| 金币价 | `<div class="gold_coin">N</div>`（0=免费，映射为 price） |
| 浏览 / 收藏 / 下载 | `.eye` / `.love.collect_button` / `.down` |
| 软件+版本 | `<div class="con-t">SOLIDWORKS 2017</div>` |
| 上传时间 | `<div class="date">2020-10-11 08:10</div>` |
| 作者 | `a.vip_avatar[alt]` |

---

## 8. 样例

```
关键词: 螺丝 | 页码: 1 | total: 9184 | 本页: 40
 1. 螺丝        id=8476    金币=0    SOLIDWORKS 2012  2020-10-11 08:10
    https://www.lazystones.com/project/8476
 7. 螺丝        id=819067  金币=15   STEP             2023-11-29 10:41
    https://www.lazystones.com/project/819067
```

| 关键词 | HTTP | total | 条目 |
|---|---|---|---|
| 螺丝 | 200 | 9184 | 40 |
| 椅子（page=2） | 200 | 3393 | 40 |
| 机械 | 200 | 10000 | 40 |
| 轴承座 | 200 | 3607 | 40 |
| 螺丝 + software=STEP | 200 | 3620 | 40 |
| zzqxnonexistkeyword | 200 | 0 | 0 |

---

## 9. 坑点

1. **没有 JSON 检索接口**：`/api/project/*` 全部被登录中间件挡成 401（不存在的方法才是 404），
   想拿 JSON 必须登录，超出本次边界 → 走 SSR HTML 解析。
2. **`size` 参数有毒**：传 `size=20/40/100` 直接 HTTP 400 错误页，
   页长锁死 40；`page` 越界是 404 而非空页，客户端要按 404→空列表处理。
3. **空结果会假阳**：纯 ASCII 无结果关键词返回 total=0 / 0 条；但个别中文无结果关键词
   （实测 `zzzqqqxx不存在的关键词`）会退化成全站列表并报 total=10000，
   自动化时要再用「标题是否含关键词」二次过滤。站点慢（偶发 45s 读超时），超时和重试必须给足。


---

## 10. 详情页与下载

> 实测时间 2026-12-07，全部经 netkit 代理（站点绑定出口 43.243.192.91 / 127.0.0.1:9906）。
> 代码：`code/lazystones_client.py::detail(url_or_sku, cookie="")`，返回 `code/detailkit.py` 契约结构。

### 10.1 详情页形态

- URL：`https://www.lazystones.com/project/{project_id}`（例 `/project/8476`）
- 与检索页一样是 **PHP 服务端渲染**，无独立详情 JSON 接口；但页面里有强 Schema：
  `<script type="application/ld+json">` 的 `CreativeWork + 3DModel`，字段含
  `name / description / datePublished / image[] / encodingFormat / about(软件) / genre(类目) / author`
- 其余要素在 DOM 里：

| 要素 | 选择器 |
|---|---|
| 标题 | `h1.title`（纯图纸名，如「螺丝」）+ `span.project-info-id`（ID:8476） |
| 介绍 | `meta[name=description]` = `og:description` = ld+json `description`（≥40 字，直接可用） |
| 图集 | `#img-v .swiper-slide > a[href]`（原图）+ `<img src>`（缩略图同 URL） |
| 3D 预览 | `iframe#modeleview[data-src]`（html CDN 上的 index.html，公开可访问） |
| 文件列表 | `#templatefn` 的 `<tr><td>序号</td><td>文件名</td><td>大小</td></tr>` |
| 金币价 | `div.downFile[data-download-cost]` / `data-list-gold`（0=免费） |
| 浏览/收藏/下载 | `.eye` / `.love` / `.down.download_num` |
| 作者 | ld+json `author.name` + `a.title.toPage[href=/engineer/{uid}]` |

### 10.2 下载入口（重点）

下载按钮不是 `<a href>`，是带 data 属性的 div：

```html
<div class="down fl downFile bg-hover"
     data-project_id="8476" data-download-cost="0" data-list-gold="0">免费下载</div>
```

点击由内联 JS 处理，**先过前端登录闸**，再走两个 POST 接口换签名直链：

```js
$('.downFile').on('click', function () {
  if (checkLoginAndLogin()) {                       // ① 未登录直接弹登录框，请求都不发
    ajaxPost('api/project/downloadCheck', {project_id: project_id}, ...);
    // ② 确认弹窗里点「确认下载」→ executeProjectDownload()
    ajaxPost('api/project/download', {project_id: project_id}, function (res) {
      if (res.code === 1) downloadByUrl({url: res.data['link']});   // ③ 直链（OSS 签名）
    });
  }
});
```

可复现的调用序列（带登录 Cookie）：

```
POST https://www.lazystones.com/api/project/downloadCheck
     Content-Type: application/x-www-form-urlencoded
     project_id=8476
  -> {"code":1,"data":{"already_downloaded":0,"is_self_project":0,"free_days_left":N}}

POST https://www.lazystones.com/api/project/download
     project_id=8476
  -> {"code":1,"data":{"link":"<OSS/CDN 签名直链，短时有效>"}}
     link 形如 https://<bucket>.<oss>.aliyuncs.com/<zip>?Expires=...&Signature=...
     （前端注释明确提到 OSS 鉴权参数 Expires / Signature / response-content-disposition）
```

**匿名实测（无 Cookie）**：

| 接口 | 结果 |
|---|---|
| `POST /api/project/downloadCheck {project_id}` | 401 `{"code":401,"msg":"请登录后操作","time":...}` |
| `POST /api/project/download {project_id}` | 401 同上 |
| `GET /api/project/getFile?project_id=8476` | 401 同上（方法不存在时才 404） |
| `GET /project/download/8476` | 200，但只是 `/project` 列表页（路由兜底，非下载页） |
| `GET /project/8476/download` | 200，回落到详情页本身 |

结论：**直链只能登录后换取**，detail() 因此返回 `type="api"`、`url=null`，
并在 `note` 里写死接口序列；`requires` 由金币价决定：
`data-download-cost=0` → `login`（免费但要登录）；`>0` → `points`（登录 + 消耗 N 金币，金币不足要充值）。

带自己的 Cookie 时可直接取链（`detail(url, cookie="token=xxx")`）：

```bash
./.venv/bin/python code/lazystones_client.py --detail --cookie 'token=xxx' https://www.lazystones.com/project/8476
./.venv/bin/python code/detail.py lazystones https://www.lazystones.com/project/8476
```

拿到 link 后会再用 Range GET 探一次（`bytes=0-65535`，只取前 64KB，不整包下载），
记录 `http / content-type / content-length / content-disposition`。

> 登录态怎么来：站点登录成功后下发 `token` Cookie（前端 `commonHeader={token:getCookie('token')}`），
> 接口用 Cookie 鉴权，不需要额外签名头；把浏览器里完整的 `Cookie` 串原样传给 `cookie=` 即可。

### 10.3 封面图来源规则

优先级（`detail()` 实现顺序）：

1. `meta[property=og:image]` —— 实测就等于图集第 1 张原图，最稳；
2. `#img-v` 图集原图 `a[href]`（按页面顺序，最多 10 张）；
3. ld+json `image[]`；
4. 兜底 `detailkit.images()`（懒加载 `data-original` / `data-src` 会被还原）。

过滤：`logo / icon / qrcode / avatar / banner / sprite / loading / ad_`，且必须以图片扩展名结尾。
**注意「相关推荐」区块的图也在 HTML 里**（`bigpic/3152xx/...`、`lazy/uploads/...png`），
只按「全页 img 顺序抓」会把别人的封面混进来 —— 必须限定在 `#img-v` 容器内。

封面校验：Range GET 必须 `200/206` + `content-type: image/*`，通过才置 `verified=true`。

### 10.4 坑点（详情页特有）

1. **图片 CDN 与绑定节点不兼容**：`html.lazystones.com` 从绑定节点 n017(43.243.192.91) 访问
   常见 `SSL UNEXPECTED_EOF_WHILE_READING` / `ConnectTimeout`；换 n028(103.151.173.90)、
   n010(103.151.173.97) 则 1s 内 `206 image/jpeg`。所以图片探测要按 rotate 轮换并缓存可用节点
   （`_probe()` 里 `_IMG_ROT` 缓存），页面本身仍走绑定节点。
2. **站点极慢且抖动**：详情页单请求 7s～90s，偶发 45s 读超时，`_fetch_detail()` 用
   4 次整轮重试 + 换节点；`detail()` 默认 timeout=45，快的条目 7s，慢的要 90s。
3. **文件表混入垃圾文件**：`001.bak / 001.xdw / 螺丝.jpg` 这类也在 table 里，
   格式要按已知 CAD 扩展名白名单取（否则会把 `BAK/XDW` 当成格式）；体积用文件表求和，
   站点 meta 里的「大小 9.3M / 47.11M」是压缩包口径，两者会不一致（保留在 `extra.size_meta`）。
4. **封面 image/jpg**：偶见非标准 `image/jpg`（应为 `image/jpeg`），判定要放宽到 `image/` 前缀。
5. **下载按钮的 data 属性名**：HTML 是 `data-project_id` 下划线风格，jQuery 读的是 `data('project_id')`，
   正则要兼容 `data-project-id` 与 `data-list-gold` 两种写法。
6. **免费 ≠ 免登录**：0 金币条目仍被 `checkLoginAndLogin()` 拦截，`requires` 记 `login` 而不是 `free`。

### 10.5 实测样例（recon/lazystones_detail.json）

| 关键词 | project_id | 标题 | 格式/体积 | 下载条件 | 封面校验 |
|---|---|---|---|---|---|
| 螺丝 | 8476 | 螺丝 | SOLIDWORKS / 9.10M | login（0 金币） | 206 image/jpeg 38KB |
| 椅子 | 339811 | 椅子 | SOLIDWORKS/STEP / 6.76M | login（0 金币） | 206 image/png 64KB |
| 轴承座 | 279443 | 轴承座 | SOLIDWORKS / 833.00K | login（0 金币） | 206 image/jpg 64KB |
| 模具（drawing_type=charge） | 839575 | 模具 | Parasolid / 95.60M | points（9 金币） | 206 image/png 64KB |
