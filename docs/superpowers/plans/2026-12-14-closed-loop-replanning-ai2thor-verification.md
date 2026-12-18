# 驗收文件：DELTA 閉環重規劃（AI2-THOR + ProcTHOR）

對應計畫：`docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor.md`
對應設計：`docs/superpowers/specs/2026-12-14-closed-loop-replanning-ai2thor-design.md`

**用途**：實作完成後，由你依序執行本文件的檢查，逐項打勾。每一項都寫明「怎麼跑」與「看到什麼才算通過」。全部 **必過** 項目通過，才算成功交付；**合理性** 項目是研究結果的健全度檢查，沒過不一定是 bug，但要能解釋。

執行地點標示：
- 〔任一機器〕：容器或你的 GPU 機器都可以，不需要 GPU、LLM 金鑰。
- 〔GPU〕：在 GPU 機器的 **Docker 容器內**執行（需 AI2-THOR、pddlgym、VAL、LLM 金鑰）。先完成 §0 建好並進入容器；之後 §A–§E 所有指令都在容器內的 `/workspace`（即 repo 根目錄）下執行。

---

## §0 Docker 前置步驟（〔GPU 機器主機端〕，只需做一次）

容器內容：Ubuntu 22.04 + CUDA 12.1 runtime、Python 3.8（Miniconda）、`requirements.txt` + `requirements-closed-loop.txt`、pddlgym_planners（含已編譯的 Fast Downward）、VAL（`Validate`）、AI2-THOR CloudRendering 需要的 Vulkan。設定檔為 `docker/Dockerfile`；repo 根目錄另有 `.dockerignore`，建置時會排除 `result/`、`.env`、`.git/`。

> 此 Dockerfile 在無 GPU、無 Docker daemon 的開發容器中撰寫，**尚未實際建置過**。0-3 或 0-5 失敗時，請把完整錯誤訊息貼回來。

### 0-1 主機需求

```bash
nvidia-smi
```

```bash
docker --version
```

```bash
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| 0.1 | NVIDIA 驅動 | `nvidia-smi` 正常，驅動版本 ≥ 525（CUDA 12.1 映像的需求） | 必過 |
| 0.2 | 容器可用 GPU | 第三個指令在容器內印出與主機相同的 GPU。若報 `could not select device driver`，需先安裝 NVIDIA Container Toolkit 並重啟 docker | 必過 |

### 0-2 取得程式碼與金鑰

```bash
git clone -b claude/nice-turing-lyrgg7 https://github.com/Myclaude-amy/DELTA-with-recovery.git
```

```bash
cd DELTA-with-recovery
```

在 repo 根目錄建立 `.env`。`.env` 已列在 `.gitignore`，也不會被打包進映像，容器是透過掛載讀取它。

LLM 擇一使用，之後所有指令都用 `-m "$MODEL"`。兩個步驟都在**主機**上做。

**使用 Google Gemini（本文件預設）：** 到 Google AI Studio 建立 API key，模型 ID 以 AI Studio 顯示的字串為準（例如 `gemini-3.5-flash-lite`）。

```
GEMINI_API_KEY="YOUR_GEMINI_KEY"
```

```bash
echo 'MODEL=google:<AI Studio 上的模型 ID>' >> .env
```

**使用 OpenRouter：**

```
OPENROUTER_API_KEY="YOUR_OPENROUTER_KEY"
```

```bash
echo 'MODEL=openrouter:z-ai/glm-5.3:free' >> .env
```

`.env` 裡只能有一行 `MODEL=`；要換模型時，請修改那一行，不要再追加。

進容器後先執行下面這行，讓 `$MODEL` 生效。**每開一個新的容器 shell（`docker start -ai`、`docker exec`）都要重新執行**，否則 `$MODEL` 是空的：

```bash
export $(grep '^MODEL=' .env)
```

改用 Azure GPT 時，`.env` 放 `AZURE_API_KEY`、`AZURE_ENDPOINT`（格式同 README），並設定 `MODEL=gpt-4o`。

### 0-3 建置映像（在 repo 根目錄）

```bash
docker build -f docker/Dockerfile -t delta-cl .
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| 0.3 | 建置成功 | 最後出現 `naming to docker.io/library/delta-cl`；過程中 Fast Downward 編譯完成（約 10–20 分鐘） | 必過 |

