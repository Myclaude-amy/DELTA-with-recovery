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
