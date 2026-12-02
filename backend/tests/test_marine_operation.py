"""Marine propeller in operation: self-propulsion over a resistance curve and the propeller in a ship wake field."""
import math

import numpy as np
import pytest

from nova.physics import bseries, marine, rotors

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


# ------------------------------------------------------------------ Wageningen B-series


B4_55 = dict(area_ratio=0.55, blades=4)


def test_bseries_reproduces_the_published_exact_solution():
    """Kuiper's Example 1 (B4-55, K_T/J² = 0.371310), exact solution from the 1975 polynomials as printed by Helma (2020),
    J. Mar. Sci. Eng. 8(3) 211, Table A3: P/D 1.004, J 0.7007, K_T 0.1823, K_Q 0.03124, η₀ 0.6509."""
    J = bseries.j_for_loading(0.371310, 1.004, **B4_55)
    p = bseries.point(J, 1.004, **B4_55)
    assert J == pytest.approx(0.7007, abs=0.5e-4)
    assert p['KT'] == pytest.approx(0.1823, abs=0.5e-4)
    assert p['KQ'] == pytest.approx(0.03124, abs=0.5e-5)
    assert p['open_water_efficiency'] == pytest.approx(0.6509, abs=0.5e-4)


def test_bseries_optimum_pitch_is_the_published_one():
    rho, D, VA = 1025.0, 4.0, 5.0
    best = bseries.optimum_pitch(0.371310 * rho * D**2 * VA**2, VA, D, B4_55['area_ratio'], B4_55['blades'], rho, steps=4501)
    assert best['pitch_ratio'] == pytest.approx(1.004, abs=0.6e-3)  # the optimum is flat
    assert best['open_water_efficiency'] == pytest.approx(0.6509, abs=0.5e-4)


def test_bseries_range_and_diagram():
    curve = bseries.open_water(1.0, 0.55, 4)
    assert curve[0]['J'] == 0 and curve[-1]['KT'] == pytest.approx(0.0, abs=1e-9)
    assert max(r['open_water_efficiency'] for r in curve) < 0.8
    with pytest.raises(bseries.BSeriesError, match='pitch ratio'):
        bseries.open_water(1.6, 0.55, 4)
    with pytest.raises(bseries.BSeriesError, match='blades'):
        bseries.point(0.5, 1.0, 0.55, 9)


def test_self_propulsion_with_the_bseries_model():
    out = marine.self_propulsion(SPEC, RESISTANCE, [5.0, 6.0], model='bseries')
    for row in out['rows']:
        J = row['J']
        g = SPEC['geometry']
        kt = bseries.kt(J, g['pitch_ratio'], g['area_ratio'], g['blades'])
        n = row['rpm'] / 60
        rho = 1025.0
        assert kt * rho * n**2 * g['diameter_m']**4 == pytest.approx(row['thrust_n'], rel=2e-3)  # sea-water density
    assert out['summary']['propeller_model'] == 'bseries'
    with pytest.raises(ValueError, match='propeller model must be one of'):
        marine.self_propulsion(SPEC, RESISTANCE, model='panel')


# ------------------------------------------------------------------ service margins and unsteady lift


def test_sea_margin_sets_the_service_speed():
    engine = {'max_power_w': 3.0e6, 'max_rpm': 200.0, 'sea_margin_pct': 15.0, 'service_rating_pct': 90.0}
    out = marine.self_propulsion(SPEC, RESISTANCE, engine=engine)
    rows, summary = out['rows'], out['summary']
    assert all(r['service_brake_power_w'] == pytest.approx(1.15 * r['brake_power_w']) for r in rows)
    speed = summary['service_speed_m_s']
    service = np.interp(speed, [r['ship_speed_m_s'] for r in rows], [r['service_brake_power_w'] for r in rows])
    assert service == pytest.approx(0.9 * 3.0e6, rel=1e-6)
    assert speed < summary['top_speed_m_s']
    calm = marine.self_propulsion(SPEC, RESISTANCE, engine={**engine, 'sea_margin_pct': 0.0, 'service_rating_pct': 100.0})['summary']
    assert calm['service_speed_m_s'] == pytest.approx(calm['top_speed_m_s'], rel=0.02)  # same limit, interpolated differently
    with pytest.raises(ValueError, match='Sea margin'):
        marine.self_propulsion(SPEC, RESISTANCE, engine={**engine, 'sea_margin_pct': 80.0})


