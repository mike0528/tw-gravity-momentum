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

## 開發與交接（2026-12-26 接手新主線）

本專案已承接至 `/Users/mikechang/Vibe_coding/projects/tw-gravity-momentum` 作為正式主線（canonical repo）；原 `/Users/mikechang/AI_程式設計` 僅作唯讀參考。開發一律經 `Vibe_coding/ai-factory` 的五站流程（Lead → Owner 核准 SPEC → Executor 於任務 worktree 製作 → 獨立審查 → Owner 驗收 → Owner 核准合併）。

- 開發規則與紅線：[AGENTS.md](./AGENTS.md)
- 快速事實卡：[PROJECT_PROFILE.md](./PROJECT_PROFILE.md)｜進度記憶：[MEMORY.md](./MEMORY.md)｜決策：[DECISIONS.md](./DECISIONS.md)｜假設：[HYPOTHESES.md](./HYPOTHESES.md)
- 路線圖與文件：[docs/ROADMAP.md](./docs/ROADMAP.md)、[docs/VALIDATION.md](./docs/VALIDATION.md)、[docs/DATA_DICTIONARY.md](./docs/DATA_DICTIONARY.md)、[docs/reference/](./docs/reference/)
- 測試（專案 `.venv` 使用 Python 3.12）：`uv run --no-sync pytest -v`。首次在新環境使用請先 `uv sync --extra dev`。
