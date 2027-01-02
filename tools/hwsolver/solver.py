#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
hwsolver：用真实 Chrome 通过 Cloudflare 验证的网页求解服务
（用于 SeedHub、吴签、ACGNX、无极、电影港、蜜柑等站点）

原理：用本机已安装的 Chrome（必须有界面，--headless 会被识别）真实打开页面，
等 Cloudflare 验证通过后，返回 HTML / Cookie / User-Agent。
Muvyo 里把各插件的求解器地址指向本服务即可使用，无需修改插件。

用法：
    pip install websocket-client
    python solver.py --port 8191

接口（HTTP JSON）：
    GET  /            -> 200  "hwsolver-1.0.4 is ready!"（健康检查，同时显示当前版本）
    POST /v1          -> 请求 {"cmd":"request.get","url":"...","maxTimeout":45000}
                         响应 {"status":"ok","solution":{url,status,headers,response,cookies,userAgent}}

说明：
- 首次启动会打开一个最小化的 Chrome 窗口（不要关闭它），之后所有请求复用它；
- Chrome 会把 cf_clearance 存在持久化配置目录里，后续请求通常 1~2 秒完成；
- 如果求解失败，先看一下 Chrome 窗口里显示什么，或确认本机网络能打开站点。
"""

import argparse
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

try:
    import websocket  # websocket-client
except ImportError:
    sys.stderr.write("缺少依赖 websocket-client，请先执行: pip install websocket-client\n")
    raise

VERSION = "hwsolver-1.0.4"
DEFAULT_TIMEOUT = 180.0         # 秒，单次求解硬上限（吴签 CF 首次交互挑战约需 2 分钟，60 秒不够）
MAX_BODY_POLL = 0.35
# 与 SeedHub 插件 isChallenge 保持同一口径：只匹配验证页专用特征，
# 不匹配单独的 "challenge-platform"（正常页面里的 jsd/main.js 也含这个词，会误杀真实页面）
_CHALLENGE_RE = re.compile(
    r"<title[^>]*>[^<]*(?:Just a moment|请稍候|請稍候|Attention Required|Checking (?:if )?(?:your|the) (?:browser|connection)|安全验证|正在验证|Verify you are human)"
    r"|cdn-cgi/challenge-platform/[a-z]+/(?:orchestrate|jsapi|managed|captcha)"
    r"|cf-browser-verification|__cf_chl_opt|cf-please-wait|cf-challenge-running"
    r"|challenges\.cloudflare\.com/turnstile",
    re.I,
)

CHROME_CANDIDATES = [
    os.environ.get("CHROME_PATH") or "",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
    "/usr/bin/google-chrome",
    "/usr/bin/google-chrome-stable",
    "/usr/bin/chromium",
    "/usr/bin/chromium-browser",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
]

INFO_JS = r"""
(function(){
  try {
    var t = document.title || '';
    var txt = (document.body ? (document.body.innerText || '') : '').replace(/\s+/g, ' ').trim();
    var head = txt.slice(0, 400);
    // 托管验证页判定：看标题 / 可见文字 / 验证专用容器。
    // 不能再用 script[src*="challenge-platform"] 判断：通过验证后的正常页面也会被 Cloudflare 注入
    // /cdn-cgi/challenge-platform/scripts/jsd/main.js（JS Detection），那样会把真实页面误判成验证页。
    var cf = /Just a moment|请稍候|請稍候|Checking your browser|Attention Required|安全验证|正在验证|Verify you are human/i.test(t)
      || (/Just a moment|请稍候|請稍候|Checking your browser|Verify you are human|正在验证|安全验证|Enable JavaScript and cookies/i.test(head) && txt.length < 400)
      || (txt.length < 300 && !!document.querySelector('#challenge-form, #cf-please-wait, #challenge-running, #cf-challenge-running, #challenge-stage, #turnstile-wrapper, iframe[src*="challenges.cloudflare.com"]'));
    var ifr = '';
    try {
      var f = document.querySelector('iframe[src*="challenges.cloudflare.com"], iframe[src*="turnstile"]');
      if (f) ifr = String(f.getAttribute('src') || '').split('?')[0].slice(0, 80);
    } catch (e) {}
    return JSON.stringify({t: t.slice(0,80), ready: document.readyState, url: location.href, len: txt.length, cf: !!cf, ifr: ifr, ts: (typeof window.turnstile !== 'undefined')});
  } catch (e) { return JSON.stringify({err: String(e)}); }
})()
"""

FRAME_JS = r"""
(function(){
  try {
    function deepFrames(root, out){
      out = out || [];
      var all = root.querySelectorAll('*');
      for (var i = 0; i < all.length; i++) {
        var el = all[i];
        if (el.tagName === 'IFRAME' && /challenges\.cloudflare\.com|turnstile/.test(el.src || '')) out.push(el);
        if (el.shadowRoot) deepFrames(el.shadowRoot, out);
      }
      return out;
    }
    var f = deepFrames(document)[0];
    var r = null;
    if (f) r = f.getBoundingClientRect();
    if (!r || r.width < 10 || r.height < 10) {
      var w = document.querySelector('.cf-turnstile') || document.querySelector('[class*="turnstile"]');
      if (w) r = w.getBoundingClientRect();
    }
    if (!r || r.width < 10 || r.height < 10) return '';
    return JSON.stringify({x: Math.round(r.left + 30), y: Math.round(r.top + r.height / 2), w: Math.round(r.width), h: Math.round(r.height)});
  } catch (e) { return ''; }
})()
"""

HTML_JS = r"""
(function(){
  try {
    var dt = '';
    if (document.doctype) {
      dt = '<!DOCTYPE ' + document.doctype.name + '>' + '\n';
    }
    return dt + (document.documentElement ? document.documentElement.outerHTML : '');
  } catch (e) { return ''; }
})()
"""


def find_chrome(explicit):
    for c in [explicit or ""] + CHROME_CANDIDATES:
        if c and os.path.isfile(c):
            return c
    for name in ("google-chrome", "google-chrome-stable", "chromium", "chromium-browser", "chrome"):
        p = None
        for d in os.environ.get("PATH", "").split(os.pathsep):
            cand = os.path.join(d, name)
            if os.path.isfile(cand):
                p = cand
                break
        if p:
            return p
    return None


def free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return port


def _x_server_alive(sock):
    """真正去连接 X 套接字验证 X server 是否存活。

    Xvfb 被 OOM 杀掉（SIGKILL）时套接字文件会残留在磁盘上，
    只判断 os.path.exists 会误判为可用，导致 Chrome 报 Missing X server。
    """
    try:
        s = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        s.settimeout(1.0)
        try:
            s.connect(sock)
            return True
        finally:
            s.close()
    except Exception:
        return False


def ensure_xvfb(log, force=False):
    """Linux 下确保 DISPLAY 对应的 X server 可用；Xvfb 中途退出时自动恢复。

    容器里 Xvfb 可能因为内存压力或异常被终止；此时 entrypoint 已 exec 成 solver，
    没人再拉起虚拟显示，Chrome 会直接报 'Missing X server or $DISPLAY' 退出。
    """
    if not sys.platform.startswith("linux"):
        return
    disp = (os.environ.get("DISPLAY") or "").strip()
    candidates = []
    for d in ([disp] if disp == ":99" else [disp, ":99"]):
        m = re.match(r"^:(\d+)", d or "")
        if m:
            candidates.append((d, "/tmp/.X11-unix/X" + m.group(1)))
    if not candidates:
        return
    for display, sock in candidates:
        if not force and _x_server_alive(sock):
            if display != disp:
                os.environ["DISPLAY"] = display
                log("已切换到可用显示：DISPLAY=%s" % display)
            return
        if os.path.exists(sock):
            # 残留的套接字文件会让新 Xvfb 启动失败，先清掉
            try:
                os.unlink(sock)
            except Exception:
                pass
        os.makedirs("/tmp/.X11-unix", exist_ok=True)
        try:
            os.chmod("/tmp/.X11-unix", 0o1777)
        except Exception:
            pass
        if force:
            log("强制重启 Xvfb：DISPLAY=%s" % display)
        try:
            with open("/tmp/xvfb.log", "ab") as err_f:
                proc = subprocess.Popen(
                    ["Xvfb", display, "-screen", "0", "1366x900x24",
                     "-nolisten", "tcp", "-ac", "-noreset"],
                    stdout=subprocess.DEVNULL, stderr=err_f)
        except FileNotFoundError:
            log("未找到 Xvfb，请确认镜像已安装 xvfb")
            return
        for _ in range(100):
            if _x_server_alive(sock):
                os.environ["DISPLAY"] = display
                log("Xvfb 已自动恢复：DISPLAY=%s" % display)
                return
            if proc.poll() is not None:
                break
            time.sleep(0.1)
        try:
            with open("/tmp/xvfb.log", "rb") as f:
                f.seek(0, os.SEEK_END)
                f.seek(max(0, f.tell() - 2048))
                tail = f.read().decode("utf-8", "replace").strip()
            log("Xvfb 启动失败（DISPLAY=%s）：%s" % (display, tail[-600:] or "无输出"))
        except Exception:
            log("Xvfb 启动失败（DISPLAY=%s）" % display)
    log("Xvfb 不可用，Chrome 可能无法以有界面模式启动")


class ChromeSession:
    def __init__(self, chrome_path, profile_dir, log):
        self.chrome_path = chrome_path
        self.profile_dir = profile_dir
        self.log = log
        self.proc = None
        self.ws = None
        self.port = None
        self.mid = 0
        self.events = []
        self.last_doc = None  # (status, headers, url)
        self.err_path = None
        self._err_f = None

    # ---------- lifecycle ----------
    def alive(self):
        return self.proc is not None and self.proc.poll() is None and self.ws is not None

    def close(self):
        try:
            if self.ws:
                self.ws.close()
        except Exception:
            pass
        self.ws = None
        try:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
        except Exception:
            pass
        try:
            if self._err_f:
                self._err_f.close()
        except Exception:
            pass
        self._err_f = None
        self.proc = None

    def _err_tail(self, limit=1500):
        """Chrome 自身 stderr 的关键错误行，以及 DISPLAY 状态，用于定位启动失败原因。
        DBus 的 'Could not parse server address' 在容器里通常只是非致命噪声，
        因此按严重度挑选，避免把真正导致 exit=1 的 FATAL 行挤出日志。"""
        parts = []
        try:
            if self.err_path and os.path.exists(self.err_path):
                with open(self.err_path, "rb") as f:
                    f.seek(0, os.SEEK_END)
                    n = f.tell()
                    f.seek(max(0, n - 32768))
                    tail = f.read().decode("utf-8", "replace")
                lines = [re.sub(r"\s+", " ", ln).strip() for ln in tail.splitlines() if ln.strip()]
                important_kw = ("fatal", "check failed", "out of memory", "missing x server",
                                "failed to create", "in use", "shared libraries", "cannot open",
                                "no such file", "permission denied", "address already in use",
                                "error:net", "proxy", "crash", "aborted", "signal")
                dbus_noise = ("failed to connect to the bus", "could not parse server address",
                              "error:bus.cc", "dbus")
                key_lines = [ln for ln in lines if any(k in ln.lower() for k in important_kw)
                             and not any(k in ln.lower() for k in dbus_noise)]
                other = [ln for ln in lines if not any(k in ln.lower() for k in dbus_noise)]
                picked = []
                for ln in key_lines + other[-12:]:
                    if ln not in picked:
                        picked.append(ln)
                txt = " | ".join(picked)
                if txt:
                    parts.append("Chrome 输出: " + txt[-limit:])
        except Exception:
            pass
        if sys.platform.startswith("linux"):
            disp = os.environ.get("DISPLAY") or ""
            m = re.match(r"^:(\d+)", disp)
            if not disp:
                parts.append("DISPLAY 未设置（Xvfb 没起来）")
            elif m and not _x_server_alive("/tmp/.X11-unix/X" + m.group(1)):
                parts.append("DISPLAY=%s 对应的 X 套接字无法连接（Xvfb 未运行）" % disp)
        return "；".join(parts)

    def start(self):
        self.close()
        ensure_xvfb(self.log)
        pathlib.Path(self.profile_dir).mkdir(parents=True, exist_ok=True)
        # 清掉上次异常退出留下的单例锁文件；残留的锁会让 Chrome 认为配置目录被占用而直接退出
        for name in ("SingletonLock", "SingletonSocket", "SingletonCookie"):
            try:
                p = os.path.join(self.profile_dir, name)
                if os.path.lexists(p):
                    os.remove(p)
            except Exception:
                pass
        self.port = free_port()
        args = [
            self.chrome_path,
            "--remote-debugging-port=%d" % self.port,
            "--user-data-dir=%s" % self.profile_dir,
            "--no-first-run",
            "--no-default-browser-check",
            "--disable-blink-features=AutomationControlled",
            "--disable-background-timer-throttling",
            "--disable-renderer-backgrounding",
            "--window-size=1366,900",
            "--lang=zh-CN",
            # ---- 控制内存占用：关掉用不到的扩展/同步/翻译/后台网络（保留默认渲染与 JS 能力，确保过 Cloudflare 验证） ----
            "--disable-extensions",
            "--disable-component-update",
            "--disable-background-networking",
            "--disable-sync",
            "--disable-default-apps",
            "--disable-translate",
            "--mute-audio",
            "--metrics-recording-only",
            "--disk-cache-size=67108864",
        ]
        # 代理：默认强制直连，不读容器/系统里的 http_proxy 等变量（格式非法时 Chrome 会直接退出，
        # 指向海外机房 IP 时代理出口也过不了 Cloudflare 验证）；需要走代理时设置 HW_PROXY 显式指定
        hw_proxy = (os.environ.get("HW_PROXY") or "").strip()
        if hw_proxy:
            args.append("--proxy-server=" + hw_proxy)
        else:
            args.append("--no-proxy-server")
        if sys.platform.startswith("linux"):
            # 容器里没有 /dev/shm 限制与 user namespace 沙箱；Linux 下必须在 Xvfb 等虚拟显示里以「有界面」模式运行
            args.extend(["--no-sandbox", "--disable-dev-shm-usage"])
            if not os.environ.get("DISPLAY"):
                self.log("警告：Linux 下未设置 DISPLAY，Chrome 无法以有界面模式启动；请用 start-solver.sh 或在容器中运行")
        args.append("about:blank")
        # Chrome 的 stderr 留到临时文件里，启动失败时把末尾几行带进日志
        self.err_path = os.path.join(tempfile.gettempdir(), "hwsolver-chrome-stderr.log")
        self._err_f = open(self.err_path, "wb")
        # 从 Chrome 子进程环境里摘掉代理与 DBus 变量：
        # 代理变量会改变 Chrome 出口（或被解析成非法地址），DBus 变量在 NAS 容器里指向无效总线，
        # 会产生大量非致命的 'Could not parse server address' 噪声并掩盖真正的失败原因
        child_env = dict(os.environ)
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy",
                  "DBUS_SESSION_BUS_ADDRESS", "DBUS_SYSTEM_BUS_ADDRESS"):
            child_env.pop(k, None)
        # Xvfb 可能在两次请求之间被 OOM 杀掉且套接字残留；Chrome 因 Missing X server
        # 退出时强制重启 Xvfb 再试一次，避免一次显示故障导致求解彻底失败
        for attempt in range(2):
            self.proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=self._err_f, env=child_env)
            ws_url = None
            for _ in range(60):
                time.sleep(0.25)
                try:
                    with _direct_opener().open("http://127.0.0.1:%d/json" % self.port, timeout=2) as r:
                        tabs = json.load(r)
                    for t in tabs:
                        if t.get("type") == "page" and t.get("webSocketDebuggerUrl"):
                            ws_url = t["webSocketDebuggerUrl"]
                            break
                    if ws_url:
                        break
                except Exception:
                    if self.proc.poll() is not None:
                        hint = self._err_tail()
                        if attempt == 0 and "Missing X server" in hint:
                            self.log("Chrome 因 X 显示不可用退出，强制重启 Xvfb 后重试")
                            ensure_xvfb(self.log, force=True)
                            break
                        raise RuntimeError("Chrome 启动后立即退出（exit=%s）%s" % (
                            self.proc.returncode, ("：" + hint) if hint else ""))
            if ws_url:
                break
        if not ws_url:
            raise RuntimeError("Chrome 调试端口未就绪")
        self.ws = _ws_connect_direct(ws_url, timeout=10)
        self.mid = 0
        self.send("Page.enable")
        self.send("Network.enable")

    # ---------- cdp helpers ----------
    def _recv(self, timeout):
        if timeout <= 0:
            return None
        try:
            self.ws.settimeout(min(timeout, 0.5))
            raw = self.ws.recv()
        except websocket.WebSocketTimeoutException:
            return None
        except Exception:
            return None
        if not raw:
            return None
        try:
            return json.loads(raw)
        except Exception:
            return None

    def pump(self, duration):
        end = time.time() + duration
        while time.time() < end:
            msg = self._recv(end - time.time())
            if msg:
                self.events.append(msg)
                self._track(msg)

    def _track(self, msg):
        if msg.get("method") == "Network.responseReceived":
            p = msg.get("params") or {}
            resp = p.get("response") or {}
            if p.get("type") == "Document":
                self.last_doc = (resp.get("status"), resp.get("headers") or {}, resp.get("url") or "")

    def send(self, method, params=None, timeout=20):
        self.mid += 1
        i = self.mid
        self.ws.send(json.dumps({"id": i, "method": method, "params": params or {}}))
        deadline = time.time() + timeout
        while True:
            left = deadline - time.time()
            if left <= 0:
                raise TimeoutError("CDP 命令超时: %s" % method)
            msg = self._recv(left)
            if not msg:
                continue
            if msg.get("id") == i:
                if "error" in msg:
                    raise RuntimeError("CDP %s 失败: %s" % (method, msg["error"]))
                return msg.get("result") or {}
            self.events.append(msg)
            self._track(msg)

    def eval(self, expr):
        r = self.send("Runtime.evaluate", {"expression": expr, "returnByValue": True, "awaitPromise": True})
        return (r.get("result") or {}).get("value")

    def click(self, x, y):
        try:
            for typ in ("mousePressed", "mouseReleased"):
                self.send("Input.dispatchMouseEvent", {"type": typ, "x": float(x), "y": float(y), "button": "left", "clickCount": 1}, timeout=8)
            return True
        except Exception:
            return False

    def turnstile_rect(self):
        """通过 CDP DOM 树定位 Cloudflare Turnstile iframe 的位置。
        Turnstile 的内部结构挂在闭包（closed）shadow root 上，页面 JS 查不到；
        CDP 的 DOM.getDocument(pierce=True) 能从浏览器内部穿透。
        注意：闭包 shadow 树里的节点 getBoxModel 会报 'Could not compute box model'，
        因此用 DOM.resolveNode 拿到页面 JS 对象后调 getBoundingClientRect。"""
        try:
            doc = self.send("DOM.getDocument", {"depth": -1, "pierce": True}, timeout=15)
            target = self._find_cf_iframe(doc.get("root") or {})
            if not target:
                return None
            # 路线 1：resolveNode 成页面元素，getBoundingClientRect 取视口坐标
            try:
                rn = self.send("DOM.resolveNode", {"nodeId": target.get("nodeId")}, timeout=10)
                oid = (rn.get("object") or {}).get("objectId")
                if oid:
                    fn = ("function(el){ var r = el.getBoundingClientRect();"
                          " if (!r || r.width < 10 || r.height < 10) return null;"
                          " return JSON.stringify({x: Math.round(r.left + 30),"
                          " y: Math.round(r.top + r.height / 2),"
                          " w: Math.round(r.width), h: Math.round(r.height)}); }")
                    rr = self.send("Runtime.callFunctionOn",
                                   {"objectId": oid, "functionDeclaration": fn,
                                    "returnByValue": True}, timeout=10)
                    v = (rr.get("result") or {}).get("value")
                    if v:
                        return json.loads(v)
            except Exception:
                pass
            # 路线 2：getBoxModel（对可见的浅层节点通常可用）
            box = self.send("DOM.getBoxModel", {"nodeId": target.get("nodeId")}, timeout=10)
            quad = (box.get("model") or {}).get("content") or []
            if len(quad) < 8:
                return None
            xs = quad[0::2]
            ys = quad[1::2]
            left, right = min(xs), max(xs)
            top, bottom = min(ys), max(ys)
            if right - left < 10 or bottom - top < 10:
                return None
            return {"x": int(left + 30), "y": int(top + (bottom - top) / 2),
                    "w": int(right - left), "h": int(bottom - top)}
        except Exception:
            return None

    def _find_cf_iframe(self, node):
        try:
            # 只认 IFRAME 元素：api.js 的 <script src> 也带 challenges.cloudflare.com，
            # 不能仅凭 src 属性匹配，否则会点在脚本节点上
            if node.get("nodeName") == "IFRAME":
                attrs = node.get("attributes") or []
                for i in range(0, len(attrs) - 1, 2):
                    if attrs[i] == "src" and "challenges.cloudflare.com" in attrs[i + 1]:
                        return node
            for c in (node.get("children") or []):
                r = self._find_cf_iframe(c)
                if r:
                    return r
            for c in (node.get("shadowRoots") or []):
                r = self._find_cf_iframe(c)
                if r:
                    return r
            cd = node.get("contentDocument")
            if cd:
                r = self._find_cf_iframe(cd)
                if r:
                    return r
        except Exception:
            pass
        return None

    # ---------- main entry ----------
    def fetch(self, url, timeout_s, warmup=True, dwell_s=0.0):
        """打开 url 并等验证通过，返回 (status, final_url, headers, html, cookies, ua, passed)。
        一直等到超时；中途不再重载（重载会打断 Cloudflare 正在进行中的验证，慢机器上更易卡死）。"""
        self.events = []
        self.last_doc = None
        t0 = time.time()
        # 预热导航：先访问同站首页，再带 Referer 跳目标页。
        # 吴签镜像等站点会把「无会话/无 Referer 的直跳搜索请求」302 回首页。
        m0 = re.match(r"^(https?://[^/]+)", url)
        origin = (m0.group(1) + "/") if m0 else ""
        ref = origin
        if warmup and origin and url.rstrip("/") != origin.rstrip("/"):
            try:
                self.send("Page.navigate", {"url": origin, "referrer": origin}, timeout=15)
                hw_t = time.time()
                while time.time() - hw_t < 8:
                    self.pump(MAX_BODY_POLL)
                    try:
                        v = self.eval(INFO_JS)
                        info = json.loads(v) if v else {}
                    except Exception:
                        info = {}
                    if info.get("ready") == "complete" and info.get("len", 0) > 20:
                        break
                # 停留 dwell 秒：让页面上异步的脚本（广告/探针）跑完、信任 Cookie 下发
                if dwell_s > 0:
                    dwell_t = time.time()
                    while time.time() - dwell_t < dwell_s:
                        self.pump(0.5)
            except Exception:
                pass
        self.send("Page.navigate", {"url": url, "referrer": ref}, timeout=15)
        passed = False
        info = {}
        clicked_at = 0.0
        last_note = 0
        while time.time() - t0 < timeout_s:
            self.pump(MAX_BODY_POLL)
            try:
                v = self.eval(INFO_JS)
                info = json.loads(v) if v else {}
            except Exception:
                info = {}
            if info.get("ready") == "complete" and not info.get("cf") and info.get("len", 0) > 20:
                passed = True
                break
            # 若出现 Turnstile / 人机验证 iframe，自动点一下复选框（每 5 秒最多一次）
            if info.get("cf") and time.time() - clicked_at > 5:
                try:
                    rect = None
                    fr = self.eval(FRAME_JS)
                    if fr:
                        try:
                            rect = json.loads(fr)
                        except Exception:
                            rect = None
                    if not rect:
                        # Turnstile 用闭包 shadow root，页面 JS 查不到；改用 CDP DOM 树穿透定位
                        rect = self.turnstile_rect()
                    if rect and self.click(rect.get("x", 0), rect.get("y", 0)):
                        clicked_at = time.time()
                        self.log("检测到人机验证框，已自动点击 (%d,%d) 区域 %dx%d" % (
                            rect.get("x", 0), rect.get("y", 0), rect.get("w", 0), rect.get("h", 0)))
                except Exception:
                    pass
            # 每 10 秒记一次进度，便于区分「一直在验证」和「卡死」
            note = int(time.time() - t0) // 10
            if note > last_note and note >= 1:
                last_note = note
                self.log("验证等待中（%ds，title=%r，文本=%d字，iframe=%r，turnstile=%s）" % (
                    int(time.time() - t0), str(info.get("t", ""))[:40], info.get("len", 0) or 0,
                    info.get("ifr", "") or "", "有" if info.get("ts") else "无"))
        # 收尾：等 document 完成
        if passed:
            for _ in range(12):
                try:
                    v = self.eval(INFO_JS)
                    info = json.loads(v) if v else info
                except Exception:
                    pass
                if info.get("ready") == "complete":
                    break
                self.pump(0.25)

        # 重定向追逐：很多站点在页面加载完后再用 JS/iframe 通知跳转（如吴签的
        # 网址安全中心 -> 镜像搜索）。继续监视 URL 变化，直到地址稳定数秒。
        if passed and time.time() - t0 < timeout_s:
            last_url = info.get("url") or url
            stable = 0.0
            chase_t = time.time()
            chase_budget = min(15.0, max(4.0, timeout_s - (time.time() - t0) - 2.0))
            while time.time() - chase_t < chase_budget:
                self.pump(0.4)
                try:
                    v = self.eval(INFO_JS)
                    cur = json.loads(v) if v else {}
                except Exception:
                    cur = {}
                if cur:
                    info = cur
                cur_url = info.get("url") or last_url
                if cur_url != last_url:
                    self.log("检测到 JS 跳转 -> %s" % cur_url[:100])
                    last_url = cur_url
                    stable = 0.0
                    # 等新页面加载完成
                    for _ in range(16):
                        try:
                            v = self.eval(INFO_JS)
                            c2 = json.loads(v) if v else {}
                        except Exception:
                            c2 = {}
                        if c2:
                            info = c2
                        if info.get("ready") == "complete":
                            break
                        self.pump(0.25)
                else:
                    stable += 0.45
                    if stable >= 2.2 and info.get("ready") == "complete":
                        break

        html = ""
        try:
            html = self.eval(HTML_JS) or ""
        except Exception:
            pass
        final_url = info.get("url") or url
        ua = ""
        try:
            ua = self.eval("navigator.userAgent") or ""
        except Exception:
            pass
        cookies = []
        try:
            raw = self.send("Network.getAllCookies", timeout=10).get("cookies", [])
            host = _host_of(final_url)
            for c in raw:
                d = (c.get("domain") or "").lstrip(".").lower()
                if d and (host == d or host.endswith("." + d)):
                    cookies.append({
                        "name": c.get("name", ""),
                        "value": c.get("value", ""),
                        "domain": c.get("domain", ""),
                        "path": c.get("path", "/"),
                        "expires": c.get("expires", -1),
                        "httpOnly": bool(c.get("httpOnly")),
                        "secure": bool(c.get("secure")),
                    })
        except Exception:
            pass
        status = 200
        headers = {"content-type": "text/html; charset=UTF-8"}
        if self.last_doc:
            status = self.last_doc[0] or status
            if isinstance(self.last_doc[1], dict):
                headers = {str(k).lower(): str(v) for k, v in self.last_doc[1].items()}
        return status, final_url, headers, html, cookies, ua, passed


def _host_of(u):
    try:
        h = u.split("://", 1)[1].split("/", 1)[0].split("?")[0]
        if "@" in h:
            h = h.split("@", 1)[1]
        if ":" in h:
            h = h.split(":", 1)[0]
        return h.lower()
    except Exception:
        return ""


def _proxy_env_summary():
    """列出环境里的代理变量（隐藏凭据），用于排查容器被注入代理的情况。"""
    items = []
    for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        v = (os.environ.get(k) or "").strip()
        if v:
            items.append("%s=%s" % (k, re.sub(r"//[^/@]+@", "//***@", v)))
    return "；".join(items) if items else "无"


def _ws_connect_direct(ws_url, timeout=10):
    """连接本机 Chrome 的调试端口时不走代理环境变量。
    websocket-client 即使传了 http_no_proxy，在没有显式代理主机时仍会读 http_proxy 环境变量，
    被注入代理的容器里会连到代理而不是 127.0.0.1，因此这里临时摘掉代理变量再连接。"""
    keys = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy")
    saved = {k: os.environ.pop(k) for k in keys if k in os.environ}
    try:
        return websocket.create_connection(ws_url, timeout=timeout)
    finally:
        os.environ.update(saved)


def _direct_opener():
    """不读取代理环境变量，直接发起连接。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _egress_trace():
    """求解失败时记录出口与时间信息，方便判断是出口 IP 还是本机时钟问题。"""
    out = []
    try:
        req = urllib.request.Request("https://www.cloudflare.com/cdn-cgi/trace",
                                     headers={"User-Agent": "Mozilla/5.0"})
        with _direct_opener().open(req, timeout=5) as r:
            txt = r.read().decode("utf-8", "replace")
        kv = dict(line.split("=", 1) for line in txt.splitlines() if "=" in line)
        for k in ("ip", "loc", "colo", "warp", "tls"):
            if kv.get(k):
                out.append("%s=%s" % (k, kv[k]))
    except Exception as e:
        out.append("trace 获取失败: %s" % e)
    return "直连出口 " + " ".join(out)


