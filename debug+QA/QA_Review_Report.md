# 台股趨勢預判與選股建議系統（TW-Gravity-Momentum）端到端審查與除錯報告

- **審查角色**：資深量化交易系統架構師 & 資安/程式碼審查專家（Senior Quant Architect & Code Reviewer）
- **審查日期**：2026-12-19
- **審查標的**：`/Users/mikechang/AI_程式設計`（`tw-gravity-momentum v0.1.0`）
- **交叉比對輸入**：
  1. 【原始需求】：`README.md`、`USER_GUIDE.md`、`pyproject.toml`
  2. 【程式開發手冊/規格書】：`USER_GUIDE.md`、`config/default_config.yaml`、`config/sector_mapping.yaml`、`src/tw_gm/db/schema.sql`
  3. 【核心程式碼】：`src/tw_gm/` 全部 19 個模組與 `tests/` 全部 6 份測試
  4. 【目前執行結果/輸出紀錄】：`data/tw_gm.sqlite`（236,692 筆股價 / 84,253 筆籌碼 / 4,377 筆月營收 / 1,407 筆季報 / 12,053 筆總經 / 120 筆帳本 / 81 筆印證結果）、`uv run pytest -v` 結果、即時推演快照（2026-12-18）及 Walk-Forward 回測（2024-01-01 ~ 2026-12-18）

> **資安緊急提醒**：在 `config/default_config.yaml` 第 23 行發現明文寫死的真實 FinMind JWT Token（含帳號電子郵件資訊）。本報告已完全去識別化遮罩處理，**請立即前往 FinMind 後台撤銷/重新核發該 Token**，並改以環境變數 `TWGM_FINMIND_TOKEN` 注入。

---

## 執行摘要（Executive Summary）

本次實測與靜態/動態交叉審查確認：**目前系統無法啟動**（`default_config.yaml` 第 23 行語法錯誤導致 `pytest` **6/9 ERROR**，所有 CLI 與 UI 皆崩潰）；此外在既有資料庫與核心量化邏輯中，查出 **10 項致命錯誤（Critical）**、**11 項邏輯與規格落差（Major）** 及 **9 項優化與重構建議（Minor）**。

最具殺傷力的實證數據：
- `2026-12-18` 即時推演中，**Top 10 全部是 `RIM+DuPont`（有 FinMind 財報），Bottom 5 全部是 `MarketMultipleFallback`（無財報）**——系統實質在獎勵「資料有沒有抓到」，而非選股能力。
- 彈性面額股票出現 **4× 至 10× 每股淨值（BVPS）錯估**：`2327 國巨*`（誤估為 **368.34** vs 實際 **92.15**，被排到全市場第 4 名）、`6415 矽力*-KY`（誤估為 **427.92** vs 實際 **107.31**）、`5904 寶雅*`（誤估為 **77.67** vs 實際 **7.77**）。
- **散戶過熱防禦層在實盤完全失效**：`day_trade_ratio` 為 **0 / 84,253 筆非空（100% NULL）**，`margin_change`（單位：**張**）直接除以 `volume`（單位：**股**）產生 **1,000× 單位錯誤**，導致 `retail_overheat_raw` 最大值僅 `0.00486`，卻被橫斷面 Z-score 放大成 `-1.2` 的隨機雜訊懲罰。
- **2024-01-01 ~ 2026-12-18 Walk-Forward 回測（rebalance=10）** 累積淨報酬 `+45.14%`，大幅落後加權指數基準 `+118.31%`（**超額報酬 `-73.17%`**，超額勝率 `39.44%`，熱錢外溢多頭體制勝率僅 `25.93%`）。

---

## 四階段交叉比對總覽

### 第一階段：需求與規格對齊度（Requirement vs. Spec）

| 項目 | `USER_GUIDE.md` / `README.md` 宣稱 | 規格/實作實際狀態 | 判定 |
| :--- | :--- | :--- | :--- |
| 三大法人追蹤 | 外資、投信、自營商皆納入評分 | `dealer_flow_5d` 僅計算與儲存，**未納入 `momentum_score`** | ⚠️ 落差 |
| 散戶過熱降溫 | 融資暴增 + 當沖過熱自動扣分 | 融資差 **1,000× 單位**；當沖 **100% NULL**；Z-score 反將雜訊放大為 `-1.2` | 🚨 致命 |
| 國家隊護盤 | 追蹤官股銀行或國安基金承接買盤 | `gov_bank_est_net` 全部寫死 `0.0`，無官股券商分點資料來源 | ⚠️ 落差 |
| 核心股池篩選 | 前 250 檔（20 日均成交值 ≥ 3,000 萬、股價 ≥ 5 元） | 只用**單日**成交值、未排除 `00xx` ETF、未重置舊股票，DB 膨脹至 **300 檔** | ⚠️ 落差 |
| 歷史無前視偏誤 | 月營收次月 10 日、季報法定日，絕不偷看未來 | `pit_aligner.py` 法定日正確；但**跨時區美股未來函數**、**當日收盤價成交**、**倖存者偏差**仍嚴重 | 🚨 致命 |
| 金融股合理性 | 統一計算毛利率/營益率/現金流/DuPont | 金融股無毛利/營益率且 FCF 常為負（存款/理賠特性），卻與科技股混做 Z-score，且允許**負月營收**進入計算 | ⚠️ 落差 |
| 產業與個股權重上限 | 單股 ≤ 12%、單一產業 ≤ 35%，依體制保留現金 | 上限有截斷但**未重新分配溢額**，導致目標現金 `22.55%` 實際變 `31.68%` | ⚠️ 落差 |
| 瀑布圖可解釋性 | 白箱拆解總分來源 | 漏掉 `0.15 * z_trend`、忽略 `fundamental_tilt` 重正規化與 `guard_boost`，加總 ≠ `composite_score` | ⚠️ 落差 |

### 第二階段：程式碼與規格一致性（Spec vs. Code）暨執行結果驗證

