"""Wind-turbine project sections: site and turbine (System), drivetrain, power curve and energy (Power).

One ``wind`` record per simulation (version) holds the site (Weibull wind measured at a height, shear, air density,
IEC class) and the power settings (rated power, speed limits, drivetrain efficiencies, losses, optional costs). The
rotor is the HAWT or VAWT specification of the version (the Rotor section). Runs are fast and not stored.

Site: the Weibull scale measured at ``measurement_height_m`` moves to the hub height with the power-law shear,
A_hub = A (h_hub / h)^α (the shape k is kept); mean speed A Γ(1 + 1/k), power density ½ ρ A³ Γ(1 + 3/k); hours per
1 m/s bin from the Weibull distribution. IEC 61400-1 classes: reference speeds 50 / 42.5 / 37.5 m/s for I / II / III, the
annual mean at hub height at most 0.2 V_ref; turbulence categories A+ 0.18, A 0.16, B 0.14, C 0.12.

Power: the Cp–λ curve of the rotor, the variable-speed strategy (optimum λ between the speed limits, rotor power capped
so that the electrical power reaches the rated value: pitch-regulated above rated), the drivetrain as constant mechanical
and generator efficiencies, the annual energy under the hub-height Weibull with availability and losses, the capacity
factor and, with the costs given, the levelised cost (capital recovery factor r(1+r)^n / ((1+r)^n − 1)).
"""
import copy
import math

import numpy as np

from nova.blocks import economics, performance
from nova.physics import rotors

IEC_REFERENCE = {'I': 50.0, 'II': 42.5, 'III': 37.5}
IEC_TURBULENCE = {'A+': 0.18, 'A': 0.16, 'B': 0.14, 'C': 0.12}


class WindServiceError(ValueError):
    pass


def default():
    return {'site': {'weibull_a_m_s': 7.5, 'weibull_k': 2.0, 'measurement_height_m': 30.0, 'hub_height_m': 30.0,
                     'shear_exponent': 0.14, 'air_density_kg_m3': 1.225, 'turbine_class': 'III', 'turbulence_category': 'A'},
            'power': {'rated_power_w': 10000.0, 'cut_in_m_s': 3.0, 'cut_out_m_s': 25.0, 'rpm_min': 0.0, 'rpm_max': None,
                      'mechanical_efficiency': 0.96, 'generator_efficiency': 0.96, 'availability': 0.97, 'losses': 0.05,
                      'capital_cost': None, 'opex_per_year': None, 'discount_rate': 0.06, 'lifetime_years': 20},
            'acoustics': {'wind_speed_m_s': 8.0, 'tripped': False, 'trailing_edge_thickness_pct': 0.0,
                          'receptor_distances_m': [100, 200, 300, 500, 800]}}


def _number(group, key, low, high, name=None):
    value = group.get(key)
    if value is None or isinstance(value, bool) or not isinstance(value, (int, float)) or not low <= value <= high:
        raise WindServiceError(f'{name or key} must be a number in {low:g}–{high:g}')
    return float(value)


def _turbine_spec(spec):
    spec = rotors.merged(copy.deepcopy(spec))
    if spec['kind'] not in ('hawt', 'vawt'):
        raise WindServiceError('The wind sections need a wind-turbine version (HAWT or VAWT)')
    return spec


def _hub_weibull(config):
    s = {**default()['site'], **(config.get('site') or {})}
    A = _number(s, 'weibull_a_m_s', 0.5, 30.0, 'Weibull scale')
    k = _number(s, 'weibull_k', 0.5, 10.0, 'Weibull shape')
    measured = _number(s, 'measurement_height_m', 1.0, 300.0, 'Measurement height')
    hub = _number(s, 'hub_height_m', 1.0, 300.0, 'Hub height')
    alpha = _number(s, 'shear_exponent', 0.0, 0.6, 'Shear exponent')
    return s, A * (hub / measured) ** alpha, k, alpha, hub, measured


