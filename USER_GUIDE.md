# 台股趨勢預判與選股建議系統 — 新手上手與完整使用指南

> 這份指南專為**第一次接觸本系統、甚至平常不太懂股票專有名詞**的使用者設計。你不需要懂艱深的金融數學，只要照著下面步驟操作，就能看懂「現在市場氣氛好不好」、「資金正在往哪個產業搬家」、「哪些股票體質好又剛好有資金流入」，以及「這個程式到底猜得準不準」。
>
> **本指南更新日：2026-12-31**（對應新主線 canonical 專案 `/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum`）。系統目前仍在研究與驗證階段：**所有分數一律是「實驗分數｜未通過驗證」**，模型與策略都還是 **NOT VERIFIED**；回測、程式測試通過或 P1 觀察期完成，都**不代表策略有效**。

---

## 一、用生活比喻看懂：這個程式在幫你做什麼？

想像台灣股市是一個**水不深的小碟子**（俗稱「淺碟市場」）：只要外面有風吹草動，裡面的水波就會晃得很厲害。本程式把選股分成 **4 個白話步驟** 來幫你判斷：

### 1. 先看「體質與合理價」（第一層：地心引力）
就像買房子要看「屋況好不好、附近租金划不划算」：
- 程式會檢查公司過去的財報與最新月營收：**賺錢能力（ROE、毛利率、營業利益率、淨利率）有沒有變好？有沒有真的賺到現金？**
- 接著結合市場利率，算出一檔股票的**「公允價值區間」（合理價格範圍）**。
- 如果現在股價比合理價格低很多，代表它有「向上拉回合理價的引力」；反之賣太貴，就有拉回的風險。

### 2. 再看「外面的風與熱錢流向」（第二層：動能移轉場）
只看便宜還不夠，如果大家都沒興趣，便宜的股票可能躺半年都不會動。程式專門針對台灣股市的特性，追蹤 4 股外部力量：
- **美股與匯率連動**：台灣科技業和美國綁很緊，程式會看美國費城半導體（`^SOX`）、輝達（`NVDA`）、台積電美國存託憑證（`TSM` ADR）有沒有大漲大跌，以及**台幣匯率（`TWD=X`）**是不是在升值（外資熱錢匯入台灣通常會讓台幣升值）。
- **大戶籌碼 vs. 散戶過熱**：追蹤**三大法人（外資、投信、自營商）**最近幾天是在偷買還是偷賣；如果發現「散戶借錢買太多（融資暴增）」或「當日沖銷（當沖）太瘋狂」，程式會自動扣分降溫，避免你去追在最高點。
- **政府護盤力道（國家隊）**：台灣股市大跌時，常有官股銀行或國安基金進場護盤，程式會偵測大盤急跌與外資大賣時的承接訊號，幫金融股與權值龍頭加上下檔支撐分數。
- **資金動能移轉（核心特色）**：程式把台股分成 6 大產業聚落（半導體、AI 伺服器、金融、航運原物料、重電能源、電信內需生技），觀察資金是不是正從「漲多太貴的產業」撤退，挪移到「剛開始吸金且還便宜的產業」。

### 3. 判斷「今天市場是什麼天氣」（第三層：四大體制自動調權重）
不同天氣要穿不同衣服，程式每天會計算市場處於哪一種狀態的機率：
- **熱錢外溢多頭**（晴天）：外資湧入、美股強、台幣強 → 多給「動能與美股連動」高權重，只建議留約 **3%** 現金。
- **高檔震盪挪移**（陰天）：大盤不上不下、類股快速輪動 → 注重「產業資金移轉」與「內資投信動向」，建議留約 **15%** 現金。
- **恐慌殺盤護盤**（颱風天）：大盤急跌、恐慌指數（VIX）飆高 → 啟動護盤防禦權重，拉高安全資產與權值股比重，建議留約 **30%** 現金。
- **景氣下行緊縮**（冬天）：景氣燈號偏冷、利率偏高、資金緊縮 → 幾乎只相信「公司基本面與現金流」，建議留約 **40%** 現金防身。

> 上面是四個體制各自的設定值（`config/default_config.yaml` 的 `model.regime_weights`）；儀表板顯示的是依當日體制機率加權後的「建議現金防禦水位」，數值會介於 5%～60% 之間，並會隨設定檔調整。

### 4. 過去回測 ＋ 今天預測未來對答案（第四層：雙軌驗證）
- **歷史推估（Walk-Forward 回測）**：倒帶測試過去歷史表現，嚴格規定「月營收要等次月 10 號後才能看、季報要等法定公告日後才能看」，絕不偷看未來答案，而且扣掉台股買賣手續費與 `0.3%` 證交稅。
- **即時推演印證帳本（Live Prediction Ledger）**：每次按下紀錄，程式會把今天的預測存進帳本；過了 **5 個、20 個、60 個交易日** 後，程式自動抓真實股價來對答案，告訴你模型到底準不準、是哪一個指標最有效。
- **P1 正式前瞻帳本（`forward_ledger`）**：另一本「只新增、不改寫」的正式紀錄，每天盤前 09:00 前寫入一筆決策，並用 SHA-256 雜湊鏈防止事後竄改（詳見第三節步驟 2 與第七節）。

