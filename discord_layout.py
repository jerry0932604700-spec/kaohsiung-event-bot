"""Discord presentation only: no database writes or scheduling."""
import re
from datetime import datetime, date
from zoneinfo import ZoneInfo
from urllib.parse import urlsplit, quote

SITE = 'https://kaohsiung-event-bot-6wcwzr5ajltm96vibkgbe2.streamlit.app'
TZ = ZoneInfo('Asia/Taipei')
LIMITS = {'daily':30, 'future':30, 'new':30}
ICONS = {'展覽':'🖼️','市集':'🛍️','動漫活動':'🎮','品牌快閃活動':'🛒',
         '期間限定展售與主題活動':'🎁','音樂表演':'🎵','親子活動':'👨‍👩‍👧','其他活動':'📌'}

def text(value, limit=150):
    s = re.sub(r'\s+', ' ', str(value or '')).strip()
    s = re.sub(r'[\x00-\x1f\x7f]', '', s)
    # Escape source-supplied markdown; do not permit source-supplied mentions.
    s = s.replace('@', '＠').replace('<', '＜').replace('>', '＞')
    s = re.sub(r'([\\`*_~|\[\]()#])', r'\\\1', s)
    return s if len(s) <= limit else s[:limit-1].rstrip('\\')+'…'

def link(value):
    try:
        u=str(value or '').strip(); p=urlsplit(u)
        if p.scheme.lower() not in ('http','https') or not p.hostname or p.username or p.password or len(u)>400 or any(c.isspace() for c in u): return ''
        return quote(u, safe=':/?&=#%+;,@!$-._~')
    except (ValueError,TypeError): return ''

def date_label(e):
    try:
        a=date.fromisoformat(str(e.get('start_at'))[:10]); b=date.fromisoformat(str(e.get('end_at'))[:10])
        if a>b: raise ValueError
        if a==b: return a.isoformat()
        return f'{a:%Y/%m/%d} ～ {b:%Y/%m/%d}'
    except (ValueError,TypeError): return text(e.get('date_text'),110) or '請以官方公告為準'

def stamp_label(report):
    if not report: return ''
    raw=report.get('refreshed_at')
    if raw:
        try:
            dt=datetime.fromisoformat(str(raw).replace('Z','+00:00'))
            if dt.tzinfo is not None: return dt.astimezone(TZ).strftime('%Y/%m/%d %H:%M')+'（台灣）'
        except ValueError: pass
    return text(report.get('core_as_of'),30) or '未提供'

def units(s):
    return len(s.encode('utf-16-le'))//2

def fit(s, limit):
    if units(s)<=limit: return s
    while units(s)>limit-1: s=s[:-1]
    return s.rstrip('\\')+'…'

def embed_size(e):
    return units(e['title'])+units(e['description'])+units(e['footer']['text'])+sum(units(f['name'])+units(f['value']) for f in e['fields'])

def event_day(value):
    try: return date.fromisoformat(str(value).replace('/', '-')[:10])
    except (ValueError, TypeError): return date.max

def select_display(rows, kind):
    """Rank globally before grouping; each limit is per notification batch."""
    rows=list(rows)
    def key(e):
        start=event_day(e.get('start_at')); end=event_day(e.get('end_at'))
        return (end,start,str(e.get('title','')),str(e.get('source_key',''))) if kind=='daily' else (start,end,str(e.get('title','')),str(e.get('source_key','')))
    return sorted(rows,key=key)[:LIMITS[kind]]

