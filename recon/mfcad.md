# 沐风网 mfcad.com 站内检索接口逆向报告

> 执行时间：2026-12-07 · 出口 IP：103.151.172.31（香港，IP Transit）· 验证方式：netkit 强制代理 + whoami 自检 leak=false
> 结论：**verified** —— 关键词检索可稳定复现，真实数据（13083 条命中），代码见 `code/mfcad_client.py`

## 0. 一句话结论

`GET https://m.mfcad.com/search/?keyword={kw}&page={page}` 返回服务端渲染 HTML，每次 40 条，页面内 `<input id="total">` 给出命中总数；**无签名、无 token、无需登录**。
桌面搜索链路（`my.mfcad.com/Tuzhi/Sou/index` → `e.mfcad.com/tuzhi/search`）被 Cloudflare 按出口 IP 全站 403，在本任务绑定的 IP 下不可用，故走移动站。

## 1. 站点指纹 / 基础设施

| 项 | 实测值 |
|---|---|
| 首页 | `https://www.mfcad.com/` → 200，1,068,985 字节，`Server: nginx` |
| 标题 | 沐风网-图纸下载_免费图纸大全、设计模型素材及教程 |
| 风控 cookie | `acw_tc=731dbad9...;path=/;HttpOnly;Max-Age=1800`（阿里云盾，普通埋点非挑战） |
| 挑战特征 | 无 `acw_sc__v2`、无 `__jsluid`/`jsl_clearance`、无腾讯 TDC、无 `__cf_bm` |
| CMS | phpcms（`/tuzhi/index.php?m=content&c=xlist`、`/tuzhi/phpcms`、`/tuzhi/api` 均在 robots） |
| 站点编码 | 桌面/phpcms 面 **GBK**；移动站 **UTF-8**；独立静态域 `static.mfcad.com`、图片域 `images.mfcad.com` |
| 子域 | `www` / `m`(移动) / `my`(会员+旧搜索) / `e`(新搜索前端，CF) / `ck` / `op` / `zb` / `static` / `images` |

## 2. 首页搜索入口的追踪结果（走过的弯路）

首页唯一表单：

```html
<form data-action="search" target="_blank" id="mf_sc_form" method="get"
      action="https://my.mfcad.com/Tuzhi/Sou/index">
  <input type="text" name="keyword" id="searchtext" class="searchinp J_Suggest_input"
         placeholder="请输入关键词搜索" maxlength="128">
</form>
```

链路实测：

| 跳转 | 结果 |
|---|---|
| `GET https://my.mfcad.com/Tuzhi/Sou/index?keyword=螺丝` | 302 → `https://e.mfcad.com/tuzhi/search?keyword=螺丝` |
| `GET https://my.mfcad.com/Tuzhi/Search/index?keyword=螺丝` | 同样 302 → e.mfcad.com（另有 `/Tuzhi/Searchs/index` 变体） |
| `GET https://e.mfcad.com/tuzhi/search?...` | **403 Cloudflare**（553 字节，`cf-ray: a663765a...-HKG`） |
| `GET https://e.mfcad.com/`（根路径） | **403 Cloudflare** → 整 host 按 IP 封，不是路径级规则 |
| 加 `Referer` / `X-Requested-With` / 改 `Accept` / 开 HTTP/2 | 仍 403 |
| `GET https://e.mfcad.com/api/autocomplete`（桌面联想 API） | 同域，403 |

即：**桌面搜索整条链路不可用**。出口 IP 已绑定（103.151.172.31），不能换节点绕过，因此转移动站。

## 3. 可用检索接口（主方案）

### 3.1 接口定义

```
GET https://m.mfcad.com/search/?keyword={kw}&page={page}
```

| 参数 | 必填 | 说明 |
|---|---|---|
| `keyword` | 是 | UTF-8 关键词，URL-encode；支持中文，空格分隔多词 |
| `page` | 否 | 页码，1-based，默认 1；上限 = ceil(total/40) |
| `size` / `json` / `format` | 否 | **无效**，服务端忽略，恒返回 40 条 HTML |

