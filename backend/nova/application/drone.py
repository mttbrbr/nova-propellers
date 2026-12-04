"""Drone project sections: the vehicle, propulsion and control data of a project version and their runs.

One ``drone`` record per simulation (version) holds the configuration: propeller source, motor, battery, vehicle,
flight controller and the flight scenario. The propeller is either the one designed in the Propeller section (its
canonical geometry, sent by the interface) or a parametric propeller kept in the record. Runs are not stored: they are
fast and depend on the geometry the interface sends.
"""
import copy
import math

import numpy as np

from nova.blocks import drone as drone_blocks
from nova.blocks.catalog import BLOCKS
from nova.physics import control, drone, drone_dynamics, gazebo, rotors, vtol
from nova.physics.sections import SYNTHETIC_SECTIONS

SCENARIO = {'kind': 'steps', 'duration_s': 12.0, 'dt_s': 0.004, 'north_step_m': 5.0, 'north_step_time_s': 1.0, 'altitude_m': 10.0,
            'gust_east_m_s': 5.0, 'gust_time_s': 5.0, 'heading_step_deg': 45.0, 'heading_step_time_s': 8.0,
            # waypoint scenario (kind 'waypoints'): a 10 m square with a climb, flown through a reference model
            'waypoints': [{'time_s': 0.0, 'north_m': 0.0, 'east_m': 0.0, 'altitude_m': 10.0, 'yaw_deg': 0.0},
                          {'time_s': 4.0, 'north_m': 10.0, 'east_m': 0.0, 'altitude_m': 12.0, 'yaw_deg': 0.0},
                          {'time_s': 8.0, 'north_m': 10.0, 'east_m': 10.0, 'altitude_m': 12.0, 'yaw_deg': 90.0},
                          {'time_s': 12.0, 'north_m': 0.0, 'east_m': 10.0, 'altitude_m': 12.0, 'yaw_deg': 180.0},
                          {'time_s': 16.0, 'north_m': 0.0, 'east_m': 0.0, 'altitude_m': 10.0, 'yaw_deg': 180.0}],
            'reference_filter_hz': 0.25, 'feedforward': True,
            # motor failure (0: none): from failure_time_s the rotor keeps failure_effectiveness of its thrust and torque
            'failure_motor': 0, 'failure_time_s': 6.0, 'failure_effectiveness': 0.0}
RECORDED = ('north', 'east', 'altitude', 'roll', 'pitch', 'yaw', 'roll_rate', 'pitch_rate', 'yaw_rate', 'thrust', 'mixer_saturated',
            'north_ref', 'east_ref', 'altitude_ref', 'yaw_ref', 'wind_east')
MAX_POINTS = 1200


class DroneServiceError(ValueError):
    pass


ACOUSTICS = {'distance_m': 10.0, 'speed_m_s': 0.0, 'tripped': False, 'trailing_edge_thickness_pct': 0.0}


def WING_DEFAULTS():
    wing = {k: v for k, v in BLOCKS['quadplane']['defaults'].items() if k != 'speeds_m_s'}
    return {'enabled': False, **wing}


def default():
    propeller = rotors.DEFAULTS['propeller']
    return {'propeller': {'source': 'design', 'geometry': copy.deepcopy(propeller['geometry']), 'section': copy.deepcopy(propeller['section'])},
            'motor': copy.deepcopy(BLOCKS['drone_motor']['defaults']), 'battery': copy.deepcopy(BLOCKS['drone_battery']['defaults']),
            'vehicle': copy.deepcopy(BLOCKS['multirotor']['defaults']), 'control': copy.deepcopy(BLOCKS['flight_controller']['defaults']),
            'scenario': dict(SCENARIO), 'acoustics': dict(ACOUSTICS), 'wing': WING_DEFAULTS(), 'speeds_m_s': copy.deepcopy(BLOCKS['drone_performance']['defaults']['speeds_m_s'])}


def _section(airfoil):
    """The Design airfoil when the rotor engine knows it, else the default propeller section (with a note)."""
    if airfoil:
        try:
            rotors.build(rotors.merged({'kind': 'propeller', 'section': {'name': airfoil}}))
            return {'name': airfoil}, None
        except (ValueError, KeyError):
            pass
    fallback = rotors.DEFAULTS['propeller']['section']
    return copy.deepcopy(fallback), (f'Airfoil {airfoil!r} has no polar in the rotor engine: {fallback["name"]} used' if airfoil else None)


