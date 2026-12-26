# VALIDATION｜tw-gravity-momentum

整理自 `docs/reference/plan_v4.md` §4（2026-12-21）、舊 `HANDOFF.md`（2026-12-22）與已合併／進行中任務（`TASK-20261226-002`～`005`）的交付證據。

## 1. 目前驗證狀態（2026-12-26）

| 維度 | 狀態 | 說明 |
| --- | --- | --- |
| 程式 | **PASS（測試，任務 worktree）** | 2026-12-26 任務 worktree（Python 3.12.14，`uv run --no-sync pytest -v`）：107 項既有＋25 項新增（TASK-20261226-005）全數通過（132 passed）。`TASK-20261226-002`（驗證器 24 項）、`003`（P2 第一階段 37 項）與 `004`（受控匯入 24 項）已合併；P2 新表、coverage 與 DB 還原僅以合成資料測試。canonical 主線 checkout 未另建 `.venv` 重跑。 |
| 資料 | **LIMITED** | P1 正式匯出檔（JSONL + head）已唯讀驗證通過（`ok: true`、690 行、`head_matches: true`、0 errors），並於合併後由 Integrator 匯入 canonical 本機 `ledger/`（不進 Git；基線 manifest `ledger/formal_ledger_baseline.json` 進 Git）。`TASK-20261226-005` 提供受控 DB 還原／遷移工具（唯讀備份舊 DB、integrity、套用 `price_observations`／`benchmark_series`、P1 SQLite 鏈與 JSONL 一致才原子放置）；**實際還原 canonical `data/tw_gm.sqlite` 與實測 `reports/coverage.csv` 待合併後由 Integrator 執行（目前 NOT RUN）**。外部歷史回補、官方報酬指數接入、舊 `daily_prices` 口徑修正與資料補齊**均未做**；`daily_prices` 覆蓋 2022-12 起、多項欄位缺漏、價格口徑混寫、`^TWII` 不含息、總經 CSV 未逐筆核實（舊環境 2026-12-21 實測）。 |
| 模型 | **NOT VERIFIED** | v4 模型（`G/F/Dp/B/T/M/E`）尚未實作；現為 v2-baseline。 |
| 策略 | **NOT VERIFIED** | 尚未凍結門檻與 v4 規格；無正式前瞻證據（P1 連續 5 交易日觀察期未確認完成）、無獨立盲測。所有分數標「實驗分數｜未通過驗證」。 |

> 程式或資料局部通過不等於策略有效；策略未驗證也不是程式失敗。四維分開回報。

## 2. 前瞻帳本證據（P1）

