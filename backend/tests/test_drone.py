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


# ------------------------------------------------------------------ mission


def test_hover_mission_matches_the_hover_endurance():
    """Hovering for the hover endurance empties the usable capacity exactly."""
    vehicle = drone.vehicle_record(FRAME, MOTOR, BATTERY)
    endurance = drone.performance(vehicle, SPEC, [0.0])['summary']['hover_endurance_min']
    out = drone.mission(vehicle, SPEC, [{'kind': 'hover', 'duration_s': endurance * 60}], reserve_pct=0.0)
    assert out['summary']['remaining_usable_pct'] == pytest.approx(0.0, abs=1e-6)
    assert out['summary']['final_state_of_charge_pct'] == pytest.approx((1 - BATTERY['usable_fraction']) * 100, abs=1e-6)


def test_mission_segments_headwind_drop_and_reserve():
    vehicle = drone.vehicle_record(FRAME, MOTOR, BATTERY)
    out = drone.mission(vehicle, SPEC, [
        {'kind': 'climb', 'height_m': 30.0, 'rate_m_s': 2.0},
        {'kind': 'cruise', 'speed_m_s': 10.0, 'distance_m': 1000.0, 'headwind_m_s': 4.0},
        {'kind': 'drop', 'mass_kg': 0.2},
        {'kind': 'cruise', 'speed_m_s': 10.0, 'distance_m': 1000.0},
        {'kind': 'descent', 'height_m': 30.0, 'rate_m_s': 4.0}])
    rows = out['rows']
    assert rows[0]['duration_s'] == pytest.approx(15.0)
    assert rows[1]['duration_s'] == pytest.approx(1000.0 / 6.0)
    assert rows[3]['mass_kg'] == pytest.approx(vehicle['mass_kg'] - 0.2)
    assert rows[3]['electrical_power_w'] < rows[1]['electrical_power_w']  # lighter after the drop
    assert out['summary']['mission_distance_km'] == pytest.approx(2.0)
    assert sum(r['charge_used_ah'] for r in rows) == pytest.approx(out['summary']['charge_used_ah'])
    assert any('vortex-ring' in n for n in out['notes'])  # 4 m/s is close to the hover induced velocity
    long = drone.mission(vehicle, SPEC, [{'kind': 'cruise', 'speed_m_s': 10.0, 'duration_s': 3600.0}])
    assert long['summary']['feasible'] == 0.0 and long['summary']['remaining_usable_pct'] < 0


def test_mission_inputs_are_checked():
    vehicle = drone.vehicle_record(FRAME, MOTOR, BATTERY)
    with pytest.raises(drone.DroneError, match='kind must be one of'):
        drone.mission(vehicle, SPEC, [{'kind': 'loiter'}])
    with pytest.raises(drone.DroneError, match='only 0.2 kg of payload'):
        drone.mission(vehicle, SPEC, [{'kind': 'drop', 'mass_kg': 0.5}])
    with pytest.raises(drone.DroneError, match='headwind'):
        drone.mission(vehicle, SPEC, [{'kind': 'cruise', 'speed_m_s': 5.0, 'distance_m': 100.0, 'headwind_m_s': 6.0}])


