"""LQR / LQG design, linear turbine model, sensors, actuators and filters."""
import math
import unittest

import numpy as np

from nova.blocks import control as control_blocks
from nova.blocks import engine
from nova.physics import control, control_design, rotors

GRIDS = {'tsr_grid': [2.0, 3.0, 4.0, 5.0, 6.0, 7.0, 8.0, 9.0, 10.0, 12.0], 'pitch_grid': [-2.0, 0.0, 2.0, 4.0, 6.0, 9.0, 12.0, 16.0, 20.0, 25.0, 30.0]}
RATED_RPM = 110.0
RATED = RATED_RPM * math.pi / 30


def _scalar(a, b, c=1.0):
    return {'states': ['x'], 'inputs': ['u'], 'outputs': ['y'], 'A': np.array([[a]]), 'B': np.array([[b]]), 'C': np.array([[c]]),
            'D': np.zeros((1, 1)), 'Bw': np.array([[1.0]]), 'Dw': np.zeros((1, 1)), 'x0': np.zeros(1), 'u0': np.zeros(1), 'y0': np.zeros(1)}


class Synthesis(unittest.TestCase):
    def test_scalar_lqr_matches_riccati_closed_form(self):
        """ẋ = a x + b u, J = ∫ q x² + r u²: K = (a + √(a² + b² q / r)) / b."""
        a, b, q, r = 0.5, 2.0, 3.0, 0.7
        design = control_design.lqr(_scalar(a, b), state_weights={'x': q}, input_weights={'u': r})
        self.assertAlmostEqual(design['K'][0, 0], (a + math.sqrt(a * a + b * b * q / r)) / b, places=9)
        self.assertAlmostEqual(design['poles'][0].real, -math.sqrt(a * a + b * b * q / r), places=9)

    def test_bryson_weights(self):
        design = control_design.lqr(_scalar(-1.0, 1.0), state_weights={'x': {'max': 0.5}}, input_weights={'u': {'max': 2.0}})
        reference = control_design.lqr(_scalar(-1.0, 1.0), state_weights={'x': 4.0}, input_weights={'u': 0.25})
        self.assertAlmostEqual(design['K'][0, 0], reference['K'][0, 0], places=12)

    def test_integral_action_removes_steady_error(self):
        model = _scalar(-1.0, 1.0)
        design = control_design.lqr(model, state_weights={'x': 1.0}, input_weights={'u': 1.0}, integral_outputs=['y'],
                                    integral_weights={'y': 10.0})
        self.assertEqual(design['Ki'].shape, (1, 1))
        self.assertTrue(np.all(design['poles'].real < 0))

    def test_scalar_kalman_gain(self):
        """ẋ = a x + w, y = x + v: P = a σv² + √(a² σv⁴ + σw² σv²), L = P / σv²."""
        a, w, v = -0.3, 2.0, 0.5
        observer = control_design.kalman(_scalar(a, 1.0), measured=['y'], measurement_noise={'y': v}, wind_intensity=w)
        P = a * v + math.sqrt(a * a * v * v + w * v)
        self.assertAlmostEqual(observer['L'][0, 0], P / v, places=6)

    def test_unknown_names_are_reported(self):
        with self.assertRaisesRegex(control_design.DesignError, 'unknown names'):
            control_design.lqr(_scalar(-1.0, 1.0), state_weights={'speed': 1.0}, input_weights={'u': 1.0})


