# DELTA 閉環重規劃（Closed-loop Re-planning）於 AI2-THOR + ProcTHOR 設計文件

日期：2026-12-14
狀態：待使用者核准（審查已完成）

標記說明：**[使用者決定]** 為使用者在討論中明確選擇的；**[設計者決定]** 為撰寫者代為決定、使用者可推翻的。

---

## 1. 目的與動機

本 repo 是 DELTA（ICRA 2025，boschresearch/DELTA）的複本。DELTA 用 LLM 產生 PDDL domain／problem、剪枝 3D 場景圖、把長任務拆成子目標，再交給 Fast Downward 逐一求解。

**問題**：DELTA 是開環的。子目標之間傳遞的是「預測狀態」（`planner.py` 的 `query_pddlgym_decompose` 在 PDDLGym 中套用 effect，`final_state_list` 直接成為下一個子問題的 init），從不在真實環境中執行，也就不會失敗；只要真實執行與 PDDL 模型不符，後續規劃全建立在錯誤前提上。

**本專案**：加入執行後狀態驗證與局部重規劃。每個子目標實際在模擬器中執行、執行後讀回真實狀態驗證；失敗時把符號狀態與真實世界同步，並重新拆解剩餘子目標。

**為什麼（推定為研究用途，使用者未否認）**：展示在執行會出錯的環境中，閉環 DELTA 的任務成功率顯著高於開環 DELTA 與 CAPE 式動作級修正，並以消融實驗說明各元件貢獻。

## 2. 目標、非目標、反目標

### 目標
- G1 在 AI2-THOR + ProcTHOR 中真實執行 DELTA 規劃出的動作。**[使用者決定]**
- G2 每個子目標執行後，從模擬器 metadata 讀回真實狀態並驗證子目標是否達成。
- G3 失敗時進行「狀態同步」：以觀測狀態覆寫 PDDL `(:init)`，**不倒轉模擬器**（世界停在失敗當下）。**[使用者確認此理解]**
- G4 處理兩類失敗 **[使用者決定]**：
  - A 自然執行失敗（AI2-THOR 動作回傳失敗：不可見、距離過遠、手上有物、容器關閉等）。
  - C LLM 本身的錯誤（生成的 problem／子目標 PDDL 有語法或語意錯誤、子目標不可行）。
- G5 分層回復（做法一）**[使用者決定]**：重試 → 規劃器重規劃 → LLM 以 CAPE 式修正提示重新拆解剩餘子目標。
- G6 實作 baseline：開環 DELTA、CAPE 忠實移植（動作級修正）。**[使用者決定]**
- G7 移植三個 domain：用餐（dining）、清潔（clean）、洗衣（laundry）。**[使用者決定]**
- G8 不需 GPU 也能測試全部閉環邏輯（假模擬器）。

### 非目標
- Habitat、VirtualHome、OmniGibson 等其他模擬器。
- pc、office、human、home 四個 domain。
- 外部干擾注入（物件被他人移走等）——使用者選的是 A+C，不含 B。**[使用者決定]**
- 視覺感知：狀態觀測直接使用 AI2-THOR metadata（ground truth），不做影像辨識。**[設計者決定]**
- 低階運動控制、真實機器人。
- 模擬器快照倒轉（rollback）。

### 反目標（即使「能跑」也算失敗）
- 修改原版 `delta.py`／`planner.py` 既有行為，使開環 baseline 不再忠實於原論文。新功能一律新增檔案或新增函式。
- 主方法的回復繞過規劃器、讓 LLM 直接產生動作序列（那是 CAPE baseline 的定位，不是主方法）。
- 導航直接瞬移到「保證可互動」的姿態，使自然失敗幾乎不發生、閉環效果無從展現。
- 狀態驗證使用「預測狀態」而非觀測狀態（等於沒做閉環）。

## 3. 限制條件

- **硬體**：AI2-THOR 需要 GPU 渲染。使用者會 ssh 到自己的 GPU 機器執行模擬；開發用的雲端容器沒有 GPU，只能跑假模擬器與單元測試。**[使用者決定]**
- **Python**：repo 宣告 Python 3.8.17，`pddlgym==0.0.7`、`numpy==1.23.5`。新依賴 `ai2thor`、`prior`（下載 ProcTHOR-10k）必須在 3.8 可裝；若版本衝突，在 GPU 機器上另開 conda 環境並記錄於 README。
- **規劃器**：沿用 pddlgym_planners 的 Fast Downward（`planner.py` 的 `FD()`）與 VAL。
- **LLM**：沿用 `llm/llm.py` 既有介面（預設 gpt-4o via Azure；Llama／Gemma 可選）。**[設計者決定]**
- **ProcTHOR 物件與狀態限制**：AI2-THOR 沒有拖把、地板清潔、充電座、洗衣機等物件或狀態（見 §5），三個 domain 必須改寫。

