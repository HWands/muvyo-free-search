# hwsolver —— 统一的网页验证求解服务（NAS Docker 版）

一个容器同时服务所有需要过 Cloudflare 的插件（SeedHub、吴签、ACGNX、无极、电影港、蜜柑等）。

- 镜像：`ghcr.io/hwands/hwsolver:latest`（多架构 manifest：**linux/amd64 + linux/arm64**，约 1GB；由仓库 Actions 分别在 x86 / ARM 运行器上原生构建并合并）
- 端口：`8191`
- 原理：容器里用 Xvfb 虚拟显示器启动**有界面模式的真实 Chrome**（不是 `--headless`，无头会被 Cloudflare 识别），通过验证后返回 HTML / Cookie / User-Agent
- 首次访问某个站点约 8~15 秒（家庭宽带），之后靠 Chrome 配置目录里保存的 `cf_clearance` 约 1 秒；各站点各过一次验证，重启容器也不用重来

## 在 NAS（极空间 / 飞牛 fnOS / 群晖等）上部署

> 若 NAS 上还有占用 `8191` 端口的旧求解器容器，先停用/删除它，再启动 `hwsolver`。
> 镜像带多架构 manifest，`docker pull` / Compose 会自动按设备架构选 amd64 或 arm64，命令和 YAML 不用区分。

1. 打开 NAS 的 Docker / Compose 界面（极空间「Docker」→「Compose」；飞牛「Docker」→「Compose」→ 新建项目），在 `services:` 下加入：

   ```yaml
   services:
     hwsolver:
       image: ghcr.io/hwands/hwsolver:latest
       container_name: hwsolver
       restart: unless-stopped
       shm_size: "256m"
       mem_limit: "1g"
       memswap_limit: "1g"
       ports:
         - "8191:8191"
       volumes:
         - ./hwsolver:/data
       environment:
         - TZ=Asia/Shanghai
   ```

   > 完整文件见本目录 `docker-compose.yml`；`./hwsolver` 是相对 Compose 项目根目录的路径，用来保存 Chrome 的 Cookie。

2. 保存并重新构建 / 启动项目，等待镜像拉取完成（第一次约 1GB）。
3. 查看容器日志，看到下面这样就算就绪：

   ```
   hwsolver 已启动：http://0.0.0.0:8191  (Chrome: /usr/bin/google-chrome)
   ```

4. 打开 Muvyo，逐个插件 → 连接设置 → 求解器地址填：

   ```
   http://<NAS 的局域网 IP>:8191
   ```

   （例如 `http://192.168.8.242:8191`，不带 `/v1`；「单次执行时限」保持 ≥180 秒。）

5. 各插件搜索一次即可。首次约 8~15 秒，之后约 1 秒。

## 接口与兼容性

- 只实现插件用到的 `cmd=request.get`（`GET /` 健康检查，`POST /v1` 求解），其他命令（`sessions.*` / `request.post`）不支持，现有插件都没有用到。
- `GET /` 返回 `hwsolver-1.0.2 is ready!`（同时显示当前版本，用于核对镜像是否为最新）；`POST /v1` 返回 `{"status":"ok","solution":{url,status,headers,response,cookies,userAgent},...}`。
- 单实例 Chrome，多个请求会按顺序排队（已把监听队列调大到 64）；并发搜索时后到的请求需要等前一个完成。
- 单次求解上限 60 秒，覆盖各插件的 `max_timeout`（吴签/无极/电影港/蜜柑/SeedHub 45 秒，ACGNX 60 秒）。
- 插件传入的 `cookies` 参数会被忽略：Chrome 自己的配置目录会保留各站点 Cookie，效果相同。
- 不会把 HTTP 200 的 Cloudflare 验证页误判为成功：只要页面还是「请稍候…/Just a moment…」，一律按失败返回，交给插件换镜像或重试。
- 检测到 Turnstile / 人机验证 iframe 时会自动点一下复选框（每 5 秒最多一次），之后一直等到超时，不强行刷新页面（刷新会打断 Cloudflare 正在进行的验证）。
- 容器内的 Chrome 默认强制直连（`--no-proxy-server`），会忽略 `HTTP_PROXY`/`HTTPS_PROXY`/`ALL_PROXY` 等环境变量，避免容器被注入的代理导致 Chrome 启动失败或走海外机房 IP；确实需要走代理时用环境变量 `HW_PROXY=http://host:port` 显式指定。

## 内存控制

- 容器在 Compose 里限制 `mem_limit: 1g`（`memswap_limit: 1g`，不给 swap），实测求解后常驻约 210~350MB；即使 Chrome 异常涨内存，也只影响本容器，NAS 和 Muvyo 不受影响。
- Chrome 启动参数已裁剪：禁用扩展、同步、翻译、组件更新、后台网络、媒体路由等常驻功能，加 `--disable-dev-shm-usage`、`--disk-cache-size=64MB`，共享内存 `shm_size` 只要 256MB；刻意不限制 JS 堆/渲染进程/GPU，避免影响 Cloudflare 验证。
- Xvfb 虚拟屏 1366x900x24，只占几 MB。