> 提醒：以上所有分數、回測與帳本都屬於研究用途；**分數一律標示「實驗分數｜未通過驗證」**，不代表策略有效。

---

## 二、資料從哪裡來？怎麼取得才完整？

本程式**優先串接免費公開資料**，並自動存進你電腦裡的資料庫（專案目錄下的 `data/tw_gm.sqlite`，資料檔不進 Git），不用每次重頭抓。

新主線的資料地基分成「**新的版本化價格表**」與「**凍結的舊表**」兩部分，**口徑不可混用**：

| 你需要的資料 | 程式自動去哪裡抓 | 口徑、範圍與現況（2026-12-31） |
| :--- | :--- | :--- |
| **新價格地基：`price_observations`（`basis=raw`）** | 臺灣證交所 `STOCK_DAY` 月檔（上市）＋ 櫃買中心 `tradingStock` 月檔（上櫃）——官方**原始成交價、未還原** | **訊號／可交易價口徑**。250 檔核心股、`2012-01-02`～`2026-12-24`、`data_version=backfill-20261227`；缺值保留 `NULL`（`value IS NULL` 共 4,324 列）、**不填 0**；`available_at` 全部 `NULL`；欄位只有 open/high/low/close、**沒有 volume**。 |
| **新價格地基：`price_observations`（`basis=adjusted`）** | Yahoo Finance（`yfinance`，`Adj Close` **向後調整**） | **研究／報酬口徑**。250 檔、同時段同版本；**非 point-in-time**（歷史值會隨之後的除權息改變）、**不作訊號／成交價**；`available_at` 全部 `NULL`。 |
| **大盤基準：`benchmark_series` `TAIEX_TOTAL_RETURN`** | 臺灣證交所官方「發行量加權股價報酬指數」（含息）月檔 `MFI94U` | 5,902 列、`2003-01-02`～`2026-12-24`、`data_version=twse_mfi94u-20261227`；同時是**官方交易日曆**的權威來源。`^TWII` 是**不含息的價格指數**，**不作報酬指數、不寫入 `benchmark_series`**；`0050.TW` **不作主基準**；**`twgm-sync` 不更新此表**（最新 `2026-12-24`；增量更新屬後續任務）。 |
| **`daily_prices`（凍結 legacy）** | 舊路徑：TWSE／TPEx 當日快照（raw）＋ Yahoo 近 4 年歷史（adjusted）**混寫** | **basis unknown（口徑混在一起，無法由數值反推）**。凍結政策：原樣保留、不遷移、不刪除；**停止寫入待階段 3 實作，目前 `twgm-sync` 仍會寫入**。270,780 列、314 檔、`2022-12-15`～`2026-12-29`；含非交易日 `2026-10-23` 的 285 列平坦零量列、缺官方交易日 `2025-08-01`。**模型／回測／帳本／Dashboard 目前仍讀這張表。** |
| **全市場股價快照、本益比、殖利率、月營收** | 台灣證交所（TWSE OpenAPI）＋ 櫃買中心（TPEx OpenAPI） | 一鍵同步自動抓全市場約 1,900 檔，篩出流動性最好的前 **250 檔核心股**（`universe_stocks` 315 檔／核心 250 檔）。 |
| **美股、匯率與台股大盤**（`^SOX`、`NVDA`、`TSM`、`^IXIC`、`^TNX`、`^VIX`、`TWD=X`、`^TWII`、`0050.TW`） | Yahoo Finance | 自動抓取近 4 年與每日最新收盤。**`^TWII`／`0050.TW` 僅輔助參考、不作報酬基準**；`twgm-sync` 仍會寫入 `macro_series`（停止 `^TWII`／`0050.TW` 新寫入屬階段 3 待辦）。 |
| **三大法人、融資融券、季報財報（EPS/毛利率/ROE/現金流）** | TWSE 每日籌碼 ＋ **FinMind 免費 API** | TWSE 負責最新單日；FinMind 負責補齊多年歷史財報與籌碼。 |
| **台灣景氣對策信號與 M1B/M2 資金** | 國發會 OpenData（若連線失敗則安全套用 `config/default_config.yaml` 的基準值） | 可於設定檔隨時手動更新成最新一期公布數值；**設定檔的基準值不是實際觀測值**。 |

> **小提醒（FinMind 免費版額度）**：FinMind 不申請帳號也有免費每小時請求上限，所以同步程式預設每次最多先幫最優先的 **60 檔**（會先抓你的自選股與 6 大產業龍頭）補齊歷史財報與籌碼。如果你想補齊更多檔，只要在不同時段多跑幾次 `uv run --no-sync twgm-sync --max-finmind 60`，或到 FinMind 官網免費註冊取得 Token，放到環境變數 `TWGM_FINMIND_TOKEN` 或 `config/default_config.yaml` 的 `finmind_token` 即可（`.env` 與 Token 不進 Git、不要分享）。

