# -*- coding: utf-8 -*-
"""高雄活動情報站：來源診斷專用版（不包含資料庫寫入或 Discord 通知）"""
import os, re, html, hashlib, requests
import xml.etree.ElementTree as ET
from html.parser import HTMLParser
from urllib.parse import urljoin, urlencode
from datetime import datetime, date, time, timedelta
from time import sleep
from zoneinfo import ZoneInfo

TZ = ZoneInfo("Asia/Taipei")
NOW = datetime.now(TZ)
SYNC = False  # 僅診斷，不寫入資料庫
DETAILS = {}
SESSION_EVIDENCE = {}

TOURISM_API = "https://khh.travel/zh-tw/OpenData/EventNgisXML"
CULTURE_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=all"
EXHIBITION_API = "https://cloud.culture.tw/frontsite/trans/SearchShowAction.do?method=doFindTypeJ&category=6"
KCG_ACTIVE_URL = "https://kcginfo.kcg.gov.tw/pda/active.aspx"
KCG_CALENDAR_URL = "https://kcginfo.kcg.gov.tw/Calendar.aspx"
ACGN_URL = "https://expo.acgncc.com/"

HEADERS = {"User-Agent": "Mozilla/5.0 (compatible; KaohsiungEventBot/2.0)", "Accept": "*/*"}
CATEGORIES = ["展覽", "市集", "動漫活動", "品牌快閃活動", "期間限定展售與主題活動", "音樂表演", "親子活動", "其他活動"]
VENUES = ("駁二", "高雄展覽館", "高雄流行音樂中心", "衛武營", "夢時代", "漢神", "義大",
          "高美館", "內惟藝術中心", "高雄市立圖書館", "高雄巨蛋", "愛河", "瑞豐夜市",
          "六合夜市", "凱旋夜市", "旗津", "美麗島", "高雄車站", "美濃", "旗山")
DISTRICTS = ("鹽埕", "鼓山", "左營", "楠梓", "三民", "苓雅", "前金", "新興", "前鎮", "小港",
             "鳳山", "大寮", "鳥松", "仁武", "岡山", "橋頭", "梓官", "彌陀", "永安", "路竹",
             "湖內", "茄萣", "阿蓮", "田寮", "燕巢", "大社", "旗山", "美濃", "六龜", "甲仙",
             "杉林", "內門", "茂林", "桃源", "那瑪夏", "林園", "大樹", "旗津")

def clean(v):
    if v is None: return ""
    return re.sub(r"\s+", " ", html.unescape(re.sub(r"<[^>]+>", " ", str(v)))).strip()

def pick(row, *keys):
    if not isinstance(row, dict): return ""
    low = {str(k).lower(): v for k, v in row.items()}
    for k in keys:
        v = low.get(k.lower())
        if v not in (None, ""): return v
    return ""

def parse_date(v):
    s = clean(v)
    m = re.search(r"(20\d{2})[-/.年]\s*(\d{1,2})[-/.月]\s*(\d{1,2})", s)
    if m:
        try: return date(int(m[1]), int(m[2]), int(m[3]))
        except ValueError: return None
    m = re.search(r"(?:民國)?(\d{2,3})年\s*(\d{1,2})月\s*(\d{1,2})日?", s)
    if m:
        try:
            y = int(m[1]); y = y + 1911 if y < 1911 else y
            return date(y, int(m[2]), int(m[3]))
        except ValueError: return None
    m = re.search(r"(20\d{2}-\d{1,2}-\d{1,2})", s)
    if m:
        try: return date.fromisoformat(m[1])
        except ValueError: return None
    return None

OTHER_COUNTIES = ("臺北市", "台北市", "新北市", "基隆市", "桃園市", "新竹市", "新竹縣", "苗栗縣", "臺中市", "台中市", "彰化縣", "南投縣", "雲林縣", "嘉義市", "嘉義縣", "臺南市", "台南市", "屏東縣", "宜蘭縣", "花蓮縣", "臺東縣", "台東縣", "澎湖縣", "金門縣", "連江縣")

