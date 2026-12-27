# P1_OBSERVATION｜tw-gravity-momentum

P1 前瞻帳本「連續 5 個交易日觀察期」的完成條件、每日盤前執行流程與唯讀審計工具說明。

- 依據：`docs/reference/plan_v4.md` §5（P1 完成條件）、舊 `HANDOFF.md`（2026-12-22）、`AGENTS.md` §4.1、核准 SPEC `TASK-20261226-006`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/02_SPEC.md`）、核准 SPEC `TASK-20261227-008`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-008/02_SPEC.md`）、核准 SPEC `TASK-20261227-010`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/02_SPEC.md`：`twgm-sync --no-universe-refresh`、補記漏跑日與每日盤前排程）。
- 更新日：2026-12-27（`TASK-20261227-010`：§3 每日流程第 1 步改為 `twgm-sync --no-finmind --no-universe-refresh`、新增 §3.1「每日盤前排程」；`TASK-20261227-009` 合併 `120fb03`：文件同步；`TASK-20261227-008`：驗證器已接受真實 writer 的 `missed`（`composite_score=null`），移除舊的「`--missed` 會導致審計 FAIL」警示；手冊原建於 2026-12-26 `TASK-20261226-006`）。
- **狀態提醒**：截至 `TASK-20261227-009` 合併（merge `120fb03`，2026-12-27），P1 觀察期仍為 **`INCOMPLETE`（1/5 交易日）**，`daily_prices` 最新交易日仍為 `2026-12-22`。審計工具與本手冊就緒**不等於**觀察期完成；後續每個交易日仍需依本手冊執行與記錄。`TASK-20261227-010`（核准 SPEC；合併後由 Integrator 在 canonical `main` 實際同步新資料與補記漏跑日、由 Lead 建立每日盤前排程）的實際結果寫入 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/`；本檔不預寫未來數字。

## 1. P1 完成條件

1. **連續 5 個交易日**成功寫入（`record_type=decision`），或如實記錄漏跑（`record_type=missed`）；`missed` 日**計入**觀察日。
2. **重跑不重複**：唯一鍵 `(as_of_date, model_version, horizon_days, ticker)` 不得重複；同一日期不得同時有 `decision` 與 `missed`。
3. **雜湊鏈驗證通過**：SQLite `forward_ledger` 逐筆鏈（自 64 個 `0` 起）與 JSONL／`daily_head.json` 的筆數與鏈頭一致；`verify_forward_ledger_export.py` 回報 `ok: true`。
4. 觀察日以 `daily_prices` 的 distinct `trade_date` 作**交易日曆 proxy**：自最早的 ledger 日期起，依交易日順序連續計算，遇第一個缺漏即停止（`streak_days`）。
5. 全部成立 → `scripts/audit_p1_observation.py` 回報 `status: COMPLETE`（`streak_days >= target_days`，預設 5）；無失敗但未達標 → `INCOMPLETE`；任一鏈／完整性／重複鍵／混合日期／無法讀取問題 → `FAIL`。

## 2. 現況（截至 `TASK-20261227-009` 合併 `120fb03`，2026-12-27，canonical `main`，唯讀盤點）

| 項目 | 現況 |
| --- | --- |
| `data/tw_gm.sqlite` `forward_ledger` | 690 筆；只有 `as_of_date = 2026-12-22` 一天、`model_version = v2-baseline`、全部 `record_type = decision`（230 檔 × 20/60/252）；無 `missed` |
| `forward_ledger_outcomes` | 0 筆 |
| `daily_prices` | 269,780 筆；最新 `trade_date = 2026-12-22` |
| `ledger/forward_ledger.jsonl`／`ledger/daily_head.json` | 690 行；鏈頭 `8f91a002…88339`；SQLite 與 JSONL 鏈一致 |
| 觀察進度 | `observed_days: 1`、`streak_days: 1`、`status: INCOMPLETE`（尚缺 4 個交易日） |

