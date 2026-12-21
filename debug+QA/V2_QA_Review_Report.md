# 台股趨勢預判與選股建議系統（v2 升級版）端到端審查與除錯報告

- **審查角色**：資深量化交易系統架構師 & 資安/程式碼審查專家（Senior Quant Architect & Code Reviewer）
- **審查日期**：2026-12-19
- **審查標的**：`/Users/mikechang/AI_程式設計`（v2 更新內容：`Core-Satellite` 投組架構、景氣循環股 `TTC ROE`、台灣總經歷史 `tw_macro_history.csv`、`technicals.py` 與 `stock_detail.py` 決策卡/K線圖、`dashboard.py` v2 UI、`test_v2_upgrades.py`）
- **實測驗證數據**：
  - `uv run pytest -v`：**18 passed, 0 failed**（105 warnings）
  - 即時推演快照（`2026-12-18`，`core_satellite` 模式）
  - 雙模式無偏 Walk-Forward 回測（`2024-01-01` ~ `2026-12-18`，`rebalance=10`，次日開盤成交＋10 bps 單邊滑價＋手續費＋0.3% 證交稅）
  - 原始回測數據存於 [`v2_backtest_results.json`](./v2_backtest_results.json)

---

## 執行摘要（Executive Summary）

v2 升級成功解決了 v1 審查中指出的多項核心痛點：
- **`Core-Satellite` 效果顯著**：Walk-Forward 累積淨報酬從 Pure Alpha 的 **`+49.14%`** 大幅提升至 **`+90.91%`**（年化 **`+25.80%`**、Sharpe **`1.256`**、MDD **`-14.38%`**、單邊換手率由 `55.06%` 降至 `38.03%`），大幅縮小與大盤 `+121.42%` 的落後幅度。
- **景氣循環股 `TTC ROE` 有效抑制作價高估**：`2609 陽明` 複合評分從 `1.425` 收斂至 `0.805`、`2408 南亞科` 移出高估前列。
- **台灣總經歷史序列補齊**：`macro_series` 已具 `2023-01-31` ~ `2026-12-19` 共 50 筆月資料，`景氣下行緊縮` 體制在回測中首次正常觸發（4 期）。
- **UI 與工程品質躍升**：`universe_stocks` 名稱空白數 **`0`**、產業對照不一致數 **`0`**、瀑布圖與表格結構完整。

然而，抱持吹毛求疵的原則進行逐行審查與實測後，仍發現 **2 項致命邏輯錯誤（Critical）**、**6 項邏輯與規格落差（Major）** 及 **5 項優化建議（Minor）**，**最嚴重的問題集中在 `Core-Satellite` 權重配置器違反風控上限與訊號方向自相矛盾**。

---

## 四階段交叉比對總覽

### 第一階段：需求與規格對齊度（Requirement vs. Spec）
| v2 新增/修改項目 | 規格書 / Config 定義 | 實作實際行為 | 判定 |
| :--- | :--- | :--- | :---: |
| 單一個股與產業上限 | `max_single_weight_leader: 0.25`、`max_sector_weight: 0.35` | `core_w` 完全未檢查個股上限；衛星部位計算產業上限時**漏算 Core 部位**；且程式碼硬編碼半導體上限 `0.45` | 🚨 致命 |
| 訊號與配置一致性 | `過熱減碼/避險`（`expected_direction = -1`）應避開或減碼 | `Core-Satellite` 對 `2454 聯發科`（評分 `-0.631`，訊號「過熱減碼/避險」）仍強制配置 **`4.0%`** 買進權重 | 🚨 致命 |
| 記憶體美股錨定 | `sector_mapping.yaml` 將 `memory_storage` 設 `us_anchors: ["^SOX", "MU", "NVDA"]` | `MU` 未加入 `US_MACRO_SYMBOLS`，且 `momentum_field.py` 根本未讀取 `us_anchors` | ⚠️ 落差 |
| 台灣總經 PIT 對齊 | `tw_macro_history.csv` 註解宣稱「次月底公告日，無前視偏誤」 | 實際日期為當月月底（如 `2024-01-31` 為 1 月景氣燈號，實務 2/27 才公告），存在約 **1 個月前視偏誤** | ⚠️ 落差 |
| CLI 與 UI 股池一致 | `twgm-ui`、`twgm-run`、`twgm-backtest` 應評估相同核心池 | `dashboard.py` 過濾 `prices_core`，`cli.py` 未過濾，導致 CLI 與 UI 評估池大小不同 | ⚠️ 落差 |