def is_kaohsiung(venue, address, description=""):
    venue, address = clean(venue), clean(address)
    # 先判斷地址中的行政區域；三民路、桃源路等街名不等於行政區。
    if any(c in address for c in OTHER_COUNTIES): return False
    if "高雄" in address: return True
    if any(c in venue for c in OTHER_COUNTIES): return False
    if "高雄" in venue: return True
    if re.match(r"^(?:\d{3,6}\s*)?(?:"+"|".join(DISTRICTS)+r")區", address): return True
    trusted = ("駁二", "衛武營", "內惟藝術中心", "高美館", "瑞豐夜市", "六合夜市", "高雄巨蛋")
    return any(x in venue for x in trusted)

def infer_categories(title, desc):
    s = f"{title} {desc}".lower()
    rules = [
        ("動漫活動", ["動漫", "動畫", "acg音樂祭", "漫畫展", "cosplay", "同人", "acgn", "電競", "遊戲活動", "模型展"]),
        ("品牌快閃活動", ["快閃店", "品牌快閃", "popup", "pop-up", "快閃"]),
        ("期間限定展售與主題活動", ["期間限定", "限定店", "限定展售", "主題活動", "期間限定店", "限定商店"]),
        ("市集", ["市集", "夜市", "文創攤", "特色攤位", "小農市集", "假日市集"]),
        ("音樂表演", ["演唱會", "音樂祭", "音樂會", "live演出", "live house", "音樂節", "交響樂", "獨奏", "合唱", "室內樂", "音樂劇", "管弦樂"]),
        ("親子活動", ["親子", "兒童", "幼兒", "家庭日"]),
        ("展覽", ["展覽", "特展", "美展", "攝影展", "藝術展", "博物館展", "畫展", "博覽會", "作品展", "常設展", "沉浸大展", "展出"]),
        ("其他活動", ["講座", "論壇", "節慶", "校園活動", "運動賽事", "路跑", "嘉年華", "工作坊", "戲劇", "劇場", "表演"]),
    ]
    found = [c for c, words in rules if any(w in s for w in words)]
    return (found or ["其他活動"])[0], (found or ["其他活動"])[1:]

def make_event(title, start, end, venue, address, price, desc, url, source):
    title, venue, address, desc, url = map(clean, (title, venue, address, desc, url))
    if not title: return None
    local_sources = ("高雄旅遊網（觀光局）", "高雄市政府新聞局活動訊息", "高雄市政府活動行事曆")
    if source not in local_sources and not is_kaohsiung(venue, address, desc): return None
    sd = parse_date(start); ed = parse_date(end) or sd
    if sd and ed and ed < sd: ed = sd
    if sd:
        start_at = datetime.combine(sd, time.min, TZ).isoformat()
        end_at = datetime.combine(ed, time.max, TZ).isoformat()
        status = "ended" if ed < NOW.date() else ("ongoing" if sd <= NOW.date() <= ed else "upcoming")
        confidence = "needs_confirmation"  # 本次測試資料不視為已確認
        date_text = f"{sd.isoformat()} 至 {ed.isoformat()}"
    else:
        start_at = end_at = None; status = "unconfirmed"; confidence = "incomplete"; date_text = "日期待確認"
    primary, secondary = infer_categories(title, desc)
    identity = "|".join((re.sub(r"\s+", "", title).lower(), sd.isoformat() if sd else "", re.sub(r"\s+", "", venue).lower()))
    key = hashlib.sha256(identity.encode()).hexdigest()
    price = clean(price)
    if price.upper() in ("Y", "N", "YES", "NO", "無", "-"): price = ""
    price = price or "請以主辦單位公告為準"
    return {"title": title, "description": desc[:3000], "primary_category": primary,
            "secondary_tags": secondary, "start_at": start_at, "end_at": end_at,
            "date_text": date_text, "venue_name": venue, "address": address,
            "price_text": price, "is_free": True if ("免費" in price or "免票" in price) else None,
            "official_url": url if url.startswith(("http://", "https://")) else "",
            "event_status": status, "confidence_status": confidence,
            "source_name": source, "source_key": key,
            "last_seen_at": NOW.isoformat(), "last_updated_at": NOW.isoformat()}

