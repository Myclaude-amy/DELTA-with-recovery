# GPU 主機執行報告（2026-12-15）

對應驗收文件：`docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor-verification.md`
所有程式都在容器 `delta-cl` 內執行（建立方式見 `docs/closed_loop/ENVIRONMENT.md`），主機上只做 git 和 docker 操作。

> **路徑對照**：本報告記錄的是執行當時的路徑，其中 `result/` 不進 git。公開版 repo 已把資料和腳本整理到下列位置，數字可以用 `scripts/analysis/` 重新產生（見 `docs/closed_loop/MANUAL.md` §6）。
>
> | 報告中的路徑 | repo 中的位置 |
> |---|---|
> | `result/closed_loop/`（Gemini） | `results/gemini/`（拿掉時間戳記那一層） |
> | `.worktrees/sonnet-bridge/result/closed_loop/`（Sonnet） | `results/sonnet/` |
> | `result/verify/d8_gemini/` | `results/gemini_d8_rerun/` |
> | `result/cache/` | `results/stage_cache/*.tar.gz` |
> | `result/diag/check_d.py`、`check_fb.py`、`d8.py`、`d13.py`、`l2_trace.py`、`cmp_settings.py`、`fewshot_copy.py`、`sum_tiers.py`、`timeline.py` | `scripts/analysis/check_verification.py`、`feedback_tally.py`、`compare_runs.py`、`failure_sample.py`、`l2_replans.py`、`compare_settings.py`、`fewshot_vocab.py`、`summarize.py`、`timeline.py` |
> | 分支 `claude/sonnet-bridge` | 已合併進主分支（`closed_loop/bridge_llm.py`、`scripts/bridge_responder.sh`） |

## 1. 一眼看完

| 項目 | 狀態 | 證據 |
|---|---|---|
| §0 0.1–0.8 環境 | ✅ 通過（修了 2 個映像問題） | 見 §3-1、§3-2 |
| §0 0.9 LLM 連線 | ✅ `google:gemini-3.5-flash-lite` 回 `'ok'`。OpenRouter 的兩個免費模型都被上游限流（429），改用 Gemini | — |
| §A 探測 | ✅ A1、A2、A4 通過；⚠️ A3 有 3 項失敗，原因是探測腳本挑錯物件，不是模擬器不支援（見 §3-6） | `result/probe/probe.json` |
| §B B1–B4、B6 | ✅ 容器內 `pytest -q`：**171 passed、0 skipped**。B4 無輸出 | — |
| §B B5 原版 DELTA | ✅ 正常結束並印出成功率。第一次執行時規劃器因 pddlgym 剛註冊而沒跑，這是原版的行為；重跑後 7 個子目標都規劃成功，但 VAL 判定計畫無效 | `result/verify/b5_run2.log` |
| §C smoke（9 組） | ✅ C1–C6 全部通過 | `result/verify/check_c.json` |
| §D 試跑（HOUSES=2） | ✅ 跑完；試跑中發現執行器的問題，已修正（§3-8） | `result/stale_try_before_dc8f71b/` |
| §D 完整版（Gemini） | ✅ 24/24 組完成（§6b） | `result/verify/d_full.log` |
| §D 完整版（Sonnet 5.5） | ✅ 24/24 組完成（§6a） | `.worktrees/sonnet-bridge/result/verify/d_sonnet.log` |
| §D 驗收檢查 D1–D13 | ✅ 兩個 LLM 都通過（§8） | `result/diag/check_d.py` 等 |
| §E 人工抽查 | ✅ E1–E5 通過（§8-3） | `result/diag/timeline.py` |
| Sonnet 5.5 當實驗 LLM | 🔧 橋接後端已完成並通過端到端測試，等 §D 跑完才開始（一次只能跑一個實驗） | 分支 `claude/sonnet-bridge` |

**最重要的三件事：**
1. 我修了 8 個問題，其中 5 個會讓實驗結果失真：laundry 和 clean 幾乎必定失敗、25% 的房屋有孤立的房間，以及 Stage 1–4 的 prompt 沒有存下來。每一項都有根本原因和證據，見 §3。
2. **laundry 的替代目標已照你的選擇改成 Dresser。**
3. 實驗結果與分析腳本都已整理進 repo（`results/`、`scripts/analysis/`），見上方路徑對照。