def propeller_spec(config, canonical=None, airfoil=None):
    """Rotor specification of the drone's propeller and a note on where it comes from."""
    propeller = config.get('propeller') or {}
    notes = []
    if propeller.get('source', 'design') == 'design':
        if not canonical or not canonical.get('stations'):
            raise DroneServiceError('The Propeller section has no geometry yet: design and preview the propeller, or switch the '
                                    'drone to a parametric propeller')
        section, note = _section(airfoil)
        if note:
            notes.append(note)
        geometry = {'canonical': {'diameter_m': canonical['diameter_m'], 'blades': canonical['blades'],
                                  'stations': [{k: s[k] for k in ('radius_m', 'chord_m', 'twist_deg')} for s in canonical['stations']]}}
        notes.append(f'Propeller from the Propeller section: {canonical["blades"]} blades, {canonical["diameter_m"] * 1000:.0f} mm')
        return rotors.merged({'kind': 'propeller', 'geometry': geometry, 'section': section}), notes
    geometry = propeller.get('geometry') or {}
    section = propeller.get('section') or rotors.DEFAULTS['propeller']['section']
    if section.get('name') and section['name'] not in SYNTHETIC_SECTIONS:
        section, note = _section(section['name'])
        if note:
            notes.append(note)
    spec = rotors.merged({'kind': 'propeller', 'geometry': geometry, 'section': section})
    notes.append(f'Parametric propeller: {spec["geometry"]["blades"]} blades, {spec["geometry"]["diameter_m"] * 1000:.0f} mm')
    return spec, notes


def _vehicle(config):
    motor = drone.motor_record(config.get('motor') or {})
    battery = drone.battery_record(config.get('battery') or {})
    return drone.vehicle_record(config.get('vehicle') or {}, motor, battery)


def performance(config, canonical=None, airfoil=None):
    try:
        spec, notes = propeller_spec(config, canonical, airfoil)
        vehicle = _vehicle(config)
        out = drone.performance(vehicle, spec, config.get('speeds_m_s'))
        wing = {**WING_DEFAULTS(), **(config.get('wing') or {})}
        cruise = None
        if wing.get('enabled'):
            cruise = vtol.performance(vehicle, spec, vtol.wing_record(wing), None, float(wing.get('hover_s', 60.0)),
                                      float(wing.get('reserve_pct', 20.0)), out['summary']['best_range_km'])
    except (drone.DroneError, vtol.VTOLError, ValueError, KeyError) as exc:
        raise DroneServiceError(str(exc)) from exc
    return {'summary': out['summary'], 'flight': out['flight'], 'allocation': out['allocation'], 'failures': out['failures'],
            'battery_curve': out['battery_curve'], 'vtol': cruise,
            'notes': notes + out['notes'] + (cruise['notes'] if cruise else []),
            'vehicle': {k: vehicle[k] for k in ('configuration', 'label', 'rotors', 'arm_length_m', 'mass_kg', 'mass_breakdown_kg',
                                                 'inertia_kg_m2', 'inertia_estimated')}}


