# 實驗結果資料

本資料夾收錄本研究兩次完整實驗的原始紀錄。論文和報告中的每個數字，都可以從這裡用 `scripts/analysis/` 重新算出來（見 [操作手冊 §6](../docs/closed_loop/MANUAL.md#6-重新產生論文中的數字)）。

| 路徑 | 內容 |
|---|---|
| `gemini/` | LLM 為 Gemini 3.5 Flash Lite（`-m google:gemini-3.5-flash-lite`，temperature 0），8 種設定 × 3 個 domain × 20 個 episode |
| `sonnet/` | LLM 為 Claude Sonnet 5.5，透過檔案橋接（`-m bridge:sonnet`，無法設定 temperature），設定相同 |
| `gemini_d8_rerun/` | 驗收 D8：把 Gemini 的 dining/closed 原封不動重跑一次，用來檢查可重現性 |
| `stage_cache/` | 兩個 LLM 的 Stage 1–4 快取（`tar.gz`），解開到 `result/cache/` 就能沿用，見手冊 §3 |
| `replays/` | 驗收 E5：三個 episode 在 AI2-THOR 中的重播影片（`replay.mp4`）和逐步比對（`replay.md`） |
| `summary.md` | `scripts/analysis/summarize.py` 產生的主要表格 |

## 目錄結構

```
<llm>/<domain>/<setting>/
    config.json        這次執行的參數
    log.csv            每個 episode 一列（欄位說明見手冊 §5）
    e_000/ … e_019/
        episode.json   房屋、種子、初始擺放、目標、ground-truth goal
        events.jsonl   逐步事件：規劃、動作、失敗、同步、L3 prompt 與回應、最終觀測
        result.json    episode 統計
        val.plan       VAL 驗證用的動作序列
```

- `domain`：`dining`、`clean`、`laundry`。
- `setting`：`open`、`cape`、`closed`、`tiers_3`、`tiers_2_3`、`fb_success`、`fb_implicit`、`no_few_shot`（意義見手冊 §3）。
- 為了控制 repo 大小，每個 episode 的 `stages.json`（Stage 1–4 輸出）改成收在 `stage_cache/`，內容相同。`scene_graph.json` 和 `gt_problem.pddl` 沒有收錄，它們可以從房屋和 `episode.json` 決定性地重建。D8 比較需要的 `stages.json` 有保留在 `gemini/dining/closed/` 和 `gemini_d8_rerun/`。
- 兩次實驗都沒有被略過的 episode（沒有 `skipped.jsonl`）。

## 主要結果（成功率 %，每格 20 個 episode）

| setting | Gemini dining | Gemini clean | Gemini laundry | Sonnet dining | Sonnet clean | Sonnet laundry |
|---|---|---|---|---|---|---|
| open（原版 DELTA） | 35 | 10 | 60 | 35 | 15 | 65 |
| cape | 35 | 10 | 60 | 35 | 15 | 65 |
| **closed（本方法）** | **85** | **20** | **65** | **85** | **45** | **80** |
| tiers_3 | 45 | 10 | 60 | 45 | 25 | 65 |
| tiers_2_3 | 45 | 10 | 60 | 45 | 25 | 65 |
| fb_success | 80 | 40 | 65 | 80 | 25 | 80 |
| fb_implicit | 80 | 25 | 65 | 80 | 40 | 80 |
| no_few_shot | 80 | 65 | 65 | 85 | 50 | 80 |

完整的表格（LLM 呼叫數、各層回復次數、Fisher 檢定）見 `summary.md`。結果的解讀與限制見 `docs/superpowers/reports/2026-12-15-gpu-run-report.md` §6–§8。
