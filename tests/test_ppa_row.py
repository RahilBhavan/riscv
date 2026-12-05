#!/usr/bin/env python3
"""Unit tests for scripts/ppa_row.py using excerpts of real Yosys 0.33 / nextpnr logs (tests/fixtures/ppa)."""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / 'scripts'))
import ppa_row  # noqa: E402

FIX = ROOT / 'tests' / 'fixtures' / 'ppa'
SYNTH = (FIX / 'synthesis-excerpt.log').read_text()
PNR = (FIX / 'nextpnr-excerpt.log').read_text()


class ParseTests(unittest.TestCase):
    def test_synthesis_counts_and_version(self):
        s = ppa_row.parse_synthesis(SYNTH)
        self.assertEqual(s['top'], 'timing_top')
        self.assertEqual(s['cells']['SB_LUT4'], 4012)
        self.assertEqual(s['cells']['SB_CARRY'], 427)
        self.assertTrue(s['yosys'].startswith('Yosys 0.33'))

    def test_nextpnr_uses_post_route_fmax(self):
        p = ppa_row.parse_nextpnr(PNR)
        self.assertEqual(p['lcs'], 5539)
        self.assertEqual(p['lcs_available'], 7680)
        self.assertEqual(p['bram'], 0)
        self.assertEqual(p['fmax_mhz'], 37.03)
        self.assertEqual(p['prerouting_fmax_mhz'], 32.54)
        self.assertEqual(p['timing'], 'PASS')

    def test_row_sums_every_dff_flavour(self):
        row = ppa_row.build_row(SYNTH, PNR, commit='abc', seed=1, nextpnr_version='nextpnr-ice40 -- test')
        self.assertEqual(row['ffs'], 64 + 1218 + 410)
        self.assertEqual((row['luts'], row['lcs'], row['bram'], row['seed']), (4012, 5539, 0, 1))
        self.assertEqual(row['tools']['nextpnr-ice40'], 'nextpnr-ice40 -- test')

    def test_missing_pieces_fail_loudly(self):
        with self.assertRaises(ppa_row.ParseError):
            ppa_row.parse_synthesis('nothing here')
        with self.assertRaises(ppa_row.ParseError):
            ppa_row.parse_nextpnr(PNR.replace('ICESTORM_LC', 'X'))
        with self.assertRaises(ppa_row.ParseError):
            ppa_row.parse_nextpnr(PNR.replace('Max frequency', 'Max freq'))

    def test_single_frequency_line_has_no_prerouting_value(self):
        one = '\n'.join(l for l in PNR.splitlines() if '32.54' not in l)
        self.assertIsNone(ppa_row.parse_nextpnr(one)['prerouting_fmax_mhz'])

    def test_bram_is_counted(self):
        ram = PNR.replace('ICESTORM_RAM:     0/   32     0%', 'ICESTORM_RAM:     8/   32    25%')
        self.assertEqual(ppa_row.parse_nextpnr(ram)['bram'], 8)


class AppendTests(unittest.TestCase):
    def test_append_is_idempotent_per_commit_variant_seed(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d) / 'h.jsonl'
            a = ppa_row.build_row(SYNTH, PNR, commit='a', seed=1)
            ppa_row.append_row(path, a)
            ppa_row.append_row(path, ppa_row.build_row(SYNTH, PNR, commit='b', seed=1))
            ppa_row.append_row(path, ppa_row.build_row(SYNTH, PNR, commit='a', seed=2))
            ppa_row.append_row(path, dict(a, luts=1))  # replaces the first row in place
            rows = [json.loads(l) for l in path.read_text().splitlines()]
            self.assertEqual([(r['commit'], r['seed']) for r in rows], [('a', 1), ('b', 1), ('a', 2)])
            self.assertEqual(rows[0]['luts'], 1)


if __name__ == '__main__':
    unittest.main()
