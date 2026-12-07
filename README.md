# part-hunter — 工业件 / 3D 模型跨站检索

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
![Python](https://img.shields.io/badge/python-3.9%2B-blue)
![Platform](https://img.shields.io/badge/platform-macOS%20%7C%20Linux-lightgrey)

一句话需求 → 6 个站点检索（怡合达 / 嘉立创FA / 米思米 / 沐风网 / 懒石网 / 迪威）→ 读标题、简介、封面图 → 打分排序 → **Excel（封面图直接内嵌）** 给你人工筛。

覆盖站点：怡合达 yhdfa、嘉立创FA jlcfa、米思米 misumi、沐风网 mfcad、懒石网 lazystones、迪威 3dwhere。

## 效果预览

真实跑批产物（关键词「M3 内六角螺丝 3D模型」，6 站 × 每站数条）：

![Excel 报表：封面图内嵌、详情与下载直链可点、按相关度排序](docs/images/demo-xlsx.png)

- **封面图直接嵌在单元格里**，不用点开链接就能判断是不是你要的件
- 详情页 / 下载直链是真超链接，点一下直接跳
- 「下载门槛」列标明 `free` / `login` / `points`，一眼看出哪些能直接下
- 表头冻结 + 自动筛选，按站点或门槛一筛就干净了

## 快速开始

~~~bash
cd part-hunter
bash install.sh                     # 建 venv + 装依赖 + 自检
./.venv/bin/python code/hunt.py --query "找 M3 内六角螺丝的 SolidWorks 模型"
~~~

产物在 `data/hunt/<时间戳>/`：

| 文件 | 内容 |
|---|---|
| `results.xlsx` | **主交付**：封面图直接嵌在「封面」列，详情/下载直链可点，带筛选 |
| `results.csv` | 纯数据（CSV 不能嵌图，封面列只给 URL） |
| `results.jsonl` | 全量结构 |
| `images/ `、`thumbs/` | 封面原图 / Excel 缩略图 |

## 常用命令

~~~bash
# 指定站点、每站条数
./.venv/bin/python code/hunt.py --query "联轴器图纸" --sites misumi,jlcfa --per-site 3

# 只重出报表（不重抓）
./.venv/bin/python code/hunt.py --rebuild data/hunt/demo-6site

# 单站调试
./.venv/bin/python code/search.py misumi 螺丝 --size 5
./.venv/bin/python code/detail.py 3dwhere https://www.3dwhere.com/models/xxxx
~~~

## 网络：默认直连

**默认不走代理**，能访问这 6 个站即可。自检：

~~~bash
./.venv/bin/python code/search.py --whoami misumi     # mode: direct
~~~

需要「每站绑独立出口 IP」时（可选）：

~~~bash
python proxy/setup_proxy.py        # 从本机 Clash 订阅生成配置（需要你自己的订阅）
bash code/start_proxy.sh
export PART_HUNTER_PROXY=1         # 之后所有请求走代理
~~~

> 注意：开了代理模式后，登录态相关的请求可能被判异地（部分站点 token 绑 IP）。

## 目录

    part-hunter/
    ├── SKILL.md              ← 技能定义（给 AI 助手看：触发条件/流程/看图/输出格式）
    ├── README.md
    ├── requirements.txt
    ├── install.sh
    ├── code/
    │   ├── hunt.py           ← 主流程：检索 → 详情 → 打分 → 报表
    │   ├── netkit.py         ← 出网层（默认直连，PART_HUNTER_PROXY=1 走代理）
    │   ├── search.py         ← 6 站统一检索 CLI
    │   ├── detail.py         ← 详情三要素 CLI
    │   ├── detailkit.py      ← HTML/meta/图片/下载探测工具
    │   ├── synonyms.py       ← 工业件同义词表（28 组 / 148 变体）
    │   ├── adapters.py       ← 各站返回结构适配
    │   ├── <site>_client.py  ← 6 个站点客户端（search / detail）
    │   └── batch.py / smoke_all.py / health_check.py / rotate.py / start_proxy.sh
    ├── recon/                ← 6 站接口清单（json）+ 人读报告（md）
    ├── docs/                 ← DETAIL.md（详情三要素）、PROXY.md（可选代理）
    └── proxy/setup_proxy.py  ← 可选：生成 mihomo 配置（不含任何凭据）

## 免登录边界

- **标题 / 简介 / 封面：6 站全部免登录**，这也是本工具的核心产出
- 免登录也能拿的下载直链：yhdfa 的 PDF 图纸、jlcfa 的 PDF 规格书、misumi 的部分目录 PDF
- 其余（3D/CAD 原始文件）：需要登录/积分/付费，报表里用「下载门槛」列如实标注，不去绕过

## 已知坑

| 现象 | 处理 |
|---|---|
| 全部 ConnectError | 公司网络/防火墙拦截；或开了代理模式但代理没起 |
| yhdfa 报 acw_sc__v2 超时 | 阿里云 WAF，客户端会起无头 Chromium 算 cookie，重试一次 |
| 3dwhere 封面 403 | 防盗链，需 Referer（代码已处理） |
| mfcad 单条 200s+ | 站点本身慢，默认每站只取 1 条 |
| Excel 里图裂了 | 用 `--rebuild` 重出；或确认 `images/` 里原图在 |

## 许可与使用

仅供检索公开商品信息使用；请遵守各站点 robots 与服务条款，控制请求频率（客户端已内置 ≥1s 节流）。