> **新舊資料目前誰在讀？** 新表 `price_observations` 與 `benchmark_series` 已有完整資料與唯讀介面，但目前只有 `twgm-coverage` 報表與第六節的唯讀研究工具在讀；**模型／回測／帳本／Dashboard 的讀取者尚未切換，`daily_prices` 也尚未修正**。

---

## 三、第一次上手：3 步驟快速開始

請先打開終端機（Terminal），移動到新主線專案資料夾：
```bash
cd /Users/mikechang/Vibe_coding/projects/tw-gravity-momentum
```

> 第一次在新環境使用，請先執行 `uv sync --extra dev` 建立專案 `.venv`（Python 3.12）。之後所有指令一律以專案 `.venv` 的 `uv run --no-sync ...` 為準（`--no-sync` 避免觸發連網重建環境）。

### 步驟 1：同步最新台股與美股資料（建議每天收盤後跑一次）
```bash
uv run --no-sync twgm-sync
```
- 如果只是想快速更新今天最新行情與美股（跳過 FinMind 歷史財報回補），只要加 `--no-finmind`：
  ```bash
  uv run --no-sync twgm-sync --no-finmind
  ```
- 如果不想改動核心股清單（`universe_stocks`），加 `--no-universe-refresh`（P1 盤前流程**必須**加，見步驟 2）。
- 現況提醒（2026-12-31）：`twgm-sync` 仍會寫入 `daily_prices`（混口徑 legacy）與 `macro_series` 的 `^TWII`／`0050.TW`；**不更新 `benchmark_series`**，也不寫入 `price_observations`。停止 `daily_prices` 混寫與 `^TWII`／`0050.TW` 新寫入屬階段 3 待辦。
- 執行同步時，系統也會順便自動幫你檢查「以前寫進（legacy）印證帳本的預測」是不是滿 5 / 20 / 60 天了，並自動對答案。

### 步驟 2：P1 盤前手動 runbook（自動排程已暫停）

P1 前瞻帳本（`forward_ledger`，只新增不改寫）的「連續 5 個交易日觀察期」已於 **2026-12-30 審計達 `COMPLETE`**（`observed_days: 6`、`streak_days: 5`、`decision_days: 3`、`missed_days: 3`；`forward_ledger` 共 **2,193 筆**＝`decision` 2,190 筆＋`missed` 3 筆；`forward_ledger_outcomes` 仍為 **0 筆**）。原本每日 08:15（台北時間）的自動排程（automation）已於 2026-12-30 暫停（`paused`）；是否續跑或調整由 Owner 決定。**觀察期完成不代表策略有效**（模型／策略仍 NOT VERIFIED）。

若需要手動執行盤前流程（例如 Owner 決定續跑），請在台北時間 **09:00 前**依序執行（完整說明見 [docs/P1_OBSERVATION.md](./docs/P1_OBSERVATION.md)）：
```bash
uv run --no-sync twgm-sync --no-finmind --no-universe-refresh
uv run --no-sync twgm-ledger
uv run --no-sync twgm-ledger --verify
uv run --no-sync python scripts/audit_p1_observation.py
```
- 第 2 行 `twgm-ledger` 寫入當日 `decision`，**必須在台北時間 09:00 前完成**（台股資料截止 `<= T-1`；美股資料截止 `< T`，含當日清晨收盤）；**不得用 `--allow-late` 冒充**正式盤前紀錄。
- 已逾 09:00，或同步失敗／逾時／沒有新資料：**不要**補寫 `decision`，改如實記錄漏跑：
  ```bash
  uv run --no-sync twgm-ledger --missed "<原因>"
  ```
  該日計入觀察日；過去漏跑日可加 `--decision-date <該交易日>`（仍只寫 `missed`）。
- 第 1 行的 `--no-universe-refresh` 不得省略（避免在觀察期內以最新成交值改動決策池）。
- 第 3 行檢查 SQLite 與 JSONL 雜湊鏈是否一致；第 4 行是唯讀審計（`status`：`COMPLETE`／`INCOMPLETE`／`FAIL`）。若為 `FAIL`，依報告 `errors` 回報，**不得自行修改或刪除帳本資料**。

### 步驟 3：啟動本機互動網頁儀表板
```bash
uv run --no-sync twgm-ui
```
執行後瀏覽器會自動開啟儀表板畫面（通常在 `http://localhost:8501`）。
*(如果你偏好只在終端機看文字排行榜並寫入（legacy）印證帳本，也可以直接執行 `uv run --no-sync twgm-run`。)*

### 照順序看懂儀表板的 5 個分頁

進入網頁後，建議從左到右依序瀏覽：

