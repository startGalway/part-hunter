# 详情页四要素：标题 / 介绍 / 封面图 / 下载链接

> 目标：检索结果点进去以后，把「标题、介绍、封面图、完整图纸下载链接」都抓到手。
> 结论：**标题 / 介绍 / 封面 6 站全都能抓（免登录）；完整图纸下载只有 3 站免登录可直取，另 3 站必须登录**。

---

## 0. 总矩阵

| 站点 | 标题 | 介绍 | 封面图 | 下载（匿名） | 下载所需条件 | 下载形态 |
|---|---|---|---|---|---|---|
| 怡合达 yhdfa | ✅ | ✅ | ✅ | ✅ **PDF 图纸直链** 1.0~2.2MB | 免登录 | direct |
| 嘉立创FA jlcfa | ✅ | ✅ | ✅ | ✅ **PDF 图档直链** 227KB~4.5MB | 免登录 | direct |
| 米思米 misumi | ✅ | ✅ | ✅ | ⚠️ **目录 PDF**（部分系列） | CAD(DWG/STEP) 需登录 | api |
| 沐风网 mfcad | ✅ | ✅ | ✅ | ❌ 匿名一律 302 登录 | 登录 + 沐风币(15/20/65) | page→直链 |
| 懒石网 lazystones | ✅ | ✅ | ✅ | ❌ 0 金币也要登录 | 登录（金币件需积分） | api |
| 迪威 3dwhere | ✅ | ✅ | ✅ | ❌ 免费但需登录 | 登录 + 腾讯验证码；付费件 ¥200 | api |

一句话：**「检索 → 详情 → 下载」全自动流水线，yhdfa / jlcfa 现在就能跑通；misumi 能跑目录 PDF；mfcad / lazystones / 3dwhere 需要你自己的账号 cookie（代码已支持传入）。**

---

## 1. 用法

    cd /Users/mac/Desktop/pcb_api_recon

    # 单条
    ./.venv/bin/python code/detail.py yhdfa C01C35_1
    ./.venv/bin/python code/detail.py jlcfa https://www.jlcfa.com/serial/2061015885654.html
    ./.venv/bin/python code/detail.py 3dwhere https://www.3dwhere.com/models/b1onbt0a0c5ht55s

    # 检索 + 详情一条龙（出 CSV，含 intro/cover/download_* 列）
    ./.venv/bin/python code/batch.py 螺丝 --all --detail --detail-limit 5

    # 只补详情层
    ./.venv/bin/python code/detail.py --from data/results.jsonl --limit 20 --out data/details.jsonl

    # 带自己的登录态（需要下载件的站点）
    ./.venv/bin/python code/<site>_client.py --detail --cookie 'token=xxx' <url>

统一返回（detailkit.pack）：

    {"site","sku","url","title","intro","cover","images":[...],
     "download":{"url","type":"direct|page|api|none","format","size",
                 "requires":"free|login|points|pay","note"},
     "extra":{...},"fetched_at"}

---

## 2. 各站取法（实测）

### 2.1 怡合达 yhdfa — PDF 免登录直取

- 标题：详情页 `__NUXT__.data[0].fa.productDetail.goodsName`
- 介绍：站点给所有商品的 meta description 是同一段通用文案，直接用等于没介绍 → 改成「商品名+分类+品牌+货号+参数+图纸说明」拼装，实测 105~121 字
- 封面：`imageResponseList[]`（`bigImagePath > fileUrl > smallImagePath`），页面 `<img>` 里混着 base64 图标/二维码，不能直接取；已 Range 校验 206 + image/jpeg
- **下载**：`productDetail.pdfPath` → `https://image.yhdfa.com/Image/Goods/<hash>.pdf`
  实测 206 / application/pdf / 2.2MB、1.4MB、1.0MB（3 个不同 SKU），CDN 不需要 WAF cookie
