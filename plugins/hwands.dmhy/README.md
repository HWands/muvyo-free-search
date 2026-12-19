# 动漫花园（DMHY）搜索插件

搜索 `share.dmhy.org`，结果直接返回磁力链接。

- 搜索页 `/topics/list?keyword=` 的每条结果自带 magnet，点「离线下载」即可提交到 115 等网盘。
- 只返回磁力，不返回种子，不需要 BT 下载器。
- 国内网络下 `share.dmhy.org` 的域名解析结果经常被污染（被解析到无关的 IP），导致直连时通时不通。两种解决办法任选其一：
  1. **不走代理**：在 compose 里给 muvyo 服务添加 `extra_hosts`，把 `share.dmhy.org` 指向 Cloudflare 的 IP，例如 `["share.dmhy.org:104.21.16.1"]`，写法见仓库 README；
  2. **用代理**：在 Muvyo「系统设置」里填写代理，插件会自动经代理访问（没填代理时就是直连）。
- 打不开页面时会提示具体解决办法，不会静默返回空结果。
