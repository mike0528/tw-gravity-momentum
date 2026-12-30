# TRADING_CALENDAR_NOTES｜台股交易日曆與缺日查證（2026-10-23／10-26／12-25）

- 專案：`tw-gravity-momentum`
- 任務：`TASK-20261227-011`（type C；核准 SPEC `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-011/02_SPEC.md` §3.1～§3.3）
- 查證日期：**2026-12-27（台北時間 19:16～19:20）**
- 查證者：Executor（唯讀 HTTP 查詢官方端點、唯讀 `yfinance` 查詢、canonical DB 以 `mode=ro&immutable=1` 唯讀查詢；**未寫入任何 DB／ledger、未改程式或資料**）
- 證據：`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-011/evidence/`（原始回應 JSON／PDF、查詢腳本、`CALENDAR_REPORT.md`、`TEST_REPORT.md`）
- 相關：`docs/P2_DATA_SOURCES.md` §7、`docs/DATA_DICTIONARY.md` §2／§11／§12／§13

> 本文件只記錄**實際查證到**的官方資料與唯讀實測。區分「已證實（官方來源／DB 實查）」「推測」「UNKNOWN」；無法核實者一律標 **UNKNOWN**，不把推測寫成已證實。

## 1. 結論摘要

| 日期 | 星期 | 集中市場（TWSE） | 櫃買市場（TPEx） | 主要依據 | 判定層級 |
| --- | :---: | --- | --- | --- | --- |
| **2026-10-23** | 五 | **休市（非年度預定假日；颱風「薔琵」來襲，臺北市政府宣布全體公教機關停止上班 → 集中交易市場全日休市）** | 無交易資料（TPEx 官方個股月檔無該日列；TPEx 休市公告原文未取得 → 該市場公告層級 **UNKNOWN**） | TWSE 官方新聞稿（2026-10-22，標題「臺灣證券交易所集中交易市場115年10月23日休市一天」）；TWSE `MFI94U`／`FMTQIK`／`STOCK_DAY` 2026-10 月檔無 10-23 列；TPEx `tradingStock` 6488 2026-10 月檔無 10-23 列 | **已證實（官方來源）** |
| **2026-10-26** | 一 | **休市（臺灣光復暨金門古寧頭大捷紀念日 10-25 逢星期日，10-26 補假）** | 無交易資料（TPEx 官方個股月檔無該日列） | TWSE 官方「115 年市場開休市日期」日曆列 2026-10-26 補假；TWSE `MFI94U`／`FMTQIK`／`STOCK_DAY` 2026-10 月檔無 10-26 列；TPEx `tradingStock` 6488 無 10-26 列 | **已證實（官方來源）** |
| **2026-12-25** | 五 | **休市（行憲紀念日，依規定放假 1 日）** | 無交易資料（TPEx 官方個股月檔無該日列） | TWSE 官方「115 年市場開休市日期」日曆列 2026-12-25；TWSE `MFI94U`／`STOCK_DAY` 2026-12 月檔最後資料日為 12-24；TPEx `tradingStock` 6488 2026-12 月檔最後資料日為 12-24 | **已證實（官方來源）** |

- 三天**皆不是交易日**（集中市場官方依據完整）。
- `2026-10-23` **不是**年度開休市日曆上的預定假日，而是**臨時休市**（颱風）；年度日曆查不到 10-23 屬正常，需以官方新聞稿或當月官方月檔日期判定。
- `daily_prices` 的 `2026-10-23` 列（285 列）**不是真實交易列**：全部 `volume = 0`、`turnover_twd = 0`、`open = high = low = close`（等於前一交易日 10-22 收盤）；與 Yahoo 對 10-23 回傳的零成交量平坦列一致（見 §4、§5）。
- `daily_prices` 的 `2026-10-26` 缺列與官方休市一致；`daily_prices` 亦無 `2026-12-25`（最新至 `2026-12-24`，與官方一致）。
- 其他發現：`daily_prices` 在官方交易日 **`2025-08-01`** 完全沒有列（官方 `MFI94U` 與 `STOCK_DAY` 當日有交易；`daily_chips` 當日有 270 列）→ 舊 `daily_prices` 除「多一個非交易日列」外，亦「少一個官方交易日列」（原因 **UNKNOWN**，見 §7）。

## 2. 官方依據（URL、查詢時間、HTTP 狀態、原文摘錄）

