高雄活動情報站｜雲端部署整合版（待 GitHub Actions 與 Streamlit Cloud 驗收）

本包包含已在使用者本機通過測試的整合程式、AI 查詢修正版、Supabase 新式金鑰修正與通知測試，以及新的雲端流程。初始快照為 2026-12-07 的 538 筆活動、994 場次、26 筆候選；雲端已上傳的快照不需重建。

1. 解壓到新資料夾，保留目前能正常執行的資料夾。不要複製任何真實 secrets.toml 到 GitHub；本包只含空白範本。已曝光的 Supabase secret key 必須撤銷，使用新 key。
2. GitHub 原專案先 Code > Download ZIP 備份，再 Actions > 舊通知 workflow > ... > Disable workflow。舊的執行中工作也要取消或確認已結束。不要刪除 Supabase 表、不要重跑 setup_supabase.py。
3. 將本包根目錄的 Python、requirements.txt、README.txt、SQL、.gitignore、data 及 .streamlit/secrets.toml.example 上傳至原 repo 根目錄；確認 .github/workflows/event-refresh.yml 存在（若瀏覽器無法上傳隱藏資料夾，使用 Add file > Create new file 並填完整路徑，貼入本包 YAML）。不要上傳 ZIP 本身、真實金鑰或本機備份。若舊 requirements 或 workflow 同名，覆蓋；舊排程保持停用。
4. Settings > Secrets and variables > Actions > Secrets：建立/更新 SUPABASE_URL、SUPABASE_READ_KEY（publishable）、SUPABASE_SERVICE_ROLE_KEY（新 secret）、DISCORD_WEBHOOK_URL。Variables：ENABLE_SUPABASE=true、ENABLE_DISCORD=false、ENABLE_SCHEDULE=false。若所有變數先設 false，手動測試只抓取與驗證，不發布。
5. Actions > 高雄活動雲端更新 > Run workflow。先驗證 Supabase 發布及 JSON 備份 commit 成功。工作流需允許 contents:write；若 git push 被分支保護拒絕，查看日誌，不要任意解除安全政策。確認成功後 ENABLE_DISCORD=true，再手動 Run workflow 勾 daily 測試。確認後 ENABLE_SCHEDULE=true。每小時 15、45 分更新，台灣時間09:00另執行每日整理。排程不保證準時。私人 repo 注意 Actions 用量與費用。
6. Streamlit Cloud 舊網站保持原 repo/branch/app.py。Secrets 只設定 GEMINI_API_KEY、GEMINI_MODEL、SUPABASE_URL、SUPABASE_READ_KEY，不設定後端寫入金鑰與 webhook。重新部署或 reboot，確認 Supabase 快照及 AI 查詢。前端 300 秒快取，需重跑或按重新讀取資料快照；非持續瀏覽器刷新。
7. 本機可用 python -m pip install -r requirements.txt、python -m streamlit run app.py、python refresh.py --check。原本本機 secrets.toml 保留在原資料夾，不用再次申請 key。測試通知 python test_new_notification.py --send（明確標示模擬）。
8. 雲端流程先讀 Supabase 前次快照、完整更新、驗證、發布並讀回，再依前次資料比對通知；核心更新失敗不發布。成功後提交公開 JSON 備份。Discord 與 DB 非交易式整合，若發布後通知或備份失敗，可能漏發，需查 Actions 日誌；非持久通知佇列。候選資料仍待核對，不推送 Discord。夢時代與個別週末市集日期仍有解析限制，並非全高雄活動完整清單。免費雲端有休眠、配額及排程延遲限制。
