#!/usr/bin/env bash
# Run the `make timing` flow (same yosys and nextpnr commands) for the checkout in $PWD with a chosen seed
# and optional DOT4 chparam. Must run where yosys and nextpnr-ice40 exist (the rv32-tools image). Logs land in
# build/ppa/seed<N>[-dot4_<0|1>]/ with the nextpnr version; turn them into a row with scripts/ppa_row.py.
# Usage (from the checkout to measure): ppa_run.sh [--seed N] [--dot4 0|1]
set -euo pipefail
seed=1; dot4=
while [ $# -gt 0 ]; do
    case $1 in
        --seed) seed=$2; shift 2 ;;
        --dot4) dot4=$2; shift 2 ;;
        *) echo "unknown argument $1" >&2; exit 2 ;;
    esac
done
# $out is private to one (seed, variant) run so parallel or repeated runs never share files.
out=build/ppa/seed$seed${dot4:+-dot4_$dot4}
mkdir -p "$out"
chparam=
if [ -n "$dot4" ]; then chparam="chparam -set DOT4 $dot4 rv32_core; "; fi
yosys -ql "$out/synthesis.log" -p "read_verilog -sv rtl/rv32_core.sv rtl/timing_top.sv; ${chparam}synth_ice40 -top timing_top -json $out/core.json; stat" >/dev/null
nextpnr-ice40 --hx8k --package ct256 --json "$out/core.json" --asc "$out/core.asc" --pcf-allow-unconstrained \
    --freq 12 --seed "$seed" --report "$out/timing.json" > "$out/nextpnr.log" 2>&1
nextpnr-ice40 --version > "$out/nextpnr-version.txt" 2>&1
echo "$out"
