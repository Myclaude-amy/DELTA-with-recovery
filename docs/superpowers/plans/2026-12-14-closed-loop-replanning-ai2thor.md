# DELTA 閉環重規劃（AI2-THOR + ProcTHOR）實作計畫

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal：** 讓 DELTA 的子目標在 AI2-THOR／ProcTHOR 中真實執行，執行後以觀測狀態驗證，失敗時同步狀態並分層回復（重試 → 規劃器重規劃 → LLM 以 CAPE 式提示重拆剩餘子目標），並提供開環 DELTA 與 CAPE 兩個 baseline。

**Architecture：** 新增 `sim/`（模擬器介面、AI2-THOR 實作、純 Python 假模擬器、場景圖生成）與 `closed_loop/`（PDDL 解析、規劃器包裝、名稱對應、執行器、觀測器、驗證、提示、回復控制、baseline、episode 產生器、DELTA 階段重用）兩個套件，以及新入口 `delta_closed_loop.py`。原版 `delta.py`、`planner.py`、`prompt.py` 不改。所有閉環邏輯以假模擬器 + 純 Python BFS 規劃器 + 假 LLM 在無 GPU 環境測試；AI2-THOR 與 Fast Downward 只在使用者的 GPU 機器上跑。

**Tech Stack：** Python（相容 3.8）、pytest、ai2thor、prior（ProcTHOR-10k）、pddlgym + pddlgym_planners（Fast Downward）、VAL、既有 `llm/llm.py`。

**Spec：** `docs/superpowers/specs/2026-12-14-closed-loop-replanning-ai2thor-design.md`

**驗收文件：** `docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor-verification.md`（實作完成後使用者據以確認）

## 與 spec 的細化差異

- spec §5 說「`item_accessible` 改為觀測量」。為了讓 STRIPS 規劃器能推出「先開櫃子再拿」，改以 `item_in(i,c)`、`item_inside(i)`、`item_open(c)` 三個觀測 predicate 與 `pick_from` 動作表達；`item_accessible` 維持 DELTA 原意（靜態可及性）。效果與 spec 目的相同。

## Global Constraints

- 原版 `delta.py`、`planner.py`、`prompt.py`、`llm/`、`data/pddl/domain/*`、`data/pddl/problem/*` 的既有內容一律不改；只新增檔案，或在 `data/example.py` 末尾新增條目。
- 所有新程式碼需可在 Python 3.8 執行：每個新 `.py` 檔第一行 `from __future__ import annotations`；不用 `match`、不用 `dataclass(slots=...)`、不用 `str.removeprefix`。
- `closed_loop/`、`sim/`（`thor_sim.py` 除外）在模組層級不得 import `pddlgym`、`ai2thor`、`prior`、`planner`、`llm.llm`；需要時在函式內延遲 import。
- 測試一律放 `tests/`，用 `FakeSim`、`BFSPlanner`、`FakeLLM`，不得需要 GPU、網路或 LLM 金鑰；需要 pddlgym 的測試用 `pytest.importorskip("pddlgym")`。
- 回復上限預設：`max_retries=2`（L1）、`max_replans=2`（L2）、`max_redecomp=3`（L3）。
- 回饋程度三種，模板字串固定（見 Task 9）：`success`、`implicit`、`explicit`。
- 名稱規則：房間 `<roomtype小寫>_<序號>`（如 `kitchen_1`、`livingroom_1`），物件 `<objecttype小寫>_<序號>`（如 `plate_1`、`sinkbasin_1`），序號從 1 起、依 objectId 字典序排序決定；agent 固定名 `robot`。
- LLM 生成 domain 與參考 domain 對不上（動作名、參數數量、或計畫中用到的動作無翻譯）→ 該 episode 判失敗、`domain_error=True`，不修 domain。
- 任務成功 = 最終觀測狀態滿足 episode 的 ground-truth 目標 literal，**不是** LLM 的 `(:goal)`。

## Review Focus

1. L3 的 LLM 回應解析不出任何子目標 → 算一次失敗的 L3 嘗試並繼續升級／結束，不可丟例外。（Task 10 測試 `test_l3_unparseable_response_counts_as_attempt`）
2. LLM 的 problem／計畫中出現名稱對應表裡沒有的物件（LLM 自創物件）→ 執行器回傳失敗、`thor_error="unknown object <name>"`，歸類 PDDL 錯誤送 L3，不可 KeyError。（Task 7 測試 `test_unknown_object_returns_failure`）
3. 子目標含參考 domain 沒有的 predicate → 驗證時該 literal 以「相信狀態」判定，其餘以觀測判定，不可因無法觀測而永遠失敗。（Task 8 測試 `test_unobservable_literal_uses_believed_state`）
4. 手上拿著物件時移動房間 → 觀測器對被拿著的物件只輸出 `agent_has_item`、不輸出 `item_at`（與參考 domain 語意一致），放下後 `item_at` 為放下處的房間。（Task 6 測試 `test_held_item_follows_agent`）
5. 同類物件多個時，名稱在多次 reset 間必須穩定（依 objectId 排序）。（Task 4 測試 `test_names_stable_across_order`）

---

## 檔案結構

```
scripts/probe_procthor.py            Task 1   GPU 機器上探測 ProcTHOR 物件與狀態行為
closed_loop/__init__.py              Task 2
closed_loop/pddl_io.py               Task 2   PDDL 解析、grounding、狀態運算、problem 輸出
closed_loop/planning.py              Task 3   PlanResult、BFSPlanner（測試用）、FDPlanner（真）
data/pddl/domain/thor_{dining,clean,laundry}_domain.pddl   Task 4 參考 domain
data/example.py（末尾新增 THOR_* 條目）                      Task 4
closed_loop/naming.py                Task 4   NameMap
sim/__init__.py, sim/interface.py    Task 5   StepResult、Room、SimInterface、room_of
sim/fake_sim.py                      Task 5   FakeSim
sim/procthor_sg.py                   Task 5   rooms_from_house、build_scene_graph
closed_loop/observer.py              Task 6   observe、sync_init
closed_loop/executor.py              Task 7   check_alignment、Executor、ActionOutcome
closed_loop/verifier.py              Task 8   FailureType、classify_plan_failure、literal 驗證、explicit_cause
closed_loop/prompts.py               Task 9   回饋模板、L3／CAPE 提示與解析
closed_loop/llm_client.py            Task 9   LLMClient、FakeLLM
closed_loop/recovery.py              Task 10  EpisodeContext、RecoveryConfig、EpisodeResult、run_closed_loop
closed_loop/baselines.py             Task 11  run_open_loop、run_cape
closed_loop/episodes.py              Task 12  EpisodeSpec、make_episodes、gt_problem
closed_loop/delta_stages.py          Task 13  run_stages（複製 delta.py Stage 1–4 邏輯）、快取
sim/thor_sim.py                      Task 14  ThorSim（GPU 機器）
delta_closed_loop.py                 Task 14  入口
scripts/run_closed_loop.sh           Task 14
tests/...                            各 Task
```

---

### Task 1：ProcTHOR 探測腳本（先交給使用者在 GPU 機器上跑）

**Files:**
- Create: `scripts/probe_procthor.py`
- Create: `requirements-closed-loop.txt`