所有請求為 2026-12-27（+08:00）小量唯讀 GET；原始回應存於任務 `evidence/`（檔名見下表）。TWSE 端點請求間隔 ≥ 1.2 秒；無登入、無付費、未使用 FinMind token、未讀 `.env`。

### 2.1 TWSE 官方「115 年市場開休市日期」

- URL：`https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?response=json&date=20260101`
  - 查詢時間：`2026-12-27T19:17:06+08:00`（實際寫檔 `19:17:11+08:00`）；HTTP **200**；`stat: ok`、`queryYear: 2026`、`total: 27`、`title: 115 年市場開休市日期`；存檔 `twse_holiday_2026.json`。
  - 註：不帶 `date` 或帶 `queryYear=2026` 時端點回傳下一年度（2027，29 筆）；以 `date=20260101` 才取得 2026 年度（實測）。
- 原文摘錄（與本次查證相關的三列，其餘略）：

  ```json
  ["2026-10-25", "臺灣光復暨金門古寧頭大捷紀念日", "依規定放假1日。"]
  ["2026-10-26", "臺灣光復暨金門古寧頭大捷紀念日", "臺灣光復暨金門古寧頭大捷紀念日為10月25日適逢星期日，於10月26日（星期一）補假。"]
  ["2026-12-25", "行憲紀念日", "依規定放假1日。"]
  ```

- 解讀：**10-26（補假）與 12-25（行憲紀念日）為年度預定休市日**；**10-23 不在日曆中**（年度日曆不含臨時休市）。
- 其他查證：`https://openapi.twse.com.tw/v1/holidaySchedule/holidaySchedule`（2026-12-27T19:17:46+08:00，HTTP 200，4,538 bytes，存檔 `twse_openapi_holidaySchedule.json`）只列 2027 年（29 筆），不含 2026；年度日曆以上列 `date=20260101` 回應為準。

### 2.2 TWSE 官方新聞稿：2026-10-23 休市（颱風）

- 新聞列表：`https://openapi.twse.com.tw/v1/news/newsList`（2026-12-27T19:17:43+08:00，HTTP 200，200,105 bytes，844 筆，日期範圍 `1150102`～`1151224`；存檔 `twse_openapi_news_newsList.json`）
  - 命中（原文）：`{'Date': '1151022', 'Title': '臺灣證券交易所集中交易市場115年10月23日休市一天', 'Url': 'https://www.twse.com.tw/zh/about/news/news/content.html?8a8216d6a0fa351b01a1638507a10203'}`（列表日期 2026-10-22）。
- 新聞詳情 JSON：`https://www.twse.com.tw/rwd/zh/news/newsDetail?response=json&id=8a8216d6a0fa351b01a1638507a10203`（2026-12-27T19:18:10+08:00，HTTP 200；存檔 `twse_news_20261023_closure_detail.json`）
  - 原文：`{"stat":"ok","date":"202610222010", ... "title":"臺灣證券交易所集中交易市場115年10月23日休市一天", ... "pdf":"/news/news/tsecnews/8a8216d6a0fa351b01a1638507940202.pdf" ...}`（`date` 欄位 `202610222010`＝2026-10-22 20:10）。
- 新聞稿 PDF：`https://www.twse.com.tw/staticFiles/news/news/tsecnews/8a8216d6a0fa351b01a1638507940202.pdf`（2026-12-27T19:18:11+08:00，HTTP 200，113,085 bytes，1 頁；存檔 `twse_news_20261023_closure.pdf`；文字擷取 `twse_news_20261023_closure_text.txt`）
  - **原文摘錄**：

    ```text
    中華民國 115 年 10 月 22 日
    交易部
    臺灣證券交易所集中交易市場115年10月23日休市一天
    臺灣證券交易所表示，由於薔琵颱風來襲，臺北市政府宣布全體公教機關停止上班，115 年
    10 月 23 日集中交易市場全日休市，當日應屆交割款券順延辦理。
    ```

- 註：新聞列表另有一筆 `1150709`「臺灣證券交易所集中交易市場115年7月10日休市一天」（同屬臨時休市類型），不在本任務查證範圍，僅佐證年度日曆不含臨時休市。

### 2.3 TWSE 官方月檔日期（`MFI94U` 報酬指數、`FMTQIK` 市場成交資訊、`STOCK_DAY` 2330）