1. **🧭 市場體制與總經脈動**
   - **先看左上角**：現在是「熱錢外溢多頭 / 高檔震盪挪移 / 恐慌殺盤護盤 / 景氣下行緊縮」哪一種天氣？
   - **再看現金比例**：如果建議保留 `30%` 現金，代表現在風險偏高，千萬不要把所有錢都買滿股票。
   - **底下數字**：一眼看懂最近 20 天美股費半、台股大盤、台幣匯率、台積電 ADR 溢價率與景氣燈號。

2. **🌊 產業動能移轉場**
   - **看四象限泡泡圖**：
     - **左上角（最理想）**：公司還不貴，但法人跟成交量正在湧入。
     - **右下角（小心追高）**：已經漲太多變貴，而且資金開始撤出。
   - **看熱力圖**：觀察資金是不是正在從某個過熱族群，轉往另一個低位階族群。

3. **🏆 雙層選股與建議配置**
   - 這裡會列出所有核心股票的**綜合評分排行榜**與**建議配置權重（%）**（單一檔最多不超過 12%、單一產業不超過 35%，分散風險）。
   - **操作訊號怎麼看**：
     - `雙層共振買進`：體質好（便宜或高成長）＋ 資金動能也站在這，最優先關注。
     - `價值低估潛伏`：很便宜、體質不錯，但資金還沒大量進來，適合耐心分批等。
     - `動能移轉順勢`：短線資金很熱，但估值已經不便宜，適合設好停損短打，不宜重壓長抱。
     - `過熱減碼/避險`：太貴或散戶籌碼太亂，建議避開。

4. **🔬 個股深度透視 (X-Ray)**
   - 在下拉選單挑一檔你有興趣的股票（例如 `2330 台積電` 或 `2881 富邦金`）。
   - **瀑布圖**：直接拆解這檔股票總分是怎麼來的（是「基本面便宜」加分多，還是「美股/法人買超」加分多）。
   - **股價 vs 公允價值區間圖**：綠線是合理價中軸，兩條虛線是上下 15% 合理區間，股價在綠線下方通常較有安全邊際。
   - **月營收年增率柱狀圖**：確認這家公司最近的生意是不是真的在成長。

5. **📊 歷史推估與即時印證中心**
   - **上半部（歷史回測）**：選一個再平衡週期（建議 10 天）按下按鈕，看看這套規則在過去歷史中賺不賺錢、最大跌過多少（最大回撤）。目前回測仍讀 `daily_prices`（混口徑 legacy）與 `^TWII`，結果僅供研究。
   - **下半部（即時推演印證帳本）**：顯示你每次按「📝 將本次推演寫入即時印證帳本」後的成績單（legacy `prediction_ledger`），包含 5 天 / 20 天 / 60 天後的真實勝率，以及哪個指標最近最準。
   - **注意**：P1 正式前瞻帳本 `forward_ledger` **不在這個分頁顯示**；要用 `uv run --no-sync twgm-ledger --verify` 與 `scripts/audit_p1_observation.py` 查看（見步驟 2）。

> **分數一律標示「實驗分數｜未通過驗證」**：儀表板、回測與帳本上的所有分數都還在研究驗證階段，不能當成投資建議或策略有效的證據。

---

## 四、如何用這套系統做自己的深入研究？

當你熟悉基本操作後，可以透過以下 4 種方法做進階研究：

### 1. 用左側「情境模擬滑桿」做壓力測試（What-If 研究）
儀表板左側有 5 個模擬控制項，調整後右邊排行榜會**即時重算**：
- **美股科技股衝擊 (SOX/NVDA)**：往左拉到 `-0.6`，立刻看看如果今晚美國科技股大跌，哪些台灣電子股受衝擊最大、資金會改建議流向哪些防禦股。
- **地緣政治 / 關稅法規風險**：調高時，會自動壓低高度依賴外銷政策風險族群的分數。
- **電價 / 綠能電網政策偏向**：調高時，重電與能源族群權重會上升。
- **🛡️ 模擬啟動國安基金 / 官股強力護盤**：勾選後，程式會模擬政府進場護盤，權值龍頭與官股金控的下檔支撐分數會提高。
- **基本面 vs 動能移轉權重微調**：如果你想做更偏「長線存股價值投資」，把滑桿往右移（增加基本面比重）；想做波段就往左移。

### 2. 建立並追蹤你的專屬「自選股清單」
打開 [config/default_config.yaml](./config/default_config.yaml)，找到 `universe.watchlist:` 區段，把你感興趣的台股代號加進去（例如 `"2303"`、`"2891"`）：
- 下次執行 `uv run --no-sync twgm-sync` 時，系統會保證把你的自選股納入核心池並優先抓取完整財報與籌碼。
- 在第 3 分頁勾選「僅顯示自選股」，就能只看你關心的名單。

