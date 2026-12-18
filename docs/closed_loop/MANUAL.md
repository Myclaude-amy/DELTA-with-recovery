# 操作手冊：DELTA 閉環重規劃（AI2-THOR + ProcTHOR）

先依 [操作環境](ENVIRONMENT.md) 建好容器。除了 §4 的橋接回答者以外，本文件的指令都在容器內的 `/workspace`（repo 根目錄）執行。

## 1. 方法概要

原版 DELTA 是**開環**的：LLM 依序產生 PDDL domain（Stage 1）、篩選場景圖物品（Stage 2）、產生 PDDL problem（Stage 3）、把目標拆成子目標（Stage 4），再交給 Fast Downward 逐一規劃，計畫執行時不再回頭檢查。

本 repo 新增的**閉環**方法（`--method closed`）在 AI2-THOR 中實際執行每個動作，並在執行後檢查：

1. 對每個子目標：規劃，然後執行計畫中的每個動作。
2. 每次失敗後觀測模擬器狀態，用 `sync_init` 把可觀測的謂詞（位置、拿在手上、開關、髒污等）覆寫進 PDDL `:init`。
3. 子目標沒達成時，依序嘗試三層回復：

| 層級 | 做法 | 是否呼叫 LLM | 上限（預設） |
|---|---|---|---|
| L1 | 換下一個接近位置，重試失敗的動作 | 否 | 每個動作 2 次（`--max-retries`） |
| L2 | 在同步後的狀態上重新呼叫 Fast Downward | 否 | 每個子目標 2 次（`--max-replans`） |
| L3 | 把觀測狀態、已完成和尚未完成的子目標、失敗回饋交給 LLM，重新拆解剩下的子目標（CAPE 風格） | 是 | 每個 episode 3 次（`--max-redecomp`） |

失敗分成四類（`closed_loop/verifier.py`）：

| 類型 | 條件 |
|---|---|
| `execution` | AI2-THOR 動作失敗 |
| `infeasible` | 規劃器 exit 2/3 |
| `pddl_error` | 規劃器 exit 4/5/6 |
| `domain_mismatch` | LLM 的 domain 無法對應到模擬器動作；照原版 DELTA 算失敗，直接結束 episode |

給 L3 的回饋句有三種寫法（`--feedback`）：

| 寫法 | 句子 |
|---|---|
| `success` | `Task failed.` |
| `implicit` | `I cannot {action} {objs}.` |
| `explicit`（預設） | `I cannot {action} {objs}, because {cause}.` |

**成功判定**：最後一次觀測的狀態滿足 ground-truth goal（觀測不到的謂詞改用推定狀態），而且所有子目標都執行完。

**比較方法**：

- `--method open`：原版開環 DELTA，在模擬器中執行，失敗就停。
- `--method cape`：移植 CAPE（Raman et al., arXiv 2211.09935）當作基準。動作失敗時，請 LLM 產生修正動作。

## 2. 執行單一設定

```bash
export $(grep '^MODEL=' .env)        # 例如 MODEL=google:gemini-3.5-flash-lite
python delta_closed_loop.py --method closed --domain dining -m "$MODEL" \
    --houses 20 --seed 0 --out result/closed_loop/dining/closed
```

| 參數 | 預設 | 說明 |
|---|---|---|
| `--method` | `closed` | `closed`、`open`、`cape` |
| `--domain` | `dining` | `dining`（擺餐桌）、`clean`（丟垃圾、洗碗盤）、`laundry`（收衣服） |
| `--houses` | 20 | 使用 ProcTHOR `test` split 中，依序最先符合 domain 需求的 N 棟房屋 |
| `--episodes-per-house` | 1 | 每棟房屋的 episode 數 |
| `--seed` | 0 | episode 產生的亂數種子；每個 episode 的種子記錄在 `episode.json` |
| `--example-house` | 0 | Stage 1–4 範例房屋在 `train` split 的起始索引 |
| `--tiers` | `1,2,3` | 啟用哪些回復層級，例如 `3` 或 `2,3` |
| `--feedback` | `explicit` | `success`、`implicit`、`explicit` |
| `--no-few-shot` | 關 | L3 prompt 不放 few-shot 範例 |
| `--max-retries / --max-replans / --max-redecomp` | 2 / 2 / 3 | 各層上限 |
| `--max-time` | 60 | 規劃器時間上限（秒） |
| `-m` | `gpt-4o` | LLM，見 §4 |
| `-t` | 0.0 | temperature |
| `--sim` | `thor` | `thor`（AI2-THOR），或 `fake`（測試用的假模擬器，要搭配 `--fake-llm-responses`） |
| `--cache-dir` | `result/cache` | Stage 1–4 快取的根目錄 |
| `--out` | `result/closed_loop` | 輸出目錄；每次執行會在底下建立一個時間戳記子目錄 |
| `--resume` | 關 | 從 `--out` 底下最新一次未完成的執行續跑 |

