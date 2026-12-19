# 蜜柑计划（Mikanani）搜索插件

搜索蜜柑计划，结果直接返回磁力链接。默认不需要代理，也不需要 FlareSolverr。

- 默认使用官方提供的国内直连域名 `mikanime.tv`，走 RSS 搜索接口 `/RSS/Search?searchstr=`。每条结果的种子链接文件名就是 40 位 infohash，插件据此构造 `magnet:?xt=urn:btih:<hash>`。
- 该域名有约 20KB/s 的限速，HTML 搜索页动辄几百 KB 会超时，所以改用体积只有几十到一百 KB 的 RSS 接口。
- 主站 `mikanani.me` 在国内的域名解析被污染、TLS 握手被阻断，无法直连；它只在 Muvyo「系统设置」里填写了代理时作为备用（经代理访问）。
- 只返回磁力，不返回种子，不需要 BT 下载器。
