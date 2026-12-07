# -*- coding: utf-8 -*-
"""V8 唯讀活動來源診斷。requests 優先，Chromium 動態頁面備援。
不寫入 Supabase、不發送 Discord。需與 V7 同一資料夾執行。
"""
import argparse, json, re, time, hashlib, unicodedata
from pathlib import Path
from datetime import date, datetime, timedelta, timezone
from urllib.parse import urlparse, urljoin, unquote
import requests
from bs4 import BeautifulSoup
TZ=timezone(timedelta(hours=8))
PIER='https://pier2.khcc.gov.tw'
LISTS=[PIER+'/activity/list/all/',PIER+'/exhibition/list/']
SEEDS=[PIER+'/activity/info/2018',PIER+'/activity/info/1937/',PIER+'/exhibition/info/2026/',PIER+'/activity/info/192/']
HOSTS={'www.dreammall.com.tw','www.hanshin.com.tw','pier2.khcc.gov.tw'}
PUB=re.compile(r'\b(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)\s+\d{1,2},\s*20\d{2}\b',re.I)
BAD=re.compile(r'LABUBU\s*潛水員|單筆消費|聯名卡|買大送小|尊榮預約體驗|招募|檔期申請|會員卡|偶像同款|專屬優惠',re.I)
GOOD=re.compile(r'快閃|限定店|限定展|pop[ -]?up|市集|動漫|鋼彈|GUNDAM|寶可夢|柯南|庫洛魔法使|展覽|特展|展演|紀念展|音樂日|音樂會|演唱會|說故事|親子|主題活動|開幕活動|恐龍奇遇記|小鳥時光',re.I)
LABEL=re.compile(r'(?:活動|展覽|展出|展演|快閃|舉辦|開放)(?:日期|期間|時間|檔期)|(?:活動|展覽)日程|^日期\s*[:：|｜]|^展期\s*[:：|｜]?')
D=r'(?:(?P<y>20\d{2})\s*[年./-]\s*)?(?P<m>\d{1,2})\s*[月./-]\s*(?P<d>\d{1,2})(?:日)?'
RANGE=re.compile(D+r'\s*(?:至|到|~|～|－|—|–|-|迄)\s*'+D.replace('<y>','<y2>').replace('<m>','<m2>').replace('<d>','<d2>'))
FULL=re.compile(r'(?<!\d)20\d{2}[年./-]\s*\d{1,2}[月./-]\s*\d{1,2}(?:日)?(?!\d)')
SINGLE=re.compile(r'^\s*(?:活動日期|展覽日期|舉辦日期|日期)\s*[:：|｜]?\s*(20\d{2})[年./-]\s*(\d{1,2})[月./-]\s*(\d{1,2})(?:日)?\s*$')
GENERIC={'活動展演','近期活動','展演','活動','夢時代','駁二藝術特區','最新消息','開發模式','公告','活動期間','展覽期間','購票資訊'}

def clean(x): return ' '.join(unicodedata.normalize('NFKC',str(x or '')).split())
def key(x): return re.sub(r'[^\w\u4e00-\u9fff]','',clean(x).casefold())
def card_text(s):
    s=clean(s); m=PUB.search(s)
    if m: s=s[m.end():].strip()
    return re.sub(r'\s*活動展演$','',s).strip()
def ok_url(u):
    p=urlparse(u); path=unquote(p.path)
    return p.scheme=='https' and p.hostname in HOSTS and ((p.hostname=='www.dreammall.com.tw' and '/news/p/' in path) or (p.hostname=='www.hanshin.com.tw' and '/漢神巨蛋/tw/Floor/' in path) or (p.hostname=='pier2.khcc.gov.tw' and bool(re.search(r'/(activity|exhibition)/info/\d+/?$',path))))
