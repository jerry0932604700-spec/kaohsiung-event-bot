# -*- coding: utf-8 -*-
"""高雄活動與展覽智慧查詢機器人｜Windows 完整版
功能：API 健康檢查、每 5 分鐘自動刷新、來源獨立錯誤處理、JSON 備援、Gemini 狀態檢查。
執行：streamlit run app.py
"""
from __future__ import annotations

import csv
import html
import io
import json
import os
import re
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import requests
import streamlit as st

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st_autorefresh = None

try:
    from zoneinfo import ZoneInfo
    LOCAL_TZ = ZoneInfo("Asia/Taipei")
except Exception:
    LOCAL_TZ = None

st.set_page_config(page_title="高雄活動與展覽智慧查詢機器人", page_icon="🤖", layout="wide")

# ─────────────────────────────────────────────────────────────
# 設定：可在 .streamlit/secrets.toml 或 Windows 環境變數調整
# ─────────────────────────────────────────────────────────────
BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data"
CACHE_FILE = DATA_DIR / "last_good_events.json"
STATUS_FILE = DATA_DIR / "source_status.json"
DATA_DIR.mkdir(exist_ok=True)

TOURISM_API = "https://khh.travel/zh-tw/OpenData/EventNgisXML"
CULTURE_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all"
MOC_EXHIBITIONS_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=6"
ACGNCC_EVENTS_URL = "https://expo.acgncc.com/"

