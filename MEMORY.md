# MEMORY｜tw-gravity-momentum

更新日：2026-12-26（onboarding）。此檔是接續工作用的工作記憶；事實層級盡量標明。

## 1. 位置與身分

- 正式主線：`/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`，`main`。Git 歷史承接自 `/Users/mikechang/AI_程式設計`（55 個追蹤檔案，HEAD `d3a2f37`，2026-12-21）。已移除 clone 的 `origin` remote；舊 GitHub URL 僅記錄、未設定。
- 舊 `/Users/mikechang/AI_程式設計` 維持原狀、唯讀；`projects/stock-research/` 暫停唯讀（工作樹有未提交變更，不動）。
- Onboarding 方式（Owner 核准方案 A）：只匯入已 commit 的 Git 狀態與三個規劃文件（置於 `docs/reference/`）；舊未提交成果只做盤點、未匯入。盤點見 `../../ai-factory/tasks/tw-gravity-momentum/TASK-20261226-001/OLD_UNCOMMITTED_INVENTORY.md`。

## 2. 目前進度（來源：舊 `HANDOFF.md`，2026-12-22；在本 repo 尚未重新驗證）

- **v4 路線**：`docs/reference/plan_v4.md`（2026-12-21）。舊 `HANDOFF.md` 稱其為「已核准的 v4 開發計畫」；但 `plan_v4.md` 自身標題與 §6 仍寫「提案，待使用者確認」。→ 文件衝突，待 Owner 確認是否已正式核准全部 12 項衝突處理與 3 個待確認事項。
- **P0（已完成）**：Git 比對、DB 盤點、`MU` 補齊至 1,001 筆、總經去未來日期與停止寫入預設值、v3 × reeng-v2 整併為 v4。
- **P1（已啟動，進行中）**：
  - 資料庫：SQLite `forward_ledger`／`forward_ledger_outcomes` 具 `BEFORE UPDATE/DELETE` 防篡改 Trigger；JSONL SHA-256 雜湊鏈 + `daily_head.json`。
  - 2026-12-22 08:04 +08:00 寫入首筆正式 `v2-baseline` 紀錄：690 筆 = 230 檔 × 20/60/252 三期限；當時 `twgm-ledger --verify` 回報 `chains_match: True`。
  - 第一序列 250 檔 `p1-draft` 已封存於 `ledger/archive_p1_draft_*` 與 SQLite `forward_ledger_p1_draft`，不列入正式證據。
  - **待完成**：連續 5 個交易日成功（或如實記漏跑）、重跑不重複、雜湊鏈驗證通過；P1 是否完成尚未驗證。
- **P2（下一步，未實作）**：資料地基修正（raw／adjusted 價格分離、加權股價報酬指數、`coverage.csv`、免費歷史回補、停牌／下市／漲跌停處理、總經 CSV 核實）。
  - 舊工作區 `.ai-factory/tasks/TASK-20261222-002/` 有 P2 價格口徑的特性化測試（5 項合成測試，PASS_WITH_WARNINGS，兩輪）與設計提案 `25_P2_PRICE_DESIGN.md`（建議優先細化方案 B：價格觀測表，另立 migration 授權）。**只是設計提案，未實作、未核實供應商授權**；程式與測試未匯入新主線。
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
- 舊未提交成果：仍只在 `/Users/mikechang/AI_程式設計`（唯讀）。重要者包含正式 P1 帳本資料 `ledger/forward_ledger.jsonl`（1,401,901 bytes）、`ledger/daily_head.json`、兩個新測試檔、`HANDOFF.md`、舊 `.ai-factory/`。
- 舊 P2 設計：`/Users/mikechang/AI_程式設計/.ai-factory/tasks/TASK-20261222-002/10_SPEC.md`、`25_P2_PRICE_DESIGN.md`（唯讀參考）。

## 5. 下一步

1. 等 Owner 驗收 onboarding 基線（任務 TASK-20261226-001）。
2. 請 Owner 決定：(a) 是否匯入舊未提交成果、各以何種任務處理（P1 帳本資料與 `daily_head.json` 的接續最優先，因其影響前瞻觀察連續性；兩個未提交測試檔可能屬 P1/P2 驗證）；(b) v4 是否正式核准、P2 優先順序與範圍；(c) GitHub remote。
3. Lead 據以建立下一個任務（預期 P2 為 type D 或拆成多個 type C/D；含四維驗收、SPEC 草案後送 Owner 核准）。
4. P1 觀察期狀態（連續 5 個交易日）需由後續任務在受控方式下核實。

## 6. 不要重複的錯 / 提醒

- 不要把 `docs/reference/plan_v4.md` 或舊 `.ai-factory` 的 Pi 流程當成現行流程；現行是 OpenCode 五站 + Pi 備援、三輪上限。
- 不要從新 repo 直接讀寫舊路徑的 `.env`、`.venv`、`data/`；不要在新 repo 提交 DB 或帳本資料。
- 不要把「審查 PASS」「程式測試 PASS」寫成策略有效。