## 4. 做法比較（Approaches）

| 做法 | 內容 | 取捨 | 結論 |
|---|---|---|---|
| 一律交 LLM 重拆 | 任何失敗 → 同步狀態 → LLM 重拆剩餘子目標 | 最簡單；但小失敗也呼叫 LLM，慢、貴、易引入新錯 | 不採用為主方法；保留為消融設定（只開第 3 層） |
| **分層回復 + CAPE 式提示（做法一）** | 重試 → FD 重規劃 → LLM 以 CAPE 式修正提示重拆剩餘子目標 | LLM 呼叫少；保留 DELTA「LLM 拆目標、規劃器出動作」的分工；可做層級與回饋程度消融 | **採用 [使用者決定]** |
| CAPE 忠實移植（做法二） | 失敗時 LLM 直接提出修正動作插入計畫，不重拆子目標 | 貼近論文；但 DELTA 的動作由規劃器產生，CAPE 的核心情境（LLM 選了前置條件不滿足的動作）幾乎不發生；CAPE 假設低階技能必成功，與失敗 A 衝突 | **作為 baseline [使用者決定]** |

其他被排除的：把模擬器包成網路服務（AI2-THOR 本身已是獨立 Unity 進程，徒增複雜度）。

參考：CAPE, Raman et al., arXiv:2211.09935v3。採用其三種回饋程度（success-only／implicit cause／explicit cause）與 few-shot 修正範例；不採用其 Sentence-BERT／log-prob 評分函數（DELTA 輸出已是 PDDL，不需語意對應）。

## 5. Domain 移植

**Domain 檔由 LLM 生成，沿用 DELTA 完整流程（Stage 1）。** **[使用者決定]** 手寫的 `thor_<domain>_domain.pddl` 是「參考 domain」，角色等同 DELTA 的 `data/pddl/domain/*`：作為 Stage 1 的 in-context 範例來源、執行器／觀測器的名稱基準，以及 VAL 驗證用的 ground truth；它不直接拿來規劃。

每個 domain 需要：(1) AI2-THOR 版參考 PDDL domain 檔；(2) `data/example.py` 對應條目（goal、subgoal、subgoal_pddl、add_act、item_keep）；(3) 觀測器的 predicate 對應表；(4) 執行器的動作翻譯表。原版 domain 檔不動，新檔放 `data/pddl/domain/thor_<domain>_domain.pddl`。**[設計者決定]**

| Domain | 原版內容 | AI2-THOR 改寫（**[設計者決定]**，實作第一步須在 GPU 機器上驗證物件存在） |
|---|---|---|
| 用餐 dining | 盤、叉、刀、湯匙、杯、花放到餐桌 | Plate、Fork、ButterKnife、Spoon、Cup 放到 DiningTable；「浪漫物品」改為 Candle。動作：goto、pick、place_on。 |
| 清潔 clean | 丟垃圾、拖地、洗拖把、充電 | 保留「辨識並丟棄垃圾」（放入 GarbageCan；垃圾候選如 TissueBox、Newspaper、空瓶類，依實際可用物件定），以「清洗髒餐具」（Dirtyable 物件如 Plate／Bowl／Mug 於 SinkBasin 搭配 Faucet 清洗，或 CleanObject）取代拖地；**放棄拖地與充電**（AI2-THOR 無對應）。 |
| 洗衣 laundry | 用洗衣機與洗衣精洗衣服，再送到臥室 | AI2-THOR 無洗衣機：改為「把髒的 Cloth／Towel 洗乾淨（isDirty→false）並放到指定臥室的 LaundryHamper 或床上」。 |

PDDL 層維持 DELTA 的房間級抽象（`agent_at`、`item_at`、`neighbor` 等），新增 domain 專屬 predicate（如 `item_in`、`item_dirty`）以對應 AI2-THOR 狀態。

三個 THOR domain 都加入 `open`／`close` 動作與 `item_open` predicate；`item_accessible` 改為**觀測量**（物件不在關閉的容器內即為 accessible），使「物件在關閉容器內」這類自然失敗能被 L2／L3／CAPE 修復，而不只是消耗重試次數。**[設計者決定]**

