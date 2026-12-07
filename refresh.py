"""Refresh into a single atomic snapshot. Never overwrite with partial core data."""
import argparse, json, os, subprocess, sys, tempfile
from pathlib import Path
from datetime import datetime, timezone, timedelta
from merge_v6 import merge, probe
from repair import repair, integrate
ROOT=Path(__file__).resolve().parent; DATA=ROOT/'data'; TZ=timezone(timedelta(hours=8))
def read(p):return json.loads(Path(p).read_text(encoding='utf-8'))
def atomic(p,v):
    tmp=p.with_suffix('.tmp');tmp.write_text(json.dumps(v,ensure_ascii=False,indent=2),encoding='utf-8');tmp.replace(p)
def initial():return {n:read(DATA/(n+'.json')) for n in ['events','sessions','candidate_events','pending','schedules','report']}
def validate(s):
    keys=[e['source_key'] for e in s['events']]; assert len(keys)==len(set(keys));assert set(s['sessions'])<=set(keys);assert set(e['source_key'] for e in s['candidate_events'])<=set(keys)
def refresh():
    now=datetime.now(TZ); today=now.date(); prev=read(DATA/'snapshot.json'); report={}; core_ok=False
    old_candidates={e['source_key'] for e in prev['candidate_events']}; base=[e for e in prev['events'] if e['source_key'] not in old_candidates]; sessions=prev['sessions'];extra=prev['candidate_events'];pending=prev['pending'];schedules=prev['schedules']; backup_date=prev['report'].get('core_as_of',prev['report']['as_of'])
    with tempfile.TemporaryDirectory() as tmp:
        tmp=Path(tmp)
        try:
            subprocess.run([sys.executable,str(ROOT/'source_core.py')],cwd=tmp,check=True,timeout=900)
            p=tmp/'output_source_test_v5';r=read(p/'report.json');report['core_sources']=r['sources'];report['core_details']=r['details']
            if not all(v['status']=='ok' for v in r['sources'].values()) or any('error' in d for d in r['details'].get('kcg_daily',[])):raise RuntimeError('部分政府來源未完整取得，保留前次核心快照')
            b,s,_=merge(read(p/'events.json'),read(p/'sessions.json'),today)
            if not b or len(b)<max(1,len(base)//3):raise RuntimeError('活動數異常下降，保留前次核心快照')
            base,sessions=b,s;core_ok=True;backup_date=str(today)
        except Exception as e:report['core_error']=str(e)[:500]
        try:
            p=tmp/'candidates';p.mkdir();probes=probe(p);report['candidate_sources']={k:{x:y for x,y in v.items() if x!='candidates'} for k,v in probes.items()}
            out=tmp/'extra';subprocess.run([sys.executable,str(ROOT/'source_v8.py'),'--input',str(p),'--output',str(out)],cwd=tmp,check=True,timeout=1500)
            rr=read(out/'report.json');report['candidate_probe']=rr
            new,pending_new,sc=repair(read(out/'detail_results.json'),today)
            # retain old candidates on missing parse; show last seen and keep unverified label
            by={e['source_key']:e for e in extra};by.update({e['source_key']:e for e in new});extra=list(by.values());pending=pending_new;schedules={**schedules,**sc}
        except Exception as e:report['candidate_error']=str(e)[:500]
    events,added,_=integrate(base,extra,today); keys={e['source_key'] for e in events};sessions={k:v for k,v in sessions.items() if k in keys};schedules={k:v for k,v in schedules.items() if k in keys}
    report.update(as_of=str(today),core_as_of=backup_date,refreshed_at=now.isoformat(),core_fresh=core_ok,total=len(events),added_candidates=len(added),original_sessions=sum(map(len,sessions.values())),note='商場及駁二候選仍待核對；未核對資料不通知。核心來源不完整時保留備援。')
    snap=dict(events=events,sessions=sessions,candidate_events=added,pending=pending,schedules=schedules,report=report);validate(snap);atomic(DATA/'snapshot.json',snap);print(json.dumps(report,ensure_ascii=False,indent=2))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--check',action='store_true');a=p.parse_args()
    if a.check:validate(read(DATA/'snapshot.json'));print('資料結構檢查通過')
    else:refresh()