- `pytest -v`：**3 passed, 6 errors**（因 `default_config.yaml:23` YAML 語法錯誤全面失敗）。
- `monthly_revenues`：`2026-10` 中位數 `1.26e10`（FinMind，元） vs `2026-11` 中位數 `2.52e6`（TWSE/TPEx OpenAPI，千元）—— **1,000× 單位斷裂**。
- `quarterly_financials`：`2330` `fcf_per_share` 每年 Q1→Q2→Q3→Q4 單調遞增（2025: `11.37 → 19.07 → 24.45 → 38.66`；2026: `13.43 → 24.51 → 42.89`）—— **YTD 累計現金流誤當單季 FCF**。
- `daily_prices`：混用 `auto_adjust=False`（個股未還原除權息）與 `macro_series` `auto_adjust=True`；`0052` 分割日 `2025-11-17` 出現 `-85.69%`、`2603 長榮` 除息日 `2023-06-30` 出現 `-39.68%`。
- `daily_chips`：TPEx 上櫃 79 檔僅 **7 檔（8.9%）** 有籌碼；`2026-12-15~17` 每日僅 52 檔，覆蓋率劇烈跳動。
- `daily_prices` 估值欄位：`pe_ratio` 僅 **773 / 236,692 筆（0.33%）** 非空（僅最近 3 個快照日）。
- `prediction_ledger`：同日 `2026-12-11` 兩筆 Run（`2d7e84c3` vs `ba861621`）判出不同體制（`恐慌殺盤護盤` vs `高檔震盪挪移`），5 日勝率差 `13.9%`（`38.5%` vs `52.4%`）。

### 第三階段：量化交易致命錯誤專項排查

1. **未來函數（Look-ahead Bias / Data Leakage）**
   - **跨時區對齊洩漏**：台灣 `T` 日 13:30 收盤，美股 `T` 日（`^SOX`、`NVDA`、`TSM`、`^IXIC`、`^VIX`、`^TNX`）於台灣時間 `T+1` 日 05:00 收盤。模型在 `as_of_date = T` 時直接納入美股 `T` 日收盤價、計算 `TSM` ADR 溢價與同日 OLS Beta，等於**偷看了 15.5 小時後的未來美股數據**。
   - **同日收盤訊號、同日收盤成交**：`walk_forward.py` 用 `t0` 收盤與盤後籌碼決策，卻用 `t0` 精確收盤價（`p0 = p_pivot.loc[t0]`）成交，實盤不可能完成。
2. **倖存者偏差（Survivorship Bias）與資料清洗缺陷**
   - 回測全程使用**今日** `universe_stocks`（事後選出今日流動性佳的 300 檔贏家，且不含已下市股）。
   - 個股 `auto_adjust=False` 未還原除權息與股票分割，高配息股（`2603`、`2609`）與分割 ETF（`0052`）產生嚴重假虧損。
   - 興櫃轉上市/上櫃前無漲跌幅限制歷史 K 線（`6919`、`7769`、`7750`、`6925`、`7610` 等）混入回測（單日波動達 `-46.7%` ~ `+38.4%`）。
3. **過度擬合與統計失效風險**
   - 大量人工寫死門檻與權重（`tanh` 縮放、`0.55/0.45`、`0.50/0.30/0.20`、`0.30/0.30/0.25/0.15`、`omega=0.70` 等），無樣本外驗證或滾動校準。
   - `attribution.py` 將 **5D/20D/60D 與多個 `run_id` 混成同一個 `spearmanr`**，且帳本只記錄極端尾端（Top 30 + 自選 + Bottom 5），造成嚴重的截斷偏誤（Truncation Bias）與重複計數。
4. **交易成本與滑價**
   - 手續費與 `0.3%` 證交稅雖有納入，但存在 **(a)** 未計算部位價格漂移後的真實換手（Weight Drift Bug）、**(b)** 無買賣價差與衝擊滑價（Slippage）、**(c)** 忽略台股 `10%` 漲跌停鎖死無法成交、**(d)** 未扣除無風險利率（`Sharpe` 假設 `rf=0`）。

### 第四階段：程式品質、效能與邊界條件

- 邊界條件漏洞：`corr = NaN` 污染產業移轉矩陣、`MDD` 漏算初始淨值 `1.0`、除息/停牌缺失值以 `0.0%` 報酬替代、FinMind 同步後永久跳過舊股票不更新季報、SQLite `connect()` 未重啟 `PRAGMA foreign_keys = ON`。

---

## 一、🚨 致命錯誤（Critical）

### C1. `config/default_config.yaml:23` YAML 語法錯誤導致全系統崩潰 ＋ 明文 Token 外洩

- **影響範圍**：`load_config()`、`pytest`（6/9 ERROR）、`twgm-sync`、`twgm-run`、`twgm-backtest`、`twgm-ui` 全部無法啟動；個人 FinMind API Token 與 Email 明文暴露。
- **錯誤原因**：第 23 行 `finmind_token:"eyJhbG..."` 冒號後缺少空白，觸發 `yaml.scanner.ScannerError`；且不應將憑證硬編碼於設定檔。
- **修正步驟**：
  1. 立即撤銷已外洩之 FinMind Token，重新核發並設定環境變數：`export TWGM_FINMIND_TOKEN="<NEW_TOKEN>"`。
  2. 將 `config/default_config.yaml` 第 21–26 行修正如下：

```yaml
data:
  history_years: 4
  finmind_token: ""   # 留空，強制由環境變數 TWGM_FINMIND_TOKEN 注入
  request_timeout_sec: 15
  finmind_sleep_sec: 0.35
  twse_sleep_sec: 0.25
```

- **建議強化 `src/tw_gm/config.py`（增加 `.env` 讀取與防呆）**：

```python
def load_config(
    config_path: Path | None = None,
    sector_path: Path | None = None,
) -> AppConfig:
    """Load YAML config and sector mappings into a validated AppConfig."""
    cfg_file = config_path or DEFAULT_CONFIG_PATH
    sec_file = sector_path or DEFAULT_SECTOR_PATH

    try:
        with open(cfg_file, "r", encoding="utf-8") as f:
            raw_cfg = yaml.safe_load(f) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"設定檔 YAML 格式錯誤 ({cfg_file}): {exc}") from exc

    try:
        with open(sec_file, "r", encoding="utf-8") as f:
            raw_sec = yaml.safe_load(f) or {}
    except yaml.YAMLError as exc:
        raise ValueError(f"產業對照檔 YAML 格式錯誤 ({sec_file}): {exc}") from exc

    raw_cfg["sectors"] = raw_sec.get("sectors", {})
    cfg = AppConfig.model_validate(raw_cfg)

    env_token = os.environ.get("TWGM_FINMIND_TOKEN", "").strip()
    if env_token:
        cfg.data.finmind_token = env_token
    return cfg
```

---

### C2. 跨時區美股未來函數（Cross-Timezone Look-ahead Bias）

