# DATA_DICTIONARY｜tw-gravity-momentum

依據：`src/tw_gm/db/schema.sql`（追蹤版本，2026-12-21 `d3a2f37`；TASK-20261226-003 新增 `price_observations`、`benchmark_series` 兩表，舊表定義未改）與舊 `HANDOFF.md`（2026-12-22）、`plan_v4.md` §3 的實測摘要。本文件只列 schema 定義與交接記載的資料現況；**新 repo 於 2026-12-26 onboarding 時沒有 `data/tw_gm.sqlite`，未重新量測筆數（時點：onboarding 當時）**。新表起初僅以合成資料測試；正式 DB 由合併後 Integrator 以 `scripts/restore_p2_database.py` 還原舊 DB 副本並套用新表（TASK-20261226-005；本機 `data/tw_gm.sqlite`、不進 Git）。`TASK-20261226-007`（P2 第二階段-B，已合併 merge `89af35b`）新增來源核實文件 `docs/P2_DATA_SOURCES.md` 與回補 CLI `scripts/backfill_p2_data.py`（官方報酬指數 `benchmark` 模式、個股 raw／adjusted `prices` 模式）；**合併後已由 Integrator 在 canonical `main` 完成實際回補**（`benchmark_series` 5,902 列、`price_observations` 試點 1,428 列、`reports/coverage.csv` 9,492 列；見 §11～§13 與任務 `evidence/DATA_BACKFILL_REPORT.md`）。`TASK-20261227-012`（P2 第二階段-C-1，type D；Owner 2026-12-27 核准 SPEC；Owner 2026-12-28 驗收並核准合併；已合併 `2121fd0`）為全量 250 檔回補的程式／文件製作與合併後實際回補（012 當時：`price_observations` 5,628,128 列、adjusted 250/250、raw 162/250 `PARTIAL`）；`TASK-20261229-002`（raw 缺口補齊；type D；Owner 2026-12-29 核准 SPEC、驗收並核准合併；已合併 `01a8725`）修正 TPEx 日期 `*` 後綴解析並完成合併後 raw 重跑：raw **250/250 檔**、`price_observations` **6,627,496 列**、`value IS NULL` 4,324、coverage **11,468 列**（見 §11、§13 與 `docs/P2_DATA_SOURCES.md` §8、`TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）；`TASK-20261229-003` 文件同步更新至 2026-12-30 08:16 現況（P1 `COMPLETE`、`daily_prices` 270,780、`forward_ledger` 2,193 筆）。實際結果見 §11、§13 與 `docs/P2_DATA_SOURCES.md` §8、`TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`。

符號：PK = 主鍵；NOT NULL 表示必填；「現況」除 §11～§13 註明合併後實測者外，為舊環境 2026-12-21/22 量測，非本 repo 重測。

## 1. `universe_stocks`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker` PK | TEXT | 股票代號 |
| `name` | TEXT NOT NULL DEFAULT `''` | 名稱（`6806` 缺中文名） |
| `market` | TEXT NOT NULL DEFAULT `'TWSE'` | 上市 `TWSE`／上櫃 `TPEx` |
| `sector_key` | TEXT NOT NULL DEFAULT `'other'` | 產業群組（`config/sector_mapping.yaml`） |
| `is_core_pool` | INTEGER NOT NULL DEFAULT 0 | 是否核心池 |
| `is_watchlist` | INTEGER NOT NULL DEFAULT 0 | 觀察名單 |
| `is_attention` | INTEGER NOT NULL DEFAULT 0 | 注意 |
| `updated_at` | TEXT NOT NULL | 更新時間 |

現況：296 檔；核心 250（上市 189 = 非金融 175 + 金融 14；上櫃 61）。缺已下市股（倖存者偏差）。`2851 中再保` 在核心池誤歸 `other`（未入 14 檔金融）；`5871 中租-KY` 在 `other`。

## 2. `daily_prices`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker`、`trade_date` PK | TEXT | 股票、交易日 |
| `open`、`high`、`low` | REAL | 開高低（口徑隨來源混用） |
| `close` NOT NULL | REAL | 收盤（**yfinance 還原價與 TWSE/TPEx 未還原價混寫；無來源、無 raw/adj 欄位**） |
| `volume` | REAL | 成交量 |
| `turnover_twd` | REAL | 成交金額 |
| `pe_ratio`、`pb_ratio`、`dividend_yield` | REAL | 估值（PE/PB 僅約 774～810 筆非空，僅近期快照） |

現況（2026-12-30 08:16；2026-12-30 08:15 盤前同步完成）：`2022-12-15`～`2026-12-29`（270,780 列；同步新增 `2026-12-29` 250 列，270,530 → 270,780；12-21 277 列、12-22～12-24、12-28、12-29 各 250 列；最新 `2026-12-29`；`2026-12-30` 收盤尚未同步）。TASK-20261226-003（P2 第一階段）已新增獨立新表 `price_observations`（見 §11）承載 raw／adjusted 分離的價格觀測；**舊 `daily_prices` 原樣保留，不刪除、不改寫、不回填，也不把舊 `close` 猜成 raw 或 adjusted**，既有讀取者（模型／回測／CLI）尚未切換到新表。

