# P2_DATA_SOURCES｜外部資料來源核實（P2 第二階段-B）

- 專案：`tw-gravity-momentum`
- 任務：`TASK-20261226-007`（SPEC §3.1）
- 查證日期：**2026-12-27（台北時間）**
- 查證者：Executor（唯讀 HTTP 請求／既有程式碼閱讀；未寫入任何正式 DB）
- 後續補記：`TASK-20261227-011`（2026-12-27，唯讀查證）新增 **§7 交易日曆與缺日備註**（2026-10-23／10-26／12-25 官方依據、`daily_prices` 差異與 P2-C 建議）；詳細查證紀錄見 `docs/TRADING_CALENDAR_NOTES.md`
- 後續補記：`TASK-20261227-012`（P2 第二階段-C-1；Owner 2026-12-27 核准 SPEC；已合併 `2121fd0`）新增 **§8 全量 250 檔回補實際結果**（2026-12-28～29 執行 9.88 小時、10 批 × 25 檔、重試 144→55 成功／89 仍失敗、012 當時 raw 162/250 `PARTIAL`、Owner 2026-12-29 選擇 (a)）；`TASK-20261229-001` 文件同步更新
- 後續補記：`TASK-20261229-002`（raw 缺口補齊；type D；Owner 2026-12-29 核准 SPEC、驗收並核准合併；已合併 `01a8725`）修正 TPEx `tradingStock` 日期欄尾端 `*` 後綴解析（僅剝除 `*` 供日期解析，語義未經查證）；**合併後已完成 raw 重跑**（2026-12-29，7 小時 36 分 45 秒；89/89 成功、0 重試、殘餘 0；raw 250/250 檔；`price_observations` 6,627,496 列；coverage 11,468 列），**§8.5 更新為實際重跑結果**（`TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）；`TASK-20261229-003` 文件同步（2026-12-30）
- 範圍：P2 第二階段-B 試點所需的三類免費公開來源
  1. 官方「發行量加權股價報酬指數」（`TAIEX_TOTAL_RETURN`）
  2. 個股 raw 價格（TWSE／TPEx 公開資料）
  3. 個股 adjusted 價格（Yahoo Finance／`yfinance`）

> 本文件只記錄**實際查證到**的端點、欄位、範圍與限制。無法核實者一律標 **UNKNOWN**，不臆測、不假造 URL 或數據。所有請求皆為小量、唯讀、無登入、無付費；**未使用付費資料、未使用 FinMind token、未讀 `.env`**。

## 0. 查證方式與結論摘要

| 來源 | 實際查證結果（2026-12-27） | 本任務採用 |
| --- | --- | --- |
| 官方報酬指數 `TAIEX_TOTAL_RETURN` | **可用**：TWSE 官方 MFI94U 月檔端點，回傳 ROC 日期與含逗號數值，歷史自 2003-01（民國 92 年 1 月）起 | 採用（`benchmark` 模式） |
| 個股 raw（TWSE） | **可用**：TWSE `STOCK_DAY` 月檔端點，上市股票（如 2330）有資料 | 採用（`prices --sources raw`，上市） |
| 個股 raw（TPEx） | **可用**：TPEx `tradingStock` 月檔端點，上櫃股票（如 6488）有資料；對上市代號回傳空資料 | 採用（`prices --sources raw`，上櫃） |
| 個股 adjusted（Yahoo） | **可用**：`yfinance` 1.8.0 `Ticker.history(auto_adjust=False, actions=True)` 取得 raw `Close` 與 `Adj Close`；直接 curl Yahoo chart API 曾回 `HTTP 429` | 採用（`prices --sources adjusted`） |
| `^TWII`／`TWII`（價格指數） | 不含股利，**不得**冒充報酬指數 | **不使用**；程式與存取層皆拒絕 |

補充：`websearch` 工具在本次環境無法使用（HTTP 402），因此所有來源均以**直接 HTTP 請求官方端點／頁面**與實際套件呼叫核實，並保留實際回應摘要如下。

---

## 1. 官方「發行量加權股價報酬指數」（`TAIEX_TOTAL_RETURN`）

### 1.1 來源與存取方式（已核實）

- 官方頁面：`https://www.twse.com.tw/zh/indices/taiex/mfi94u.html`（臺灣證券交易所 → 指數 → 發行量加權股價報酬指數；2026-12-27 請求 HTTP 200，頁面表單 `data-api="/TAIEX/MFI94U"`）。
- **歷史月檔端點（本任務採用）**：

  ```text
  GET https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=YYYYMM01
  ```

  `date` 為該月任一日（本程式固定傳 `YYYYMM01`）。每次回傳**一個日曆月**的每日數值。

- 實際回應格式（2026-12-27 實測 `date=20261201`）：

  ```json
  {
    "stat": "OK",
    "title": "115年12月 發行量加權股價報酬指數",
    "date": "20261201",
    "fields": ["日　期", "發行量加權股價報酬指數"],
    "data": [
      ["115/12/01", "96,064.46"],
      ["115/12/02", "95,398.35"],
      ...
      ["115/12/24", "88,099.85"]
    ]
  }
  ```

- 欄位：
  - `日　期`：民國年 `YYY/MM/DD`（欄位名含全形空格 U+3000；程式以去除空白後比對）。
  - `發行量加權股價報酬指數`：指數點數，字串含千分位逗號（例 `96,064.46`）。
- 正規化：`trade_date` 轉為 `YYYY-MM-DD`（民國年 + 1911）、`value` 轉為浮點數；空白或 `--` 等缺值 token 一律 `None`（SQL NULL，`quality_flags_json = ["missing_source_value"]`），不填 0；非數值／非有限數／缺欄／非法日期／重複日期／日期不屬於請求月份 → 該月記為錯誤（不靜默丟棄）。

### 1.2 涵蓋範圍與更新（已核實）

| 查詢月份 | 結果（2026-12-27 實測） |
| --- | --- |
| `200301` | `stat: OK`，19 列，`92/01/02`（4,524.92）～`92/01/28`（5,015.69） |
| `200501` | `stat: OK`，21 列，`94/01/03` ～ `94/01/31` |
| `201201` | `stat: OK`，15 列，`101/01/02` ～ `101/01/31` |
| `202212` | `stat: OK`，22 列，`111/12/01` ～ `111/12/30` |
| `202611` | `stat: OK`，21 列，`115/11/02`（103,873.24）～`115/11/30`（95,092.04） |
| `202612` | `stat: OK`，18 列，`115/12/01`（96,064.46）～`115/12/24`（88,099.85） |
| `200212`、`200001`、`199501` | `stat: "查詢日期小於92年1月，請重新查詢!"`（無資料） |
| `209912` | `stat: "查詢日期大於今日，請重新查詢!"`（無資料） |
| `202613`（非法月份） | 伺服器**正規化**為 2026-12 回傳 18 列（故程式驗證每列日期須落在請求月份，月份由程式以合法年月產生） |

