"""ABL wind field: profiles, stability, turbulence statistics and coherence, gusts, LiDAR and turbine inflow."""
import math
import unittest

import numpy as np
from test_dynamics import _aoc

from nova.blocks import control as control_blocks
from nova.physics import control, dynamics
from nova.physics import wind_field as wf

BASE = {'hub_speed_m_s': 12.0, 'hub_height_m': 90.0, 'width_m': 52.0, 'grid_points': 5, 'duration_s': 600.0, 'dt_s': 0.25}


class Profiles(unittest.TestCase):
    def test_power_law_and_neutral_monin_obukhov(self):
        f = wf.WindField({**BASE, 'turbulence': 'none', 'alpha': 0.2})
        self.assertAlmostEqual(f.mean(90.0)[0], 12.0)
        self.assertAlmostEqual(f.mean(45.0)[0], 12.0 * 0.5**0.2)
        log = wf.WindField({**BASE, 'turbulence': 'none', 'profile': 'log', 'z0_m': 0.1})
        mo = wf.WindField({**BASE, 'turbulence': 'none', 'profile': 'monin_obukhov', 'z0_m': 0.1, 'stability': 'neutral'})
        for z in (70.0, 110.0):
            self.assertAlmostEqual(log.mean(z)[0], 12.0 * math.log(z / 0.1) / math.log(90 / 0.1))
            self.assertAlmostEqual(mo.mean(z)[0], log.mean(z)[0])

    def test_stable_shear_exceeds_unstable_shear(self):
        stable = wf.WindField({**BASE, 'turbulence': 'none', 'profile': 'monin_obukhov', 'stability': 'stable'})
        unstable = wf.WindField({**BASE, 'turbulence': 'none', 'profile': 'monin_obukhov', 'stability': 'unstable'})
        self.assertGreater(stable.mean(116.0)[0] - stable.mean(64.0)[0], unstable.mean(116.0)[0] - unstable.mean(64.0)[0])
        self.assertLess(wf.stability_factor(90.0, stable.L), 1.0)
        self.assertGreater(wf.stability_factor(90.0, unstable.L), 1.0)

    def test_veer_turns_the_wind_with_height(self):
        f = wf.WindField({**BASE, 'turbulence': 'none', 'veer_deg_per_m': 0.1})
        u, v = f.mean(110.0)
        self.assertAlmostEqual(math.degrees(math.atan2(v, u)), 2.0, places=9)


class Turbulence(unittest.TestCase):
    def test_iec_sigma_component_ratios_and_reproducibility(self):
        f = wf.WindField({**BASE, 'turbulence_class': 'A'})
        self.assertAlmostEqual(f.sigma, 0.16 * (0.75 * 12 + 5.6))
        stds = f.box.reshape(3, -1, f.steps).std(axis=2).mean(axis=1)
        self.assertAlmostEqual(stds[0], f.sigma, delta=0.02 * f.sigma)
        self.assertAlmostEqual(stds[1] / stds[0], 0.8, delta=0.08)
        self.assertAlmostEqual(stds[2] / stds[0], 0.5, delta=0.05)
        again = wf.WindField({**BASE, 'turbulence_class': 'A'})
        np.testing.assert_array_equal(f.box, again.box)
        self.assertFalse(np.array_equal(f.box, wf.WindField({**BASE, 'turbulence_class': 'A', 'seed': 2}).box))

    def test_coherence_follows_the_iec_model(self):
        from scipy.signal import csd, welch
        total = None
        for seed in range(4):
            f = wf.WindField({**BASE, 'duration_s': 1200.0, 'seed': seed, 'components': 1})
            a, b = f.box[0, 2, 2], f.box[0, 3, 2]
            fr, sab = csd(a, b, fs=4, nperseg=512)
            parts = (sab, welch(a, fs=4, nperseg=512)[1], welch(b, fs=4, nperseg=512)[1])
            total = parts if total is None else tuple(x + y for x, y in zip(total, parts))
        coh = np.abs(total[0]) / np.sqrt(total[1] * total[2])
        r, Lc = 13.0, 8.1 * 0.7 * 60
        for k in (2, 5, 10):
            model = math.exp(-12 * math.sqrt((fr[k] * r / 12) ** 2 + (0.12 * r / Lc) ** 2))
            self.assertAlmostEqual(coh[k], model, delta=0.08)

    def test_extreme_operating_gust_shape(self):
        args = dict(start_s=5.0, rotor_diameter_m=80.0, hub_height_m=90.0)
        self.assertEqual(wf.eog(4.9, 12.0, **args), 0.0)
        self.assertAlmostEqual(wf.eog(15.5, 12.0, **args), 0.0, places=9)
        samples = [wf.eog(5.0 + t, 12.0, **args) for t in np.linspace(0, 10.5, 211)]
        self.assertLess(min(samples), 0)          # the dip before the gust
        self.assertGreater(max(samples), -2 * min(samples))