def acoustics(config, canonical=None, airfoil=None):
    """Noise of the vehicle at one flight condition (hover or forward flight at a speed): directivity in the vertical plane
    through the flight direction, spectrum in the loudest direction and the level against distance. Each rotor by
    Formulation 1A (tones) and Brooks–Pope–Marcolini (broadband); the rotors added as uncorrelated sources."""
    from nova.physics import noise
    a = {**ACOUSTICS, **(config.get('acoustics') or {})}
    distance, V = float(a['distance_m']), float(a['speed_m_s'])
    te = float(a['trailing_edge_thickness_pct'] or 0.0)
    if not 0.5 <= distance <= 1000:
        raise DroneServiceError('The observer distance must be in 0.5–1000 m')
    if not 0 <= V <= 60:
        raise DroneServiceError('The speed must be in 0–60 m/s')
    if not 0 <= te <= 5:
        raise DroneServiceError('The trailing-edge thickness must be in 0–5 % of the chord')
    try:
        spec, notes = propeller_spec(config, canonical, airfoil)
        vehicle = _vehicle(config)
        rotor = drone.Rotor(spec)
        point = drone._flight_point(vehicle, rotor, V)
        tilt = math.radians(point['tilt_deg'])
        V_n, V_t = V * math.sin(tilt), V * math.cos(tilt)
        field = rotor.field(point['rpm'], V_n, V_t)
    except (drone.DroneError, ValueError, KeyError) as exc:
        raise DroneServiceError(str(exc)) from exc
    n = len(vehicle['rotors'])
    many = 10 * math.log10(n)
    directivity, spectra = [], []
    # angle from the vertical above the vehicle, in the plane of the flight direction; 180° is straight below.
    # The disk frame is tilted with the vehicle: the observer is placed in the ground frame and turned into it.
    for theta in range(10, 360, 10):
        th = math.radians(theta)
        ground = np.array([math.sin(th), 0.0, math.cos(th)])  # x forward, z up
        # rotor.field axes: thrust along +z, the hub moving along −x; the disk is tilted nose down by the trim tilt
        forward = ground[0] * math.cos(tilt) - ground[2] * math.sin(tilt)
        disk = np.array([-forward, 0.0, ground[0] * math.sin(tilt) + ground[2] * math.cos(tilt)])
        out = noise.rotor_noise(field, point['rpm'], distance * disk, V_n=V_n, V_t=V_t, harmonics=8, tripped=bool(a['tripped']),
                                te_thickness_ratio=te / 100, chordwise=10, steps=180, broadband_azimuths=8)
        directivity.append({'angle_deg': float(theta), 'tonal_dba': out['tonal_dba'] + many, 'broadband_dba': out['broadband_dba'] + many,
                            'overall_dba': out['overall_dba'] + many, 'overall_db': out['overall_db'] + many})
        spectra.append(out)
        if V == 0 and theta >= 180:  # hover is symmetric front to back
            break
    loudest = max(range(len(directivity)), key=lambda i: directivity[i]['overall_dba'])
    peak = spectra[loudest]
    spectrum = {'tones': [{**{k: r[k] for k in ('harmonic', 'frequency_hz', 'thickness_db', 'loading_db')}, 'spl_db': r['spl_db'] + many}
                          for r in peak['tones']],
                'bands': [{'frequency_hz': float(f), 'spl_db': float(v) + many} for f, v in zip(peak['bands_hz'], peak['broadband_db'])],
                'sources': {k: float(10 * np.log10(np.sum(10 ** (np.asarray(v) / 10)))) + many for k, v in peak['broadband_sources_db'].items()}}
    top = directivity[loudest]['overall_dba']
    below = next((r['overall_dba'] for r in directivity if r['angle_deg'] == 180.0), None)
    by_distance = [{'distance_m': d, 'overall_dba': top - 20 * math.log10(d / distance)} for d in (2, 5, 10, 20, 50, 100, 200, 500)]
    dominant = max(spectrum['sources'], key=spectrum['sources'].get) if spectrum['sources'] else None
    values = {'speed_m_s': V, 'rpm': point['rpm'], 'tilt_deg': point['tilt_deg'], 'rotors': n, 'blade_passing_hz': rotor.B * point['rpm'] / 60,
              'overall_dba': top, 'loudest_angle_deg': directivity[loudest]['angle_deg'], 'below_dba': below,
              'tonal_dba': max(r['tonal_dba'] for r in directivity), 'broadband_dba': max(r['broadband_dba'] for r in directivity),
              'distance_m': distance, 'dominant_broadband_source': dominant}
    notes = notes + [f'{"Hover" if V == 0 else f"Forward flight at {V:g} m/s"}, {point["rpm"]:.0f} rpm: {n} rotors as uncorrelated sources '
                     f'(+{many:.1f} dB) at the vehicle centre; tones by Formulation 1A (Farassat, NASA TM-2007-214853), broadband '
                     'self-noise by Brooks, Pope and Marcolini (NASA RP-1218).',
                     'Level against distance by spherical spreading only (no air absorption or ground reflection). Not modelled: '
                     'rotor–rotor and rotor–frame interaction, ingested turbulence, motor noise.']
    return {'values': values, 'directivity': directivity, 'spectrum': spectrum, 'by_distance': by_distance, 'notes': notes}


WAYPOINT_KEYS = ('north_m', 'east_m', 'altitude_m', 'yaw_deg')


