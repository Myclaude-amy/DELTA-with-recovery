# Replay of result/closed_loop/dining/tiers_2_3/2026-12-15-08-43-44/e_016

- House: test_571; goal: Set up the dining table: place plate_2, fork_3, butterknife_1, spoon_1 and cup_1 on diningtable_1. Also bring candle_2 to diningtable_1.
- Actions replayed: 21; matching the log: 21
- Images: 34 PNG in this folder; video `replay.mp4`
- Left panel: the agent's view; right panel: top-down map, red dot = agent (line = facing).

## Final observed state vs the log

- Identical: yes
- In the log only: none
- In the replay only: none

## Actions

| line | PDDL action | attempt | log | replay | match | frames |
|---|---|---|---|---|---|---|
| 2 | `(goto robot kitchen_1 livingroom_1)` | 0 | ok | ok | yes | 001.png |
| 3 | `(goto robot livingroom_1 livingroom_2)` | 0 | ok | ok | yes | 002.png |
| 4 | `(goto robot livingroom_2 livingroom_3)` | 0 | ok | ok | yes | 003.png |
| 5 | `(pick robot plate_2 livingroom_3)` | 0 | ok | ok | yes | 004.png, 005.png |
| 6 | `(goto robot livingroom_3 livingroom_2)` | 0 | ok | ok | yes | 006.png |
| 7 | `(goto robot livingroom_2 livingroom_1)` | 0 | ok | ok | yes | 007.png |
| 8 | `(goto robot livingroom_1 kitchen_1)` | 0 | ok | ok | yes | 008.png |
| 9 | `(place_on robot plate_2 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 009.png, 010.png |
| 11 | `(pick robot fork_3 kitchen_1)` | 0 | ok | ok | yes | 011.png, 012.png |
| 12 | `(place_on robot fork_3 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 013.png, 014.png |
| 14 | `(pick robot butterknife_1 kitchen_1)` | 0 | fail: InvalidOperationException: Picking up object would cause it to collide | fail: InvalidOperationException: Picking up object would cause it to collide | yes | 015.png, 016.png |
| 19 | `(pick robot spoon_1 kitchen_1)` | 0 | ok | ok | yes | 017.png, 018.png |
| 20 | `(place_on robot spoon_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 019.png, 020.png |
| 22 | `(pick robot cup_1 kitchen_1)` | 0 | ok | ok | yes | 021.png, 022.png |
| 23 | `(place_on robot cup_1 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 023.png, 024.png |
| 25 | `(goto robot kitchen_1 livingroom_1)` | 0 | ok | ok | yes | 025.png |
| 26 | `(goto robot livingroom_1 livingroom_2)` | 0 | ok | ok | yes | 026.png |
| 27 | `(pick robot candle_2 livingroom_2)` | 0 | ok | ok | yes | 027.png, 028.png |
| 28 | `(goto robot livingroom_2 livingroom_1)` | 0 | ok | ok | yes | 029.png |
| 29 | `(goto robot livingroom_1 kitchen_1)` | 0 | ok | ok | yes | 030.png |
| 30 | `(place_on robot candle_2 diningtable_1 kitchen_1)` | 0 | ok | ok | yes | 031.png, 032.png |
