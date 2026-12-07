# -*- coding: utf-8 -*-
import json
from pathlib import Path
from datetime import date,datetime,timedelta,timezone
from integrations import ask, read_remote, config
import streamlit as st
from query_search import retrieve
ROOT=Path(__file__).resolve().parent/'data'
@st.cache_data(ttl=300)
def load_snapshot():
    local=json.loads((ROOT/'snapshot.json').read_text(encoding='utf-8'))
    try:
        remote=read_remote()
        if isinstance(remote,dict) and all(k in remote for k in local) and remote['report'].get('refreshed_at','')>=local['report'].get('refreshed_at',''):return remote,'Supabase 快照'
    except Exception:return local,'本地 JSON 備援（資料庫連線失敗）'
    return local,'本地 JSON 快照'

def day(x):
    try:return date.fromisoformat(str(x)[:10].replace('/','-'))
    except (ValueError,TypeError):return None
CATS=['展覽','市集','動漫活動','品牌快閃活動','期間限定展售與主題活動','音樂表演','親子活動','其他活動']
st.set_page_config(page_title='高雄活動情報站',page_icon='📅',layout='wide')
st.title('高雄活動情報站')
snapshot,mode=load_snapshot(); report=snapshot['report']; events=snapshot['events']; sessions=snapshot['sessions']; schedules=snapshot['schedules']; candidates=snapshot['candidate_events']; pending=snapshot['pending']; ckeys={e['source_key'] for e in candidates}
st.caption(f"雲端部署版｜{mode}｜核心資料日期：{report.get('core_as_of',report['as_of'])}｜候選仍待核對")
if not report.get('core_fresh'):st.warning('目前使用既有核心快照；不代表即時資料。')
if st.button('重新讀取資料快照'):st.cache_data.clear();st.rerun()
with st.sidebar:
    st.header('查詢條件')
    ref=st.date_input('查詢基準日',datetime.now(timezone(timedelta(hours=8))).date())
    period=st.radio('活動時間',['尚未結束','指定日期','指定區間','全部（含歷史）'])
    a=b=ref
    if period=='指定區間':
        a=st.date_input('開始日期',ref);b=st.date_input('結束日期',ref+timedelta(days=6))
        if b<a:st.error('結束日期不可早於開始日期');st.stop()
    cats=st.multiselect('活動分類（含次要標籤）',CATS,placeholder='選擇活動分類',key='cats')
    keyword=st.text_input('關鍵字（名稱、地點、來源）')
    source=st.multiselect('資料來源',sorted({e['source_name'] for e in events}))
    include=st.checkbox('顯示新增待核對候選活動',value=True)
    size=st.selectbox('每頁筆數',[10,20,50],index=1)
    sort=st.selectbox('排序',['近期活動優先','開始日期（由早至晚）','活動名稱'])

def overlaps(x,y,a,b):return x is not None and y is not None and x<=b and y>=a

def match(e, ignore_category=False):
    sk=e['source_key']; x,y=day(e.get('start_at')),day(e.get('end_at'))
    if not include and sk in ckeys:return False
    if not ignore_category and cats and not set(cats).intersection([e.get('primary_category')]+e.get('secondary_tags',[])):return False
    if source and e['source_name'] not in source:return False
    if keyword and keyword.casefold() not in ' '.join(str(e.get(k,'')) for k in ['title','venue_name','description','source_name']).casefold():return False
    if period=='全部（含歷史）':return True
    if period=='尚未結束':return y is not None and y>=ref
    if not overlaps(x,y,a,b):return False
    ss=sessions.get(sk,[])
    if ss:return any(overlaps(day(s.get('time')),day(s.get('endTime')) or day(s.get('time')),a,b) for s in ss)
    # Without dated sessions, only show potential matches and explicitly label uncertainty.
    return True

st.subheader('八大活動分類')
cols=st.columns(4)
for i,c in enumerate(CATS):
    n=sum(1 for e in events if match(e,ignore_category=True) and c in [e.get('primary_category')]+e.get('secondary_tags',[]))
    cols[i%4].button(f'{c} · {n}',key='cat_'+c,use_container_width=True,on_click=lambda c=c:st.session_state.update(cats=[c]))
