# P0 → P1 → P2 止血修復與無偏回測前後對照報告

- **修復日期**：2026-12-19
- **測試結果**：`uv run pytest -v` → **15 passed, 0 failed**（含 6 項新增 QA 回歸測試）
- **原始結果 JSON**：[`post_fix_results.json`](./post_fix_results.json)

---

## 一、環境變數與資安處置

1. 確認 [default_config.yaml](../config/default_config.yaml) 第 23 行 `finmind_token: ""` 已清空，YAML 解析恢復正常。
2. 已建立：
   - [`.env`](../.env)：填入你的新 FinMind API Token（`TWGM_FINMIND_TOKEN=...`，不要加引號）。
   - [`.env.example`](../.env.example)：範本檔。
   - [`.gitignore`](../.gitignore)：已忽略 `.env` 與 `data/tw_gm.sqlite*`。
3. [config.py](../src/tw_gm/config.py) 已支援自動載入專案根目錄 `.env`（且不覆蓋既有的系統環境變數）。

---

## 二、已落地之程式碼修正清單（P0 → P1 → P2）

### P0：資料地基與單位修正
- **ETF / TDR 過濾**（`twse_tpex.py`）：新增 `_is_common_stock_code()`，排除 `00xx` ETF 與 `91xx` TDR。
- **月營收單位統一**（`twse_tpex.py`）：OpenAPI `t187ap05_L` / `mopsfin_t187ap05_O` **千元 × 1,000 → 元**，與 FinMind 一致；`fundamental.py` 對金融股/一般股加上 YoY 異常值保護。
- **彈性面額（`*`）股數推估**（`finmind_client.py`）：新增 `_estimate_shares()`，優先以 `NI / EPS` 反推真實流通股數，修正 `2327`、`6415`、`5904` 等 4×–10× BVPS 錯估。
- **IFRS YTD 現金流差分還原**（`finmind_client.py`）：新增 `_de_cumulate_ytd()`，還原單季 FCF；`fundamental.py` 對金融股免除負 FCF 懲罰。
- **融資單位與當沖比防覆寫**（`momentum_field.py`、`repository.py`、`pipeline.py`）：`margin_change` **張 × 1,000 → 股**；改以絕對門檻計算散戶過熱懲罰；新增 `upsert_chips_preserve_existing()` 防止 FinMind NULL 覆蓋 TWSE 當沖比；`TWTB4U` 與 `T86` 強化欄位比對。
- **個股還原權息**（`us_macro.py`）：`fetch_tw_stock_history_yf()` 改用 `auto_adjust=True`。
- **現有 SQLite 清理**：已移除 5 檔 ETF（`0050/0052/0053/0055/0056`，共 3,889 筆日價 / 13 筆籌碼），並將 `2026-11` 共 293 筆月營收乘以 `1,000`（`2330`：`2026-10` `586.89B` vs `2026-11` `561.91B`）。

### P1：量化無偏性修正
- **跨時區美股未來函數消除**（`momentum_field.py`、`regime.py`）：新增 `align_macro_for_taiwan_close()` 與 `shift_us_returns_to_tw_calendar()`，台股 `T` 日僅能使用 `trade_date < T` 的美股收盤價。
- **估值尺度分離與產業中性化**（`fundamental.py`）：改為方法內 Z-score（`RIM+DuPont` 與 `MarketMultipleFallback` 分開標準化），並對 `RIM+DuPont` 內的 `dupont_quality` 做產業中性化。
- **回測引擎去偏**（`walk_forward.py`）：次日開盤成交（`t0+1` open → `t1+1` open）、單邊 10 bps 滑價、Weight-Drift 換手率、`MDD` 前置初始淨值 `1.0`、`Sharpe` 扣除年化無風險利率 `1.7%` 且改用 `ddof=1`。
- **歸因統計修正**（`attribution.py`、`ledger.py`）：依 `(horizon_days, run_id)` 分層計算橫斷面平均 Rank IC；基準缺值時跳過不填 `0.0`。

### P2：模型一致性與儀表板打磨
- `engine.py`：移除 `force_state_guard` 三重計權；移除 `us_tech_shock` 的 `.abs()` 保護負 Beta 避險股；實作多輪 **water-filling** 權重再分配；輸出精確 `contrib_*` 因子貢獻欄位。
- `momentum_field.py`：移除跌停 `+0.15` 接刀加分；`corr = NaN` 防護。
- `fundamental.py`：修復 `ttm_roe` 在 `15%` 的年化斷崖；過濾停牌超過 10 日的陳舊報價。
- `pipeline.py`：重置 `is_core_pool = 0` 防止核心池膨脹超過 `250`；改比對最新法定季報季度做增量更新。
- `repository.py`：每次 `connect()` 啟用 `PRAGMA foreign_keys = ON`。
- `dashboard.py`：瀑布圖嚴格對應 `contrib_*`（誤差 `2.22e-16`）；回測預設不套用即時情境滑桿；將 `use_container_width=True` 更新為 `width="stretch"`（按鈕與表格）。