- **位置**：`src/tw_gm/model/momentum_field.py` 第 42–68、104–118、240–253 行；`src/tw_gm/model/regime.py` 第 49–73 行；`src/tw_gm/backtest/walk_forward.py` 第 75 行。
- **錯誤原因**：台灣股市 `T` 日 13:30 收盤時，美股 `T` 日（`^SOX`、`NVDA`、`TSM`、`^IXIC`、`^GSPC`、`^VIX`、`^TNX`、`XLF`、`CL=F`）**尚未開盤**（美股收盤在 `T+1` 日台灣時間 05:00/06:00）。現行程式直接以 `trade_date <= as_of_date` 切片美股與台股同日配對：
  - `sox_5d` / `nvda_5d` / `ixic_5d` / `tnx_5d` / `vix` 全部偷看了未來 15.5 小時收盤價。
  - `_compute_tsm_adr_premium` 拿未來的 `TSM` 收盤價對比台股當日 `2330` 收盤價。
  - `rolling_ols_beta` 用同日 `s_ret` 對 `^SOX` 回歸，完全違反因果時序。
- **修正後的完整程式碼**（在 `momentum_field.py` 與 `regime.py` 統一套用美股時區對齊函式，並同步於 `walk_forward.py` 傳入 `as_of_date`）：

```python
US_SYMBOLS = {"^SOX", "^IXIC", "^GSPC", "^VIX", "^TNX", "NVDA", "TSM", "XLF", "CL=F"}


def align_macro_for_taiwan_close(macro_df: pd.DataFrame, as_of_date: str) -> pd.DataFrame:
    """Ensure US market observations are strictly observable before TWSE close on `as_of_date`.

    For TW trade date T (13:30 TST), only US sessions with trade_date < T have closed.
    """
    if macro_df is None or macro_df.empty:
        return pd.DataFrame(columns=["series_id", "trade_date", "value"])
    is_us = macro_df["series_id"].isin(US_SYMBOLS)
    us_part = macro_df[is_us & (macro_df["trade_date"] < as_of_date)]
    tw_part = macro_df[(~is_us) & (macro_df["trade_date"] <= as_of_date)]
    return pd.concat([us_part, tw_part], ignore_index=True)


def shift_us_returns_to_tw_calendar(
    tw_dates: pd.Index,
    m_pivot: pd.DataFrame,
) -> pd.DataFrame:
    """Map each TW date T to the latest US close strictly BEFORE T (shift forward onto TW dates)."""
    if m_pivot.empty:
        return pd.DataFrame(index=tw_dates)
    out = pd.DataFrame(index=tw_dates)
    tw_ts = pd.to_datetime(tw_dates)
    for col in m_pivot.columns:
        s = m_pivot[col].dropna()
        if s.empty:
            continue
        s_idx = pd.to_datetime(s.index)
        if col in US_SYMBOLS:
            # US session on calendar day D is first observable on TW day > D
            shifted_s = pd.Series(s.to_numpy(), index=s_idx + pd.Timedelta(days=1)).sort_index()
            mapped = shifted_s.reindex(tw_ts, method="ffill")
        else:
            mapped = pd.Series(s.to_numpy(), index=s_idx).sort_index().reindex(tw_ts, method="ffill")
        out[col] = mapped.to_numpy()
    return out
```

> 在 `compute_momentum_transfer_field()` 內改用：
> 1. `m_sub = align_macro_for_taiwan_close(macro_df, as_of_date)`
> 2. `m_aligned = shift_us_returns_to_tw_calendar(p_pivot.index, m_pivot)`
> 3. `m_ret = m_aligned.pct_change(fill_method=None)` 計算美股對台股的預測性/領先 Beta。
> 4. 在 `detect_market_regime()` 同樣以 `align_macro_for_taiwan_close(macro_df, as_of_date)` 過濾 `m_sub`。

---

### C3. `margin_change`（張）除以 `volume`（股）—— 1,000× 單位錯誤＋`day_trade_ratio` 100% NULL

- **位置**：`src/tw_gm/model/momentum_field.py` 第 316–326 行、`src/tw_gm/data/pipeline.py` 第 245–254 & 296 行、`src/tw_gm/data/twse_tpex.py` 第 221–249 行。
- **實測證據**：
  - `2330`（2026-12-18）：`margin_balance = 27,964`（張）、`margin_change = -632`（張）、`volume = 48,984,013`（股）。
  - `daily_chips` 全表 `84,253` 筆中 `day_trade_ratio` 非空筆數 = **`0`**。
  - `retail_overheat_raw` 全市場最大值僅 `0.00486`，卻在 `cross_sectional_zscore` 下被標準差放大成 `z_overheat = +3.0`（`retail_penalty = -1.2`）—— **用隨機雜訊重罰正常股票**。
- **錯誤原因**：
  1. `margin_change` 來自 TWSE `MI_MARGN` 與 FinMind（皆為**張 = 1,000 股**），未乘 `1000.0` 就除以 `avg_vol`（**股**）。
  2. `_sync_finmind_core` 第 296 行寫死 `merged["day_trade_ratio"] = None`，配合 `ON CONFLICT DO UPDATE` **直接覆蓋抹除** TWSE TWTB4U 算出的當沖比。
  3. `TWTB4U` 應動態比對欄位標題而非硬寫 `tables[1]` / `r[3]`。
- **修正後的完整程式碼**：

```python
# 1) src/tw_gm/model/momentum_field.py: _aggregate_chip_features() 內
# MI_MARGN & FinMind margin_change are in LOTS (張 = 1,000 shares); convert to shares!
margin_chg_shares = float(g5["margin_change"].fillna(0.0).sum()) * 1000.0
m_chg_5 = margin_chg_shares / (avg_vol * max(len(g5), 1))

dt_series = g5["day_trade_ratio"].dropna()
dt_ratio = float(dt_series.mean()) if not dt_series.empty else np.nan

# Avoid Z-scoring tiny noise: compute absolute threshold-based overheat directly
margin_crowding_score = float(np.clip(m_chg_5 * 25.0, -2.0, 3.0))
```

```python
# 2) src/tw_gm/model/momentum_field.py: compute_momentum_transfer_field() 內
# Replace blind Z-score amplification on retail_overheat_raw:
margin_pen = np.maximum(0.0, df["margin_crowding"] - cfg.model.retail_overheat_margin_z) * 0.25
dt_val = df["day_trade_ratio"].fillna(0.0)
dt_pen = np.maximum(0.0, (dt_val - cfg.model.retail_overheat_daytrade_pct) / 20.0) * 0.35
df["retail_penalty"] = (-(margin_pen + dt_pen)).clip(lower=-1.2) + df["limit_friction"]
```