不需要 GPU 和 LLM 的快速測試：

```bash
python delta_closed_loop.py --sim fake --domain dining --houses 1 \
    --fake-llm-responses tests/fixtures/fake_llm_dining.json -m gpt-4o --out /tmp/fake_smoke
```

## 3. 執行完整實驗（8 種設定 × 3 個 domain）

```bash
MODEL="$MODEL" bash scripts/run_closed_loop.sh
```

可用環境變數覆寫：`HOUSES`（20）、`EPISODES`（1）、`SEED`（0）、`OUT`（`result/closed_loop`）、`CACHE`（`result/cache`）。腳本對每個 domain 依序執行：

| 設定名稱 | 參數 | 用途 |
|---|---|---|
| `open` | `--method open` | 原版開環 DELTA |
| `cape` | `--method cape` | CAPE 基準 |
| `closed` | `--method closed` | 本方法，L1+L2+L3、explicit 回饋、有 few-shot |
| `tiers_3` | `--tiers 3` | 消融：只用 L3 |
| `tiers_2_3` | `--tiers 2,3` | 消融：拿掉 L1 |
| `fb_success` | `--feedback success` | 消融：只告訴 LLM「失敗了」 |
| `fb_implicit` | `--feedback implicit` | 消融：只說哪個動作失敗，不說原因 |
| `no_few_shot` | `--no-few-shot` | 消融：L3 prompt 不放範例 |

- 所有設定共用同一份 Stage 1–4 快取，所以比較時只有執行和回復不同。
- 腳本一律帶 `--resume`。API 每日額度用完時，程式會印出 `STOPPED`，並以 exit code 3 結束；額度恢復後重跑同一個指令，就會略過已完成的設定（有 `DONE` 檔），並從中斷的 episode 繼續。
- `FDPlanner` 共用 pddlgym 的工作目錄，所以**一次只能跑一個實驗**。
- 一個 LLM 跑完整實驗約需 1,800 次 LLM 呼叫（含 Stage 1–4）。

**沿用本研究的 Stage 1–4 輸出**：`results/stage_cache/` 有兩組快取，解開後就不需要再呼叫 LLM 產生 domain、problem 和子目標（L3 和 CAPE 仍會呼叫 LLM）：

```bash
mkdir -p result/cache
tar -xzf results/stage_cache/gemini.tar.gz -C result/cache   # 供 -m google:gemini-3.5-flash-lite 使用
tar -xzf results/stage_cache/sonnet.tar.gz -C result/cache   # 供 -m bridge:sonnet 使用
```

快取依模型名稱、temperature 和範例房屋分開存（`result/cache/<模型>_t0.0_ex0/`），換模型時不會誤用。

## 4. LLM 後端

**API**：在 `.env` 設定金鑰（見環境文件 §4），然後使用 `-m google:<模型 ID>` 或 `-m openrouter:<模型 ID>`。每分鐘的限制（HTTP 429）會自動等待重試；每日額度用完時乾淨停止（exit 3）。

**檔案橋接（`-m bridge:<名稱>`）**：程式不直接呼叫 API，而是把每次查詢寫成 `result/llm_bridge/requests/<id>.json`，等回覆出現在 `responses/<id>.json`。本研究用它讓 Claude Code 的 `claude -p` 回答，不需要 API 金鑰。用法：

```bash
# 終端 1（主機，需要已登入的 claude CLI 和 jq）
BRIDGE_MODEL=<Claude 模型 ID> bash scripts/bridge_responder.sh result/llm_bridge
# 終端 2（容器內）
MODEL=bridge:sonnet bash scripts/run_closed_loop.sh
```

