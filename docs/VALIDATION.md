# VALIDATION｜tw-gravity-momentum

整理自 `docs/reference/plan_v4.md` §4（2026-12-21）、舊 `HANDOFF.md`（2026-12-22）與已合併任務（`TASK-20261226-002`～`007`、`TASK-20261227-008`、`009`、`010`）及 `TASK-20261227-011`（交易日曆唯讀查證）的交付證據。

## 1. 目前驗證狀態（2026-12-27）

| 維度 | 狀態 | 說明 |
| --- | --- | --- |
| 程式 | **PASS（測試）** | `TASK-20261226-002`（驗證器 24 項）、`003`（P2 第一階段 37 項）、`004`（受控匯入 24 項）、`005`（還原 26 項）、`006`（P1 觀察期審計 40 項）、`007`（P2 第二階段-B 回補 CLI 80 項）、`008`（missed `composite_score` 規則修正，測試更新／新增 19 項）皆已合併。canonical `main`（008 合併後，merge `bae2388`）以 worktree `.venv` 執行 `uv run --no-sync pytest -q` → **272 passed**（無 skip／xfail／fail）。P2 新表、coverage、DB 還原、P1 觀察期審計與 P2-B 回補 CLI 以合成資料測試；canonical 實際還原／coverage 已於 005 合併後由 Integrator 執行、006 合併後審計已執行、007 合併後實際回補已完成、008 合併後測試與唯讀驗證已完成。canonical 主線 checkout 未另建 `.venv`（以 worktree `.venv` 執行）。`TASK-20261227-009` 已合併（merge `120fb03`，任務 commit `e8b4bb6`）：驗證器補 `v2-baseline` `missed` 缺 `composite_score` 鍵的檢查（`v2_baseline_missed_composite_score_missing`）＋2 項測試；canonical `main` 測試 **274 passed**。`TASK-20261227-010` 已合併（merge `fd55440`）：`twgm-sync --no-universe-refresh`（`DataPipeline.sync_all(refresh_universe=False)` 不改 `universe_stocks`、仍以既有核心池寫入最新快照價格；預設 `True` 行為不變）與 `tests/test_sync_universe_guard.py` 8 項離線合成測試；worktree `uv run --no-sync pytest -v` → **282 passed**（274 既有＋8 新增）；合併後 canonical `uv run --no-sync pytest -q` → **282 passed**（見 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`）。`TASK-20261227-011`（交易日曆唯讀查證；**無程式變更**）：worktree `uv run --no-sync pytest -q` → **282 passed, 119 warnings in 13.63s**（退出碼 0，2026-12-28 13:38 +08:00；見 `evidence/TEST_REPORT.md`）。 |
| 資料 | **LIMITED** | P1 正式匯出檔（JSONL + head）已唯讀驗證通過（`ok: true`、690 行、`head_matches: true`、0 errors），並於合併後由 Integrator 匯入 canonical 本機 `ledger/`（不進 Git；基線 manifest `ledger/formal_ledger_baseline.json` 進 Git）。`TASK-20261226-005` 合併後已由 Integrator 受控還原 canonical `data/tw_gm.sqlite`（`integrity_check: ok`、`price_observations`／`benchmark_series` 新表存在且為空、`forward_ledger` 690 筆、`chains_match: true`、`outcomes_rows: 0`）並實測 `reports/coverage.csv`（9,469 列）。`TASK-20261226-006` 合併後由 Integrator 在 canonical `main` 實際審計：**P1 觀察期如實為 `INCOMPLETE`（`observed_days: 1`、`streak_days: 1`，僅 `2026-12-22` 一天、690 筆、`outcomes_rows: 0`、`errors: []`）**。`TASK-20261226-007` 已合併（merge `89af35b`）並由 Integrator 在 canonical `main` 完成實際回補：官方報酬指數 `TAIEX_TOTAL_RETURN` 5,902 列（`2003-01-02`～`2026-12-24`）、`price_observations` 試點 3 檔（`2330`、`2317`、`2881`）× 60 交易日 1,428 列（`2026-09-24`～`2026-12-22`，raw/twse 708 列＋adjusted/yahoo 720 列，`available_at` 全 NULL）、`reports/coverage.csv` 重跑 9,492 列（`price_observations`／`benchmark_series` 均 `OK`）；全量 250 檔回補（第二階段-C）、舊 `daily_prices` 口徑修正、讀取者切換與資料補齊**均未做**；`daily_prices` 覆蓋 2022-12 起、多項欄位缺漏、價格口徑混寫、`^TWII` 不含息、總經 CSV 未逐筆核實（舊環境 2026-12-21 實測）。`TASK-20261227-008` 已合併（merge `bae2388`），正式帳本 690 筆 `decision` 驗證結果不變（`ok: true`、`chains_match: true`）。`TASK-20261227-009` 合併（merge `120fb03`）後唯讀審計結果不變（`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`chains_match: true`、`errors: []`、`data_latest_trade_date: 2026-12-22`）。`TASK-20261227-010` 已合併（merge `fd55440`）並由 Integrator 在 canonical `main` 完成合併後實際執行：備份 → `twgm-sync --no-finmind --no-universe-refresh`（`universe_stocks` 315 列／核心 250 檔不變；`daily_prices` 269,780 → 270,280 列，新增 `2026-12-23`、`2026-12-24` 各 250 列，最新 `2026-12-24`；`daily_chips` 僅新增 `2026-12-24` 195 列）→ 補記 `2026-12-23`、`2026-12-24` 2 筆 `missed`（`forward_ledger` 690 → 692 筆）→ 審計 `status: INCOMPLETE`、`observed_days: 3`、`streak_days: 3`、`chains_match: true`、`errors: []`（見 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`）。2026-12-28 08:15 每日盤前 automation 首次觸發子代理因模型路由冷卻失敗，Lead 於 12:21 如實記錄 `2026-12-28` `missed`（`forward_ledger` **693 筆**＝690 `decision`＋3 `missed`、`chains_match: true`；審計 `status: INCOMPLETE`、`observed_days: 4`、`streak_days: 3`、`errors: []`、`notes` 含 `data_stale`；見 `TASK-20261227-010/evidence/daily/2026-12-28.md`）；**P1 觀察期現況如實為 `INCOMPLETE`（4/5 日）**，`daily_prices` 最新 `2026-12-24`。`TASK-20261227-011`（交易日曆唯讀查證，2026-12-27；未改資料）：TWSE 官方新聞稿與開休市日曆證實 `2026-10-23`（颱風休市）、`2026-10-26`（光復節補假）、`2026-12-25`（行憲紀念日）皆非交易日；`daily_prices` 卻有 `2026-10-23` 285 列（`volume=0`、OHLC 全等、`close`＝10-22 收盤，符合 Yahoo `auto_adjust=True` 平坦列）且缺官方交易日 `2025-08-01`（原因 UNKNOWN）；`benchmark_series` `TAIEX_TOTAL_RETURN` 日期＝官方交易日曆；詳見 `docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7。`daily_prices` 的 10-23 列與 2025-08-01 缺口**均未修正**。 |
| 模型 | **NOT VERIFIED** | v4 模型（`G/F/Dp/B/T/M/E`）尚未實作；現為 v2-baseline。 |
| 策略 | **NOT VERIFIED** | 尚未凍結門檻與 v4 規格；無正式前瞻證據（P1 連續 5 交易日觀察期如實為 `INCOMPLETE`（4/5 日））、無獨立盲測。所有分數標「實驗分數｜未通過驗證」。 |