```python
# 3) src/tw_gm/data/pipeline.py: _sync_finmind_core() 內
# Do NOT overwrite existing non-null day_trade_ratio / gov_bank_est_net from TWSE!
def upsert_chips_preserve_existing(repo: MarketRepository, df: pd.DataFrame) -> int:
    if df is None or df.empty:
        return 0
    sql = """
    INSERT INTO daily_chips (
        ticker, trade_date, foreign_net, trust_net, dealer_net,
        margin_balance, margin_change, short_balance, day_trade_ratio, gov_bank_est_net
    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
    ON CONFLICT(ticker, trade_date) DO UPDATE SET
        foreign_net = excluded.foreign_net,
        trust_net = excluded.trust_net,
        dealer_net = excluded.dealer_net,
        margin_balance = COALESCE(excluded.margin_balance, daily_chips.margin_balance),
        margin_change = COALESCE(excluded.margin_change, daily_chips.margin_change),
        short_balance = COALESCE(excluded.short_balance, daily_chips.short_balance),
        day_trade_ratio = COALESCE(excluded.day_trade_ratio, daily_chips.day_trade_ratio),
        gov_bank_est_net = CASE
            WHEN excluded.gov_bank_est_net != 0 THEN excluded.gov_bank_est_net
            ELSE daily_chips.gov_bank_est_net
        END
    """
    cols = [
        "ticker", "trade_date", "foreign_net", "trust_net", "dealer_net",
        "margin_balance", "margin_change", "short_balance", "day_trade_ratio", "gov_bank_est_net",
    ]
    records = [
        tuple(None if pd.isna(v) else (v.item() if hasattr(v, "item") else v) for v in row)
        for row in df[cols].itertuples(index=False, name=None)
    ]
    with repo.connect() as conn:
        conn.executemany(sql, records)
    return len(records)
```

---

### C4. 彈性面額股票 BVPS 與 FCF/股 錯估 **4× ~ 10×**（直接污染排行榜 Top 4）

- **位置**：`src/tw_gm/data/finmind_client.py` 第 179–184 行。
- **實測證據**（`data/tw_gm.sqlite` 2026Q3 vs 2026-12-18 TWSE PB）：

| 代號 | 名稱 | 面額 | 模型計算 BVPS | 實際 BVPS (`close/pb`) | 誤差倍率 |
| :--- | :--- | :---: | :---: | :---: | :---: |
| `2327` | 國巨\* | 2.5 元 | `368.34` | `92.15` | **4.00×**（誤列全市場第 4 名！） |
| `6415` | 矽力\*-KY | 2.5 元 | `427.92` | `107.31` | **3.99×**（誤判低估 +36.9%） |
| `5904` | 寶雅\* | 1.0 元 | `77.67` | `7.77` | **10.00×** |

- **錯誤原因**：寫死 `shares = capital / 10.0`，忽略台灣已開放彈性面額制度（股票名稱含 `*`）。
- **修正後的完整程式碼**（優先用 `ni / eps` 推估真實加權平均流通股數，再用股本反推僅作備援，並偵測面額異常）：

```python
def _estimate_shares(
    ni: float | None,
    eps: float | None,
    capital: float | None,
    equity: float | None = None,
    latest_close: float | None = None,
    latest_pb: float | None = None,
) -> float | None:
    """Estimate diluted/basic share count robustly across flexible par-value stocks (e.g. * tickers)."""
    # Priority 1: Direct market-implied BVPS consistency if available (only for live snapshot sanity check)
    # Priority 2: Net Income / EPS is immune to par-value differences (NT$10 vs NT$2.5 vs NT$1 vs NT$5)
    if ni is not None and eps is not None and abs(eps) >= 0.05 and (ni * eps > 0):
        est = ni / eps
        if est > 1e5:
            # Cross-check with par-value candidates (10, 5, 2.5, 2, 1, 0.5) if capital is present
            if capital and capital > 0:
                implied_par = capital / est
                if 0.2 <= implied_par <= 25.0:
                    return est
            else:
                return est

    # Priority 3: Standard NT$10 par value fallback (ONLY when EPS is unusable near 0)
    if capital and capital > 0:
        return capital / 10.0
    return None
```

> **額外建議**：同步回補完後，用 `abs((bvps / (close / pb_ratio)) - 1) > 0.25` 自動標記並重新校準股本面額，從根本杜絕 `*` 彈性面額股票錯估。

---

### C5. `monthly_revenues` 混用「千元」與「元」（**1,000× 單位錯誤**）＋ 金融股負營收污染

- **位置**：`src/tw_gm/data/twse_tpex.py` 第 281–292 行、`src/tw_gm/model/fundamental.py` 第 129–137 行。
- **實測證據**：
  - `2330`（台積電）：`2026-10` = `5.869e+11`（FinMind，**元**） vs `2026-11` = `5.619e+08`（TWSE OpenAPI，**千元**）。
  - `2883`（凱基金）`2025-05` 月營收 = `-15,937,730,000`，`yoy_pct = -10,022.2%`、`mom_pct = -1,171.7%`！
- **錯誤原因**：TWSE/TPEx `t187ap05_L` / `mopsfin_t187ap05_O` 官方單位為**千元**，直接存入 `monthly_revenues.revenue` 未乘以 `1000.0`；且壽險金控認列匯兌/評價損益會出現負月營收，導致 YoY 公式爆炸。
- **修正後的完整程式碼**：

```python
# 1) src/tw_gm/data/twse_tpex.py: fetch_monthly_revenue_all() 內
rev_thousand = parse_tw_number(r.get("營業收入-當月營收"))
if rev_thousand is None:
    continue
records.append(
    {
        "ticker": code,
        "rev_month": rev_month,
        "publish_date": infer_revenue_publish_date(rev_month),
        "revenue": rev_thousand * 1000.0,  # 千元 -> 元，與 FinMind 統一
        "yoy_pct": parse_tw_number(r.get("營業收入-去年同月增減(%)")),
        "mom_pct": parse_tw_number(r.get("營業收入-上月比較增減(%)")),
    }
)
```

```python
# 2) src/tw_gm/model/fundamental.py: 營收 YoY 異常值保護 & 金融股豁免
if t in rev_groups and not rev_groups[t].empty:
    rg = rev_groups[t].tail(12)
    yoy_s = pd.to_numeric(rg["yoy_pct"], errors="coerce").dropna()
    if sector == "financials":
        # 金控/壽險單月營收受投資評價波動干擾，易出現負值與極端 YoY
        yoy_s = yoy_s.clip(-60.0, 80.0)
    else:
        yoy_s = yoy_s.clip(-80.0, 200.0)
    if not yoy_s.empty:
        rev_yoy_latest = float(yoy_s.iloc[-1])
        if len(yoy_s) >= 6:
            rev_accel = float(yoy_s.iloc[-3:].mean() - yoy_s.iloc[-6:-3].mean())
        elif len(yoy_s) >= 2:
            rev_accel = float(yoy_s.iloc[-1] - yoy_s.iloc[0])
```

