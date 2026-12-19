# SeedHub 资源搜索插件

Muvyo 独立插件，插件 ID `hwands.seedhub`。只搜索 SeedHub 一个来源，返回磁力链接。

## 安装

在 Muvyo 添加仓库 `https://github.com/HWands/muvyo-free-search`，安装「SeedHub」。

## 配置

站点全站受 Cloudflare 人机验证保护，直连拿不到搜索结果，必须使用 FlareSolverr：在插件设置的「连接设置」里填写你部署的 FlareSolverr 地址（例如 `http://192.168.1.10:8191`，不带 `/v1`），并把「单次执行时限」调到 180 秒以上。

搜索时先用浏览器通过验证，之后的详情页在验证结果可复用时会直接复用。未填写 FlareSolverr 地址或验证没有通过时，搜索会直接提示原因，不会返回空结果。

## 合规

只用于你有权获取的内容。