- 首筆正式 `v2-baseline` 紀錄：2026-12-22 08:04 +08:00，690 筆 = 230 檔 × 20/60/252；寫入時 `twgm-ledger --verify` 回報 `chains_match: True`（來源：舊 HANDOFF）。
- 封存 `p1-draft` 250 筆與 legacy 120 筆不列正式前瞻證據。
- P1 完成條件：連續 5 個交易日成功或如實記漏跑、重跑不重複、雜湊鏈驗證通過。**尚未確認完成**。
- 匯出檔唯讀驗證（`TASK-20261226-002`）：`forward_ledger.jsonl` 690 行／1,401,901 bytes、`daily_head.json` 299 bytes；`ok: true`、`error_count: 0`、`head_matches: true`、`unique_key_count: 690`、`duplicate_key_count: 0`、`chain_head_sha256 = 8f91a002e4f3fad8b3c6bbfc1b29bbed5ba6c90ee7d03ab72401c3fc09688339`。摘要見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261226-002/evidence/verification_summary.json`。
- 受控匯入（`TASK-20261226-004`）：`scripts/import_forward_ledger_export.py`（stdlib-only；先比對 `ledger/formal_ledger_baseline.json`、呼叫既有驗證器、拒絕覆寫、暫存檔＋原子 rename）把兩檔匯入 canonical 本機 `ledger/`；資料檔 `.gitignore` 排除、不進 Git／交接包；合併後已由 Integrator 在 canonical `main` 執行實際匯入與重新驗證（SPEC §3.4）。
- DB 還原／遷移（`TASK-20261226-005`）：`scripts/restore_p2_database.py`（stdlib-only；以唯讀 SQLite URI `mode=ro&immutable=1`＋`Connection.backup()` 快照舊 DB 至暫存檔——來源有非空 `-wal` 時改以位元組複本在暫存位置還原，避免在舊工作區產生 `-shm`／`-wal`；`PRAGMA integrity_check` 須為 `ok`；套用 `schema.sql` 新增 `price_observations`／`benchmark_series`；`forward_ledger` 依 `rowid` 逐筆驗鏈並呼叫既有 `scripts/verify_forward_ledger_export.py` 比對 JSONL 筆數與鏈頭，`chains_match` 為真才通過；目的地已存在即拒絕覆寫；暫存檔 checkpoint／切回 DELETE journal mode 後原子放置；任何失敗清除暫存檔且不建立目的地）。合成資料測試 25 項。**尚未對舊 DB 或 canonical `data/tw_gm.sqlite` 實際執行**（SPEC §3.2 由合併後 Integrator 執行；SQLite `forward_ledger` 表還原結果以任務 evidence 為準）。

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

- `daily_prices` 無 `raw_close`／`adj_close` 與來源；無法從已存 `close` 推知口徑。
- 加權股價報酬指數（含息）尚未接入；`^TWII` 不含息會低估基準而偏袒策略。
- 無 `coverage.csv` 逐股逐欄清冊。
- 停牌／下市／漲跌停與缺值處理未落實。
- `config/tw_macro_history.csv` 未逐筆對照官方來源。
- 月營收／季報無原始首發與修訂版本時間戳。

## 5. 本次 onboarding 已做的驗證

- `ai-factory` 工具測試 15 項通過（`python3 -m unittest discover -s ai-factory/tests -v`）。
- 本專案原始碼／測試未於 onboarding 重新執行；舊有 22 項與 2 個未提交測試（13 + 5 項）的來源與明細見舊 HANDOFF 與盤點清單。

## 6. 後續任務驗證紀錄（2026-12-26）

- `TASK-20261226-002`：`scripts/verify_forward_ledger_export.py`＋`tests/test_verify_forward_ledger_export.py`（24 項，合成資料）已合併 `main`（merge `5bd1694`）；對舊工作區匯出檔唯讀驗證通過（見 §2）。
- `TASK-20261226-003`：P2 第一階段（`price_observations`、`benchmark_series`、`benchmark.py`、`twgm-coverage`）＋37 項合成測試已合併 `main`（merge `da0f660`）；正式資料回補／migration 未執行。
- `TASK-20261226-004`：`scripts/import_forward_ledger_export.py`、`ledger/formal_ledger_baseline.json`、`tests/test_import_forward_ledger_export.py`（24 項，合成資料）；worktree `uv run --no-sync pytest -v` → 107 passed（83 既有＋24 新增），退出碼 0。已合併 `main`（merge `e555bd2`）；合併後由 Integrator 完成 canonical 匯入與重新驗證。詳見任務 `evidence/TEST_REPORT.md`。
- `TASK-20261226-005`：`scripts/restore_p2_database.py`、`tests/test_restore_p2_database.py`（25 項，合成資料；正向＋負向／邊界，覆蓋 AC-1～AC-3）；worktree `uv run --no-sync pytest -v` → 132 passed（107 既有＋25 新增），退出碼 0。實際還原舊 DB 與 `twgm-coverage` 實測屬合併後 Integrator 步驟（目前 **NOT RUN**）；外部回補、官方報酬指數、模型／策略仍 NOT RUN／NOT VERIFIED。詳見任務 `evidence/TEST_REPORT.md`。
- 尚未執行的正式步驟：合併後在 canonical `main` 的實際 DB 還原／遷移與 coverage 實測（`TASK-20261226-005` AC-6，由 Integrator 執行）；P2 第二階段-B 外部歷史回補與官方報酬指數接入；P1 連續 5 交易日觀察期核實；模型／策略驗證。
