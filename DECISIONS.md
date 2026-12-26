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
| D-007 | 新 repo 暫不設定／不 push GitHub remote；是否重設由 Owner 後續決定 | 待決事項，現況為「未設定」 |

## B. 承接自舊專案 `HANDOFF.md`（2026-12-22）的既有規範

以下在舊交接文件中列為「重要的架構決策與不可更動的設計規範」；本次未找到原始 Owner 決策日期，暫以交接文件為來源保留，若與 Owner 最新決定衝突以 Owner 為準。

- D-101 主線技術棧固定為 Python + SQLite + JSONL 雜湊鏈 + `twgm-*` CLI + Streamlit；不切換 DuckDB／Parquet，不移植 `stock-research` CLI。
- D-102 前瞻帳本不可變契約：見 `AGENTS.md` §4.1（唯一鍵、只增不改、Trigger、雙寫雜湊鏈、09:00 截止、v2-baseline 欄位限制、封存資料不列正式證據）。
- D-103 凍結股票池 v4 `pool_sha256 = 33009372779ebd426d5a11a6a1a4c7ffab1de9bc559a03a99cff00a090bf26c8`；正式池 189 上市（175 非金融＋14 金融），61 上櫃觀察；停牌下市不刪不遞補。
- D-104 量化紅線：禁填假值、合成前重標準化、金融股 G 內部標準化、市場煞車只限總部位且不改變排名、0% 仍照常記錄帳本。
- D-105 資安紅線：`finmind_token` 只從環境注入，`.env` 與 DB 不進 Git。

## C. 待 Owner 決定（尚未決策）

| 編號 | 待決事項 | 影響 | 建議 |
| --- | --- | --- | --- |
| Q-001 | 舊工作區未提交成果是否／如何匯入新主線 | P1 前瞻觀察連續性、P2 驗證 | 逐項開任務；P1 帳本資料與 `daily_head.json` 優先 |
| Q-002 | `plan_v4.md` 是否已完成 Owner 正式核准（文件自標提案 vs 舊 HANDOFF 稱已核准） | P2–P4 規格依據 | 請 Owner 確認；未確認前以提案對待，於各任務 SPEC 逐項請核准 |
| Q-003 | P2 範圍、拆分與優先順序（含是否採 old TASK-20261222-002 方案 B 設計方向） | 下一個開發任務 | Lead 先備 SPEC 草案（四維驗收），Owner 核准後才動工 |
| Q-004 | 是否重設 GitHub remote 及名稱 | 備份、協作 | 待 onboarding 驗收後再談；不自動 push |
| Q-005 | Pi 審查備援首次實測的模型與額度 | 備援可用性 | 先用 `--dry-run`；首次實測前確認額度 |
