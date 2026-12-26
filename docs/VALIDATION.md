# VALIDATION｜tw-gravity-momentum

整理自 `docs/reference/plan_v4.md` §4（2026-12-21）、舊 `HANDOFF.md`（2026-12-22）與已合併任務（`TASK-20261226-002`～`004`）的交付證據。

## 1. 目前驗證狀態（2026-12-26）

| 維度 | 狀態 | 說明 |
| --- | --- | --- |
| 程式 | **PASS（測試，任務 worktree）** | 2026-12-26 任務 worktree（Python 3.12.14，`uv run --no-sync pytest -v`）：83 項既有＋24 項新增（TASK-20261226-004）全數通過。`TASK-20261226-002`（驗證器 24 項）與 `TASK-20261226-003`（P2 第一階段 37 項）已合併；P2 新表與 coverage 僅合成資料測試。canonical 主線 checkout 未另建 `.venv` 重跑。 |
| 資料 | **LIMITED** | P1 正式匯出檔（JSONL + head）已唯讀驗證通過（`ok: true`、690 行、`head_matches: true`、0 errors）；合併後由 Integrator 以 `TASK-20261226-004` 的受控匯入工具匯入 canonical 本機 `ledger/`（SPEC §3.4；資料檔不進 Git；基線 manifest `ledger/formal_ledger_baseline.json` 進 Git）。**SQLite `forward_ledger` 表未還原、DB 未匯入**；P2 正式資料回補／migration 未執行；`daily_prices` 覆蓋 2022-12 起、多項欄位缺漏、價格口徑混寫、`^TWII` 不含息、總經 CSV 未逐筆核實（舊環境 2026-12-21 實測）。 |
| 模型 | **NOT VERIFIED** | v4 模型（`G/F/Dp/B/T/M/E`）尚未實作；現為 v2-baseline。 |
| 策略 | **NOT VERIFIED** | 尚未凍結門檻與 v4 規格；無正式前瞻證據（P1 連續 5 交易日觀察期未確認完成）、無獨立盲測。所有分數標「實驗分數｜未通過驗證」。 |

> 程式或資料局部通過不等於策略有效；策略未驗證也不是程式失敗。四維分開回報。

## 2. 前瞻帳本證據（P1）

- 首筆正式 `v2-baseline` 紀錄：2026-12-22 08:04 +08:00，690 筆 = 230 檔 × 20/60/252；寫入時 `twgm-ledger --verify` 回報 `chains_match: True`（來源：舊 HANDOFF）。
- 封存 `p1-draft` 250 筆與 legacy 120 筆不列正式前瞻證據。
- P1 完成條件：連續 5 個交易日成功或如實記漏跑、重跑不重複、雜湊鏈驗證通過。**尚未確認完成**。
- 匯出檔唯讀驗證（`TASK-20261226-002`）：`forward_ledger.jsonl` 690 行／1,401,901 bytes、`daily_head.json` 299 bytes；`ok: true`、`error_count: 0`、`head_matches: true`、`unique_key_count: 690`、`duplicate_key_count: 0`、`chain_head_sha256 = 8f91a002e4f3fad8b3c6bbfc1b29bbed5ba6c90ee7d03ab72401c3fc09688339`。摘要見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261226-002/evidence/verification_summary.json`。
- 受控匯入（`TASK-20261226-004`）：`scripts/import_forward_ledger_export.py`（stdlib-only；先比對 `ledger/formal_ledger_baseline.json`、呼叫既有驗證器、拒絕覆寫、暫存檔＋原子 rename）把兩檔匯入 canonical 本機 `ledger/`；資料檔 `.gitignore` 排除、不進 Git／交接包；實際匯入於合併後由 Integrator 在 canonical `main` 執行（SPEC §3.4）。**SQLite `forward_ledger` 表未還原、DB 未匯入**（另案）。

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
- `TASK-20261226-004`：`scripts/import_forward_ledger_export.py`、`ledger/formal_ledger_baseline.json`、`tests/test_import_forward_ledger_export.py`（24 項，合成資料）；worktree `uv run --no-sync pytest -v` → 107 passed（83 既有＋24 新增），退出碼 0。詳見任務 `evidence/TEST_REPORT.md`。
- 尚未執行的正式步驟：合併後在 canonical `main` 的實際匯入與重新驗證（AC-7，由 Integrator 執行）；SQLite DB 匯入／還原；P1 連續 5 交易日觀察期核實。