---

## 三、修復前後量化結果對照（2026-12-18 快照 & 2024-01-01 起 Walk-Forward 回測）

| 指標 | 修復前（含未來函數/資料偏誤） | 修復後（無偏基準） | 解讀 |
| :--- | :---: | :---: | :--- |
| `pytest` 測試狀態 | `3 passed, 6 errors` | **`15 passed, 0 failed`** | 含 6 項 QA 回歸測試 |
| Top 10 `RIM+DuPont` / `Fallback` | `10 / 0`（嚴重偏誤） | **`4 / 6`（均衡）** | 消除資料覆蓋偏誤 |
| Bottom 10 `RIM+DuPont` / `Fallback` | `0 / 10`（估計） | **`4 / 6`（均衡）** | 兩組尺度完全可比 |
| 目標現金 vs 實際現金 | `22.55%` vs `31.68%` | **`24.23%` vs `24.22%`** | water-filling 精準配置 |
| 瀑布圖最大加總誤差 | `0.0179`（`2330`） | **`2.22e-16`** | 機器精度完全吻合 |
| 回測累積淨報酬（`rebal=10`） | `+45.14%` | **`+35.54%`** | 扣除未來函數與滑價後的真實估計 |
| 基準報酬（`^TWII`） | `+118.31%` | **`+121.42%`** | 同期加權指數 |
| 超額報酬 | `-73.17%` | **`-85.88%`** | 策略仍明顯落後大盤 |
| 年化報酬 | `+14.14%` | **`+11.40%`** | — |
| 夏普比率 | `1.176` | **`0.725`** | 扣除 1.7% 無風險利率與滑價 |
| 最大回撤（MDD） | `-11.31%` | **`-15.02%`** | 含期初淨值 `1.0` |
| 平均 Rank IC | `+0.033` | **`+0.026`** | 訊號微弱正向但穩定度低（ICIR `0.168`） |
| 平均單邊換手率 | `35.04%` | **`48.23%`** | 修正 Weight Drift 後之真實換手 |

### 體制分層表現（修復後）
| 體制 | 期數 | 平均淨報酬 | 平均超額報酬 | 平均 Rank IC | 超額勝率 |
| :--- | :---: | :---: | :---: | :---: | :---: |
| 高檔震盪挪移 | 37 | `+0.365%` | `-0.329%` | **`+0.063`** | `43.2%` |
| 熱錢外溢多頭 | 24 | `+0.906%` | `-1.200%` | `+0.023` | `29.2%` |
| 恐慌殺盤護盤 | 10 | `-0.206%` | `-1.644%` | `-0.102` | `40.0%` |

---

## 四、下一步操作建議（需連網執行）

由於本審查環境無法直接連網重抓 API，**請你在填入 `.env` 的 `TWGM_FINMIND_TOKEN` 後，於本機終端機執行一次完整同步**，以重建真正乾淨的還原權息股價、當沖比與彈性面額 BVPS：

```bash
# 1. 填入 Token 到 .env 後執行完整同步（建議先備份 data/tw_gm.sqlite）
uv run twgm-sync --max-finmind 120

# 2. 重新檢視無偏回測
uv run twgm-backtest --start 2024-01-01 --rebalance 10
```

**策略層關鍵洞察**：在消除未來函數與資料偏誤後，系統**目前超額報酬仍為 `-85.88%`**（`熱錢外溢多頭` 勝率僅 `29.2%`）。原因在於等權分散的價值/低估選股結構在 2024–2026 的權值股大牛市中嚴重低配大型成長龍頭（如台積電與 AI 權值股）。建議後續策略研究聚焦於：
1. 導入**市值/指數權重基準（Active Weight）**或**大型股 Beta 門檻**；
2. 針對強景氣循環股（航運、記憶體）改用 **Through-the-Cycle 常態化 ROE** 避免在週期高點重壓；
3. 依據分層 `Rank IC`（高檔震盪挪移 `+0.063` 表現最佳、恐慌護盤 `-0.102` 失效）檢討體制權重配置。
