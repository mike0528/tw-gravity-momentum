# ARCHITECTURE｜tw-gravity-momentum

整理自舊 `HANDOFF.md`（2026-12-22）、`docs/reference/plan_v4.md` 與 repo 原始碼結構。實際行為以 `src/tw_gm/` 與執行結果為準。

## 1. 技術棧與部署

- Python ≥3.11,<3.14（實務 `.venv` 使用 3.12）、`uv` 管理依賴。
- SQLite（`data/tw_gm.sqlite`）為本機資料庫；JSONL SHA-256 雜湊鏈為帳本外部見證。
- Streamlit + Plotly 五分頁儀表板；`twgm-*` CLI 入口。
- 無正式部署；本機執行。

## 2. 模組地圖

| 模組 | 職責 |
| --- | --- |
| `cli.py` | CLI 入口：sync / run / ledger / backtest / ui / coverage（`twgm-coverage`） |
| `config.py` | Pydantic 設定載入（支援 `.env`、`TWGM_FINMIND_TOKEN`） |
| `data/twse_tpex.py` | TWSE／TPEx OpenAPI 與籌碼資料 |
| `data/finmind_client.py` | FinMind v4 財報與營收（彈性面額股數推估、YTD 現金流還原） |
| `data/us_macro.py` | Yahoo Finance 美股／台股歷史與台灣總經載入 |
| `data/pipeline.py` | 兩階段漏斗與增量同步管線 |
| `db/benchmark.py` | 基準序列（`TAIEX_TOTAL_RETURN`）正規化 CSV 解析與存取（離線，不連網） |
| `db/schema.sql`、`db/repository.py` | SQLite schema（含防改刪 Trigger；P2 新增 `price_observations`、`benchmark_series`）與存取層（含價格觀測／基準序列存取） |
| `model/fundamental.py` | Layer 1 基本面引力、景氣循環股 TTC ROE |
| `model/momentum_field.py` | Layer 2 淺碟動能移轉場（台美截止時間對齊） |
| `model/regime.py` | Layer 3 四體制識別 |
| `model/engine.py` | 耦合引擎 + Core-Satellite water-filling 配置 |
| `model/technicals.py` | MA/BB/RSI/MACD 與決策卡 |
| `backtest/pit_aligner.py` | 月營收 10 日、季報法定公告日對齊（point-in-time） |
| `backtest/walk_forward.py` | 滾動回測（`t0+1` 開盤成交、滑價、漂移換手） |
| `validation/ledger.py` | 正式前瞻帳本 `forward_ledger` 與舊版兼容 |
| `validation/attribution.py` | 實盤因子 Rank IC 歸因 |
| `validation/coverage.py` | 逐表逐欄 coverage 清冊（`generate_coverage`、CSV 輸出；`twgm-coverage` CLI 使用） |
| `data/price_panel.py` | P2-C-2 階段 1 唯讀價格面板介面（`official_trading_calendar`、`load_price_panel`；只讀 `price_observations`＋`benchmark_series`，basis／data_version 必填、不 fallback `daily_prices`；`TASK-20261230-001`；**既有讀取者未切換**） |
| `validation/price_comparison.py`、`scripts/compare_price_sources.py` | P2-C-2 階段 1 唯讀比對（`daily_prices` vs raw vs adjusted；`mode=ro&immutable=1`；輸出 `comparison_summary.json`、`PRICE_COMPARISON_REPORT.md`、樣本 CSV；`TASK-20261230-001`） |
| `app/dashboard.py`、`app/stock_detail.py` | Streamlit 五分頁主儀表板、個股 K 線與決策卡 |

## 3. 資料流（現況）

```text
TWSE/TPEx/FinMind/Yahoo → data pipeline → SQLite (data/tw_gm.sqlite)
                                              │
                      ┌───────────────────────┴────────────────────────┐
                      │                                                │
               model (v2-baseline)                             backtest walk-forward
                      │                                                │
              盤前 09:00 前推演 ──► forward_ledger (SQLite, append-only)
                                      └─► ledger/forward_ledger.jsonl (SHA-256 hash chain)
                                          ledger/daily_head.json (每日鏈頭)
                      │
              到期結算 ──► forward_ledger_outcomes（append-only，status: settled / unavailable）
                      │
              Streamlit 儀表板 / CLI 報告
```

## 4. 前瞻帳本設計