- **交易日曆差異（`TASK-20261227-011` 查證，2026-12-27；詳見 `docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7）**：
  - `2026-10-23` 為**颱風休市非交易日**（TWSE 官方新聞稿：薔琵颱風、臺北市政府停止上班），但 `daily_prices` **有 285 列**——全部 `volume=0`、`turnover_twd=0`、`open=high=low=close`（等於 10-22 收盤）、`pe_ratio` 為 NULL；與 Yahoo `auto_adjust=True` 對 10-23 回傳的平坦零成交量列一致（`_extract_ohlcv` 只跳過 `close <= 0`）。**未修正、未刪除**。
  - `2026-10-26`（光復節補假）、`2026-12-25`（行憲紀念日）為官方休市日，`daily_prices` 無列（與官方一致）。
  - `daily_prices` **缺官方交易日 `2025-08-01`**（TWSE `MFI94U` 52,997.73、`STOCK_DAY` 2330 有交易；`daily_chips` 當日 270 列），原因 **UNKNOWN**；**未修正**。
  - 因此 `daily_prices` distinct `trade_date` **不是**官方交易日曆（同時多 1 個非交易日、少 1 個官方交易日）；P2-C 應以官方 `benchmark_series` `TAIEX_TOTAL_RETURN` 日期為交易日曆（`docs/P2_DATA_SOURCES.md` §7.4），`daily_prices` 不得作唯一日曆來源。
- **舊口徑處理與讀取者切換設計（`TASK-20261227-013`，設計、未實作）**：讀寫者完整盤點、舊口徑混寫證據（`pe_ratio` 分布、`2330` 跨日口徑變換等）、方案 A／B／C 比較、5 階段切換計畫與 L3 待決清單見 **`docs/P2_PRICE_MIGRATION_PLAN.md`**。該文件為設計；讀取者尚未切換、`daily_prices` 尚未修正、`twgm-sync` 仍寫入混口徑 `daily_prices`。

## 3. `daily_chips`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker`、`trade_date` PK | TEXT | |
| `foreign_net`、`trust_net`、`dealer_net` | REAL DEFAULT 0.0 | 三大法人買賣超 |
| `margin_balance`、`margin_change` | REAL（change DEFAULT 0.0） | 融資餘額／變動 |
| `short_balance` | REAL | 融券餘額 |
| `day_trade_ratio` | REAL | 當沖比（**現況 0 筆非空**） |
| `gov_bank_est_net` | REAL DEFAULT 0.0 | 八大官股估算（**現況 0 筆非零**；缺值不得推定或填 0） |

現況（舊環境 2026-12-21 量測）：2022-12-15～2026-12-18（277 檔）；`margin_balance` 224,978 筆。canonical 2026-12-30 08:16 現況：257,742 列、最新 `2026-12-29`（2026-12-30 08:15 同步新增 `2026-12-29` 195 列；`2026-12-23` 籌碼未補，屬既有行為）。TPEx 籌碼歷史覆蓋率偏低。注意 `DEFAULT 0.0` 欄位不得被當成實際觀測值。

## 4. `monthly_revenues`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker`、`rev_month` PK | TEXT | 股票、營收月份 |
| `publish_date` NOT NULL | TEXT | 目前僅推定公布日，無原始首發／修訂版本 |
| `revenue` NOT NULL | REAL | 月營收 |
| `yoy_pct`、`mom_pct` | REAL | 年增／月增 |

現況：2022-12～2026-11（296 檔）。

## 5. `quarterly_financials`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker`、`fiscal_quarter` PK | TEXT | |
| `publish_date` NOT NULL | TEXT | 僅單一版本，無修訂歷程與真實公告時間戳 |
| `eps`、`bvps` | REAL | 每股盈餘／淨值 |
| `gross_margin`、`op_margin`、`net_margin` | REAL | 三率 |
| `roe`、`asset_turnover`、`equity_multiplier` | REAL | 杜邦拆解 |
| `fcf_per_share`、`debt_ratio` | REAL | 每股自由現金流、負債比 |

現況：2022Q4～2026Q3（251 檔）。

## 6. `macro_series`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `series_id`、`trade_date` PK | TEXT | 序列代號、日期 |
| `value` NOT NULL | REAL | 數值 |

現況：美股／匯率多為 1,000+ 筆（`MU` 已補齊 1,001 筆）；TW 總經 46 筆（2023-02～2026-11）。`config/tw_macro_history.csv` 數字屬近似基線，需逐筆對照國發會／央行官方來源（P2）。未來日期與預設值寫入已移除。

## 7. `prediction_ledger` / `prediction_outcomes`（legacy）

舊版預測帳本：`run_id × ticker` 主鍵；`as_of_date`、`regime_label`、`regime_probs_json`、`scenario_json`、`entry_price`、`fair_value_mid`、`fundamental_score`、`momentum_score`、`policy_guard_score`、`composite_score`、`recommended_weight`、`expected_direction`、`factor_breakdown_json`、`model_version DEFAULT 'legacy'`、`is_forward_evidence DEFAULT 0`。`prediction_outcomes` 有 `FOREIGN KEY ... ON DELETE CASCADE`。現況 120 筆 legacy，非前瞻證據；不得刪除。

## 8. `forward_ledger`（v4 / P1，append-only）

| 欄位 | 型別／預設 | 說明 |
| --- | --- | --- |
| `record_id` PK | TEXT | 紀錄 ID |
| `run_id` | TEXT NOT NULL | 執行 ID |
| `as_of_date` | TEXT NOT NULL | 決策日（盤前） |
| `model_version` | TEXT NOT NULL | 例如 `v2-baseline` |
| `data_version` | TEXT NOT NULL | 資料版本（僅紀錄欄位，不入唯一鍵） |
| `horizon_days` | INTEGER NOT NULL | 20 / 60 / 252 |
| `record_type` | TEXT CHECK `decision`/`missed` | 決策或如實記漏跑 |
| `recorded_at` | TEXT NOT NULL | +08:00 時間戳，須 09:00 前 |
| `ticker` | TEXT NOT NULL | |
| `pool_tier` | TEXT DEFAULT `primary_twse_nonfin` | 池分層 |
| `sector_key`、`regime_label` | TEXT DEFAULT `''` | |
| `regime_probs_json`、`scenario_json` | TEXT DEFAULT `{}` | |
| `tw_data_cutoff`、`us_data_cutoff`、`macro_data_cutoff` | TEXT | 台股 ≤ T-1、美股 < T（含清晨收盤） |
| `missing_flags_json` | TEXT DEFAULT `[]` | 缺漏標記；禁填假值 |
| `code_sha256`、`data_sha256`、`config_sha256` | TEXT NOT NULL | 完整性 |
| `entry_basis` | TEXT DEFAULT `decision_session_open` | 進場口徑 |
| `raw_close`、`fair_value_mid` | REAL | |
| `module_g`、`module_f`、`module_dp_a`、`module_b`、`module_t`、`module_m`、`module_e`、`score_h` | REAL | v4 模組欄位；`v2-baseline` 須 NULL |
| `composite_score`、`recommended_weight` | REAL | |
| `expected_direction` | INTEGER | |
| `factor_breakdown_json` | TEXT DEFAULT `{}` | |
| `previous_sha256`、`entry_sha256` | TEXT NOT NULL | 雜湊鏈 |
| **UNIQUE** | `(as_of_date, model_version, horizon_days, ticker)` | 唯一鍵 |

