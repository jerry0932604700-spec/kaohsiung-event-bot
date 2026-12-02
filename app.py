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
                event["description"] + "；" + "\n".join(extra)
            )
