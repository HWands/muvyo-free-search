# HWands 的 Muvyo 插件仓库

在 Muvyo「第三方插件 → 插件仓库」添加本仓库地址即可安装下面的插件。

## 插件

七个来源各自独立成插件，可按需只装其中几个：

| 插件 ID | 名称 | 返回类型 | 是否需要 FlareSolverr | 版本 |
|---|---|---|---|---|
| `hwands.seedhub` | SeedHub | 磁力 | 需要（站点全站受 Cloudflare 人机验证保护） | 1.2.1 |
| `hwands.wuji` | 无极磁力 | 磁力 | 不需要（默认直连） | 1.1.2 |
| `hwands.wuqian` | 吴签磁力 | 磁力 | 需要（通过一次后约 30 分钟内不再调用） | 1.3.1 |
| `hwands.dyg22` | 电影港网 | torrent 种子 | 不需要（默认直连） | 1.1.2 |
| `hwands.dmhy` | 动漫花园 | 磁力（纯） | 不需要（主站打不开时自动改用 AnimeGarden 镜像） | 1.2.1 |
| `hwands.mikan` | 蜜柑计划 | 磁力（纯） | 不需要（默认走国内直连域名） | 1.1.1 |
| `hwands.acgnx` | ACGNX 末日动漫 | 磁力（纯） | 需要（站点有浏览器验证） | 1.2.1 |

插件 ID 使用作者证书命名空间 `hwands.`，与 GitHub 账号对应。

> **纯磁力插件**（动漫花园 / 蜜柑计划 / ACGNX）结果直接带磁力，点「离线下载」即可提交到 115 等网盘，**不需要 BT 下载器**。电影港网只提供种子，需走 BT 下载器。

## 各站点的访问方式（2026-12-19 国内网络实测）

| 来源 | 直连是否可用 | 说明 | 插件的处理 |
|---|---|---|---|
| 无极磁力 `0cili.com` | 可用 | — | 直连 |
| 电影港网 `www.dyg22.com` | 可用 | — | 直连 |
| 蜜柑计划 `mikanime.tv` | **可用，无需代理** | 官方国内直连域名；限速约 20KB/s | 走 RSS 搜索接口（约 100KB），不依赖代理 |
| 蜜柑计划 `mikanani.me` | 不可用 | 域名解析被污染，且 TLS 握手被阻断（改 hosts 也无效） | 仅在 Muvyo 配置了系统代理时作为备用 |
| 动漫花园 `share.dmhy.org` | **域名解析被污染** | 域名中含 `dmhy` 的解析结果都被污染；站点本身在 Cloudflare 后 | 主站直连失败时自动改用 AnimeGarden 镜像（`api.animes.garden`，国内可直连）；配置了系统代理时经代理 |
| ACGNX `share.acgnx.cc` | 能连上，拿不到内容 | 有一段浏览器验证 | 经 FlareSolverr 打开 |
| ACGNX `share.acgnx.se` | 不可用 | 域名解析被污染，TLS 握手被阻断 | 不再优先使用，仅经代理时尝试 |
| SeedHub `www.seedhub.cc` | 被 Cloudflare 人机验证拦截（403） | — | 经 FlareSolverr 打开 |
| 吴签磁力 `wuqianso.org` | **可用** | 有两道自动验证：Cloudflare 验证（需浏览器）和站点自带的「Bot Challenge」（等几秒后自动跳转）；国内直连主域名时可能被引到站外引导页 | Cloudflare 验证经 FlareSolverr 通过一次；「Bot Challenge」用普通请求自动通过；被引到引导页时按它给出的镜像域名自动切换 |

### 动漫花园不走代理的访问方法

插件默认就能不走代理访问：`share.dmhy.org` 直连失败时，会自动改用 AnimeGarden 镜像（动漫花园的归档接口，国内可直连），**不需要修改 compose**。

如果希望直接搜索主站，也可以在 compose 里给 **muvyo 服务**添加 `extra_hosts`，把域名指向 Cloudflare 的 IP：

```yaml
services:
  muvyo:
    # ……原有的 image、volumes、ports 等配置保持不变……
    extra_hosts:
      - "share.dmhy.org:104.21.16.1"
```

修改后执行 `docker compose up -d` 重建 muvyo 容器。`104.21.16.1` 与 `172.67.155.62` 均已实测可用；若某个 IP 在你的网络下变慢，换另一个即可。改动前可以先在 muvyo 所在的机器上验证：

```bash
curl -s -o /dev/null -w "%{http_code}\n" --resolve share.dmhy.org:443:104.21.16.1 \
  "https://share.dmhy.org/topics/list?keyword=test"
```

输出 `200` 即说明该 IP 可用。

> 蜜柑计划的主站 `mikanani.me` 和 ACGNX 的 `.se` 域名属于 TLS 握手被阻断，改 hosts 无效，不要照搬这个方法。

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
- 目前启用自动切换的只有电影港网（`www.dyg22.com` / `m.dyg22.com`）。吴签磁力、SeedHub、无极磁力、动漫花园、蜜柑计划、ACGNX 只在巡检结果里记录状态，不自动切换。
- 旧的吴签域名 `wuqianqc.top` 已跳转到广告站，永不作为候选。
- `sites.json` 里每个站点的 `note` 记录了 2026-12-19 的实测访问方式（直连是否可用、被阻断的原因、是否需要代理或 FlareSolverr），调整域名时请先读一下。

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

「第三方插件 → 插件仓库」添加 `https://github.com/HWands/muvyo-free-search`，按需安装。

- **SeedHub、ACGNX 末日动漫**：在插件的「连接设置」里填写 FlareSolverr 地址（例如 `http://192.168.1.10:8191`，不带 `/v1`），并把「单次执行时限」调到 180 秒以上。请在两个插件各自的设置里确认地址都已填写。未填写时搜索会直接提示原因。
- **蜜柑计划**：默认不需要任何配置；只有想用主站 `mikanani.me` 时才需要在 Muvyo「系统设置」里填写代理。
- **动漫花园**：默认不需要任何配置，主站打不开时自动改用 AnimeGarden 镜像；也可以按上面的方法在 compose 里添加 `extra_hosts`，或在 Muvyo 里填写代理。
- **吴签磁力**：在插件的「连接设置」里填写 FlareSolverr 地址。站点的两道验证都会自动通过，国内直连被引到站外引导页时会自动换镜像域名。
- 无极磁力、电影港网默认无需配置。

## 更新插件

改对应 `src/<插件ID>/manifest.json` 里的 `version`，重新执行第 3、4、5 步。

## 合规提醒

只用于你有权获取的内容。Muvyo 开发者协议禁止发布聚合未经授权影视资源的插件，公开仓库存在被停用的风险。