## 自检（可选）

```bash
curl http://<NAS的IP>:8191/
# -> hwsolver-1.0.2 is ready!

curl -s -X POST http://<NAS的IP>:8191/v1 -H "Content-Type: application/json" \
  -d '{"cmd":"request.get","url":"https://sidhub.cc/","maxTimeout":45000}'
# 返回 JSON 里 status 为 ok、solution.status 为 200 即正常
```

## 常见问题

- **拉取失败（镜像拉不下来）**：`ghcr.io` 在国内偶尔不稳。先确认 GitHub 上 `HWands/muvyo-free-search` 的 Packages 里 `hwsolver` 是 Public；仍慢就给 NAS 的 Docker 配镜像加速/代理后重试（也可用南京大学镜像 `ghcr.nju.edu.cn/hwands/hwsolver:latest`）。
- **一直停在「请稍候…」/ 超时**：看容器日志（`docker logs hwsolver`）里的「直连出口」行：`loc` 应为国内（`CN`）。若显示 `HK` 等海外机房（多为容器继承了系统/路由器代理），Chrome 的出口会被 Cloudflare 判高风险而一直过不了，需要让容器直连或改用国内出口。若 `loc=CN` 仍不过，多为出口 IP 被 Cloudflare 临时加严，等几分钟再试。
- **端口冲突**：确认占用 `8191` 的旧容器已停止；如果非要并存，可把端口映射改成 `"8192:8191"`，对应插件地址也跟着改。
- **ARM 设备（arm64）**：镜像已包含 arm64（Chrome 用 Google 官方 arm64 版，Xvfb 虚拟显示）；ARMv7/32 位设备（如部分老款树莓派）不支持。
- **飞牛 fnOS 拉取失败**：`ghcr.io` 国内偶发超时，可在飞牛 Docker 设置里配镜像加速或代理；或在能访问镜像源的电脑上 `docker pull` 后 `docker save | gzip` 导出，再到飞牛「Docker → 镜像 → 导入」上传。
- **Chrome 启动后立即退出（exit=1）**：先确认当前镜像已更新到最新（`docker compose pull && docker compose up -d --force-recreate`），并确认容器内 `DISPLAY=:99`、Xvfb 正常。若仍失败，查看 Chrome 完整错误输出定位真正的 `FATAL` / `Check failed` 行：
  ```bash
  docker exec hwsolver sh -c 'tail -n 80 /tmp/hwsolver-chrome-stderr.log'
  docker exec hwsolver sh -c 'echo DISPLAY=$DISPLAY; ls -l /tmp/.X11-unix/; env | grep -iE "proxy|dbus"'
  ```
  日志里的 `Failed to connect to the bus: Could not parse server address` 属于 DBus 非致命噪声，不是退出主因；求解器已自动从 Chrome 子进程环境中清除代理与 DBus 变量。
- **容器内存**：已限制 1GB；NAS 上给 Docker 留 ≥1.2GB 可用内存即可。

## 目录里的文件

| 文件 | 说明 |
|---|---|
| `solver.py` | 核心：HTTP 服务（`GET /` 健康检查、`POST /v1` 求解）+ 通过 CDP 驱动 Chrome |
| `Dockerfile` | Debian + Xvfb + 官方 Chrome stable + Python，容器启动即用 |
| `docker-entrypoint.sh` | 启动 Xvfb 虚拟显示再启动求解器 |
| `docker-compose.yml` | NAS 上可直接粘贴的 Compose 片段 |
| `start-solver.bat` / `requirements.txt` | 桌面版用法（Windows 电脑上跑，可选，NAS 方案不需要） |

## 桌面版用法（可选）

1. 需要 Python 3.8+ 与 Chrome/Edge：`pip install -r requirements.txt`；
2. 双击 `start-solver.bat`（或 `python solver.py --port 8191`）；
3. Muvyo 的求解器地址栏填 `http://<这台电脑的局域网IP>:8191`，并放行 Windows 防火墙 TCP 8191。

## 安全说明

- 只监听局域网，没有鉴权；**不要把 8191 端口映射到公网**。
- 浏览器请求由容器里的 Chrome 直接发往目标站点，不经过任何第三方代理；关键词不会发给外部服务。
- 脚本只做一件事：打开指定 URL、等页面完成、把页面内容返回，不执行页面脚本内容之外的指令。
- 镜像构建只用 GitHub 官方 `actions/checkout` 与运行器自带 `docker` 命令，不依赖第三方 Action。
