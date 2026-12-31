# P2_PRICE_MIGRATION_PLAN｜`daily_prices` 舊口徑處理與讀取者切換設計（P2 第二階段-C-2）

- 專案：`tw-gravity-momentum`
- 任務：`TASK-20261227-013`（type C；核准 SPEC `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-013/02_SPEC.md`，Owner 2026-12-27 18:55 +08:00 核准）
- 文件狀態：**設計，未實作**（讀取者尚未切換、`daily_prices` 尚未修正）。本文件是影響分析與分階段計畫；**讀取者尚未切換、`daily_prices` 尚未修正、`^TWII` 尚未更換、模型／帳本／回測輸入未變更**。後續實作須另立 type C/D 任務、經 Owner 核准 SPEC。
  - **Owner 2026-12-30 已對 §8 Q-P2C2-01～09 決策**（Owner 訊息「Q-P2C2-01～09 同意建議」；見 `DECISIONS.md` D-016 與 §8）；**階段 1 由 `TASK-20261230-001` 實作**（唯讀介面 `src/tw_gm/data/price_panel.py`＋比對腳本 `scripts/compare_price_sources.py`；**不改既有讀取者**、不改 `daily_prices`；比對結果以 `ai-factory/tasks/tw-gravity-momentum/TASK-20261230-001/evidence/` 為準）。
- 撰寫日期：2026-12-28（台北時間）
- 分析基準：worktree `task/TASK-20261227-013`（base `2121fd0d9d33222d8040a35d49d45fa596555422`，已含 `TASK-20261227-009`～`012` 合併）；canonical 程式碼與 schema；canonical DB **唯讀**查詢（`file:data/tw_gm.sqlite?mode=ro&immutable=1`，2026-12-28 14:43～14:44 +08:00）；`docs/TRADING_CALENDAR_NOTES.md`（`TASK-20261227-011`）、`docs/P2_DATA_SOURCES.md`、`docs/DATA_DICTIONARY.md`、`TASK-20261226-007` 證據、`TASK-20261227-012` SPEC 與 evidence、`TASK-20261227-010` evidence。
- 證據：`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-013/evidence/`（`MIGRATION_PLAN_REPORT.md`、`db_queries*.py`、`db_readonly_queries*.json`、`grep_readers*.txt`；不進產品 commit）。

> **重要時點**：`TASK-20261227-012`（P2 第二階段-C-1）全量 250 檔回補已於 2026-12-28 14:35:38～2026-12-29 00:28:11 執行完成（012 當時 **`PARTIAL`**：adjusted 250/250、raw 162/250；`price_observations` 5,628,128 列）；最終結果見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`。**raw 缺口後續已由 `TASK-20261229-002`（Owner 2026-12-29 選擇 (a)；已合併 `01a8725`）補齊**：合併後 raw 重跑 89/89 成功（0 重試、殘餘 0）、**raw 250/250 檔**、`price_observations` **6,627,496 列**、`value IS NULL` 4,324、coverage 11,468 列（見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）；`TASK-20261229-003` 文件同步至 2026-12-30 08:16 現況（P1 觀察期 `COMPLETE`、`forward_ledger` 2,193 筆、`daily_prices` 270,780）。本文件 §2.3 引用的是 2026-12-28 14:43 查詢當下的部分狀態，已於 §2.3 補記最終結果；本文件仍為**設計，未實作**。

---

## 1. 結論摘要（給決策者）

1. `daily_prices` **確實混寫 raw（TWSE／TPEx 快照）與 adjusted（yfinance `auto_adjust=True`）**，無 `basis`／`source`／`data_version` 欄位；以 DB 唯讀查詢（2026-12-28 14:43 時點）證實：270,280 列中僅 **1,254 列**（5 個日期，12-11 起）帶 `pe_ratio`（`pe_ratio` 非空顯示快照曾寫入），其餘 **269,026 列（99.54%）** `pe_ratio` 為 NULL；`2330` 在 `2026-12-01`～`2026-12-09` 的 `close` 等於 adjusted（與 raw 不同，例：`12-09` adjusted `2113.0` vs raw `2120.0`）；12-10 起 raw 與 adjusted 數值相同、無法由數值區分；同一列可能 PE 來自 raw 快照、OHLC 被 adjusted 覆寫。
2. 現行所有模型、回測、P1 帳本與 Dashboard 的價格輸入都經 `daily_prices` 與 `macro_series.^TWII`；`price_observations` 與 `benchmark_series` 已有存取層，但**尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表讀取）**。
3. P1 `v2-baseline` 的 690 筆 decision（`as_of_date=2026-12-22`）輸入為 `tw_data_cutoff=2026-12-21` 的 `daily_prices`（該日 277 列中 240 列為快照 raw、37 列為 yfinance adjusted）與 `^TWII`；**在觀察期內切換讀取者會改變分數與後續 outcomes**。
4. 另發現兩項與切換直接相關的現況（本任務**未修正**）：
   - `evaluate_forward_outcomes()` 以 `daily_prices.open` 計算進場／結算價（多數日期為 adjusted、非可成交價、非 point-in-time），並以 `^TWII`（不含息價格指數）作 `benchmark_return`；`forward_ledger_outcomes` 目前 **0 筆**，首次結算（T+20，約 2027-01 下旬）前若未決定口徑，將沿用現行混口徑。
   - `forward_ledger.raw_close` 欄位實際寫入 `daily_prices.close`（多數為 adjusted），欄位名與內容不符。
5. 方案比較（§5）：A（raw 訊號／可交易價＋adjusted 報酬＋`TAIEX_TOTAL_RETURN` 基準）、B（全面 adjusted）、C（雙 basis 明確版本化）。**Lead 建議：以 C 的版本化架構承載 A 的口徑分工**（raw 供訊號與可交易價、adjusted 供報酬、官方含息報酬指數供基準），由 Owner 決定（§8）。
6. 分階段切換（§6）：階段 0 本設計與 Owner 決策 → 階段 1 唯讀存取介面＋比對報告（不動 `v2-baseline`）→ 階段 2 新 `model_version` 特徵輸入切換與重跑比較（P3／P4 閘門）→ 階段 3 停止 `twgm-sync` 對 `daily_prices` 混寫與舊列處理 → 階段 4 清理舊讀取路徑。
7. **硬性規則**：P1 觀察期完成且 Owner 核准前，**不得切換模型／帳本／回測的價格或基準輸入**；`^TWII` 不得寫入 `benchmark_series` 或冒充報酬指數；不得改寫 `v2-baseline` 歷史列。

---

## 2. 現況與已證實事實

### 2.1 `daily_prices`（舊表，canonical DB 唯讀實查 2026-12-28 14:43 +08:00）

| 項目 | 值 | 來源 |
| --- | --- | --- |
| Schema | `ticker, trade_date, open, high, low, close NOT NULL, volume, turnover_twd, pe_ratio, pb_ratio, dividend_yield`；PK `(ticker, trade_date)`；**無 `basis`／`source`／`data_version`／`available_at`** | `src/tw_gm/db/schema.sql:16-30` |
| 規模 | **270,280 列、973 個日期、314 檔**；`2022-12-15`～`2026-12-24` | `db_readonly_queries.json`（`daily_prices_overview`） |
| 每日列數 | 231（`2022-12-15/16/19`）～314；967 個日期 >250 列；最後一個 314 列日為 `2026-12-18` | `daily_prices_rows_per_date_minmax`、`daily_prices_last_date_with_314` |
| 近期列數 | `12-01`～`12-03` 285、`12-04` 291、`12-08`～`12-10` 295、`12-11`～`12-18` **314**、`12-21` **277**、`12-22`～`12-24` **250** | `daily_prices_2026_12_counts` |
| `pe_ratio` 分布 | 非 NULL **1,254 列**（5 個日期：`12-11` 236、`12-14` 257、`12-18` 281、`12-21` 240、`12-24` 240；298 檔）；NULL **269,026 列**（973 日期） | `daily_prices_pe_ratio_split`、`daily_prices_pe_split_by_date_2026_12` |
| 非交易日列 | `2026-10-23` **285 列**：全部 `volume=0`、`turnover_twd=0`、`open=high=low=close`、`close` 285/285 等於 `10-22` 同檔收盤、`pe_ratio` 全 NULL；全表唯一「當日全部列 volume=0」的日期 | `daily_prices_2026_10_23_anomaly`、`daily_prices_all_zero_volume_dates` |
| 官方休市日 | `2026-10-26`、`2026-12-25`：0 列（與官方一致） | `daily_prices_anomaly_dates_counts` |
| 官方交易日缺列 | `2025-08-01`：**0 列**（`2025-07-31`、`2025-08-04` 各 280 列） | `daily_prices_anomaly_dates_counts` |
| 與官方日曆差異 | `daily_prices` 有而 `benchmark_series`（`TAIEX_TOTAL_RETURN`）無：**僅 `2026-10-23`（285 列）**；`benchmark_series` 有而 `daily_prices` 無：**僅 `2025-08-01`** | `dates_only_in_daily_prices`、`dates_only_in_benchmark` |

**口徑判定（已證實＋機制推論）**：
- 寫入路徑有兩個、口徑不同（§4.1）：TWSE／TPEx 最新快照（raw，含 `pe_ratio`／`pb_ratio`／`dividend_yield`）與 yfinance `auto_adjust=True` 歷史（adjusted，`pe/pb/dy = None`；`_merge_upsert_prices` 只保留既有非空 `pe/pb/dy`）。因此 **`pe_ratio IS NOT NULL` 是「該列曾被快照 raw 寫入」的可用代理**，`pe_ratio IS NULL` 為 yfinance 寫入（或快照本身無 PE）的代理——非絕對證明，但與程式碼及數值比對一致。
- **同一列也可能混口徑**：`sync_all` 先寫快照 raw（`pipeline.py:83`），再以 yfinance 近 10 日歷史 upsert（`pipeline.py:154` → `_merge_upsert_prices` :243-257）；後者覆寫 OHLC，但保留快照的非空 `pe/pb/dy`。故 `12-11`、`12-14`、`12-18`、`12-21`、`12-24` 等日期的列可能「PE 來自 raw 快照、OHLC 被 adjusted 覆寫」。
- **數值比對（試點 3 檔 × `2026-09-24`～`2026-12-22`，對照 `price_observations`）**：
  - `2330`：`daily_prices.close` 與 `price_observations` **adjusted** 60/60 完全相同；與 **raw** 59 日中 50 日不同（9 日相同，為除息後區間）。例：`2026-12-09` `daily_prices.close = 2113.0`（＝ adjusted）而 raw = `2120.0`；`2026-12-01` `2272.47`（adjusted）vs raw `2280.0`；`2026-12-11` `2010.0`（與 raw 相同；`pe_ratio=20.46`；12-10 起 raw 與 adjusted 數值相同、無法由數值區分）。
  - `2317`、`2881`：視窗內無除權息，raw 與 adjusted 相同（各 59/59 與 60/60 一致），無法區分口徑。
  - 結論：`daily_prices.close` 在 `2330` 上等於 Yahoo adjusted（`2026-12-01`～`12-09`，`pe_ratio` NULL）；`pe_ratio` 非空顯示快照曾寫入（12-11 起 1,254 列）；12-10 起 raw 與 adjusted 數值相同、無法由數值區分；同一列可能 PE 來自 raw 快照、OHLC 被 adjusted 覆寫。
- **無法從已存數值反推口徑**：`daily_prices` 沒有 `basis`／`source` 欄位；`pe_ratio` 僅是代理（且同一列可能 PE 與 OHLC 來自不同來源），不能作為正式 basis 依據；`close` 是否含息需與外部 raw 比對才知道，對已下市或缺外部資料的日期不可判。

### 2.2 交易日曆異常（引用 `TASK-20261227-011`，不重做查證）

- `docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7 已以官方來源證實：
  - `2026-10-23`（五）**颱風臨時休市**（薔琵颱風、臺北市政府宣布停止上班；TWSE 新聞稿 2026-10-22）→ 非交易日；`daily_prices` 卻有 285 列平坦零成交量列（與 Yahoo `auto_adjust=True` 回傳列一致；`_extract_ohlcv` 只跳過 `close <= 0`）。
  - `2026-10-26`（一，光復節補假）、`2026-12-25`（五，行憲紀念日）**非交易日**；`daily_prices` 無列（與官方一致）。
  - `daily_prices` **缺官方交易日 `2025-08-01`**（TWSE `MFI94U` 52,997.73、`STOCK_DAY` 2330 有交易；`daily_chips` 當日 270 列）；原因 **UNKNOWN**。