def get(url, timeout=(15, 60), retries=2):
    error = None
    for i in range(retries):
        try:
            r = requests.get(url, headers=HEADERS, timeout=timeout); r.raise_for_status(); return r
        except requests.RequestException as e:
            error = e; print(f"連線失敗 {i+1}/{retries}：{url}｜{e}")
            if i + 1 < retries: sleep((i + 1) * 5)
    raise error

def request_json(url):
    r = get(url, timeout=(15, 90), retries=3)
    try: return r.json()
    except ValueError as e: raise RuntimeError(f"API JSON 格式錯誤：{url}") from e

def walk_dicts(v):
    if isinstance(v, dict):
        yield v
        for x in v.values(): yield from walk_dicts(x)
    elif isinstance(v, list):
        for x in v: yield from walk_dicts(x)

def unwrap_rows(payload):
    if isinstance(payload, list): return payload
    if isinstance(payload, dict):
        for k in ("data", "Data", "result", "results", "items", "records"):
            if isinstance(payload.get(k), list): return payload[k]
    return [x for x in walk_dicts(payload) if pick(x, "title", "titile", "activityName", "name")]

class PageParser(HTMLParser):
    """擷取表格列、清單項目與連結文字，支援市府活動頁的替代清單。"""
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.rows=[]; self.row=None; self.cell=None; self.items=[]; self.item=None
        self.anchor=None
    def handle_starttag(self, tag, attrs):
        a=dict(attrs)
        if tag=="tr":
            # 市府頁面以新 <tr> 代替 </tr>；先保留已完成的列。
            if self.row: self.rows.append(self.row)
            self.row=[]; self.cell=None
        elif tag in ("td","th") and self.row is not None: self.cell={"text":"","href":""}
        elif tag=="li": self.item={"text":"","href":""}
        elif tag in ("br", "p", "div"):
            if self.cell is not None: self.cell["text"] += " "
            if self.item is not None: self.item["text"] += " "
        elif tag=="a":
            self.anchor=a.get("href","")
            if self.cell is not None and self.anchor: self.cell["href"]=self.anchor
            if self.item is not None and self.anchor: self.item["href"]=self.anchor
    def handle_data(self, data):
        if self.cell is not None: self.cell["text"] += data
        if self.item is not None: self.item["text"] += data
    def handle_endtag(self, tag):
        if tag in ("td","th") and self.cell is not None and self.row is not None:
            self.cell["text"]=clean(self.cell["text"]); self.row.append(self.cell); self.cell=None
        elif tag in ("tr", "table") and self.row is not None:
            if self.row: self.rows.append(self.row)
            self.row=None
        elif tag=="li" and self.item is not None:
            self.item["text"]=clean(self.item["text"])
            if self.item["text"]: self.items.append(self.item)
            self.item=None

DATE_PATTERN = r"(?:20\d{2}[-/.年]|(?:民國)?\d{2,3}年)\s*\d{1,2}[-/.月]\s*\d{1,2}日?"

def parse_kcg_active(page):
    parser=PageParser(); parser.feed(page); out=[]
    for row in parser.rows:
        if len(row) not in (2,3): continue
        first=row[0]["text"]; title=row[-1]["text"]
        dates=list(re.finditer(DATE_PATTERN,first))
        if not dates or not title or title in ("活動","活動名稱"): continue
        if not parse_date(dates[0].group()) or not parse_date(dates[-1].group()): continue
        venue=row[1]["text"] if len(row)==3 else first[dates[-1].end():].strip(" ~～-：:、")
        if venue in ("待確認", "未定", "詳見官網", "地點待確認"): venue=""
        href=row[-1].get("href", "")
        if "active_content.aspx" not in href: continue
        e=make_event(title,dates[0].group(),dates[-1].group(),venue,"","",
                     "資料來源：高雄市政府新聞局活動訊息；時間／地點原文："+first,
                     urljoin(KCG_ACTIVE_URL,href) if href else KCG_ACTIVE_URL,
                     "高雄市政府新聞局活動訊息")
        if e: out.append(e)
    return out