| 端點（實際 URL） | 查詢時間（+08:00） | HTTP | 存檔 | 該月日期列（關鍵） |
| --- | --- | :---: | --- | --- |
| `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=20261001` | 19:17:18 | 200 | `twse_mfi94u_202610.json` | 19 列：10-01～10-22、**10-27**～10-30；**無 10-23、無 10-26**（`115/10/22` 之後直接 `115/10/27`） |
| `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=20261201` | 19:17:19 | 200 | `twse_mfi94u_202612.json` | 18 列：12-01～**12-24**；**無 12-25** |
| `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=20261001&stockNo=2330` | 19:17:20 | 200 | `twse_stock_day_2330_202610.json` | 19 列：10-01～10-22、**10-27**～10-30；**無 10-23、無 10-26** |
| `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=20261201&stockNo=2330` | 19:17:22 | 200 | `twse_stock_day_2330_202612.json` | 18 列：12-01～**12-24**；**無 12-25** |
| `https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json&date=20261001` | 19:17:23 | 200 | `twse_fmtqik_202610.json` | 19 列（10-01～10-22、10-27～10-30）；**無 10-23、無 10-26** |
| `https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json&date=20261201` | 19:17:24 | 200 | `twse_fmtqik_202612.json` | 18 列（12-01～12-24）；**無 12-25** |

- `MFI94U` 為「發行量加權股價報酬指數」官方月檔（`docs/P2_DATA_SOURCES.md` §1）；`FMTQIK` 為「市場成交資訊」官方月檔；`STOCK_DAY` 為個股各日成交資訊官方月檔。
- 原文摘錄（`twse_mfi94u_202610.json` 前後列）：

  ```json
  ["115/10/22", "106,465.02"],
  ["115/10/27", "106,591.78"],
  ```

- 官方月檔列出的日期＝集中市場實際交易日（`MFI94U` 與 `FMTQIK` 皆為 10 月 19 個交易日、12 月至 24 日 18 個交易日）。

### 2.4 TPEx 官方個股月檔（`tradingStock` 6488 環球晶）

| 端點（實際 URL） | 查詢時間（+08:00） | HTTP | 存檔 | 該月日期列（關鍵） |
| --- | --- | :---: | --- | --- |
| `https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6488&date=2026/10/01&response=json` | 19:18:20 | 200 | `tpex_tradingStock_6488_202610.json` | 19 列：10-01～10-22、**10-27**～10-30；**無 10-23、無 10-26** |
| `https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6488&date=2026/12/01&response=json` | 19:18:21 | 200 | `tpex_tradingStock_6488_202612.json` | 18 列：12-01～**12-24**；**無 12-25** |

- 原文摘錄（`tpex_tradingStock_6488_202610.json`）：`["115/10/22", "10,521", "8,963,825", ...]` 之後直接 `["115/10/27", "11,991", "9,847,673", ...]`。
- TPEx 休市公告／開休市日曆：嘗試 `tpex.org.tw` 多個路徑皆回 302 且未取得可用日曆（`/www/zh-tw/announcement/list`、`/www/zh-tw/holidaySchedule/holidaySchedule` 等），TPEx 新聞稿列表（`https://www.tpex.org.tw/www/zh-tw/news/list?response=json&startDate=2026/10/01&endDate=2026/10/31`，19:18:47，HTTP 200，存檔 `tpex_news_202610.json`；12 月版 `tpex_news_202612.json`，19:18:48）僅回最新 10 筆、未見休市公告 → **TPEx 休市公告原文 UNKNOWN**。櫃買市場該三日「無交易資料」以官方個股月檔日期為證（已證實）；其休市原因是否與集中市場同（臺北市政府停止上班、補假、行憲紀念日）屬**推測**（未取得 TPEx 公告原文）。

### 2.5 其他查證（2025-08-01 官方交易日；供 §7 對照）