def test_sears_function_limits():
    """S(0) = 1; |S| → 1/√(2πk) with phase k − π/4 at high reduced frequency; within 10 % of Liepmann's |S|² ≈ 1/(1 + 2πk)."""
    assert complex(marine.sears(0.0)) == pytest.approx(1.0)
    k = 40.0
    S = complex(marine.sears(k))
    assert abs(S) * math.sqrt(2 * math.pi * k) == pytest.approx(1.0, rel=0.01)
    assert np.angle(S) == pytest.approx(math.remainder(k - math.pi / 4, 2 * math.pi), abs=0.02)
    for k in (0.05, 0.2, 0.5, 1.0, 2.0, 5.0):
        assert abs(complex(marine.sears(k))) == pytest.approx(1 / math.sqrt(1 + 2 * math.pi * k), rel=0.10)
    assert np.angle(complex(marine.sears(0.05))) < 0  # the lift lags a slow gust


def test_sears_lag_keeps_the_mean_and_attenuates_the_blade_rate():
    field = marine.parametric_wake()
    steady = marine.wake_field_analysis(SPEC, field)['summary']
    lagged = marine.wake_field_analysis(SPEC, field, unsteady='sears')['summary']
    assert lagged['thrust_n'] == pytest.approx(steady['thrust_n'])
    assert lagged['blade_rate_thrust_amplitude_pct'] < steady['blade_rate_thrust_amplitude_pct']
    assert lagged['single_blade_first_harmonic_pct'] < steady['single_blade_first_harmonic_pct']
    assert 0 < lagged['sears_attenuation_blade_rate_07R'] < 1
    with pytest.raises(ValueError, match='quasi_steady or sears'):
        marine.wake_field_analysis(SPEC, field, unsteady='panel')


# ------------------------------------------------------------------ propeller–engine matching

ENGINE = {'max_power_w': 3.0e6, 'max_rpm': 130.0, 'service_rating_pct': 90.0}


def test_heavy_running_lowers_the_shaft_speed_at_equal_power():
    out = marine.engine_matching(SPEC, RESISTANCE, None, ENGINE, 'bseries', 15.0, 5.0)
    s = out['summary']
    assert s['trial_rpm_at_service_power'] > s['service_rpm_at_service_power']
    assert s['light_running_margin_pct'] == pytest.approx((s['trial_rpm_at_service_power'] / s['service_rpm_at_service_power'] - 1) * 100)
    # on a nearly constant-J curve P ∝ n³: the margin follows K_Q at the two advance ratios
    assert 0.5 < s['light_running_margin_pct'] < 3.0
    same = marine.engine_matching(SPEC, RESISTANCE, None, ENGINE, 'bseries', 0.0, 5.0)['summary']
    assert same['light_running_margin_pct'] == pytest.approx(0.0, abs=1e-9)
    heavier = marine.engine_matching(SPEC, RESISTANCE, None, ENGINE, 'bseries', 40.0, 5.0)['summary']
    assert heavier['light_running_margin_pct'] > s['light_running_margin_pct']


def test_engine_torque_margin_in_service():
    fast = marine.engine_matching(SPEC, RESISTANCE, None, {**ENGINE, 'max_rpm': 160.0}, 'bseries')
    slow = marine.engine_matching(SPEC, RESISTANCE, None, ENGINE, 'bseries')
    assert fast['summary']['service_torque_margin_pct'] < 0 < slow['summary']['service_torque_margin_pct']
    assert any('too heavy for the engine' in n for n in fast['notes'])
    with pytest.raises(ValueError, match='rated speed'):
        marine.engine_matching(SPEC, RESISTANCE, None, {'max_power_w': 3e6}, 'bseries')


def test_engine_matching_template_runs():
    from nova.blocks import engine, templates
    out = engine.execute(templates.template('marine_engine_matching'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