st.button('顯示全部分類',on_click=lambda:st.session_state.update(cats=[]))
filtered=[e for e in events if match(e)]
if sort=='活動名稱':filtered.sort(key=lambda e:e['title'])
elif sort=='開始日期（由早至晚）':filtered.sort(key=lambda e:(e.get('start_at') or '9999',e['title']))
else:filtered.sort(key=lambda e:(0 if day(e.get('start_at')) and day(e['start_at'])>=ref else 1,abs((day(e.get('start_at')) or ref)-ref).days,e['title']))
c1,c2,c3,c4=st.columns(4)
c1.metric('整合紀錄',len(events));c2.metric('符合查詢',len(filtered));c3.metric('原始場次',sum(map(len,sessions.values())));c4.metric('新增候選待核對',len(candidates))
tabs=st.tabs(['活動查詢','AI 智慧助理','待確認清單','資料來源與測試結果'])
with tabs[0]:
    st.info('指定日期：有場次的活動依實際場次篩選；只有日期區間的活動顯示為可能符合，須核對休館及官方時段。')
    total_pages=max(1,(len(filtered)+size-1)//size);page=st.number_input('頁碼',1,total_pages,1,key='page');start=(page-1)*size
    for e in filtered[start:start+size]:
        sk=e['source_key'];st.subheader(e['title']);st.caption('｜'.join([e['primary_category']]+e.get('secondary_tags',[])))
        if sk in ckeys:st.warning('新增候選｜尚待核對官方公告，不代表已確認舉辦')
        st.write('📅 '+e.get('date_text','日期待確認'));st.write('📍 '+(e.get('venue_name') or e.get('address') or '地點待確認'));st.write('🎫 '+(e.get('price_text') or '票價待確認'))
        if sessions.get(sk):
            slots=sessions[sk]
            if period in ('指定日期','指定區間'):slots=[s for s in slots if overlaps(day(s.get('time')),day(s.get('endTime')) or day(s.get('time')),a,b)]
            with st.expander(f'查看場次（{len(slots)} 筆）'):st.dataframe(slots,use_container_width=True)
        else:st.caption('未取得逐日場次，請以官方公告為準。')
        if sk in schedules:
            with st.expander('官方每週開放時段'):
                st.write(schedules[sk]['weekday_hours']);st.caption('國定假日：'+schedules[sk]['holiday_hours']+'｜'+schedules[sk]['note'])
        if e.get('official_url','').startswith(('https://','http://')):st.markdown('[官方活動公告]('+e['official_url']+')')
        st.caption('來源：'+e['source_name']+'｜最後取得：'+str(e.get('last_seen_at','待確認'))[:10]);st.divider()
    if not filtered:st.write('沒有符合條件的紀錄。')
with tabs[1]:
    st.caption('先搜尋完整快照，再由 Gemini 整理最多35筆相關活動。AI 使用查詢基準日與候選開關，不受其他側欄篩選限制；請勿輸入個人資料。')
    q=st.text_input('想查詢什麼活動？',placeholder='例如：這禮拜駁二有啥活動')
    if st.button('詢問 Gemini'):
        if not q.strip():st.info('請先輸入問題')
        else:
            pool=[e for e in events if include or e['source_key'] not in ckeys]
            found=retrieve(q,pool,sessions,schedules,ref)
            st.write(f"本機查詢日期：{found['start']} ～ {found['end']}；地點：{', '.join(found['places']) or '不限（未辨識地點）'}；分類：{', '.join(found['categories']) or '不限'}")
            st.write(f"共 {found['total']} 筆可能符合，提供前 {len(found['rows'])} 筆給 Gemini。")
            if not found['rows']:st.info('本機快照沒有符合已辨識條件的活動；不代表現場沒有活動。')
            else:
                with st.expander('查看本機查到的活動（不依賴 Gemini）'):
                    st.dataframe([{k:r.get(k) for k in ('title','date_text','venue_name','confidence_status','official_url')} for r in found['rows']],use_container_width=True)
                try:
                    with st.spinner('Gemini 整理中'):
                        st.write(ask(q,found['rows']))
                except Exception as exc:st.error(str(exc) if isinstance(exc,(ValueError,RuntimeError)) else 'Gemini 連線失敗，請檢查設定')
with tabs[2]:
    st.caption('尚未確認標題、日期或實際場次的公告；不列入一般查詢。')
    for r in pending:
        st.write(r.get('title') or r.get('title_hint') or r['url']);st.caption(r['source']+'｜'+r.get('reason','需核對')+'｜'+r['url'])
with tabs[3]:
    st.json(report);st.caption('更新狀態依最近一次快照，候選資料仍需核對。')