索引：`(as_of_date, model_version, horizon_days)`。Trigger：`trg_fwd_ledger_no_update`、`trg_fwd_ledger_no_delete`。鏡像：`ledger/forward_ledger.jsonl`、`ledger/daily_head.json`（本機資料檔，`.gitignore` 排除、不進 Git／交接包；以 `scripts/import_forward_ledger_export.py` 受控匯入，基線見 `ledger/formal_ledger_baseline.json`；合併後由 Integrator 在 canonical `ledger/` 執行匯入）。SQLite 表還原由 `scripts/restore_p2_database.py`（TASK-20261226-005）以唯讀備份舊 DB 並逐筆驗證 `previous_sha256`／`entry_sha256` 鏈與 canonical JSONL 一致；合併後由 Integrator 執行，結果記於任務 evidence。

## 9. `forward_ledger_outcomes`

`record_id`、`horizon_days` 主鍵；`status` CHECK `settled`/`unavailable`；`missing_reason`；`entry_date`、`entry_open_price`、`eval_date`、`eval_open_price`、`actual_return`、`benchmark_return`、`excess_return`、`direction_hit`、`evaluated_at NOT NULL`、`previous_sha256 NOT NULL`、`entry_sha256 NOT NULL`；FK `record_id` → `forward_ledger.record_id` ON DELETE RESTRICT。Trigger：`trg_fwd_outcomes_no_update`、`trg_fwd_outcomes_no_delete`。

## 10. 帳本封存與舊資料

- `ledger/archive_p1_draft_daily_head.json`、`ledger/archive_p1_draft_forward_ledger.jsonl`（已追蹤）：封存 `p1-draft` 原型 250 筆，不列正式前瞻證據。
- SQLite `forward_ledger_p1_draft`：封存表，不列正式證據。
- 正式匯出檔（僅在舊工作區未提交；已由 `TASK-20261226-002` 唯讀驗證：`ok: true`、690 行、`head_matches: true`、0 errors）：`ledger/forward_ledger.jsonl`（1,401,901 bytes、690 行、sha256 `a9032eba512cb9c6…`）、`ledger/daily_head.json`（299 bytes、sha256 `bf615ce06f055a71…`）。完整數值（sha256、bytes、鏈頭、唯一鍵數、維度筆數）記於 `ledger/formal_ledger_baseline.json`（進 Git）；`TASK-20261226-004` 新增 `scripts/import_forward_ledger_export.py` 受控匯入（先比對基線、呼叫驗證器、拒絕覆寫、暫存＋原子 rename）。合併後兩檔位於 canonical `ledger/`（`.gitignore` 排除、不進 Git）。`TASK-20261226-005` 新增 `scripts/restore_p2_database.py`：唯讀快照舊 DB 至暫存檔（不改來源）、`integrity_check`、套用 `schema.sql` 新增表、比對 `forward_ledger` SQLite 鏈與 canonical JSONL／head、拒絕覆寫、原子放置；合併後由 Integrator 在 canonical `main` 執行，SQLite 還原結果以任務 evidence 為準。

## 11. `price_observations`（P2 新增，TASK-20261226-003）

價格觀測表：同一 ticker／日／欄位可同時保存不同口徑（raw／adjusted）、來源與版本；只新增表，不動舊 `daily_prices`。`TASK-20261226-007` 新增回補 CLI `scripts/backfill_p2_data.py prices` 與模組 `src/tw_gm/data/price_backfill.py`（來源核實見 `docs/P2_DATA_SOURCES.md`），合併（merge `89af35b`）後已由 Integrator 在 canonical `main` 完成 3 檔（`2330`、`2317`、`2881`）× 最近 60 交易日（`end = 2026-12-22`）的 raw＋adjusted 試點：**1,428 列**（`2026-09-24`～`2026-12-22`；raw/twse 708 列＝3 檔 × 59 日 × 4 欄、adjusted/yahoo 720 列＝3 檔 × 60 日 × 4 欄；`data_version=backfill-20261227`；`value IS NULL` 0 列、`available_at` 全 NULL；raw 各少 `2026-10-23` 1 日，未補值）。詳見任務 `TASK-20261226-007/evidence/DATA_BACKFILL_REPORT.md`。`TASK-20261227-011`（2026-12-27 唯讀查證）於 §2／§11／§12／§13 加註交易日曆差異（`2026-10-23` 為颱風休市非交易日、`2025-08-01` 為 `daily_prices` 缺口），未改資料；詳見 `docs/TRADING_CALENDAR_NOTES.md`。

