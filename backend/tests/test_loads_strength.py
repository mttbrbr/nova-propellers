"""Rainflow fatigue, damage-equivalent loads, blade strength and deflection checks."""
import math
import unittest

import numpy as np

from nova.blocks import control as control_blocks
from nova.blocks import engine, fem
from nova.physics import fatigue, rotors, strength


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


class LaminateStrength(unittest.TestCase):
    def test_unidirectional_first_ply_failure_is_the_fibre_strength(self):
        from nova.physics.layup import LIBRARY, Laminate, Layup
        layup = Layup({'components': [{'region': 'shell', 'plies': [{'material': 'glass_ud', 'thickness_m': 1e-3}]}]})
        lam = Laminate()
        Q, rho = layup.plies['glass_ud']
        lam.add(Q, rho, 2e-3, 0.0, 'glass_ud')
        allow = lam.allowable_strains(layup.strengths)
        E1 = LIBRARY['glass_ud']['E1_pa']
        self.assertAlmostEqual(allow['tension'][0], LIBRARY['glass_ud']['Xt_pa'] / E1, delta=1e-9)
        self.assertAlmostEqual(allow['compression'][0], LIBRARY['glass_ud']['Xc_pa'] / E1, delta=1e-9)
        # ±45° plies fail far earlier in shear/transverse than along the fibres, never later
        angled = Laminate()
        angled.add(Q, rho, 1e-3, 45.0, 'glass_ud')
        angled.add(Q, rho, 1e-3, -45.0, 'glass_ud')
        self.assertLess(angled.allowable_strains(layup.strengths)['tension'][0], allow['tension'][0])

    def test_bending_stiffness_closed_forms(self):
        from nova.physics.layup import Laminate, stiffness
        Q, rho = stiffness({'E_pa': 7e10, 'G_pa': 7e10 / 2.66, 'density_kg_m3': 2700.0}, 'al')
        plate = Laminate()
        plate.add(Q, rho, 0.01, 0.0, 'al')
        D = plate.bending_stiffness()
        nu = Q[0, 1] / Q[1, 1]
        self.assertAlmostEqual(D[0, 0], 7e10 * 0.01**3 / (12 * (1 - nu * nu)), delta=1e-6 * D[0, 0])
        # symmetric sandwich: two faces t_f at ±(c + t_f)/2 over a core with no stiffness
        Qc, _ = stiffness({'E_pa': 1.0, 'G_pa': 0.4, 'density_kg_m3': 100.0}, 'core')
        sandwich = Laminate()
        for q, t in ((Q, 0.001), (Qc, 0.02), (Q, 0.001)):
            sandwich.add(q, 1.0, t, 0.0, 'x')
        d = 0.021
        expected = Q[0, 0] * (2 * 0.001**3 / 12 + 2 * 0.001 * (d / 2) ** 2)
        self.assertAlmostEqual(sandwich.bending_stiffness()[0, 0], expected, delta=1e-3 * expected)
        # an unsymmetric single-face sandwich is much softer (B coupling removed)
        single = Laminate()
        for q, t in ((Q, 0.002), (Qc, 0.02)):
            single.add(q, 1.0, t, 0.0, 'x')
        self.assertLess(single.bending_stiffness()[0, 0], 0.1 * expected)

    def test_strength_data_must_be_complete(self):
        from nova.physics.layup import Layup, LayupError
        with self.assertRaisesRegex(LayupError, 'strength data needs'):
            Layup({'materials': {'m': {'E1_pa': 4e10, 'E2_pa': 1e10, 'G12_pa': 4e9, 'density_kg_m3': 1900.0, 'Xt_pa': 1e9}},
                   'components': [{'region': 'shell', 'plies': [{'material': 'm', 'thickness_m': 1e-3}]}]})

    def test_blade_check_reports_ply_and_buckling_reserves(self):
        spec = rotors.merged({'kind': 'hawt'})
        defaults = {**engine.BLOCKS['blade_layup']['defaults'], 'construction': 'composite'}

        def run(**layup_config):
            layup = fem.blade_layup({'config': {**defaults, **layup_config}}, {'spec': spec})
            return fem.blade_strength({'config': {}}, {'spec': spec, 'blade': layup['blade'], 'layup': layup['layup']})
        out = run()
        values = out['values']
        self.assertEqual(values['reserve_factor'], min(values['strain_reserve_factor'], values['ply_reserve_factor'],
                                                       values['buckling_reserve_factor']))
        self.assertTrue(any('panel buckling' in n for n in out['notes']))
        rows = [r for r in out['table']['rows'] if r['case'] == 'parked']
        self.assertTrue(all('reserve_ply' in r and 'reserve_buckling' in r for r in rows))
        # a thicker trailing-edge core stiffens the governing panel
        components = [dict(c) for c in defaults['components']]
        for c in components:
            if c['name'] == 'TE panel (balsa)':
                c['thickness_scale'] = 2.0
        self.assertGreater(run(components=components)['values']['buckling_reserve_factor'], values['buckling_reserve_factor'])
        thin = fem.blade_layup({'config': {**engine.BLOCKS['blade_layup']['defaults']}}, {'spec': spec})
        plain = fem.blade_strength({'config': {}}, {'spec': spec, 'blade': thin['blade'], 'layup': thin['layup']})['values']
        self.assertNotIn('ply_reserve_factor', plain)
        self.assertEqual(plain['reserve_factor'], plain['strain_reserve_factor'])