### 5.1 任務實例與成功判定（episode 產生器）
- 新增 `closed_loop/episodes.py`：自動、可重現（固定 seed）地為每棟房屋產生 episode，所有方法共用同一批 episode。**[設計者決定]**
- 每個 episode 包含：房屋 ID、初始狀態設定（例如用 `DirtyObject` 把指定物件弄髒、把垃圾候選物件放到隨機房間）、自然語言總目標、**ground-truth 目標 predicate 集合**（例如哪幾個物件要在哪張 DiningTable 上）。
- 對照原版 DELTA：原版的任務實例是人工寫死的（`data/example.py` 每個 domain 一個自然語言目標、固定場景、固定初始狀態，沒有隨機化，episode 只是重複呼叫 LLM）；成功判定是「LLM 生成的 domain＋problem 經 FD 求得計畫，再用 VAL 對照**人工 ground-truth domain＋problem**（`data/pddl/`）驗證計畫有效」。本設計保留這個精神，只把人工寫死的部分換成可由 ProcTHOR 自動生成。
- 任務成功 = 觀測狀態滿足 ground-truth 目標 predicate，**不是** LLM 自己寫的 `(:goal)`（LLM 的 goal 寫錯本身就是 C 類錯誤）。
- 原論文的 PDDLGym + VAL 指標在 ProcTHOR 上改為：以參考 domain + 由 episode 自動生成的 ground-truth problem 做 VAL 驗證；不記錄 `gt_cost`（無人工最優解）。

## 6. 系統架構

```
delta_closed_loop.py              新入口；與 delta.py 平行，重用其 Stage 1–4
sim/
  interface.py                    SimInterface：reset(house)、step(action)->StepResult、metadata()
  thor_sim.py                     AI2-THOR + ProcTHOR 實作（只在 GPU 機器執行）
  fake_sim.py                     純 Python 假模擬器：維護物件表與規則，可腳本化注入失敗
  procthor_sg.py                  ProcTHOR house → DELTA 場景圖（data/scene_graph.py 同格式）
closed_loop/
  naming.py                       THOR objectId ↔ PDDL 物件名（如 Plate|+1.2|... ↔ plate_1）雙向對應
  executor.py                     PDDL 動作 → AI2-THOR 原生動作序列
  observer.py                     metadata → PDDL predicate 集合（依 domain 對應表）
  verifier.py                     子目標／總目標驗證；失敗分類
  recovery.py                     分層回復控制器（主方法）
  cape_baseline.py                CAPE 動作級修正 baseline
  prompts.py                      重拆／修正提示（CAPE 三種回饋程度 + few-shot）
tests/                            pytest，全部使用 FakeSim
```

### 6.1 場景圖生成（procthor_sg.py）
- 從 ProcTHOR house JSON 取房間（`rooms` 多邊形與 roomType）、門（`doors` 連接的兩房間 → `neighbor` 雙向）、物件（所屬房間由物件位置落在哪個房間多邊形決定）。
- 物件屬性：`accessible`、`affordance`（由 AI2-THOR 物件屬性 pickupable／receptacle／dirtyable／openable 推得）、`state`。
- 房間命名沿用 DELTA 風格：`<roomType>_<序號>`（如 kitchen_1、bedroom_2）。
- 輸出格式與 `data/scene_graph.py` 的字典一致，使 `prune_sg_with_item`、`extract_accessible_items_from_sg` 與 `prompt.sg_2_pddl_problem` 可直接使用。

### 6.2 執行器（executor.py）
動作翻譯原則：**保留自然失敗**（反目標第 3 點）。

| PDDL 動作 | AI2-THOR 執行 |
|---|---|
| goto(a, r1, r2) | 傳送到 r2 內一個可到達位置（`GetReachablePositions` 過濾落在 r2 多邊形內者；取最接近房間中心者）。房間級瞬移可接受，因為 PDDL 本身是房間級抽象。**[設計者決定]** |
| pick(a, i, r) | 在當前房間內，移到離物件最近的可到達位置、轉向物件，再 `PickupObject`（**不用** `forceAction`）。不可見、距離過遠、手上有物、物件在關閉容器內都會自然失敗。 |
| drop／place_on／dispose 等 | 同上的「接近 + 轉向」，再 `PutObject` 到目標 receptacle。 |
| clean 類 | 接近水槽 → `PutObject` 到 SinkBasin → `ToggleObjectOn` Faucet（或 `CleanObject`，依實測行為擇一）。 |

- 每個 PDDL 動作回傳 `ActionOutcome(success, thor_error_message, thor_action, pddl_action)`。
- 不使用 `GetInteractablePoses` 選姿態（會使抓取幾乎必定成功）；第 1 層重試時才改用「第 k 近的可到達位置／不同朝向」。**[設計者決定]**

