"""Multirotor drones: rotor in forward flight, propulsion chain, vehicle trim, allocation and authority."""
import math

import numpy as np
import pytest

from nova.blocks import engine, templates
from nova.physics import control, drone, rotors
from nova.physics import drone_dynamics as dd

SPEC = rotors.merged({'kind': 'propeller'})
MOTOR = drone.motor_record({'kv_rpm_per_v': 920.0, 'resistance_ohm': 0.08, 'no_load_current_a': 0.5, 'max_current_a': 40.0, 'mass_kg': 0.06})
BATTERY = drone.battery_record({'cells': 4, 'capacity_mah': 5000.0, 'cell_resistance_ohm': 0.004, 'cell_voltage_v': 3.7,
                                'usable_fraction': 0.8, 'mass_kg': 0.5})
FRAME = {'arm_length_m': 0.225, 'frame_mass_kg': 0.45, 'payload_kg': 0.2, 'propeller_mass_kg': 0.012, 'drag_area_m2': 0.02,
         'avionics_power_w': 5.0}


@pytest.fixture(scope='module')
def rotor():
    return drone.Rotor(SPEC)


@pytest.mark.parametrize('rpm, V', [(6000.0, 0.0), (8000.0, 0.0), (8000.0, 5.0)])
def test_axial_flow_matches_the_axial_bemt(rotor, rpm, V):
    reference = rotors.analyze({**SPEC, 'operating': {'rpm': rpm, 'velocity_m_s': V}})['performance']
    point = rotor.operate(rpm, V_n=V)
    assert point['thrust_n'] == pytest.approx(reference['thrust_n'], rel=0.01)
    assert point['power_w'] == pytest.approx(reference['power_w'], rel=0.01)


def test_edgewise_flow_gives_h_force_and_advancing_side_roll(rotor):
    hover, edge = rotor.operate(8000.0), rotor.operate(8000.0, V_t=10.0)
    assert hover['h_force_n'] == pytest.approx(0.0, abs=1e-9)
    assert edge['h_force_n'] > 0 and edge['roll_moment_nm'] > 0
    assert edge['induced_velocity_m_s'] < hover['induced_velocity_m_s']  # translational lift
    with pytest.raises(drone.DroneError, match='advance ratio'):
        rotor.operate(1000.0, V_t=50.0)


def test_rotor_speed_for_a_thrust(rotor):
    point = rotor.for_thrust(5.0, V_n=1.0, V_t=4.0)
    assert point['thrust_n'] == pytest.approx(5.0, rel=1e-4)


def test_motor_and_battery_equations():
    state = drone.motor_state(MOTOR, 6000.0, 0.1)
    kt = 60 / (2 * math.pi * 920.0)
    current = 0.1 / kt + 0.5
    assert state['current_a'] == pytest.approx(current)
    assert state['voltage_v'] == pytest.approx(6000.0 / 920.0 + current * 0.08)
    loaded = drone.battery_state(BATTERY, 300.0)
    assert loaded['voltage_v'] * loaded['current_a'] == pytest.approx(300.0)
    assert loaded['voltage_v'] == pytest.approx(14.8 - loaded['current_a'] * 0.016)
    with pytest.raises(drone.DroneError):
        drone.battery_state(BATTERY, 1e6)


def test_full_throttle_balances_motor_and_propeller(rotor):
    top = drone.full_throttle(rotor, MOTOR, 14.8)
    assert top['voltage_v'] == pytest.approx(14.8, rel=1e-3)
    assert top['thrust_n'] > rotor.operate(0.5 * top['rpm'])['thrust_n']


