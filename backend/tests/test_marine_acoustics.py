"""Underwater radiated noise of a marine propeller (Acoustics section): Brown's cavitation formula, ICES limit,
Thorp absorption, the compact dipole of the blade-rate thrust and the cavitation extent from the wake analysis."""
import math
import unittest

import numpy as np

from nova.application import marine
from nova.physics import rotors
from nova.physics import underwater_noise as un


class Formulas(unittest.TestCase):
    def test_brown_formula_as_published(self):
        # L = K + 10 log(Z D^4 n^3 / f^2) + 10 log(Ac/Ad), dB re 1 µPa²/Hz at 1 m
        level = un.brown_spectral_density([1000.0], 4, 4.0, 2.0, 0.05, 163.0)[0]
        self.assertAlmostEqual(level, 163 + 10 * math.log10(4 * 256 * 8 / 1e6) + 10 * math.log10(0.05), places=9)
        # −20 dB per decade and +10 dB per tenfold cavitating area
        a, b = un.brown_spectral_density([100.0, 1000.0], 4, 4.0, 2.0, 0.05)
        self.assertAlmostEqual(a - b, 20.0, places=9)
        self.assertAlmostEqual(un.brown_spectral_density([1000.0], 4, 4.0, 2.0, 0.5)[0] - level, 10.0, places=9)
        self.assertTrue(np.isneginf(un.brown_spectral_density([1000.0], 4, 4.0, 2.0, 0.0)[0]))

    def test_ices_limit_and_band_level(self):
        self.assertAlmostEqual(float(un.ices_limit([1.0])[0]), 135.0)
        self.assertAlmostEqual(float(un.ices_limit([1000.0])[0]), 135 - 1.66 * 3)
        self.assertAlmostEqual(float(un.ices_limit([10000.0])[0]), 130 - 22)
        self.assertAlmostEqual(float(un.band_level(100.0, 1000.0)), 100 + 10 * math.log10(un.BANDWIDTH * 1000), places=9)
        self.assertAlmostEqual(un.BANDWIDTH, 0.2308, places=4)  # base-10 decidecade (base-2 third octave: 0.2316)

    def test_thorp_absorption(self):
        # 1 kHz: 0.11/2 + 44/4101 + 2.75e-4 + 0.003 = 0.0691 dB/km; it rises steeply with frequency
        self.assertAlmostEqual(float(un.thorp_db_per_km(1000.0)), 0.11 / 2 + 44 / 4101 + 2.75e-4 + 0.003, places=12)
        self.assertGreater(float(un.thorp_db_per_km(20000.0)), 3.0)

    def test_compact_dipole(self):
        # p = ω F / (4π c r), rms; 1000 N at 10 Hz in water: 3.33 Pa amplitude
        level = un.dipole_tone(1000.0, 10.0, 1500.0)
        self.assertAlmostEqual(level, 20 * math.log10(2 * math.pi * 10 * 1000 / (4 * math.pi * 1500) / math.sqrt(2) / 1e-6), places=9)
        self.assertAlmostEqual(un.dipole_tone(2000.0, 10.0) - un.dipole_tone(1000.0, 10.0), 20 * math.log10(2), places=9)

    def test_cpmin_and_cavitating_area(self):
        self.assertAlmostEqual(float(un.minimum_pressure_coefficient(0.0, 0.0)), 0.0)
        self.assertAlmostEqual(float(un.minimum_pressure_coefficient(0.1, 0.4)), 1.2 ** 2 - 1)
        x = np.linspace(0.25, 0.95, 15)
        psi = np.arange(0, 360, 10.0)
        alpha = np.zeros((x.size, psi.size))
        sigma = np.full((x.size, psi.size), 10.0)
        sigma[x > 0.7, :] = 0.01  # the outer annulus cavitates all round
        out = un.cavitation_map(x, psi, sigma, alpha, np.zeros(x.size), np.full(x.size, 0.3), 0.05)
        edges = out['edges']
        expected = (min(1.0, edges[-1]) ** 2 - edges[np.argmax(x > 0.7)] ** 2)
        self.assertAlmostEqual(out['area_ratio'], expected, places=9)
        self.assertLess(out['inception_margin'], 1.0)


class Section(unittest.TestCase):
    def run_at(self, rpm, depth):
        spec = rotors.merged({'kind': 'marine'})
        spec['operating'] = {**spec['operating'], 'rpm': rpm}
        config = marine.default()
        config['hull']['shaft_depth_m'] = depth
        return marine.acoustics(spec, config)

    def test_without_cavitation_only_the_tones(self):
        out = self.run_at(120, 5.0)
        v = out['values']
        self.assertEqual(v['cavitating_area_pct'], 0.0)
        self.assertGreater(v['inception_margin'], 1.0)
        self.assertIsNone(v['broadband_source_level_db'])
        self.assertAlmostEqual(v['source_level_db'], un.db_sum([t['level_db'] for t in out['tones']]), places=6)
        self.assertAlmostEqual(out['tones'][0]['frequency_hz'], 4 * 2.0)
        self.assertTrue(any('No sheet cavitation' in n for n in out['notes']))

    def test_heavy_loading_near_the_surface_cavitates_and_is_louder(self):
        quiet, loud = self.run_at(120, 5.0)['values'], self.run_at(160, 2.5)
        v = loud['values']
        self.assertGreater(v['cavitating_area_pct'], 1.0)
        self.assertLess(v['inception_margin'], 1.0)
        self.assertGreater(v['broadband_source_level_db'], quiet['source_level_db'] + 20)
        band = [r for r in loud['spectrum'] if r['cavitation_db'] is not None]
        self.assertAlmostEqual(band[0]['frequency_hz'], 100.0, places=6)
        self.assertAlmostEqual(band[-1]['frequency_hz'], 10000.0, places=6)
        # with distance: spherical spreading and absorption
        near, far = loud['by_distance'][0], loud['by_distance'][-1]
        self.assertLess(far['level_db'], near['level_db'] - 20 * math.log10(far['distance_m'] / near['distance_m']) + 1e-6)

    def test_settings_are_checked(self):
        spec = rotors.merged({'kind': 'marine'})
        config = marine.default()
        config['acoustics'] = {**config['acoustics'], 'thickness_ratio': 2}
        with self.assertRaises(marine.MarineServiceError):
            marine.acoustics(spec, config)
