# hwsolver（NAS / Docker 版）：统一的 FlareSolverr 替代，供所有插件共用
# Xvfb 虚拟显示 + 真实 Chrome（有界面模式，非 headless）+ FlareSolverr 兼容 HTTP 接口
# 只支持 linux/amd64（群晖/极空间等 x86_64 NAS）；镜像由 GitHub Actions 构建并推到 GHCR
FROM debian:bookworm-slim

# GHCR 通过 source 标签把这个包关联到仓库，这样 Actions 里的 GITHUB_TOKEN 才有权限推送
LABEL org.opencontainers.image.source="https://github.com/HWands/muvyo-free-search"
LABEL org.opencontainers.image.description="hwsolver：Xvfb + 有界面 Chrome，FlareSolverr 兼容接口（SeedHub/吴签/ACGNX/无极/电影港/蜜柑 通用）"
LABEL org.opencontainers.image.licenses="MIT"

ENV DEBIAN_FRONTEND=noninteractive \
    LANG=C.UTF-8 \
    DISPLAY=:99 \
    PORT=8191 \
    PROFILE_DIR=/data/chrome-profile

RUN apt-get update \
 && apt-get install -y --no-install-recommends \
      ca-certificates curl wget xvfb dbus-x11 \
      python3 python3-pip \
      fonts-liberation fonts-noto-cjk \
 && wget -q -O /tmp/google-chrome.deb https://dl.google.com/linux/direct/google-chrome-stable_current_amd64.deb \
 && apt-get install -y --no-install-recommends /tmp/google-chrome.deb \
 && rm -f /tmp/google-chrome.deb \
 && pip3 install --no-cache-dir --break-system-packages websocket-client \
 && rm -rf /var/lib/apt/lists/* \
 && mkdir -p /app /data

COPY solver.py /app/solver.py
COPY docker-entrypoint.sh /app/docker-entrypoint.sh
RUN chmod +x /app/docker-entrypoint.sh

VOLUME ["/data"]
EXPOSE 8191

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
  CMD curl -fsS "http://127.0.0.1:${PORT}/" >/dev/null || exit 1

ENTRYPOINT ["/app/docker-entrypoint.sh"]