### 3. 養成「記錄 → 對答案 → 微調」的研究習慣
每週或每次重大消息發生時，到左側按下 **「📝 將本次推演寫入即時印證帳本」**（或終端機跑 `uv run --no-sync twgm-run`）。
過幾週後回來看第 5 分頁的 **「實盤因子解釋力 (Live Rank IC)」**：
- 如果某個因子長期顯示正數（例如 `產業動能移轉通量` IC > +0.10），代表這段期間市場很吃這一套。
- 如果某個因子出現負相關，可以透過滑桿或 `config/default_config.yaml` 調整權重。

> 這條路線寫入的是 legacy `prediction_ledger`（非正式前瞻證據）；正式前瞻證據只看 P1 `forward_ledger`（見第七節）。

### 4. 在終端機跑客製化區間歷史回測
你想特別研究某一段特定時期（例如 2024 年中以後，或改成每 20 個交易日換股一次減少手續費），可以直接跑：
```bash
uv run --no-sync twgm-backtest --start 2024-06-01 --rebalance 20
```
> 回測目前仍以 `daily_prices`（混口徑 legacy）與 `^TWII`（不含息）計算；新的價格／基準口徑（raw 訊號、adjusted 報酬、`TAIEX_TOTAL_RETURN` 基準）屬 P2-C-2 階段 2 以後的任務，見第六、七節。回測結果僅供研究，不代表策略有效。

---

## 五、常用指令與檔案位置速查表

> 所有指令都在 `/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum` 專案目錄下，以專案 `.venv` 的 `uv run --no-sync ...` 執行。

| 我想做什麼 | 執行指令或修改檔案 |
| :--- | :--- |
| 同步今日最新資料＋補齊財報（預設） | `uv run --no-sync twgm-sync`（或 `--max-finmind 60`） |
| 只快速同步今日股價、美股與月營收 | `uv run --no-sync twgm-sync --no-finmind` |
| P1 盤前同步（保留核心池、不重建 `universe_stocks`） | `uv run --no-sync twgm-sync --no-finmind --no-universe-refresh` |
| 寫入 P1 盤前前瞻帳本（台北時間 09:00 前） | `uv run --no-sync twgm-ledger`（逾時改 `--missed "<原因>"`；**不得用 `--allow-late` 冒充**） |
| 檢查前瞻帳本雜湊鏈（SQLite 與 JSONL） | `uv run --no-sync twgm-ledger --verify` |
| 唯讀審計 P1 觀察期狀態 | `uv run --no-sync python scripts/audit_p1_observation.py`（見 [docs/P1_OBSERVATION.md](./docs/P1_OBSERVATION.md)） |
| 唯讀比對 `daily_prices` vs raw vs adjusted | `uv run --no-sync python scripts/compare_price_sources.py --db data/tw_gm.sqlite --data-version backfill-20261227 --out-dir reports/price_comparison/`（見第六節） |
| 唯讀價格面板 `load_price_panel` 範例 | 見第六節「可複製的唯讀範例」 |
| 啟動網頁視覺化儀表板 | `uv run --no-sync twgm-ui` |
| 終端機看今日選股並寫入（legacy）印證帳本 | `uv run --no-sync twgm-run`（加 `--no-log` 可只看不記錄） |
| 終端機跑無前視偏誤歷史回測 | `uv run --no-sync twgm-backtest --start 2024-01-01 --rebalance 10` |
| 產生資料覆蓋清冊（唯讀；輸出 `reports/coverage.csv`） | `uv run --no-sync twgm-coverage --db data/tw_gm.sqlite --out reports/coverage.csv` |
| 修改自選股、資金門檻、手續費折扣 | [config/default_config.yaml](./config/default_config.yaml)（自選股在 `universe.watchlist`） |
| 修改產業分類或新增產業與美股關聯 | [config/sector_mapping.yaml](./config/sector_mapping.yaml) |
| 查看資料庫檔案 | `data/tw_gm.sqlite`（位於 `/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum/data/tw_gm.sqlite`；本機執行時產生，不進 Git；可用 DB 唯讀工具檢視） |
| 了解 P1 盤前流程與觀察期 | [docs/P1_OBSERVATION.md](./docs/P1_OBSERVATION.md) |
| 了解 `daily_prices` 舊口徑與分階段切換計畫 | [docs/P2_PRICE_MIGRATION_PLAN.md](./docs/P2_PRICE_MIGRATION_PLAN.md) |
| 了解每張表的欄位與口徑 | [docs/DATA_DICTIONARY.md](./docs/DATA_DICTIONARY.md) |
| 了解驗證狀態（程式／資料／模型／策略） | [docs/VALIDATION.md](./docs/VALIDATION.md) |

---

## 六、新資料地基與唯讀研究工具（P2-C-2 階段 1）

這一節給想自己驗證資料的人。**P2-C-2 階段 1 只新增「唯讀」介面與比對報告，沒有切換任何讀取者、沒有修正 `daily_prices`、沒有改模型或帳本。**

