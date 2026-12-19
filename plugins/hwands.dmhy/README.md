# 动漫花园（DMHY）搜索插件

搜索 `share.dmhy.org`，结果直接返回磁力链接。

- 搜索页 `/topics/list?keyword=` 的每条结果自带 magnet，点「离线下载」即可提交到 115 等网盘。
- 只返回磁力，不返回种子，不需要 BT 下载器。
- **国内不走代理也能用**：国内网络下 `share.dmhy.org` 的域名解析结果经常被污染（被解析到无关的 IP），直连超时。遇到这种情况插件会自动改用 AnimeGarden 镜像（`api.animes.garden`，动漫花园的归档，国内可直连），不需要改 compose，也不需要 FlareSolverr。主站能打开时仍然优先搜索主站。
- 其它可选办法：
  - 在 compose 里给 muvyo 服务添加 `extra_hosts`，把 `share.dmhy.org` 指向 Cloudflare 的 IP，例如 `["share.dmhy.org:104.21.16.1"]`，写法见仓库 README；
  - 在 Muvyo「系统设置」里填写代理，插件会自动经代理访问（没填代理时就是直连）。
- 主站和镜像都打不开时提示具体解决办法，不会静默返回空结果。
