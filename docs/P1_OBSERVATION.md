# P1_OBSERVATION｜tw-gravity-momentum

P1 前瞻帳本「連續 5 個交易日觀察期」的完成條件、每日盤前執行流程與唯讀審計工具說明。

- 依據：`docs/reference/plan_v4.md` §5（P1 完成條件）、舊 `HANDOFF.md`（2026-12-22）、`AGENTS.md` §4.1、核准 SPEC `TASK-20261226-006`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/02_SPEC.md`）、核准 SPEC `TASK-20261227-008`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-008/02_SPEC.md`）、核准 SPEC `TASK-20261227-010`（`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/02_SPEC.md`：`twgm-sync --no-universe-refresh`、補記漏跑日與每日盤前排程）。
- 更新日：2026-12-30（`TASK-20261229-003` 文件同步：狀態提醒與 §2 現況更新至 2026-12-30 08:16 審計（`status: COMPLETE`、`observed_days: 6`、`streak_days: 5`、`forward_ledger` 2,193 筆、`daily_prices` 270,780 最新 `2026-12-29`、`daily_chips` 257,742、`price_observations` 6,627,496 列）、§3.1 補第 3 次觸發結果與 automation 已暫停、§6／§7 更新；`TASK-20261229-002` 合併 `01a8725` 並完成 raw 重跑。先前：`TASK-20261229-001` 文件同步：§2 現況更新至 2026-12-29 08:16 審計（當時 `observed_days: 5`、`streak_days: 4`、1,443 筆、`daily_prices` 最新 `2026-12-28`、`price_observations` 5,628,128 列）、§3.1 補 2026-12-29 首次成功、§6／§7 更新；`TASK-20261227-011` 同步：§1 第 4 點加註交易日曆 proxy 風險、§2 現況更新為 010 合併後實際數字與 2026-12-28 missed、§3.1 補首次觸發結果、§6／§7 更新；`TASK-20261227-010` 已合併 `fd55440`：§3 每日流程第 1 步為 `twgm-sync --no-finmind --no-universe-refresh`、§3.1 每日盤前排程；`TASK-20261227-009` 合併 `120fb03`：文件同步；`TASK-20261227-008`：驗證器已接受真實 writer 的 `missed`（`composite_score=null`），移除舊的「`--missed` 會導致審計 FAIL」警示；手冊原建於 2026-12-26 `TASK-20261226-006`）。
- **狀態提醒（2026-12-30 08:16 審計，canonical `main` HEAD `01a8725`）**：P1 觀察期依審計規則已達 **`COMPLETE`**（`observed_days: 6`、`streak_days: 5 >= target_days: 5`、`decision_days: 3`、`missed_days: 3`；6 個 ledger 日＝3 `decision`（`2026-12-22` 690 筆、`2026-12-29` 750 筆、`2026-12-30` 750 筆）＋3 `missed`（`2026-12-23`、`2026-12-24`、`2026-12-28`）；`forward_ledger` **2,193 筆**（decision 2,190＋missed 3）），`daily_prices` 最新交易日為 `2026-12-29`（審計 `notes` 仍有 `data_stale`：`2026-12-30` 收盤尚未同步，屬正常；`observation_complete: streak_days=5 >= target_days=5`）。此為依 §1 規則「連續 5 個交易日成功或如實記漏跑」達標，**不代表策略有效**（模型／策略仍 NOT VERIFIED）。每日盤前排程 automation `aut_2b735d4de001F28fFktdahN3l4` 於 2026-12-30 08:15 第 3 次觸發成功（寫入 `2026-12-30` `decision` 750 筆，`recorded_at 2026-12-30T08:16:23+08:00`，早於 09:00），**Lead 已於 2026-12-30 暫停該 automation（`status: paused`）**——P1 `COMPLETE` 後不再自動寫入；後續是否續跑或調整由 Owner 決定。詳見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/daily/2026-12-30.md`、`2026-12-30.json`、`2026-12-30-verify_forward_ledger_export.json`（前一日歷史：`daily/2026-12-29.md`、`2026-12-29.json`）。

## 1. P1 完成條件

1. **連續 5 個交易日**成功寫入（`record_type=decision`），或如實記錄漏跑（`record_type=missed`）；`missed` 日**計入**觀察日。
2. **重跑不重複**：唯一鍵 `(as_of_date, model_version, horizon_days, ticker)` 不得重複；同一日期不得同時有 `decision` 與 `missed`。
3. **雜湊鏈驗證通過**：SQLite `forward_ledger` 逐筆鏈（自 64 個 `0` 起）與 JSONL／`daily_head.json` 的筆數與鏈頭一致；`verify_forward_ledger_export.py` 回報 `ok: true`。
4. 觀察日以 `daily_prices` 的 distinct `trade_date` 作**交易日曆 proxy**：自最早的 ledger 日期起，依交易日順序連續計算，遇第一個缺漏即停止（`streak_days`）。**已知限制（`TASK-20261227-011` 查證）**：`daily_prices` 含非交易日 `2026-10-23`（颱風休市，285 列 `volume=0`）且缺官方交易日 `2025-08-01`，故 proxy 不是官方交易日曆；目前 ledger 自 `2026-12-22` 起，未受影響。P2-C 或後續任務應改以官方交易日曆（建議 `benchmark_series` `TAIEX_TOTAL_RETURN` 日期；見 `docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7.4）。
5. 全部成立 → `scripts/audit_p1_observation.py` 回報 `status: COMPLETE`（`streak_days >= target_days`，預設 5）；無失敗但未達標 → `INCOMPLETE`；任一鏈／完整性／重複鍵／混合日期／無法讀取問題 → `FAIL`。