### 6.1 資料地基現況（2026-12-31）

| 表 | 規模與範圍 | 口徑與狀態 |
| :--- | :--- | :--- |
| `price_observations`（`raw`） | 250 檔、`2012-01-02`～`2026-12-24`、`data_version=backfill-20261227`；TWSE 195 檔＋TPEx 55 檔 | TWSE／TPEx 官方未還原成交價；**訊號／可交易價口徑**；`value IS NULL` 4,324 列（raw 合計）、不填 0；`available_at` 全 NULL；僅 OHLC、無 volume |
| `price_observations`（`adjusted`） | 250 檔（Yahoo）、同時段同版本 | Yahoo 向後調整；**研究／報酬口徑**；**非 point-in-time**、不作訊號／成交價；`available_at` 全 NULL |
| `price_observations`（合計） | **6,627,496 列** | `data_version=backfill-20261227`；raw 250/250、adjusted 250/250 |
| `benchmark_series` | **5,902 列**、`2003-01-02`～`2026-12-24` | `series_id=TAIEX_TOTAL_RETURN`（含息報酬指數）、`source=twse_taiex_total_return`、`data_version=twse_mfi94u-20261227`；`value` 無 NULL；**最新 `2026-12-24`**（`twgm-sync` 不更新） |
| `daily_prices`（凍結 legacy） | **270,780 列**、314 檔、`2022-12-15`～`2026-12-29` | basis unknown；原樣保留、不遷移、不刪除；停止寫入待階段 3；**目前 `twgm-sync` 仍會寫入** |
| `daily_chips`／`universe_stocks` | `daily_chips` 257,742 列；`universe_stocks` 315 檔（核心 250） | 既有表，未變更口徑 |
| `twgm-coverage` 清冊 | `reports/coverage.csv` **11,468 列**（含表頭；`reports/` 不進 Git） | `price_observations` OK 1,772／PARTIAL 228；`benchmark_series` OK 1 |

### 6.2 唯讀價格面板：`load_price_panel`／`official_trading_calendar`

檔案：`src/tw_gm/data/price_panel.py`

```python
official_trading_calendar(conn, series_id="TAIEX_TOTAL_RETURN", start_date=None, end_date=None) -> list[str]

load_price_panel(
    conn,
    *,
    basis,                      # 必填："raw" 或 "adjusted"（不猜測、無預設）
    data_version,               # 必填：例如 "backfill-20261227"（不預設最新版本）
    fields=("open", "high", "low", "close"),
    tickers=None,
    start_date=None,
    end_date=None,
    series_id="TAIEX_TOTAL_RETURN",
) -> pandas.DataFrame
```

- `basis` 與 `data_version` **必填、不猜測、不預設最新版本**；不合法直接 `ValueError`。
- **只讀** `price_observations` 與 `benchmark_series`，**不讀 `daily_prices`、不 fallback**。
- 以**官方交易日曆**（`benchmark_series` 該 `series_id` 的日期，預設 `TAIEX_TOTAL_RETURN`）對齊；官方日曆以外的觀測不進面板（例如 adjusted 的 `2026-10-23` 平坦列會被排除）。
- 日曆內沒有觀測、或 `value IS NULL` → **`NaN`（不填 0）**，也不以其他 basis 或舊表替代。
- 同一 `(ticker, trade_date, field)` 有多個來源且非 NULL 值完全相同時合併；**值衝突 → `ValueError`**。
- **唯讀**：只執行 SELECT，不寫入、不 commit。
- `series_id` 傳 `^TWII`／`TWII` 會被拒絕（`ValueError`）——`^TWII` 是價格指數，不作報酬指數或官方日曆。
- **不輸出 `available_at`**（原始資料全是 NULL，無法核實可得時點）；欄位只有 OHLC、**沒有 volume**。
- 回傳寬表：一列一 `(ticker, trade_date)`，欄位為 `ticker, trade_date, open, high, low, close, basis, data_version`。

#### 可複製的唯讀範例

在專案目錄存成例如 `read_panel.py`，再以 `uv run --no-sync python read_panel.py` 執行（DB 以 `mode=ro&immutable=1` 唯讀開啟，不會寫入或產生 sidecar 檔）：

```python
import sqlite3

from tw_gm.data.price_panel import load_price_panel

conn = sqlite3.connect("file:data/tw_gm.sqlite?mode=ro&immutable=1", uri=True)
panel = load_price_panel(
    conn,
    basis="raw",
    data_version="backfill-20261227",
    tickers=["2330"],
    start_date="2026-12-01",
    end_date="2026-12-24",
)
conn.close()

print(panel.head())
```

> 若想改看研究／報酬口徑，把 `basis` 改成 `"adjusted"`；兩者**不可混用**：raw 作訊號／可交易價，adjusted 只作研究／報酬（非 point-in-time）。

### 6.3 唯讀比對 CLI：`scripts/compare_price_sources.py`