| 欄位 | 型別／預設 | 說明 |
| --- | --- | --- |
| `ticker`、`trade_date`、`field`、`basis`、`source`、`data_version` | **PK** | `field` CHECK `open`/`high`/`low`/`close`；`basis` CHECK `raw`/`adjusted` |
| `value` | REAL（可 NULL） | 缺值／停牌保留 NULL，**不得以 0 代替**；原因放 `quality_flags_json` |
| `source`、`source_field` | TEXT NOT NULL／DEFAULT `''` | 來源與來源欄名（見下方來源代號） |
| `data_version`、`fetched_at` | TEXT NOT NULL | 資料版本、抓取時間（必填；`fetched_at` 為 `+08:00`） |
| `adjustment_method` | TEXT NOT NULL DEFAULT `'unknown'` | raw 為 `none`；Yahoo adjusted 為 `yahoo_adj_close_ratio`（見下） |
| `available_at` | TEXT（可 NULL） | 時點語義用；回補時無法核實 → 一律 NULL |
| `quality_flags_json` | TEXT NOT NULL DEFAULT `'[]'` | 缺值原因／品質標記（JSON 陣列） |

索引：`idx_price_obs_date (trade_date)`、`idx_price_obs_source (source, data_version)`。

回補來源代號與口徑（`TASK-20261226-007`，實際查證於 2026-12-27，詳見 `docs/P2_DATA_SOURCES.md`）：

| basis | `source` | 實際端點 | `source_field` 例 | `adjustment_method` | 說明 |
| --- | --- | --- | --- | --- | --- |
| `raw` | `twse` | TWSE `STOCK_DAY` 月檔（`rwd/zh/afterTrading/STOCK_DAY`） | `開盤價`／`最高價`／`最低價`／`收盤價` | `none` | 上市原始成交價（未還原）；`註記` 非空記 `twse_note:<註記>` |
| `raw` | `tpex` | TPEx `tradingStock` 月檔（`www/zh-tw/afterTrading/tradingStock`） | `開盤`／`最高`／`最低`／`收盤` | `none` | 上櫃原始成交價（未還原）；日期欄尾端可能帶 `*`（例 `104/07/22*`），解析時僅剝除 `*`，**語義未經查證**（`TASK-20261229-002`，已合併 `01a8725` 並完成 raw 重跑；見 `docs/P2_DATA_SOURCES.md` §8.5） |
| `adjusted` | `yahoo` | `yfinance` `Ticker.history(auto_adjust=False, actions=True)`（`.TW`／`.TWO`） | `Adj Close`（close）；`Open*Adj Close/Close` 等（open/high/low） | `yahoo_adj_close_ratio` | Yahoo 向後調整；**非 point-in-time**、非可成交價 |