### 0-4 啟動容器

先建立快取資料夾，讓 AI2-THOR 執行檔（約 1 GB）、ProcTHOR 房屋資料集與 Hugging Face 模型只下載一次：

```bash
mkdir -p ~/.ai2thor ~/.prior ~/.cache/huggingface
```

```bash
docker run -it --name delta-cl --gpus all --shm-size=8g \
  --cpus=4 --memory=16g --cpu-shares=512 \
  -v "$PWD":/workspace \
  -v ~/.ai2thor:/root/.ai2thor \
  -v ~/.prior:/root/.prior \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  delta-cl bash
```

- `--cpus=4 --memory=16g --cpu-shares=512` 是在 GPU 與他人共用時，限制本容器最多用 4 顆 CPU、16 GB 記憶體，CPU 搶不過時讓出給別人；機器獨用時可以拿掉。本實驗的 GPU 用量只有 AI2-THOR 的 300×300 渲染（約 1–2 GB 顯存），LLM 走 OpenRouter API，不佔 GPU。
- repo 以掛載方式放進容器，所以 `result/`、`tests/fixtures/` 等輸出會直接寫回主機的 repo。
- 離開容器後要再進去：

```bash
docker start -ai delta-cl
```

- §D 要跑很久，建議在主機用 `tmux` 開一個工作階段再執行上面的指令，ssh 中斷也不會停。或者另開一個終端進同一個容器：

```bash
docker exec -it delta-cl bash
```

- 若要用 Llama 模型，第一次進容器時執行下面這行；token 會存在掛載的 `~/.cache/huggingface`：

```bash
huggingface-cli login --token YOUR_HF_TOKEN
```

### 0-5 容器內環境檢查（以下在容器內執行）

```bash
python --version
```

```bash
which Validate
```

```bash
vulkaninfo --summary 2>/dev/null | grep -i deviceName
```

```bash
python -c "import ai2thor, prior, pddlgym, pddlgym_planners, torch; from pddlgym_planners.fd import FD; FD(); print('ok', torch.cuda.is_available())"
```

```bash
python -c "from ai2thor.controller import Controller; from ai2thor.platform import CloudRendering; c=Controller(scene='FloorPlan1', platform=CloudRendering); print(c.last_event.metadata['lastActionSuccess']); c.stop()"
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| 0.4 | Python 版本 | `Python 3.8.x` | 必過 |
| 0.5 | VAL | `which Validate` 印出 `/usr/local/bin/Validate` | 必過 |
| 0.6 | Vulkan 看得到 GPU | `deviceName` 是你的 NVIDIA GPU（不是 `llvmpipe`） | 必過 |
| 0.7 | 套件與規劃器 | 印出 `ok True` | 必過 |
| 0.8 | AI2-THOR 可啟動 | 第一次會下載執行檔，之後印出 `True` | 必過 |

LLM API 連線測試（會實際送出一次請求，消耗 1 次額度）：

```bash
python -c "import os; from dotenv import load_dotenv; load_dotenv(); from closed_loop.api_llm import ApiLLM; print(os.environ['MODEL']); m=ApiLLM(os.environ['MODEL']); print(m.query('You are terse.', 'Reply with the single word: ok'))"
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| 0.9 | LLM API 可用 | 印出含 `ok` 的回應。若報 `GEMINI_API_KEY is not set` 或 `OPENROUTER_API_KEY is not set`，表示 `.env` 沒寫好；若報 400、401 或 403，表示金鑰錯誤；若報 404，表示模型 ID 錯誤 | 必過 |

