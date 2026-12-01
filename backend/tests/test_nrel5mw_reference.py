"""Code-to-code check against the NREL 5-MW reference turbine (validation/cases/nrel5mw_standstill_modes.json). The
structural files are fetched with `python -m validation.nrel5mw`; without them the test is skipped."""
import json
import unittest
from pathlib import Path

from validation import nrel5mw

CASE = json.loads((Path(__file__).parents[1] / 'validation' / 'cases' / 'nrel5mw_standstill_modes.json').read_text())
TOLERANCE = {c['id']: c['tolerance_pct'] for c in CASE['checks']}
GROUPS = {'tower_first': ('tower_fa_1', 'tower_ss_1'), 'blade_first_flap': ('flap_collective_1', 'flap_asymmetric_1'),
          'blade_first_edge': ('edge_asymmetric_1',), 'second_modes': ('flap_asymmetric_2', 'flap_collective_2', 'tower_fa_2', 'tower_ss_2'),
          'masses': ('blade_mass_kg', 'tower_mass_kg')}


class StandstillModes(unittest.TestCase):
    def test_full_system_frequencies(self):
        if not nrel5mw.available():
            self.skipTest('NREL 5-MW reference files not available')
        errors = nrel5mw.standstill_frequencies()['errors_pct']
        for check, keys in GROUPS.items():
            for key in keys:
                for error in (errors[key] if isinstance(errors[key], list) else [errors[key]]):
                    self.assertLess(abs(error), TOLERANCE[check], (key, errors[key]))

    def test_manifest_matches_the_pinned_files(self):
        pinned = {f['path']: f['sha256'] for f in CASE['sources']['structure']['files']}
        self.assertEqual(pinned, nrel5mw.FILES)
        self.assertEqual(CASE['sources']['structure']['license'], nrel5mw.LICENCE)


if __name__ == '__main__':
    unittest.main()
