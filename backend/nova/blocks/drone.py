"""Drone blocks: motor, battery, multirotor vehicle and its performance (hover, forward flight, endurance, control
authority). Physics in nova.physics.drone."""
import json
import math

import numpy as np

from nova.physics import drone, drone_dynamics, vtol

_MODELS = {}  # vehicle + propeller → tables (the propeller map takes a few seconds)


class DroneBlockError(ValueError):
    pass


def _guard(build):
    def handler(node, args):
        try:
            return build(node.get('config', {}), args)
        except drone.DroneError as exc:
            raise DroneBlockError(str(exc)) from exc
    return handler


@_guard
def motor(config, _args):
    return {'motor': drone.motor_record(config)}


@_guard
def battery(config, _args):
    return {'battery': drone.battery_record(config)}


@_guard
def multirotor(config, args):
    vehicle = drone.vehicle_record(config, args['motor'], args['battery'])
    rows = [{'part': k, 'mass_kg': v} for k, v in vehicle['mass_breakdown_kg'].items()]
    return {'vehicle': vehicle, 'table': {'kind': 'mass_breakdown', 'rows': rows},
            'values': {'mass_kg': vehicle['mass_kg'], 'rotors': len(vehicle['rotors']),
                       'ixx_kg_m2': vehicle['inertia_kg_m2'][0], 'iyy_kg_m2': vehicle['inertia_kg_m2'][1],
                       'izz_kg_m2': vehicle['inertia_kg_m2'][2]},
            'notes': [f'{vehicle["label"]}, {len(vehicle["rotors"])} rotors, {vehicle["mass_kg"]:.3g} kg all-up']}


@_guard
def performance(config, args):
    speeds = config.get('speeds_m_s')
    if speeds is not None and (not isinstance(speeds, list) or len(speeds) > 40
                               or any(not isinstance(v, (int, float)) for v in speeds)):
        raise drone.DroneError('speeds_m_s must be a list of at most 40 numbers')
    out = drone.performance(args['vehicle'], args['spec'], speeds)
    notes = ['Rotor: blade-element momentum with Glauert forward-flight momentum per annulus and swirl (equal to the axial '
             'BEMT in hover); motor: constant Kv, R, I₀; battery: open-circuit voltage minus internal drop; trim: thrust '
             'tilted against weight, body drag and rotor H-forces; rotor–rotor interference from skewed vortex-cylinder wakes (Coleman et al. 1945). Hover noise at '
             '10 m in the loudest direction, the rotors uncorrelated: tones from blade thickness and loading (Formulation 1A) and '
             'broadband self-noise of the blade sections (Brooks–Pope–Marcolini); rotor–rotor and rotor–frame interaction and '
             'ingested turbulence are not modelled.',
             *out['notes']]
    return {'table': {'kind': 'drone_flight', 'rows': out['flight']}, 'values': out['summary'],
            'allocation': {'kind': 'allocation', 'rows': [dict(zip(('thrust', 'roll', 'pitch', 'yaw'), col))
                                                          for col in zip(*out['allocation'])]},
            'failures': {'kind': 'rotor_failures', 'rows': out['failures']},
            'notes': notes}


def _model(vehicle, spec):
    key = json.dumps([vehicle, spec], sort_keys=True, default=str)
    if key not in _MODELS:
        if len(_MODELS) > 16:
            _MODELS.clear()
        _MODELS[key] = drone_dynamics.model(vehicle, drone.Rotor(spec))
    return _MODELS[key]


def _chain(args, element):
    from .control import MAX_ELEMENTS
    upstream = list(args.get('dynamics') or [])
    if len(upstream) >= MAX_ELEMENTS:
        raise drone.DroneError(f'At most {MAX_ELEMENTS} control elements can be chained')
    return upstream + [element]


def _guard_dynamics(build):
    def handler(node, args):
        try:
            return build(node.get('config', {}), args)
        except (drone.DroneError, drone_dynamics.DynamicsError) as exc:
            raise DroneBlockError(str(exc)) from exc
    return handler


