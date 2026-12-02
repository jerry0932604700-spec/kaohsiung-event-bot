
# -*- coding: utf-8 -*-
"""GitHub Actions 活動通知：定期偵測新活動，並發送每日摘要。"""
import os, re, json, hashlib, html
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
import requests

TZ = ZoneInfo("Asia/Taipei")
DATA = Path("data")
STATE = DATA / "notification_state.json"
TOURISM_API = "https://khh.travel/zh-tw/OpenData/EventNgisXML"
CULTURE_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all"
EXHIBIT_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=6"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KaohsiungEventBot/1.0)"}

def clean(x):
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(x or "")))).strip()

def get(row, *keys):
    d = {str(k).lower(): v for k, v in row.items()}
    return next((d[k.lower()] for k in keys if d.get(k.lower()) not in (None, "")), "")

def dt(x):
    s = str(x or "")
    m = re.search(r"(20\d{2})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})", s)
    if not m:
        return ""
    try:
        return date(int(m.group(1)), int(m.group(2)), int(m.group(3))).isoformat()
    except ValueError:
        return ""

def walk(x):
    if isinstance(x, dict):
        yield x
        for v in x.values():
            yield from walk(v)
    elif isinstance(x, list):
        for v in x:
            yield from walk(v)

def rows_of(p):
    if isinstance(p, list):
        return p
    if isinstance(p, dict):
        for k in ("data", "Data", "result", "results", "items", "records"):
            if isinstance(p.get(k), list):
                return p[k]
    return list(walk(p))

def event(name, start, end, place, address, price, desc, url, source, category=""):
    name = clean(name)
    if not name:
        return None
    s, e = dt(start), dt(end) or dt(start)
    if e and e < date.today().isoformat():
        return None
    raw = f"{name} {desc}".lower()
    if not category:
        for label, words in [
            ("動漫／同人活動", ["動漫", "同人", "acg", "cosplay"]),
            ("快閃店", ["快閃", "pop up", "popup"]),
            ("展覽", ["展覽", "特展", "美術展", "博覽會"]),
            ("市集／夜市", ["市集", "夜市"]),
            ("演唱會／音樂", ["演唱會", "音樂會", "音樂祭"]),
            ("親子／家庭活動", ["親子", "兒童", "家庭"]),
            ("講座／論壇", ["講座", "論壇", "研討會", "座談會"]),
            ("運動／賽事", ["路跑", "馬拉松", "球賽", "籃球", "足球", "棒球", "賽事"]),
            ("節慶／大型活動", ["嘉年華", "燈會", "節慶", "文化季", "藝術季", "跨年"]),
            ("藝文／表演", ["表演", "戲劇", "藝文", "劇場"])
        ]:
            if any(w in raw for w in words):
                category = label
                break
    item = {
        "name": name, "start": s, "end": e,
        "place": clean(place) or "詳見公告",
        "address": clean(address),
        "price": clean(price) or "請以公告為準",
        "description": clean(desc)[:600],
        "url": url if str(url).startswith("http") else "",
        "source": source,
        "type": category or "其他活動"
    }
    key = "|".join([
        re.sub(r"\s+", "", name).lower(), s,
        re.sub(r"\s+", "", item["place"]).lower()
    ])
    item["id"] = hashlib.sha256(key.encode()).hexdigest()[:20]
    return item