**常見問題：**
- 0.6 只看到 `llvmpipe`：先在容器內執行 `nvidia-smi`，若失敗表示啟動時少了 `--gpus all`，需刪掉容器重建。若 `nvidia-smi` 正常，執行 `ls /usr/lib/x86_64-linux-gnu/libGLX_nvidia.so.0 /etc/vulkan/icd.d/ /usr/share/vulkan/icd.d/`：NVIDIA Container Toolkit 應掛入 `libGLX_nvidia.so.0` 與 `nvidia_icd.json`。若找不到，在 `docker run` 加上 `-e NVIDIA_DRIVER_CAPABILITIES=all`；仍找不到則升級主機的 NVIDIA Container Toolkit。若兩者都在，但 `VK_LOADER_DEBUG=error vulkaninfo --summary` 報 `Could not get 'vkCreateInstance' via 'vk_icdGetInstanceProcAddr' for ICD libGLX_nvidia.so.0`，表示缺 `libEGL.so.1`（NVIDIA Vulkan ICD 初始化時會載入它）：確認 Dockerfile 有安裝 `libegl1`，或在容器內執行 `apt-get update && apt-get install -y libegl1`。
- 0.8 卡住或報 `vulkan` 錯誤：與 0.6 同一個原因，先解決 0.6。
- 0.1 驅動低於 525：把 Dockerfile 第一行換成 `nvidia/cuda:11.8.0-cudnn8-runtime-ubuntu22.04`，再重做 0-3。

---

## §A 探測 ProcTHOR（實作第一步，〔GPU〕）

```bash
python scripts/probe_procthor.py --n-houses 50
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| A1 | 腳本正常結束 | exit 0；產生 `result/probe/probe.json`、`tests/fixtures/procthor_house_sample.json`、`tests/fixtures/procthor_metadata_sample.json` | 必過 |
| A2 | 物件類型存在 | `probe.json` 的 `object_types` 中，以下類型出現在 ≥10 棟房屋：`Plate, Fork, Spoon, Cup, DiningTable, GarbageCan, SinkBasin, Faucet, Mug, Bowl` | 必過 |
| A3 | 行為測試 | `checks` 內 `PickupObject`、`PutObject_DiningTable`、`PutObject_GarbageCan`、`OpenObject`、`CloseObject`、`DirtyObject` 皆 `ok: true` | 必過 |
| A4 | 清洗方式 | `Faucet_cleans` 或 `CleanObject` 至少一個 `ok: true` | 必過 |

**A2／A4 未過時的替換規則**（改 Task 4 domain 與 Task 12 產生器，並在 commit 訊息註明）：
- `ButterKnife` 不存在 → 用 `Knife`；`Candle` 不存在 → dining 目標去掉浪漫物品（設計已允許）。
- `TissueBox`／`Newspaper` 都太少 → 垃圾候選改為 probe 結果中出現最多的兩種小型 pickupable 物件。
- `LaundryHamper` 太少 → 洗衣目標改 `Bed`（設計已允許）；`Cloth`／`Towel` 皆太少 → 回報給設計者，laundry domain 暫停。
- `Faucet_cleans` 失敗但 `CleanObject` 成功 → 執行器 `wash` 改用 `CleanObject`。

---

## §B 程式正確性（〔任一機器〕）

```bash
pytest -q
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| B1 | 全部單元／整合測試 | 輸出最後一行為 `N passed` 或 `N passed, M skipped`，**0 failed、0 error**。容器內 skipped 只應來自需要 `pddlgym`／`varname` 的測試；GPU 環境應 0 skipped | 必過 |
| B2 | 測試涵蓋關鍵行為 | 以下測試名稱都出現在 `pytest -v` 輸出且為 PASSED：`test_l1_retry_fixes_transient_pick_failure`、`test_l2_replans_after_closed_cabinet`、`test_l3_redecompose_on_infeasible_subgoal`、`test_l3_unparseable_response_counts_as_attempt`、`test_only_tier3_ablation`、`test_caps_exhausted_fails`、`test_domain_mismatch_short_circuits`、`test_cape_inserts_corrective_action`、`test_open_loop_stops_at_first_failure`、`test_failure_text_templates`、`test_held_item_follows_agent`、`test_unknown_object_returns_failure`、`test_fake_smoke_run` | 必過 |
| B3 | GPU 環境也全過 | 在 GPU 機器的 Python 3.8 環境跑 `pytest -q`：0 failed、0 skipped（含 `test_fd_planner_matches_bfs`） | 必過 |