> **既有資料庫清理 SQL**（只需執行一次，但建議執行前先備份 `tw_gm.sqlite`）：
> ```sql
> UPDATE monthly_revenues SET revenue = revenue * 1000.0
> WHERE rev_month = '2026-11' AND revenue BETWEEN 0 AND 1e10;
> ```
> 更安全作法是清掉 `monthly_revenues` 的 `2026-11` 後，以修正後的 `twse_tpex.py` 重抓一次。

---

### C6. `quarterly_financials` 將 YTD 累計現金流誤當單季 `fcf_per_share`

- **位置**：`src/tw_gm/data/finmind_client.py` 第 176–195 行。
- **實測證據**：`2330` 的 `fcf_per_share` 每年呈階梯式累加：
  - `2025Q1: 11.37` → `2025Q2: 19.07` → `2025Q3: 24.45` → `2025Q4: 38.66`
  - `2026Q1: 13.43` → `2026Q2: 24.51` → `2026Q3: 42.89`
- **錯誤原因**：台灣 IFRS 現金流量表及 FinMind `TaiwanStockCashFlowsStatement` 回傳的是**年初至今累計值（YTD）**；程式未對 Q2/Q3/Q4 執行「當季累計 − 前季累計」差分還原。
- **修正後的完整程式碼**：

```python
def _de_cumulate_ytd(cf_series: pd.Series) -> pd.Series:
    """Convert Taiwan IFRS YTD cumulative cash flow series (indexed by YYYY-MM-DD) to standalone quarterly."""
    if cf_series is None or cf_series.empty:
        return cf_series
    s = cf_series.sort_index().astype(float)
    out = pd.Series(index=s.index, dtype=float)
    prev_year = None
    prev_val = None
    for dt_str, val in s.items():
        dt = pd.Timestamp(dt_str)
        if pd.isna(val):
            out.loc[dt_str] = float("nan")
            continue
        if dt.month == 3:
            # Q1 is standalone
            out.loc[dt_str] = val
        elif prev_year == dt.year and prev_val is not None:
            out.loc[dt_str] = val - prev_val
        else:
            # Missing prior quarter in same year -> cannot safely de-cumulate
            out.loc[dt_str] = float("nan")
        prev_year = dt.year
        prev_val = val
    return out
```

> 在 `fetch_quarterly_financials()` 中先建立 `ocf_q = _de_cumulate_ytd(cf_p["CashFlowsFromOperatingActivities"])` 與 `capex_q = _de_cumulate_ytd(cf_p[capex_col])`，再計算單季 `fcf = ocf_q - abs(capex_q)` 與 `fcf_per_share`；並且在 `fundamental.py` 對金融股免除負 FCF 懲罰（`fcf_bonus = 0.0 if sector == "financials" else ...`）。

---

### C7. 個股未還原除權息／分割（`auto_adjust=False`）且混入 ETF 與興櫃歷史

- **位置**：`src/tw_gm/data/us_macro.py` 第 99 行、`src/tw_gm/data/twse_tpex.py` 第 57 & 108 行、`src/tw_gm/data/pipeline.py` 第 145–158 行。
- **實測證據**：
  - `0050`、`0052`、`0053`、`0055`、`0056` **5 檔 ETF 被當成個股**納入 `universe_stocks`；`0052` 於 `2025-11-17` 1 拆 7 分割在回測中變成 **`-85.69%` 暴跌**。
  - `2603 長榮` `2023-06-30` 除息 70 元變成 **`-39.68%` 暴跌**；`2609 陽明` `2023-07-04` 除息變成 **`-21.79%` 暴跌**。
  - 興櫃轉上市前無漲跌幅資料（`6919`、`7769`、`7750`、`6925`、`7610` 等）共產生 **47 次** `|1D return| > 15%` 極端假跳空。
- **修正後的完整程式碼**：

```python
# 1) src/tw_gm/data/us_macro.py: fetch_tw_stock_history_yf() 改用 auto_adjust=True
# 保留 Adj Close 計算真實報酬率，避免除權息與股票分割扭曲回測與 Beta
data = yf.download(
    tickers=batch,
    start=start_date,
    end=end_dt,
    progress=False,
    auto_adjust=True,   # 還原除權息與分割
    group_by="ticker",
    threads=True,
)
```

```python
# 2) src/tw_gm/data/twse_tpex.py: 過濾 ETF / 權證 / TDR 等非普通股
def _is_common_stock_code(code: str) -> bool:
    """Only accept 4-digit Taiwan common stocks (exclude 00xx ETFs and 91xx TDRs)."""
    return len(code) == 4 and code.isdigit() and not code.startswith(("00", "91"))
```

> **進階建議**：於 `daily_prices` Schema 新增 `adj_close REAL` 欄位：
> - **估值指標**（`pe_ratio`、`pb_ratio`、`close vs fair_value_mid`）使用 **未還原 `close`**；
> - **報酬率、波動度、Beta、動能、回測淨值**一律使用 **還原 `adj_close`**。
> 同時排除 `yfinance` 中單日無漲跌幅限制（`abs(ret) > 0.11` 且前後無停牌紀錄）的興櫃前歷史段。

---

### C8. 兩種不相容的估值與品質模型直接混做橫斷面 Z-score（嚴重資料覆蓋偏誤）

- **位置**：`src/tw_gm/model/fundamental.py` 第 149–219、254–257 行。
- **實測證據**：`2026-12-18` 即時推演中，**`RIM+DuPont`（87 檔）霸佔 Top 10，`MarketMultipleFallback`（174 檔）墊底 Bottom 5**：
  - `RIM+DuPont` 結合 `0.55 * RIM + 0.45 * Gordon PE`，`dupont_quality` 包含 `net_m * 1.5 + turn * 0.25 + margin_slope * 3.0 + fcf_bonus`。
  - `MarketMultipleFallback` 僅用 `RIM`，且 `dupont_quality = implied_roe * 0.5 + (dy / 100.0) * 0.8`（少了 `net_m`、`margin_slope`、`fcf_bonus` 等項）。
  - 兩組不同尺度、不同定義的分數直接丟進同一個 `cross_sectional_zscore()`，導致「有沒有 FinMind 季報」變成最強選股訊號。
- **修正後的完整程式碼**（將 `fundamental_score` 的橫斷面 Z-score 改為**方法內標準化**，並導入**產業內中性化**避免金融股被 `asset_turnover` 殺死）：