**Interfaces:**
- Produces: 輸出 JSON `result/probe/probe.json`，鍵：`object_types`（所有房屋出現過的 objectType → 出現房屋數）、`checks`（每項行為測試 → `{"ok": bool, "error": str}`，鍵固定為 `PickupObject`、`PutObject_DiningTable`、`PutObject_GarbageCan`、`OpenObject`、`CloseObject`、`DirtyObject`、`Faucet_cleans`、`CleanObject`）、`sample_house_ids`。以及 `tests/fixtures/procthor_house_sample.json`、`tests/fixtures/procthor_metadata_sample.json`（第一棟房屋的 house JSON 與 reset 後的 `event.metadata`）。

- [ ] **Step 1：寫 `requirements-closed-loop.txt`**：`ai2thor>=5.0`、`prior`、`pytest`。
- [ ] **Step 2：寫 `scripts/probe_procthor.py`**，參數 `--n-houses`（預設 50）、`--split`（預設 `train`）、`--out`（預設 `result/probe`）。以 `prior.load_dataset("procthor-10k")` 載入，對前 n 棟房屋各 `Controller(scene=house, platform=CloudRendering)` reset 一次，統計 objectType；並在第一棟含所需物件的房屋上依序測試並記錄：`PickupObject`（不加 `forceAction`）、`PutObject` 到 `DiningTable`、`PutObject` 到 `GarbageCan`、`OpenObject`／`CloseObject` 一個 openable 容器、`DirtyObject` 一個 dirtyable 物件、把它放進 `SinkBasin` 後 `ToggleObjectOn` 該水槽的 `Faucet` 看 `isDirty` 是否變 False、`CleanObject`。需要的類型清單：`Plate, Fork, ButterKnife, Spoon, Cup, Candle, DiningTable, GarbageCan, TissueBox, Newspaper, Bowl, Mug, SinkBasin, Faucet, Cloth, Towel, LaundryHamper, Bed`。
- [ ] **Step 3：本機只做語法檢查**：Run `python -m py_compile scripts/probe_procthor.py`，Expected：無輸出、exit 0。
- [ ] **Step 4：Commit** `git add scripts/probe_procthor.py requirements-closed-loop.txt && git commit -m "Add ProcTHOR probe script"`
- [ ] **Step 5：通知使用者**在 GPU 機器跑 `python scripts/probe_procthor.py`，並把 `result/probe/probe.json` 與兩個 fixture 檔 commit 回分支。收到前，後續 Task 用手寫 fixture（Task 5 定義）。收到後若某物件類型不存在，依驗收文件 §A 的替換規則調整 Task 4 的 domain 與 Task 12 的 episode 產生器。

---

### Task 2：PDDL 解析與狀態運算

**Files:**
- Create: `closed_loop/__init__.py`（空）、`closed_loop/pddl_io.py`
- Create: `tests/__init__.py`（空）、`tests/conftest.py`（把 repo root 加入 `sys.path`）、`pytest.ini`（`testpaths = tests`）
- Test: `tests/test_pddl_io.py`

**Interfaces:**
- Produces（全部在 `closed_loop/pddl_io.py`）：
  - `Atom = Tuple[str, ...]`，例：`("item_on", "plate_1", "diningtable_1")`
  - `@dataclass Literal: positive: bool; atom: Atom`
  - `@dataclass Action: name: str; params: List[Tuple[str, str]]; pre: List[Literal]; add: List[Atom]; delete: List[Atom]`（參數與 atom 內的變數保留 `?x` 形式）
  - `@dataclass Domain: name: str; types: List[str]; predicates: Dict[str, int]; actions: Dict[str, Action]`
  - `@dataclass Problem: name: str; domain: str; objects: Dict[str, str]; init: Set[Atom]; goal: List[Literal]`
  - `class PDDLParseError(Exception)`、`class UnsupportedPDDL(PDDLParseError)`
  - `parse_domain(text: str) -> Domain`
  - `parse_problem(text: str) -> Problem`
  - `parse_goal(text: str) -> List[Literal]`（輸入為 `(:goal ...)` 字串，DELTA 子目標格式）
  - `ground(action: Action, args: Sequence[str]) -> Tuple[List[Literal], List[Atom], List[Atom]]`
  - `unmet(literals: Sequence[Literal], state: Set[Atom]) -> List[Literal]`
  - `apply(action: Action, args: Sequence[str], state: Set[Atom]) -> Set[Atom]`（先刪後加）
  - `parse_action_str(s: str) -> Tuple[str, List[str]]`（`"(pick robot plate_1 kitchen_1)"` 或 `"pick(robot:agent,...)"` 皆可；後者為 pddlgym `pddl_str()` 格式，型別後綴要去掉）
  - `render_problem(p: Problem) -> str`：輸出含 DELTA 標記行 `    ; Begin objects`／`    ; End objects`／`    ; Begin init`／`    ; End init`／`    ; Begin goal`／`    ; End goal`，使 `utils/utils.py` 的函式可用。

- [ ] **Step 1：寫失敗測試** `tests/test_pddl_io.py`：
  - `test_parse_delta_dining_domain`：讀 `data/pddl/domain/dining_domain.pddl`，`d.name == "dining"`，`set(d.actions) == {"goto","pick","drop","place_on"}`，`d.predicates["item_on"] == 2`，`d.actions["pick"].params[1] == ("?i","item")`，`Literal(False, ("agent_loaded","?a")) in d.actions["pick"].pre`。
  - `test_parse_delta_problem_roundtrip`：讀 `data/pddl/problem/parole_dining_problem.pddl`，`("item_on","plate","dining_table")` 在 `p.goal` 的 atom 中；`parse_problem(render_problem(p)) == p`。
  - `test_parse_goal_single_and_and`：`parse_goal("(:goal\n (item_on fork dining_table)\n)") == [Literal(True, ("item_on","fork","dining_table"))]`；`(:goal (and (a x) (not (b y))))` 得兩個 literal、第二個 `positive=False`。
  - `test_ground_and_apply_pick`：以 dining domain，state 含 `agent_at robot kitchen`、`item_at plate kitchen`、`item_accessible plate`、`item_pickable plate`；`unmet(pre, state) == []`；apply 後含 `agent_has_item robot plate`、不含 `item_at plate kitchen`。
  - `test_unsupported_raises`：含 `(forall` 的 precondition → `UnsupportedPDDL`。
  - `test_parse_action_str_both_formats`：`"(pick robot plate kitchen)"` 與 `"pick(robot:agent,plate:item,kitchen:room)"` 都得 `("pick", ["robot","plate","kitchen"])`。
- [ ] **Step 2：Run** `pytest tests/test_pddl_io.py -v`，Expected：FAIL（`ModuleNotFoundError: closed_loop.pddl_io`）。
- [ ] **Step 3：實作 `closed_loop/pddl_io.py`**：手寫 s-expression tokenizer（去掉 `;` 註解、小寫化），支援 `:requirements`、typed `:types`／`:objects`／`:parameters`、`and`、`not`、無參數 atom；遇 `forall`／`exists`／`when`／`or`／`imply` 丟 `UnsupportedPDDL`。`(not(x))` 這種無空白寫法要能解析（DELTA 原檔如此）。
- [ ] **Step 4：Run** `pytest tests/test_pddl_io.py -v`，Expected：6 passed。
- [ ] **Step 5：Commit** `git add closed_loop tests pytest.ini && git commit -m "Add PDDL parser and state ops"`

