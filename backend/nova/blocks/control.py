"""Control and co-simulation blocks (phase 6).

Every element block appends one element to the ``dynamics`` chain it receives; the simulation block runs
the chain. Elements communicate only through freely named signals, so any controller can drive any plant
(including an FMU exported from OpenModelica or another tool).
"""
import copy
import math

import numpy as np

from nova.physics import control, rotors

MAX_ELEMENTS = 40


class ControlBlockError(ValueError):
    pass


def _chain(args, element):
    upstream = list(args.get('dynamics') or [])
    if len(upstream) >= MAX_ELEMENTS:
        raise ControlBlockError(f'At most {MAX_ELEMENTS} control elements can be chained')
    return {'dynamics': upstream + [element]}


def _check(element):
    try:
        control.build([element])
    except (control.ControlError, KeyError, TypeError, ValueError) as exc:
        raise ControlBlockError(str(exc)) from exc
    return element


def element_block(kind, keys, defaults_of=None):
    """Handler appending one element; `defaults_of` names the catalogue block whose defaults fill missing settings."""
    def handler(node, args):
        config = node.get('config', {})
        if defaults_of:
            from .catalog import BLOCKS
            config = {**BLOCKS[defaults_of]['defaults'], **config}
        return _chain(args, _check({'element': kind, **{k: copy.deepcopy(config[k]) for k in keys if k in config}}))
    return handler


SOURCE_KEYS = ('output', 'kind', 'value', 'amplitude', 'time', 'end_time', 'frequency_hz', 'phase', 'times', 'values')
PID_KEYS = ('output', 'measurement', 'setpoint', 'kp', 'ki', 'kd', 'derivative_filter_s', 'min', 'max', 'gain_signal', 'reverse', 'offset')
LOOKUP_KEYS = ('input', 'output', 'breakpoints', 'values')
TF_KEYS = ('input', 'output', 'numerator', 'denominator')
SS_KEYS = ('inputs', 'outputs', 'A', 'B', 'C', 'D', 'initial_state')
FMU_KEYS = ('path', 'inputs', 'outputs', 'parameters')


def _optimum(spec):
    curve = rotors.performance_curve(spec, values=np.linspace(2.0, 14.0, 49).tolist())
    if not curve['optimum']:
        raise ControlBlockError('No Cp–λ optimum found for the connected rotor')
    return curve['optimum']['value'], curve['optimum']['tip_speed_ratio']


def torque_law(node, args):
    config = node.get('config', {})
    k = config.get('k')
    notes = []
    if k is None:
        if args.get('spec') is None:
            raise ControlBlockError('Set k or connect the rotor (k = ½ρπR⁵ Cp_max / λ_opt³)')
        spec = rotors.merged(args['spec'])
        _, rotor, fluid = rotors.build(spec)
        cp, lam = _optimum(spec)
        radius = float(rotor.tip_radius_m)
        k = 0.5 * fluid.density_kg_m3 * math.pi * radius**5 * cp / lam**3
        notes.append(f'k = {k:.4g} N·m·s² from Cp_max = {cp:.4f} at λ = {lam:.3f} (low-speed shaft)')
    element = _check({'element': 'torque_law', 'input': config.get('input', 'rotor_speed'), 'output': config.get('output', 'gen_torque'),
                      'k': float(k), 'rated_torque_nm': config.get('rated_torque_nm')})
    out = _chain(args, element)
    out['values'] = {'k_nms2': float(k)}
    out['notes'] = notes
    return out


def _aero_tables(spec, built, rotor, config, cancelled=None):
    """Cp(λ, β) and C_T(λ, β) from Nova's BEMT on a grid of tip-speed ratios and pitch angles (relative to the geometry)."""
    tsr = np.asarray(config.get('tsr_grid') or np.linspace(1.0, 14.0, 14), float)
    pitch = np.asarray(config.get('pitch_grid') or [-2.0, 0.0, 2.0, 4.0, 6.0, 9.0, 12.0, 16.0, 20.0, 25.0, 30.0], float)
    if len(tsr) < 2 or len(pitch) < 2 or np.any(np.diff(tsr) <= 0) or np.any(np.diff(pitch) <= 0):
        raise ControlBlockError('tsr_grid and pitch_grid must increase')
    if len(tsr) * len(pitch) > 600:
        raise ControlBlockError('At most 600 Cp(λ, β) points')
    velocity = rotors.resolve_operating(built, rotor)[0]
    cp, ct = np.zeros((len(tsr), len(pitch))), np.zeros((len(tsr), len(pitch)))
    base_pitch = float(spec['geometry'].get('pitch_deg', 0.0))
    for j, beta in enumerate(pitch):
        for i, lam in enumerate(tsr):
            if cancelled and cancelled():
                raise InterruptedError('Run cancelled')
            point = copy.deepcopy(spec)
            point['geometry']['pitch_deg'] = base_pitch + float(beta)
            point['operating'] = {'velocity_m_s': velocity, 'tip_speed_ratio': float(lam)}
            try:
                result = rotors.analyze(point)
                cp[i, j], ct[i, j] = result['coefficients']['CP'], result['coefficients']['CT']
            except ValueError:
                cp[i, j], ct[i, j] = np.nan, np.nan
    for table in (cp, ct):  # fill failed points along λ
        for j in range(len(pitch)):
            good = np.isfinite(table[:, j])
            if not good.any():
                raise ControlBlockError(f'No BEMT solution at pitch {pitch[j]:g}°')
            table[:, j] = np.interp(tsr, tsr[good], table[good, j])
    return tsr, pitch, cp, ct


def _rotor_inertia(config, args, rotor, notes):
    inertia = config.get('inertia_kg_m2')
    if inertia is None:
        blade = args.get('blade')
        if blade is None:
            raise ControlBlockError('Set inertia_kg_m2 or connect the blade structure (and hub) for the rotor inertia')
        x, mass = (np.array(c) for c in list(zip(*blade['stations']))[:2])
        hub, tip = float(rotor.hub_radius_m), float(rotor.tip_radius_m)
        r = hub + x * (tip - hub)
        inertia = int(rotor.blades) * (np.trapezoid(mass * r**2, r) + blade.get('tip_mass_kg', 0.0) * tip**2)
        inertia += (args.get('hub') or {}).get('inertia_kg_m2', 0.0)
        inertia += float(config.get('generator_inertia_kg_m2', 0.0)) * float(config.get('gearbox_ratio', 1.0)) ** 2
        notes.append(f'Rotor inertia {inertia:.4g} kg·m² from the blade structure' + (', hub' if args.get('hub') else '')
                     + ' and the generator reflected through the gearbox')
    return float(inertia)


