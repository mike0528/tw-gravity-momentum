# TW-Gravity-Momentum (`tw-gravity-momentum`)

台灣股市雙層耦合趨勢預判與選股建議系統：以**經濟學與公司經營基本面引力**定錨長線公允價值，結合**淺碟動能移轉場（美股傳導、匯率熱錢、三大法人與散戶融資/當沖、國家隊護盤與跨產業動能移轉）**及**市場體制動態調權**，並整合無前視偏誤回測與即時推演印證帳本。

👉 **第一次使用請先閱讀完整白話教學**：[新手上手與完整使用指南 (USER_GUIDE.md)](./USER_GUIDE.md)

## 快速開始

```bash
uv sync --extra dev
uv run twgm-sync       # 同步台股、美股與總經資料至 data/tw_gm.sqlite
uv run twgm-run        # 執行最新交易日推演並寫入即時印證帳本
uv run twgm-ui         # 啟動 Streamlit 互動儀表板
```
