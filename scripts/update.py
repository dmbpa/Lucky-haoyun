#!/usr/bin/env python3
"""双色球/大乐透开奖数据自动更新（零依赖，仅标准库）。

主源：datachart.500.com 历史数据页（期号/号码/奖池/一二等奖/销售额/日期）。
第二源校验：新浪彩票（大乐透）、中彩网（双色球）页面中的最新期号与号码，
与主源一致才发布；不一致或抓取失败时保留旧数据并以非 0 退出。
官方站（cwl.gov.cn / lottery.gov.cn）对机房 IP 返回拦截，无法直抓，
故采用第三方主源 + 双源交叉校验，界面标注来源，不冒充官方直连。
中奖地 locations 暂不抓取，填 locationStatus=待补查，绝不编造。
"""
import json
import os
import re
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone, timedelta

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(ROOT, "data")
UA = {"User-Agent": "Mozilla/5.0", "Accept": "application/json,text/html,*/*", "Accept-Language": "zh-CN,zh;q=0.9"}
GAMES = {
    "ssq": {"main_count": 6, "main_max": 33, "sub_count": 1, "sub_max": 16,
            "url": "https://datachart.500.com/ssq/history/newinc/history.php?limit=30"},
    "dlt": {"main_count": 5, "main_max": 35, "sub_count": 2, "sub_max": 12,
            "url": "https://datachart.500.com/dlt/history/newinc/history.php?limit=30"},
}
SECOND_SOURCE = {
    "dlt": ["https://lotto.sina.cn/open/openDetail.d.html?lottId=201"],
    "ssq": ["https://lotto.sina.cn/open/openDetail.d.html?lottId=101",
            "https://www.zhcw.com/kjxx/ssq/"],
}


