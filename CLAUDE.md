# CLAUDE.md — DELTA 閉環重規劃（AI2-THOR + ProcTHOR）交接文件

使用者以繁體中文溝通，回覆請用繁體中文；程式碼、指令、識別字維持原文。

## 專案目標

本 repo 複製自開源的 DELTA（boschresearch/DELTA），原版是**開環**的：LLM 產生 PDDL，接著拆解子目標，再用 Fast Downward 規劃。
這個分支加入**執行後狀態驗證與局部重規劃（closed-loop re-planning）**，並在 **AI2-THOR + ProcTHOR** 模擬器中執行：
子目標失敗時，用觀測到的狀態同步 PDDL `:init`，再分層回復，必要時由 LLM 重新拆解剩下的子目標。

- 分支：`claude/nice-turing-lyrgg7`（不開 PR，除非使用者要求）
- 設計規格：`docs/superpowers/specs/2026-12-14-closed-loop-replanning-ai2thor-design.md`
- 實作計畫（14 項任務，已全部完成）：`docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor.md`
- **驗收文件（現在照這份執行）**：`docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor-verification.md`

## 架構

處理流程：Stage 1–4 沿用 DELTA 的 prompt 鏈（產生 domain → 篩選物品 → 產生 problem → 拆解子目標），結果存入快取。
接著逐一執行子目標：規劃 → 在 AI2-THOR 執行 → 觀測 → `sync_init` 覆寫可觀測的謂詞 → 檢查子目標 → 失敗時進入回復。

**分層回復**（`closed_loop/recovery.py`）：
- **L1**：在下一個接近位置重試失敗的動作，不呼叫 LLM。上限 `max_retries=2`，**每個動作**分開計。
- **L2**：在同步後的狀態上用 Fast Downward 重新規劃。上限 `max_replans=2`，**每個子目標**分開計。
- **L3**：LLM 依 CAPE 風格重新拆解剩下的子目標。上限 `max_redecomp=3`，**每個 episode** 合計。

**失敗類型**（`verifier.py`）：
- `EXECUTION`：執行失敗。
- `INFEASIBLE`：規劃器 exit 2/3。
- `PDDL_ERROR`：規劃器 exit 4/5/6。
- `DOMAIN_MISMATCH`：domain 和模擬器對不上，依 DELTA 的算法算失敗，直接結束 episode。

**回饋模板**（`--feedback`）：
- `success`：`Task failed.`
- `implicit`：`I cannot {action} {objs}.`
- `explicit`：`I cannot {action} {objs}, because {cause}.`

**比較方法**：
- `open`：原版開環 DELTA。
- `cape`：忠實移植 CAPE（arXiv 2211.09935）當作基準。
- `closed`：本專案的閉環方法，另有 5 種消融設定。
- `scripts/run_closed_loop.sh` 跑 8 種設定 × 3 個 domain（dining、clean、laundry），共 24 份 `log.csv`。

**成功判定**：最後一次觀測要滿足 ground-truth goal（觀測不到的謂詞改用推定狀態判斷），而且必須 `finished`。

### 主要檔案