### 第二階段：程式碼與規格一致性 & 執行結果驗證
- `pytest -v`：**18 passed, 0 failed**（`test_v2_upgrades.py` 3 項全過）。
- `2026-12-18` 即時快照（`core_satellite`）：
  - 主導體制：`熱錢外溢多頭`（機率 `34.15%`，目標現金 `18.54%`，實際隱含現金 `18.56%`，誤差僅 `0.02%`）。
  - 核心權值配置：`2330 台積電` `11.7%`、`2317 鴻海` `9.0%`、`2308 台達電` `5.3%`、`2881 富邦金` `5.0%`、`2882 國泰金` `4.5%`、`2454 聯發科` `4.0%`。
- Walk-Forward 雙模式回測（`2024-01-01` ~ `2026-12-18`，`rebal=10`）：

| 策略模式 | 累積淨報酬 | 基準報酬 | 超額報酬 | 年化報酬 | 夏普比率 | 最大回撤 | 平均 Rank IC | 單邊換手率 |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Core-Satellite (v2)** | **+90.91%** | +121.42% | **-30.51%** | **+25.80%** | **1.256** | **-14.38%** | +0.027 | 38.03% |
| **Pure Alpha (v2)** | +49.14% | +121.42% | -72.28% | +15.24% | 0.892 | -18.26% | +0.027 | 55.06% |

### 第三階段：量化致命錯誤專項排查
1. **台灣總經 CSV 1 個月前視偏誤**：`config/tw_macro_history.csv` 以 `2023-01-31`、`2024-01-31` 標記當月景氣燈號與 M1B/M2，實際國發會/央行於次月 24–27 日才公布，回測會提前約 20 個交易日看到當月總經數據。
2. **選股 Alpha 本身仍弱**：兩組模式 `mean_rank_ic` 同為 **`+0.027`**（ICIR `0.171`），且 `恐慌殺盤護盤` 體制 Rank IC 為 **`-0.082`**；`Core-Satellite` 的績效改善主要來自「強制持有台積電與 AI 權值股的 Beta 紅利」，而非因子選股能力提升。
3. **K 線圖公允價值水平線基準錯位**：`stock_detail.py` 以還原權息歷史 K 線搭配「當下未還原」的公允價值帶，除息前區間會產生視覺與回測基準落差。

### 第四階段：邊界條件與程式品質
- `technicals.py` 在資料不足 60 根（或空 DataFrame）時，會把 `ma5 = ma20 = ma60 = close`，導致檢核清單的「站穩月線與季線」誤判為 `✅` 通過。
- `momentum_field.py:49` 的 `pd.Timedelta(days=1)` 觸發 105 次 NumPy `DeprecationWarning`。

---

## 一、🚨 致命錯誤（Critical）

### V2-C1. `Core-Satellite` 權重配置器違反單股/產業風控上限（Core 部位未納入檢查）

- **位置**：`src/tw_gm/model/engine.py` 第 237–317 行（`_allocate_weights`）。
- **錯誤原因**：
  1. **Core 部位無單股上限檢查**（lines 245–253）：`core_w = core_raw / core_raw.sum() * core_budget` 未檢查 `max_single_weight_leader`（`0.25`）。當 `core_tickers` 在子集合只有 1–2 檔時，`2330` 權重可直接衝破 `25%` 甚至達 `43.65%`。
  2. **Satellite 產業上限漏計 Core 部位**（lines 297–309）：`sec_cand_sum = float(cand.loc[sec_all].sum())` 只加總了衛星權重 `cand`，**完全忽略 `weights` 中已經配給該產業 Core 股票的權重**！例如 `ai_server_hardware` 已有 `2317` + `2308` 共 `14.3%` Core 權重，衛星部位還能再塞滿 `35%`，合計最高可達 **`49.3%`**，嚴重違反 `max_sector_weight = 0.35`。
  3. **硬編碼未記載於設定檔的例外**（line 299）：`max(max_sector, 0.45)` 硬將半導體上限拉高至 `45%`，與 `default_config.yaml` 規格不符。

- **修正後的完整程式碼**（在 `engine.py` 的 `_allocate_weights` 中將 Core 單股上限與總產業上限 `weights + cand` 統一納管）：