def fetch_kcg_active():
    # 官方日期參數 d；逐日讀取未來兩週，並保留空頁診斷。
    from pathlib import Path
    import json
    output=Path("output_source_test_v5"); output.mkdir(exist_ok=True)
    out=[]; daily=[]; captured=0
    for offset in range(15):
        d=NOW.date()+timedelta(days=offset)
        url=KCG_ACTIVE_URL+"?"+urlencode({"d":d.strftime("%Y/%m/%d")})
        try:
            r=get(url,timeout=(10,25),retries=1)
            parser=PageParser(); parser.feed(r.text)
            events=parse_kcg_active(r.text)
            for e in events:
                if e["official_url"]==KCG_ACTIVE_URL: e["official_url"]=url
            daily.append({"date":str(d),"http":r.status_code,"count":len(events),"table_rows":len(parser.rows),"bytes":len(r.content)})
            if not events and captured<2:
                (output/f"kcg_page_{d}.html").write_bytes(r.content)
                (output/f"kcg_rows_{d}.json").write_text(json.dumps(parser.rows[:40],ensure_ascii=False,indent=2),encoding="utf-8")
                captured+=1
            out.extend(events)
        except Exception as e:
            daily.append({"date":str(d),"error":type(e).__name__})
        sleep(0.4)
    DETAILS["kcg_daily"]=daily
    unique=list({e["source_key"]:e for e in out}.values())
    print(f"市府日期查詢：15 天｜各頁合計 {len(out)}｜去重 {len(unique)} 筆")
    return unique

def fetch_kcg_calendar():
    parser=PageParser(); parser.feed(get(KCG_CALENDAR_URL).text); out=[]
    # 搜尋引擎可見的替代清單格式：YYYY-MM-DD + 活動標題
    # 直接解析 HTML 的 li，避免把整頁標籤/腳本誤當活動名稱。
    for item in parser.items:
        text=item["text"]
        m=re.search(r"(20\d{2}[-/]\d{1,2}[-/]\d{1,2})\s*(.+)",text)
        if not m: continue
        d=parse_date(m.group(1)); title=clean(m.group(2))
        if not d or not title: continue
        url=urljoin(KCG_CALENDAR_URL,item.get("href") or "")
        e=make_event(title,d.isoformat(),d.isoformat(),"","","",
                     "資料來源：高雄市政府活動行事曆；日期為行事曆列出日期，完整期間及地點待確認",url,"高雄市政府活動行事曆")
        if e: out.append(e)
    # 有些版型用文字區塊而不是 li；保守不猜測其活動標題。
    result=list({x["source_key"]:x for x in out}.values())
    print(f"高雄市政府活動行事曆：取得 {len(result)} 筆")
    return result

def tourism_rows(response):
    body=response.text.lstrip("\ufeff \r\n\t")
    if not body: raise ValueError("空白回應")
    if body.startswith(("[","{")):
        return [r for r in walk_dicts(response.json()) if pick(r,"Name","EventName","活動名稱","title")]
    root=ET.fromstring(response.content)
    rows=[]
    # 只採集單一節點自身屬性及直接欄位，避免將整份 XML 合併成一筆。
    for node in root.iter():
        d={k.split("}")[-1]:v for k,v in node.attrib.items()}
        for child in node:
            if len(child)==0 and child.text and child.text.strip():
                d[child.tag.split("}")[-1]]=child.text.strip()
        if pick(d,"Name","EventName","活動名稱","title"): rows.append(d)
    return rows