---

### Task 3：規劃器包裝

**Files:**
- Create: `closed_loop/planning.py`
- Test: `tests/test_planning.py`

**Interfaces:**
- Consumes：`pddl_io.parse_domain/parse_problem/ground/unmet/apply`
- Produces：
  - `@dataclass PlanResult: plan: Optional[List[str]]; exit_code: int; err_msg: str; time: float`；`plan` 每步為 `"(name arg1 arg2 ...)"`；`exit_code` 沿用 `planner.py` 語意：1 成功、2 無解／其他、3 超時、4 參數錯、5 predicate 未定義、6 寫檔錯。
  - `class Planner(Protocol): def solve(self, domain_text: str, problem_text: str, max_time: float) -> PlanResult`
  - `class BFSPlanner`：純 Python 廣度優先、型別感知 grounding；解析錯誤回 `exit_code=5`、`err_msg` 為例外訊息；超過 `max_states`（建構參數，預設 200000）或 `max_time` 回 `exit_code=3`；無解回 2。
  - `class FDPlanner`：函式內 import `pddlgym`、`pddlgym_planners.fd.FD`；把 domain／problem 寫入 pddlgym 目錄（沿用 `planner.export_domain_to_pddlgym`／`export_problem_to_pddlgym`／`register_new_pddlgym_env` 的作法，domain 名用 `"cl" + 原名`，避免與原版衝突），例外分類同 `planner.query_pddlgym`。

- [ ] **Step 1：寫失敗測試**：
  - `test_bfs_solves_single_subgoal`：用 dining domain + parole problem，把 goal 換成 `(item_on fork dining_table)`，`exit_code == 1`，plan 最後一步以 `(place_on` 開頭且含 `fork`；逐步 `apply` 後 goal 滿足。
  - `test_bfs_unsolvable_returns_2`：goal 為 init 裡不存在物件可達成的 `(item_on dining_table fork)` → `exit_code == 2`。
  - `test_bfs_parse_error_returns_5`：problem 引用未宣告 predicate → `exit_code == 5`。
  - `test_fd_planner_matches_bfs`：`pytest.importorskip("pddlgym")`；同 test 1 用 `FDPlanner`，`exit_code == 1`。
- [ ] **Step 2：Run** `pytest tests/test_planning.py -v`，Expected：FAIL（import error）。
- [ ] **Step 3：實作 `closed_loop/planning.py`**。BFS 狀態以 `frozenset` 存，只 ground 型別相符的參數組合。
- [ ] **Step 4：Run** `pytest tests/test_planning.py -v`，Expected：3 passed、1 skipped（容器內無 pddlgym）。
- [ ] **Step 5：Commit** `git commit -m "Add planner wrappers"`（add 兩個檔）。

---

### Task 4：參考 THOR domain、example 條目、名稱對應

**Files:**
- Create: `data/pddl/domain/thor_dining_domain.pddl`、`thor_clean_domain.pddl`、`thor_laundry_domain.pddl`
- Modify: `data/example.py`（末尾新增 `THOR_DINING`、`THOR_CLEAN`、`THOR_LAUNDRY`，並在 `get_example` 的對應表加入鍵 `"thor_dining"`、`"thor_clean"`、`"thor_laundry"`）
- Create: `closed_loop/naming.py`
- Test: `tests/test_thor_domains.py`、`tests/test_naming.py`

**Interfaces:**
- 參考 domain 共同內容（三檔都有，格式仿 DELTA：含 `; Begin types`／`; Begin predicates`／`; Begin actions` 等標記行）：
  - types：`agent room item`
  - 共同 predicates：`agent_at(a,r) item_at(i,r) neighbor(r1,r2) item_pickable(i) item_accessible(i) agent_loaded(a) agent_has_item(a,i) item_openable(i) item_open(i) item_in(i,c) item_inside(i)`
  - 共同 actions（pre → eff）：
    - `goto(a r1 r2)`：`agent_at a r1, neighbor r1 r2` → `+agent_at a r2, -agent_at a r1`
    - `pick(a i r)`：`agent_at a r, item_at i r, item_accessible i, item_pickable i, not item_inside i, not agent_loaded a` → `+agent_loaded a, +agent_has_item a i, -item_at i r`（同 DELTA 原版語意：被拿著的物件不在任何房間，放下時加回）
    - `drop(a i r)`：`agent_at a r, agent_has_item a i` → `+item_at i r, -agent_loaded a, -agent_has_item a i`
    - `open(a c r)`：`agent_at a r, item_at c r, item_openable c, not item_open c, not agent_loaded a` → `+item_open c`
    - `close(a c r)`：`agent_at a r, item_at c r, item_open c, not agent_loaded a` → `-item_open c`
    - `pick_from(a i c r)`：`agent_at a r, item_at c r, item_in i c, item_open c, item_pickable i, not agent_loaded a` → `+agent_loaded a, +agent_has_item a i, -item_in i c, -item_inside i, -item_at i r`
  - dining 專屬：predicates `item_on(i1,i2) item_is_dining_table(i)`；action `place_on(a i1 i2 r)`：`agent_at a r, item_at i2 r, item_is_dining_table i2, agent_has_item a i1` → `+item_on i1 i2, +item_at i1 r, -agent_loaded a, -agent_has_item a i1`
  - clean 專屬：predicates `item_dirty(i) item_is_sink(i) item_is_rubbish_bin(i)`；actions `dispose(a i1 i2 r)`：`agent_at a r, item_at i2 r, item_is_rubbish_bin i2, agent_has_item a i1` → `+item_in i1 i2, +item_inside i1, +item_at i1 r, -agent_loaded a, -agent_has_item a i1`；`wash(a i1 i2 r)`：`agent_at a r, item_at i2 r, item_is_sink i2, agent_has_item a i1, item_dirty i1` → `-item_dirty i1`
  - laundry 專屬：predicates `item_dirty(i) item_is_sink(i) item_on(i1,i2) item_is_laundry_target(i)`；actions `wash` 同上、`place_on(a i1 i2 r)` 同 dining 但前置條件改 `item_is_laundry_target i2`
- `THOR_*` 條目欄位同既有 `DINING`：`scene`（空 list，ProcTHOR 不用）、`add_obj`、`add_act`（每個專屬動作一句自然語言，格式仿既有）、`goal`、`gt_cost`（`{}`）、`item_keep`、`subgoal`、`subgoal_pddl`、`env_state`。`goal` 文字：
  - dining：`"Set up the dining table: place a plate, a fork, a butter knife, a spoon and a cup on the dining table. Also bring a candle to the dining table."`
  - clean：`"Dispose of the rubbish lying around the house into a garbage can, and wash every dirty plate, bowl and mug in a sink."`
  - laundry：`"Wash the dirty cloths in a sink and put them on the laundry hamper in the bedroom."`
- `closed_loop/naming.py`：
  - `class NameMap: def __init__(self, objects: List[dict], rooms: List[str] = ()); to_pddl(object_id: str) -> str; to_thor(name: str) -> str; type_of(name: str) -> str; names() -> List[str]`；`objects` 為 THOR metadata 物件 dict（至少含 `objectId`、`objectType`）；未知名稱丟 `KeyError`。

