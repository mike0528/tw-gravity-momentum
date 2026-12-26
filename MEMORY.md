# MEMORY｜tw-gravity-momentum

更新日：2026-12-26（onboarding；同日晚間更新 TASK-20261226-002～005 進度）。此檔是接續工作用的工作記憶；事實層級盡量標明。

## 1. 位置與身分

- 正式主線：`/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`，`main`。Git 歷史承接自 `/Users/mikechang/AI_程式設計`（55 個追蹤檔案，HEAD `d3a2f37`，2026-12-21）。已移除 clone 的 `origin` remote；舊 GitHub URL 僅記錄、未設定。
- 舊 `/Users/mikechang/AI_程式設計` 維持原狀、唯讀；`projects/stock-research/` 暫停唯讀（工作樹有未提交變更，不動）。
- Onboarding 方式（Owner 核准方案 A）：只匯入已 commit 的 Git 狀態與三個規劃文件（置於 `docs/reference/`）；舊未提交成果只做盤點、未匯入。盤點見 `../../ai-factory/tasks/tw-gravity-momentum/TASK-20261226-001/OLD_UNCOMMITTED_INVENTORY.md`。

## 2. 目前進度

**新主線更新（2026-12-26）**：`main` 已合併 `TASK-20261226-002`（merge `5bd1694`，舊正式帳本匯出檔唯讀驗證器 `scripts/verify_forward_ledger_export.py`，24 項測試）與 `TASK-20261226-003`（merge `da0f660`，P2 第一階段：`price_observations`／`benchmark_series` 新表、`src/tw_gm/db/benchmark.py`、`twgm-coverage`，37 項測試）。`TASK-20261226-004` 新增受控匯入 CLI `scripts/import_forward_ledger_export.py`、基線 manifest `ledger/formal_ledger_baseline.json` 與 24 項測試；`.gitignore` 排除 `ledger/forward_ledger.jsonl`、`ledger/daily_head.json`（正式資料檔只留本機、不進 Git／交接包）。合併後由 Integrator 在 canonical `ledger/` 執行實際匯入與重新驗證（SPEC §3.4），已於 2026-12-26 完成（merge `e555bd2`；`ok: true`、690 行、`head_matches: true`）。`TASK-20261226-005`（P2 第二階段-A，worktree 實作，待審查／合併）新增 stdlib-only 受控還原／遷移 CLI `scripts/restore_p2_database.py` 與 25 項合成測試：唯讀快照舊 DB 至暫存檔（`mode=ro&immutable=1` + `backup()`；若來源有非空 `-wal` 則在暫存位置以位元組複本還原，不在舊工作區產生 `-shm`／`-wal`）、`integrity_check`、套用 `schema.sql` 新增 `price_observations`／`benchmark_series`、比對 `forward_ledger` SQLite 鏈與 canonical JSONL／head 一致（呼叫既有驗證器）、拒絕覆寫、原子放置。**worktree 內未讀舊 DB、未還原正式 DB、未產生正式 `coverage.csv`**；實際還原與 coverage 實測由 Integrator 於合併後在 canonical `main` 執行（SPEC §3.2），結果以任務 `evidence/DB_MIGRATION_REPORT.md` 為準。

以下為舊 `HANDOFF.md`（2026-12-22）記載；本 repo 的驗證進度以 `docs/VALIDATION.md` 為準：

- **v4 路線**：`docs/reference/plan_v4.md`（2026-12-21）。舊 `HANDOFF.md` 稱其為「已核准的 v4 開發計畫」；但 `plan_v4.md` 自身標題與 §6 仍寫「提案，待使用者確認」。→ 文件衝突，待 Owner 確認是否已正式核准全部 12 項衝突處理與 3 個待確認事項。
- **P0（已完成）**：Git 比對、DB 盤點、`MU` 補齊至 1,001 筆、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4。
- **P1（已啟動，進行中）**：
  - 資料庫：SQLite `forward_ledger`／`forward_ledger_outcomes` 具 `BEFORE UPDATE/DELETE` 防篡改 Trigger；JSONL SHA-256 雜湊鏈 + `daily_head.json`。
  - 2026-12-22 08:04 +08:00 寫入首筆正式 `v2-baseline` 紀錄：690 筆 = 230 檔 × 20/60/252 三期限；當時 `twgm-ledger --verify` 回報 `chains_match: True`。
  - 匯出檔（`forward_ledger.jsonl` 690 行／1,401,901 bytes、`daily_head.json` 299 bytes）已於 `TASK-20261226-002` 唯讀驗證通過：`ok: true`、`head_matches: true`、`unique_key_count = 690`、`duplicate_key_count = 0`、0 errors；數值固定於 `ledger/formal_ledger_baseline.json`。
  - `TASK-20261226-004` 提供受控匯入工具（先比對基線、再呼叫既有驗證器、拒絕覆寫、暫存檔＋原子 rename）；合併後（`e555bd2`）由 Integrator 把資料檔匯入 canonical 本機 `ledger/`（不進 Git），重新驗證 `ok: true`、690 行、`head_matches: true`。
  - SQLite `forward_ledger` 表還原屬 `TASK-20261226-005`（worktree 實作，待審查／合併）；合併前 canonical **SQLite DB 未匯入、`forward_ledger` 表未還原**。
  - 第一序列 250 檔 `p1-draft` 已封存於 `ledger/archive_p1_draft_*` 與 SQLite `forward_ledger_p1_draft`，不列入正式證據。
  - **待完成**：連續 5 個交易日成功（或如實記漏跑）、重跑不重複、雜湊鏈驗證通過；P1 是否完成尚未驗證（仍待核實）。