- 3D/2D 需登录：`POST /apiFAServer/faProductCenter/product/center/v3/0/model/download`，body 加密 `{"data":"<密文>"}` + `SOURCE:PC` + `Authorization: Bearer <token>` + `nonce/timestamp/signature`；匿名 `rt_code:100001 认证失败`。加密函数 `new qt(pr,pu)`（密钥 `PU_KEY` 在 `a46a2df.js`）未复现

### 2.2 嘉立创FA jlcfa — PDF 免登录直取

- 标题：SSR flight 的 `serialName`；介绍：meta description 90~106 字；封面：og:image + `!style_1212`
- **下载**：`http://static.jlcfa.com/{pdfPublicReadPath}` → 实测 206 / application/pdf / 227.4KB（ELSV）、4.5MB（SC 气缸）
- 注意：**图片原图直链 403，必须带 `!style_*` 后缀**；静态资源走 http（该代理节点到 static 的 443 握手超时）
- STEP 三步接口（需登录）：`POST /api/faMall/threed/requestModel` → `GET /api/faMall/threed/getStatus?requestKey=` → `GET /api/faMall/threed/modelDownload?requestKey=&fileType=step`（匿名 500，前端 `if(!isLogin)` 拦截）

### 2.3 米思米 misumi — 目录 PDF 免登录，CAD 需会员

- 标题/介绍/封面走 `apihosts.misumi.com.cn` + `series/search?field=@detail`（`productImageList[]`），**免登录**
- **免登录可下**：目录 PDF（`https://www.misumi.com.cn/pdf/fa/2018/p1861.pdf`，206 / application/pdf / 2.7MB，部分系列才有）
- CAD 下载（需登录）：`GET https://api.cn.misumi.com.cn/api/v1/cad/download?seriesCode=&partNumber=&cadId=&sessionId=<GACCESSTOKENKEY>&applicationId=...`
  无 sessionId → `{status:400,API000100}`；无效 → `{status:403,API000208}`。`cadId` 由 `partNumber/search` 的 `cadIdList` 取；响应 `dynamic3DCadList[].parameterMap` 给 `cgi2dviewUrl/web2cadUrl/mexUrl`，`cadSiteType=1` 走 cadenas CGI 出 ZIP，`=2` 走 `POST https://mex.misumi.com.cn/sinus/api/v1/cad/download` → `{path:直链}`

### 2.4 沐风网 mfcad — 入口能拿，直链要登录 + 币

- 标题 `h1.title`，介绍 meta description，封面 swiper 首图（**`@!water` 后缀必须保留**，裸 `.jpg` 会 403 OSS 私有）
- **下载门**：`GET https://www.mfcad.com/tuzhi/index.php?m=content&c=down&a_k={id}` → 匿名 **302** 到 `ck.mfcad.com/Mem/Login/index`（Location 顺手暴露桌面详情页真实 URL）
  移动等价：`ck.mfcad.com/tuzhi/Down/mobileDown?tuid={id}&device_type=mobile&type=2&callback=cb`（匿名 `{"status":-5}`）
- 免登录元数据：`m.mfcad.com/mannexJson?tuid={id}` → `name/file_size/ext`（**没有文件 URL**）
- 判定链（`cli-detail.js`）：`#userid<1`→登录；`#point<#readpoint`→充值；`#bind_status==1` 才可下。样例 15/20/65 沐风币
- 带 cookie 后请求该 302 入口，`Location` 即文件服务器直链（`Content-Disposition` 带文件名）

### 2.5 懒石网 lazystones — 0 金币也要登录

- 标题 `h1.title`，介绍 meta description（78~89 字），封面 og:image → `#img-v` 图集 → ld+json（必须限定在 `#img-v` 容器内，否则混进「相关推荐」图）
- **下载**：按钮 `<div class="down downFile" data-project_id=... data-download-cost="0">免费下载</div>`，点击先 `checkLoginAndLogin()`
  取链：`POST /api/project/downloadCheck {project_id}` → `POST /api/project/download {project_id}` → `{"code":1,"data":{"link":"<OSS 签名直链>"}}`；匿名两接口都 **401 `{"code":401,"msg":"请登录后操作"}`**
