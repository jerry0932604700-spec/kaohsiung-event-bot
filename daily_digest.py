"""Independent Taiwan morning digest. Existing snapshot table holds private send claims."""
import argparse
from datetime import datetime, date, timedelta
from zoneinfo import ZoneInfo
import time
import requests
from integrations import config, db_headers, read_remote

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

def message(s, today):
    report=s['report']; rows=select_rows(s,today)
    stamp=str(report.get('refreshed_at') or report.get('core_as_of') or '未知')
    lines=[f'📅 {today.isoformat()} 高雄今日活動整理（可能符合）',f'核心資料日期：{report.get("core_as_of")}｜更新時間：{stamp}', '活動日期及實際場次請以官方公告為準。']
    count=0
    for e in rows[:15]:
        line=f"• {e['title']}｜{e.get('date_text','')}｜{e.get('venue_name') or '地點待確認'}"
        if len('\n'.join(lines+[line]))>1750: break
        lines.append(line);count+=1
    if not rows: lines.append('目前資料中無符合通知條件的活動。')
    if len(rows)>count: lines.append(f'另有 {len(rows)-count} 筆，請至網站查詢。')
    return '\n'.join(lines),len(rows)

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

def record(ident,status):
    url,h=claim_endpoint();h['Prefer']='return=minimal'
    r=requests.patch(url,headers=h,params={'id':'eq.'+ident},json={'payload':{'status':status,'updated_at':now().isoformat()}},timeout=20)
    r.raise_for_status()

def deliver(webhook,content,today):
    # Retry only explicit rate-limit rejection. Unknown outcomes must not be resent.
    for attempt in range(3):
        t=now()
        if not in_window(t) or t.date()!=today: return 'expired'
        r=requests.post(webhook,params={'wait':'true'},json={'content':content,'allowed_mentions':{'parse':[]}},timeout=20)
        if r.ok: return 'sent'
        if r.status_code!=429: raise RuntimeError(f'Discord HTTP {r.status_code}')
        if attempt==2: raise RuntimeError('Discord HTTP 429（重試已用完）')
        try: delay=max(1,float(r.json().get('retry_after',1)))
        except (ValueError,TypeError): delay=2
        if delay>30: raise RuntimeError('Discord 限流等待過久')
        time.sleep(delay)
    raise RuntimeError('Discord 未完成')

def run(send=False):
    t=now(); today=t.date()
    print('台灣實際執行時間：',t.isoformat())
    if send and not in_window(t): print('非上午 09:00–09:59，跳過每日通知'); return
    s=read_remote()
    if not s: raise RuntimeError('Supabase 無活動快照')
    report=s['report']; core=day(report.get('core_as_of'))
    if not core or not today-timedelta(days=1)<=core<=today:
        raise RuntimeError('核心資料過舊或日期異常；不發送，保留後續觸發機會')
    content,count=message(s,today)
    print(f'核心資料日期：{core}；符合通知條件：{count} 筆')
    if not send: print('唯讀預覽成功；未寫入 Supabase、未發送 Discord'); return
    webhook=config('DISCORD_WEBHOOK_URL')
    if not webhook: raise RuntimeError('缺少 Discord 設定')
    t=now()
    if not in_window(t) or t.date()!=today: print('已超過通知時段，跳過');return
    ident='daily-digest:'+today.isoformat()
    if not claim(ident,t): print('今日已有發送保留紀錄，避免重複通知');return
    # A claim is retained even if transport outcome is unknown, prioritizing no duplicate.
    try: status=deliver(webhook,content,today)
    except Exception:
        try: record(ident,'failed_or_unknown')
        except Exception: print('無法更新通知狀態；保留原 claim')
        raise
    record(ident,status)
    print('Discord 每日活動整理發送成功' if status=='sent' else '已超時；未發送')

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--send',action='store_true');args=p.parse_args()
    try: run(args.send)
    except Exception as e:
        status=getattr(getattr(e,'response',None),'status_code',None)
        print('每日通知流程失敗：',str(e) if isinstance(e,RuntimeError) else type(e).__name__,f'HTTP {status}' if status else '')
        raise SystemExit(1)