class TurbineModel(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = rotors.merged({'kind': 'hawt'})
        cls.linear = control_blocks.turbine_linear_model(
            {'config': {'wind_speeds': [6.0, 12.0, 14.0, 17.0, 20.0], 'rated_power_w': 20000.0, 'rated_rpm': RATED_RPM, 'inertia_kg_m2': 300.0,
                        'controls': ['pitch'], 'include_tower': False, **GRIDS}}, {'spec': cls.spec})

    def test_operating_points_and_derivative_signs(self):
        rows = self.linear['table']['rows']
        self.assertEqual(rows[0]['region'], '2')
        self.assertTrue(all(r['region'] == '3' for r in rows[1:]))
        pitches = [r['pitch_deg'] for r in rows[1:]]
        self.assertTrue(all(b > a for a, b in zip(pitches, pitches[1:])))
        for r in rows[1:]:
            self.assertAlmostEqual(r['power_w'], 20000.0, delta=1.0)
            self.assertLess(r['dQ_dpitch_nm_deg'], 0)  # feathering reduces torque
            self.assertLess(r['dQ_domega_nms'], 0)     # aerodynamic speed damping above rated
            self.assertGreater(r['dQ_dV_ns'], 0)

    def test_tower_mode_adds_aerodynamic_damping(self):
        out = control_blocks.turbine_linear_model(
            {'config': {'wind_speeds': [14.0], 'rated_power_w': 20000.0, 'rated_rpm': RATED_RPM, 'inertia_kg_m2': 300.0, 'controls': ['pitch'],
                        'tower_frequency_hz': 1.0, 'tower_modal_mass_kg': 5000.0, 'tower_damping_pct': 0.0, **GRIDS}}, {'spec': self.spec})
        point = out['model']['points'][0]
        A = np.array(point['A'])
        states = out['model']['states']
        v = states.index('tower_fa_velocity')
        self.assertLess(A[v, v], 0)  # −dT/dV / m with zero structural damping
        self.assertIn('tower_top_fa_acceleration', out['model']['outputs'])

    def _closed_loop(self, feedback):
        config = {'feedback': feedback, 'state_weights': {'rotor_speed': {'max': 0.1}}, 'input_weights': {'pitch_command': {'max': 2.0}},
                  'integral_outputs': ['rotor_speed'], 'integral_weights': {'rotor_speed': {'max': 0.05}},
                  'measured_outputs': ['rotor_speed'], 'measurement_noise': {'rotor_speed': 1e-4}, 'estimate_wind': feedback == 'kalman',
                  'estimate_signals': {'wind_speed': 'wind_estimate'} if feedback == 'kalman' else {},
                  'limits': {'pitch_command': [0.0, 30.0]}, 'schedule_signal': 'wind_estimate' if feedback == 'kalman' else 'wind_speed'}
        model = {**self.linear['model'], 'points': self.linear['model']['points'][1:]}
        controller = control_blocks.lqr_controller({'config': config}, {'model': model})
        op = model['points'][1]['operating_point']
        plant = control_blocks.rotor_dynamics({'config': {'inertia_kg_m2': 300.0, 'initial_rpm': RATED_RPM, **GRIDS}}, {'spec': self.spec})
        elements = [{'element': 'source', 'output': 'wind_speed', 'kind': 'step', 'value': 14.0, 'amplitude': 2.0, 'time': 10.0},
                    {'element': 'source', 'output': 'gen_torque', 'kind': 'constant', 'value': op['gen_torque']},
                    *controller['dynamics'], *plant['dynamics']]
        t, s = control.simulate(elements, duration=40.0, dt=0.01, initial={'pitch': op['pitch'], 'wind_estimate': 14.0})
        return controller, t, s

    def test_full_state_lqr_holds_rated_speed_through_a_gust(self):
        controller, t, s = self._closed_loop('full_state')
        self.assertEqual(controller['values']['design_points'], 4)
        self.assertAlmostEqual(s['rotor_speed'][-1], RATED, delta=1e-3 * RATED)
        self.assertLess(np.max(np.abs(s['rotor_speed'] - RATED)), 0.02 * RATED)
        self.assertGreater(s['pitch'][-1], s['pitch'][0])

    def test_lqg_estimates_the_wind_and_holds_rated_speed(self):
        controller, t, s = self._closed_loop('kalman')
        self.assertAlmostEqual(s['rotor_speed'][-1], RATED, delta=1e-3 * RATED)
        self.assertLess(np.max(np.abs(s['rotor_speed'] - RATED)), 0.05 * RATED)
        self.assertAlmostEqual(s['wind_estimate'][-1], 16.0, delta=0.6)
        loops = {r['loop'] for r in controller['table']['rows']}
        self.assertEqual(loops, {'open', 'controller', 'observer', 'gains'})


    def test_rate_weighted_lqr_respects_a_rate_limited_pitch_drive(self):
        """A pitch drive limited to 8 °/s: weighting the pitch rate in the design keeps the loop well damped."""
        model = control_blocks.turbine_linear_model(
            {'config': {'wind_speeds': [13.0, 16.0], 'rated_power_w': 20000.0, 'rated_rpm': RATED_RPM, 'inertia_kg_m2': 300.0,
                        'controls': ['pitch'], 'include_tower': False, **GRIDS}}, {'spec': self.spec})['model']
        config = {'feedback': 'full_state', 'state_weights': {'rotor_speed': {'max': 0.1}}, 'input_weights': {'pitch_command': 0.0},
                  'input_rate_weights': {'pitch_command': {'max': 4.0}}, 'rate_limits': {'pitch_command': 8.0},
                  'integral_outputs': ['rotor_speed'], 'integral_weights': {'rotor_speed': {'max': 0.05}},
                  'limits': {'pitch_command': [0.0, 30.0]}, 'schedule_signal': 'wind_speed', 'estimate_wind': False, 'estimate_signals': {}}
        controller = control_blocks.lqr_controller({'config': config}, {'model': model})
        op = model['points'][0]['operating_point']
        plant = control_blocks.rotor_dynamics({'config': {'inertia_kg_m2': 300.0, 'initial_rpm': RATED_RPM, **GRIDS}}, {'spec': self.spec})
        elements = [{'element': 'source', 'output': 'wind_speed', 'kind': 'step', 'value': 13.0, 'amplitude': 2.0, 'time': 5.0},
                    {'element': 'source', 'output': 'gen_torque', 'kind': 'constant', 'value': op['gen_torque']},
                    *controller['dynamics'],
                    {'element': 'actuator', 'input': 'pitch', 'output': 'pitch_applied', 'kind': 'first_order', 'time_constant_s': 0.1,
                     'rate_limit': 8.0},
                    {**plant['dynamics'][0], 'pitch': 'pitch_applied'}]
        t, s = control.simulate(elements, duration=30.0, dt=0.01, initial={'pitch': op['pitch'], 'pitch_applied': op['pitch']})
        self.assertLessEqual(np.max(np.abs(np.diff(s['pitch']))) / 0.01, 8.0 + 1e-6)
        late = t > 20.0
        self.assertLess(np.std(s['rotor_speed'][late]), 1e-3 * RATED)
        self.assertAlmostEqual(s['rotor_speed'][-1], RATED, delta=2e-3 * RATED)


class SimpleTuning(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec = rotors.merged({'kind': 'hawt'})
        cls.model = control_blocks.turbine_linear_model(
            {'config': {'wind_speeds': [13.0, 16.0], 'rated_power_w': 20000.0, 'rated_rpm': RATED_RPM, 'inertia_kg_m2': 300.0,
                        'controls': ['pitch'], 'include_tower': False, **GRIDS}}, {'spec': cls.spec})['model']

    def _chain(self):
        op = self.model['points'][0]['operating_point']
        plant = control_blocks.rotor_dynamics({'config': {'inertia_kg_m2': 300.0, 'initial_rpm': RATED_RPM, **GRIDS}}, {'spec': self.spec})
        pid = {'element': 'pid', 'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': RATED, 'kp': 2.0, 'ki': 0.5, 'min': 0.0,
               'max': 30.0, 'reverse': True, 'offset': op['pitch']}
        return [{'element': 'source', 'output': 'wind_speed', 'kind': 'constant', 'value': 13.0},
                {'element': 'source', 'output': 'gen_torque', 'kind': 'constant', 'value': op['gen_torque']}, pid, *plant['dynamics']]

    def _design(self, tuning):
        config = {'tuning_mode': 'goal', 'feedback': 'full_state', 'goal': {'tuning': tuning, 'speed_error_rpm': 0.5, 'pitch_excursion_deg': 2.0},
                  'schedule_signal': 'wind_speed', 'estimate_wind': False, 'estimate_signals': {}, 'limits': {'pitch_command': [0.0, 30.0]},
                  'preview': {'enabled': True, 'wind_speed_m_s': 13.0, 'duration_s': 20.0, 'dt_s': 0.01, 'gust_start_s': 3.0}}
        return control_blocks.lqr_controller({'config': config}, {'model': self.model, 'dynamics': self._chain()})

    def test_one_knob_and_the_gust_preview(self):
        smooth, tight = self._design(0.2), self._design(0.9)
        self.assertEqual(smooth['table']['tuning_mode'], 'goal')
        def speed(out):
            return out['table']['weights']['state_weights']['rotor_speed']['max']
        self.assertAlmostEqual(speed(smooth) / speed(tight), 10 ** 1.4, delta=1e-9)
        a, b = smooth['values'], tight['values']
        self.assertLess(b['preview_speed_error_pct'], a['preview_speed_error_pct'])  # tighter regulation
        self.assertGreater(b['preview_peak_pitch_rate_deg_s'], a['preview_peak_pitch_rate_deg_s'])  # at the cost of pitch activity
        preview = tight['table']['preview']
        self.assertEqual(preview['plant'], 'rigid rotor')
        self.assertIsNotNone(preview['baseline'])  # the PID it replaces
        self.assertIn('baseline_speed_error_pct', b)
        self.assertGreater(max(preview['signals']['wind']), 13.5)  # the gust
        self.assertLessEqual(len(preview['time']), 700)
        # the controller element itself is unchanged by the preview
        self.assertEqual(tight['dynamics'][-1]['element'], 'state_feedback')
        self.assertEqual(len(tight['dynamics']), len(self._chain()))  # the PID is replaced by the LQR
        self.assertNotIn('pid', [e['element'] for e in tight['dynamics']])

    def test_explicit_weights_switch_to_weights_mode(self):
        config = {'feedback': 'full_state', 'state_weights': {'rotor_speed': {'max': 0.1}}, 'input_weights': {'pitch_command': {'max': 2.0}},
                  'schedule_signal': 'wind_speed',
                  'estimate_wind': False, 'estimate_signals': {}, 'preview': {'enabled': False}}
        out = control_blocks.lqr_controller({'config': config}, {'model': self.model})
        self.assertEqual(out['table']['tuning_mode'], 'weights')
        self.assertEqual(out['table']['weights']['state_weights'], {'rotor_speed': {'max': 0.1}})


class Measurement(unittest.TestCase):
    def _run(self, element, source, duration=10.0, dt=0.01):
        return control.simulate([source, element], duration=duration, dt=dt)

    def test_noise_statistics_and_reproducibility(self):
        source = {'element': 'source', 'output': 'x', 'kind': 'constant', 'value': 2.0}
        sensor = {'element': 'sensor', 'input': 'x', 'output': 'm', 'noise_std': 0.1, 'bias': 0.5, 'seed': 3}
        _, a = self._run(sensor, source, 100.0)
        _, b = self._run(sensor, source, 100.0)
        np.testing.assert_array_equal(a['m'], b['m'])
        self.assertAlmostEqual(a['m'].mean(), 2.5, delta=0.01)
        self.assertAlmostEqual(a['m'].std(), 0.1, delta=0.005)

    def test_delay_quantisation_sampling_and_failure(self):
        source = {'element': 'source', 'output': 'x', 'kind': 'ramp', 'value': 0.0, 'amplitude': 10.0, 'time': 0.0, 'end_time': 10.0}
        t, s = self._run({'element': 'sensor', 'input': 'x', 'output': 'm', 'delay_s': 0.5}, source)
        np.testing.assert_allclose(s['m'][100:], s['x'][50:-50], atol=1e-12)
        t, s = self._run({'element': 'sensor', 'input': 'x', 'output': 'm', 'resolution': 0.25, 'sample_rate_hz': 2.0}, source)
        self.assertTrue(np.allclose(s['m'] / 0.25, np.round(s['m'] / 0.25)))
        self.assertEqual(len(np.unique(s['m'][:100])), 2)  # two samples in the first second
        t, s = self._run({'element': 'sensor', 'input': 'x', 'output': 'm', 'failure': {'mode': 'stuck', 'time_s': 4.0}}, source)
        self.assertTrue(np.all(s['m'][t >= 4.0] == s['m'][np.searchsorted(t, 4.0) - 1]))

    def test_first_order_actuator_and_rate_limit(self):
        step = {'element': 'source', 'output': 'c', 'kind': 'step', 'value': 0.0, 'amplitude': 10.0, 'time': 0.0}
        t, s = self._run({'element': 'actuator', 'input': 'c', 'output': 'p', 'kind': 'first_order', 'time_constant_s': 0.5, 'initial': 0.0}, step, 3.0)
        self.assertAlmostEqual(np.interp(0.5, t, s['p']), 10 * (1 - math.exp(-1)), delta=0.15)
        t, s = self._run({'element': 'actuator', 'input': 'c', 'output': 'p', 'kind': 'second_order', 'frequency_hz': 2.0, 'damping': 0.7,
                          'rate_limit': 5.0, 'initial': 0.0}, step, 4.0)
        self.assertLessEqual(np.max(np.diff(s['p']) / 0.01), 5.0 + 1e-9)
        self.assertAlmostEqual(s['p'][-1], 10.0, delta=0.05)

    def test_notch_filter_removes_its_frequency(self):
        sine = {'element': 'source', 'output': 'x', 'kind': 'sine', 'value': 0.0, 'amplitude': 1.0, 'frequency_hz': 0.5}
        t, s = self._run({'element': 'filter', 'input': 'x', 'output': 'y', 'kind': 'notch', 'frequency_hz': 0.5, 'damping': 0.5,
                          'notch_damping': 0.0}, sine, 60.0, 0.005)
        self.assertLess(np.max(np.abs(s['y'][t > 40])), 0.02)
        t, s = self._run({'element': 'filter', 'input': 'x', 'output': 'y', 'kind': 'lowpass', 'frequency_hz': 0.05}, sine, 60.0, 0.005)
        self.assertLess(np.max(np.abs(s['y'][t > 40])), 0.15)


class Workflow(unittest.TestCase):
    def test_lqr_workflow_with_sensor_and_actuator(self):
        rotor = engine.BLOCKS['rotor_hawt']['defaults']
        nodes = [{'id': 'rotor', 'type': 'rotor_hawt', 'config': rotor},
                 {'id': 'lin', 'type': 'turbine_linear_model', 'config': {'wind_speeds': [13.0, 16.0], 'rated_power_w': 20000.0, 'rated_rpm': RATED_RPM,
                                                                         'inertia_kg_m2': 300.0, 'controls': ['pitch'], 'include_tower': False,
                                                                         'pitch_actuator': {'kind': 'first_order', 'time_constant_s': 0.1}, **GRIDS}},
                 {'id': 'wind', 'type': 'control_source', 'config': {'output': 'wind_speed', 'kind': 'step', 'value': 13.0, 'amplitude': 2.0, 'time': 5.0}},
                 {'id': 'torque', 'type': 'control_source', 'config': {'output': 'gen_torque', 'kind': 'constant', 'value': 20000.0 / RATED}},
                 {'id': 'speed', 'type': 'sensor', 'config': {'preset': 'rotor_speed_encoder', 'output': 'speed_m'}},
                 {'id': 'lqr', 'type': 'lqr_controller', 'config': {'feedback': 'kalman', 'measured_outputs': ['rotor_speed', 'pitch'],
                                                                     'measurement_signals': {'rotor_speed': 'speed_m'},
                                                                     'command_signals': {'pitch_command': 'pitch_command'},
                                                                     'state_weights': {'rotor_speed': {'max': 0.1}},
                                                                     'input_weights': {'pitch_command': {'max': 2.0}}}},
                 {'id': 'drive', 'type': 'actuator', 'config': {'kind': 'first_order', 'time_constant_s': 0.1, 'initial': None, 'rate_limit': None}},
                 {'id': 'plant', 'type': 'rotor_dynamics', 'config': {'inertia_kg_m2': 300.0, 'initial_rpm': RATED_RPM, **GRIDS}},
                 {'id': 'sim', 'type': 'control_simulation', 'config': {'duration_s': 30.0, 'dt_s': 0.01, 'statistics_from_s': 20.0,
                                                                        'initial': {'pitch': 10.0, 'pitch_command': 10.0, 'wind_estimate': 13.0}}}]
        chain = ['wind', 'torque', 'speed', 'lqr', 'drive', 'plant', 'sim']
        edges = [{'source': a, 'source_port': 'dynamics', 'target': b, 'target_port': 'dynamics'} for a, b in zip(chain, chain[1:])]
        edges += [{'source': 'rotor', 'source_port': 'spec', 'target': 'lin', 'target_port': 'spec'},
                  {'source': 'rotor', 'source_port': 'spec', 'target': 'plant', 'target_port': 'spec'},
                  {'source': 'lin', 'source_port': 'model', 'target': 'lqr', 'target_port': 'model'}]
        result = engine.execute({'schema_version': 2, 'kind': 'blocks', 'name': 'lqg', 'nodes': nodes, 'edges': edges})
        self.assertEqual(result['status'], 'succeeded', {k: v.get('error') for k, v in result['blocks'].items()})
        values = result['blocks']['sim']['outputs']['values']
        self.assertAlmostEqual(values['rotor_speed_mean'], RATED, delta=0.01 * RATED)
        self.assertGreater(values['pitch_mean'], 5.0)


if __name__ == '__main__':
    unittest.main()