def rotor_dynamics(node, args, cancelled=None):
    config = node.get('config', {})
    spec = rotors.merged(args['spec'])
    built, rotor, fluid = rotors.build(spec)
    if built['kind'] != 'hawt':
        raise ControlBlockError('The rotor plant models horizontal-axis turbines')
    tsr, pitch, cp, ct = _aero_tables(spec, built, rotor, config, cancelled)
    notes = []
    inertia = _rotor_inertia(config, args, rotor, notes)
    names = {k: config.get(k, default) for k, default in (('wind', 'wind_speed'), ('generator_torque', 'gen_torque'), ('pitch', 'pitch'),
                                                          ('speed', 'rotor_speed'), ('aero_torque', 'aero_torque'), ('power', 'power'),
                                                          ('thrust', 'thrust'), ('tsr', 'tsr'))}
    initial = config.get('initial_rpm')
    if initial is None:
        initial = rotors.resolve_operating(built, rotor)[1]
    element = _check({'element': 'rotor_plant', **names, 'radius_m': float(rotor.tip_radius_m), 'density_kg_m3': fluid.density_kg_m3,
                      'inertia_kg_m2': float(inertia), 'gearbox_ratio': float(config.get('gearbox_ratio', 1.0)),
                      'generator_efficiency': float(config.get('generator_efficiency', 1.0)), 'friction_nms': float(config.get('friction_nms', 0.0)),
                      'tsr_grid': tsr.tolist(), 'pitch_grid': pitch.tolist(), 'cp': cp.tolist(), 'ct': ct.tolist(),
                      'initial_speed_rad_s': float(initial) * math.pi / 30, 'substeps': int(config.get('substeps', 4))})
    notes.insert(0, f'Rigid rotor–drivetrain plant (one degree of freedom) with Cp(λ, β) and C_T(λ, β) from {len(tsr) * len(pitch)} BEMT '
                    'solutions (pitch relative to the rotor geometry); quasi-steady aerodynamics (no dynamic inflow)')
    out = _chain(args, element)
    out['values'] = {'inertia_kg_m2': float(inertia), 'cp_max': float(np.nanmax(cp))}
    out['notes'] = notes
    return out