TOURISM_HOME = "https://khh.travel/zh-tw/"
CULTURE_HOME = "https://khcc.kcg.gov.tw/"
MOC_HOME = "https://cloud.culture.tw/"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KaohsiungEventBot/3.0)", "Accept": "*/*"}
TIMEOUT = int(os.getenv("API_TIMEOUT", "18"))
REFRESH_SECONDS = int(os.getenv("REFRESH_SECONDS", "300"))
RETRY_COUNT = int(os.getenv("API_RETRY_COUNT", "2"))
MAX_CACHE_AGE_DAYS = int(os.getenv("MAX_CACHE_AGE_DAYS", "30"))


def now_local() -> datetime:
    return datetime.now(LOCAL_TZ) if LOCAL_TZ else datetime.now()


def get_secret(name: str, default: str = "") -> str:
    try:
        value = st.secrets.get(name, default)
        if value:
            return str(value).strip()
    except Exception:
        pass
    return os.getenv(name, default).strip()


def clean_text(value: Any) -> str:
    if value is None:
        return ""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(value)))).strip()


def parse_date(value: Any):
    if value is None:
        return None
    s = str(value).strip()
    if not s:
        return None
    m = re.search(r"(20\d{2})[-/.年]?(\d{1,2})[-/.月]?(\d{1,2})", s)
    if m:
        try:
            return date(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    m = re.search(r"(?:民國)?(\d{2,3})年(\d{1,2})月(\d{1,2})日?", s)
    if m:
        try:
            y = int(m.group(1))
            return date(y + 1911 if y < 1911 else y, int(m.group(2)), int(m.group(3)))
        except ValueError:
            return None
    return None


def infer_type(name="", desc="", raw=""):
    """依活動名稱與介紹，歸類為七大活動類型。"""
    text = f"{name} {desc} {raw}".lower()
    rules = [
        ("動漫活動", ["動漫", "漫畫展", "cosplay", "同人", "acgn", "電競", "遊戲活動"]),
        ("快閃活動", ["快閃", "期間限定", "限定店", "popup", "pop-up"]),
        ("音樂表演", ["演唱會", "音樂祭", "音樂會", "live演出", "live house", "音樂表演"]),
        ("親子活動", ["親子", "兒童", "幼兒", "家庭日"]),
        ("市集", ["市集", "夜市", "文創攤", "特色攤位"]),
        ("展覽", ["展覽", "特展", "美展", "攝影展", "藝術展", "博物館展", "畫展"]),
        ("其他活動", ["講座", "論壇", "節慶", "校園活動", "運動賽事", "路跑",
                    "嘉年華", "工作坊", "研習", "比賽", "戲劇", "劇場", "舞蹈", "表演", "藝文"]),
    ]
    for label, words in rules:
        if any(word in text for word in words):
            return label
    return "其他活動"


def normalize_event(name, start=None, end=None, place="", address="", price="", desc="",
                    url="", source="", category="", raw=""):
    name = clean_text(name)
    if not name:
        return None
    sd = parse_date(start)
    ed = parse_date(end) or sd
    link = str(url).strip()
    if not link.startswith(("http://", "https://")):
        link = ""
    return {
        "name": name,
        "type": clean_text(category) or infer_type(name, desc, raw),
        "start": sd.isoformat() if sd else "",
        "end": ed.isoformat() if ed else "",
        "place": clean_text(place) or "詳見官方公告",
        "address": clean_text(address),
        "price": clean_text(price) or "請以主辦單位公告為準",
        "description": clean_text(desc) or "詳細內容請查看官方來源。",
        "url": link,
        "source": source,
    }


def pick(row: dict, *keys):
    lower = {str(k).lower(): v for k, v in row.items()}
    for key in keys:
        value = lower.get(key.lower())
        if value not in (None, ""):
            return value
    return ""


def unwrap_json(payload):
    """從常見 API 包裝格式中取出資料列；找不到時回傳空清單。"""
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("data", "Data", "result", "results", "items", "活動資料", "records"):
            value = payload.get(key)
            if isinstance(value, list):
                return value
        # 有些 API 會在多層物件中包住資料陣列
        for value in payload.values():
            if isinstance(value, (dict, list)):
                rows = unwrap_json(value)
                if rows:
                    return rows
    return []


def walk_dicts(value):
    """遞迴走訪 JSON 中所有物件，避免資料被包在不固定的巢狀欄位。"""
    if isinstance(value, dict):
        yield value
        for child in value.values():
            yield from walk_dicts(child)
    elif isinstance(value, list):
        for child in value:
            yield from walk_dicts(child)


def moc_event_rows(rows, source_name):
    """解析文化部格式；場次 showInfo 通常是巢狀陣列。"""
    events = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        sessions = row.get("showInfo") or row.get("showinfo") or row.get("show_info") or []
        if isinstance(sessions, dict):
            sessions = [sessions]
        if not isinstance(sessions, list) or not sessions:
            sessions = [{}]
        for session in sessions:
            if not isinstance(session, dict):
                session = {}
            address = pick(session, "location", "address") or pick(row, "location", "address")
            place = pick(session, "locationName", "venue") or pick(row, "locationName", "venue", "showUnit")
            if "高雄" not in f"{address} {place}":
                continue
            event = normalize_event(
                pick(row, "title", "titile", "activityName", "name"),
                pick(row, "startDate", "start") or pick(session, "time", "startDate"),
                pick(row, "endDate", "end") or pick(session, "endTime", "endDate"),
                place, address,
                pick(session, "price", "Price", "onSales") or pick(row, "Price", "price", "onSales"),
                pick(row, "descriptionFilterHtml", "description", "comment"),
                pick(row, "sourceWebPromote", "webSales", "url"),
                source_name, pick(row, "category"), str(row))
            if event:
                event["url"] = event["url"] or MOC_HOME
                events.append(event)
    return events


def request_with_retry(url: str):
    last_error = None
    for attempt in range(RETRY_COUNT + 1):
        try:
            response = requests.get(url, headers=HEADERS, timeout=TIMEOUT)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
            if attempt < RETRY_COUNT:
                time.sleep(1.2 * (attempt + 1))
    raise RuntimeError(f"連線失敗：{last_error}")

    
def _tourism_row_to_event(row: dict):
    """將觀光局資料欄位轉成統一活動格式。"""
    name = pick(row, "Name", "EventName", "活動名稱", "title")
    if not name:
        return None

    event = normalize_event(
        name,
        pick(row, "Start", "StartDate", "StartDateTime", "startDate"),
        pick(row, "End", "EndDate", "EndDateTime", "endDate"),
        pick(row, "Location", "Place", "Venue", "locationName"),
        pick(row, "Add", "Address", "PostalAddress", "address"),
        pick(row, "Charge", "FeeInfo", "Price", "price"),
        pick(row, "Description", "介紹", "活動內容", "Travellinginfo"),
        pick(row, "Map", "WebsiteURL", "URL", "Website", "url"),
        "高雄旅遊網（觀光局）",
        pick(row, "Class1", "Class2", "ActivityClass", "category"),
        raw=str(row)
    )

    if event:
        event["url"] = event["url"] or TOURISM_HOME
        extra = []
        for label, keys in [
            ("主辦單位", ("Org", "Orgname", "Organization")),
            ("參加方式", ("Particpation", "Participation")),
            ("交通資訊", ("Travellinginfo",)),
            ("停車資訊", ("Parkinginfo",)),
            ("備註", ("Remarks",)),
        ]:
            value = clean_text(pick(row, *keys))
            if value and value not in event["description"]:
                extra.append(f"{label}：{value}")

        if extra:
            event["description"] = (
                event["description"] + "；" + "；".join(extra)
            )[:1500]

    return event


def _xml_element_to_dict(element):
    values = {}
    for key, value in element.attrib.items():
        values[str(key).split("}")[-1]] = value
    for child in element.iter():
        if child is element:
            continue
        key = str(child.tag).split("}")[-1]
        value = (child.text or "").strip()
        if value:
            values[key] = value
    return values


def fetch_tourism():
    response = request_with_retry(TOURISM_API)
    body = response.text.lstrip("\ufeff \t\r\n")
    if not body:
        raise ValueError(f"HTTP {response.status_code} 回應內容為空")

    events = []
    content_type = response.headers.get("Content-Type", "").lower()
    looks_json = ("json" in content_type or body.startswith(("[", "{")))
    if looks_json:
        try:
            payload = response.json()
        except ValueError:
            payload = None
        if payload is not None:
            candidates = [x for x in walk_dicts(payload) if isinstance(x, dict)]
            seen = set()
            for row in candidates:
                if not pick(row, "Name", "EventName", "活動名稱", "title"):
                    continue
                marker = (
                    str(pick(row, "Id", "ID")),
                    clean_text(pick(row, "Name", "EventName", "活動名稱", "title")),
                    str(pick(row, "Start", "StartDate", "StartDateTime")))
                if marker in seen:
                    continue
                seen.add(marker)
                event = _tourism_row_to_event(row)
                if event:
                    events.append(event)

    if not events:
        import xml.etree.ElementTree as ET
        try:
            root = ET.fromstring(response.content)
        except ET.ParseError as exc:
            preview = re.sub(r"\s+", " ", body[:180])
            raise ValueError(
                f"HTTP {response.status_code} 有回應，但不是可辨識的活動 JSON/XML；"
                f"Content-Type={content_type or '未提供'}；內容開頭={preview!r}"
            ) from exc

        record_nodes = []
        for node in root.iter():
            row = _xml_element_to_dict(node)
            if pick(row, "Name", "EventName", "活動名稱"):
                record_nodes.append(row)
        seen = set()
        for row in record_nodes:
            marker = (
                str(pick(row, "Id", "ID")),
                clean_text(pick(row, "Name", "EventName", "活動名稱")),
                str(pick(row, "Start", "StartDate")))
            if marker in seen:
                continue
            seen.add(marker)
            event = _tourism_row_to_event(row)
            if event:
                events.append(event)

    events = deduplicate(events)
    if not events:
        preview = re.sub(r"\s+", " ", body[:180])
        raise ValueError(
            f"HTTP {response.status_code} 有回應，但未找到含活動名稱的資料列；"
            f"Content-Type={content_type or '未提供'}；內容開頭={preview!r}"
        )
    return events, f"HTTP {response.status_code}｜解析 {len(events)} 筆"


def fetch_culture():
    response = request_with_retry(CULTURE_API)
    payload = response.json()
    rows = unwrap_json(payload)
    if not rows:
        rows = [x for x in walk_dicts(payload) if pick(x, "title", "titile", "activityName", "name")]
    events = moc_event_rows(rows, "文化部 iCulture 藝文活動")
    if not rows:
        raise ValueError("API 回傳空清單或資料格式無法辨識")
    return events, f"HTTP {response.status_code}｜高雄活動 {len(events)} 筆／原始 {len(rows)} 筆"


def fetch_moc_exhibitions():
    response = request_with_retry(MOC_EXHIBITIONS_API)
    payload = response.json()
    rows = unwrap_json(payload)
    if not rows:
        rows = [x for x in walk_dicts(payload) if pick(x, "title", "titile", "activityName", "name")]
    events = moc_event_rows(rows, "文化部展覽資訊（替代來源）")
    if not rows:
        raise ValueError("展覽 API 回傳空清單或資料格式無法辨識")
    return events, f"HTTP {response.status_code}｜高雄展覽 {len(events)} 筆／原始 {len(rows)} 筆"


def fetch_acgncc_events():
    """讀取 ACGNCC 活動中心，只收錄可辨識為高雄的活動。"""
    from html.parser import HTMLParser
    from urllib.parse import urljoin

    class LinkParser(HTMLParser):
        def __init__(self):
            super().__init__()
            self.links, self.current = [], None

        def handle_starttag(self, tag, attrs):
            if tag.lower() == "a":
                href = dict(attrs).get("href", "")
                if href:
                    self.current = {"href": urljoin(ACGNCC_EVENTS_URL, href), "text": ""}

        def handle_data(self, data):
            if self.current is not None:
                self.current["text"] += data

        def handle_endtag(self, tag):
            if tag.lower() == "a" and self.current is not None:
                self.current["text"] = clean_text(self.current["text"])
                if self.current["text"]:
                    self.links.append(self.current)
                self.current = None

    response = request_with_retry(ACGNCC_EVENTS_URL)
    parser = LinkParser()
    parser.feed(response.text)
    page_text = clean_text(re.sub(r"<[^>]+>", " ", response.text))
    found, seen = [], set()

    for item in parser.links:
        title, url = item["text"], item["href"]
        if "acgncc.com" not in url or url in seen:
            continue
        if not any(w in title.lower() for w in
                   ["活動", "動漫", "同人", "市集", "展", "祭", "cosplay", "高捷", "kacg", "ffk"]):
            continue
        seen.add(url)
        pos = page_text.find(title)
        context = page_text[max(0, pos - 180):pos + 450] if pos >= 0 else title
        if not any(w in context for w in ["高雄", "駁二", "高雄車站", "美麗島", "高捷"]):
            continue
        dm = re.search(r"(20\d{2})[年./-](\d{1,2})[月./-](\d{1,2})", context)
        start = end = ""
        if dm:
            start = f"{int(dm.group(1)):04d}-{int(dm.group(2)):02d}-{int(dm.group(3)):02d}"
            end = start
        place_match = re.search(r"(駁二[^，。；]{0,25}|高雄車站|美麗島[^，。；]{0,20}|高捷[^，。；]{0,20})", context)
        place = place_match.group(1) if place_match else "高雄（詳見官方公告）"
        event = normalize_event(
            title, start, end, place, "", "", context[:450],
            url, "ACGNCC 原動漫遊官方活動中心")
        if event:
            found.append(event)

    found = deduplicate(found)
    if not found:
        raise ValueError("目前無法可靠辨識高雄活動，其他來源仍會正常更新。")
    return found, f"HTTP {response.status_code}｜辨識高雄活動 {len(found)} 筆"


def deduplicate(events):
    result = {}
    for event in events:
        key = (
            re.sub(r"\s+", "", event["name"]).lower(),
            event.get("start", ""),
            re.sub(r"\s+", "", event.get("place", "")).lower()
        )
        if key not in result:
            result[key] = event.copy()
            continue
        old = result[key]
        for field in ("address", "description", "url", "price"):
            if len(str(event.get(field, ""))) > len(str(old.get(field, ""))):
                old[field] = event[field]
        sources = set(old["source"].split("、")) | set(event["source"].split("、"))
        old["source"] = "、".join(sorted(sources))
    return list(result.values())
    
    
def save_json(path: Path, payload):
    temp = path.with_suffix(".tmp")
    temp.write_text(
        json.dumps(payload, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )
    temp.replace(path)


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return default


def refresh_sources(force=False):
    """各來源分開更新；失敗來源不會讓其他來源一起失敗。"""
    previous = read_json(CACHE_FILE, {"events": [], "updated_at": ""})
    previous_events = previous.get("events", [])
    previous_by_source = {}
    for event in previous_events:
        for src in str(event.get("source", "")).split("、"):
            previous_by_source.setdefault(src, []).append(event)

    sources = [
        ("高雄旅遊網（觀光局）", fetch_tourism),
        ("文化部 iCulture 藝文活動", fetch_culture),
        ("文化部展覽資訊（替代來源）", fetch_moc_exhibitions),
        ("ACGNCC 原動漫遊官方活動中心", fetch_acgncc_events),
    ]
    merged, statuses = [], {}
    for name, loader in sources:
        try:
            records, detail = loader()
            merged.extend(records)
            statuses[name] = {
                "ok": True,
                "detail": detail,
                "checked_at": now_local().isoformat(timespec="seconds"),
                "using_backup": False
            }
        except Exception as exc:
            backup = previous_by_source.get(name, [])
            merged.extend(backup)
            statuses[name] = {
                "ok": False,
                "detail": f"{type(exc).__name__}: {str(exc)[:220]}",
                "checked_at": now_local().isoformat(timespec="seconds"),
                "using_backup": bool(backup),
                "backup_count": len(backup),
            }

    merged = deduplicate(merged)
    fresh_count = sum(1 for s in statuses.values() if s["ok"])
    if merged:
        save_json(CACHE_FILE, {
            "events": merged,
            "updated_at": now_local().isoformat(timespec="seconds")
        })
    save_json(STATUS_FILE, statuses)
    return merged, statuses, fresh_count


def get_events(force=False):
    # 避免每次按查詢都重打 API；TTL 到期或手動刷新時更新。
    state = read_json(CACHE_FILE, {"events": [], "updated_at": ""})
    updated_at = state.get("updated_at", "")
    due = True
    if updated_at and not force:
        try:
            previous_time = datetime.fromisoformat(updated_at)
            due = (now_local() - previous_time).total_seconds() >= REFRESH_SECONDS
        except Exception:
            due = True
    if due or force:
        events, statuses, ok_count = refresh_sources(force=True)
        if events:
            return events, statuses, "已嘗試更新"
    state = read_json(CACHE_FILE, {"events": [], "updated_at": ""})
    statuses = read_json(STATUS_FILE, {})
    return state.get("events", []), statuses, "使用本機備援資料"


def gemini_key():
    return get_secret("GEMINI_API_KEY")


def check_gemini():
    key = gemini_key()
    if not key:
        return False, "未設定 GEMINI_API_KEY（基本關鍵字查詢仍可使用）"
    try:
        from google import genai
        client = genai.Client(api_key=key)
        response = client.models.generate_content(
            model=get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            contents="請只回答：Gemini 連線正常"
        )
        if not getattr(response, "text", None):
            return False, "Gemini 有回應，但沒有文字內容"
        return True, "Gemini API 連線成功"
    except Exception as exc:
        return False, f"{type(exc).__name__}: {str(exc)[:240]}"


def gemini_understand(question):
    key = gemini_key()
    if not key:
        return None, "未設定 Gemini，改用基本關鍵字理解"
    try:
        from google import genai
        client = genai.Client(api_key=key)
        today = date.today().isoformat()
        prompt = f"""你是高雄活動查詢系統的條件解析器。今天是 {today}。
只輸出 JSON，不要 Markdown。欄位：
category：展覽、市集、動漫活動、快閃活動、音樂表演、親子活動、其他活動或空字串。
location：地點或行政區，沒有則空字串。
start_date、end_date：YYYY-MM-DD 或空字串。
free_only：布林值。
keywords：字串陣列。
intent：繁體中文簡述。
若說近期/最近，日期為今天至 30 天後；這週末指接下來週六、週日。
類型依七大類判斷：展覽、市集、動漫活動、快閃活動、音樂表演、親子活動、其他活動。
使用者問題：{question}"""
        response = client.models.generate_content(
            model=get_secret("GEMINI_MODEL", "gemini-3.5-flash-lite"),
            contents=prompt,
            config={"response_mime_type": "application/json"})
        parsed = json.loads(response.text)
        if not isinstance(parsed, dict):
            raise ValueError("回傳格式不是 JSON 物件")
        return parsed, "Gemini 自然語言理解正常"
    except Exception as exc:
        return None, f"Gemini 暫時無法使用，改用關鍵字理解：{type(exc).__name__}"


def basic_understand(q):
    today = date.today()
    start = end = None
    if "今天" in q or "今日" in q:
        start = end = today
    elif "明天" in q:
        start = end = today + timedelta(days=1)
    elif "後天" in q:
        start = end = today + timedelta(days=2)
    elif "週末" in q or "周末" in q:
        start = today + timedelta(days=(5 - today.weekday()) % 7)
        if today.weekday() == 5:
            start = today
        end = start + timedelta(days=1)

    category = ""
    for label, words in [
        ("動漫活動", ["動漫", "同人", "cosplay", "漫畫", "電競"]),
        ("快閃活動", ["快閃", "限定店", "期間限定"]),
        ("音樂表演", ["演唱會", "音樂祭", "音樂會", "live"]),
        ("親子活動", ["親子", "兒童", "小朋友"]),
        ("市集", ["市集", "夜市", "文創"]),
        ("展覽", ["展覽", "特展", "美術館", "博物館"]),
        ("其他活動", ["講座", "節慶", "校園", "運動", "路跑", "表演"]),
    ]:
        if any(word in q.lower() for word in words):
            category = label
            break

    location = ""
    for area in ["左營", "鼓山", "鹽埕", "前金", "新興", "苓雅",
                 "三民", "楠梓", "鳳山", "前鎮", "小港", "旗津",
                 "岡山", "橋頭", "美濃", "大寮", "仁武", "鳥松"]:
        if area in q:
            location = area
            break

    free_only = any(word in q for word in ["免費", "不用錢", "免門票"])
    keywords = [word for word in [
        "駁二", "衛武營", "美術館", "文化中心", "夢時代",
        "巨蛋", "展覽", "市集", "動漫", "演唱會", "親子"
    ] if word in q]

    return {
        "category": category,
        "location": location,
        "start_date": start.isoformat() if start else "",
        "end_date": end.isoformat() if end else "",
        "free_only": free_only,
        "keywords": keywords,
        "intent": q
    }, "使用基本關鍵字理解"


def filter_events(events, criteria):
    result = []
    category = criteria.get("category", "")
    location = criteria.get("location", "")
    start = parse_date(criteria.get("start_date"))
    end = parse_date(criteria.get("end_date"))
    keywords = criteria.get("keywords", [])
    free_only = criteria.get("free_only", False)

    for event in events:
        if category and event.get("type") != category:
            continue
        if location and location not in (
            event.get("place", "") + event.get("address", "") +
            event.get("description", "")
        ):
            continue

        event_start = parse_date(event.get("start"))
        event_end = parse_date(event.get("end"))
        if start and event_end and event_end < start:
            continue
        if end and event_start and event_start > end:
            continue
        if free_only and not any(word in (
            event.get("price", "") + event.get("description", "")
        ) for word in ["免費", "免票", "自由入場", "免費參觀"]):
            continue

        if keywords:
            haystack = " ".join(str(event.get(k, "")) for k in (
                "name", "type", "place", "address", "description"
            )).lower()
            if not any(str(word).lower() in haystack for word in keywords):
                continue

        result.append(event)

    return result


def demo_events():
    today = date.today()
    return [
        normalize_event(
            "高雄港灣藝術展（示範資料）",
            today.isoformat(),
            (today + timedelta(days=14)).isoformat(),
            "駁二藝術特區",
            "高雄市鹽埕區",
            "依主辦單位公告",
            "這是系統展示用的示範活動，不代表真實活動資訊。",
            "https://khh.travel/zh-tw/",
            "系統示範資料",
            "展覽"
        )
    ]# ─────────────────────────────────────────────────────────────
# 介面與狀態
# ─────────────────────────────────────────────────────────────
st.markdown("""
<style>
.hero{padding:22px 26px;border-radius:16px;background:linear-gradient(120deg,#173b5e,#1685ae);color:white}
.hero h1{color:white;margin:0;font-size:1.8rem}
.hero p{color:#e7f6ff;margin:7px 0 0}
.note{color:#64748b;font-size:.9rem}
[data-testid="stMetric"]{background:#f6f9fc;padding:12px;border-radius:12px}
</style>
<div class="hero">
<h1>🤖 高雄活動與展覽智慧查詢機器人</h1>
<p>Gemini 智慧理解 × 官方資料整合 × API 健康檢查 × 自動更新 × 本機備援</p>
</div>
""", unsafe_allow_html=True)

if st_autorefresh:
    st_autorefresh(interval=REFRESH_SECONDS * 1000, key="kaohsiung_auto_refresh")

if "events" not in st.session_state:
    st.session_state.events = []
if "source_status" not in st.session_state:
    st.session_state.source_status = {}

with st.sidebar:
    st.header("⚙️ 系統控制")
    st.caption(f"自動刷新間隔：{REFRESH_SECONDS // 60} 分鐘（頁面開啟時）")
    force_refresh = st.button("🔄 立即更新官方資料", use_container_width=True)
    check_ai = st.button("🧠 檢查 Gemini 連線", use_container_width=True)
    st.divider()
    st.caption("快速查詢")

    quick = [
        "高雄近期有什麼展覽？",
        "這週末高雄有什麼親子活動？",
        "駁二最近有什麼活動？",
        "高雄有沒有免費的藝文活動？",
        "高雄有什麼音樂活動？",
        "高雄最近有沒有動漫展或 Cosplay？",
        "這週末有什麼文創市集或快閃店？",
    ]

    for q in quick:
        if st.button(q, use_container_width=True):
            st.session_state.question = q

if force_refresh or not st.session_state.events:
    with st.spinner("正在逐一檢查並更新官方資料來源…"):
        events, statuses, update_note = get_events(force=True)
    st.session_state.events = events
    st.session_state.source_status = statuses
else:
    events, statuses, update_note = get_events(force=False)
    st.session_state.events = events
    st.session_state.source_status = statuses

if not events:
    events = demo_events()
    st.warning(
        "目前官方 API 尚未取得可用資料，畫面改用「示範資料」。"
        "示範資料不是實際活動，請勿當作真實公告。"
    )

updated_state = read_json(CACHE_FILE, {"updated_at": ""})
last_updated = updated_state.get("updated_at") or "尚無成功更新紀錄"

ai_ok = None
if check_ai:
    with st.spinner("正在測試 Gemini API…"):
        ai_ok, ai_message = check_gemini()
    st.session_state.gemini_check = (
        ai_ok, ai_message, now_local().strftime("%Y-%m-%d %H:%M:%S")
    )

gemini_result = st.session_state.get("gemini_check")

c1, c2, c3, c4 = st.columns(4)
c1.metric("目前活動資料", f"{len(events)} 筆")
c2.metric(
    "官方來源正常",
    f"{sum(1 for s in statuses.values() if s.get('ok'))} / {len(statuses)}"
)
c3.metric(
    "Gemini 狀態",
    "已檢查" if gemini_result else ("金鑰已設定" if gemini_key() else "未設定")
)
c4.metric(
    "資料最後成功更新",
    last_updated[:16] if last_updated != "尚無成功更新紀錄" else "尚無紀錄"
)

with st.expander("🩺 API 健康檢查與資料備援狀態", expanded=True):
    st.caption(
        "每個來源獨立連線；失敗時會使用該來源上次成功保存的資料，"
        "不會因單一 API 故障而中斷全部系統。"
    )

    if statuses:
        for name, info in statuses.items():
            if info.get("ok"):
                st.success(f"🟢 {name}：{info.get('detail', '正常')}")
            else:
                backup_text = (
                    f"；已使用本機備援 {info.get('backup_count', 0)} 筆"
                    if info.get("using_backup")
                    else "；目前沒有該來源備援資料"
                )
                st.error(
                    f"🔴 {name}：{info.get('detail', '連線失敗')}{backup_text}"
                )
    else:
        st.info("尚無 API 檢查紀錄，請按左側「立即更新官方資料」。")

    if gemini_result:
        ok, message, checked_at = gemini_result
        (st.success if ok else st.warning)(
            f"Gemini：{message}（檢查時間：{checked_at}）"
        )
    else:
        st.info(
            "Gemini 尚未執行連線測試。按左側「檢查 Gemini 連線」"
            "即可確認金鑰與服務狀態。"
        )

st.divider()
st.subheader("🔎 活動智慧查詢")

question = st.text_input(
    "輸入你想找的活動",
    value=st.session_state.get("question", ""),
    placeholder="例如：這週末高雄有沒有免費展覽？"
)

if st.button("開始查詢", type="primary"):
    if not question.strip():
        st.warning("請先輸入查詢內容。")
    else:
        with st.spinner("正在理解問題並搜尋活動…"):
            criteria, ai_status = gemini_understand(question)
            if criteria is None:
                criteria, ai_status = basic_understand(question), "使用基本關鍵字理解"
            results = filter_events(events, criteria)

        st.session_state.search_results = results
        st.session_state.search_criteria = criteria
        st.session_state.search_ai_status = ai_status
        st.session_state.search_page = 0

if "search_results" in st.session_state:
    results = st.session_state.search_results
    criteria = st.session_state.get("search_criteria", {})
    ai_status = st.session_state.get("search_ai_status", "")

    st.markdown(f"**理解結果：** {criteria.get('intent') or question}")
    st.caption(ai_status)

    if not results:
        st.info(
            "目前沒有找到符合條件的活動。"
            "可以放寬日期、地點或活動類型再試一次。"
        )
    else:
        page_size = 30
        total_results = len(results)
        total_pages = (total_results + page_size - 1) // page_size
        page = min(
            max(int(st.session_state.get("search_page", 0)), 0),
            total_pages - 1
        )
        st.session_state.search_page = page

        st.success(
            f"找到 {total_results} 筆可能符合的活動"
            f"｜第 {page + 1} / {total_pages} 頁｜每頁 {page_size} 筆"
        )

        nav_left, nav_mid, nav_right = st.columns([1, 2, 1])

        with nav_left:
            if st.button("⬅️ 上一頁", disabled=(page == 0), key="results_prev"):
                st.session_state.search_page = page - 1
                st.rerun()

        with nav_mid:
            st.markdown(
                f"<div style='text-align:center;padding-top:7px'>"
                f"第 <b>{page + 1}</b> 頁，共 <b>{total_pages}</b> 頁"
                f"</div>",
                unsafe_allow_html=True
            )

        with nav_right:
            if st.button(
                "下一頁 ➡️",
                disabled=(page >= total_pages - 1),
                key="results_next"
            ):
                st.session_state.search_page = page + 1
                st.rerun()

        first = page * page_size
        page_results = results[first:first + page_size]

        for index, event in enumerate(page_results, first + 1):
            start = parse_date(event.get("start"))
            end = parse_date(event.get("end"))
            date_text = "日期請見官方公告"

            if start:
                date_text = start.strftime("%Y/%m/%d")
                if end and end != start:
                    date_text += " ～ " + end.strftime("%Y/%m/%d")

            with st.container(border=True):
                st.markdown(f"**{index}. {event['name']}**")
                a, b = st.columns(2)
                a.write(f"**類型：** {event['type']}")
                b.write(f"**日期：** {date_text}")
                a.write(f"**地點：** {event['place']}")
                b.write(f"**費用：** {event['price']}")
                st.write(f"**地址：** {event['address'] or '詳見官方公告'}")
                st.write(f"**介紹：** {event['description'][:350]}")
                st.caption(f"資料來源：{event['source']}")
                st.markdown(
                    f"[查看官方資訊]({event.get('url') or TOURISM_HOME})"
                )

        nav_left2, nav_mid2, nav_right2 = st.columns([1, 2, 1])

        with nav_left2:
            if st.button(
                "⬅️ 上一頁",
                disabled=(page == 0),
                key="results_prev_bottom"
            ):
                st.session_state.search_page = page - 1
                st.rerun()

        with nav_mid2:
            st.markdown(
                f"<div style='text-align:center;padding-top:7px'>"
                f"顯示第 {first + 1}–{min(first + page_size, total_results)} 筆，"
                f"共 {total_results} 筆</div>",
                unsafe_allow_html=True
            )

        with nav_right2:
            if st.button(
                "下一頁 ➡️",
                disabled=(page >= total_pages - 1),
                key="results_next_bottom"
            ):
                st.session_state.search_page = page + 1
                st.rerun()

        st.caption(
            "提醒：API 更新頻率依資料提供單位而定；系統每 5 分鐘重新檢查來源，"
            "不代表官方資料本身每 5 分鐘更新。請以主辦單位最新公告為準。"
        )

with st.expander("📚 資料來源與更新原則"):
    st.markdown(f"""
- [高雄旅遊網活動資料（政府資料開放平台）](https://data.gov.tw/dataset/138185)
- [文化部藝文活動資料](https://data.gov.tw/dataset/6012)
- [文化部展覽資訊](https://cloud.culture.tw/)
- [ACGNCC 原動漫遊官方活動中心](https://expo.acgncc.com/)
- 自動更新間隔：**{REFRESH_SECONDS} 秒**
- 備援資料檔案：`data/last_good_events.json`
""")

st.caption(
    "本系統提供活動搜尋與資料彙整，並非主辦單位；日期、票價、報名資格"
    "及活動是否取消，請以官方公告為準。"
)
