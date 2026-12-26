# ROADMAP｜tw-gravity-momentum

更新日：2026-12-26（onboarding；同日晚間更新 TASK-20261226-002～006 進度）。主要依據：`docs/reference/plan_v4.md`（2026-12-21）、舊 `/Users/mikechang/AI_程式設計/HANDOFF.md`（2026-12-22）與已合併任務的交付證據。

## 文件狀態提醒

- `plan_v4.md` 標題與 §6 仍寫「提案，待使用者確認」；舊 `HANDOFF.md` 則稱其為「已核准的 v4 開發計畫」。**此衝突待 Owner 確認**（見 `DECISIONS.md` Q-002）。在確認前，各階段範圍以任務 `02_SPEC.md` 經 Owner 核准者為準。
- 路線圖工期是原始預估，非承諾；狀態欄只反映有證據的進度。

## 階段總覽

| 階段 | 內容 | 狀態（2026-12-26） | 證據／備註 |
| --- | --- | --- | --- |
| **P0** 盤點與基線 | Git 比對、DB 盤點、`MU` 補齊、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4 | **已完成**（舊交接記載） | `docs/reference/plan_v4.md` §5 |
| **P1** 前瞻帳本定案與啟動 | `forward_ledger` 欄位定案、只增不改 Trigger、JSONL 雜湊鏈 + `daily_head.json`、每日 08:15 排程 | **進行中／觀察期 `INCOMPLETE`（1/5 交易日）**：2026-12-22 寫入首筆正式 `v2-baseline`（690 筆）；匯出檔（JSONL + head）已於 `TASK-20261226-002` 唯讀驗證通過（`ok: true`、690 行、0 errors）；`TASK-20261226-004` 受控匯入工具與基線 manifest 已合併（資料檔在 canonical 本機 `ledger/`、不進 Git，合併後已由 Integrator 匯入並重新驗證）；`TASK-20261226-005` 已合併（merge `cc0d3e6`），合併後由 Integrator 受控還原 canonical `data/tw_gm.sqlite`（`forward_ledger` 690 筆、`chains_match: true`、`outcomes_rows: 0`）。`TASK-20261226-006`（worktree 實作，待審查／合併）新增唯讀審計 CLI `scripts/audit_p1_observation.py`、40 項合成測試與每日手冊 `docs/P1_OBSERVATION.md`；依現況（僅 `2026-12-22` 一天）觀察期如實為 **`INCOMPLETE`（`observed_days: 1`、`streak_days: 1`）**，合併後實際審計由 Integrator 執行（目前 NOT RUN）；後續交易日需先同步新資料（`daily_prices` 最新日 `2026-12-22`）再每日盤前寫入 | `ledger/formal_ledger_baseline.json`；`scripts/verify_forward_ledger_export.py`、`scripts/import_forward_ledger_export.py`、`scripts/restore_p2_database.py`、`scripts/audit_p1_observation.py`；`docs/P1_OBSERVATION.md`；任務 002／004／005／006 證據 |
| **P2** 資料地基修正 | `raw_close`／`adj_close` 分離；加權股價報酬指數；`coverage.csv`；免費歷史回補（2012 起可行範圍）；停牌／下市／漲跌停處理；核實 `tw_macro_history.csv` | **第一階段已合併（`TASK-20261226-003`）**：新增 `price_observations`、`benchmark_series` 兩表、`src/tw_gm/db/benchmark.py`、`twgm-coverage`（僅合成資料測試；舊 `daily_prices` 未改、讀取者未切換）。**第二階段-A 已合併（`TASK-20261226-005`，merge `cc0d3e6`）**：受控 DB 還原／遷移 CLI `scripts/restore_p2_database.py`＋26 項合成測試；合併後由 Integrator 在 canonical `main` 完成實際還原（`integrity_check: ok`、新表存在且為空、`forward_ledger` 690 筆、`chains_match: true`）與 `reports/coverage.csv` 實測（9,469 列；OK 6,429／PARTIAL 1,858／EMPTY 673／MISSING 509）。**第二階段-B（外部歷史回補、官方報酬指數接入）未開始（NOT RUN）**；舊 `daily_prices` 口徑未修正、資料未補齊 | `docs/DATA_DICTIONARY.md` §11–§13；`tests/test_price_observations.py`、`test_benchmark_series.py`、`test_coverage.py`、`test_restore_p2_database.py`；任務 005 `evidence/DB_MIGRATION_REPORT.md` |
| **P3** v4 模型再工程 | `G / F / Dp / B / T / M / E`、合成前重標準化、三榜 20D／60D／長期、金融股專用 G、市場煞車 `market-risk-v1`、事件表 | 未開始 | v4 §2–3 |
| **P4** 首輪驗證與凍結 | 預登記 `HYPOTHESES.md`；4 組比較（固定版／等權／60D 動能／0050）；開盤 vs 收盤敏感度；消融；凍結正式前瞻基準 | 未開始 | v4 §4；`HYPOTHESES.md` 尚未凍結 |
| **P5** 調權挑戰版 | 有上限的定期調權 + 三態挑戰版，影子版本並行 ≥1 季 | 未開始 | v4 §5 |
| **P6** 介面與共同試用 | Streamlit 五分頁擴充、詞庫 Help、10 萬元零股虛擬帳戶、1–2 位朋友隔離試用 | 未開始 | v4 §5 |

## 最近里程碑（Lead 待辦）

1. Owner 驗收／核准合併 `TASK-20261226-006`；合併後由 Integrator 在 canonical `main` 依 SPEC §3.3 執行唯讀審計（`scripts/audit_p1_observation.py`），證據寫入任務 `evidence/P1_OBSERVATION_REPORT.md` 與 `p1_observation_report.json`；預期 `status: INCOMPLETE`（1/5 日）。
2. P1 觀察期恢復每日執行（後續任務／Owner 決定）：先以 `twgm-sync` 同步新資料（`daily_prices` 最新日目前為 `2026-12-22`），再依 `docs/P1_OBSERVATION.md` 每日 09:00 前執行 `twgm-ledger`；漏跑如實 `--missed`，不得用 `--allow-late`。另需處理「missed 紀錄 `composite_score` 為 NULL 與既有驗證器要求數值」的跨任務不一致（見 `MEMORY.md` §2）。
3. P2 第二階段-B（另立 type C/D 任務、含四維驗收）：外部歷史資料回補、官方加權股價報酬指數接入、舊讀取者切換、事件處理、總經 CSV 核實。舊 `daily_prices` 口徑未修正、資料未補齊。
4. 其餘待決：GitHub remote（`DECISIONS.md` Q-004）。

## 歷史參考（不直接作為現行指令）

- 舊 `.ai-factory/tasks/TASK-20261222-001/`：靜態 CLI 入口檢查（13 項），已交付；測試檔未匯入。
- 舊 `.ai-factory/tasks/TASK-20261222-002/`：P2 價格口徑合成重現（5 項）與設計提案 `25_P2_PRICE_DESIGN.md`；PASS_WITH_WARNINGS，兩輪；未匯入。
- 舊 `debug+QA/`：v2 時期報告，已隨 Git 歷史匯入，屬歷史參考。
