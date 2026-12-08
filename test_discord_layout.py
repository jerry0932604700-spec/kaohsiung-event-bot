"""Explicit local test, never writes Supabase or uses the daily claim."""
import argparse,json
from pathlib import Path
from datetime import date
import requests
from integrations import config,read_remote
from daily_digest import select_rows,select_future
from discord_layout import build_payloads, send_pages, LIMITS

def main():
    p=argparse.ArgumentParser();p.add_argument('--send',action='store_true');p.add_argument('--kind',choices=['daily','future','new','both'],default='both');a=p.parse_args()
    s=read_remote() if config('SUPABASE_URL') and config('SUPABASE_READ_KEY') else None
    if not s: s=json.loads((Path(__file__).parent/'data'/'snapshot.json').read_text(encoding='utf-8'))
    today=date.fromisoformat(str(s['report']['core_as_of'])[:10]);payload=[]
    for kind in (['daily','future'] if a.kind=='both' else [a.kind]):
        rows=select_future(s,today) if kind in ('future','new') else select_rows(s,today)
        pages=build_payloads(rows,kind=kind,today=today,report=s['report'],test=True)
        payload+=pages
        print(f'{kind}：符合 {len(rows)} 筆；展示 {min(len(rows),LIMITS[kind])} 筆；{len(pages)} 頁')
    print('版型測試：共',len(payload),'頁；不寫入 Supabase、不占每日通知名額。')
    if not a.send: print(json.dumps(payload,ensure_ascii=False,indent=2));return
    webhook=config('DISCORD_WEBHOOK_URL')
    if not webhook:raise RuntimeError('未設定 Discord Webhook')
    send_pages(webhook,payload)
    print('Discord 版型測試通知發送成功。')

if __name__=='__main__':
    try:main()
    except Exception as e:
        print('測試失敗：',str(e) if isinstance(e,RuntimeError) else type(e).__name__)
        raise SystemExit(1)