- 最早可取得月份：**2003-01（民國 92 年 1 月）**（已實測）；更早月份 TWSE 直接拒絕。
- 最新資料：2026-12-27 查詢時 `202612` 已到 `2026-12-24`（當週最後交易日；2026-12-25 為行憲紀念日休市）。更新時點（每日何時上線）**UNKNOWN**（未核實精確發布時間）。
- **新鮮度現況（`TASK-20261230-001`，2026-12-31 製作時點）**：canonical `benchmark_series` `TAIEX_TOTAL_RETURN` 最新 `2026-12-24`（5,902 列、`2003-01-02` 起）；**`twgm-sync` 不更新 `benchmark_series`**（只更新 `daily_prices` 等舊表），故 `benchmark_series` 目前停在回補當日。**增量更新 `benchmark_series` 至結算日是 Q-P2C2-07 的前提**（P1 outcomes 首次結算口徑於 2027-01 中旬前另立小任務決定並實作；見 `DECISIONS.md` D-016）；本任務（P2-C-2 階段 1）**不執行**更新、不寫 DB。
- **抽樣覆核（`TASK-20261227-011`，2026-12-27 以 canonical `benchmark_series` 逐月比對，全部一致）**：上表六個月列數與端點值（`200301` 19 列、`200501` 21 列、`201201` 15 列、`202212` 22 列、`202611` 21 列、`202612` 18 列；端點值 `2003-01-02` 4,524.92、`2003-01-28` 5,015.69、`2026-11-02` 103,873.24、`2026-11-30` 95,092.04、`2026-12-01` 96,064.46、`2026-12-24` 88,099.85）皆與 canonical DB 相同，無需更正；另補 `202610`：19 列（`2026-10-01`～`2026-10-30`，**無 10-23、無 10-26**，見 §7）。
- 指數基準日／編製公式細節：**UNKNOWN**（未逐項核實；本任務只使用官方公布之收盤指數點數，不自行重算）。
- 與另一官方端點交叉核對：`https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date=20261222&type=IND&response=json` 的「報酬指數(臺灣證券交易所)」表列 `發行量加權股價報酬指數 = 89,551.66`，與 MFI94U `2026-12-22` 值 `89,551.66` 一致（2026-12-27 實測）。此端點為**單日**查詢（一日一請求），本任務未採用，只作交叉核對。

### 1.3 其他查證過但未採用的官方端點

- `https://openapi.twse.com.tw/v1/indicesReport/MFI94U`（OpenAPI，`swagger.json` 有登錄）：2026-12-27 實測 HTTP 200，欄位 `Date`（民國 `1151201`）、`TAIEXTotalReturnIndex`（`96064.46`），但**只有當月** 18 列（12-01～12-24），無歷史。故不作為歷史回補來源。
- `https://openapi.twse.com.tw/v1/swagger.json`：143 個路徑中與指數歷史相關者僅 `indicesReport/MI_5MINS_HIST`（發行量加權股價**指數**歷史，價格版）、`indicesReport/TAI50I`（臺灣 50 報酬指數）、`indicesReport/MFI94U`（當月報酬指數）；**沒有** 發行量加權股價報酬指數的歷史 OpenAPI。`/v1/exchangeReport/TAIEX` 實測 302 → 404（不存在）。

### 1.4 本任務的儲存約定（`benchmark_series`）

| 欄位 | 值 |
| --- | --- |
| `series_id` | `TAIEX_TOTAL_RETURN`（唯一允許值；`^TWII`／`TWII` 於模組與 repository 皆拒絕） |
| `source` | `twse_taiex_total_return` |
| `data_version` | 預設 `twse_mfi94u-YYYYMMDD`（擷取日，台北時間；可用 `--data-version` 覆寫） |
| `fetched_at` | 擷取當下的 `+08:00` ISO-8601 時間戳 |
| `value` | 官方收盤指數點數；缺值 NULL + `quality_flags_json` |

### 1.5 使用條款／授權與速率（限制）

- 使用條款：TWSE 網站「網站使用條款」頁面存在（`https://www.twse.com.tw/zh/terms/use.html`），但**未逐條審閱**（**UNKNOWN**）。本任務僅作個人研究用途的小量公開查詢（每曆月 1 次請求），不重製、不再散布、不做商業使用；正式授權需求應洽 TWSE。
- 速率限制：TWSE 未在查證範圍內提供明確數值（**UNKNOWN**）；本程式每次請求間隔 `--sleep-sec`（預設 0.8 秒），並沿用既有 `build_session` 的 3 次重試（429/5xx 指數退避）。一次完整歷史回補（2003-01 至當月）約 288 個月 → 約 288 次請求、約 4 分鐘。
- 已知限制：月檔一次一個月；伺服器對非法月份會正規化（程式自行驗證日期屬請求月份）；資料可能隨官方修訂而變（修訂政策 **UNKNOWN**）；不保存 `available_at`（`benchmark_series` 無此欄）。

---

## 2. 個股 raw 價格（TWSE／TPEx 公開資料，未還原原始成交價）

### 2.1 TWSE（上市）

- 端點（2026-12-27 實測）：

  ```text
  GET https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=YYYYMM01&stockNo=2330
  ```

  每次回傳**一個日曆月**的每日成交資訊。

- 實際回應（`date=20261201&stockNo=2330`）：

  ```json
  {
    "stat": "OK",
    "title": "115年12月 2330 台積電 各日成交資訊",
    "date": "20261201",
    "fields": ["日期","成交股數","成交金額","開盤價","最高價","最低價","收盤價","漲跌價差","成交筆數","註記"],
    "data": [
      ["115/12/01","40,249,937","92,405,821,913","2,270.00","2,335.00","2,270.00","2,280.00"," 0.00","104,751",""],
      ["115/12/23","26,016,548","54,299,620,135","2,125.00","2,135.00","2,060.00","2,065.00","-80.00","140,180",""],
      ["115/12/24","14,879,244","31,465,122,842","2,100.00","2,140.00","2,095.00","2,120.00","+55.00","48,587",""]
    ]
  }
  ```

