# -*- coding: utf-8 -*-
"""高雄活動情報站 v2｜Streamlit + Supabase"""
from datetime import date
from typing import Any
import streamlit as st
from supabase_db import get_public_events, get_connection_status

st.set_page_config(page_title="高雄活動情報站", page_icon="🎪", layout="wide")

CATEGORIES = ["展覽", "市集", "動漫活動", "品牌快閃活動", "期間限定展售與主題活動", "音樂表演", "親子活動", "其他活動"]
DISTRICTS = ["不限行政區", "鹽埕區", "鼓山區", "左營區", "楠梓區", "三民區", "苓雅區", "前金區", "新興區", "前鎮區", "小港區", "鳳山區", "岡山區", "旗津區", "旗山區", "美濃區", "大寮區", "鳥松區", "仁武區", "大社區", "路竹區", "湖內區", "茄萣區", "永安區", "彌陀區", "梓官區", "橋頭區", "燕巢區", "田寮區", "阿蓮區", "內門區", "杉林區", "甲仙區", "六龜區", "桃源區", "那瑪夏區", "茂林區", "林園區", "大樹區"]

def pick(row: dict[str, Any], *keys: str, default: str = "") -> str:
    for key in keys:
        v = row.get(key)
        if v not in (None, ""):
            return str(v)
    return default

def as_date(row, *keys):
    raw = pick(row, *keys)
    try:
        return date.fromisoformat(raw[:10])
    except (ValueError, TypeError):
        return None

def normalize(row):
    start = as_date(row, "start_at", "start_date", "start", "date_text")
    end = as_date(row, "end_at", "end_date", "end") or start
    return {
        "title": pick(row, "title", "name", "event_name", default="未命名活動"),
        "category": pick(row, "primary_category", "category", "type", default="其他活動"),
        "district": pick(row, "district", "行政區"),
        "venue": pick(row, "venue_name", "place", "location", default="詳見官方公告"),
        "address": pick(row, "address"),
        "start": start, "end": end,
        "price": pick(row, "price_text", "price", default="請以官方公告為準"),
        "description": pick(row, "description", "content"),
        "url": pick(row, "official_url", "url", "source_url"),
        "status": pick(row, "event_status", "status", default="upcoming"),
        "confidence": pick(row, "confidence_status", "confidence", default="needs_confirmation"),
    }

st.title("🎪 高雄活動情報站")
st.caption("查詢高雄展覽、市集、動漫活動、快閃活動與各類在地活動")
with st.sidebar:
    st.header("活動篩選")
    category = st.selectbox("活動分類", ["全部分類"] + CATEGORIES)
    district = st.selectbox("行政區", DISTRICTS)
    keyword = st.text_input("關鍵字", placeholder="例如：駁二、動漫、親子")
    date_mode = st.selectbox("日期", ["全部日期", "今天起", "本週", "指定日期"])
    selected_day = st.date_input("指定日期", value=date.today()) if date_mode == "指定日期" else None
    free_only = st.checkbox("只看免費活動")
    if st.button("重新載入資料"):
        st.cache_data.clear()

@st.cache_data(ttl=180)
def load_events():
    return get_public_events()

try:
    rows = load_events()
    events = [normalize(x) for x in rows]
    st.success(f"資料庫連線成功｜讀取 {len(events)} 筆活動")
except Exception as exc:
    events = []
    st.error("目前無法讀取 Supabase。請確認 Secrets、RLS 與 events 資料表。")
    with st.expander("錯誤訊息"):
        st.code(str(exc))

today = date.today()
results = []
for e in events:
    if e["status"].lower() in {"ended", "cancelled", "已結束", "取消"}:
        continue
    if category != "全部分類" and category not in e["category"]:
        continue
    if district != "不限行政區" and district not in (e["district"] + e["address"]):
        continue
    if keyword and keyword.casefold() not in " ".join([e["title"], e["venue"], e["address"], e["description"], e["category"]]).casefold():
        continue
    if free_only and "免費" not in e["price"] and e["price"] != "0":
        continue
    start, end = e["start"], e["end"]
    if date_mode == "今天起" and end and end < today:
        continue
    if date_mode == "本週":
        week_end = date.fromordinal(today.toordinal() + 6 - today.weekday())
        if not start or start > week_end or (end and end < today):
            continue
    if date_mode == "指定日期" and selected_day and (not start or start > selected_day or (end and end < selected_day)):
        continue
    results.append(e)

st.subheader(f"符合條件：{len(results)} 項活動")
if not results:
    st.info("目前沒有符合條件的活動，請調整篩選條件或稍後再查看。")
for e in sorted(results, key=lambda x: (x["start"] or date.max, x["title"])):
    with st.container(border=True):
        st.markdown(f"### {e['title']}")
        st.caption(f"{e['category']}｜{e['district'] or '行政區待確認'}｜{e['confidence']}")
        left, right = st.columns(2)
        with left:
            st.write(f"**日期：** {e['start'] or '待確認'}" + (f" ～ {e['end']}" if e["end"] and e["end"] != e["start"] else ""))
            st.write(f"**地點：** {e['venue']}")
            st.write(f"**地址：** {e['address'] or '詳見官方公告'}")
        with right:
            st.write(f"**票價：** {e['price']}")
            if e["url"].startswith(("https://", "http://")):
                st.link_button("查看官方活動資訊", e["url"])
        if e["description"]:
            st.write(e["description"][:700])

with st.expander("系統與資料來源狀態"):
    try:
        st.json(get_connection_status())
    except Exception as exc:
        st.warning(str(exc))
st.divider()
st.caption("活動內容及異動請以主辦單位最新公告為準。")
