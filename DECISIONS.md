# DECISIONS｜tw-gravity-momentum

只記錄 Owner 已明確確認的長期決策。AI 的建議或推測不得寫成已決策事項。較新的 Owner 決策優先。

## A. Owner 已確認（2026-12-26，工作區接手）

| 編號 | 決策 | 來源 |
| --- | --- | --- |
| D-001 | 未來股票開發以 `Vibe_coding/projects/tw-gravity-momentum` 為正式主線 canonical repo | Owner 2026-12-26 確認 |
| D-002 | 原 `/Users/mikechang/AI_程式設計` 保留且只讀參考，不修改 | 同上 |
| D-003 | `projects/stock-research` 暫停開發，只讀參考，不雙邊維護 | 同上 |
| D-004 | 採方案 A 接手：保留舊專案，在新位置透過 Git 取得原程式與已提交歷史；未提交成果另行盤點，再由 Owner 逐項決定 | Owner 核准（「1. A」）；2026-12-26 |
| D-005 | 新主線開發走 `ai-factory` 五站流程（OpenCode V2；Lead 為預設入口；Owner 平常只與 Lead 互動，可進入任一工作站） | Owner 核准架構建議；2026-12-26 |
| D-006 | 容許研究性質自主實驗（L1），限 `experiments/`、合成或核准資料，不影響正式產品／資料／帳本，不付費、不碰受限 holdout，長時間高資源另核准 | 同上 |
| D-007 | 新主線已設定 GitHub remote `origin` = `https://github.com/mike0528/tw-gravity-momentum.git`；Owner 2026-12-26 核准 push，`main` 曾 fast-forward 至 `cc0d3e6`；**2026-12-30 更新**：`origin/main` 已於 2026-12-30 fast-forward 至 `6924632`（`cc0d3e6..6924632`，22 commits，無 force；只推 `main`）；後續 push 仍需 Owner 當次明確核准、不 force；`ai-factory`、資料、`.env` 不 push。歷史敘述（2026-12-26～29 當時：`1276148`、`89af35b`、`bae2388`、`120fb03`、`fd55440`、`ab1dd6c`、`2121fd0`、`8236aeb`、`3bfeb6b`、`01a8725` 等 20 個 commits 尚未 push、`origin/main` 停在 `cc0d3e6`、main HEAD `01a8725`）保留為時點紀錄 | Owner 2026-12-26 核准 push；2026-12-30 push 完成（`origin/main`＝`main`＝`6924632`）；狀態更新見 `TASK-20261227-008`、`009`、`011`、`012`、`013`、`TASK-20261229-001`～`003`、`TASK-20261230-001`（`fd55440` 為 010、`ab1dd6c` 為 011、`2121fd0` 為 012、`8236aeb` 為 013、`3bfeb6b` 為 001、`01a8725` 為 002 合併 commit） |
| D-008 | 舊 P1 正式前瞻帳本（`forward_ledger.jsonl` + `daily_head.json`）以受控任務分兩步處理：先唯讀驗證（不寫入、不匯入），驗證通過後再開遷移任務，以「只新增、不覆寫、可回溯」方式匯入新主線 | Owner 2026-12-26 回覆：「2. 同意以受控任務匯入新主線，以維持前瞻觀察連續性。」「3. 以你的建議進行」 |
| D-009 | 同意 v4 作為 P2 以後規劃依據；各階段實作以任務核准 SPEC 為準 | Owner 2026-12-26 回覆（同上） |

## A2. Owner 已確認（2026-12-27～2026-12-30）

