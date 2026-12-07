# 代理出网架构（不暴露本地 IP）

## 结论
抓取链路：**Python(httpx) → 127.0.0.1:98xx（独立 mihomo 实例）→ 海外机场节点 → 目标站点**
目标站点看到的只有机场出口 IP（香港 / 美国 / 欧洲），看不到本机 IPv4/IPv6。

## 为什么需要「独立实例」而不是直接开系统代理
本机原本的运行环境：
- 系统 Clash Verge 处于 **rule 模式**：境内域名走 DIRECT（会带出本机 IPv6 2409:8a1b:...），境外域名才走节点。
- 也就是说，直接 curl 这 6 个境内站，会 100% 暴露真实 IPv6。

因此另起一个 **独立 mihomo 进程**（复用系统里已授权的机场节点，不改动系统 Clash 配置、不开 TUN、不接管系统流量）：

| 项 | 值 |
|---|---|
| 内核 | `/Applications/Clash Verge.app/Contents/MacOS/verge-mihomo` |
| 配置 | `proxy/mihomo-crawl.yaml`（61 节点，从本机 3 个 Clash 订阅去重合并） |
| 混合口 | `127.0.0.1:9789`（全局 MATCH,CRAWL） |
| 每节点专口 | `127.0.0.1:9890 - 9950`（`listeners` 逐节点绑定，端口 i 固定出口节点 i） |
| 控制口 | `127.0.0.1:9099`（secret: crawl-secret，用于切节点/测延迟） |
| 监听范围 | 仅 127.0.0.1，`allow-lan: false` |

## 三层防泄漏
1. **协议层**：`httpx.HTTPTransport(local_address="0.0.0.0")` 强制 IPv4，本机 IPv6 不会被用于任何连接。
2. **内核层**：mihomo 配置 `ipv6: false`，DNS 关闭，relay 只走 v4。
3. **应用层**：`trust_env=False` 屏蔽环境变量代理；`netkit.client()` 是唯一对外发请求的入口；`whoami()` 每次反查出口 IP，命中本机真实 IP 即 `leak: true`。

## 站点 → 出口 IP 绑定
每站固定一个出口，互不复用（`proxy/assign.json`）：

| 站点 | 节点 | 本地端口 | 出口 IP | 归属 |
|---|---|---|---|---|
| yhdfa.com | n023 | 9912 | 103.151.172.93 | 香港 IP Transit |
| jlcfa.com | n015 | 9904 | 103.151.172.84 | 香港 IP Transit |
| misumi.com.cn | n009 | 9898 | 103.151.172.72 | 香港 IP Transit |
| mfcad.com | n013 | 9902 | 103.151.172.31 | 香港 IP Transit |
| lazystones.com | n017 | 9906 | 43.243.192.91 | 香港 中通电信 |
| 3dwhere.com | n019 | 9908 | 43.243.192.92 | 香港 中通电信 |

节点池实测：61 个节点 → 49 个存活 → **39 个互不相同的出口 IP**，够做轮换与并发。

## 运维命令
    bash code/start_proxy.sh                 # 启动/重启代理（幂等）
    ./.venv/bin/python code/health_check.py  # 重新探活，刷新 proxy/health.json
    ./.venv/bin/python code/health_check.py --assign   # 重新分配 6 站出口（互不重复）
    ./.venv/bin/python code/rotate.py misumi # 单站换出口 IP（被限流时）
    ./.venv/bin/python code/search.py --whoami misumi  # 反查当前出口，确认 leak=false

## 验证记录
    $ ./.venv/bin/python code/search.py --whoami misumi
    misumi {"ip": "103.151.172.72", "geo": "Hong Kong/Yau Tsim Mong District/Mong Kok/IP Transit", "leak": false}
    直连（对照）：IPv6 2409:8a1b:440:c850:d4b:d05c:ada7:3a37（中国黑龙江哈尔滨移动）—— 抓取链路从不出现该地址。

## 注意
- 该实例与系统 Clash 共用同一批机场节点，**同时高速跑会抢带宽**；建议单站并发 ≤2、全站并发 ≤6。
- 机场节点是共享出口，若目标站对某 IP 做了频控，用 `rotate.py` 换到另一个出口即可。
- 全部节点来自本机已有订阅配置，未新增任何第三方代理服务。