- 每個請求都會開一個全新的 `claude -p` 對話：不給工具、不連 MCP、不載入設定，工作目錄是空的。所以每次呼叫彼此獨立，就像一次 API 呼叫。
- token 用量存在 `result/llm_bridge/meta/`。
- 這個方式**無法設定 temperature**。
- 單一回覆最多等 1 小時（`LLM_BRIDGE_TIMEOUT`），逾時就以 exit 3 停止。
- 詳細規則見 `docs/superpowers/plans/bridge-responder.md`。

## 5. 輸出格式

每次執行的目錄 `<out>/<時間戳記>/`：

| 檔案 | 內容 |
|---|---|
| `config.json` | 這次執行的全部參數 |
| `log.csv` | 每個 episode 一列（欄位見下表），**分析一律以這份為準** |
| `skipped.jsonl` | 因基礎設施錯誤（模擬器當掉等）而略過的 episode；正常應為空或不存在 |
| `DONE` | 全部 episode 完成後才會寫入 |
| `e_XXX/episode.json` | 房屋、種子、初始擺放（`setup`）、自然語言目標、ground-truth goal |
| `e_XXX/events.jsonl` | 逐步事件，見下表 |
| `e_XXX/stages.json` | Stage 1–4 的 LLM 輸出 |
| `e_XXX/result.json` | 這個 episode 的統計 |
| `e_XXX/scene_graph.json`、`gt_problem.pddl`、`val.plan` | 給 LLM 的場景圖、ground-truth problem、VAL 驗證用的計畫 |

`log.csv` 欄位：

| 欄位 | 意義 |
|---|---|
| `Success` | 成功（定義見 §1） |
| `DomainError` | LLM 的 domain 無法對應到模擬器 |
| `VALValid` | 執行過的動作序列能通過 VAL 驗證 |
| `SubgoalsTotal / SubgoalsCompleted` | 子目標總數 / 完成數 |
| `FailExecution / FailInfeasible / FailPDDL` | 各類失敗次數 |
| `L{1,2,3}Triggered / L{1,2,3}Succeeded` | 各層回復的觸發與成功次數 |
| `LLMCalls / LLMTokens / LLMSeconds` | 回復階段（L3 或 CAPE）的 LLM 呼叫次數、估計 token（o200k_base，僅供參考）、耗時 |
| `PlanSeconds` | 規劃器總耗時 |
| `ActionsExecuted / AllActionsSucceeded` | 執行的動作數；是否所有動作都一次成功 |

`events.jsonl` 的事件：

| `event` | 內容 |
|---|---|
| `plan` | 子目標、規劃器 exit code、計畫 |
| `action` | PDDL 動作、實際送出的 AI2-THOR 動作、是否成功、錯誤訊息 |
| `failure` | 失敗類型、**第一個**會處理的層級（L1 與 L2 都記為 1） |
| `sync` | 同步時新增或移除的 literal、保留的謂詞、補宣告的物件 |
| `llm_prompt` / `llm_response` | L3 或 CAPE 的 prompt（`content` 是 system，`prompt` 是 user；最後一個 `Failure:` 行才是實際回饋，前面的是 few-shot 範例）與回應 |
| `correction_rejected` | CAPE 的修正動作不合法 |
| `final_observation` | 結束時觀測到的完整狀態 |

## 6. 重新產生論文中的數字

`results/` 存有本研究兩次完整實驗的所有 `log.csv` 和 `events.jsonl`（說明見 [`results/README.md`](../../results/README.md)）。下列腳本只用 Python 標準函式庫，任何機器都能執行：

| 指令 | 產生的內容 |
|---|---|
| `python scripts/analysis/summarize.py results/gemini results/sonnet --out results/summary.md` | 成功率、LLM 呼叫數、各層回復次數、開環自然失敗率、Fisher 檢定（主要表格） |
| `python scripts/analysis/check_verification.py results/gemini` | 驗收項目 D1–D7、D9–D12，§E 候選，以及 D13 的抽樣（種子 0） |
| `python scripts/analysis/l2_replans.py results/gemini` | L2 重新規劃得到相同計畫的比例 |
| `python scripts/analysis/fewshot_vocab.py results/gemini` | clean domain 的 L3 回應照抄 few-shot 詞彙（要求放到桌上）的比例 |
| `python scripts/analysis/compare_settings.py results/gemini clean closed no_few_shot` | 兩個設定逐棟比較，並做 Fisher 檢定 |
| `python scripts/analysis/compare_runs.py results/gemini/dining/closed results/gemini_d8_rerun/dining/closed` | 同一設定重跑兩次的差異（驗收 D8） |
| `python scripts/analysis/failure_sample.py results/gemini 0 5` | 隨機抽 5 筆失敗 episode，並列出判斷失敗原因所需的資訊 |
| `python scripts/analysis/feedback_tally.py results/gemini` | 每個設定實際送出的回饋句類型（驗收 D6） |
| `python scripts/analysis/timeline.py results/gemini/dining/closed/e_018` | 單一 episode 的可讀時間軸 |

