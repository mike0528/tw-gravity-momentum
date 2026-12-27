# MEMORY｜tw-gravity-momentum

更新日：2026-12-27（onboarding 2026-12-26；更新 TASK-20261226-002～007 進度；TASK-20261227-008 修正 missed 驗證規則與 remote／push 狀態；同步 007 合併後實際回補與 008 合併狀態）。此檔是接續工作用的工作記憶；事實層級盡量標明。

## 1. 位置與身分

- 正式主線：`/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`，`main`。Git 歷史承接自 `/Users/mikechang/AI_程式設計`（55 個追蹤檔案，HEAD `d3a2f37`，2026-12-21）。GitHub remote `origin` 已設定為 `https://github.com/mike0528/tw-gravity-momentum.git`；Owner 2026-12-26 核准 push、`main` 曾 fast-forward 至 `cc0d3e6`（`origin/main` 目前仍停在 `cc0d3e6`）；後續 commits（`1276148`、`89af35b`、`bae2388` 等，含 `TASK-20261226-006`～`008`）**尚未 push**，push 需 Owner 當次明確核准（見 `DECISIONS.md` D-007）。
- 舊 `/Users/mikechang/AI_程式設計` 維持原狀、唯讀；`projects/stock-research/` 暫停唯讀（工作樹有未提交變更，不動）。
- Onboarding 方式（Owner 核准方案 A）：只匯入已 commit 的 Git 狀態與三個規劃文件（置於 `docs/reference/`）；舊未提交成果只做盤點、未匯入。盤點見 `../../ai-factory/tasks/tw-gravity-momentum/TASK-20261226-001/OLD_UNCOMMITTED_INVENTORY.md`。

## 2. 目前進度