- 使用欄位：`開盤價` → `open`、`最高價` → `high`、`最低價` → `low`、`收盤價` → `close`（`source_field` 保留原欄名）。`註記`（非空時，如 `除權息`、`停止交易`）記入 `quality_flags_json`（`twse_note:<註記>`）；`日期` 為民國 `YYY/MM/DD`。
- 範圍（實測）：`2330` 的 `202609`（20 列）、`202612`（18 列，12-01～12-24）皆 `stat: OK`；對上櫃代號 `6488` 查詢 TWSE → `stat: "很抱歉，沒有符合條件的資料!"`、`total: 0`（程式視為「該市場無資料」，改用 TPEx）。
- 缺值：欄位為 `--`／空白等 token → NULL + `quality_flags_json`（不填 0）；非數值字串視為格式異常 → 該檔該來源不寫入。
- 現有程式對應：`src/tw_gm/data/twse_tpex.py` 使用 OpenAPI `STOCK_DAY_ALL`（**僅最新一日**快照），本任務新增 `STOCK_DAY` 月檔端點用於歷史回補。

### 2.2 TPEx（上櫃）

- 端點（2026-12-27 實測）：

  ```text
  GET https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6488&date=YYYY/MM/01&response=json
  ```

- 實際回應（`code=6488&date=2026/12/01`）：`stat: "ok"`，`tables[0]`：
  - `fields`: `["日 期","成交張數","成交仟元","開盤","最高","最低","收盤","漲跌","筆數"]`
  - `data`: `["115/12/01","8,977","5,456,109","618.00","618.00","584.00","618.00","56.00","12,314"]` …（18 列，12-01～12-24）
  - `notes`: 「以上資料不含上櫃股票鉅額交易」等。
- 使用欄位：`開盤` → `open`、`最高` → `high`、`最低` → `low`、`收盤` → `close`（`source_field` 保留原欄名）。
- 對上市代號 `2330` 查詢 TPEx → `stat: "ok"` 但 `data: []`、`totalCount: 0`（程式視為該市場無資料）。
- 現有程式對應：`twse_tpex.py` 使用 OpenAPI `tpex_mainboard_daily_close_quotes`（2026-12-27 實測 HTTP 200、約 5.3 MB、僅最新一日 `1151224` 快照），本任務新增 `tradingStock` 月檔端點用於歷史回補。
- 補記（`TASK-20261229-002`，2026-12-29；已合併 `01a8725` 並完成 raw 重跑）：012 全量回補時發現部分月份的 `tradingStock` 日期欄尾端帶 `*`（例 `104/07/22*`、`114/12/23*`）；`parse_tpex_stock_month` 已改為僅剝除日期字串尾端 `*` 後再解析（**`*` 的語義未經查證**，程式與文件不斷言其語義；見 §8.5）。

### 2.3 儲存約定（`price_observations`，basis = `raw`）

| 欄位 | 值 |
| --- | --- |
| `basis` | `raw` |
| `source` | `twse` 或 `tpex`（依 `universe_stocks.market` 路由；無市場資料時先試 TWSE，無資料才試 TPEx） |
| `source_field` | 原始欄位名（如 `開盤價`、`收盤價`、`開盤`、`收盤`） |
| `adjustment_method` | `none` |
| `available_at` | NULL（無法核實精確可得時點） |
| `quality_flags_json` | 缺值 `missing_source_value`；TWSE 註記 `twse_note:<註記>` |

### 2.4 速率與條款（限制）

- 速率限制：TWSE／TPEx 未在查證範圍內提供明確數值（**UNKNOWN**）；程式每檔每月 1 次請求、間隔 `--sleep-sec`（預設 0.8 秒），試點規模 3 檔 × 約 3～4 個月 ≈ 12 次 TWSE 請求。
- 條款：兩站公開資料頁面之使用條款**未逐條審閱**（**UNKNOWN**）；僅個人研究用、小量查詢、不再散布。
- 已知限制：`STOCK_DAY`／`tradingStock` 為月檔；上市與上櫃須分別查詢；停牌／除權息日以原始欄位與 `註記` 呈現（程式不自行判定停牌原因）；不涵蓋鉅額交易（TPEx 註明）。

---

## 3. 個股 adjusted 價格（Yahoo Finance，`yfinance`）

### 3.1 存取方式（已核實）

- 套件：`yfinance` 1.8.0（`pyproject.toml` 既有依賴，本任務未新增依賴），於專案 `.venv` 執行。
- 呼叫：`yf.Ticker(symbol).history(start=START, end=END_EXCLUSIVE, auto_adjust=False, actions=True)`；`end` 為**排除**（程式傳 `end + 1 天`）。
- 代號對應：上市 `2330.TW`、上櫃 `6488.TWO`（依 `universe_stocks.market`；未知時先試 `.TW`，無資料才試 `.TWO`）。
- 實際回傳欄位：`Open, High, Low, Close, Adj Close, Volume, Dividends, Stock Splits`，index 為台北時區日期（`Asia/Taipei`）。
- 2026-12-27 實測（`start=2026-09-01, end=2026-12-23`）：
  - `2330.TW`：77 列（2026-09-01～2026-12-22）；視窗內 2 次股利（2026-09-16、2026-12-10）、0 次分割；68 列 `Adj Close != Close`。
  - `2317.TW`、`2881.TW`：77 列；視窗內無股利／分割，`Adj Close == Close`。
  - `6488.TWO`：77 列。
  - 例：`2330.TW` 2026-12-10 `Close=2110.0`、`Adj Close=2110.0`（最新除息日）；2026-12-09 `Close=2120.0`、`Adj Close=2113.0`；2026-12-01 `Close=2280.0`、`Adj Close=2272.47`。對應 TWSE raw `收盤價` 2026-12-22 = 2145.0（Yahoo `Close` = 2145.0 一致）。
- 直接呼叫 Yahoo chart API（`https://query1.finance.yahoo.com/v8/finance/chart/2330.TW?...`）以純 curl（無 cookie/crumb）在 2026-12-27 回 `HTTP 429 Too Many Requests` → **不直接使用**；由 `yfinance` 處理 cookie／crumb。此行為可能隨 Yahoo 政策改變（**UNKNOWN**）。

### 3.2 調整方法（`adjustment_method`）

