# 自由资源搜索

一个 Muvyo 第三方资源搜索插件，把四个来源聚合进资源搜索、订阅与机器人搜索：

| 来源 | 域名 | 返回类型 | 说明 |
|---|---|---|---|
| SeedHub | `sidhub.cc` | 磁力 | 站点有 Cloudflare 验证，需要你自己部署的 FlareSolverr；一次搜索默认打开 2 部影片的详情页 |
| 无极磁力 | `0cili.com` | 磁力 | 搜索页直接出结果，选中后才打开详情页取磁力 |
| 吴签磁力 | `wuqianso.org`（镜像 `wuqiandb.cc`） | 磁力 | 搜索页和详情页都有 Cloudflare 验证，全程走 FlareSolverr；选中后才打开详情页取磁力 |
| 电影港网 | `www.dyg22.com` | 种子（torrent） | 选中后才请求站点的下载地址接口，返回 `.torrent` 直链 |

你最早给的 `wuqiando.cc` 实测是个人博客，不是磁力站；本版本已换成你补充的 `wuqianqc.top`，该地址是跳转页，最终指向 `wuqianso.org` / `wuqiandb.cc`，插件直接接入真实站点。

## 安装前准备

1. 在 NAS 上部署 [FlareSolverr](https://github.com/FlareSolverr/FlareSolverr)，例如 Docker 镜像 `ghcr.io/flaresolverr/flaresolverr:latest`。
2. 在 Muvyo「第三方插件 → 插件设置」里填写 FlareSolverr 地址（如 `http://192.168.1.10:8191`），并把「单次执行时限」调到 180 秒以上。
3. 安装时确认联网域名：`sidhub.cc`、`www.sidhub.cc`、`seedhub.cc`、`www.seedhub.cc`、`0cili.com`、`wuqianso.org`、`www.wuqianso.org`、`wuqiandb.cc`、`www.wuqiandb.cc`、`m.dyg22.com`、`www.dyg22.com`、`dl01.dyg22.com`。

## 配置项

- 来源开关：分别启用 / 关闭 SeedHub、无极磁力、吴签磁力、电影港网。
- 结果数量：每个来源最多返回多少条；SeedHub 另可设置打开几部影片详情页。
- 全部走 FlareSolverr：当无极磁力或电影港网在你的网络里被拦截时再打开，会明显变慢。吴签磁力无论此开关如何都走 FlareSolverr。

## 使用说明

- 搜索结果里的磁力 / 种子不会在搜索阶段解析，点「获取链接」后才会打开对应页面换取，避免一次搜索产生大量请求。
- 电影港网返回的是种子文件，需要 Muvyo 支持 `torrent` 链接类型并配置好 BT 下载器；旧版本会直接跳过这类结果，另外两个来源不受影响。
- 转发这四个站点的详情页链接给机器人，也能直接解析出资源（吴签磁力的 `/detail/` 链接同样支持）。
- 吴签磁力的详情页 URL 里那串字符不是磁力哈希，必须打开详情页才能拿到磁力，所以「获取链接」会经 FlareSolverr 多请求一次，稍慢属正常。
- 吴签磁力的搜索结果里带「在线」标记的是站外播放页，没有磁力，插件会自动跳过。

## 注意

- 请只用于你有权获取和下载的内容。Muvyo 的开发者协议禁止发布聚合未经授权影视资源的插件，公开仓库可能被停用。
- FlareSolverr 地址只由 Muvyo 使用，插件本身连不到它，配置里不要填公网暴露的地址。
- 站点页面结构经常变化，搜不到结果时先看插件日志里的来源提示。
