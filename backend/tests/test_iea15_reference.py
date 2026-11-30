"""Code-to-code checks against the IEA Wind 15-MW reference turbine (see validation/cases/iea15_reference_turbine.json).

The reference files are not part of the repository: fetch them with `python -m validation.iea15` (pinned commits,
SHA-256 checked); without them these tests are skipped.
"""
import json
import unittest
from pathlib import Path

from validation import iea15

CASE = json.loads((Path(__file__).parents[1] / 'validation' / 'cases' / 'iea15_reference_turbine.json').read_text())
TOLERANCE = {c['id']: c['tolerance_pct'] for c in CASE['checks']}


def _data():
    try:
        return iea15.load()
    except (FileNotFoundError, ImportError) as exc:
        raise unittest.SkipTest(f'IEA-15MW reference data not available: {exc}')


class DesignPoint(unittest.TestCase):
    def test_rigid_bem_matches_the_ccblade_design_point(self):
        out = iea15.design_point(_data())
        self.assertLess(abs(out['cp_error_pct']), TOLERANCE['design_cp'], out)
        self.assertLess(abs(out['ct_error_pct']), TOLERANCE['design_ct'], out)


class BladeStructure(unittest.TestCase):
    def test_v1_blade_mass_and_frequencies(self):
        data = _data()
        if not iea15.report_release_available():
            self.skipTest('IEA-15MW v1.0 blade file not available')
        out = iea15.blade_modes_report(data)
        self.assertLess(abs(out['mass_error_pct']), TOLERANCE['blade_mass'], out)
        self.assertLess(abs(out['flap_error_pct']), TOLERANCE['first_flap'], out)
        self.assertLess(abs(out['edge_error_pct']), TOLERANCE['first_edge'], out)


class Provenance(unittest.TestCase):
    def test_manifest_matches_the_pinned_files(self):
        pinned = {f['path']: f['sha256'] for f in CASE['sources']['definition']['files']}
        self.assertEqual({k: v for k, v in pinned.items() if k in iea15.FILES}, iea15.FILES)
        self.assertEqual({k: v for k, v in pinned.items() if k in iea15.REPORT_FILES}, iea15.REPORT_FILES)
        self.assertEqual(CASE['sources']['definition']['license'], iea15.LICENCE)


if __name__ == '__main__':
    unittest.main()