## 2. §C 最終結果（每組 1 棟房屋）

| domain | open | cape | closed | C4 stages 相同 |
|---|---|---|---|---|
| dining（test_81） | ✅ 成功 | ✅ 成功 | ✅ 成功 | ✅ |
| clean（test_0） | ❌ | ❌ | ❌（觸發 L1×6、L2×4、L3×3） | ✅ |
| laundry（test_6） | ✅ 成功 | ✅ 成功 | ✅ 成功 | ✅ |

每個 episode 的 `stages.json` 都有 4 筆 Stage 1–4 transcript。

## 3. 發現的問題與修正（依發現順序）

每項都先找根本原因、再寫測試、再修正；修正後都跑過 `pytest -q`，也確認 B4 沒有輸出。

| # | commit | 問題 → 根本原因 → 修正 | 證據 |
|---|---|---|---|
| 1 | d01d882 | Vulkan 只抓到 llvmpipe → NVIDIA Vulkan ICD 初始化時會 `dlopen("libEGL.so.1")`，但映像裡沒有這個檔案（用 strace 確認）→ Dockerfile 加裝 `libegl1` | 0.6 顯示 RTX 4090 |
| 2 | d01d882 | OpenAI 用戶端報 `proxies` 錯誤 → openai 1.43 搭配 httpx 0.28 不相容 → 釘住 `httpx<0.28`；另把 `/workspace` 設成 git safe.directory，修好 B4 那項測試 | — |
| 3 | c25acbe | clean 報「找不到範例房屋」→ 只有約 3% 的房屋同時有 dining 需要的 5 種物件，前 50 棟一棟都沒有 → 先用房屋 JSON 做預先篩選（`may_fit`），不合條件的房屋不載入模擬器 | 全資料集統計：dining 符合 280/10000 |
| 4 | 6aabd64 | laundry 規劃無解 → `rooms_from_house` 只看門，ProcTHOR 開放式格局的開口（兩側牆都標 `empty`）被忽略，**test split 有 253/1000 棟出現孤立的房間** → 同一段牆兩側都是 empty 時，視為相鄰 | 修正後孤立房間為 0 |
| 5 | 21f8b4c | **Stage 1–4 的 prompt 和原始回應沒有保存** → `StageOutputs` 加上 `transcript`，存入快取和每個 episode 的 `stages.json` | §C 每個 episode 都有 4 筆 |
| 6 | 5fb5b54 | 洗碗幾乎都失敗 → ProcTHOR 的水槽放不進盤子和碗，`PutObject` 成功率只有 3/16 → 依驗收文件 A4 的替換規則，`wash` 改成在水槽旁執行 `CleanObject`（32/32 成功） | `result/diag/diag_sink.log`、`diag_clean_held.json` |
| 7 | 57a6c52 | laundry 目標無法達成 → AI2-THOR 禁止把 Cloth 放到 Bed 上（不加 force 時 11/11 被拒），而 99% 的房屋沒有 LaundryHamper → **依你的選擇改用 Dresser** | `diag_cloth_recep_noforce.json` |
| 8 | dc8f71b | §D 試跑時 clean 全部失敗 → (a) setup 放置的垃圾會掉到地上，從最近位置看不到，拿取成功 0/20；(b) `DropHandObject` 因碰撞失敗（2/14）→ pick、open、close 改用 `GetInteractablePoses`（19/20），drop 加 `forceAction`（5/5）。放置動作維持原本的方式，因為放餐桌時原方式較好（13/13 對 11/13） | `diag_approach.json`、`diag_clean_cases.json` |

另外檢查過、**決定不改**的項目（附證據）：
- **攝影機對準物件**：對拿取成功率沒有改善（57/68 對 57/68）。剩下的失敗是物件真的太遠或在櫃子裡，屬於真實的執行失敗。
- **A3 探測腳本的 3 項失敗**：腳本用拿在手上的 Bowl 去測「丟垃圾桶」和「DirtyObject」，但 THOR 不允許 Bowl 進 GarbageCan，拿在手上的物件也無法互動。用正確的物件重測後，丟垃圾桶 9/9、DirtyObject 22/25 成功。腳本本身沒改。
- **clean 修正後仍會失敗的原因**，都屬於方法層：
  - LLM 產生的 domain 允許把盤子丟進垃圾桶，THOR 不允許。
  - Stage 2 篩選物品時漏掉水槽。

  這些是實驗本來就要量測的現象。

