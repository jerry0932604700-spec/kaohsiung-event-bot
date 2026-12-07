"""Repair V8 snapshots, preserve uncertain rows separately. No network or database writes."""
import re, json, hashlib, collections
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path
from source_v8 import category
TZ=timezone(timedelta(hours=8))
ASOF=date(2026,12,7)
PAT=re.compile(r'展覽期間\s+(20\d{2})\s+(\d{1,2})\.(\d{1,2})\s*\([^)]*\)\s+(20\d{2})\s+(\d{1,2})\.(\d{1,2})\s*\([^)]*\)\s*時段')
WEEK='一二三四五六日'
def iso(d,t): return datetime.combine(d,t,TZ).isoformat()
def repair(rows,asof=ASOF):
    events=[];pending=[]; side={}; schedules={}
    for r in rows:
        title=r.get('title',''); url=r['url']; text=r.get('text_excerpt',''); source=r['source']; old=r.get('event')
        if r['status']=='excluded': continue
        if source!='駁二藝術特區':
            if old: events.append(dict(old))
            else: pending.append(r)
            continue
        if re.search('招募|投稿|抽獎|週末市集|假日限定',title or r.get('title_hint','')):
            pending.append(r);continue
        m=PAT.search(text)
        if not m: pending.append(r);continue
        try: a=date(*map(int,m.groups()[:3]));b=date(*map(int,m.groups()[3:]));assert a<=b
        except (ValueError,AssertionError):pending.append(r);continue
        venue_match=re.search(r'地點\s*(.*?)\s*購票資訊',text)
        venue=re.sub(r'\s*\(另開新視窗\)','',venue_match.group(1)).strip() if venue_match else ''
        if not venue: venue='駁二藝術特區（詳細場地待確認）'
        elif not venue.startswith('駁二'):venue='駁二藝術特區｜'+venue
        price_match=re.search(r'購票資訊\s*(.*?)\s*分享',text)
        price=re.sub(r'\s*\(另開新視窗\)','',price_match.group(1)).strip() if price_match else ''
        p,tags=category(title,url)
        if re.search('卡牌|卡卡村|漫畫便當',title):
            p='動漫活動' if '卡牌' in title else '期間限定展售與主題活動';tags=['動漫活動'] if p!='動漫活動' else []
        if re.search('好時集|野森聖誕祭|三波轉運站|台浮緣日|Yoi-hi',title):p='市集' if '台浮緣日' not in title else p
        if '恐龍奇遇記' in title or '虎姑婆' in title: tags=list(dict.fromkeys(tags+['親子活動']))
        if '文化生活節' in title: tags=list(dict.fromkeys(tags+['市集']))
        sk=hashlib.sha256(url.rstrip('/').encode()).hexdigest()
        hours=re.search(r'時段\s*(.*?)\s*地點',text); hours=hours.group(1) if hours else ''
        week={k:v for k,v in re.findall(r'週([一二三四五六日])\s+(休息|\d{2}:\d{2}\s*-\s*\d{2}:\d{2})',hours)}
        holiday=re.search(r'國定假日\s+(休息|\d{2}:\d{2}\s*-\s*\d{2}:\d{2})',hours)
        schedules[sk]={'weekday_hours':week,'holiday_hours':holiday.group(1) if holiday else '', 'note':'官方每週時段；國定假日及臨時異動需查原公告，不生成推測場次。'}
        now=(old or {}).get('last_seen_at',datetime.now(TZ).isoformat())
        event=dict(title=title,description='官方展覽期間：'+m.group(0)+'。請以原公告為準。',primary_category=p,secondary_tags=tags,start_at=iso(a,time.min),end_at=iso(b,time.max),date_text=f'{a} 至 {b}',venue_name=venue,address='',price_text=price or '請以主辦單位公告為準',is_free=True if price=='免費入場' else None,official_url=url,event_status='ended' if b<asof else ('upcoming' if a>asof else 'ongoing'),confidence_status='needs_confirmation',source_name=source,source_key=sk,last_seen_at=now,last_updated_at=now,date_note='官方期間與每週開放時段；非逐日確認。')
        events.append(event)
    return events,pending,schedules

def integrate(base, extra, asof=ASOF):
    # Conservative exact-title, venue and dates matching; retain potentially related events separately.
    def norm(s):return re.sub(r'[^\w]','',str(s or '').casefold())
    def identity(e):return (norm(e.get('title')),norm(e.get('venue_name')),str(e.get('start_at'))[:10],str(e.get('end_at'))[:10])
    known={identity(e) for e in base}; keys={e['source_key'] for e in base}; out=list(base);added=[];dups=[]
    for e in extra:
        if e['source_key'] in keys or identity(e) in known:dups.append(e);continue
        out.append(e);added.append(e);known.add(identity(e));keys.add(e['source_key'])
    return out,added,dups