```bash
git diff --stat fd334fe -- delta.py planner.py prompt.py llm/ data/pddl/domain/dining_domain.pddl data/pddl/domain/clean_domain.pddl data/pddl/domain/laundry_domain.pddl data/pddl/problem/
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| B4 | 原版 DELTA 未被修改 | 上面指令**無任何輸出** | 必過 |
| B5 | 原版 DELTA 仍可跑 | 〔GPU〕見下方指令；正常結束並印出 `Success rate with decomposition` | 必過 |

B5 指令：原版 `delta.py` 未經修改，只接受固定的模型名稱，所以要透過包裝腳本執行。`-m gpt-4o` 只是為了通過它的參數檢查，結果資料夾會以 gpt-4o 命名，實際使用的是 `--api-model` 指定的模型：

```bash
python scripts/delta_api.py --api-model "$MODEL" -d dining -s parole --domain-example laundry --scene-example kemblesville -e 1 -m gpt-4o
```

改用 Azure 時則直接執行：`python delta.py -d dining -s parole --domain-example laundry --scene-example kemblesville -e 1`。

```bash
python delta_closed_loop.py --sim fake --method closed --domain dining --houses 1 --fake-llm-responses tests/fixtures/fake_llm_dining.json --out /tmp/cl_smoke
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| B6 | 假模擬器煙霧測試 | exit 0；印出 `Success rate: 100.00%`；`/tmp/cl_smoke/<時間>/log.csv` 存在 | 必過 |

---

## §C 單一 episode 煙霧測試（〔GPU〕）

每個 domain、每種方法各跑 1 棟房屋：

```bash
for d in dining clean laundry; do for m in open cape closed; do
  python delta_closed_loop.py -m "$MODEL" --method $m --domain $d --houses 1 --out result/smoke
done; done
```

| # | 檢查 | 通過條件 | 類型 |
|---|---|---|---|
| C1 | 九次執行都不崩潰 | 每次 exit 0；沒有 Python traceback（失敗的 episode 應寫成 `Success=False`，不是例外） | 必過 |
| C2 | 輸出檔案齊全 | 每次的 `e_000/` 內有 `scene_graph.json`、`stages.json`、`episode.json`、`events.jsonl`、`result.json` | 必過 |
| C3 | CSV 欄位正確 | `log.csv` 表頭逐字為：`Episode,House,Domain,Method,Tiers,Feedback,FewShot,LLM,Success,DomainError,VALValid,SubgoalsTotal,SubgoalsCompleted,FailExecution,FailInfeasible,FailPDDL,L1Triggered,L1Succeeded,L2Triggered,L2Succeeded,L3Triggered,L3Succeeded,LLMCalls,LLMTokens,LLMSeconds,PlanSeconds,ActionsExecuted,AllActionsSucceeded` | 必過 |
| C4 | 快取生效 | 同一 domain 的 `open`／`cape`／`closed` 三次執行，`stages.json` 內容完全相同（`diff` 無輸出）；第二、三次的 `LLMCalls` 不含 Stage 1–4（開環應為 0） | 必過 |
| C5 | 場景圖格式 | `scene_graph.json` 的房間名符合 `<roomtype>_<n>`、物件名符合 `<objecttype>_<n>`，且每個房間的 `neighbor` 互相對稱 | 必過 |
| C6 | 確實在模擬器中執行 | `events.jsonl` 至少有一筆 `"event": "action"`，且記錄了 AI2-THOR 動作名稱（如 `PickupObject`） | 必過 |

---

## §D 完整實驗（〔GPU〕）

```bash
MODEL="$MODEL" bash scripts/run_closed_loop.sh
```

建議先用 `HOUSES=2` 試跑一輪，確認速率限制下的耗時，再跑完整的 20 棟：

```bash
MODEL="$MODEL" HOUSES=2 OUT=result/closed_loop_try bash scripts/run_closed_loop.sh
```

