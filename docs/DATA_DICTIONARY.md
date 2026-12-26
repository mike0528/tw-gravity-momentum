# DATA_DICTIONARY｜tw-gravity-momentum

依據：`src/tw_gm/db/schema.sql`（追蹤版本，2026-12-21 `d3a2f37`）與舊 `HANDOFF.md`（2026-12-22）、`plan_v4.md` §3 的實測摘要。本文件只列 schema 定義與交接記載的資料現況；**新 repo 於 2026-12-26 onboarding 時沒有 `data/tw_gm.sqlite`，未重新量測筆數**。

符號：PK = 主鍵；NOT NULL 表示必填；「現況」為舊環境 2026-12-21/22 量測，非本 repo 重測。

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

現況：2022-12-15～2026-12-21（970 日）。P2 預計拆出 `raw_close`／`adj_close`（尚未實作；設計提案見舊 TASK-20261222-002）。

## 3. `daily_chips`

| 欄位 | 型別 | 說明 |
| --- | --- | --- |
| `ticker`、`trade_date` PK | TEXT | |
| `foreign_net`、`trust_net`、`dealer_net` | REAL DEFAULT 0.0 | 三大法人買賣超 |
| `margin_balance`、`margin_change` | REAL（change DEFAULT 0.0） | 融資餘額／變動 |
| `short_balance` | REAL | 融券餘額 |
| `day_trade_ratio` | REAL | 當沖比（**現況 0 筆非空**） |
| `gov_bank_est_net` | REAL DEFAULT 0.0 | 八大官股估算（**現況 0 筆非零**；缺值不得推定或填 0） |

現況：2022-12-15～2026-12-18（277 檔）；`margin_balance` 224,978 筆。TPEx 籌碼歷史覆蓋率偏低。注意 `DEFAULT 0.0` 欄位不得被當成實際觀測值。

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

索引：`(as_of_date, model_version, horizon_days)`。Trigger：`trg_fwd_ledger_no_update`、`trg_fwd_ledger_no_delete`。鏡像：`ledger/forward_ledger.jsonl`、`ledger/daily_head.json`（皆未匯入新 repo）。

## 9. `forward_ledger_outcomes`

`record_id`、`horizon_days` 主鍵；`status` CHECK `settled`/`unavailable`；`missing_reason`；`entry_date`、`entry_open_price`、`eval_date`、`eval_open_price`、`actual_return`、`benchmark_return`、`excess_return`、`direction_hit`、`evaluated_at NOT NULL`、`previous_sha256 NOT NULL`、`entry_sha256 NOT NULL`；FK `record_id` → `forward_ledger.record_id` ON DELETE RESTRICT。Trigger：`trg_fwd_outcomes_no_update`、`trg_fwd_outcomes_no_delete`。

## 10. 帳本封存與舊資料

- `ledger/archive_p1_draft_daily_head.json`、`ledger/archive_p1_draft_forward_ledger.jsonl`（已追蹤）：封存 `p1-draft` 原型 250 筆，不列正式前瞻證據。
- SQLite `forward_ledger_p1_draft`：封存表，不列正式證據。
- 待匯入（僅在舊工作區未提交）：`ledger/forward_ledger.jsonl`（1,401,901 bytes，sha256 前 16 碼 `a9032eba512cb9c6`）、`ledger/daily_head.json`（299 bytes，`bf615ce06f055a71`）。
