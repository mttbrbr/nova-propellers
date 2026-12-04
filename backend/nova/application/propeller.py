"""Air-propeller project sections: requirements (System), motor (Power) and installation (Dynamics).

One ``propeller`` record per simulation (version) holds the operating points the propeller must meet (thrust at a
flight speed), the limits (diameter, tip Mach number), the motor and its supply voltage, and the installation (shaft
angle to the flow, observer distance). The propeller is the version's rotor (Rotor section). Runs are fast and not stored.

Each requirement point is solved with the propeller model of the drone projects (blade elements with momentum,
Glauert in edgewise flow) at the speed through the disk, and the brushless motor of constant Kv, R and I₀: rotor speed,
shaft power, the motor current and voltage, the propeller and overall efficiencies, the thrust available at full
voltage and the tip Mach number. The installation solves the propeller with the flow at an angle to the shaft (resolved
around the azimuth) for the blade thrust once per revolution, and the noise: tones from thickness and loading
(Formulation 1A) and the broadband self-noise of the blade sections (BPM), over the directions at a distance.
"""
import copy
import math

import numpy as np

from nova.blocks.catalog import BLOCKS
from nova.physics import drone, noise, rotors


class PropellerServiceError(ValueError):
    pass


def default():
    motor = copy.deepcopy(BLOCKS['drone_motor']['defaults'])
    return {'requirements': {'points': [{'name': 'Static', 'speed_m_s': 0.0, 'thrust_n': 10.0},
                                        {'name': 'Climb', 'speed_m_s': 8.0, 'thrust_n': 8.0},
                                        {'name': 'Cruise', 'speed_m_s': 15.0, 'thrust_n': 4.0}],
                             'max_diameter_m': None, 'tip_mach_limit': 0.6},
            'motor': {**{k: motor[k] for k in ('kv_rpm_per_v', 'resistance_ohm', 'no_load_current_a', 'max_current_a', 'mass_kg')},
                      'supply_voltage_v': 14.8},
            'installation': {'shaft_angle_deg': 10.0, 'point': 'Cruise', 'noise_distance_m': 10.0, 'trailing_edge_thickness_pct': 0.0,
                             'tripped': False}}


def _propeller(spec):
    spec = rotors.merged(copy.deepcopy(spec))
    if spec['kind'] != 'propeller':
        raise PropellerServiceError('The propeller sections need an air-propeller version')
    try:
        return spec, drone.Rotor(spec)
    except (drone.DroneError, ValueError) as exc:
        raise PropellerServiceError(str(exc)) from exc


def _motor(config):
    m = {**default()['motor'], **(config.get('motor') or {})}
    try:
        record = drone.motor_record(m)
    except drone.DroneError as exc:
        raise PropellerServiceError(str(exc)) from exc
    supply = m.get('supply_voltage_v')
    if not isinstance(supply, (int, float)) or not 1 <= supply <= 1000:
        raise PropellerServiceError('The supply voltage must be in 1–1000 V')
    return record, float(supply)