class Solver:
    def __init__(self, args):
        self.args = args
        self.lock = threading.Lock()
        self.chrome = None
        self._fallback_used = False

    def log(self, msg):
        if self.args.quiet:
            return
        sys.stdout.write("[%s] %s\n" % (time.strftime("%H:%M:%S"), msg))
        sys.stdout.flush()

    def ensure_chrome(self):
        if self.chrome and self.chrome.alive():
            return self.chrome
        if self.chrome:
            self.chrome.close()
        self.chrome = ChromeSession(self.args.chrome_path, self.args.profile, self.log)
        try:
            self.chrome.start()
        except Exception as e:
            # 配置目录如果落在 NAS 共享卷/特殊文件系统上（不支持 Chrome 需要的文件锁等），
            # 退到容器/系统临时目录再试一次，此时 Cookie 不持久化，但至少能正常求解
            if self._fallback_used:
                raise
            self._fallback_used = True
            fb = os.path.join(tempfile.gettempdir(), "hwsolver-profile")
            self.log("配置目录启动失败（%s），改用临时配置目录 %s 重试" % (e, fb))
            try:
                self.chrome = ChromeSession(self.args.chrome_path, fb, self.log)
                self.chrome.start()
                self.args.profile = fb
            except Exception as e2:
                raise RuntimeError("%s；改用临时配置目录仍失败: %s" % (e, e2))
        self.log("Chrome 已启动（配置目录 %s）" % self.chrome.profile_dir)
        return self.chrome

    def solve(self, url, timeout_s, warmup=True, dwell_s=0.0):
        with self.lock:
            start_ms = int(time.time() * 1000)
            try:
                ch = self.ensure_chrome()
                status, final_url, headers, html, cookies, ua, passed = ch.fetch(url, timeout_s, warmup=warmup, dwell_s=dwell_s)
            except Exception as e:
                self.log("求解异常: %s: %s" % (type(e).__name__, e))
                if self.chrome:
                    self.chrome.close()
                return {
                    "status": "error",
                    "message": "hwsolver error: %s" % e,
                    "solution": {"url": url, "status": 0, "headers": {}, "response": "", "cookies": [], "userAgent": ""},
                    "startTimestamp": start_ms,
                    "endTimestamp": int(time.time() * 1000),
                    "version": VERSION,
                }
            elapsed = time.time() - start_ms / 1000.0
            looks_challenge = bool(_CHALLENGE_RE.search((html or "")[:20000]))
            # 关键：即使 HTTP 200，只要页面仍是验证页（如 ACGNX/吴签的托管验证），也必须算失败
            ok = bool(passed) and status == 200 and len(html or "") > 200 and not looks_challenge
            if ok:
                self.log("通过 %s -> %d, %d 字节, %.1fs, cookies=%d" % (url[:80], status, len(html), elapsed, len(cookies)))
                return {
                    "status": "ok",
                    "message": "hwsolver: challenge solved",
                    "solution": {
                        "url": final_url,
                        "status": status,
                        "headers": headers,
                        "response": html,
                        "cookies": cookies,
                        "userAgent": ua,
                    },
                    "startTimestamp": start_ms,
                    "endTimestamp": int(time.time() * 1000),
                    "version": VERSION,
                }
            tm = re.search(r"<title[^>]*>(.*?)</title>", (html or "")[:20000], re.S | re.I)
            ttl = re.sub(r"\s+", " ", tm.group(1)).strip()[:60] if tm else ""
            self.log("失败 %s -> %d, %d 字节, %.1fs（仍停留在验证页：title=%r，判定来源=%s）" % (
                url[:80], status, len(html or ""), elapsed, ttl, "页面仍为验证页" if not passed else "返回内容疑似验证页"))
            self.log("环境自检：UTC=%s；%s" % (
                time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), _egress_trace()))
            return {
                "status": "error",
                "message": "hwsolver: challenge not solved within %.1f seconds" % timeout_s,
                "solution": {
                    "url": final_url,
                    "status": status,
                    "headers": headers,
                    "response": html,
                    "cookies": cookies,
                    "userAgent": ua,
                },
                "startTimestamp": start_ms,
                "endTimestamp": int(time.time() * 1000),
                "version": VERSION,
            }