> 程式或資料局部通過不等於策略有效；策略未驗證也不是程式失敗。四維分開回報。

## 2. 前瞻帳本證據（P1）

- 首筆正式 `v2-baseline` 紀錄：2026-12-22 08:04 +08:00，690 筆 = 230 檔 × 20/60/252；寫入時 `twgm-ledger --verify` 回報 `chains_match: True`（來源：舊 HANDOFF）。
- 封存 `p1-draft` 250 筆與 legacy 120 筆不列正式前瞻證據。
- P1 完成條件：連續 5 個交易日成功或如實記漏跑、重跑不重複、雜湊鏈驗證通過。**目前如實為 `INCOMPLETE`（`observed_days: 4`、`streak_days: 3`；4/5 日＝1 `decision`（`2026-12-22`，690 筆）＋3 `missed`（`2026-12-23`、`2026-12-24`、`2026-12-28`）；`forward_ledger` 693 筆、`outcomes_rows: 0`）**；`daily_prices` 最新交易日為 `2026-12-24`（`data_stale`，下次盤前需先同步 `2026-12-28` 收盤；見 `docs/P1_OBSERVATION.md`）。`TASK-20261227-010` 已合併（merge `fd55440`）並完成合併後實際執行（同步新資料不重建 `universe_stocks`、補記 `2026-12-23`／`2026-12-24` `missed`、Lead 建立每日 08:15 盤前排程 `aut_2b735d4de001F28fFktdahN3l4`）；2026-12-28 首次觸發因子代理模型路由冷卻失敗，Lead 如實記 `missed`（見 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md` 與 `evidence/daily/2026-12-28.md`）。
- 匯出檔唯讀驗證（`TASK-20261226-002`）：`forward_ledger.jsonl` 690 行／1,401,901 bytes、`daily_head.json` 299 bytes；`ok: true`、`error_count: 0`、`head_matches: true`、`unique_key_count: 690`、`duplicate_key_count: 0`、`chain_head_sha256 = 8f91a002e4f3fad8b3c6bbfc1b29bbed5ba6c90ee7d03ab72401c3fc09688339`。摘要見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261226-002/evidence/verification_summary.json`。
- 受控匯入（`TASK-20261226-004`）：`scripts/import_forward_ledger_export.py`（stdlib-only；先比對 `ledger/formal_ledger_baseline.json`、呼叫既有驗證器、拒絕覆寫、暫存檔＋原子 rename）把兩檔匯入 canonical 本機 `ledger/`；資料檔 `.gitignore` 排除、不進 Git／交接包；合併後已由 Integrator 在 canonical `main` 執行實際匯入與重新驗證（SPEC §3.4）。
- DB 還原／遷移（`TASK-20261226-005`）：`scripts/restore_p2_database.py`（stdlib-only；以唯讀 SQLite URI `mode=ro&immutable=1`＋`Connection.backup()` 快照舊 DB 至暫存檔——來源有非空 `-wal` 時改以位元組複本在暫存位置還原，避免在舊工作區產生 `-shm`／`-wal`；`PRAGMA integrity_check` 須為 `ok`；套用 `schema.sql` 新增 `price_observations`／`benchmark_series`；`forward_ledger` 依 `rowid` 逐筆驗鏈並呼叫既有 `scripts/verify_forward_ledger_export.py` 比對 JSONL 筆數與鏈頭，`chains_match` 為真才通過；目的地已存在即拒絕覆寫；暫存檔 checkpoint／切回 DELETE journal mode 後原子放置；任何失敗清除暫存檔且不建立目的地）。合成資料測試 26 項。合併（merge `cc0d3e6`）後已由 Integrator 在 canonical `main` 實際執行：`ok: true`、`integrity_check: ok`、`schema_applied: true`、`p1_ledger.chains_match: true`、`sqlite_rows: 690`、`sqlite_head_sha256 == 8f91a002…88339`、`outcomes_rows: 0`、`errors: []`；`reports/coverage.csv` 9,469 列（OK 6,429／PARTIAL 1,858／EMPTY 673／MISSING 509）。詳見任務 005 `evidence/DB_MIGRATION_REPORT.md`。
- P1 觀察期唯讀審計（`TASK-20261226-006`，已合併 merge `1276148`）：`scripts/audit_p1_observation.py`（stdlib-only；唯讀 SQLite URI `mode=ro&immutable=1`、`PRAGMA integrity_check`、`forward_ledger` 依 `rowid` 逐筆驗 SQLite 鏈、以 SQL 檢查 `--model-version` 的唯一鍵重複、`forward_ledger_outcomes` 筆數與各 `status`、呼叫既有 `scripts/verify_forward_ledger_export.py` 比對 JSONL／head、`decision`／`missed`／`mixed` 日期、以 `daily_prices` distinct `trade_date` 作交易日曆 proxy 計算 `missing_trading_days` 與 `streak_days`、狀態 `COMPLETE`／`INCOMPLETE`／`FAIL`；不寫入任何資料、不產生 sidecar）。合成資料測試 40 項（正向＋負向／邊界）。每日執行手冊 `docs/P1_OBSERVATION.md`（完成條件、09:00 前盤前流程、`--missed` 用法、`--allow-late` 禁用警告、先同步新資料提醒）。**合併後已由 Integrator 在 canonical `main` 實際執行**（`checked_at 2026-12-27T16:45:59+08:00`，退出碼 0）：`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`decision_rows: 690`、`sqlite_rows: 690`、`jsonl_rows: 690`、`chains_match: true`、`duplicate_key_count: 0`、`outcomes_rows: 0`、`errors: []`；執行前後 DB／JSONL／head sha256 不變、無 sidecar、canonical `git status` 乾淨（見任務 006 `evidence/P1_OBSERVATION_REPORT.md`）。**跨任務不一致已修正並合併（`TASK-20261227-008`，merge `bae2388`）**：`record_missed_forward_run` 的 `v2-baseline` missed 紀錄 `composite_score` 為 `NULL`，既有驗證器曾要求 `v2-baseline` 的 `composite_score` 為有限數值，實際寫入 `missed` 後審計會判 `FAIL`；`TASK-20261227-008` 改為依 `record_type` 區分（`decision` 要求有限數值、`missed` 要求 `null`，非 `null` 報 `v2_baseline_missed_composite_score_nonnull`），`--missed` 可如實記錄並計入觀察日；正式帳本 690 筆 `decision` 驗證結果不變、P1 觀察期仍 `INCOMPLETE`（1/5 日）。

## 3. v4 驗證規格（P4 執行前預登記）

### 3.1 時間與成交口徑

- 台北時間 D 日 09:00 前寫入；台股資料 ≤ D-1；美股資料 < D（含 D 清晨收盤）。
- 主口徑進場價：D 日開盤（`decision_session_open`）；結算價 D+h 開盤。
- 敏感度比較：D 日收盤（`decision_session_close`）成交代理。
- 缺價／停牌／漲跌停鎖死不以 0 代替報酬；未成交如實記錄。

### 3.2 首輪比較組（僅 4 組）

1. 固定版（v4 固定經濟權重 `G/E/T/M`）
2. 等權重（同池合格等權 + 因子平均權重對照）
3. 單純動能（過去 60 日報酬前十等額）
4. `0050` 買進持有

（三態調權、P5 動態調權與舊版競賽延後。）

### 3.3 時間隔離

- 2024–2025 與已看過的 2026-12 已被舊版用於回測／調參，**不得稱為獨立盲測**，只作歷史對照與轉移檢查。
- 正式證據自 v4 規格凍結後首筆合格盤前紀錄起算。

### 3.4 交易成本

- 普通股雙邊手續費 0.1425%（另測 6 折）、單邊滑價 0.1%（另測雙倍）、賣出證交稅 0.3%；`0050` 賣稅 0.1%。

### 3.5 應報告指標與通過條件草案（未凍結）

- 有效日、方向混淆矩陣與均衡準確率、逐日截面 Spearman Rank IC（區塊重抽樣 95% 信賴區間；不把相鄰日或同日多檔當獨立樣本）、分位差、扣成本後超額、MDD、換手率、未成交率。
- 不重疊區間建議門檻：20D ≥ 36 段、60D ≥ 12 段、長期 ≥ 5 段。
- 報告同時列相對 `0050` 與相對股票池中位數（`S=0` 是股票池平均，非與 `0050` 打平），並分列全池（189 上市）、金融（14）、非金融（175）。
- 通過門檻須在 P4 前寫入 `HYPOTHESES.md` 並經 Owner 核准。

## 4. 驗證缺口（P2 前）

- `daily_prices` 無 `raw_close`／`adj_close` 與來源；無法從已存 `close` 推知口徑（**未修正**；讀取者尚未切換到 `price_observations`）。
- 交易日曆差異（`TASK-20261227-011` 查證，2026-12-27，`docs/TRADING_CALENDAR_NOTES.md`）：`daily_prices` 有非交易日 `2026-10-23`（颱風休市，285 列 `volume=0`、OHLC 全等、`close`＝10-22 收盤）且缺官方交易日 `2025-08-01`（原因 UNKNOWN），故 `daily_prices` distinct `trade_date` 不是官方交易日曆（P1 審計的 `calendar_source=daily_prices` proxy 亦有此限制；目前 ledger 自 2026-12-22 起未受影響）；`benchmark_series` `TAIEX_TOTAL_RETURN` 日期＝官方交易日曆；P2-C 應以官方日曆計算 `missing_dates`。**均未修正**（本任務只記錄）。
- 加權股價報酬指數（含息）來源已於 `TASK-20261226-007` 核實（TWSE `MFI94U` 月檔，歷史自 2003-01；見 `docs/P2_DATA_SOURCES.md`）並於合併後完成全歷史回補：`benchmark_series` `TAIEX_TOTAL_RETURN` 5,902 列（`2003-01-02`～`2026-12-24`，`data_version=twse_mfi94u-20261227`）；`^TWII` 仍是不含息價格指數，不得混入 `benchmark_series`。
- `price_observations` 的 3 檔 × 60 交易日 raw／adjusted 試點已於合併後完成：1,428 列（`2026-09-24`～`2026-12-22`；raw/twse 708 列、adjusted/yahoo 720 列；raw 各少 `2026-10-23` 1 日，未補值）；adjusted（Yahoo `Adj Close` 向後調整）非 point-in-time、`available_at` 一律 NULL；全量 250 檔回補未做。
- `coverage.csv` 逐股逐欄清冊已於 007 回補後重跑：`reports/coverage.csv` 9,492 列（`price_observations` 24 列分組、`benchmark_series` 1 列均 `OK`；整體 `OK=6454, PARTIAL=1858, EMPTY=673, MISSING=507`；`reports/` 不進 Git）。
- 停牌／下市／漲跌停與缺值處理未落實（007 僅將缺值保留 NULL 並加 quality flags，事件表另案）。
- `config/tw_macro_history.csv` 未逐筆對照官方來源。
- 月營收／季報無原始首發與修訂版本時間戳。
- 外部來源的使用條款、速率限制數值、發布時間與指數編製公式未核實（標 UNKNOWN，見 `docs/P2_DATA_SOURCES.md` §6）。

## 5. 本次 onboarding 已做的驗證

- `ai-factory` 工具測試 15 項通過（`python3 -m unittest discover -s ai-factory/tests -v`）。
- 本專案原始碼／測試未於 onboarding 重新執行；舊有 22 項與 2 個未提交測試（13 + 5 項）的來源與明細見舊 HANDOFF 與盤點清單。

## 6. 後續任務驗證紀錄（2026-12-26～2026-12-27）

- `TASK-20261226-002`：`scripts/verify_forward_ledger_export.py`＋`tests/test_verify_forward_ledger_export.py`（24 項，合成資料）已合併 `main`（merge `5bd1694`）；對舊工作區匯出檔唯讀驗證通過（見 §2）。
- `TASK-20261226-003`：P2 第一階段（`price_observations`、`benchmark_series`、`benchmark.py`、`twgm-coverage`）＋37 項合成測試已合併 `main`（merge `da0f660`）；正式資料回補／migration 未執行。
- `TASK-20261226-004`：`scripts/import_forward_ledger_export.py`、`ledger/formal_ledger_baseline.json`、`tests/test_import_forward_ledger_export.py`（24 項，合成資料）；worktree `uv run --no-sync pytest -v` → 107 passed（83 既有＋24 新增），退出碼 0。已合併 `main`（merge `e555bd2`）；合併後由 Integrator 完成 canonical 匯入與重新驗證。詳見任務 `evidence/TEST_REPORT.md`。
- `TASK-20261226-005`：`scripts/restore_p2_database.py`、`tests/test_restore_p2_database.py`（26 項，合成資料；正向＋負向／邊界，覆蓋 AC-1～AC-3）；worktree `uv run --no-sync pytest -v` → 133 passed（107 既有＋26 新增），退出碼 0。已合併 `main`（merge `cc0d3e6`）；合併後由 Integrator 完成 canonical 實際還原、`twgm-coverage` 實測與合併後 `pytest -q`（133 passed）。詳見任務 `evidence/TEST_REPORT.md` 與 `evidence/DB_MIGRATION_REPORT.md`。
- `TASK-20261226-006`：`scripts/audit_p1_observation.py`、`tests/test_audit_p1_observation.py`（40 項，合成資料；正向／契約 14 項＋負向／邊界 26 項，覆蓋 AC-1～AC-3）；worktree `uv run --no-sync pytest -v` → 173 passed（133 既有＋40 新增），退出碼 0。`docs/P1_OBSERVATION.md` 新增；`MEMORY.md`、`docs/ROADMAP.md`、`docs/VALIDATION.md` 更新（並更正 005 測試數誤植：25 項／132 passed → 26 項／133 passed）。已合併 `main`（merge `1276148`）；合併後由 Integrator 在 canonical `main` 實際審計完成：`status: INCOMPLETE`（1/5 日）、`sqlite_rows: 690`、`chains_match: true`、`errors: []`（見任務 `evidence/P1_OBSERVATION_REPORT.md`）。當時 P1 觀察期如實仍為 `INCOMPLETE`；模型／策略 NOT VERIFIED。
- `TASK-20261226-007`（P2 第二階段-B）：`docs/P2_DATA_SOURCES.md`（2026-12-27 來源實測）、`scripts/backfill_p2_data.py`、`src/tw_gm/data/backfill_common.py`、`taiex_total_return.py`、`price_backfill.py`、`tests/test_backfill_p2_data.py`（80 項，合成／mock，不連網；覆蓋 benchmark 正常／缺欄／非法日期／重複日期／非數值／`^TWII` 拒絕／upsert 冪等／dry-run／來源失敗不寫入，及 prices raw／adjusted 寫入、缺值 NULL、不 fallback、冪等、dry-run、來源失敗不寫入、非法參數、市場路由、lookback 交易日）；worktree `uv run --no-sync pytest -v` → **253 passed**（173 既有＋80 新增），退出碼 0。`docs/DATA_DICTIONARY.md`、`MEMORY.md`、`docs/ROADMAP.md`、`docs/VALIDATION.md` 更新。已合併 `main`（merge `89af35b`）；合併後由 Integrator 在 canonical `main` 完成實際回補：`benchmark_series` 5,902 列（`2003-01-02`～`2026-12-24`）、`price_observations` 試點 1,428 列（`2026-09-24`～`2026-12-22`）、`reports/coverage.csv` 9,492 列（`price_observations`／`benchmark_series` 均 `OK`）；全量 250 檔回補、`daily_prices` 舊口徑、讀取者切換、模型／策略皆未完成／NOT VERIFIED。詳見任務 `evidence/TEST_REPORT.md` 與 `evidence/DATA_BACKFILL_REPORT.md`。
- `TASK-20261227-008`（修正 missed 紀錄與驗證器不一致）：`scripts/verify_forward_ledger_export.py` 對 `v2-baseline` 依 `record_type` 區分 `composite_score` 規則（`decision` 維持要求有限數值，錯誤碼 `v2_baseline_composite_score_invalid`；`missed` 要求 `null`，非 `null` 報 `v2_baseline_missed_composite_score_nonnull`，新增計數 `v2_baseline_missed_composite_score_nonnull_count`）；`tests/test_verify_forward_ledger_export.py` 與 `tests/test_audit_p1_observation.py` 改用真實 writer 格式的 missed（`composite_score=None`）並新增正負向測試（驗證器＋18 項、審計＋1 項並更名 1 項）；`docs/P1_OBSERVATION.md`、`MEMORY.md`、`docs/ROADMAP.md`、`docs/VALIDATION.md`、`DECISIONS.md`（D-007／Q-004 remote 狀態）同步。worktree `uv run --no-sync pytest -v` → **272 passed**（253 既有＋19 新增／調整），退出碼 0。**未改** `src/tw_gm/validation/ledger.py`、`schema.sql`、模型／回測、config 或任何正式資料。已合併 `main`（merge `bae2388`）；合併後由 Integrator 在 canonical `main` 執行測試 **272 passed**、正式帳本 690 筆唯讀驗證（`ok: true`、`chains_match: true`、`v2_baseline_missed_composite_score_nonnull_count: 0`）與審計（仍 `INCOMPLETE`、1/5 日、`chains_match: true`、`errors: []`），三檔 sha256 不變。當時 P1 觀察期仍 `INCOMPLETE`（1/5 日）；模型／策略 NOT VERIFIED。詳見任務 `evidence/TEST_REPORT.md` 與 `evidence/FIX_REPORT.md`。
- `TASK-20261227-009`（文件同步與 missed 驗證鍵存在檢查）：`scripts/verify_forward_ledger_export.py` 新增 `v2-baseline` `missed` 缺 `composite_score` 鍵的檢查（`v2_baseline_missed_composite_score_missing`／`v2_baseline_missed_composite_score_missing_count`），`tests/test_verify_forward_ledger_export.py` 新增 2 項測試；文件同步 remote／已合併狀態（`AGENTS.md`、`DECISIONS.md`、`MEMORY.md`、`docs/*`）。worktree `uv run --no-sync pytest -v` → **274 passed**（272 既有＋2 新增），退出碼 0。已合併 `main`（merge `120fb03`）；合併後由 Integrator 在 canonical `main` 執行測試 **274 passed**、唯讀驗證與審計（`status: INCOMPLETE`、1/5 日、`chains_match: true`、`errors: []`、`data_latest_trade_date: 2026-12-22`）。當時 P1 觀察期仍 `INCOMPLETE`（1/5 日）；模型／策略 NOT VERIFIED。詳見任務 `evidence/TEST_REPORT.md` 與 `evidence/DOC_SYNC_REPORT.md`。
- `TASK-20261227-010`（恢復 P1 每日執行：保留 universe 的同步選項、補記漏跑日與每日盤前排程；已合併 merge `fd55440`）：`src/tw_gm/data/pipeline.py` `DataPipeline.sync_all(..., refresh_universe: bool = True)`——`False` 時不呼叫 `_build_universe`／`_seed_universe_from_config`、不改 `universe_stocks` 任何列，仍以既有核心池（`core_only=True`）過濾最新快照寫入 `daily_prices`；`src/tw_gm/cli.py` `cmd_sync` 新增 `--no-universe-refresh`（`refresh_universe=not args.no_universe_refresh`；預設不變）。新增 `tests/test_sync_universe_guard.py` 8 項離線合成測試（保留模式不改 universe 且寫入快照價格、空快照不 seed、預設仍重建／seed、CLI 參數傳遞）。worktree `uv run --no-sync pytest -v` → **282 passed**（274 既有＋8 新增），退出碼 0。`docs/P1_OBSERVATION.md`（§3 每日流程第 1 步 `--no-universe-refresh`、§3.1 每日盤前排程）、`MEMORY.md`、`docs/ROADMAP.md`、`docs/VALIDATION.md`、`AGENTS.md` §3 更新。**未改**模型／回測／schema／`forward_ledger` 寫入語義；已合併 `main`（merge `fd55440`）並由 Integrator 在 canonical `main` 完成合併後實際同步與補記 `missed`（見 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`），Lead 建立每日盤前排程；2026-12-28 首次觸發失敗已如實記 `missed`（見 `evidence/daily/2026-12-28.md`）。P1 觀察期現況 `INCOMPLETE`（4/5 日）；模型／策略 NOT VERIFIED。詳見任務 `evidence/TEST_REPORT.md`。
- `TASK-20261227-011`（交易日曆與缺日原因唯讀查證；type C；無程式變更）：以 TWSE 官方新聞稿／開休市日曆／`MFI94U`／`FMTQIK`／`STOCK_DAY`、TPEx `tradingStock` 與 `yfinance` 唯讀查詢，證實 `2026-10-23`（颱風休市：薔琵颱風、臺北市政府停止上班）、`2026-10-26`（光復節補假）、`2026-12-25`（行憲紀念日）皆非交易日；canonical DB 唯讀實查（`mode=ro&immutable=1`）確認 `daily_prices` 有 `2026-10-23` 285 列（`volume=0`、OHLC 全等、`close`＝10-22 收盤）且缺 `2025-08-01`；`benchmark_series` 日期＝官方交易日曆；新增 `docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7，更新 `docs/DATA_DICTIONARY.md`、`docs/P1_OBSERVATION.md`、`MEMORY.md`、`docs/VALIDATION.md`、`docs/ROADMAP.md`、`DECISIONS.md`。worktree `uv run --no-sync pytest -q` → **282 passed**（退出碼 0）。未改程式／資料；P2-C 建議見報告。詳見任務 `evidence/CALENDAR_REPORT.md` 與 `evidence/TEST_REPORT.md`。
- 尚未執行的正式步驟：後續交易日每日盤前寫入（先同步 `2026-12-28` 收盤；目標連續 5 個交易日 `COMPLETE`）；P2 第二階段-C 全量 250 檔回補與讀取者切換、`daily_prices` 舊口徑與交易日曆差異處理（含 `2026-10-23` 列、缺 `2025-08-01`）；模型／策略驗證。