class StandstillCases(unittest.TestCase):
    def test_parked_and_idling_on_the_aeroelastic_model(self):
        import os
        import sys
        sys.path.insert(0, os.path.dirname(__file__))
        from test_dynamics import _aoc

        from nova.physics import wind_field
        self.assertAlmostEqual(wind_field.iec_sigma(40.0, 'B', 'EWM'), 4.4)
        spec, parts = _aoc()
        wind = control_blocks.abl_wind({'config': {'grid_points': 3, 'duration_s': 40.0, 'dt_s': 0.1}}, {'spec': spec, **parts})
        law = control_blocks.torque_law({'config': {'rated_torque_nm': 7000.0}}, {'spec': spec, 'dynamics': wind['dynamics']})
        pid = {'element': 'pid', 'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 6.8, 'kp': 8.0, 'ki': 3.0, 'min': 0.0,
               'max': 30.0, 'reverse': True}
        plant = control_blocks.turbine_dynamics({'config': {'initial_rpm': 64.0}}, {'spec': spec, **parts,
                                                                                    'dynamics': law['dynamics'] + [pid]})
        common = {'wind_speeds': [36.0], 'turbulence': 'EWM', 'kind': 'ultimate', 'safety_factor': 1.35}
        config = {'cases': [{'name': 'DLC 6.1', 'operation': 'parked', 'yaw_misalignment_deg': 8.0, **common},
                            {'name': 'DLC 6.1 flat', 'operation': 'parked', 'pitch_deg': 0.0, **common},
                            {'name': 'DLC 6.4 idling', 'operation': 'idling', **common}],
                  'fatigue': {}, 'extremes': ['thrust', 'rotor_speed', 'pitch'], 'duration_s': 12.0, 'dt_s': 0.04, 'transient_s': 4.0}
        out = control_blocks.load_cases({'config': config}, {'dynamics': plant['dynamics']})
        rows = {r['case']: r for r in out['table']['rows']}
        feathered, flat, idling = rows['DLC 6.1'], rows['DLC 6.1 flat'], rows['DLC 6.4 idling']
        for row in (feathered, flat):
            self.assertEqual(row['rotor_speed_max'], 0.0)
        self.assertEqual(feathered['pitch_min'], 90.0)  # the pitch controller is replaced by the parked pitch
        self.assertGreater(flat['thrust_max'], 4 * feathered['thrust_max'])  # blades broadside to the wind
        self.assertLess(idling['rotor_speed_max'], 1.0)
        self.assertTrue(any('Parked / idling' in n for n in out['notes']))
        self.assertNotIn('aep_dynamic_kwh', out['values'])