### 3.2 必需请求头

```
Referer: https://m.mfcad.com/
User-Agent: Mozilla/5.0 ... Chrome/131.0.0.0 Safari/537.36   # netkit 内置，保持默认
Accept: text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8
```

无需 Cookie、无需登录、无需任何签名头。

### 3.3 响应结构（HTML，非 JSON）

总计与页码藏在两个 hidden input 里：

```html
<input type="hidden" value="1" id="page">
<input type="hidden" value="13083" id="total">
```

每条结果是 `<li class="mui-table-view-cell mui-media">`：

```html
<li class="mui-table-view-cell mui-media">
  <a href="https://m.mfcad.com/tuzhi/show_589827.html">
    <img src="//images.mfcad.com/tuzhi/thumb/2019/04/20/1555772290392.jpg@!thumb-w285">
    <div class="mui-media-body">
      <div class="tuzhititle">锁<font color="red">螺丝</font>拧<font color="red">螺丝</font></div>
      <div class="titcom mui-clearfix">
        <span class="tit-span">Solidworks2014</span>
        <span class="tit-span">原创图纸</span>
      </div>
      <div class="mui-ellipsis mt1">#  <span class="colmfb">15个/沐风币</span></div>
    </div>
  </a>
</li>
```

字段归一化映射（客户端已实现）：

| 输出字段 | 来源 | 示例 |
|---|---|---|
| `title` | `.tuzhititle`，去 `<font>` 高亮标签 | 锁螺丝拧螺丝 |
| `sku` | `href` 中 `show_(\d+)\.html` 的 id | 589827 |
| `url` | `href`，补全 https | https://m.mfcad.com/tuzhi/show_589827.html |
| `image` | `img[src]`，`//` 补 `https:` | ...thumb-w285 |
| `price` / `price_raw` / `currency` | `.colmfb` 文本，取数字 | 15 / "15个/沐风币" / 沐风币 |
| `software` | 第一个 `.tit-span` | Solidworks2014 / UG NX10.0 / ProE4.0 |
| `tags` | 其余 `.tit-span` | ["原创图纸"] |

> 站点没有「价格/SKU」概念，用 沐风币 数当 price、`show_{id}` 当 sku；`0个/沐风币` 表示免费但同样存在该字段。

## 4. 分页与频控实测

| 测试 | 结果 |
|---|---|
| `page=1` vs `page=2`（螺丝） | `#page` 变 2，首条由「锁螺丝拧螺丝」变「锁螺丝组件」，total 不变 13083 → 真分页 |
| 每页条数 | 恒 **40 条**（`size=100` 仍 40） |
| 总页数 | ceil(13083/40) = 328 |
| `page=400` | 200，0 条，页面无 `#total`（超界静默空列表，不报错） |
| 无结果关键词 `zzqqxxvvt` | 200，`#total=0`，`#page=1`，0 条目 |
| 频控 | 1.05s 间隔连续 ~60 次请求，全部 200，无 429 / 无验证码 / 无封 IP |
| 建议 | 1.05s 节流 + 3 次退避重试（客户端已内置） |

## 5. 反爬与坑点

1. **桌面搜索线不可用**：`e.mfcad.com` 整 host Cloudflare 403（根路径亦 403），`my.mfcad.com` 全部搜索入口 302 过去。绑定 IP 下无解，只能走 `m.mfcad.com`。
2. **没有 JSON 检索接口**：`json=1`、`format=json`、`/search/ajax`、`/search/index` 均返回 HTML 或 404；只有热词榜是 JSON（见 §6）。
3. **`static.mfcad.com` 会抽风**：拉取 JS（`msou.js`）时反复 `SSL: UNEXPECTED_EOF_WHILE_READING`，重试可恢复；静态资源缺失不影响 HTML 检索。
4. **编码差异**：phpcms 面（`www.mfcad.com/tuzhi/index.php`）是 GBK，往那里传关键词必须 GBK 编码；移动站是 UTF-8，按 UTF-8 传即可。
5. **标题含命中高亮**：`<font color="red">` 包裹关键词，解析必须 strip 标签，否则 title 变脏。

