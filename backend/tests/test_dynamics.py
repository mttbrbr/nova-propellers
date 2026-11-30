"""Aeroelastic time-domain turbine: steady state, free decay, closed loop."""
import math
import unittest

import numpy as np

from nova.adapters import openfast_structure as st
from nova.blocks import control as control_blocks
from nova.blocks import engine
from nova.blocks.templates import TEMPLATES
from nova.physics import control, coupled, dynamics, rotors


def _aoc():
    nodes = {n['id']: n for n in TEMPLATES['structural_campbell']['nodes']}
    spec = engine._operating(nodes['operating'], {'spec': engine._rotor(nodes['rotor'], {})['spec']})['spec']
    parts = {'blade': st.blade_record(nodes['blade']['config']), 'tower': st.tower_record(nodes['tower']['config']),
             'hub': st.hub_record(nodes['hub']['config']), 'nacelle': st.nacelle_record(nodes['nacelle']['config'])}
    return spec, parts


class Turbine(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.parts = _aoc()
        built, rotor, _ = rotors.build(rotors.merged(cls.spec))
        cls.V, cls.rpm = rotors.resolve_operating(built, rotor)

    def test_steady_state_matches_bemt(self):
        model = dynamics.Turbine(self.spec, **self.parts)
        omega = self.rpm * math.pi / 30
        history = [model.step(0.02, self.V, 0.0, 0.0, fixed_speed=omega) for _ in range(400)]
        last = history[-100:]
        reference = rotors.analyze(self.spec)['performance']
        self.assertAlmostEqual(np.mean([h['aero_power'] for h in last]), reference['power_w'], delta=0.005 * reference['power_w'])
        self.assertAlmostEqual(np.mean([h['thrust'] for h in last]), reference['thrust_n'], delta=0.005 * reference['thrust_n'])
        self.assertGreater(np.mean([h['tower_top_fa'] for h in last]), 0)
        self.assertGreater(np.mean([h['tip_flap_b1'] for h in last]), 0)

    def test_free_decay_at_the_coupled_frequency(self):
        model = dynamics.Turbine(self.spec, **self.parts)
        fa = model.tower.families.index('fa')
        model.x[fa] = 0.01 / abs(model.tower.A_u[2, fa])
        omega = self.rpm * math.pi / 30
        dt = 0.005
        trace = np.array([model.step(dt, self.V, 0.0, 0.0, fixed_speed=omega, aero=False)['tower_top_fa'] for _ in range(2400)])
        crossings = np.nonzero(np.diff(np.signbit(trace - trace.mean())))[0]
        period = 2 * np.mean(np.diff(crossings)) * dt
        blade = coupled.Blade(model.beam, omega, model.hub_r, {'flap': 2, 'edge': 1}, {})
        found = coupled.modes(coupled.System(model.tower, blade, 3, omega, model.offset, model.system.hub_ring))
        expected = next(m['frequency_hz'] for m in found if m['dominant'] == 'tower_fa')
        self.assertAlmostEqual(1 / period, expected, delta=0.02 * expected)


class ClosedLoop(unittest.TestCase):
    def test_pitch_controller_holds_speed_above_rated(self):
        spec, parts = _aoc()
        law = control_blocks.torque_law({'config': {'rated_torque_nm': 7000.0}}, {'spec': spec})
        plant = control_blocks.turbine_dynamics({'config': {'initial_rpm': 64.0}}, {'spec': spec, **parts})
        elements = [{'element': 'source', 'output': 'wind_speed', 'kind': 'constant', 'value': 15.0}, *law['dynamics'],
                    {'element': 'pid', 'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 6.8, 'kp': 8.0, 'ki': 3.0,
                     'min': 0.0, 'max': 30.0, 'reverse': True, 'offset': 12.0}, *plant['dynamics']]
        t, s = control.simulate(elements, duration=25.0, dt=0.04, initial={'pitch': 12.0, 'gen_torque': 0.0},
                                record=['rotor_speed', 'pitch', 'tower_top_fa'])
        tail = t >= 18.0
        self.assertAlmostEqual(np.mean(s['rotor_speed'][tail]), 6.8, delta=0.1)
        self.assertGreater(np.mean(s['pitch'][tail]), 5.0)


class AeroEffects(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.spec, cls.parts = _aoc()
        built, rotor, _ = rotors.build(rotors.merged(cls.spec))
        cls.V, cls.rpm = rotors.resolve_operating(built, rotor)
        cls.omega = cls.rpm * math.pi / 30

    def _steady(self, model, steps=300, **kw):
        history = [model.step(0.02, self.V, 0.0, 0.0, fixed_speed=self.omega, **kw) for _ in range(steps)]
        return history[-100:]

    def test_dynamic_stall_is_static_in_steady_flow_and_lags_in_a_ramp(self):
        plain = self._steady(dynamics.Turbine(self.spec, **self.parts))
        stall = self._steady(dynamics.Turbine(self.spec, **self.parts, dynamic_stall=True))
        p0, p1 = np.mean([h['aero_power'] for h in plain]), np.mean([h['aero_power'] for h in stall])
        self.assertAlmostEqual(p1, p0, delta=1e-3 * abs(p0))
        model = dynamics.Turbine(self.spec, **self.parts, dynamic_stall=True)
        r = np.full(model.ds_slope.shape, model.r[len(model.r) // 2])
        polar = model.rotor.section
        W = np.full(r.shape, 30.0)
        re = np.full(r.shape, 1e6)
        cl_low, _ = polar(np.full(r.shape, 4.0), re, r)
        model._dynamic_stall(np.full(r.shape, 4.0), cl_low, W, 0.0)
        cl_high, _ = polar(np.full(r.shape, 25.0), re, r)
        fast = model._dynamic_stall(np.full(r.shape, 25.0), cl_high, W, 1e-3)
        self.assertTrue(np.all(fast > cl_high + 0.05))  # the flow is still attached: lift overshoot
        for _ in range(200):
            settled = model._dynamic_stall(np.full(r.shape, 25.0), cl_high, W, 0.01)
        np.testing.assert_allclose(settled, cl_high, atol=1e-6)

    def test_yaw_misalignment_reduces_power(self):
        straight = np.mean([h['aero_power'] for h in self._steady(dynamics.Turbine(self.spec, **self.parts))])
        yawed = self._steady(dynamics.Turbine(self.spec, **self.parts), yaw_deg=30.0)
        ratio = np.mean([h['aero_power'] for h in yawed]) / straight
        self.assertGreater(ratio, math.cos(math.radians(30.0)) ** 3 - 0.1)
        self.assertLess(ratio, math.cos(math.radians(30.0)))
        # the in-plane wind makes the blade load vary once per revolution
        self.assertGreater(np.std([h['root_flap_moment_b1'] for h in yawed]), 0.05 * abs(np.mean([h['root_flap_moment_b1'] for h in yawed])))

    def test_tower_shadow_of_an_upwind_rotor(self):
        nacelle = {**self.parts['nacelle'], 'overhang_m': -1.341}
        parts = {**self.parts, 'nacelle': nacelle}
        clear = dynamics.Turbine(self.spec, **parts)
        shadow = dynamics.Turbine(self.spec, **parts, tower_shadow=True, tower_diameter_m=1.5)
        self.assertIsNotNone(shadow.shadow)
        self.assertIsNone(dynamics.Turbine(self.spec, **self.parts, tower_shadow=True, tower_diameter_m=1.5).shadow)  # downwind rotor
        a, b = self._steady(clear), self._steady(shadow)
        self.assertLess(np.mean([h['aero_power'] for h in b]), np.mean([h['aero_power'] for h in a]))
        # three dips per revolution in thrust
        self.assertGreater(np.std([h['thrust'] for h in b]), 3 * np.std([h['thrust'] for h in a]))
        # the blade pointing down (azimuth π) in front of the tower carries less load than the others
        shadow.psi = math.pi
        _, fn, *_ = shadow.loads(self.V, 0.0, 0.0)
        self.assertLess(fn[0, -2], fn[1, -2])

    def test_block_notes_and_yaw_signal(self):
        plant = control_blocks.turbine_dynamics({'config': {'fixed_rpm': self.rpm}}, {'spec': self.spec, **self.parts})
        self.assertTrue(any('not active for this nacelle' in n for n in plant['notes']))
        elements = [{'element': 'source', 'output': 'wind_speed', 'kind': 'constant', 'value': self.V},
                    {'element': 'source', 'output': 'yaw_misalignment', 'kind': 'constant', 'value': 30.0}, *plant['dynamics']]
        _, s = control.simulate(elements, duration=4.0, dt=0.04, initial={'pitch': 0.0, 'gen_torque': 0.0}, record=['aero_power'])
        _, s0 = control.simulate(elements[:1] + elements[2:], duration=4.0, dt=0.04, initial={'pitch': 0.0, 'gen_torque': 0.0},
                                 record=['aero_power'])
        self.assertLess(s['aero_power'][-1], 0.9 * s0['aero_power'][-1])


if __name__ == '__main__':
    unittest.main()
