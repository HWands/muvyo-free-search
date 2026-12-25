#!/usr/bin/env python3
"""检查插件内置域名名单是否已经落后于站点当前使用的域名（域名漂移）。

    python3 check_domain_drift.py --repo /path/to/muvyo-free-search
    python3 check_domain_drift.py --repo . --only wuqian

做法：像浏览器一样访问站点，如果被引到「网址安全中心」引导页，就把页面 rdata
（base64 + 反转）解出来拿到当前镜像列表，再和 manifest.permissions.domains 比对。
名单缺项 = 12-19 之后那层「地址必须在名单内」的校验会直接拒绝请求，搜索结果为空。
退出码 0 表示名单够用，1 表示有漂移。
"""

import argparse
import base64
import json
import os
import re
import sys
import urllib.error
import urllib.request

UA = ("Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36")

# 每个站点：从哪个地址能拿到引导页 / 首页
ENTRY = {
    "wuqian": "https://wuqiandb.cc/search?keyword=test",
    "seedhub": "https://www.seedhub.cc/",
    "acgnx": "https://share.acgnx.cc/search.php?keyword=test",
}
FAMILY = re.compile(r"(?<![a-z0-9.-])(wuqian|seedhub|acgnx)[a-z0-9-]*\.(?:cc|top|org|se|net|tv|me|com)", re.I)


def fetch(url, timeout=25):
    req = urllib.request.Request(url, headers={
        "User-Agent": UA,
        "Accept-Language": "zh-CN,zh;q=0.9",
    })
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.geturl(), r.read(500000).decode("utf-8", "ignore")
    except urllib.error.HTTPError as e:
        try:
            return url, e.read(500000).decode("utf-8", "ignore")
        except Exception:
            return url, ""
    except Exception as e:
        return url, "ERR:" + str(e)


def decode_rdata(html):
    m = re.search(r'<meta[^>]+name=["\']rdata["\'][^>]+content=["\']([A-Za-z0-9+/=]{20,})["\']', html)
    if not m:
        m = re.search(r'<meta[^>]+content=["\']([A-Za-z0-9+/=]{40,})["\'][^>]+name=["\']rdata["\']', html)
    if not m:
        return []
    s = m.group(1)
    for cand in (s[::-1], s):
        for pad in range(4):
            try:
                obj = json.loads(base64.b64decode(cand + "=" * pad).decode("utf-8"))
                if isinstance(obj, dict) and obj.get("urls"):
                    return [u for u in obj["urls"] if isinstance(u, str)]
            except Exception:
                continue
    return []


def hosts(urls):
    out = []
    for u in urls:
        m = re.match(r"https?://([^/:]+)", u)
        if m:
            out.append(m.group(1).lower())
    return out


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--repo", default=".", help="插件仓库根目录")
    ap.add_argument("--only", choices=sorted(ENTRY))
    args = ap.parse_args()

    keys = [args.only] if args.only else list(ENTRY)
    drift = 0
    for k in keys:
        mpath = os.path.join(args.repo, "plugins", "hwands." + k, "manifest.json")
        if not os.path.exists(mpath):
            print("[%s] 找不到 %s，跳过" % (k, mpath))
            continue
        allowed = set(h.lower() for h in json.load(open(mpath))["permissions"]["domains"])

        final_url, html = fetch(ENTRY[k])
        if html.startswith("ERR:"):
            print("[%s] 抓取失败：%s" % (k, html[4:70]))
            continue

        urls = decode_rdata(html)
        live = hosts(urls)
        if not live:  # 没有引导页数据时，退回扫描页面里的同族域名
            live = sorted({m.group(0).lower() for m in FAMILY.finditer(html)})

        missing = [h for h in dict.fromkeys(live)
                   if h not in allowed and h.replace("www.", "") not in allowed]
        print("[%s] 落地 %s" % (k, final_url))
        print("      白名单 %d 个；页面给出 %d 个域名" % (len(allowed), len(set(live))))
        if not live:
            print("      页面是验证页/拦截页，看不到引导域名；请在能正常访问该站的网络（或经 FlareSolverr）上重跑。")
            print()
            continue
        if missing:
            drift = 1
            print("      未在白名单，会被 1.2.1/1.3.1 的域名校验拒绝：")
            for h in missing:
                print("        - " + h)
        else:
            print("      名单已覆盖，无漂移。")
        print()
    return drift


if __name__ == "__main__":
    sys.exit(main())
