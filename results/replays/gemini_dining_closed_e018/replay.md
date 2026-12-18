# Replay of result/closed_loop/dining/closed/2026-12-15-08-39-44/e_018

- House: test_620; goal: Set up the dining table: place plate_1, fork_1, butterknife_1, spoon_1 and cup_1 on diningtable_1.
- Actions replayed: 17; matching the log: 17
- Images: 36 PNG in this folder; video `replay.mp4`
- Left panel: the agent's view; right panel: top-down map, red dot = agent (line = facing).

## Final observed state vs the log

- Identical: yes
- In the log only: none
- In the replay only: none

## Actions

| line | PDDL action | attempt | log | replay | match | frames |
|---|---|---|---|---|---|---|
| 2 | `(pick robot plate_1 kitchen_1)` | 0 | ok | ok | yes | 001.png, 002.png |
| 3 | `(place_on robot plate_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 003.png, 004.png |
| 5 | `(pick robot fork_1 kitchen_1)` | 0 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 005.png, 006.png |
| 7 | `(pick robot fork_1 kitchen_1)` | 1 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 007.png, 008.png |
| 8 | `(pick robot fork_1 kitchen_1)` | 2 | fail: NullReferenceException: Target object is visible but not interactable. | fail: NullReferenceException: Target object is visible but not interactable. | yes | 009.png, 010.png |
| 11 | `(pick robot fork_1 kitchen_1)` | 0 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 011.png, 012.png |
| 13 | `(pick robot fork_1 kitchen_1)` | 1 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 013.png, 014.png |
| 14 | `(pick robot fork_1 kitchen_1)` | 2 | fail: NullReferenceException: Target object is visible but not interactable. | fail: NullReferenceException: Target object is visible but not interactable. | yes | 015.png, 016.png |
| 17 | `(pick robot fork_1 kitchen_1)` | 0 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 017.png, 018.png |
| 19 | `(pick robot fork_1 kitchen_1)` | 1 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 019.png, 020.png |
| 20 | `(pick robot fork_1 kitchen_1)` | 2 | fail: NullReferenceException: Target object is visible but not interactable. | fail: NullReferenceException: Target object is visible but not interactable. | yes | 021.png, 022.png |
| 25 | `(pick robot cup_1 kitchen_1)` | 0 | ok | ok | yes | 023.png, 024.png |
| 26 | `(place_on robot cup_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 025.png, 026.png |
| 28 | `(pick robot fork_1 kitchen_1)` | 0 | ok | ok | yes | 027.png, 028.png |
| 29 | `(place_on robot fork_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 029.png, 030.png |
| 31 | `(pick robot butterknife_1 kitchen_1)` | 0 | ok | ok | yes | 031.png, 032.png |
| 32 | `(place_on robot butterknife_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 033.png, 034.png |