- 唯一鍵：`(as_of_date, model_version, horizon_days, ticker)`。
- `record_type`：`decision`（盤前決策）或 `missed`（如實記漏跑）。
- 截止時間欄位：`tw_data_cutoff`（≤ T-1）、`us_data_cutoff`（< T）、`macro_data_cutoff`。
- 完整性欄位：`missing_flags_json`、`code_sha256`、`data_sha256`、`config_sha256`。
- v4 模組欄位 `module_g / module_f / module_dp_a / module_b / module_t / module_m / module_e / score_h` 已預留；`v2-baseline` 紀錄僅填 `composite_score`，其餘保持 NULL。
- 防篡改：`forward_ledger`、`forward_ledger_outcomes` 的 `BEFORE UPDATE/DELETE` Trigger；`previous_sha256`／`entry_sha256` 串接 JSONL 鏡像。
- 舊版 `prediction_ledger`／`prediction_outcomes` 保留（120 筆 `legacy`），不列正式證據；`forward_ledger_p1_draft` 封存，不列正式證據。

## 5. v4 目標架構（尚未實作）

- 統一因子 `G / F / Dp / B / T / M`、`E = B(a × F)`；合成前重新橫截面標準化 `Z()`（5/95 截斷、母體標準差、±3、至少 30 檔）。
- 三榜獨立：20D（10:40:20:30）、60D（30:20:30:20）、長期（85:0:5:10）；金融股 G 專用且僅金融股內部標準化。
- 市場煞車 `market-risk-v1` 四狀態（100% / 50% / 0% / 50%）映射三環境，用 `stock-research` 匯出的 2022-10-12（0%）與 2022-11-16（50%）固定測試資料驗證（P3）。
- P2 資料地基（TASK-20261226-003 完成第一階段契約，起初僅以合成資料驗證；`TASK-20261226-005` 完成正式 DB migration／還原；`TASK-20261226-007` 完成官方報酬指數來源核實與全歷史回補 5,902 列、3 檔 × 60 交易日價格試點 1,428 列；`TASK-20261227-012` 完成全量 250 檔歷史回補；`TASK-20261229-002` 合併 `01a8725` 並完成合併後 raw 重跑）：新增 `price_observations`（raw／adjusted 分離、含來源與版本；舊 `daily_prices` 不動、不猜測舊口徑）、`benchmark_series`（含息報酬指數 `TAIEX_TOTAL_RETURN`，拒絕以 `^TWII` 混充）、`validation/coverage.py` 與 `twgm-coverage` CLI。**現況（2026-12-30 08:16）**：`price_observations` 6,627,496 列（adjusted 250/250、raw 250/250；`value IS NULL` 4,324、`available_at` 全 NULL；raw 250 檔中 4 欄全 OK 193／PARTIAL 57，15 檔區間內少量缺漏合計 236 ticker-day，僅報告未補值）；`benchmark_series` 5,902 列（最新 `2026-12-24`）；`reports/coverage.csv` 11,468 列（含表頭、gitignored）。**尚未執行**：事件／停牌／漲跌停標記、`tw_macro_history.csv` 官方核實、把既有讀取者切換到新表（設計見 `docs/P2_PRICE_MIGRATION_PLAN.md`，設計、未實作）、`daily_prices` 舊口徑處理（仍混口徑、未修正；見 `docs/DATA_DICTIONARY.md` §11、`docs/P2_DATA_SOURCES.md` §8、`TASK-20261229-002/evidence/RAW_GAP_REPORT.md`）。**P2-C-2 階段 1（`TASK-20261230-001`；Owner 2026-12-30 已決策 D-016）**：新增唯讀介面 `data/price_panel.py` 與唯讀比對 `validation/price_comparison.py`＋`scripts/compare_price_sources.py`（`price_observations` → 寬表，供後續新 `model_version` 使用；比對報告供階段 2 決策）；**不改既有讀取者、不改 `daily_prices`、不改 schema／依賴**。

## 6. 工作區流程架構（AI Factory）

- 產品 repo 在 `Vibe_coding/projects/tw-gravity-momentum`（canonical `main`）。
- 任務在 `worktrees/tw-gravity-momentum/<TASK-ID>/`（分支 `task/<TASK-ID>`）由 Executor 製作；凍結審查在 `reviews/tw-gravity-momentum/<TASK-ID>/round-NN/`。
- 管理工具與文件在 `Vibe_coding/ai-factory/`；流程見 `ai-factory/standards/WORKFLOW.md`。

## 7. 已知架構債務與限制

- `daily_prices` 混寫還原價與原始價、無來源欄位（P2）。
- 回測引擎尚未完整處理停牌、下市、漲跌停鎖死與缺值報酬（P2）。
- 本機 DB 僅從 2022-12-15 起；無下市股（倖存者偏差）。
- 月營收與季報無原始首發／修訂版本與真實公告時間戳（目前以法定公告日對齊，P2 討論）。
- 參數與門檻尚未預登記凍結（P4）。
