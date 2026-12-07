# -*- coding: utf-8 -*-
"""One-time upload and readback; never sends Discord or saves secret keys."""
import os
from getpass import getpass
from pathlib import Path
import json
from urllib.parse import urlparse
from integrations import config, publish, read_remote
from refresh import validate

def main():
    url=config('SUPABASE_URL').strip()
    read_key=config('SUPABASE_READ_KEY').strip()
    if not url or not read_key:
        print('請先在 .streamlit/secrets.toml 設定 SUPABASE_URL 和 SUPABASE_READ_KEY。'); return 1
    u=urlparse(url)
    if u.scheme!='https' or not u.hostname or not u.hostname.endswith('.supabase.co') or u.username or u.password or u.path not in ('','/'):
        print('請確認 SUPABASE_URL 是 https://專案代號.supabase.co'); return 1
    if read_key.startswith('sb_secret_'):
        print('讀取金鑰不可使用 secret key。');return 1
    snapshot=json.loads((Path(__file__).resolve().parent/'data'/'snapshot.json').read_text(encoding='utf-8'))
    validate(snapshot)
    try:
        existing=read_remote()
        if existing:
            print('雲端已存在 current 快照。為避免覆蓋，本工具停止。'); return 1
        print('讀取權限測試成功，目前尚無快照。')
        print('將上傳公開活動資料快照：',len(snapshot['events']),'筆。')
        if input('確定上傳？輸入 YES：').strip()!='YES':return 0
        key=getpass('貼上 Supabase secret key 或舊版 service_role key（不顯示）：').strip()
        if not key or key.startswith('sb_publishable_'):print('請使用後端寫入金鑰。');return 1
        os.environ['SUPABASE_SERVICE_ROLE_KEY']=key
        try:
            if not publish(snapshot): print('未成功上傳');return 1
        finally:os.environ.pop('SUPABASE_SERVICE_ROLE_KEY',None)
        received=read_remote()
        if received!=snapshot:print('讀回資料不一致，請檢查。');return 1
        print('Supabase 寫入及讀回驗證成功！活動：',len(received['events']),'筆；場次：',sum(map(len,received['sessions'].values())),'筆。')
        return 0
    except Exception as e:
        status=getattr(getattr(e,'response',None),'status_code',None)
        print('Supabase 測試失敗：',type(e).__name__, 'HTTP '+str(status) if status is not None else '')
        return 1

if __name__=='__main__':raise SystemExit(main())