## 2. 現況（截至 2026-12-30 08:16，canonical `main` HEAD `01a8725`，唯讀盤點）

| 項目 | 現況 |
| --- | --- |
| `data/tw_gm.sqlite` `forward_ledger` | **2,193 筆**：`decision` 2,190 筆（`model_version = v2-baseline`；`2026-12-22` 690 筆＝230 檔 × 20/60/252、`2026-12-29` 750 筆＝250 檔 × 20/60/252（`run_id 2026-12-29_v2-baseline_8129c333`）、`2026-12-30` 750 筆＝250 檔 × 20/60/252（`run_id 2026-12-30_v2-baseline_33368942`、`recorded_at 2026-12-30T08:16:23+08:00`））＋`missed` 3 筆（`2026-12-23`、`2026-12-24`、`2026-12-28` 各 1 筆，`ticker=__MISSED__`、`horizon_days=0`、`composite_score=null`） |
| `forward_ledger_outcomes` | 0 筆 |
| `daily_prices` | 270,780 筆（`2022-12-15`～`2026-12-29`；2026-12-30 08:15 盤前同步新增 `2026-12-29` 250 列，270,530 → 270,780）；最新 `trade_date = 2026-12-29`（`2026-12-30` 收盤尚未同步，審計 `notes` 有 `data_stale`） |
| `daily_chips` | 257,742 筆（同步新增 `2026-12-29` 195 列）；最新 `2026-12-29`（`2026-12-23` 籌碼未補，屬既有行為） |
| `benchmark_series`（`TAIEX_TOTAL_RETURN`） | 5,902 筆；最新 `2026-12-24`（`twgm-sync` 不更新此表） |
| `price_observations` | 6,627,496 筆（`TASK-20261227-012` 全量回補＋`TASK-20261229-002` 合併後 raw 重跑：adjusted 250/250、raw 250/250；`value IS NULL` 4,324；見 `docs/DATA_DICTIONARY.md` §11） |
| `ledger/forward_ledger.jsonl`／`ledger/daily_head.json` | 2,193 行／4,453,947 bytes（2026-12-30 08:16 實測）；鏈頭 `b7a23aa3…`；`daily_head.json` 300 bytes（`e214527c…`）；SQLite 與 JSONL 鏈一致（`chains_match: true`） |
| DB／帳本 sha256 | `data/tw_gm.sqlite` 1,973,895,168 bytes `81b5a5fd…`；`forward_ledger.jsonl` `8952e253…`；`daily_head.json` `e214527c…`（2026-12-30 08:16） |
| 觀察進度 | `status: COMPLETE`、`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`（`target_days: 5`；`decision_dates: [2026-12-22, 2026-12-29, 2026-12-30]`、`missed_dates: [2026-12-23, 2026-12-24, 2026-12-28]`、`ledger_dates: [2026-12-22, 2026-12-23, 2026-12-24, 2026-12-28, 2026-12-29, 2026-12-30]`；`errors: []`、`chains_match: true`、`verify_ok: true`、`integrity_check: ok`、`missing_trading_days: []`、`mixed_dates: []`、`duplicate_key_count: 0`；`notes`：`data_stale`（`daily_prices` 最新 `2026-12-29` < `calendar_end 2026-12-30`，今日未收盤）、`observation_complete: streak_days=5 >= target_days=5`） |