| 路徑 | 職責 |
|---|---|
| `delta_closed_loop.py` | 主程式（`--method/--domain/--houses/-m/--sim thor\|fake/--tiers/--feedback/...`） |
| `closed_loop/pddl_io.py` | PDDL 解析、grounding、套用動作、輸出 problem |
| `closed_loop/planning.py` | `FDPlanner`（pddlgym + Fast Downward）、`BFSPlanner`（給測試用） |
| `closed_loop/observer.py` | 由模擬器狀態推出謂詞；`sync_init` |
| `closed_loop/executor.py` | PDDL 動作轉成 AI2-THOR 動作 |
| `closed_loop/verifier.py` | 失敗分類 |
| `closed_loop/recovery.py` | 回復控制器（L1/L2/L3）、`run_closed_loop` |
| `closed_loop/baselines.py` | `run_open_loop`、`run_cape` |
| `closed_loop/episodes.py` | episode 產生、gt_problem |
| `closed_loop/delta_stages.py` | Stage 1–4 沿用與快取（依模型、溫度、範例房屋分開存） |
| `closed_loop/prompts.py`、`llm_client.py` | L3/CAPE 的 prompt；LLM 呼叫統計 |
| `closed_loop/api_llm.py` | API 模型用戶端（`-m google:<id>` 或 `-m openrouter:<id>`）。每分鐘限制（429）會等待重試；每日額度用完時拋出 `QuotaExhausted`（繼承 BaseException），讓整個實驗停止（exit 3），之後用 `--resume` 續跑 |
| `sim/thor_sim.py` | 真實 AI2-THOR（CloudRendering）；`sim/fake_sim.py` 是測試用的假模擬器 |
| `scripts/probe_procthor.py` | §A 探測；`scripts/delta_api.py` 用 API 模型跑原版 delta.py（B5） |
| `data/pddl/domain/thor_*_domain.pddl` | 參考 domain（給 VAL 和 gt 用） |
| `docker/Dockerfile` | GPU 映像（CUDA 12.1、Python 3.8、VAL、pddlgym_planners+FD、Vulkan） |

## 不可違反的限制

- **原版 DELTA 檔案不得修改**（驗收 B4）：`delta.py planner.py prompt.py llm/ data/pddl/domain/{dining,clean,laundry}_domain.pddl data/pddl/problem/`。
  用下面的指令檢查，必須沒有任何輸出：
  ```bash
  git diff --stat fd334fe -- delta.py planner.py prompt.py llm/ data/pddl/problem/
  ```
- 程式要相容 **Python 3.8**：檔案開頭加 `from __future__ import annotations`；除了 `sim/thor_sim.py`，不要在模組層級 import 重量級套件。
- episode 內的例外一律不得往外拋：基礎設施錯誤記進 `skipped.jsonl`；Stage 1–4 的 LLM 輸出錯誤算失敗，不算略過。
- **實驗一次只跑一個**：`FDPlanner` 共用 pddlgym 的目錄。
- commit 訊息和程式碼中不寫模型識別字。每次 commit 後推送到本分支。

## 目前進度（截至本文件）

- 14 項任務、最終審查和修正都已完成。容器內 `pytest -q`：150 passed、2 skipped（需要 pddlgym 和 openai 的測試）。
- 驗收 §B 的 B1、B2、B4、B6 已在容器內通過。B3、B5 和 §0、§A、§C、§D、§E 要在 GPU 機器上做。
- LLM 改用 **Google Gemini API 免費版**，預設 `google:<模型ID>`，建議 Gemini 3.5 Flash Lite（每天 500 次），金鑰放 `.env` 的 `GEMINI_API_KEY`。OpenRouter（`openrouter:z-ai/glm-5.3:free`）仍可用。模型寫在 `.env` 的 `MODEL=`，只能有一行。**兩者都還沒用真實金鑰測試過。**
- 已加入 `--resume`：每日額度用完時乾淨停止，同一指令重跑即從中斷處續跑。`run_closed_loop.sh` 一律帶 `--resume`，exit 3 時中止整個腳本。
- 不做多組 API key 輪替：Google 免費額度以專案計算，用多個專案疊加額度規避限制，可能違反 Google 的使用條款。
- 已加入 Docker 映像和驗收 §0 的前置步驟。**Dockerfile 還沒實際建置過**，因為開發容器沒有 Docker daemon。
- GPU 機器：RTX 4090，驅動 535，**和別人共用**。容器名稱 `delta-cl`（各機器可自訂），啟動時一定要加 `--gpus all`，並加上 `--cpus=4 --memory=16g --cpu-shares=512`。

## GPU 主機執行狀況（2026-12-15）

