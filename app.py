# -*- coding: utf-8 -*-
"""高雄活動與展覽智慧查詢機器人｜首頁直接顯示活動完整版
執行：streamlit run app.py
"""
from __future__ import annotations
import html, json, os, re, time
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urljoin
import requests
import streamlit as st

try:
    from streamlit_autorefresh import st_autorefresh
except ImportError:
    st_autorefresh = None
try:
    from zoneinfo import ZoneInfo
    TZ = ZoneInfo("Asia/Taipei")
except Exception:
    TZ = None

st.set_page_config(page_title="高雄活動與展覽智慧查詢機器人", page_icon="🤖", layout="wide")
BASE = Path(__file__).resolve().parent
DATA = BASE / "data"
DATA.mkdir(exist_ok=True)
CACHE = DATA / "last_good_events.json"
STATUS = DATA / "source_status.json"
TOURISM_API = "https://khh.travel/zh-tw/OpenData/EventNgisXML"
CULTURE_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all"
EXHIBIT_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=6"
HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KaohsiungEventBot/4.0)", "Accept": "*/*"}
TIMEOUT = int(os.getenv("API_TIMEOUT", "18"))
REFRESH = max(60, int(os.getenv("REFRESH_SECONDS", "300")))
RETRIES = max(0, int(os.getenv("API_RETRY_COUNT", "2")))
CATEGORIES = ["全部活動", "展覽", "市集", "動漫活動", "快閃活動", "音樂表演", "親子活動", "其他活動"]
DISTRICTS = ["全部行政區", "鹽埕區", "鼓山區", "左營區", "三民區", "苓雅區", "前金區", "新興區", "前鎮區", "鳳山區", "楠梓區", "小港區", "旗津區", "仁武區", "鳥松區", "大寮區", "岡山區", "橋頭區", "大社區", "林園區", "路竹區", "湖內區", "美濃區", "旗山區"]

def now(): return datetime.now(TZ) if TZ else datetime.now()
def today(): return now().date()
def secret(key, default=""):
    try:
        v = st.secrets.get(key, default)
        if v: return str(v).strip()
    except Exception: pass
    return os.getenv(key, default).strip()
def clean(v):
    if v is None: return ""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]*>", " ", str(v)))).strip()
def parse_date(v):
    if not v: return None
    s = str(v).strip()
    m = re.search(r"(20\d{2})\D{0,3}(\d{1,2})\D{0,3}(\d{1,2})", s)
    if m:
        try: return date(*map(int, m.groups()))
        except ValueError: pass
    m = re.search(r"(?:民國)?(\d{2,3})年(\d{1,2})月(\d{1,2})日?", s)
    if m:
        try:
            y, mo, d = map(int, m.groups()); return date(y + 1911 if y < 1911 else y, mo, d)
        except ValueError: pass
    return None

def infer_type(name="", desc="", raw=""):
    s = f"{name} {desc} {raw}".lower()
    groups = [
        ("動漫活動", ["動漫", "同人", "acg", "cosplay", "漫畫展", "電玩", "遊戲展"]),
        ("快閃活動", ["快閃", "pop-up", "pop up", "期間限定店", "快閃店"]),
        ("市集", ["市集", "夜市", "文創市集", "市集攤位"]),
        ("音樂表演", ["演唱會", "音樂祭", "音樂會", "live演出", "live house", "音樂表演"]),
        ("親子活動", ["親子", "兒童", "幼兒", "親子體驗", "家庭日"]),
        ("展覽", ["展覽", "特展", "美展", "攝影展", "藝術展", "博物館展"]),
    ]
    for label, words in groups:
        if any(w in s for w in words): return label
    return "其他活動"

def normalize(name, start=None, end=None, place="", address="", price="", desc="", url="", source="", category="", raw=""):
    name = clean(name)
    if not name: return None
    sd, ed = parse_date(start), parse_date(end) or parse_date(start)
    cat = clean(category)
    allowed = set(CATEGORIES[1:])
    # 來源分類不是系統七大分類時，改由活動名稱與描述判斷
    typ = cat if cat in allowed else infer_type(name, desc, f"{raw} {cat}")
    link = str(url).strip()
    if not link.startswith(("http://", "https://")): link = ""
    return {"name":name,"type":typ,"start":sd.isoformat() if sd else "","end":ed.isoformat() if ed else "","place":clean(place) or "詳見官方公告","address":clean(address),"price":clean(price) or "請以主辦單位公告為準","description":clean(desc) or "詳細內容請查看官方來源。","url":link,"source":source}

def pick(row, *keys):
    d = {str(k).lower():v for k,v in row.items()}
    for k in keys:
        v=d.get(k.lower())
        if v not in (None, ""): return v
    return ""
def walk(obj):
    if isinstance(obj,dict):
        yield obj
        for v in obj.values(): yield from walk(v)
    elif isinstance(obj,list):
        for v in obj: yield from walk(v)
def rows_from(payload):
    if isinstance(payload,list): return payload
    if isinstance(payload,dict):
        for k in ("data","Data","result","results","items","records"):
            if isinstance(payload.get(k),list): return payload[k]
    return [x for x in walk(payload) if isinstance(x,dict) and pick(x,"title","titile","Name","EventName","活動名稱")]
def request(url):
    err=None
    for i in range(RETRIES+1):
        try:
            r=requests.get(url,headers=HEADERS,timeout=TIMEOUT); r.raise_for_status(); return r
        except requests.RequestException as e:
            err=e
            if i<RETRIES: time.sleep(min(2**i,4))
    raise err

def tourism_event(row):
    e=normalize(pick(row,"Name","EventName","活動名稱","title"),pick(row,"Start","StartDate","StartDateTime","startDate"),pick(row,"End","EndDate","EndDateTime","endDate"),pick(row,"Location","Place","Venue","locationName"),pick(row,"Add","Address","PostalAddress","address"),pick(row,"Charge","FeeInfo","Price","price"),pick(row,"Description","介紹","活動內容","Travellinginfo"),pick(row,"Map","WebsiteURL","URL","Website","url"),"高雄旅遊網（觀光局）",pick(row,"Class1","Class2","ActivityClass","category"),str(row))
    if e and not e["url"]: e["url"]="https://khh.travel/zh-tw/"
    return e

def fetch_tourism():
    r=request(TOURISM_API); body=r.text.lstrip("\ufeff \r\n\t"); events=[]
    try:
        payload=r.json(); candidates=[x for x in walk(payload) if isinstance(x,dict) and pick(x,"Name","EventName","活動名稱","title")]
        for x in candidates:
            e=tourism_event(x)
            if e: events.append(e)
    except Exception: pass
    if not events:
        import xml.etree.ElementTree as ET
        root=ET.fromstring(r.content)
        for node in root.iter():
            row={}
            for child in node.iter():
                if child is not node and child.text and child.text.strip(): row[child.tag.split("}")[-1]]=child.text.strip()
            for k,v in node.attrib.items(): row[k.split("}")[-1]]=v
            if pick(row,"Name","EventName","活動名稱"):
                e=tourism_event(row)
                if e: events.append(e)
    events=dedupe(events)
    if not events: raise ValueError("觀光局 API 有回應，但未解析到活動資料")
    return events,f"HTTP {r.status_code}｜解析 {len(events)} 筆"

def culture_rows(rows, source):
    out=[]
    for row in rows:
        if not isinstance(row,dict): continue
        sessions=row.get("showInfo") or row.get("showinfo") or row.get("show_info") or [{}]
        if isinstance(sessions,dict): sessions=[sessions]
        if not isinstance(sessions,list) or not sessions: sessions=[{}]
        for s in sessions:
            if not isinstance(s,dict): s={}
            addr=pick(s,"location","address") or pick(row,"location","address")
            place=pick(s,"locationName","venue") or pick(row,"locationName","venue","showUnit")
            if "高雄" not in f"{addr} {place}": continue
            e=normalize(pick(row,"title","titile","activityName","name"),pick(row,"startDate","start") or pick(s,"time","startDate"),pick(row,"endDate","end") or pick(s,"endTime","endDate"),place,addr,pick(s,"price","Price","onSales") or pick(row,"Price","price","onSales"),pick(row,"descriptionFilterHtml","description","comment"),pick(row,"sourceWebPromote","webSales","url"),source,pick(row,"category"),str(row))
            if e:
                e["url"]=e["url"] or "https://cloud.culture.tw/"; out.append(e)
    return out

def fetch_culture(url, source):
    r=request(url); payload=r.json(); rows=rows_from(payload)
    if not rows: raise ValueError("API 回傳空資料或格式無法辨識")
    events=culture_rows(rows,source)
    return events,f"HTTP {r.status_code}｜高雄活動 {len(events)} 筆／原始 {len(rows)} 筆"

def norm_key(s): return re.sub(r"[\s\W_]+","",clean(s)).lower()
def dedupe(events):
    result={}
    for e in events:
        # 活動名稱、開始日及地點共同判斷，避免不同場地的同名活動被合併
        key=(norm_key(e.get("name")),e.get("start", ""),norm_key(e.get("place", "")))
        if key not in result: result[key]=e.copy(); continue
        old=result[key]
        for f in ("address","description","url","price"):
            if len(str(e.get(f,"")))>len(str(old.get(f,""))): old[f]=e[f]
        src=set(filter(None,(old.get("source","")+"、"+e.get("source","")).split("、")))
        old["source"]="、".join(sorted(src))
    return list(result.values())

def read_json(path, default):
    try: return json.loads(path.read_text(encoding="utf-8"))
    except Exception: return default
def save_json(path, value):
    tmp=path.with_suffix(".tmp"); tmp.write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding="utf-8"); tmp.replace(path)

def refresh_all():
    previous=read_json(CACHE,{"events":[]}).get("events",[])
    old_by_source={}
    for e in previous: old_by_source.setdefault(e.get("source",""),[]).append(e)
    sources=[("高雄旅遊網（觀光局）",fetch_tourism),("文化部 iCulture 藝文活動",lambda:fetch_culture(CULTURE_API,"文化部 iCulture 藝文活動")),("文化部展覽資訊（替代來源）",lambda:fetch_culture(EXHIBIT_API,"文化部展覽資訊（替代來源）"))]
    all_events=[]; statuses={}
    for name,fn in sources:
        try:
            records,detail=fn(); all_events.extend(records)
            statuses[name]={"ok":True,"detail":detail,"checked_at":now().isoformat(timespec="seconds"),"using_backup":False}
        except Exception as ex:
            backup=old_by_source.get(name,[]); all_events.extend(backup)
            statuses[name]={"ok":False,"detail":f"{type(ex).__name__}: {str(ex)[:180]}","checked_at":now().isoformat(timespec="seconds"),"using_backup":bool(backup),"backup_count":len(backup)}
    all_events=dedupe(all_events)
    if all_events: save_json(CACHE,{"events":all_events,"updated_at":now().isoformat(timespec="seconds")})
    save_json(STATUS,statuses)
    return all_events,statuses

def get_events(force=False):
    cached=read_json(CACHE,{"events":[],"updated_at":""}); due=True
    if cached.get("updated_at") and not force:
        try: due=(now()-datetime.fromisoformat(cached["updated_at"])).total_seconds()>=REFRESH
        except Exception: due=True
    if due or force:
        events,status=refresh_all()
        if events: return events,status,cached.get("updated_at","")
    return cached.get("events",[]),read_json(STATUS,{}),cached.get("updated_at","")

def filter_events(events, category="全部活動", district="全部行政區", start=None, end=None, free=False, keyword=""):
    out=[]; q=keyword.strip().lower()
    for e in events:
        ed=parse_date(e.get("end")); sd=parse_date(e.get("start"))
        if ed and ed<today(): continue
        if category!="全部活動" and e.get("type")!=category: continue
        loc=f"{e.get('place','')} {e.get('address','')}"
        if district!="全部行政區" and district not in loc: continue
        if start and sd and (ed or sd)<start: continue
        if end and sd and sd>end: continue
        if free and not any(w in (e.get("price","")+e.get("description", "")) for w in ("免費","免票","自由入場","免費參觀")): continue
        hay=" ".join(str(e.get(k,"")) for k in ("name","type","place","address","description","price","source")).lower()
        if q and q not in hay: continue
        out.append(e)
    return sorted(out,key=lambda x:(parse_date(x.get("start")) or date.max,x.get("name","")))

def gemini_parse(question):
    key=secret("GEMINI_API_KEY")
    if not key: return None,"未設定 Gemini API Key，請使用下方篩選器或基本關鍵字搜尋。"
    try:
        from google import genai
        client=genai.Client(api_key=key)
        prompt=f'''你是高雄活動搜尋條件解析器。今天日期 {today().isoformat()}。只輸出 JSON，欄位 category（七大分類之一或空字串）、district（行政區或空字串）、start_date、end_date（YYYY-MM-DD 或空字串）、free_only（布林）、keyword（字串）。七大分類：展覽、市集、動漫活動、快閃活動、音樂表演、親子活動、其他活動。若使用者說近期，日期為今天到30天後；這週末請計算接下來週六日。問題：{question}'''
        res=client.models.generate_content(model=secret("GEMINI_MODEL","gemini-2.5-flash"),contents=prompt,config={"response_mime_type":"application/json"})
        return json.loads(res.text),"Gemini 已完成條件解析。"
    except Exception as ex: return None,f"Gemini 暫時無法使用：{type(ex).__name__}。仍可使用一般篩選。"

st.markdown("""<style>
.hero{padding:24px 28px;border-radius:18px;background:linear-gradient(115deg,#173b5e,#1685ae);color:white;margin-bottom:16px}
.hero h1{color:white;margin:0;font-size:1.85rem}.hero p{color:#e7f6ff;margin:8px 0 0}
.event-title{font-size:1.08rem;font-weight:700}.muted{color:#64748b;font-size:.88rem}
</style><div class="hero"><h1>🤖 高雄活動與展覽智慧查詢機器人</h1><p>首頁直接瀏覽近期活動｜七大分類篩選｜官方資料整合｜Gemini 自然語言查詢</p></div>""",unsafe_allow_html=True)
if st_autorefresh: st_autorefresh(interval=REFRESH*1000,key="event_refresh")
with st.sidebar:
    st.header("⚙️ 系統控制")
    st.caption(f"資料檢查間隔：{REFRESH//60} 分鐘")
    force=st.button("🔄 立即更新活動資料",use_container_width=True)
    st.divider(); st.subheader("🧠 AI 自然語言查詢")
    question=st.text_area("直接描述你想找的活動",placeholder="例如：這週末高雄有沒有免費展覽？",height=95)
    ask=st.button("✨ AI 幫我搜尋",type="primary",use_container_width=True)
    st.caption("AI 會解析分類、日期、行政區與免費條件，再套用至活動清單。")

if force or "loaded_events" not in st.session_state:
    with st.spinner("正在更新政府活動資料來源…"):
        ev,stt,updated=get_events(force=True)
    st.session_state.loaded_events=ev; st.session_state.statuses=stt; st.session_state.updated=updated
else:
    ev,stt,updated=get_events(False)
    st.session_state.loaded_events=ev; st.session_state.statuses=stt; st.session_state.updated=updated

if ask and question.strip():
    with st.spinner("AI 正在理解你的需求…"):
        crit,msg=gemini_parse(question)
    st.session_state.ai_message=msg
    if crit:
        st.session_state.ai_filters={"category":crit.get("category") or "全部活動","district":crit.get("district") or "全部行政區","start":parse_date(crit.get("start_date")),"end":parse_date(crit.get("end_date")),"free":bool(crit.get("free_only")),"keyword":crit.get("keyword") or ""}
    else:
        st.session_state.ai_filters={"category":"全部活動","district":"全部行政區","start":None,"end":None,"free":False,"keyword":question.strip()}

ai_filters=st.session_state.get("ai_filters",{})
if ai_filters:
    st.info(st.session_state.get("ai_message","已套用 AI 搜尋條件")+" 可在下方手動調整篩選條件。")

statuses=st.session_state.get("statuses",{})
updated=read_json(CACHE,{"updated_at":""}).get("updated_at","")
valid=sum(1 for x in statuses.values() if x.get("ok"))
col1,col2,col3=st.columns(3)
col1.metric("目前取得活動",f"{len(ev)} 筆")
col2.metric("正常資料來源",f"{valid} / {len(statuses)}")
col3.metric("最後更新時間",updated[:16].replace("T"," ") if updated else "尚無紀錄")

with st.expander("🩺 資料來源連線狀態",expanded=False):
    if statuses:
        for name,info in statuses.items():
            if info.get("ok"): st.success(f"🟢 {name}：{info.get('detail','正常')}")
            else: st.warning(f"🟠 {name}：{info.get('detail','連線失敗')}；備援資料：{info.get('backup_count',0)} 筆")
    else: st.info("尚無來源檢查紀錄。")

st.divider(); st.subheader("📅 高雄近期活動")
st.caption("首頁預設顯示所有尚未結束的活動。可使用下方條件縮小範圍，不必先輸入問題。")
with st.container(border=True):
    f1,f2,f3=st.columns([1.1,1.1,1.3])
    category=f1.selectbox("活動分類",CATEGORIES,index=CATEGORIES.index(ai_filters.get("category")) if ai_filters.get("category") in CATEGORIES else 0)
    district=f2.selectbox("行政區",DISTRICTS,index=DISTRICTS.index(ai_filters.get("district")) if ai_filters.get("district") in DISTRICTS else 0)
    keyword=f3.text_input("關鍵字",value=ai_filters.get("keyword",""),placeholder="活動名稱、地點或內容")
    d1,d2,d3=st.columns([1,1,1])
    default_start=ai_filters.get("start")
    default_end=ai_filters.get("end")
    date_start=d1.date_input("開始日期（可不限制）",value=default_start if default_start else None)
    date_end=d2.date_input("結束日期（可不限制）",value=default_end if default_end else None)
    free=d3.checkbox("只看免費活動",value=ai_filters.get("free",False))
    clear=st.button("清除 AI 條件與篩選",use_container_width=False)
if clear:
    st.session_state.ai_filters={}; st.rerun()
start_value=date_start if isinstance(date_start,date) else None
end_value=date_end if isinstance(date_end,date) else None
if start_value and end_value and start_value>end_value: st.warning("開始日期不可晚於結束日期。")
else:
    results=filter_events(ev,category,district,start_value,end_value,free,keyword)
    st.write(f"**符合條件：{len(results)} 筆活動**")
    if not results:
        if not ev: st.warning("目前尚未取得活動資料。可稍後按左側「立即更新活動資料」再試一次。")
        else: st.info("目前沒有符合條件的活動，試著切換分類、放寬日期或清除關鍵字。")
    else:
        PAGE_SIZE=20
        pages=(len(results)+PAGE_SIZE-1)//PAGE_SIZE
        if "event_page" not in st.session_state: st.session_state.event_page=0
        page=min(st.session_state.event_page,pages-1)
        p1,p2,p3=st.columns([1,2,1])
        if p1.button("⬅️ 上一頁",disabled=page==0): st.session_state.event_page=page-1; st.rerun()
        p2.markdown(f"<div style='text-align:center;padding-top:8px'>第 {page+1} / {pages} 頁</div>",unsafe_allow_html=True)
        if p3.button("下一頁 ➡️",disabled=page>=pages-1): st.session_state.event_page=page+1; st.rerun()
        for i,e in enumerate(results[page*PAGE_SIZE:(page+1)*PAGE_SIZE],page*PAGE_SIZE+1):
            sd,ed=parse_date(e.get("start")),parse_date(e.get("end"))
            dt="日期請見官方公告"
            if sd:
                dt=sd.strftime("%Y/%m/%d")
                if ed and ed!=sd: dt+=f" ～ {ed:%Y/%m/%d}"
            with st.container(border=True):
                st.markdown(f"<div class='event-title'>{i}. {html.escape(e.get('name','未命名活動'))}</div>",unsafe_allow_html=True)
            a, b = st.columns(2)
            a.write(f"**分類：** {e.get('type', '其他活動')}")
            b.write(f"**日期：** {dt}")
            a.write(f"**地點：** {e.get('place', '詳見公告')}")
            b.write(f"**費用：** {e.get('price', '請查看公告')}")
            st.write(f"**地址：** {e.get('address') or '詳見官方公告'}")
            st.write(f"**活動介紹：** {e.get('description', '')[:400]}")
            st.caption(f"資料來源：{e.get('source', '')}")

            if e.get("url"):
                st.markdown(f"[查看來源／官方公告]({e['url']})")

        st.caption("提醒：活動日期、票價、報名資格及是否取消，請以主辦單位最新公告為準。")


with st.expander("📚 資料來源與更新原則"):
    st.markdown("""
- [高雄旅遊網活動資料](https://data.gov.tw/dataset/138185)：高雄旅遊網活動資料介接。
- [文化部 iCulture 藝文活動](https://data.gov.tw/dataset/6012)：補充高雄藝文活動資訊。
- [文化部展覽資訊](https://cloud.culture.tw/)：補充展覽類活動。
- 系統預設每 5 分鐘重新檢查資料來源。
- API 暫時故障時，保留上次成功取得的資料。
""")

st.caption("本系統為活動資訊彙整工具，非主辦單位；請以活動主辦單位最新公告為準。")
