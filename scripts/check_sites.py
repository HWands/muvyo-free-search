#!/usr/bin/env python3
"""每周巡检 sites.json 中的站点域名。

判定原则：
- 403/429/Cloudflare 挑战/5xx 一律视为 blocked，不作为失效，避免误切换。
- 只有 DNS/连接失败、404/410、跳到非白名单域名、页面内容不符合特征，才算失效。
- 只有 auto_switch=true 且当前域名失效、同时候选域名探测为 ok 时才切换。
"""
import json
import re
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SITES_FILE = ROOT / "sites.json"
UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")
TIMEOUT = 15
MAX_REDIRECTS = 3
BODY_LIMIT = 200000


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


OPENER = urllib.request.build_opener(NoRedirect)


def now_iso():
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat().replace("+00:00", "Z")


def fetch(url):
    """返回 (status, final_url, body, note)。"""
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        req = urllib.request.Request(current, headers={
            "User-Agent": UA,
            "Accept-Language": "zh-CN,zh;q=0.9",
            "Accept": "text/html,application/xhtml+xml,application/json;q=0.9,*/*;q=0.8",
        })
        try:
            with OPENER.open(req, timeout=TIMEOUT) as resp:
                code = resp.status
                body = resp.read(BODY_LIMIT).decode("utf-8", errors="ignore")
                location = resp.headers.get("Location", "")
        except urllib.error.HTTPError as exc:
            code = exc.code
            location = exc.headers.get("Location", "") if exc.headers else ""
            body = ""
        except Exception as exc:
            return "down", current, "", f"{type(exc).__name__}: {exc}"

        if code in (301, 302, 303, 307, 308) and location:
            current = urllib.parse.urljoin(current, location)
            continue
        if code in (401, 403, 429):
            return "blocked", current, body, f"HTTP {code}（反爬或风控，不视为失效）"
        if code in (500, 502, 503, 504):
            return "blocked", current, body, f"HTTP {code}（临时异常，不切换）"
        if code in (404, 410):
            return "down", current, body, f"HTTP {code}"
        if code != 200:
            return "blocked", current, body, f"HTTP {code}"
        if re.search(r"Just a moment|cf-browser-verification|Attention Required|请稍候", body, re.I):
            return "blocked", current, body, "Cloudflare 验证页"
        return "ok", current, body, "HTTP 200"
    return "down", current, "", "重定向次数过多"


def probe(url, cfg):
    """返回 (status, final_url, note)，带白名单与页面特征校验。"""
    status, final, body, note = fetch(url)
    host = (urllib.parse.urlparse(final).hostname or "").lower()
    allowed = [str(h).lower() for h in cfg.get("allowed_hosts", [])]
    if status == "ok":
        if allowed and host not in allowed:
            return "hijacked", final, f"跳转到非白名单域名 {host}"
        patterns = cfg.get("expect", [])
        if patterns and not any(re.search(str(p), body, re.I) for p in patterns):
            return "hijacked", final, "页面内容不符合站点特征"
    return status, final, note


def main():
    cfg = json.loads(SITES_FILE.read_text(encoding="utf-8"))
    changed = False
    lines = ["## 每周站点巡检", ""]
    lines.append("| 插件 | 当前域名 | 状态 | 说明 |")
    lines.append("|---|---|---|---|")

    for site_id, site in cfg.get("sites", {}).items():
        results = []
        for url in site.get("candidates", []):
            status, final, note = probe(url, site)
            results.append({"url": url, "status": status, "final": final, "note": note})

        current = site.get("current", "")
        cur = next((r for r in results if r["url"] == current), None)
        if cur is None:
            status, final, note = probe(current, site)
            cur = {"url": current, "status": status, "final": final, "note": note}
            results.append(cur)

        site["status"] = cur["status"]
        site["last_check"] = now_iso()
        switched_to = ""

        if site.get("auto_switch") and cur["status"] in ("down", "hijacked"):
            for candidate in results:
                if candidate["url"] == current or candidate["status"] != "ok":
                    continue
                history = site.setdefault("history", [])
                history.append({
                    "at": now_iso(),
                    "from": current,
                    "to": candidate["url"],
                    "reason": f"{cur['status']}: {cur['note']}",
                })
                site["history"] = history[-10:]
                site["current"] = candidate["url"]
                site["status"] = "switched"
                switched_to = candidate["url"]
                changed = True
                break

        detail = cur["note"]
        if switched_to:
            detail = f"已切换到 {switched_to}；原域名{cur['note']}"
        detail = detail.replace("|", "\\|")
        lines.append(f"| {site.get('name', site_id)} | {site.get('current', '')} | {site['status']} | {detail} |")
        print(f"{site_id}: {cur['status']} -> {site.get('current', '')} ({cur['note']})")

    cfg["updated_at"] = now_iso()
    content = json.dumps(cfg, ensure_ascii=False, indent=2) + "\n"
    if content != SITES_FILE.read_text(encoding="utf-8"):
        SITES_FILE.write_text(content, encoding="utf-8")
        print("站点配置已更新" + ("（已切换域名）" if changed else ""))
    print("\n".join(lines))


if __name__ == "__main__":
    main()