- [ ] **Step 1：寫失敗測試**：
  - `test_thor_domains_parse`（parametrize 三個 domain）：`parse_domain` 成功；共同 actions 與共同 predicates 全部存在；dining 有 `place_on`、clean 有 `dispose`／`wash`、laundry 有 `wash`／`place_on`。
  - `test_thor_domains_solvable_open_then_pick`：clean domain，手寫小 problem：`mug_1` 在 `cabinet_1` 內（`item_in`、`item_inside`）、cabinet 關著、`mug_1` dirty、`sinkbasin_1` 在 kitchen；goal `(not (item_dirty mug_1))`；`BFSPlanner` 解出的計畫依序含 `open`、`pick_from`、`wash`。
  - `test_thor_examples_registered`：`example.get_example("thor_dining")["goal"]` 等於上面字串；三個條目都有 `subgoal_pddl` 且每個能被 `parse_goal` 解析。
  - `test_names_stable_across_order`：兩個 `Plate`（objectId `Plate|1|2|3`、`Plate|0|0|0`）不論輸入順序，`Plate|0|0|0` 都對應 `plate_1`。
  - `test_namemap_roundtrip_and_unknown`：`to_thor(to_pddl(x)) == x`；`to_thor("ghost_9")` 丟 `KeyError`。
- [ ] **Step 2：Run** `pytest tests/test_thor_domains.py tests/test_naming.py -v`，Expected：FAIL。
- [ ] **Step 3：寫三個 domain 檔、`data/example.py` 條目、`closed_loop/naming.py`。**（`get_example` 若是 if/elif 結構就新增分支；不改既有分支。）
- [ ] **Step 4：Run** 同上，Expected：全部 passed；另跑 `git diff --stat data/pddl/domain/dining_domain.pddl delta.py planner.py prompt.py` 應無輸出。
- [ ] **Step 5：Commit** `git commit -m "Add THOR reference domains, examples and name map"`

---

### Task 5：模擬器介面、FakeSim、ProcTHOR 場景圖

**Files:**
- Create: `sim/__init__.py`、`sim/interface.py`、`sim/fake_sim.py`、`sim/procthor_sg.py`
- Create: `tests/fixtures/mini_house.json`（手寫：3 房 kitchen／livingroom／bedroom，2 道門 kitchen–livingroom、livingroom–bedroom）、`tests/fixtures/mini_metadata.json`（手寫：物件含 `Plate`×2、`Fork`、`Cup`、`DiningTable`、`Cabinet`（openable、關著、內含 `Mug`）、`SinkBasin`、`Faucet`、`GarbageCan`、`TissueBox`、`Cloth`（dirty）、`LaundryHamper`；欄位：`objectId objectType position{x,y,z} pickupable receptacle openable isOpen dirtyable isDirty isPickedUp parentReceptacles receptacleObjectIds toggleable isToggled`）
- Test: `tests/test_fake_sim.py`、`tests/test_procthor_sg.py`

**Interfaces:**
- `sim/interface.py`：
  - `@dataclass Room: name: str; polygon: List[Tuple[float, float]]`（x,z）
  - `@dataclass StepResult: success: bool; error: str; action: str`
  - `class SimInterface(Protocol)`：`reset(setup: List[dict]) -> None`（setup 為 THOR 動作 dict 清單，例 `{"action":"DirtyObject","objectId":...}`）、`step(action: str, **kwargs) -> StepResult`、`objects() -> List[dict]`、`agent() -> dict`（`position`、`rotation`、`heldObjectId` 或 None）、`reachable_positions() -> List[dict]`、`rooms() -> List[Room]`、`neighbors() -> List[Tuple[str, str]]`
  - `room_of(x: float, z: float, rooms: List[Room]) -> Optional[str]`（點在多邊形內，ray casting）
- `sim/fake_sim.py`：`class FakeSim(SimInterface)`，建構 `FakeSim(house: dict, metadata: dict)`；支援動作 `Teleport(position, rotation)`、`PickupObject(objectId)`、`PutObject(objectId)`（放進／放上指定 receptacle）、`OpenObject`、`CloseObject`、`ToggleObjectOn`、`ToggleObjectOff`、`DirtyObject`、`CleanObject`；失敗規則與錯誤字串：手上已有物 `"Agent hand is full"`、距 agent >1.5m `"object not visible or too far"`、在關閉容器內 `"object not visible or too far"`、非 pickupable `"object not pickupable"`；Faucet 開啟時，同房間 SinkBasin 內的 dirty 物件變乾淨。`inject_failure(action: str, times: int, error: str)`：接下來前 `times` 次該動作直接失敗。
- `sim/procthor_sg.py`：
  - `rooms_from_house(house: dict) -> Tuple[List[Room], List[Tuple[str, str]]]`（room 名依 Global Constraints 規則；neighbor 雙向都列）
  - `build_scene_graph(name: str, rooms: List[Room], neighbors, objects: List[dict], names: NameMap) -> dict`：輸出與 `data/scene_graph.py` 相同結構 `{"name", "rooms": {room: {"items": {item: {"accessible","affordance","state"}}, "neighbor": [...]}}}`；affordance 由 `pickupable→["pick","drop"]`、`openable→["open","close"]`、`receptacle→["place_on"]` 合併；`state` 為 `"dirty"`／`"clean"`（dirtyable）、`"open"`／`"closed"`（openable）、否則 `"free"`；`accessible` 一律 True（可及性由 `item_inside` 表達）。

- [ ] **Step 1：寫失敗測試**：
  - `test_room_of_polygon`；`test_rooms_from_house_neighbors_symmetric`（`("kitchen_1","livingroom_1")` 與反向都在）。
  - `test_build_scene_graph_matches_delta_helpers`：輸出能被 `data.scene_graph.extract_accessible_items_from_sg` 與 `prune_sg_with_item(sg, ["plate_1","diningtable_1"])` 處理不丟例外；`sg["rooms"]["kitchen_1"]["items"]["mug_1"]["state"] == "dirty"`（fixture 設定）。
  - `test_fake_pick_fails_when_far` → error `"object not visible or too far"`；`test_fake_pick_fails_hand_full`；`test_fake_pick_inside_closed_cabinet_fails_then_succeeds_after_open`；`test_fake_faucet_cleans_items_in_sink`；`test_inject_failure_consumed`（前 1 次失敗、第 2 次成功）。
- [ ] **Step 2：Run** `pytest tests/test_fake_sim.py tests/test_procthor_sg.py -v`，Expected：FAIL。
- [ ] **Step 3：實作三個模組與兩個 fixture。**
- [ ] **Step 4：Run** 同上，Expected：全部 passed。
- [ ] **Step 5：Commit** `git commit -m "Add sim interface, FakeSim and ProcTHOR scene graph"`

---

### Task 6：觀測器與狀態同步

**Files:**
- Create: `closed_loop/observer.py`
- Test: `tests/test_observer.py`

