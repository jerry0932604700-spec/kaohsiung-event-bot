"""Local retrieval for the AI assistant. All results come from the snapshot."""
import re
from datetime import date,timedelta
import unicodedata

def norm(s):
    return unicodedata.normalize('NFKC',str(s or '')).casefold().replace(' ','')
def day(s):
    try:return date.fromisoformat(str(s)[:10].replace('/','-'))
    except (ValueError,TypeError):return None

def dates(q,ref):
    monday=ref-timedelta(days=ref.weekday())
    if '下下週' in q or '下下禮拜' in q:
        a=monday+timedelta(days=14);return a,a+timedelta(days=6)
    nextweek=any(w in q for w in ('下週','下星期','下禮拜','下個禮拜','下個星期','下周'))
    if any(w in q for w in ('週末','周末','星期六日','禮拜六日','六日','假日')):
        a=monday+timedelta(days=12 if nextweek else 5);return a,a+timedelta(days=1)
    if nextweek:
        a=monday+timedelta(days=7);return a,a+timedelta(days=6)
    if any(w in q for w in ('這週','本週','這禮拜','這個禮拜','本禮拜','這星期','這個星期','本星期','這周','本周','這一週','這一個禮拜')):return monday,monday+timedelta(days=6)
    if '後天' in q:a=ref+timedelta(days=2);return a,a
    if '明天' in q or '明日' in q:a=ref+timedelta(days=1);return a,a
    if '今天' in q or '今日' in q:return ref,ref
    explicit=[]
    for m in re.finditer(r'(?:(20\d{2})[年/.-])?(\d{1,2})[月/.-](\d{1,2})(?:日|號)?',q):
        try:explicit.append(date(int(m[1] or ref.year),int(m[2]),int(m[3])))
        except ValueError:continue
    if explicit:
        return min(explicit),max(explicit)
    return ref,None

PLACES={'駁二':('駁二','pier2','大勇區','大義區','蓬萊區','正港小劇場'), '夢時代':('夢時代','dreammall'), '漢神巨蛋':('漢神巨蛋','hanshin'), '衛武營':('衛武營','weiwuying'), '高美館':('高美館','高雄市立美術館','高雄市美術館'), '內惟':('內惟',),'大東':('大東文化藝術中心',),'高流':('高雄流行音樂中心','高流'), '高雄展覽館':('高雄展覽館',),'科工館':('科工館','國立科學工藝博物館')}
CAT_WORDS={'市集':'市集','攤位':'市集','動漫':'動漫活動','漫畫':'動漫活動','cosplay':'動漫活動','快閃':'品牌快閃活動','展覽':'展覽','特展':'展覽','親子':'親子活動','小朋友':'親子活動','音樂':'音樂表演','演唱會':'音樂表演','限定':'期間限定展售與主題活動'}
def retrieve(question,events,sessions,schedules,ref,limit=35):
    q=norm(question); a,b=dates(q,ref)
    places={p for p,aliases in PLACES.items() if any(norm(x) in q for x in (p,*aliases))}
    cats={c for w,c in CAT_WORDS.items() if w in q}
    # For specific title search use character bigrams to rank, never to exclude all unrelated results by accident.
    clean=q
    for w in ('這禮拜','這個禮拜','本週','這週','這周','下週','週末','今天','明天','近期','最近','高雄','有哪些','有什麼','有啥','活動','推薦','請問','請','幫我','查詢','想看','想去','嗎','的'):
        clean=clean.replace(w,'')
    grams={clean[i:i+2] for i in range(len(clean)-1)}
    results=[]
    for e in events:
        x,y=day(e.get('start_at')),day(e.get('end_at'))
        if not x or not y or y<a or (b and x>b):continue
        location=norm(' '.join(str(e.get(k,'')) for k in ('venue_name','address','source_name')))
        if places and not any(any(norm(alias) in location for alias in PLACES[p]) for p in places):continue
        if cats and not cats.intersection([e.get('primary_category'),*(e.get('secondary_tags') or [])]):continue
        sk=e['source_key']; slots=sessions.get(sk,[])
        relevant=[]
        for s in slots:
            sx=day(s.get('time'));sy=day(s.get('endTime')) or sx
            if sx and sy and sy>=a and (not b or sx<=b):relevant.append(s)
        if slots and not relevant:continue
        title=norm(e.get('title')); score=sum(g in title for g in grams)
        results.append(((-score,0 if a<=x and (not b or x<=b) else 1,abs((x-a).days),title),e,relevant))
    results.sort(key=lambda r:r[0]); total=len(results); rows=[]
    for _,e,ss in results[:limit]:
        row={k:e.get(k) for k in ('title','primary_category','secondary_tags','date_text','venue_name','price_text','official_url','confidence_status','source_name')}
        row['符合區間場次數']=len(ss);row['場次範例']=ss[:8];row['日期提醒']='依場次查詢' if ss else '僅日期區間可能符合，並非每日舉辦'
        if e['source_key'] in schedules:row['每週時段']=schedules[e['source_key']]
        rows.append(row)
    return {'start':str(a),'end':str(b) if b else '不限','places':sorted(places),'categories':sorted(cats),'total':total,'rows':rows}
