import json, urllib.request, urllib.error, hashlib, datetime
TARGETS = {
    "sporttery_api": "https://webapi.sporttery.cn/gateway/lottery/getHistoryPageListV1.qry?gameNo=85&provinceId=0&pageSize=1&isVerify=1&pageNo=1",
    "datachart_ssq": "https://datachart.500.com/ssq/history/newinc/history.php?limit=5",
    "datachart_dlt": "https://datachart.500.com/dlt/history/newinc/history.php?limit=5",
    "ai_caipiao_json": "https://raw.githubusercontent.com/ai-caipiao/ai-caipiao/main/data/draws.json",
    "zhcw_ssq": "https://www.zhcw.com/kjxx/ssq/",
    "sina_dlt": "https://lotto.sina.cn/open/openDetail.d.html?lottId=201",
}
results = {}
for name, url in TARGETS.items():
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/html,*/*"})
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            body = r.read(200000)
            results[name] = {"url": url, "status": r.status, "bytes": len(body), "sha256": hashlib.sha256(body).hexdigest()[:16], "head": body[:300].decode("utf-8", "ignore")}
    except urllib.error.HTTPError as e:
        body = e.read(200000)
        results[name] = {"url": url, "status": e.code, "bytes": len(body), "head": body[:300].decode("utf-8", "ignore")}
    except Exception as e:
        results[name] = {"url": url, "error": type(e).__name__ + ": " + str(e)[:200]}
out = {"checked_at": datetime.datetime.now(datetime.timezone.utc).isoformat(), "results": results}
with open("probe-result.json", "w", encoding="utf-8") as f:
    json.dump(out, f, ensure_ascii=False, indent=2)
print(json.dumps(out, ensure_ascii=False, indent=2))