```python
def _group_zscore(df: pd.DataFrame, col: str, group_col: str) -> pd.Series:
    """Standardize within each group (fallback to global if group size < 5)."""
    global_z = cross_sectional_zscore(df[col])
    out = global_z.copy()
    for _, idx in df.groupby(group_col).groups.items():
        if len(idx) >= 5:
            out.loc[idx] = cross_sectional_zscore(df.loc[idx, col])
    return out


# Replace lines 253-257 in compute_fundamental_gravity():
# 1) Normalize dupont_quality separately by valuation_method so missing-financial stocks aren't systematically penalized
z_gap = _group_zscore(out, "gravity_gap_raw", "valuation_method")
z_qual_by_method = _group_zscore(out, "dupont_quality", "valuation_method")
# 2) Sector-neutralize quality within RIM+DuPont stocks (prevents financials low asset_turnover penalty)
rim_mask = out["valuation_method"] == "RIM+DuPont"
if rim_mask.sum() >= 10:
    z_qual_by_method.loc[rim_mask] = _group_zscore(out.loc[rim_mask], "dupont_quality", "sector_key")
z_rev = cross_sectional_zscore(out["rev_yoy_pct"] * 0.5 + out["rev_accel"] * 0.5)
out["fundamental_score"] = (0.50 * z_gap + 0.30 * z_qual_by_method + 0.20 * z_rev).clip(-3.0, 3.0)
```

---

### C9. Walk-Forward 回測存在收盤價成交、Weight Drift、MDD 漏算期初 `1.0` 等失真

- **位置**：`src/tw_gm/backtest/walk_forward.py` 第 96–110、148–150、173–189 行。
- **錯誤原因**：
  1. 用 `t0` 收盤產生的訊號，卻假設以 **`t0` 收盤價**零滑價成交（實盤最早只能在 **`t0+1` 開盤**成交，且需扣除單邊滑價與避開漲跌停鎖死）。
  2. 計算交易成本時拿 `new_weights` 與上期目標權重 `prev_weights` 相減，**未計算上期持股因漲跌產生的權重漂移（Drifted Weights）**。
  3. 停牌/缺價時 `fwd_rets` 被靜默填成 `0.0%`；
  4. `mdd = ((nav_s / nav_s.cummax()) - 1.0).min()` **未前置初始淨值 `1.0`**，若第 1 期就虧損會低估最大回撤；
  5. `Sharpe` 未扣無風險利率且用 `ddof=0`。
- **修正後的完整程式碼**（核心成交與績效片段）：

```python
# In run_walk_forward_backtest():
slippage_one_way = 0.0010  # 預設單邊滑價 + 買賣價差 10 bps
p_open_pivot = prices_df.pivot_table(index="trade_date", columns="ticker", values="open").sort_index()
exec_dates = {all_dates[i]: all_dates[i + 1] for i in range(len(all_dates) - 1)}

# Replace lines 96-123:
t0_exec = exec_dates.get(t0)
t1_exec = exec_dates.get(t1)
if not t0_exec or not t1_exec:
    continue

# Weight-drift-adjusted turnover
all_t = set(prev_weights) | set(new_weights)
buy_turnover = sum(max(0.0, new_weights.get(t, 0.0) - prev_weights.get(t, 0.0)) for t in all_t)
sell_turnover = sum(max(0.0, prev_weights.get(t, 0.0) - new_weights.get(t, 0.0)) for t in all_t)
tx_cost = (
    buy_turnover * (cfg.costs.buy_cost + slippage_one_way)
    + sell_turnover * (cfg.costs.sell_cost + slippage_one_way)
)

# Next-day open-to-open execution (eliminates same-close execution look-ahead)
p0 = p_open_pivot.loc[t0_exec]
p1 = p_open_pivot.loc[t1_exec]
fwd_rets = (p1 / p0 - 1.0).replace([np.inf, -np.inf], np.nan)

# Track drifted weights after realized period return
port_gross_ret = 0.0
end_values: Dict[str, float] = {}
for t, w in new_weights.items():
    r_t = fwd_rets.get(t, np.nan)
    r_val = float(r_t) if pd.notna(r_t) else 0.0
    port_gross_ret += w * r_val
    end_values[t] = w * (1.0 + r_val)

port_net_ret = port_gross_ret - tx_cost
nav_end_factor = max(1.0 + port_net_ret, 1e-6)
prev_weights = {t: v / nav_end_factor for t, v in end_values.items() if v > 0}
```

```python
# Fix _summarize_performance(): prepend initial peak 1.0, use ddof=1, subtract TW risk-free rate
def _summarize_performance(rec_df: pd.DataFrame, rebalance_days: int, rf_annual: float = 0.017) -> Dict[str, float]:
    n = len(rec_df)
    periods_per_year = 252.0 / max(rebalance_days, 1)
    total_ret = float(rec_df["nav"].iloc[-1] - 1.0)
    bench_total = float(rec_df["bench_nav"].iloc[-1] - 1.0)
    ann_ret = float((rec_df["nav"].iloc[-1]) ** (periods_per_year / max(n, 1)) - 1.0)

    r = rec_df["port_net_ret"]
    rf_period = rf_annual / periods_per_year
    excess_r = r - rf_period
    std = float(r.std(ddof=1)) if n > 1 else 0.0
    sharpe = float((excess_r.mean() / std) * np.sqrt(periods_per_year)) if std > 1e-9 else 0.0

    # Prepend 1.0 so period-1 loss is included in Max Drawdown
    nav_with_start = pd.concat([pd.Series([1.0]), rec_df["nav"].reset_index(drop=True)], ignore_index=True)
    mdd = float(((nav_with_start / nav_with_start.cummax()) - 1.0).min())

    ic_valid = rec_df["rank_ic"].dropna()
    ic_mean = float(ic_valid.mean()) if not ic_valid.empty else 0.0
    ic_std = float(ic_valid.std(ddof=1)) if len(ic_valid) > 1 else 0.0
    icir = float(ic_mean / ic_std) if ic_std > 1e-9 else 0.0
    ...
```

---

### C10. `attribution.py` 跨週期混算 Rank IC 造成統計失效

- **位置**：`src/tw_gm/validation/attribution.py` 第 61–70 行。
- **錯誤原因**：將 **5 日、20 日、60 日** 所有到期紀錄與不同 `run_id` 混在同一次 `spearmanr(valid[fk], valid["excess_return"])` 計算；且 `record_live_prediction` 只記錄 Top 30 + 自選 + Bottom 5，造成嚴重的截斷偏誤與同日重複樣本（如 `2026-12-11` 兩筆 Run 共計 81 筆被當作獨立樣本）。
- **修正後的完整程式碼**：