- `data_version` 範例：`backfill-20261227`（預設＝`backfill-`＋擷取日；可用 `--data-version` 指定）。同一 data_version 重跑為 upsert（不重複列）；不同 data_version 各自保存。
- `quality_flags_json` 例：`["missing_source_value"]`（來源缺值，value 為 NULL）、`["twse_note:除息"]`、adjusted 列固定含 `adjusted_not_point_in_time`，若 `Adj Close != Close` 再加 `adjusted_for_subsequent_corporate_actions`，缺 Adj Close 加 `missing_adj_close`。
- **全量回補實際結果（`TASK-20261227-012`，type D；Owner 2026-12-27 核准 SPEC；Owner 2026-12-28 驗收並核准合併；已合併 `2121fd0`；合併後於 2026-12-28 14:35:38～2026-12-29 00:28:11 執行，9.88 小時；**012 完成當時**結果——raw 缺口後續已由 `TASK-20261229-002` 補齊，見下）**：
  - 對象：canonical `universe_stocks WHERE is_core_pool=1` 共 **250 檔**（TWSE 195 → TPEx 55，各市場內依代號），分 **10 批 × 25 檔**；清單存 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-012/evidence/ticker_batches.json`（與當下核心池逐檔一致）。實際以 `--tickers-file <path>`（每行一個 4 位數代號，`#` 註解、空白略過；與 `--tickers` 互斥；沿用 `parse_ticker_list` 驗證）分批執行。
  - 參數：`--start 2012-01-01`（Owner 已確認維持）～ `--end 2026-12-24`（`benchmark_series` `TAIEX_TOTAL_RETURN` 當時最新官方交易日）；`--sources raw,adjusted`；`--data-version backfill-20261227`；`--sleep-sec 0.8`（未降低）。重試 144 對（全 raw）各 1 次 → 55 成功、89 仍失敗。
  - **012 當時實際分組（`TASK-20261227-012/evidence/postcheck.json`）**：合計 **5,628,128 列**（回補前 1,428）——

    | basis | source | data_version | 列數 | distinct ticker | 最早日 | 最晚日 |
    | --- | --- | --- | ---: | ---: | --- | --- |
    | adjusted | yahoo | backfill-20261227 | 3,390,628 | 250 | 2012-01-02 | 2026-12-24 |
    | raw | twse | backfill-20261227 | 1,666,532 | 123 | 2012-01-02 | 2026-12-24 |
    | raw | tpex | backfill-20261227 | 570,968 | 39 | 2012-01-02 | 2026-12-24 |

  - 欄位與旗標：每檔每 basis 4 欄位齊全（`dates_with_not_4_fields = 0`、`tickers_missing_field_sets = 0`）；`value IS NULL` **3,228 列**（raw twse 172＋raw tpex 3,056；來源 `--`／空白，`quality_flags_json` 含 `missing_source_value`，未補 0）；`available_at` 非 NULL **0 列**（全 NULL）；`adjustment_method` adjusted/yahoo `yahoo_adj_close_ratio`（3,390,628 列）、raw/twse／tpex `none`（1,666,532／570,968 列）；`source_field` raw/twse `開盤價/最高價/最低價/收盤價`、raw/tpex `開盤/最高/最低/收盤`、adjusted/yahoo `Open*Adj Close/Close` 等。
  - **（012 當時）`PARTIAL`（raw 162/250 檔）**：raw 88 檔完全無資料——TWSE 72 檔（`response is not valid JSON` 間歇性節流／逾時；重試後仍失敗 TWSE 共 73 檔含 `2881`）＋TPEx 16 檔（日期欄 `*` 後綴如 `104/07/22*`，`price_backfill.py` 既有解析限制）；另 `2881` 僅有 007 試點 59 日 raw（本次 raw 失敗）。重試後仍失敗 89 對全為 raw（TWSE 73 檔＋TPEx 16 檔）；不替代來源、不填 0。清單見 `FULL_BACKFILL_REPORT.md` §5。**（後續由 `TASK-20261229-002` 補齊，見下。）**
  - 日期覆蓋（012 當時；以 `benchmark_series` `TAIEX_TOTAL_RETURN` 官方日曆 `2012-01-01`～`2026-12-24` 共 3,663 日為預期）：raw 有資料 162 檔中 116 檔 3,663 日全到、46 檔部分（多為新上市；`2881` 僅 59 日、`2317` 缺 6 日、`2327` 缺 49 日）；adjusted 196 檔 3,654 日（＝3,663 − 17 共同缺日：14 個舊制週六補行交易日＋`2019-09-09`、`2021-04-06`、`2025-08-01`）＋8 個 Yahoo 額外平日（含 `2026-10-23` 平坦列 1,000 列）。
  - 驗證（012 當時）：`PRAGMA integrity_check` = `ok`；`daily_prices`、`benchmark_series`、`forward_ledger`、`universe_stocks` 與備份逐列相同；`twgm-coverage` 重跑退出碼 0（見 §13）；DB 回補後 `59474601…`（1,747,779,584 B）。詳見 `TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`、`postcheck.json`、`coverage_summary.txt`。
  - **raw 重跑實際結果（`TASK-20261229-002`，type D；Owner 2026-12-29 核准 SPEC、驗收並核准合併；已合併 `01a8725`；2026-12-29 11:40:17～19:17:02，7 小時 36 分 45 秒＝27,405 秒）**：**Owner 2026-12-29 選擇 (a)**——修正 `price_backfill.py` 的 TPEx 日期 `*` 後綴解析（僅剝除尾端 `*` 供日期解析，語義未經查證）後，以 `--sources raw --sleep-sec 1.5 --start 2012-01-01 --end 2026-12-24 --data-version backfill-20261227` 分 19 批（TPEx 4 批 × 4 檔、TWSE 15 批 × 5 檔，最後 1 批 3 檔；每批新程序）重跑 89 對失敗 raw（TWSE 73 檔＋TPEx 16 檔）：**89/89 成功、0 重試、殘餘 0**；19 批全部 `ok: true`、退出碼 0、`rows_written` 合計 999,604；未觸發保護窗。
    - **現況分組（`TASK-20261229-002/evidence/postcheck.json`，2026-12-29 19:18）**：合計 **6,627,496 列**（5,628,128 → +999,368）：

      | basis | source | data_version | 列數 | distinct ticker | 最早日 | 最晚日 | 002 前 |
      | --- | --- | --- | ---: | ---: | --- | --- | --- |
      | adjusted | yahoo | backfill-20261227 | 3,390,628 | 250 | 2012-01-02 | 2026-12-24 | 3,390,628／250（不變） |
      | raw | twse | backfill-20261227 | 2,531,972 | 195 | 2012-01-02 | 2026-12-24 | 1,666,532／123 |
      | raw | tpex | backfill-20261227 | 704,896 | 55 | 2012-01-02 | 2026-12-24 | 570,968／39 |

    - **raw 250/250 檔**（新補 88 檔＋`2881` 由 007 試點 59 日／236 列補齊至 3,663 日／14,652 列，同版本 upsert、`fetched_at` 更新）；既有 raw 列缺失 0、變更 0、新增 0；adjusted 缺失／新增／變更 0。
    - 欄位與旗標：每檔每 basis 4 欄位齊全（0 組不完整）；`value IS NULL` **4,324 列**（raw tpex 3,116＝779 日 ×4 欄；raw twse 1,208＝302 日 ×4 欄；全部 `quality_flags_json` 含 `missing_source_value`；較 012 時 3,228 列 +1,096，全部落在本次 89 檔，最大宗 `3701` 220 日；**未填 0、未替代來源**）；`available_at` 非 NULL 0 列（全 NULL）。
    - 日期覆蓋（僅報告，不補值；官方日曆 `benchmark_series` `TAIEX_TOTAL_RETURN` `2012-01-02`～`2026-12-24` 共 3,663 日）：89 檔中 **29 檔**完整 3,663 日、**45 檔**缺漏僅在該檔首筆 raw 日期之前（上市前，屬預期）、**15 檔**區間內有少量缺漏（合計 236 ticker-day，最大 `3701` 121 日；清單見 `RAW_GAP_REPORT.md` §5）；全部 250 檔 raw 整體：145 檔無缺漏官方日、105 檔有缺漏（多為上市前）；非交易日（`2026-10-23`、`2026-10-26`、`2026-12-25`）不列缺漏；raw 無官方日曆以外日期。
    - 其他表與完整性：其他 12 表（**2026-12-29 19:18 時點**：`daily_prices` 270,530 最新 `2026-12-28`、`benchmark_series` 5,902 最新 `2026-12-24`、`forward_ledger` 1,443、`universe_stocks` 315／核心 250、`daily_chips` 257,547、`macro_series` 13,294）與備份逐列相同；`PRAGMA integrity_check` = `ok`；JSONL `fd164a1a…`／head `8972274b…` 不變；DB `2e0dc334…`（1,748,942,848 B）→ **`d7032056…`（1,972,736,000 B）**；備份 `b867a355…`。**（2026-12-30 08:16 現況：`daily_prices` 270,780、`daily_chips` 257,742、`forward_ledger` 2,193、DB `81b5a5fd…`；見 §2、§3 與 `docs/P1_OBSERVATION.md` §2。）** 詳見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`、`postcheck.json`、`coverage_summary.txt`。
- **限制**：`daily_prices` 舊口徑（raw／adjusted 混寫、無來源）未修正，讀取者（模型／回測／CLI）尚未切換到 `price_observations`；raw 250/250 檔已補齊（`TASK-20261229-002` 合併後重跑完成），但 `value IS NULL` 4,324 列與 15 檔區間內少量缺漏（合計 236 ticker-day）保留如實、未補值；adjusted 價格的時點語義限制見 `docs/P2_DATA_SOURCES.md` §3.3。
- **交易日曆註記（`TASK-20261227-011`，2026-12-27）**：raw 各少 `2026-10-23` 1 日**是正確的**——10-23 為颱風休市非交易日（官方新聞稿，見 `docs/TRADING_CALENDAR_NOTES.md`），不是 TWSE 資料缺漏；adjusted／yahoo 在 `2026-10-23` 的 12 列（3 檔 × 4 欄，`close` 等於 10-22）是 Yahoo 回傳的平坦零成交量列（非真實交易，仍標 `adjusted_not_point_in_time`）。`TASK-20261226-007` 報告的 `missing_dates: ["2026-10-23"]` 係以 `daily_prices` 日期作日曆 proxy 所致；P2-C 的 `missing_dates` 應以官方交易日曆（建議 `benchmark_series` `TAIEX_TOTAL_RETURN`）計算。全量回補後 adjusted／yahoo 在 `2026-10-23` 共 1,000 列（250 檔 × 4 欄平坦列），raw 無此日列。

存取（`src/tw_gm/db/repository.py`）：
- `upsert_price_observations(rows)`：只寫新表（`INSERT ... ON CONFLICT ... DO UPDATE`）；先驗證 `field`／`basis` 值域與必填欄位，非法值整批拒絕（`ValueError`）；NaN／None → NULL。
- `load_price_observations(ticker=None, start_date=None, end_date=None, basis=None, field=None, source=None, data_version=None)`：只讀新表，**不 fallback 到 `daily_prices`**；`basis=None` 時不猜測，回傳所有 basis 並保留 `basis` 欄位，由呼叫者明確篩選。
- **讀取者切換設計（`TASK-20261227-013`，設計、未實作）**：`price_observations` **尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表讀取）**（模型／回測／帳本／Dashboard 仍讀 `daily_prices` 與 `macro_series.^TWII`）；影響分析、方案比較與分階段切換計畫見 `docs/P2_PRICE_MIGRATION_PLAN.md`。Owner 2026-12-30 已對 Q-P2C2-01～09 決策（`DECISIONS.md` D-016）；階段 1 為唯讀介面＋比對報告，**讀取者仍未切換**。
- **唯讀介面（`TASK-20261230-001`；P2-C-2 階段 1；`src/tw_gm/data/price_panel.py`）**：
  - `official_trading_calendar(conn, series_id="TAIEX_TOTAL_RETURN", start_date=None, end_date=None) -> list[str]`：只查 `benchmark_series` 該 `series_id` 的 distinct `trade_date`（排序、可選日期範圍）；拒絕 `^TWII`／`TWII`（`ValueError`）；`start_date`／`end_date` 以 `validate_iso_date` 驗證；空結果回傳 `[]`。
  - `load_price_panel(conn, *, basis, data_version, fields=("open", "high", "low", "close"), tickers=None, start_date=None, end_date=None, series_id="TAIEX_TOTAL_RETURN") -> pd.DataFrame`：**只讀** `price_observations`＋`benchmark_series`，**不讀 `daily_prices`、不 fallback**；`basis`（`raw`／`adjusted`）與 `data_version`（非空字串；現值 `backfill-20261227`）**必填、不猜測、不預設最新版本**；`fields` 為 `open/high/low/close` 非空子集且不得重複；`tickers=None` 取該 basis＋data_version（日期範圍內）實際出現的 ticker（排序）；`start_date`／`end_date` 未給時取該範圍 observations 的最小／最大 `trade_date`；輸出寬表一列一 `(ticker, trade_date)`，網格為 tickers × 官方交易日曆（`benchmark_series`），官方日曆以外的 observations 不進面板，日曆內無 observation 或 `value IS NULL` → `NaN`（不填 0）；同 `(ticker, trade_date, field)` 多來源同值合併、非 NULL 值衝突 → `ValueError`；`available_at` 全 NULL 不輸出；欄位僅 OHLC、**無 volume**；僅 SELECT、不寫入、不 commit。
- **唯讀比對工具（`TASK-20261230-001`；`src/tw_gm/validation/price_comparison.py`＋`scripts/compare_price_sources.py`）**：以 `file:...?mode=ro&immutable=1` 唯讀開啟 DB（不寫 DB／ledger、不產生 sidecar）；參數 `--db`、`--data-version`（預設 `backfill-20261227`）、`--series-id`（預設 `TAIEX_TOTAL_RETURN`）、`--out-dir`（預設 `reports/price_comparison/`，gitignored）、`--sample-limit`（預設 20）；輸出 `comparison_summary.json`、`PRICE_COMPARISON_REPORT.md`、樣本 CSV（`mismatches_daily_vs_raw_close.csv`、`mismatches_daily_vs_adjusted_close.csv`、`calendar_diff.csv`、`null_raw_summary.csv`，每類 ≤ `sample_limit` 列；不輸出全量 CSV）。報告涵蓋總覽、日曆差異、`2026-10-23` 異常、`2025-08-01` 缺列、`daily_prices` vs raw／adjusted 比對（close 與 open/high/low 彙總；相等容差 `abs(diff) <= 1e-9`）、2330 除權息樣例（`2026-12-01`、`2026-12-09`；12-10 起 raw＝adjusted）、raw `value IS NULL` 摘要、覆蓋摘要（對官方日曆；與 `RAW_GAP_REPORT.md` 對照）、限制與結論（不下策略結論）。本工具只描述差異，**不改變任何讀取者或資料**；合併後比對結果存 `ai-factory/tasks/tw-gravity-momentum/TASK-20261230-001/evidence/price_comparison/`。

## 12. `benchmark_series`（P2 新增，TASK-20261226-003）

大盤基準序列（含息報酬指數）儲存表。`TASK-20261226-007` 新增官方報酬指數回補：`scripts/backfill_p2_data.py benchmark` 與模組 `src/tw_gm/data/taiex_total_return.py`，來源為臺灣證券交易所官方「發行量加權股價報酬指數」月檔端點 `https://www.twse.com.tw/rwd/zh/TAIEX/MFI94U?response=json&date=YYYYMM01`（實際查證 2026-12-27；歷史自 2003-01 起，每曆月 1 次請求；詳見 `docs/P2_DATA_SOURCES.md`）。合併（merge `89af35b`）後已由 Integrator 在 canonical `main` 完成實際回補：**`TAIEX_TOTAL_RETURN` 5,902 列**（`2003-01-02`～`2026-12-24`；`source=twse_taiex_total_return`、`data_version=twse_mfi94u-20261227`、value 無 NULL、含 `TWII` 0 列；288/288 月成功、errors `[]`）。`twgm-sync` 不更新此表（最新仍 `2026-12-24`）。詳見任務 `TASK-20261226-007/evidence/DATA_BACKFILL_REPORT.md`。