def test_layouts_and_allocation():
    assert {c: len(drone.layout(c, 0.2)) for c in ('quad_x', 'hexa_x', 'octo_x', 'y6', 'x8', 'coaxial')} == \
        {'quad_x': 4, 'hexa_x': 6, 'octo_x': 8, 'y6': 6, 'x8': 8, 'coaxial': 2}
    for name in drone.CONFIGURATIONS:
        A = drone.allocation(drone.layout(name, 0.2), 0.02)
        if name == 'single':
            assert A[3].sum() == pytest.approx(0.02)  # a single rotor's reaction torque is not balanced
            continue
        np.testing.assert_allclose(A[1:].sum(axis=1), 0.0, atol=1e-12)  # equal thrusts: no moment
    with pytest.raises(drone.DroneError):
        drone.layout('tricopter', 0.2)


def test_quad_x_roll_authority_is_analytic():
    arm, kappa, hover, top = 0.25, 0.02, 4.0, 10.0
    A = drone.allocation(drone.layout('quad_x', arm), kappa)
    reach = drone.authority(A, hover, top)
    assert reach['roll'] == pytest.approx(4 * arm / math.sqrt(2) * min(top - hover, hover), rel=1e-6)
    assert reach['yaw'] == pytest.approx(4 * kappa * min(top - hover, hover), rel=1e-6)


@pytest.fixture(scope='module')
def quad():
    vehicle = drone.vehicle_record({'configuration': 'quad_x', **FRAME}, MOTOR, BATTERY)
    return vehicle, drone.performance(vehicle, SPEC, [0.0, 4.0, 8.0, 12.0, 16.0])


def test_quad_hover_and_forward_flight(quad):
    vehicle, out = quad
    hover, rows, s = out['flight'][0], out['flight'], out['summary']
    assert hover['thrust_per_rotor_n'] * 4 == pytest.approx(vehicle['mass_kg'] * drone.G)
    usable_ah = 5.0 * 0.8
    assert s['hover_endurance_min'] == pytest.approx(usable_ah / hover['battery_current_a'] * 60)
    assert 0.2 < s['hover_throttle'] < 0.8 and s['thrust_to_weight'] > 2
    tilts = [r['tilt_deg'] for r in rows]
    assert tilts == sorted(tilts) and tilts[0] == 0.0
    assert min(r['electrical_power_w'] for r in rows) < hover['electrical_power_w']  # translational lift
    assert s['best_range_speed_m_s'] >= s['best_endurance_speed_m_s']
    assert s['max_roll_moment_nm'] > 0 and s['max_yaw_moment_nm'] > 0


def test_coaxial_pairs_need_more_power_than_a_flat_layout():
    flat = drone.vehicle_record({'configuration': 'octo_x', **FRAME}, MOTOR, BATTERY)
    stacked = drone.vehicle_record({'configuration': 'x8', **FRAME}, MOTOR, BATTERY)
    p_flat = drone.performance(flat, SPEC, [0.0])['summary']['hover_power_w']
    out = drone.performance(stacked, SPEC, [0.0])
    assert out['summary']['hover_power_w'] > p_flat
    assert any('Coaxial' in n for n in out['notes'])


def test_invalid_inputs_are_named():
    with pytest.raises(drone.DroneError, match='Kv'):
        drone.motor_record({**MOTOR, 'kv_rpm_per_v': 0.0})
    with pytest.raises(drone.DroneError, match='cells'):
        drone.battery_record({**BATTERY, 'cells': 2.5})
    with pytest.raises(drone.DroneError, match='configuration'):
        drone.vehicle_record({'configuration': 'blimp'}, MOTOR, BATTERY)
    with pytest.raises(drone.DroneError, match='air propeller'):
        drone.Rotor(rotors.merged({'kind': 'hawt'}))


