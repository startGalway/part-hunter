# 怡合达 3D 模型下载链路（实测记录）

> 结论先说：**3D 模型不是 yhdfa 自己的 API 发文件，而是嵌入 CADENAS PARTcommunity 的 JSF 应用；
> 点「下载」会被站点强制跳「账户验证」闸门。** 技术上已经走到闸门前，剩下的是凭据问题，不是接口问题。

## 一、完整链路（浏览器实测，逐跳可复现）

    ① 产品页  https://www.yhdfa.com/products/C01C10_1
    ② 选型    逐个 el-select 选参数  →  生成型号 TAL09-M2-L3
    ③ 3D tab  .btnBox div「3D模型」由 disableBtn 变为可点（未选型时是灰的）
    ④ 内嵌    iframe → https://yiheda-embedded.partcommunity.com/3d-cad-models
                        ?catalog=yiheda&part=TAL09-M2-L3&LanguageIso=zh
                        &hidePortlets=navigation&hidePortlets=generation&...
                        ↑ hidePortlets=generation：yhdfa 把 CADENAS 自带的下载 portlet 隐藏了
    ⑤ 下载    点「下载CAD模型」→ 302 到
              https://www.yhdfa.com/member/verifyAccount?redirectTo=...partcommunity...%3Fcwid%3Dlast
    ⑥ 闸门    「3D模型下载 / 请验证怡合达电商平台账户进行3D模型下载」
              两种方式：账号验证（密码） / 短信验证（手机 191****7278）
    ⑦ 放行    验证通过后 redirectTo 回 partcommunity（cwid 由 last 变有效），
              CADENAS 生成并下发 STEP/IGES 文件

## 二、partcommunity 侧是什么

- 域名：`yiheda-embedded.partcommunity.com`（CADENAS 嵌入式门户，PortalKey=3291）
- 技术栈：**JSF / Jakarta Faces**，不是 REST
  - 表单 POST `index.xhtml`
  - 必需隐藏域：`jakarta.faces.ViewState`（实测 `N2FmMzkyYjdkYjFlNTAyYTAwMDAwMDA0`）、`_csrf`、`cwid`（实测 `7809`）
  - 下载按钮是 JSF 组件：`name="BC03:j_id_5x_3_9_h_v_4_3_4_5_b_2_2_2"`
- 结论：**不存在"一个 URL 直接下 STEP"的 REST 接口**，必须维护 JSF 会话（ViewState + 有效 cwid）。

## 三、已经做到哪一步（可复现）

`code/yhdfa_3d.py` 全自动跑完 ①②③④：

    $ ./.venv/bin/python code/yhdfa_3d.py C01C10_1
    选型 1: open 6 -> pick:TAL09
    选型 6: open 2 -> pick:2
    选型 8: open 1 -> pick:3
    3D模型 tab: clicked
    partcommunity URL: ...?catalog=yiheda&part=TAL09-M2-L3&...
    catalog: ['yiheda'] | part: ['TAL09-M2-L3']

即 **任意 SKU → 自动选型 → 拿到 partcommunity 零件页地址**，这一步不需要任何验证。
加 `--click-download` 会继续点下载并打印落到验证页的 URL（=闸门位置）。

## 四、最后一步缺什么

闸门两种方式，都需要账户持有人完成一次：

- 账号验证：需要登录密码
- 短信验证：需要手机（本人账号）的验证码

验证通过后（对当前浏览器会话生效，cwid 变有效）：
1. partcommunity 的 JSF 会话带上有效 cwid；
2. 下载按钮的 JSF POST 才会返回文件流，而不是 302 回验证页；
3. 我可以用同一个 JS 桥 hook 住这次下载，把 STEP 的最终 URL / 文件流截下来，
   抽象成 `step_url(part_number) -> url`，实现"给型号出 STEP 直链"。

## 五、另一条不用验证的路线

怡合达 **2D 技术图纸 PDF 是免登录直链**，已跑通：

    详情页 productDetail.pdfPath → https://image.yhdfa.com/Image/Goods/<hash>.pdf
    实测 206 / application/pdf / 1.0~2.2MB

只需要"图纸"不需要"三维"的话，这条路立刻可用，见 `recon/yhdfa_detail.json`。

## 六、相关文件

| 文件 | 作用 |
|---|---|
| `code/yhdfa_3d.py` | 自动选型 + 抓 partcommunity 零件页地址（已验证） |
| `code/edge_applejs.py` | 在已登录 Edge 里执行 JS（本链路所有探测都靠它） |
| `recon/yhdfa_detail.json` | PDF 直链、封面、3D 接口结论（含加密/签名说明） |