def _waypoints(s):
    """Reference tables through the waypoints (linear between them, held after the last); the flight starts at the first
    point's position, or at the origin and the scenario altitude when the first time is above zero."""
    points = s.get('waypoints') or []
    if not 1 <= len(points) <= 50:
        raise DroneServiceError('A waypoint scenario needs 1–50 waypoints')
    rows = []
    for i, p in enumerate(points):
        try:
            row = {'time_s': float(p['time_s']), **{k: float(p.get(k, 0.0 if k != 'altitude_m' else s['altitude_m'])) for k in WAYPOINT_KEYS}}
        except (KeyError, TypeError, ValueError) as exc:
            raise DroneServiceError(f'Waypoint {i + 1}: time_s and numeric north, east, altitude and yaw are needed') from exc
        rows.append(row)
    if rows[0]['time_s'] > 0:
        rows.insert(0, {'time_s': 0.0, 'north_m': 0.0, 'east_m': 0.0, 'altitude_m': s['altitude_m'], 'yaw_deg': 0.0})
    times = [r['time_s'] for r in rows]
    if any(b <= a for a, b in zip(times, times[1:])) or times[0] < 0:
        raise DroneServiceError('Waypoint times must start at 0 or later and increase')
    if times[-1] > s['duration_s']:
        raise DroneServiceError('The last waypoint lies after the end of the simulation')
    end = s['duration_s'] + 1.0
    # Reference model: the straight legs through the waypoints pass a critically damped second-order filter, so position,
    # speed and acceleration of the reference are continuous (a corner of the path asks for a bounded acceleration,
    # about 0.37 ω Δv, instead of an instantaneous change of speed); its derivative is the velocity feed-forward.
    omega = 2 * math.pi * float(s.get('reference_filter_hz', 0.25))
    if not 0.02 <= omega / (2 * math.pi) <= 5:
        raise DroneServiceError('reference_filter_hz must be in 0.02–5 Hz')
    grid = np.arange(0.0, s['duration_s'] + 0.02, 0.02)
    sources = [{'element': 'source', 'output': 'yaw_ref', 'kind': 'table', 'times': times + [end],
                'values': [r['yaw_deg'] for r in rows] + [rows[-1]['yaw_deg']]}]
    for name, rate, key in (('north_ref', 'velocity_north_ref', 'north_m'), ('east_ref', 'velocity_east_ref', 'east_m'),
                            ('altitude_ref', 'climb_rate_ref', 'altitude_m')):
        path = np.interp(grid, times, [r[key] for r in rows])
        x, v = path[0], 0.0
        position, velocity = [x], [v]
        h = grid[1] - grid[0]
        for k in range(1, grid.size):  # exact discretisation of x'' = ω²(p − x) − 2ωx' for a piecewise-constant input
            target = path[k - 1]
            e, decay = x - target, math.exp(-omega * h)
            x_new = target + (e + (v + omega * e) * h) * decay
            v = (v - (v + omega * e) * omega * h) * decay
            x = x_new
            position.append(x)
            velocity.append(v)
        sources.append({'element': 'source', 'output': name, 'kind': 'table', 'times': grid.tolist() + [end + 1.0],
                        'values': position + [position[-1]]})
        if s.get('feedforward', True):
            sources.append({'element': 'source', 'output': rate, 'kind': 'table', 'times': grid.tolist() + [end + 1.0],
                            'values': velocity + [0.0]})
    return rows, sources


def _sources(scenario):
    s = {**SCENARIO, **(scenario or {})}
    step = lambda name, base, amplitude, time: {'element': 'source', 'output': name, 'kind': 'step', 'value': base,  # noqa: E731
                                               'amplitude': amplitude, 'time': time}
    wind = step('wind_east', 0.0, s['gust_east_m_s'], s['gust_time_s'])
    if s.get('kind', 'steps') == 'waypoints':
        rows, tables = _waypoints(s)
        s['altitude_m'] = rows[0]['altitude_m']
        s['initial'] = rows[0]
        return s, tables + [wind]
    if s.get('kind', 'steps') != 'steps':
        raise DroneServiceError('Scenario kind must be steps or waypoints')
    return s, [step('north_ref', 0.0, s['north_step_m'], s['north_step_time_s']),
               {'element': 'source', 'output': 'altitude_ref', 'kind': 'constant', 'value': s['altitude_m']},
               wind, step('yaw_ref', 0.0, s['heading_step_deg'], s['heading_step_time_s'])]


