# 大盤利多利空反應追蹤（金融市場策略雷達）

六市場（S&P 500、Nasdaq、SOX、台灣加權、櫃買、BTC/USDT）利多/利空反應標籤、反應衰減面板、歷史查詢與訊號回測。GitHub Actions 每日台北約 09:37 與 14:37 抓資料更新 data.json，GitHub Pages 自動發布，無需手動同步。

- fetch.py：抓六市場日線（Yahoo Finance、證交所 FMTQIK、櫃買中心 st41/OpenAPI、Binance）產生 data.json
- index.html：瀏覽器端計算標籤、衰減、查詢、回測

盤後資料，非即時行情，不構成投資建議。