- 交易日曆權威建議：**`benchmark_series` `TAIEX_TOTAL_RETURN` 的日期集合**（官方 `MFI94U` 月檔，2003-01-02 起 5,902 日；能反映臨時休市），輔以 TWSE 年度開休市日曆（不含臨時休市）與新聞稿；**不採用** `daily_prices` 或 Yahoo 日期作交易日曆。

### 2.3 新表與存取層（P2 第一／二階段-C-1）

- `price_observations`（`schema.sql:213-229`）：`ticker, trade_date, field, basis(raw|adjusted), value, source, source_field, data_version, adjustment_method, available_at, fetched_at, quality_flags_json`；PK 含 `basis, source, data_version`；raw／adjusted 分離、缺值 NULL、不 fallback `daily_prices`。**存取層**：`upsert_price_observations`（`repository.py:417-475`）、`load_price_observations`（`repository.py:477-533`，`basis=None` 不猜測、回傳全部 basis 並保留欄位）。
- `benchmark_series`（`schema.sql:233-243`）：`series_id, trade_date, value, source, data_version, fetched_at, quality_flags_json`；**只允許 `TAIEX_TOTAL_RETURN`**（`repository.py:33,35,549-554,588-596`；`taiex_total_return.py:89-110` 拒絕 `^TWII`／`TWII`）。存取層 `load_benchmark_series`（`repository.py:578-616`）。
- 實際資料（唯讀實查）：
  - `benchmark_series`：`TAIEX_TOTAL_RETURN`／`twse_taiex_total_return`／`twse_mfi94u-20261227`，**5,902 列**，`2003-01-02`～`2026-12-24`，`value` 無 NULL，`series_id/source` 含 `TWII` 字樣 **0 列**（`benchmark_overview`、`benchmark_twii_rows`）。
  - `price_observations`：**現況（`TASK-20261229-002` 合併後 raw 重跑完成，2026-12-29 19:18）**：**6,627,496 列**（adjusted/yahoo 250 檔 3,390,628 列、raw/twse 195 檔 2,531,972 列、raw/tpex 55 檔 704,896 列；`2012-01-02`～`2026-12-24`；`value IS NULL` **4,324**（raw tpex 3,116＋raw twse 1,208）、`available_at` 全 NULL；**raw 250/250 檔**；日期覆蓋：29 檔完整 3,663 日、45 檔僅上市前缺漏、15 檔區間內少量缺漏合計 236 ticker-day；見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`、`postcheck.json`）。（`TASK-20261227-012` 012 當時：5,628,128 列、raw 162/250 `PARTIAL`；Owner 2026-12-29 選擇 (a) 後由 `TASK-20261229-002` 補齊，見 `TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`。）本文件查詢當下（2026-12-28 14:43）回補進行中，僅有 5 檔（`1101`、`1102`、`2317`、`2330`、`2881`）、`raw/twse` 30,012 列、`adjusted/yahoo` 29,952 列、`available_at` 非 NULL 0 列（`price_observations_in_progress_summary`、`price_observations_available_at_nonnull`）；該部分列數已由上述最終結果取代。
  - `TASK-20261227-012` precheck（14:31）：回補前 `price_observations` 1,428 列、`benchmark_series` 5,902、`forward_ledger` 693、`daily_prices` 270,280、`universe_stocks` 315（核心 250＝TWSE 195＋TPEx 55）；DB 備份 sha256 `6a073c5f…`；回補開始後 canonical DB 主檔由 64,520,192 bytes 成長（14:46:45 為 89,141,248 bytes；`data_dir_stat.json`）。

### 2.4 `^TWII` 與 `0050.TW`（`macro_series`）

- `^TWII`：**973 列**、`2022-12-15`～`2026-12-24`、0 NULL；在該期間的日期集合與 `benchmark_series` `TAIEX_TOTAL_RETURN` **完全相同**（`twii_dates_not_in_benchmark = []`、`benchmark_dates_not_in_twii = []`）；2026-10 無 10-23、無 10-26（`twii_2026_10_dates`）。
- `^TWII` 是**不含息的價格指數**（Yahoo `^TWII`，`fetch_yfinance_macro` 以 `auto_adjust=True` 取 `Close`；指數無股利故仍為價格指數）；`2026-12-24` `^TWII` 38,040.02 vs `TAIEX_TOTAL_RETURN` 88,099.85（不同指數基準，不可互換或拼接）。
- `0050.TW`：974 列（比 `^TWII` 多 `2026-10-23` 平坦列：`106.90` = `10-22` 106.90；`fifty_dates_not_in_twii`）；Yahoo `auto_adjust=True` 對 ETF 會做股利調整（非官方、非 point-in-time、非可成交價）。
- `^TWII` 目前被模型（beta、regime、momentum 20D、state guard）、回測基準、P1 outcomes 基準與 Dashboard 使用（§3）。

### 2.5 P1 帳本與觀察期現況（2026-12-29 08:16；承接 `TASK-20261227-010` evidence）

- `forward_ledger` 共 **2,193 筆**（2026-12-30 08:16）：`v2-baseline` `decision` 2,190 筆（`as_of_date=2026-12-22` 690 筆、`2026-12-29` 750 筆、`2026-12-30` 750 筆；各 20/60/252）＋ `missed` 3 筆（`2026-12-23`、`2026-12-24`、`2026-12-28`）。`forward_ledger_outcomes` **0 筆**（`forward_ledger_summary`；2026-12-30 審計 `TASK-20261227-010/evidence/daily/2026-12-30.json`）。
- `v2-baseline` 690 筆的 `tw_data_cutoff=2026-12-21`、`us_data_cutoff=2026-12-21`、`macro_data_cutoff=2026-11-30`（`v2_baseline_cutoffs`）。`data_version` 為 `sqlite-<DB 檔 sha256 前 12 碼>`（`ledger.py:92-95,216`）；690 筆為 `sqlite-9f9b07ecaf95`，3 筆 missed 各為不同版本（DB 變更所致；`data_version` 僅紀錄欄位，不入唯一鍵）。
- `raw_close` 抽樣：`2330` 2195.0、`1101` 23.95、`2317` 228.0、`2881` 129.5、`6488` 569.0 —— 皆等於 `daily_prices` 在 `2026-12-21` 的 `close`（`v2_baseline_raw_close_sample`、`daily_prices_*_2026_12_18_22`）。`2026-12-21` 277 列中 240 列 `pe_ratio` 非空（快照 raw）＋37 列 NULL（yfinance adjusted）。
- P1 觀察期 **`COMPLETE`（2026-12-30 08:16；依審計規則 `streak_days: 5 >= target_days: 5`；`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`；6 個 ledger 日＝3 `decision`＋3 `missed`，其中 `2026-12-23`、`2026-12-24`、`2026-12-28` 為 missed；觀察期達標不代表策略有效）**；`daily_prices` 最新 `2026-12-29`（`data_stale`：`2026-12-30` 收盤尚未同步，今日未收盤，屬正常）；automation 已暫停（`status: paused`；Lead 2026-12-30）。來源：`TASK-20261227-010/evidence/daily/2026-12-30.md`、`2026-12-30.json`、`docs/P1_OBSERVATION.md`。

---

## 3. 讀寫者完整盤點

### 3.1 盤點方法與 grep 輸出摘要

指令（worktree 根目錄）：

```bash
grep -rn "daily_prices\|load_prices\|load_modeling_frames\|\^TWII\|benchmark_series\|price_observations" src scripts tests
```

- 輸出：**375 行**（`evidence/grep_readers.txt`）；其中 `src/`＋`scripts/` **165 行**（`evidence/grep_readers_src_scripts.txt`），`tests/` 210 行。
- `src/`＋`scripts/` 分布：`src/tw_gm/db/repository.py` 38、`src/tw_gm/data/price_backfill.py` 19、`src/tw_gm/validation/coverage.py` 18、`scripts/backfill_p2_data.py` 15、`src/tw_gm/data/taiex_total_return.py` 13、`src/tw_gm/db/benchmark.py` 12、`scripts/audit_p1_observation.py` 10、`src/tw_gm/db/schema.sql` 9、`src/tw_gm/data/pipeline.py` 7、`src/tw_gm/validation/ledger.py` 6、`src/tw_gm/backtest/walk_forward.py` 4、`src/tw_gm/cli.py` 3、`src/tw_gm/app/dashboard.py` 3、`scripts/restore_p2_database.py` 3、`src/tw_gm/model/engine.py` 2、`src/tw_gm/model/regime.py` 1、`src/tw_gm/model/momentum_field.py` 1、`src/tw_gm/data/us_macro.py` 1。
- `tests/` 分布：`test_backfill_p2_data.py` 59、`test_price_observations.py` 45、`test_coverage.py` 38、`test_benchmark_series.py` 34、`test_restore_p2_database.py` 18、`test_sync_universe_guard.py` 6、`test_audit_p1_observation.py` 6、`test_forward_ledger.py` 2、`test_ledger.py` 1、`conftest.py` 1。
- 另以 `grep -rn "load_prices\|load_modeling_frames\|load_macro\|load_benchmark_series\|load_price_observations\|get_latest_date" src scripts` 交叉核對呼叫端，無遺漏的生產讀取者。`scripts/verify_forward_ledger_export.py`、`scripts/import_forward_ledger_export.py` 只讀 JSONL／head 與 `forward_ledger`，**不讀**價格表（grep 無命中）。
- 未以 `daily_prices`／`^TWII` 為關鍵字命中但間接受影響者（已納入下表）：`src/tw_gm/app/stock_detail.py`（收 dashboard 傳入的 `prices_df`）、`src/tw_gm/model/fundamental.py`（收 engine 傳入的 `prices_df`）、`src/tw_gm/model/technicals.py`（收 `prices_df`）、`src/tw_gm/validation/attribution.py`（只讀 legacy ledger／outcomes）。

### 3.2 寫入者（writers）

| # | 檔案:行號 | 函式 | 寫入的表／欄位 | 用途／來源口徑 | 影響 P1 帳本／模型分數 | 切換風險 |
| --- | --- | --- | --- | --- | --- | --- |
| W1 | `src/tw_gm/data/pipeline.py:83` | `DataPipeline.sync_all()` | `daily_prices`（open/high/low/close/volume/turnover_twd/pe_ratio/pb_ratio/dividend_yield） | TWSE／TPEx **最新快照（raw）**；經 `load_universe(core_only=True)` 過濾（:80-82）；`twgm-sync` 每次執行 | **是**（下一次模型輸入） | 寫入 raw；與 W2 同表混寫；非交易日官方無資料故不寫 |
| W2 | `src/tw_gm/data/pipeline.py:257`（`_merge_upsert_prices`，由 :154 呼叫） | `_merge_upsert_prices()` | `daily_prices`（OHLCV；`pe/pb/dy` 由 :244 `load_prices` 保留非空） | yfinance `auto_adjust=True` **adjusted** 歷史（`us_macro.py:80-132`、`auto_adjust=True` :109；`_extract_ohlcv` :192-216）；近 10 日起或全量（:140-148）；覆寫近 10 日快照 OHLC | **是**（下一次模型輸入） | **高**：覆寫快照 raw 為 adjusted；寫入 `2026-10-23` 平坦零成交量列；adjusted 非 point-in-time、非可成交價；`turnover_twd = volume × close`（adjusted） |
| W3 | `src/tw_gm/data/pipeline.py:115,126`（`:114,125` 呼叫 `fetch_yfinance_macro`） | `sync_all()` | `macro_series`（`US_MACRO_SYMBOLS`：含 `^TWII`、`0050.TW`；`us_macro.py:17-31`） | Yahoo `auto_adjust=True` 取 `Close`（`us_macro.py:41-78`） | **是**（`^TWII` 為模型輸入與基準；`0050.TW` 為基準備援） | **高**：`^TWII` 為不含息價格指數；`0050.TW` 為 Yahoo adjusted（含 `2026-10-23` 平坦列）；均非官方、非 PIT |
| W4 | `src/tw_gm/data/pipeline.py:133,137` | `sync_all()` | `macro_series`（`TW_M1B_YOY` 等） | CSV 近似基線＋NDC 快照 | 間接（regime 使用 NDC／M1B-M2） | 低（非價格口徑；另案核實） |
| W5 | `src/tw_gm/data/price_backfill.py:956`（`backfill_prices` :829-982） | `backfill_prices()` | `price_observations`（raw/adjusted 分離；不寫 `daily_prices`／`forward_ledger`） | TWSE `STOCK_DAY`／TPEx `tradingStock`（raw）＋Yahoo（adjusted） | 目前**否**（尚無模型／回測／帳本／Dashboard 的生產讀取者；僅 `twgm-coverage` 報表讀取） | 中：adjusted 非 PIT、`available_at` NULL；全量回補完成、raw 250/250 檔（`TASK-20261229-002` 補齊；`value IS NULL` 4,324）；raw 正確缺 `2026-10-23` |
| W6 | `src/tw_gm/data/taiex_total_return.py:392`；`scripts/backfill_p2_data.py:216,230` | `backfill_benchmark()` | `benchmark_series`（`TAIEX_TOTAL_RETURN`） | TWSE 官方 `MFI94U` 含息報酬指數；`^TWII`／`TWII` 直接拒絕（`repository.py:35,549-554`、`taiex_total_return.py:89-110`） | 目前**否**（尚無模型／回測／帳本／Dashboard 的生產讀取者；僅 `twgm-coverage` 報表讀取） | 低（官方口徑、可重現） |
| W7 | `src/tw_gm/validation/ledger.py:191-351`、`:353-447` | `record_forward_prediction()`／`record_missed_forward_run()` | `forward_ledger`（append-only）＋`ledger/forward_ledger.jsonl`／`daily_head.json` | P1 帳本；`data_version = sqlite-<DB sha256[:12]>`（:92-95,216,373） | **是**（P1 帳本本身） | **高**：切換讀取者後新決策分數與 `raw_close` 會變；DB 任何變更（含 012 回補）改變 `data_version`（僅紀錄欄） |
| W8 | `src/tw_gm/validation/ledger.py:565-625` | `record_live_prediction()` | `prediction_ledger`（legacy；`model_version='legacy'`、`is_forward_evidence=0`） | 模型輸出 `r.close`（來自 `daily_prices.close`，混口徑）→ `entry_price`（:609） | 否（legacy，非正式證據） | 低 |
| W9 | `src/tw_gm/db/repository.py:224-249` | `upsert_dataframe()` | 通用 upsert（實際 `daily_prices` 寫入由 W1／W2 呼叫；`macro_series` 由 W3／W4 呼叫） | 機制層 | 視呼叫端 | 中（若切換，需在此層或呼叫端明確分流） |
| W10 | `scripts/restore_p2_database.py:53,74` | `restore` CLI | 受控 DB 還原／migration（保留 `daily_prices` 原樣，只確保新表存在） | 非日常 writer | 否 | 低（不修改舊口徑） |

### 3.3 讀取者（readers）

| # | 檔案:行號 | 函式 | 讀取的表／欄位 | 用途 | 影響 P1 帳本／模型分數 | 切換風險 |
| --- | --- | --- | --- | --- | --- | --- |
| R1 | `src/tw_gm/db/repository.py:261-282` | `load_prices()` | `daily_prices`（全欄位；`SELECT *` :280） | 通用價格讀取介面 | 視呼叫端 | **高**（中央切換點；所有下游同時改變） |
| R2 | `src/tw_gm/db/repository.py:372-386` | `load_modeling_frames()` | `daily_prices`（:375 → `load_prices()`；以 core/watchlist 過濾 :376-382）＋`macro_series`（:385 `load_macro()`，含 `^TWII`、`0050.TW`） | 組裝 CLI／UI／模型共用的六個 frame | **是**（模型輸入） | **最高**：一處切換即同時改變 `twgm-run`／`twgm-ledger`／`twgm-backtest`／`twgm-ui` 的輸入與分數 → 必須等 Owner 核准且新 `model_version` |
| R3 | `src/tw_gm/cli.py:79`（`cmd_run`） | `cmd_run()` | 經 `load_modeling_frames(as_of_date=...)` → `GravityMomentumEngine.run_snapshot`（:89）→ `record_live_prediction`（:109） | `twgm-run` 即時推演（legacy） | 間接（legacy ledger） | 中 |
| R4 | `src/tw_gm/cli.py:123`（`cmd_backtest`） | `cmd_backtest()` | 經 `load_modeling_frames()` → `run_walk_forward_backtest`（:128） | `twgm-backtest` 回測 | 否（回測；非帳本） | 中（切換會改回測績效與基準） |
| R5 | `src/tw_gm/cli.py:193`（`cmd_ledger`） | `cmd_ledger()` | 經 `load_modeling_frames()` → `GravityMomentumEngine.run_snapshot`（:207）→ `record_forward_prediction`（:214）→ `evaluate_forward_outcomes`（:222） | `twgm-ledger` 每日盤前 P1 帳本 | **是（最高）** | **最高**：直接改 `v2-baseline` 後續 decision 分數與 `raw_close` → 破壞 baseline 一致性 |
| R6 | `src/tw_gm/app/dashboard.py:35-36,90` | `load_market_frames()` → `load_modeling_frames()` | 同 R2 | Dashboard 推演（:104）、個股詳情（:136/:356）、回測（:378/:383） | 顯示與推演（推演分數同引擎） | 中 |
| R7 | `src/tw_gm/app/stock_detail.py:26-43` | `render_stock_detail()` | 傳入的 `prices_df`（由 dashboard 傳入）→ `compute_technical_series()`（`technicals.py:45` 起用 `close`） | 個股 K 線、MA/RSI/MACD、決策卡 | 否（顯示） | 低 |
| R8 | `src/tw_gm/backtest/walk_forward.py:44-45,54,117-118,134-135` | `run_walk_forward_backtest()` | `prices_df` 的 `close`（:44 pivot）、`open`（:45 pivot；成交價 :117-118）、`macro_df`（:54 → `_get_benchmark_series`） | 回測訊號、次日開盤成交、基準 NAV | 否（回測） | 中（切換會改變訊號、成交價與基準） |
| R9 | `src/tw_gm/model/engine.py:50-115,236-244` | `run_snapshot()`、`_compute_twii_betas()` | `prices_df`（`close`／`volume`，經 `fundamental.py:88-120`、`momentum_field.py:96`）＋`macro_df`（`^TWII` :239，beta 用 `pct_change().tail(120)` :241-243） | 模型 Layer 1／2／3 輸入；beta 用於權益成本 `r_e` | **是** | **最高**（`^TWII` 與個股價格均直接進分數） |
| R10 | `src/tw_gm/model/momentum_field.py:78-129` | `compute_momentum_transfer_field()` | `prices_df` 的 `close`（:96 pivot；`pct_change` :98；5D/20D :147-148；beta :133）＋`macro_df`（`^TWII` 20D :117；`^SOX`、`NVDA`、`TWD=X` 等 :111-116） | 動能移轉場、大盤外部狀態、國家隊護盤強度（:125-129） | **是** | **高**（`^TWII` 為價格指數；個股報酬混口徑） |
| R11 | `src/tw_gm/model/regime.py:41-95,150` | `detect_market_regime()` | `macro_df`（`^TWII` 20D :74、`^SOX`、`TWD=X`、`^VIX`、`^TNX` 等） | 四體制機率與動態權重 | **是** | **高**（改讀 `TAIEX_TOTAL_RETURN` 會改變 20D 報酬與體制機率） |
| R12 | `src/tw_gm/validation/ledger.py:449-563` | `evaluate_forward_outcomes()` | `daily_prices` 的 `open`（:462-466 pivot；:499-500 entry/eval open）＋`macro_series` `^TWII`／`0050.TW`（:469-475，`benchmark_return`；`actual_return` :516） | 寫 `forward_ledger_outcomes`（append-only；目前 0 筆） | **是**（P1 到期結算） | **高**：`open` 多數為 adjusted（非可成交價、非 PIT）；`benchmark_return` 用不含息 `^TWII`；首次結算前切換會改變結算口徑 |
| R13 | `src/tw_gm/validation/ledger.py:627-711` | `evaluate_pending_predictions()` | `daily_prices` 的 `close`（:643-646）＋`macro_series` `^TWII`／`0050.TW`（:649-655） | legacy `prediction_outcomes` | 否（legacy） | 低 |
| R14 | `src/tw_gm/data/pipeline.py:140` | `sync_all()` | `get_latest_date("daily_prices")`（`repository.py:251-254`） | 決定 yfinance 起始日（:140-148） | 間接（寫入範圍） | 低 |
| R15 | `src/tw_gm/data/pipeline.py:146,244` | `sync_all()`／`_merge_upsert_prices()` | `load_prices()`（檢查 <60 日、保留 `pe/pb/dy`） | 寫入邏輯 | 間接 | 低 |
| R16 | `src/tw_gm/data/pipeline.py:295` | `_sync_twse_chips_day()` | `daily_prices.volume`（當日） | `day_trade_ratio = day_trade_vol / volume`（:297-299）→ `daily_chips` | 間接（籌碼；`day_trade_ratio` 目前 0 筆非空） | 低 |
| R17 | `scripts/audit_p1_observation.py:82,181-194,380-430` | `_trading_calendar()` | `daily_prices` distinct `trade_date`（`CALENDAR_SOURCE="daily_prices"` :82） | P1 觀察期交易日曆 proxy、`streak_days`、`missing_trading_days` | 否（審計狀態；非分數） | **中**：`10-23` 被當交易日、`2025-08-01` 缺；目前 ledger 自 `2026-12-22` 起未受影響（011） |
| R18 | `src/tw_gm/data/price_backfill.py:569-606`、`:846-851,910,920,964`；`scripts/backfill_p2_data.py:179,184` | `trading_dates_from_db()`／`_default_end_date()` | `daily_prices` distinct `trade_date`（:582）／`MAX(trade_date)`（:599） | 回補 lookback 日曆與預設 `--end`；`missing_dates` 診斷（:964） | 否（回補報告） | 中（proxy 造成 `2026-10-23` 偽缺日；011 已說明；全量報告另以官方日曆比對） |
| R19 | `src/tw_gm/validation/coverage.py:83-105,148,293-430` | `generate_coverage()` | `daily_prices`（9 欄；`_PRICE_BASIS_NOTE` :83）、`price_observations`（:293-332）、`benchmark_series`（:334-382；:378 註記）、`macro_series`（:384-430；`^TWII` 註記 :148） | `twgm-coverage` 清冊 | 否（報表） | 低 |
| R20 | `src/tw_gm/db/repository.py:578-613`；`src/tw_gm/db/benchmark.py:157-166` | `load_benchmark_series()` | `benchmark_series`（`TAIEX_TOTAL_RETURN`） | 存取 helper；**尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表以 SQL 讀取）**（僅測試與 helper） | 目前否 | 接入時須以官方交易日曆對齊、明確 `data_version` |
| R21 | `src/tw_gm/db/repository.py:477-533` | `load_price_observations()` | `price_observations` | 存取 helper；**尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表以 SQL 讀取）**（`price_backfill.py` 只寫不讀；僅測試使用） | 目前否 | 接入時 `basis` 不猜測、不 fallback、缺值 NULL |
| R22 | `tests/conftest.py:73`、`tests/test_coverage.py:71,116-139,200-233,298-329`、`tests/test_sync_universe_guard.py:12,199,240-241,280,358`、`tests/test_restore_p2_database.py:29,190,435-494,543,878-919`、`tests/test_backfill_p2_data.py:166,288-295,446-514,1005-1554`、`tests/test_price_observations.py`、`tests/test_benchmark_series.py`、`tests/test_audit_p1_observation.py`、`tests/test_forward_ledger.py`、`tests/test_ledger.py` | 測試 fixtures／斷言 | `daily_prices`／`macro_series.^TWII`／`price_observations`／`benchmark_series`（合成資料） | 單元／整合測試 | 否（測試） | 切換讀取者時需同步新增／調整測試（不得刪改既有斷言來讓結果通過） |

**盤點發現（遺漏與風險）**：

1. **`price_observations` 與 `benchmark_series` 尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表讀取）**——新表已建、資料已回補（raw 250/250 檔；`value IS NULL` 4,324；`TASK-20261229-002` 補齊），模型／回測／帳本／Dashboard 仍讀 `daily_prices` 與 `^TWII`；切換必須先建介面（階段 1）。
2. **同一列可混口徑**（PE 來自 raw 快照、OHLC 被 adjusted 覆寫；§2.1）→ 不能以單一欄位（如 `pe_ratio`）作為正式 basis 分類，也不能「把 `daily_prices` 依 `pe_ratio` 拆成 raw／adjusted」。
3. **`evaluate_forward_outcomes()` 的結算口徑（R12）**：`open` 多數為 yfinance adjusted（非可成交價、非 PIT），`benchmark_return` 用不含息 `^TWII`；`forward_ledger_outcomes` 目前 0 筆，首次結算（T+20 約 2027-01 下旬）前若無決定，v2-baseline 的 outcomes 將以現行混口徑結算。
4. **`forward_ledger.raw_close` 名稱與內容不符**（§2.5）：v2-baseline 寫入的是 `daily_prices.close`（多數 adjusted）。
5. **P1 審計日曆 proxy（R17）與回補 `missing_dates`（R18）**仍以 `daily_prices` 日期為準（011 已記錄限制）；切換時應一併改官方日曆（另案，需 SPEC）。
6. **`0050.TW`（W3）** 為 Yahoo `auto_adjust=True`（股利調整、含 `2026-10-23` 平坦列），作為回測備援基準與 legacy 基準；`^TWII` 日期與官方日曆一致但為價格指數。
7. **`twgm-sync` 仍每次寫入混口徑 `daily_prices`**（W1＋W2）；只要 P1 觀察期仍以 v2-baseline 每日寫 decision，就不能在階段 3 前停止或改變 `daily_prices` 寫入行為（會改變當日輸入）。
8. **`data_version` 隨 DB 檔變更而變**（W7）：012 回補寫入 `price_observations` 也會改變 DB sha256 → 之後 missed／decision 的 `data_version` 會是新值；此欄僅紀錄、不入唯一鍵，不影響帳本鏈，但解讀時需知道。

---

## 4. 舊口徑混寫證據

### 4.1 寫入路徑（程式碼）

`src/tw_gm/data/pipeline.py` `DataPipeline.sync_all()`（:40-184）：

1. **步驟 1（:58-87）**：`fetch_twse_daily_all()`（:62，TWSE OpenAPI `STOCK_DAY_ALL` 最新一日快照）＋`fetch_tpex_daily_all()`（:66，TPEx 最新一日快照）→ 合併 `mkt_df` → 以既有 core/watchlist 過濾（:80-82）→ `upsert_dataframe("daily_prices", core_snap, ["ticker","trade_date"])`（:83）。**口徑：raw（官方未還原成交價）**，含 `pe_ratio/pb_ratio/dividend_yield`。
2. **步驟 3（:139-158）**：`latest_price_dt = get_latest_date("daily_prices")`（:140）→ `yf_start` 為最新日 −10 日（或全量，:141-148）→ `fetch_tw_stock_history_yf(core_pairs, start_date=yf_start)`（:151；`us_macro.py:80-132`，`auto_adjust=True` :109）→ `_merge_upsert_prices(hist_prices)`（:154 → :243-257）。**口徑：adjusted（Yahoo 向後調整）**；`_extract_ohlcv`（`us_macro.py:192-216`）取 `Close`（auto_adjust 後為 adjusted）、`open/high/low` 同為 adjusted、`turnover_twd = volume × close`、`pe/pb/dy = None`；只跳過 `close <= 0`（:195-196），故 Yahoo 對 `2026-10-23` 回傳的平坦零成交量列（`close = 10-22 收盤 > 0`）被寫入。`_merge_upsert_prices` 先讀既有列（:244-247）保留非空 `pe/pb/dy`（:249-255），再 `upsert_dataframe("daily_prices", new_df, ...)`（:257）——**覆寫近 10 日快照的 OHLC 為 adjusted**。
3. 兩者**同表混寫、無 `basis` 欄位**；同一交易日先寫 raw 再被 adjusted 覆寫（或反之，依執行順序），且 `pe_ratio` 非空只代表「曾由快照寫入」，不代表目前 OHLC 為 raw。

### 4.2 DB 唯讀查詢證據（`mode=ro&immutable=1`，2026-12-28 14:43～14:44 +08:00）

> 查詢腳本：`evidence/db_queries.py`～`db_queries_4.py`；原始輸出：`evidence/db_readonly_queries.json`～`db_readonly_queries_4.json`；`PRAGMA integrity_check = ok`。查詢時 012 回補正在背景寫入 `price_observations`（主 DB 檔大小由 64,520,192 成長至 89,141,248 bytes）；本節只引用未被回補修改的表（`daily_prices`／`macro_series`／`benchmark_series`／`forward_ledger`），`price_observations` 只用於試點 3 檔 × `2026-09-24`～`2026-12-22` 的已完成視窗。

1. **日期分布**（`daily_prices_2026_12_counts`、`daily_prices_2026_12_14_22_counts`）：
   - `2026-12-11`～`2026-12-18`：每日 **314** 列（`12-11`、`12-14`、`12-15`、`12-16`、`12-17`、`12-18` 皆 314）；
   - `2026-12-21`：**277** 列；`2026-12-22`、`12-23`、`12-24`：各 **250** 列；
   - `12-01`～`12-03` 285、`12-04` 291、`12-08`～`12-10` 295（列數變動反映當時 universe／watchlist 與快照範圍）。
2. **`pe_ratio` 分佈**（`daily_prices_pe_ratio_split`、`daily_prices_pe_split_by_date_2026_12`）：非 NULL 1,254 列（5 日：`12-11` 236、`12-14` 257、`12-18` 281、`12-21` 240、`12-24` 240；298 檔）；NULL 269,026 列（973 日）。`12-01`～`12-10`、`12-15`～`12-17`、`12-22`、`12-23` 全部 NULL（全數為 yfinance 寫入特徵）；`12-21` 為 240 raw＋37 yfinance、`12-24` 為 240＋10（10 檔：`2254`、`2466`、`3234`、`3363`、`3701`、`3715`、`4526`、`4919`、`6533`、`6919`，8 檔 TWSE＋2 檔 TPEx）。
3. **同檔跨日口徑變換（`2330`）**（`daily_prices_2330_2026_12_rows`、`pilot_compare_sample_2330_2026_12`）：
   - `2026-12-01` `close 2272.4717`（＝adjusted；raw `2280.0`）、`12-09` `2113.0`（＝adjusted；raw `2120.0`），`pe_ratio` 皆 NULL；
   - `2026-12-11` `close 2010.0`（與 raw 相同；`pe_ratio 20.46`；12-10 起 raw 與 adjusted 數值相同，無法由數值區分）；`12-15`～`12-17` `pe_ratio` NULL（yfinance）；
   - 試點視窗比對：`2330` adjusted 60/60 相同、raw 9/59 相同（50 日不同）；`2317`、`2881` raw 59/59 相同（視窗內無除權息，無法區分）。
   - `2026-10-22`～`10-27`（`daily_prices_2330_2026_10_22_27`）：`10-22` O/H/L/C `2426.9599/2426.9599/2377.125/2377.125`、`volume 22,930,116`（adjusted；對照 011 §3 Yahoo 10-22 `Adj 2377.125`）；`10-23` 平坦 `2377.125`、`volume 0`；`10-27` `close 2392.0754`（adjusted）。
4. **非交易日列與缺列**（`daily_prices_2026_10_23_anomaly`、`daily_prices_anomaly_dates_counts`、`daily_prices_all_zero_volume_dates`）：
   - `2026-10-23`：285 列、`volume=0` 285、`turnover_twd=0` 285、OHLC 全等 285、`close`＝`10-22` 同檔收盤 285/285、`pe_ratio` 非空 0；全表唯一全部 `volume=0` 的日期；
   - `2026-10-26`、`2026-12-25`、`2025-08-01`：0 列；`2025-07-31`、`2025-08-04`：各 280 列。
5. **與官方日曆差異**（`dates_only_in_daily_prices`、`dates_only_in_benchmark`）：`daily_prices` 獨有 `2026-10-23`（285 列）；`benchmark_series` 獨有 `2025-08-01`。
6. **對 P1 baseline 輸入的具體影響**：`v2-baseline` 690 筆 decision（`as_of_date=2026-12-22`）的 `tw_data_cutoff=2026-12-21`（`v2_baseline_cutoffs`）；`2026-12-21` 的 `daily_prices` 277 列＝240 列 raw 快照（`pe_ratio` 非空）＋37 列 yfinance adjusted（`pe_ratio` NULL）；模型回看視窗（20D／60D／252D、beta 120 日）橫跨 2022-12～2026-12 的多數日期為 yfinance adjusted（269,026／270,280 列），中間夾雜 5 個快照寫入日期（`pe_ratio` 非空）。**這使 v2-baseline 分數建立在混口徑序列上；任何切換都會改變後續分數。**
7. **無法反推口徑的限制**：`daily_prices` 無 `basis`／`source`／`data_version`；`pe_ratio` 僅為代理（同一列可能 PE 與 OHLC 來自不同來源）；`close` 含息與否需外部 raw 對照；`adjusted` 為「今天視角」向後調整（Yahoo 對歷史值可能隨未來除權息改變），故無法從已存數值判定當時可得口徑。

---

## 5. 方案比較（供 Owner 決策；本節為 Lead／Executor 分析建議，非 Owner 決定）

### 5.1 共同前提

- 三個方案都必須：以官方交易日曆（`benchmark_series` `TAIEX_TOTAL_RETURN` 日期集合，或等效官方來源）對齊；不把 `^TWII` 寫入 `benchmark_series` 或冒充報酬指數；不猜測 `daily_prices` 舊列口徑；缺值不填 0、不 fallback；依賴 `TASK-20261227-012` 全量回補（raw＋adjusted；已完成）與 `TASK-20261229-002` raw 補齊（已合併 `01a8725`；raw 250/250 檔；`value IS NULL` 4,324 如實保留）與事件表（停牌／下市／漲跌停／除權息）。
- 三個方案都不在 P1 觀察期內切換模型／帳本／回測輸入（§7）。

### 5.2 方案 A：raw 為主＋adjusted 供報酬＋基準改 `TAIEX_TOTAL_RETURN`

- **核心**：訊號與可交易價用 `price_observations` `basis=raw`（TWSE／TPEx 官方未還原成交價：技術面均線、突破、漲跌停判定、成交量、回測次日開盤成交、帳本進場／結算價）；報酬與風險（動能、beta、回測期間報酬）用 `basis=adjusted`（Yahoo `Adj Close` 向後調整）；大盤基準改 `benchmark_series` `TAIEX_TOTAL_RETURN`（官方含息報酬指數）。
- **優點**：訊號與成交價貼近真實（raw 有官方漲跌停限制、停牌、可成交價）；報酬含息（除權息不造成假跌）；基準與報酬同為含息口徑，超額報酬可比；官方 raw 可與 TWSE／TPEx 月檔對帳，有 `quality_flags_json`（`twse_note:除息` 等）。
- **缺點／風險**：雙 basis 維護複雜（每個用途要明確指定 basis）；raw 與 adjusted 日期集合不同（raw 正確缺 `2026-10-23`；adjusted 有平坦列需排除）；Yahoo adjusted 非 PIT、`available_at` NULL；Yahoo 與官方除權息因子可能有小差異；需事件表才能完整處理漲跌停／停牌／下市；raw 全量依賴 012 完成。
- **點時語義**：raw 為當日實際成交價（可作 PIT 輸入，但 `available_at` 為 NULL，官方收盤後才可得，回補無法核實精確可得時點）；adjusted 為「今天視角」向後調整（**非 point-in-time**，歷史值會隨未來除權息改變，不可用於即時訊號，只供報酬／研究；`available_at` 一律 NULL，`quality_flags_json` 標 `adjusted_not_point_in_time`）。
- **停牌／下市／漲跌停／除權息**：raw 停牌日無列（以官方交易日曆判缺日、不補 0；TWSE `註記` 如 `停止交易`／`除權息` 進 `quality_flags_json`）；除權息以 raw 原始價自然呈現＋事件表／註記；漲跌停需事件表（未建，P2 另案）；下市股不在 universe（倖存者偏差，另案）。
- **對 `v2-baseline` 與回測影響**：若切換，模型訊號（close/volume）與報酬（動能）皆變 → 分數變；**不改寫 v2-baseline 歷史**，須新 `model_version` 並重跑比較；回測訊號改 raw、報酬改 adjusted、基準改 `TAIEX_TOTAL_RETURN` → 結果不可與舊版直接比較，須標版本並重跑。
- **資料需求**：012 全量 raw＋adjusted（2012 起；**回補完成**；raw 缺口已由 `TASK-20261229-002` 補齊（已合併 `01a8725`；raw 250/250 檔；`value IS NULL` 4,324 如實保留））、官方交易日曆（`benchmark_series` 已有）、事件表（停牌／漲跌停／除權息／下市）、比對報告。
- **風險**：實作複雜度最高；兩套價格欄位在 repository／model 間切換需嚴格測試；若未先做比對報告，raw 與 adjusted 差異可能造成非預期分數跳動。

### 5.3 方案 B：全面改用 adjusted（Yahoo）

- **核心**：所有價格用途（訊號、成交、報酬、回測）改用 `price_observations` `basis=adjusted`；基準改 `TAIEX_TOTAL_RETURN`。
- **優點**：單一口徑、報酬含息一致、實作最簡單；與現行 `daily_prices` 多數列（yfinance adjusted，99.54%）接近 → 分數變動較小；與現行 `daily_prices` 的差異主要是移除 1,254 列 raw 與 `2026-10-23` 平坦列。
- **缺點／風險**：**adjusted 非可成交價**（除權息前的 adjusted 價不是當時可成交價；漲跌停判定失真）；**非 point-in-time**（歷史值隨未來除權息改變；`available_at` NULL）；Yahoo 非官方、對非交易日可能補平坦列（`2026-10-23`），需排除；與官方 raw 不一致需交叉核對；無法正確處理停牌／漲跌停／可交易性；策略若以此回測，訊號含未來除權息資訊，易被質疑前視偏誤。
- **點時語義**：非 point-in-time；`available_at` 全 NULL；不可作當日可成交價；不適合當帳本進場／結算價（`raw_close`、`entry_open_price` 會是 adjusted）。
- **停牌／下市／漲跌停／除權息**：除權息已還原；停牌日 Yahoo 可能無列或補平坦列（10-23 已證實）；漲跌停無法從 adjusted 判斷；下市同 A（universe 無下市股）。
- **對 `v2-baseline` 與回測影響**：移除 raw 列與 10-23 後分數仍會變（需新 `model_version`）；回測以 adjusted 當成交價會失真；基準與 adjusted 報酬同為含息（口徑一致）。
- **資料需求**：012 adjusted 全量（**已完成，250/250 檔**；raw 已由 `TASK-20261229-002` 補齊為 250/250 檔）、官方交易日曆過濾非交易日平坦列、事件表（停牌／漲跌停）仍需要。
- **風險**：可交易性與 PIT 風險最高；**不建議**作為訊號／成交價。

### 5.4 方案 C：雙 basis 明確版本化（`price_observations` 既有設計）

- **核心**：沿用 `price_observations`（raw／adjusted 分離＋`source`＋`data_version`＋`quality_flags_json`）；新增**唯讀存取介面**（例如 `load_price_panel(basis=..., data_version=..., tickers=..., start_date=..., end_date=..., calendar=...)`），由呼叫端**明確指定用途**（訊號用 raw、報酬用 adjusted、基準用 `benchmark_series` `TAIEX_TOTAL_RETURN`）；以 `data_version` **凍結**研究／回測／模型口徑（同一版本重跑冪等、不同版本各自保存）；`daily_prices` 凍結為 legacy（不再作為正式輸入）。
- **優點**：保留 raw 可交易性與 adjusted 報酬正確性；每個用途口徑明確、可追溯（`source`／`data_version`／`quality_flags_json`）；不猜測、不 fallback；與既有 schema（`TASK-20261226-003`／`007`／`012`）一致、不需新 schema；可版本化重跑比較；支援 raw／adjusted 差異比對與未來模型。
- **缺點／風險**：介面層＋每個呼叫端需明確指定 basis／`data_version`，文件與測試量大；依賴 012 全量回補完成與 `TASK-20261229-002` raw 補齊（**raw 250/250 檔**；`value IS NULL` 4,324 如實保留）與事件表（停牌／漲跌停／除權息）；raw 與 adjusted 日期集合不同需以官方日曆對齊；adjusted 仍非 PIT（`available_at` NULL），需接受限制並在文件標明；需先做與 `daily_prices`／官方 raw 的比對報告。
- **點時語義**：同 A（raw 當日成交價、adjusted 非 PIT）；`data_version` 凍結避免歷史值漂移；`available_at` NULL 表示無法核實可得時點，研究時須標明。
- **停牌／下市／漲跌停／除權息**：同 A（raw 有官方註記、停牌日由官方日曆判缺、漲跌停／下市需事件表；adjusted 已還原除權息）。
- **對 `v2-baseline` 與回測影響**：**不動 v2-baseline**（既有讀取者仍讀 `daily_prices`／`^TWII`）；新模型版本／回測改用新介面與明確 basis；舊回測結果保留為歷史版本；新舊不可直接混比，需以 `model_version`／`data_version` 標記。
- **資料需求**：012 全量（raw＋adjusted）、事件表、官方交易日曆、比對報告；`daily_prices` 去留由 Owner 決定（§6 階段 3、§8）。
- **風險**：若未完成 012／事件表就切換會有缺口；若未嚴格版本化，adjusted 未來變動會使舊研究不可重現。

### 5.5 比較表

| 面向 | A：raw 訊號＋adjusted 報酬＋官方基準 | B：全面 adjusted | C：雙 basis 版本化 |
| --- | --- | --- | --- |
| 訊號／可交易價正確性 | 高（raw 官方可成交價） | 低（adjusted 非可成交價） | 高（同 A，呼叫端明確指定 raw） |
| 報酬含息正確性 | 高（adjusted／官方基準） | 高（adjusted） | 高（同 A） |
| 點時語義 | raw 可接受（`available_at` NULL）；adjusted 非 PIT | 全面非 PIT | 同 A，另以 `data_version` 凍結 |
| 實作複雜度 | 中高 | 低 | 高（介面＋版本化＋測試） |
| 可追溯／可重現 | 中高 | 中 | 高（source／version／flags） |
| 對 `v2-baseline` 相容 | 需新 model_version、不改歷史 | 需新 model_version、不改歷史 | 需新 model_version、不改歷史；舊路徑保留 |
| 依賴 012／事件表 | 012 全量＋事件表 | 012 全量＋事件表（仍需排除平坦列） | 012 全量＋事件表 |
| 主要風險 | 雙 basis 混用錯誤、Yahoo 因子差異 | 前視／可交易性失真、漲跌停無法判定 | 範圍大、需嚴格版本化與比對 |

### 5.6 Lead 建議（供 Owner 決策；不得代替 Owner 決定）

- **建議採用方案 C 的資料架構，並以方案 A 的口徑分工為目標**：`price_observations` 雙 basis 版本化（既有 schema 不改）＋新增唯讀存取介面，明確約定「raw 供訊號／可交易價、adjusted 供報酬、`TAIEX_TOTAL_RETURN` 供基準」。理由：與 P2 已建的新表設計一致、保留可交易性與含息報酬、可版本化重跑，且不需要在現階段猜測 `daily_prices` 舊列口徑。
- **不建議方案 B 作為訊號／成交價**（非可成交價、非 PIT、漲跌停與停牌不可判）。
- 建議先執行**階段 1（唯讀介面＋比對報告，不動 `v2-baseline`）**，待 Owner 對 §8 清單的決定後，再決定是否進入階段 2（012 當時全量回補已完成但 raw `PARTIAL`，見 `FULL_BACKFILL_REPORT.md`；raw 缺口後續已由 `TASK-20261229-002` 補齊至 raw 250/250，見 `RAW_GAP_REPORT.md`）。**2026-12-30 更新**：Owner 已對 Q-P2C2-01～09 決策（D-016）；階段 1 由 `TASK-20261230-001` 實作。
- 本建議**不是** Owner 決策；在 Owner 明確決定前，任何讀取者都不切換（Owner 2026-12-30 決策仍不切換讀取者：階段 1 僅唯讀介面＋比對報告）。

---

## 6. 分階段切換計畫

> 每階段實作皆須另立 type C/D 任務並經 Owner 核准 SPEC；本任務只交付階段 0 的設計。以下「變更檔案」為預期範圍，實際以各階段核准 SPEC 為準。

### 階段 0：設計與 Owner 決策（本任務 `TASK-20261227-013`）

- **前置條件**：本文件完成；011 交易日曆結論（已合併 `ab1dd6c`）；012 已合併 `2121fd0`、全量回補完成；raw 缺口已由 `TASK-20261229-002` 補齊（已合併 `01a8725`；raw 250/250 檔；見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）。
- **變更檔案**：`docs/P2_PRICE_MIGRATION_PLAN.md`（新增）；`docs/DATA_DICTIONARY.md`、`MEMORY.md`、`docs/ROADMAP.md`（連結／狀態同步）。
- **測試**：worktree `uv run --no-sync pytest -q`（無程式變更；293 passed）。
- **回滾**：revert 文件 commit。
- **Owner 決策點**：§8 L3 清單（目標口徑、是否重建模型版本與比較門檻、`daily_prices` 去留、`^TWII` 是否全面改讀 `TAIEX_TOTAL_RETURN`、adjusted 非 PIT 接受方式、事件表範圍、首次 outcome 結算口徑）。

### 階段 1：唯讀存取介面＋比對報告（不動 `v2-baseline`、不動既有 `load_prices` 呼叫端）

- **前置條件**：Owner 核准階段 0 決策；`TASK-20261227-012` 全量回補已完成且 `FULL_BACKFILL_REPORT.md` 列出成功／失敗／缺漏清單；raw 缺口已由 `TASK-20261229-002` 補齊（已合併 `01a8725`；raw 250/250 檔；`value IS NULL` 4,324 與 15 檔區間內缺漏如實保留）；本階段**不修改**任何既有讀取者。
- **變更檔案（預期）**：`src/tw_gm/db/repository.py` 或新模組 `src/tw_gm/data/price_panel.py`（唯讀介面：由 `price_observations` 組 raw／adjusted 寬表，`basis` 必填、不猜測、不 fallback；以官方交易日曆對齊；`data_version` 必填或明示預設）；`src/tw_gm/validation/price_comparison.py` 或 `scripts/compare_price_sources.py`（唯讀比對：`daily_prices` vs raw vs adjusted，輸出差異列、缺日、`2026-10-23` 平坦列、`2025-08-01`、除權息差異、覆蓋）；新測試 `tests/test_price_panel.py`；文件更新。
- **測試**：新介面單元測試（合成資料：basis 必填／不猜測／不 fallback、缺值 NULL 不填 0、官方日曆排除 `2026-10-23`、`data_version` 篩選）；既有 293 測試全過；比對報告可重現（唯讀、不寫 DB）。
- **回滾**：移除新模組／測試；既有讀取路徑與資料未動。
- **Owner 決策點**：檢視比對報告（差異是否可接受、raw／adjusted 缺漏清單）；是否核准進入階段 2。
- **實作註（2026-12-30）**：階段 1 由 `TASK-20261230-001` 實作（type C；SPEC 核准 2026-12-31）：新增 `src/tw_gm/data/price_panel.py`（`official_trading_calendar`、`load_price_panel`）、`src/tw_gm/validation/price_comparison.py`＋`scripts/compare_price_sources.py`、`tests/test_price_panel.py`、`tests/test_price_comparison.py`。**不改既有讀取者**（`load_prices`／`load_modeling_frames`／模型／回測／帳本／Dashboard 未切換）、不改 `daily_prices`；比對結果以 `ai-factory/tasks/tw-gravity-momentum/TASK-20261230-001/evidence/` 為準。階段 2 仍未開始。

### 階段 2：新 `model_version` 特徵輸入切換與重跑比較（P3／P4 閘門；不改寫 `v2-baseline` 歷史）

- **前置條件**：階段 1 介面與比對報告完成且 Owner 核准；**P1 觀察期完成（`status: COMPLETE`）且 Owner 明確核准**；新 `model_version` 名稱（例：`v3-raw-adj`，名稱由後續 SPEC 定）與比較門檻（分數相關性、排名變動、Rank IC、回測差異容忍度等）由 Owner 定並寫入 SPEC／`HYPOTHESES.md`；P3／P4 規格就緒。
- **變更檔案（預期）**：`src/tw_gm/model/engine.py`、`momentum_field.py`、`regime.py`（價格／基準輸入改由新介面取得：raw 訊號、adjusted 報酬、`TAIEX_TOTAL_RETURN` 基準，或依 Owner 決定）；`src/tw_gm/backtest/walk_forward.py`（成交價 raw、報酬 adjusted、基準改讀 `benchmark_series`）；`src/tw_gm/validation/ledger.py`（新 `model_version` 寫入分支；`v2-baseline` 分支與歷史不動）；`src/tw_gm/cli.py`（新版本參數）；`src/tw_gm/db/repository.py`；測試；`docs/VALIDATION.md`、`HYPOTHESES.md`、`MEMORY.md`、`docs/ROADMAP.md`。
- **內容**：以新 `model_version` 重跑並比較（與 v2 輸入／分數的相關性、排名變動、回測績效、基準差異）；`v2-baseline` 690 筆 decision 與 3 筆 missed **不改寫、不重算**（append-only）；新版本另寫新帳本列；比較結果如未過門檻則不切換。
- **測試**：新版本單元／整合測試（合成資料）；既有 v2-baseline 回歸測試不變（既有 293 測試全過）；新舊版本並存測試；`twgm-ledger --verify` 鏈完整；`audit_p1_observation.py` 唯讀。
- **回滾**：停用新 `model_version`、決策流程切回 v2-baseline；v2-baseline 資料未動；程式 revert。
- **Owner 決策點**：比較結果是否達門檻；是否正式切換決策模型版本（P4 凍結）。

### 階段 3：停止 `twgm-sync` 對 `daily_prices` 混寫與舊列處理（需 Owner 核准）

- **前置條件**：階段 2 完成且 Owner 核准；事件表／官方日曆就緒；`twgm-sync` 的新寫入目標（`price_observations` 或停止 yfinance 寫入）已定案。
- **變更檔案（預期）**：`src/tw_gm/data/pipeline.py`（停止 `daily_prices` 混寫；改寫 `price_observations` 或只留 raw 快照）、`src/tw_gm/data/us_macro.py`（停止 yfinance 寫入 `daily_prices`；`^TWII`／`0050.TW` 寫入是否停止由 Owner 決定）、`src/tw_gm/cli.py`、`tests/test_sync_universe_guard.py`、新測試、`docs/P1_OBSERVATION.md`、`docs/DATA_DICTIONARY.md`。
- **`daily_prices` 舊列處理選項（需 Owner 核准，未核准不得執行）**：
  - (a) **凍結 legacy**：不再寫入、原樣保留、文件標記 basis unknown；**前提**：讀取者已切換到新介面（Owner 2026-12-30 決策方向；風險最低）。
  - (b) 停止寫入並只遷移可判定列（**不建議**：`pe_ratio` 僅是代理且同一列可能混口徑，無法可靠拆分）。
  - (c) 保留表、改名／註記 deprecated（文件與 coverage 標示）。
  - (d) 刪除（**不建議**；需 Owner 明確核准、完整備份與回復方案）。
- **測試**：sync 不再寫 `daily_prices`（合成測試）、改寫 `price_observations` 測試、官方日曆（不寫 `2026-10-23`、`2025-08-01` 依官方來源）、既有測試全過。
- **回滾**：revert 程式；若 `daily_prices` 已凍結仍可讀；DB 備份可還原。
- **Owner 決策點**：`daily_prices` 去留（凍結／停止寫入／遷移／刪除）、`^TWII`／`0050.TW` 是否停止寫入或全面改讀 `TAIEX_TOTAL_RETURN`、是否同意 `twgm-sync` 改寫 `price_observations`。

### 階段 4：清理舊讀取路徑、更新文件與測試

- **前置條件**：階段 3 完成；所有正式讀取者已切換；v2-baseline 不再寫新列（保留唯讀）或 Owner 同意停用。
- **變更檔案（預期）**：移除或標記 deprecated `load_prices`／`load_modeling_frames` 的舊路徑（需 Owner 核准）；`src/tw_gm/validation/coverage.py`（`daily_prices` legacy 標記）；`scripts/audit_p1_observation.py`（日曆來源改官方，另案）；文件（`docs/DATA_DICTIONARY.md`、`docs/VALIDATION.md`、`docs/ARCHITECTURE.md`、`docs/ROADMAP.md`、`MEMORY.md`）；測試更新。
- **測試**：全套測試、`twgm-coverage`、`audit_p1_observation.py`、`twgm-ledger --verify`、`twgm-sync`（合成）。
- **回滾**：revert；保留 legacy 表與文件歷史。
- **Owner 決策點**：是否移除／停用 legacy 讀取路徑與表、是否更新 `coverage.csv` 欄位。

---

## 7. P1 `v2-baseline` 相容性規則（硬性）

1. **Owner 核准前，不得切換模型／帳本／回測的價格或基準輸入**（`daily_prices`、`macro_series.^TWII`、`0050.TW`、`load_modeling_frames` 的任何呼叫端）。`v2-baseline` 690 筆 decision 的分數建立在現行輸入上；P1 觀察期已於 2026-12-30 08:16 依審計規則達 `COMPLETE`（`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`；`forward_ledger` 2,193 筆；`TASK-20261227-010/evidence/daily/2026-12-30.json`）——觀察期達標**不代表策略有效**，也不代表可切換；切換仍須 Owner 明確核准。
2. **不得改寫 `v2-baseline` 歷史**：`forward_ledger`／`forward_ledger_outcomes` append-only；新價格／基準輸入只能以新 `model_version` 另寫新列，不得重算或覆蓋 v2-baseline 的 `composite_score`、`raw_close`、`module_*`。
3. **`^TWII` 不得寫入 `benchmark_series`、不得冒充報酬指數、不得混入 `TAIEX_TOTAL_RETURN`**（存取層與 validator 已拒絕；`repository.py:35,549-554,588-596`、`taiex_total_return.py:89-110`）。`benchmark_series` 只允許官方含息報酬指數。
4. **不得從 `daily_prices` 猜測口徑**：不得把舊 `close` 標成 raw 或 adjusted、不得依 `pe_ratio` 拆分舊列、不得以 `daily_prices` distinct `trade_date` 作唯一交易日曆。
5. **缺值不填 0、不 fallback `daily_prices`**；`price_observations` 缺值保留 NULL＋`quality_flags_json`；`basis` 不猜測（`load_price_observations` 語義）。
6. **首次 P1 outcomes 結算口徑**：`forward_ledger_outcomes` 目前 0 筆；`evaluate_forward_outcomes()` 目前用 `daily_prices.open`（多數 adjusted）與 `^TWII` 基準。是否在首次結算（T+20，約 2027-01 下旬）前決定口徑，屬 L3（§8 Q-P2C2-07）；未決定前不得逕自更改結算函式。
7. **`forward_ledger.raw_close` 欄位語義**：v2-baseline 寫入的是 `daily_prices.close`（多數 adjusted）；新 `model_version` 是否改為 raw close 屬 L3（§8 Q-P2C2-08），v2-baseline 舊列不改。
8. **未經 Owner 核准不得**：停止 `twgm-sync` 寫 `daily_prices`、修改或刪除 `daily_prices`、修改 schema、改動模型公式或驗證門檻。

---

## 8. Owner 決策清單（L3；2026-12-30 已決策）

> **Owner 2026-12-30 決策**：Owner 訊息「Q-P2C2-01～09 同意建議」（記錄於 `ai-factory/decisions/DECISIONS.md` ADR-013 與產品 `DECISIONS.md` D-016）。下表各項均標註「已決策（2026-12-30）」與決策內容；後續實作仍依 §6 分階段另立任務並經 Owner 核准 SPEC。

| 編號 | 原待決事項 | 狀態 | 決策內容（2026-12-30） | 後續 |
| --- | --- | --- | --- | --- |
| Q-P2C2-01 | 目標價格口徑 | **已決策（2026-12-30）** | **C 架構（雙 basis 版本化）承載 A 分工**：raw 供訊號／可交易價、adjusted 供報酬、`TAIEX_TOTAL_RETURN` 供基準 | 階段 1 唯讀介面＋比對報告（`TASK-20261230-001`）；階段 2 新 `model_version` |
| Q-P2C2-02 | 是否重建模型版本與比較門檻 | **已決策（2026-12-30）** | 建立**新 `model_version`**、**不動 `v2-baseline`**；先做階段 1（唯讀介面＋比對報告）；比較門檻於階段 2 SPEC／`HYPOTHESES.md` 另定 | 階段 2 需 P3／P4 SPEC 與比較門檻 |
| Q-P2C2-03 | `daily_prices` 去留 | **已決策（2026-12-30）** | **凍結 legacy**：停止寫入、原樣保留、文件標記 basis unknown（現階段仍由 `twgm-sync` 寫入，停止時點在階段 3） | 階段 3 停止 `twgm-sync` 混寫 |
| Q-P2C2-04 | `^TWII` 是否全面改讀 `TAIEX_TOTAL_RETURN` | **已決策（2026-12-30）** | 基準與報酬改 `TAIEX_TOTAL_RETURN`（回測基準、outcomes 基準、超額報酬）；beta／regime 的市場訊號留待階段 2 新 `model_version` 設計比較；`0050.TW` 不作主基準 | 階段 2 新 `model_version`；outcomes 見 Q-P2C2-07 |
| Q-P2C2-05 | adjusted 非 point-in-time 的接受方式 | **已決策（2026-12-30）** | adjusted **接受為研究／報酬口徑**：不作訊號／成交價，以 `data_version` 凍結，文件與 `quality_flags_json` 標明非 PIT，不臆造 `available_at` | 文件與 flags 於後續階段補齊 |
| Q-P2C2-06 | 事件表範圍 | **已決策（2026-12-30）** | 事件表 **MVP：停牌、除權息、漲跌停**；下市與注意處置另案 | 另立任務（未排定） |
| Q-P2C2-07 | P1 outcomes 首次結算口徑（時效性） | **已決策（2026-12-30）** | 於 **2027-01 中旬前另立小任務**決定並實作（傾向 raw 開盤價＋`TAIEX_TOTAL_RETURN` 結算，報告保留原函式口徑對照）；未決定前不動結算函式；並在此之前把 `benchmark_series` 增量更新到結算日（`twgm-sync` 不更新；最新 `2026-12-24`） | 時效：2027-01 中旬前另立任務（含 benchmark 增量更新） |
| Q-P2C2-08 | `forward_ledger.raw_close` 欄位語義 | **已決策（2026-12-30）** | `v2-baseline` 舊列不改（文件說明其實際來源）；新 `model_version` 的 `raw_close` 改為真正的 raw close | 階段 2 新 `model_version` |
| Q-P2C2-09 | `^TWII`／`0050.TW` 在 `macro_series` 的寫入 | **已決策（2026-12-30）** | 基準統一 `TAIEX_TOTAL_RETURN`；`twgm-sync` 停止 `daily_prices` 混寫時一併停止 `^TWII`／`0050.TW` 新寫入（歷史列保留）；`0050.TW` 不再作基準 | 階段 3（與 Q-P2C2-03 同步） |

> **其他同意事項（2026-12-30）**：P1 `COMPLETE` 後**維持 automation 暫停**（手動 runbook 保留）；備份 `backup-010`／`backup-012` 已刪、`backup-002` 保留至階段 1 比對報告通過後再刪；Pi 審查、`ai-factory` repo、權限實測等暫緩；`universe_stocks` 與 `frozen_pool_v4.json` 差異於階段 2 前另案；`tw_macro_history.csv` 核實等後續。

> 資料前提（2026-12-30）：`price_observations` 全量回補已完成，raw 缺口（Owner 2026-12-29 選擇 (a)）已由 `TASK-20261229-002`（已合併 `01a8725`）補齊：**raw 250/250 檔**、`price_observations` 6,627,496 列、`value IS NULL` 4,324（raw tpex 3,116＋raw twse 1,208）、`available_at` 全 NULL、coverage 11,468 列（見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）。`benchmark_series` 最新 `2026-12-24`（`twgm-sync` 不更新；Q-P2C2-07 前需先增量更新）。raw 訊號方案（A／C 的 raw 用途）的資料前提已完整，但 `value IS NULL` 4,324 與 15 檔區間內少量缺漏（236 ticker-day）仍如實保留、未補值；事件表（Q-P2C2-06 MVP）仍待建。Owner 已決策（D-016），但**讀取者仍未切換、`daily_prices` 未修正**；是否進入階段 2 仍需階段 1 比對報告與 Owner 核准。

---

## 9. 與其他任務的界線

- **`TASK-20261227-011`（交易日曆，已合併 `ab1dd6c`）**：提供官方日曆結論（`docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7）；本文件引用、不重做查證。P2-C 應以 `benchmark_series` `TAIEX_TOTAL_RETURN` 日期為交易日曆權威，`daily_prices` 的 `2026-10-23` 列與缺 `2025-08-01` 另案處理。
- **`TASK-20261227-012`（P2 第二階段-C-1，已合併 `2121fd0`；全量回補完成）**：提供 `price_observations` 全量 raw＋adjusted（250 檔 × `2012-01-01`～`2026-12-24`，`data_version=backfill-20261227`；012 當時 5,628,128 列、adjusted 250/250、raw 162/250）與 `FULL_BACKFILL_REPORT.md`。**`TASK-20261229-002`（raw 缺口補齊；已合併 `01a8725`）** 完成 raw 重跑（raw 250/250 檔、`price_observations` 6,627,496 列、`value IS NULL` 4,324、coverage 11,468 列；見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）。本文件 §2.3 引用的是查詢當下的部分狀態，已補記最終結果。本任務不寫 DB、不執行回補。
- **`TASK-20261226-007`（P2 第二階段-B，已合併 `89af35b`）**：`benchmark_series` 5,902 列與 3 檔試點 1,428 列；來源核實見 `docs/P2_DATA_SOURCES.md`。
- **`TASK-20261227-010`（P1 每日執行，已合併 `fd55440`）**：`twgm-sync --no-universe-refresh`；P1 觀察期已於 2026-12-30 08:16 達 `COMPLETE`（`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`；`forward_ledger` 2,193 筆）；每日盤前 automation 已暫停（`status: paused`）。
- **本任務（`TASK-20261227-013`）**：只做影響分析與設計文件；**不實作**任何切換、不改程式／測試／schema／資料／帳本、不停止 `twgm-sync`、不修正 `daily_prices`。後續實作依 §6 另立 type C/D 任務（四維驗收）。