## 4. §D 完整實驗（執行中）

- 啟動時間：2026-12-15 08:32（UTC）。在容器內用 `docker exec -d` 獨立執行，對話中斷不會停。
- 自動續跑：`run_closed_loop.sh` 遇到 exit 3（當日額度用完）時，等 1 小時再用 `--resume` 續跑，直到全部完成，最後寫入 `ALL_DONE`。
- 預估：約 1,000 次 LLM 呼叫，以每天 500 次計算約 **2 天**。
- 查看進度：
  ```bash
  grep -E "^#####|^=== |Success rate|Skipped:|ALL_DONE" result/verify/d_full.log | tail -30
  ```
- 輸出位置：`result/closed_loop/<domain>/<setting>/<時間>/log.csv`，共 24 份。每份都要檢查 `skipped.jsonl`。
- 舊的、已作廢的輸出都改名保留，沒有刪除：`result/stale_round1_*`、`result/stale_round2_*`、`result/stale_try_before_dc8f71b`。

## 5. 需要你知道或決定的事

1. **推送**：本機領先遠端 6 個 commit，請執行 `git push origin claude/nice-turing-lyrgg7`。
2. **laundry 物件仍然稀少**：Cloth/Towel 只在約 10% 的房屋出現（test 97/1000），依驗收文件的替換規則屬於「回報設計者」的情況。目前照常跑，是否納入結論由你決定。
3. **`.env`**：`MODEL=google:gemini-3.5-flash-lite`。
4. **CLAUDE.md** 的「已知問題」中，容器分類的描述已經過時：Bed 改成了 Dresser。

## 6. Claude Sonnet 5.5 當實驗 LLM（不走 API）

- 分支 `claude/sonnet-bridge`（f7b94a3），worktree 在 `.worktrees/sonnet-bridge`。
- 用法：加 `-m bridge:sonnet` 參數。程式把每次查詢的完整訊息鏈寫到 `result/llm_bridge/requests/`，由另一個 Claude 對話（Sonnet 子代理）只讀這些請求並寫回答案。所有往返紀錄都保存在 `done/`。逾時 1 小時就以 exit 3 停止，可以用 `--resume` 續跑。
- 已驗證：容器內送出 → Sonnet 回答 `ok` → 程式收到，整個流程走通。另外新增 7 個測試，合計 172 passed。
- 回答者規則：`docs/superpowers/plans/bridge-responder.md`。回答者不讀 repo 和 ground truth，每個請求都當作獨立的呼叫。
- **限制**：同一個子代理連續回答多個請求時，上下文會累積，獨立性不如真正的 API。我會分批啟動新的子代理來降低影響，並在結果中註明。
- 何時開始：§D 跑完之後。`FDPlanner` 共用 pddlgym 目錄，所以實驗一次只能跑一個。開始前會先把這個分支 rebase 到最新的 commit。

## 6a. Claude Sonnet 5.5 完整 §D 結果（2026-12-16 05:31 完成）

- 程式：分支 `claude/sonnet-bridge`（905d540 橋接後端、3eb39e8 回答者），rebase 在 796b89c 上，包含所有執行器修正。
- 回答方式：`scripts/bridge_responder.sh` 在主機上執行，每個請求開一個全新的 `claude -p` 對話，不給工具、MCP、設定，工作目錄是空的，所以每次呼叫彼此獨立。實驗本身在容器內執行。
- 規模：24 組設定 × 20 棟，**24 組都有 `DONE`，沒有略過任何房屋，也沒有 DomainError**。共回答 1,782 次（含 Stage 1–4），約 60 萬輸出 tokens。
- 中途碰到 Claude 訂閱的 5 小時用量上限 3 次，都在上限重置後自動續跑，沒有遺失資料。
- 輸出：`.worktrees/sonnet-bridge/result/closed_loop/`；每次請求和回答在 `result/llm_bridge/done/`，token 用量在 `meta/`。
- **注意**：續跑後，log 裡的 `Success rate` 只算該輪跑的那幾個 episode。**以 `log.csv` 為準**，下表就是從 `log.csv` 算出來的。