@_guard_dynamics
def multirotor_dynamics(config, args):
    element = {'element': 'multirotor_plant', 'model': _model(args['vehicle'], args['spec']),
               **{k: config[k] for k in ('initial_altitude_m', 'initial_yaw_deg', 'motor_time_constant_s', 'substeps', 'failure') if k in config}}
    drone_dynamics.MultirotorPlant(element)  # validates
    return {'dynamics': _chain(args, element),
            'notes': ['6-DOF rigid body (quaternion attitude), first-order motor speed lag, hover propeller map T(n), Q(n), body drag '
                      'on the air velocity; signals north, east, altitude, roll, pitch, yaw (deg), rates (deg/s), motor_<i>_rpm; '
                      'inputs motor_<i> (throttle 0–1) and wind_north/east/down']}


@_guard_dynamics
def flight_controller(config, args):
    model = _model(args['vehicle'], args['spec'])
    tau = float(config.get('motor_time_constant_s', 0.03))
    step = float(config.get('control_period_s', 0.004))
    architecture = config.get('architecture', 'cascade')
    if architecture not in ('cascade', 'lqr'):
        raise drone_dynamics.DynamicsError('architecture must be cascade or lqr')
    values, notes = {}, []
    if architecture == 'lqr':
        design = drone_dynamics.lqr_design(model, config.get('lqr_goals'), tau, step)
        element = {'element': 'multirotor_lqr', 'model': model, 'lqr': design,
                   **{k: config[k] for k in ('max_position_error_m', 'max_tilt_deg', 'max_rate_deg_s') if k in config}}
        drone_dynamics.MultirotorLQR(element)  # validates
        for name, margin in design['margins'].items():
            for key, value in margin.items():
                if value is not None:
                    values[f'{name}_{"rate_" if name != "thrust" else ""}{key}'] = value
            if margin['phase_margin_deg'] is not None and margin['phase_margin_deg'] < 40:
                notes.append(f'{name.capitalize()} channel: phase margin {margin["phase_margin_deg"]:.0f}° (below 40°): lower the tuning')
        values.update(min_damping=design['min_damping'], slowest_time_constant_s=design['slowest_time_constant_s'])
        notes.insert(0, f'LQR on the hover model (20 states: position, velocity, attitude, rates, the thrust and moments realised '
                        f'through a {tau * 1000:g} ms motor lag, integrals of the position and yaw errors), Bryson weights from the '
                        f'goals, tuning {design["goals"]["tuning"]:g}; loop margins with the loop broken at each input and one '
                        f'{step * 1000:g} ms control step; position errors clipped at '
                        f'{float(config.get("max_position_error_m", 2.0)):g} m; realised thrust and moments from the rotor speeds')
        return {'dynamics': _chain(args, element), 'values': values, 'notes': notes}
    goals = config.get('goals') or {}
    gains = drone_dynamics.gains(model, goals)
    element = {'element': 'multirotor_controller', 'model': model, 'gains': gains, 'mode': config.get('mode', 'position'),
               **{k: config[k] for k in ('max_tilt_deg', 'max_rate_deg_s', 'max_speed_m_s') if k in config}}
    drone_dynamics.MultirotorController(element)  # validates
    for axis, name in ((0, 'roll'), (1, 'pitch'), (2, 'yaw')):
        margins = drone_dynamics.rate_margins(model, gains, tau, step, axis)
        for key, value in margins.items():
            if value is not None:
                values[f'{name}_rate_{key}'] = value
        if margins['phase_margin_deg'] is not None and margins['phase_margin_deg'] < 40:
            notes.append(f'{name.capitalize()} rate loop: phase margin {margins["phase_margin_deg"]:.0f}° (below 40°): lower the rate '
                         'bandwidth or use faster motors')
    values.update({'roll_rate_kp': gains['rate_kp'][0], 'roll_rate_ki': gains['rate_ki'][0], 'yaw_rate_kp': gains['rate_kp'][2],
                   'angle_kp': gains['angle_kp'], 'velocity_kp': gains['velocity_kp'], 'position_kp': gains['position_kp']})
    notes.insert(0, f'Cascade {"position → velocity → " if element["mode"] == "position" else ""}attitude → rate → mixer, gains from '
                    f'the bandwidths and the inertia; margins with a {tau * 1000:g} ms motor lag and one {step * 1000:g} ms control step; '
                    'references read from signals north_ref, east_ref, altitude_ref, yaw_ref (or roll_ref, pitch_ref in attitude mode)')
    return {'dynamics': _chain(args, element), 'values': values, 'notes': notes}