## 6. 可直接复制的 curl 示例（必须带代理）

```bash
# 主检索：关键词 螺丝，第 1 页
curl -s -x http://127.0.0.1:9902 \
  -H "Referer: https://m.mfcad.com/" \
  -H "User-Agent: Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36" \
  "https://m.mfcad.com/search/?keyword=%E8%9E%BA%E4%B8%9D&page=1" \
  | grep -oE "show_[0-9]+\.html|id=\"total\" value=\"[0-9]+\"" | head

# 第 2 页
curl -s -x http://127.0.0.1:9902 -H "Referer: https://m.mfcad.com/" \
  "https://m.mfcad.com/search/?keyword=%E8%9E%BA%E4%B8%9D&page=2"

# 辅助：热词榜 JSON（裸调，不能带任何参数，否则退化成 10 条空记录）
curl -s -x http://127.0.0.1:9902 \
  -H "Referer: https://www.mfcad.com/" -H "X-Requested-With: XMLHttpRequest" \
  "https://www.mfcad.com/tuzhi/index.php?m=search&c=index&a=key_rank"
```

热词榜返回样例（872 字节）：

```json
{"message":[{"id":"18233","keyword":"AB胶混合出胶机","num":"255554份图纸"},
            {"id":"18432","keyword":"倒L六辊压延","num":"55672份图纸"}, ...]}
```

## 7. 客户端用法

```bash
cd /Users/mac/Desktop/pcb_api_recon
./.venv/bin/python code/mfcad_client.py 螺丝        # 打印 total + 40 条
./.venv/bin/python code/mfcad_client.py 螺丝 3      # 第 3 页
```

```python
from mfcad_client import search, search_full, key_rank
items = search("螺丝", page=1, size=20)      # -> list[dict]，归一化字段
data  = search_full("模具", page=1)           # -> {keyword,page,total,per_page,items,url}
hot   = key_rank()                            # -> 热词榜 JSON
```

## 8. 真实样例（本轮实测）

| 关键词 | HTTP | total | 本页条数 | 首条 |
|---|---|---|---|---|
| 螺丝 | 200 | **13083** | 40 | sku=589827「锁螺丝拧螺丝」15个/沐风币 Solidworks2014 |
| 模具 | 200 | **76520** | 40 | 「注塑模具」 |
| 齿轮 | 200 | **42136** | 40 | 「齿轮盒齿轮结构」 |
| zzqqxxvvt | 200 | 0 | 0 | 无结果 |

## 9. 出口 IP 自检

```
开工 whoami("mfcad") -> {"ip": "103.151.172.31", "geo": "Hong Kong/Yau Tsim Mong District/Mong Kok/IP Transit", "leak": false}
收工 whoami("mfcad") -> {"ip": "103.151.172.31", "geo": "Hong Kong/Yau Tsim Mong District/Mong Kok/IP Transit", "leak": false}
```
全程经 127.0.0.1:9902 mihomo 出口，无直连，无本机 IP 泄漏。

## 10. 边界说明

仅做检索与详情页字段抽取：未登录付费账号、未下载任何图纸/模型文件（仅对封面图/下载入口做 Range ≤64KB 探测）、未写站方数据。检索页与详情页本身即为公开页面。

## 11. 详情页与下载（2026-12-07 追加，task-10）

**结论：标题 / 介绍 / 封面 / 预览图 / 附件清单 / 作者·时间·浏览·价格 均可免登录拿；下载直链拿不到 —— 全站下载一律要求登录，并按图纸扣沐风币。** 代码：code/mfcad_client.py 的 detail(url_or_sku)。

### 11.1 详情页入口