```bash
uv run --no-sync python scripts/compare_price_sources.py \
  --db data/tw_gm.sqlite \
  --data-version backfill-20261227 \
  --out-dir reports/price_comparison/
```

- 以 `file:...?mode=ro&immutable=1` 唯讀開啟 DB；**不寫 DB、不寫 ledger、不改任何讀取者**。
- 其他參數：`--series-id`（預設 `TAIEX_TOTAL_RETURN`）、`--sample-limit`（預設 20）。
- 輸出到 `--out-dir`（預設 `reports/price_comparison/`，`reports/` 已 gitignore）：
  - `comparison_summary.json`（結構化摘要，可重現）
  - `PRICE_COMPARISON_REPORT.md`（Markdown 報告）
  - 4 個樣本 CSV（每類最多 `--sample-limit` 列，不輸出全量）：`mismatches_daily_vs_raw_close.csv`、`mismatches_daily_vs_adjusted_close.csv`、`calendar_diff.csv`、`null_raw_summary.csv`
- 2026-12-31 唯讀執行耗時約 64.8 秒。

### 6.4 階段 1 比對重點（2026-12-31 唯讀執行結果）

- **`daily_prices` 無法由數值反推 basis**：沒有 `basis`／`source`／`data_version` 欄位；`pe_ratio` 非空只是「該列曾被快照 raw 寫入」的代理，且同一列可能 PE 來自 raw 快照、OHLC 被 adjusted 覆寫。
- **兩個異常日期**：

  | 日期 | 是否官方交易日 | `daily_prices` | raw | adjusted | `benchmark_series` |
  | :--- | :--- | ---: | ---: | ---: | ---: |
  | `2026-10-23` | 否（颱風休市） | 285 列（全部 `volume=0`、OHLC 全等、收盤＝前一交易日） | 0 | 1,000（250 檔 × 4 欄平坦列） | 0 |
  | `2025-08-01` | 是 | 0（缺列） | 976（244 檔） | 0 | 1 |

- **`daily_prices` vs raw（`close`，共同 ticker×date）**：共同 217,546／相等 27,830／不同 189,656／其中一方 NULL 60。
- **`daily_prices` vs adjusted（`close`）**：共同 220,739／相等 176,206／不同 44,533／NULL 0。
- **除權息樣例 `2330`**：`2026-12-01` `daily_prices.close` 2272.4716796875（＝adjusted）vs raw 2280.0；`2026-12-09` `daily_prices.close` 2113.0（＝adjusted）vs raw 2120.0；自 `2026-12-10` 起 raw 與 adjusted 數值相同（11/11 日），無法由數值區分口徑。
- **官方日曆以外的觀測日期**：raw 0 個；adjusted 8 個（`2012-08-02`、`2014-07-23`、`2015-07-10`、`2015-09-29`、`2016-07-08`、`2016-09-27`、`2016-09-28`、`2026-10-23`，含平坦列）。
- **結論**：這份報告只描述差異，不下策略結論。**讀取者未切換、`daily_prices` 未修正**；模型／策略 **NOT VERIFIED**。

### 6.5 其他唯讀／研究工具

- `twgm-coverage`：產生資料覆蓋清冊 `reports/coverage.csv`（目前 **11,468 列**；`price_observations` OK 1,772／PARTIAL 228、`benchmark_series` OK 1）。唯讀開啟 DB、不連網；**不含交易日曆檢查**（`daily_prices` 的 `2026-10-23` 列仍計入、缺 `2025-08-01` 不會被標出）。
- `scripts/audit_p1_observation.py`：P1 觀察期唯讀審計（`status`／`observed_days`／`streak_days`／`chains_match`／`errors` 等），詳見 [docs/P1_OBSERVATION.md](./docs/P1_OBSERVATION.md)。交易日曆目前仍以 `daily_prices` 日期作 proxy（已知限制）。
- `scripts/verify_forward_ledger_export.py`：唯讀驗證前瞻帳本 JSONL 與 `daily_head.json` 的雜湊鏈。
- `scripts/backfill_p2_data.py`：`benchmark`／`prices` 回補 CLI（寫入 `benchmark_series`／`price_observations`；`price_observations` 目前資料版本為 `backfill-20261227`）。

---

## 七、開發方式（AI Factory 五站流程）與研究誠實界線

本專案自 2026-12-26 起改在新主線 `/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum` 開發，所有程式與文件變更都走 `Vibe_coding/ai-factory` 的流程，**不在對話中直接改產品檔案**。

### 7.1 五站流程