def control_simulation(node, args, cancelled=None):
    config = node.get('config', {})
    elements = args.get('dynamics') or []
    if not elements:
        raise ControlBlockError('Connect a chain of control elements')
    duration = float(config.get('duration_s', 60.0))
    dt = float(config.get('dt_s', 0.01))
    record = config.get('record') or None
    window = float(config.get('statistics_from_s', 0.0))
    try:
        times, signals = control.simulate(elements, duration=duration, dt=dt, initial=config.get('initial') or {}, record=record,
                                          cancelled=cancelled)
    except (control.ControlError, KeyError, TypeError) as exc:
        raise ControlBlockError(str(exc)) from exc
    keep = times >= window
    if not keep.any():
        raise ControlBlockError('statistics_from_s is after the end of the simulation')
    values = {}
    for name, series in signals.items():
        part = series[keep]
        values.update({f'{name}_final': float(series[-1]), f'{name}_mean': float(part.mean()), f'{name}_min': float(part.min()),
                       f'{name}_max': float(part.max()), f'{name}_std': float(part.std())})
    fatigue_rows = []
    fatigue = config.get('fatigue') or {}
    if fatigue:
        from nova.physics import fatigue as ft
        span = float(times[keep][-1] - times[keep][0]) or dt
        frequency = float(config.get('equivalent_frequency_hz', 1.0))
        curves = config.get('sn_curves') or {}
        for name, m in fatigue.items():
            if name not in signals:
                raise ControlBlockError(f'Fatigue signal {name} is not recorded')
            try:
                m = ft.check_exponent(m, name)
                stats = ft.statistics(signals[name][keep], m=m, duration_s=span, frequency_hz=frequency)
            except ft.FatigueError as exc:
                raise ControlBlockError(str(exc)) from exc
            values[f'{name}_del'] = stats['del']
            row = {'signal': name, 'wohler_exponent': m, 'del': stats['del'], 'cycles': stats['cycles'], 'range': stats['range']}
            if name in curves:
                curve = curves[name]
                try:
                    damage = ft.miner(signals[name][keep], m, float(curve['reference_range']), float(curve['reference_cycles']))
                except (ft.FatigueError, KeyError, TypeError) as exc:
                    raise ControlBlockError(f'S–N curve of {name}: {exc}') from exc
                life = ft.lifetime_damage(damage, span, lifetime_years=float(config.get('lifetime_years', 20.0)),
                                          occurrence=float(config.get('occurrence', 1.0)), availability=float(config.get('availability', 1.0)))
                values[f'{name}_damage'] = damage
                values[f'{name}_lifetime_damage'] = life
                row.update(damage=damage, lifetime_damage=life)
            fatigue_rows.append(row)
    stride = max(1, len(times) // 2000)
    rows = [{'time_s': float(times[i]), **{k: float(v[i]) for k, v in signals.items()}} for i in range(0, len(times), stride)]
    notes = [f'{len(times) - 1} steps of {dt:g} s; elements evaluated in chain order, signals written later in the chain are read '
             f'with a one-step delay; statistics from t = {window:g} s']
    if fatigue_rows:
        notes.append(f'Fatigue: rainflow counting (ASTM E1049) on the full-resolution signals from t = {window:g} s, damage-equivalent '
                     f'loads at {float(config.get("equivalent_frequency_hz", 1.0)):g} Hz' + ('; Miner damage on the given S–N curves, scaled '
                     'to the lifetime by the share of time this case represents' if config.get('sn_curves') else '') + '; no mean-stress correction')
    return {'table': {'kind': 'time_series', 'rows': rows, 'signals': list(signals), 'fatigue': fatigue_rows}, 'values': values, 'notes': notes}


DYNAMIC_SIGNALS = (('wind', 'wind_speed'), ('generator_torque', 'gen_torque'), ('pitch', 'pitch'), ('speed', 'rotor_speed'), ('power', 'power'),
                   ('aero_power', 'aero_power'), ('thrust', 'thrust'), ('tower_top_fa', 'tower_top_fa'), ('tower_top_ss', 'tower_top_ss'),
                   ('tip_flap', 'tip_flap'), ('root_flap_moment', 'root_flap_moment'), ('tsr', 'tsr'),
                   ('tower_top_fa_velocity', 'tower_top_fa_velocity'), ('tower_top_fa_acceleration', 'tower_top_fa_acceleration'),
                   ('yaw', 'yaw_misalignment'))


def turbine_dynamics(node, args):
    """Aeroelastic turbine element: the connected rotor and structure as a time-domain plant."""
    config = node.get('config', {})
    spec = rotors.merged(args['spec'])
    config = {'tower_shadow': True, 'dynamic_stall': True, **config}
    item = {'element': 'aeroelastic_turbine', 'spec': spec, 'blade': args['blade'],
            **{k: args[k] for k in ('tower', 'nacelle', 'hub') if args.get(k) is not None},
            **{k: config[k] for k in ('rpm_ref', 'hub_height_m', 'shear_exponent', 'dynamic_inflow', 'generator_inertia_kg_m2',
                                      'gearbox_ratio', 'generator_efficiency', 'initial_rpm', 'fixed_rpm', 'max_step_s', 'tower_shadow',
                                      'tower_diameter_m', 'dynamic_stall', 'yaw_misalignment_deg') if config.get(k) is not None},
            **{k: config.get(k, default) for k, default in DYNAMIC_SIGNALS}}
    if item.get('tower') is not None and item.get('nacelle') is None:
        raise ControlBlockError('Connect the nacelle with the tower (overhang, shaft height and mass)')
    _check(item)
    effects = [label for key, label, default in (('tower_shadow', 'tower shadow (potential flow, upwind rotor)', True),
                                                 ('dynamic_stall', 'Øye dynamic stall', True)) if config.get(key, default)]
    notes = ['Aeroelastic turbine: rotor–tower modes (blade basis at the reference speed, stiffness and gyroscopic terms updated '
             'with the actual speed), rotor-speed degree of freedom, BEMT per element on the local flow (structural velocities '
             'included) with Øye dynamic inflow, shear, collective pitch, yaw misalignment with skewed-wake correction'
             + (', ' + ', '.join(effects) if effects else '') + '; Newmark integration, loads from the start of each step. '
             'No gravity or drivetrain torsion']
    if config['tower_shadow'] and item.get('tower') is not None:
        tower = item['tower']
        if item['nacelle'].get('overhang_m', 0.0) >= 0:
            notes.append('Tower shadow applies to upwind rotors (negative overhang): not active for this nacelle')
        elif config.get('tower_diameter_m') is None and (tower.get('base_diameter_m') is None or tower.get('top_diameter_m') is None):
            notes.append('Tower shadow needs the tower diameters: set tower_diameter_m for a tower given as a table of stations')
    if item.get('tower') is None:
        notes.append('No tower connected: the hub is fixed (blade dynamics and rotor speed only)')
    out = _chain(args, item)
    out['notes'] = notes
    return out


# ------------------------------------------------------------------ sensors, actuators, filters

SENSOR_KEYS = ('input', 'output', 'gain', 'bias', 'drift_per_s', 'noise_std', 'time_constant_s', 'delay_s', 'sample_rate_hz', 'resolution',
               'min', 'max', 'seed', 'failure')
ACTUATOR_KEYS = ('input', 'output', 'kind', 'time_constant_s', 'frequency_hz', 'damping', 'rate_limit', 'min', 'max', 'delay_s', 'initial')
FILTER_KEYS = ('input', 'output', 'kind', 'frequency_hz', 'damping', 'notch_damping')

# Typical measurement chains (values are starting points, to be replaced with the datasheet of the actual sensor).
SENSOR_PRESETS = {
    'rotor_speed_encoder': {'input': 'rotor_speed', 'output': 'rotor_speed_measured', 'noise_std': 0.002, 'sample_rate_hz': 100.0,
                            'resolution': 0.0005, 'time_constant_s': 0.0},
    'generator_speed': {'input': 'rotor_speed', 'output': 'generator_speed_measured', 'noise_std': 0.001, 'sample_rate_hz': 200.0},
    'pitch_encoder': {'input': 'pitch', 'output': 'pitch_measured', 'noise_std': 0.02, 'resolution': 0.01, 'sample_rate_hz': 100.0},
    'nacelle_anemometer': {'input': 'wind_speed', 'output': 'wind_measured', 'gain': 0.9, 'noise_std': 0.3, 'time_constant_s': 1.0,
                           'sample_rate_hz': 4.0},
    'tower_accelerometer': {'input': 'tower_top_fa_acceleration', 'output': 'tower_acc_measured', 'noise_std': 0.01, 'sample_rate_hz': 200.0,
                            'time_constant_s': 0.005},
    'blade_root_strain': {'input': 'root_flap_moment', 'output': 'root_moment_measured', 'gain': 1.0, 'noise_std': 1000.0,
                          'drift_per_s': 0.0, 'sample_rate_hz': 100.0},
    'power_meter': {'input': 'power', 'output': 'power_measured', 'noise_std': 500.0, 'sample_rate_hz': 50.0, 'time_constant_s': 0.02},
}


def sensor(node, args):
    config = dict(node.get('config', {}))
    preset = config.pop('preset', None)
    if preset:
        if preset not in SENSOR_PRESETS:
            raise ControlBlockError(f'Unknown sensor preset {preset!r} ({", ".join(SENSOR_PRESETS)})')
        config = {**SENSOR_PRESETS[preset], **{k: v for k, v in config.items() if v is not None}}
    element = _check({'element': 'sensor', **{k: copy.deepcopy(config[k]) for k in SENSOR_KEYS if config.get(k) is not None}})
    out = _chain(args, element)
    out['notes'] = [f'Sensor {element["input"]} → {element["output"]}' + (f' (preset {preset})' if preset else '')]
    return out


# ------------------------------------------------------------------ linear model and LQR / LQG

def turbine_linear_model(node, args, cancelled=None):
    """Linear models of the turbine about steady operating points over a list of wind speeds."""
    from nova.physics import control_design as cd
    config = node.get('config', {})
    spec = rotors.merged(args['spec'])
    built, rotor, fluid = rotors.build(spec)
    if built['kind'] != 'hawt':
        raise ControlBlockError('The linear turbine model applies to horizontal-axis turbines')
    rated_power, rated_rpm = config.get('rated_power_w'), config.get('rated_rpm')
    if not rated_power or not rated_rpm:
        raise ControlBlockError('Set rated_power_w and rated_rpm')
    winds = sorted(float(v) for v in config.get('wind_speeds') or [])
    if not 1 <= len(winds) <= 30 or winds[0] <= 0:
        raise ControlBlockError('Give 1–30 positive wind speeds')
    tsr, pitch, cp, ct = _aero_tables(spec, built, rotor, config, cancelled)
    notes = []
    inertia = _rotor_inertia(config, args, rotor, notes)
    aero = cd.AeroTable(tsr, pitch, cp, ct, float(rotor.tip_radius_m), fluid.density_kg_m3)
    N, eta = float(config.get('gearbox_ratio', 1.0)), float(config.get('generator_efficiency', 1.0))
    tower = None
    if config.get('include_tower', True) and (args.get('tower') is not None or config.get('tower_frequency_hz')):
        if config.get('tower_frequency_hz'):
            mass = config.get('tower_modal_mass_kg')
            if not mass:
                raise ControlBlockError('tower_frequency_hz needs tower_modal_mass_kg')
            w = 2 * math.pi * float(config['tower_frequency_hz'])
            zeta = float(config.get('tower_damping_pct') or 1.0) / 100
            tower = {'mass_kg': float(mass), 'stiffness_n_m': float(mass) * w**2, 'damping_ns_m': 2 * zeta * float(mass) * w,
                     'frequency_hz': float(config['tower_frequency_hz'])}
        else:
            blade = args.get('blade')
            rotor_mass = 0.0
            if blade is not None:
                x, mass = (np.array(c) for c in list(zip(*blade['stations']))[:2])
                rotor_mass = int(rotor.blades) * (np.trapezoid(mass, x) * float(rotor.tip_radius_m - rotor.hub_radius_m) + blade.get('tip_mass_kg', 0.0))
            rotor_mass += (args.get('hub') or {}).get('mass_kg', 0.0) or 0.0
            try:
                tower = cd.tower_mode(args['tower'], args.get('nacelle'), rotor_mass, config.get('tower_damping_pct'))
            except (ValueError, KeyError) as exc:
                raise ControlBlockError(f'Tower mode: {exc}') from exc
            notes.append(f'First fore-aft tower mode {tower["frequency_hz"]:.3f} Hz, equivalent tower-top mass {tower["mass_kg"]:.4g} kg '
                         f'(nacelle and {rotor_mass:.4g} kg of rotor on top)')
    controls = tuple(config.get('controls') or ('pitch', 'torque'))
    points, rows = [], []
    for V in winds:
        try:
            op = cd.operating_point(aero, V, rated_power_w=float(rated_power), rated_speed_rad_s=float(rated_rpm) * math.pi / 30,
                                    gearbox_ratio=N, efficiency=eta, fine_pitch_deg=float(config.get('fine_pitch_deg', 0.0)),
                                    min_speed_rad_s=float(config.get('min_rpm', 0.0)) * math.pi / 30)
            model = cd.linear_model(aero, op, inertia_kg_m2=inertia, gearbox_ratio=N, efficiency=eta, tower=tower,
                                    pitch_actuator=config.get('pitch_actuator'), torque_actuator=config.get('torque_actuator'),
                                    controls=controls, torque_law=config.get('torque_law'))
        except cd.DesignError as exc:
            raise ControlBlockError(f'{V:g} m/s: {exc}') from exc
        region = config.get('region', 'all')
        if region == 'above_rated' and op['region'] != '3' or region == 'below_rated' and op['region'] == '3':
            continue
        poles = np.linalg.eigvals(model['A'])
        d = model['derivatives']
        rows.append({'wind_speed_m_s': V, 'region': op['region'], 'rotor_rpm': op['rotor_speed'] * 30 / math.pi, 'pitch_deg': op['pitch'],
                     'generator_torque_nm': op['gen_torque'], 'power_w': op['power'], 'thrust_n': op['thrust'],
                     'dQ_dpitch_nm_deg': d['dQ_dbeta'], 'dQ_domega_nms': d['dQ_domega'], 'dQ_dV_ns': d['dQ_dV'],
                     'dT_dpitch_n_deg': d['dT_dbeta'], 'dT_dV_ns_m': d['dT_dV'],
                     'least_damped_pole_real': float(max(poles.real))})
        points.append({'value': V, **{k: np.asarray(v).tolist() for k, v in model.items() if k in ('A', 'B', 'Bw', 'C', 'D', 'Dw', 'x0', 'u0', 'y0')},
                       'operating_point': {k: v for k, v in op.items()}})
    if not points:
        raise ControlBlockError('No operating point in the selected region')
    notes.insert(0, f'{len(points)} linear models (states {", ".join(model["states"])}; inputs {", ".join(model["inputs"])}; disturbance: '
                    'wind speed) from a bicubic fit of the BEMT Cp(λ, β), C_T(λ, β); rigid drivetrain, quasi-steady aerodynamics')
    linear = {'kind': 'linear_model', 'states': model['states'], 'inputs': model['inputs'], 'outputs': model['outputs'],
              'schedule': 'wind_speed', 'points': points, 'tower': tower}
    above = [r for r in rows if r['region'] == '3']
    values = {'rotor_inertia_kg_m2': inertia, 'linear_points': len(points)}
    if above:
        values['rated_wind_speed_m_s'] = min(r['wind_speed_m_s'] for r in above)
    return {'model': linear, 'table': {'kind': 'operating_points', 'rows': rows}, 'values': values, 'notes': notes}


def _point_model(point):
    return {k: np.atleast_2d(np.asarray(point[k], float)) if k not in ('x0', 'u0', 'y0') else np.asarray(point[k], float)
            for k in ('A', 'B', 'Bw', 'C', 'D', 'Dw', 'x0', 'u0', 'y0')}


def lqr_controller(node, args):
    """LQR state feedback (optionally with integral action and a Kalman observer: LQG), one design per linear-model point,
    gain-scheduled on the wind-speed signal when there are several points."""
    from nova.physics import control_design as cd

    from .catalog import BLOCKS
    own = node.get('config', {})
    config = {**BLOCKS['lqr_controller']['defaults'], **own}
    linear = args.get('model')
    if linear is None:
        A = config.get('A')
        if not A:
            raise ControlBlockError('Connect a linear model or set A, B, C, D, states, inputs and outputs')
        n = len(A)
        linear = {'states': config.get('states') or [f'x{i + 1}' for i in range(n)], 'inputs': config.get('inputs') or ['u'],
                  'outputs': config.get('outputs') or [f'y{i + 1}' for i in range(len(config.get('C') or []))],
                  'points': [{'value': 0.0, 'A': A, 'B': config.get('B'), 'C': config.get('C'), 'D': config.get('D'),
                              'Bw': config.get('Bw') or [[0.0]] * n, 'Dw': [[0.0]] * len(config.get('C') or []),
                              'x0': config.get('x0') or [0.0] * n, 'u0': config.get('u0') or [0.0] * len(config.get('inputs') or ['u']),
                              'y0': config.get('y0') or [0.0] * len(config.get('C') or [])}]}
    states, inputs, outputs = linear['states'], linear['inputs'], linear['outputs']
    mode = own.get('tuning_mode') or ('weights' if any(k in own for k in WEIGHT_KEYS) else 'goal')
    if mode not in ('goal', 'weights'):
        raise ControlBlockError('tuning_mode must be goal or weights')
    if mode == 'goal':
        config.update(_goal_weights(config.get('goal') or {}, linear, states, inputs))
    feedback = config.get('feedback', 'full_state')
    if feedback not in ('full_state', 'kalman'):
        raise ControlBlockError('feedback must be full_state or kalman')
    state_signals = {**cd.STATE_SIGNALS, **(config.get('state_signals') or {})}
    output_signals = {o: o for o in outputs}
    output_signals.update(config.get('measurement_signals') or {})
    command_signals = {'pitch_command': 'pitch', 'torque_command': 'gen_torque', **(config.get('command_signals') or {})}
    limits = config.get('limits') or {}
    integral = list(config.get('integral_outputs') or [])
    measured = list(config.get('measured_outputs') or [])
    estimates = config.get('estimate_signals') or {}
    points, rows, notes = [], [], []
    worst = math.inf
    for point in linear['points']:
        model = {**_point_model(point), 'states': states, 'inputs': inputs, 'outputs': outputs}
        try:
            design = cd.lqr(model, state_weights=config.get('state_weights'), input_weights=config.get('input_weights'),
                            integral_outputs=integral, integral_weights=config.get('integral_weights'),
                            input_rate_weights=config.get('input_rate_weights'))
            observer = cd.kalman(model, measured=measured, measurement_noise=config.get('measurement_noise'),
                                 wind_intensity=float(config.get('wind_intensity', 1.0)), state_noise=config.get('state_noise'),
                                 estimate_wind=bool(config.get('estimate_wind', False))) if feedback == 'kalman' else None
        except cd.DesignError as exc:
            raise ControlBlockError(f'Design point {point["value"]:g}: {exc}') from exc
        K = design['K']
        entry = {'value': float(point['value']), 'u0': model['u0'].tolist(),
                 'r': [float(model['y0'][outputs.index(o)]) for o in integral]}
        if design['Ki'] is not None:
            entry['Ki'] = design['Ki'].tolist()
        if design['Ku'] is not None:
            entry['Ku'] = design['Ku'].tolist()
        if observer:
            extra = len(observer['states']) - len(states)
            entry['K'] = np.hstack([K, np.zeros((K.shape[0], extra))]).tolist()
            entry.update({k: observer[k].tolist() for k in ('A', 'B', 'C', 'D', 'L')})
            entry['y0'] = [float(model['y0'][outputs.index(o)]) for o in measured]
            xo = model['x0'].tolist() + ([float(point['operating_point']['wind_speed'])] if extra else [])
            entry['xo'] = xo
        else:
            entry['K'] = K.tolist()
            entry['x0'] = model['x0'].tolist()
        points.append(entry)
        for p in cd.poles_table(np.linalg.eigvals(np.asarray(model['A'], float))):
            rows.append({'design_point': float(point['value']), 'loop': 'open', **p})
        for p in cd.poles_table(design['poles']):
            rows.append({'design_point': float(point['value']), 'loop': 'controller', **p})
            worst = min(worst, p['damping_ratio'])
        if observer:
            for p in cd.poles_table(observer['poles']):
                rows.append({'design_point': float(point['value']), 'loop': 'observer', **p})
        gains = {f'K_{u}_{s}': float(K[i, j]) for i, u in enumerate(inputs) for j, s in enumerate(states)}
        if design['Ki'] is not None:
            gains.update({f'Ki_{u}_{o}': float(design['Ki'][i, j]) for i, u in enumerate(inputs) for j, o in enumerate(integral)})
        rows.append({'design_point': float(point['value']), 'loop': 'gains', **gains})
    element = {'element': 'state_feedback', 'full_state': feedback == 'full_state',
               'inputs': [{'signal': command_signals.get(u, u), 'min': (limits.get(u) or [None, None])[0], 'max': (limits.get(u) or [None, None])[1],
                           'rate': (config.get('rate_limits') or {}).get(u)} for u in inputs],
               'measurements': [state_signals.get(s, s) for s in states] if feedback == 'full_state' else [output_signals[o] for o in measured],
               'integral_signals': [output_signals.get(o, o) for o in integral],
               'schedule_signal': config.get('schedule_signal', 'wind_speed') if len(points) > 1 else None, 'points': points}
    if estimates and feedback == 'kalman':
        observer_states = states + (['wind_speed'] if config.get('estimate_wind') else [])
        unknown = set(estimates) - set(observer_states)
        if unknown:
            raise ControlBlockError(f'estimate_signals: unknown states {", ".join(sorted(unknown))}')
        element['estimates'] = [{'index': observer_states.index(s), 'signal': sig} for s, sig in estimates.items()]
    _check(element)
    notes.append(f'{"LQG (LQR + steady-state Kalman observer)" if feedback == "kalman" else "LQR full-state feedback"} on states '
                 f'{", ".join(states)}' + (f' with integral action on {", ".join(integral)}' if integral else '')
                 + ('; input rates weighted (the controller integrates the command rate)' if config.get('input_rate_weights') else '')
                 + (f'; {len(points)} design points scheduled on {element["schedule_signal"]}' if len(points) > 1 else ''))
    if feedback == 'kalman' and config.get('estimate_wind'):
        notes.append('The observer estimates the wind speed as a random-walk state (wind-speed estimator)')
    upstream = list(args.get('dynamics') or [])
    commands = {i['signal'] for i in element['inputs']}
    replaced = [e for e in upstream if e.get('element') not in PLANTS and _writes(e) & commands] if config.get('replace_upstream', True) else []
    out = _chain({'dynamics': [e for e in upstream if e not in replaced]}, element)
    if replaced:
        notes.append(f'Replaces {len(replaced)} upstream controller element{"s" if len(replaced) > 1 else ""} commanding '
                     f'{", ".join(sorted(commands))} (kept as the baseline of the gust preview)')
    out['table'] = {'kind': 'lqr_design', 'rows': rows, 'tuning_mode': mode,
                    'weights': {k: config.get(k) for k in WEIGHT_KEYS},
                    'operating_points': [p.get('operating_point') for p in linear['points'] if p.get('operating_point')]}
    out['values'] = {'closed_loop_min_damping': float(worst), 'design_points': len(points)}
    if mode == 'goal':
        notes.append(f'Weights from the design goal (tuning {float((config.get("goal") or {}).get("tuning", 0.5)):g} between smooth and tight): '
                     'Bryson maxima of the speed error, its integral, the pitch excursion and the torque deviation')
    preview = config.get('preview') or {}
    if preview.get('enabled', True) and linear['points'][0].get('operating_point'):
        try:
            result = _gust_preview(args.get('dynamics') or [], element, linear, preview, command_signals, estimates)
        except (control.ControlError, KeyError, TypeError, ValueError) as exc:
            result = None
            notes.append(f'Gust preview not run: {exc}')
        if isinstance(result, str):
            notes.append(result)
        elif result:
            out['table']['preview'] = result
            out['values'].update({f'preview_{k}': v for k, v in result['metrics'].items()})
            if result.get('baseline'):
                out['values'].update({f'baseline_{k}': v for k, v in result['baseline']['metrics'].items()})
            notes.append(f'Gust preview: IEC EOG at {result["wind_speed_m_s"]:g} m/s on the connected plant ({result["plant"]})'
                         + ('; baseline = the controllers of the chain that the LQR replaces' if result.get('baseline') else ''))
    out['notes'] = notes
    return out


WEIGHT_KEYS = ('state_weights', 'input_weights', 'integral_weights', 'input_rate_weights')
TOWER_DAMPING = {'off': None, 'low': 0.2, 'medium': 0.08, 'high': 0.03}


def _goal_weights(goal, linear, states, inputs):
    """Bryson weights from what a designer knows: allowed speed error, pitch excursion and torque deviation, scaled by one
    tuning knob (0 smooth … 1 tight: the state maxima shrink tenfold from 0.5 to 1 and grow tenfold from 0.5 to 0)."""
    tuning = min(max(float(goal.get('tuning', 0.5)), 0.0), 1.0)
    factor = 10 ** (1 - 2 * tuning)
    speed = float(goal.get('speed_error_rpm', 0.5)) * math.pi / 30 * factor
    if speed <= 0:
        raise ControlBlockError('goal.speed_error_rpm must be positive')
    out = {'state_weights': {'rotor_speed': {'max': speed}}, 'integral_weights': {'rotor_speed': {'max': 0.4 * speed}}, 'input_weights': {},
           'input_rate_weights': None}
    tower = TOWER_DAMPING.get(goal.get('tower_damping', 'medium'))
    if tower and 'tower_fa_velocity' in states:
        out['state_weights']['tower_fa_velocity'] = {'max': tower * factor}
    if 'pitch_command' in inputs:
        out['input_weights']['pitch_command'] = {'max': float(goal.get('pitch_excursion_deg', 2.0))}
    if 'torque_command' in inputs:
        index = inputs.index('torque_command')
        rated = max(abs(float(p['u0'][index])) for p in linear['points']) or 1.0
        out['input_weights']['torque_command'] = {'max': float(goal.get('torque_deviation_pct', 10.0)) / 100 * rated}
    if goal.get('pitch_rate_deg_s') and 'pitch_command' in inputs:
        out['input_rate_weights'] = {'pitch_command': {'max': float(goal['pitch_rate_deg_s'])}}
        out['rate_limits'] = {'pitch_command': float(goal['pitch_rate_deg_s'])}
    return out


def _decimate(t, signals, points=600):
    step = max(1, len(t) // points)
    return [float(v) for v in t[::step]], {k: [float(v) for v in x[::step]] for k, x in signals.items()}


def _gust_preview(chain, controller, linear, preview, command_signals, estimates):
    """Response of the chain's plant to an IEC extreme operating gust with the controller in place of the chain's own
    controllers, and with those controllers (baseline) when there are any."""
    from nova.physics import wind_field
    plants = [e for e in chain if e.get('element') in PLANTS]
    if not plants:
        return None
    plant = plants[-1]
    names = {k: plant.get(k, default) for k, default in (('wind', 'wind_speed'), ('pitch', 'pitch'), ('generator_torque', 'gen_torque'),
                                                          ('speed', 'rotor_speed'))}
    commands = {s['signal'] for s in controller['inputs']}
    if not commands <= {names['pitch'], names['generator_torque']}:
        return ('Gust preview not run: the controller commands go through blocks after it (actuators); connect the preview by '
                'naming the commands after the plant inputs')
    ops = [p['operating_point'] for p in linear['points']]
    V = preview.get('wind_speed_m_s')
    if V is None:
        above = [op for op in ops if op['pitch'] > 1.0]
        op = above[0] if above else ops[-1]
    else:
        op = min(ops, key=lambda o: abs(o['wind_speed'] - float(V)))
    V = float(op['wind_speed'] if preview.get('wind_speed_m_s') is None else preview['wind_speed_m_s'])
    _, rotor, _ = rotors.build(rotors.merged(plant['spec'])) if plant.get('spec') else (None, None, None)
    diameter = 2 * float(rotor.tip_radius_m) if rotor is not None else 2 * float(preview.get('rotor_radius_m', 20.0))
    hub = float(plant.get('hub_height_m') or (plant.get('tower') or {}).get('height_m') or diameter)
    duration, dt, start = float(preview.get('duration_s', 30.0)), float(preview.get('dt_s', 0.02)), float(preview.get('gust_start_s', 5.0))
    times = np.arange(0.0, duration + dt, max(dt, 0.05))
    gust = [V + wind_field.eog(float(t), V, start_s=start, rotor_diameter_m=diameter, hub_height_m=hub) for t in times]
    wind = {'element': 'source', 'output': names['wind'], 'kind': 'table', 'times': times.tolist(), 'values': gust}
    replaced = [e for e in chain if e.get('element') not in PLANTS and _writes(e) & commands]
    def keep(e):
        return e.get('element') not in ('wind_field', 'lidar') and not (e.get('element') == 'source' and e.get('output') == names['wind'])

    def run(elements):
        elements = copy.deepcopy(elements)
        for e in elements:
            if e.get('element') == 'aeroelastic_turbine':
                e['initial_rpm'] = op['rotor_speed'] * 30 / math.pi
                e.pop('fixed_rpm', None)
            elif e.get('element') == 'rotor_plant':
                e['initial_speed_rad_s'] = op['rotor_speed']
        initial = {names['pitch']: op['pitch'], names['generator_torque']: op['gen_torque'], **{sig: V for sig in estimates.values()}}
        t, signals = control.simulate([wind] + elements, duration=duration, dt=dt, initial=initial)
        speed = np.asarray(signals[names['speed']])
        pitch = np.asarray(signals.get(names['pitch'], np.zeros_like(speed)))
        metrics = {'speed_error_pct': float(np.max(np.abs(speed - op['rotor_speed'])) / op['rotor_speed'] * 100),
                   'peak_pitch_rate_deg_s': float(np.max(np.abs(np.diff(pitch))) / dt) if len(pitch) > 1 else 0.0}
        if 'tower_top_fa' in signals:
            metrics['tower_top_fa_max_m'] = float(np.max(np.abs(signals['tower_top_fa'])))
        shown = {k: signals[n] for k, n in (('wind', names['wind']), ('rotor_speed', names['speed']), ('pitch', names['pitch']),
                                            ('gen_torque', names['generator_torque']), ('tower_top_fa', 'tower_top_fa')) if n in signals}
        tt, shown = _decimate(t, shown)
        return {'time': tt, 'signals': shown, 'metrics': metrics}

    result = run([e for e in chain if keep(e) and e not in replaced] + [controller])
    baseline = run([e for e in chain if keep(e)]) if replaced else None
    return {'wind_speed_m_s': V, 'operating_point': op, 'plant': 'aeroelastic' if plant['element'] == 'aeroelastic_turbine' else 'rigid rotor',
            **result, 'baseline': baseline}


# ------------------------------------------------------------------ atmospheric inflow

FIELD_KEYS = ('hub_speed_m_s', 'profile', 'alpha', 'z0_m', 'stability', 'veer_deg_per_m', 'turbulence', 'turbulence_class',
              'turbulence_intensity', 'average_speed_m_s', 'grid_points', 'duration_s', 'dt_s', 'seed', 'components')


def abl_wind(node, args):
    """Atmospheric boundary-layer inflow as a control element (hub-height and rotor-averaged speed signals, and the 3-D
    field sampled by the aeroelastic turbine and the LiDAR)."""
    from nova.physics import wind_field

    from .catalog import BLOCKS
    config = {**BLOCKS['abl_wind']['defaults'], **node.get('config', {})}
    radius = None
    if args.get('spec') is not None:
        _, rotor, _ = rotors.build(rotors.merged(args['spec']))
        radius = float(rotor.tip_radius_m)
    hub_height = config.get('hub_height_m')
    if hub_height is None:
        tower, nacelle = args.get('tower'), args.get('nacelle')
        if tower is None:
            raise ControlBlockError('Set hub_height_m or connect the tower (and nacelle)')
        hub_height = tower['height_m'] + tower.get('base_height_m', 0.0) + ((nacelle or {}).get('tower_top_to_shaft_m', 0.0) or 0.0)
    width = config.get('width_m') or (2.2 * radius if radius else None)
    if not width:
        raise ControlBlockError('Set width_m or connect the rotor (the grid spans 2.2 rotor radii)')
    field = {k: config[k] for k in FIELD_KEYS if config.get(k) is not None}
    field.update({'hub_height_m': float(hub_height), 'width_m': float(width)})
    if config.get('gust'):
        gust = dict(config['gust'])
        if gust.get('rotor_diameter_m') is None:
            if not radius:
                raise ControlBlockError('The EOG gust needs the rotor (or gust.rotor_diameter_m)')
            gust['rotor_diameter_m'] = 2 * radius
        field['gust'] = gust
    try:
        generated = wind_field.field(field)
    except wind_field.WindFieldError as exc:
        raise ControlBlockError(str(exc)) from exc
    stats = wind_field.statistics(generated)
    heights = np.linspace(max(hub_height - width / 2, 1.0), hub_height + width / 2, 11)
    rows = []
    for z in heights:
        u, v = generated.mean(float(z))
        rows.append({'height_m': float(z), 'mean_speed_m_s': u, 'lateral_m_s': v, 'direction_deg': math.degrees(math.atan2(v, u))})
    element = {'element': 'wind_field', 'field': field, 'output': config.get('output', 'wind_speed'),
               'rotor_average_output': config.get('rotor_average_output'), 'rotor_radius_m': radius}
    _check(element)
    stability = config.get('stability')
    notes = [f'{generated.config["profile"]} mean profile, stability {stability} (Obukhov length {generated.L:g} m), '
             f'veer {config.get("veer_deg_per_m") or 0:g}°/m; ' +
             ('no turbulence' if generated.box is None else
              f'{generated.config["components"]}-component Kaimal turbulence (Veers method, IEC coherence) on a '
              f'{len(generated.y)}×{len(generated.z)} grid of {width:.3g} m, {generated.period:g} s periodic, σ₁ = {generated.sigma:.3g} m/s'),
             'The aeroelastic turbine samples the field at every blade element; the rotor plant reads the signals']
    if field.get('gust'):
        notes.append(f'IEC extreme operating gust from t = {field["gust"].get("start_s", 0.0):g} s')
    out = _chain(args, element)
    out['table'] = {'kind': 'wind_profile', 'rows': rows}
    out['values'] = {**stats, 'hub_height_m': float(hub_height), 'grid_width_m': float(width)}
    out['notes'] = notes
    return out


LIDAR_KEYS = ('output', 'distance_m', 'cone_half_angle_deg', 'range_gate_m', 'beams')


# ------------------------------------------------------------------ design load cases

def _weibull_probability(edges, mean_speed=None, k=2.0, scale=None):
    """Probability of each wind-speed bin [a, b) for a Weibull distribution (scale from the mean speed when not given)."""
    if scale is None:
        if not mean_speed:
            raise ControlBlockError('Give the Weibull mean speed or scale')
        scale = float(mean_speed) / math.gamma(1 + 1 / k)
    cdf = [1 - math.exp(-(max(v, 0.0) / scale) ** k) for v in edges]
    return [b - a for a, b in zip(cdf, cdf[1:])]


def load_cases(node, args, cancelled=None):
    """IEC-style design load cases: the connected control chain (with an ABL wind field) is simulated for every wind speed
    and turbulence seed of each case; fatigue cases give Weibull-weighted lifetime damage-equivalent loads, ultimate cases
    the factored extremes, and the power gives the energy yield of the dynamic simulations."""
    from nova.physics import extremes as ex
    from nova.physics import fatigue as ft

    from .catalog import BLOCKS
    config = {**BLOCKS['load_cases']['defaults'], **node.get('config', {})}
    elements = list(args.get('dynamics') or [])
    field_index = next((i for i, e in enumerate(elements) if e.get('element') == 'wind_field'), None)
    if field_index is None:
        raise ControlBlockError('Connect a control chain that contains an ABL wind field block')
    cases = config.get('cases') or []
    if not cases:
        raise ControlBlockError('Give at least one load case')
    dt, duration = float(config['dt_s']), float(config['duration_s'])
    transient = float(config['transient_s'])
    if transient >= duration:
        raise ControlBlockError('transient_s must be shorter than duration_s')
    fatigue_signals = {k: ft.check_exponent(v, k) for k, v in (config.get('fatigue') or {}).items()}
    extreme_signals = list(config.get('extremes') or [])
    power_signal = config.get('power_signal') or 'power'
    weibull = config.get('weibull') or {}
    total = sum(len(c.get('wind_speeds') or []) * int(c.get('seeds', 1)) for c in cases)
    if total > int(config['max_simulations']):
        raise ControlBlockError(f'{total} simulations exceed max_simulations ({config["max_simulations"]})')
    rows, life_terms, extremes, energy, extrapolated = [], {k: 0.0 for k in fatigue_signals}, {}, 0.0, {}
    histories, sources, weak = [], {}, []
    hours = 365.25 * 24
    done = 0
    for case in cases:
        name = str(case.get('name', 'DLC'))
        kind = case.get('kind', 'fatigue')
        if kind not in ('fatigue', 'ultimate', 'extrapolation'):
            raise ControlBlockError(f'{name}: kind must be fatigue, ultimate or extrapolation')
        speeds = sorted(float(v) for v in case.get('wind_speeds') or [])
        if not speeds:
            raise ControlBlockError(f'{name}: give the wind speeds')
        operation = case.get('operation', 'parked' if case.get('parked') else 'power_production')
        if operation not in OPERATIONS:
            raise ControlBlockError(f'{name}: operation must be one of {", ".join(OPERATIONS)}')
        seeds = int(case.get('seeds', 1))
        gamma = float(case.get('safety_factor', {'ultimate': 1.35, 'extrapolation': 1.25}.get(kind, 1.0)))
        width = float(case.get('bin_width_m_s', speeds[1] - speeds[0] if len(speeds) > 1 else 2.0))
        probabilities = _weibull_probability([v - width / 2 for v in speeds] + [speeds[-1] + width / 2], weibull.get('mean_speed_m_s'),
                                             float(weibull.get('shape', 2.0)), weibull.get('scale_m_s')) if kind != 'ultimate' else [0.0] * len(speeds)
        extrapolating = {signal: {V: [] for V in speeds} for signal in extreme_signals} if kind == 'extrapolation' else None
        for V, probability in zip(speeds, probabilities):
            for seed in range(seeds):
                if cancelled and cancelled():
                    raise InterruptedError('Run cancelled')
                chain = copy.deepcopy(elements)
                field = chain[field_index]['field']
                field.update({'hub_speed_m_s': V, 'seed': int(case.get('seed_offset', 0)) + seed + 1,
                              'turbulence': case.get('turbulence', field.get('turbulence', 'NTM')), 'duration_s': max(field.get('duration_s', 600.0), duration)})
                if case.get('turbulence_class'):
                    field['turbulence_class'] = case['turbulence_class']
                if operation != 'power_production':
                    chain = _standstill(chain, operation, float(case.get('pitch_deg', 90.0)))
                for element in chain:
                    if element.get('element') == 'aeroelastic_turbine' and case.get('yaw_misalignment_deg') is not None:
                        element['yaw_misalignment_deg'] = float(case['yaw_misalignment_deg'])
                    if operation != 'power_production':
                        continue
                    if config.get('initial_rpm_schedule') and element.get('element') in ('aeroelastic_turbine', 'rotor_plant'):
                        xs, ys = zip(*config['initial_rpm_schedule'])
                        rpm = float(np.interp(V, xs, ys))
                        element['initial_rpm' if element['element'] == 'aeroelastic_turbine' else 'initial_speed_rad_s'] = \
                            rpm if element['element'] == 'aeroelastic_turbine' else rpm * math.pi / 30
                initial = dict(config.get('initial') or {})
                for signal, table in (config.get('initial_schedule') or {}).items():
                    xs, ys = zip(*table)
                    initial[signal] = float(np.interp(V, xs, ys))
                if operation != 'power_production':
                    initial.update(case.get('parked_initial') or {})
                try:
                    times, signals = control.simulate(chain, duration=duration, dt=dt, initial=initial, cancelled=cancelled)
                except (control.ControlError, KeyError, TypeError) as exc:
                    raise ControlBlockError(f'{name} at {V:g} m/s, seed {seed + 1}: {exc}') from exc
                keep = times >= transient
                span = float(times[keep][-1] - times[keep][0])
                row = {'case': name, 'kind': kind, 'wind_speed_m_s': V, 'seed': seed + 1, 'probability': probability / seeds}
                for signal, m in fatigue_signals.items():
                    if signal not in signals:
                        raise ControlBlockError(f'Fatigue signal {signal} is not produced by the chain')
                    d = ft.equivalent_load(signals[signal][keep], m, span, float(config['equivalent_frequency_hz']))
                    row[f'{signal}_del'] = d
                    if kind == 'fatigue':
                        life_terms[signal] += probability / seeds * d**m
                for signal in extreme_signals:
                    if signal not in signals:
                        raise ControlBlockError(f'Extreme signal {signal} is not produced by the chain')
                    part = signals[signal][keep]
                    row[f'{signal}_max'], row[f'{signal}_min'] = float(part.max()), float(part.min())
                    if extrapolating is not None:
                        extrapolating[signal][V].append(part)
                        continue
                    low, high = extremes.get(signal, (math.inf, -math.inf))
                    if gamma * float(part.max()) > high:
                        sources[signal] = f'{name} at {V:g} m/s, seed {seed + 1}: maximum × {gamma:g}'
                    extremes[signal] = (min(low, gamma * float(part.min())), max(high, gamma * float(part.max())))
                if kind == 'fatigue' and power_signal in signals and operation == 'power_production':
                    mean_power = float(signals[power_signal][keep].mean())
                    row['power_mean_w'] = mean_power
                    energy += probability / seeds * mean_power * hours
                rows.append(row)
                if config.get('store_histories', True):
                    shown = [k for k in dict.fromkeys(['wind_speed', 'rotor_speed', 'pitch', 'power', *extreme_signals, *fatigue_signals])
                             if k in signals]
                    histories.append({'case': name, 'kind': kind, 'wind_speed_m_s': V, 'seed': seed + 1,
                                      **_envelope(times[keep], {k: signals[k][keep] for k in shown}, int(config.get('history_points', 800)))})
                done += 1
                _progress_note(f'{done}/{total} simulations')
        if extrapolating is not None:
            years = float(config['return_period_years'])
            for signal, by_speed in extrapolating.items():
                try:
                    models = [ex.fit(by_speed[V]) for V in speeds]
                    level = ex.return_level(models, probabilities, span, years)
                except ex.ExtremesError as exc:
                    raise ControlBlockError(f'{name}, {signal}: {exc}') from exc
                extrapolated[f'{signal}_extrapolated_{years:g}y'] = level
                # IEC 61400-1 asks for at least one hour of simulation per wind-speed bin (e.g. six 10-min seeds); a tail
                # fitted on few peaks extrapolates far beyond the data
                hours = min(len(by_speed[V]) for V in speeds) * span / 3600
                tail = min(int(round(m['tail_share'] * len(m['peaks']))) for m in models)
                observed = max(m['max'] for m in models)
                reliable = hours >= 1.0 and tail >= EXTRAPOLATION_MIN_TAIL
                extrapolated[f'{signal}_extrapolation_reliable'] = 1.0 if reliable else 0.0
                if not reliable:
                    weak.append(f'{signal}: {hours * 60:.3g} min per wind speed, {tail} tail peaks, return level {level / observed:.3g} × the '
                                'largest simulated value')
                low, high = extremes.get(signal, (math.inf, -math.inf))
                if gamma * level > high:
                    sources[signal] = f'{name}: {years:g}-year return level × {gamma:g}'
                extremes[signal] = (low, max(high, gamma * level))
                for V, model in zip(speeds, models):
                    for row in rows:
                        if row['case'] == name and row['wind_speed_m_s'] == V:
                            row[f'{signal}_peak_threshold'], row[f'{signal}_peak_shape'] = model['threshold'], model['shape']
    values = {'simulations': float(done)}
    for signal, m in fatigue_signals.items():
        values[f'{signal}_lifetime_del'] = float(life_terms[signal] ** (1 / m)) if life_terms[signal] > 0 else 0.0
    for signal, (low, high) in extremes.items():
        values[f'{signal}_design_max'] = high
        if math.isfinite(low):
            values[f'{signal}_design_min'] = low
    values.update(extrapolated)
    if energy:
        values['aep_dynamic_kwh'] = energy / 1000.0
    notes = [f'{done} time-domain simulations of {duration:g} s (first {transient:g} s discarded); lifetime damage-equivalent loads '
             '(DEL_life^m = Σ p_i DEL_i^m) weighted by the Weibull probability of each wind-speed bin over the fatigue cases; '
             'design extremes = safety factor × the extreme of every ultimate case, and of the return level of every extrapolation '
             'case (peaks between mean up-crossings, Weibull tail fitted over μ + 1.4σ, Weibull-weighted long-term distribution, '
             'maxima only); dynamic AEP '
             'from the mean power of the power-production fatigue cases (availability 100 %)']
    if weak:
        notes.insert(0, 'Extrapolation on too little data (IEC 61400-1 asks for at least one hour per wind speed and a well-populated '
                        'tail): ' + '; '.join(weak) + '. Treat these return levels as indicative and lengthen the simulations or add seeds')
    standing = sorted({str(c.get('name', 'DLC')) for c in cases if c.get('operation', 'parked' if c.get('parked') else 'power_production') != 'power_production'})
    if standing:
        notes.append(f'Parked / idling cases ({", ".join(standing)}): pitch and generator-torque commands replaced by constants '
                     '(blades at pitch_deg, default 90°, no torque); the rotor is held (parked) or free (idling); the BEMT induction '
                     'fades out below a tip-speed ratio of 1.5')
    table = {'kind': 'load_cases', 'rows': rows, 'histories': histories, 'design_sources': sources, 'fatigue': fatigue_signals, 'extremes': extreme_signals,
             'weibull': weibull, 'duration_s': duration, 'transient_s': transient}
    return {'table': table, 'values': values, 'notes': notes}


def _envelope(t, signals, points):
    """Time series reduced to at most `points` samples, keeping the minimum and the maximum of every signal in every bucket
    so the plotted peaks stay those of the simulation."""
    n = len(t)
    if n <= points:
        return {'time': [float(v) for v in t], 'signals': {k: [float(v) for v in x] for k, x in signals.items()}}
    buckets = np.array_split(np.arange(n), max(points // (2 * len(signals) + 1), 1))
    index = []
    for b in buckets:
        chosen = {int(b[0])}
        for x in signals.values():
            part = np.asarray(x)[b]
            chosen.update((int(b[np.argmin(part)]), int(b[np.argmax(part)])))
        index.extend(sorted(chosen))
    index = np.array(sorted(set(index)))
    return {'time': [float(v) for v in np.asarray(t)[index]], 'signals': {k: [float(v) for v in np.asarray(x)[index]] for k, x in signals.items()}}


OPERATIONS = ('power_production', 'parked', 'idling')
EXTRAPOLATION_MIN_TAIL = 20  # peaks above the fitting threshold, at the worst-sampled wind speed
PLANTS = ('aeroelastic_turbine', 'rotor_plant')


def _writes(element):
    """Signal names an element writes."""
    out = {element.get('output')} | set(element.get('outputs') or [])
    out |= {i.get('signal') for i in element.get('inputs') or [] if isinstance(i, dict)}
    if element.get('element') == 'fmu':
        out |= set((element.get('outputs') or {}).keys())
    return out - {None}


def _standstill(chain, operation, pitch_deg):
    """Parked (rotor held) or idling (rotor free, no generator torque) chain: the elements that command pitch or generator
    torque are replaced by constant sources (blades at pitch_deg, torque 0)."""
    plants = [e for e in chain if e.get('element') in PLANTS]
    if not plants:
        raise ControlBlockError('Parked and idling cases need a turbine plant in the chain')
    pitch = {e.get('pitch', 'pitch') for e in plants}
    torque = {e.get('generator_torque', 'gen_torque') for e in plants}
    kept = [e for e in chain if e.get('element') in PLANTS or e.get('element') == 'wind_field' or not _writes(e) & (pitch | torque)]
    for e in kept:
        if e.get('element') == 'aeroelastic_turbine':
            e['fixed_rpm'] = 0.0 if operation == 'parked' else None
            e['initial_rpm'] = 0.0
        elif e.get('element') == 'rotor_plant':
            e['initial_speed_rad_s'] = 0.0
    sources = [{'element': 'source', 'output': name, 'kind': 'constant', 'value': pitch_deg} for name in sorted(pitch)]
    sources += [{'element': 'source', 'output': name, 'kind': 'constant', 'value': 0.0} for name in sorted(torque)]
    return sources + kept


def _progress_note(text):
    try:
        from .engine import _PROGRESS
        report = _PROGRESS.get()
        if report:
            report(text)
    except (ImportError, LookupError):
        pass