```python
def _compute_factor_ic_by_horizon(joined: pd.DataFrame) -> pd.DataFrame:
    """Compute cross-sectional mean Rank IC per (horizon_days, run_id), avoiding pooling across horizons."""
    rows: List[Dict[str, object]] = []
    for h, h_df in joined.groupby("horizon_days"):
        for fk, label in FACTOR_LABELS.items():
            run_ics: List[float] = []
            for _, r_df in h_df.groupby("run_id"):
                valid = r_df[[fk, "excess_return"]].dropna()
                if len(valid) >= 10 and valid[fk].std() > 1e-6 and valid["excess_return"].std() > 1e-6:
                    ic, _ = spearmanr(valid[fk], valid["excess_return"])
                    if not np.isnan(ic):
                        run_ics.append(float(ic))
            rows.append(
                {
                    "horizon_days": int(h),
                    "factor": fk,
                    "label": label,
                    "live_rank_ic": float(np.mean(run_ics)) if run_ics else float("nan"),
                    "ic_runs": len(run_ics),
                    "samples": int(len(h_df)),
                }
            )
    return pd.DataFrame(rows).sort_values(["horizon_days", "live_rank_ic"], ascending=[True, False])
```

> 並建議在 `record_live_prediction()` 將 `top_n_to_log` 改為記錄**全核心池**（或至少分層隨機抽樣），才能得到無偏的 `Live Rank IC`。

---

## 二、⚠️ 邏輯與規格落差（Major）

| 編號 | 檔案與行號 | 問題描述與實測證據 | 修復建議 |
| :---: | :--- | :--- | :--- |
| **M1** | `data/pipeline.py:146-173` | 核心池篩選用**單日** `turnover_twd`（非規格書所稱 20 日均量），且 `upsert_dataframe` 從未將跌出池外的股票設為 `is_core_pool = 0`，導致核心池由 `250` 膨脹至 **`300` 檔**。 | 改以 20 日均成交值篩選，並在每次 `_build_universe` 時先重置 `is_core_pool = 0`（保留 `is_watchlist = 1`）。 |
| **M2** | `data/pipeline.py:271-275` | `synced_fin_tickers` 只要 `quarterly_financials` 有**任一筆舊資料**就永久跳過該股，新季報與歷史籌碼永遠不會自動增量更新。 | 改為比對 `MAX(fiscal_quarter)` 與最新法定應公告季度，以及 `MAX(trade_date)` 是否落後超過 3 天。 |
| **M3** | `data/pipeline.py:255` | TWSE `T86/MI_MARGN/TWTB4U` 只涵蓋上市股；**上櫃 TPEx 79 檔僅 7 檔（8.9%）有籌碼**，且 `2026-12-15~17` 僅 52 檔有資料，造成跨日籌碼基準不齊。 | 補接 TPEx OpenAPI 三大法人與融資融券介面，並提高 FinMind Token 的單次同步上限（目前有付費/註冊 Token 可拉高至 250+ 檔）。 |
| **M4** | `model/fundamental.py:156` | `ttm_roe` 出現邏輯斷崖：4 季平均 ROE `14.9%` 會被加總成 `59.6%`（截斷至 `55%`），但 `15.1%` 卻直接停在 `15.1%`（未年化）！ | 單季 ROE 直接依實質季數年化：`roe_vals.sum() if len(roe_vals) == 4 else roe_vals.mean() * 4.0`，移除 `abs(mean_q_roe) < 0.15` 條件。 |
| **M5** | `model/momentum_field.py:193` | 規格書宣稱追蹤「三大法人（外資、投信、自營商）」，但 `dealer_flow_5d` 計算後**從未被納入 `momentum_score`**。 | 若要納入，建議給予較低權重（如 `0.10`，因自營避險單多為權證被動單，非純方向性訊號）或更新規格書說明排除理由。 |
| **M6** | `model/momentum_field.py:256-278`、`pipeline.py:253,297` | `gov_bank_est_net` 全部寫死 `0.0`，規格書強調的「八大官股護盤力道偵測」完全沒資料源，僅剩 `foreign_sum < 0 and twii_20d < -0.03` 固定回傳 `0.35`。 | 短期應誠實修改文件為「大盤回撤與外資賣超代理指標」；長期可接入八大官股券商分點進出或以 `TWSE` 權值股逆勢買超估計。 |
| **M7** | `model/engine.py:133-139, 180-181` | `force_state_guard=True` 時，`policy_guard_score` 被**三重計權**：(1) `detect_market_regime` 拉高 `panic_guard` 機率、(2) `guard_boost = 0.25`、(3) `scenario_adj += clip * 0.35`。 | 保留其中一處主調節即可（建議只在 `detect_market_regime` 切換權重，不再疊加雙重 bonus）。 |
| **M8** | `model/engine.py:173` | 情境滑桿 `us_tech_shock` 使用 `beta_sox.abs()` 與 `beta_nvda.abs()`，導致與美股**負相關**的避險股在科技股崩跌模擬時也被重罰！ | 移除 `.abs()`（或改用 `beta.clip(lower=0.0)`），保留真實方向敏感度。 |
| **M9** | `model/engine.py:184-208` | `_allocate_weights()` 註解稱「iteratively」，實際截斷 `max_single_weight` 與 `max_sector_weight` 後**未重新分配溢額**，導致目標現金 `22.55%`、實際現金高達 **`31.68%`（+9.13% 現金拖累）**，且 `is_attention` 永遠為 `0`。 | 實作真正的多輪 water-filling 再分配迴圈，並串接 TWSE/TPEx 注意股與處置股清單。 |
| **M10** | `model/momentum_field.py:138-139` | 跌停（`<= -9.3%`）竟給予 **`+0.15` 加分**（接刀風險），與「漲跌停流動性阻尼」設計矛盾；且 `corr` 若為 `NaN` 會污染整個 `flux_mat`（line 380–382）。 | 跌停應視流動性風險改為 `0.0` 或負向阻尼（或另外命名為乖離反彈訊號）；`corr` 加上 `if np.isnan(corr): corr = 0.0`。 |
| **M11** | `app/dashboard.py:280-296, 328-340` | **(a)** 個股瀑布圖漏掉 `0.15 * z_trend` 且未套用 `fundamental_tilt` 重正規化後的權重（實測 `2330` 差 `-0.0179`，有調整滑桿時誤差更大）；**(b)** Tab 5 回測把即時情境滑桿 `scenario` 誤套到整段歷史；**(c)** Metric 標籤寫死 `"RIM 公允價值中軸"`，無視 `MarketMultipleFallback`。 | 在 `engine.py` 直接輸出精確的因子貢獻欄位（加總等於 `composite_score`）；回測預設使用中性 `ScenarioOverrides()` 或提供明確勾選開關。 |

