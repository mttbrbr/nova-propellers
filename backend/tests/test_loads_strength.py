"""Rainflow fatigue, damage-equivalent loads, blade strength and deflection checks."""
import math
import unittest

import numpy as np

from nova.blocks import control as control_blocks
from nova.blocks import engine, fem
from nova.physics import control, fatigue, rotors, strength


class Rainflow(unittest.TestCase):
    def test_astm_e1049_example(self):
        cycles = fatigue.rainflow([-2, 1, -3, 5, -1, 3, -4, 4, -2])
        counts = {}
        for r, _, n in cycles:
            counts[r] = counts.get(r, 0.0) + n
        self.assertEqual(counts, {3.0: 0.5, 4.0: 1.5, 6.0: 0.5, 8.0: 1.0, 9.0: 0.5})

    def test_sine_equivalent_load_is_its_range(self):
        t = np.linspace(0, 100, 100001)
        x = 3.0 + 2.0 * np.sin(2 * math.pi * 0.5 * t)
        self.assertAlmostEqual(fatigue.equivalent_load(x, 10.0, 100.0, 0.5), 4.0, delta=0.01)
        # Miner: 50 cycles of range 4 on N = 1e6 (1 / S)^m … at S_ref = 4, N_ref = 1000 → 50/1000
        self.assertAlmostEqual(fatigue.miner(x, 4.0, 4.0, 1000.0), 0.05, delta=1e-3)

    def test_simulation_reports_fatigue(self):
        elements = [{'element': 'source', 'output': 'load', 'kind': 'sine', 'value': 0.0, 'amplitude': 1.0, 'frequency_hz': 1.0}]
        out = control_blocks.control_simulation({'config': {'duration_s': 20.0, 'dt_s': 0.001, 'fatigue': {'load': 4},
                                                            'sn_curves': {'load': {'reference_range': 2.0, 'reference_cycles': 1e7}},
                                                            'lifetime_years': 20.0, 'occurrence': 0.1}},
                                                {'dynamics': elements})
        values = out['values']
        # 19.5 full cycles plus the half cycles at the ends of the record
        self.assertAlmostEqual(values['load_del'], 2.0, delta=0.02)
        self.assertAlmostEqual(values['load_damage'], 20 / 1e7, delta=0.05 * 20 / 1e7)
        self.assertAlmostEqual(values['load_lifetime_damage'], values['load_damage'] * 20 * 365.25 * 86400 * 0.1 / 20.0, delta=1e-6)


class Beam(unittest.TestCase):
    def test_uniform_load_cantilever(self):
        L, q, EI = 10.0, 50.0, 2.0e6
        r = np.linspace(0.0, L, 2001)
        M = strength.moments(r, np.full_like(r, q))
        self.assertAlmostEqual(M[0], q * L**2 / 2, delta=1e-4 * q * L**2)
        w = strength.deflection(r, M, np.full_like(r, EI))
        self.assertAlmostEqual(w[-1], q * L**4 / (8 * EI), delta=1e-3 * q * L**4 / (8 * EI))


