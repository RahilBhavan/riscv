#!/usr/bin/env python3
"""Turn build/synthesis.log and build/nextpnr.log into one PPA ledger row (JSON) and optionally append it.

The row records the iCE40 HX8K cost of the timing_top measurement shell (core plus registered I/O) for one
commit: Yosys SB_LUT4 count, nextpnr logic cells (ICESTORM_LC, the number that must fit in 7,680), flip-flops,
block RAM, post-route Fmax, tool versions and the nextpnr seed. nextpnr does not print its seed, so the
seed is an argument and defaults to the Makefile's `--seed 1`.

Usage:
  scripts/ppa_row.py --commit HEAD [--seed 1] [--variant default] [--append reports/ppa-history.jsonl]
Tool versions come from the logs (Yosys) and, for nextpnr, from --nextpnr-version, a nextpnr-version.txt
next to the nextpnr log, or `nextpnr-ice40 --version` when the tool is on PATH. Rows are keyed by (commit, variant, seed); appending replaces an identical key.
"""
import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

# The checkout being measured is the working directory, so the script can run from a different checkout (backfill).
ROOT = Path.cwd()
SCHEMA = 1


class ParseError(ValueError):
    pass


def parse_synthesis(text):
    """Cell counts from the last `stat` block, plus the Yosys version line."""
    blocks = list(re.finditer(r'^=== (\S+) ===\n(.*?)(?=^\S|\Z)', text, re.S | re.M))
    if not blocks:
        raise ParseError('no stat block in synthesis log')
    top = blocks[-1]
    if 'Number of cells' not in top.group(2):
        raise ParseError('last stat block has no cell table')
    cells = {name: int(n) for name, n in re.findall(r'^\s+(SB_\w+)\s+(\d+)\s*$', top.group(2), re.M)}
    if 'SB_LUT4' not in cells:
        raise ParseError('no SB_LUT4 count in synthesis log')
    version = re.findall(r'^Yosys (\d[^\n]*)$', text, re.M)
    return {
        'top': top.group(1),
        'cells': dict(sorted(cells.items())),
        'yosys': 'Yosys ' + version[-1].strip() if version else None,
    }


def parse_nextpnr(text):
    """Device utilisation and the post-route Fmax (the last 'Max frequency' line; the first is pre-route)."""
    util = {m.group(1): (int(m.group(2)), int(m.group(3)))
            for m in re.finditer(r'^Info:\s+(ICESTORM_\w+|SB_\w+):\s+(\d+)/\s*(\d+)\s+\d+%$', text, re.M)}
    if 'ICESTORM_LC' not in util:
        raise ParseError('no ICESTORM_LC utilisation in nextpnr log')
    fmax = re.findall(r"^Info: Max frequency for clock '([^']+)': ([\d.]+) MHz \((PASS|FAIL) at ([\d.]+) MHz\)", text, re.M)
    if not fmax:
        raise ParseError('no Max frequency line in nextpnr log')
    clock, mhz, status, target = fmax[-1]
    return {
        'lcs': util['ICESTORM_LC'][0], 'lcs_available': util['ICESTORM_LC'][1],
        'bram': util.get('ICESTORM_RAM', (0, 0))[0],
        'fmax_mhz': float(mhz), 'fmax_clock': clock, 'target_mhz': float(target), 'timing': status,
        'prerouting_fmax_mhz': float(fmax[0][1]) if len(fmax) > 1 else None,
    }


def build_row(synth_text, pnr_text, *, commit, seed, variant='default', nextpnr_version=None, extra=None):
    s = parse_synthesis(synth_text)
    p = parse_nextpnr(pnr_text)
    ffs = sum(n for name, n in s['cells'].items() if name.startswith('SB_DFF'))
    row = {
        'schema': SCHEMA,
        'commit': commit,
        'variant': variant,
        'device': 'iCE40 HX8K CT256',
        'top': s['top'],
        'seed': seed,
        'luts': s['cells']['SB_LUT4'],
        'lcs': p['lcs'],
        'lcs_available': p['lcs_available'],
        'ffs': ffs,
        'carry': s['cells'].get('SB_CARRY', 0),
        'bram': p['bram'],
        'fmax_mhz': p['fmax_mhz'],
        'prerouting_fmax_mhz': p['prerouting_fmax_mhz'],
        'target_mhz': p['target_mhz'],
        'timing': p['timing'],
        'tools': {'yosys': s['yosys'], 'nextpnr-ice40': nextpnr_version},
    }
    row.update(extra or {})
    return row


def git(*args):
    return subprocess.run(['git', '-C', str(ROOT), *args], capture_output=True, text=True, check=True).stdout.strip()


def nextpnr_version(explicit, pnr_log):
    if explicit:
        return explicit
    sibling = Path(pnr_log).with_name('nextpnr-version.txt')
    if sibling.exists():
        return sibling.read_text().strip() or None
    exe = shutil.which('nextpnr-ice40')
    if not exe:
        return None
    r = subprocess.run([exe, '--version'], capture_output=True, text=True)
    return (r.stderr.strip() or r.stdout.strip()) or None


def append_row(path, row):
    """Append one row; an existing row with the same (commit, variant, seed) is replaced in place."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    key = (row['commit'], row['variant'], row['seed'])
    lines = path.read_text().splitlines() if path.exists() else []
    out, replaced = [], False
    for line in lines:
        if not line.strip():
            continue
        old = json.loads(line)
        if (old['commit'], old['variant'], old['seed']) == key:
            out.append(json.dumps(row, sort_keys=True))
            replaced = True
        else:
            out.append(line)
    if not replaced:
        out.append(json.dumps(row, sort_keys=True))
    path.write_text('\n'.join(out) + '\n')


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--synth-log', default='build/synthesis.log')
    ap.add_argument('--pnr-log', default='build/nextpnr.log')
    ap.add_argument('--commit', default='HEAD', help='revision recorded in the row (resolved with git rev-parse)')
    ap.add_argument('--seed', type=int, default=1, help='nextpnr --seed used for the run (default: the Makefile value)')
    ap.add_argument('--variant', default='default', help="label for a non-default synthesis, e.g. 'DOT4=0'")
    ap.add_argument('--nextpnr-version')
    ap.add_argument('--append', help='JSONL file to append to (e.g. reports/ppa-history.jsonl)')
    a = ap.parse_args(argv)
    sha = git('rev-parse', a.commit)
    rtl = {p.name: hashlib.sha256(p.read_bytes()).hexdigest()[:16]
           for p in (ROOT / 'rtl' / 'rv32_core.sv', ROOT / 'rtl' / 'timing_top.sv') if p.exists()}
    try:
        extra = {'subject': git('log', '-1', '--format=%s', sha), 'commit_date': git('log', '-1', '--format=%cI', sha),
                 'rtl_sha256_16': rtl}
    except subprocess.CalledProcessError:
        extra = {}
    row = build_row(Path(a.synth_log).read_text(), Path(a.pnr_log).read_text(), commit=sha, seed=a.seed,
                    variant=a.variant, nextpnr_version=nextpnr_version(a.nextpnr_version, a.pnr_log), extra=extra)
    print(json.dumps(row, sort_keys=True))
    if a.append:
        append_row(a.append, row)
    return 0


if __name__ == '__main__':
    try:
        sys.exit(main())
    except (ParseError, OSError) as e:
        sys.exit(f'ppa_row: {e}')