@_guard
def mission(config, args):
    out = drone.mission(args['vehicle'], args['spec'], config.get('segments'), float(config.get('reserve_pct', 20.0)))
    notes = ['Mission: every segment at its trimmed operating point (climb with its vertical drag and the axial inflow through '
             'the disks, cruise at its airspeed with the headwind lowering the ground speed, hover; descent at the hover power); '
             'charge from the battery current, constant open-circuit voltage (no discharge curve or temperature).', *out['notes']]
    return {'table': {'kind': 'drone_mission', 'rows': out['rows']}, 'values': out['summary'], 'notes': notes}



def propeller_noise(node, args):
    """Noise of one propeller at its operating point over the directions at a distance: tones from thickness and loading
    (Formulation 1A) and the broadband self-noise of the blade sections (BPM), overall and A-weighted levels."""
    from nova.physics import noise, rotors
    config = node.get('config', {})
    try:
        spec = rotors.merged(args['spec'])
        if spec.get('kind') != 'propeller':
            raise drone.DroneError('Propeller noise applies to air propellers')
        rotor = drone.Rotor(spec)
        rpm, V = float(spec['operating']['rpm']), float(spec['operating'].get('velocity_m_s', 0.0))
        distance = float(config.get('distance_m', 10.0))
        harmonics = int(config.get('harmonics', 10))
        if not 0.5 <= distance <= 1000 or not 1 <= harmonics <= 30:
            raise drone.DroneError('Distance 0.5–1000 m and 1–30 harmonics')
        field = rotor.field(rpm, V)
        rows = []
        for angle in range(10, 180, 10):
            th = math.radians(angle)
            out = noise.rotor_noise(field, rpm, distance * np.array([math.sin(th), 0.0, math.cos(th)]), V_n=V, harmonics=harmonics,
                                    tripped=bool(config.get('tripped', False)),
                                    te_thickness_ratio=float(config.get('trailing_edge_thickness_pct', 0.0)) / 100,
                                    chordwise=12, steps=240, broadband_azimuths=12)
            rows.append({'angle_deg': float(angle), 'overall_dba': out['overall_dba'], 'overall_db': out['overall_db'],
                         'tonal_dba': out['tonal_dba'], 'broadband_dba': out['broadband_dba'], 'first_harmonic_db': out['tones'][0]['spl_db']})
    except (ValueError, KeyError) as exc:
        raise DroneBlockError(str(exc)) from exc
    loudest = max(rows, key=lambda r: r['overall_dba'])
    values = {'max_overall_dba': loudest['overall_dba'], 'max_overall_db': loudest['overall_db'], 'loudest_angle_deg': loudest['angle_deg'],
              'max_tonal_dba': max(r['tonal_dba'] for r in rows), 'max_broadband_dba': max(r['broadband_dba'] for r in rows),
              'blade_passing_frequency_hz': rotor.B * rpm / 60, 'distance_m': distance,
              'tip_mach': math.hypot(rpm * math.pi / 30 * rotor.R, V) / rotor.fluid.speed_of_sound_m_s}
    notes = [f'At {distance:g} m, angle from the forward (thrust) axis: tones of {harmonics} harmonics from the blade thickness and '
             'loads (Formulation 1A of Farassat, NASA TM-2007-214853), broadband self-noise of the blade sections (Brooks, Pope and '
             'Marcolini, NASA RP-1218: turbulent and laminar trailing-edge noise, separation, tip vortex'
             + (', bluntness' if float(config.get('trailing_edge_thickness_pct', 0.0)) > 0 else '') + '). Not modelled: the turbulence '
             'ingested by the propeller and the interaction with the airframe.']
    return {'table': {'kind': 'directivity', 'rows': rows}, 'values': values, 'notes': notes}


def quadplane(node, args):
    """Lift + cruise VTOL: the multirotor of the vehicle port with a wing and a pusher."""
    config = node.get('config', {})
    try:
        wing = vtol.wing_record(config)
        out = vtol.performance(args['vehicle'], args['spec'], wing, config.get('speeds_m_s'), float(config.get('hover_s', 60.0)),
                               float(config.get('reserve_pct', 20.0)))
    except (drone.DroneError, vtol.VTOLError) as exc:
        raise DroneBlockError(str(exc)) from exc
    notes = ['Quadplane: cruise on the wing with the parabolic drag polar (Anderson, Introduction to Flight; Raymer) and the lift '
             'rotors stopped; hover on the multirotor with the wing and pusher mass; transitions counted at the hover power.',
             *out['notes']]
    return {'table': {'kind': 'vtol_cruise', 'rows': out['cruise']}, 'values': out['summary'], 'notes': notes}
