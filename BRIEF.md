# 任务简报：6 个站点检索接口逆向（强制代理）

## 环境
- 工作区: /Users/mac/Desktop/pcb_api_recon
- Python: ./.venv/bin/python (httpx 0.29, pyyaml, requests)
- 代理: 独立 mihomo 实例监听 127.0.0.1:9789（混合口），并按节点开 9890-9950 专口
- 每站点绑定独立出口 IP：proxy/assign.json；健康数据 proxy/health.json
- 统一出网库: code/netkit.py —— **只用它发请求**

## 硬约束
1. 所有 HTTP 请求必须经 netkit（即经 127.0.0.1:98xx 代理），禁止直连。
2. 禁止无 -x 的 curl / requests 直连；禁止把本地 IP 暴露给目标。
3. 每次会话开始先 whoami(site) 确认 leak=false。
4. 请求节流：同一站点 ≥1.0s 间隔，总请求数 ≤ 80。
5. 只写自己站点的文件，不改 netkit.py / proxy/ / 别人的 recon 文件。

## netkit 用法
    import sys; sys.path.insert(0, "/Users/mac/Desktop/pcb_api_recon/code")
    from netkit import client, get, post, whoami, save
    print(whoami("misumi"))                        # {'ip':..., 'leak': False}
    with client("misumi") as c:                     # 已强制 IPv4 + 浏览器 UA
        r = c.get("https://www.misumi.com.cn/", params={"k": "螺丝"})
    r = get("misumi", url, params={...})            # 失败自动换节点重试

## 每站产出（三件套）
1. recon/<site>.json —— 机读接口清单（字段见下）
2. recon/<site>.md  —— 人读报告：接口、参数、签名/令牌、反爬、分页、示例
3. code/<site>_client.py —— 可直接运行的封装: search(keyword, page=1, size=20) -> list[dict]

### <site>.json 结构
{
  "site": "misumi",
  "name": "米思米（中国）",
  "base": "https://www.misumi.com.cn",
  "exit_ip": "103.151.172.72",
  "search": {
     "url": "https://.../api/...",           # 完整可复现 URL 模板
     "method": "GET|POST",
     "params": {"keyword": "{kw}", "page": "{page}"},
     "headers": {"Referer": "...", "X-Token": "..."},
     "auth": "none|cookie|token|sign",
     "sign_algo": "无 / md5(kw+ts+salt) / ...",
     "content_type": "application/json",
     "pagination": "page/size 或 offset/limit，上限 N",
     "rate_limit": "实测结论",
     "anti_bot": ["WAF", "滑块", "风控 cookie", "..."],
     "confidence": "verified|partial|blocked"
  },
  "samples": [{"keyword": "螺丝", "http": 200, "total": 12345, "items": 3}],
  "alt_endpoints": [{"url": "...", "note": "..."}],
  "notes": "坑点与结论"
}

## 交付判定（acceptance）
- search.url 必须能凭 code/<site>_client.py 复现，返回真实商品/模型数据（不是首页 HTML）
- samples 至少含 1 条真实关键字 + 实测 total / 条目数
- 若接口需令牌/签名，必须给出获取方式或已写死可用的固定值，并标注时效
- 若确实拿不到 JSON 接口，标 confidence=blocked，并给出 HTML 解析或浏览器方案的具体步骤