class Extrapolation(unittest.TestCase):
    def test_return_level_of_a_weibull_tail(self):
        from nova.physics import extremes as ex
        mu, u, a, k, n, T = 0.0, 1.0, 0.5, 2.0, 50.0, 600.0
        model = {'peaks': np.array([u]), 'mean': mu, 'threshold': u, 'shape': k, 'a': a, 'tail_share': math.exp(-a), 'per_history': n,
                 'max': u}
        target = T / (50 * ex.YEAR_S)
        expected = math.sqrt(-math.log(1 - (1 - target) ** (1 / n)) / a)
        self.assertAlmostEqual(ex.return_level([model], [1.0], T, 50.0), expected, delta=1e-6)
        self.assertLess(ex.return_level([model], [0.5], T, 50.0), expected)  # half the time at this wind speed

    def test_peaks_and_fit_of_a_gaussian_process(self):
        from nova.physics import extremes as ex
        rng = np.random.default_rng(3)
        t = np.arange(0, 600, 0.05)
        histories = []
        for _ in range(3):
            phases = rng.uniform(0, 2 * math.pi, 40)
            freqs = np.linspace(0.2, 0.4, 40)
            histories.append(sum(np.cos(2 * math.pi * f * t + p) for f, p in zip(freqs, phases)) / math.sqrt(20))
        model = ex.fit(histories)
        # narrow-band Gaussian, σ = 1: about one peak per mean up-crossing period, Rayleigh peaks exp(−x²/2)
        self.assertAlmostEqual(model['per_history'], 600 * 0.3, delta=0.15 * 600 * 0.3)
        self.assertAlmostEqual(model['threshold'], 1.4, delta=0.1)
        self.assertAlmostEqual(model['shape'], 2.0, delta=0.4)
        level = ex.return_level([model], [1.0], 600.0, 50.0)
        n = model['per_history']
        exact = math.sqrt(-2 * math.log(1 - (1 - 600.0 / (50 * ex.YEAR_S)) ** (1 / n)))
        self.assertGreater(level, model['max'])
        self.assertAlmostEqual(level, exact, delta=0.15 * exact)

    def test_extrapolation_case(self):
        spec = rotors.merged({'kind': 'hawt'})
        grids = {'tsr_grid': [2.0, 4.0, 6.0, 8.0, 10.0, 12.0], 'pitch_grid': [0.0, 5.0, 10.0, 20.0, 30.0]}
        wind = control_blocks.abl_wind({'config': {'hub_height_m': 20.0, 'width_m': 11.0, 'grid_points': 3, 'duration_s': 120.0, 'dt_s': 0.1}},
                                       {'spec': spec})
        law = control_blocks.torque_law({'config': {'rated_torque_nm': 1800.0}}, {'spec': spec, 'dynamics': wind['dynamics']})
        plant = control_blocks.rotor_dynamics({'config': {'inertia_kg_m2': 300.0, **grids}}, {'spec': spec, 'dynamics': law['dynamics']})
        config = {'cases': [{'name': 'DLC 1.1', 'kind': 'extrapolation', 'wind_speeds': [6.0, 9.0], 'seeds': 2}],
                  'weibull': {'mean_speed_m_s': 8.0, 'shape': 2.0}, 'fatigue': {}, 'extremes': ['thrust'],
                  'duration_s': 120.0, 'dt_s': 0.05, 'transient_s': 20.0, 'initial': {'gen_torque': 0.0, 'pitch': 0.0},
                  'initial_rpm_schedule': [[6.0, 60.0], [9.0, 90.0]]}
        out = control_blocks.load_cases({'config': config}, {'dynamics': plant['dynamics']})
        values, rows = out['values'], out['table']['rows']
        level = values['thrust_extrapolated_50y']
        self.assertGreater(level, max(r['thrust_max'] for r in rows))
        self.assertAlmostEqual(values['thrust_design_max'], 1.25 * level)
        self.assertIn('return level × 1.25', out['table']['design_sources']['thrust'])
        self.assertEqual(values['thrust_extrapolation_reliable'], 0.0)  # 2 × 100 s per wind speed: far below the IEC hour
        self.assertTrue(any(n.startswith('Extrapolation on too little data') for n in out['notes']))
        self.assertNotIn('thrust_design_min', values)
        self.assertTrue(all('thrust_peak_threshold' in r for r in rows))
        histories = out['table']['histories']
        self.assertEqual(len(histories), len(rows))
        for h, r in zip(histories, rows):  # the reduced series keeps the extremes
            self.assertAlmostEqual(max(h['signals']['thrust']), r['thrust_max'])
            self.assertLessEqual(len(h['time']), 800)


if __name__ == '__main__':
    unittest.main()