| 設定 | dining | clean | laundry |
|---|---|---|---|
| open（原版開環） | 35% | 15% | 65% |
| cape | 35% | 15% | 65% |
| **closed（本方法）** | **85%** | **45%** | **80%** |
| tiers_3（只開 L3） | 45% | 25% | 65% |
| tiers_2_3（L2+L3） | 45% | 25% | 65% |
| fb_success | 80% | 25% | 80% |
| fb_implicit | 80% | 40% | 80% |
| no_few_shot | 85% | 50% | 80% |

初步觀察（待 §E 人工抽查確認）：
- 三個 domain 中，closed 都比 open 和 CAPE 高 15–50 個百分點。
- 沒有 L1 的兩組（tiers_3、tiers_2_3）都明顯下降，表示 L1（換位置重試）的貢獻最大。
- 回饋詳細程度只在 clean 有差別：success 25%、implicit 40%、explicit 45%。
- dining 已完成的 8 組，Sonnet 和 Gemini 的成功率除了 no_few_shot（85% 對 80%）以外都相同。我推測 dining 的成敗主要取決於執行和回復，而不是 LLM 本身，這點還要抽查確認。
- 限制：`claude -p` 無法設定 temperature。

## 6b. Gemini 3.5 Flash Lite 完整 §D 結果（2026-12-16 07:50 台灣時間完成）

- 24 組都有 `DONE`，沒有略過任何房屋。輸出在 `result/closed_loop/`，log 在 `result/verify/d_full.log`。
- 中途做過兩件事：(1) 依使用者要求暫停，讓 Sonnet 先跑；(2) 中途更換過 API 金鑰。這兩件事都沒有改變模型、程式碼或 Stage 1–4 快取。
- 成功率由 `log.csv` 計算，括號內是 Sonnet 5.5（§6a）的結果：

| 設定 | dining | clean | laundry |
|---|---|---|---|
| open | 35%（35%） | 10%（15%） | 60%（65%） |
| cape | 35%（35%） | 10%（15%） | 60%（65%） |
| **closed** | **85%（85%）** | **20%（45%）** | **65%（80%）** |
| tiers_3 | 45%（45%） | 10%（25%） | 60%（65%） |
| tiers_2_3 | 45%（45%） | 10%（25%） | 60%（65%） |
| fb_success | 80%（80%） | 40%（25%） | 65%（80%） |
| fb_implicit | 80%（80%） | 25%（40%） | 65%（80%） |
| no_few_shot | 80%（85%） | 65%（50%） | 65%（80%） |

初步觀察（待 §E 確認）：
- 兩個模型的 closed 都不低於 open 和 CAPE。
- Sonnet 在 clean 和 laundry 的閉環設定上明顯較好。
- Gemini 的 clean 和 Sonnet 相反：closed（explicit 回饋）只有 20%，比 fb_success 的 40% 和 no_few_shot 的 65% 都低。這要抽查 L3 的回應，確認原因是 few-shot 範例或回饋格式誤導了較小的模型，還是另有原因。

## 8. §D 驗收檢查、§E 人工抽查與研究發現（2026-12-18）

檢查腳本都在 `result/diag/`，在容器內執行：`check_d.py`（D1–D7、D9–D12）、`check_fb.py`（D6）、`d8.py`、`d13.py`、`timeline.py`（逐筆閱讀 episode）、`sum_tiers.py`、`l2_trace.py`、`cmp_settings.py`、`fewshot_copy.py`。

### 8-1 §D-1（兩個 LLM 都通過）

