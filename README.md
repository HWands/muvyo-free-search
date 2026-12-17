# HWands 的 Muvyo 插件仓库

在 Muvyo「第三方插件 → 插件仓库」添加本仓库地址即可安装下面的插件。

## 插件

| 插件 ID | 名称 | 说明 |
|---|---|---|
| `hwands.free-search` | 自由资源搜索 | SeedHub（磁力）、无极磁力（磁力）、吴签磁力（磁力）、电影港网（种子）四站聚合搜索 |

插件 ID 使用作者证书命名空间 `hwands.`，与 GitHub 账号对应。

## 目录结构

```
muvyo-free-search/
├── .gitignore                # 忽略 src/、签名凭据、签名脚本、仓库私钥
├── .githooks/pre-commit      # 提交检查：拦住源码和私钥
├── .claude/                  # 官方发布 skill 与索引签名脚本
├── mv_addon.py               # 官方签名脚本（被 .gitignore 忽略，不上传）
├── muvyo-signing.json        # 作者证书（被 .gitignore 忽略，绝不上传）
├── repo-signing.pem          # 仓库索引私钥（被 .gitignore 忽略，绝不上传）
├── src/                      # 源码，不上传
│   └── hwands.free-search/
│       ├── manifest.json
│       ├── main.js
│       └── README.md
├── index.json                # 签名后自动生成，上传
├── index.json.sig            # 仓库索引签名，上传
└── plugins/                  # 签名产物，上传
    └── hwands.free-search/
        ├── manifest.json
        ├── encrypted.json
        ├── README.md
        └── signature.json
```

## 发布步骤（已由助手完成签名，以下是复核/更新用）

### 1. 作者证书

`muvyo-signing.json` 已放在仓库根目录（namespace `hwands`，作者 HWands，证书 #35）。**不要提交到 GitHub。**

### 2. 校验签名产物

```bash
python -m pip install cryptography
python mv_addon.py verify ./plugins/hwands.free-search    # 校验已签名插件
```

### 3. 签名插件

```bash
python mv_addon.py sign ./src/hwands.free-search -o .
```

生成：

```
index.json
plugins/hwands.free-search/{manifest.json,encrypted.json,README.md,signature.json}
```

### 4. 签名仓库索引

首次发布已生成仓库私钥 `repo-signing.pem`（**不要提交**）。每次发布都执行：

```bash
python .claude/skills/muvyo-addon-publish/scripts/sign_index.py sign --key repo-signing.pem
python .claude/skills/muvyo-addon-publish/scripts/sign_index.py verify
```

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

需要提交检查钩子时，在仓库目录执行一次 `git config core.hooksPath .githooks`。

### 6. 在 Muvyo 里安装

「第三方插件 → 插件仓库」添加 `https://github.com/HWands/muvyo-free-search`，安装「自由资源搜索」，确认联网域名，填好 FlareSolverr 地址并把「单次执行时限」调到 180 秒以上。

只想先在本机试用：签名时加 `--zip`，在 Muvyo 开发者页用「本地调试安装」上传 zip（7 天后自动失效）。

## 更新插件

改 `src/hwands.free-search/manifest.json` 里的 `version`（例如 `1.1.0` → `1.1.1`），重新执行第 3、4、5 步。

## 合规提醒

只用于你有权获取的内容。Muvyo 开发者协议禁止发布聚合未经授权影视资源的插件，公开仓库存在被停用的风险。