def test_template_runs():
    out = engine.execute(templates.template('drone_quad_performance'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    values = out['blocks']['performance']['outputs']['values']
    assert values['hover_endurance_min'] > 5


# ------------------------------------------------------------------ flight dynamics and control

@pytest.fixture(scope='module')
def model():
    vehicle = drone.vehicle_record({'configuration': 'quad_x', **FRAME}, MOTOR, BATTERY)
    return dd.model(vehicle, drone.Rotor(SPEC))


def _fly(elements, duration, dt=0.004):
    return control.simulate(elements, duration=duration, dt=dt)


def _hold(name, value):
    return {'element': 'source', 'output': name, 'kind': 'constant', 'value': value}


def test_open_loop_hover_holds_altitude(model):
    plant = dd.MultirotorPlant({'model': model})
    throttle = plant.hover_throttle
    _, s = _fly([*(_hold(f'motor_{i}', throttle) for i in range(1, 5)), {'element': 'multirotor_plant', 'model': model}], 2.0)
    assert abs(s['altitude'][-1] - 10.0) < 0.01
    assert abs(s['roll'][-1]) < 1e-6 and abs(s['yaw_rate'][-1]) < 1e-6


def test_free_fall_without_thrust(model):
    _, s = _fly([*(_hold(f'motor_{i}', 0.0) for i in range(1, 5)),
                 {'element': 'multirotor_plant', 'model': model, 'motor_time_constant_s': 1e-3, 'initial_altitude_m': 50.0}], 1.0, 0.001)
    drop = 50.0 - s['altitude'][-1]
    assert drop == pytest.approx(0.5 * dd.G * 1.0**2, rel=0.02)  # body drag and the 1 ms spin-down are small


def test_differential_thrust_rolls_and_spin_torque_yaws(model):
    plant = dd.MultirotorPlant({'model': model})
    hover = plant.hover_throttle
    # quad X: rotors 1 (front right) and 2 (rear right) are on the right; raising the left pair rolls right
    _, s = _fly([_hold('motor_1', hover), _hold('motor_2', hover), _hold('motor_3', hover + 0.05), _hold('motor_4', hover + 0.05),
                 {'element': 'multirotor_plant', 'model': model}], 0.3)
    assert s['roll'][-1] > 1.0 and s['roll_rate'][-1] > 0
    # rotors 1 and 3 turn counter-clockwise: faster, their reaction yaws the nose right
    _, s = _fly([_hold('motor_1', hover + 0.05), _hold('motor_2', hover - 0.05), _hold('motor_3', hover + 0.05),
                 _hold('motor_4', hover - 0.05), {'element': 'multirotor_plant', 'model': model}], 0.3)
    assert s['yaw_rate'][-1] > 0 and abs(s['roll'][-1]) < 1e-6


def test_rate_margins_of_a_pure_integrator_are_analytic(model):
    J = model['inertia_kg_m2'][0]
    gains = {'rate_kp': [J * 20.0] * 3, 'rate_ki': [0.0] * 3, 'rate_kd': [0.0] * 3}
    m = dd.rate_margins(model, gains, 1e-6, 1e-7)
    assert m['crossover_hz'] == pytest.approx(20.0 / (2 * math.pi), rel=0.01)
    assert m['phase_margin_deg'] == pytest.approx(90.0, abs=0.5)


def test_bandwidths_must_separate_the_loops(model):
    with pytest.raises(dd.DynamicsError, match='twice as fast'):
        dd.gains(model, {'rate_bandwidth_hz': 2.0, 'attitude_bandwidth_hz': 1.5})


def test_attitude_mode_tilts_and_accelerates_forward(model):
    _, s = _fly([_hold('pitch_ref', -10.0), _hold('altitude_ref', 10.0),
                 {'element': 'multirotor_controller', 'model': model, 'mode': 'attitude'},
                 {'element': 'multirotor_plant', 'model': model}], 2.0)
    assert s['pitch'][-1] == pytest.approx(-10.0, abs=1.0)
    assert s['velocity_north'][-1] > 1.0 and abs(s['altitude'][-1] - 10.0) < 0.3


def test_closed_loop_template():
    out = engine.execute(templates.template('drone_flight_control'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    margins = out['blocks']['controller']['outputs']['values']
    assert margins['roll_rate_phase_margin_deg'] > 40 and margins['yaw_rate_phase_margin_deg'] > 40
    v = out['blocks']['simulation']['outputs']['values']
    assert v['north_final'] == pytest.approx(5.0, abs=0.1)
    assert v['east_max'] < 0.2 and v['yaw_final'] == pytest.approx(45.0, abs=1.0)
    assert abs(v['altitude_min'] - 10.0) < 0.2


# ------------------------------------------------------------------ LQR

def test_lqr_keeps_the_classical_margin_with_ideal_actuators(model):
    """An LQR loop broken at any input has at least 60° of phase margin and infinite gain margin upwards (Safonov and
    Athans 1977); with ideal actuators and no delay the computed margins respect it."""
    design = dd.lqr_design(model, {'tuning': 0.5}, tau=1e-4, dt=1e-7)
    for name, margin in design['margins'].items():
        assert margin['phase_margin_deg'] >= 60.0 - 0.5, (name, margin)
    assert all(p[0] < 0 for p in design['poles'])


def test_lqr_tuning_trades_speed_for_margin(model):
    gentle, aggressive = (dd.lqr_design(model, {'tuning': t}) for t in (0.2, 0.8))
    assert aggressive['margins']['roll']['crossover_hz'] > gentle['margins']['roll']['crossover_hz']
    assert aggressive['margins']['roll']['phase_margin_deg'] < gentle['margins']['roll']['phase_margin_deg']
    with pytest.raises(dd.DynamicsError, match='tuning'):
        dd.lqr_design(model, {'tuning': 1.5})


def test_lqr_flies_the_template_scenario():
    workflow = templates.template('drone_flight_control')
    controller = next(n for n in workflow['nodes'] if n['id'] == 'controller')
    controller['config']['architecture'] = 'lqr'
    out = engine.execute(workflow)
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    values = out['blocks']['controller']['outputs']['values']
    assert values['roll_rate_phase_margin_deg'] > 45 and values['min_damping'] > 0.5
    v = out['blocks']['simulation']['outputs']['values']
    assert v['north_final'] == pytest.approx(5.0, abs=0.1)
    assert v['east_max'] < 0.2 and v['yaw_final'] == pytest.approx(45.0, abs=2.5)
    assert max(abs(v['roll_min']), abs(v['pitch_min']), v['roll_max'], v['pitch_max']) < 40  # clipped errors keep the tilt bounded


# ------------------------------------------------------------------ optimisation across sections

def test_battery_capacity_optimum_is_interior_and_outputs_follow_it():
    """The battery is not downstream of the optimiser: it is re-run with its descendants for every candidate and
    once more with the optimum, so every output belongs to the optimum."""
    out = engine.execute(templates.template('drone_battery_optimisation'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    best = out['blocks']['optimiser']['outputs']['values']
    assert 12000 < best['battery_capacity_mah'] < 30000  # heavier batteries stop paying beyond about 20 Ah
    battery = out['blocks']['battery']['outputs']['battery']
    assert battery['capacity_mah'] == pytest.approx(best['battery_capacity_mah'])
    assert battery['mass_kg'] == pytest.approx(battery['energy_wh'] / 150.0)
    final = out['blocks']['performance']['outputs']['values']
    assert final['hover_endurance_min'] == pytest.approx(best['hover_endurance_min'], rel=1e-9)


def test_a_block_feeding_the_optimiser_cannot_be_a_variable():
    workflow = templates.template('drone_battery_optimisation')
    optimiser = next(n for n in workflow['nodes'] if n['id'] == 'optimiser')
    optimiser['config']['variables'] = [{'path': 'block:propeller:geometry.blades', 'min': 2, 'max': 4}]
    out = engine.execute(workflow)
    assert out['blocks']['optimiser']['status'] == 'failed'
    assert 'feeds optimiser' in out['blocks']['optimiser']['error']
