#!/usr/bin/env python3
"""每日域名巡检与插件自动完善。

做什么：
1. 从各站点的官方发布页 / 接口发现最新可用域名（SeedHub 发布页接口、吴签地址发布页、
   无极地址发布页；其余站点只探测已有候选）。
2. 探测 sites.json 中所有候选域名的状态（ok / blocked / down / hijacked）。
3. 把新发现的、属于该站点家族且能访问的域名补进 sites.json，并同步到对应插件：
   manifest 的 permissions.domains / capabilities.search.link_hosts、源码里的
   SITE_HOSTS / FALLBACK_BASES / SEARCH_BASES 数组，同时递增补丁版本号。
4. 有签名凭据（mv_addon.py、muvyo-signing.json、repo-signing.pem）且存在 src/ 时，
   自动重新签名改动的插件并重签仓库索引（先统一 LF 再签）。
5. 输出 Markdown 报告；没有任何实际变化时不修改文件。

设计原则：
- 默认只增：旧域名可能仍被旧令牌引用，不因单次探测失败就删除。
- 连续确认才剔除：同一域名连续多天被判 hijacked（跳站外或页面特征不符，且官方发布页
  未再列出），才从候选与插件白名单移除，并自动升版重签；阈值由 HIJACKED_DAYS 控制。
- 官方镜像自愈：当前域名 down/hijacked，而官方发布页给出探测为 ok 的镜像时，
  自动切换 current 与插件默认地址、升级本地缓存键并升版发布；机房出口被误判时不触发。
- 搜索页实测：对配置了 search_probe 的站点额外请求一次搜索页，识别停放页与 HTTP 503
  等搜索层故障（403/验证页只算 unknown，不据此删域名）；有实测可用的镜像时自动切换。
- 403 / 429 / Cloudflare 验证页 / 5xx 视为 blocked（可能只是需要验证），不当作失效；
  只有连接失败、404/410、跳出白名单、页面特征不符才视为 down / hijacked。
- 发现源被 Cloudflare 拦住时不会误判，脚本继续用 sites.json 里已有候选；本机带 Chrome
  时可加 --chrome 用真实浏览器读取 SeedHub 发布页接口。
"""
import argparse
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITES_FILE = ROOT / "sites.json"
SRC_DIR = ROOT / "src"
PLUGINS_DIR = ROOT / "plugins"

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 12
MAX_BODY = 300_000
# 同一域名连续被判 hijacked 达到这个天数才从候选与插件白名单剔除，避免单次波动误删
HIJACKED_DAYS = max(2, int(os.environ.get("DAILY_UPDATE_HIJACKED_DAYS") or "3"))
# GitHub Actions 等机房网络的出口容易被站点反爬拦截，判定要更保守
IN_CI = os.environ.get("GITHUB_ACTIONS") == "true"

# 每个站点的域名家族规则：只有匹配该正则的主机才允许自动加入白名单，避免被第三方页面
# 里的推广链接带偏。js_hosts / js_bases 是源码里的域名数组变量名。
PLUGIN_RULES = {
    "hwands.seedhub": {
        "family": r"^(?:www\.)?(?:seedhub|seedog|seeduck|hubdog|sidhub)\.(?:cc|top|icu|pro)$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": ["FALLBACK_BASES"],
        "exclude": ["keepshare.cc", "www.keepshare.cc"],
        "search_probe": {
            "path": "/s/{q}/", "keyword": "test",
            "ok": [r"/movies/\d+/"], "bad_status": [503],
        },
    },
    "hwands.wuji": {
        "family": (r"^(?:www\.)?(?:[a-z0-9-]+\.)*"
                   r"(?:cili\.(?:uk|info|cam|st)|wuji\.me|xcili\.net|"
                   r"\d*cili\.(?:net|com|cc)|(?:1[38]|7|6|9|0)?mag\.net|8ci\.li|0ci\.li|xn--mag-zna\.net)$"),
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": ["SEARCH_BASES"],
        "exclude": ["viayoo.com", "www.viayoo.com"],
        "search_probe": {
            "path": "/search?q={q}", "keyword": "test",
            "ok": [r'class="result-title"'], "bad_status": [503],
        },
    },
    "hwands.wuqian": {
        "family": r"^(?:www\.)?wuqian[a-z0-9]*\.(?:cc|top|org|net)$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": [],
        "exclude": ["wqfabu.cc", "www.wqfabu.cc"],
        # 搜索页实测：200+结果卡片视为可用；503/停放页视为搜索层故障；CF 403 只算待验证
        "search_probe": {
            "path": "/search?keyword={q}",
            "keyword": "test",
            "ok": [r"panel-title link"],
            "home": [r'id="search-form"'],
            "bad_status": [503],
            "fallback_hosts": ["wuqianso.org", "wuqiandb.cc"],
        },
    },
    "hwands.acgnx": {
        "family": r"^(?:www\.)?share\.acgnx\.(?:cc|net|se)$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": ["FALLBACK_BASES"],
        "exclude": [],
        "search_probe": {
            "path": "/search.php?keyword={q}", "keyword": "test",
            "ok": [r"show-[0-9a-f]{40}\.html"], "bad_status": [503],
        },
    },
    "hwands.dmhy": {
        "family": r"^(?:www\.)?(?:share\.)?dmhy\.org$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": [],
        "exclude": [],
        "search_probe": {
            "path": "/topics/list?keyword={q}", "keyword": "test",
            "ok": [r"/topics/view/"], "bad_status": [503],
        },
    },
    "hwands.mikan": {
        "family": r"^(?:www\.)?(?:mikanani\.me|mikanime\.tv)$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": [],
        "exclude": [],
        # 该插件 DEFAULT_BASE 专指主站 HTML 入口，RSS 入口另由 RSS_BASE 指定，不可与 current 强行同步
        "sync_default": False,
        "search_probe": {
            "path": "/RSS/Search?searchstr={q}", "keyword": "test",
            "ok": [r"<rss[\s>]"], "bad_status": [503],
        },
    },
    "hwands.dyg22": {
        "family": r"^(?:www\.|m\.|dl\d+\.)?dyg22\.com$",
        "js_hosts": ["SITE_HOSTS"],
        "js_bases": [],
        "exclude": [],
        "search_probe": {
            "path": "/search.php?s={q}", "keyword": "test",
            "ok": [r'class="item-list"'], "bad_status": [503],
        },
    },
    "hwands.telegram": {
        "family": r"^(?:www\.)?(?:t\.me|telegram\.me|telegra\.ph)$",
        "js_hosts": [],
        "js_bases": [],
        "exclude": [],
    },
}


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def today_str():
    return datetime.now().strftime("%Y-%m-%d")