### 6.3 狀態觀測器（observer.py）
- 每個 domain 一張對應表：predicate → 從 metadata 計算的函式。例：
  - `agent_at robot r`：agent 位置落在 r 的多邊形內。
  - `item_at i r`：物件位置落在 r 內（被拿著時 = agent 所在房間）。
  - `agent_has_item robot i`／`agent_loaded robot`：`isPickedUp`。
  - `item_on i1 i2`：i2 ∈ i1 的 `parentReceptacles`。
  - `item_dirty i`：`isDirty`。
- 靜態屬性 predicate（`item_pickable`、`item_is_*`、`neighbor`）從初始 problem 原樣保留，不重算。
- 對應表以「參考 domain 的 predicate 名稱」為鍵。
- **LLM domain 對不上參考 domain 時**（動作名稱、參數數量或 predicate 名稱無法對應，執行器無法翻譯）：照原版 DELTA 直接判定該 episode 失敗，不嘗試修正 domain；在結果中另計為「domain 錯誤」，不混入閉環效果的比較。開環／閉環／CAPE 共用同一份快取的 LLM 輸出，故此類失敗對各方法影響相同。**[使用者決定]**
- **與 LLM 生成 domain 的對齊**：同步時只覆寫「參考 domain 與 LLM domain 都有宣告」的 predicate；LLM domain 中參考 domain 沒有的 predicate 保留原值並記錄於日誌。**[設計者決定]**
- `item_accessible`、`item_open` 屬觀測量，每次同步都重算。
- **同步規則**：第一次規劃使用 LLM 生成的 init；一旦發生任何失敗並同步，動態 predicate 一律以觀測值取代（因此 LLM 在 init 中的錯誤也會在同步後被更正，這是預期行為）。**[設計者決定]**

### 6.4 驗證與失敗分類（verifier.py）
三種失敗，修正方式不同：

| 類型 | 偵測 | 交給 |
|---|---|---|
| 執行失敗（A） | 某動作 `success=False`；或子目標計畫執行完但觀測狀態不滿足子目標 | 回復第 1 層起 |
| 子目標不可行（C） | FD 在同步後 init 下無解或超時（exit code 3／2） | 直接第 3 層 |
| PDDL 錯誤（C） | 解析失敗、未定義 predicate、參數錯誤（exit code 4／5／6） | 直接第 3 層，提示中附錯誤訊息要求修正 PDDL |

- 「明確原因」（explicit cause）的產生：以 AI2-THOR `errorMessage` 為主；另取失敗 PDDL 動作的前置條件，用觀測狀態逐條評估，列出不成立者為輔。兩者衝突時以 AI2-THOR 為準（因 PDDL 可能是 LLM 寫錯的）。