- Yahoo 的 `Adj Close` 為**向後調整**（back-adjusted）收盤價：以最新日期為基準，對歷史價格套用其後發生的股利與分割因子（實測：2026-12-10 除息 7 元後，2026-12-09 以前的 `Adj Close` 低於 `Close`，除息日之後兩者相等）。
- 本任務的 adjusted OHLC：
  - `close` = Yahoo `Adj Close`（`source_field = "Adj Close"`）。
  - `open`／`high`／`low` = raw OHLC × (`Adj Close` / `Close`)（`source_field = "Open*Adj Close/Close"` 等；`Close <= 0` 或 `Adj Close` 缺值時為 NULL）。
  - `adjustment_method = "yahoo_adj_close_ratio"`（本任務實際使用的方法，非臆測）。
- `Dividends`／`Stock Splits` 只用於核實視窗內是否有公司行動，不寫入 `price_observations`（欄位不存在）。

### 3.3 時點語義限制（重要）

- **adjusted 序列不是 point-in-time**：任一歷史日期的 `Adj Close` 都使用了該日**之後**才發生的股利／分割；若在當時以 adjusted 價計算，會含有未來資訊。本任務在**每一列** adjusted 觀測加上 `quality_flags_json` 含 `adjusted_not_point_in_time`；若該列 `Adj Close != Close`（有套用後續公司行動因子）再加 `adjusted_for_subsequent_corporate_actions`。
- `available_at` 一律 **NULL**（無法核實 Yahoo 何時、以何版本提供該調整後數值）。
- adjusted 價格**不是可成交價**，不得當作 raw；raw 與 adjusted 以 `basis` 分欄分列保存，存取層 `load_price_observations` 不猜測 basis、不 fallback。
- 若 `Adj Close` 缺值：adjusted 四欄皆 NULL 並加 `missing_adj_close`、`missing_source_value`（不填 0）。

### 3.4 條款與速率（限制）

- Yahoo Finance API 使用條款**未逐條核實**（**UNKNOWN**）；`yfinance` 為非官方包裝，無 API key、免費公開端點，可能隨時變動、限流或需要 cookie/crumb。
- 本任務僅查詢 3 檔（+1 檔驗證）× 約 60 交易日；每次執行每檔 1 次歷史查詢，不併發。
- 已知限制：`yfinance` 版本差異可能改變欄位名／`auto_adjust` 行為；程式在缺欄或例外時記錯誤且不寫入（不假造）；停牌日若 Yahoo 無列，報告列入 `missing_dates`（不補值）。

---

## 4. 本任務**未使用**的來源／資料

- **未使用付費資料、未使用 FinMind token、未讀 `.env`**；`config/default_config.yaml` 的 `finmind_token` 維持 `""`。
- 未使用 `^TWII`／`TWII`（加權股價**指數**，不含股利）作為報酬指數或任何 `benchmark_series`；程式（`validate_benchmark_series_id`）與既有 `MarketRepository` 皆直接拒絕。
- 未使用舊 `daily_prices` 作為 `price_observations` 的數值來源或 fallback；未修改 `daily_prices`／`forward_ledger`。
- 未使用第三方未核實資料、未繞過登入或付費牆。

## 5. 試點範圍與實際執行狀態

- 試點（SPEC §3.3，**合併後由 Integrator 在 canonical `main` 執行**）：`2330`、`2317`、`2881`（皆上市）；`end = 2026-12-22`；往前 60 個交易日（以 canonical DB `daily_prices` distinct `trade_date` 為準，由 `--lookback-trading-days 60` 計算 start）；`sources = raw,adjusted`。
- 建議指令（在 canonical `projects/tw-gravity-momentum`，使用專案 venv，如 worktree `.venv`）：

  ```bash
  # benchmark（官方報酬指數；預設 2003-01-01 至今日，每曆月 1 次請求）
  uv run --no-sync python scripts/backfill_p2_data.py benchmark \
    --db data/tw_gm.sqlite --report-out reports/backfill_benchmark_report.json

  # 或只回補至 2026-12-22
  uv run --no-sync python scripts/backfill_p2_data.py benchmark \
    --db data/tw_gm.sqlite --start 2003-01-01 --end 2026-12-22 \
    --report-out reports/backfill_benchmark_report.json

  # prices 試點（3 檔 × 最近 60 交易日，raw + adjusted）
  uv run --no-sync python scripts/backfill_p2_data.py prices \
    --db data/tw_gm.sqlite --tickers 2330,2317,2881 --end 2026-12-22 \
    --lookback-trading-days 60 --sources raw,adjusted \
    --report-out reports/backfill_prices_report.json
  ```

  （若 canonical 無 `.venv`，可用 `UV_PROJECT_ENVIRONMENT=<worktree>/.venv uv run --no-sync python ...`，如實記錄於 evidence。）
- **實際回補已完成（合併後）**：`TASK-20261226-007` 合併（merge `89af35b`）後由 Integrator 在 canonical `main` 執行：`benchmark_series` 5,902 列（`2003-01-02`～`2026-12-24`）、`price_observations` 試點 1,428 列（3 檔 × 60 交易日，`2026-09-24`～`2026-12-22`）；詳見任務 `evidence/DATA_BACKFILL_REPORT.md`。Executor 僅以唯讀 HTTP 查證（2026-12-27）並在暫存 DB 做過煙霧測試（已刪除，不進 Git／evidence）。
- 全量 250 檔 × 2012–2026 回補**不在本任務**（後續 P2 第二階段-C；`TASK-20261227-012` 已合併 `2121fd0` 並於合併後完成全量回補；raw 缺口（Owner 2026-12-29 選擇 (a)）已由 `TASK-20261229-002` 補齊（已合併 `01a8725`；合併後 raw 重跑 89/89 成功、raw 250/250 檔、`price_observations` 6,627,496 列、coverage 11,468 列；見 §8.5））；`daily_prices` 舊口徑未修正；模型／策略仍 **NOT VERIFIED**。
- **補記（`TASK-20261227-011`）**：試點 `missing_dates: ["2026-10-23"]`（raw 少 1 日）已釐清——`2026-10-23` 為**颱風休市非交易日**（TWSE 官方新聞稿，見 §7），`raw`／`twse` 無該日資料正確；`adjusted`／`yahoo` 有該日 12 列（平坦零成交量列）。`missing_dates` 以 `daily_prices` distinct `trade_date` 作日曆 proxy 會把 10-23 誤列為缺日，P2-C 應改以官方交易日曆計算（§7.4）。

## 6. 未核實／UNKNOWN 清單（誠實列示）

- TWSE／TPEx／Yahoo 使用條款的逐條內容與再散布授權。
- 各端點的官方速率限制數值與正式 SLA。
- 官方報酬指數的編製公式、基準日、歷史修訂政策，以及每日上線時間。
- Yahoo `Adj Close` 的因子計算細節與 Yahoo 對歷史資料的修訂政策。
- 上市／上櫃股票清單變動（停牌、下市、新上市）在 `STOCK_DAY`／`tradingStock` 的邊界行為（本次僅抽樣 2330、6488 與無資料情境）。

