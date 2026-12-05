#!/usr/bin/env bash
# Measure past commits and append their rows to reports/ppa-history.jsonl. Serial, one git worktree per commit.
# The measured commit's own Makefile flow is reproduced by scripts/ppa_run.sh (from the current checkout, mounted
# read-only), so commits that predate the ledger can be measured. Needs docker and the rv32-tools image.
# Usage: ppa_backfill.sh WORKTREE_DIR IMAGE "SEEDS" [DOT4 variants: "" or "0 1"] COMMIT...
#   ppa_backfill.sh ~/scratch/riscv/backfill rv32-tools:ppa "1" "" $(git log --format=%H -20)
# Set PPA_GATE to a command prefix to run each build through a resource gate.
set -euo pipefail
wt_dir=$1; image=$2; seeds=$3; variants=$4; shift 4
repo=$(git rev-parse --show-toplevel)
history=$repo/reports/ppa-history.jsonl
scripts=$repo/scripts
mkdir -p "$wt_dir"
for rev in "$@"; do
    sha=$(git rev-parse "$rev")
    wt=$wt_dir/${sha:0:10}
    [ -d "$wt" ] || git worktree add --detach "$wt" "$sha" >/dev/null
    for v in ${variants:-default}; do
        dot=; label=default
        if [ "$v" != default ]; then dot="--dot4 $v"; label="DOT4=$v"; fi
        for seed in $seeds; do
            rm -rf "$wt/build/ppa"
            ${PPA_GATE:-} docker run --rm --user "$(id -u):$(id -g)" -v "$wt:/work" -v "$scripts:/ppa:ro" -w /work "$image" \
                bash /ppa/ppa_run.sh --seed "$seed" $dot >/dev/null
            out=$wt/build/ppa/seed$seed${dot:+-dot4_$v}
            (cd "$wt" && python3 "$scripts/ppa_row.py" --synth-log "$out/synthesis.log" --pnr-log "$out/nextpnr.log" \
                --commit "$sha" --seed "$seed" --variant "$label" --append "$history" >/dev/null)
            echo "ok ${sha:0:10} $label seed=$seed"
        done
    done
done