### 6.5 分層回復（recovery.py，主方法）
```
for 每個子目標 sg（可在執行中被替換）:
    plan = FD(同步後 init, sg)                 # 失敗 → 分類 → 第 3 層
    for action in plan:
        outcome = executor.run(action)
        if 失敗:
            L1 重試：同一動作換姿態，最多 R 次          （不呼叫 LLM）
            L2 重規劃：observer 同步 init → FD 重求 sg  （不呼叫 LLM），最多 P 次
            L3 LLM 重拆：CAPE 式提示 → 新的「剩餘子目標」清單 → 取代原清單，最多 K 次
    驗證 sg：觀測狀態必須滿足 sg，否則視為執行失敗進入 L2
最終驗證：觀測狀態滿足總目標 → 成功
```
- **L3 提示內容**：總目標（自然語言）、目前觀測到的 init、已完成的子目標、失敗的動作／子目標、錯誤原因（依回饋程度）、domain predicate 清單、（few-shot 開啟時）錯誤→修正範例。要求輸出：剩餘子目標，每個以 ``` 包住的 `(:goal ...)`，沿用 `llm_utils.export_subgoal_list` 解析。
- **L3 可修改的範圍**：剩餘子目標；若錯誤屬 PDDL 解析類（problem 的 `:objects`／`:goal` 有誤），可同時輸出修正後的 `:objects`／`:goal` 區段。`:init` 不交給 LLM 改（由觀測器負責）。**[設計者決定]**
- **回饋程度**（CAPE）：`success`＝只說失敗；`implicit`＝「我無法對 <物件> 執行 <動作>」；`explicit`＝再加「因為 <原因>」。
- **各層可單獨開關**：`--tiers 1,2,3`；只開 3 即「一律交 LLM 重拆」消融。
- 上限超過即該 episode 失敗。預設 R=2、P=2、K=3。**[設計者決定]**

### 6.6 CAPE baseline（cape_baseline.py）
- DELTA Stage 1–4 與 FD 規劃照常；執行中某動作失敗時，**不**重規劃、**不**重拆子目標，而是以 CAPE 修正提示請 LLM 提出一或多個修正 PDDL 動作（如先 drop 手上物件），插入當前計畫該處後繼續執行剩餘計畫。
- 修正動作需通過格式與物件名檢查（動作名在 domain 中、物件在 problem 中）；不合格算一次修正失敗。
- 共用 `prompts.py` 的回饋程度與 few-shot 設定，以便公平比較。
- 定位說明：原 CAPE 是 LLM 逐步產生整個計畫；在 DELTA 架構下，「規劃器產生計畫 + CAPE 動作級修正」才是可比較的版本。LLM 直接當規劃器的情況 repo 已有 `baselines/llm_as_planner.py`。**[設計者決定]**

### 6.7 開環 DELTA baseline
- DELTA Stage 1–4 不變；把拆解後的子目標計畫依序在 AI2-THOR 執行；第一個失敗即停止，不回復。最終以觀測狀態判定是否成功。
- 另外保留原論文指標（PDDLGym + VAL 的規劃成功率），作為「規劃上可行但執行失敗」的對照。

## 7. 實驗設計

- **方法**：開環 DELTA、CAPE baseline、閉環 DELTA（本方法）。
- **消融**：採「一次改一個因子」而非全因子：以完整設定（層級 {1,2,3}、explicit、few-shot 開）為基準，分別改變層級（{3}、{2,3}）、回饋程度（success、implicit）、few-shot（關）。CAPE baseline 用 explicit + few-shot。**[設計者決定]**
- **快取**：同一 episode 的 Stage 1–4 LLM 輸出存檔，所有方法與消融共用，以節省成本並讓比較只差在執行與回復。**[設計者決定]**
- **場景**：ProcTHOR-10k 中，含該 domain 所需物件類型的房屋；每個 domain 預設 20 棟、每棟數個 episode（LLM 溫度 0 時以 episode 衡量 LLM 隨機性仍沿用 DELTA 的 `--episode`）。**[設計者決定]**
- **in-context 範例**：沿用 DELTA 的「範例 domain／場景 ≠ 查詢 domain／場景」機制，範例也必須是 AI2-THOR 版；範例房屋不得出現在測試集。
- **指標**（輸出 CSV，延續 `delta.py` 的 `log.csv` 風格）：
  - 任務成功率（觀測狀態滿足總目標）
  - 子目標完成率
  - 各類失敗次數（執行失敗、不可行、PDDL 錯誤）
  - 各層回復被觸發次數與成功次數
  - LLM 呼叫次數、tokens、LLM 時間、規劃時間、總時間
  - 執行動作數（計畫長度）
  - 可執行率（CAPE 定義：所有動作皆成功執行的比例）
- 每個 episode 存：場景圖、各版本 problem／子目標 PDDL、每次提示與回應、動作執行記錄（含 AI2-THOR errorMessage）、每次同步前後的 init 差異。

## 8. 測試

- 單元測試（pytest，容器內可跑）：
  - `procthor_sg`：用一份存檔的 house JSON 樣本產生場景圖，檢查房間、neighbor 對稱、物件歸屬。
  - `observer`：給定假 metadata，檢查產出的 predicate。
  - `verifier`：失敗分類。
  - `recovery`：FakeSim 腳本化失敗（第 n 次 pick 失敗、某物件放在關閉容器內），LLM 以假物件回傳固定回應，檢查 L1→L2→L3 升級順序、上限、子目標清單替換。
  - `cape_baseline`：修正動作插入與格式檢查。
- 整合測試（GPU 機器）：每個 domain 一棟房屋跑通開環／閉環／CAPE 各一次；附執行腳本 `scripts/run_closed_loop.sh`。

## 9. 交給實作者決定的事

- 各模組內部的類別與函式切分、FakeSim 的規則細節。
- goto 時「房間內可到達位置」的具體選法（中心最近、隨機等），只要不違反反目標第 3 點。
- 清潔 domain 的垃圾候選物件、洗衣 domain 的放置目標，以 GPU 機器上實際查得的 ProcTHOR 物件為準。
- `ai2thor` 版本與 headless 渲染方式（CloudRendering 或 X server）。
- 日誌目錄結構。

## 10. 第一步（風險最高，先做）

在 GPU 機器上跑一個小腳本：載入數棟 ProcTHOR 房屋，列出三個 domain 需要的物件類型是否存在、`isDirty`／`CleanObject`／`PutObject` 到 GarbageCan 等行為是否如預期。結果決定 §5 的最終物件清單。