---

## 7. 交易日曆與缺日備註（`TASK-20261227-011`，2026-12-27 唯讀查證）

> 完整查證紀錄（全部 URL、查詢時間、HTTP 狀態、原文摘錄、DB 唯讀盤點、已證實／推測／UNKNOWN 對照）見 **`docs/TRADING_CALENDAR_NOTES.md`**；原始回應與查詢腳本存於 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-011/evidence/`。本節僅摘要，不重複全文。

> **現況補註（2026-12-30 08:16）**：`daily_prices` 已於 2026-12-30 08:15 盤前同步至 `2026-12-29`（270,780 列；最新 `2026-12-29`）；本節 7.2 表為 2026-12-27 查證時點；`daily_prices` 的 `2026-10-23` 非交易日列與缺 `2025-08-01` 仍**未修正**（`daily_prices` 仍非官方交易日曆）。

### 7.1 結論（官方來源）

| 日期 | 星期 | 是否台股交易日 | 官方依據（查證 2026-12-27，+08:00） | 判定 |
| --- | :---: | --- | --- | --- |
| **2026-10-23** | 五 | **否（休市）** | TWSE 新聞稿 2026-10-22「臺灣證券交易所集中交易市場115年10月23日休市一天」：**薔琵颱風來襲、臺北市政府宣布全體公教機關停止上班 → 集中交易市場全日休市**；TWSE `MFI94U`／`FMTQIK`／`STOCK_DAY` 與 TPEx `tradingStock` 2026-10 月檔均無 10-23 列 | **已證實（官方）**；年度開休市日曆**不含**此日（臨時休市） |
| **2026-10-26** | 一 | **否（休市）** | TWSE「115 年市場開休市日期」：臺灣光復暨金門古寧頭大捷紀念日（10-25 逢日）**10-26 補假**；TWSE／TPEx 2026-10 月檔無 10-26 列 | **已證實（官方）** |
| **2026-12-25** | 五 | **否（休市）** | TWSE「115 年市場開休市日期」：**行憲紀念日依規定放假 1 日**；TWSE／TPEx 2026-12 月檔最後資料日為 12-24 | **已證實（官方）** |

- 關鍵 URL（皆 HTTP 200，查詢時間 2026-12-27 19:17～19:19 +08:00）：
  - `https://www.twse.com.tw/rwd/zh/holidaySchedule/holidaySchedule?response=json&date=20260101`（2026 年度日曆；不帶 `date` 或帶 `queryYear=2026` 會回 2027 年度）
  - `https://openapi.twse.com.tw/v1/news/newsList`（命中 1151022「臺灣證券交易所集中交易市場115年10月23日休市一天」）→ `https://www.twse.com.tw/rwd/zh/news/newsDetail?response=json&id=8a8216d6a0fa351b01a1638507a10203` → 新聞稿 PDF `https://www.twse.com.tw/staticFiles/news/news/tsecnews/8a8216d6a0fa351b01a1638507940202.pdf`（原文：「由於薔琵颱風來襲，臺北市政府宣布全體公教機關停止上班，115 年 10 月 23 日集中交易市場全日休市，當日應屆交割款券順延辦理。」）
  - `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=20261001`（19 列，無 10-23、無 10-26）、`...date=20261201`（18 列至 12-24，無 12-25）
  - `https://www.twse.com.tw/rwd/zh/afterTrading/STOCK_DAY?response=json&date=20261001&stockNo=2330`、`...date=20261201&stockNo=2330`
  - `https://www.twse.com.tw/rwd/zh/afterTrading/FMTQIK?response=json&date=20261001`、`...date=20261201`
  - `https://www.tpex.org.tw/www/zh-tw/afterTrading/tradingStock?code=6488&date=2026/10/01&response=json`、`...date=2026/12/01&response=json`（月檔日期同上；TPEx 休市公告原文未取得 → **UNKNOWN**）
- **UNKNOWN**：TPEx 休市公告原文與櫃買休市原因（僅以 TPEx 官方個股月檔無該日交易資料為證，屬推測與集中市場同因）；Yahoo 為何對 10-23 回傳平坦零成交量列而對 10-26／12-25 不補列；`daily_prices` 缺 `2025-08-01` 之原因；TWSE `MFI94U` 歷史修訂政策與每日上線時間；臨時休市是否有專用程式化公告端點。

### 7.2 各來源日期差異（canonical DB 唯讀實查，2026-12-27）

| 來源 | 2026-10-23 | 2026-10-26 | 2026-12-25 | 其他差異 |
| --- | --- | --- | --- | --- |
| 官方日曆／官方月檔（`benchmark_series` `TAIEX_TOTAL_RETURN`，TWSE `MFI94U`） | 無列 | 無列 | 無列 | 官方交易日集合 |
| `daily_prices`（舊口徑） | **有 285 列**：全部 `volume=0`、`turnover_twd=0`、`open=high=low=close`（＝10-22 收盤，285/285）；全表唯一「當日 volume 合計 0」的日期 | 無列（與官方一致） | 無列（與官方一致；最新 `2026-12-24`） | **缺 `2025-08-01`**（官方交易日，`MFI94U` 52,997.73、`STOCK_DAY` 2330 有交易） |
| `price_observations` raw／`twse`（3 檔試點） | 無列（正確） | 無列 | 無列 | — |
| `price_observations` adjusted／`yahoo` | **有 12 列**（3 檔 × 4 欄，`close` 等於 10-22） | 無列 | 無列 | — |
| Yahoo（`yfinance` 唯讀實測，4 檔） | **有列**：`O=H=L=C=前日收盤`、`Volume=0` | 無列 | 無列 | — |

