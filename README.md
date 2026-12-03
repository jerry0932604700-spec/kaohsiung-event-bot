# 高雄活動情報站 v2（重製起始版）

## 本版包含
- Streamlit 活動列表與 8 大分類、38 區、日期、關鍵字、免費活動篩選。
- Supabase `events` 公開資料讀取。
- GitHub Actions 每小時兩次執行健康檢查，可手動執行。
- Discord Webhook 可選；目前通知的是健康檢查，不是新活動推播。

## 部署前重要提醒
本版不會刪除或重建既有 Supabase 資料表。網站以 `select=*` 讀取 `public.events`，再嘗試對應常見欄位名稱。若 RLS 未允許公開讀取，或 Data API 未暴露 `events`，需先調整資料庫權限。請勿將 Service Role/Secret key 放入前端。

## Windows 本機執行
1. 安裝 Python 3.11。
2. 在專案資料夾開啟命令提示字元。
3. `py -3.11 -m venv .venv`
4. `.venv\\Scripts\\activate`
5. `pip install -r requirements.txt`
6. 將 `.streamlit/secrets.toml.example` 複製成 `.streamlit/secrets.toml`，填入 Supabase Project URL 與 Publishable/anon key。
7. `streamlit run app.py`

## Streamlit Community Cloud
- Repository：原 GitHub repo
- Branch：先選測試分支
- Main file path：`app.py`
- Python：3.11
- Secrets：設定 `SUPABASE_URL`、`SUPABASE_KEY`

## GitHub Actions Secrets
Repository Settings → Secrets and variables → Actions，新增 `SUPABASE_URL`、`SUPABASE_KEY`，以及可選的 `DISCORD_WEBHOOK_URL`。

## 尚未完成的功能
本版是可啟動的重製起始版，不是全部功能最終版。活動來源 API 擷取與寫入、Gemini 自然語言助理、Discord 新活動通知與每日摘要、管理員審核、使用者收藏等，必須先核對既有 Supabase schema 與來源欄位後再逐項加入，避免錯誤寫入正式資料。
