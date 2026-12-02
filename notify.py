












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