**免費 API 的額度：**
- **每分鐘額度用完（HTTP 429）：** 程式會自動等待後重試。第一次等 30 秒，之後每次加倍，單次最多 5 分鐘；累計等滿 1 小時才放棄，該 episode 記進 `skipped.jsonl`。
- **每日額度用完：** 程式會乾淨地停止並印出 `STOPPED`，腳本以 exit code 3 結束。當下那個 episode 不會被記錄，也不算失敗或略過。
- **隔天續跑：** 用**完全相同的指令**再跑一次。腳本每個設定都帶 `--resume`：
  - 跑完的設定（輸出資料夾有 `DONE` 檔）直接略過。
  - 沒跑完的設定從中斷處繼續，已記錄的 episode 不重跑。
  - Stage 1–4 走快取，不會重新呼叫 LLM。
- **Google 免費版的估計：** Gemini Flash Lite 每天 500 次，§D 約需 650–1500 次，大概要 2–3 天。

產生 8 種設定 × 3 個 domain = 24 份 `log.csv`。

### D-1 必過（實作正確性）

| # | 檢查 | 通過條件 |
|---|---|---|
| D1 | 全部跑完 | 24 份 `log.csv` 都存在，每份列數 = 房屋數 × 每屋 episode 數（預設 20） |
| D2 | domain 錯誤率一致 | 同一 domain 內，24 份中屬於該 domain 的 8 份，`DomainError=True` 的 episode **集合完全相同**（因為共用快取的 LLM 輸出） |
| D3 | 開環不做回復 | `open` 的所有列：`L1Triggered = L2Triggered = L3Triggered = 0`、`LLMCalls = 0` |
| D4 | 消融設定生效 | `--tiers 3`：`L1Triggered = L2Triggered = 0`；`--tiers 2,3`：`L1Triggered = 0` |
| D5 | 上限生效 | 所有 `closed` 列：每個 episode `L3Triggered ≤ 3` |
| D6 | 回饋模板生效 | 隨機抽 `--feedback success` 的一筆 L3 提示（`events.jsonl` 中 `"event": "llm_prompt"`），包含 `Task failed.` 且不含 `because`；`implicit` 的包含 `I cannot` 且不含 `because`；`explicit` 的包含 `because` |
| D7 | 成功判定以 ground truth 為準 | 抽 3 筆 `Success=True` 的 episode，用 `episode.json` 的 `gt_goal` 對照 `events.jsonl` 最後一筆 `"event": "final_observation"`，每條 literal 都成立 |
| D8 | 可重現 | 同設定、同 `--seed` 再跑一次 `closed` dining：`episode.json` 逐字相同、`log.csv` 的 `Success` 欄完全相同（LLM 溫度 0 且使用快取）。註：Stage 1–4 走快取，必定相同；但 L3／CAPE 的呼叫不走快取。部分 OpenRouter 模型即使溫度 0 也不完全確定，所以 `Success` 若有少數不同，請在 `events.jsonl` 確認差異只來自 LLM 回應 |

### D-2 合理性（研究結果健全度）

| # | 檢查 | 期望 | 若不符 |
|---|---|---|---|
| D9 | 自然失敗確實發生 | `open` 中 `AllActionsSucceeded=False` 的比例 ≥ 10% | 失敗太少則閉環效果無從顯現；檢查執行器是否誤用 `forceAction` 或貼身傳送 |
| D10 | 閉環優於開環 | 每個 domain：`closed` 基準設定的成功率 ≥ `open` 成功率 | 逐筆比對兩者差異的 episode，看回復哪一層失效 |
| D11 | 閉環對 CAPE | 各 domain 回報 `closed` 與 `cape` 的成功率與 `LLMCalls` 平均；預期 `closed` 成功率不低於 `cape` | 若 CAPE 較好，屬研究發現，需在論文中討論 |
| D12 | 分層省 LLM 呼叫 | `closed` 基準的平均 `LLMCalls` < `--tiers 3` 的平均 | 若沒有，檢查 L1／L2 是否真的在修復（`L1Succeeded`、`L2Succeeded`） |
| D13 | 非 domain 錯誤的失敗可解釋 | 在 `DomainError=False` 且 `Success=False` 的 `closed` episode 中隨機抽 5 筆，閱讀 `events.jsonl`，能指出失敗原因（上限用完、LLM 重拆仍不可行等） | 找不到原因即可能是 bug |