**新主線更新（2026-12-26～2026-12-27）**：`main` 已合併 `TASK-20261226-002`（merge `5bd1694`，舊正式帳本匯出檔唯讀驗證器 `scripts/verify_forward_ledger_export.py`，24 項測試）與 `TASK-20261226-003`（merge `da0f660`，P2 第一階段：`price_observations`／`benchmark_series` 新表、`src/tw_gm/db/benchmark.py`、`twgm-coverage`，37 項測試）。`TASK-20261226-004` 新增受控匯入 CLI `scripts/import_forward_ledger_export.py`、基線 manifest `ledger/formal_ledger_baseline.json` 與 24 項測試；`.gitignore` 排除 `ledger/forward_ledger.jsonl`、`ledger/daily_head.json`（正式資料檔只留本機、不進 Git／交接包）。合併後由 Integrator 在 canonical `ledger/` 執行實際匯入與重新驗證（SPEC §3.4），已於 2026-12-26 完成（merge `e555bd2`；`ok: true`、690 行、`head_matches: true`）。`TASK-20261226-005`（P2 第二階段-A）新增 stdlib-only 受控還原／遷移 CLI `scripts/restore_p2_database.py` 與 26 項合成測試：唯讀快照舊 DB 至暫存檔（`mode=ro&immutable=1` + `backup()`；若來源有非空 `-wal` 則在暫存位置以位元組複本還原，不在舊工作區產生 `-shm`／`-wal`）、`integrity_check`、套用 `schema.sql` 新增 `price_observations`／`benchmark_series`、比對 `forward_ledger` SQLite 鏈與 canonical JSONL／head 一致（呼叫既有驗證器）、拒絕覆寫、原子放置；已合併（merge `cc0d3e6`），合併後由 Integrator 在 canonical `main` 完成實際還原與 coverage 實測（`data/tw_gm.sqlite` 62,644,224 bytes、`forward_ledger` 690 筆、`chains_match: true`、`outcomes_rows: 0`、`reports/coverage.csv` 9,469 列；見任務 005 `evidence/DB_MIGRATION_REPORT.md`）。`TASK-20261226-006`（P1 觀察期核實）已合併（merge `1276148`，任務 commit `9870f2d`）：新增 stdlib-only 唯讀審計 CLI `scripts/audit_p1_observation.py`、40 項合成測試與每日執行手冊 `docs/P1_OBSERVATION.md`；合併後由 Integrator 在 canonical `main` 實際審計完成（`status: INCOMPLETE`、`observed_days: 1`、`streak_days: 1`、`sqlite_rows: 690`、`chains_match: true`、`duplicate_key_count: 0`、`outcomes_rows: 0`、`errors: []`；見 006 `evidence/P1_OBSERVATION_REPORT.md`）。**P1 觀察期現況仍為 `INCOMPLETE`（1/5 日）**，`daily_prices` 最新交易日停在 `2026-12-22`，需先同步新資料才能繼續。`TASK-20261226-007`（P2 第二階段-B）已合併（merge `89af35b`，任務 commit `a18ee63`）並完成合併後實際回補：新增來源核實文件 `docs/P2_DATA_SOURCES.md`（2026-12-27 實測：官方報酬指數 TWSE `MFI94U` 月檔端點可用、歷史自 2003-01；TWSE `STOCK_DAY`／TPEx `tradingStock` 月檔 raw 可用；Yahoo via `yfinance` adjusted 可用但非 point-in-time）；回補 CLI `scripts/backfill_p2_data.py`（`benchmark`：`TAIEX_TOTAL_RETURN` → `benchmark_series`，`source=twse_taiex_total_return`；`prices`：raw `twse`/`tpex` ＋ adjusted `yahoo` → `price_observations`，`adjustment_method` `none`／`yahoo_adj_close_ratio`、`available_at` NULL）；模組 `src/tw_gm/data/backfill_common.py`、`taiex_total_return.py`、`price_backfill.py`；80 項合成測試（worktree `uv run --no-sync pytest -v` → 253 passed＝173 既有＋80 新增）。合併後由 Integrator 在 canonical `main` 實際回補（`TASK-20261226-007/evidence/DATA_BACKFILL_REPORT.md`）：`benchmark_series` 5,902 列（`2003-01-02`～`2026-12-24`、`TAIEX_TOTAL_RETURN`、`data_version=twse_mfi94u-20261227`、errors `[]`）；`price_observations` 試點 3 檔（`2330`、`2317`、`2881`）× 60 交易日 1,428 列（`2026-09-24`～`2026-12-22`，raw/twse 708 列＋adjusted/yahoo 720 列，`available_at` 全 NULL）；`reports/coverage.csv` 重跑 9,492 列（`price_observations`／`benchmark_series` 均 `OK`）。**全量 250 檔回補（第二階段-C）未做、`daily_prices` 舊口徑未修正、讀取者未切換、模型／策略 NOT VERIFIED**。`TASK-20261227-008` 已合併（merge `bae2388`，任務 commit `050bb56`）：修正 `scripts/verify_forward_ledger_export.py` 對 `v2-baseline` `missed` 的 `composite_score` 規則（`decision` 維持要求有限數值、`missed` 要求 `null`，非 `null` 報 `v2_baseline_missed_composite_score_nonnull`），更新測試與 P1 文件、同步 remote／push 狀態；canonical `main` 測試 272 passed、正式帳本 690 筆 `decision` 驗證結果不變（`ok: true`、`chains_match: true`），P1 觀察期仍 `INCOMPLETE`（1/5 日）。

以下為舊 `HANDOFF.md`（2026-12-22）記載；本 repo 的驗證進度以 `docs/VALIDATION.md` 為準：

