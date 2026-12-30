import json, urllib.request, urllib.error, hashlib, datetime
TARGETS = {
    "ssq_api": "https://www.cwl.gov.cn/cwl_admin/front/cwlkj/search/kjxx/findDrawNotice?name=ssq&issueCount=1",
    "ssq_home": "https://www.cwl.gov.cn/",
    "dlt_list": "https://www.lottery.gov.cn/kj/kjlb.html?dlt",
    "dlt_home": "https://www.lottery.gov.cn/",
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