def normalize_host(value):
    """把发布页里的主机名规范成小写 ASCII（中文域名转 punycode）。"""
    value = str(value or "").strip().strip(".").lower()
    if not value or "/" in value or " " in value:
        return ""
    try:
        if any(ord(c) > 127 for c in value):
            value = value.encode("idna").decode("ascii")
    except Exception:
        return ""
    if not re.fullmatch(r"[a-z0-9.-]+", value) or "." not in value:
        return ""
    return value


def host_of(url):
    try:
        return (urllib.parse.urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def http_get(url, timeout=TIMEOUT, follow=True, max_redirects=5):
    """返回 (status, body, final_url, note)。status=0 表示连接层失败。"""
    current = url
    for _ in range(max_redirects + 1):
        req = urllib.request.Request(current, headers={
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/json,application/xml;q=0.9,*/*;q=0.8",
        })
        try:
            with OPENER.open(req, timeout=timeout) as resp:
                status = resp.status
                body = resp.read(MAX_BODY).decode("utf-8", errors="ignore")
                location = resp.headers.get("Location", "")
        except urllib.error.HTTPError as exc:
            status = exc.code
            location = exc.headers.get("Location", "") if exc.headers else ""
            try:
                body = exc.read(MAX_BODY).decode("utf-8", errors="ignore")
            except Exception:
                body = ""
        except Exception as exc:
            return 0, "", current, f"{type(exc).__name__}: {exc}"

        if follow and status in (301, 302, 303, 307, 308) and location:
            current = urllib.parse.urljoin(current, location)
            continue
        if not follow and status in (301, 302, 303, 307, 308) and location:
            return status, location, current, f"HTTP {status}"
        return status, body, current, f"HTTP {status}"
    return 0, "", current, "重定向次数过多"


def has_strong_challenge(body):
    """明确的浏览器验证页（Cloudflare / DDoS-Guard / Incapsula 等）。"""
    s = (body or "")[:30000]
    return bool(re.search(
        r"<title>\s*(?:Just a moment|请稍候|Attention Required|Checking your browser|Verifying you are human"
        r"|正在验证|安全验证|访问验证|人机验证)"
        r"|cdn-cgi/challenge-platform|cf-browser-verification|__cf_chl_opt|window\._cf_chl_opt|cf-please-wait"
        r"|/letscha/challenge|challenges\.cloudflare\.com|cf-turnstile|/cdn-cgi/chl"
        r"|ddos-guard\.net|DDoS-Guard|_Incapsula_Resource", s, re.I))


def has_soft_block_marker(body):
    """页面上出现验证/限流文案时才使用的弱标记（正常页面也可能带 captcha 脚本，所以只在特征不匹配时参考）。"""
    s = (body or "")[:30000]
    return bool(re.search(
        r"enable javascript|please enable javascript|请开启\s*javascript|请启用\s*javascript|需要开启\s*javascript"
        r"|recaptcha|hcaptcha|geetest|turnstile|captcha"
        r"|your request was blocked|request was blocked|too many requests"
        r"|请求过于频繁|访问过于频繁|非法请求|访问受限|请完成验证|完成安全验证|人机验证|检查浏览器"
        r"|Access Denied|403 Forbidden", s, re.I))


def is_challenge(body):
    return has_strong_challenge(body)


def classify(url, site_cfg):
    """探测一个候选地址或候选域名的根路径，返回 (status, detail)。"""
    expected_path = site_cfg.get("probe_path") or "/"
    if not url.endswith(expected_path):
        url = url.rstrip("/") + expected_path
    status, body, final, note = http_get(url)
    if status == 0:
        return "down", note
    if status in (401, 403, 429):
        return "blocked", note
    if status >= 500:
        return "blocked", note
    if status in (404, 410):
        return "down", note
    if status != 200:
        return "blocked", note
    allowed = [str(h).lower() for h in site_cfg.get("allowed_hosts", [])]
    final_host = host_of(final)
    if allowed and final_host not in allowed:
        return "hijacked", f"跳转到非白名单域名 {final_host}"
    if is_challenge(body):
        return "blocked", "Cloudflare 验证页"
    patterns = site_cfg.get("expect", [])
    if patterns and not any(re.search(str(p), body, re.I) for p in patterns):
        # 机房出口常遇到返回 200 的拦截页 / JS 验证页，先按拦截处理，避免误报成域名被占用
        if has_soft_block_marker(body) or len((body or "").strip()) < 1500:
            return "blocked", f"疑似人机验证或拦截页（{len(body or '')} 字节）"
        return "hijacked", "页面内容不符合站点特征"
    return "ok", "HTTP 200"


def probe_host_is_usable(host, site_cfg):
    """发现到的新域名是否值得纳入白名单：能解析并响应即可（被 CF 拦也算有效，站点本身存在）。"""
    status, detail = classify("https://" + host + "/", site_cfg)
    return status in ("ok", "blocked"), status, detail


def probe_search(host, rule, family=None):
    """实测域名的搜索页，返回 (state, detail)：ok（拿到结果特征）/ bad（503、停放页等搜索层故障）/ unknown（需浏览器验证，不能据此判死）。"""
    sp = rule.get("search_probe")
    if not sp:
        return "unknown", "未配置搜索页实测"
    q = urllib.parse.quote(str(sp.get("keyword") or "test"))
    url = "https://" + host + str(sp.get("path") or "/search?keyword={q}").format(q=q)
    status, body, final, note = http_get(url, timeout=TIMEOUT)
    if has_strong_challenge(body):
        return "unknown", f"搜索页为验证页（HTTP {status}）"
    if status in (sp.get("bad_status") or []):
        return "bad", f"搜索页 HTTP {status}（{len(body or '')} 字节）"
    if status == 200:
        final_host = host_of(final)
        if final_host and re.sub(r"^www\.", "", final_host) != re.sub(r"^www\.", "", host):
            if family and family.match(final_host):
                return "unknown", f"搜索页跳转到同家族镜像 {final_host}"
            return "bad", f"搜索页跳转到站外 {final_host}"
        if any(re.search(p, body, re.I) for p in (sp.get("ok") or [])):
            return "ok", "搜索页返回结果特征"
        if any(re.search(p, body, re.I) for p in (sp.get("home") or [])):
            return "unknown", "搜索页被送回首页"
        if re.search(r"没有找到|暂无结果|无相关结果|无结果|没有搜索结果|0\s*条结果|No results found", body, re.I):
            return "unknown", "搜索页无匹配结果"
        if has_soft_block_marker(body) or len((body or "").strip()) < 1500:
            return "unknown", "搜索页疑似拦截页"
        return "bad", f"搜索页内容不符（{len(body or '')} 字节，非结果页）"
    return "unknown", f"搜索页 HTTP {status}"


# ---------------- 域名发现 ----------------


def discover_seedhub(cfg, use_chrome=False):
    """官方发布页 sidhub.cc/worker-json-hosts 返回 JSON 数组（内容入口 + 发布页别名）。"""
    note = ""
    hosts = []
    urls = ["https://sidhub.cc/worker-json-hosts/", "https://hubdog.cc/worker-json-hosts/"]
    for url in urls:
        status, body, final, n = http_get(url, timeout=15)
        if status == 200:
            try:
                data = json.loads(body)
                if isinstance(data, list):
                    hosts = [normalize_host(x) for x in data if normalize_host(x)]
                    note = f"{url} 返回 {len(hosts)} 个域名"
                    break
            except Exception:
                pass
        note = n
    if not hosts and use_chrome:
        text = chrome_fetch_json("https://sidhub.cc/worker-json-hosts/")
        if text:
            try:
                data = json.loads(text)
                if isinstance(data, list):
                    hosts = [normalize_host(x) for x in data if normalize_host(x)]
                    note = f"Chrome 读取发布页返回 {len(hosts)} 个域名"
            except Exception:
                pass
    return hosts, note


def discover_wuqian(cfg, use_chrome=False):
    """wqfabu.cc 的 data-href 是 base64 编码的官方镜像地址。"""
    url = "https://wqfabu.cc/"
    status, body, final, note = http_get(url, timeout=15)
    hosts = []
    if status == 200:
        for raw in re.findall(r'data-href=["\']([A-Za-z0-9+/=]+)["\']', body):
            for pad in range(4):
                try:
                    text = base64.b64decode(raw + "=" * pad).decode("utf-8", errors="ignore")
                except Exception:
                    continue
                m = re.search(r"https?://([^/\s\"']+)", text)
                if m:
                    h = normalize_host(m.group(1))
                    if h and h not in hosts:
                        hosts.append(h)
                    break
        note = f"wqfabu.cc 列出 {len(hosts)} 个镜像"
    if not hosts:
        for m in re.finditer(r"https?://([a-z0-9.-]*wuqian[a-z0-9.-]*\.[a-z]{2,})", body or "", re.I):
            h = normalize_host(m.group(1))
            if h and h not in hosts:
                hosts.append(h)
        if hosts:
            note = f"wqfabu.cc 页面文本找到 {len(hosts)} 个相关域名"
    if not hosts:
        # 发布页本身被停放或不可读时，退回当前实测可用的内置镜像，避免自愈链路断在发现源
        fallback = ((PLUGIN_RULES.get("hwands.wuqian") or {}).get("search_probe") or {}).get("fallback_hosts") or []
        hosts = list(fallback)
        note = "wqfabu.cc 未列出可用镜像（可能被停放），使用内置兜底镜像 " + ", ".join(hosts)
    return hosts, note


def discover_wuji(cfg, use_chrome=False):
    """cili.st 是官方地址发布平台，每个官方域名是 <a class="panel-block" href="https://...">。"""
    url = "https://cili.st/"
    status, body, final, note = http_get(url, timeout=15)
    hosts = []
    if status == 200:
        for m in re.finditer(r'<a[^>]*class=["\'][^"\']*panel-block[^"\']*["\'][^>]*href=["\']https?://([^/"\']+)', body, re.I):
            h = normalize_host(m.group(1))
            if h and h not in hosts and h not in ("cili.st", "www.cili.st", "viayoo.com"):
                hosts.append(h)
        note = f"cili.st 列出 {len(hosts)} 个官方域名"
    return hosts, note


DISCOVERERS = {
    "seedhub_hosts": discover_seedhub,
    "wuqian_publish": discover_wuqian,
    "wuji_publish": discover_wuji,
}


def chrome_fetch_json(url, timeout=45):
    """本机有 Chrome 且装了 websocket-client 时，用真实浏览器过 Cloudflare 取页面文本。"""
    if os.name != "nt" and not shutil.which("google-chrome") and not shutil.which("chromium"):
        return None
    try:
        import websocket  # type: ignore
    except Exception:
        return None
    chrome = None
    if os.name == "nt":
        for cand in (r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                     r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe"):
            if os.path.exists(cand):
                chrome = cand
                break
    else:
        chrome = shutil.which("google-chrome") or shutil.which("chromium")
    if not chrome:
        return None
    profile = Path(os.environ.get("TEMP", "/tmp")) / ("muvyo-chrome-" + str(os.getpid()))
    port = 9350 + (os.getpid() % 200)
    proc = None
    try:
        args = [chrome, f"--remote-debugging-port={port}", f"--user-data-dir={profile}",
                "--no-first-run", "--no-default-browser-check",
                "--disable-blink-features=AutomationControlled",
                "--window-size=1280,800", "--lang=zh-CN", "about:blank"]
        if os.name == "nt":
            args.insert(1, "--start-minimized")
        proc = subprocess.Popen(args, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

        def get_tab():
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/json", timeout=3) as r:
                for t in json.load(r):
                    if t.get("type") == "page":
                        return t["webSocketDebuggerUrl"]
            return None

        ws_url = None
        for _ in range(30):
            try:
                ws_url = get_tab()
            except Exception:
                ws_url = None
            if ws_url:
                break
            time.sleep(0.5)
        if not ws_url:
            return None
        ws = websocket.create_connection(ws_url, timeout=10)
        mid = 0

        def send(method, params=None):
            nonlocal mid
            mid += 1
            ws.send(json.dumps({"id": mid, "method": method, "params": params or {}}))
            deadline = time.time() + timeout
            while time.time() < deadline:
                msg = json.loads(ws.recv())
                if msg.get("id") == mid:
                    return msg.get("result", {})
            return {}

        send("Page.enable")
        send("Page.navigate", {"url": url})
        start = time.time()
        text = ""
        while time.time() - start < timeout:
            time.sleep(1.5)
            res = send("Runtime.evaluate", {"expression": "document.body ? document.body.innerText : ''", "returnByValue": True})
            text = res.get("result", {}).get("value") or ""
            if text.strip().startswith("[") or text.strip().startswith("{"):
                return text.strip()
        return None
    except Exception:
        return None
    finally:
        if proc:
            try:
                proc.terminate()
                proc.wait(timeout=5)
            except Exception:
                pass
        shutil.rmtree(profile, ignore_errors=True)


# ---------------- 源码 / manifest 同步 ----------------


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8"))


def write_json(path, data):
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8", newline="\n")


def bump_patch(version):
    parts = str(version or "1.0.0").split(".")
    try:
        nums = [int(x) for x in parts]
    except ValueError:
        return str(version) + ".1"
    while len(nums) < 3:
        nums.append(0)
    nums[-1] += 1
    return ".".join(str(x) for x in nums)


def js_literals(body):
    return re.findall(r"'([^']*)'|\"([^\"]*)\"", body)


def js_add_items(src, var_name, items):
    """在 var <var_name> = [ ... ]; 数组里追加缺失的字符串项，返回 (新源码, 实际新增项)。"""
    pat = re.compile(r"(var\s+" + re.escape(var_name) + r"\s*=\s*\[)([\s\S]*?)(\];)")
    m = pat.search(src)
    if not m:
        return src, []
    body = m.group(2)
    existing = [a or b for a, b in js_literals(body)]
    missing = [x for x in items if x not in existing]
    if not missing:
        return src, []
    merged = existing + missing
    lines = ["var " + var_name + " = ["]
    row = []
    for item in merged:
        row.append("'" + item.replace("\\", "\\\\").replace("'", "\\'") + "'")
        if len(row) == 3:
            lines.append("  " + ", ".join(row) + ",")
            row = []
    if row:
        lines.append("  " + ", ".join(row))
    lines[-1] = lines[-1].rstrip(",")
    lines.append("];")
    new_src = src[:m.start()] + "\n".join(lines) + src[m.end():]
    return new_src, missing


def add_hosts_to_plugin(plugin_id, new_hosts, ref_date):
    """把新域名写入 src/<插件>/manifest.json 与 main.js，递增版本号。返回 (changed, detail)。"""
    rule = PLUGIN_RULES.get(plugin_id, {})
    src_dir = SRC_DIR / plugin_id
    manifest_path = src_dir / "manifest.json"
    if not manifest_path.exists():
        return False, "缺少源码，跳过"
    manifest = read_json(manifest_path)
    perms = manifest.setdefault("permissions", {})
    domains = perms.setdefault("domains", [])
    added_domains = [h for h in new_hosts if h not in domains]
    if not added_domains:
        return False, "manifest 已包含"

    for h in added_domains:
        domains.append(h)
    link_hosts = ((manifest.get("capabilities") or {}).get("search") or {}).get("link_hosts")
    changed_src = []
    if isinstance(link_hosts, list):
        for h in added_domains:
            if h not in link_hosts:
                link_hosts.append(h)
                changed_src.append(f"link_hosts += {h}")

    main_path = src_dir / "main.js"
    if main_path.exists():
        js = main_path.read_text(encoding="utf-8")
        for var_name in rule.get("js_hosts", []):
            js, added = js_add_items(js, var_name, added_domains)
            if added:
                changed_src.append(f"{var_name} += {','.join(added)}")
        base_items = ["https://" + h for h in added_domains]
        for var_name in rule.get("js_bases", []):
            js, added = js_add_items(js, var_name, base_items)
            if added:
                changed_src.append(f"{var_name} += {','.join(added)}")
        main_path.write_text(js, encoding="utf-8", newline="\n")

    manifest["version"] = bump_patch(manifest.get("version"))
    note = f"自动巡检（{ref_date}）：新增可用域名 {', '.join(added_domains)}"
    old_notes = str(manifest.get("release_notes") or "").strip()
    manifest["release_notes"] = (note + "。" + old_notes)[:5000]
    write_json(manifest_path, manifest)
    return True, "; ".join(changed_src) or "manifest only"


def js_remove_items(src, var_name, items):
    """从 var <var_name> = [ ... ]; 数组里移除指定字符串项，返回 (新源码, 实际移除项)。"""
    if not items:
        return src, []
    pat = re.compile(r"(var\s+" + re.escape(var_name) + r"\s*=\s*\[)([\s\S]*?)(\];)")
    m = pat.search(src)
    if not m:
        return src, []
    body = m.group(2)
    existing = [a or b for a, b in js_literals(body)]
    drop = set(items)
    kept = [x for x in existing if x not in drop]
    removed = [x for x in existing if x in drop]
    if not removed:
        return src, []
    if not kept:
        return src[:m.start()] + "var " + var_name + " = [];" + src[m.end():], removed
    lines = ["var " + var_name + " = ["]
    row = []
    for item in kept:
        row.append("'" + item.replace("\\", "\\\\").replace("'", "\\'") + "'")
        if len(row) == 3:
            lines.append("  " + ", ".join(row) + ",")
            row = []
    if row:
        lines.append("  " + ", ".join(row))
    lines[-1] = lines[-1].rstrip(",")
    lines.append("];")
    return src[:m.start()] + "\n".join(lines) + src[m.end():], removed


def bump_storage_key(js):
    """升级 BASE_KEY 的 _vNNN 后缀，让客户端丢弃缓存里的失效域名。"""
    m = re.search(r"(var\s+BASE_KEY\s*=\s*['\"])([^'\"]+)(['\"])", js)
    if not m:
        return js, ""
    old = m.group(2)
    tail = re.search(r"_v(\d+)$", old)
    new = old[:tail.start()] + "_v" + str(int(tail.group(1)) + 1) if tail else old + "_v1"
    return js[:m.start()] + m.group(1) + new + m.group(3) + js[m.end():], new


def update_plugin(plugin_id, add_hosts=None, remove_hosts=None, new_default=None, ref_date=""):
    """一次完成插件域名增删、默认地址切换、缓存键升级与补丁版本递增。"""
    add_hosts = list(dict.fromkeys(add_hosts or []))
    remove_hosts = list(dict.fromkeys(remove_hosts or []))
    remove_hosts = [h for h in remove_hosts if h not in add_hosts]
    rule = PLUGIN_RULES.get(plugin_id, {})
    src_dir = SRC_DIR / plugin_id
    manifest_path = src_dir / "manifest.json"
    if not manifest_path.exists():
        return False, "缺少源码，跳过"
    manifest = read_json(manifest_path)
    perms = manifest.setdefault("permissions", {})
    domains = perms.setdefault("domains", [])
    manifest_changed = False
    for h in add_hosts:
        if h not in domains:
            domains.append(h)
            manifest_changed = True
    for h in remove_hosts:
        if h in domains:
            domains.remove(h)
            manifest_changed = True
    link_hosts = ((manifest.get("capabilities") or {}).get("search") or {}).get("link_hosts")
    if isinstance(link_hosts, list):
        for h in add_hosts:
            if h not in link_hosts:
                link_hosts.append(h)
                manifest_changed = True
        for h in remove_hosts:
            if h in link_hosts:
                link_hosts.remove(h)
                manifest_changed = True

    changes = []
    main_path = src_dir / "main.js"
    if main_path.exists():
        js = main_path.read_text(encoding="utf-8")
        for var_name in rule.get("js_hosts", []):
            js, added = js_add_items(js, var_name, add_hosts)
            if added:
                changes.append(f"{var_name} += {','.join(added)}")
            js, removed = js_remove_items(js, var_name, remove_hosts)
            if removed:
                changes.append(f"{var_name} -= {','.join(removed)}")
        add_urls = ["https://" + h for h in add_hosts]
        rm_urls = [p for h in remove_hosts for p in ("https://" + h, "http://" + h)]
        for var_name in rule.get("js_bases", []):
            js, added = js_add_items(js, var_name, add_urls)
            if added:
                changes.append(f"{var_name} += {','.join(added)}")
            js, removed = js_remove_items(js, var_name, rm_urls)
            if removed:
                changes.append(f"{var_name} -= {','.join(removed)}")
        if new_default:
            pat = re.compile(r"(var\s+DEFAULT_BASE\s*=\s*['\"])([^'\"]+)(['\"])")
            m = pat.search(js)
            if m and m.group(2).rstrip("/") != new_default.rstrip("/"):
                js = js[:m.start()] + m.group(1) + new_default + m.group(3) + js[m.end():]
                changes.append(f"DEFAULT_BASE -> {new_default}")
        if changes:
            js, new_key = bump_storage_key(js)
            if new_key:
                changes.append(f"BASE_KEY -> {new_key}")
        main_path.write_text(js, encoding="utf-8", newline="\n")
    if not changes and not manifest_changed:
        return False, "无变化"

    notes = []
    if add_hosts:
        notes.append("新增可用域名 " + ", ".join(add_hosts))
    if remove_hosts:
        notes.append("移除疑似被占用/失效域名 " + ", ".join(remove_hosts))
    if new_default:
        notes.append("默认地址切至 " + new_default)
    manifest["version"] = bump_patch(manifest.get("version"))
    note = f"自动巡检（{ref_date}）：" + "；".join(notes)
    old_notes = str(manifest.get("release_notes") or "").strip()
    manifest["release_notes"] = (note + "。" + old_notes)[:5000]
    write_json(manifest_path, manifest)
    return True, "; ".join(changes) or "manifest only"


# ---------------- 签名发布 ----------------


def run(cmd, check=True):
    print("$ " + " ".join(str(c) for c in cmd))
    proc = subprocess.run(cmd, cwd=str(ROOT), text=True, capture_output=True)
    if proc.stdout:
        print(proc.stdout.rstrip())
    if proc.stderr:
        print(proc.stderr.rstrip(), file=sys.stderr)
    if check and proc.returncode != 0:
        raise SystemExit(f"命令失败（退出码 {proc.returncode}）：{cmd[0]}")
    return proc.returncode


def lf_normalize_index():
    path = ROOT / "index.json"
    data = path.read_bytes().replace(b"\r\n", b"\n")
    path.write_bytes(data)


def sign_plugins(plugin_ids):
    """依次签名插件并重签索引。返回是否有改动。"""
    sign_script = ROOT / "mv_addon.py"
    credential = ROOT / "muvyo-signing.json"
    key = ROOT / "repo-signing.pem"
    index_tool = ROOT / ".claude" / "skills" / "muvyo-addon-publish" / "scripts" / "sign_index.py"
    missing = [str(p.relative_to(ROOT)) for p in (sign_script, credential, key, index_tool) if not p.exists()]
    if missing:
        print("未找到签名所需文件，跳过发布：" + "、".join(missing))
        return False
    for plugin_id in plugin_ids:
        run([sys.executable, str(sign_script), "sign", str(SRC_DIR / plugin_id), "-o", ".", "-c", str(credential)])
    lf_normalize_index()
    run([sys.executable, str(index_tool), "sign", "--key", str(key), "--index", "index.json"])
    run([sys.executable, str(index_tool), "verify", "--index", "index.json"])
    for plugin_id in plugin_ids:
        run([sys.executable, str(sign_script), "verify", str(PLUGINS_DIR / plugin_id)])
    return True


def sync_src_archive():
    """本地存在源码归档密钥时，把当前 src/ 重新加密写回 private/src.tar.gz.enc。"""
    archive = ROOT / "private" / "src.tar.gz.enc"
    key_file = Path.home() / ".muvyo" / "src.key"
    key = os.environ.get("MUVYO_SRC_KEY", "").strip()
    if not key and key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
    tool = ROOT / "scripts" / "src_archive.py"
    if not key or not tool.exists() or not SRC_DIR.exists():
        return
    try:
        import cryptography  # noqa: F401
    except Exception:
        print("未安装 cryptography，跳过源码归档更新")
        return
    archive.parent.mkdir(exist_ok=True)
    proc = subprocess.run([sys.executable, str(tool), "encrypt", "--src", str(SRC_DIR),
                           "--out", str(archive), "--key", key],
                          cwd=str(ROOT), text=True, capture_output=True)
    if proc.returncode == 0:
        print(f"源码归档已更新：{archive.relative_to(ROOT)}")
    else:
        print("源码归档更新失败：" + (proc.stderr or proc.stdout).strip())


# ---------------- 主流程 ----------------


def main():
    ap = argparse.ArgumentParser(description="每日站点域名巡检与插件自动完善")
    ap.add_argument("--publish", action="store_true", help="有签名凭据时自动签名并更新 index.json/plugins/（默认只改源码与 sites.json）")
    ap.add_argument("--dry-run", action="store_true", help="只报告，不写任何文件")
    ap.add_argument("--chrome", action="store_true", help="发现源被 Cloudflare 拦住时尝试用本机真实 Chrome 读取")
    ap.add_argument("--only", default="", help="只处理指定插件 ID（逗号分隔，调试用）")
    args = ap.parse_args()

    cfg = read_json(SITES_FILE)
    sites = cfg.get("sites", {})
    only = [x.strip() for x in args.only.split(",") if x.strip()]
    report = ["## 每日域名巡检与插件自愈", "", f"运行时间：{now_iso()}", ""]

    # 1) 发现 + 收集所有要探测的地址
    discovered = {}
    probe_targets = []
    for site_id, site in sites.items():
        if only and site_id not in only:
            continue
        discover_kind = (site.get("discover") or {}).get("kind") or "none"
        hosts, note = [], ""
        if discover_kind in DISCOVERERS:
            try:
                hosts, note = DISCOVERERS[discover_kind](site, args.chrome)
            except Exception as exc:
                note = f"发现失败：{exc}"
        discovered[site_id] = (hosts, note)
        urls = list(site.get("candidates") or [])
        for h in hosts:
            u = "https://" + h
            if u not in urls:
                urls.append(u)
        # 白名单里仍保留但已不在候选的家族旧域名也纳入探测，连续异常才能被自动剔除
        rule = PLUGIN_RULES.get(site_id, {})
        family = re.compile(rule.get("family") or r"$^", re.I)
        excluded = {h.lower() for h in (rule.get("exclude") or [])}
        for h in site.get("allowed_hosts", []):
            h = str(h).lower()
            if h in excluded or not family.match(h):
                continue
            u = "https://" + h
            if u not in urls:
                urls.append(u)
        for u in urls:
            probe_targets.append((site_id, u))

    probe_results = {}
    with ThreadPoolExecutor(max_workers=8) as pool:
        futures = {pool.submit(classify, url, sites[site_id]): (site_id, url)
                   for site_id, url in probe_targets}
        for fut, key in futures.items():
            try:
                probe_results[key] = fut.result()
            except Exception as exc:
                probe_results[key] = ("down", f"{type(exc).__name__}: {exc}")

    # 1b) 搜索页实测：只针对配置了 search_probe 的站点，识别 503 / 停放页等搜索层故障
    search_results = {}
    search_targets = []
    for site_id, site in sites.items():
        if only and site_id not in only:
            continue
        sp = (PLUGIN_RULES.get(site_id) or {}).get("search_probe")
        if not sp:
            continue
        targets = []
        for u in [site.get("current", "")] + list(site.get("candidates") or []) + list(sp.get("fallback_hosts") or []):
            h = re.sub(r"^www\.", "", (host_of(u) or str(u)).lower())
            if h and h not in targets:
                targets.append(h)
        for h in targets[:5]:
            search_targets.append((site_id, h))
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = {pool.submit(probe_search, h, PLUGIN_RULES.get(sid) or {},
                               re.compile((PLUGIN_RULES.get(sid) or {}).get("family") or r"$^", re.I)): (sid, h)
                   for sid, h in search_targets}
        for fut, key in futures.items():
            try:
                search_results[key] = fut.result()
            except Exception as exc:
                search_results[key] = ("unknown", f"{type(exc).__name__}: {exc}")

    report.append("| 插件 | 当前域名 | 状态 | 官方发现 | 处理 |")
    report.append("|---|---|---|---|---|")

    plugin_updates = []
    sites_changed = False
    for site_id, site in sites.items():
        if only and site_id not in only:
            continue
        rule = PLUGIN_RULES.get(site_id, {})
        family = re.compile(rule.get("family") or r"$^", re.I)
        excluded = {h.lower() for h in (rule.get("exclude") or [])}
        hosts, discover_note = discovered.get(site_id, ([], ""))

        # 官方发现里属于本站点家族的域名
        fresh_hosts = []
        for h in hosts:
            if h in excluded or not family.match(h):
                continue
            st, _detail = probe_results.get((site_id, "https://" + h), ("down", "未探测"))
            if st in ("ok", "blocked"):
                fresh_hosts.append(h)

        # 现有候选中，属于家族且可访问的域名也算可用
        candidates = list(site.get("candidates") or [])
        eligible = []
        for h in fresh_hosts:
            if h not in eligible:
                eligible.append(h)
        for u in candidates:
            h = host_of(u)
            if h and h not in excluded and family.match(h) and h not in eligible:
                if probe_results.get((site_id, u), ("down", ""))[0] in ("ok", "blocked"):
                    eligible.append(h)

        changed_site = False
        added_candidates = []
        for h in fresh_hosts:
            u = "https://" + h
            if u not in candidates:
                candidates.append(u)
                added_candidates.append(u)
        if added_candidates:
            site["candidates"] = candidates
            allowed = site.setdefault("allowed_hosts", [])
            for u in added_candidates:
                h = host_of(u)
                if h and h not in allowed:
                    allowed.append(h)
                wh = "www." + h if not h.startswith("www.") else ""
                if wh and wh not in allowed and wh not in excluded:
                    allowed.append(wh)
            changed_site = True

        current = site.get("current", "")
        current_host = host_of(current)
        cur_status, cur_detail = probe_results.get((site_id, current), ("down", "未探测"))
        old_status = site.get("status")
        # 机房出口经常被站点反爬拦截：原本 ok 的站点在 Actions 里测成 blocked/hijacked 时，
        # 不代表用户侧不可用，保留 ok 状态，只更新探测时间，避免每天把健康站点误标/误切换
        if IN_CI and old_status == "ok" and cur_status in ("blocked", "hijacked"):
            cur_status, cur_detail = "ok", cur_detail + "（GitHub 机房出口受限，保留原状态）"
        note_parts = []

        # 规则 1：连续 HIJACKED_DAYS 天判 hijacked 且官方发布页未再列出的家族域名，从候选中剔除
        streak = site.setdefault("hijacked_streak", {})
        old_streak = dict(streak)
        monitored_hosts = set(host_of(u) for site_k, u in probe_targets if site_k == site_id)
        for h in sorted(x for x in monitored_hosts if x):
            if h in excluded or not family.match(h):
                continue
            st, detail = probe_results.get((site_id, "https://" + h), ("down", ""))
            if st == "hijacked" and h not in fresh_hosts and h != current_host:
                rec = dict(streak.get(h) or {})
                rec["count"] = int(rec.get("count") or 0) + 1
                rec["last"] = now_iso()
                rec["reason"] = detail
                streak[h] = rec
            elif h in streak:
                del streak[h]
        if streak != old_streak:
            changed_site = True  # 持久化连续计数，跨天累计
        dead_hosts = [h for h, rec in streak.items() if int(rec.get("count") or 0) >= HIJACKED_DAYS]
        # 搜索页连续 2 天实测为 bad（503 / 停放页等）且官方发布页未列出的域名，一并剔除
        if rule.get("search_probe"):
            search_streak = site.setdefault("search_bad_streak", {})
            old_search_streak = dict(search_streak)
            monitored = {re.sub(r"^www\.", "", x or "").lower() for x in monitored_hosts}
            for h in sorted(monitored):
                if not h or h in excluded or not family.match(h) or h in fresh_hosts or h == current_host:
                    continue
                st, detail = search_results.get((site_id, h), ("unknown", ""))
                if st == "bad":
                    rec = dict(search_streak.get(h) or {})
                    rec["count"] = int(rec.get("count") or 0) + 1
                    rec["last"] = now_iso()
                    rec["reason"] = detail
                    search_streak[h] = rec
                elif h in search_streak:
                    del search_streak[h]
            if search_streak != old_search_streak:
                changed_site = True
            for h, rec in list(search_streak.items()):
                if int(rec.get("count") or 0) >= 2 and h not in dead_hosts:
                    dead_hosts.append(h)
                if int(rec.get("count") or 0) >= 2:
                    search_streak.pop(h, None)
        if dead_hosts:
            dead_set = set(dead_hosts)
            www_dead = {"www." + h for h in dead_hosts}
            site["candidates"] = [u for u in site.get("candidates", []) if host_of(u) not in dead_set]
            site["allowed_hosts"] = [x for x in site.get("allowed_hosts", [])
                                     if x not in dead_set and x not in www_dead]
            eligible = [h for h in eligible if h not in dead_set]
            for h in dead_hosts:
                streak.pop(h, None)
            changed_site = True
            note_parts.append(f"连续异常确认，剔除 {', '.join(dead_hosts)}")
            site.setdefault("history", []).append({
                "at": now_iso(), "action": "remove_hijacked", "domains": dead_hosts,
                "streak_days": HIJACKED_DAYS})
            site["history"] = site["history"][-10:]

        # 规则 2：官方发布页给出可用镜像，且当前域名 down/hijacked 时自动切换
        fresh_ok_hosts = [h for h in fresh_hosts
                          if probe_results.get((site_id, "https://" + h), ("down", ""))[0] == "ok"]
        new_default = None
        if cur_status in ("down", "hijacked") and fresh_ok_hosts:
            target = "https://" + fresh_ok_hosts[0]
            if target != current:
                site.setdefault("history", []).append({
                    "at": now_iso(), "from": current, "to": target,
                    "reason": f"{cur_status}: {cur_detail}；官方发布页给出可用镜像"})
                site["history"] = site["history"][-10:]
                site["current"] = target
                new_default = target
                cur_status = "switched"
                changed_site = True
                note_parts.append(f"当前域名异常，已自动切换到官方镜像 {target}")
        elif cur_status == "down" and site.get("auto_switch"):
            ok_candidates = [u for u in site.get("candidates", []) if u != current
                             and probe_results.get((site_id, u), ("down", ""))[0] == "ok"]
            if ok_candidates:
                site.setdefault("history", []).append({
                    "at": now_iso(), "from": current, "to": ok_candidates[0],
                    "reason": f"down: {cur_detail}"})
                site["history"] = site["history"][-10:]
                site["current"] = ok_candidates[0]
                new_default = ok_candidates[0]
                cur_status = "switched"
                changed_site = True
                note_parts.append(f"已自动切换到 {ok_candidates[0]}")

        # 规则 3：搜索页实测发现当前域名出现 503 / 停放页等搜索层故障，
        # 且存在实测可用的镜像时自动切换（403 / 浏览器验证页只算 unknown，不会误触发）
        search_note = ""
        if rule.get("search_probe"):
            summary = [f"{h}={search_results[(site_id, h)][0]}"
                       for (sid, h) in sorted(search_results) if sid == site_id]
            search_note = "搜索实测：" + "、".join(summary)
            cand_hosts = [host_of(u) for u in candidates]
            def _rank(h):
                if h in fresh_hosts:
                    return 0
                if h in cand_hosts:
                    return 1
                return 2
            ok_hosts = sorted({h for (sid, h), (st, _) in search_results.items()
                               if sid == site_id and st == "ok"}, key=_rank)
            cur_search = search_results.get(
                (site_id, re.sub(r"^www\.", "", current_host)), ("unknown", ""))
            if cur_status != "switched" and ok_hosts and ok_hosts[0] != current_host \
                    and (cur_search[0] == "bad" or cur_status in ("down", "hijacked")):
                target = "https://" + ok_hosts[0]
                site.setdefault("history", []).append({
                    "at": now_iso(), "from": current, "to": target,
                    "reason": f"搜索层异常：{current_host} {cur_search[1]}；{ok_hosts[0]} 搜索页实测可用"})
                site["history"] = site["history"][-10:]
                site["current"] = target
                new_default = target
                cur_status = "switched"
                changed_site = True
                note_parts.append(f"搜索页实测自愈：切换到 {target}（{cur_search[1]}）")

        # 规则 4：仓库内部一致性——sites.json 的 current 与插件 DEFAULT_BASE 漂移时自动同步
        expected_current = site.get("current") or ""
        main_path = SRC_DIR / site_id / "main.js"
        cur_search_state = search_results.get(
            (site_id, re.sub(r"^www\.", "", current_host)), ("unknown", ""))[0]
        if expected_current and rule.get("sync_default", True) and main_path.exists() \
                and (SRC_DIR / site_id / "manifest.json").exists():
            js_now = main_path.read_text(encoding="utf-8")
            m_def = re.search(r"(var\s+DEFAULT_BASE\s*=\s*['\"])([^'\"]+)(['\"])", js_now)
            if m_def and m_def.group(2).rstrip("/") != expected_current.rstrip("/") \
                    and cur_status not in ("down", "hijacked") and cur_search_state != "bad":
                new_default = expected_current
                note_parts.append(f"插件默认地址与 sites.json 不一致，已同步至 {expected_current}")

        if cur_status != old_status:
            changed_site = True
        site["status"] = cur_status

        # 插件：一次完成新增/剔除域名、默认地址切换、缓存键升级与升版
        manifest_path = SRC_DIR / site_id / "manifest.json"
        if manifest_path.exists():
            manifest = read_json(manifest_path)
            have = set(manifest.get("permissions", {}).get("domains", []))
            add_hosts = [h for h in eligible if h not in have]
            if (add_hosts or dead_hosts or new_default) and not args.dry_run:
                changed, detail = update_plugin(site_id, add_hosts=add_hosts,
                                                remove_hosts=dead_hosts,
                                                new_default=new_default,
                                                ref_date=today_str())
                if changed:
                    plugin_updates.append(site_id)
                    new_manifest = read_json(manifest_path)
                    site.setdefault("history", []).append({
                        "at": now_iso(), "action": "update_plugin",
                        "add": add_hosts, "remove": dead_hosts, "default": new_default,
                        "version": new_manifest.get("version")})
                    site["history"] = site["history"][-10:]
                    changed_site = True
                    note_parts.append(f"插件升到 {new_manifest.get('version')}：{detail}")
            elif add_hosts or dead_hosts or new_default:
                plugin_updates.append(site_id)
                parts = []
                if add_hosts:
                    parts.append("将新增域名 " + ", ".join(add_hosts))
                if dead_hosts:
                    parts.append("将剔除域名 " + ", ".join(dead_hosts))
                if new_default:
                    parts.append("将切换默认地址到 " + new_default)
                note_parts.append("；".join(parts))
            else:
                note_parts.append("域名名单已覆盖")
        else:
            note_parts.append("无本地源码，仅更新 sites.json")

        if changed_site:
            site["last_check"] = now_iso()
            sites_changed = True
        else:
            note_parts.append("无变化")
        if added_candidates:
            note_parts.append("sites.json 新候选 " + ", ".join(added_candidates))
        if discover_note:
            note_parts.append(discover_note)
        if search_note:
            note_parts.append(search_note)

        report.append(f"| {site.get('name', site_id)} | {current} | {cur_status} | "
                      f"{', '.join(fresh_hosts) or '—'} | {'；'.join(note_parts).replace('|', '/')} |")

    # 2) 写回 sites.json（有变化才写）
    if not args.dry_run and sites_changed:
        cfg["updated_at"] = now_iso()
        write_json(SITES_FILE, cfg)

    # 3) 签名发布
    if plugin_updates:
        if args.publish and not args.dry_run:
            sign_plugins(plugin_updates)
            report += ["", "已发布插件：" + "、".join(plugin_updates)]
        else:
            report += ["", "需要发布的插件：" + "、".join(plugin_updates) +
                       "（未加 --publish 或 --dry-run，未签名发布）"]
    else:
        report += ["", "没有需要更新版本并发布的插件。"]

    report += ["", "—" * 24, ""]
    print("\n".join(report))

    if args.publish and not args.dry_run:
        sync_src_archive()
    return 0


if __name__ == "__main__":
    sys.exit(main())
