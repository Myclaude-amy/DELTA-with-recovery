# Replay of .worktrees/sonnet-bridge/result/closed_loop/clean/closed/2026-12-15-13-07-36/e_003

- House: test_6; goal: Dispose of tissuebox_1 into garbagecan_1, and wash plate_1 and bowl_2 in a sink.
- Actions replayed: 38; matching the log: 38
- Images: 64 PNG in this folder; video `replay.mp4`
- Left panel: the agent's view; right panel: top-down map, red dot = agent (line = facing).

## Final observed state vs the log

- Identical: yes
- In the log only: none
- In the replay only: none

## Actions

| line | PDDL action | attempt | log | replay | match | frames |
|---|---|---|---|---|---|---|
| 2 | `(goto robot kitchen_1 livingroom_1)` | 0 | ok | ok | yes | 001.png |
| 3 | `(goto robot livingroom_1 bedroom_1)` | 0 | ok | ok | yes | 002.png |
| 4 | `(goto robot bedroom_1 bathroom_1)` | 0 | ok | ok | yes | 003.png |
| 5 | `(pick robot tissuebox_1 bathroom_1)` | 0 | ok | ok | yes | 004.png, 005.png |
| 6 | `(dispose robot tissuebox_1 garbagecan_1 bathroom_1)` | 0 | ok | ok | yes | 006.png, 007.png |
| 8 | `(goto robot bathroom_1 bedroom_1)` | 0 | ok | ok | yes | 008.png |
| 9 | `(goto robot bedroom_1 livingroom_1)` | 0 | ok | ok | yes | 009.png |
| 10 | `(pick robot plate_1 livingroom_1)` | 0 | ok | ok | yes | 010.png, 011.png |
| 11 | `(goto robot livingroom_1 bedroom_1)` | 0 | ok | ok | yes | 012.png |
| 12 | `(goto robot bedroom_1 bathroom_1)` | 0 | ok | ok | yes | 013.png |
| 13 | `(wash robot plate_1 sink_1 bathroom_1)` | 0 | ok | ok | yes | 014.png, 015.png |
| 15 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 016.png, 017.png |
| 17 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 018.png, 019.png |
| 18 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 020.png, 021.png |
| 21 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 022.png, 023.png |
| 23 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 024.png, 025.png |
| 24 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 026.png, 027.png |
| 27 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 028.png, 029.png |
| 29 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 030.png, 031.png |
| 30 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 032.png, 033.png |
| 35 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 034.png, 035.png |
| 37 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 036.png, 037.png |
| 38 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 038.png, 039.png |
| 41 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 040.png, 041.png |
| 43 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 042.png, 043.png |
| 44 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 044.png, 045.png |
| 47 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 0 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 046.png, 047.png |
| 49 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 1 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 048.png, 049.png |
| 50 | `(dispose robot plate_1 garbagecan_1 bathroom_1)` | 2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | fail: Plate/surface/7/42 cannot be placed in GarbageCan/5/2 | yes | 050.png, 051.png |
| 55 | `(goto robot bathroom_1 bedroom_1)` | 0 | ok | ok | yes | 052.png |
| 56 | `(goto robot bedroom_1 livingroom_1)` | 0 | ok | ok | yes | 053.png |
| 57 | `(goto robot livingroom_1 kitchen_1)` | 0 | ok | ok | yes | 054.png |
| 59 | `(drop robot plate_1 kitchen_1)` | 0 | ok | ok | yes | 055.png |
| 61 | `(pick robot bowl_2 kitchen_1)` | 0 | ok | ok | yes | 056.png, 057.png |
| 63 | `(goto robot kitchen_1 livingroom_1)` | 0 | ok | ok | yes | 058.png |
| 64 | `(goto robot livingroom_1 bedroom_1)` | 0 | ok | ok | yes | 059.png |
| 65 | `(goto robot bedroom_1 bathroom_1)` | 0 | ok | ok | yes | 060.png |
| 67 | `(wash robot bowl_2 sink_1 bathroom_1)` | 0 | ok | ok | yes | 061.png, 062.png |
