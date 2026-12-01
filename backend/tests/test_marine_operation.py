"""Marine propeller in operation: self-propulsion over a resistance curve and the propeller in a ship wake field."""
import math

import numpy as np
import pytest

from nova.physics import marine, rotors

SPEC = rotors.merged({'kind': 'marine'})
RESISTANCE = [{'speed_m_s': v, 'resistance_n': R} for v, R in ((4.0, 90e3), (5.0, 140e3), (6.0, 210e3), (7.0, 310e3), (8.0, 450e3))]


@pytest.fixture(scope='module')
def propulsion():
    return marine.self_propulsion(SPEC, RESISTANCE, [4.0, 5.0, 6.0, 7.0, 8.0], {'max_power_w': 3.0e6, 'max_rpm': 160.0})


def test_thrust_balances_the_resistance(propulsion):
    t = SPEC['marine']['thrust_deduction']
    for row in propulsion['rows']:
        case = {**SPEC, 'operating': {'rpm': row['rpm'], 'velocity_m_s': row['advance_speed_m_s']}}
        thrust = rotors.analyze(case)['performance']['thrust_n']
        assert thrust * (1 - t) == pytest.approx(row['resistance_n'], rel=2e-4)


def test_propulsive_efficiency_is_the_product_of_the_partial_efficiencies(propulsion):
    s = propulsion['summary']
    for row in propulsion['rows']:
        expected = row['open_water_efficiency'] * s['hull_efficiency'] * s['relative_rotative_efficiency']
        assert row['propulsive_efficiency'] == pytest.approx(expected, rel=2e-4)  # thrust solved to 1e-4
        assert row['brake_power_w'] == pytest.approx(row['delivered_power_w'] / s['shaft_efficiency'])


def test_engine_limit_gives_the_top_speed(propulsion):
    rows, top = propulsion['rows'], propulsion['summary']['top_speed_m_s']
    power = np.interp(top, [r['ship_speed_m_s'] for r in rows], [r['brake_power_w'] for r in rows])
    rpm = np.interp(top, [r['ship_speed_m_s'] for r in rows], [r['rpm'] for r in rows])
    assert power == pytest.approx(3.0e6, rel=1e-6) or rpm == pytest.approx(160.0, rel=1e-6)
    assert rows[0]['ship_speed_m_s'] < top < rows[-1]['ship_speed_m_s']


def test_self_propulsion_inputs_are_checked():
    with pytest.raises(ValueError, match='resistance curve'):
        marine.self_propulsion(SPEC, RESISTANCE[:1])
    with pytest.raises(ValueError, match='within the resistance curve'):
        marine.self_propulsion(SPEC, RESISTANCE, [3.0, 5.0])
    with pytest.raises(ValueError, match='marine propeller'):
        marine.self_propulsion(rotors.merged({'kind': 'hawt'}), RESISTANCE)


OPERATING = {**SPEC, 'operating': {'rpm': 120.0, 'velocity_m_s': 4.8}}


def test_uniform_field_is_the_axisymmetric_propeller():
    uniform = {'r_over_R': [0.2, 1.0], 'angle_deg': [0.0, 90.0, 180.0, 270.0], 'velocity_ratio': [[0.7] * 4, [0.7] * 4]}
    out = marine.wake_field_analysis(OPERATING, uniform)
    reference = rotors.analyze(OPERATING)['performance']['thrust_n']
    assert out['summary']['thrust_n'] == pytest.approx(reference, rel=5e-3)  # the field is scaled to the advance speed
    assert out['summary']['blade_rate_thrust_amplitude_pct'] == pytest.approx(0.0, abs=1e-6)
    assert out['summary']['blade_thrust_variation'] == pytest.approx(0.0, abs=1e-6)


def test_deeper_wake_peak_raises_the_blade_rate_loads():
    weak, strong = (marine.wake_field_analysis(OPERATING, marine.parametric_wake(peak_deficit=d))['summary'] for d in (0.15, 0.5))
    assert strong['blade_rate_thrust_amplitude_pct'] > weak['blade_rate_thrust_amplitude_pct'] > 0
    assert strong['blade_thrust_variation'] > weak['blade_thrust_variation']


def test_lowest_cavitation_number_is_near_the_top():
    s = marine.wake_field_analysis(OPERATING, marine.parametric_wake())['summary']
    angle = s['minimum_sigma_angle_deg']
    assert min(angle, 360 - angle) <= 45 and s['minimum_sigma_r_over_R'] > 0.8


def test_wake_field_shape_is_validated():
    with pytest.raises(ValueError, match='velocity_ratio'):
        marine.wake_field_analysis(OPERATING, {'r_over_R': [0.2, 1.0], 'angle_deg': [0.0, 90.0, 180.0, 270.0], 'velocity_ratio': [[1.0] * 3]})
    with pytest.raises(ValueError, match='peak deficit'):
        marine.parametric_wake(peak_deficit=1.2)


def test_marine_templates_run():
    from nova.blocks import engine, templates
    for key in ('marine_self_propulsion', 'marine_wake_field'):
        out = engine.execute(templates.template(key))
        assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), (key, out['blocks'])
    assert math.isfinite(out['blocks']['wake']['outputs']['values']['blade_rate_hz'])
