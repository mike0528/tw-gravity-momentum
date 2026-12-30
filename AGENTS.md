# tw-gravity-momentum 專案指引

本檔是新主線 canonical repo 的專案層規則。工作區層規則見 `../../AGENTS.md`、`../../ai-factory/standards/WORKFLOW.md` 與 `../../ai-factory/standards/REVIEW_STANDARD.md`；與工作區層的 Owner 最新決策或流程標準衝突時，以工作區層為準。

## 1. 身分與路徑

- **正式主線（canonical repo）**：`/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`，預設分支 `main`。`main` checkout 只作整合基線，AI 不直接修改；文件明列的 onboarding 基線除外。
- **歷史來源／唯讀參考**：`/Users/mikechang/AI_程式設計`。只可唯讀；不得修改、提交、執行會寫入的指令（含 sync、run、ledger、migration、pytest 等可能產生快取或資料的指令；要用時先確認不會寫入並取得 Owner 同意）。
- **暫停參考**：`/Users/mikechang/Vibe_coding/projects/stock-research` 僅唯讀研究與程式參考，不修改、不雙邊維護。
- **任務文件**：`/Users/mikechang/Vibe_coding/ai-factory/tasks/tw-gravity-momentum/<TASK-ID>/`。
- **製作 worktree**：`/Users/mikechang/Vibe_coding/worktrees/tw-gravity-momentum/<TASK-ID>/`，分支 `task/<TASK-ID>`，由 `factory.py start-task` 建立。
- **獨立審查快照**：`/Users/mikechang/Vibe_coding/reviews/tw-gravity-momentum/<TASK-ID>/round-NN/`（唯讀）。
- **Git remote**：已設定 `origin` = `https://github.com/mike0528/tw-gravity-momentum.git`。Owner 2026-12-26 核准 push、`main` 曾 fast-forward 至 `cc0d3e6`；`main` 現為 `01a8725`（2026-12-29，`TASK-20261229-002` 合併，已含 `TASK-20261227-009`～`013`、`TASK-20261229-001`、`002`），`origin/main` 仍停在 `cc0d3e6`，後續 **20 個 commits**（`1276148`、`89af35b`、`bae2388`、`120fb03`、`fd55440`、`ab1dd6c`、`2121fd0`、`8236aeb`、`3bfeb6b`、`01a8725` 等）尚未 push；每次 push 仍需 Owner 當次明確核准、不 force push。push 待 Owner 指示後執行。

## 2. 流程（ai-factory v1）

1. Lead 建立任務、撰寫 Brief／SPEC（股票任務必列**程式／資料／模型／策略**四維驗收），送交 Owner 核准。
2. Owner 明確核准後由 Lead 記錄，建立任務分支與 worktree。
3. Executor 只在 worktree 內實作、測試、本機 commit、寫 `03_DELIVERY.md` 與 `evidence/TEST_REPORT.md`，執行 `handoff`。
4. Lead 執行 `request-review`；Reviewer 以獨立唯讀 OpenCode session 為首選、Pi 為備援。同一份 `REVIEW_REQUEST.md`、同一標準、最多 3 輪，更換審查者不重設；第 3 輪仍 FAIL → `BLOCKED` 交 Owner 決定。
5. PASS → Owner 驗收；Owner 明確核准合併後由 Integrator 執行 `integrate --owner-approved`，做實際回讀驗證，再 `cleanup`。
6. **股票紅線**：股票公式、資料口徑、回測、帳本、模型、測試等限制路徑（見 `ai-factory/project-registry/projects.json` 的 `restricted_paths`）不得走 type B fast lane；一律 SPEC 核准 + 獨立審查。

白話指令：`python3 "$HOME/Vibe_coding/ai-factory/scripts/factory.py" <command>`，完整說明見 `ai-factory/standards/WORKFLOW.md` 與 `@workstation-management` skill。

## 3. 技術棧與指令

- Python：專案 `.venv` 使用 **Python 3.12**（系統 Python 3.14 只用於 `ai-factory` 工具，不相容本專案 `pyproject.toml` 的 `>=3.11,<3.14`）。一律透過 `uv`。
- 安裝：`uv sync --extra dev`
- 測試：`uv run --no-sync pytest -v`（專案 `.venv` 已建立時；避免觸發連網重建）
- CLI：`uv run --no-sync twgm-sync --no-finmind`、`uv run --no-sync twgm-ledger`、`uv run --no-sync twgm-ledger --verify`、`uv run --no-sync twgm-run`、`uv run --no-sync twgm-backtest`、`uv run --no-sync twgm-ui`
- P1 觀察期每日同步：`uv run --no-sync twgm-sync --no-finmind --no-universe-refresh`（`--no-universe-refresh` 不重建 `universe_stocks`、避免觀察期中改動決策池；預設仍會重建；見 `docs/P1_OBSERVATION.md` §3）
- 憑證：僅從 `.env` 或環境變數 `TWGM_FINMIND_TOKEN` 注入；`config/default_config.yaml` 的 `finmind_token` 必須維持 `""`。**不讀取、不輸出、不提交 `.env`**。
- 實際測試指令與結果以各任務 `evidence/TEST_REPORT.md` 為準；未在本次環境執行過的項目不得寫成已通過。

