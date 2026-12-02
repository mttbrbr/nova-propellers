"""Export of a multirotor to Gazebo (gz-sim) as an SDF world.

The vehicle becomes a model with a base link (mass and inertia of the vehicle without its propellers), one link per
rotor on a revolute joint about the shaft, and one `gz::sim::systems::MulticopterMotorModel` system per rotor — the motor
model distributed with gz-sim, whose parameter names are those of its example world `examples/worlds/quadcopter.sdf`.
Its quadratic rotor law T = k_f ω², Q = k_m T is fitted to Nova's propeller at hover; the rotor drag and rolling-moment
coefficients (H = c_d ω V and M = c_r ω V for an edgewise speed V) to its forward-flight model at 2 m/s; the maximum rotor
speed is the full-throttle speed of the motor and battery; the time constant is the motor lag of the flight controller.

Frames: Nova's body axes are x forward, y right, z down; SDF uses x forward, y left, z up. A rotor turning
counter-clockwise seen from above (spin +1) is `ccw`. The world holds the physics, user-command and scene-broadcaster
systems and a ground plane; the motors are commanded in rad/s on /<name>/command/motor_speed (gz.msgs.Actuators).
"""
import math
import xml.etree.ElementTree as ET

from .drone import G, full_throttle

EDGEWISE_SPEED = 2.0  # m/s at which the rotor drag and rolling-moment coefficients are fitted
SLOWDOWN = 10  # rotorVelocitySlowdownSim: the joint turns this much slower than the rotor, for display only


def _number(value):
    return f'{value:.6g}'


def _sub(parent, tag, text=None, **attributes):
    node = ET.SubElement(parent, tag, {k: str(v) for k, v in attributes.items()})
    if text is not None:
        node.text = text if isinstance(text, str) else _number(text)
    return node


def _inertial(parent, mass, ixx, iyy, izz):
    inertial = _sub(parent, 'inertial')
    _sub(inertial, 'mass', mass)
    inertia = _sub(inertial, 'inertia')
    for tag, value in (('ixx', ixx), ('ixy', 0.0), ('ixz', 0.0), ('iyy', iyy), ('iyz', 0.0), ('izz', izz)):
        _sub(inertia, tag, value)


def _geometry(parent, kind, **size):
    geometry = _sub(parent, 'geometry')
    shape = _sub(geometry, kind)
    for tag, value in size.items():
        _sub(shape, tag, value if not isinstance(value, (list, tuple)) else ' '.join(_number(v) for v in value))


def rotor_constants(vehicle, rotor, motor_time_constant_s=0.03):
    """The parameters of the gz-sim motor model, fitted to Nova's propeller, motor and battery."""
    n = len(vehicle['rotors'])
    hover_thrust = vehicle['mass_kg'] * G / n
    hover = rotor.for_thrust(hover_thrust)
    omega = hover['rpm'] * math.pi / 30
    edge = rotor.operate(hover['rpm'], 0.0, EDGEWISE_SPEED)
    top = full_throttle(rotor, vehicle['motor'], vehicle['battery']['open_circuit_v'])
    return {'motor_constant': hover['thrust_n'] / omega**2, 'moment_constant': hover['torque_nm'] / hover['thrust_n'],
            'max_rot_velocity': top['rpm'] * math.pi / 30, 'hover_rot_velocity': omega,
            'rotor_drag_coefficient': abs(edge['h_force_n']) / (omega * EDGEWISE_SPEED),
            'rolling_moment_coefficient': abs(edge['roll_moment_nm']) / (omega * EDGEWISE_SPEED),
            'time_constant_up': float(motor_time_constant_s), 'time_constant_down': float(motor_time_constant_s),
            'hover_thrust_n': hover['thrust_n'], 'rotor_radius_m': rotor.R}