def requirements(spec, config):
    """Each operating point solved with the propeller and the motor, against the voltage, current and tip-Mach limits."""
    spec, rotor = _propeller(spec)
    motor, supply = _motor(config)
    req = {**default()['requirements'], **(config.get('requirements') or {})}
    points = req.get('points') or []
    if not 1 <= len(points) <= 12:
        raise PropellerServiceError('Give 1–12 operating points')
    c0 = rotor.fluid.speed_of_sound_m_s
    mach_limit = float(req.get('tip_mach_limit') or 0.6)
    rows, notes = [], []
    for i, p in enumerate(points):
        try:
            V, T = float(p['speed_m_s']), float(p['thrust_n'])
        except (KeyError, TypeError, ValueError) as exc:
            raise PropellerServiceError(f'Point {i + 1}: speed_m_s and thrust_n are needed') from exc
        if V < 0 or T <= 0:
            raise PropellerServiceError(f'Point {i + 1}: a non-negative speed and a positive thrust')
        name = p.get('name') or f'Point {i + 1}'
        try:
            point = rotor.for_thrust(T, V)
            state = drone.motor_state(motor, point['rpm'], point['torque_nm'])
            top = drone.full_throttle(rotor, motor, supply, V)
        except drone.DroneError as exc:
            rows.append({'name': name, 'speed_m_s': V, 'thrust_n': T, 'feasible': False, 'error': str(exc)})
            continue
        tip = math.hypot(point['rpm'] * math.pi / 30 * rotor.R, V) / c0
        electrical = state['electrical_power_w']
        feasible = state['voltage_v'] <= supply and state['current_a'] <= motor['max_current_a'] and tip <= mach_limit
        rows.append({'name': name, 'speed_m_s': V, 'thrust_n': T, 'rpm': point['rpm'], 'shaft_power_w': point['power_w'],
                     'electrical_power_w': electrical, 'current_a': state['current_a'], 'voltage_v': state['voltage_v'],
                     'throttle': state['voltage_v'] / supply, 'tip_mach': tip, 'available_thrust_n': top['thrust_n'],
                     'thrust_margin_pct': (top['thrust_n'] / T - 1) * 100,
                     'propeller_efficiency': T * V / point['power_w'] if V > 0 and point['power_w'] > 0 else None,
                     'overall_efficiency': T * V / electrical if V > 0 and electrical > 0 else None,
                     'motor_efficiency': state['motor_efficiency'], 'feasible': feasible})
        if not feasible:
            why = [w for w, bad in (('voltage', state['voltage_v'] > supply), ('current', state['current_a'] > motor['max_current_a']),
                                    ('tip Mach', tip > mach_limit)) if bad]
            notes.append(f'{name}: beyond the {", ".join(why)} limit')
    diameter = 2 * rotor.R
    limit = req.get('max_diameter_m')
    if limit and diameter > float(limit):
        notes.append(f'Diameter {diameter:.3g} m above the {float(limit):g} m limit')
    solved = [r for r in rows if 'rpm' in r]
    values = {'points_met': sum(1 for r in rows if r.get('feasible')), 'points': len(rows), 'diameter_m': diameter,
              'max_tip_mach': max((r['tip_mach'] for r in solved), default=None),
              'max_current_a': max((r['current_a'] for r in solved), default=None),
              'static_thrust_available_n': drone.full_throttle(rotor, motor, supply)['thrust_n']}
    notes.insert(0, 'Propeller: blade elements with momentum at the speed through the disk; motor of constant Kv, R and I₀ on the '
                    f'{supply:g} V supply (no battery sag, no ESC losses).')
    return {'values': values, 'rows': rows, 'notes': notes}


def motor_map(spec, config):
    """Thrust and current against throttle at the requirement speeds: what the motor and the propeller deliver together."""
    spec, rotor = _propeller(spec)
    motor, supply = _motor(config)
    speeds = sorted({float(p.get('speed_m_s', 0.0)) for p in ((config.get('requirements') or {}).get('points') or default()['requirements']['points'])})
    curves = []
    for V in speeds:
        rows = []
        for fraction in [0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0]:
            try:
                top = drone.full_throttle(rotor, motor, supply * fraction, V)
            except drone.DroneError:
                continue
            rows.append({'throttle': fraction, 'thrust_n': top['thrust_n'], 'current_a': top['current_a'], 'rpm': top['rpm'],
                         'electrical_power_w': top['electrical_power_w']})
        curves.append({'speed_m_s': V, 'rows': rows})
    return {'curves': curves, 'values': {'max_current_a': motor['max_current_a'], 'supply_voltage_v': supply}}


