#!/bin/bash
# Closed-loop DELTA experiments on AI2-THOR / ProcTHOR (GPU machine).
# For each domain: open-loop DELTA, CAPE, the closed-loop baseline setting and
# five one-factor ablations (8 settings x 3 domains = 24 log.csv files).
# All settings share the Stage 1-4 cache (--cache-dir), so they differ only in
# execution and recovery.
#
# Override with environment variables, e.g.  MODEL=gpt-4o HOUSES=5 bash scripts/run_closed_loop.sh
# Every setting runs with --resume: re-running this script after an interruption
# (e.g. a spent daily API quota, exit code 3) skips finished settings and
# continues the unfinished one where it stopped.
set -u

MODEL=${MODEL:-gpt-4o}
HOUSES=${HOUSES:-20}
EPISODES=${EPISODES:-1}
SEED=${SEED:-0}
OUT=${OUT:-result/closed_loop}
CACHE=${CACHE:-result/cache}

run() {
    local domain=$1 name=$2
    shift 2
    echo "=== ${domain} / ${name} ==="
    python delta_closed_loop.py --domain "${domain}" -m "${MODEL}" --houses "${HOUSES}" \
        --episodes-per-house "${EPISODES}" --seed "${SEED}" --cache-dir "${CACHE}" \
        --out "${OUT}/${domain}/${name}" --resume "$@"
    local rc=$?
    if [ "$rc" -eq 3 ]; then
        echo "Daily LLM quota spent; stopped at ${domain}/${name}."
        echo "Run the same command again after the quota resets to continue."
        exit 3
    fi
    return "$rc"
}

for domain in dining clean laundry; do
    run "${domain}" open           --method open
    run "${domain}" cape           --method cape
    run "${domain}" closed         --method closed
    run "${domain}" tiers_3        --method closed --tiers 3
    run "${domain}" tiers_2_3      --method closed --tiers 2,3
    run "${domain}" fb_success     --method closed --feedback success
    run "${domain}" fb_implicit    --method closed --feedback implicit
    run "${domain}" no_few_shot    --method closed --no-few-shot
done
