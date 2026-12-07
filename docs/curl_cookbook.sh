#!/usr/bin/env bash
# curl_cookbook.sh — 6 站检索接口 curl 速查（全部强制走代理，不出本机 IP）
# 用法: bash docs/curl_cookbook.sh [关键词]
# 依赖: bash code/start_proxy.sh 已启动（127.0.0.1:9898-9912 每站专口）

set -uo pipefail
cd "$(dirname "$0")/.."
KW=$1
if [ -z "$KW" ]; then KW=螺丝; fi
Q=$(python3 -c "import urllib.parse,sys;print(urllib.parse.quote(sys.argv[1]))" "$KW")
UA="Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"

echo "===== 关键词: $KW  (urlencoded: $Q)"

echo
echo "===== 1) 怡合达 yhdfa  [HTML]  口 9912 —— WAF 认浏览器指纹，curl 易被判滑块，用客户端"
./.venv/bin/python code/yhdfa_client.py "$KW" 2>&1 | head -4

echo
echo "===== 2) 嘉立创FA jlcfa  [JSON]  口 9904"
J=/tmp/jlcfa.cookie
curl -s --compressed -x http://127.0.0.1:9904 --max-time 40 -A "$UA" -c $J -b $J \
     "https://www.jlcfa.com/api/fa-platform/search/queryKeyWord?keyword=$Q" -o /dev/null
XSRF=$(awk '/XSRF-TOKEN/{print $7}' $J | tail -1)
echo "  xsrf=$XSRF"
curl -s --compressed -x http://127.0.0.1:9904 --max-time 40 -A "$UA" -b $J \
     -H "Content-Type: application/json" -H "Accept-Encoding: identity" \
     -H "secretkey: 64656661756c744b65794964" -H "X-XSRF-TOKEN: $XSRF" \
     -H "Origin: https://www.jlcfa.com" -H "Referer: https://www.jlcfa.com/search" \
     -d "{\"searchKeyWord\":\"$KW\",\"frontendCategoryBizKey\":\"\",\"brandIds\":[],\"secondFrontCategoryBizKey\":\"\",\"secondFrontIsCheckAll\":false,\"serialConditionSelectVos\":[],\"checkAll\":false,\"pageNum\":1,\"pageSize\":2}" \
     "https://www.jlcfa.com/api/fa-platform/web/search-page/products" | head -c 320; echo

echo
echo "===== 3) 米思米 misumi  [JSON]  口 9898"
curl -s --compressed -x http://127.0.0.1:9898 --max-time 40 -A "$UA" \
     -H "X-API-KEY: rPpnr4TCGS4X75pu6MQzB6jTPxtjLj4yNSG4VYtb" \
     -H "Referer: https://www.misumi.com.cn/" -H "Origin: https://www.misumi.com.cn" \
     "https://apihosts.misumi.com.cn/appsearch/app_search?keyword=$Q&page=1&pageSize=2" | head -c 320; echo

echo
echo "===== 4) 沐风网 mfcad  [HTML]  口 9902"
curl -s --compressed -x http://127.0.0.1:9902 --max-time 60 -A "$UA" -c /tmp/mf.ck -b /tmp/mf.ck \
     -H "Referer: https://m.mfcad.com/" "https://m.mfcad.com/" -o /dev/null
curl -s --compressed -x http://127.0.0.1:9902 --max-time 60 -A "$UA" -c /tmp/mf.ck -b /tmp/mf.ck \
     -H "Referer: https://m.mfcad.com/" "https://m.mfcad.com/search/?keyword=$Q&page=1" -o /tmp/mf.html
echo "  bytes=$(wc -c </tmp/mf.html)"
grep -oE "id=\"total\"[^>]*" /tmp/mf.html | head -1
grep -oE "total[^0-9]{0,15}[0-9]{3,}" /tmp/mf.html | head -2

echo
echo "===== 5) 懒石网 lazystones  [HTML]  口 9906"
curl -s --compressed -x http://127.0.0.1:9906 --max-time 90 -A "$UA" \
     -H "Referer: https://www.lazystones.com/" \
     "https://www.lazystones.com/project?search=$Q&page=1" -o /tmp/lz.html
echo "  bytes=$(wc -c </tmp/lz.html)"
grep -oE "共[0-9]+份图纸" /tmp/lz.html | head -1

echo
echo "===== 6) 迪威 3dwhere  [JSON]  口 9908"
curl -s --compressed -x http://127.0.0.1:9908 --max-time 40 -A "$UA" \
     -H "Referer: https://www.3dwhere.com/search" -H "Accept: application/json" \
     "https://so.3dwhere.com/search.ashx?k=$Q&field=full&order=like&page=1" | head -c 320; echo