def multirotor_sdf(vehicle, rotor, motor_time_constant_s=0.03, name='nova_drone'):
    """SDF world text with the vehicle, and the fitted constants."""
    if not name.replace('_', '').isalnum():
        raise ValueError('The model name may hold letters, digits and underscores only')
    if motor_time_constant_s <= 0:
        raise ValueError('The motor time constant must be positive')
    constants = rotor_constants(vehicle, rotor, motor_time_constant_s)
    rotors_ = vehicle['rotors']
    n = len(rotors_)
    arm = float(vehicle.get('arm_length_m') or 0.1)
    rotor_mass = max(float(vehicle['mass_breakdown_kg'].get('propellers', 0.0)) / n, 0.005)
    R = constants['rotor_radius_m']
    body_mass = vehicle['mass_kg'] - n * rotor_mass
    ixx, iyy, izz = vehicle['inertia_kg_m2']

    sdf = ET.Element('sdf', version='1.9')
    world = _sub(sdf, 'world', name=f'{name}_world')
    physics = _sub(world, 'physics', name='4ms', type='ignored')
    _sub(physics, 'max_step_size', 0.004)
    _sub(physics, 'real_time_factor', 1.0)
    for filename, system in (('gz-sim-physics-system', 'Physics'), ('gz-sim-user-commands-system', 'UserCommands'),
                             ('gz-sim-scene-broadcaster-system', 'SceneBroadcaster')):
        _sub(world, 'plugin', filename=filename, name=f'gz::sim::systems::{system}')
    ground = _sub(world, 'model', name='ground_plane')
    _sub(ground, 'static', 'true')
    link = _sub(ground, 'link', name='link')
    for kind in ('collision', 'visual'):
        element = _sub(link, kind, name=kind)
        geometry = _sub(element, 'geometry')
        plane = _sub(geometry, 'plane')
        _sub(plane, 'normal', '0 0 1')
        _sub(plane, 'size', '100 100')

    model = _sub(world, 'model', name=name)
    _sub(model, 'pose', '0 0 0.5 0 0 0')
    base = _sub(model, 'link', name='base_link')
    _inertial(base, body_mass, ixx, iyy, izz)
    box = [0.6 * arm, 0.6 * arm, 0.25 * arm]
    for kind in ('collision', 'visual'):
        element = _sub(base, kind, name=f'base_{kind}')
        _geometry(element, 'box', size=box)
    for i, r in enumerate(rotors_):
        x, y, _ = r['position_m']
        visual = _sub(base, 'visual', name=f'arm_{i}')
        length = math.hypot(x, y)
        if length > 0:
            _sub(visual, 'pose', f'{_number(x / 2)} {_number(-y / 2)} 0 0 {_number(math.pi / 2)} {_number(math.atan2(-y, x))}')
            _geometry(visual, 'cylinder', radius=0.04 * arm, length=length)

    for i, r in enumerate(rotors_):
        x, y, _ = r['position_m']
        z = 0.1 * arm if r['level'] != 'lower' else -0.1 * arm
        link = _sub(model, 'link', name=f'rotor_{i}')
        _sub(link, 'pose', f'{_number(x)} {_number(-y)} {_number(z)} 0 0 0')
        _inertial(link, rotor_mass, rotor_mass * R**2 / 4, rotor_mass * R**2 / 4, rotor_mass * R**2 / 2)
        for kind in ('collision', 'visual'):
            element = _sub(link, kind, name=f'rotor_{i}_{kind}')
            _geometry(element, 'cylinder', radius=R, length=0.005)
        joint = _sub(model, 'joint', name=f'rotor_{i}_joint', type='revolute')
        _sub(joint, 'parent', 'base_link')
        _sub(joint, 'child', f'rotor_{i}')
        axis = _sub(joint, 'axis')
        _sub(axis, 'xyz', '0 0 1')
        limit = _sub(axis, 'limit')
        _sub(limit, 'lower', -1e16)
        _sub(limit, 'upper', 1e16)

    for i, r in enumerate(rotors_):
        plugin = _sub(model, 'plugin', filename='gz-sim-multicopter-motor-model-system', name='gz::sim::systems::MulticopterMotorModel')
        for tag, value in (('robotNamespace', name), ('jointName', f'rotor_{i}_joint'), ('linkName', f'rotor_{i}'),
                           ('turningDirection', 'ccw' if r['spin'] > 0 else 'cw'),
                           ('timeConstantUp', constants['time_constant_up']), ('timeConstantDown', constants['time_constant_down']),
                           ('maxRotVelocity', constants['max_rot_velocity']), ('motorConstant', constants['motor_constant']),
                           ('momentConstant', constants['moment_constant']), ('commandSubTopic', 'command/motor_speed'),
                           ('actuator_number', str(i)), ('rotorDragCoefficient', constants['rotor_drag_coefficient']),
                           ('rollingMomentCoefficient', constants['rolling_moment_coefficient']),
                           ('motorSpeedPubTopic', f'motor_speed/{i}'), ('rotorVelocitySlowdownSim', str(SLOWDOWN)),
                           ('motorType', 'velocity')):
            _sub(plugin, tag, value)
    ET.indent(sdf, space='  ')
    text = '<?xml version="1.0"?>\n<!-- Generated by Nova from the drone project: the vehicle and its fitted rotor constants. -->\n' \
        + ET.tostring(sdf, encoding='unicode') + '\n'
    return text, {**constants, 'rotors': n, 'body_mass_kg': body_mass, 'rotor_mass_kg': rotor_mass,
                  'hover_command_rad_s': constants['hover_rot_velocity'], 'command_topic': f'/{name}/command/motor_speed'}