**Interfaces:**
- Consumes：`SimInterface`、`NameMap`、`room_of`、`Domain`、`Problem`
- Produces：
  - `OBSERVED_PREDICATES = {"agent_at","item_at","agent_has_item","agent_loaded","item_on","item_in","item_inside","item_open","item_dirty"}`
  - `observe(sim: SimInterface, names: NameMap) -> Set[Atom]`：`item_on(i,r)` 與 `item_in(i,c)` 都由 `parentReceptacles` 推得——receptacle 為 openable 者產生 `item_in`+`item_inside`，否則產生 `item_on`；`item_open` 只對 openable 物件；`item_dirty` 只對 dirtyable 且 `isDirty`。被拿著的物件不輸出 `item_at`（與參考 domain 中 pick 刪除 `item_at` 一致）。只輸出 `NameMap` 中有名字的物件。
  - `@dataclass SyncReport: replaced: Set[str]; kept: Set[str]; removed: Set[Atom]; added: Set[Atom]`
  - `sync_init(old_init: Set[Atom], observed: Set[Atom], llm_domain: Domain, ref_domain: Domain) -> Tuple[Set[Atom], SyncReport]`：predicate p 若 `p in OBSERVED_PREDICATES and p in llm_domain.predicates and p in ref_domain.predicates` → old 中 p 的 atom 全移除、換成 observed 中 p 的 atom；其餘 atom 原樣保留（列入 `kept`）。

- [ ] **Step 1：寫失敗測試**：`test_observe_initial_fixture`（agent 在 kitchen、`item_in mug_1 cabinet_1`、`item_inside mug_1`、`item_dirty cloth_1`、`item_on plate_1 diningtable_1`）；`test_held_item_follows_agent`（pick 後 teleport 到 livingroom：有 `agent_has_item robot plate_1`、沒有任何 `item_at plate_1 *`；`DropHandObject` 後有 `item_at plate_1 livingroom_1`）；`test_sync_replaces_only_shared_observed`（llm domain 少宣告 `item_dirty` → `item_dirty` 的舊 atom 保留、`agent_at` 被換成觀測值；`neighbor` 保留）。
- [ ] **Step 2：Run** `pytest tests/test_observer.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。**
- [ ] **Step 4：Run**，Expected：3 passed。
- [ ] **Step 5：Commit** `git commit -m "Add observer and init sync"`

---

### Task 7：執行器與 domain 對齊檢查

**Files:**
- Create: `closed_loop/executor.py`
- Test: `tests/test_executor.py`

**Interfaces:**
- Consumes：`SimInterface`、`NameMap`、`Room`、`Domain`、`parse_action_str`
- Produces：
  - `TRANSLATABLE = {"goto": 3, "pick": 3, "drop": 3, "open": 3, "close": 3, "pick_from": 4, "place_on": 4, "dispose": 4, "wash": 4}`（動作名 → 參數數量）
  - `check_alignment(llm_domain: Domain, ref_domain: Domain) -> List[str]`：回傳不一致描述清單，空 list 代表對齊；規則：LLM domain 的每個 action 必須在 `TRANSLATABLE` 且參數數量相同，且也在 `ref_domain.actions`。
  - `@dataclass ActionOutcome: success: bool; thor_error: str; thor_actions: List[str]; pddl_action: str`
  - `class Executor: __init__(self, sim, names, rooms); run(self, pddl_action: str, attempt: int = 0) -> ActionOutcome`
  - 翻譯：`goto` → Teleport 到目標房間內、距房間多邊形重心第 `attempt+1` 近的 reachable position；`pick`／`pick_from` → `approach(obj, attempt)` 後 `PickupObject`；`drop` → 原地 `PutObject` 到當前房間的地板等效處理（FakeSim／ThorSim 都提供 `DropHandObject`）；`place_on`／`dispose` → approach 目標 receptacle 後 `PutObject`；`open`／`close` → approach 後 `OpenObject`／`CloseObject`；`wash` → approach 同房間 `SinkBasin` → `PutObject` → `ToggleObjectOn` 該房間 `Faucet` → `ToggleObjectOff` → `PickupObject` 取回。`approach(obj, attempt)`：當前房間內距物件第 `attempt+1` 近的 reachable position，rotation 的 y 朝向物件（`degrees(atan2(dx, dz))`，取最接近的 90 倍數）。任一 THOR 動作失敗即停並回傳該錯誤。名稱不在 `NameMap` → 不呼叫模擬器，回 `ActionOutcome(False, "unknown object <name>", [], pddl_action)`。
  - FakeSim 需補 `DropHandObject`（Task 5 檔案內加）。

- [ ] **Step 1：寫失敗測試**：`test_alignment_ok_for_reference_domain`（三個參考 domain 對自己 → `[]`）；`test_alignment_detects_renamed_action`（把 `place_on` 改名 `put` → 回傳非空）；`test_goto_then_pick_succeeds_on_fake`；`test_pick_far_object_attempt0_fails_attempt1_succeeds`（fixture 安排最近位置看不到、第二近看得到——在 FakeSim fixture 內以 `inject_failure` 達成即可）；`test_unknown_object_returns_failure`；`test_wash_cleans_cloth`。
- [ ] **Step 2：Run** `pytest tests/test_executor.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。**
- [ ] **Step 4：Run**，Expected：6 passed。
- [ ] **Step 5：Commit** `git commit -m "Add executor and domain alignment check"`

---

### Task 8：驗證與失敗分類

**Files:**
- Create: `closed_loop/verifier.py`
- Test: `tests/test_verifier.py`

**Interfaces:**
- Produces：
  - `class FailureType(Enum): EXECUTION="execution"; INFEASIBLE="infeasible"; PDDL_ERROR="pddl_error"; DOMAIN_MISMATCH="domain_mismatch"`
  - `classify_plan_failure(exit_code: int) -> FailureType`：2、3 → INFEASIBLE；4、5、6 → PDDL_ERROR。
  - `goal_unmet(goal: List[Literal], observed: Set[Atom], believed: Set[Atom]) -> List[Literal]`：predicate 在 `OBSERVED_PREDICATES` 者對 observed 判定，否則對 believed 判定。
  - `explicit_cause(outcome: ActionOutcome, llm_domain: Domain, observed: Set[Atom]) -> str`：格式 `"<thor_error>"`，若 grounding 後有不成立前置條件再接 `"; unmet preconditions: (p a b), (not (q c))"`；動作名不在 domain 時只回 `thor_error`。