---

## 三、💡 優化與重構建議（Minor）

1. **SQLite 外鍵約束未在連線層啟用**（`src/tw_gm/db/repository.py:25`）：`schema.sql` 中的 `PRAGMA foreign_keys = ON` 只在當次連線有效，應在 `connect()` 每次連線時執行 `conn.execute("PRAGMA foreign_keys = ON;")`，否則 `ON DELETE CASCADE` 不會生效。
2. **景氣循環股估值上限修正**（`model/fundamental.py:190-196`）：實測 `2609 陽明`（+194.9%）、`2615 萬海`（+200% 觸頂）、`2603 長榮`（+176.6%）、`2408 南亞科`（+186.4%）因景氣高點 ROE/EPS 被 RIM+Gordon 往後線性推估 5 年而嚴重高估。建議對航運、記憶體、塑化、鋼鐵等強景氣循環族群改採 **中位數週期常態化 ROE（Through-the-Cycle ROE）** 與 **PB 河流圖分位**。
3. **TWSE/TPEx `pe_ratio/pb_ratio` 歷史斷層**：資料庫中僅 `2026-12-11`、`2026-12-14`、`2026-12-18` 有 PE/PB，導致 `MarketMultipleFallback` 在歷史回測中完全退化成純營收代理公式。建議定期備份或改由還原股價與 PIT `EPS / BVPS` 動態反算歷史 PE/PB。
4. **台灣總經指標只有靜態 fallback**（`us_macro.py:124-152`）：`TW_NDC_SCORE=30.0`、`TW_M1B_YOY=4.8`、`TW_M2_YOY=5.4`、`TW_POLICY_RATE=2.0` 全部停在 `2026-12-14 ~ 12-19` 的常數，歷史回測完全沒有總經體制切換。建議接入國發會歷史景氣燈號 CSV 並確認欄位標題解析，且勿以靜態 fallback 覆寫歷史日期。
5. **TWSE `T86` 欄位模糊比對風險**（`twse_tpex.py:163`）：`find_col("自營商買賣超股數")` 會命中第一個包含該子字串的欄位（若出現 `(自行買賣)` 在總計之前就會抓錯）。應優先精確比對完整欄名。
6. **排除下市/停牌過期報價**（`fundamental.py:90`、`engine.py:74`）：`groupby("ticker").tail(1)` 會將數月未交易的停牌股仍當作當日可交易股。應加上 `trade_date >= subtract_days(as_of_date, 10)` 過濾。
7. **`ledger.py` `evaluate_pending_predictions()` 基準缺失防呆**：第 138 行當 `d0` 不在 `bench_map` 時靜默將 `bench_ret = 0.0`，會直接扭曲 `excess_return` 與 `direction_hit`；應跳過並記錄 warning。
8. **`dashboard.py` API 過時警告 & `load_ledger(limit=100)` 截斷半批 Run**：`use_container_width=True` 在新版 Streamlit 建議改為 `width="stretch"`；`load_ledger` 應改按 `run_id` 限制最近 N 次執行。
9. **單元測試盲點補強**：目前 `tests/` 全部使用合成資料（`synthetic_market_data`），完全沒有涵蓋真實資料常犯的錯誤。建議新增回歸測試：
   - 跨時區未來函數測試（修改美股 `T` 日收盤價不得影響台股 `T` 日訊號）
   - 單位一致性測試（`revenue` 元/千元、`margin_change` 張/股、`FCF` YTD 差分還原）
   - 彈性面額 `*` 股票 BVPS 誤差 < 5% 檢查
   - `dashboard` 瀑布圖加總 == `composite_score` 精度測試（`< 1e-4`）
   - `walk_forward` MDD 包含第 1 期虧損測試

---

## 四、📋 總體健康度評估

| 評分構面 | 分數（1–10） | 簡評 |
| :--- | :---: | :--- |
| 架構設計與模組清晰度 | **7.5 / 10** | 四層耦合架構（引力 × 動能移轉 × 體制 × 雙軌驗證）設計清晰、職責分明、具白箱可讀性。 |
| 資料工程與一致性 | **3.0 / 10** | 同時出現 YAML 崩潰、1,000× 營收單位、1,000× 融資單位、4–10× BVPS 錯估、YTD FCF 未差分、當沖 100% NULL、TPEx 91% 缺籌碼。 |
| 量化嚴謹度與回測可信度 | **3.5 / 10** | 法定公告日做得不錯，但跨時區未來函數、同日收盤成交、倖存者偏差、未還原除權息、混用估值尺度使得現行回測結論不可信。 |
| 資安與工程品質 | **4.0 / 10** | 明文 JWT Token 外洩為重大資安事件；`pytest` 無法執行且缺乏真實資料契約測試。 |
| **總體健康度（綜合）** | **4.0 / 10** | **概念與架構優秀，但目前處於「不可信、不可直接用於實盤決策」狀態。** |

### 下一步最該優先處理的 1 件事（與建議修復順序）

> **🥇 第一優先（立刻執行，今天內）**：
> **撤銷已外洩的 FinMind Token 並修復 `config/default_config.yaml:23` 語法錯誤**（同時改用 `TWGM_FINMIND_TOKEN` 環境變數），讓系統與 `pytest` 恢復可執行狀態。

**後續修復路線圖（P0 → P1 → P2）**：
1. **P0（資料地基止血 — 決定模型是否「吃進對的數字」）**：修復營收千元→元、融資張→股、`day_trade_ratio` 防覆寫、彈性面額 `*` 股數推估、YTD 現金流差分還原、排除 `00xx` ETF 與改用 `auto_adjust=True`（或新增 `adj_close`）。完成後重建 `data/tw_gm.sqlite` 並補齊全池財報/籌碼。
2. **P1（量化無偏性 — 決定回測是否可信）**：消除美股跨時區未來函數、改用 `t0+1` 開盤成交 + 滑價 + 漂移換手、修正 `MDD` 初始值 `1.0`、拆分 `RIM+DuPont` vs `Fallback` 標準化與產業中性化、修正 `attribution.py` 跨週期混算 Rank IC。
3. **P2（策略強化與產品打磨）**：在乾淨資料與無偏回測基準上，重新檢驗每一層因子的樣本外 `Rank IC`（**特別注意目前回測在「熱錢外溢多頭」勝率僅 25.9%**，代表動能/估值耦合權重可能需要重新設計或汰弱留強），再補齊 waterfalls 精度、權重再分配與景氣循環股常態化估值。

---

*相關原始診斷數據已同步保存於 [`diagnostic_evidence.json`](./diagnostic_evidence.json)。*