- **Owner**（最終決策者）→ **Lead**（總控規劃）→ **Researcher**（可選，唯讀研究／實驗區）→ **Executor**（唯一寫入者，只在任務 worktree 製作）→ **Reviewer**（獨立唯讀審查，**最多 3 輪**）→ **Integrator**（Owner 核准後合併、回讀驗證、清理）。
- 任務狀態以 `/Users/mikechang/Vibe_coding/ai-factory/tasks/tw-gravity-momentum/<TASK-ID>/STATUS.md` 為準，只能經 `ai-factory/scripts/factory.py` 推進，不手改狀態。
- **主線 `main` 不直接修改**；每個任務有獨立的 Git worktree（`/Users/mikechang/Vibe_coding/worktrees/tw-gravity-momentum/<TASK-ID>/`）與分支 `task/<TASK-ID>`，合併前不影響主線。
- **人工閘門**：核准 SPEC、驗收、合併主線、push，都必須 Owner **當次明確同意**；Agent 不得代替 Owner 執行。
- **push 規則**：只推 `main`、不 force；`ai-factory`、資料（DB、原始資料、帳本資料檔）、`.env` 不 push。
- **任務類型**：A 討論研究（不建 worktree）；B 簡易修改（可走 fast lane，僅 1–2 個檔案、無資料／策略／權限／依賴／遷移影響）；C 標準開發；D 重大開發。**股票公式、資料口徑、回測、帳本、模型、測試一律不得走 fast lane。**
- 審查最多 3 輪；第 3 輪仍 FAIL → `BLOCKED` 交 Owner 決定，不派第 4 輪。只有阻擋正確性／規格／安全／證據的問題才 FAIL；風格屬非阻擋備註。
- 本指南本身就是走此流程的任務（`TASK-20261231-001`，type B fast lane，只改 `USER_GUIDE.md` 一個檔案）。

### 7.2 研究誠實界線（紅線）

- **缺值不填 0**：缺值一律保留 `NULL`，或以 `missing_flags`／`unavailable` 標示；也不把設定檔預設值寫進 DB 當實際觀測值。
- **不 fallback `daily_prices`**：新介面只讀 `price_observations`＋`benchmark_series`；`daily_prices` 不得由數值猜測口徑（`pe_ratio` 只是代理，不能當 basis）。
- **adjusted 非 point-in-time**：Yahoo 向後調整價只作研究／報酬口徑，**不作訊號／成交價**；`available_at` 全 NULL，不臆造可得時點。
- **`^TWII` 不作報酬指數**：`^TWII` 是不含息價格指數，不寫入 `benchmark_series`、不冒充含息報酬指數；`0050.TW` 不作主基準。基準統一為 `TAIEX_TOTAL_RETURN`。
- **前瞻帳本不可變**：`forward_ledger`／`forward_ledger_outcomes` **僅可 INSERT**（append-only；SQLite 有防 UPDATE／DELETE 的 Trigger，JSONL 有 SHA-256 雜湊鏈）；寫入須在台北時間 **09:00 前**；**不得用 `--allow-late` 冒充**正式紀錄；逾時一律如實 `--missed`。`v2-baseline` 歷史列不改寫、不重算。
- **不得把程式通過寫成策略有效**：程式測試通過、資料回補完成、觀察期 `COMPLETE`，都**不等於**策略有效；所有分數標「實驗分數｜未通過驗證」。
- **歷史污染界線**：`2024–2025` 與已看過的 `2026-12` 已被舊版調參與回測使用過，**不得稱為獨立盲測**；正式證據自 v4 規格凍結後首筆合格盤前紀錄起算。
- **四維分開回報**：程式／資料／模型／策略分開判定，不可互相取代。現況：程式 PASS（測試）、資料 LIMITED、模型 **NOT VERIFIED**、策略 **NOT VERIFIED**（詳見 [docs/VALIDATION.md](./docs/VALIDATION.md)）。

### 7.3 目前進度（2026-12-31）

- **P1 觀察期**：`COMPLETE`（2026-12-30 審計；`observed_days: 6`、`streak_days: 5`、`forward_ledger` 2,193 筆、`forward_ledger_outcomes` 0 筆）；每日自動排程已暫停、手動 runbook 保留（見第三節步驟 2）。
- **P2-C-2 階段 1**：完成——唯讀價格面板介面＋唯讀比對 CLI 與報告；**讀取者未切換、`daily_prices` 未修正**。
- **階段 2（待後續任務）**：新 `model_version`（**不動 `v2-baseline`**）的特徵輸入切換與重跑比較；事件表 MVP（停牌、除權息、漲跌停）；outcomes 首次結算口徑（**2027-01 中旬前另立任務**決定並實作，含 `benchmark_series` 增量更新）。
- **階段 3（待後續任務）**：停止 `twgm-sync` 對 `daily_prices` 混寫，並一併停止 `^TWII`／`0050.TW` 新寫入（歷史列保留）。
- **尚未建立／尚未結算**：事件表尚未建立；`forward_ledger_outcomes` 仍 0 筆；模型／策略 **NOT VERIFIED**。

---

> **免責提醒**：本系統為量化與經濟研究輔助工具，提供因子拆解、估值區間與資金流向觀察，所有輸出（含所有「實驗分數｜未通過驗證」的評分與回測）僅供研究與學習參考，不構成任何投資買賣保證。