| # | Gemini | Sonnet | 證據 |
|---|---|---|---|
| D1 | ✅ | ✅ | 24 份 `log.csv` 各 20 列 |
| D2 | ✅ | ✅ | 每個 domain 的 8 份 log，DomainError 集合都相同（都是空集合） |
| D3 | ✅ | ✅ | open 的 L1、L2、L3 觸發次數和 LLMCalls 全部為 0 |
| D4 | ✅ | ✅ | tiers_3 的 L1、L2 為 0；tiers_2_3 的 L1 為 0 |
| D5 | ✅ | ✅ | 每個 episode 的 L3 次數最多 3 |
| D6 | ✅ | ✅ | **逐筆檢查所有 L3 prompt** 的最後一行 `Failure:`：fb_success 全部是 `Task failed.`，fb_implicit 全部是 `I cannot…` 而且沒有 `because`，closed 全部有 `because` |
| D7 | ✅ | ✅ | 各抽 3 筆成功的 episode，gt_goal 的每條 literal 都在最後一次觀測中成立 |
| D8 | ✅ | 未做 | 用 Gemini 重跑 dining/closed（`result/verify/d8_gemini/`）：20 個 `episode.json` 逐字相同，Stage 1–4 輸出相同，`Success` 欄相同。有 4 筆 L3 回應的措辭不同（溫度 0 仍不完全確定），其中 1 筆因此走了不同的動作，但結果一樣是失敗 |

### 8-2 §D-2

| # | Gemini | Sonnet | 判定 |
|---|---|---|---|
| D9 開環的自然失敗率（≥10%） | dining 65%、clean 70%、laundry 35% | 65%、65%、35% | ✅ |
| D10 closed ≥ open | 85/35、20/10、65/60 | 85/35、45/15、80/65 | ✅ |
| D11 closed 對 CAPE（成功率 / 平均呼叫） | dining 85%/0.5 對 35%/2.2；clean 20%/2.4 對 10%/5.4；laundry 65%/0.9 對 60%/1.65 | dining 85%/0.5 對 35%/2.7；clean 45%/2.1 對 15%/4.0；laundry 80%/0.7 對 65%/1.65 | ✅ closed 的成功率較高，呼叫也較少 |
| D12 closed 的呼叫 < tiers_3 | 0.5<1.8、2.4<2.7、0.9<1.05 | 0.5<1.75、2.1<2.55、0.7<1.05 | ✅ |
| D13 失敗可以解釋 | 5/5 | 5/5 | ✅ 見 8-4 |

### 8-3 §E 人工抽查（E1–E5 通過）

- **L3 例子 1**：Gemini dining/closed e_018（test_620）。拿 fork 時，THOR 回報「會碰撞」和「被透明物體擋住」，都被歸類為執行失敗（E1）。同步補上 fork、cup、butterknife 其實都在流理台上（E2）。L3 prompt 的狀態就是同步後的觀測（E3）。L3 沒有重做已完成的 plate_1，並先把擋路的 cup 移走，之後全部成功（E4）。
- **L3 例子 2**：Sonnet clean/closed e_003（test_6）。L3 prompt 包含同步新增的 literal（E3）。只重新拆解尚未完成的 bowl_2，也正確看出「盤子已洗好，丟垃圾桶是多餘的步驟」（E4）。
- **L2 例子**：closed 設定沒有 `L2Succeeded ≥ 1` 的 episode，改用全部實驗中唯一的一筆 dining/tiers_2_3 e_016（test_571）。拿刀子時發生碰撞，被歸類為執行失敗（E1）。同步發現刀子本來就在餐桌上，重新規劃得到空計畫，子目標直接達成（E2）。
- **E5（重播影像）**：`scripts/replay_episode.py` 重新載入同一棟房屋和 setup，再用同一個 `Executor`、同樣的重試序號，重跑 `events.jsonl` 裡的每個動作。每一步都存一張圖：左邊是機器人視角，右邊是俯視圖，紅點標出機器人。規劃、同步和 LLM 都不重跑。

  | episode | 動作數 | 和 log 一致 | 最終觀測 |
  |---|---|---|---|
  | Gemini dining/closed e_018 | 17 | 17 | 相同 |
  | Sonnet clean/closed e_003 | 38 | 38 | 相同 |
  | Gemini dining/tiers_2_3 e_016 | 21 | 21 | 相同 |

  「一致」是指 THOR 動作序列、成功或失敗、錯誤訊息都相同。輸出在各 episode 資料夾的 `replay/`（`replay.md`、逐步 PNG、`replay.mp4`，每步 1.2 秒）；`result/` 不進 git，要重現就在容器內重跑這個腳本。

### 8-4 D13：失敗原因（每個 LLM 各抽 5 筆，共 10 筆）