def site(spec, config):
    """Wind at hub height, its distribution, shear profile and the IEC class check."""
    _turbine_spec(spec)
    s, A, k, alpha, hub, measured = _hub_weibull(config)
    rho = _number(s, 'air_density_kg_m3', 0.5, 1.5, 'Air density')
    p = {**default()['power'], **(config.get('power') or {})}
    mean = A * math.gamma(1 + 1 / k)
    density = 0.5 * rho * A**3 * math.gamma(1 + 3 / k)
    cdf = lambda v: 1 - math.exp(-((max(v, 0.0) / A) ** k))  # noqa: E731
    bins = [{'wind_speed_m_s': float(v), 'hours_per_year': 8760 * (cdf(v + 0.5) - cdf(v - 0.5))} for v in range(0, 31)]
    cut_in, cut_out = float(p.get('cut_in_m_s') or 3.0), float(p.get('cut_out_m_s') or 25.0)
    operating = 8760 * (cdf(cut_out) - cdf(cut_in))
    profile = [{'height_m': float(z), 'mean_wind_m_s': mean * (z / hub) ** alpha} for z in np.linspace(0.25 * hub, 2.0 * hub, 15)]
    cls, cat = s.get('turbine_class', 'III'), s.get('turbulence_category', 'A')
    if cls not in IEC_REFERENCE or cat not in IEC_TURBULENCE:
        raise WindServiceError('Turbine class I, II or III and turbulence category A+, A, B or C')
    limit = 0.2 * IEC_REFERENCE[cls]
    values = {'hub_height_m': hub, 'weibull_a_hub_m_s': A, 'weibull_k': k, 'mean_wind_hub_m_s': mean, 'power_density_w_m2': density,
              'hours_operating': operating, 'reference_speed_m_s': IEC_REFERENCE[cls], 'class_mean_limit_m_s': limit,
              'class_mean_margin_m_s': limit - mean, 'turbulence_reference': IEC_TURBULENCE[cat], 'air_density_kg_m3': rho}
    notes = [f'Weibull measured at {measured:g} m moved to the hub height {hub:g} m with the power-law shear α = {alpha:g}.',
             f'IEC 61400-1 class {cls}{cat}: annual mean at hub height at most {limit:g} m/s, V_ref {IEC_REFERENCE[cls]:g} m/s, '
             f'I_ref {IEC_TURBULENCE[cat]:g}.']
    if mean > limit:
        notes.append(f'The mean wind {mean:.2f} m/s exceeds class {cls}: choose a stronger class')
    return {'values': values, 'bins': bins, 'profile': profile, 'notes': notes}