- **已證實（數值比對）＋機制推論**：`daily_prices` 的 10-23 列符合 Yahoo `auto_adjust=True` 回傳的平坦零成交量列（`2330` 10-22／10-23／10-27 的 OHLC 與 Yahoo `Adj Close` 比例換算一致、`turnover_twd = volume × adj_close` 與 `src/tw_gm/data/us_macro.py` `_extract_ohlcv` 公式一致），且官方快照無 10-23 資料 → 推測由 `UsMacroClient.fetch_tw_stock_history_yf()`（`auto_adjust=True`，`_extract_ohlcv` 只跳過 `close <= 0`）寫入。10-26 缺列：Yahoo 與官方月檔皆無 10-26 資料（已證實），當時同步執行紀錄不存在（機制為**推測**）。
- **`daily_prices` 的日期集合不是官方交易日曆**：＝「TWSE／TPEx 最新快照日」∪「Yahoo 回傳日」，因此同時有「非交易日有列（2026-10-23）」與「官方交易日缺列（2025-08-01）」。`daily_prices` 的 10-23 列**未修正**（本任務只記錄）。
- `TASK-20261226-007` 的 `missing_dates: ["2026-10-23"]` 是日曆 proxy 造成的偽缺日（P1 審計 `scripts/audit_p1_observation.py` 的 `calendar_source = daily_prices` 同樣有把 10-23 當交易日的風險；目前 ledger 自 2026-12-22 起，未受影響）。

### 7.3 官方日曆 vs `daily_prices` 差異對照（後續任務參考）

- 官方交易日曆建議權威來源：**`benchmark_series` `TAIEX_TOTAL_RETURN` 的日期集合**（TWSE `MFI94U` 官方月檔，2003-01-02 起、5,902 日、已全歷史回補；能反映臨時休市——10-23 不在年度日曆但 `MFI94U` 無該日）；輔以 TWSE 年度開休市日曆（僅預定假日，**不含**臨時休市）與 TWSE 新聞稿（臨時休市）、TPEx `tradingStock` 實際日期交叉核對。
- **不採用** `daily_prices` distinct `trade_date` 或 Yahoo 日期作交易日曆。

### 7.4 對 P2 第二階段-C 的建議（本任務不執行）

1. `missing_dates` 改以官方交易日集合（建議 `benchmark_series` `TAIEX_TOTAL_RETURN`，限請求期間）減「該檔該來源實際有資料的日期」計算；非官方交易日（2026-10-23、2026-10-26、2026-12-25）**不列入** `missing_dates`；官方交易日無資料才列（例如 `daily_prices` 的 2025-08-01、或個股停牌日需另行區分）。
2. `daily_prices` 的 `2026-10-23`（285 列、`volume=0`、OHLC 全等）：**標記／隔離、不直接刪除**；下游讀取與 coverage 以官方日曆排除，或另案以 type C/D 任務加註 quality flag／遷移（需 Owner 核准 SPEC）。`daily_prices` 缺 `2025-08-01`：另案以官方 `STOCK_DAY` 補入 `price_observations`（raw），或至少記錄為已知缺口。
3. 讀取者切換到 `price_observations`／`benchmark_series` 時，價格對齊、報酬計算與 coverage 一律以官方交易日曆對齊；不以 `daily_prices` 當日曆、不猜測 basis。
4. P2-C SPEC 請引用本節與 `docs/TRADING_CALENDAR_NOTES.md`；`coverage.csv` 是否加「日曆差異」欄位屬 P2-C 設計。

---

## 8. 全量 250 檔回補實際結果（`TASK-20261227-012`，2026-12-28～2026-12-29；Owner 2026-12-27 核准 SPEC、2026-12-28 驗收並核准合併；已合併 `2121fd0`）

> 本節記錄**實際執行結果**（`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`、`postcheck.json`、`coverage_summary.txt`）。**012 完成當時**整體 **`PARTIAL`**：adjusted（Yahoo）250/250 檔成功；raw（TWSE／TPEx）162/250 檔有資料，88 檔完全無 raw＋`2881` 僅試點 59 日 raw。**raw 缺口後續已由 `TASK-20261229-002` 補齊（見 §8.5；現況 raw 250/250 檔、`price_observations` 6,627,496 列、coverage 11,468 列）。**

### 8.1 範圍與參數（實際）

- 對象：canonical `universe_stocks WHERE is_core_pool=1` 共 **250 檔**（TWSE 195 → TPEx 55，各市場內依代號），分 **10 批 × 25 檔**；清單存 `TASK-20261227-012/evidence/ticker_batches.json`（執行前以當下 DB 重新核對逐檔一致：`match = true`）。批次以 `--tickers-file <path>`（每行一個 4 位數代號，`#` 註解、空白略過；與 `--tickers` 互斥；沿用 `parse_ticker_list` 驗證）執行。
- 日期範圍與參數：`--start 2012-01-01`（Owner 已確認維持）～ `--end 2026-12-24`（`benchmark_series` `TAIEX_TOTAL_RETURN` 當時最新官方交易日）；`--sources raw,adjusted`；`--data-version backfill-20261227`；`--sleep-sec 0.8`（未降低）。
- 寫入語義沿用 `scripts/backfill_p2_data.py prices`／`src/tw_gm/data/price_backfill.py`（未改 `price_backfill.py`）：只寫 `price_observations`、每檔每來源全有或全無、缺值 NULL、不 fallback `daily_prices`、不寫 `daily_prices`／`forward_ledger`。

### 8.2 實際耗時與結果

- 執行期間：2026-12-28 14:35:38 ～ 2026-12-29 00:28:11（台北時間），驅動腳本總耗時 35,552.9 秒（**約 9.88 小時**：10 批合計 23,903 秒＋重試 144 次約 11,650 秒）；單次執行、無中斷。SPEC 估 12–20 小時；實際較短，因大量 raw ticker 在 TWSE 非 JSON 回應時快速失敗（全有或全無）。
- 批次：10 批各 25 檔，adjusted 10 批全部 25/25 成功；raw 批次內僅 106/250 檔成功（batch-06 全 25 檔 raw 失敗）。批次寫入合計 4,910,288 列。
- 重試：批次失敗 ticker×source 共 **144 對**（全為 raw），每對重試 1 次 → **55 成功**（寫入 717,604 列）、**89 仍失敗**（TWSE 73 檔＋TPEx 16 檔；無 adjusted 失敗）；不重試第二次、不替代來源、不填 0。
- 最終 `price_observations`（012 當時）：1,428 → **5,628,128 列**（`data_version=backfill-20261227`）：adjusted/yahoo **250 檔** 3,390,628 列、raw/twse **123 檔** 1,666,532 列、raw/tpex **39 檔** 570,968 列；`2012-01-02`～`2026-12-24`；`value IS NULL` 3,228 列（twse 172＋tpex 3,056，來源 `--`，未補 0）；`available_at` 全 NULL；每檔每 basis 4 欄位齊全。
- 失敗原因：
  - **TWSE 73 檔**（88 檔完全無 raw 中 72 檔＋`2881`）：`twse <ticker> <YYYY-MM>: response is not valid JSON`（少數 `ConnectionError / Read timeout`）。TWSE `STOCK_DAY` 在長時間連續請求後回傳非 JSON 內容（間歇性節流／封鎖），因每檔每來源全有或全無，單一月檔失敗即整個 ticker×source 不寫入；失敗點分散在不同月份。
  - **TPEx 16 檔**：`tpex <ticker> <YYYY-MM>: row 0 invalid date '104/07/22*': invalid literal for int() with base 10: '22*'`。TPEx `tradingStock` 月檔日期欄在部分月份帶 `*` 後綴，`price_backfill.py` 既有解析器不接受（既有解析限制，本任務未改程式）。清單見 `FULL_BACKFILL_REPORT.md` §5。
