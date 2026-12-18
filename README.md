# DELTA-with-recovery：在 AI2-THOR / ProcTHOR 上為 DELTA 加入閉環重規劃

本 repo 從 [DELTA](https://github.com/boschresearch/DELTA)（ICRA 2025）fork 而來，原版說明保留在本文件後半。
DELTA 用 LLM 產生 PDDL domain 和 problem，再把長期任務拆成子目標，交給 Fast Downward 規劃。它是**開環**的：計畫一旦執行失敗，任務就失敗。

本 repo 新增的方法在 **AI2-THOR + ProcTHOR-10K** 中實際執行計畫，並做**執行後狀態驗證與分層回復**：

1. 每個動作執行後觀測模擬器，把可觀測的謂詞同步回 PDDL `:init`。
2. 子目標失敗時依序嘗試三層回復：
   - **L1**：換接近位置重試，不呼叫 LLM。
   - **L2**：在同步後的狀態上重新規劃，不呼叫 LLM。
   - **L3**：把觀測狀態和失敗回饋交給 LLM，重新拆解剩下的子目標。
3. 和原版開環 DELTA、CAPE（arXiv 2211.09935）比較，另做 5 種消融：拿掉 L1、只用 L3、三種回饋寫法、有無 few-shot。

## 主要結果

3 個 domain（dining、clean、laundry），每格 20 個 ProcTHOR test 房屋，成功率（%）：

| 方法 | Gemini 3.5 Flash Lite | Claude Sonnet 5.5 |
|---|---|---|
| 原版 DELTA（開環） | 35 / 10 / 60 | 35 / 15 / 65 |
| CAPE | 35 / 10 / 60 | 35 / 15 / 65 |
| **閉環（本方法）** | **85 / 20 / 65** | **85 / 45 / 80** |

- 閉環方法的成功率在所有 domain 都不低於開環和 CAPE，LLM 呼叫次數也比 CAPE 少。dining 的差距在統計上顯著（Fisher p = 0.003）。
- 實際起作用的是 L1 和 L3。L2 在兩次實驗中合計觸發 1,323 次，只成功 2 次：失敗多半來自 PDDL 表達不了的模擬器限制，所以重新規劃 94% 會得到相同的計畫。
- L3 的 few-shot 範例使用 dining 的詞彙。在 clean domain，這會讓 LLM 要求無法規劃的子目標：Gemini 拿掉範例後，成功率由 4/20 升到 13/20（p = 0.010）。

完整表格見 [`results/summary.md`](results/summary.md)，討論與限制見 [`docs/superpowers/reports/2026-12-15-gpu-run-report.md`](docs/superpowers/reports/2026-12-15-gpu-run-report.md) §6–§8。

## 文件

| 文件 | 內容 |
|---|---|
| [操作環境](docs/closed_loop/ENVIRONMENT.md) | 硬體、軟體版本、Docker 建置與啟動、LLM 金鑰設定 |
| [操作手冊](docs/closed_loop/MANUAL.md) | 方法細節、參數、執行完整實驗、輸出格式、重新產生論文數字、重播影片、可重現性 |
| [實驗結果](results/README.md) | 兩次完整實驗的原始紀錄（`log.csv`、`events.jsonl`）與資料夾結構 |
| [設計規格](docs/superpowers/specs/2026-12-14-closed-loop-replanning-ai2thor-design.md)、[實作計畫](docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor.md)、[驗收文件](docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor-verification.md) | 開發過程的設計、計畫與驗收紀錄 |

## 快速開始

**只重新產生論文表格**：任何有 Python 3.8 以上的機器都可以，不需要 GPU 或 LLM：

```bash
python scripts/analysis/summarize.py results/gemini results/sonnet
```

**重新跑實驗**：需要 NVIDIA GPU 與 Docker，詳見操作環境和操作手冊。

```bash
docker build -f docker/Dockerfile -t delta-cl .
docker run -it --name delta-cl --gpus all --shm-size=8g -v "$PWD":/workspace \
  -v ~/.ai2thor:/root/.ai2thor -v ~/.prior:/root/.prior delta-cl bash
# 以下在容器內
pytest -q                                   # 單元測試
cp .env.example .env                        # 填入 GEMINI_API_KEY
export $(grep '^MODEL=' .env)
MODEL="$MODEL" bash scripts/run_closed_loop.sh   # 8 種設定 × 3 個 domain
python scripts/analysis/summarize.py result/closed_loop
```

固定的設定：房屋取 ProcTHOR-10K `test` split 中，依序最先符合 domain 需求的 20 棟；`--seed 0`；temperature 0。LLM 的回應仍可能不同，詳見操作手冊 §9。

## 新增的程式

| 路徑 | 職責 |
|---|---|
| `delta_closed_loop.py` | 主程式（`--method closed/open/cape`、`--domain`、`--tiers`、`--feedback`、`--no-few-shot`、`--resume` 等） |
| `closed_loop/` | PDDL 解析與 grounding、Fast Downward 介面、觀測與同步、執行器、失敗分類、L1/L2/L3 回復、CAPE 基準、episode 產生、Stage 1–4 快取、API 與檔案橋接 LLM 用戶端 |
| `sim/` | AI2-THOR 模擬器介面（`thor_sim.py`）與測試用的假模擬器 |
| `data/pddl/domain/thor_*_domain.pddl` | 三個 domain 的參考 PDDL（ground truth 與 VAL 用） |
| `scripts/run_closed_loop.sh` | 完整實驗 |
| `scripts/analysis/` | 由 `results/` 重新產生所有數字的分析腳本 |
| `scripts/replay_episode.py` | 在 AI2-THOR 中重播 episode，輸出影像與影片 |
| `scripts/bridge_responder.sh` | 讓 Claude Code 回答檔案橋接請求 |
| `docker/Dockerfile` | GPU 執行環境 |
| `tests/` | 單元測試（用 `pytest` 執行） |

原版 DELTA 的程式（`delta.py`、`planner.py`、`prompt.py`、`llm/`、原有的 domain 與 problem 檔）沒有修改。

## AI 使用說明

本 repo 的程式、測試、實驗執行與文件，是在 Claude Code（Anthropic）的協助下完成。開發過程的設計規格、實作計畫、驗收文件和執行報告都放在 `docs/superpowers/`，`CLAUDE.md` 是給 AI 助理的交接文件。

---

以下是原版 DELTA 的 README。

# DELTA: Decomposed Efficient Long-Term Robot Task Planning using Large Language Models

This repository is the python implementation for the paper [DELTA: Decomposed Efficient Long-Term Robot Task Planning using Large Language Models](https://arxiv.org/abs/2404.03275), which is accepted at IEEE International Conference on Robotics & Automation (ICRA) 2025.

DELTA uses pre-trained LLMs (GPT and Llama families) to automatically:

- Generate a PDDL domain file given a natural language description of the domain knowledge
- Prune the 3D Scene Graph (3DSG) by only keeping the task-relevant items
- Generate a PDDL problem file given a natural language description of the task goal and a 3DSG representing the environment
- Decompose the long-term task goal into a sequence of sub-goals, such that an automated task planner can solve the corresponding sub-problems more efficiently

The code is implemented in Python 3.8.17.

Project webpage: https://delta-llm.github.io/

<img src="data/images/delta_sys_overview.png" alt="system"/>

## Usage from source

#### Create a virtual environment

Assuming you have already installed Anaconda, run the following command to create a conda environment with Python 3.8:

```
conda create -n delta python=3.8
```

#### Access to the LLMs

The code inferences the GPT models via [Azure OpenAI Service](https://learn.microsoft.com/en-us/azure/ai-services/openai/). For using the Azure OpenAI API, please first apply for the access, then obtain the end point and API key from [Azure OpenAI Studio](https://oai.azure.com/portal). Create a `.env` file in the root folder and place the your key and end point there:

```
AZURE_API_KEY = "YOUR_AZURE_API_KEY"
AZURE_ENDPOINT = "https://YOUR_AZURE_ENDPOINT.openai.azure.com/"
```

If your wish to use the regular [OpenAI API](https://platform.openai.com/docs/api-reference/introduction), please adjust the corresponding part in the `__init()__` function of the `GPT` class in file `llm.py`.

To use the Llama models, create a Hugging Face account and getting access to [Hugging Face Llama 3.1 repository](https://huggingface.co/collections/meta-llama/llama-31-669fc079a0c406a149a5738f). Generate [access tokens](https://huggingface.co/settings/tokens) and use it to log in to your Hugging Face account:

```
pip install -U "huggingface_hub[cli]"
huggingface-cli login --token YOUR_HF_TOKEN
```

By default the models weights will be downloaded and stored in `~/.cache/huggingface/`. If you wish to store the models weights in a different directory, please execute the following command:

```
export HF_HOME=/YOUR_DESIRED_DIR/
```

#### Installing dependencies

First execute `pip install -r requirements.txt` to install the required packages.

Clone the [PDDLGym Planners](https://github.com/ronuchit/pddlgym_planners) repository and install from source.

```
pip install -e .
```

Install the PDDL validator [VAL](https://github.com/KCL-Planning/VAL) with the following commands (reference [here](https://github.com/KCL-Planning/VAL/issues/55)):

```
git clone https://github.com/KCL-Planning/VAL.git
VAL/scripts/linux/build_linux64.sh all Release
sudo tar -xzvf VAL/build/linux64/Release/Val--Linux.tar.gz -C /usr/local --strip-components=1
```

#### Running experiments of DELTA

For reproducing the results of DELTA with all evaluation domains, please run the bash script:

```
bash scripts/run_delta.sh
```

You may also directly run the source file of DELTA `python delta.py -h` with the `-h` flag to see more options for specifying the experiments, LLMs, domains, problems, and other parameters.

#### Running experiments of other baselines

The scripts for evaluating other baselines can also be found in the `/scripts` folder. You can find the source files of the baselines in the `/baselines` folder.

#### Evaluation results

After running the experiments, the log files are saved in the `/result` folder. Execute the following command to print the evaluation results (replace `YOUR_LOG_PATH` with the desired path of the log files):

```
python eval.py -f result/YOUR_LOG_PATH/log.csv
```

## Maintainers and Contributors

Current maintainer: [Yuchen Liu](yuchen.liu2@de.bosch.com)

Contributor: [Luigi Palmieri](luigi.palmieri@de.bosch.com)

## 3rd Party Licenses

This package depends on an open-source dataset and several open-source software. Following a list of the external dataset and software libraries:

[3DSceneGraph](https://github.com/StanfordVL/3DSceneGraph)
[LLM-GenPlan](https://github.com/tomsilver/llm-genplan)

## Citation

```
@article{liu2024delta,
  title={Delta: Decomposed efficient long-term robot task planning using large language models},
  author={Liu, Yuchen and Palmieri, Luigi and Koch, Sebastian and Georgievski, Ilche and Aiello, Marco},
  journal={arXiv preprint arXiv:2404.03275},
  year={2024}
}
```

## Closed-loop re-planning (AI2-THOR)

`delta_closed_loop.py` runs DELTA's subgoals in AI2-THOR / ProcTHOR-10k houses, verifies each subgoal against the observed simulator state and, on failure, recovers in tiers: **L1** retry the failed action from another approach pose, **L2** sync `:init` with the observation and re-plan the subgoal, **L3** ask the LLM (CAPE-style prompt) to re-decompose the remaining subgoals. Two baselines are included: open-loop DELTA (`--method open`) and CAPE corrective re-prompting (`--method cape`). The original `delta.py` is unchanged.

#### Installation

On a GPU machine, in the same Python 3.8 environment as DELTA (`requirements.txt`, pddlgym_planners and VAL as above):

```
pip install -r requirements-closed-loop.txt   # ai2thor, prior, pytest
```

`Validate` (VAL) must be on `PATH` for the `VALValid` column. The tests need no GPU, simulator or LLM key: `pytest -q`.

#### Using an API model (Google Gemini or OpenRouter)

Pass `-m google:<model-id>` (key `GEMINI_API_KEY` in `.env`) or `-m openrouter:<model-id>` (key `OPENROUTER_API_KEY`), e.g. `MODEL=google:<model-id> bash scripts/run_closed_loop.sh`. Both use the OpenAI-compatible endpoints (`closed_loop/api_llm.py`). Per-minute rate limits (HTTP 429) are waited out (30 s doubling to 5 min, up to 1 h in total). A spent daily quota stops the run cleanly (exit code 3, the interrupted episode is not recorded); run the same command with `--resume` (the script always passes it) to continue the newest unfinished run under `--out`. `LLMTokens` is an o200k_base estimate. To run the unmodified `delta.py` with an API model: `python scripts/delta_api.py --api-model <provider>:<model-id> <delta.py args> -m gpt-4o`.

A Docker image for the GPU machine is in `docker/Dockerfile` (see the verification document, §0).

#### Probing ProcTHOR

Check that the needed object types and simulator actions behave as expected (writes `result/probe/probe.json` and sample fixtures):

```
python scripts/probe_procthor.py --n-houses 50
```

#### Running

```
python delta_closed_loop.py --method closed --domain dining --houses 20 -m gpt-4o
bash scripts/run_closed_loop.sh        # open, cape, closed + 5 ablations for all three domains
```

Main options (`python delta_closed_loop.py -h` for all):

| Option | Default | Meaning |
|---|---|---|
| `--method {closed,open,cape}` | `closed` | closed-loop recovery, open-loop DELTA, or CAPE |
| `--domain {dining,clean,laundry}` | `dining` | task domain (reference domain `data/pddl/domain/thor_<domain>_domain.pddl`) |
| `--houses N` / `--episodes-per-house K` / `--seed S` | `20` / `1` / `0` | the first N houses of `--split` (default `test`) that contain the domain's objects; K generated episodes each |
| `--example-house I` | `0` | ProcTHOR **train** house used for the in-context example (example domain: dining←laundry, clean←dining, laundry←clean); if the example domain does not fit it, the next train houses are tried. The example's goal, subgoals and kept items are derived from its seed-0 episode (exact instance names), not taken from the generic `THOR_*` entries of `data/example.py` |
| `--tiers` | `1,2,3` | enabled recovery tiers (ablations: `3`, `2,3`) |
| `--feedback {success,implicit,explicit}` | `explicit` | failure feedback detail in the L3 / CAPE prompt |
| `--no-few-shot` | off | drop the few-shot example from the L3 / CAPE prompt |
| `--max-retries` / `--max-replans` / `--max-redecomp` | `2` / `2` / `3` | L1 / L2 / L3 caps |
| `-m/--model`, `-t/--temperature`, `--top-p` | `gpt-4o`, `0`, `1` | LLM: the `delta.py` choices, `google:<model-id>` or `openrouter:<model-id>` |
| `--cache-dir` | `result/cache` (fake: inside the run dir) | Stage 1–4 outputs are cached in `<cache-dir>/<model>_t<temperature>_ex<example-house>/` and shared by all methods and ablations. Unparseable LLM outputs are cached too (with an `error` field in `stages.json`), so every method sees the same Stage 1–4 result |
| `--resume` | off | continue the newest unfinished run under `--out` (no-op if it has `DONE`) |
| `--sim {thor,fake}` | `thor` | `fake` runs the whole pipeline on the mini test fixtures with canned LLM responses (smoke test, no GPU) |

Each episode's natural-language goal names the exact instances of its ground-truth goal (e.g. "Dispose of tissuebox_1 into garbagecan_1, and wash plate_1 and mug_2 in a sink."), so success is judged on objects the LLM was told about.

Smoke test without GPU or LLM key:

```
python delta_closed_loop.py --sim fake --method closed --domain dining --houses 1 \
    --fake-llm-responses tests/fixtures/fake_llm_dining.json --out /tmp/cl_smoke
```

The `--fake-llm-responses` JSON is `{"stages": [domain, prune, problem, decompose], "recovery": [...]}`: `stages` are the four raw Stage 1–4 responses in order (a plain list of four strings is also accepted), `recovery` (optional, default empty) the responses returned in order to L3 / CAPE prompts. In fake mode the mini house is `tests/fixtures/mini_house.json` with `mini_metadata.json` plus `mini_extra_objects.json`, it serves as both example and query house, and the cache lives inside the run directory.

#### Output

Each run writes `<out>/<timestamp>/`:

- `log.csv`: one row per episode with columns `Episode, House, Domain, Method, Tiers, Feedback, FewShot, LLM, Success, DomainError, VALValid, SubgoalsTotal, SubgoalsCompleted, FailExecution, FailInfeasible, FailPDDL, L1Triggered, L1Succeeded, L2Triggered, L2Succeeded, L3Triggered, L3Succeeded, LLMCalls, LLMTokens, LLMSeconds, PlanSeconds, ActionsExecuted, AllActionsSucceeded`. `Success` means the final observed state satisfies the episode's ground-truth goal. `LLMCalls/LLMTokens/LLMSeconds` count recovery calls only (Stage 1–4 tokens and seconds are in `stages.json`). `VALValid` (thor only) validates the plan with VAL against the reference domain and the ground-truth problem: the concatenated subgoal plans for `open`, the successfully executed actions for `closed`/`cape`.
- `e_<idx>/`: `scene_graph.json`, `stages.json` (Stage 1–4 outputs), `episode.json` (episode spec incl. `gt_goal`), `events.jsonl` (plans, AI2-THOR actions and errors, syncs, prompts and responses, final observation), `result.json`, plus `gt_problem.pddl` (and `val.plan` in thor mode).
- `config.json` (settings checked by `--resume`) and `DONE` (written when the run finishes).
- `skipped.jsonl`: episodes whose setup failed in the simulator, whose simulator crashed mid-episode (`InfraError`; the partial `events.jsonl` is kept), whose LLM API calls kept failing (3 retries), or that raised an error (`{episode, house, reason, traceback}`); they have no `log.csv` row. In thor mode the AI2-THOR controller is restarted after a skip. An unparseable or non-executable LLM domain is not a skip but `DomainError=True`; an unusable item list, problem or empty subgoal list is a failed episode with `FailPDDL=1`.

At the end the script prints `Success rate: xx.xx%`, `Domain error rate: xx.xx%` and `Skipped: N`.