- **v4 路線**：`docs/reference/plan_v4.md`（2026-12-21）。舊 `HANDOFF.md` 稱其為「已核准的 v4 開發計畫」；但 `plan_v4.md` 自身標題與 §6 仍寫「提案，待使用者確認」。→ 文件衝突，待 Owner 確認是否已正式核准全部 12 項衝突處理與 3 個待確認事項。
- **P0（已完成）**：Git 比對、DB 盤點、`MU` 補齊至 1,001 筆、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4。
- **P1（已啟動，進行中）**：
  - 資料庫：SQLite `forward_ledger`／`forward_ledger_outcomes` 具 `BEFORE UPDATE/DELETE` 防篡改 Trigger；JSONL SHA-256 雜湊鏈 + `daily_head.json`。
  - 2026-12-22 08:04 +08:00 寫入首筆正式 `v2-baseline` 紀錄：690 筆 = 230 檔 × 20/60/252 三期限；當時 `twgm-ledger --verify` 回報 `chains_match: True`。
  - 匯出檔（`forward_ledger.jsonl` 690 行／1,401,901 bytes、`daily_head.json` 299 bytes）已於 `TASK-20261226-002` 唯讀驗證通過：`ok: true`、`head_matches: true`、`unique_key_count = 690`、`duplicate_key_count = 0`、0 errors；數值固定於 `ledger/formal_ledger_baseline.json`。
  - `TASK-20261226-004` 提供受控匯入工具（先比對基線、再呼叫既有驗證器、拒絕覆寫、暫存檔＋原子 rename）；合併後（`e555bd2`）由 Integrator 把資料檔匯入 canonical 本機 `ledger/`（不進 Git），重新驗證 `ok: true`、690 行、`head_matches: true`。
  - SQLite `forward_ledger` 表已由 `TASK-20261226-005` 合併後（merge `cc0d3e6`）受控還原至 canonical 本機 `data/tw_gm.sqlite`：`forward_ledger` 690 筆、`chains_match: true`、`forward_ledger_outcomes` 0 筆；`daily_prices` 269,780 筆（最新 `2026-12-22`）。
  - 第一序列 250 檔 `p1-draft` 已封存於 `ledger/archive_p1_draft_*` 與 SQLite `forward_ledger_p1_draft`，不列入正式證據。
  - **待完成**：連續 5 個交易日成功（或如實記漏跑）、重跑不重複、雜湊鏈驗證通過。`TASK-20261226-006` 新增唯讀審計 CLI `scripts/audit_p1_observation.py` 與每日手冊 `docs/P1_OBSERVATION.md`；依 2026-12-26 現況（只有 `2026-12-22` 一天、690 筆、outcomes 0）觀察期如實為 **`INCOMPLETE`（1/5 日）**，不是完成。後續交易日需先同步新資料（`daily_prices` 最新日停在 `2026-12-22`）再依手冊每日盤前寫入。
  - 已知跨任務問題（**已修正並合併，`TASK-20261227-008`，merge `bae2388`**）：`record_missed_forward_run` 的 `v2-baseline` missed 紀錄 `composite_score` 為 `NULL`，既有 `scripts/verify_forward_ledger_export.py` 曾要求所有 `v2-baseline` 的 `composite_score` 為有限數值（實際寫入 `missed` 會使驗證器 `ok: false`、審計判 `FAIL`）。`TASK-20261227-008` 改為依 `record_type` 區分：`decision` 維持要求有限數值（`v2_baseline_composite_score_invalid`），`missed` 要求 `null`（非 `null` 報 `v2_baseline_missed_composite_score_nonnull`，計數 `v2_baseline_missed_composite_score_nonnull_count`）；`docs/P1_OBSERVATION.md` 等文件同步；未改 `record_missed_forward_run()`、schema、正式資料。正式帳本 690 筆全為 `decision`，驗證結果不變；P1 觀察期仍 `INCOMPLETE`（1/5 日）。
- **P2（第一階段已合併；第二階段-A 已合併並完成受控還原；第二階段-B 已合併並完成實際回補；第二階段-C 未開始）**：資料地基修正（raw／adjusted 價格分離、加權股價報酬指數、`coverage.csv`、免費歷史回補、停牌／下市／漲跌停處理、總經 CSV 核實）。
  - `TASK-20261226-003` 已合併：`schema.sql` 新增 `price_observations`、`benchmark_series` 兩表與存取方法；`src/tw_gm/db/benchmark.py`（CSV 解析，拒絕 `^TWII` 混充含息報酬指數）；`twgm-coverage` coverage 清冊。僅以合成資料測試；**舊 `daily_prices` 未改、讀取者未切換、正式資料回補／migration 未執行**。
  - `TASK-20261226-005`（第二階段-A）已合併（merge `cc0d3e6`）：受控 DB 還原／遷移工具 `scripts/restore_p2_database.py` 與 26 項合成測試；合併後由 Integrator 在 canonical `main` 實際還原 `data/tw_gm.sqlite`（`integrity_check: ok`、`price_observations`／`benchmark_series` 新表存在且為空、`forward_ledger` 690 筆、`chains_match: true`）並實測 `reports/coverage.csv`（9,469 列；OK 6,429／PARTIAL 1,858／EMPTY 673／MISSING 509）。
  - `TASK-20261226-007`（第二階段-B）已合併（merge `89af35b`，任務 commit `a18ee63`）：`docs/P2_DATA_SOURCES.md` 來源核實（2026-12-27 實測）；`scripts/backfill_p2_data.py`（`benchmark`／`prices` 模式，`--dry-run`、`--report-out`）；`src/tw_gm/data/backfill_common.py`、`taiex_total_return.py`（TWSE `MFI94U` 月檔 → `TAIEX_TOTAL_RETURN`，`source=twse_taiex_total_return`，拒絕 `^TWII`／`TWII`）、`price_backfill.py`（raw `twse`／`tpex`、adjusted `yahoo`，`available_at` NULL、缺值 NULL、不 fallback、來源失敗不寫入）；`tests/test_backfill_p2_data.py` 80 項合成測試（不連網）。合併後由 Integrator 在 canonical `main` 完成實際回補（見 `TASK-20261226-007/evidence/DATA_BACKFILL_REPORT.md`）：`benchmark_series` 5,902 列（`2003-01-02`～`2026-12-24`）、`price_observations` 試點 1,428 列（3 檔 × 60 交易日，`2026-09-24`～`2026-12-22`）、`reports/coverage.csv` 9,492 列（`price_observations`／`benchmark_series` 均 `OK`）。舊 `daily_prices` 口徑**未修正**、讀取者**未切換**、全量 250 檔回補（第二階段-C）**未執行**、資料**未補齊**。
  - 舊工作區 `.ai-factory/tasks/TASK-20261222-002/` 的設計提案 `25_P2_PRICE_DESIGN.md`（方案 B：價格觀測表）為本階段的設計依據；未核實供應商授權。
