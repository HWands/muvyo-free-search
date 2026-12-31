# SeedHub 求解器（FlareSolverr 兼容，NAS Docker 版）

SeedHub 全站都在 Cloudflare「托管验证」后面，而且**无头浏览器（包括常见的 FlareSolverr 镜像）过不了验证**——你那边的日志 `Error solving the challenge. Timeout after 45.0 seconds.` 就是这个原因，不是插件的问题。

这个目录提供一个可以直接在 **NAS 上 7×24 运行**的 Docker 镜像：容器里用 Xvfb 虚拟显示器启动**有界面模式的真实 Chrome**（不是 `--headless`），通过验证后按 FlareSolverr 的接口格式把 HTML / Cookie / User-Agent 交给 Muvyo。插件本身不用改，只要把 SeedHub 的 FlareSolverr 地址指向这个容器。

- 镜像：`ghcr.io/hwands/muvyo-seedhub-solver:latest`（linux/amd64，约 1GB；由仓库的 Actions 自动构建）
- 端口：`8192`（避开 NAS 上现有 FlareSolverr 的 `8191`，其他插件不受影响）
- 首次求解约 8~15 秒，之后 1 秒左右（Cookie 存在挂载卷里，重启容器也不用重新过验证）

## 在 NAS（极空间）上部署

1. 打开极空间「Docker」→「Compose」→ 找到现有的 Muvyo 项目 → 编辑 YAML，在 `services:` 下面追加一个服务（**也可以新建一个独立项目**，只粘贴 `services:` 这一段）：

   ```yaml
   services:
     seedhub-solver:
       image: ghcr.io/hwands/muvyo-seedhub-solver:latest
       container_name: seedhub-solver
       restart: unless-stopped
       shm_size: "1g"
       ports:
         - "8192:8192"
       volumes:
         - ./seedhub-solver:/data
       environment:
         - TZ=Asia/Shanghai
   ```

   > 完整文件见本目录 `docker-compose.yml`；`./seedhub-solver` 是相对 Compose 项目根目录的路径，用来保存 Chrome 的 Cookie。

2. 保存并重新构建 / 启动项目。等待镜像拉取完成（第一次约 1GB，取决于你的网络；如果拉不动，见下面「拉取失败」）。
3. 检查容器日志，看到下面这样就算就绪：

   ```
   SeedHub 本地求解器已启动：http://0.0.0.0:8192
   ```

4. 打开 Muvyo → SeedHub 插件 → 连接设置 → **FlareSolverr 地址** 填：

   ```
   http://<NAS 的局域网 IP>:8192
   ```

   （例如 `http://192.168.8.242:8192`，**不带 `/v1`**；「单次执行时限」保持 ≥180 秒。）

5. 在 SeedHub 里搜索一次。首次约 8~15 秒出结果，之后约 1 秒。

其他插件（吴签、ACGNX 等）继续用原来的 FlareSolverr `8191` 即可，互不影响；也可以把它们的地址一起改成 `8192`，这个求解器同样兼容。

## 自检（可选）

在 NAS 上能执行命令的地方（或任何能访问 NAS 的局域网电脑）：

```bash
curl http://<NAS的IP>:8192/
# -> FlareSolverr is ready!

curl -s -X POST http://<NAS的IP>:8192/v1 -H "Content-Type: application/json" \
  -d '{"cmd":"request.get","url":"https://sidhub.cc/","maxTimeout":45000}'
# 返回 JSON 里 status 为 ok、solution.status 为 200 即正常
```

## 常见问题

- **拉取失败（镜像拉不下来）**：`ghcr.io` 在国内偶尔不稳。先确认 GitHub 上 `HWands/muvyo-free-search` 仓库右侧 Packages 里的 `muvyo-seedhub-solver` 是 Public；如果还是慢，可给 NAS 的 Docker 配置镜像加速/代理后重试，或者让我换别的方式分发镜像。
- **一直停在「请稍候…」/ 超时**：先看容器日志（`docker logs seedhub-solver`）。确认 NAS 自己能直接访问 `https://sidhub.cc/`（不需要代理）；出口 IP 被 Cloudflare 临时加严时等几分钟再试。求解器会在 18 秒时自动刷新一次。
- **改完 Compose 后端口冲突**：`8192` 被别的容器占用就改成比如 `"8193:8192"`，Muvyo 里的地址也跟着改端口。
- **容器内存**：建议给 Docker 留 ≥1GB 可用内存；`shm_size: "1g"` 是给 Chrome 用的共享内存。

## 目录里的文件

| 文件 | 说明 |
|---|---|
| `solver.py` | 核心：HTTP 服务（`GET /` 健康检查、`POST /v1` 兼容 FlareSolverr）+ 通过 CDP 驱动 Chrome |
| `Dockerfile` | Debian + Xvfb + 官方 Chrome stable + Python，容器启动即用 |
| `docker-entrypoint.sh` | 启动 Xvfb 虚拟显示再启动求解器 |
| `docker-compose.yml` | NAS 上可直接粘贴的 Compose 片段 |
| `start-solver.bat` / `requirements.txt` | 桌面版用法（Windows 电脑上跑，可选，NAS 方案不需要） |

## 桌面版用法（可选，适合有常开电脑的情况）

1. 需要 Python 3.8+ 与 Chrome/Edge：`pip install -r requirements.txt`；
2. 双击 `start-solver.bat`（或 `python solver.py --port 8192`）；
3. Muvyo 的 FlareSolverr 地址填 `http://<这台电脑的局域网IP>:8192`，并放行 Windows 防火墙 TCP 8192。

## 安全说明

- 只监听局域网，没有鉴权；**不要把 8192 端口映射到公网**。
- 浏览器请求由容器里的 Chrome 直接发往 SeedHub，不经过任何第三方代理；关键词不会发给外部服务。
- 脚本只做一件事：打开指定 URL、等页面完成、把结果按 FlareSolverr 格式返回，不执行页面脚本内容之外的指令。
- 镜像构建只用 GitHub 官方 `actions/checkout` 与运行器自带 `docker` 命令，不依赖第三方 Action。