def power(spec, config):
    """Power curve, annual energy and (with costs) the levelised cost of energy."""
    spec = _turbine_spec(spec)
    s, A, k, _, _, _ = _hub_weibull(config)
    p = {**default()['power'], **(config.get('power') or {})}
    rated = _number(p, 'rated_power_w', 10.0, 2e7, 'Rated power')
    eta = _number(p, 'mechanical_efficiency', 0.5, 1.0, 'Mechanical efficiency') * _number(p, 'generator_efficiency', 0.5, 1.0,
                                                                                            'Generator efficiency')
    availability = _number(p, 'availability', 0.0, 1.0, 'Availability')
    losses = _number(p, 'losses', 0.0, 0.5, 'Losses')
    spec['fluid'] = {**spec.get('fluid', {}), 'density_kg_m3': float(s.get('air_density_kg_m3') or 1.225)}
    try:
        curve = rotors.performance_curve(spec, variable='tip_speed_ratio', points=25)
        table = {'rows': curve['rows']}
        strategy = performance.operating_strategy({'config': {
            'tip_speed_ratio': None, 'rated_power_w': rated / eta, 'rpm_min': float(p.get('rpm_min') or 0.0),
            'rpm_max': p.get('rpm_max'), 'cut_in_m_s': float(p.get('cut_in_m_s') or 3.0), 'cut_out_m_s': float(p.get('cut_out_m_s') or 25.0),
            'points': 45}}, {'spec': spec, 'table': table})
    except (ValueError, KeyError) as exc:
        raise WindServiceError(str(exc)) from exc
    rows = []
    cdf = lambda v: 1 - math.exp(-((max(v, 0.0) / A) ** k))  # noqa: E731
    schedule = [r for r in strategy['table']['rows'] if 'power_w' in r]
    for r in schedule:
        rows.append({**{key: r[key] for key in ('wind_speed_m_s', 'rpm', 'tip_speed_ratio', 'region', 'CP')},
                     'rotor_power_w': r['power_w'], 'power_w': r['power_w'] * eta})
    try:
        energy = economics.annual_energy({'config': {'mean_wind_m_s': A * math.gamma(1 + 1 / k), 'weibull_k': k, 'availability': availability,
                                                     'losses': losses}}, {'table': {'rows': [{'wind_speed_m_s': r['wind_speed_m_s'],
                                                                                              'power_w': r['power_w']} for r in rows]}})
    except (ValueError, KeyError) as exc:
        raise WindServiceError(str(exc)) from exc
    speeds = np.array([r['wind_speed_m_s'] for r in rows])
    electrical = np.array([r['power_w'] for r in rows])
    by_bin = []
    for v in range(0, 31):
        if speeds.size and speeds[0] <= v <= speeds[-1]:
            hours = 8760 * (cdf(v + 0.5) - cdf(v - 0.5))
            by_bin.append({'wind_speed_m_s': float(v), 'energy_kwh': float(np.interp(v, speeds, electrical)) * hours / 1000
                           * availability * (1 - losses)})
    aep = energy['values']['aep_kwh']
    values = {'aep_mwh': aep / 1000, 'capacity_factor': aep / (rated / 1000 * 8760), 'rated_power_w': rated,
              'cp_max': max((r.get('CP') or 0) for r in curve['rows'] if r.get('state') == 'succeeded'),
              'optimum_tip_speed_ratio': curve['optimum'][curve['variable']] if curve.get('optimum') else None,
              'rated_wind_speed_m_s': strategy['values'].get('rated_wind_speed_m_s'), 'drivetrain_efficiency': eta,
              'full_load_hours': aep / (rated / 1000)}
    notes = [*strategy['notes'], *energy['notes'],
             f'Drivetrain: constant efficiency {eta:.3f} (mechanical × generator); rotor power capped at {rated / eta / 1000:.4g} kW '
             f'so that the electrical power reaches the rated {rated / 1000:.4g} kW (pitch regulated above rated).']
    capital, opex = p.get('capital_cost'), p.get('opex_per_year')
    if capital is not None and opex is not None:
        r_, n_ = _number(p, 'discount_rate', 0.0, 0.3, 'Discount rate'), _number(p, 'lifetime_years', 1.0, 60.0, 'Lifetime')
        crf = r_ * (1 + r_) ** n_ / ((1 + r_) ** n_ - 1) if r_ > 0 else 1 / n_
        values['capital_recovery_factor'] = crf
        values['lcoe_per_mwh'] = (float(capital) * crf + float(opex)) / (aep / 1000)
        notes.append('Levelised cost: (capital × capital recovery factor + yearly O&M) / annual energy, in the currency of the costs.')
    values = {key: (float(v) if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else v) for key, v in values.items()}
    return {'values': values, 'rows': rows, 'energy_by_bin': by_bin,
            'cp_curve': [{'tip_speed_ratio': r['tip_speed_ratio'], 'CP': r['CP']} for r in curve['rows'] if r.get('state') == 'succeeded'],
            'notes': notes}


DYNAMICS = {'rotor_inertia_kg_m2': None, 'pitch_bandwidth_rad_s': 0.6, 'damping_ratio': 0.7, 'wind_start_m_s': None,
            'wind_end_m_s': None, 'step_time_s': 10.0, 'duration_s': 60.0}