def canon(u): return u.rstrip('/')
def read(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def save(p,data): p.write_text(json.dumps(data,ensure_ascii=False,indent=2),encoding='utf-8')
def date_pairs(s, single=False):
    s=re.sub(r'\([^)]{1,8}\)','',clean(s)); out=[]
    for m in RANGE.finditer(s):
        g=m.groupdict()
        if not g['y']: continue
        try:
            a=date(int(g['y']),int(g['m']),int(g['d'])); b=date(int(g['y2'] or g['y']),int(g['m2']),int(g['d2']))
            if a<=b: out.append((a,b,m.group(0)))
        except ValueError: pass
    if single and not out:
        m=SINGLE.fullmatch(s)
        if m:
            try: a=date(*map(int,m.groups()));out.append((a,a,m.group(0)))
            except ValueError: pass
    return out

def category(title,url):
    s=title.casefold(); anime=bool(re.search(r'動漫|漫畫|cosplay|鋼彈|gundam|寶可夢|柯南|庫洛魔法使|電競|動畫',s)); tags=['動漫活動'] if anime else []
    if re.search(r'市集|小鳥時光',s): p='市集'
    elif re.search(r'快閃|pop[ -]?up',s): p='品牌快閃活動'
    elif re.search(r'限定店|限定展售|主題活動',s): p='期間限定展售與主題活動'
    elif 'exhibition/info/' in url or re.search(r'展覽|特展|紀念展|大展|恐龍奇遇記',s): p='展覽'
    elif re.search(r'音樂|演唱會|live',s): p='音樂表演'
    elif re.search(r'親子|說故事',s): p='親子活動'
    elif anime: p='動漫活動'
    else: p='其他活動'
    return p,[x for x in tags if x!=p]

def parse(source,url,card,html,asof):
    soup=BeautifulSoup(html or '', 'html.parser'); hint=card_text(card)
    # 優先選擇與列表卡片相符的正文標題，避免共用廣告 H1。
    for node in soup.select('script,style,noscript,nav,footer,header'): node.decompose()
    region=soup.select_one('main,article,[role=main]') or soup
    heads=[]
    for h in region.select('h1,h2,h3,h4'):
        t=clean(h.get_text(' ',strip=True))
        if 3<=len(t)<=140 and t not in GENERIC and not BAD.search(t): heads.append((t,h))
    matched=[(t,h) for t,h in heads if key(t) and (key(t) in key(hint) or (len(key(hint))>=5 and key(hint) in key(t)))]
    if matched: title,h=max(matched,key=lambda x:len(key(x[0])))
    elif 'hanshin' in url: title=unquote(urlparse(url).path.rstrip('/').split('/')[-1]); h=None
    elif 'pier2' in url and heads: title,h=next(((t,h) for t,h in heads if GOOD.search(t)),heads[0])
    else:
        og=soup.find('meta',attrs={'property':'og:title'}); t=clean(og.get('content','')) if og else ''
        t=re.split(r'\s*[|｜]\s*(?:夢時代|駁二藝術特區)',t)[0]
        if t and GOOD.search(t) and not BAD.search(t) and key(t) in key(hint): title,h=t,None
        else: return {'status':'review','title_hint':hint,'reason':'尚未確認正文標題','headings':[t for t,_ in heads][:20],'text_excerpt':clean(region.get_text(' ',strip=True))[:12000]}
    if BAD.search(title): return {'status':'excluded','title':title,'reason':'一般促銷或會員資訊'}
    if not GOOD.search(title) and not ('hanshin' in url and GOOD.search(hint)) and 'pier2' not in url: return {'status':'review','title':title,'title_hint':hint,'reason':'尚未確認為實體活動'}
    lines=[clean(x) for x in region.stripped_strings if clean(x)]
    if h is not None:
        # 排除標題之前的全站內容、以及後方推薦卡片。
        text_title=clean(h.get_text(' ',strip=True)); idx=next((i for i,t in enumerate(lines) if t==text_title),None)
        if idx is not None: lines=lines[idx:]
    for i,l in enumerate(lines):
        if l in ('猜你喜歡','相關活動','推薦活動','其他活動','你可能也喜歡','網站導覽'): lines=lines[:i];break
    evidence=[]
    for i,l in enumerate(lines):
        if LABEL.search(l):
            for n in (1,2,3,4): evidence.extend(date_pairs(' '.join(lines[i:i+n]),True))
    if 'hanshin' in url: evidence.extend(date_pairs(hint))
    pairs={(a,b) for a,b,_ in evidence}
    base={'title':title,'title_hint':hint,'date_candidates':[f'{a} ~ {b}' for a,b in sorted(pairs)],'headings':[t for t,_ in heads][:20],'text_excerpt':' '.join(lines)[:3500]}
    if len(pairs)!=1: return {'status':'review',**base,'reason':'未取得唯一、明示年份的活動日期；不使用公告日期'}
    a,b=next(iter(pairs))
    if re.search(r'週末市集|假日限定|每週|每周',title): return {'status':'review',**base,'reason':'週期性活動需確認實際場次'}
    venue='高雄夢時代購物中心' if 'dreammall' in url else ('漢神巨蛋購物廣場' if 'hanshin' in url else '駁二藝術特區')
    p,tags=category(title,url); now=datetime.now(TZ).isoformat()
    event={'title':title,'description':'官方日期文字：'+evidence[0][2]+'。請核對原公告。','primary_category':p,'secondary_tags':tags,'start_at':datetime.combine(a,datetime.min.time(),TZ).isoformat(),'end_at':datetime.combine(b,datetime.max.time(),TZ).isoformat(),'date_text':f'{a} 至 {b}','venue_name':venue,'address':'','price_text':'請以主辦單位公告為準','is_free':None,'official_url':url,'event_status':'ended' if b<asof else ('upcoming' if a>asof else 'ongoing'),'confidence_status':'needs_confirmation','source_name':source,'source_key':hashlib.sha256(canon(url).encode()).hexdigest(),'last_seen_at':now,'last_updated_at':now}
    return {'status':'parsed',**base,'event':event,'date_evidence':evidence[0][2]}

class Browser:
    def __init__(self): self.pw=None;self.browser=None;self.page=None;self.error=None
    def get(self,url,listing=False):
        if self.error: raise RuntimeError(self.error)
        if self.page is None:
            try:
                from playwright.sync_api import sync_playwright
                self.pw=sync_playwright().start(); self.browser=self.pw.chromium.launch(headless=True); self.page=self.browser.new_page(locale='zh-TW')
            except Exception as e: self.error=str(e)[:500]; raise
        self.page.goto(url,wait_until='domcontentloaded',timeout=25000)
        try: self.page.wait_for_load_state('networkidle',timeout=6000)
        except Exception: pass
        self.page.wait_for_timeout(1000)
        if urlparse(self.page.url).hostname not in HOSTS: raise ValueError('unexpected redirect')
        return self.page.content()
    def close(self):
        if self.browser: self.browser.close()
        if self.pw: self.pw.stop()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--input',type=Path,default=Path('output_source_test_v6'));p.add_argument('--output',type=Path,default=Path('output_source_test_v8'));p.add_argument('--as-of',type=date.fromisoformat,default=datetime.now(TZ).date());p.add_argument('--no-browser',action='store_true'); args=p.parse_args(); args.output.mkdir(parents=True,exist_ok=True)
    candidates=read(args.input/'source_candidates.json'); jobs={}; list_report={}; browser=Browser(); session=requests.Session();session.headers['User-Agent']='Mozilla/5.0 (compatible; KaohsiungEventBot/8.0)'
    def get(u):
        r=session.get(u,timeout=(8,18));r.raise_for_status()
        if urlparse(r.url).hostname not in HOSTS: raise ValueError('unexpected redirect')
        return r.text
    def links(html,u):
        found={}
        for a in BeautifulSoup(html,'html.parser').select('a[href]'):
            l=urljoin(u,a['href'])
            if ok_url(l): found[canon(l)]=(l,clean(a.get_text(' ',strip=True)))
        return found
    for source,info in candidates.items():
        for row in info.get('candidates',[]):
            u=row['url']
            if ok_url(u): jobs[canon(u)]=(u,source,row.get('title_or_text',''))
    for u in LISTS:
        report={}; found={}
        try: found=links(get(u),u);report['static_links']=len(found)
        except Exception as e: report['static_error']=str(e)[:300]
        if not found and not args.no_browser:
            try: found=links(browser.get(u,True),u);report['rendered_links']=len(found)
            except Exception as e: report['browser_error']=str(e)[:300]
        for k,(l,t) in list(found.items())[:40]: jobs.setdefault(k,(l,'駁二藝術特區',t))
        list_report[u]=report
    for u in SEEDS: jobs.setdefault(canon(u),(u,'駁二藝術特區',''))
    results=[];events=[]
    try:
        for i,(u,source,card) in enumerate(jobs.values(),1):
            trace={}; html=''; row={}
            try: html=get(u);row=parse(source,u,card,html,args.as_of);trace['static_status']=row['status']
            except Exception as e: row={'status':'error','reason':str(e)[:300]};trace['static_status']='error'
            if row['status'] in ('review','error') and not args.no_browser:
                try:
                    rendered=browser.get(u);new=parse(source,u,card,rendered,args.as_of);trace['rendered_status']=new['status'];row=new;html=rendered
                except Exception as e: trace['browser_error']=str(e)[:300]
            # 留下實際正文、標題與日期證據，不會把候選強制列為有效活動。
            results.append({'source':source,'url':u,'trace':trace,**row})
            if row['status']=='parsed': events.append(row['event'])
            print(f'[{i}/{len(jobs)}] {source} | {row["status"]} | {row.get("title",row.get("title_hint",u))}',flush=True);time.sleep(.25)
    finally: browser.close()
    active=[e for e in events if e['event_status']!='ended'];report={'as_of':str(args.as_of),'attempted':len(jobs),'parsed':len(events),'active_candidates':len(active),'review':sum(r['status']=='review' for r in results),'excluded':sum(r['status']=='excluded' for r in results),'errors':sum(r['status']=='error' for r in results),'pier_lists':list_report,'browser_error':browser.error,'note':'唯讀候選；未確認資料不寫入資料庫或通知。'}
    for name,data in [('report.json',report),('detail_results.json',results),('candidate_events.json',events)]:save(args.output/name,data)
    print(json.dumps(report,ensure_ascii=False,indent=2));print('完成：',args.output.resolve())
if __name__=='__main__':main()