- 歷程（皆有 evidence）：`TASK-20261226-006` 合併後審計 `INCOMPLETE`（1/5 日、690 筆、`daily_prices` 最新 `2026-12-22`）；`TASK-20261227-008`（merge `bae2388`）與 `009`（merge `120fb03`）後結果不變；**`TASK-20261227-010` 合併（merge `fd55440`，2026-12-27）後由 Integrator 在 canonical `main` 實際執行**：備份 → `twgm-sync --no-finmind --no-universe-refresh`（`universe_stocks` 不變；`daily_prices` 269,780 → 270,280，新增 `2026-12-23`、`2026-12-24` 各 250 列）→ 補記 `2026-12-23`、`2026-12-24` 2 筆 `missed`（690 → 692 筆）→ 審計 `status: INCOMPLETE`、`observed_days: 3`、`streak_days: 3`（見 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`）。**2026-12-28** 每日盤前 automation 首次觸發（08:15）子代理因模型路由冷卻（RateLimit）失敗、未執行任何步驟；Lead 於 12:21 如實記錄 `2026-12-28` `missed`（692 → 693 筆，未補寫 `decision`、未用 `--allow-late`；見 `TASK-20261227-010/evidence/daily/2026-12-28.md`），審計 `status: INCOMPLETE`、`observed_days: 4`、`streak_days: 3`、`missed_dates: [2026-12-23, 2026-12-24, 2026-12-28]`、`errors: []`、`notes` 含 `data_stale`。**2026-12-29（週二）** 每日盤前 automation 第 2 次觸發（08:15）**成功**：`twgm-sync --no-finmind --no-universe-refresh`（08:16:03–08:16:15，退出碼 0）補入 `2026-12-28` 250 列（`daily_prices` 270,280 → 270,530；`daily_chips` 257,352 → 257,547；`universe_stocks` 315 列／核心 250 檔不變）→ 08:16:40 寫入 `2026-12-29` `decision` 750 筆（`recorded_at 2026-12-29T08:16:40+08:00`，早於 09:00；未用 `--allow-late`）→ `twgm-ledger --verify` `sqlite_rows: 1443`、`chains_match: True` → 審計 `status: INCOMPLETE`、`observed_days: 5`、`streak_days: 4`、`decision_days: 2`、`missed_days: 3`、`errors: []`、`notes` 含 `data_stale` 與 `observation_incomplete`（見 `TASK-20261227-010/evidence/daily/2026-12-29.md`、`daily/2026-12-29.json`）。**2026-12-30（週三）** 每日盤前 automation 第 3 次觸發（08:15）**成功**（Lead 2026-12-30 13:50 更正：本次實際由 automation 觸發執行，原「手動備援執行」記載有誤）：`twgm-sync --no-finmind --no-universe-refresh`（08:15:43–08:15:55，退出碼 0）補入 `2026-12-29` 250 列（`daily_prices` 270,530 → 270,780；`daily_chips` 257,547 → 257,742；`universe_stocks` 315 列／核心 250 檔不變）→ 08:16:20–08:16:24 寫入 `2026-12-30` `decision` 750 筆（`run_id 2026-12-30_v2-baseline_33368942`、`recorded_at 2026-12-30T08:16:23+08:00`，早於 09:00；未用 `--allow-late`）→ `twgm-ledger --verify` `sqlite_rows: 2193`、`jsonl_rows: 2193`、`chains_match: True` → 審計 **`status: COMPLETE`**、`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`、`errors: []`、`notes` 含 `data_stale` 與 `observation_complete`（見 `TASK-20261227-010/evidence/daily/2026-12-30.md`、`daily/2026-12-30.json`、`2026-12-30-verify_forward_ledger_export.json`）；Lead 已暫停每日盤前 automation（見 §3.1）。
- 本檔數字以 `TASK-20261227-010/evidence/P1_RESTORE_REPORT.md`、`TASK-20261227-010/evidence/daily/2026-12-28.md`、`2026-12-29.md` 與 `2026-12-30.md` 為準；後續交易日結果（若 Owner 決定續跑）寫入同目錄 `daily/<YYYY-MM-DD>.md`（現有 `2026-12-28.md`、`2026-12-29.md`、`2026-12-30.md`）。

## 3. 每日盤前流程（台北時間 09:00 前）

> 以下為後續每日的標準操作；`TASK-20261226-006` 本身**不執行**任何寫入指令（不跑 `twgm-sync`／`twgm-ledger`）。`TASK-20261227-010`（已合併 `fd55440`）恢復 P1 每日執行（`twgm-sync --no-universe-refresh`、補記漏跑日與每日盤前排程）；實際同步與補記已由 Integrator 於合併後在 canonical `main` 執行（見該任務 `evidence/P1_RESTORE_REPORT.md`），2026-12-28 起由每日盤前 automation（或手動備援）依本節執行。（2026-12-30：P1 已達 `COMPLETE`、automation 已暫停；本節保留供 Owner 決定續跑或另立新觀察期時使用。）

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
- **目前狀態（2026-12-30）**：P1 觀察期已達 `COMPLETE`（見狀態提醒與 §2），**Lead 已暫停此 automation（`status: paused`）**；`COMPLETE` 後不再自動寫入，後續是否續跑或調整由 Owner 決定（見下方第 3 次觸發結果與「automation 已暫停」）。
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
- **首次觸發結果（2026-12-28 08:15，如實記錄）**：automation `aut_2b735d4de001F28fFktdahN3l4` 於 `2026-12-28T08:15:00+08:00` 觸發（`runCount: 1`、`nextDueAt 2026-12-29T08:15:00+08:00`），但子代理 session 因模型路由冷卻（`AI.Error.RateLimit`）失敗、未執行任何步驟（未 sync、未寫 `decision`／`missed`）；Lead 於 12:21 依上列「已逾 09:00」規則以 `twgm-ledger --missed` 如實記錄 `2026-12-28`（未補寫 `decision`、未用 `--allow-late`），審計 `observed_days: 4`、`streak_days: 3`、`errors: []`。詳見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/daily/2026-12-28.md`。
- **第 2 次觸發結果（2026-12-29 08:15，成功）**：automation `aut_2b735d4de001F28fFktdahN3l4` 於 `2026-12-29T08:15:00+08:00` 觸發（`runCount: 2`、`nextDueAt 2026-12-30T08:15:00+08:00`、`expires 2027-01-31T23:59`）；子代理完成：交易日判定（TWSE 官方 `holidaySchedule`／`MFI94U`：2026-12-29 為交易日、T-1 為 `2026-12-28`）→ `twgm-sync --no-finmind --no-universe-refresh`（補入 `2026-12-28` 250 列）→ 08:16:40 `twgm-ledger` 寫入 `2026-12-29` `decision` 750 筆（`run_id 2026-12-29_v2-baseline_8129c333`、`rows_inserted: 750`；`recorded_at` 早於 09:00）→ `twgm-ledger --verify` `chains_match: True` → 審計 `status: INCOMPLETE`、`observed_days: 5`、`streak_days: 4`、`errors: []`（`notes` 含 `data_stale`、`observation_incomplete`）。詳見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/daily/2026-12-29.md` 與 `daily/2026-12-29.json`。
- **第 3 次觸發結果（2026-12-30 08:15，成功；P1 達 `COMPLETE`）**：automation `aut_2b735d4de001F28fFktdahN3l4` 於 `2026-12-30T08:15:00.012+08:00` 觸發（`runCount: 3`；Lead 2026-12-30 13:50 更正：本次實際由 automation 觸發執行，原「手動備援執行」記載有誤，執行內容與結果不變）；子代理完成：交易日判定（TWSE 官方 `holidaySchedule`／`MFI94U`：2026-12-30 為交易日、T-1 為 `2026-12-29`）→ `twgm-sync --no-finmind --no-universe-refresh`（補入 `2026-12-29` 250 列）→ 08:16:20–08:16:24 `twgm-ledger` 寫入 `2026-12-30` `decision` 750 筆（`run_id 2026-12-30_v2-baseline_33368942`、`rows_inserted: 750`；`recorded_at 2026-12-30T08:16:23+08:00` 早於 09:00）→ `twgm-ledger --verify` `sqlite_rows: 2193`、`chains_match: True` → 審計 **`status: COMPLETE`**、`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`、`errors: []`（`notes` 含 `data_stale`、`observation_complete: streak_days=5 >= target_days=5`）。詳見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/evidence/daily/2026-12-30.md`、`daily/2026-12-30.json`、`2026-12-30-verify_forward_ledger_export.json`。
- **automation 已暫停（2026-12-30，Lead）**：P1 觀察期達 `COMPLETE` 後，Lead 已暫停 automation `aut_2b735d4de001F28fFktdahN3l4`（`status: paused`；`runCount: 3`、`lastRunAt 2026-12-30T08:15:00.012+08:00`、`expires 2027-01-31T23:59`）；`COMPLETE` 後不再自動寫入（流程第 1 步：審計為 `COMPLETE` 即停止）。後續是否續跑、調整或另立新觀察期由 Owner 決定。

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