| 編號 | 決策 | 來源 |
| --- | --- | --- |
| D-010 | 核准 `TASK-20261227-009`～`013` SPEC；`TASK-20261227-012`（P2 第二階段-C-1 全量回補）起始年維持 `2012-01-01` | Owner 2026-12-27 核准（`STATUS.md` `spec_approved_by: Owner`、`spec_approved_at: 2026-12-27T18:55:23+08:00`） |
| D-011 | 驗收並核准合併 `TASK-20261227-012`（含合併後備份與 10 批全量回補，估 12–20 小時） | Owner 2026-12-28（`TASK-20261227-012/05_ACCEPTANCE.md`；merge `2121fd0`；**當時**回補結果 raw 162/250 `PARTIAL`，見 `TASK-20261227-012/evidence/FULL_BACKFILL_REPORT.md`；raw 缺口後續見 D-013、D-015） |
| D-012 | 驗收並核准合併 `TASK-20261227-009`～`011`、`013`（009、010 於 2026-12-27；011 於 2026-12-28；013 於 2026-12-29；012 見 D-011） | Owner 驗收紀錄（各任務 `05_ACCEPTANCE.md`；merge commits `120fb03`、`fd55440`、`ab1dd6c`、`2121fd0`、`8236aeb`） |
| D-013 | raw 缺口後續選擇 **(a)**：另立任務修正 `price_backfill.py` 的 TPEx `*` 日期解析並以較低速率重跑 89 對失敗 raw（TWSE 73 檔＋TPEx 16 檔）。已由 `TASK-20261229-002` 執行完成（Owner 2026-12-29 核准 SPEC、驗收並核准合併；merge `01a8725`）：raw 重跑 89/89 成功、raw 250/250 檔、`price_observations` 6,627,496 列；詳見 D-015 | Owner 2026-12-29 回覆（Lead 轉述；`TASK-20261229-001` 標題「Owner 決定」、`STATUS.md` `spec_approved_at 2026-12-29T10:22:41+08:00`；對應 012 `FULL_BACKFILL_REPORT.md` §11 的 (a)） |
| D-014 | P2 第二階段-C-2（`TASK-20261227-013`）設計完成（已合併 `8236aeb`）；**2026-12-30 更新**：Owner 已對 `docs/P2_PRICE_MIGRATION_PLAN.md` §8 Q-P2C2-01～09 決策（見 D-016）；階段 1 由 `TASK-20261230-001` 實作（唯讀介面 `price_panel`＋比對腳本 `compare_price_sources.py`；不改既有讀取者） | Owner 2026-12-29 核准合併 013；設計與決策見 `docs/P2_PRICE_MIGRATION_PLAN.md`、D-016 |
| D-015 | 驗收並核准合併 `TASK-20261229-002`（merge `01a8725`）；合併後 raw 重跑 89/89 成功（0 重試、殘餘 0；raw 250/250 檔；`price_observations` 6,627,496 列；`value IS NULL` 4,324；coverage 11,468 列）。P1 觀察期依審計規則於 2026-12-30 08:16 達 `COMPLETE`（`streak_days: 5 >= target 5`；`forward_ledger` 2,193 筆＝decision 2,190＋missed 3；3 decision＋3 missed，其中 12-23、12-24、12-28 為 missed）；Lead 已暫停每日盤前排程 automation（P1 `COMPLETE` 後不再自動寫入；後續是否續跑或調整由 Owner 決定）。`daily_prices` 舊口徑未修正、讀取者未切換、模型／策略仍 NOT VERIFIED | Owner 2026-12-29 驗收並核准合併 002（`TASK-20261229-002/05_ACCEPTANCE.md`，`accepted_at 2026-12-29T11:37:18+08:00`）；重跑結果見 `TASK-20261229-002/evidence/RAW_GAP_REPORT.md`；P1 審計與排程狀態見 `TASK-20261227-010/evidence/daily/2026-12-30.md`、`2026-12-30.json`、`2026-12-30-verify_forward_ledger_export.json` |
| D-016 | **Owner 2026-12-30「Q-P2C2-01～09 同意建議」**（`docs/P2_PRICE_MIGRATION_PLAN.md` §8）：01＝**C 架構**（雙 basis 版本化）承載 **A 分工**（raw 供訊號／可交易價、adjusted 供報酬、`TAIEX_TOTAL_RETURN` 供基準）；02＝建立新 `model_version`、**不動 `v2-baseline`**，先做階段 1（唯讀介面＋比對報告），比較門檻於階段 2 SPEC／`HYPOTHESES.md` 另定；03＝`daily_prices` **凍結 legacy**（停止寫入、原樣保留、文件標記 basis unknown）；04＝基準與報酬改 `TAIEX_TOTAL_RETURN`（回測基準、outcomes 基準、超額報酬），beta／regime 市場訊號留待階段 2 新 `model_version` 設計比較，`0050.TW` 不作主基準；05＝adjusted **接受為研究／報酬口徑**（不作訊號／成交價、以 `data_version` 凍結、文件與 `quality_flags_json` 標明非 PIT、不臆造 `available_at`）；06＝事件表 **MVP：停牌、除權息、漲跌停**（下市與注意處置另案）；07＝P1 outcomes 首次結算口徑於 **2027-01 中旬前另立小任務**決定並實作（傾向 raw 開盤價＋`TAIEX_TOTAL_RETURN` 結算，報告保留原函式口徑對照；未決定前不動結算函式；並在此之前把 `benchmark_series` 增量更新到結算日，`twgm-sync` 不更新）；08＝`v2-baseline` 舊列不改，新 `model_version` 的 `raw_close` 改為真正的 raw close；09＝基準統一 `TAIEX_TOTAL_RETURN`，`twgm-sync` 停止 `daily_prices` 混寫時一併停止 `^TWII`／`0050.TW` 新寫入（歷史列保留），`0050.TW` 不再作基準。其他同意：P1 `COMPLETE` 後**維持 automation 暫停**（手動 runbook 保留）；備份 `backup-010`／`backup-012` 已刪、`backup-002` 保留至階段 1 比對報告通過後再刪；階段 1 立任務（`TASK-20261230-001`）。本任務僅為階段 1（唯讀介面＋比對報告）；**讀取者未切換、`daily_prices` 未修正、模型／策略 NOT VERIFIED** | Owner 2026-12-30 訊息「Q-P2C2-01～09 同意建議」；`ai-factory/decisions/DECISIONS.md` ADR-013；`docs/P2_PRICE_MIGRATION_PLAN.md` §8 |

