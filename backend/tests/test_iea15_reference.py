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


class CompositeSections(unittest.TestCase):
    def test_blade_from_the_windio_layup(self):
        out = iea15.composite_blade(_data())
        self.assertLess(abs(out['mass_kg_error_pct']), TOLERANCE['composite_mass'], out['nova'])
        self.assertLess(abs(out['flap_hz_error_pct']), TOLERANCE['composite_flap'], out['nova'])
        self.assertLess(abs(out['edge_hz_error_pct']), TOLERANCE['composite_edge'], out['nova'])
        root = out['sections'][0]  # the root cylinder: thin-wall theory is exact there
        for key in ('mass_kg_m', 'EA_n', 'EI_flap_nm2', 'EI_edge_nm2', 'GJ_nm2'):
            self.assertLess(abs(root[f'{key}_error_pct']), 0.5, key)


class SteadyAeroelastic(unittest.TestCase):
    def test_flexible_rotor_in_region_two(self):
        for row in iea15.steady_aeroelastic(_data(), winds=(7.43, 8.42)):
            self.assertTrue(row['converged'])
            self.assertLess(abs(row['cp_error_pct']), TOLERANCE['steady_aeroelastic'], row)
            self.assertLess(abs(row['ct_error_pct']), TOLERANCE['steady_aeroelastic'], row)


class Provenance(unittest.TestCase):
    def test_manifest_matches_the_pinned_files(self):
        files = CASE['sources']['definition']['files']
        for pinned_files, commit in ((iea15.FILES, iea15.COMMIT), (iea15.REPORT_FILES, iea15.REPORT_COMMIT)):
            listed = {f['path']: f['sha256'] for f in files if f['commit'] == commit}
            self.assertEqual(listed, pinned_files)
        self.assertEqual(CASE['sources']['definition']['license'], iea15.LICENCE)


if __name__ == '__main__':
    unittest.main()


class TowerMonopile(unittest.TestCase):
    def test_first_tower_monopile_mode_with_the_report_soil(self):
        data = _data()
        if not iea15.report_release_available():
            self.skipTest('IEA-15MW v1.0 files not available')
        out = iea15.support_structure_modes(data)
        self.assertLess(abs(out['fore_aft_error_pct']), TOLERANCE['tower_monopile'], out)
        self.assertLess(abs(out['side_side_error_pct']), TOLERANCE['tower_monopile'], out)
        clamped = iea15.support_structure_modes(data, base='mudline')
        self.assertGreater(clamped['fore_aft_hz'], out['fore_aft_hz'])  # the soil softens the support
        self.assertAlmostEqual(out['structure_mass_kg'] / 2177.5e3, 1.0, delta=0.005)  # tower 859.8 t + monopile 1317.7 t