- canonical `data/tw_gm.sqlite` 的 `daily_prices` 最新交易日截至 2026-12-30 08:16 為 **2026-12-29**（2026-12-30 08:15 盤前同步補入 250 列；`2026-12-30` 收盤尚未同步，審計 `notes` 有 `data_stale`）。P1 觀察期已於 2026-12-30 08:16 審計達 `COMPLETE`（見狀態提醒），依 §3.1 流程第 1 步**不再自動寫入**（automation 已暫停）。若 Owner 決定續跑、另立新觀察期或之後有其他任務要寫入 ledger，**仍須先同步新資料**：`uv run --no-sync twgm-sync --no-finmind --no-universe-refresh`（不得省略 `--no-universe-refresh`）。
- 審計只以現有 `daily_prices` 判定交易日曆：`data_latest_trade_date` 會明示資料最新日；若資料落後，`notes` 會出現 `calendar_limit`（日曆 proxy 只到資料最新日，之後交易日未知）或 `data_stale`（資料最新日早於 `calendar_end`）。
- 若 ledger 日期晚於資料最新日，`streak_days` 會是 0（無法確認該日是否為交易日），**不得**視為已完成；未同步不會被誤判為完成。

## 7. 已知限制與待決

- **交易日曆 proxy**：只用 `daily_prices` 的 distinct `trade_date`，沒有外部交易日曆；資料同步落後時無法得知其後交易日。**`TASK-20261227-011` 查證（2026-12-27，`docs/TRADING_CALENDAR_NOTES.md`）**：`daily_prices` 含非交易日 `2026-10-23`（颱風休市，285 列 `volume=0`）、缺官方交易日 `2025-08-01`，故 proxy 與官方交易日曆不一致；目前 ledger 自 `2026-12-22` 起未受影響，後續應改以官方 `benchmark_series` `TAIEX_TOTAL_RETURN` 日期為準（P2-C 或另案）。
- **每日盤前排程**：OpenCode automation（週一至週五 08:15 台北時間）依賴 OpenCode 與環境開啟，未開不觸發；不保證自動成功（見 §3.1）。
- **`mode=ro&immutable=1` 不讀非空 `-wal`**：審計請在寫入者結束後執行（`twgm-ledger` 結束時會關閉連線並 checkpoint）。若 DB 旁有非空 `-wal` 或 `-shm`，報告 `notes` 會標 `wal_present`／`shm_present`，此時結果可能未含 WAL 內容。
- **空帳本**：`forward_ledger` 0 筆且 JSONL／head 無資料時視為「尚未開始」：`empty_ledger: true`、`verify_ok: true`、`status: INCOMPLETE`；既有驗證器對空檔的原始錯誤（`jsonl_missing`／`jsonl_empty`／`head_missing`）保留在 `verify_errors`。
- **`missed` 紀錄的 `composite_score`（`TASK-20261227-008` 已修正）**：`tw_gm.validation.ledger.record_missed_forward_run` 寫入的 `v2-baseline` missed 紀錄 `composite_score` 為 `null`（漏跑日沒有分數）。`scripts/verify_forward_ledger_export.py` 自 `TASK-20261227-008` 起對 `v2-baseline` 依 `record_type` 區分：`decision` 仍要求 `composite_score` 為有限數值（否則 `v2_baseline_composite_score_invalid`），`missed` 要求 `composite_score` 為 `null`（非 `null` 則報 `v2_baseline_missed_composite_score_nonnull` 並計入 `v2_baseline_missed_composite_score_nonnull_count`）。因此 `--missed` 可如實記錄並計入觀察日／`streak_days`，不再導致審計 `FAIL`；修正前的「`--missed` 會導致審計 FAIL」警示已移除。
- 審計工具與測試通過**不等於**策略有效；P1 觀察期依審計規則於 2026-12-30 08:16 達 `COMPLETE`（`observed_days: 6`、`streak_days: 5 >= target 5`、`decision_days: 3`、`missed_days: 3`；6 日＝3 `decision`＋3 `missed`，其中 `2026-12-23`、`2026-12-24`、`2026-12-28` 為 missed；`forward_ledger` 2,193 筆），此為觀察期達標，**不代表策略有效**（模型／策略仍 NOT VERIFIED）。達標後每日盤前 automation 已暫停（不再自動寫入）；後續是否續跑或調整由 Owner 決定。

## 8. 相關檔案

- 核准 SPEC：`ai-factory/tasks/tw-gravity-momentum/TASK-20261226-006/02_SPEC.md`、`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-008/02_SPEC.md`、`ai-factory/tasks/tw-gravity-momentum/TASK-20261227-010/02_SPEC.md`
- 審計工具與測試：`scripts/audit_p1_observation.py`、`tests/test_audit_p1_observation.py`
- 同步選項（`--no-universe-refresh`）：`src/tw_gm/data/pipeline.py`（`DataPipeline.sync_all(refresh_universe=...)`）、`src/tw_gm/cli.py`（`cmd_sync`）、`tests/test_sync_universe_guard.py`
- 既有驗證器：`scripts/verify_forward_ledger_export.py`（`TASK-20261227-008` 起 `v2-baseline` 依 `record_type` 區分 `composite_score`：`decision` 為有限數值、`missed` 為 `null`）
- 驗證與進度文件：`docs/VALIDATION.md`、`docs/ROADMAP.md`、`MEMORY.md`
- 交易日曆查證（`TASK-20261227-011`）：`docs/TRADING_CALENDAR_NOTES.md`、`docs/P2_DATA_SOURCES.md` §7