def fetch_tourism():
    r=get(TOURISM_API)
    print(f"高雄旅遊網：HTTP {r.status_code}｜Content-Type={r.headers.get('Content-Type','未知')}｜{len(r.content)} bytes")
    try:
        rows=tourism_rows(r)
    except (ET.ParseError, ValueError) as e:
        print("觀光局回應開頭（公開資料）：",clean(r.text[:180]))
        raise ValueError("觀光局回應無法解析為 JSON/XML") from e
    print(f"觀光局候選記錄：{len(rows)} 筆")
    if rows: print("觀光局欄位範例：",", ".join(map(str,rows[0].keys())))
    else: print("觀光局回應開頭（公開資料）：",repr(r.text[:180]))
    out=[]
    for row in rows:
        venue=clean(pick(row,"Location","Place","Venue","locationName"))
        address=clean(pick(row,"Add","Address","PostalAddress"))
        if venue.lower() in ("to see the official site", "see the official site", "詳見官網", "無", ""):
            venue=address
        e=make_event(pick(row,"Name","EventName","活動名稱","title"),
          pick(row,"Start","StartDate","StartDateTime"),pick(row,"End","EndDate","EndDateTime"),
          venue,address,
          pick(row,"Charge","FeeInfo","Price"),pick(row,"Description","介紹","活動內容"),
          pick(row,"WebsiteURL","URL","Website") or "https://khh.travel/zh-tw/", "高雄旅遊網（觀光局）")
        if e: out.append(e)
    print(f"高雄旅遊網：取得 {len(out)} 筆"); return out

def culture_events(rows, source):
    out=[]
    # 文化部公開分類代碼：1 音樂、4 親子、5 獨立音樂、6 展覽、17 演唱會。
    mapping={"1":"音樂表演","4":"親子活動","5":"音樂表演","6":"展覽","17":"音樂表演"}
    for row in rows:
        if not isinstance(row,dict): continue
        sessions=row.get("showInfo") or row.get("showinfo") or row.get("show_info") or [{}]
        if isinstance(sessions,dict): sessions=[sessions]
        if not isinstance(sessions,list): continue
        for session in sessions:
            if not isinstance(session,dict): continue
            address=pick(session,"location","address") or pick(row,"location","address")
            venue=pick(session,"locationName","venue") or pick(row,"locationName","venue","showUnit")
            # 場次時間另外保留，不能只靠活動總日期推論每場時間。
            start=pick(session,"time","startDate") or pick(row,"startDate","start")
            end=pick(session,"endTime","endDate") or (start if pick(session,"time","startDate") else pick(row,"endDate","end"))
            if source=="文化部展覽資訊（替代來源）" or str(pick(row,"category"))=="6":
                # 展覽使用官方展期；單場時間留在診斷記錄。
                start=pick(row,"startDate","start") or start
                end=pick(row,"endDate","end") or end
            e=make_event(pick(row,"title","titile","activityName","name"),start,end,venue,address,
                pick(session,"price","Price") or pick(row,"Price","price"),
                pick(row,"descriptionFilterHtml","description","comment"),
                pick(row,"sourceWebPromote","webSales","url"),source)
            if not e: continue
            official=mapping.get(str(pick(row,"category")).strip())
            if source=="文化部展覽資訊（替代來源）": official="展覽"
            if official:
                previous=e["primary_category"]
                if previous=="其他活動" or (official=="展覽" and previous not in ("動漫活動", "品牌快閃活動", "期間限定展售與主題活動", "市集")):
                    e["primary_category"]=official
                    e["secondary_tags"]=list(dict.fromkeys(x for x in [previous]+e["secondary_tags"] if x not in (official,"其他活動")))
                elif official!=previous and official not in e["secondary_tags"]:
                    e["secondary_tags"].append(official)
            session_info={"time":clean(pick(session,"time","startDate")),"endTime":clean(pick(session,"endTime","endDate")),"venue":clean(venue),"price":clean(pick(session,"price","Price")),"uid":clean(pick(row,"UID","uid"))}
            if session_info["time"]:
                SESSION_EVIDENCE.setdefault(e["source_key"],[]).append(session_info)
            out.append(e)
    return out

def fetch_culture(url, source):
    rows=unwrap_rows(request_json(url)); out=culture_events(rows,source)
    print(f"{source}：取得 {len(out)} 筆")
    return out