---

## §E 人工抽查（〔GPU〕，約 30 分鐘）

挑 `closed` 基準設定中，`L2Succeeded ≥ 1` 與 `L3Succeeded ≥ 1` 的 episode 各一筆，閱讀其 `events.jsonl`：

- [x] E1 失敗動作的 AI2-THOR 錯誤訊息與歸類一致（例如「not visible」歸為執行失敗）。
- [x] E2 同步事件（`"event": "sync"`）的 `removed`／`added` 合理反映真實狀態變化（例如物件其實在櫃子裡）。
- [x] E3 L3 提示中的「目前狀態」是同步後的觀測狀態，不是 LLM 原本的 init。
- [x] E4 L3 回傳的新子目標只涵蓋「尚未完成」的部分，沒有重做已完成的子目標。
- [x] E5 （選做）用 `--sim thor` 加上 AI2-THOR 的影像輸出，重播其中一筆，目視確認機器人的動作序列與 `events.jsonl` 一致。
  做法：`python scripts/replay_episode.py <episode 資料夾>`，輸出在 `<episode 資料夾>/replay/`（`replay.md`、逐步 PNG、`replay.mp4` 影片）。三筆抽查 episode 的 76 個動作全部與 log 一致，最終觀測也完全相同。

---

## 結論欄（由你填寫）

> 2026-12-18 由 Claude 依實際執行結果填寫，請使用者確認。證據與完整數字見 `docs/superpowers/reports/2026-12-15-gpu-run-report.md` §8。
> §D 和 §E 用兩個 LLM 各跑了一次完整實驗：Gemini 3.5 Flash Lite（`result/closed_loop/`）和 Claude Sonnet 5.5（`.worktrees/sonnet-bridge/result/closed_loop/`）。

| 區段 | 必過項目 | 結果 |
|---|---|---|
| §0 | 0.1–0.9 | ☑ 通過（修了映像缺少的 `libegl1`，並釘住 `httpx<0.28`） |
| §A | A1–A4 | ☑ 通過（替換規則已套用：wash 改為在水槽旁執行 `CleanObject`；laundry 在沒有 LaundryHamper 時以 Dresser 為目標，因為 AI2-THOR 禁止把 Cloth 放到 Bed 上。A3 探測腳本有 3 項失敗，原因是腳本挑錯物件，用正確物件重測後通過） |
| §B | B1–B6 | ☑ 通過（容器內 171 passed、0 skipped；B4 無輸出） |
| §C | C1–C6 | ☑ 通過（9 組設定） |
| §D-1 | D1–D8 | ☑ 通過（兩個 LLM 的 D1–D7 都通過；D8 用 Gemini 重跑 dining/closed，`episode.json` 和 `Success` 欄完全相同，差異只在 4 筆 L3 回應的措辭） |
| §D-2 | D9–D13 | 說明：D9–D13 在兩個 LLM 上都符合期望。D9：開環的自然失敗率 35–70%。D10、D11：closed 在 3 個 domain 都不低於 open 和 CAPE，平均 LLM 呼叫也比 CAPE 少。D12：closed 的平均 LLM 呼叫比 tiers_3 少。D13：抽查的 10 筆失敗都能指出原因。研究上要注意三點：(1) L2 幾乎從不成功（兩個 LLM 合計觸發 1,323 次，只成功 2 次），因為多數失敗的原因不在 PDDL 狀態裡，重新規劃只會得到同一個計畫；(2) L3 的 few-shot 範例用的是 dining 詞彙，在 clean 會誘導 LLM 產生無法規劃的「放到桌上」子目標，這也是 Gemini clean/closed 只有 20%、no_few_shot 卻有 65% 的原因（p = 0.01）；(3) 每組只有 20 棟，多數設定之間的差距沒有統計顯著性 |
| §E | E1–E4 | ☑ 通過（Gemini 和 Sonnet 各抽一筆 L3 成功的 episode。closed 設定沒有 `L2Succeeded ≥ 1` 的 episode，所以 L2 改用唯一的一筆 dining/tiers_2_3 test_571。E5 也已重播：三筆共 76 個動作都和 log 一致） |