SOLVER = None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):
        if SOLVER and not SOLVER.args.quiet:
            sys.stdout.write("[%s] %s %s\n" % (time.strftime("%H:%M:%S"), self.command, self.path))
            sys.stdout.flush()

    def _json(self, code, obj):
        data = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        data = (VERSION + " is ready!").encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "text/plain; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            body = json.loads(raw.decode("utf-8", "ignore") or "{}")
        except Exception:
            self._json(400, {"status": "error", "message": "bad json", "version": VERSION})
            return
        cmd = body.get("cmd") or ""
        if cmd != "request.get":
            self._json(200, {"status": "error", "message": "unsupported cmd: %s" % cmd, "version": VERSION})
            return
        url = body.get("url") or ""
        if not url.startswith("http"):
            self._json(200, {"status": "error", "message": "bad url", "version": VERSION})
            return
        timeout_ms = body.get("maxTimeout") or body.get("max_timeout") or 45000
        try:
            timeout_s = float(timeout_ms) / 1000.0
        except Exception:
            timeout_s = 45.0
        timeout_s = max(10.0, min(timeout_s, DEFAULT_TIMEOUT))
        warmup = body.get("warmup")
        if warmup is None: warmup = True
        try: dwell_s = float(body.get("dwell_ms") or 0) / 1000.0
        except Exception: dwell_s = 0.0
        out = SOLVER.solve(url, timeout_s, warmup=warmup, dwell_s=dwell_s)
        self._json(200, out)


