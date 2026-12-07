# -*- coding: utf-8 -*-
"""V6：以 V5 診斷檔進行活動主檔／場次合併；可選擇測試新的官方來源。
不寫資料庫、不發 Discord、不覆蓋 V5。僅需 Python 3.9+（來源探測另需 requests）。
"""
import argparse, collections, hashlib, json, re, unicodedata
from datetime import date, datetime, timezone, timedelta
from pathlib import Path
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse
TZ=timezone(timedelta(hours=8))
SOURCES={
 '夢時代活動展演':'https://www.dreammall.com.tw/news/Show',
 '漢神巨蛋品牌活動':'https://www.hanshin.com.tw/漢神巨蛋/tw/News/品牌活動',
 '駁二藝術特區':'https://pier2.khcc.gov.tw/',
}
CATEGORIES=['展覽','市集','動漫活動','品牌快閃活動','期間限定展售與主題活動','音樂表演','親子活動','其他活動']

def norm(s): return re.sub(r'\s+','',unicodedata.normalize('NFKC',str(s or '')).casefold())
def load(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def dump(path,data): path.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def day(s):
    try: return date.fromisoformat(str(s)[:10].replace('/','-'))
    except ValueError: return None

def clean_category(e):
    # 保守修正已確認的兩項：介紹文字提及動畫，不代表動漫活動。
    if e['title'] in ('見城館常設展','「夢境現實─MR沉浸式劇院」-沉浸式投影及MR互動') and e['primary_category']=='動漫活動':
        e['primary_category']='展覽'
        e['secondary_tags']=[x for x in e.get('secondary_tags',[]) if x not in ('動漫活動','展覽')]
    return e

def merge(events,sessions,as_of):
    groups=collections.defaultdict(list)
    for orig in events:
        e=clean_category(dict(orig)); vals=sessions.get(e['source_key'],[])
        uids={v.get('uid') for v in vals if v.get('uid')}
        # 單一官方 UID + 同標題、同場地；不猜測不同場地或不同 UID 是同活動。
        key=('uid',next(iter(uids)),norm(e['title']),norm(e.get('venue_name')),norm(e.get('address'))) if len(uids)==1 else ('original',e['source_key'])
        groups[key].append(e)
    out=[]; side={}; merged=[]
    for key,rows in groups.items():
        chosen=dict(max(rows,key=lambda e:(bool(e.get('official_url')),bool(e.get('address')),len(e.get('description','')))))
        old_keys=list(dict.fromkeys(e['source_key'] for e in rows))
        if key[0]=='uid': chosen['source_key']=hashlib.sha256('|'.join(key).encode()).hexdigest()
        new_key=chosen['source_key']; vals={}
        for old in old_keys:
            for v in sessions.get(old,[]): vals[json.dumps(v,sort_keys=True,ensure_ascii=False)]=v
        slots=sorted(vals.values(),key=lambda v:(v.get('time',''),v.get('venue','')))
        if slots: side[new_key]=slots
        starts=[e['start_at'] for e in rows if day(e.get('start_at'))]; ends=[e['end_at'] for e in rows if day(e.get('end_at'))]
        if starts and ends:
            chosen['start_at']=min(starts); chosen['end_at']=max(ends)
            a,b=day(chosen['start_at']),day(chosen['end_at'])
            chosen['date_text']=f'{a} 至 {b}'
            chosen['event_status']='ended' if b<as_of else ('upcoming' if a>as_of else 'ongoing')
        else: chosen['event_status']='unconfirmed'
        chosen['original_source_keys']=old_keys
        chosen['session_count']=len(slots)
        chosen['date_note']='首末日期僅表示已知範圍；不代表每天舉辦。依實際場次及主辦公告確認。' if slots or len(rows)>1 else '依主辦公告確認實際開放日期。'
        # 無場次資料的活動，不推測完整時間；保留原始日期資料以供查核。
        chosen['source_date_records']=[{'start_at':e.get('start_at'),'end_at':e.get('end_at'),'source_key':e['source_key']} for e in rows]
        if len(rows)>1: merged.append({'title':chosen['title'],'venue':chosen.get('venue_name'),'before':len(rows),'after':1,'sessions':len(slots)})
        out.append(chosen)
    return out,side,merged

class Links(HTMLParser):
    def __init__(self): super().__init__(convert_charrefs=True); self.link=None; self.links=[]
    def handle_starttag(self,tag,attrs):
        d=dict(attrs)
        if tag=='a': self.link={'href':d.get('href',''),'text':d.get('title','')}
        elif self.link is not None and tag=='img': self.link['text']+=' '+d.get('alt','')
        elif self.link is not None and tag in ('br','p','div','span','h2','h3','h4'): self.link['text']+=' '
    def handle_data(self,data):
        if self.link is not None: self.link['text']+=' '+data
    def handle_endtag(self,tag):
        if tag=='a' and self.link is not None:
            self.link['text']=' '.join(self.link['text'].split()); self.links.append(self.link); self.link=None

def probe(output):
    import requests
    result={}
    for name,url in SOURCES.items():
        try:
            r=requests.get(url,timeout=(10,30),headers={'User-Agent':'Mozilla/5.0 (compatible; KaohsiungEventBot/6.0)'})
            r.raise_for_status(); parser=Links(); parser.feed(r.text)
            candidates={}
            for link in parser.links:
                text=link['text']; href=urljoin(r.url,link['href']); u=urlparse(href)
                if not link['href'] or u.scheme not in ('https','http') or not text: continue
                if u.hostname!=urlparse(r.url).hostname: continue
                if not re.search(r'快閃|期間限定|市集|動漫|展覽|特展|聯名|親子|pop.?up|活動',text,re.I): continue
                if len(text)<8 or text in ('市集主辦檔期申請','活動展演'): continue
                candidates[href]={'title_or_text':text[:500],'url':href,'status':'待確認（不列入活動資料庫）'}
            result[name]={'http':r.status_code,'status':'candidates' if candidates else 'no_candidates','bytes':len(r.content),'candidate_count':len(candidates),'candidates':list(candidates.values())[:100]}
            print(name,'HTTP',r.status_code,'候選連結',len(candidates))
        except Exception as e:
            result[name]={'status':'error','error':str(e)[:300]}; print(name,'失敗',type(e).__name__)
    dump(output/'source_candidates.json',result)
    return result

def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--input',type=Path,default=Path('output_source_test_v5'))
    p.add_argument('--output',type=Path,default=Path('output_source_test_v6'))
    p.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(TZ).date())
    p.add_argument('--probe',action='store_true',help='測試三個官方頁面；候選連結不直接入庫')
    args=p.parse_args(); args.output.mkdir(parents=True,exist_ok=True)
    events=load(args.input/'events.json'); sessions=load(args.input/'sessions.json')
    out,side,merged=merge(events,sessions,args.as_of)
    assert len({e['source_key'] for e in out})==len(out),'活動主鍵碰撞'
    original_count=sum(map(len,sessions.values())); new_count=sum(map(len,side.values()))
    active=[e for e in out if e['event_status'] in ('ongoing','upcoming')]
    report={'as_of':str(args.as_of),'before':len(events),'after':len(out),'active':len(active),'active_categories':{c:sum(e['primary_category']==c for e in active) for c in CATEGORIES},'session_rows_before':original_count,'session_rows_after':new_count,'merged_groups':len(merged),'merged_examples':sorted(merged,key=lambda e:-e['before'])[:20],'unmatched_session_keys':len(set(sessions)-{e['source_key'] for e in events}),'note':'僅離線整理 V5 資料；不表示即時活動數。'}
    for name,data in [('events.json',out),('sessions.json',side),('report.json',report)]: dump(args.output/name,data)
    print(json.dumps(report,ensure_ascii=False,indent=2))
    if args.probe: probe(args.output)
    print('完成：',args.output.resolve(),'｜未寫入資料庫、未發送 Discord')
if __name__=='__main__': main()