def test_delivery_mission_template_runs():
    out = engine.execute(templates.template('drone_delivery_mission'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    assert out['blocks']['mission']['outputs']['values']['mission_distance_km'] == pytest.approx(4.0)


# ------------------------------------------------------------------ waypoint tracking


def _waypoint_flight(architecture='cascade', **scenario):
    from nova.application import drone as service
    config = service.default()
    config['propeller']['source'] = 'parametric'
    config['control']['architecture'] = architecture
    config['scenario'] = {**config['scenario'], 'kind': 'waypoints', 'duration_s': 22.0, 'gust_east_m_s': 0.0, **scenario}
    return service.flight(config)


@pytest.mark.parametrize('architecture', ['cascade', 'lqr'])
def test_waypoints_are_tracked_with_bounded_tilt(architecture):
    out = _waypoint_flight(architecture)
    m = out['metrics']
    assert m['tracking_error_rms_m'] < 0.6 and m['final_position_error_m'] < 0.3
    assert m['max_tilt_deg'] < 35 and m['north_settling_s'] is None
    assert out['series']['north_ref'][-1] == pytest.approx(0.0, abs=0.05)  # the reference model settles on the last point


def test_speed_feedforward_reduces_the_tracking_error():
    on = _waypoint_flight()['metrics']['tracking_error_rms_m']
    off = _waypoint_flight(feedforward=False)['metrics']['tracking_error_rms_m']
    assert on < 0.5 * off


def test_waypoint_inputs_are_checked():
    from nova.application import drone as service
    with pytest.raises(service.DroneServiceError, match='increase'):
        _waypoint_flight(waypoints=[{'time_s': 2.0, 'north_m': 1.0}, {'time_s': 1.0, 'north_m': 2.0}])
    with pytest.raises(service.DroneServiceError, match='after the end'):
        _waypoint_flight(waypoints=[{'time_s': 30.0, 'north_m': 1.0}])
    with pytest.raises(service.DroneServiceError, match='steps or waypoints'):
        _waypoint_flight(kind='orbit')


# ------------------------------------------------------------------ rotor failures


def _performance(configuration):
    vehicle = drone.vehicle_record({'configuration': configuration, **FRAME}, MOTOR, BATTERY)
    return drone.performance(vehicle, SPEC, [0.0])


def test_control_authority_index_after_a_rotor_failure():
    """Du et al. (2015): the alternating hexacopter loses hover controllability after any single rotor failure; the octocopter
    keeps it; the PPNNPN order keeps it for four of the six failures. A quadcopter keeps none."""
    for configuration, expected in (('quad_x', 0), ('hexa_x', 0), ('hexa_x_ppnnpn', 4), ('octo_x', 8)):
        out = _performance(configuration)
        assert out['summary']['control_authority_index'] > 0
        assert out['summary']['rotor_failures_controllable'] == expected, configuration
    ppnnpn = [r['controllable'] for r in _performance('hexa_x_ppnnpn')['failures']]
    assert ppnnpn == [True, True, True, True, False, False]


def test_control_authority_index_is_negative_when_hover_is_out_of_reach():
    A = drone.allocation(drone.layout('quad_x', 0.2), 0.016)
    assert drone.acai(A, np.zeros(4), np.full(4, 2.0), np.array([10.0, 0, 0, 0])) < 0   # weight above 4 × 2 N
    assert drone.acai(A, np.zeros(4), np.full(4, 2.0), np.array([4.0, 0, 0, 0])) > 0


def _failure_flight(configuration, motor, architecture='cascade'):
    from nova.application import drone as service
    config = service.default()
    config['propeller']['source'] = 'parametric'
    config['vehicle']['configuration'] = configuration
    config['control']['architecture'] = architecture
    config['scenario'] = {**config['scenario'], 'north_step_m': 0.0, 'gust_east_m_s': 0.0, 'heading_step_deg': 0.0, 'duration_s': 10.0,
                          'failure_motor': motor, 'failure_time_s': 3.0, 'failure_effectiveness': 0.0}
    return service.flight(config)['metrics']


def test_flight_after_a_rotor_failure_follows_the_index():
    assert _failure_flight('hexa_x_ppnnpn', 1)['failure_recovered'] == 1.0
    assert _failure_flight('hexa_x_ppnnpn', 5)['failure_recovered'] == 0.0
    spinning = _failure_flight('hexa_x', 1, 'lqr')   # hovers, but the heading spins: yaw control is lost
    assert spinning['failure_recovered'] == 0.0 and spinning['failure_final_yaw_rate_deg_s'] > 100


# ------------------------------------------------------------------ Gazebo export


def test_gazebo_world_is_consistent_with_the_vehicle():
    import xml.etree.ElementTree as ET

    from nova.physics import gazebo
    vehicle = drone.vehicle_record({'configuration': 'hexa_x', **FRAME}, MOTOR, BATTERY)
    text, c = gazebo.multirotor_sdf(vehicle, drone.Rotor(SPEC), 0.03, 'test_hexa')
    root = ET.fromstring(text.split('\n', 2)[2])
    model = root.find(".//model[@name='test_hexa']")
    motors = model.findall("plugin[@name='gz::sim::systems::MulticopterMotorModel']")
    joints = {j.get('name') for j in model.findall('joint')}
    assert len(motors) == 6 and {m.findtext('jointName') for m in motors} == joints
    assert [m.findtext('turningDirection') for m in motors] == ['ccw' if r['spin'] > 0 else 'cw' for r in vehicle['rotors']]
    # the fitted law holds the vehicle at the hover rotor speed, and the masses add up
    assert 6 * c['motor_constant'] * c['hover_rot_velocity'] ** 2 == pytest.approx(vehicle['mass_kg'] * drone.G, rel=1e-4)
    masses = [float(link.findtext('inertial/mass')) for link in model.findall('link')]
    assert sum(masses) == pytest.approx(vehicle['mass_kg'])
    assert c['max_rot_velocity'] > c['hover_rot_velocity'] and 0 < c['moment_constant'] < 0.1
    # Nova's y (right) becomes SDF's y (left)
    first = model.find("link[@name='rotor_0']/pose").text.split()
    assert float(first[1]) == pytest.approx(-vehicle['rotors'][0]['position_m'][1])
    with pytest.raises(ValueError, match='letters, digits'):
        gazebo.multirotor_sdf(vehicle, drone.Rotor(SPEC), 0.03, 'bad name')


# ------------------------------------------------------------------ battery discharge curve

CURVE = {'full_v': 4.2, 'exp_v': 4.0, 'exp_fraction': 0.05, 'nom_v': 3.6, 'nom_fraction': 0.85, 'rate_c': 0.2, 'cutoff_v': 3.3}


def _curve_battery(**changes):
    return drone.battery_record({'cells': 4, 'capacity_mah': 5000.0, 'cell_resistance_ohm': 0.004, 'cell_voltage_v': 3.7,
                                 'usable_fraction': 0.8, 'mass_kg': 0.5, 'discharge': {**CURVE, **changes}})


def test_discharge_curve_passes_through_the_datasheet_points():
    """Tremblay et al. (2007): at the datasheet current the terminal voltage is V_full when charged and V_nom after Q_nom."""
    b = _curve_battery()
    current = 0.2 * 5.0
    terminal = lambda used: drone.open_circuit_voltage(b, used) / 4 - 0.004 * current  # noqa: E731
    assert terminal(0.0) == pytest.approx(4.2, abs=1e-9)
    assert terminal(0.85 * 5.0) == pytest.approx(3.6, abs=1e-9)
    assert terminal(0.05 * 5.0) == pytest.approx(4.0, abs=0.02)  # the exponential zone ends within its residual e⁻³ A
    voltages = [terminal(f * 5.0) for f in np.linspace(0, 0.95, 20)]
    assert all(a > b for a, b in zip(voltages, voltages[1:]))
    with pytest.raises(drone.DroneError, match='V_full > V_exp'):
        _curve_battery(exp_v=3.5)


def test_mission_with_the_discharge_curve():
    vehicle = drone.vehicle_record(FRAME, MOTOR, _curve_battery())
    endurance = drone.performance(vehicle, SPEC, [0.0])['summary']['hover_endurance_min']
    out = drone.mission(vehicle, SPEC, [{'kind': 'hover', 'duration_s': endurance * 60}], reserve_pct=0.0)
    assert out['summary']['remaining_usable_pct'] == pytest.approx(0.0, abs=0.5)  # the same curve integrated twice
    legs = drone.mission(vehicle, SPEC, [{'kind': 'hover', 'duration_s': 120.0}] * 4, reserve_pct=0.0)['rows']
    assert [r['battery_voltage_end_v'] for r in legs] == sorted((r['battery_voltage_end_v'] for r in legs), reverse=True)
    assert legs[-1]['throttle'] > legs[0]['throttle'] and legs[-1]['battery_current_a'] > legs[0]['battery_current_a']


# ------------------------------------------------------------------ arm vibration


def test_cantilever_with_a_tip_mass():
    """No tip mass: βL = 1.8751 (bare cantilever); a heavy tip mass: the Rayleigh value √(3EI/L³ / (M + 33/140 mL))."""
    EI, m, L = 100.0, 0.1, 0.2
    bare = drone.cantilever_tip_mass_frequency(EI, m, L, 0.0)
    assert bare == pytest.approx(1.8751041**2 * math.sqrt(EI / (m * L**4)) / (2 * math.pi), rel=1e-6)
    heavy = drone.cantilever_tip_mass_frequency(EI, m, L, 1.0)
    assert heavy == pytest.approx(math.sqrt(3 * EI / L**3 / (1.0 + 33 / 140 * m * L)) / (2 * math.pi), rel=1e-4)
    assert drone.cantilever_tip_mass_frequency(EI, m, L, 0.1) < bare


def test_arm_vibration_against_the_rotor_band():
    tube = {'outer_diameter_m': 0.016, 'wall_m': 0.001, 'E_pa': 70e9, 'density_kg_m3': 1600.0}
    soft = drone.performance(drone.vehicle_record({**FRAME, 'arm_tube': tube}, MOTOR, BATTERY), SPEC, [0.0])
    stiff = drone.performance(drone.vehicle_record({**FRAME, 'arm_tube': {**tube, 'outer_diameter_m': 0.03, 'wall_m': 0.002}},
                                                   MOTOR, BATTERY), SPEC, [0.0])
    assert soft['summary']['arm_in_rotor_band'] == 1.0 and any('Arm bending' in n for n in soft['notes'])
    assert stiff['summary']['arm_frequency_hz'] > stiff['summary']['rotor_frequency_max_hz']
    assert stiff['summary']['arm_in_rotor_band'] == 0.0 and stiff['summary']['arm_frequency_margin_pct'] > 0


def test_frame_modes_against_the_cantilever_and_trends():
    """With a body far heavier than the arms and the motor on the arm axis, every arm is a cantilever with a tip mass;
    a lighter body raises the collective mode; a stiffer tube raises every mode."""
    from nova.physics import frame
    tube = {'outer_diameter_m': 0.016, 'wall_m': 0.001, 'E_pa': 70e9, 'density_kg_m3': 1600.0}
    A, second, _ = frame.tube_section(0.016, 0.001)
    P = [r['position_m'] for r in drone.layout('quad_x', 0.25)]
    model, _ = frame.multirotor(P, 0.25, tube, 1e6, [1e6] * 3, 0.1, [0, 0, 0], 0.0, 0.05)
    f, _ = model.modes(4)
    assert f[0] == pytest.approx(drone.cantilever_tip_mass_frequency(70e9 * second, 1600 * A, 0.2, 0.1), rel=1e-3)
    light, tips = frame.multirotor(P, 0.25, tube, 0.5, [0.005] * 3, 0.1, [0, 0, 0], 0.0, 0.05)
    fl, shapes = light.modes(8)
    collective = [fl[k] for k in range(8) if frame.classify(light, tips, shapes[:, k])[:2] == ('arm bending out of plane', 'collective')]
    assert collective and collective[0] > f[0] * 1.05
    stiff, _ = frame.multirotor(P, 0.25, {**tube, 'outer_diameter_m': 0.03, 'wall_m': 0.002}, 0.5, [0.005] * 3, 0.1, [0, 0, 0], 0.0, 0.05)
    assert stiff.modes(1)[0][0] > fl[0]


def test_frame_in_the_performance():
    tube = {'outer_diameter_m': 0.016, 'wall_m': 0.001, 'E_pa': 70e9, 'density_kg_m3': 1600.0, 'strength_pa': 600e6}
    out = drone.performance(drone.vehicle_record({**FRAME, 'arm_tube': tube}, MOTOR, BATTERY), SPEC, [0.0])
    s = out['summary']
    assert len(s['frame_modes']) == 8 and s['frame_first_mode_hz'] > 0 and s['arm_safety_factor'] > 1
    assert s['frame_modes_in_band'] == sum(1 for r in s['frame_modes'] if r['in_band'])


def test_vortex_ring_band_and_ground_effect():
    """Johnson (NASA TP-2005-213477): −1.5 to −0.45 v_h in vertical descent, closing with edgewise speed, gone at 0.95 v_h;
    Cheeseman–Bennett: no effect far from the ground, +6.7 % thrust at one radius."""
    assert drone.vortex_ring_band(0.0) == pytest.approx((-1.5, -0.45))
    low, high = drone.vortex_ring_band(0.6)
    assert -1.5 < low < high < -0.45
    assert drone.vortex_ring_band(0.95) is None
    rows = {r['height_over_radius']: r for r in drone.ground_effect(0.1)}
    assert rows[1.0]['thrust_gain_pct'] == pytest.approx((1 / (1 - 1 / 16) - 1) * 100)
    assert rows[3.0]['thrust_gain_pct'] < rows[0.5]['thrust_gain_pct']
    out = drone.performance(drone.vehicle_record(FRAME, MOTOR, BATTERY), SPEC, [0.0])['summary']
    assert out['vortex_ring_descent_m_s'][0] == pytest.approx(0.45 * out['hover_induced_velocity_m_s'])


def test_vehicle_acoustics_service():
    """Hover is symmetric front to back (half the circle); forward flight sweeps the whole circle; four uncorrelated rotors
    add 6 dB to one; the level falls 6 dB per doubling of distance."""
    from nova.application import drone as service
    c = service.default()
    c['propeller']['source'] = 'parametric'
    hover = service.acoustics(c)
    assert hover['directivity'][-1]['angle_deg'] == 180.0 and hover['values']['rotors'] == 4
    d = {r['distance_m']: r['overall_dba'] for r in hover['by_distance']}
    assert d[20] == pytest.approx(d[10] - 20 * math.log10(2))
    c['acoustics'] = {**c['acoustics'], 'speed_m_s': 10.0}
    cruise = service.acoustics(c)
    assert cruise['directivity'][-1]['angle_deg'] == 350.0 and cruise['values']['tilt_deg'] > 0
    with pytest.raises(service.DroneServiceError):
        service.acoustics({**c, 'acoustics': {'distance_m': 0.1}})