def main():
    ap = argparse.ArgumentParser(description="hwsolver：真实 Chrome 网页求解服务（有界面模式）")
    ap.add_argument("--host", default="0.0.0.0", help="监听地址，默认 0.0.0.0（局域网可访问）")
    ap.add_argument("--port", type=int, default=8191, help="监听端口，默认 8191")
    ap.add_argument("--chrome", dest="chrome_path", default="", help="Chrome 可执行文件路径，默认自动查找")
    ap.add_argument("--profile", default="", help="Chrome 配置目录，默认放在用户目录下的 hwsolver/chrome-profile")
    ap.add_argument("--quiet", action="store_true")
    args = ap.parse_args()
    if not args.profile:
        base = os.environ.get("LOCALAPPDATA") or os.environ.get("APPDATA") or str(pathlib.Path.home())
        args.profile = os.path.join(base, "hwsolver", "chrome-profile")
    args.chrome_path = find_chrome(args.chrome_path)
    if not args.chrome_path:
        sys.stderr.write("找不到 Chrome 或 Edge，请用 --chrome 指定路径，或设置环境变量 CHROME_PATH\n")
        return 2
    global SOLVER
    SOLVER = Solver(args)
    class Server(ThreadingHTTPServer):
        daemon_threads = True
        request_queue_size = 64  # 多个插件同时请求时排队，不丢连接

    srv = Server((args.host, args.port), Handler)
    print("hwsolver 已启动：%s  (Chrome: %s)" % (VERSION, args.chrome_path))
    print("监听地址：http://0.0.0.0:%d" % args.port)
    print("运行环境：%s/%s，DISPLAY=%s，配置目录=%s" % (
        sys.platform, os.uname().machine if hasattr(os, "uname") else "?", os.environ.get("DISPLAY", ""), args.profile))
    _hp = (os.environ.get("HW_PROXY") or "").strip()
    print("代理：环境变量 %s；Chrome %s（子进程环境已清除代理与 DBUS 变量）" % (
        _proxy_env_summary(),
        ("走 HW_PROXY=%s" % re.sub(r"//[^/@]+@", "//***@", _hp)) if _hp else "强制直连"))
    print("在 Muvyo 各插件的求解器地址栏里填 http://<局域网IP>:%d 即可。" % args.port)
    print("首次请求会打开一个 Chrome 窗口（或 Xvfb 虚拟显示），请保持运行；Ctrl+C 退出。")
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\n正在退出…")
    finally:
        if SOLVER and SOLVER.chrome:
            SOLVER.chrome.close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