- 日期覆蓋（官方日曆 `benchmark_series` `TAIEX_TOTAL_RETURN` `2012-01-01`～`2026-12-24` 共 3,663 日）：raw 有資料 162 檔中 116 檔 3,663 日全到、46 檔部分（多為新上市；`2881` 59 日、`2317` 缺 6 日、`2327` 缺 49 日）；adjusted 196 檔 3,654 日（＝3,663 − 17 共同缺日：14 個舊制週六補行交易日＋`2019-09-09`、`2021-04-06`、`2025-08-01`）＋8 個 Yahoo 額外平日（含 `2026-10-23` 平坦列 1,000 列）。
- 其他表與完整性：`PRAGMA integrity_check` = `ok`；`daily_prices` 270,280、`benchmark_series` 5,902、`forward_ledger` 693、`universe_stocks` 315 與備份逐列相同；DB 回補後 `59474601…`（1,747,779,584 B）。
- `twgm-coverage` 重跑（012 當時）：退出碼 0；`reports/coverage.csv` **11,116 列**（含表頭；gitignored）；`price_observations` **OK 1,508／PARTIAL 140**、`benchmark_series` OK 1（整體分布見 `coverage_summary.txt`）。**002 重跑後已更新為 11,468 列、OK 1,772／PARTIAL 228（見 §8.5）。**

### 8.3 日曆注意事項（詳見 `docs/TRADING_CALENDAR_NOTES.md`、本文件 §7）

- **交易日曆權威**：`benchmark_series` `TAIEX_TOTAL_RETURN` 的日期集合（官方 `MFI94U` 月檔，`2003-01-02` 起）；**不以** `daily_prices` distinct `trade_date` 當日曆。
- 已知非交易日：`2026-10-23`（颱風休市）、`2026-10-26`（光復節補假）、`2026-12-25`（行憲紀念日）；`daily_prices` 卻有 `2026-10-23` 285 列（`volume=0`、OHLC 全等）、無 `10-26`、無 `12-25`。
- `missing_dates` 仍為 `price_backfill.py` 既有以 `daily_prices` distinct `trade_date` 為 proxy 的診斷欄位（未改）；全量報告改以官方日曆比對，`2026-10-23`／`10-26`／`12-25` 不列缺漏。
- 全量 adjusted 含 Yahoo 的 `2026-10-23` 平坦列（1,000 列＝250 檔×4 欄）與 7 個其他 Yahoo 額外平日；依 SPEC 不修改、不補值，留待後續資料清理任務決定是否標記。`daily_prices` 的 `2026-10-23` 非交易日列與缺 `2025-08-01` 另案處理（不在本任務）。

### 8.4 未完成與後續（Owner 2026-12-29 決定）

- **raw 缺口：Owner 2026-12-29 選擇 (a)**——另立任務修正 `src/tw_gm/data/price_backfill.py` 的 TPEx `*` 日期解析並以較低速率重跑 89 對失敗 raw（TWSE 73 檔＋TPEx 16 檔）。**已完成**：`TASK-20261229-002`（type D；Owner 2026-12-29 核准 SPEC、驗收並核准合併；已合併 `01a8725`）合併後 raw 重跑 89/89 成功（0 重試、殘餘 0）、raw **250/250 檔**、`price_observations` 6,627,496 列、coverage 11,468 列（見 §8.5）。
- `daily_prices` 舊口徑未修正、讀取者未切換到 `price_observations`／`benchmark_series`（設計見 `docs/P2_PRICE_MIGRATION_PLAN.md`）、模型／策略 NOT VERIFIED；`value IS NULL` 4,324 與 15 檔區間內少量缺漏（236 ticker-day）保留如實、未補值。
- **P2-C-2 階段 1（`TASK-20261230-001`；Owner 2026-12-30 決策 D-016）**：新增唯讀介面 `src/tw_gm/data/price_panel.py`（`official_trading_calendar`／`load_price_panel`）與唯讀比對工具 `src/tw_gm/validation/price_comparison.py`＋`scripts/compare_price_sources.py`；**不改既有讀取者、不改資料**；比對結果以 `ai-factory/tasks/tw-gravity-momentum/TASK-20261230-001/evidence/price_comparison/` 為準（合併後由 Integrator 在 canonical 唯讀執行）。`benchmark_series` 增量更新（至結算日）仍為 Q-P2C2-07 前提（見 §1.2；`twgm-sync` 不更新）。

### 8.5 raw 缺口補齊實際結果（`TASK-20261229-002`；Owner 2026-12-29 核准 SPEC、驗收並核准合併；已合併 `01a8725`）

> 本小節記錄**程式修正與合併後 raw 重跑實際結果**（`ai-factory/tasks/tw-gravity-momentum/TASK-20261229-002/evidence/RAW_GAP_REPORT.md`、`postcheck.json`、`coverage_summary.txt`）。**重跑已完成**（2026-12-29 11:40:17～19:17:02）：89/89 成功、0 重試、殘餘 0；raw **250/250 檔**；`price_observations` **6,627,496 列**；coverage **11,468 列**。

- **TPEx 日期欄 `*` 後綴解析修正**（`src/tw_gm/data/price_backfill.py`）：
  - 012 全量回補時，TPEx `tradingStock` 月檔部分月份日期欄尾端帶 `*`（例 `104/07/22*`、`114/12/23*`），既有 `roc_to_iso_date` 因 `int('22*')` 失敗而拒絕整個 ticker×source。
  - `parse_tpex_stock_month` 改以 `_parse_tpex_date` 解析日期：僅剝除日期字串尾端 `*` 後再呼叫既有 `roc_to_iso_date`。**`*` 的官方語義（如是否為除權息標記）未經本任務查證**；程式與文件不斷言其語義、不新增欄位、不記錄語義、不改其他欄位（價格、註記、`quality_flags_json` 不變）。
  - **未改**：TWSE 日期解析（TWSE 帶 `*` 仍拒絕）、寫入語義（每檔每來源全有或全無、`data_version`、upsert）、`--sleep-sec` 預設（0.8）、`parse_ticker_list`、報告欄位、schema、依賴、`scripts/backfill_p2_data.py` 行為。非法日期（如 `104/13/40`、`abc`）與非屬請求月份的日期仍拒絕。
  - 離線測試（`tests/test_backfill_p2_data.py`）：含 `*` 日期解析（`104/07/22*` → `2015-07-22`、`114/12/23*` → `2025-12-23`）、不含 `*` 日期行為不變、非法日期仍拒絕、TWSE 不剝除 `*`、以 fake fetch 的 TPEx 含 `*` 月檔執行 `backfill_prices`（raw only、`tmp_path` DB 套真實 `schema.sql`）成功寫入且 `data_version` 與報告欄位不變。
