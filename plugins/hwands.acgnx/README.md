# ACGNX 末日动漫搜索插件

搜索 `share.acgnx.cc`（备用 `.net`；`.se` 在国内已无法直连），结果直接返回磁力链接。

- 搜索页 `search.php?keyword=` 的每条结果都带 `show-<40位infohash>.html` 详情链接和磁力，插件据此构造 `magnet:?xt=urn:btih:<hash>`，无需打开详情页。
- 只返回磁力，不返回种子，不需要 BT 下载器。
- 旧主域名 `share.acgnx.se` 在国内的域名解析被污染、TLS 握手被阻断，已不再优先使用；只有在 Muvyo 里配置了系统代理时才会经代理尝试它。
- 站点有一段浏览器验证（先 302 设 Cookie，再返回一段脚本页），直连拿不到内容，需要 FlareSolverr：在插件设置的「连接设置」里填写你部署的 FlareSolverr 地址（例如 `http://192.168.1.10:8191`，不带 `/v1`），并把「单次执行时限」调到 180 秒以上。
- 未填写 FlareSolverr 地址时，搜索会直接提示原因。
