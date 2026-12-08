"""Independent Taiwan morning digest. Existing snapshot table holds private send claims."""
import argparse
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
import time
import requests
from integrations import config, db_headers, read_remote
from discord_layout import build_payloads, send_pages, LIMITS

TZ=ZoneInfo('Asia/Taipei')
def now(): return datetime.now(TZ)
def in_window(t): return t.hour == 9

def day(value):
    try: return date.fromisoformat(str(value).replace('/', '-')[:10])
    except ValueError: return None

def select_rows(s, today):
    candidates={e['source_key'] for e in s['candidate_events']}
    rows=[]
    for e in s['events']:
        if e['source_key'] in candidates or not e.get('official_url'): continue
        end=day(e.get('end_at')); start=day(e.get('start_at'))
        if not end or end<today or not start or start>today: continue
        slots=s['sessions'].get(e['source_key'],[])
        if slots:
            if not any((a:=day(v.get('time'))) and a<=today<=(day(v.get('endTime')) or a) for v in slots): continue
        rows.append(e)
    return rows

def select_future(s,today):
    candidates={e['source_key'] for e in s['candidate_events']}
    rows=[]
    for e in s['events']:
        if e['source_key'] in candidates or not e.get('official_url'): continue
        start=day(e.get('start_at')); end=day(e.get('end_at'))
        if not start or not end or not today<start<=end: continue
        rows.append(e)
    return rows

def message(s, today):
    rows=select_rows(s,today); future=select_future(s,today)
    pages=build_payloads(rows,kind='daily',today=today,report=s['report'])
    pages+=build_payloads(future,kind='future',today=today,report=s['report'])
    return pages,len(rows),len(future)

def claim_endpoint():
    url=config('SUPABASE_URL');key=config('SUPABASE_SERVICE_ROLE_KEY')
    if not url or not key: raise RuntimeError('缺少 Supabase 後端設定')
    return url.rstrip('/')+'/rest/v1/event_bot_snapshots',db_headers(key)

def claim(ident,t):
    url,h=claim_endpoint(); h['Prefer']='return=minimal'
    r=requests.post(url,headers=h,json={'id':ident,'payload':{'status':'claimed','claimed_at':t.isoformat()}},timeout=20)
    if r.status_code==409:
        if r.json().get('code')=='23505': return False
    r.raise_for_status(); return True

def record(ident,status, sent_pages=0, total_pages=0):
    url,h=claim_endpoint();h['Prefer']='return=minimal'
    r=requests.patch(url,headers=h,params={'id':'eq.'+ident},json={'payload':{'status':status,'updated_at':now().isoformat(),'sent_pages':sent_pages,'total_pages':total_pages}},timeout=20)
    r.raise_for_status()

def run(send=False):
    t=now(); today=t.date()
    print('台灣實際執行時間：',t.isoformat())
    if send and not in_window(t): print('非上午 09:00–09:59，跳過每日通知'); return
    s=read_remote()
    if not s: raise RuntimeError('Supabase 無活動快照')
    report=s['report']; core=day(report.get('core_as_of'))
    if not core or not today-timedelta(days=1)<=core<=today:
        raise RuntimeError('核心資料過舊或日期異常；不發送，保留後續觸發機會')
    content,count,future_count=message(s,today)
    print(f'核心資料日期：{core}；今日符合 {count} 筆／展示 {min(count,LIMITS["daily"])} 筆；未來符合 {future_count} 筆／展示 {min(future_count,LIMITS["future"])} 筆；共 {len(content)} 頁')
    if not send: print('唯讀預覽成功；未寫入 Supabase、未發送 Discord'); return
    webhook=config('DISCORD_WEBHOOK_URL')
    if not webhook: raise RuntimeError('缺少 Discord 設定')
    t=now()
    if not in_window(t) or t.date()!=today: print('已超過通知時段，跳過');return
    ident='daily-digest:'+today.isoformat()
    if not claim(ident,t): print('今日已有發送保留紀錄，避免重複通知');return
    # One claim per daily batch; do not repeat a partially sent or unknown batch.
    sent=0
    def on_sent(n):
        nonlocal sent
        sent=n
        record(ident,'sending',sent,len(content))
    def allowed():
        t=now(); return in_window(t) and t.date()==today
    try:
        sent=send_pages(webhook,content,before_send=allowed,on_sent=on_sent)
    except Exception:
        try: record(ident,'failed_or_unknown',sent,len(content))
        except Exception: print('無法更新通知狀態；保留原 claim')
        raise
    status='sent' if sent==len(content) else ('partial_expired' if sent else 'expired')
    record(ident,status,sent,len(content))
    print(f'Discord 每日整理：{status}；已確認發送 {sent}/{len(content)} 頁')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--send',action='store_true');args=p.parse_args()
    try: run(args.send)
    except Exception as e:
        status=getattr(getattr(e,'response',None),'status_code',None)
        print('每日通知流程失敗：',str(e) if isinstance(e,RuntimeError) else type(e).__name__,f'HTTP {status}' if status else '')
        raise SystemExit(1)