## 4. 不可違反的既有規範

以下由舊 `HANDOFF.md`（2026-12-22，原 `/Users/mikechang/AI_程式設計`）交接，屬 v4 路線已定案的技術紅線；細節與來源見 `DECISIONS.md`、`docs/VALIDATION.md`。

### 4.1 前瞻帳本不可變契約（P1）

- `forward_ledger` 唯一鍵固定為 **`as_of_date × model_version × horizon_days × ticker`**；**禁止**把 `data_sha256`／`data_version` 納入唯一鍵（雜湊只作紀錄欄位）。
- `forward_ledger` 與 `forward_ledger_outcomes` **僅可 INSERT**，禁止 `UPDATE`／`DELETE`；SQLite 有 `BEFORE UPDATE/DELETE` 防篡改 Trigger，並同步維護 JSONL SHA-256 雜湊鏈 `ledger/forward_ledger.jsonl` 與鏈頭 `ledger/daily_head.json`。
- 寫入時間必須為台北時間 **09:00 前**；台股資料截止 `<= T-1`，美股資料截止 `< T`（含當日清晨收盤）。
- `v2-baseline` 紀錄只填 `composite_score`，**禁止**將舊分數換算填入 v4 的 `module_*` 與 `score_h`（須維持 `NULL`）。
- 既有 `prediction_ledger`（120 筆 `legacy`）與 `p1-draft`（250 筆，封存於 `ledger/archive_p1_draft_*` 與 SQLite `forward_ledger_p1_draft`）不得刪除，也不得列入正式前瞻證據。
- 任何 schema、migration、回填、封存、重算都必須另立 type C/D 任務、經 Owner 核准；不得在一般任務中順手修改。

### 4.2 股票池與分層

- 凍結清單 `config/frozen_pool_v4.json`，`pool_sha256 = 33009372779ebd426d5a11a6a1a4c7ffab1de9bc559a03a99cff00a090bf26c8`。
- 正式池 189 檔上市普通股（175 非金融＋14 金融）；上櫃 61 檔列觀察；250 檔全部記錄。停牌或下市不刪除、不遞補。

### 4.3 量化計算紅線

- **禁止填假值**：缺值（當沖比、官股、總經、金融特殊指標、停牌報酬等）一律標 `missing_flags` 或 `unavailable`，不可補 `0`，也不可把設定檔預設值寫入 DB 當實際觀測值。
- **合成前重標準化**：v4 中 `G / E / T / M` 合成 `S_h` 前各自重新橫截面標準化；金融股 `G` 僅在金融股內部標準化（下限 10 檔）。
- **市場煞車**：只限制總部位上限（最低 **0% 股票／100% 現金**），不改變個股排名；0% 時仍照常計算與記錄前瞻帳本。
- 未通過驗證門檻前，所有分數一律標記「實驗分數｜未通過驗證」；不得把回測或程式通過寫成策略有效。

### 4.4 歷史污染界線

- `2024–2025`（以及已看過的 `2026-12`）已在舊版調參與回測中使用過，**不得宣稱為獨立盲測**；正式證據自 v4 規格凍結後首筆合格盤前紀錄起算。

## 5. 資料與安全

- `.env`、`data/*.sqlite*`、`config/local_*.yaml` 禁止提交；DB、原始資料、`.venv`、私鑰、大型檔案不進交接包（`handoff` 會檢查拒絕）。
- 需要真實資料同步、migration、回填、刪除或重算前，先在 SPEC 寫明範圍、備份與回復方案並取得 Owner 核准；Executors 不得自行觸碰正式 DB 或歷史帳本。
- 不 push、不合併主線、不部署、不發布；不修改 `projects/stock-research`、`/Users/mikechang/AI_程式設計`、易經外部工作區或工作站設定。
- 文件衝突時依工作區權威順序處理；`docs/reference/` 三份舊規劃書是參考文件，非直接實作指令。

## 6. 專案文件

- `PROJECT_PROFILE.md`：技術棧、指令、環境與限制的快速事實卡。
- `MEMORY.md`：目前進度、已驗證事實、缺口、下一步。
- `DECISIONS.md`：Owner 已確認的專案決策與待決事項。
- `HYPOTHESES.md`：P4 前預登記的驗證假設與通過門檻（尚未凍結）。
- `docs/ROADMAP.md`、`docs/PRD.md`、`docs/ARCHITECTURE.md`、`docs/DATA_DICTIONARY.md`、`docs/VALIDATION.md`：產品、架構、資料與驗證摘要。
- `docs/reference/`：原工作區帶入的三份規劃書（`plan_v4.md`、`tw-gravity-momentum-plan-v3-20261221.md`、`product-reengineering-v2.md`），唯讀參考。
- 舊 `.ai-factory/tasks/TASK-20261222-001/`、`TASK-20261222-002/` 未匯入本 repo；盤點與位置見 `ai-factory/tasks/tw-gravity-momentum/TASK-20261226-001/`。
