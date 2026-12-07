"""Test the existing notify.py new-event branch without modifying snapshots or Supabase."""
import argparse
import copy
import json
import sys
import tempfile
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch
import notify


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--send', action='store_true', help='Send one clearly labeled test message to Discord')
    args = parser.parse_args()
    snap = notify.read(notify.DATA / 'snapshot.json')
    if not snap['report'].get('core_fresh'):
        raise SystemExit('核心資料目前為備援，請先執行 python refresh.py。')
    today = datetime.now(timezone(timedelta(hours=8))).date().isoformat()
    candidate_keys = {e['source_key'] for e in snap['candidate_events']}
    eligible = [e for e in snap['events'] if e['source_key'] not in candidate_keys
                and str(e.get('end_at') or '')[:10] >= today and e.get('official_url')]
    if not eligible:
        raise SystemExit('沒有符合條件的活動，請先更新資料。')
    selected = eligible[0]
    previous = copy.deepcopy(snap)
    previous['events'] = [e for e in previous['events'] if e['source_key'] != selected['source_key']]
    previous['sessions'].pop(selected['source_key'], None)
    previous.get('schedules', {}).pop(selected['source_key'], None)
    original_send = notify.send
    original_config = notify.config
    calls = []
    def config(key):
        if key == 'DISCORD_WEBHOOK_URL' and not args.send:
            return 'offline-test'
        return original_config(key)
    def checked_send(webhook, title, rows):
        if calls or title != '高雄新活動通知' or [e['source_key'] for e in rows] != [selected['source_key']]:
            raise RuntimeError('新活動比對結果異常，已停止測試。')
        calls.append(selected['source_key'])
        print('新活動比對成功：1 筆')
        print('測試活動：' + selected['title'])
        if args.send:
            original_send(webhook, '【測試】高雄新活動通知（既有活動模擬，非實際新增）', rows)
            print('Discord 測試通知發送成功。')
        else:
            print('離線測試成功；未發送 Discord。')
    with tempfile.TemporaryDirectory() as folder:
        prev_path = Path(folder) / 'previous.json'
        prev_path.write_text(json.dumps(previous, ensure_ascii=False), encoding='utf-8')
        with patch.object(sys, 'argv', ['notify.py', '--send', '--previous', str(prev_path)]), \
             patch.object(notify, 'send', checked_send), patch.object(notify, 'config', config):
            notify.main()
    if len(calls) != 1:
        raise SystemExit('未觸發新活動通知；請確認 Webhook 設定及資料狀態。')
    print('正式快照及 Supabase 未修改。')

if __name__ == '__main__':
    try:
        main()
    except Exception as exc:
        # Avoid printing webhook URLs or credentials from HTTP exceptions.
        print('測試失敗：' + type(exc).__name__)
        sys.exit(1)
