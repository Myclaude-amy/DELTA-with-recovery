# 驗收文件：DELTA 閉環重規劃（AI2-THOR + ProcTHOR）

對應計畫：`docs/superpowers/plans/2026-12-14-closed-loop-replanning-ai2thor.md`
對應設計：`docs/superpowers/specs/2026-12-14-closed-loop-replanning-ai2thor-design.md`

**用途**：實作完成後，由你依序執行本文件的檢查，逐項打勾。每一項都寫明「怎麼跑」與「看到什麼才算通過」。全部 **必過** 項目通過，才算成功交付；**合理性** 項目是研究結果的健全度檢查，沒過不一定是 bug，但要能解釋。

執行地點標示：
- 〔任一機器〕：容器或你的 GPU 機器都可以，不需要 GPU、LLM 金鑰。
- 〔GPU〕：你的 GPU 機器（需 AI2-THOR、pddlgym、VAL、LLM 金鑰）。

建議在 GPU 機器上建立與 repo 相同的 Python 3.8 環境（`conda create -n delta python=3.8`），先裝 `requirements.txt` 再裝 `requirements-closed-loop.txt`，以及 README 中的 pddlgym_planners 與 VAL。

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
| B5 | 原版 DELTA 仍可跑 | 〔GPU〕`python delta.py -d dining -s parole --domain-example laundry --scene-example kemblesville -e 1` 正常結束並印出 `Success rate with decomposition` | 必過 |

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
  python delta_closed_loop.py --method $m --domain $d --houses 1 --out result/smoke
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
bash scripts/run_closed_loop.sh
```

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
| D8 | 可重現 | 同設定、同 `--seed` 再跑一次 `closed` dining：`episode.json` 逐字相同、`log.csv` 的 `Success` 欄完全相同（LLM 溫度 0 且使用快取） |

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

- [ ] E1 失敗動作的 AI2-THOR 錯誤訊息與歸類一致（例如「not visible」歸為執行失敗）。
- [ ] E2 同步事件（`"event": "sync"`）的 `removed`／`added` 合理反映真實狀態變化（例如物件其實在櫃子裡）。
- [ ] E3 L3 提示中的「目前狀態」是同步後的觀測狀態，不是 LLM 原本的 init。
- [ ] E4 L3 回傳的新子目標只涵蓋「尚未完成」的部分，沒有重做已完成的子目標。
- [ ] E5 （選做）用 `--sim thor` 加上 AI2-THOR 的影像輸出，重播其中一筆，目視確認機器人的動作序列與 `events.jsonl` 一致。

---

## 結論欄（由你填寫）

| 區段 | 必過項目 | 結果 |
|---|---|---|
| §A | A1–A4 | ☐ 通過 ☐ 未通過（替換規則已套用：＿＿） |
| §B | B1–B6 | ☐ 通過 ☐ 未通過 |
| §C | C1–C6 | ☐ 通過 ☐ 未通過 |
| §D-1 | D1–D8 | ☐ 通過 ☐ 未通過 |
| §D-2 | D9–D13 | 說明：＿＿ |
| §E | E1–E4 | ☐ 通過 ☐ 未通過 |
