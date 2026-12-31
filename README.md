# HWands 插件集

- `hwands.seedhub` SeedHub — 磁力
- `hwands.wuji` 无极磁力 — 磁力
- `hwands.wuqian` 吴签磁力 — 磁力
- `hwands.dyg22` 电影港网 — torrent
- `hwands.dmhy` 动漫花园 — 磁力
- `hwands.mikan` 蜜柑计划 — 磁力
- `hwands.acgnx` ACGNX 末日动漫 — 磁力
- `hwands.telegram` Telegram 视频转存 — 频道/转发中转群资源推送到订阅

SeedHub、吴签、ACGNX 需填 FlareSolverr 地址；Telegram 插件需登录 Telegram 账号。SeedHub 若 FlareSolverr 一直超时，可在插件设置「应急通道」填一次浏览器的 `cf_clearance` 直连（约 30 分钟有效）。

## 每日自动巡检与插件自愈

- 每天 04:00（北京时间）GitHub Actions 运行 `.github/workflows/daily-update.yml`（也可在 Actions 页手动触发）：从官方发布页发现最新域名 → 探测所有候选 → 把新域名写进 `sites.json` 与插件源码 → 自动升补丁版本并重新签名发布；没有变化时不提交。
- 域名发现来源：SeedHub 发布页接口 `https://sidhub.cc/worker-json-hosts/`（本地可用 `--chrome` 让真实 Chrome 读取被 Cloudflare 拦截的接口）、无极 `https://cili.st/`、吴签 `https://wqfabu.cc/`；其余站点只探测 `sites.json` 里的候选。只加入属于该站点域名家族且可访问（含被 Cloudflare 保护）的域名。
- 本地手动运行：`python scripts/daily_update.py --publish --chrome`（先 `--dry-run` 可只看报告）。
- 工作流完整自动发布需要在仓库 Secrets 配置三项：`MUVYO_SIGNING_JSON_B64`（`base64 -w0 muvyo-signing.json`）、`REPO_SIGNING_PEM_B64`（`base64 -w0 repo-signing.pem`）、`MUVYO_SRC_KEY`（源码归档密钥，本机在 `~/.muvyo/src.key`）。缺少时只巡检并更新 `sites.json`。
- 明文 `src/` 仍不提交；工作流用到的源码以加密形式保存在 `private/src.tar.gz.enc`。本地改完源码后运行 `python scripts/src_archive.py encrypt --src src --out private/src.tar.gz.enc --key-file ~/.muvyo/src.key` 同步归档。