- **P2（第一階段已合併；第二階段-A 工具待合併；正式資料未動）**：資料地基修正（raw／adjusted 價格分離、加權股價報酬指數、`coverage.csv`、免費歷史回補、停牌／下市／漲跌停處理、總經 CSV 核實）。
  - `TASK-20261226-003` 已合併：`schema.sql` 新增 `price_observations`、`benchmark_series` 兩表與存取方法；`src/tw_gm/db/benchmark.py`（CSV 解析，拒絕 `^TWII` 混充含息報酬指數）；`twgm-coverage` coverage 清冊。僅以合成資料測試；**舊 `daily_prices` 未改、讀取者未切換、正式資料回補／migration 未執行**。
  - `TASK-20261226-005`（第二階段-A，worktree 實作，待審查／合併）：提供受控 DB 還原／遷移工具 `scripts/restore_p2_database.py`（唯讀備份舊 DB、integrity、套用新表、P1 SQLite 鏈與 JSONL 一致才原子放置、拒絕覆寫）與 25 項合成測試；**尚未在 canonical 還原 `data/tw_gm.sqlite`、尚未產生正式 `reports/coverage.csv`**（合併後由 Integrator 執行）。外部歷史回補、官方加權股價報酬指數接入（第二階段-B）**未開始（NOT RUN）**；舊 `daily_prices` 口徑**未修正**、資料**未補齊**。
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

## 4. 關鍵檔位置

- 任務清單：`python3 ai-factory/scripts/factory.py list --project tw-gravity-momentum`
- 流程標準：`ai-factory/standards/WORKFLOW.md`、`REVIEW_STANDARD.md`
- 專案登錄：`ai-factory/project-registry/projects.json`
- 舊未提交成果：仍只在 `/Users/mikechang/AI_程式設計`（唯讀）。重要者包含正式 P1 帳本資料 `ledger/forward_ledger.jsonl`（1,401,901 bytes）、`ledger/daily_head.json`、兩個新測試檔、`HANDOFF.md`、舊 `.ai-factory/`。其中兩個帳本匯出檔已由 `TASK-20261226-002` 唯讀驗證；`TASK-20261226-004` 提供受控匯入工具 `scripts/import_forward_ledger_export.py`，合併後由 Integrator 匯入 canonical 本機 `ledger/`（資料檔 gitignore、不進 Git；基線 manifest `ledger/formal_ledger_baseline.json` 進 Git）；舊工作區未被修改。
- 新主線已合併的相關檔案：`scripts/verify_forward_ledger_export.py`（002）、`scripts/import_forward_ledger_export.py`、`ledger/formal_ledger_baseline.json`（004）、`src/tw_gm/db/benchmark.py`、`src/tw_gm/validation/coverage.py`（003）；`scripts/restore_p2_database.py`（005，worktree 實作，待合併）。
- 舊 P2 設計：`/Users/mikechang/AI_程式設計/.ai-factory/tasks/TASK-20261222-002/10_SPEC.md`、`25_P2_PRICE_DESIGN.md`（唯讀參考）。

## 5. 下一步

1. `TASK-20261226-005`（P2 第二階段-A）：Owner 驗收／核准合併後，由 Integrator 在 canonical `main` 依 SPEC §3.2 執行 `scripts/restore_p2_database.py`（唯讀還原舊 DB 至本機 `data/tw_gm.sqlite`、套用 P2 新表、驗證 `forward_ledger` 鏈與 JSONL 一致）與 `twgm-coverage --db data/tw_gm.sqlite --out reports/coverage.csv`；證據寫入任務 `evidence/DB_MIGRATION_REPORT.md` 與 `db_restore_report.json`。合併前 canonical 仍**沒有** `data/tw_gm.sqlite`。
2. P2 第二階段-B（另立 type C/D 任務）：外部歷史資料回補、官方加權股價報酬指數來源接入、舊讀取者切換到 `price_observations`／`benchmark_series`、總經 CSV 核實。目前**未執行**；舊 `daily_prices` 口徑未修正、資料未補齊。
3. P1 連續 5 個交易日觀察期仍需核實；SQLite `forward_ledger` 表正式還原屬 `TASK-20261226-005` 合併後步驟。
4. 其餘待決：GitHub remote（`DECISIONS.md` Q-004）；舊未提交的兩個測試檔與其他項目仍未匯入。

## 6. 不要重複的錯 / 提醒

- 不要把 `docs/reference/plan_v4.md` 或舊 `.ai-factory` 的 Pi 流程當成現行流程；現行是 OpenCode 五站 + Pi 備援、三輪上限。
- 不要從新 repo 直接讀寫舊路徑的 `.env`、`.venv`、`data/`；不要在新 repo 提交 DB 或帳本資料。
- 不要把「審查 PASS」「程式測試 PASS」寫成策略有效。
