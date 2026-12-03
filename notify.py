# -*- coding: utf-8 -*-
"""GitHub Actions 排程健康檢查；尚未執行活動來源擷取或新活動通知。"""
import os
import requests

def main():
    url = os.getenv("SUPABASE_URL", "").strip().rstrip("/")
    key = os.getenv("SUPABASE_KEY", "").strip()
    webhook = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if not url or not key:
        print("未設定 SUPABASE_URL / SUPABASE_KEY；略過資料庫檢查。")
        return 0
    r = requests.get(f"{url}/rest/v1/events", params={"select": "id", "limit": "1"},
        headers={"apikey": key, "Authorization": f"Bearer {key}"}, timeout=20)
    print(f"Supabase events health check: HTTP {r.status_code}")
    if not r.ok:
        print(r.text[:500])
        return 1
    if webhook:
        sent = requests.post(webhook, json={"content": "🔎 高雄活動情報站：Supabase 連線檢查正常。"}, timeout=15)
        print(f"Discord webhook: HTTP {sent.status_code}")
        sent.raise_for_status()
    else:
        print("未設定 DISCORD_WEBHOOK_URL，略過 Discord。")
    return 0

if __name__ == "__main__":
    raise SystemExit(main())