- **P3–P6**：未開始（v4 模型再工程、首輪驗證與凍結、調權影子版、介面擴充）。

## 3. 已確認的環境與資料缺口（節錄舊 HANDOFF）

- 主線 SQLite 資料範圍（2026-12-21 實測）：`daily_prices` 2022-12-15～2026-12-21（970 日）；`daily_chips` 至 2026-12-18（277 檔）；`monthly_revenues` 2022-12～2026-11（296 檔）；`quarterly_financials` 2022Q4～2026Q3（251 檔）；`universe_stocks` 296 檔（核心 250）。
- 價格口徑混寫：`daily_prices` 同時含 yfinance 還原價與 TWSE/TPEx 未還原價；無來源、無 raw／adjusted 欄位。
- `daily_chips.day_trade_ratio` 0 筆非空；`gov_bank_est_net` 0 筆非零；`daily_prices.pe_ratio`／`pb_ratio` 僅約 774～810 筆（僅近期快照）。
- 大盤基準 `^TWII` 不含股利，P2 需換「加權股價報酬指數」。
- `6806 森崴能源`：yfinance 404、缺中文名（`is_core_pool=0`）；`2851 中再保` 在核心池誤歸 `other`（未入 14 檔金融）；`5871 中租-KY` 在 `other`。
- 歷史污染：2024–2025 與 2026-12 已被看過／調參，不得稱獨立盲測。
- 舊環境的 22 項測試（`uv run --no-sync pytest -v`）與首筆帳本寫入是 2026-12-22 在舊工作區的紀錄；新 repo 於 2026-12-26 onboarding 未重跑。
- 外部來源核實（2026-12-27，`docs/P2_DATA_SOURCES.md`）：官方「發行量加權股價報酬指數」可用 TWSE `rwd/zh/TAIEX/MFI94U?response=json&date=YYYYMM01` 月檔取得（ROC 日期、含逗號數值；歷史自 2003-01，更早月份 TWSE 拒絕）；raw 用 TWSE `STOCK_DAY`／TPEx `tradingStock` 月檔（未還原成交價）；adjusted 用 Yahoo via `yfinance`（`Adj Close` 向後調整，**非 point-in-time**，`available_at` 一律 NULL）；直接 curl Yahoo chart API 曾回 HTTP 429，不直接使用。使用條款、速率限制數值、發布時間、指數編製公式均 **UNKNOWN**（未逐條核實）。

## 4. 關鍵檔位置