def main():
    sources=[
      ("高雄市政府活動訊息",fetch_kcg_active),
      ("高雄市政府活動行事曆",fetch_kcg_calendar),
      # ACGNCC: disabled pending validation.
      ("高雄旅遊網",fetch_tourism),
      ("文化部 iCulture",lambda:fetch_culture(CULTURE_API,"文化部 iCulture 藝文活動")),
      ("文化部展覽",lambda:fetch_culture(EXHIBITION_API,"文化部展覽資訊（替代來源）")),
    ]
    all_events=[]; successes=0; health={}; samples={}
    for name,loader in sources:
        try:
            rows=loader(); successes+=bool(rows); all_events.extend(rows)
            health[name]={"count":len(rows),"status":"ok" if rows else "empty"}
            samples[name]=rows[:3]
        except Exception as e:
            health[name]={"count":0,"status":"error","error":type(e).__name__}
            print(f"來源失敗：{name}｜{type(e).__name__}: {e}")
    from urllib.parse import urlparse, parse_qs
    def city_id(e):
        u=urlparse(e.get("official_url", ""))
        if u.hostname!="kcginfo.kcg.gov.tw": return ""
        return parse_qs(u.query).get("s", [""])[0]
    detail_ids={city_id(e) for e in all_events if e["source_name"]=="高雄市政府新聞局活動訊息" and city_id(e)}
    raw_count=len(all_events)
    all_events=[e for e in all_events if not (e["source_name"]=="高雄市政府活動行事曆" and city_id(e) in detail_ids)]
    DETAILS["calendar_placeholders_removed"]=raw_count-len(all_events)
    # Same event and day can have multiple real showtimes; keep them in sidecar, remove identical copies only.
    for key, vals in SESSION_EVIDENCE.items():
        SESSION_EVIDENCE[key]=list({tuple(sorted(v.items())):v for v in vals}.values())
    grouped={}
    for e in all_events: grouped.setdefault(e["source_key"],[]).append(e)
    unique=[]
    for records in grouped.values():
        records.sort(key=lambda x:(bool(x.get("official_url")),bool(x.get("address")),bool(x.get("description"))),reverse=True)
        chosen=dict(records[0])
        srcs=sorted({x["source_name"] for x in records})
        if len(srcs)>1: chosen["description"]=(chosen.get("description","")+"\n資料亦出現在："+ "、".join(srcs))[:3000]
        unique.append(chosen)
    print("\n========== 來源統計 ==========")
    print(f"成功來源：{successes}/{len(sources)}｜原始：{raw_count}｜去重後：{len(unique)}")

    import json
    from pathlib import Path
    output=Path("output_source_test_v5")
    output.mkdir(exist_ok=True)
    collisions=[{"title":g[0]["title"],"count":len(g),"variants":len({(e["end_at"],e["address"],e["price_text"]) for e in g})} for g in grouped.values() if len(g)>1]
    active=[e for e in unique if e["event_status"] in ("ongoing","upcoming")]
    report={"details":DETAILS,"active_count":len(active),"active_categories":{c:sum(e["primary_category"]==c for e in active) for c in CATEGORIES},"session_groups":len(SESSION_EVIDENCE),"session_rows":sum(map(len,SESSION_EVIDENCE.values())),"sources":health,"raw":raw_count,"unique":len(unique),
            "categories":{c:sum(e["primary_category"]==c for e in unique) for c in CATEGORIES},
            "duplicate_groups":len(collisions),"groups_with_variants":sum(g["variants"]>1 for g in collisions),
            "duplicate_examples":sorted(collisions,key=lambda g:g["count"],reverse=True)[:20],"samples":samples}
    for name,rows in samples.items():
        print("\n---",name,"---")
        for e in rows: print(e["title"],e["date_text"],e["venue_name"] or "地點待確認",e["primary_category"])
    print("\n分類統計：",report["categories"])
    print("重複群組：",report["duplicate_groups"],"｜欄位有差異的群組：",report["groups_with_variants"])
    print("尚未結束活動：",len(active),"｜分類：",report["active_categories"])
    print("場次群組：",len(SESSION_EVIDENCE))
    for filename,data in (("events.json",unique),("report.json",report),("sessions.json",SESSION_EVIDENCE)):
        (output/filename).write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding="utf-8")
    print("診斷檔：output_source_test_v5/report.json")
    print("安全測試：未寫入資料庫、未發送 Discord 通知")
    if not unique: raise RuntimeError("全部來源均未取得資料")

if __name__=="__main__":
    main()