- [ ] **Step 1：寫失敗測試**：`test_classify_exit_codes`（2,3,4,5,6 各自）；`test_goal_unmet_observed`；`test_unobservable_literal_uses_believed_state`（goal 含 `item_is_dining_table x`：observed 沒有、believed 有 → 視為滿足）；`test_explicit_cause_lists_unmet_preconditions`（pick 時手上有物 → 字串含 `"Agent hand is full"` 與 `"(not (agent_loaded robot))"`）。
- [ ] **Step 2：Run** `pytest tests/test_verifier.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。**
- [ ] **Step 4：Run**，Expected：4 passed。
- [ ] **Step 5：Commit** `git commit -m "Add verifier and failure classification"`

---

### Task 9：提示、解析與 LLM 包裝

**Files:**
- Create: `closed_loop/prompts.py`、`closed_loop/llm_client.py`
- Test: `tests/test_prompts.py`

**Interfaces:**
- `prompts.py`：
  - `class FeedbackLevel(Enum): SUCCESS="success"; IMPLICIT="implicit"; EXPLICIT="explicit"`
  - `failure_text(level, action_name: str, objects: List[str], cause: str) -> str`，固定模板：
    - SUCCESS：`"Task failed."`
    - IMPLICIT：`"I cannot {action_name} {objects以空白連接}."`
    - EXPLICIT：`"I cannot {action_name} {objects以空白連接}, because {cause}."`
  - `FEW_SHOT_REPLAN: List[Tuple[str, str]]`、`FEW_SHOT_CAPE: List[Tuple[str, str]]`：各 3 組（失敗描述 → 正確輸出），內容用 THOR dining／clean 情境，至少一組是「物件在關閉櫃子內」、一組「手上已有物」。
  - `replan_prompt(goal_nl: str, observed_init: List[str], completed: List[str], remaining: List[str], failure: str, predicates: str, few_shot: bool, allow_problem_fix: bool) -> Tuple[str, str]`（content, prompt）；要求輸出：每個剩餘子目標用 ``` 包住的 `(:goal ...)`；`allow_problem_fix=True` 時另說明可輸出 ``` 包住的 `(:objects ...)`。
  - `parse_replan(response: str) -> Tuple[List[str], Optional[str]]`：子目標沿用 `llm.llm_utils.export_subgoal_list`（函式內 import，該模組無重依賴可直接 import）；第二項為 `(:objects ...)` 區塊或 None。
  - `cape_prompt(goal_nl: str, executed: List[str], failed_action: str, failure: str, actions_desc: str, few_shot: bool) -> Tuple[str, str]`；`parse_cape(response: str) -> List[str]`：抓所有 ``` 區塊內形如 `(name args...)` 的行。
- `llm_client.py`：
  - `class LLMClient: __init__(self, model); ask(self, content: str, prompt: str) -> str`；用 `model.init_prompt_chain(content, prompt)` + `model.query_msg_chain()`；累計 `calls: int`、`tokens: int`（`model.count_tokens(prompt)+count_tokens(response)`）、`seconds: float`。
  - `class FakeLLM`：`__init__(self, responses: List[str])`，依序回傳，用完丟 `RuntimeError("FakeLLM exhausted")`；實作與 `LLMClient` 相同的 `ask` 與三個計數屬性。

- [ ] **Step 1：寫失敗測試**：`test_failure_text_templates`（三個模板逐字比對，物件 `["robot","mug_1","kitchen_1"]`）；`test_replan_prompt_contains_parts`（含 goal、每行 init、`failure`、`few_shot=True` 時含 FEW_SHOT_REPLAN 第一組的輸入）；`test_parse_replan_two_goals_and_objects`；`test_parse_cape_actions`；`test_fake_llm_counts_and_exhausts`。
- [ ] **Step 2：Run** `pytest tests/test_prompts.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。**
- [ ] **Step 4：Run**，Expected：5 passed。
- [ ] **Step 5：Commit** `git commit -m "Add CAPE-style prompts, parsers and LLM client"`

---

### Task 10：分層回復控制器（主方法）

**Files:**
- Create: `closed_loop/recovery.py`
- Test: `tests/test_recovery.py`（共用 helper 放 `tests/helpers.py`：`make_context(domain="thor_dining", subgoals=[...], llm_responses=[...], fails=[...])`，以 mini fixture + 參考 domain 當 LLM domain + `BFSPlanner` + `FakeLLM` 組出 `EpisodeContext`）

**Interfaces:**
- Consumes：Task 2–9 全部
- Produces：
  - `@dataclass RecoveryConfig: tiers: FrozenSet[int] = frozenset({1,2,3}); max_retries: int = 2; max_replans: int = 2; max_redecomp: int = 3; feedback: FeedbackLevel = FeedbackLevel.EXPLICIT; few_shot: bool = True; plan_time: float = 60.0`
  - `@dataclass EpisodeContext: sim; executor: Executor; names: NameMap; planner: Planner; llm; llm_domain_text: str; ref_domain: Domain; problem: Problem; subgoals: List[str]; goal_nl: str; gt_goal: List[Literal]; log: List[dict]`（`log` 由函式追加事件 dict。事件名固定，驗收文件會檢查：`{"event":"plan","subgoal","exit_code","plan"}`、`{"event":"action","pddl","thor_actions","success","error"}`、`{"event":"failure","type","tier"}`、`{"event":"sync","removed","added","kept"}`（atom 以字串列出）、`{"event":"llm_prompt","content","prompt"}`、`{"event":"llm_response","text"}`、`{"event":"final_observation","state"}`）
  - `@dataclass EpisodeResult: success: bool; domain_error: bool; subgoals_total: int; subgoals_completed: int; failures: Dict[str, int]（鍵為 FailureType.value）; tier_triggered: Dict[int, int]; tier_succeeded: Dict[int, int]; llm_calls: int; llm_tokens: int; llm_seconds: float;（三者只計回復／CAPE 的 LLM 呼叫，Stage 1–4 另記於 `stages.json`） plan_seconds: float; actions_executed: int; all_actions_succeeded: bool`
  - `run_closed_loop(ctx: EpisodeContext, cfg: RecoveryConfig) -> EpisodeResult`
- 演算法（spec §6.5 的精確化）：
  1. `check_alignment` 非空 → 回傳 `domain_error=True, success=False`，不執行任何動作。
  2. `believed = problem.init`。逐一處理 `ctx.subgoals`（list 可被 L3 替換為新的剩餘清單）。
  3. 對子目標 sg：`planner.solve(llm_domain_text, render_problem(problem with init=believed, goal=parse_goal(sg)))`。失敗 → `classify_plan_failure` → 若 3 在 tiers 走 L3，否則 episode 失敗。
  4. 逐步執行計畫；每步成功就 `believed = apply(...)`。失敗時：
     - L1（若啟用）：同一動作 `attempt=1..max_retries` 重跑；成功則繼續。
     - L2（若啟用，且 L2 次數未達 `max_replans`）：`believed, _ = sync_init(believed, observe(...), ...)`，重新規劃同一 sg，從新計畫第一步開始。
     - L3（若啟用，且未達 `max_redecomp`）：同步狀態；以 `failure_text(cfg.feedback, ...)`（cause 用 `explicit_cause`）組 `replan_prompt`，`allow_problem_fix = failure 類型為 PDDL_ERROR`；`parse_replan` 得新剩餘子目標，若為空 list 則記一次 L3 失敗並再升級（Review Focus 1）；若有 `(:objects)` 則替換 `problem.objects`。用新清單取代剩餘子目標，從頭處理。
     - 全部層級用完 → episode 失敗。
  5. 子目標計畫跑完後：`goal_unmet(parse_goal(sg), observe(...), believed)` 非空 → 視為 EXECUTION 失敗，從 L2 開始處理。
  6. 所有子目標完成後：`success = not goal_unmet(ctx.gt_goal, observe(...), believed)`。
  - 每次觸發／成功某層分別在 `tier_triggered`／`tier_succeeded` 加 1；每次同步把 `SyncReport` 寫入 log。

- [ ] **Step 1：寫失敗測試**：
  - `test_no_failure_success_no_llm`：dining 兩個子目標，無注入失敗 → `success`、`llm_calls == 0`、`tier_triggered == {}`。
  - `test_l1_retry_fixes_transient_pick_failure`：`inject_failure("PickupObject", 1, ...)` → success、`tier_succeeded[1] == 1`、`llm_calls == 0`。
  - `test_l2_replans_after_closed_cabinet`：clean 情境，LLM 的 init 錯把 mug 寫成在 kitchen 地上（無 `item_inside`）→ pick 失敗 L1 用完 → L2 同步後計畫含 `open`、`pick_from` → success、`tier_succeeded[2] == 1`。
  - `test_l3_redecompose_on_infeasible_subgoal`：子目標引用一個無法達成的 literal → L3 呼叫一次，FakeLLM 回傳兩個新子目標 → success、`llm_calls == 1`。
  - `test_l3_unparseable_response_counts_as_attempt`：FakeLLM 先回垃圾字串再回有效答案 → `tier_triggered[3] == 2`、success。
  - `test_only_tier3_ablation`：`tiers={3}`、注入 1 次 pick 失敗 → 不重試、直接 L3。
  - `test_caps_exhausted_fails`：永遠失敗的 pick（`inject_failure(..., 99, ...)`），`max_redecomp=1` → `success=False`，函式正常回傳。
  - `test_domain_mismatch_short_circuits`：LLM domain 把 `pick` 改名 → `domain_error=True`、`actions_executed == 0`。
- [ ] **Step 2：Run** `pytest tests/test_recovery.py -v`，Expected：FAIL。
- [ ] **Step 3：實作 `closed_loop/recovery.py` 與 `tests/helpers.py`。**
- [ ] **Step 4：Run**，Expected：8 passed；再跑 `pytest -q`，Expected：全部 passed（FD 測試 skipped）。
- [ ] **Step 5：Commit** `git commit -m "Add tiered closed-loop recovery controller"`

---

### Task 11：開環 DELTA 與 CAPE baseline

**Files:**
- Create: `closed_loop/baselines.py`
- Test: `tests/test_baselines.py`

**Interfaces:**
- Consumes：`EpisodeContext`、`RecoveryConfig`、`EpisodeResult`（Task 10）
- Produces：
  - `run_open_loop(ctx: EpisodeContext) -> EpisodeResult`：同 DELTA：子目標依序以「預測狀態」規劃（不觀測），全部計畫串接後在模擬器執行，第一個失敗即停；最後以觀測判定 gt_goal。對齊失敗同樣 `domain_error`。
  - `run_cape(ctx: EpisodeContext, cfg: RecoveryConfig) -> EpisodeResult`：同開環先產生計畫；執行時某動作失敗 → `cape_prompt`（回饋程度、few-shot 依 cfg）→ `parse_cape` 得修正動作；每個修正動作的動作名需在 LLM domain、物件需在 `problem.objects`，否則算一次失敗修正；合格者插入失敗動作之前並從第一個修正動作繼續執行；每個失敗動作最多修正 `cfg.max_redecomp` 次（共用上限欄位）；不做 L1／L2、不重拆子目標。`tier_triggered` 用鍵 `3` 記錄修正次數。

- [ ] **Step 1：寫失敗測試**：`test_open_loop_success_without_failures`；`test_open_loop_stops_at_first_failure`（注入一次 pick 失敗 → success False、`actions_executed` 等於失敗前步數＋1）；`test_cape_inserts_corrective_action`（手上有物導致 pick 失敗，FakeLLM 回 ```` ```(drop robot plate_1 kitchen_1)``` ```` → success）；`test_cape_rejects_invalid_correction`（回傳不存在動作 → 計為失敗修正，最後 success False）。
- [ ] **Step 2：Run** `pytest tests/test_baselines.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。**
- [ ] **Step 4：Run**，Expected：4 passed。
- [ ] **Step 5：Commit** `git commit -m "Add open-loop and CAPE baselines"`