```python
        core_budget = 0.0
        if portfolio_mode == "core_satellite" and core_set:
            core_share = (
                self.cfg.portfolio.core_weight_hot_money
                if dominant_regime == "hot_money"
                else self.cfg.portfolio.core_weight_default
            )
            # Filter out strong sell / overheat core stocks (see V2-C2) unless kept at minimal weight
            core_rows = ranked_df[
                ranked_df["ticker"].isin(core_set)
                & (ranked_df["is_attention"] == 0)
                & (ranked_df["composite_score"] > -0.45)
            ]
            if not core_rows.empty:
                core_budget = equity_budget * float(np.clip(core_share, 0.0, 0.75))
                core_raw = (1.0 + 0.35 * core_rows["composite_score"].clip(-1.0, 2.0)).clip(lower=0.25)
                is_2330 = (core_rows["ticker"] == "2330").astype(float)
                core_raw = core_raw * (1.0 + 1.2 * is_2330)
                core_w = (core_raw / core_raw.sum() * core_budget).clip(upper=max_leader)
                # Enforce sector cap on core sleeve as well
                for sec, idx in core_rows.groupby("sector_key").groups.items():
                    sec_sum = float(core_w.loc[idx].sum())
                    if sec_sum > max_sector:
                        core_w.loc[idx] = core_w.loc[idx] * (max_sector / sec_sum)
                weights.loc[core_w.index] = core_w
                core_budget = float(core_w.sum())

        # Inside Satellite water-filling loop (lines 297-311):
        # Include ALREADY allocated core weights in total sector exposure!
        for sec, _ in sec_map.loc[free_idx].groupby(sec_map.loc[free_idx]).groups.items():
            sec_all = eligible.index[sec_map == sec]
            sec_all_universe = ranked_df.index[ranked_df["sector_key"] == sec]
            core_sec_used = float(weights.loc[sec_all_universe].sum())
            sat_locked_sum = float(w.loc[sec_all[locked.loc[sec_all]]].sum())
            tot_sec_cand = core_sec_used + float(cand.loc[sec_all].sum())
            if tot_sec_cand > max_sector + 1e-9:
                room = max(0.0, max_sector - core_sec_used - sat_locked_sum)
                sec_free = sec_all[~locked.loc[sec_all]]
                sp = base_prop.loc[sec_free]
                if sp.sum() > 0:
                    cap_sat = (per_cap.loc[sec_free] - weights.loc[sec_free]).clip(lower=0.0)
                    w.loc[sec_free] = np.minimum(cap_sat, room * (sp / sp.sum()))
                locked.loc[sec_free] = True
                newly_locked = True
```

---

### V2-C2. `Core-Satellite` 對「過熱減碼/避險」股票仍強制建議買進（訊號與配置自相矛盾）

- **位置**：`src/tw_gm/model/engine.py` 第 244–253 行。
- **實測證據**：`2026-12-18` 即時推演中，`2454 聯發科` 綜合評分為 **`-0.631`**、操作訊號為 **`過熱減碼/避險`**（`expected_direction = -1`），系統卻在推薦投組中給予 **`4.0%`** 買進權重；`2882 國泰金`（`-0.355`）也獲配 `4.5%`。
- **錯誤原因**：`core_rows` 僅檢查 `is_attention == 0`，未過濾負評分或 `composite_score <= -0.45` 的避險標的。
- **修正方案**：已整合於上方 **V2-C1** 修正碼中——當 `composite_score <= -0.45`（「過熱減碼/避險」）時將該檔移出 Core 強制配置，其釋出的權重自動順延由其他優質 Core 或衛星標的承接。

---

## 二、⚠️ 邏輯與規格落差（Major）

| 編號 | 檔案與行號 | 問題描述與實測證據 | 修復建議 |
| :---: | :--- | :--- | :--- |
| **V2-M1** | `config/tw_macro_history.csv:4-51` | 日期欄為統計月份月底（如 `2024-01-31` 紀錄 1 月景氣燈號 `27` 分），但國發會與央行實際公布日為**次月 24–27 日**，造成回測約 **20 個交易日（1 個月）的總經前視偏誤**。 | 將 `tw_macro_history.csv` 每列 `trade_date` 統一改為次月月底（如 `2024-01` 數據對應 `2024-02-29`），確保嚴格 PIT 無偏。 |
| **V2-M2** | `config/sector_mapping.yaml:33`、`data/us_macro.py:17-30`、`model/momentum_field.py:105-111` | `memory_storage` 族群宣告 `us_anchors: ["^SOX", "MU", "NVDA"]`，但 `US_MACRO_SYMBOLS` 根本沒有下載 `MU`，且 `momentum_field.py` 只硬寫計算 `^SOX`、`NVDA`、`^IXIC`，`MU` 與 `XLF`、`CL=F` 完全沒被使用。 | 將 `MU` 加入 `US_MACRO_SYMBOLS` 與 `US_SYMBOLS`，並在 `momentum_field.py` 依 `sec_spec.us_anchors` 動態計算族群專屬美股脈衝。 |
| **V2-M3** | `src/tw_gm/cli.py:50-63, 96-117` | `dashboard.py` v2 已新增 `prices_core` 過濾（僅保留 `is_core_pool == 1 \| is_watchlist == 1`），但 `cli.py` 的 `cmd_run` 與 `cmd_backtest` 仍餵入全表 `daily_prices`，導致 CLI 與 UI 評分股池與 Z-score 基準不一致。 | 在 `cli.py` 同步加上與 `dashboard.py` 相同的 `core_tickers` 過濾邏輯（並抽成 `MarketRepository.load_core_prices()` 共用函式）。 |
| **V2-M4** | `src/tw_gm/model/technicals.py:102-158` | 當個股歷史少於 60 根（或 `tech_df` 為空）時，`ma20` / `ma60` fallback 成 `close`，導致檢核清單的「站穩月線與季線（`close >= ma20 and ma20 >= ma60`）」誤顯示為 **`✅ 通過`**。 | 當 `len(tech_df) < 60`（或 `ma60` 為 `NaN`）時，明確標記資料不足（`passed = False`，顯示「歷史不足 60 日」），避免假陽性勾選。 |
| **V2-M5** | `src/tw_gm/model/fundamental.py:181-185` | `ann_hist = roe_all.rolling(4).sum().dropna()` 假設最後 16 筆季報完全連續無缺季；若缺任一季會將跨期 4 季錯加並作為中位數基準。 | 先以連續年度/季度索引對齊（或至少檢查相鄰兩筆季度差 `== 1`）再計算滾動 4 季 ROE。 |
| **V2-M6** | `src/tw_gm/model/regime.py` & `backtest/walk_forward.py` | 回測結果顯示 `恐慌殺盤護盤` 體制在 `Core-Satellite` 與 `Pure Alpha` 下 Rank IC 皆為 **`-0.082`**（超額報酬 `-0.77%` / `-0.96%`），代表現有護盤因子在急跌期反而買入跑輸反彈的弱勢股。 | 建議下調 `panic_guard` 權重或重新檢驗 `policy_guard_score` 公式（目前缺乏真實官股分點數據）。 |