- 任務清單：`python3 ai-factory/scripts/factory.py list --project tw-gravity-momentum`
- 流程標準：`ai-factory/standards/WORKFLOW.md`、`REVIEW_STANDARD.md`
- 專案登錄：`ai-factory/project-registry/projects.json`
- 舊未提交成果：仍只在 `/Users/mikechang/AI_程式設計`（唯讀）。重要者包含正式 P1 帳本資料 `ledger/forward_ledger.jsonl`（1,401,901 bytes）、`ledger/daily_head.json`、兩個新測試檔、`HANDOFF.md`、舊 `.ai-factory/`。其中兩個帳本匯出檔已由 `TASK-20261226-002` 唯讀驗證；`TASK-20261226-004` 提供受控匯入工具 `scripts/import_forward_ledger_export.py`，合併後由 Integrator 匯入 canonical 本機 `ledger/`（資料檔 gitignore、不進 Git；基線 manifest `ledger/formal_ledger_baseline.json` 進 Git）；舊工作區未被修改。
- 新主線已合併的相關檔案：`scripts/verify_forward_ledger_export.py`（002）、`scripts/import_forward_ledger_export.py`、`ledger/formal_ledger_baseline.json`（004）、`src/tw_gm/db/benchmark.py`、`src/tw_gm/validation/coverage.py`（003）、`scripts/restore_p2_database.py`（005）、`scripts/audit_p1_observation.py`、`tests/test_audit_p1_observation.py`、`docs/P1_OBSERVATION.md`（006，merge `1276148`）；`TASK-20261226-007`（已合併 merge `89af35b`）：`docs/P2_DATA_SOURCES.md`、`scripts/backfill_p2_data.py`、`src/tw_gm/data/backfill_common.py`、`src/tw_gm/data/taiex_total_return.py`、`src/tw_gm/data/price_backfill.py`、`tests/test_backfill_p2_data.py`；`TASK-20261227-008`（已合併 merge `bae2388`）：`scripts/verify_forward_ledger_export.py`（missed 驗證規則）、`tests/test_verify_forward_ledger_export.py`、`tests/test_audit_p1_observation.py`、`docs/P1_OBSERVATION.md`、`MEMORY.md`、`docs/VALIDATION.md`、`docs/ROADMAP.md`、`DECISIONS.md`（D-007／Q-004 remote 狀態）。
- 舊 P2 設計：`/Users/mikechang/AI_程式設計/.ai-factory/tasks/TASK-20261222-002/10_SPEC.md`、`25_P2_PRICE_DESIGN.md`（唯讀參考）。

## 5. 下一步

1. P1 觀察期恢復每日執行（後續任務／Owner 決定）：先以 `twgm-sync` 同步新資料（`daily_prices` 最新日目前停在 `2026-12-22`），再依 `docs/P1_OBSERVATION.md` 每日 09:00 前執行 `twgm-ledger` 寫入 `decision`（漏跑如實 `--missed`，不得用 `--allow-late`），並以 `twgm-ledger --verify` 或 `scripts/audit_p1_observation.py` 檢查；目標為連續 5 個交易日 `COMPLETE`。「missed 紀錄 `composite_score` 為 NULL 與既有驗證器要求數值」的跨任務不一致已由 `TASK-20261227-008` 修正並合併（見 §2），`--missed` 可如實記錄並計入觀察日。
2. P2 第二階段-C（另立 type C/D 任務）：全量 250 檔 × 2012–2026 外部歷史回補、舊讀取者切換到 `price_observations`／`benchmark_series`、停牌／下市／漲跌停事件、總經 CSV 核實、`daily_prices` 舊口徑處理。目前**未執行**；舊 `daily_prices` 口徑未修正、資料未補齊（第二階段-B 已合併並完成官方報酬指數全歷史與 3 檔試點回補，見 §2）。
3. 其餘待決：GitHub remote 已設定並曾 push `main` 至 `cc0d3e6`（`DECISIONS.md` D-007；後續 commits `1276148`、`89af35b`、`bae2388` 等尚未 push，需另行核准）；舊未提交的兩個測試檔與其他項目仍未匯入。

## 6. 不要重複的錯 / 提醒

- 不要把 `docs/reference/plan_v4.md` 或舊 `.ai-factory` 的 Pi 流程當成現行流程；現行是 OpenCode 五站 + Pi 備援、三輪上限。
- 不要從新 repo 直接讀寫舊路徑的 `.env`、`.venv`、`data/`；不要在新 repo 提交 DB 或帳本資料。
- 不要把「審查 PASS」「程式測試 PASS」寫成策略有效。
- 不要把 Yahoo adjusted（`Adj Close` 向後調整）當成 point-in-time 或可成交 raw；不要把 `^TWII` 當報酬指數；缺值不填 0、不 fallback 到 `daily_prices`。
- `scripts/backfill_p2_data.py` 需要專案 venv（pandas／requests／yfinance）；不要用系統 Python 3.14 直接跑（會提示改用 venv）。