- **重跑對象（89 對，全部 raw）**：TWSE 73 檔（`2377`、`2382`、`2383`、`2395`、`2404`、`2408`、`2409`、`2455`、`2474`、`2480`、`2481`、`2492`、`2535`、`2542`、`2548`、`2603`、`2606`、`2609`、`2610`、`2881`、`2883`、`3443`、`3450`、`3596`、`3605`、`3653`、`3661`、`3665`、`3701`、`3702`、`3704`、`3706`、`3708`、`3711`、`3715`、`4526`、`4540`、`4566`、`4571`、`4576`、`4585`、`4904`、`4915`、`4916`、`4919`、`4938`、`4977`、`5269`、`5388`、`5871`、`5876`、`5880`、`6108`、`6278`、`6285`、`6414`、`6426`、`6442`、`6446`、`6472`、`6505`、`6515`、`6526`、`6531`、`6533`、`6919`、`7750`、`7765`、`7769`、`8039`、`8046`、`8454`、`8926`）＋ TPEx 16 檔（`3081`、`3147`、`3163`、`3374`、`3693`、`4991`、`5274`、`5289`、`6488`、`6510`、`6620`、`6690`、`6811`、`7714`、`7734`、`7767`）；重跑前由 `TASK-20261227-012/evidence/batches/retry-*.json` 重核清單，與 SPEC §1 清單完全一致（TWSE 73 檔、TPEx 16 檔；全部 `basis=raw`）。
- **實際參數**：`--sources raw`（只補失敗 raw，不重跑 adjusted、不重跑已成功 raw；`2881` raw 試點 59 日以同版本 upsert 補齊）、`--start 2012-01-01`、`--end 2026-12-24`（`benchmark_series` `TAIEX_TOTAL_RETURN` 最新官方交易日）、`--data-version backfill-20261227`、`--sleep-sec 1.5`（不低於 1.5）。
- **實際批次與程序**：TPEx 16 檔分 **4 批 × 4 檔**；TWSE 73 檔分 **15 批 × 5 檔**（最後 1 批 3 檔），共 19 批；每批**獨立程序**（新 HTTP session），以 `--tickers-file <evidence>/rerun/tickers/<batch>.txt`、`--report-out <evidence>/rerun/<batch>.json` 執行；detached 驅動腳本（`evidence/run_rerun.py`，pid 73182，2026-12-29 11:40:17 啟動、19:17:02 完成），一次跑完、未重啟。
- **實際重試：0（重試輪未執行）**——全部批次後仍失敗 ticker = **0** → 殘餘清單空（`status.json` `retries.r1={}`、`r2={}`；無 `retry-r*-*.json`）。
- **實際結果**：19 批全部 `ok: true`、退出碼 0、`rows_fetched = rows_written = 999,604`；耗時 27,405 秒（7 小時 36 分 45 秒）。
  - `price_observations` 5,628,128 → **6,627,496 列**（+999,368）：adjusted/yahoo 3,390,628（250 檔，不變）；raw/twse 2,531,972（195 檔）；raw/tpex 704,896（55 檔）→ **raw 250/250 檔**（新補 88 檔＋`2881` 由 59 日補齊至 3,663 日）；既有 raw 列缺失 0、變更 0、新增 0；adjusted 缺失／新增／變更 0。
  - `value IS NULL` 3,228 → **4,324 列**（raw tpex 3,116＋raw twse 1,208；全部 `missing_source_value`；較 012 時 +1,096 全在本次 89 檔，最大宗 `3701` 220 日；未填 0、未替代來源）；`available_at` 全 NULL；每檔每 basis 4 欄位齊全（0 組不完整）。
  - 日期覆蓋（僅報告，不補值）：29 檔完整 3,663 日、45 檔缺漏僅在上市前、15 檔區間內少量缺漏（合計 236 ticker-day，最大 `3701` 121 日）；全部 250 檔 raw 整體 145 檔無缺漏官方日、105 檔有缺漏（多為上市前）。
- **保護窗**：台北時間 **07:50–09:05** 不開新批、不執行重試（保護 08:15 P1 automation 寫 DB／帳本）；本次全程 11:40–19:17 未進入保護窗（log 無 WAIT 紀錄）。
- **重跑後檢查**（Integrator，實際結果）：`PRAGMA integrity_check` = ok；其他 12 表（**2026-12-29 19:18 時點**：`daily_prices` 270,530 最新 `2026-12-28`、`benchmark_series` 5,902 最新 `2026-12-24`、`forward_ledger` 1,443、`universe_stocks` 315／核心 250、`daily_chips` 257,547、`macro_series` 13,294）與備份逐列／列數不變（只寫 `price_observations`）；JSONL `fd164a1a…`／head `8972274b…` 不變；DB `2e0dc334…`（1,748,942,848 B）→ **`d7032056…`（1,972,736,000 B）**；備份 `b867a355…`（1,748,942,848 B）；`twgm-coverage` 重跑（2026-12-29 19:31，退出碼 0）：`reports/coverage.csv` 11,116 → **11,468 列**（含表頭；gitignored），`price_observations` **OK 1,772／PARTIAL 228**，raw 250 檔中 4 欄全 OK **193**／PARTIAL **57**，`benchmark_series` OK 1，整體 **OK 8,202／PARTIAL 2,086／EMPTY 673／MISSING 507**；結果寫入 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`。
- **（2026-12-30 08:16 現況）**：`daily_prices` 270,780 最新 `2026-12-29`、`daily_chips` 257,742、`forward_ledger` 2,193 筆（P1 觀察期 `COMPLETE`）、DB `81b5a5fd…`（1,973,895,168 B）；見 `docs/P1_OBSERVATION.md` §2 與 `docs/DATA_DICTIONARY.md` §11。