| 端點（實際 URL） | 查詢時間（+08:00） | HTTP | 存檔 | 關鍵內容 |
| --- | --- | :---: | --- | --- |
| `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=20250801` | 19:19:46 | 200 | `twse_mfi94u_202508.json` | `["114/08/01", "52,997.73"]`（2025-08-01 為官方交易日） |
| `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=20250801&stockNo=2330` | 19:19:52 | 200 | `twse_stock_day_2330_202508.json` | `["114/08/01", "45,352,225", "51,714,816,380", "1,145.00", "1,150.00", "1,130.00", "1,140.00", "-20.00", "76,135", ""]`（2330 當日有交易） |
| `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=20250701` | 19:19:45 | 200 | `twse_mfi94u_202507.json` | 2025-07 月檔（最後 7/31），供前後對照 |
| `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=20250701&stockNo=2330` | 19:19:47 | 200 | `twse_stock_day_2330_202507.json` | 2025-07 月檔（最後 7/31） |

## 3. 唯讀 Yahoo（`yfinance`）查詢

- 腳本：`evidence/yahoo_readonly_query.py`（`yfinance` 1.8.0，`Ticker.history(auto_adjust=False, actions=True)`；與 `TASK-20261226-007` 回補相同的套件版本）；查詢時間 `2026-12-27T19:19:11+08:00`；存檔 `yahoo_readonly_202610_202612.json`。唯讀，未寫 DB。
- 視窗 `2026-10-14`～`2026-11-01`（4 檔：`2330.TW`、`2317.TW`、`2881.TW`、`6488.TWO`，皆 12 列）：

  | 日期 | 2330.TW O/H/L/C（Adj） | Volume | 備註 |
  | --- | --- | --- | --- |
  | 2026-10-22 | 2435 / 2435 / 2385 / 2385（Adj 2377.125） | 22,930,116 | 真實交易列 |
  | **2026-10-23** | **2385 / 2385 / 2385 / 2385（Adj 2377.125）** | **0** | **平坦零成交量列（非真實交易）** |
  | 2026-10-27 | 2380 / 2405 / 2380 / 2400（Adj 2392.0754…） | 33,964,182 | 真實交易列 |
  | 2026-10-26 | —（無列） | — | 無 10-26 列 |

  - `2317.TW` 10-23：O=H=L=C=245.0、Volume=0；`2881.TW` 10-23：O=H=L=C=158.5、Volume=0；`6488.TWO` 10-23：O=H=L=C=826.0、Volume=0（皆等於前一交易日 10-22 收盤）。4 檔在 10-26 皆無列。
- 視窗 `2026-12-18`～`2026-12-31`（4 檔，皆 5 列）：最後一列為 **2026-12-24**，**無 2026-12-25 列**（下一列 12-28 尚未產生，查詢日 12-27 為週日）。
- 判定：**已證實** Yahoo 對 2026-10-23 回傳「O=H=L=C=前日收盤、Volume=0」的列、對 10-26 與 12-25 無列。此 10-23 列**不是真實交易**（成交量 0、價格無變動；與官方休市一致）。Yahoo 為何對 10-23 補列而對 10-26／12-25 不補列 → **UNKNOWN**（推測為 Yahoo 資料供應商端的佔位／補值行為，無法核實）。

## 4. canonical DB 唯讀盤點（`mode=ro&immutable=1`）

