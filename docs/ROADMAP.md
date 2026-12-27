# ROADMAP｜tw-gravity-momentum

更新日：2026-12-27（onboarding 2026-12-26；更新 TASK-20261226-002～007 進度；TASK-20261227-008 修正 missed 驗證規則與 remote 狀態；同步 007 合併後實際回補與 008 合併狀態；補 009 合併 `120fb03` 與 010 交付內容）。主要依據：`docs/reference/plan_v4.md`（2026-12-21）、舊 `/Users/mikechang/AI_程式設計/HANDOFF.md`（2026-12-22）與已合併任務的交付證據。

## 文件狀態提醒

- `plan_v4.md` 標題與 §6 仍寫「提案，待使用者確認」；舊 `HANDOFF.md` 則稱其為「已核准的 v4 開發計畫」。**此衝突待 Owner 確認**（見 `DECISIONS.md` Q-002）。在確認前，各階段範圍以任務 `02_SPEC.md` 經 Owner 核准者為準。
- 路線圖工期是原始預估，非承諾；狀態欄只反映有證據的進度。

## 階段總覽

| 階段 | 內容 | 狀態（2026-12-27） | 證據／備註 |
| --- | --- | --- | --- |
| **P0** 盤點與基線 | Git 比對、DB 盤點、`MU` 補齊、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4 | **已完成**（舊交接記載） | `docs/reference/plan_v4.md` §5 |
| **P1** 前瞻帳本定案與啟動 | `forward_ledger` 欄位定案、只增不改 Trigger、JSONL 雜湊鏈 + `daily_head.json`、每日 08:15 排程 | **進行中／觀察期 `INCOMPLETE`（1/5 交易日）**：2026-12-22 寫入首筆正式 `v2-baseline`（690 筆）；匯出檔（JSONL + head）已於 `TASK-20261226-002` 唯讀驗證通過（`ok: true`、690 行、0 errors）；`TASK-20261226-004` 受控匯入工具與基線 manifest 已合併（資料檔在 canonical 本機 `ledger/`、不進 Git，合併後已由 Integrator 匯入並重新驗證）；`TASK-20261226-005` 已合併（merge `cc0d3e6`），合併後由 Integrator 受控還原 canonical `data/tw_gm.sqlite`（`forward_ledger` 690 筆、`chains_match: true`、`outcomes_rows: 0`）。`TASK-20261226-006`（P1 觀察期核實）已合併（merge `1276148`）：新增唯讀審計 CLI `scripts/audit_p1_observation.py`、40 項合成測試與每日手冊 `docs/P1_OBSERVATION.md`；合併後由 Integrator 在 canonical `main` 實際審計完成（`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`sqlite_rows: 690`、`chains_match: true`、`errors: []`；見 006 `evidence/P1_OBSERVATION_REPORT.md`）。`TASK-20261227-008` 已合併（merge `bae2388`）：修正驗證器對 `v2-baseline` `missed` 的 `composite_score` 規則（`decision` 要求有限數值、`missed` 要求 `null`；非 `null` 報 `v2_baseline_missed_composite_score_nonnull`），移除「`--missed` 會導致審計 FAIL」的限制並同步文件；canonical `main` 測試 272 passed。`TASK-20261227-009` 已合併（merge `120fb03`）：驗證器補 `v2-baseline` `missed` 缺 `composite_score` 鍵檢查（`v2_baseline_missed_composite_score_missing`）並同步 remote／已合併狀態文件；canonical `main` 測試 274 passed；正式帳本與審計結果不變。`TASK-20261227-010`（核准 SPEC；待審查／合併）：新增 `twgm-sync --no-universe-refresh`（`DataPipeline.sync_all(refresh_universe=False)` 不重建 `universe_stocks`、仍寫最新快照價格；預設不變）與 8 項離線測試（worktree 282 passed）；`docs/P1_OBSERVATION.md` 新增 §3.1 每日盤前排程（OpenCode automation 週一至週五 08:15 台北時間，由 Lead 於合併後建立）；合併後由 Integrator 實際同步新資料並對漏跑交易日補記 `missed`（尚未執行）。**P1 觀察期現況如實為 `INCOMPLETE`（1/5 日）**；後續交易日需先同步新資料（`daily_prices` 最新日 `2026-12-22`）再每日盤前寫入 | `ledger/formal_ledger_baseline.json`；`scripts/verify_forward_ledger_export.py`、`scripts/import_forward_ledger_export.py`、`scripts/restore_p2_database.py`、`scripts/audit_p1_observation.py`；`src/tw_gm/data/pipeline.py`、`src/tw_gm/cli.py`、`tests/test_sync_universe_guard.py`；`docs/P1_OBSERVATION.md`；任務 002／004／005／006／008／009／010 證據 |
| **P2** 資料地基修正 | `raw_close`／`adj_close` 分離；加權股價報酬指數；`coverage.csv`；免費歷史回補（2012 起可行範圍）；停牌／下市／漲跌停處理；核實 `tw_macro_history.csv` | **第一階段已合併（`TASK-20261226-003`）**：新增 `price_observations`、`benchmark_series` 兩表、`src/tw_gm/db/benchmark.py`、`twgm-coverage`（僅合成資料測試；舊 `daily_prices` 未改、讀取者未切換）。**第二階段-A 已合併（`TASK-20261226-005`，merge `cc0d3e6`）**：受控 DB 還原／遷移 CLI `scripts/restore_p2_database.py`＋26 項合成測試；合併後由 Integrator 在 canonical `main` 完成實際還原（`integrity_check: ok`、新表存在且為空、`forward_ledger` 690 筆、`chains_match: true`）與 `reports/coverage.csv` 實測（9,469 列；OK 6,429／PARTIAL 1,858／EMPTY 673／MISSING 509）。**第二階段-B 已合併（`TASK-20261226-007`，merge `89af35b`）並完成合併後實際回補**：來源核實文件 `docs/P2_DATA_SOURCES.md`（2026-12-27 實測：官方報酬指數 TWSE `MFI94U` 月檔可用、歷史自 2003-01；TWSE `STOCK_DAY`／TPEx `tradingStock` raw 月檔；Yahoo via `yfinance` adjusted 可用但非 point-in-time）；回補 CLI `scripts/backfill_p2_data.py`（`benchmark` → `TAIEX_TOTAL_RETURN`；`prices` → `price_observations` 的 raw／adjusted 試點）與 80 項合成測試；合併後由 Integrator 在 canonical `main` 執行：`benchmark_series` 5,902 列（`2003-01-02`～`2026-12-24`）、`price_observations` 試點 1,428 列（3 檔 × 60 交易日，`2026-09-24`～`2026-12-22`）、`reports/coverage.csv` 重跑 9,492 列（`price_observations`／`benchmark_series` 均 `OK`）；全量 250 檔回補（第二階段-C）未開始；舊 `daily_prices` 口徑未修正、讀取者未切換、資料未補齊 | `docs/DATA_DICTIONARY.md` §11–§13、`docs/P2_DATA_SOURCES.md`；`tests/test_price_observations.py`、`test_benchmark_series.py`、`test_coverage.py`、`test_restore_p2_database.py`、`test_backfill_p2_data.py`；任務 005 `evidence/DB_MIGRATION_REPORT.md`、007 `evidence/DATA_BACKFILL_REPORT.md` |
| **P3** v4 模型再工程 | `G / F / Dp / B / T / M / E`、合成前重標準化、三榜 20D／60D／長期、金融股專用 G、市場煞車 `market-risk-v1`、事件表 | 未開始 | v4 §2–3 |
| **P4** 首輪驗證與凍結 | 預登記 `HYPOTHESES.md`；4 組比較（固定版／等權／60D 動能／0050）；開盤 vs 收盤敏感度；消融；凍結正式前瞻基準 | 未開始 | v4 §4；`HYPOTHESES.md` 尚未凍結 |
| **P5** 調權挑戰版 | 有上限的定期調權 + 三態挑戰版，影子版本並行 ≥1 季 | 未開始 | v4 §5 |
| **P6** 介面與共同試用 | Streamlit 五分頁擴充、詞庫 Help、10 萬元零股虛擬帳戶、1–2 位朋友隔離試用 | 未開始 | v4 §5 |

## 最近里程碑（Lead 待辦）

1. P1 觀察期恢復每日執行（`TASK-20261227-010`，核准 SPEC；待審查／合併）：合併後由 Integrator 備份 canonical DB、以 `twgm-sync --no-finmind --no-universe-refresh` 同步新資料（`daily_prices` 最新日目前為 `2026-12-22`）、對漏跑交易日如實 `--missed` 補記，並由 Lead 建立每日 08:15 盤前排程；之後依 `docs/P1_OBSERVATION.md` §3 每日 09:00 前執行 `twgm-ledger`，不得用 `--allow-late`。「missed 紀錄 `composite_score` 為 NULL 與既有驗證器要求數值」的跨任務不一致已由 `TASK-20261227-008` 修正並合併（見 `MEMORY.md` §2）。
2. P2 第二階段-C（另立 type C/D 任務、含四維驗收）：全量 250 檔 × 2012–2026 外部歷史回補、舊讀取者切換到 `price_observations`／`benchmark_series`、事件處理、總經 CSV 核實、`daily_prices` 舊口徑處理。舊 `daily_prices` 口徑未修正、資料未補齊。
3. 其餘待決：GitHub remote 已設定 `origin` 並曾 push `main` 至 `cc0d3e6`（`DECISIONS.md` D-007；後續 commits `1276148`、`89af35b`、`bae2388`、`120fb03` 等尚未 push，需另行核准）。

## 歷史參考（不直接作為現行指令）

- 舊 `.ai-factory/tasks/TASK-20261222-001/`：靜態 CLI 入口檢查（13 項），已交付；測試檔未匯入。
- 舊 `.ai-factory/tasks/TASK-20261222-002/`：P2 價格口徑合成重現（5 項）與設計提案 `25_P2_PRICE_DESIGN.md`；PASS_WITH_WARNINGS，兩輪；未匯入。
- 舊 `debug+QA/`：v2 時期報告，已隨 Git 歷史匯入，屬歷史參考。