- 合併後由 Integrator 在 canonical `main` 實際執行審計，結果寫入 `ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/evidence/P1_OBSERVATION_REPORT.md` 與 `p1_observation_report.json`；本檔數字以該報告為準。`TASK-20261227-008` 合併後（merge `bae2388`）再次唯讀審計結果相同：`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`sqlite_rows: 690`、`chains_match: true`、`errors: []`（見 `TASK-20261227-008/evidence/p1_observation_report_after_fix.json`）。`TASK-20261227-009` 合併後（merge `120fb03`）canonical `main` 測試 274 passed，唯讀審計結果不變（`checked_at 2026-12-27T19:03:01+08:00`、`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`sqlite_rows: 690`、`chains_match: true`、`errors: []`、`data_latest_trade_date: 2026-12-22`；見 `TASK-20261227-009/evidence/p1_observation_report_after_doc_sync.json`）。
- **尚未發生的變更**：`TASK-20261227-010`（核准 SPEC）合併後才會由 Integrator 在 canonical `main` 實際同步新資料、對漏跑交易日補記 `missed` 並重新審計（見該任務 `evidence/P1_RESTORE_REPORT.md`）；在此之前上表仍為現況，本檔不預寫未來數字。

## 3. 每日盤前流程（台北時間 09:00 前）

> 以下為後續每日的標準操作；`TASK-20261226-006` 本身**不執行**任何寫入指令（不跑 `twgm-sync`／`twgm-ledger`）。Owner 已核准 `TASK-20261227-010` SPEC 恢復 P1 每日執行（`twgm-sync --no-universe-refresh`、補記漏跑日與每日盤前排程）；實際同步與補記由合併後 Integrator 執行（見該任務 `evidence/`）。

1. **先確認當日資料已同步**
   - `uv run --no-sync twgm-sync --no-finmind --no-universe-refresh`
     - `--no-universe-refresh`：**保留既有 `universe_stocks`**（不呼叫 `_build_universe` 重建 `is_core_pool`、快照為空時也不呼叫 `_seed_universe_from_config`），避免在 P1 觀察期內以最新成交值改動決策池組成；仍以既有核心池（`core_only=True`）過濾最新快照寫入 `daily_prices`，其餘同步（美股／總經、歷史價格、月營收、當日籌碼）不變。
     - 不加 `--no-universe-refresh`（預設）會以最新成交值重建 `universe_stocks.is_core_pool`（先全部設 0 再寫入新選出的 250 檔）；**觀察期內請勿使用**。
   - 失敗時處理：若 `twgm-sync` 非零退出、逾時，或同步後 `daily_prices` 最新 `trade_date` 仍未到 T-1（沒有新資料），**不要往下寫 `decision`**；仍在 09:00 前可重試，逾時則依第 3 步如實記錄 `missed`（不得用 `--allow-late` 補寫 `decision`）。同步若出現非交易日或缺少官方交易日等異常，停止、不寫帳本、回報 Lead／Owner。
   - 確認 `daily_prices` 最新 `trade_date` 已到 T-1（台股資料截止 `<= T-1`；美股資料截止 `< T`，含當日清晨收盤）。
2. **盤前寫入當日 `decision`**
   - `uv run --no-sync twgm-ledger`（預設 `decision_date` = 今日台北日期、`model_version=v2-baseline`、`--top-n` 預設全核心池）。
   - **必須在台北時間 09:00 前完成**；`recorded_at` 須帶 `+08:00` 且早於當日 09:00。
   - 重跑安全：同一 `(as_of_date, model_version)` 已有紀錄時不會重複寫入（重跑不重複）。
   - 逾時（09:00 後）或事後**不得**補寫 `decision`（包括以 `--decision-date` 指定過去日期，或使用 `--allow-late`）；請改走第 3 步如實記錄漏跑。