def build_payloads(rows, *, kind='daily', today=None, report=None, test=False):
    """At most 30 ranked events per section, grouped and paginated."""
    if kind not in LIMITS: raise ValueError('未知通知類型')
    today=today or datetime.now(TZ).date()
    daily=kind=='daily'; rows=list(rows); total=len(rows); rows=select_display(rows,kind)
    heading={'daily':'📅 高雄｜今日活動情報','future':'🗓️ 高雄｜未來活動情報','new':'🆕 高雄｜新活動通知'}[kind]
    if test: heading='【測試・版型預覽】'+heading
    weekday='一二三四五六日'[today.weekday()]
    desc=f'{today:%Y/%m/%d}・星期{weekday}｜符合 {total} 筆，展示 {len(rows)} 筆'
    if kind=='future': desc+='\n明天起尚未開始的活動；依開始日期優先選取。'
    if total>len(rows): desc+=f'\n另有 {total-len(rows)} 筆未列出，請至完整網站查詢。'
    if report: desc+='\n資料更新：'+stamp_label(report)
    if test: desc+='\n測試訊息，非正式每日通知或實際新增。'
    counts={c:[] for c in ICONS}
    for e in rows:
        cat=str(e.get('primary_category') or '其他活動')
        counts.setdefault(cat,[]).append(e)
    summary='｜'.join(f'{text(c,35)} {len(es)}' for c,es in counts.items() if es)
    if summary: desc+='\n'+fit(summary,800)
    else: desc+='\n目前資料中沒有符合條件的活動。'
    desc+='\n[開啟高雄活動情報站]('+SITE+')'
    footer='日期區間不代表每天舉辦；實際場次及資訊以官方公告為準。'
    pages=[]; index=0
    def fresh(cat):
        return {'title':heading+'｜'+fit(ICONS.get(cat,'📌')+' '+text(cat,50),90),'description':desc,'color':{'daily':0x43B581,'future':0xD6A441,'new':0x5865F2}[kind],'fields':[],'footer':{'text':footer}}
    for cat,es in counts.items():
        if not es: continue
        embed=fresh(cat)
        for e in es:
            index+=1
            name=fit(f'{index:02d}｜'+(text(e.get('title'),200) or '活動名稱待確認'),256)
            venue=fit(text(e.get('venue_name') or e.get('address'),220) or '待確認',280)
            price=fit(text(e.get('price_text'),100),120)
            value=f'📅 日期：{fit(date_label(e),120)}\n📍 地點：{venue}'
            if price and price!='請以主辦單位公告為準': value+='\n🎟️ 票價：'+price
            if e.get('confidence_status')=='needs_confirmation': value+='\n⚠️ 部分資訊待核對'
            url=link(e.get('official_url'))
            if url and units(value+'\n[查看官方公告]('+url+')')<=1024: value+='\n[查看官方公告]('+url+')'
            elif url: value+='\n官方連結過長，請至網站查詢。'
            field={'name':name,'value':fit(value,1024),'inline':False}
            # Reserve headroom for the final page number and footer.
            if embed['fields'] and (len(embed['fields'])>=25 or embed_size(embed)+units(name)+units(field['value'])>5600):
                pages.append(embed); embed=fresh(cat)
            embed['fields'].append(field)
        pages.append(embed)
    if not pages: pages.append(fresh('活動整理'))
    payloads=[]
    for n,e in enumerate(pages,1):
        e['title']=fit(e['title']+f'｜{n}/{len(pages)}',256)
        e['footer']['text']=f'第 {n}/{len(pages)} 頁・'+footer
        assert embed_size(e)<=6000 and len(e['fields'])<=25
        payloads.append({'embeds':[e],'allowed_mentions':{'parse':[]}})
    return payloads


def send_pages(webhook,payloads,*,before_send=lambda:True,on_sent=lambda n:None):
    """Sequential sending. Retry explicit 429 only; never retry ambiguous sends."""
    import requests,time
    for i,payload in enumerate(payloads,1):
        for attempt in range(4):
            if not before_send(): return i-1
            r=requests.post(webhook,params={'wait':'true'},json=payload,timeout=20)
            if r.ok: break
            if r.status_code!=429: raise RuntimeError(f'Discord HTTP {r.status_code}；第 {i}/{len(payloads)} 頁')
            if attempt==3: raise RuntimeError('Discord HTTP 429；重試已用完')
            try: delay=max(1,float(r.json().get('retry_after',1)))
            except (ValueError,TypeError): delay=2
            if delay>30: raise RuntimeError('Discord 限流等待過久')
            time.sleep(delay)
        on_sent(i)
        print(f'Discord 已發送第 {i}/{len(payloads)} 頁')
        if i<len(payloads): time.sleep(1.2)
    return len(payloads)