---

## 三、💡 優化與重構建議（Minor）

1. **消除 105 筆 NumPy `DeprecationWarning`**（`src/tw_gm/model/momentum_field.py:49`）：將 `s_idx + pd.Timedelta(days=1)` 的 `s_idx` 先轉為 `pd.DatetimeIndex(s_idx)` 再相加（或使用 `pd.DateOffset(days=1)`），可消除所有 pytest 警告。
2. **`dashboard.py` 表格點擊重開同一列的 UX 細節**（`src/tw_gm/app/dashboard.py:347-351`）：關閉彈窗後若使用者再次點擊同一列，因 `last_handled_row` 仍保留原值而不觸發。可在 `open_stock_dialog` 的 `on_dismiss` 一併清空 `last_handled_row`（或改用 `st.column_config.ButtonColumn`）。
3. **K 線圖公允價值線與除權息基準提示**（`src/tw_gm/app/stock_detail.py:228-237`）：在「公允價值帶」圖例或 caption 標註「歷史 K 線採還原權息價格，公允價值為當前基準」，避免除息前後視覺誤解。
4. **回測 `Core-Satellite` 測試覆蓋**：`tests/test_v2_upgrades.py` 應補充測試「當 Core 股數較少或評分 `<= -0.45` 時，單股上限 `0.25` 與總產業上限 `0.35` 皆不得被突破」。
5. **消除 `dashboard.py` 與 `cli.py` 重複載入股池邏輯**：於 `MarketRepository` 抽出一支共用輔助方法。

---

## 四、📋 總體健康度評估

| 評分構面 | v1 審查 | **v2 審查** | 變化與評語 |
| :--- | :---: | :---: | :--- |
| 架構設計與功能完整度 | 7.5 | **8.5 / 10** | 新增 `Core-Satellite`、循環股 `TTC ROE`、技術指標決策卡與 K 線視窗，產品完成度極高。 |
| 資料工程與一致性 | 3.0 | **8.0 / 10** | 單位錯誤、彈性面額、`auto_adjust`、ETF 排除與台灣總經歷史均已落地修復（僅剩 CSV 日期順延 1 月）。 |
| 量化嚴謹度與風控 | 3.5 | **6.5 / 10** | 回測與跨時區無偏性已建立；但 `Core-Satellite` 漏計 Core 產業暴露且強制買入「過熱減碼」標的，屬風控漏洞。 |
| 資安與工程品質 | 4.0 | **8.0 / 10** | `.env` 隔離完成、`pytest` **18/18** 全數通過，CLI/UI 股池一致化待補齊。 |
| **總體健康度（綜合）** | **4.0** | **7.5 / 10** | **已具備研究與模擬實戰水準；補齊 V2-C1 / V2-C2 風控修正後可達 8.5+。** |

### 下一步最該優先處理的 1 件事
> **立即修復 `src/tw_gm/model/engine.py` 的 `_allocate_weights`（V2-C1 & V2-C2）**：讓 Core 部位遵守單股與總產業暴露上限，並排除「過熱減碼/避險」（`composite_score <= -0.45`）的標的，再將 `config/tw_macro_history.csv` 日期順延至次月公布日（V2-M1）。