## B. 承接自舊專案 `HANDOFF.md`（2026-12-22）的既有規範

以下在舊交接文件中列為「重要的架構決策與不可更動的設計規範」；本次未找到原始 Owner 決策日期，暫以交接文件為來源保留，若與 Owner 最新決定衝突以 Owner 為準。

- D-101 主線技術棧固定為 Python + SQLite + JSONL 雜湊鏈 + `twgm-*` CLI + Streamlit；不切換 DuckDB／Parquet，不移植 `stock-research` CLI。
- D-102 前瞻帳本不可變契約：見 `AGENTS.md` §4.1（唯一鍵、只增不改、Trigger、雙寫雜湊鏈、09:00 截止、v2-baseline 欄位限制、封存資料不列正式證據）。
- D-103 凍結股票池 v4 `pool_sha256 = 33009372779ebd426d5a11a6a1a4c7ffab1de9bc559a03a99cff00a090bf26c8`；正式池 189 上市（175 非金融＋14 金融），61 上櫃觀察；停牌下市不刪不遞補。
- D-104 量化紅線：禁填假值、合成前重標準化、金融股 G 內部標準化、市場煞車只限總部位且不改變排名、0% 仍照常記錄帳本。
- D-105 資安紅線：`finmind_token` 只從環境注入，`.env` 與 DB 不進 Git。

## C. 待 Owner 決定（尚未決策）

狀態更新來源：Owner 2026-12-26 回覆（見 D-008、D-009）。

| 編號 | 待決事項 | 影響 | 建議／目前狀態 |
| --- | --- | --- | --- |
| Q-001 | 舊工作區未提交成果是否／如何匯入新主線 | P1 前瞻觀察連續性、P2 驗證 | **已決策（D-008）**：以受控任務分兩步處理——先唯讀驗證（TASK-20261226-002），通過後另開遷移任務決定匯入方式（只新增、不覆寫、可回溯） |
| Q-002 | `plan_v4.md` 是否已完成 Owner 正式核准（文件自標提案 vs 舊 HANDOFF 稱已核准） | P2–P4 規格依據 | **已決策（D-009）**：同意 v4 作為 P2 以後規劃依據；各階段實作以任務核准 SPEC 為準 |
| Q-003 | P2 範圍、拆分與優先順序（含是否採 old TASK-20261222-002 方案 B 設計方向） | 下一個開發任務 | **進行中**：Lead 備 SPEC 草案（四維驗收），Owner 核准後才動工 |
| Q-004 | 是否重設 GitHub remote 及名稱 | 備份、協作 | **已決策（見 D-007）**：remote 已設定 `origin` = `https://github.com/mike0528/tw-gravity-momentum.git`；Owner 2026-12-26 核准 push、`main` 曾 fast-forward 至 `cc0d3e6`；**2026-12-30 更新**：`origin/main` 已於 2026-12-30 fast-forward 至 `6924632`（`cc0d3e6..6924632`，22 commits，無 force；只推 `main`）；後續 push 仍需 Owner 當次明確核准、不 force；`ai-factory`、資料、`.env` 不 push。歷史敘述（當時 20 個 commits 尚未 push、`origin/main` 停在 `cc0d3e6`）保留為時點紀錄 |
| Q-005 | Pi 審查備援首次實測的模型與額度 | 備援可用性 | **暫緩**：先用 `--dry-run`；首次實測前確認額度 |
