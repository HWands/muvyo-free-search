# HWands 的 Muvyo 插件仓库

在 Muvyo「第三方插件 → 插件仓库」添加本仓库地址即可安装下面的插件。

## 插件

七个来源各自独立成插件，可按需只装其中几个：

| 插件 ID | 名称 | 返回类型 | 是否需要 FlareSolverr | 版本 |
|---|---|---|---|---|
| `hwands.seedhub` | SeedHub | 磁力 | 可选兜底（优先直连裸域） | 1.1.1 |
| `hwands.wuji` | 无极磁力 | 磁力 | 不需要（默认直连） | 1.1.0 |
| `hwands.wuqian` | 吴签磁力 | 磁力 | 需要（站点有 Cloudflare 验证） | 1.1.0 |
| `hwands.dyg22` | 电影港网 | torrent 种子 | 不需要（默认直连） | 1.1.0 |
| `hwands.dmhy` | 动漫花园 | 磁力（纯） | 可选兜底 | 1.0.0 |
| `hwands.mikan` | 蜜柑计划 | 磁力（纯） | 可选兜底 | 1.0.0 |
| `hwands.acgnx` | ACGNX 末日动漫 | 磁力（纯） | 可选兜底 | 1.0.0 |

插件 ID 使用作者证书命名空间 `hwands.`，与 GitHub 账号对应。

> **纯磁力插件**（动漫花园 / 蜜柑计划 / ACGNX）结果直接带磁力，点「离线下载」即可提交到 115 等网盘，**不需要 BT 下载器**。电影港网只提供种子，需走 BT 下载器。SeedHub 1.1.1 起优先直连裸域 `sidhub.cc`（无 Cloudflare），只有遇到验证页才用 FlareSolverr。

## 目录结构

```
muvyo-free-search/
├── .gitignore                # 忽略 src/、签名凭据、签名脚本、仓库私钥
├── .githooks/pre-commit      # 提交检查：拦住源码和私钥
├── .claude/                  # 官方发布 skill 与索引签名脚本
├── .github/workflows/        # 每周站点巡检工作流
├── scripts/check_sites.py    # 巡检脚本（Python 标准库）
├── sites.json                # 站点域名配置，插件运行时读取，上传
├── mv_addon.py               # 官方签名脚本（被 .gitignore 忽略，不上传）
├── muvyo-signing.json        # 作者证书（被 .gitignore 忽略，绝不上传）
├── repo-signing.pem          # 仓库索引私钥（被 .gitignore 忽略，绝不上传）
├── src/                      # 源码，不上传
│   ├── hwands.seedhub/
│   ├── hwands.wuji/
│   ├── hwands.wuqian/
│   ├── hwands.dyg22/
│   ├── hwands.dmhy/
│   ├── hwands.mikan/
│   └── hwands.acgnx/
│       ├── manifest.json
│       ├── main.js
│       └── README.md
├── index.json                # 签名后自动生成，上传
├── index.json.sig            # 仓库索引签名，上传
└── plugins/                  # 签名产物，上传
    ├── hwands.seedhub/
    ├── hwands.wuji/
    ├── hwands.wuqian/
    ├── hwands.dyg22/
    ├── hwands.dmhy/
    ├── hwands.mikan/
    └── hwands.acgnx/
        ├── manifest.json
        ├── encrypted.json
        ├── README.md
        └── signature.json
```

## 站点自动巡检与替换

`sites.json` 是七个插件共用的域名配置。插件在搜索时会从 CDN 读取其中的 `current` 字段（一小时缓存），读不到则使用内置域名，因此**已经安装的插件无需重装就能跟随域名切换**。

- GitHub Actions 每周一 03:00（北京时间）巡检一次，也可在仓库 Actions 页面手动点 **Run workflow**。
- 只有确认主域名失效（连接失败、404/410、跳到非白名单域名、页面特征不符），且候选域名探测正常时，才会自动改写 `sites.json` 的 `current` 并提交。
- 403/429、Cloudflare 验证页、5xx 一律判定为"被拦截"而不是"失效"，不会触发切换，避免误切到广告站或假站。
- 目前启用自动切换的是吴签磁力（`wuqianso.org` / `wuqiandb.cc`）和电影港网（`www.dyg22.com` / `m.dyg22.com`）。SeedHub、无极磁力、动漫花园、蜜柑计划、ACGNX 只在巡检结果里记录状态，不自动切换。
- 旧的吴签域名 `wuqianqc.top` 已跳转到广告站，永不作为候选。

要新增备用域名，编辑 `sites.json` 中对应插件的 `candidates` 和 `allowed_hosts`。如果新域名不在插件清单的 `permissions.domains` 白名单里，还需要修改源码、升版本并重新签名发布，否则插件沙箱会拦截该域名的请求。

> 1.1.0 版加入了远程配置读取能力。已安装 1.0.0 的用户需要在 Muvyo 里更新一次插件，之后域名切换才会自动生效。

## 发布步骤（已由助手完成签名，以下是复核/更新用）

### 1. 作者证书

`muvyo-signing.json` 已放在仓库根目录（namespace `hwands`，作者 HWands，证书 #35）。**不要提交到 GitHub。**

### 2. 校验签名产物

```bash
python -m pip install cryptography
for d in seedhub wuji wuqian dyg22 dmhy mikan acgnx; do python mv_addon.py verify ./plugins/hwands.$d; done
```

### 3. 签名插件

```bash
for d in seedhub wuji wuqian dyg22 dmhy mikan acgnx; do python mv_addon.py sign ./src/hwands.$d -o .; done
```

每个插件生成 `plugins/<插件ID>/{manifest.json,encrypted.json,README.md,signature.json}` 并追加到 `index.json`。

### 4. 签名仓库索引

首次发布已生成仓库私钥 `repo-signing.pem`（**不要提交**）。每次发布都执行：

```bash
python .claude/skills/muvyo-addon-publish/scripts/sign_index.py sign --key repo-signing.pem
python .claude/skills/muvyo-addon-publish/scripts/sign_index.py verify
```

> 注意：如果插件被移除，需手动从 `index.json` 的 `plugins` 数组里删掉对应条目，再重新签名索引。

### 5. 上传到 GitHub

只提交下面这些文件（**绝对不要上传 `src/`、`muvyo-signing.json`、`mv_addon.py`、`repo-signing.pem`**）：

```
index.json
index.json.sig
plugins/
.gitignore
.githooks/
.claude/
README.md
```

### 6. 在 Muvyo 里安装

「第三方插件 → 插件仓库」添加 `https://github.com/HWands/muvyo-free-search`，按需安装。吴签磁力需要填 FlareSolverr 地址并把「单次执行时限」调到 180 秒以上；SeedHub 1.1.1 优先直连、遇到验证页才用 FlareSolverr；无极磁力、电影港网、动漫花园、蜜柑计划、ACGNX 默认无需配置。

## 更新插件

改对应 `src/<插件ID>/manifest.json` 里的 `version`，重新执行第 3、4、5 步。

## 合规提醒

只用于你有权获取的内容。Muvyo 开发者协议禁止发布聚合未经授权影视资源的插件，公开仓库存在被停用的风险。
