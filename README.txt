高雄活動情報站｜Discord 今日／未來各30筆版

本版可直接取代先前 Discord 美化或完整展示修正包。前提：已安裝獨立每日通知排程（event-daily.yml），且活動更新排程不再觸發每日整理。

每日早晨同一批次分成今日活動（最多30筆，優先即將結束）與未來活動（最多30筆，優先開始日期最近）。未來活動定義為明天起尚未開始且日期有效的活動，不包括已開始的長期活動；今日仍使用原本日期及場次篩選。兩區皆排除新增待核對候選資料、缺官方連結資料。新發現活動即時通知獨立，每批也最多30筆，既有新增比對規則不變。先排序選取，再依主要分類分組；區內連續編號及自動分頁。超出上限會顯示實際符合數、展示數及未列出數，資料庫與網站不刪除任何資料。新活動通知超過30筆的未列出活動不會自動延後補送。

安裝：備份舊檔，將 ENABLE_SCHEDULE 暫改 false，確認舊工作已結束。將本包四個 Python 檔一起上傳至 GitHub main 根目錄（app.py 同層），亦可覆蓋本機專案同名檔案。保留 .streamlit/secrets.toml，不要上傳真實金鑰。無需修改排程、API Key、Supabase 或 Streamlit 設定。

本機唯讀預覽：python test_discord_layout.py
測試今日卡片：python test_discord_layout.py --kind daily --send
測試未來卡片：python test_discord_layout.py --kind future --send
測試兩區：python test_discord_layout.py --send
測試新增卡片：python test_discord_layout.py --kind new --send
測試以核心快照日期為準；新增版型使用未來活動模擬而非真正新增。測試不寫資料庫、不占每日名額，但 --send 會發 Discord 測試卡片。
GitHub Actions 的「高雄每日活動整理」手動 Run workflow 仍為唯讀預覽。測試通過後恢復 ENABLE_SCHEDULE=true，另外兩個 ENABLE 開關維持 true。

每日正式通知保留 09:00–09:59 時段、09:02 起備援觸發、同日一批防重、逐頁發送及 429 重試。若發送中斷、結果不明、超時或工作中斷，可能只收到部分頁面；不自動重送整批。GitHub 排程仍可能延遲或遺漏。

離線驗證：Python 語法、0/1/29/30/31/538 筆邊界測試、三種通知上限、連續編號、Discord Embed 長度限制、兩區不重複。2026/12/07 初始快照：今日23筆全列（4頁），未來253筆取30（3頁），合計53筆7頁。實際正式 Webhook 發送未驗證。
