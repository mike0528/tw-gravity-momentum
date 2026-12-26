# PROJECT_PROFILE｜tw-gravity-momentum

- 資料核對日：2026-12-26（onboarding；承接自 `/Users/mikechang/AI_程式設計` 之手寫交接文件 `HANDOFF.md`，日期 2026-12-22，另核對 repo 內檔案與 git log）
- 原則：命令未於本次重新執行者一律標 **NOT RE-RUN**。內容與工作樹不一致時，重新核對實際檔案。

## Project

- 名稱：TW-Gravity-Momentum（`tw-gravity-momentum`），`pyproject.toml` 版本 0.1.0。
- 目的：台灣股市趨勢預判與選股建議系統；結合理論基本面引力、淺碟動能移轉、市場體制、無前視偏誤回測與前瞻印證帳本（README 描述；績效未驗證）。
- 正式主線：`/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`（`main`）。舊 `/Users/mikechang/AI_程式設計` 唯讀參考。
- 目前階段：v4 路線 P0 完成、P1 觀察期進行中、P2 資料地基修正為下一步（詳見 `MEMORY.md`、`docs/ROADMAP.md`）。

## Tech stack

- 語言：Python，`requires-python = ">=3.11,<3.14"`；專案 `.venv` 使用 Python 3.12（舊環境 3.12.14 曾驗證）。
- 介面：Streamlit 五分頁儀表板 + Plotly；CLI 入口 `twgm-sync` / `twgm-run` / `twgm-ledger` / `twgm-backtest` / `twgm-ui`。
- 資料庫：SQLite（程式預設 `data/tw_gm.sqlite`，不進 Git）；前瞻帳本另鏡像 JSONL 雜湊鏈 `ledger/forward_ledger.jsonl` 與 `ledger/daily_head.json`。
- 外部資料：TWSE／TPEx OpenAPI、Yahoo Finance、FinMind（需 `TWGM_FINMIND_TOKEN`，選用）。本機外網可用性與額度未於本次核對。
- 部署：無正式部署；本機執行。

## Repository map

- `src/tw_gm/`：主程式
  - `cli.py`（指令入口）、`config.py`（Pydantic 設定，支援 `.env`）
  - `data/`：`base.py`、`twse_tpex.py`、`finmind_client.py`、`us_macro.py`、`pipeline.py`
  - `db/`：`schema.sql`、`repository.py`
  - `model/`：`utils.py`、`fundamental.py`、`momentum_field.py`、`regime.py`、`engine.py`、`technicals.py`
  - `backtest/`：`pit_aligner.py`、`walk_forward.py`
  - `validation/`：`ledger.py`、`attribution.py`
  - `app/`：`dashboard.py`、`stock_detail.py`
- `tests/`：8 個 pytest 檔 + `conftest.py`（追蹤版本）；舊工作區另有 2 個未提交測試檔，尚未匯入。
- `config/`：`default_config.yaml`、`sector_mapping.yaml`、`tw_macro_history.csv`、`frozen_pool_v4.json`。
- `ledger/`：`archive_p1_draft_daily_head.json`、`archive_p1_draft_forward_ledger.jsonl`（封存之 p1-draft）；正式 `forward_ledger.jsonl`、`daily_head.json` 未提交、未匯入（見任務盤點）。
- `debug+QA/`：舊版 QA 與驗證報告（含 JSON 證據），歷史參考。
- `USER_GUIDE.md`、`README.md`、`docs/reference/`、`docs/`、`AGENTS.md`、`PROJECT_PROFILE.md`、`MEMORY.md`、`DECISIONS.md`、`HYPOTHESES.md`。

## Setup

- 工具：`uv`、Python 3.12（`.venv`）；本機系統 Python 3.14 只用於 `ai-factory` 腳本。
- 安裝：`uv sync --extra dev`（本次 onboarding **NOT RE-RUN**）。
- 環境變數：`TWGM_FINMIND_TOKEN` 放 `.env` 或環境變數；`config/default_config.yaml` 的 `finmind_token` 保持 `""`。不得讀取或提交 `.env`。
- 本 repo 無 `.venv`、`.env`、`data/`（onboarding 不匯入個資與資料）；P2 開工前需在任務 worktree 內依核准 SPEC 建立環境。

## Run（皆 **NOT RE-RUN**）

- 同步：`uv run --no-sync twgm-sync --no-finmind`
- 前瞻帳本：`uv run --no-sync twgm-ledger`（台北 09:00 前）、`uv run --no-sync twgm-ledger --verify`
- 推演：`uv run --no-sync twgm-run`
- 介面：`uv run --no-sync twgm-ui`
- 回測：`uv run --no-sync twgm-backtest`

## Test

- 專案測試指令：`uv run --no-sync pytest -v`（舊 `HANDOFF.md` 記載 22 項通過，日期 2026-12-22；**本次 onboarding 未重跑**，因新 repo 未建立 `.venv` 且不在 onboarding 階段安裝依賴）。
- 已知：舊環境有 119 筆 pandas `DateOffset(days=1)` 的 NumPy timedelta DeprecationWarning（不影響結果；未來升級 pandas 需注意）。
- Lint／format：UNKNOWN（未設定）。

## Data and safety

- 真實資料 DB：`data/tw_gm.sqlite`（舊環境存在，新 repo 未匯入）。
- 敏感位置：`.env`、`config/local_*.yaml`、`data/`、`ledger/`；只列路徑，不複製內容。
- 不可逆／須核准：schema 變更或 migration、正式資料回填、刪除資料、覆寫歷史帳本、真實同步與推演（有寫入作用）、push、部署。
- 帳本契約、股票池與量化紅線：見 `AGENTS.md` §4 與 `docs/VALIDATION.md`。

## Acceptance conventions

- 依任務核准的 `02_SPEC.md` 與 `ai-factory/standards/REVIEW_STANDARD.md`。
- 股票任務必須分開回報四維：**程式／資料／模型／策略**（PASS／LIMITED／FAIL／NOT VERIFIED 可不同）。
- 證據：指令、退出碼、輸出摘要、雜湊、未執行項目；`NOT RUN` 不得寫成 PASS。

## Evidence

- 本 repo git history（至 `d3a2f37ac039a1f9f412e5dc585a8b27545a7101`，2026-12-21）。
- 舊 `/Users/mikechang/AI_程式設計/HANDOFF.md`（2026-12-22，唯讀讀取）；舊 `.ai-factory/` 未提交任務紀錄（唯讀讀取）。
- 本 repo `README.md`、`USER_GUIDE.md`、`pyproject.toml`、`config/`、`src/tw_gm/`。
