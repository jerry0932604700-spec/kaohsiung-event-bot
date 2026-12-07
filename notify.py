"""Explicit opt-in notifications; skips new candidate rows and stale core snapshot."""
import argparse,json,requests
from pathlib import Path
from datetime import datetime,timezone,timedelta
from integrations import config,publish
from refresh import read,DATA

def send(webhook,title,rows):
    lines=[title+'（活動日期及場次以官方公告為準）']
    for e in rows[:15]:lines.append(f"• {e['title']}｜{e.get('date_text','')}｜{e.get('venue_name','')}")
    if len(rows)>15:lines.append(f'另有 {len(rows)-15} 筆，請至網站查詢。')
    content='\n'.join(lines)
    r=requests.post(webhook,json={'content':content[:1900],'allowed_mentions':{'parse':[]}},timeout=20);r.raise_for_status()
def main():
    p=argparse.ArgumentParser();p.add_argument('--previous',type=Path);p.add_argument('--daily',action='store_true');p.add_argument('--send',action='store_true');p.add_argument('--publish',action='store_true');a=p.parse_args();s=read(DATA/'snapshot.json')
    if a.publish:
        try:print('Supabase 快照已更新' if publish(s) else 'Supabase 未設定，使用 JSON')
        except Exception as e:print('Supabase 更新失敗，保留 JSON：',type(e).__name__)
    if not a.send:return
    if not s['report'].get('core_fresh'):print('核心資料為備援，跳過通知');return
    webhook=config('DISCORD_WEBHOOK_URL')
    if not webhook:print('未設定 Discord webhook');return
    today=datetime.now(timezone(timedelta(hours=8))).date().isoformat();ck={e['source_key'] for e in s['candidate_events']}
    active=[e for e in s['events'] if e['source_key'] not in ck and str(e.get('end_at') or '')[:10]>=today and e.get('official_url')]
    if a.previous and a.previous.exists():
        prev=read(a.previous);old={e['source_key'] for e in prev['events']};new=[e for e in active if e['source_key'] not in old]
        if new:send(webhook,'高雄新活動通知',new)
    if a.daily:
        def today_match(e):
            slots=s['sessions'].get(e['source_key'],[])
            if slots:return any(str(v.get('time','')).replace('/','-')[:10]<=today<=str(v.get('endTime') or v.get('time','')).replace('/','-')[:10] for v in slots)
            return str(e.get('start_at') or '9999')[:10]<=today
        rows=[e for e in active if today_match(e)]
        send(webhook,'今日活動整理（可能符合）',rows)
if __name__=='__main__':main()