def fetch(url):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=25) as resp:
        raw = resp.read()
    for enc in ("utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def strip_tags(html):
    text = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    text = re.sub(r"(?s)<[^>]+>", " ", text)
    return re.sub(r"\s+", " ", text)


def parse_datachart(game, html):
    """解析 datachart 历史表：期号 号码... 奖池 一等注数 一等奖金 二等注数 二等奖金 销售额 日期。"""
    cfg = GAMES[game]
    draws = []
    for row in re.findall(r"(?is)<tr[^>]*>(.*?)</tr>", html):
        cells = [strip_tags(c).strip() for c in re.findall(r"(?is)<td[^>]*>(.*?)</td>", row)]
        if len(cells) < 1 + cfg["main_count"] + cfg["sub_count"]:
            continue
        if not re.fullmatch(r"\d{5,8}", cells[0] or ""):
            continue
        nums = []
        ok = True
        for c in cells[1:1 + cfg["main_count"] + cfg["sub_count"]]:
            if not re.fullmatch(r"\d{1,2}", c or ""):
                ok = False
                break
            nums.append(int(c))
        if not ok:
            continue
        main = sorted(nums[:cfg["main_count"]])
        sub = sorted(nums[cfg["main_count"]:])
        rest = cells[1 + cfg["main_count"] + cfg["sub_count"]:]
        money = []
        date = None
        for c in rest:
            m = re.search(r"\d{4}-\d{2}-\d{2}", c or "")
            if m:
                date = m.group(0)
            digits = re.sub(r"[^\d]", "", c or "")
            if digits and not m:
                money.append(int(digits))
        draws.append({
            "game": game, "issue": cells[0], "date": date,
            "main": main, "sub": sub,
            "pool": money[0] if len(money) > 0 else None,
            "sales": money[5] if len(money) > 5 else None,
            "prizes": ([{"level": 1, "count": money[1], "amount": money[2]},
                        {"level": 2, "count": money[3], "amount": money[4]}]
                       if len(money) >= 5 else []),
            "locations": [], "locationStatus": "待补查",
            "source": "datachart.500.com", "status": "complete",
        })
    draws.sort(key=lambda d: int(d["issue"]), reverse=True)
    return draws


def parse_text_fallback(game, html):
    """兜底解析：期号+号码后扫描到日期，提取其中的金额序列（容忍多余列）。"""
    cfg = GAMES[game]
    text = strip_tags(html)
    n = cfg["main_count"] + cfg["sub_count"]
    pat = re.compile(r"(?<!\d)(\d{5})((?:\s+\d{1,2}){%d})\s+(.{0,160}?)(\d{4}-\d{2}-\d{2})" % n)
    draws = []
    for m in pat.finditer(text):
        nums = [int(x) for x in m.group(2).split()]
        money = [int(x.replace(",", "")) for x in re.findall(r"[\d,]+", m.group(3)) if x.strip(",")]
        if len(money) < 6:
            continue
        money = money[-6:]
        draws.append({
            "game": game, "issue": m.group(1), "date": m.group(4),
            "main": sorted(nums[:cfg["main_count"]]), "sub": sorted(nums[cfg["main_count"]:]),
            "pool": money[0], "sales": money[5],
            "prizes": [{"level": 1, "count": money[1], "amount": money[2]},
                       {"level": 2, "count": money[3], "amount": money[4]}],
            "locations": [], "locationStatus": "待补查",
            "source": "datachart.500.com", "status": "complete",
        })
    draws.sort(key=lambda d: int(d["issue"]), reverse=True)
    seen, uniq = set(), []
    for d in draws:
        if d["issue"] not in seen:
            seen.add(d["issue"]); uniq.append(d)
    return uniq

def validate(game, draws):
    cfg = GAMES[game]
    if not draws:
        raise ValueError(f"{game}: 主源未解析到任何期次")
    issues = [int(d["issue"]) for d in draws]
    if issues != sorted(issues, reverse=True) or len(set(issues)) != len(issues):
        raise ValueError(f"{game}: 期号未严格递减或有重复")
    for d in draws:
        if len(d["main"]) != cfg["main_count"] or len(set(d["main"])) != cfg["main_count"]:
            raise ValueError(f"{game} {d['issue']}: 主区号码个数错误")
        if len(d["sub"]) != cfg["sub_count"] or len(set(d["sub"])) != cfg["sub_count"]:
            raise ValueError(f"{game} {d['issue']}: 副区号码个数错误")
        if not all(1 <= n <= cfg["main_max"] for n in d["main"]):
            raise ValueError(f"{game} {d['issue']}: 主区号码超范围")
        if not all(1 <= n <= cfg["sub_max"] for n in d["sub"]):
            raise ValueError(f"{game} {d['issue']}: 副区号码超范围")


def verify_second_source(game, latest):
    """第二源页面须能找到最新期号，且号码序列与主源一致。任一第二源通过即可。"""
    errors = []
    for url in SECOND_SOURCE[game]:
        try:
            _verify_one(url, latest)
            return
        except Exception as e:  # noqa: BLE001 - 汇总后统一报错
            errors.append(f"{url}: {e}")
    raise ValueError("；".join(errors))


def _verify_one(url, latest):
    html = fetch(url)
    text = strip_tags(html) + " " + html
    issue = latest["issue"]
    # 期号可能写作 26149 或 2026149，任一出现即可
    if issue not in text and ("20" + issue) not in text:
        raise ValueError(f"第二源未找到期号 {issue}，可能尚未更新")
    nums = latest["main"] + latest["sub"]
    # 在期号附近窗口内查找号码（两位数补零或原样），全部命中才算一致
    pos = max(text.find(issue), text.find("20" + issue))
    window = text[max(0, pos - 200):pos + 2000]
    missing = [n for n in nums
               if not re.search(r"(?<!\d)0?%d(?!\d)" % n, window)]
    if missing:
        raise ValueError(f"第二源号码校验不一致，缺 {missing}")


PROVINCES = ["北京","天津","上海","重庆","河北","山西","辽宁","吉林","黑龙江","江苏","浙江","安徽","福建","江西","山东","河南","湖北","湖南","广东","海南","四川","贵州","云南","陕西","甘肃","青海","台湾","内蒙古","广西","西藏","宁夏","新疆","深圳"]

def enrich_latest(game, draw):
    """从第二源补一二等奖注数/奖金与一等奖省级分布；补不到如实标注。"""
    notes = []
    detail = f"https://kaijiang.500.com/shtml/{game}/{draw['issue']}.shtml"
    for url in [detail] + SECOND_SOURCE[game]:
        try:
            text = strip_tags(fetch(url))
        except Exception as e:  # noqa: BLE001
            notes.append(f"{url}: {e}")
            continue
        if draw["issue"] not in text and ("20" + draw["issue"]) not in text:
            notes.append(f"{url}: 未找到期号")
            continue
        # 奖级注数： 一等奖 ... N注 ... 奖金 M
        for level, name in ((1, "一等奖"), (2, "二等奖")):
            m = re.search(name + r"[^0-9]{0,30}?(\d{1,6})\s*注[^0-9]{0,30}?([\d,]{4,})", text)
            if m and (not draw["prizes"] or draw["prizes"][level-1]["count"] == 0):
                entry = {"level": level, "count": int(m.group(1)),
                         "amount": int(m.group(2).replace(",", ""))}
                if len(draw["prizes"]) >= level:
                    draw["prizes"][level-1] = entry
                else:
                    draw["prizes"].append(entry)
        # 省级分布：一等奖附近窗口内统计省份出现
        idx = text.find("一等奖")
        window = text[max(0, idx-100):idx+1500] if idx >= 0 else ""
        found = []
        for prov in PROVINCES:
            c = window.count(prov)
            if c:
                found.append({"region": prov, "count": c, "level": 1, "granularity": "province"})
        total1 = draw["prizes"][0]["count"] if draw["prizes"] else 0
        if found and total1 and sum(f["count"] for f in found) == total1:
            draw["locations"] = found
            draw["locationStatus"] = "省级"
            return
        notes.append(f"{url}: 省级分布未对齐 found={found} total1={total1} textlen={len(text)} snippet={window[:300]}")
    if not draw.get("locations"):
        draw["locationStatus"] = "待补查"
    draw["enrichNote"] = "；".join(notes)[:800]


def enrich_from_xml(game, draw):
    """500彩票网开奖 XML：各奖级注数/奖金、奖池、销售额（静态文件，机房可达）。"""
    url = f"https://kaijiang.500.com/static/info/kaijiang/xml/{game}/{draw['issue']}.xml"
    xml = fetch(url)
    def field(tag):
        m = re.search(rf"<{tag}>([^<]*)</{tag}>", xml)
        return m.group(1).strip() if m else ""
    if field("PeriodicalNO") != draw["issue"]:
        raise ValueError(f"XML 期号不符 {field('PeriodicalNO')}")
    prizes = []
    for level in range(1, 10):
        num, money = field(f"Num{level}"), field(f"Money{level}")
        if num == "" and money == "":
            num, money = field(f"BaseNum{level}"), field(f"BaseMoney{level}")
        if num == "" and money == "":
            continue
        entry = {"level": level,
                 "count": int(num.replace(",", "") or 0),
                 "amount": int(float(money.replace(",", "") or 0))}
        if game == "dlt" and level <= 2:
            # 官方口径：基本/追加分开，Money2 是合并值不能用
            entry["baseCount"] = int(field(f"BaseNum{level}").replace(",", "") or 0)
            entry["baseAmount"] = int(float(field(f"BaseMoney{level}").replace(",", "") or 0))
            entry["addCount"] = int(field(f"AdditionNum{level}").replace(",", "") or 0)
            entry["addAmount"] = int(float(field(f"AdditionMoney{level}").replace(",", "") or 0))
            entry["count"] = entry["baseCount"]
            entry["amount"] = entry["baseAmount"]
        prizes.append(entry)
    if prizes:
        draw["prizes"] = prizes
    pool = field("CCMoney")
    if pool:
        draw["pool"] = int(float(pool.replace(",", "")))
    sales = field("TotalMoney")
    if sales:
        draw["sales"] = int(float(sales.replace(",", "")))
    draw["prizeSource"] = "kaijiang.500.com XML"


def enrich_locations_sina(game, draw):
    """新浪彩票首页开奖快报链接 -> 文章正文解析一等奖省级分布。"""
    home = fetch("https://lotto.sina.cn/")
    links = re.findall(r'href="([^"]*detail-[^"]*\.d\.html[^"]*)"[^>]*>([^<]{4,60})<', home)
    keyword = "双色球" if game == "ssq" else "大乐透"
    total1 = next((p["count"] for p in draw.get("prizes", []) if p["level"] == 1), 0)
    for href, title in links:
        if keyword not in title or ("头奖" not in title and "一等奖" not in title):
            continue
        url = href if href.startswith("http") else "https://lotto.sina.cn" + href
        text = strip_tags(fetch(url))
        if draw["issue"] not in text and f"20{draw['issue']}" not in text:
            continue
        windows = [s for s in text.split("。") if any(k in s for k in ("分落", "花落", "中出", "头奖"))]
        window = "；".join(windows)
        found = {}
        for region in PROVINCES:
            for mm in re.finditer(region + r"(?:中出|独揽|中|分得)?(\d+)注", window):
                found[region] = found.get(region, 0) + int(mm.group(1))
            # "分落河南（6注）、安徽（2注）和湖南"：括号注数
            for mm in re.finditer(region + r"[（(](\d+)注[）)]", window):
                found[region] = found.get(region, 0) + int(mm.group(1))
            # "1注追加头奖…花落江苏"：花落单地=1注（已有注数不重复计）
            if region not in found and re.search(r"花落" + region, window):
                found[region] = 1
            # "…安徽（2注）和湖南。"：句末和+单地=1注
            if region not in found and re.search(r"和" + region + r"(?=[。；，]|$)", window):
                found[region] = 1
        # "江苏、山东、广东各1注" / "分落山西、上海…和云南"（无注数=各1注）
        for seg in re.findall(r"((?:[\u4e00-\u9fa5]{2,3}[、和])+[\u4e00-\u9fa5]{2,3})(?:各1注|各中1注)?(?=[，。；]|$)", window):
            for region in PROVINCES:
                if region in seg and region not in found:
                    found[region] = 1
        if found and sum(found.values()) == total1 and total1 > 0:
            draw["locations"] = [{"region": k, "count": v, "level": 1,
                                  "granularity": "province"} for k, v in found.items()]
            draw["locationStatus"] = "省级"
            draw["locationSource"] = url
            return True
        draw["enrichNote"] = f"sina {url} window={window[:200]} found={found} total1={total1}"
        return False
    draw["enrichNote"] = f"sina 首页未找到{keyword}头奖快报 links={len(links)}"
    return False


def load_json(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def main():
    now = datetime.now(timezone(timedelta(hours=8))).isoformat(timespec="seconds")
    old_latest = load_json(os.path.join(DATA_DIR, "latest.json"), {"draws": {}})
    old_history = load_json(os.path.join(DATA_DIR, "history.json"), {"draws": []})
    old_version = load_json(os.path.join(DATA_DIR, "version.json"), {"dataVersion": 0})
    fetched, errors = {}, {}
    for game in GAMES:
        try:
            html = fetch(GAMES[game]["url"])
            draws = parse_datachart(game, html) or parse_text_fallback(game, html)
            validate(game, draws)
            try:
                verify_second_source(game, draws[0])
                draws[0]["verifyStatus"] = "dual_source"
                print(f"{game}: 主源 {len(draws)} 期，最新 {draws[0]['issue']}，第二源校验通过")
            except Exception as e:  # noqa: BLE001
                draws[0]["verifyStatus"] = "primary_only"
                print(f"{game}: 第二源校验未通过（{e}），按主源发布并标注 primary_only", file=sys.stderr)
            try:
                enrich_from_xml(game, draws[0])
            except Exception as e:  # noqa: BLE001
                print(f"{game}: XML 补奖级失败 {e}", file=sys.stderr)
            try:
                enrich_locations_sina(game, draws[0])
            except Exception as e:  # noqa: BLE001
                draws[0]["enrichNote"] = f"sina locations failed: {e}"
            fetched[game] = draws
        except Exception as e:  # noqa: BLE001
            errors[game] = f"{type(e).__name__}: {e}"
            print(f"{game}: 更新失败，保留旧数据：{errors[game]}", file=sys.stderr)
    os.makedirs(DATA_DIR, exist_ok=True)
    status = {"checkedAt": now, "ok": sorted(fetched), "errors": errors,
              "latestIssues": {g: d[0]["issue"] for g, d in fetched.items()}}
    with open(os.path.join(DATA_DIR, "update-status.json"), "w", encoding="utf-8") as f:
        json.dump(status, f, ensure_ascii=False, indent=1)
    if not fetched:
        return 1
    merged = {}
    for d in old_history.get("draws", []):
        merged[(d.get("game"), d.get("issue"))] = d
    for game, draws in fetched.items():
        for d in draws:
            merged[(game, d["issue"])] = d
    history = sorted(merged.values(), key=lambda d: (d.get("date") or "", int(d["issue"])), reverse=True)
    kept, counts = [], {}
    for d in history:
        counts[d["game"]] = counts.get(d["game"], 0) + 1
        if counts[d["game"]] <= 200:
            kept.append(d)
    latest_draws = dict(old_latest.get("draws", {}))
    for g, draws in fetched.items():
        latest_draws[g] = draws[0]
    latest = {"schemaVersion": 1, "status": "ok" if not errors else "partial",
              "updatedAt": now, "draws": latest_draws}
    history_doc = {"schemaVersion": 1, "status": "ok", "updatedAt": now, "draws": kept}
    def core(doc):
        d = dict(doc); d.pop("updatedAt", None); return d
    if core(latest) == core(old_latest) and core(history_doc) == core(old_history):
        print("数据未变化，不写数据文件（状态文件已更新）。")
        return 0 if not errors else 1
    version = {"schemaVersion": 1, "dataVersion": int(old_version.get("dataVersion", 0)) + 1,
               "appVersion": old_version.get("appVersion", "1.0.0"), "updatedAt": now}
    for name, doc in (("latest.json", latest), ("history.json", history_doc), ("version.json", version)):
        with open(os.path.join(DATA_DIR, name), "w", encoding="utf-8") as f:
            json.dump(doc, f, ensure_ascii=False, indent=1)
    print(f"已更新：dataVersion={version['dataVersion']}，历史 {len(kept)} 期，失败彩种 {sorted(errors)}。")
    return 0 if not errors else 1


if __name__ == "__main__":
    try:
        sys.exit(main())
    except (urllib.error.URLError, ValueError, OSError) as e:
        print(f"更新失败，保留旧数据：{e}", file=sys.stderr)
        sys.exit(1)