| 欄位 | 型別／預設 | 說明 |
| --- | --- | --- |
| `series_id`、`trade_date`、`source`、`data_version` | **PK** | 建議 `TAIEX_TOTAL_RETURN`（臺灣證券交易所發行量加權股價報酬指數，含息） |
| `value` | REAL（可 NULL） | 缺值保留 NULL，不得以 0 代替 |
| `fetched_at` | TEXT NOT NULL | 抓取時間 |
| `quality_flags_json` | TEXT NOT NULL DEFAULT `'[]'` | 品質標記 |

索引：`idx_benchmark_series_date (trade_date)`。

- 系列 ID 約定：`TAIEX_TOTAL_RETURN` 只能來自含息報酬指數；**`^TWII`／`TWII`（價格版、不含股利）不得寫入 `benchmark_series`，也不得混入 `TAIEX_TOTAL_RETURN`**（存取層與 `validate_benchmark_series_id` 直接拒絕）。
- 實際來源代號與版本（`TASK-20261226-007`）：`series_id = TAIEX_TOTAL_RETURN`、`source = twse_taiex_total_return`、`data_version` 預設 `twse_mfi94u-YYYYMMDD`（擷取日，可用 `--data-version` 覆寫）、`fetched_at` 為 `+08:00` 時間戳、`value` 為官方收盤指數點數（缺值 NULL＋`quality_flags_json`，不填 0）。同一 data_version 重跑為 upsert；不同 data_version 各自保存。交叉核對：TWSE `MI_INDEX?type=IND` 的 `報酬指數(臺灣證券交易所)` 表 `發行量加權股價報酬指數` 2026-12-22 = 89,551.66，與 MFI94U 同日值一致（2026-12-27 實測）。
- `src/tw_gm/db/benchmark.py`（離線、不連網；依 SPEC §3.2「或同風格模組」置於 `db/`，原因見任務 03_DELIVERY）：`parse_benchmark_csv(path, series_id, source, data_version, fetched_at)` 解析正規化 CSV（至少 `trade_date`、`value` 兩欄；`trade_date` 為 `YYYY-MM-DD`；`value` 空白 → NULL，不以 0 代替；缺欄／非法日期／重複日期／非數值 → `BenchmarkCsvError`，不靜默覆蓋）；`upsert_benchmark_series(repo, rows)`、`load_benchmark_series(repo, series_id, ...)`。
- **交易日曆註記（`TASK-20261227-011`，2026-12-27）**：`TAIEX_TOTAL_RETURN` 的日期集合即官方集中市場交易日曆（`MFI94U` 月檔實際日期；實測 2026-10 19 列無 10-23、無 10-26；2026-12 18 列至 12-24、無 12-25；2003-01 19 列、2005-01 21 列、2012-01 15 列、2022-12 22 列、2026-11 21 列與 `docs/P2_DATA_SOURCES.md` §1.2 一致），且能反映臨時休市（2026-10-23）。與 `daily_prices` 全期日期集合差異：`daily_prices` 有而 `benchmark_series` 無者僅 `2026-10-23`（285 列）；`benchmark_series` 有而 `daily_prices` 無者僅 `2025-08-01`。P2-C 建議以本表日期作交易日曆權威來源（`docs/P2_DATA_SOURCES.md` §7.4、`docs/TRADING_CALENDAR_NOTES.md`）。本任務未改動任何資料。
- `src/tw_gm/data/taiex_total_return.py`（`TASK-20261226-007`）：`fetch_taiex_total_return(start, end)` 逐月抓取並正規化（ROC 日期 → `YYYY-MM-DD`、去逗號）、`parse_mfi94u_month` 嚴格驗證（缺欄／非法日期／重複日期／非數值／日期不屬請求月份 → 錯誤；缺值 → NULL）、`build_benchmark_rows` 驗證 `series_id`（拒絕 `^TWII`／`TWII`）與 `+08:00` `fetched_at`、`backfill_benchmark` 經既有 `upsert_benchmark_series` 寫入並產生報告 JSON（`ok`、`mode`、`source`、`series_id`、`rows_fetched`、`rows_written`、`date_range`、`errors`、`dry_run`、`report_out`）；支援 `--dry-run`（不開 DB、不寫入）、`--start`／`--end`（預設 2003-01-01 至今日）、`--data-version`、`--report-out`。單月失敗記入 `errors`、其餘月份仍可寫入（狀態 `PARTIAL`）；全部失敗則不寫入（`FAILED`）。
- **讀取者切換設計（`TASK-20261227-013`，設計、未實作）**：`benchmark_series` **尚無模型／回測／帳本／Dashboard 的生產讀取者（僅 `twgm-coverage` 報表讀取）**（回測／帳本基準仍讀 `macro_series.^TWII`）；是否改讀 `TAIEX_TOTAL_RETURN` 與切換階段見 `docs/P2_PRICE_MIGRATION_PLAN.md`（§5–§8）。