def fetch_all():
    out, errors = [], []
    try:
        r = requests.get(TOURISM_API, headers=HEADERS, timeout=25)
        r.raise_for_status()
        try:
            p = r.json()
            candidates = list(walk(p))
        except Exception:
            import xml.etree.ElementTree as ET
            root = ET.fromstring(r.content)
            candidates = []
            for node in root.iter():
                d = {}
                for c in node.iter():
                    if c is not node and c.text and c.text.strip():
                        d[c.tag.split('}')[-1]] = c.text.strip()
                if d:
                    candidates.append(d)
        for row in candidates:
            if not isinstance(row, dict):
                continue
            name = get(row, "Name", "EventName", "活動名稱", "title")
            if name:
                x = event(
                    name,
                    get(row, "Start", "StartDate", "StartDateTime", "startDate"),
                    get(row, "End", "EndDate", "EndDateTime", "endDate"),
                    get(row, "Location", "Place", "Venue"),
                    get(row, "Add", "Address", "address"),
                    get(row, "Charge", "FeeInfo", "Price"),
                    get(row, "Description", "介紹", "活動內容"),
                    get(row, "Map", "WebsiteURL", "URL"),
                    "高雄旅遊網（觀光局）",
                    get(row, "Class1", "Class2", "ActivityClass")
                )
                if x:
                    out.append(x)
    except Exception as e:
        errors.append("高雄旅遊網：" + str(e)[:150])

    for api, source in [
        (CULTURE_API, "文化部 iCulture 藝文活動"),
        (EXHIBIT_API, "文化部展覽資訊")
    ]:
        try:
            r = requests.get(api, headers=HEADERS, timeout=25)
            r.raise_for_status()
            p = r.json()
            for row in rows_of(p):
                if not isinstance(row, dict):
                    continue
                sessions = row.get("showInfo") or row.get("showinfo") or [{}]
                if isinstance(sessions, dict):
                    sessions = [sessions]
                for ss in sessions:
                    if not isinstance(ss, dict):
                        ss = {}
                    place = get(ss, "locationName", "venue") or get(row, "locationName", "venue", "showUnit")
                    addr = get(ss, "location", "address") or get(row, "location", "address")
                    if "高雄" not in f"{place} {addr}":
                        continue
                    x = event(
                        get(row, "title", "titile", "activityName", "name"),
                        get(row, "startDate", "start") or get(ss, "time", "startDate"),
                        get(row, "endDate", "end") or get(ss, "endTime", "endDate"),
                        place, addr,
                        get(ss, "price", "Price", "onSales") or get(row, "Price", "price"),
                        get(row, "descriptionFilterHtml", "description", "comment"),
                        get(row, "sourceWebPromote", "webSales", "url") or "https://cloud.culture.tw/",
                        source, get(row, "category")
                    )
                    if x:
                        out.append(x)
        except Exception as e:
            errors.append(source + "：" + str(e)[:150])

    merged = {}
    for x in out:
        k = (re.sub(r"\s+", "", x["name"]).lower(), x["start"])
        if k not in merged:
            merged[k] = x
        else:
            old = merged[k]
            old["source"] = "、".join(sorted(set(old["source"].split("、") + [x["source"]])))
            for f in ("description", "address", "url"):
                if len(x.get(f, "")) > len(old.get(f, "")):
                    old[f] = x[f]
    return list(merged.values()), errors

def send(msg):
    url = os.getenv("DISCORD_WEBHOOK_URL", "")
    if not url:
        raise RuntimeError("缺少 DISCORD_WEBHOOK_URL Secret")
    if not msg.strip():
        return
    for i in range(0, len(msg), 1850):
        r = requests.post(url, json={"content": msg[i:i+1850]}, timeout=20)
        r.raise_for_status()

def fmt(x):
    dates = x["start"] or "日期未提供"
    if x["end"] and x["end"] != x["start"]:
        dates += "～" + x["end"]
    link = x["url"] or "（請查看資料來源公告）"
    return (
        f"**{x['name']}**\n"
        f"類型：{x['type']}｜日期：{dates}\n"
        f"地點：{x['place']}\n"
        f"費用：{x['price']}\n"
        f"來源：{x['source']}\n{link}"
    )

def main():
    DATA.mkdir(exist_ok=True)
    events, errors = fetch_all()
    state = json.loads(STATE.read_text("utf-8")) if STATE.exists() else {
        "seen": [], "last_digest": ""
    }
    seen = set(state.get("seen", []))
    new = [x for x in events if x["id"] not in seen]
    first_run = not bool(seen)

    if first_run:
        state["seen"] = [x["id"] for x in events]
        send(
            "🤖 **高雄活動情報站已完成首次資料同步**\n"
            "目前收錄 " + str(len(events)) +
            " 筆近期活動。之後發現新活動時會自動通知。"
        )
    else:
        for x in new:
            send("🆕 **發現高雄新活動！**\n" + fmt(x))
        state["seen"] = list(seen | {x["id"] for x in events})[-5000:]

    now = datetime.now(TZ)
    if os.getenv("RUN_DAILY_DIGEST", "false").lower() == "true":
        today = now.date().isoformat()
        upcoming = [x for x in events if not x["start"] or x["start"] >= today]
        upcoming.sort(key=lambda x: x["start"] or "9999-99-99")
        lines = [
            f"☀️ **高雄活動每日摘要｜{today}**",
            f"目前整理到 {len(upcoming)} 筆尚未結束的活動。"
        ]
        if upcoming:
            lines += [fmt(x) for x in upcoming[:12]]
            if len(upcoming) > 12:
                lines.append(f"另有 {len(upcoming)-12} 筆，請至活動查詢網站查看。")
        else:
            lines.append("目前來源沒有取得可列出的近期活動。")
        if errors:
            lines.append("⚠️ 部分來源暫時無法連線：" + "；".join(errors))
        send("\n\n".join(lines))

    state["last_checked"] = now.isoformat(timespec="seconds")
    state["event_count"] = len(events)
    STATE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
    if errors:
        print("來源錯誤：", " | ".join(errors))
    print(f"完成：取得 {len(events)} 筆活動；本次新活動 {0 if first_run else len(new)} 筆")

if __name__ == "__main__":
    main()
