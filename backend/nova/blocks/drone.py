"""Drone blocks: motor, battery, multirotor vehicle and its performance (hover, forward flight, endurance, control
authority). Physics in nova.physics.drone."""
import json

from nova.physics import drone, drone_dynamics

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
             'tilted against weight, body drag and rotor H-forces, no rotor–rotor interference in forward flight.',
             *out['notes']]
    return {'table': {'kind': 'drone_flight', 'rows': out['flight']}, 'values': out['summary'],
            'allocation': {'kind': 'allocation', 'rows': [dict(zip(('thrust', 'roll', 'pitch', 'yaw'), col))
                                                          for col in zip(*out['allocation'])]},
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
               **{k: config[k] for k in ('initial_altitude_m', 'initial_yaw_deg', 'motor_time_constant_s', 'substeps') if k in config}}
    drone_dynamics.MultirotorPlant(element)  # validates
    return {'dynamics': _chain(args, element),
            'notes': ['6-DOF rigid body (quaternion attitude), first-order motor speed lag, hover propeller map T(n), Q(n), body drag '
                      'on the air velocity; signals north, east, altitude, roll, pitch, yaw (deg), rates (deg/s), motor_<i>_rpm; '
                      'inputs motor_<i> (throttle 0–1) and wind_north/east/down']}


@_guard_dynamics
def flight_controller(config, args):
    model = _model(args['vehicle'], args['spec'])
    goals = config.get('goals') or {}
    gains = drone_dynamics.gains(model, goals)
    tau = float(config.get('motor_time_constant_s', 0.03))
    step = float(config.get('control_period_s', 0.004))
    element = {'element': 'multirotor_controller', 'model': model, 'gains': gains, 'mode': config.get('mode', 'position'),
               **{k: config[k] for k in ('max_tilt_deg', 'max_rate_deg_s', 'max_speed_m_s') if k in config}}
    drone_dynamics.MultirotorController(element)  # validates
    values, notes = {}, []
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