- 完整報告：`docs/superpowers/reports/2026-12-15-gpu-run-report.md`。§0、§A、§B（171 passed、0 skipped）、§C 都已在容器 `delta-cl` 內完成。
- §D 完整版在容器內以 `docker exec -d` 執行，額度用完（exit 3）時會自動等 1 小時再續跑；進度看 `result/verify/d_full.log`，完成時會寫入 `ALL_DONE`。**§D 執行期間不要改主工作目錄的程式碼**，因為後面才啟動的設定會載入新的程式。
- Sonnet 橋接後端在分支 `claude/sonnet-bridge`（worktree 在 `.worktrees/sonnet-bridge`），等 §D 跑完才執行。
- 主機上沒有 GitHub 憑證，`git push` 由使用者執行；commit 時用 `git -c user.name=Claude -c user.email=noreply@anthropic.com`。

- **2026-12-19：整理成公開版。** 兩個 LLM 的實驗紀錄收在 `results/`（說明見 `results/README.md`），分析腳本在 `scripts/analysis/`（`summarize.py` 重新產生主要表格），`claude/sonnet-bridge` 已合併。使用說明：`README.md`、`docs/closed_loop/MANUAL.md`（操作手冊）、`docs/closed_loop/ENVIRONMENT.md`（操作環境）。
- **2026-12-18：§D、§E 全部完成，結論欄已填。** Gemini 和 Sonnet 5.5 各跑一次完整 §D，D1–D13、E1–E4 都通過；研究發現見報告 §8-5，包括 L2 幾乎無效，以及 few-shot 範例只用了 dining 的詞彙。

## 接下來的步驟（GPU 主機，依驗收文件）

1. **§0 Docker**：
   - 確認 `~/.ai2thor ~/.prior ~/.cache/huggingface` 存在，擁有者不是 root。
   - `docker build -f docker/Dockerfile -t delta-cl .`
   - `docker run` 時記得加 `--gpus all`，完整指令見 0-4。
   - 進容器後執行 `export $(grep '^MODEL=' .env)`，再跑 0-5 的檢查 0.4–0.9。
2. **§A** 探測：`python scripts/probe_procthor.py --n-houses 50`，必過項目是 A1–A4。
   - A2、A4 沒過時，依文件的替換規則修改 domain 和 episode 產生器。
   - 要特別確認：`forceAction` 的 DirtyObject、PlaceObjectAtPoint、LaundryHamper 能否打開、叉子放在桌上的盤子裡時是否也算在桌上。
3. **B3**：`pytest -q`，必須 0 skipped。**B5**：用 `scripts/delta_api.py --api-model "$MODEL"` 跑原版 DELTA。
4. **§C** smoke 測試：3 個 domain × 3 種方法，加 `-m "$MODEL"`，每個 1 棟房屋。
5. **§D** 完整實驗：
   - 先試跑一輪：`MODEL="$MODEL" HOUSES=2 OUT=result/closed_loop_try bash scripts/run_closed_loop.sh`
   - 再跑完整版：`MODEL="$MODEL" bash scripts/run_closed_loop.sh`
   - 跑前先刪掉 304bf4c 之前產生的 `result/cache`。每份輸出都要檢查 `skipped.jsonl`。
   - 免費額度每天 500 次，§D 約要 2–3 天。腳本停在 exit 3 時，隔天用同一指令重跑即可；跑完的設定有 `DONE`，會被略過。
6. **§E** 人工抽查，最後填寫驗收文件的結論欄。

遇到錯誤時：先讀驗收文件裡對應的「常見問題／替換規則」，用 systematic debugging 找出根本原因。修正後跑 `pytest -q`，確認 B4 仍然沒有輸出，再 commit 並推送。

## 已知、延後處理的小問題（不影響 GPU 執行）

- `select_houses` 可能回傳比要求更少的房屋（會影響 D1）。
- 起始位置的 Teleport 沒有檢查是否成功。
- `_retry_place` 用到的 y 座標和位置要靠 GPU 探測驗證。
- 觀測器的容器分類目前是 GarbageCan 算「裡面」，DiningTable、LaundryHamper、Dresser 算「上面」（laundry 沒有 LaundryHamper 時改用 Dresser，因為 AI2-THOR 禁止 Cloth 放 Bed）。
- 型別階層被攤平（THOR domain 是扁平的，目前沒問題）；grounding 沒有逾時。
- `LLMTokens` 用 o200k_base 估算，只能當參考。