def _failure_metrics(scenario, times, signals):
    """After a motor failure: the largest altitude loss, tilt and yaw rate, and whether the vehicle is back near its
    references (altitude within 1 m, tilt below 15°) at the end."""
    if not scenario.get('failure_motor'):
        return {}
    after = times >= float(scenario.get('failure_time_s', 0.0))
    if not after.any():
        return {'failure_altitude_loss_m': None, 'failure_max_tilt_deg': None, 'failure_max_yaw_rate_deg_s': None, 'failure_recovered': None}
    error = signals['altitude_ref'][after] - signals['altitude'][after]
    tilt = np.hypot(signals['roll'], signals['pitch'])[after]
    final_yaw_rate = float(abs(signals['yaw_rate'][-1]))
    # recovered: altitude and attitude held and the heading no longer spinning (a vehicle that hovers while it spins has
    # lost its yaw control — the uncontrollable case of the control authority index)
    recovered = abs(error[-1]) < 1.0 and tilt[-1] < 15.0 and signals['altitude'][-1] > 0.05 and final_yaw_rate < 30.0
    return {'failure_altitude_loss_m': float(max(error.max(), 0.0)), 'failure_max_tilt_deg': float(tilt.max()),
            'failure_max_yaw_rate_deg_s': float(np.abs(signals['yaw_rate'][after]).max()), 'failure_final_yaw_rate_deg_s': final_yaw_rate,
            'failure_recovered': float(recovered)}


def _peak(values, mask):
    """Largest magnitude where the mask holds; None when the event lies after the end of the simulation."""
    return float(np.abs(values[mask]).max()) if mask.any() else None


def flight(config, canonical=None, airfoil=None, cancelled=None, compare=False):
    """Closed-loop flight of the scenario: time series, statistics and the loop margins. With `compare`, the same
    scenario is flown with the other architecture (cascade ↔ LQR) and returned beside it."""
    out = _flight(config, canonical, airfoil, cancelled)
    if compare:
        control_config = config.get('control') or {}
        other = 'lqr' if control_config.get('architecture', 'cascade') == 'cascade' else 'cascade'
        twin = _flight({**config, 'control': {**control_config, 'architecture': other}}, canonical, airfoil, cancelled)
        keep = ('time_s', 'north', 'east', 'altitude', 'roll', 'pitch', 'yaw')
        out['comparison'] = {'architecture': other, 'series': {k: twin['series'][k] for k in keep}, 'metrics': twin['metrics'],
                             'margins': twin['margins']}
    out['architecture'] = (config.get('control') or {}).get('architecture', 'cascade')
    return out


