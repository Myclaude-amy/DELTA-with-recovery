# 操作環境

本文件說明重現閉環實驗所需的硬體、軟體與資料，以及建立 Docker 環境的步驟。實驗的執行方式見 [操作手冊](MANUAL.md)。

## 1. 需要什麼

| 用途 | 需求 |
|---|---|
| 只重新產生論文表格（`scripts/analysis/`） | 任何有 Python 3.8 以上的機器，只用標準函式庫，不需要 GPU、Docker 或 LLM |
| 單元測試、假模擬器（`--sim fake`） | Docker 映像，或自行安裝 `requirements*.txt`；不需要 GPU |
| 完整實驗（`--sim thor`） | Linux + NVIDIA GPU + Docker + NVIDIA Container Toolkit，另外需要一個 LLM（API 金鑰，或 Claude Code 登入，見手冊 §4） |

## 2. 本研究實際使用的環境

| 項目 | 版本 |
|---|---|
| GPU | NVIDIA GeForce RTX 4090（24 GB），驅動 535.309.01；AI2-THOR 只用約 1–2 GB 顯存 |
| 容器限制 | `--cpus=4 --memory=16g`（GPU 機器與他人共用） |
| 基底映像 | `nvidia/cuda:12.1.1-cudnn8-runtime-ubuntu22.04` |
| Python | 3.8.18（Miniconda） |
| AI2-THOR | 5.0.0，CloudRendering 版本 `f0825767cd50d69f666c7f282e54abfe58f1e917` |
| ProcTHOR-10K | `prior` 1.0.3，資料集 revision `439193522244720b86d8c81cde2e51e3a4d150cf`，使用 `test` split；Stage 1–4 的範例房屋取自 `train` split |
| 規劃器 | pddlgym 0.0.7、pddlgym_planners 0.0.2（Fast Downward，第一次呼叫時自動編譯） |
| 驗證器 | VAL（`Validate`，由原始碼編譯） |
| 其他 | openai 1.43.0、httpx 0.27.2、tiktoken 0.7.0、numpy 1.23.5、Pillow 9.5.0、opencv-python 5.1.0.95（重播影片用） |

`prior.load_dataset("procthor-10k")` 會下載最新的 revision。若之後資料集更新導致房屋不同，可以把程式中的呼叫改成 `prior.load_dataset("procthor-10k", revision="439193522244720b86d8c81cde2e51e3a4d150cf")`。

## 3. 建立 Docker 環境

所有指令都在 repo 根目錄執行。

### 3-1 主機檢查

```bash
nvidia-smi                 # 看得到 GPU
docker --version
docker run --rm --gpus all nvidia/cuda:12.1.1-base-ubuntu22.04 nvidia-smi   # 容器內也看得到 GPU
```

最後一行失敗時，請先安裝 NVIDIA Container Toolkit。

### 3-2 建置映像

```bash
docker build -f docker/Dockerfile -t delta-cl .
```

映像約 18 GB，第一次建置約 20–30 分鐘。建置時會編譯 VAL，並預先編譯 Fast Downward。

### 3-3 建立快取資料夾並啟動容器

AI2-THOR 執行檔（約 1 GB）與 ProcTHOR 資料集只會下載一次，存在主機的快取資料夾：

```bash
mkdir -p ~/.ai2thor ~/.prior ~/.cache/huggingface

docker run -it --name delta-cl --gpus all --shm-size=8g \
  --cpus=4 --memory=16g \
  -v "$PWD":/workspace \
  -v ~/.ai2thor:/root/.ai2thor \
  -v ~/.prior:/root/.prior \
  -v ~/.cache/huggingface:/root/.cache/huggingface \
  delta-cl bash
```

- `--cpus`、`--memory` 是和別人共用機器時的限制，獨用時可以拿掉。
- repo 以掛載方式放進容器（`/workspace`），所以輸出會直接寫回主機的 repo。容器以 root 執行，寫出的檔案在主機上屬於 root。**實驗必須以 root 執行**：Fast Downward 要寫入 pddlgym 安裝目錄，以一般使用者執行會讓規劃器失敗（exit 6）。實驗結束後可在主機用 `sudo chown -R $(id -u):$(id -g) result` 取回擁有權；只跑 `scripts/analysis/` 時則可以加 `-u $(id -u):$(id -g)`。
- 之後再進入容器：`docker start -ai delta-cl`，或另開終端 `docker exec -it delta-cl bash`。

### 3-4 環境檢查（容器內）

```bash
cd /workspace
pytest -q                                   # 全部通過，0 skipped
python -c "import ai2thor, prior; print(ai2thor.__version__)"
which Validate
python scripts/probe_procthor.py --n-houses 5   # 啟動 AI2-THOR 並載入 ProcTHOR 房屋
```

`probe_procthor.py` 第一次執行時會下載 AI2-THOR 執行檔和 ProcTHOR 資料集。如果只看到 `llvmpipe` 或 Vulkan 錯誤，表示容器沒有拿到 GPU，請確認啟動時有加 `--gpus all`。

## 4. LLM 設定

複製範本，填入自己的金鑰：

```bash
cp .env.example .env
```

| 後端 | `-m` 參數 | `.env` 需要的變數 |
|---|---|---|
| Google Gemini API | `google:<模型 ID>`，本研究用 `google:gemini-3.5-flash-lite` | `GEMINI_API_KEY` |
| OpenRouter | `openrouter:<模型 ID>` | `OPENROUTER_API_KEY` |
| 檔案橋接（Claude Code） | `bridge:<名稱>`，本研究用 `bridge:sonnet` | 不需要；主機上要有已登入的 `claude` CLI 和 `jq`，見手冊 §4 |
| 原版 DELTA 的模型（GPT、Llama 等） | `gpt-4o` 等 | 見下方原版 DELTA 的 README |

`.env` 已列在 `.gitignore`，不會被 commit。

## 5. 不用 Docker 的安裝方式

依序安裝：Python 3.8、`pip install -r requirements.txt -r requirements-closed-loop.txt`、[pddlgym_planners](https://github.com/ronuchit/pddlgym_planners)（`pip install -e .`）、[VAL](https://github.com/KCL-Planning/VAL)（把 `Validate` 放到 PATH）。AI2-THOR 的 CloudRendering 需要 Vulkan 與 NVIDIA 驅動。步驟和 `docker/Dockerfile` 相同。
