"""Drone project sections: the vehicle, propulsion and control data of a project version and their runs.

One ``drone`` record per simulation (version) holds the configuration: propeller source, motor, battery, vehicle,
flight controller and the flight scenario. The propeller is either the one designed in the Propeller section (its
canonical geometry, sent by the interface) or a parametric propeller kept in the record. Runs are not stored: they are
fast and depend on the geometry the interface sends.
"""
import copy

import numpy as np

from nova.blocks import drone as drone_blocks
from nova.blocks.catalog import BLOCKS
from nova.physics import control, drone, drone_dynamics, rotors
from nova.physics.sections import SYNTHETIC_SECTIONS

SCENARIO = {'duration_s': 12.0, 'dt_s': 0.004, 'north_step_m': 5.0, 'north_step_time_s': 1.0, 'altitude_m': 10.0,
            'gust_east_m_s': 5.0, 'gust_time_s': 5.0, 'heading_step_deg': 45.0, 'heading_step_time_s': 8.0}
RECORDED = ('north', 'east', 'altitude', 'roll', 'pitch', 'yaw', 'roll_rate', 'pitch_rate', 'yaw_rate', 'thrust', 'mixer_saturated',
            'north_ref', 'altitude_ref', 'yaw_ref', 'wind_east')
MAX_POINTS = 1200


class DroneServiceError(ValueError):
    pass


def default():
    propeller = rotors.DEFAULTS['propeller']
    return {'propeller': {'source': 'design', 'geometry': copy.deepcopy(propeller['geometry']), 'section': copy.deepcopy(propeller['section'])},
            'motor': copy.deepcopy(BLOCKS['drone_motor']['defaults']), 'battery': copy.deepcopy(BLOCKS['drone_battery']['defaults']),
            'vehicle': copy.deepcopy(BLOCKS['multirotor']['defaults']), 'control': copy.deepcopy(BLOCKS['flight_controller']['defaults']),
            'scenario': dict(SCENARIO), 'speeds_m_s': copy.deepcopy(BLOCKS['drone_performance']['defaults']['speeds_m_s'])}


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
    except (drone.DroneError, ValueError, KeyError) as exc:
        raise DroneServiceError(str(exc)) from exc
    return {'summary': out['summary'], 'flight': out['flight'], 'allocation': out['allocation'], 'notes': notes + out['notes'],
            'vehicle': {k: vehicle[k] for k in ('configuration', 'label', 'rotors', 'arm_length_m', 'mass_kg', 'mass_breakdown_kg',
                                                 'inertia_kg_m2', 'inertia_estimated')}}


def _sources(scenario):
    s = {**SCENARIO, **(scenario or {})}
    step = lambda name, base, amplitude, time: {'element': 'source', 'output': name, 'kind': 'step', 'value': base,  # noqa: E731
                                               'amplitude': amplitude, 'time': time}
    return s, [step('north_ref', 0.0, s['north_step_m'], s['north_step_time_s']),
               {'element': 'source', 'output': 'altitude_ref', 'kind': 'constant', 'value': s['altitude_m']},
               step('wind_east', 0.0, s['gust_east_m_s'], s['gust_time_s']),
               step('yaw_ref', 0.0, s['heading_step_deg'], s['heading_step_time_s'])]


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
    target = scenario['north_step_m']
    after = times >= scenario['north_step_time_s']
    reached = np.where(after & (np.abs(north - target) <= 0.1 * abs(target or 1)))[0]
    metrics = {'north_overshoot_pct': max(0.0, float((north.max() - target) / abs(target) * 100)) if target else 0.0,
               'north_settling_s': float(times[reached[0]] - scenario['north_step_time_s']) if reached.size else None,
               'gust_drift_m': _peak(signals['east'], times >= scenario['gust_time_s']) if scenario['gust_east_m_s'] else 0.0,
               'max_tilt_deg': float(np.max(np.hypot(signals['roll'], signals['pitch']))),
               'heading_final_deg': float(signals['yaw'][-1]), 'altitude_error_max_m': float(np.abs(signals['altitude'] - scenario['altitude_m']).max()),
               'saturation_pct': float(np.mean(signals['mixer_saturated']) * 100),
               'motor_at_limit_pct': float(np.mean((motors >= 0.999) | (motors <= 0.001)) * 100)}
    return {'series': series, 'metrics': metrics, 'margins': built['values'], 'notes': notes + built['notes'] + plant['notes'],
            'scenario': scenario, 'rotors': n}


def workflow(config, canonical=None, airfoil=None):
    """The drone sections as a block workflow with a design optimiser connected: by default the battery capacity for the
    longest hover (its mass follows the pack's current specific energy), with the hover throttle and thrust-to-weight
    as hard checks. Any setting of the motor, battery, vehicle or performance blocks can then be made a variable."""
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
    nodes = [
        node('propeller', 'rotor_propeller', {'geometry': spec['geometry'], 'section': spec['section'], 'method': 'bemt', 'bindings': {}}, 0, 0),
        node('optimiser', 'design_optimizer', {
            'variables': [{'path': 'block:battery:capacity_mah', 'min': round(0.3 * capacity), 'max': round(4 * capacity)}],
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
