"""Cloud update with explicit opt-in; no secrets are logged or stored."""
import argparse, os, sys
from pathlib import Path
from refresh import DATA, read, atomic, validate, refresh
from integrations import config, read_remote, publish
import notify


def main():
    p=argparse.ArgumentParser()
    p.add_argument('--publish',action='store_true')
    p.add_argument('--send',action='store_true')
    p.add_argument('--daily',action='store_true')
    a=p.parse_args()
    if a.send and not a.publish:raise RuntimeError('Discord 須在雲端更新成功後才啟用')
    path=DATA/'snapshot.json'
    if a.publish:
        for key in ('SUPABASE_URL','SUPABASE_READ_KEY','SUPABASE_SERVICE_ROLE_KEY'):
            if not config(key):raise RuntimeError('缺少必要 Supabase 設定')
        if a.send and not config('DISCORD_WEBHOOK_URL'):raise RuntimeError('缺少 Discord 設定')
        previous=read_remote()
        if not previous:raise RuntimeError('雲端無初始快照，請先執行 setup_supabase.py')
        validate(previous);atomic(path,previous)
    else:
        previous=read(path);validate(previous)
    refresh()
    s=read(path);validate(s)
    if not s['report'].get('core_fresh'):raise RuntimeError('核心資料未完整更新，停止發布與通知')
    if not a.publish:
        print('唯讀雲端測試成功；未寫入 Supabase 或 Discord。');return
    if not publish(s) or read_remote()!=s:raise RuntimeError('Supabase 寫入或讀回驗證失敗')
    print('Supabase 更新及讀回成功：',len(s['events']),'筆活動；',sum(map(len,s['sessions'].values())),'筆場次')
    if a.send:
        import tempfile
        from unittest.mock import patch
        with tempfile.TemporaryDirectory() as folder:
            prev=Path(folder)/'previous.json';atomic(prev,previous)
            args=['notify.py','--send','--previous',str(prev)]+(['--daily'] if a.daily else [])
            with patch.object(sys,'argv',args):notify.main()
        print('Discord 通知程序完成（無新增時不發送新活動通知）')

if __name__=='__main__':
    try:main()
    except Exception as e:
        status=getattr(getattr(e,'response',None),'status_code',None)
        print('雲端流程失敗：',str(e) if isinstance(e,RuntimeError) else type(e).__name__, 'HTTP '+str(status) if status else '')
        sys.exit(1)