class BladeStrength(unittest.TestCase):
    def _run(self, **config):
        spec = rotors.merged({'kind': 'hawt'})
        layup = fem.blade_layup({'config': {**engine.BLOCKS['blade_layup']['defaults'], 'construction': 'composite'}}, {'spec': spec})
        return fem.blade_strength({'config': config}, {'spec': spec, 'blade': layup['blade'], 'layup': layup['layup']})

    def test_operating_root_moment_matches_thrust(self):
        out = self._run(cases=['operating'], gamma_f=1.0)
        result = rotors.analyze(rotors.merged({'kind': 'hawt'}))
        st = result['stations']
        r = np.array([s['radius_m'] for s in st])
        moment = np.trapezoid(np.array([s['d_thrust_n_m'] for s in st]) / 3 * (r - 0.5), r)
        self.assertAlmostEqual(out['values']['operating_root_flap_moment_nm'], moment, delta=0.05 * moment)

    def test_factors_and_clearance(self):
        base = self._run(cases=['parked'], gamma_f=1.0, unloaded_clearance_m=1.0)['values']
        factored = self._run(cases=['parked'], gamma_f=1.35, unloaded_clearance_m=1.0)['values']
        self.assertAlmostEqual(factored['tip_deflection_factored_m'], 1.35 * base['tip_deflection_factored_m'], delta=1e-9)
        self.assertAlmostEqual(factored['tip_deflection_m'], base['tip_deflection_m'], delta=1e-9)
        self.assertAlmostEqual(factored['tower_clearance_m'], 1.0 - factored['tip_deflection_factored_m'])
        self.assertAlmostEqual(factored['strain_reserve_factor'] * 1.35, base['strain_reserve_factor'], delta=0.02 * base['strain_reserve_factor'])
        stronger = self._run(cases=['parked'], extreme_wind_m_s=70.0)['values']
        self.assertLess(stronger['strain_reserve_factor'], self._run(cases=['parked'])['values']['strain_reserve_factor'])


if __name__ == '__main__':
    unittest.main()


class DesignLoadCases(unittest.TestCase):
    def test_weibull_weighted_lifetime_loads_and_extremes(self):
        spec = rotors.merged({'kind': 'hawt'})
        grids = {'tsr_grid': [2.0, 4.0, 6.0, 8.0, 10.0, 12.0], 'pitch_grid': [0.0, 5.0, 10.0, 20.0, 30.0]}
        wind = control_blocks.abl_wind({'config': {'hub_height_m': 20.0, 'width_m': 11.0, 'grid_points': 3, 'duration_s': 80.0, 'dt_s': 0.1}},
                                       {'spec': spec})
        law = control_blocks.torque_law({'config': {'rated_torque_nm': 1800.0}}, {'spec': spec, 'dynamics': wind['dynamics']})
        pitch = {'element': 'pid', 'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 12.0, 'kp': 4.0, 'ki': 1.5, 'min': 0.0,
                 'max': 30.0, 'reverse': True}
        plant = control_blocks.rotor_dynamics({'config': {'inertia_kg_m2': 300.0, **grids}}, {'spec': spec, 'dynamics': law['dynamics'] + [pitch]})
        config = {'cases': [{'name': 'fatigue', 'kind': 'fatigue', 'wind_speeds': [6.0, 12.0], 'bin_width_m_s': 6.0},
                            {'name': 'ultimate', 'kind': 'ultimate', 'wind_speeds': [12.0], 'turbulence': 'ETM', 'safety_factor': 1.35}],
                  'weibull': {'mean_speed_m_s': 8.0, 'shape': 2.0}, 'fatigue': {'thrust': 4.0}, 'extremes': ['thrust'],
                  'duration_s': 40.0, 'dt_s': 0.02, 'transient_s': 10.0, 'initial': {'gen_torque': 0.0, 'pitch': 0.0},
                  'initial_rpm_schedule': [[6.0, 60.0], [12.0, 114.0]]}
        out = control_blocks.load_cases({'config': config}, {'dynamics': plant['dynamics']})
        rows, values = out['table']['rows'], out['values']
        self.assertEqual(values['simulations'], 3.0)
        fat = [r for r in rows if r['kind'] == 'fatigue']
        expected = sum(r['probability'] * r['thrust_del'] ** 4 for r in fat) ** 0.25
        self.assertAlmostEqual(values['thrust_lifetime_del'], expected, delta=1e-9 * expected)
        ult = [r for r in rows if r['kind'] == 'ultimate'][0]
        self.assertAlmostEqual(values['thrust_design_max'], 1.35 * ult['thrust_max'])
        self.assertGreater(values['aep_dynamic_kwh'], 0.0)
        # Weibull bins [3, 9) and [9, 15) of a mean-8 m/s distribution
        scale = 8.0 / math.gamma(1.5)
        p = math.exp(-(3 / scale) ** 2) - math.exp(-(9 / scale) ** 2)
        self.assertAlmostEqual(fat[0]['probability'], p, places=9)