- 查詢時間：2026-12-27 19:16～19:20（+08:00）；DB：`projects/tw-gravity-momentum/data/tw_gm.sqlite`（`PRAGMA integrity_check` = `ok`）。
- 查詢腳本與原始輸出：`evidence/db_queries.py`／`db_queries_2.py`／`db_queries_3.py`／`db_queries_4.py`、`db_readonly_queries_batch1.json`～`batch4.json`。
- 查詢前後 `data/tw_gm.sqlite` sha256 皆為 `0a89d8f181811b62d3e1b1694b728af23029d014767a04322ca99d45a7d59996`（64,520,192 bytes）；`data/` 僅 `tw_gm.sqlite`、無 sidecar；canonical `git status --porcelain` 空。
- **註（2026-12-28 補記）**：上述 sha256 與筆數為 2026-12-27 19:16～19:20 查詢當時之狀態（`forward_ledger` 692 筆）。2026-12-28 12:21 Lead 依 `TASK-20261227-010` 排程補記 1 筆 `missed`（`2026-12-28`，見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/daily/2026-12-28.md`）後，canonical DB 為 `forward_ledger` 693 筆（690 `decision`＋3 `missed`）、sha256 `a85966be1ac9ea2e605a36a3f6dbd69198f6d1d5bb91c82b1ea7176a2c7ea0b8`；`daily_prices`（270,280 列、973 日、`2022-12-15`～`2026-12-24`）與 `benchmark_series`（5,902 列、`2003-01-02`～`2026-12-24`）不變。該變更非本任務所為；本文件 §4 的日期／列數查詢結果仍成立。
- **註（2026-12-30 補記）**：`daily_prices` 已於 2026-12-30 08:15 盤前同步至 `2026-12-29`（270,780 列；最新 `2026-12-29`；`daily_chips` 257,742）；`2026-10-23` 非交易日列（285 列）與缺 `2025-08-01` 仍**未修正**（本文件查證結論不變；`daily_prices` 仍非官方交易日曆）。現況另見 `docs/P1_OBSERVATION.md` §2、`docs/DATA_DICTIONARY.md` §2。

### 4.1 `daily_prices`（`2026-10-19`～`2026-10-28`）

| trade_date | 列數 | 備註 |
| --- | ---: | --- |
| 2026-10-19 | 285 | |
| 2026-10-20 | 285 | |
| 2026-10-21 | 285 | |
| 2026-10-22 | 285 | |
| **2026-10-23** | **285** | **全部 `volume = 0`、`turnover_twd = 0`、`open = high = low = close`（285/285）；`close` 全部等於 10-22 同檔收盤（285/285）；`pe_ratio` 非空 0 列** |
| 2026-10-26 | **0** | 無列（官方休市） |
| 2026-10-27 | 285 | |
| 2026-10-28 | 285 | |

- 10-23 是 `daily_prices` 全表（973 個日期、270,280 列、`2022-12-15`～`2026-12-24`）中**唯一**「當日全部列 `volume = 0`」的日期；`daily_prices` 無週末日期。
- 範例（`daily_prices`）：`2330` 10-22 `O 2426.9599 / H 2426.9599 / L 2377.125 / C 2377.125 / V 22,930,116`；10-23 `O=H=L=C=2377.125 / V 0 / turnover 0`；10-27 `C 2392.0754 / V 33,964,182`。與 Yahoo 同日 `Adj Close`（10-22 `2377.125`、10-23 `2377.125`、10-27 `2392.0754…`）及 OHLC 比例換算一致。
- `2026-12-21`～`2026-12-24`：12-21 277 列、12-22 250 列、12-23 250 列、12-24 250 列（12-23、12-24 為 `TASK-20261227-010` 合併後同步寫入）；無 12-25 列。

### 4.2 `benchmark_series`（`TAIEX_TOTAL_RETURN`，TWSE `MFI94U`）

- 10-19～10-28：`10-19、10-20、10-21、10-22、10-27、10-28`（**無 10-23、無 10-26**；值與 §2.3 官方 `MFI94U` 2026-10 月檔逐日一致）。
- 12-21～12-25：`12-21（91,527.63）、12-22（89,551.66）、12-23（86,319.12）、12-24（88,099.85）`；**無 12-25**（與官方月檔一致）。
- 全序列 5,902 列、`2003-01-02`～`2026-12-24`；2026-10 共 19 列、2026-12 共 18 列。
- 與 `daily_prices` 全期（`2022-12-15`～`2026-12-24`）日期集合差異：
  - `daily_prices` 有、`benchmark_series` 無：**僅 `2026-10-23`（285 列）**。
  - `benchmark_series` 有、`daily_prices` 無：**僅 `2025-08-01`**。

### 4.3 `price_observations`（試點 3 檔）

- `raw`／`twse`：59 個日期（`2026-09-24`～`2026-12-22`），**無 2026-10-23**（與 TWSE 官方月檔一致）；`adjusted`／`yahoo`：60 個日期（含 `2026-10-23`，12 列＝3 檔 × 4 欄）。
- `2026-10-23`：只有 `adjusted`／`yahoo` 12 列（close 值 2330 `2377.125`、2317 `245.0`、2881 `158.5`，皆為 Yahoo 零成交量平坦列）；`raw` 0 列。`2026-10-26`：0 列。
- `raw` 缺、`adjusted` 有的日期：僅 `2026-10-23`（即 `TASK-20261226-007` 的 `missing_dates: ["2026-10-23"]`）。

### 4.4 其他表

- `daily_chips` 10-19～10-28：有 10-19～10-22、10-27、10-28（各 274～275 列）；**無 10-23、無 10-26**（與休市一致）。
- `universe_stocks`：315 列、核心池 250 檔（10 月 `daily_prices` 每日 285 列＝當時 universe 較大，非本任務範圍）。

## 5. 已證實／推測／UNKNOWN 區分

| 項目 | 判定 | 依據 |
| --- | --- | --- |
| 2026-10-23 集中市場休市，原因：薔琵颱風、臺北市政府宣布停止上班 | **已證實（官方）** | TWSE 新聞稿 2026-10-22（§2.2） |
| 2026-10-26 集中市場休市（光復節補假） | **已證實（官方）** | TWSE 開休市日曆（§2.1） |
| 2026-12-25 集中市場休市（行憲紀念日） | **已證實（官方）** | TWSE 開休市日曆（§2.1） |
| 三天集中市場無交易（月檔無該日列） | **已證實（官方）** | `MFI94U`／`FMTQIK`／`STOCK_DAY`（§2.3） |
| 三天櫃買市場無交易資料 | **已證實（官方個股月檔）** | TPEx `tradingStock` 6488（§2.4） |
| 櫃買市場休市公告原文與原因 | **UNKNOWN／推測** | TPEx 日曆與公告未取得；僅推測與集中市場同因 |
| Yahoo 10-23 有列（平坦、量 0）、10-26／12-25 無列 | **已證實（實測）** | `yfinance` 查詢（§3） |
| Yahoo 為何 10-23 補列而 10-26 不補列 | **UNKNOWN** | 無官方說明；不可推測為事實 |
| `daily_prices` 10-23 列為非真實交易列（量 0、OHLC 全等） | **已證實（DB 實查）** | §4.1 |
| `daily_prices` 10-23 列來自 yfinance `auto_adjust=True`（而非 TWSE/TPEx 快照） | **已證實（數值比對）＋機制推論** | 2330 等 3 檔 10-22／10-23／10-27 的 OHLC 與 Yahoo `Adj Close` 及比例換算一致；`turnover_twd = volume × adj_close` 符合 `_extract_ohlcv` 公式；官方快照無 10-23 資料（§2.3） |
| `daily_prices` 10-26 缺列之機制 | **推測（來源皆無資料為已證實）** | Yahoo 與官方月檔皆無 10-26（已證實）；當時同步執行紀錄不存在，無法直接驗證舊管線寫入過程 |
| `daily_prices` 缺 2025-08-01（官方交易日） | **已證實（DB 與官方對照）；原因 UNKNOWN** | §4.2、§7 |
| `daily_prices` 有 10-23、無 10-26 與「舊口徑混寫」的關聯 | **推測（有程式碼與數值依據）** | §6 |

## 6. `daily_prices` 舊口徑如何造成 10-23 有列、10-26 缺列（機制說明）

以下區分「已證實」與「推測」；本任務**不修改**任何程式或資料。

1. **舊管線有兩個寫入來源**（已證實，讀 `src/tw_gm/data/pipeline.py`、`src/tw_gm/data/us_macro.py`）：
   - **TWSE／TPEx 當日快照**：`DataPipeline.sync_all()` 呼叫 `TwseTpexClient.fetch_twse_daily_all()`（OpenAPI `exchangeReport/STOCK_DAY_ALL`）與 `fetch_tpex_daily_all()`（`tpex_mainboard_daily_close_quotes`），只寫**最新交易日**快照到 `daily_prices`（含 `pe_ratio`／`pb_ratio`／`dividend_yield` 等實際欄位）。休市日官方端點不會回傳該日資料（只會有前一交易日或無資料）→ 不會產生 10-23／10-26 列。
   - **yfinance 歷史批次**：`UsMacroClient.fetch_tw_stock_history_yf()` 以 `yf.download(..., auto_adjust=True, group_by="ticker")` 抓 `.TW`／`.TWO`，`_extract_ohlcv()` 取 `Close`（`auto_adjust=True` → 已還原價）、`turnover_twd = volume × close`、`pe_ratio/pb_ratio/dividend_yield = None`，寫入 `daily_prices`。
2. **10-23 有列（285 列）**：`daily_prices` 10-23 的 285 列全部 `volume=0`、`turnover_twd=0`、`open=high=low=close`（＝10-22 收盤），符合 Yahoo 對 10-23 回傳的平坦零成交量列（§3）；且 `2330` 的 10-22／10-23／10-27 OHLC 與 Yahoo `Adj Close` 比例換算一致、`turnover_twd = volume × adj_close` 與 `_extract_ohlcv` 公式一致（已證實，§4.1）。→ **推論（推測）**：yfinance `auto_adjust=True` 的 10-23 平坦列被 `_extract_ohlcv` 寫入 `daily_prices`（`close > 0` 故未被略過），造成非交易日有列。
3. **10-26 缺列**：Yahoo 無 10-26 列（已證實，§3）、TWSE／TPEx 官方無 10-26 資料（已證實，§2.3～§2.4）→ 舊管線在 10-26 沒有任何來源可寫入（**推測**：當時同步執行未留下紀錄，無法直接驗證；但來源皆無資料為已證實）。
4. **為何 Yahoo 有 10-23 卻無 10-26**：**UNKNOWN**（無法核實 Yahoo 資料供應商行為）。
5. **總結**：`daily_prices` 的日期集合＝「TWSE／TPEx 最新快照日」∪「Yahoo 回傳日」，**不是**官方交易日曆；因此同時出現「非交易日有列（10-23）」與「官方交易日缺列（2025-08-01）」兩種偏差。`daily_prices` 不得作為 P2-C 的唯一交易日曆來源。

## 7. 其他發現（範圍外但直接相關；本任務不修改）

- **`2025-08-01`（五）官方交易日但 `daily_prices` 完全缺列**：TWSE `MFI94U` 2025-08-01 = 52,997.73（`twse_mfi94u_202508.json`）、`STOCK_DAY` 2330 2025-08-01 有交易（45,352,225 股，`twse_stock_day_2330_202508.json`）；canonical `benchmark_series` 有該日、`daily_chips` 當日 270 列、`daily_prices` 0 列（前一日 07-31、後一日 08-04 各有 280 列）。原因 **UNKNOWN**（無當時執行紀錄）。屬舊 `daily_prices` 的已知缺口，建議 P2-C 一併處理（§8）。
- `daily_prices` 2026-10-23 是全表唯一「當日全部列 `volume = 0`」的日期；無週末日期。
- `docs/P2_DATA_SOURCES.md` §1.2 六個月抽樣（`200301` 19 列、`200501` 21 列、`201201` 15 列、`202212` 22 列、`202611` 21 列、`202612` 18 列；端點值 2003-01-02 4,524.92、2003-01-28 5,015.69、2026-12-01 96,064.46、2026-12-24 88,099.85 等）以 canonical `benchmark_series` 逐項核對**全部一致**，無需更正；新增 2026-10 月 19 列（無 10-23、無 10-26）。
- `TASK-20261226-007` `missing_dates: ["2026-10-23"]` 的成因已釐清：007 以 `daily_prices` distinct `trade_date` 回推 60 個交易日作 lookback，而 `daily_prices` 含 10-23（非交易日），故 10-23 被納入期望日曆、但 TWSE raw 無該日資料而被列為 missing。**10-23 不應視為 TWSE 資料缺漏**；它本來就不是交易日。

## 8. 對 P2-C 全量回補的建議（本任務不執行）

1. **交易日曆權威來源（建議）**：
   - **首選：`benchmark_series` 的 `TAIEX_TOTAL_RETURN`（TWSE `MFI94U` 官方報酬指數）日期集合**，作為集中市場交易日曆。理由：已是本專案既有的官方資料（`2003-01-02` 起、5,902 日、全歷史已回補）、可重現、與 benchmark 對齊；且實測能反映**臨時休市**（2026-10-23 不在年度日曆，但 `MFI94U` 月檔無該日）。限制：只代表 TWSE 集中市場（櫃買歷史日曆未獨立核實，**UNKNOWN**；本次 2026-10/12 抽樣 TPEx 與 TWSE 同日）；MFI94U 自 2003-01 起（P2-C 需求 2012 起，足夠）；官方修訂政策與每日上線時間 **UNKNOWN**。
   - **輔助／交叉核對**：TWSE 年度「市場開休市日期」日曆（預定假日；**不含**臨時休市，不可單獨使用）＋ TWSE 官方新聞稿（臨時休市）；TPEx `tradingStock` 月檔實際日期（櫃買個股覆蓋檢查）。
   - **不採用**：`daily_prices` distinct `trade_date`（含 2026-10-23 非交易日、缺 2025-08-01）；Yahoo 日期（含 10-23 平坦零成交量列）。
2. **`missing_dates` 計算依據（建議）**：`missing_dates = 官方交易日集合（建議 `benchmark_series` `TAIEX_TOTAL_RETURN`，限請求期間）− 該檔該來源實際有資料的日期`。非官方交易日（10-23、10-26、12-25）**不列入** `missing_dates`；官方交易日無資料才列（例如 `daily_prices` 的 2025-08-01、或個股停牌日需另行區分）。007 的 `["2026-10-23"]` 屬日曆 proxy 造成的偽缺日，P2-C 應改以官方日曆判定。
3. **`daily_prices` 非官方交易日列與缺列的後續處理（建議，另案）**：
   - `daily_prices` 2026-10-23（285 列，`volume=0`、OHLC 全等）：**標記／隔離，不直接刪除**；例如在 coverage／下游讀取以官方日曆排除，或另案以 type C/D 任務加註 quality flag／遷移（需 Owner 核准 SPEC）。在未處理前，任何以 `daily_prices` 日期作日曆的計算（含 P1 審計的 `calendar_source=daily_prices` proxy、lookback 交易日）都可能把 10-23 計入；目前 P1 ledger 自 2026-12-22 起，未受影響。
   - `daily_prices` 缺 2025-08-01：另案以官方來源（TWSE `STOCK_DAY`）補入 `price_observations`（raw），或至少記錄為已知缺口。
   - 讀取者切換（P2-C）時，價格對齊、報酬計算與 coverage 一律以官方交易日曆對齊，不猜測 basis、不以 `daily_prices` 當日曆。
4. **文件**：P2-C SPEC 請引用本文件與 `docs/P2_DATA_SOURCES.md` §7；`coverage.csv` 可另增「日曆差異」欄位或備註（屬 P2-C 設計，非本任務）。

## 9. UNKNOWN 清單

- TPEx 休市公告原文與櫃買市場 2026-10-23／10-26／12-25 休市之官方文字依據（僅取得 TPEx 官方個股月檔無該日交易資料）。
- Yahoo 為何對 2026-10-23 回傳平坦零成交量列、對 2026-10-26 與 2026-12-25 不補列。
- `daily_prices` 缺 `2025-08-01` 的原因（無當時同步紀錄）。
- `daily_prices` 舊管線在 2026-10-23／10-26 當時實際的同步執行紀錄（無 log；機制為程式碼與數值推論）。
- TWSE 官方 `MFI94U` 的歷史修訂政策、每日上線時間（承接 `docs/P2_DATA_SOURCES.md` §6）。
- 颱風等臨時休市是否另有長期公告清單可供程式化查詢（本次僅由 `newsList` 標題命中；未找到專用端點）。

## 10. 重現方式

- 原始回應與腳本：`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-011/evidence/`（`twse_*`、`tpex_*`、`yahoo_readonly_*`、`db_queries*.py`、`db_readonly_queries_batch*.json`）。
- DB 唯讀查詢（不寫入、不產生 sidecar）：

  ```bash
  cd /Users/mikechang/Vibe_coding/projects/tw-gravity-momentum
  python3 <evidence>/db_queries.py        # 及其他 db_queries_2/3/4.py
  ```

  （腳本以 `sqlite3.connect("file:data/tw_gm.sqlite?mode=ro&immutable=1", uri=True)` 唯讀開啟，只執行 `SELECT`／`PRAGMA`。）
- 官方端點與 `yfinance` 查詢的 URL、時間、HTTP 狀態見 §2～§3 與 `evidence/CALENDAR_REPORT.md`。

## 11. 邊界聲明

- 本任務**未**修改任何程式碼、測試、schema、`data/tw_gm.sqlite`、`ledger/forward_ledger.jsonl`、`ledger/daily_head.json`；DB／JSONL／head sha256 查詢前後不變（見 §4 註）；未 push、未 merge、未部署、未讀 `.env`、未讀寫舊工作區 `/Users/mikechang/AI_程式設計`。
- 本文件只更新產品文件（`docs/P2_DATA_SOURCES.md`、`docs/TRADING_CALENDAR_NOTES.md`、`docs/DATA_DICTIONARY.md`、`docs/P1_OBSERVATION.md`、`docs/VALIDATION.md`、`docs/ROADMAP.md`、`MEMORY.md`、`DECISIONS.md`）；`daily_prices` 的 10-23 列、10-26 缺列、2025-08-01 缺列**均未修正**。
