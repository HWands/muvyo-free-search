# 蜜柑计划（Mikanani）搜索插件

搜索 `mikanani.me`，结果直接返回磁力链接。

- 搜索页 `/Home/Search?searchstr=` 的每条结果带 `.torrent` 下载链接，其文件名就是 40 位 infohash，插件据此构造 `magnet:?xt=urn:btih:<hash>`。
- 只返回磁力，不返回种子，不需要 BT 下载器。
- 站点偶有验证时会尝试你配置的 FlareSolverr（可选）。
