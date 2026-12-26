# ROADMAP｜tw-gravity-momentum

更新日：2026-12-26（onboarding；同日晚間更新 TASK-20261226-002～004 進度）。主要依據：`docs/reference/plan_v4.md`（2026-12-21）、舊 `/Users/mikechang/AI_程式設計/HANDOFF.md`（2026-12-22）與已合併任務的交付證據。

## 文件狀態提醒

- `plan_v4.md` 標題與 §6 仍寫「提案，待使用者確認」；舊 `HANDOFF.md` 則稱其為「已核准的 v4 開發計畫」。**此衝突待 Owner 確認**（見 `DECISIONS.md` Q-002）。在確認前，各階段範圍以任務 `02_SPEC.md` 經 Owner 核准者為準。
- 路線圖工期是原始預估，非承諾；狀態欄只反映有證據的進度。

## 階段總覽

| 階段 | 內容 | 狀態（2026-12-26） | 證據／備註 |
| --- | --- | --- | --- |
| **P0** 盤點與基線 | Git 比對、DB 盤點、`MU` 補齊、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4 | **已完成**（舊交接記載） | `docs/reference/plan_v4.md` §5 |
| **P1** 前瞻帳本定案與啟動 | `forward_ledger` 欄位定案、只增不改 Trigger、JSONL 雜湊鏈 + `daily_head.json`、每日 08:15 排程 | **進行中**：2026-12-22 寫入首筆正式 `v2-baseline`（690 筆）；匯出檔（JSONL + head）已於 `TASK-20261226-002` 唯讀驗證通過（`ok: true`、690 行、0 errors）；`TASK-20261226-004` 新增受控匯入工具與基線 manifest（資料檔留本機 `ledger/`、不進 Git；合併後由 Integrator 執行匯入）。連續 5 個交易日觀察期完成與否**尚未驗證**；SQLite DB **未匯入** | `ledger/formal_ledger_baseline.json`；`scripts/verify_forward_ledger_export.py`、`scripts/import_forward_ledger_export.py`；任務 002／004 證據 |
| **P2** 資料地基修正 | `raw_close`／`adj_close` 分離；加權股價報酬指數；`coverage.csv`；免費歷史回補（2012 起可行範圍）；停牌／下市／漲跌停處理；核實 `tw_macro_history.csv` | **第一階段已合併（`TASK-20261226-003`）**：新增 `price_observations`、`benchmark_series` 兩表、`src/tw_gm/db/benchmark.py`、`twgm-coverage`（僅合成資料測試；舊 `daily_prices` 未改、讀取者未切換）。**正式資料回補／migration／正式 DB 套用未執行** | `docs/DATA_DICTIONARY.md` §11–§13；`tests/test_price_observations.py`、`test_benchmark_series.py`、`test_coverage.py` |
| **P3** v4 模型再工程 | `G / F / Dp / B / T / M / E`、合成前重標準化、三榜 20D／60D／長期、金融股專用 G、市場煞車 `market-risk-v1`、事件表 | 未開始 | v4 §2–3 |
| **P4** 首輪驗證與凍結 | 預登記 `HYPOTHESES.md`；4 組比較（固定版／等權／60D 動能／0050）；開盤 vs 收盤敏感度；消融；凍結正式前瞻基準 | 未開始 | v4 §4；`HYPOTHESES.md` 尚未凍結 |
| **P5** 調權挑戰版 | 有上限的定期調權 + 三態挑戰版，影子版本並行 ≥1 季 | 未開始 | v4 §5 |
| **P6** 介面與共同試用 | Streamlit 五分頁擴充、詞庫 Help、10 萬元零股虛擬帳戶、1–2 位朋友隔離試用 | 未開始 | v4 §5 |

## 最近里程碑（Lead 待辦）

1. Owner 驗收／核准合併 `TASK-20261226-004`；合併後由 Integrator 在 canonical `main` 執行受控匯入（SPEC §3.4）並重新驗證，證據寫入任務 `evidence/IMPORT_REPORT.md`。
2. P1 觀察期狀態核實（連續 5 個交易日）；SQLite `forward_ledger` 還原／DB 匯入另立任務（目前**未執行**）。
3. P2 後續（另立 type C/D 任務、含四維驗收）：正式資料回補、migration 套用新表、舊讀取者切換、事件處理、總經 CSV 核實、正式 DB 的 `coverage.csv`。
4. 其餘待決：GitHub remote（`DECISIONS.md` Q-004）。

## 歷史參考（不直接作為現行指令）

- 舊 `.ai-factory/tasks/TASK-20261222-001/`：靜態 CLI 入口檢查（13 項），已交付；測試檔未匯入。
- 舊 `.ai-factory/tasks/TASK-20261222-002/`：P2 價格口徑合成重現（5 項）與設計提案 `25_P2_PRICE_DESIGN.md`；PASS_WITH_WARNINGS，兩輪；未匯入。
- 舊 `debug+QA/`：v2 時期報告，已隨 Git 歷史匯入，屬歷史參考。