---

### Task 12：Episode 產生器與 ground-truth problem

**Files:**
- Create: `closed_loop/episodes.py`
- Test: `tests/test_episodes.py`

**Interfaces:**
- Produces：
  - `@dataclass EpisodeSpec: house_id: str; domain: str; seed: int; setup: List[dict]; goal_nl: str; gt_goal: List[str]`（`gt_goal` 為 atom 字串，如 `"(item_on plate_1 diningtable_1)"`；否定寫 `"(not (item_dirty mug_1))"`）
  - `make_episode(domain: str, house_id: str, objects: List[dict], names: NameMap, rooms: List[Room], seed: int) -> Optional[EpisodeSpec]`：缺必要物件回 None。規則：
    - dining：每種 `Plate, Fork, ButterKnife, Spoon, Cup, Candle` 取 seed 決定的一個（缺 Candle 時略過，其餘任一缺則 None）、目標 DiningTable 取第一張；`gt_goal` 為各物件 `item_on ... diningtable`；setup 空。
    - clean：垃圾候選 `TissueBox, Newspaper` 中隨機 1–2 個，用 `{"action":"PlaceObjectAtPoint"...}` 換到隨機房間的 reachable 點（FakeSim 對此動作只改 position）；dirtyable 的 `Plate/Bowl/Mug` 中隨機 2 個加 `DirtyObject`；`gt_goal`：垃圾 `item_in x garbagecan_k`（任一 GarbageCan，取第一個）、餐具 `not item_dirty`。
    - laundry：`Cloth`／`Towel` 中隨機 1–2 個 `DirtyObject`；目標 `LaundryHamper`（無則 `Bed`）所在臥室；`gt_goal`：`not item_dirty` 與 `item_on x target`。
    - `goal_nl` 用 Task 4 的 `THOR_*["goal"]`。
  - `make_episodes(domain, houses: List[Tuple[str, List[dict], NameMap, List[Room]]], n_per_house: int, seed: int) -> List[EpisodeSpec]`
  - `gt_problem(spec: EpisodeSpec, ref_domain: Domain, init: Set[Atom], objects: Dict[str, str]) -> str`：以觀測 init 與 gt_goal 產生可給 VAL 的 problem（`render_problem`）。
  - `save_episodes(specs, path)`／`load_episodes(path)`（JSON）。

- [ ] **Step 1：寫失敗測試**：`test_same_seed_same_episode`；`test_different_seed_differs`（clean：setup 不同）；`test_missing_required_object_returns_none`；`test_gt_goal_parses_and_unsatisfied_at_start`（對 FakeSim reset(setup) 後的 observe，dining 的 gt_goal 至少一個 literal 不成立）；`test_save_load_roundtrip`。
- [ ] **Step 2：Run** `pytest tests/test_episodes.py -v`，Expected：FAIL。
- [ ] **Step 3：實作（FakeSim 補 `PlaceObjectAtPoint`）。**
- [ ] **Step 4：Run**，Expected：5 passed。
- [ ] **Step 5：Commit** `git commit -m "Add episode generator and ground-truth problems"`

---

### Task 13：DELTA Stage 1–4 重用與快取

**Files:**
- Create: `closed_loop/delta_stages.py`
- Test: `tests/test_delta_stages.py`