| 入口 | URL | 实测 |
|---|---|---|
| 移动详情（主源） | GET https://m.mfcad.com/tuzhi/show_{id}.html | 200，UTF-8，服务端渲染，约 64KB |
| 桌面详情 | GET https://www.mfcad.com/tuzhi/{分类slug}/{id}.html | 200，GBK，约 98KB |
| 桌面详情（错误写法） | https://www.mfcad.com/tuzhi/show_{id}.html | 404（该路径必须带分类 slug） |

分类 slug 两种取法：

1. 手机页「图纸分类」链接 → https://m.mfcad.com/tuzhi/luosiji/ ⇒ www.mfcad.com/tuzhi/luosiji/589827.html
2. 更准（支持多级分类，如 solidworks/1291）：下载入口 302 的 Location 里 refer= 解码，即桌面详情页绝对 URL。

### 11.2 字段抽取位置（移动页，UTF-8）

| 字段 | 选择器 / 正则 | 样例 |
|---|---|---|
| title | h1.title（需剥掉内嵌 span.tit-span） | 锁螺丝拧螺丝 |
| intro | meta[name=description]（缺失回退 div.desc / div.jianjie） | 一款电动锁螺丝拧螺丝结构设计… |
| cover | og:image 不存在 → 取 swiper 首图 | images.mfcad.com/tuzhi/2019/04/20/1555770195923.jpg@!water.jpg |
| images | div.swiper-slide img.img，按页面顺序去重 | 5 张（#imagenum 给张数） |
| size | 参数区「文件大小」 | 3.33MB |
| date | 「发布时间」 | 2019-04-25 17:22 |
| software | 「软件分类」内的 a 文本 | Solidworks / Solidworks2014 |
| formats | 附件 data-ext 聚合（回退「图纸格式」） | sldasm、sldprt、step、x_t |
| price | input#readpoint 或「所需积分」 | 15（沐风币） |
| filecount | 图纸附件: 54 或 data-name 计数 | 54 |
| author / views | a.username / 已被浏览：N次，收藏M次 | yw705 / 8225 / 30 |
| annex | data-name + data-size + data-ext（HTML 已全量渲染） | 54 条，不必再调接口 |

### 11.3 下载入口（重点）

桌面下载门（规范入口）：

    GET https://www.mfcad.com/tuzhi/index.php?m=content&c=down&a_k={id}
      → 匿名：302 Location: https://ck.mfcad.com/Mem/Login/index?class=1&refer=<桌面详情页>
      → 带登录 cookie：302 → 文件服务器直链（Content-Disposition 给文件名）

移动端两条等价入口：

    GET https://ck.mfcad.com/tuzhi/downhigh/download/?a_k={id}        # 大文件 / 高权重
    GET https://ck.mfcad.com/tuzhi/Down/mobileDown?tuid={id}&device_type=mobile&openid=&type=2&callback=cb
        # JSONP（jQuery jsonp=callback）；匿名 302 登录，302 响应体 {"status":-5,"msg":"缺少参数2"}

免登录元数据接口（无文件 URL，只有文件名/大小/扩展）：

    GET https://m.mfcad.com/mannexJson?tuid={id}
      → {"status":10000,"data":[{"name":"14011501u02p01.sldprt","file_size":"54KB","ext":".sldprt","filepath":"锁螺丝拧螺丝\\...","png":"//3dimages.mfcad.com/..."}]}
    GET https://m.mfcad.com/getuserfortuzhi?tuid={id}
      → 匿名 {"status":20000,"msg":"成功","data":[]}   # 只有登录后才返回 isdown/point/bind_status

所需条件（页面隐藏域 + cli-detail.js 判定链）：

1. #userid < 1 → 先登录（ck.mfcad.com/Mem/Login/index?class=1），免费图纸也要登录；
2. #point < #readpoint 且 readpoint > 0 → 余额不足，跳 my.mfcad.com/Home/Mobilepay/index；
3. #bind_status == 1 才允许下载（需绑手机号；微信未绑定时提示「请先在电脑端绑定微信」）；
4. #tuzhi_type == 1 → 走 downhigh/download/?a_k={id}；否则走 Down/mobileDown JSONP。