## 13. coverage 清冊（`twgm-coverage`）

- `src/tw_gm/validation/coverage.py`：`generate_coverage(conn)` 回傳列清單；`twgm-coverage --db <sqlite> --out <csv>`（預設輸出 `reports/coverage.csv`，`reports/` 不進 Git；唯讀開啟本機 DB、不連網、不載入 `.env`）。
- CSV 欄位固定：`table_name,ticker_or_series,field,first_date,last_date,row_count,non_null_count,coverage_pct,status,note`。
- 涵蓋表：`daily_prices`（9 欄）、`daily_chips`（8 欄）、`monthly_revenues`（3 欄）、`quarterly_financials`（10 欄）、`price_observations`（依 `ticker, field, basis, source, data_version`；分組資訊寫在 `note`）、`benchmark_series`（依 `series_id, source, data_version`；`TAIEX_TOTAL_RETURN` 缺席時標 `MISSING`）、`macro_series`（依 `series_id`）。
- `coverage_pct = non_null_count / row_count * 100`（小數 2 位）；`row_count=0` 時留空並在 `note` 說明。
- `status`：`row_count=0` → `MISSING`；`non_null_count=0` → `EMPTY`；`non_null_count=row_count` → `OK`；其餘 `PARTIAL`。
- 預設值不是觀測值：`daily_chips.day_trade_ratio`、`daily_chips.gov_bank_est_net` 僅計「非 NULL 且非 0」（schema DEFAULT 0.0 不算），全為預設值時標 `EMPTY`。
- 舊表欄位（如 `daily_prices` 的價格欄）`note` 標示「舊 daily_prices 未區分 raw/adjusted（basis unknown）」；`macro_series.^TWII` 標示為價格指數、不得替代含息報酬指數。
- 正式 DB 的 `coverage.csv` 已於 `TASK-20261229-002` 合併後 raw 重跑完成後由 Integrator 在 canonical `main` 重跑（2026-12-29 19:31，退出碼 0）：`reports/coverage.csv` **11,468 列**（含表頭；`reports/` 不進 Git）。`price_observations` **OK 1,772／PARTIAL 228**（共 2,000 列＝250 raw 檔×4＋250 adjusted 檔×4；依 basis/source：adjusted/yahoo OK=1000；raw/tpex OK=148、PARTIAL=72；raw/twse OK=624、PARTIAL=156）；raw 250 個 ticker-source 群組中 4 欄全 OK **193 檔**、有 PARTIAL **57 檔**；`benchmark_series` **OK 1**（`TAIEX_TOTAL_RETURN`，`2003-01-02`～`2026-12-24`，5,902 列）。各表列數：`daily_prices` 2,835、`daily_chips` 2,520、`monthly_revenues` 945、`quarterly_financials` 3,150、`price_observations` 2,000、`benchmark_series` 1、`macro_series` 17。整體 status 分布：`daily_prices: OK=1884, PARTIAL=910, EMPTY=32, MISSING=9`；`daily_chips: OK=1670, PARTIAL=116, EMPTY=606, MISSING=128`；`monthly_revenues: OK=393, PARTIAL=552`；`quarterly_financials: OK=2465, PARTIAL=280, EMPTY=35, MISSING=370`；`price_observations: OK=1772, PARTIAL=228`；`benchmark_series: OK=1`；`macro_series: OK=17`；整體 **OK 8,202／PARTIAL 2,086／EMPTY 673／MISSING 507**（`TASK-20261227-012` 全量回補後當時為 11,116 列、OK 1,508／PARTIAL 140，已由本次取代）。摘要見 `TASK-20261229-002/evidence/coverage_summary.txt` 與 `RAW_GAP_REPORT.md` §8。
- **交易日曆注意事項（`TASK-20261227-011`，2026-12-27；未改 `coverage.py`）**：`coverage` 只以各表實際列數／非空數計算，**不含交易日曆檢查**；`daily_prices` 的 `2026-10-23` 非交易日列（`volume=0`）在 `coverage.csv` 中仍計入 `row_count`（`volume` 非空 → 不影響 `coverage_pct` 的 `OK` 判定），`daily_prices` 缺 `2025-08-01` 也不會被 `coverage` 標出。P2-C 若要以官方交易日曆計算缺口，需另加欄位或報表（屬 P2-C 設計，本任務未實作）。
- **全量回補後 coverage 重跑（`TASK-20261227-012` 已執行）**：指令 `uv run --no-sync twgm-coverage --db data/tw_gm.sqlite --out reports/coverage.csv`（退出碼 0）；`coverage.py` 未改、仍不含交易日曆檢查（同 011 註記）。摘要已寫入 `TASK-20261227-012/evidence/coverage_summary.txt` 與 `FULL_BACKFILL_REPORT.md` §9（上方列數）。
- **raw 補跑後 coverage 重跑（`TASK-20261229-002` 已執行，2026-12-29 19:31）**：指令 `uv run --no-sync twgm-coverage --db data/tw_gm.sqlite --out reports/coverage.csv`（退出碼 0）；`coverage.py` 未改、仍不含交易日曆檢查（同 011 註記）；結果見上方列數與 `TASK-20261229-002/evidence/coverage_summary.txt`（raw PARTIAL 57 檔為既有缺口：上市前／停牌／NULL 值，非本次新引入）。
- **讀取者切換設計（`TASK-20261227-013`，設計、未實作）**：`coverage` 目前只讀各表現況，不含交易日曆檢查；若切換後要以官方交易日曆計算缺口、或標記 `daily_prices` 為 legacy，屬後續任務設計，見 `docs/P2_PRICE_MIGRATION_PLAN.md`（§3、§6 階段 4）。