3. **若當日漏跑：如實記錄 `missed`**
   - `uv run --no-sync twgm-ledger --missed "<原因>"`（例：`--missed "未在 09:00 前完成寫入"`）。
   - 寫入一筆 `record_type=missed`、`ticker=__MISSED__`、`horizon_days=0`、`composite_score=null`；該日計入觀察日。若該日已有紀錄則不重複寫入。
   - 補記過去漏跑日：加 `--decision-date <該交易日>`（仍只寫 `missed`，不是 `decision`）。
   - 驗證器自 `TASK-20261227-008` 起接受 `v2-baseline` 的 `missed`（`composite_score=null`）並計入觀察日／`streak_days`；`missed` 若帶非 `null` 的 `composite_score` 會被驗證器以 `v2_baseline_missed_composite_score_nonnull` 拒絕。
4. **檢查鏈與觀察期狀態**
   - `uv run --no-sync twgm-ledger --verify`（SQLite 與 JSONL 鏈、筆數／鏈頭一致性）。
   - `uv run --no-sync python scripts/audit_p1_observation.py`（唯讀審計，見 §4）。`status` 在累積 5 個連續交易日前應為 `INCOMPLETE`，達標為 `COMPLETE`；若為 `FAIL`，依報告 `errors` 回報 Lead／Owner，**不得自行修改或刪除帳本資料**。

### 3.1 每日盤前排程（OpenCode automation）

- **目的**：週一至週五台北時間 **08:15** 觸發（cron `15 8 * * 1-5`，時區 `Asia/Taipei`），讓當日 `decision` 在 09:00 前完成。
- **建立**：由 Lead 於 `TASK-20261227-010` 合併後以 OpenCode automation 建立（不屬產品 commit）；automation id、next due、到期日記錄於 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`。若建立失敗，如實記錄並以手動備援執行。
- **執行內容摘要**（automation prompt 指引，依本節流程）：
  1. 確認今日是否為交易日（以 `daily_prices`／官方報酬指數 `benchmark_series` 日期為準；非交易日不寫入）。
  2. 若 `daily_prices` 最新交易日尚未到 T-1：`uv run --no-sync twgm-sync --no-finmind --no-universe-refresh`（不得省略 `--no-universe-refresh`）。
  3. 台北時間 09:00 前：`uv run --no-sync twgm-ledger`（`model_version=v2-baseline`；**不得使用 `--allow-late`**）。
  4. `uv run --no-sync twgm-ledger --verify` 與 `uv run --no-sync python scripts/audit_p1_observation.py` 檢查。
  5. 回報結果（`run_id`、`rows_inserted`、`status`、`errors`）。
- **失敗／逾時處理**：
  - 已逾 09:00，或同步／模型無法在 09:00 前完成：**不得補寫 `decision`、不得使用 `--allow-late`**；改執行 `uv run --no-sync twgm-ledger --missed "<原因>"` 如實記錄（該日計入觀察日），並在回報註明原因。
  - 同步失敗或資料異常（出現非交易日、缺少官方交易日）：停止、不寫帳本、回報 Lead／Owner。
  - automation 逾時或未觸發：不自動補寫 `decision`；依當下時間改記 `missed` 或回報，由人工判斷。
- **手動備援指令**（排程未觸發或環境未開時，於台北時間 09:00 前人工依序執行）：

  ```bash
  uv run --no-sync twgm-sync --no-finmind --no-universe-refresh
  uv run --no-sync twgm-ledger
  uv run --no-sync twgm-ledger --verify
  uv run --no-sync python scripts/audit_p1_observation.py
  ```

  已逾 09:00 時，第 2 行改為 `uv run --no-sync twgm-ledger --missed "<原因>"`（只寫 `missed`，不補 `decision`）。
- **限制**：排程依賴 OpenCode 與本機環境開啟；**環境未開（關機、睡眠、未啟動 OpenCode）時不會觸發**，該日可能成為漏跑日，需手動依上列備援執行或如實記 `missed`。排程不保證未來交易日自動成功。

## 4. 唯讀審計工具：`scripts/audit_p1_observation.py`

- stdlib-only（不需 `.venv` 也可用系統 Python 3 執行；專案內建議 `uv run --no-sync python ...`）。
- 唯讀：以 SQLite URI `mode=ro&immutable=1` 開啟 DB、只下 SELECT／PRAGMA 查詢；不寫 DB／JSONL／head、不產生 `-wal`／`-shm`；不連網、不讀 `.env`、不讀舊工作區。
- 呼叫既有 `scripts/verify_forward_ledger_export.py --jsonl ... --head ...`（子行程、唯讀）驗證 JSONL 與 head。自 `TASK-20261227-008` 起該驗證器對 `v2-baseline` 依 `record_type` 區分 `composite_score` 規則：`decision` 要求有限數值（非 `null`、非 `bool`），`missed` 要求 `null`（非 `null` 則報 `v2_baseline_missed_composite_score_nonnull`）；其餘欄位與雜湊鏈規則不變。

```bash
uv run --no-sync python scripts/audit_p1_observation.py \
  --db data/tw_gm.sqlite \
  --ledger-jsonl ledger/forward_ledger.jsonl \
  --ledger-head ledger/daily_head.json \
  --model-version v2-baseline \
  --target-days 5 \
  --report-out '/Users/mikechang/Vibe_coding/ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/evidence/p1_observation_report.json'
