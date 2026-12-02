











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

⋮⋮⋮⋮⋮⋮⋮⋮