---

## 10. 未決／限制與後續

- 本文件所有 DB 數字（除 §2.3 已補記之 002 raw 重跑最終結果與 §2.5 已更新之 2026-12-30 08:16 P1 現況外）為 **2026-12-28 14:43～14:44 +08:00** 唯讀查詢結果；`daily_prices`／`macro_series`／`benchmark_series`／`forward_ledger` 不被 012 回補修改，數字在回補期間保持有效；`price_observations` 的查詢當下部分列數已由 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md` 最終結果（6,627,496 列；raw 250/250 檔；`value IS NULL` 4,324）取代。**2026-12-30 08:16 現況**：`daily_prices` 270,780（最新 `2026-12-29`）、`daily_chips` 257,742、`forward_ledger` 2,193、DB `81b5a5fd…`。
- `pe_ratio` 非空作為 raw 快照寫入的代理已由程式碼與 3 檔數值比對佐證，但非正式 basis 欄位；正式切換不得依賴此代理分類舊列。
- 尚未量化「混口徑對 v2-baseline 每個分數的實際影響幅度」——需階段 2 以新 `model_version` 重跑比較（P3／P4 閘門），本任務不做。
- 事件表（停牌／下市／漲跌停／除權息）、`tw_macro_history.csv` 核實、`universe_stocks` 與 `config/frozen_pool_v4.json` 差異皆屬 P2 其餘項目（另案）。
- 官方資料（TWSE／TPEx／Yahoo）的使用條款、速率與修訂政策仍多為 UNKNOWN（見 `docs/P2_DATA_SOURCES.md` §6）。
- 模型／策略仍 **NOT VERIFIED**；本設計文件不代表策略有效，也不代表資料已修正。