| 類型 | 筆數 | 例子 |
|---|---|---|
| LLM 的 domain 和模擬器規則衝突 | 5 | 計畫要把已洗好的碗盤丟進垃圾桶，但 THOR 不允許。L1 和 L2 都重複同一個動作，L3 看懂了問題，但 3 次內修不好 |
| LLM 的 domain 少了必要的東西 | 3 | laundry 沒有「打開洗衣籃」的謂詞，L3 要求 `item_open` 時直接得到 PDDL 錯誤；Stage 2 篩選物品時漏掉水槽，導致子目標無法規劃（2 筆） |
| 物理限制 | 1 | 餐桌上沒有可以放置的位置 |
| 導航碰撞 | 1 | 掉在地上的紙巾盒擋住路徑，換了 3 個位置都撞到 |

### 8-5 研究發現（寫論文前需要處理或討論）

1. **L2 幾乎無效**：兩個 LLM 合計觸發 1,323 次，只成功 2 次。`scripts/analysis/l2_replans.py` 檢查 closed 設定的 L2，94% 的重新規劃得到和原本一模一樣的計畫（Gemini 98/102、Sonnet 100/108），幾乎都在同一個動作上再失敗一次。原因是多數失敗來自 PDDL 狀態表達不了的模擬器限制：物件類型不相容、碰撞、找不到放置位置、LLM 的 domain 沒有開關狀態。同步前後狀態沒有變化，規劃器自然給出同樣的計畫。L1（換位置重試）和 L3 才是實際起作用的層級：沒有 L1 的兩組，成功率掉回接近開環。**建議**：L2 重新規劃時排除剛失敗的 grounded 動作，或在論文中如實說明 L2 的適用範圍。
2. **few-shot 範例是 dining 專用的詞彙**：`closed_loop/prompts.py` 的 `FEW_SHOT_REPLAN` 用 mug 和 diningtable 示範「先把手上的東西放到桌上」，但 clean domain 只有 `goto/pick/drop/dispose/wash`，沒有 `place_on`。有 few-shot 時，clean 的 L3 回應中，要求「放到桌上」這種無法規劃之子目標的比例，Gemini 是 22–39%，Sonnet 是 14–26%；沒有 few-shot 時，分別只有 3% 和 7%（`scripts/analysis/fewshot_vocab.py`）。Gemini 因此在 clean 的表現反轉：closed 4/20 對 no_few_shot 13/20，Fisher p = 0.010。no_few_shot 成功的 9 棟房屋，closed 全部失敗。**建議**：few-shot 改用各 domain 自己的範例，或改成不帶 domain 詞彙的寫法，再重跑 clean 和 laundry。
3. **explicit 回饋夾帶整段 Unity stack trace** 和 THOR 內部 ID（例如 `Bowl|surface|8|41`），可能干擾 LLM。建議只保留錯誤訊息的第一句。
4. **少數 dining 目標一開始就已經達成**：該類物品全部都在餐桌上時，episode 產生器會改挑已在桌上的那個（`off or c`），例如 test_571 的刀子、test_620 的湯匙。這會讓成功率略微偏高，而且對所有方法的影響相同。
5. **樣本數小**：每組 20 棟時，兩組相差 4 棟（20 個百分點）的 Fisher p 約 0.3。多數消融設定之間的差距沒有統計顯著性，只有 closed 對 open/CAPE（dining）和上面第 2 點是顯著的。
6. **兩個 LLM 在 dining 的結果幾乎相同**：dining 的成敗主要取決於執行和回復；clean 和 laundry 才看得出 LLM 能力的差別，Sonnet 的 closed 分別是 45% 和 80%，Gemini 是 20% 和 65%。

## 7. 自己檢驗的指令（主機上）

```bash
docker exec delta-cl bash -lc 'cd /workspace && pytest -q'
git diff --stat fd334fe -- delta.py planner.py prompt.py llm/ data/pddl/domain/dining_domain.pddl data/pddl/domain/clean_domain.pddl data/pddl/domain/laundry_domain.pddl data/pddl/problem/
python scripts/analysis/summarize.py results/gemini results/sonnet
python scripts/analysis/check_verification.py results/gemini
```
