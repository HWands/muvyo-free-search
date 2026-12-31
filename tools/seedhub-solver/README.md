# SeedHub 本机求解器（FlareSolverr 兼容）

SeedHub 全站都在 Cloudflare「托管验证」后面，而且**无头浏览器（含很多 FlareSolverr 镜像）过不了验证**。这个脚本用你电脑上真实安装的 Chrome（有窗口、最小化）打开页面，等验证通过后，按 FlareSolverr 的接口格式把 HTML、Cookie、User-Agent 交给 Muvyo。

插件本身不用改：在 Muvyo 里把「FlareSolverr 地址」指向这个脚本即可（例如 `http://192.168.8.194:8192`）。

## 为什么不直接用 NAS 上的 FlareSolverr

- 你的日志：`Error solving the challenge. Timeout after 45.0 seconds.` —— 是 FlareSolverr 的浏览器没通过验证，不是插件的问题；
- 实测：真实 Chrome（**不能加 `--headless`**）8~10 秒即可通过，拿到的 `cf_clearance` 配合相同 UA 直连只要 0.3 秒；
- 通过验证后 Chrome 会保留 Cookie，后续请求通常 0.7~1.5 秒返回，不用反复求解。

## 准备

1. 运行脚本的电脑装有 Chrome 或 Edge（Windows / macOS / Linux 均可，Linux 需要图形环境或 Xvfb）；
2. 这台电脑能正常打开 `https://www.seedhub.cc`；
3. Python 3.8+，安装依赖：
   ```
   pip install -r requirements.txt
   ```
4. 这台电脑和运行 Muvyo 的设备（NAS / 本机）在同一局域网，或端口可达。

## 启动

Windows 双击 `start-solver.bat`，或命令行：

```
python solver.py --port 8192
```

看到下面这样就算就绪：

```
SeedHub 本地求解器已启动：http://0.0.0.0:8192
```

首次收到请求时会弹出一个**最小化的 Chrome 窗口**，不要关闭它；脚本退出时也会自动关掉。

> 如果 Muvyo 不在本机（例如在 NAS 上），需要放行 Windows 防火墙的 8192 端口（管理员 PowerShell）：
> ```powershell
> New-NetFirewallRule -DisplayName "Muvyo Local Solver" -Direction Inbound -Protocol TCP -LocalPort 8192 -Action Allow
> ```

## 在 Muvyo 里设置

1. 查看运行脚本这台电脑的局域网 IP：`ipconfig`（例如 `192.168.8.194`）；
2. Muvyo → SeedHub 插件 → 连接设置 → FlareSolverr 地址：填 `http://192.168.8.194:8192`（**不带 `/v1`**）；
3. 保存后直接搜索即可。首次约 8~15 秒出结果，之后 1 秒左右。

如果只是临时用一次，也可以不跑脚本：在 SeedHub 插件设置「应急通道」里填浏览器复制的 `cf_clearance`（约 30 分钟有效），但需要手动更新，不如求解器省事。

## 自检

```
curl http://127.0.0.1:8192/
# -> FlareSolverr is ready!

curl -s -X POST http://127.0.0.1:8192/v1 -H "Content-Type: application/json" \
  -d "{\"cmd\":\"request.get\",\"url\":\"https://www.seedhub.cc/s/%E4%B8%89%E4%BD%93/\",\"maxTimeout\":45000}"
# 返回 JSON 里 status 为 ok、solution.status 为 200、solution.response 里有 /movies/ 链接即正常
```

## 参数

| 参数 | 默认 | 说明 |
|---|---|---|
| `--port` | `8192` | 监听端口（避开 NAS 上 FlareSolverr 常用的 8191） |
| `--host` | `0.0.0.0` | 监听地址；只想本机用可设 `127.0.0.1` |
| `--chrome` | 自动查找 | Chrome/Edge 可执行文件路径，也可用环境变量 `CHROME_PATH` |
| `--profile` | `%LOCALAPPDATA%\muvyo-seedhub-solver\chrome-profile` | Chrome 配置目录，保留 cf_clearance，别和日常 Chrome 共用 |
| `--quiet` | 关 | 不打印请求日志 |

## 常见问题

- **一直停在「请稍候…」**：先看那个最小化的 Chrome 窗口里是什么页面。被反复失败后 Cloudflare 可能临时加严，脚本会在 18 秒时自动刷新一次；仍不行就把这个窗口正常打开等一会，或稍后再试。
- **提示找不到 Chrome**：用 `--chrome "C:\Program Files\Google\Chrome\Application\chrome.exe"` 指定。
- **求解器重启后第一次又变慢**：正常，配置目录里会保留 Cookie；只要不删除 `--profile` 目录，后面都快。
- **想让电脑重启后自动运行**：把 `start-solver.bat` 的快捷方式放进「启动」文件夹（`Win+R` 输入 `shell:startup`）即可。

## 安全说明

- 只在本机/局域网监听，没有鉴权；不要把 8192 端口映射到公网。
- 浏览器请求由本机 Chrome 直接发往 SeedHub，不经过任何第三方代理；关键词不会发给外部服务。
- 脚本只做一件事：打开指定 URL、等页面完成、把结果按 FlareSolverr 格式返回，不执行页面里的任何脚本内容之外的指令。