def _flight(config, canonical=None, airfoil=None, cancelled=None):
    try:
        spec, notes = propeller_spec(config, canonical, airfoil)
        vehicle = _vehicle(config)
        controller = config.get('control') or {}
        built = drone_blocks.flight_controller({'config': controller}, {'vehicle': vehicle, 'spec': spec})
        scenario, sources = _sources(config.get('scenario'))
        if not 0 < scenario['dt_s'] <= 0.02 or not 0 < scenario['duration_s'] <= 120:
            raise DroneServiceError('Scenario: time step 0–0.02 s and duration up to 120 s')
        plant = drone_blocks.multirotor_dynamics({'config': {'initial_altitude_m': scenario['altitude_m'],
                                                             'initial_yaw_deg': (scenario.get('initial') or {}).get('yaw_deg', 0.0),
                                                             'failure': {'motor': int(scenario.get('failure_motor') or 0),
                                                                         'time_s': float(scenario.get('failure_time_s', 0.0)),
                                                                         'effectiveness': float(scenario.get('failure_effectiveness', 0.0))},
                                                             'motor_time_constant_s': controller.get('motor_time_constant_s', 0.03)}},
                                                 {'vehicle': vehicle, 'spec': spec})
        elements = sources + [built['dynamics'][-1], plant['dynamics'][-1]]
        n = len(vehicle['rotors'])
        record = list(RECORDED) + [f'motor_{i + 1}' for i in range(n)]
        times, signals = control.simulate(elements, duration=scenario['duration_s'], dt=scenario['dt_s'], record=record,
                                          cancelled=cancelled)
    except (drone.DroneError, drone_dynamics.DynamicsError, drone_blocks.DroneBlockError, control.ControlError, ValueError,
            KeyError) as exc:
        raise DroneServiceError(str(exc)) from exc
    stride = max(1, len(times) // MAX_POINTS)
    series = {'time_s': times[::stride].tolist(), **{k: np.asarray(v)[::stride].tolist() for k, v in signals.items()}}
    motors = np.vstack([signals[f'motor_{i + 1}'] for i in range(n)])
    north = signals['north']
    if scenario.get('kind', 'steps') == 'waypoints':
        error = np.sqrt((north - signals['north_ref']) ** 2 + (signals['east'] - signals.get('east_ref', 0.0)) ** 2
                        + (signals['altitude'] - signals['altitude_ref']) ** 2)
        tracking = {'tracking_error_rms_m': float(np.sqrt(np.mean(error**2))), 'tracking_error_max_m': float(error.max()),
                    'final_position_error_m': float(error[-1])}
        step_metrics = {'north_overshoot_pct': None, 'north_settling_s': None}
    else:
        target = scenario['north_step_m']
        after = times >= scenario['north_step_time_s']
        reached = np.where(after & (np.abs(north - target) <= 0.1 * abs(target or 1)))[0]
        step_metrics = {'north_overshoot_pct': max(0.0, float((north.max() - target) / abs(target) * 100)) if target else 0.0,
                        'north_settling_s': float(times[reached[0]] - scenario['north_step_time_s']) if reached.size else None}
        tracking = {}
    metrics = {**step_metrics, **tracking,
               # drift from the east reference after the gust (the reference is 0 in the step scenario)
               'gust_drift_m': _peak(signals['east'] - signals.get('east_ref', 0.0), times >= scenario['gust_time_s']) if scenario['gust_east_m_s'] else 0.0,
               'max_tilt_deg': float(np.max(np.hypot(signals['roll'], signals['pitch']))),
               'heading_final_deg': float(signals['yaw'][-1]), 'altitude_error_max_m': float(np.abs(signals['altitude'] - signals['altitude_ref']).max()),
               **_failure_metrics(scenario, times, signals),
               'saturation_pct': float(np.mean(signals['mixer_saturated']) * 100),
               'motor_at_limit_pct': float(np.mean((motors >= 0.999) | (motors <= 0.001)) * 100)}
    return {'series': series, 'metrics': metrics, 'margins': built['values'], 'notes': notes + built['notes'] + plant['notes'],
            'scenario': scenario, 'rotors': n}


def workflow(config, canonical=None, airfoil=None):
    """The drone sections as a block workflow with a design optimiser connected: by default the battery capacity and the
    motor Kv for the longest hover (the battery mass follows the pack's current specific energy), from the current design,
    with the hover throttle and thrust-to-weight as hard checks. Any setting of the motor, battery, vehicle or performance blocks can then be made a variable."""
    spec, notes = propeller_spec(config, canonical, airfoil)
    battery = dict(config.get('battery') or {})
    try:
        record = drone.battery_record(battery)
    except drone.DroneError as exc:
        raise DroneServiceError(str(exc)) from exc
    battery.update(mass_kg=None, specific_energy_wh_kg=round(record['energy_wh'] / record['mass_kg'], 3))

    def node(id, type, cfg, x, y):
        return {'id': id, 'type': type, 'config': cfg, 'position': {'x': x, 'y': y}}

    def edge(a, ap, b, bp):
        return {'source': a, 'source_port': ap, 'target': b, 'target_port': bp}
    capacity = float(battery.get('capacity_mah') or 5000.0)
    kv = float((config.get('motor') or {}).get('kv_rpm_per_v') or 920.0)
    nodes = [
        node('propeller', 'rotor_propeller', {'geometry': spec['geometry'], 'section': spec['section'], 'method': 'bemt', 'bindings': {}}, 0, 0),
        node('optimiser', 'design_optimizer', {
            'variables': [{'path': 'block:battery:capacity_mah', 'min': round(0.3 * capacity), 'max': round(4 * capacity)},
                          {'path': 'block:motor:kv_rpm_per_v', 'min': round(0.6 * kv), 'max': round(1.4 * kv)}],
            'objectives': [{'expression': 'hover_endurance_min', 'sense': 'maximize', 'weight': 1.0}],
            'checks': [{'quantity': 'hover_throttle', 'operator': '<=', 'value': 0.75, 'severity': 'hard', 'label': 'Hover throttle'},
                       {'quantity': 'thrust_to_weight', 'operator': '>=', 'value': 2.0, 'severity': 'hard', 'label': 'Thrust-to-weight'}],
            'method': 'cobyla', 'max_evaluations': 60}, 280, 0),
        node('motor', 'drone_motor', dict(config.get('motor') or {}), 0, 200),
        node('battery', 'drone_battery', battery, 0, 380),
        node('vehicle', 'multirotor', dict(config.get('vehicle') or {}), 280, 300),
        node('performance', 'drone_performance', {'speeds_m_s': [0.0]}, 560, 100),
        node('report', 'report', {'title': 'Drone optimisation'}, 840, 100),
    ]
    edges = [edge('propeller', 'spec', 'optimiser', 'spec'), edge('optimiser', 'spec', 'performance', 'spec'),
             edge('motor', 'motor', 'vehicle', 'motor'), edge('battery', 'battery', 'vehicle', 'battery'),
             edge('vehicle', 'vehicle', 'performance', 'vehicle'), edge('performance', 'values', 'report', 'a'),
             edge('performance', 'table', 'report', 'b')]
    return {'schema_version': 2, 'kind': 'blocks', 'name': 'Drone optimisation', 'nodes': nodes, 'edges': edges, 'notes': notes}


def gazebo_world(config, canonical=None, airfoil=None, name='nova_drone'):
    """The vehicle as a Gazebo (gz-sim) world: SDF text and the rotor constants fitted to the propeller model."""
    try:
        spec, notes = propeller_spec(config, canonical, airfoil)
        vehicle = _vehicle(config)
        tau = float((config.get('control') or {}).get('motor_time_constant_s', 0.03))
        text, constants = gazebo.multirotor_sdf(vehicle, drone.Rotor(spec), tau, name)
    except (drone.DroneError, ValueError, KeyError) as exc:
        raise DroneServiceError(str(exc)) from exc
    notes = notes + [f'Rotor law fitted at hover: T = {constants["motor_constant"]:.4g} ω², Q = {constants["moment_constant"]:.4g} T '
                     f'(ω in rad/s); hover at {constants["hover_rot_velocity"]:.0f} rad/s, maximum {constants["max_rot_velocity"]:.0f} rad/s.',
                     f'Command the motors in rad/s on {constants["command_topic"]} (gz.msgs.Actuators); a flight controller such as '
                     'PX4 or ArduPilot connects there. Not run in Gazebo by Nova: open the world with gz sim.']
    return {'sdf': text, 'constants': constants, 'notes': notes, 'filename': f'{name}.sdf'}



def apply_optimum(config, block_settings, spec):
    """The drone record with the optimum of its workflow: motor, battery and vehicle settings; the battery mass follows a
    new capacity at the pack's specific energy (as in the optimisation); the propeller geometry when it is parametric."""
    from nova.application import optimum

    def battery(cfg, path, value):
        b = cfg.setdefault('battery', {})
        if path == 'capacity_mah' and b.get('mass_kg') and b.get('capacity_mah'):
            b['mass_kg'] = float(b['mass_kg']) * float(value) / float(b['capacity_mah'])
        optimum.set_path(b, path, value)
    config, applied, skipped = optimum.apply_settings(config, block_settings, {'battery': battery, 'motor': 'motor', 'vehicle': 'vehicle'})
    changes, notes = {}, []
    propeller = config.get('propeller') or {}
    if spec:
        current = propeller_spec(config)[0] if propeller.get('source') == 'parametric' else None
        found = optimum.spec_changes(current or {}, spec, ('geometry',)) if current else {}
        if propeller.get('source') == 'parametric':
            for path, value in found.items():
                optimum.set_path(config['propeller'], path, value)
                applied.append(f'propeller.{path}')
        elif spec.get('geometry'):
            notes.append('The propeller of the Propeller section is not changed: its blade is edited there.')
    return {'config': config, 'applied': applied, 'skipped': skipped, 'spec_changes': changes, 'notes': notes}