class Simulation(unittest.TestCase):
    def test_lidar_previews_the_hub_wind(self):
        config = {**BASE, 'duration_s': 200.0, 'dt_s': 0.1}
        elements = [{'element': 'wind_field', 'field': config, 'output': 'wind_speed'},
                    {'element': 'lidar', 'output': 'lidar', 'distance_m': 60.0, 'cone_half_angle_deg': 0.0, 'range_gate_m': 0.0, 'beams': 1}]
        t, s = control.simulate(elements, duration=60.0, dt=0.1)
        lead = int(round(60.0 / 12.0 / 0.1))
        np.testing.assert_allclose(s['lidar'][:-lead], s['wind_speed'][lead:], atol=1e-9)

    def test_turbine_samples_the_field_per_element(self):
        spec, parts = _aoc()
        plant = control_blocks.turbine_dynamics({'config': {'fixed_rpm': 64.0}}, {'spec': spec, **parts})['dynamics']
        model = dynamics.Turbine(spec, **parts)
        hub = model.hub_height
        uniform = wf.WindField({**BASE, 'hub_height_m': hub, 'width_m': 40.0, 'turbulence': 'none', 'alpha': 0.0, 'hub_speed_m_s': 10.0})
        sheared = wf.WindField({**BASE, 'hub_height_m': hub, 'width_m': 40.0, 'turbulence': 'none', 'alpha': 0.3, 'hub_speed_m_s': 10.0})
        results = {}
        for name, f in (('uniform', uniform), ('sheared', sheared)):
            elements = [{'element': 'wind_field', 'field': f.config, 'output': 'wind_speed'},
                        {'element': 'source', 'output': 'gen_torque', 'kind': 'constant', 'value': 0.0}, *plant]
            t, s = control.simulate(elements, duration=4.0, dt=0.02, initial={'pitch': 0.0})
            results[name] = s
        steady = control.simulate([{'element': 'source', 'output': 'wind_speed', 'kind': 'constant', 'value': 10.0},
                                   {'element': 'source', 'output': 'gen_torque', 'kind': 'constant', 'value': 0.0}, *plant],
                                  duration=4.0, dt=0.02, initial={'pitch': 0.0})[1]
        np.testing.assert_allclose(results['uniform']['aero_power'], steady['aero_power'], rtol=1e-9)
        # shear makes the root moment vary once per revolution
        late = slice(100, None)
        self.assertGreater(np.ptp(results['sheared']['root_flap_moment'][late]), 3 * np.ptp(results['uniform']['root_flap_moment'][late]))

    def test_block_with_gust_and_rotor_average(self):
        spec, parts = _aoc()
        out = control_blocks.abl_wind({'config': {'hub_speed_m_s': 10.0, 'grid_points': 5, 'duration_s': 120.0, 'dt_s': 0.2,
                                                  'gust': {'kind': 'EOG', 'start_s': 20.0}}}, {'spec': spec, **parts})
        self.assertAlmostEqual(out['values']['hub_height_m'], dynamics.Turbine(spec, **parts).hub_height, delta=1e-9)
        self.assertEqual(len(out['table']['rows']), 11)
        t, s = control.simulate(out['dynamics'], duration=40.0, dt=0.2)
        self.assertIn('rotor_wind', s)
        self.assertLess(np.std(s['rotor_wind']), np.std(s['wind_speed']))  # spatial averaging


if __name__ == '__main__':
    unittest.main()