def installation(spec, config):
    """The propeller at an angle to the flow at one requirement point: blade thrust around the revolution (1P), hub
    moments, and the steady-loading tones."""
    spec, rotor = _propeller(spec)
    inst = {**default()['installation'], **(config.get('installation') or {})}
    solved = requirements(spec, config)
    rows = [r for r in solved['rows'] if 'rpm' in r]
    if not rows:
        raise PropellerServiceError('No requirement point could be solved')
    chosen = next((r for r in rows if r['name'] == inst.get('point')), rows[-1])
    angle = float(inst.get('shaft_angle_deg') or 0.0)
    if not 0 <= angle <= 60:
        raise PropellerServiceError('The shaft angle must be in 0–60°')
    case = {**spec, 'operating': {'rpm': chosen['rpm'], 'velocity_m_s': max(chosen['speed_m_s'], 0.1)},
            'inflow': {'resolved': True, 'yaw_deg': angle, 'azimuth_steps': 36}}
    try:
        result = rotors.analyze(case)
    except ValueError as exc:
        raise PropellerServiceError(str(exc)) from exc
    blade = [r['blade_thrust_n'] for r in result['rotation']]
    mean = sum(blade) / len(blade)
    distance = float(inst.get('noise_distance_m') or 10.0)
    if not 0.5 <= distance <= 1000:
        raise PropellerServiceError('The noise distance must be in 0.5–1000 m')
    te = float(inst.get('trailing_edge_thickness_pct') or 0.0)
    if not 0 <= te <= 5:
        raise PropellerServiceError('The trailing-edge thickness must be in 0–5 % of the chord')
    tripped = bool(inst.get('tripped', False))
    V = chosen['speed_m_s']
    V_n, V_t = V * math.cos(math.radians(angle)), V * math.sin(math.radians(angle))
    try:
        field = rotor.field(chosen['rpm'], V_n, V_t)
    except drone.DroneError as exc:
        raise PropellerServiceError(str(exc)) from exc
    # observers in the plane of the shaft and the flow, on the side the disk moves toward (the vehicle moves along −x)
    directivity, spectra = [], []
    for theta in range(10, 180, 10):
        th = math.radians(theta)
        out = noise.rotor_noise(field, chosen['rpm'], distance * np.array([-math.sin(th), 0.0, math.cos(th)]), V_n=V_n, V_t=V_t,
                                tripped=tripped, te_thickness_ratio=te / 100, chordwise=12, steps=240, broadband_azimuths=12)
        directivity.append({'angle_deg': float(theta), 'tonal_dba': out['tonal_dba'], 'broadband_dba': out['broadband_dba'],
                            'overall_dba': out['overall_dba'], 'overall_db': out['overall_db']})
        spectra.append(out)
    loudest = max(range(len(directivity)), key=lambda i: directivity[i]['overall_dba'])
    peak = spectra[loudest]
    spectrum = {'tones': [{k: r[k] for k in ('harmonic', 'frequency_hz', 'spl_db', 'thickness_db', 'loading_db')} for r in peak['tones']],
                'bands': [{'frequency_hz': float(f), 'spl_db': float(v)} for f, v in zip(peak['bands_hz'], peak['broadband_db'])],
                'sources': {k: float(10 * np.log10(np.sum(10 ** (np.asarray(v) / 10)))) for k, v in peak['broadband_sources_db'].items()}}
    values = {'point': chosen['name'], 'shaft_angle_deg': angle, 'rpm': chosen['rpm'],
              'blade_thrust_1p_pct': (max(blade) - min(blade)) / (2 * abs(mean)) * 100 if mean else None,
              'thrust_n': result['performance']['thrust_n'], 'blade_passing_hz': rotor.B * chosen['rpm'] / 60,
              'overall_dba': directivity[loudest]['overall_dba'], 'loudest_angle_deg': directivity[loudest]['angle_deg'],
              'tonal_dba': max(r['tonal_dba'] for r in directivity), 'broadband_dba': max(r['broadband_dba'] for r in directivity),
              'noise_distance_m': distance}
    dominant = max(spectrum['sources'], key=spectrum['sources'].get) if spectrum['sources'] else None
    notes = [f'{chosen["name"]} at {chosen["rpm"]:.0f} rpm with the flow {angle:g}° off the shaft: each annulus solved around the '
             'revolution (quasi-steady), the blade thrust once per revolution.',
             f'Noise at {distance:g} m in the plane of the shaft and the flow: tones from the blade thickness and the loads around the '
             'revolution (Formulation 1A of Farassat, NASA TM-2007-214853), broadband self-noise of the blade sections (Brooks, Pope '
             'and Marcolini, NASA RP-1218)'
             + (f', mostly {dominant.replace("_", " ")} in the loudest direction' if dominant else '') + '. Not modelled: the turbulence '
             'ingested by the propeller and the interaction with the airframe.',
             *(['Laminar vortex shedding is often weaker on a rotor than on an isolated aerofoil, because the inflow is turbulent: '
                'the tripped boundary layer gives the other bound.'] if dominant == 'laminar_shedding' and not tripped else []),
             *result.get('warnings', [])]
    return {'values': values, 'rotation': result['rotation'], 'directivity': directivity, 'spectrum': spectrum, 'notes': notes}