把 `results/gemini` 換成 `results/sonnet`，就得到另一個 LLM 的結果。這些腳本也能直接讀取新跑出的 `result/closed_loop`，會自動使用每個設定最新的時間戳記目錄。

## 7. 重播 episode（影像）

```bash
python scripts/replay_episode.py results/gemini/dining/closed/e_018 --out /tmp/replay_e018
```

- 腳本會載入同一棟房屋和初始擺放，再用同一個執行器、同樣的重試序號，重跑 `events.jsonl` 裡的每個動作。規劃、同步和 LLM 都不重跑。
- 輸出：
  - 每一步一張 PNG：左邊是機器人視角，右邊是俯視圖，紅點標出機器人。
  - `replay.mp4`：每一步停 1.2 秒，可用 `--seconds-per-step` 調整；編碼為 MPEG-4，建議用 VLC 播放。
  - `replay.md`：逐個動作比對重播和 log 的結果，以及最終狀態。
- 需要 GPU。
- 本研究的三段重播在 `results/replays/`。

## 8. 測試

```bash
pytest -q
```

測試用假模擬器和預錄的 LLM 回應，不需要 GPU 或金鑰。需要 pddlgym 和 openai 的測試只在容器內執行，其他環境會自動略過。

## 9. 可重現性說明

- **固定的部分**：
  - 房屋：依序取 `test` split 中符合 domain 的前 20 棟。
  - episode：`--seed 0`，每個 episode 的種子記在 `episode.json`。
  - temperature：0.0（橋接後端除外）。
  - 規劃器時間上限：60 秒。
  - Stage 1–4：所有設定共用同一份快取，`results/stage_cache/` 可以直接沿用。
- **不固定的部分**：
  - LLM 的回應在 temperature 0 下仍可能不同。驗收 D8 把 Gemini 的 dining/closed 重跑一次：成功與否的欄位完全相同，但 20 個 episode 中有 4 個的 L3 回應文字不同，其中 1 個因此執行了不同的動作。
  - 因此，**從 `results/` 重新產生表格可以得到完全相同的數字**；**重跑實驗則會得到相近、但不保證完全相同的結果**。
- **已知限制**（詳見 `docs/superpowers/reports/2026-12-15-gpu-run-report.md` §8-5）：
  - L2 在本實驗中幾乎無效。
  - L3 的 few-shot 範例使用 dining 的詞彙。
  - explicit 回饋夾帶 Unity stack trace。
  - 少數 dining 目標一開始就已達成。
  - 每格只有 20 個 episode。

## 10. 疑難排解

| 狀況 | 處理 |
|---|---|
| 腳本以 exit 3 結束 | API 額度用完，或橋接回覆逾時。等額度恢復，或啟動回答者後，重跑同一個指令 |
| `skipped.jsonl` 有內容 | 看 `reason` 和 `traceback`。多半是模擬器當掉，重跑時加 `--resume` 會略過已記錄的 episode |
| AI2-THOR 只看到 `llvmpipe` | 容器沒有拿到 GPU，重建容器時加上 `--gpus all` |
| 容器被停掉（exit 137） | 記憶體不足或被外部停止。`docker start delta-cl` 後，用 `--resume` 續跑 |
| 主機上刪不掉輸出檔 | 檔案是容器以 root 寫入的。在容器內刪除，或在主機用 `sudo chown`。不要用 `-u` 以一般使用者跑實驗，規劃器會因為無法寫入 pddlgym 目錄而失敗 |
| 規劃器 exit 6、所有子目標都規劃失敗 | 確認容器內是以 root 執行 |