- 金币件（如 839575，9 金币）→ `requires=points`

### 2.6 迪威 3dwhere — 免费也要登录，付费 ¥200

- 标题/介绍/封面免登录（**封面必须带 `Referer: https://www.3dwhere.com/`，否则 nginx 403**）；封面选 `model.Cover > CoverSmall > imglist[0]`，图片 = `FileServer + imgurl`
- **下载序列**（需 `jwtToken`）：
  1. `POST https://api.3dwhere.com/studio/model/down/web-ticket` body `{"FileCode":sku}` → `{"Ticket"}`（匿名 401 空体）
  2. `GET https://api.3dwhere.com/studio/model/down/web?FileCode=sku&QuoteOnly=true`（`Authorization: Bearer <jwtToken>` + `X-Download-Ticket: <Ticket>`）→ `{"DownUrl":"https://d1.3dwhere.com/...","PaymentRequired","Points","DownloadCaptchaRequired","CaptchaAppId","Msg"}`
  `DownUrl="-1"` = 配额用尽；`DownType=2` 免费需登录 + 腾讯验证码；`DownType=3/Price>0` 付费（样例 ¥200 / VIP ¥180）
- 免登录能拿的：文件清单 `api/json/model?fcode=..&v=e`（文件名+字节数）、老模型 `api.ashx/json/zip?fcode=..`

---

## 3. 想下 3D/CAD？把登录态接进来

代码已留好入口，不用改逻辑，只传 cookie：

| 站点 | 传什么 | 怎么用 |
|---|---|---|
| yhdfa | `acw_tc/acw_sc__v2`（过 WAF）+ 业务 OAuth token | `detail(url)` 已自动过 WAF；3D 需 token，见 `extra.model3d` |
| jlcfa | 登录 session + `secretkey` + `X-XSRF-TOKEN` | `detail(url, cookie="JSESSIONID=...")` |
| misumi | `GACCESSTOKENKEY`（cookie 与 query 的 `sessionId` 必须同值） | `detail(url, cookie="GACCESSTOKENKEY=...")` |
| mfcad | `ck.mfcad.com` 登录态 | `detail(url, cookie="...")`，302 的 Location 即直链 |
| lazystones | `token` cookie | `detail(url, cookie="token=...")` → `data.link` |
| 3dwhere | `jwtToken` cookie | `detail(url, cookie="jwtToken=eyJ...")` → 跑完 ticket + down 两步 |

> 没有账号时的边界：能拿到「下载入口 / 接口形态 / 需要什么权限或多少钱」，拿不到真实文件直链。每条记录的 `download.requires` + `download.note` 都写明了。

---

## 4. 落盘与验收

- 每站 3~4 条真实样本：`recon/<site>_detail.json`（含 `verified`）
- 人读结论：`recon/<site>.md` 末尾「详情页与下载」小节
- 端到端演示：`data/e2e.csv`（6 站 × 「螺丝」× 每站 2 条详情，含 intro/cover/download_* 列）

---

## 5. 已知坑

1. **封面必须是站点要的那一套**：mfcad 的 `@!water`、jlcfa 的 `!style_1212` 后缀不能删，删了 403/失真；3dwhere 不带 Referer 一律 403
2. **介绍别用通用 meta**：yhdfa 所有商品同一段 meta description，直接用等于没介绍，已改成结构化拼装
3. **HTML 顺序不可靠**：mfcad 的 swiper 每次请求首图随机，同一 id 三次可能不同 → 封面不要做唯一键
4. **下载直链有时效**：lazystones 是 OSS 签名链（约 15 分钟）、yhdfa 技术图档签名 URL 也会过期 → 拿到就存，别缓存 URL 过夜
5. **慢站**：lazystones 单页 7~90s，需 4 轮重试；详情层建议单独队列 + 失败重排