```

- 參數預設值即上列路徑與 `v2-baseline`／`5`；`--target-days` 必須 `>= 1`。`--report-out` 可省略；有給時 stdout 與檔案為**同一份** JSON 文字。
- 退出碼：`0` = 審計完成且 `status` 為 `COMPLETE` 或 `INCOMPLETE`（狀態以報告 `status` 為準）；`1` = `FAIL`（或 `--report-out` 寫入失敗）；`2` = 參數錯誤。
- 狀態判定：
  - `FAIL`：DB 無法讀取、`integrity_check` 非 `ok`、SQLite 鏈斷裂、SQLite 與 JSONL 筆數或鏈頭不符、`verify_ok` 為 false、唯一鍵重複（限 `--model-version`）、同一日期同時有 `decision` 與 `missed`。
  - `COMPLETE`：無上述失敗且 `streak_days >= target_days`。
  - `INCOMPLETE`：無上述失敗但 `streak_days < target_days`。
- 報告主要欄位：`status`、`observed_days`、`streak_days`、`decision_days`、`missed_days`、`decision_rows`、`missed_rows`、`ledger_dates`、`decision_dates`、`missed_dates`、`mixed_dates`、`missing_trading_days`、`calendar_start`、`calendar_end`、`data_latest_trade_date`、`calendar_source`（`daily_prices`）、`integrity_check`、`sqlite_rows`、`jsonl_rows`、`sqlite_head_sha256`、`jsonl_chain_head_sha256`、`sqlite_chain_ok`、`verify_ok`、`chains_match`、`duplicate_key_count`、`outcomes_rows`、`outcomes_by_status`、`notes`、`errors`（另有 `checked_at`（`+08:00`）、`target_days`、`empty_ledger`、`verify_errors`、`duplicate_keys`、`decision_rows_by_date`、`missed_rows_by_date`、`trading_dates_in_range` 等輔助欄位）。
- `streak_days`：自 `calendar_start`（最早 ledger 日期）起，依 `daily_prices` 交易日順序連續有 `decision` 或 `missed` 的天數，遇第一個缺漏即停；若 `calendar_start` 不在交易日範圍內（例如 ledger 日期晚於資料最新日、或無資料），`streak_days = 0` 並在 `notes` 說明。

## 5. `--allow-late` 禁用警告

- `twgm-ledger --allow-late` 會**跳過 09:00 盤前檢查**，**僅供測試／演練**。
- **不得用於正式觀察期**：以 `--allow-late` 寫入的紀錄不是合格的盤前前瞻紀錄，不得冒充正式觀察日。正式觀察期寫入必須在台北時間 09:00 前完成；逾時請以 `--missed` 如實記錄。

## 6. 先同步新資料提醒

- canonical `data/tw_gm.sqlite` 的 `daily_prices` 最新交易日截至 `TASK-20261227-009` 合併（`120fb03`）仍為 **2026-12-22**。要繼續 **2026-12-23（含）之後**的交易日，**必須先同步新資料**：`uv run --no-sync twgm-sync --no-finmind --no-universe-refresh`（Owner 已核准 `TASK-20261227-010` SPEC 恢復每日執行；合併後由 Integrator 在 canonical `main` 實際同步與補記漏跑日，結果見該任務 `evidence/`）。
- 審計只以現有 `daily_prices` 判定交易日曆：`data_latest_trade_date` 會明示資料最新日；若資料落後，`notes` 會出現 `calendar_limit`（日曆 proxy 只到資料最新日，之後交易日未知）或 `data_stale`（資料最新日早於 `calendar_end`）。
- 若 ledger 日期晚於資料最新日，`streak_days` 會是 0（無法確認該日是否為交易日），**不得**視為已完成；未同步不會被誤判為完成。

## 7. 已知限制與待決

- **交易日曆 proxy**：只用 `daily_prices` 的 distinct `trade_date`，沒有外部交易日曆；資料同步落後時無法得知其後交易日。
- **每日盤前排程**：OpenCode automation（週一至週五 08:15 台北時間）依賴 OpenCode 與環境開啟，未開不觸發；不保證自動成功（見 §3.1）。
- **`mode=ro&immutable=1` 不讀非空 `-wal`**：審計請在寫入者結束後執行（`twgm-ledger` 結束時會關閉連線並 checkpoint）。若 DB 旁有非空 `-wal` 或 `-shm`，報告 `notes` 會標 `wal_present`／`shm_present`，此時結果可能未含 WAL 內容。
- **空帳本**：`forward_ledger` 0 筆且 JSONL／head 無資料時視為「尚未開始」：`empty_ledger: true`、`verify_ok: true`、`status: INCOMPLETE`；既有驗證器對空檔的原始錯誤（`jsonl_missing`／`jsonl_empty`／`head_missing`）保留在 `verify_errors`。
- **`missed` 紀錄的 `composite_score`（`TASK-20261227-008` 已修正）**：`tw_gm.validation.ledger.record_missed_forward_run` 寫入的 `v2-baseline` missed 紀錄 `composite_score` 為 `null`（漏跑日沒有分數）。`scripts/verify_forward_ledger_export.py` 自 `TASK-20261227-008` 起對 `v2-baseline` 依 `record_type` 區分：`decision` 仍要求 `composite_score` 為有限數值（否則 `v2_baseline_composite_score_invalid`），`missed` 要求 `composite_score` 為 `null`（非 `null` 則報 `v2_baseline_missed_composite_score_nonnull` 並計入 `v2_baseline_missed_composite_score_nonnull_count`）。因此 `--missed` 可如實記錄並計入觀察日／`streak_days`，不再導致審計 `FAIL`；修正前的「`--missed` 會導致審計 FAIL」警示已移除。
- 審計工具與測試通過**不等於** P1 觀察期完成，也不代表策略有效；目前狀態如實為 `INCOMPLETE`（1/5 日）。

## 8. 相關檔案

- 核准 SPEC：`ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/02_SPEC.md`、`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-008/02_SPEC.md`、`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/02_SPEC.md`
- 審計工具與測試：`scripts/audit_p1_observation.py`、`tests/test_audit_p1_observation.py`
- 同步選項（`--no-universe-refresh`）：`src/tw_gm/data/pipeline.py`（`DataPipeline.sync_all(refresh_universe=...)`）、`src/tw_gm/cli.py`（`cmd_sync`）、`tests/test_sync_universe_guard.py`
- 既有驗證器：`scripts/verify_forward_ledger_export.py`（`TASK-20261227-008` 起 `v2-baseline` 依 `record_type` 區分 `composite_score`：`decision` 為有限數值、`missed` 為 `null`）
- 驗證與進度文件：`docs/VALIDATION.md`、`docs/ROADMAP.md`、`MEMORY.md`