def _loop_margin(q_beta, q_omega, inertia, kp, ki):
    """Phase margin of the pitch loop L(s) = (−Q_β)(K_p + K_i/s)/(J s − Q_Ω) (gains per rad/s of rotor speed, Q_β per degree)."""
    w = np.logspace(-3, 2, 4000)
    s = 1j * w
    loop = (-q_beta) * (kp + ki / s) / (inertia * s - q_omega)
    magnitude = np.abs(loop)
    crossing = np.where((magnitude[:-1] >= 1) & (magnitude[1:] < 1))[0]
    if not crossing.size:
        return None, None
    k = int(crossing[0])
    phase = math.degrees(float(np.angle(loop[k])))
    return float(w[k]), float((180 + phase + 180) % 360 - 180)


def dynamics(spec, config, cancelled=None):
    """Variable-speed, pitch-regulated control of a HAWT and its response to a wind step through rated: the kω² torque law
    below rated, a PI pitch loop on rotor speed above it with gains from the linearised rotor (J. Jonkman et al., Definition
    of a 5-MW reference wind turbine, NREL/TP-500-38060, 2009: K_P = 2 J ζ ω_n / (−∂Q/∂β), K_I = J ω_n² / (−∂Q/∂β) at a
    wind speed above rated), simulated on the rotor–drivetrain plant with the rotor's Cp(λ, β) and C_T(λ, β) tables."""
    from nova.blocks import control as control_blocks
    from nova.blocks import engine, fem
    from nova.blocks.catalog import BLOCKS
    from nova.physics import control_design as cd
    spec = _turbine_spec(spec)
    if spec['kind'] != 'hawt':
        raise WindServiceError('The control design applies to horizontal-axis turbines (the VAWT dynamics are planned)')
    d = {**DYNAMICS, **(config.get('dynamics') or {})}
    p = {**default()['power'], **(config.get('power') or {})}
    rated = power(spec, config)
    rows = rated['rows']
    v_rated = rated['values'].get('rated_wind_speed_m_s')
    if not v_rated:
        raise WindServiceError('The turbine never reaches its rated power between cut-in and cut-out: lower the rated power')
    rpm_rated = next(r['rpm'] for r in rows if r['region'].startswith('3'))
    omega = rpm_rated * math.pi / 30
    eta = rated['values']['drivetrain_efficiency']
    rotor_power = float(p['rated_power_w']) / eta
    zeta = _number(d, 'damping_ratio', 0.1, 2.0, 'Damping ratio')
    bandwidth = _number(d, 'pitch_bandwidth_rad_s', 0.05, 5.0, 'Pitch loop bandwidth')
    v_start = float(d.get('wind_start_m_s') or round(0.85 * v_rated, 2))
    v_end = float(d.get('wind_end_m_s') or round(1.35 * v_rated, 2))
    notes = []
    built, rotor, fluid = rotors.build(spec)
    try:
        if d.get('rotor_inertia_kg_m2'):
            inertia = _number(d, 'rotor_inertia_kg_m2', 1e-3, 1e12, 'Rotor inertia')
        else:
            blade = fem.blade_layup({'config': BLOCKS['blade_layup']['defaults']}, {'spec': spec})['blade']
            inertia = control_blocks._rotor_inertia({}, {'blade': blade}, rotor, notes)
            notes[-1] += ' (the default layup of the Structure section: give the inertia to override it)'
        tsr, pitch, cp, ct = control_blocks._aero_tables(spec, built, rotor, {}, cancelled)
        aero = cd.AeroTable(tsr, pitch, cp, ct, float(rotor.tip_radius_m), fluid.density_kg_m3)
        op = cd.operating_point(aero, v_end, rated_power_w=rotor_power, rated_speed_rad_s=omega)
        partial = cd.derivatives(aero, op)
    except (ValueError, KeyError) as exc:
        raise WindServiceError(str(exc)) from exc
    q_beta, q_omega = partial['dQ_dbeta'], partial['dQ_domega']
    if q_beta >= 0:
        raise WindServiceError('The aerodynamic torque does not fall with pitch at this wind speed: pitch control cannot regulate it')
    kp = 2 * inertia * zeta * bandwidth / (-q_beta)      # degrees of pitch per rad/s of rotor-speed error
    ki = inertia * bandwidth**2 / (-q_beta)
    crossover, margin = _loop_margin(q_beta, q_omega, inertia, kp, ki)
    start = cd.operating_point(aero, v_start, rated_power_w=rotor_power, rated_speed_rad_s=omega)
    point = copy.deepcopy(spec)
    point['operating'] = {'velocity_m_s': v_start, 'rpm': start['rotor_speed'] * 30 / math.pi}

    def node(id, type, cfg):
        return {'id': id, 'type': type, 'config': cfg, 'position': {'x': 0, 'y': 0}}
    workflow = {'schema_version': 2, 'kind': 'blocks', 'name': 'Wind step through rated', 'nodes': [
        node('rotor', 'rotor_hawt', {'geometry': point['geometry'], 'section': point['section'], 'bindings': {}}),
        node('operating', 'operating_point', {'fluid': point['fluid'], 'operating': point['operating']}),
        node('wind', 'control_source', {'output': 'wind_speed', 'kind': 'step', 'value': v_start, 'amplitude': v_end - v_start,
                                        'time': float(d['step_time_s'])}),
        node('law', 'torque_law', {'rated_torque_nm': rotor_power / omega}),
        # the plant's rotor_speed signal is in rad/s: set point and gains per rad/s
        node('pitch', 'pid_controller', {'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': omega, 'kp': kp,
                                         'ki': ki, 'min': 0.0, 'max': float(pitch[-1]), 'reverse': True}),
        node('plant', 'rotor_dynamics', {'inertia_kg_m2': inertia, 'tsr_grid': [float(x) for x in tsr], 'pitch_grid': [float(x) for x in pitch]}),
        node('simulation', 'control_simulation', {'duration_s': float(d['duration_s']), 'dt_s': 0.02, 'initial': {'pitch': float(start['pitch'])},
                                                  'statistics_from_s': float(d['step_time_s'])})],
        'edges': [{'source': a, 'source_port': ap, 'target': b, 'target_port': bp} for a, ap, b, bp in (
            ('rotor', 'spec', 'operating', 'spec'), ('wind', 'dynamics', 'law', 'dynamics'), ('operating', 'spec', 'law', 'spec'),
            ('law', 'dynamics', 'pitch', 'dynamics'), ('pitch', 'dynamics', 'plant', 'dynamics'), ('operating', 'spec', 'plant', 'spec'),
            ('plant', 'dynamics', 'simulation', 'dynamics'))]}
    out = engine.execute(workflow)
    failed = [f'{k}: {b.get("error")}' for k, b in out['blocks'].items() if b['status'] != 'succeeded']
    if failed:
        raise WindServiceError('; '.join(failed))
    series = out['blocks']['simulation']['outputs']['table']['rows']
    t = np.array([r['time_s'] for r in series])
    speed = np.array([r['rotor_speed'] for r in series])  # rad/s
    after = t >= float(d['step_time_s'])
    overshoot = max(0.0, (speed[after].max() - omega) / omega * 100) if after.any() else None
    within = np.where(after & (np.abs(speed - omega) > 0.02 * omega))[0]
    settling = float(t[within[-1]] - float(d['step_time_s'])) if within.size else 0.0
    stride = max(1, len(series) // 600)
    values = {'rated_rpm': rpm_rated, 'rated_wind_speed_m_s': v_rated, 'wind_start_m_s': v_start, 'wind_end_m_s': v_end,
              'rotor_inertia_kg_m2': inertia, 'dQ_dpitch_nm_per_deg': q_beta, 'dQ_domega_nms': q_omega,
              'kp_deg_per_rad_s': kp, 'ki_deg_per_rad': ki, 'kp_deg_per_rpm': kp * math.pi / 30, 'ki_deg_per_rpm_s': ki * math.pi / 30, 'pitch_loop_crossover_rad_s': crossover,
              'pitch_loop_phase_margin_deg': margin, 'rotor_speed_overshoot_pct': overshoot, 'settling_time_s': settling,
              'final_pitch_deg': float(series[-1]['pitch']), 'steady_pitch_deg': float(op['pitch']),
              'max_power_ratio': max(r['power'] for r in series) * eta / float(p['rated_power_w'])}
    values = {key: (float(v) if isinstance(v, (int, float, np.floating)) and not isinstance(v, bool) else v) for key, v in values.items()}
    notes = [f'Pitch PI from the rotor linearised at {v_end:g} m/s (pitch {op["pitch"]:.2f}°): ∂Q/∂β = {q_beta:.4g} N·m/°, '
             f'loop bandwidth {bandwidth:g} rad/s, damping {zeta:g} (Jonkman et al. 2009, a single gain without scheduling); '
             'kω² torque law below rated; rigid drivetrain on the low-speed shaft.', *notes]
    if margin is not None and margin < 45:
        notes.append(f'Pitch-loop phase margin {margin:.0f}° below 45°: lower the bandwidth or raise the damping')
    return {'values': values, 'series': series[::stride], 'notes': notes}


ACOUSTICS = {'wind_speed_m_s': 8.0, 'tripped': False, 'trailing_edge_thickness_pct': 0.0, 'receptor_distances_m': [100, 200, 300, 500, 800]}


def acoustics(spec, config):
    """Broadband self-noise of a HAWT rotor (Brooks, Pope and Marcolini, NASA RP-1218) at one wind speed and the design
    tip-speed ratio: the apparent sound power level as in IEC 61400-11 (microphone on the ground downwind at
    R₀ = H + D/2, L_WA = L_Aeq − 6 + 10 log₁₀(4π R₁²)), the spectrum and its sources there, the level around the turbine
    on the ground and against distance (spherical spreading over the hemisphere, ground reflection +6 dB on a hard board,
    no air absorption). The low-frequency rotor tones (blade passing well below 20 Hz) are not computed."""
    from nova.physics import broadband
    spec = _turbine_spec(spec)
    if spec['kind'] != 'hawt':
        raise WindServiceError('Noise is available for horizontal-axis turbines; the VAWT model is planned')
    a = {**ACOUSTICS, **(config.get('acoustics') or {})}
    s = {**default()['site'], **(config.get('site') or {})}
    V = _number(a, 'wind_speed_m_s', 2.0, 30.0, 'Wind speed')
    te = _number(a, 'trailing_edge_thickness_pct', 0.0, 5.0, 'Trailing-edge thickness')
    H = _number(s, 'hub_height_m', 1.0, 300.0, 'Hub height')
    rho = float(s.get('air_density_kg_m3') or 1.225)
    tsr = float(spec['operating'].get('tip_speed_ratio') or spec['geometry'].get('design_tsr') or 7.0)
    spec['operating'] = {**spec['operating'], 'velocity_m_s': V, 'tip_speed_ratio': tsr}
    spec['fluid'] = {**spec.get('fluid', {}), 'density_kg_m3': rho}
    try:
        result = rotors.analyze(spec)
    except ValueError as exc:
        raise WindServiceError(str(exc)) from exc
    st = [x for x in result['stations'] if x.get('solved', True)]
    R = float(spec['geometry']['radius_m'])
    B = int(spec['geometry']['blades'])
    rpm = tsr * V / R * 30 / math.pi
    r = np.array([x['radius_m'] for x in st])
    edges = np.concatenate([[r[0] - 0.5 * (r[1] - r[0])], 0.5 * (r[1:] + r[:-1]), [min(R, r[-1] + 0.5 * (r[-1] - r[-2]))]])
    alpha = np.array([x['alpha_deg'] for x in st])
    # zero-lift angle from the local lift slope (thin aerofoil, 2π per radian): α₀ = α − c_l / 2π
    alpha0 = alpha - np.degrees(np.array([x['cl'] for x in st]) / (2 * math.pi))
    sections = {'r': r, 'dr': np.diff(edges), 'chord': np.array([x['chord_m'] for x in st]),
                'pitch': np.radians(np.array([x['phi_deg'] for x in st]) - alpha),
                'W': np.array([x['relative_velocity_m_s'] for x in st])[:, None], 'alpha_geo': alpha[:, None],
                'alpha_aero': (alpha - alpha0)[:, None]}
    tripped = bool(a.get('tripped'))

    def at(observer):
        total, sources = broadband.rotor_spectrum(sections, observer, rpm, B, tripped=tripped, te_thickness_ratio=te / 100, azimuths=16)
        return total, sources

    # rotor frame: axis z along the wind (downwind), x up, y across; the observer on the ground at a horizontal
    # distance d in the direction β from downwind is at (−H, d sin β, d cos β) from the hub; +6 dB for the ground board
    R0 = H + R
    ref = np.array([-H, 0.0, R0])
    total, sources = at(ref)
    level = broadband.overall(total, weighted=True) + 6.0
    slant = float(np.linalg.norm(ref))
    sound_power = level - 6.0 + 10 * math.log10(4 * math.pi * slant**2)
    around = []
    for beta in range(0, 361, 30):
        b = math.radians(beta)
        t, _ = at(np.array([-H, R0 * math.sin(b), R0 * math.cos(b)]))
        around.append({'angle_deg': float(beta), 'overall_dba': broadband.overall(t, weighted=True) + 6.0})
    by_distance = [{'distance_m': float(d), 'overall_dba': sound_power - 10 * math.log10(2 * math.pi * (d**2 + H**2))}
                   for d in a.get('receptor_distances_m') or ACOUSTICS['receptor_distances_m']]
    src = {k: broadband.overall(v, weighted=True) + 6.0 for k, v in sources.items()}
    dominant = max(src, key=src.get) if src else None
    values = {'wind_speed_m_s': V, 'rpm': rpm, 'tip_speed_ratio': tsr, 'tip_speed_m_s': tsr * V, 'reference_distance_m': R0,
              'reference_level_dba': level, 'sound_power_dba': sound_power, 'dominant_source': dominant,
              'blade_passing_hz': B * rpm / 60}
    notes = [f'{V:g} m/s at the hub, λ = {tsr:g}, {rpm:.1f} rpm: broadband self-noise of the blade sections by Brooks, Pope and '
             'Marcolini (NASA RP-1218) from the BEMT loading; tip vortex with a square tip.',
             f'IEC 61400-11 position: on the ground {R0:.0f} m downwind (hub height + radius), hard board (+6 dB); apparent sound '
             'power L_WA = L_Aeq − 6 + 10 log₁₀(4π R₁²).',
             *(['Laminar vortex shedding dominates with a natural boundary layer; on a real rotor the turbulent inflow and the blade '
                'roughness often trip it: the tripped boundary layer gives the other bound.'] if dominant == 'laminar_shedding' else []),
             'Not modelled: inflow-turbulence noise (often the largest source at low frequency on large rotors), the tower '
             'passage, air absorption and the terrain; the zero-lift angle from a 2π lift slope.']
    return {'values': values, 'spectrum': {'bands': [{'frequency_hz': float(f), 'spl_db': float(v) + 6.0} for f, v in zip(broadband.BANDS_HZ, total)],
                                           'tones': [], 'sources': {k: float(v) for k, v in src.items()}},
            'around': around, 'by_distance': by_distance, 'notes': notes}


def apply_optimum(spec, config, block_settings, optimum_spec):
    """The optimum of the LCOE workflow: the rotor changes go to the version's rotor (Design flow); the site and power
    settings of the record are unchanged (the template has its own economics blocks)."""
    from nova.application import optimum
    return {'config': config, 'applied': [], 'skipped': [f'{b}:{p}' for b, s in (block_settings or {}).items() for p in s],
            'spec_changes': optimum.spec_changes(spec, optimum_spec), 'notes': []}