所以 requires：price > 0 → points（登录 + 扣币），price == 0 → login。

带 cookie 调用方式（将来有账号时）：

    with client("mfcad") as c:                     # netkit：已强制 IPv4 + 代理 9902
        r = c.get("https://www.mfcad.com/tuzhi/index.php?m=content&c=down&a_k=589827",
                  headers={"Cookie": "登录态（ck.mfcad.com 域的 PHPSESSID/会员 cookie）",
                           "Referer": "https://www.mfcad.com/tuzhi/luosiji/589827.html"},
                  follow_redirects=False)          # 302 的 Location 即文件直链

### 11.4 封面图规则

- og:image 没有（页面无 <meta property="og:image">），封面 = 首张预览图。
- 图片走 images.mfcad.com（OSS 私有）：后缀 @!water 必须保留。
  - ...1555770195923.jpg@!water → 206 image/jpeg 46188B
  - ...1555770195923.jpg（裸 URL）→ 403 application/xml（AccessDenied）
- 需排除：@!thumb-w285（相关推荐位）、@!thumb-h（缩略图条）、static.mfcad.com（logo/blank.gif/成功图）、avatar.mfcad.com。
- 懒加载：推荐位用 data-echo，预览图直接 src，无需还原。

### 11.5 坑点

1. www.mfcad.com/tuzhi/show_{id}.html 是 404 —— 桌面详情必须 /{分类slug}/{id}.html，id 与移动站同一套。
2. 桌面页 GBK、移动页 UTF-8，混用会乱码（本次只用移动页）。
3. 下载入口对匿名一律 302 到登录页，不存在「免费直链」；isdown=1（本次免费）也只对已登录用户生效。
4. getuserfortuzhi 匿名返回 data: []，别当成「用户不存在」。
5. mannexJson 不含任何下载 URL，仅附件元数据；附件清单在详情页 HTML 里已全量渲染，可直接正则解析，省一次请求。
6. static.mfcad.com / images.mfcad.com 偶发 SSL EOF，探测需重试（_probe_img 内重试 3 次）。
7. 站点节流 ≥1s；本次全程 1.05–1.1s 间隔，无 429。
8. 移动页 swiper 预览图**顺序按请求随机**（同一个 id 连续 3 次请求，首图分别是 ...155772、...595936、...542737），
   封面/首图不稳定属正常现象，不要求跨请求一致；取任一 swiper 图都有效（均 206 + image/*）。

### 11.6 三条实测样例（见 recon/mfcad_detail.json）

| 关键词 | sku | title | 封面 | download（type/format/size/requires） | 匿名探测 |
|---|---|---|---|---|---|
| 螺丝 | 589827 | 锁螺丝拧螺丝 | 1555770195923.jpg@!water.jpg | page / SOLIDWORKS·STEP·PARASOLID / 3.33MB / points | 302 → 登录，15 沐风币 |
| 模具 | 291846 | 注塑模具 | 1488548542737.JPG@!water.jpg（swiper 首图，同 id 三次请求首图不同） | page / PARASOLID / 21.1 MB / points | 302 → 登录，20 沐风币 |
| 齿轮 | 644008 | 齿轮盒齿轮结构 | 1565661758234.png@!water.png | page / SOLIDWORKS·STEP / 1.38MB / points | 302 → 登录，65 沐风币 |

三条 cover 均 head_probe 206 + image/*；三条 verified: true。

### 11.7 用法

    ./.venv/bin/python code/detail.py mfcad https://m.mfcad.com/tuzhi/show_589827.html
    ./.venv/bin/python code/detail.py mfcad 589827
    ./.venv/bin/python code/mfcad_client.py --detail 589827

    import sys; sys.path.insert(0, "code")
    from mfcad_client import detail
    d = detail("589827")     # 或 show_589827.html / 桌面详情 URL
    d["title"], d["intro"], d["cover"], d["download"]