**Interfaces:**
- Produces：
  - `@dataclass StageOutputs: domain_text: str; item_keep: List[str]; problem_text: str; subgoals: List[str]; seconds: Dict[str, float]; tokens: int`
  - `run_stages(llm, domain_exp_name: str, domain_qry_name: str, sg_exp: dict, sg_qry: dict, ref_domain_exp_text: str, problem_exp_text: str, goal_qry: str) -> StageOutputs`：照 `delta.py` 的 `--experiment all` 路徑依序呼叫 `prompt.nl_2_pddl_domain`、`prompt.nl_prune_item`、`prompt.sg_2_pddl_problem`、`prompt.decompose_problem_chain`，以同一條 prompt chain（`update_prompt_chain`／`update_prompt_chain_w_response`），解析沿用 `llm_utils`（`export_result` 改寫成回傳字串的本地版本 `_extract_pddl(response) -> str`，邏輯相同）。`llm` 直接用 `llm/llm.py` 的 model 介面（`init_prompt_chain`、`update_prompt_chain`、`query_msg_chain`、`update_prompt_chain_w_response`、`count_tokens`）；測試用 `tests/helpers.py` 新增 `FakeChainModel`（依序回傳 4 個 canned response）。
  - `cache_path(cache_dir: str, model: str, domain: str, house_id: str, episode_seed: int) -> str`；`load_or_run(cache_dir, key..., fn) -> StageOutputs`（JSON 存取）。
  - in-context 範例：查詢 `thor_dining` 用 `thor_laundry` 為範例、`thor_clean` 用 `thor_dining`、`thor_laundry` 用 `thor_clean`；範例場景取 episode 清單之外的固定 house（入口參數 `--example-house`）。

- [ ] **Step 1：寫失敗測試**：`test_run_stages_with_fake_model`（4 個 canned response，含一份 domain、一個 `[...]` 物件清單、一份 problem、兩個 ``` 子目標 → `StageOutputs` 欄位正確、`len(subgoals)==2`）；`test_cache_hit_skips_llm`（第二次 `load_or_run` 不呼叫 fn）；`test_original_delta_untouched`：`subprocess` 跑 `git diff --quiet -- delta.py planner.py prompt.py llm` 回傳 0。
- [ ] **Step 2：Run** `pytest tests/test_delta_stages.py -v`，Expected：FAIL。
- [ ] **Step 3：實作。** `prompt.py` 在模組層 import `utils.utils`、`varname` 等；若 `varname` 未安裝，在 `delta_stages.run_stages` 內延遲 import `prompt`，測試以 `pytest.importorskip("varname")` 保護第一個測試。
- [ ] **Step 4：Run**，Expected：passed（或第一個 skipped，若容器無 varname）。
- [ ] **Step 5：Commit** `git commit -m "Reuse DELTA stages with caching"`

---

### Task 14：ThorSim、入口程式與執行腳本

**Files:**
- Create: `sim/thor_sim.py`、`delta_closed_loop.py`、`scripts/run_closed_loop.sh`
- Modify: `README.md`（末尾新增「Closed-loop re-planning (AI2-THOR)」章節：安裝、探測、執行、輸出說明）
- Test: `tests/test_entry.py`

**Interfaces:**
- `sim/thor_sim.py`：`class ThorSim(SimInterface)`，`__init__(self, house: dict, platform: str = "CloudRendering")`；`step` 直接轉送 `controller.step(action=..., **kwargs)`，`StepResult(success=event.metadata["lastActionSuccess"], error=event.metadata["errorMessage"], action=action)`；`objects()` 回 `event.metadata["objects"]`；`reachable_positions()` 用 `GetReachablePositions`；`rooms()`／`neighbors()` 用 `rooms_from_house`。
- `delta_closed_loop.py` 參數：
  - `--method {closed,open,cape}`、`--domain {dining,clean,laundry}`、`--houses N`（預設 20）、`--episodes-per-house`（預設 1）、`--seed`（預設 0）、`--split`（預設 `test`）、`--example-house`（預設 `train` 第 0 棟）
  - `--tiers`（預設 `1,2,3`）、`--feedback {success,implicit,explicit}`（預設 explicit）、`--no-few-shot`、`--max-retries 2`、`--max-replans 2`、`--max-redecomp 3`
  - `-m/--model`（choices 同 `delta.py`，預設 `gpt-4o`）、`--sim {thor,fake}`（`fake` 用 `tests/fixtures/mini_*` 與 FakeLLM 讀 `--fake-llm-responses <json>`，供煙霧測試）、`--cache-dir result/cache`、`--out result/closed_loop`
  - 流程：選房屋（含所需物件者）→ `make_episodes` → 每個 episode：`ThorSim`/`FakeSim` reset(setup) → 建 NameMap、場景圖 → `load_or_run(run_stages)` → 組 `EpisodeContext`（`planner=FDPlanner()`；`--sim fake` 時 `BFSPlanner()`）→ 依 method 執行 → 另計 VAL 指標：把 LLM 計畫（開環串接計畫）存檔，用 `planner.validate(ref_domain_file, gt_problem_file, plan_file)`（`--sim fake` 時跳過，欄位填空）。
  - 輸出：`<out>/<timestamp>/e_<idx>/`：`scene_graph.json`、`stages.json`、`episode.json`（spec）、`events.jsonl`（ctx.log）、`result.json`（EpisodeResult）；`<out>/<timestamp>/log.csv` 欄位依序：`Episode, House, Domain, Method, Tiers, Feedback, FewShot, LLM, Success, DomainError, VALValid, SubgoalsTotal, SubgoalsCompleted, FailExecution, FailInfeasible, FailPDDL, L1Triggered, L1Succeeded, L2Triggered, L2Succeeded, L3Triggered, L3Succeeded, LLMCalls, LLMTokens, LLMSeconds, PlanSeconds, ActionsExecuted, AllActionsSucceeded`；結束時印 `Success rate: xx.xx%`、`Domain error rate: xx.xx%`。
- `scripts/run_closed_loop.sh`：對三個 domain 依序跑：`open`；`cape`；`closed` 基準設定；消融 `--tiers 3`、`--tiers 2,3`、`--feedback success`、`--feedback implicit`、`--no-few-shot`（共 8 組 × 3 domain）。

- [ ] **Step 1：寫失敗測試** `tests/test_entry.py`：`test_fake_smoke_run`：`subprocess` 跑 `python delta_closed_loop.py --sim fake --method closed --domain dining --houses 1 --fake-llm-responses tests/fixtures/fake_llm_dining.json --out <tmp>`（fixture 為 Task 13 的 4 個 canned response，domain 用參考 dining domain 內容），exit 0；`log.csv` 存在、欄位名與上面清單逐一相同、一列資料、`Success` 為 `True`；`e_000/events.jsonl` 存在。同樣對 `--method open` 與 `--method cape` 各跑一次（exit 0、一列）。
- [ ] **Step 2：Run** `pytest tests/test_entry.py -v`，Expected：FAIL。
- [ ] **Step 3：實作 `sim/thor_sim.py`、`delta_closed_loop.py`、fixture、`scripts/run_closed_loop.sh`、README 章節。**
- [ ] **Step 4：Run** `pytest -q`，Expected：全部 passed（需要 pddlgym／varname 者 skipped）；`bash -n scripts/run_closed_loop.sh` 無輸出。
- [ ] **Step 5：Commit** `git commit -m "Add ThorSim, closed-loop entry point and run script"`，並 push 分支。
- [ ] **Step 6：交接**：在容器內先自行完成驗收文件 §B 的 B1、B2、B4、B6 並貼出輸出；再告知使用者依驗收文件在 GPU 機器上執行 §A（若尚未）、B3、B5、§C–§E。
