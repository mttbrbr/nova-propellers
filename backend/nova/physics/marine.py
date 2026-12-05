"""Marine propeller theory layered on axial BEMT.

Covers the quantities a propeller designer checks beyond open-water BEMT:

  * open-water coefficients  J = V_A/(nD), K_T, K_Q, η_0 = J K_T / (2π K_Q)
  * hull interaction         V_A = V_s (1 − w),  T_eff = T (1 − t),
                             η_H = (1 − t)/(1 − w),  η_D = η_0 η_H η_R
  * cavitation               σ_0.7R, Burrill thrust-loading τ_c (projected-area
                             estimate A_P/A_D ≈ 1.067 − 0.229 P/D), Keller's
                             minimum expanded-area ratio, local section σ
  * blade outline            Wageningen B-series chord distribution

Burrill's acceptance lines are not hard-coded: published curve fits differ, so
the limit is supplied as a workflow constraint on τ_c against σ_0.7R.
"""
import math

import numpy as np

from .axial import AxialRotor
from .fluids import GRAVITY

# Wageningen B-series: c/D · Z/(A_E/A_0) at r/R (Oosterveld & van Oossanen 1975).
B_SERIES_R = np.array([0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0])
B_SERIES_CHORD = np.array([1.662, 1.882, 2.050, 2.152, 2.187, 2.144, 1.970, 1.582, 0.0])


def pitch_ratios(distribution, x):
    """P/D at the stations x from a radial pitch distribution [{'r_over_R', 'pitch_ratio'}, ...] (e.g. a lifting-line
    design); constant beyond its ends."""
    rows = sorted((float(p['r_over_R']), float(p['pitch_ratio'])) for p in distribution)
    if len(rows) < 2 or len({r for r, _ in rows}) != len(rows) or any(not 0.2 <= v <= 2.5 for _, v in rows):
        raise ValueError('A pitch distribution needs at least two distinct radii with P/D in 0.2–2.5')
    r, v = np.array(rows).T
    return np.interp(x, r, v)


def b_series_rotor(section, *, diameter_m, blades, area_ratio, pitch_ratio, hub_ratio=0.2, stations=25, pitch_deg=0.0,
                   pitch_distribution=None):
    if not 2 <= blades <= 7:
        raise ValueError('B-series outline is defined for 2–7 blades')
    if not 0.3 <= area_ratio <= 1.05:
        raise ValueError('Expanded area ratio must be in 0.30–1.05')
    if not 0.5 <= pitch_ratio <= 1.4:
        raise ValueError('Pitch ratio P/D must be in 0.5–1.4')
    R = diameter_m / 2
    x = np.linspace(max(hub_ratio, 0.2), 1.0, stations)
    chord = np.interp(x, B_SERIES_R, B_SERIES_CHORD) * diameter_m * area_ratio / blades
    # Keep a small finite tip chord so the tip station carries the loss factor.
    chord[-1] = max(chord[-1], 0.02 * diameter_m * area_ratio / blades)
    pd = pitch_ratios(pitch_distribution, x) if pitch_distribution else pitch_ratio
    twist = np.degrees(np.arctan(pd / (math.pi * x)))
    return AxialRotor(blades, R, hub_ratio * R, x * R, chord, twist, section, pitch_deg)


def hull_interaction(ship_speed_m_s, wake_fraction, thrust_deduction, relative_rotative=1.0):
    if not 0 <= wake_fraction < 0.6 or not 0 <= thrust_deduction < 0.5 or not 0.8 <= relative_rotative <= 1.2:
        raise ValueError('Expected 0 ≤ w < 0.6, 0 ≤ t < 0.5 and 0.8 ≤ η_R ≤ 1.2')
    return {'advance_speed_m_s': ship_speed_m_s * (1 - wake_fraction),
            'hull_efficiency': (1 - thrust_deduction) / (1 - wake_fraction),
            'wake_fraction': wake_fraction, 'thrust_deduction': thrust_deduction,
            'relative_rotative_efficiency': relative_rotative}


def marine_assessment(result, rotor, fluid, *, shaft_depth_m, area_ratio, pitch_ratio, hull=None, keller_k=0.2):
    """Post-process a propeller-mode BEMT result with marine criteria."""
    if fluid.vapour_pressure_pa is None:
        raise ValueError('Marine assessment needs a liquid with a vapour pressure')
    if shaft_depth_m <= rotor.tip_radius_m:
        raise ValueError('Shaft immersion must exceed the propeller radius')
    rho, D, Z = fluid.density_kg_m3, 2 * rotor.tip_radius_m, rotor.blades
    n = result['operating']['rpm'] / 60
    VA = result['operating']['velocity_m_s']
    T, Q = result['performance']['thrust_n'], result['performance']['torque_nm']
    kt, kq = T / (rho * n**2 * D**4), Q / (rho * n**2 * D**5)
    J = VA / (n * D)
    eta0 = J * kt / (2 * math.pi * kq) if kq > 0 else None
    static = fluid.ambient_pressure_pa + rho * GRAVITY * shaft_depth_m - fluid.vapour_pressure_pa
    v07_sq = VA**2 + (0.7 * math.pi * n * D) ** 2
    sigma07 = static / (0.5 * rho * v07_sq)
    disc = math.pi * D**2 / 4
    developed = area_ratio * disc
    projected = developed * (1.067 - 0.229 * pitch_ratio)
    tau_c = T / (projected * 0.5 * rho * v07_sq)
    keller = (1.3 + 0.3 * Z) * T / (static * D**2) + keller_k
    # Local section cavitation number with the blade at top dead centre (worst case).
    local = []
    for station in result['stations']:
        head = fluid.ambient_pressure_pa + rho * GRAVITY * (shaft_depth_m - station['radius_m']) - fluid.vapour_pressure_pa
        local.append(head / (0.5 * rho * station['relative_velocity_m_s'] ** 2))
    marine = {
        'advance_ratio_J': J, 'KT': kt, 'KQ': kq, '10KQ': 10 * kq, 'open_water_efficiency': eta0,
        'cavitation_number_07R': sigma07, 'thrust_loading_tau_c': tau_c,
        'keller_minimum_area_ratio': keller, 'area_ratio': area_ratio,
        'keller_margin': area_ratio - keller, 'projected_area_m2': projected,
        'minimum_local_cavitation_number': float(min(local)) if local else None,
        'local_cavitation_number': local,
    }
    if hull:
        marine.update(hull)
        marine['effective_thrust_n'] = T * (1 - hull['thrust_deduction'])
        if eta0 is not None:
            marine['quasi_propulsive_efficiency'] = eta0 * hull['hull_efficiency'] * hull['relative_rotative_efficiency']
    warnings = []
    if keller > area_ratio:
        warnings.append(f'Keller criterion: expanded area ratio {area_ratio:.2f} below minimum {keller:.2f}')
    if local and min(local) < 0.5:
        warnings.append('Low local cavitation number near the tip at top dead centre')
    return marine, warnings


# ------------------------------------------------------------------ self-propulsion

PROPELLER_MODELS = ('bseries', 'bemt', 'lifting_line', 'lifting_surface')
TABLE_MODELS = ('lifting_surface',)  # slow models: solved through an open-water table instead of one analysis per iteration

def _resistance(table):
    rows = sorted((float(r['speed_m_s']), float(r['resistance_n'])) for r in table or [])
    if len(rows) < 2 or any(v <= 0 or R <= 0 for v, R in rows) or len({v for v, _ in rows}) != len(rows):
        raise ValueError('The resistance curve needs at least two points of positive, distinct speed and positive resistance')
    return np.array(rows)


_TABLES = {}  # open-water tables of the slow models, keyed by the propeller specification


def open_water_table(spec, model, points=10):
    """K_T, K_Q and the section speeds W/(nD) against J for a propeller model, at the rotor speed of the operating
    point (its Reynolds numbers), from J = 0.1 to past zero thrust. Cached: the engine diagram reuses it."""
    import json

    from . import rotors
    key = json.dumps([spec, model, points], sort_keys=True, default=str)
    if key in _TABLES:
        return _TABLES[key]
    _, rotor, _ = rotors.build(spec)
    rpm = float(spec['operating'].get('rpm') or 100.0)
    pitch = float(spec['geometry'].get('pitch_ratio', 1.0))
    rows = []
    for J in np.linspace(0.1, 1.15 * pitch, points):
        result = rotors.analyze({**spec, 'method': model, 'operating': {'rpm': rpm, 'advance_ratio': float(J)}})
        n, D = rpm / 60, 2 * rotor.tip_radius_m
        rows.append({'J': float(J), 'KT': result['coefficients']['KT'], 'KQ': result['coefficients']['KQ'],
                     'radius_m': [st['radius_m'] for st in result['stations']],
                     'speed_ratio': [st['relative_velocity_m_s'] / (n * D) for st in result['stations']]})
        if result['coefficients']['KT'] <= 0:
            break
    if len(_TABLES) > 8:
        _TABLES.clear()
    _TABLES[key] = rows
    return rows


def _table_point(spec, fluid, VA, required, table):
    """Operating point from an open-water table: J from K_T/J² = T/(ρ D² V_A²), then the open-water quantities and the
    cavitation numbers (the local one from the section speeds of the table at that J)."""
    g = spec['geometry']
    D, Z, ear, pd = float(g['diameter_m']), int(g['blades']), float(g['area_ratio']), float(g['pitch_ratio'])
    rho = fluid.density_kg_m3
    target = required / (rho * D**2 * VA**2)
    usable = [r for r in table if r['KT'] > 0]
    loading = np.array([r['KT'] / r['J'] ** 2 for r in usable])  # decreasing with J
    if not loading[-1] <= target <= loading[0]:
        raise ValueError(f'The thrust {required:.4g} N at {VA:.3g} m/s lies outside the computed open-water range '
                         f'(K_T/J² {loading[-1]:.3g}–{loading[0]:.3g})')
    Js = np.array([r['J'] for r in usable])
    J = float(np.exp(np.interp(math.log(target), np.log(loading[::-1]), np.log(Js[::-1]))))
    KT = float(np.interp(J, Js, [r['KT'] for r in usable]))
    KQ = float(np.interp(J, Js, [r['KQ'] for r in usable]))
    n = VA / (J * D)
    m = spec.get('marine') or {}
    depth = float(m.get('shaft_depth_m', 5.0))
    static = fluid.ambient_pressure_pa + rho * GRAVITY * depth - fluid.vapour_pressure_pa
    v07_sq = VA**2 + (0.7 * math.pi * n * D) ** 2
    projected = ear * math.pi * D**2 / 4 * (1.067 - 0.229 * pd)
    keller = (1.3 + 0.3 * Z) * required / (static * D**2) + float(m.get('keller_k', 0.2))
    radius = np.array(usable[0]['radius_m'])
    ratio = np.array([np.interp(J, Js, [r['speed_ratio'][i] for r in usable]) for i in range(radius.size)])
    head = fluid.ambient_pressure_pa + rho * GRAVITY * (depth - radius) - fluid.vapour_pressure_pa
    local = head / (0.5 * rho * (ratio * n * D) ** 2)
    return {'rpm': n * 60, 'torque_nm': KQ * rho * n**2 * D**5,
            'marine': {'advance_ratio_J': J, 'KT': KT, 'KQ': KQ, '10KQ': 10 * KQ, 'open_water_efficiency': J * KT / (2 * math.pi * KQ),
                       'cavitation_number_07R': static / (0.5 * rho * v07_sq), 'thrust_loading_tau_c': required / (projected * 0.5 * rho * v07_sq),
                       'keller_margin': ear - keller, 'minimum_local_cavitation_number': float(local.min())}}


def _bseries_point(spec, fluid, VA, required):
    """Operating point from the Wageningen B-series polynomials: J from K_T/J² = T/(ρ D² V_A²), then the open-water
    quantities and the cavitation numbers of the marine assessment (no local section σ: the polynomials have no
    sections)."""
    from . import bseries
    g = spec['geometry']
    D, Z, ear, pd = float(g['diameter_m']), int(g['blades']), float(g['area_ratio']), float(g['pitch_ratio'])
    bseries.check(pd, ear, Z)
    rho = fluid.density_kg_m3
    J = bseries.j_for_loading(required / (rho * D**2 * VA**2), pd, ear, Z)
    p = bseries.point(J, pd, ear, Z)
    n = VA / (J * D)
    m = spec.get('marine') or {}
    depth = float(m.get('shaft_depth_m', 5.0))
    static = fluid.ambient_pressure_pa + rho * GRAVITY * depth - fluid.vapour_pressure_pa
    v07_sq = VA**2 + (0.7 * math.pi * n * D) ** 2
    projected = ear * math.pi * D**2 / 4 * (1.067 - 0.229 * pd)
    keller = (1.3 + 0.3 * Z) * required / (static * D**2) + float(m.get('keller_k', 0.2))
    return {'rpm': n * 60, 'torque_nm': p['KQ'] * rho * n**2 * D**5,
            'marine': {'advance_ratio_J': J, 'KT': p['KT'], 'KQ': p['KQ'], '10KQ': p['10KQ'],
                       'open_water_efficiency': p['open_water_efficiency'], 'cavitation_number_07R': static / (0.5 * rho * v07_sq),
                       'thrust_loading_tau_c': required / (projected * 0.5 * rho * v07_sq), 'keller_margin': ear - keller,
                       'minimum_local_cavitation_number': None}}


def self_propulsion(spec, resistance, speeds=None, engine=None, model='bemt', start_rpm=None):
    """Propeller–hull matching: at every ship speed the propeller speed that delivers the resistance divided by
    (1 − t) at the advance speed V_s (1 − w), with the open-water quantities, the delivered and brake power and the
    cavitation checks. `engine` {max_power_w, max_rpm, shaft_efficiency} adds the engine margin and the top speed.
    `model`: 'bseries' (the Wageningen B-series polynomials of the same diameter, blade number, area and pitch ratio),
    'bemt' (the propeller's blade-element model), 'lifting_line' (the vortex-lattice lifting line of the same blade) or
    'lifting_surface' (the vortex lattice on the blade, through its open-water table K_T, K_Q against J)."""
    if model not in PROPELLER_MODELS:
        raise ValueError(f'The propeller model must be one of: {", ".join(PROPELLER_MODELS)}')
    from . import rotors
    spec = rotors.merged(spec)
    if spec['kind'] != 'marine':
        raise ValueError('Self-propulsion needs a marine propeller')
    curve = _resistance(resistance)
    m = spec.get('marine') or {}
    w, t, eta_r = float(m.get('wake_fraction', 0.0)), float(m.get('thrust_deduction', 0.0)), float(m.get('relative_rotative_efficiency', 1.0))
    hull_interaction(1.0, w, t, eta_r)  # validates the coefficients
    engine = engine or {}
    shaft = float(engine.get('shaft_efficiency', 0.98))
    if not 0.5 < shaft <= 1:
        raise ValueError('Shaft efficiency must be in 0.5–1')
    # Service allowances: the sea margin raises the calm-water (trial) power for wind, waves and fouling; the engine runs
    # continuously at a fraction of its maximum continuous rating (CSR/MCR).
    sea_margin = float(engine.get('sea_margin_pct', 15.0))
    service_rating = float(engine.get('service_rating_pct', 90.0))
    if not 0 <= sea_margin <= 50 or not 50 <= service_rating <= 100:
        raise ValueError('Sea margin must be in 0–50 % and the service rating in 50–100 % of the maximum power')
    speeds = sorted(speeds) if speeds else np.linspace(curve[0, 0], curve[-1, 0], 8).tolist()
    if speeds[0] < curve[0, 0] - 1e-9 or speeds[-1] > curve[-1, 0] + 1e-9:
        raise ValueError('Speeds must lie within the resistance curve')
    rows, rpm, built_fluid = [], float(spec['operating'].get('rpm') or 100.0), []
    for index, Vs in enumerate(speeds):
        if start_rpm is not None:  # a first guess per speed (e.g. the trial curve when the service curve is computed)
            rpm = float(start_rpm[index])
        R = float(np.interp(Vs, curve[:, 0], curve[:, 1]))
        required = R / (1 - t)
        VA = Vs * (1 - w)
        if model == 'bseries' or model in TABLE_MODELS:
            if not built_fluid:
                built_fluid.append(rotors.build(spec)[2])
            found = _bseries_point(spec, built_fluid[0], VA, required) if model == 'bseries' else \
                _table_point(spec, built_fluid[0], VA, required, open_water_table(spec, model))
            rpm = found['rpm']
            marine = found['marine']
            n = rpm / 60
            delivered = 2 * math.pi * n * found['torque_nm'] / eta_r
            rows.append(_row(Vs, R, required, VA, rpm, marine, delivered, shaft))
            continue
        result, previous = None, None
        for _ in range(20):  # secant step in log–log: thrust ≈ c n^p with p estimated from the last two points
            case = {**spec, 'method': model, 'operating': {'rpm': rpm, 'velocity_m_s': VA}}
            result = rotors.analyze(case)
            thrust = result['performance']['thrust_n']
            if not result['converged'] and model == 'lifting_line':
                previous, rpm = None, rpm * 0.85  # beyond the attached range of the blade: come back from lighter loading
                continue
            if thrust <= 0:
                previous, rpm = None, rpm * 1.5
                continue
            if abs(thrust - required) < 1e-4 * required:
                break
            power = 2.0
            if previous and previous[0] != rpm and previous[1] > 0 and previous[1] != thrust:
                power = min(max(math.log(thrust / previous[1]) / math.log(rpm / previous[0]), 1.0), 8.0)
            previous = (rpm, thrust)
            rpm *= (required / thrust) ** (1 / power)
        else:
            raise ValueError(f'No propeller speed gives {required:.4g} N at {Vs:g} m/s')
        n = rpm / 60
        delivered = 2 * math.pi * n * result['performance']['torque_nm'] / eta_r
        rows.append(_row(Vs, R, required, VA, rpm, result['marine'], delivered, shaft))
    for r in rows:
        r['service_brake_power_w'] = r['brake_power_w'] * (1 + sea_margin / 100)
    summary = {'wake_fraction': w, 'thrust_deduction': t, 'relative_rotative_efficiency': eta_r, 'hull_efficiency': (1 - t) / (1 - w),
               'shaft_efficiency': shaft, 'propeller_model': model, 'sea_margin_pct': sea_margin, 'service_rating_pct': service_rating}
    notes = []
    if engine.get('max_power_w'):
        limit, top_rpm = float(engine['max_power_w']), float(engine.get('max_rpm') or math.inf)
        ok = [r for r in rows if r['brake_power_w'] <= limit and r['rpm'] <= top_rpm]
        summary['max_power_w'] = limit
        if ok:
            last = ok[-1]
            nxt = next((r for r in rows if r['ship_speed_m_s'] > last['ship_speed_m_s']), None)
            if nxt is not None:  # interpolate where power or rpm reaches the limit
                frac = min((limit - last['brake_power_w']) / (nxt['brake_power_w'] - last['brake_power_w']),
                           (top_rpm - last['rpm']) / (nxt['rpm'] - last['rpm']) if math.isfinite(top_rpm) else 1.0)
                summary['top_speed_m_s'] = last['ship_speed_m_s'] + max(0.0, min(1.0, frac)) * (nxt['ship_speed_m_s'] - last['ship_speed_m_s'])
            else:
                summary['top_speed_m_s'] = last['ship_speed_m_s']
                notes.append('The engine still has margin at the highest speed of the curve: extend the resistance curve for the top speed')
        else:
            summary['top_speed_m_s'] = None
            notes.append('The engine cannot reach the lowest speed of the curve')
        # service speed: the speed at which the power with the sea margin reaches the service rating of the engine
        service = limit * service_rating / 100
        powers = [r['service_brake_power_w'] for r in rows]
        if powers[0] > service:
            summary['service_speed_m_s'] = None
            notes.append('With the sea margin the engine cannot reach the lowest speed of the curve at its service rating')
        elif powers[-1] <= service:
            summary['service_speed_m_s'] = rows[-1]['ship_speed_m_s']
            notes.append('At its service rating the engine still has margin at the highest speed: extend the resistance curve')
        else:
            summary['service_speed_m_s'] = float(np.interp(service, powers, [r['ship_speed_m_s'] for r in rows]))
    for r in rows:
        if r['keller_margin'] < 0:
            notes.append(f'{r["ship_speed_m_s"]:g} m/s: expanded area ratio below the Keller minimum')
            break
    return {'rows': rows, 'summary': summary, 'notes': notes}


def engine_matching(spec, resistance, speeds=None, engine=None, model='bemt', service_resistance_pct=15.0, required_lrm_pct=5.0,
                    trial=None):
    """Propeller–engine matching. The propeller curve (brake power against shaft speed) is computed for the trial
    condition (the resistance curve as given) and for the service condition (resistance raised by
    `service_resistance_pct` for fouling, wind and waves: the heavy-running curve). The light running margin is how
    much faster the trial propeller turns than the heavy one at the same power — taken at the engine's service power —
    and should reach the required value so that the engine is not overloaded in torque as the hull fouls. The engine
    envelope is simplified to its maximum torque (MCR torque, P = P_MCR n / n_MCR) up to the rated speed."""
    engine = engine or {}
    if not engine.get('max_power_w') or not engine.get('max_rpm'):
        raise ValueError('The engine diagram needs the maximum power and the rated speed of the engine')
    if not 0 <= service_resistance_pct <= 100 or not 0 <= required_lrm_pct <= 20:
        raise ValueError('Service resistance increase must be in 0–100 % and the required light running margin in 0–20 %')
    trial = trial or self_propulsion(spec, resistance, speeds, engine, model)  # a trial curve already computed can be passed
    heavy_resistance = [{**r, 'resistance_n': float(r['resistance_n']) * (1 + service_resistance_pct / 100)} for r in resistance]
    speeds_used = [r['ship_speed_m_s'] for r in trial['rows']]
    heavy = self_propulsion(spec, heavy_resistance, speeds_used, engine, model,
                            start_rpm=[r['rpm'] * (1 + service_resistance_pct / 300) for r in trial['rows']])
    P_mcr, n_mcr = float(engine['max_power_w']), float(engine['max_rpm'])
    service_power = P_mcr * float(engine.get('service_rating_pct', 90.0)) / 100
    light = [(r['rpm'], r['brake_power_w']) for r in trial['rows']]
    loaded = [(r['rpm'], r['brake_power_w']) for r in heavy['rows']]

    def rpm_at(curve, power):
        n, P = np.array(curve).T
        if not P[0] <= power <= P[-1]:
            return None
        return float(np.exp(np.interp(math.log(power), np.log(P), np.log(n))))  # P ≈ c n³: linear in log–log
    n_light, n_heavy = rpm_at(light, service_power), rpm_at(loaded, service_power)
    lrm = (n_light / n_heavy - 1) * 100 if n_light and n_heavy else None
    # the engine's torque at the service point of the heavy-running propeller against its maximum torque
    torque_margin = 1 - service_power / (P_mcr * min(n_heavy / n_mcr, 1.0)) if n_heavy else None
    rows = [{'ship_speed_m_s': a['ship_speed_m_s'], 'trial_rpm': a['rpm'], 'trial_brake_power_w': a['brake_power_w'],
             'service_rpm': b['rpm'], 'service_brake_power_w': b['brake_power_w'],
             'engine_torque_limit_trial_w': P_mcr * min(a['rpm'] / n_mcr, 1.0),
             'engine_torque_limit_service_w': P_mcr * min(b['rpm'] / n_mcr, 1.0)} for a, b in zip(trial['rows'], heavy['rows'])]
    summary = {'light_running_margin_pct': lrm, 'required_light_running_margin_pct': required_lrm_pct,
               'light_running_margin_excess_pct': lrm - required_lrm_pct if lrm is not None else None,
               'service_power_w': service_power, 'trial_rpm_at_service_power': n_light, 'service_rpm_at_service_power': n_heavy,
               'service_resistance_pct': service_resistance_pct, 'max_power_w': P_mcr, 'rated_rpm': n_mcr,
               'service_torque_margin_pct': torque_margin * 100 if torque_margin is not None else None,
               'propeller_model': model}
    notes = [*trial['notes'], 'The heavy-running curve covers the added resistance of the hull only: propeller roughness and engine '
             'wear, which design practice also covers with the light running margin, are not modelled']
    if lrm is None:
        notes.append('The service power of the engine lies outside the computed propeller curves: extend the speeds')
    elif lrm < required_lrm_pct:
        notes.append(f'Light running margin {lrm:.1f} % below the required {required_lrm_pct:g} %: a lower pitch makes the propeller lighter')
    if n_heavy and n_heavy > n_mcr:
        notes.append('The heavy-running propeller needs more than the rated engine speed at the service power')
    if torque_margin is not None and torque_margin < 0:
        notes.append(f'In service the propeller absorbs the service power at {n_heavy:.4g} rpm, where the engine torque limit allows only '
                     f'{P_mcr * min(n_heavy / n_mcr, 1.0) / 1e6:.3g} MW: the propeller is too heavy for the engine (less pitch or diameter, '
                     'or an engine rated at a lower speed)')
    return {'rows': rows, 'summary': summary, 'notes': notes, 'trial': trial['rows'], 'service': heavy['rows']}


def _row(Vs, R, required, VA, rpm, marine, delivered, shaft):
    effective = R * Vs
    return {'ship_speed_m_s': Vs, 'resistance_n': R, 'thrust_n': required, 'advance_speed_m_s': VA, 'rpm': rpm,
            'J': marine['advance_ratio_J'], 'KT': marine['KT'], '10KQ': marine['10KQ'],
            'open_water_efficiency': marine['open_water_efficiency'], 'effective_power_w': effective,
            'delivered_power_w': delivered, 'brake_power_w': delivered / shaft,
            'propulsive_efficiency': effective / delivered if delivered > 0 else None,
            'cavitation_number_07R': marine['cavitation_number_07R'], 'thrust_loading_tau_c': marine['thrust_loading_tau_c'],
            'keller_margin': marine['keller_margin'], 'minimum_local_cavitation_number': marine['minimum_local_cavitation_number']}


# ------------------------------------------------------------------ wake field

def parametric_wake(peak_deficit=0.4, peak_width_deg=35.0, radial_decay=1.0, r_over_R=None, angles_deg=None):
    """A parametric single-screw wake shape (not a measured field): velocity ratio 1 − d(r) exp(−(θ/θ_w)²), with the
    deficit d(r) = peak_deficit (0.2/r)^radial_decay largest near the hub and θ measured from top dead centre. Only the
    shape matters: the analysis scales the field to the mean advance speed."""
    if not 0 <= peak_deficit < 1 or not 5 <= peak_width_deg <= 180 or not 0 <= radial_decay <= 3:
        raise ValueError('Parametric wake: peak deficit 0–1, width 5–180°, radial decay 0–3')
    r = np.asarray(r_over_R if r_over_R is not None else [0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 1.0], float)
    angles = np.asarray(angles_deg if angles_deg is not None else np.arange(0.0, 360.0, 10.0), float)
    distance = np.minimum(angles, 360.0 - angles)
    deficit = np.minimum(peak_deficit * (0.2 / r) ** radial_decay, 0.95)
    ratio = 1 - deficit[:, None] * np.exp(-(distance[None, :] / peak_width_deg) ** 2)
    return {'r_over_R': r.tolist(), 'angle_deg': angles.tolist(), 'velocity_ratio': ratio.tolist()}


def sears(k):
    """Sears function for a sinusoidal transverse gust convected past a thin aerofoil (W. R. Sears, J. Aeronaut. Sci. 8,
    1941): S(k) = [J₀(k) − i J₁(k)] C(k) + i J₁(k) with Theodorsen's C(k) = H₁⁽²⁾(k) / (H₁⁽²⁾(k) + i H₀⁽²⁾(k)), k = ωb/U the
    reduced frequency on the half chord b; S(0) = 1 and |S| falls as 1/√(2πk)."""
    from scipy.special import hankel2, j0, j1
    k = np.asarray(k, float)
    safe = np.where(k > 0, k, 1.0)
    C = hankel2(1, safe) / (hankel2(1, safe) + 1j * hankel2(0, safe))
    value = (j0(safe) - 1j * j1(safe)) * C + 1j * j1(safe)
    return np.where(k > 0, value, 1.0 + 0j)


def _sears_loads(disk, omega, blades):
    """Blade loads around the revolution with the unsteady lift lag: at each radius every shaft-rate harmonic m of the
    quasi-steady load per metre is multiplied by S(m Ω c / 2 V*) (the mean load is unchanged); then the span integral and
    the sum of the blades."""
    dT, dQ = np.asarray(disk['d_thrust_n_m']), np.asarray(disk['d_torque_nm_m'])
    chord, W = np.asarray(disk['chord_m']), np.asarray(disk['relative_velocity_m_s']).mean(axis=1)
    r, m = np.asarray(disk['radius_m']), dT.shape[1]
    order = np.arange(m // 2 + 1)
    factor = sears(order[None, :] * omega * chord[:, None] / (2 * W[:, None]))
    lagged = [np.fft.irfft(np.fft.rfft(f, axis=1) * factor, n=m, axis=1) for f in (dT, dQ)]
    nodes = np.concatenate([[disk['hub_radius_m']], r, [disk['tip_radius_m']]])  # loads vanish at both ends, as in the solver
    pad = np.zeros((1, m))
    blade = [np.trapezoid(np.vstack([pad, f, pad]), nodes, axis=0) for f in lagged]
    psi = np.radians(disk['azimuth_deg'])
    total = [sum(np.interp((psi + 2 * math.pi * j / blades) % (2 * math.pi), psi, f, period=2 * math.pi) for j in range(blades))
             for f in blade]
    reduced = order[1] * omega * chord / (2 * W) if m > 2 else np.zeros_like(chord)
    return blade, total, reduced


def wake_field_analysis(spec, field, azimuth_steps=72, harmonics=3, unsteady='quasi_steady'):
    """The propeller in a wake field: blade and shaft loads around the revolution, their harmonics at the blade rate,
    and the local cavitation number over the disk (immersion varies with the blade position). `unsteady`: 'quasi_steady'
    (each blade position solved as steady) or 'sears' (the fluctuating loads lagged and attenuated by the Sears function
    of each section's reduced frequency)."""
    if unsteady not in ('quasi_steady', 'sears'):
        raise ValueError('The unsteady model must be quasi_steady or sears')
    from . import rotors
    spec = rotors.merged(spec)
    if spec['kind'] != 'marine':
        raise ValueError('The wake-field analysis needs a marine propeller')
    spec['inflow'] = {'resolved': True, 'azimuth_steps': int(azimuth_steps), 'wake_field': field}
    result = rotors.analyze(spec)
    built, rotor, fluid = rotors.build(spec)
    Z = int(rotor.blades)
    rotation = result['rotation']
    thrust = np.array([row['rotor_thrust_n'] for row in rotation])
    torque = np.array([row['rotor_torque_nm'] for row in rotation])
    blade = np.array([row['blade_thrust_n'] for row in rotation])
    reduced = None
    if unsteady == 'sears':
        disk = {**result['disk'], 'tip_radius_m': rotor.tip_radius_m}
        (blade_T, blade_Q), (thrust, torque), reduced = _sears_loads(disk, result['operating']['omega_rad_s'], Z)
        blade = blade_T
        rotation = [{**row, 'quasi_steady_blade_thrust_n': row['blade_thrust_n'], 'quasi_steady_rotor_thrust_n': row['rotor_thrust_n'],
                     'blade_thrust_n': float(blade_T[k]), 'blade_torque_nm': float(blade_Q[k]), 'rotor_thrust_n': float(thrust[k]),
                     'rotor_torque_nm': float(torque[k])} for k, row in enumerate(rotation)]
    m = thrust.size
    spectrum = lambda f: np.abs(np.fft.rfft(f)) * 2 / m  # noqa: E731  amplitude per harmonic of the shaft rate
    T_s, Q_s, B_s = spectrum(thrust), spectrum(torque), spectrum(blade)
    rows = [{'harmonic_of_shaft_rate': k * Z, 'thrust_amplitude_n': float(T_s[k * Z]), 'torque_amplitude_nm': float(Q_s[k * Z]),
             'thrust_amplitude_pct': float(T_s[k * Z] / abs(thrust.mean()) * 100), 'torque_amplitude_pct': float(Q_s[k * Z] / abs(torque.mean()) * 100)}
            for k in range(1, harmonics + 1) if k * Z < T_s.size]
    disk = result['disk']
    r = np.asarray(disk['r_over_R']) * rotor.tip_radius_m
    psi = np.radians(disk['azimuth_deg'])
    W = np.asarray(disk['relative_velocity_m_s'])
    depth = float((spec.get('marine') or {}).get('shaft_depth_m', 5.0))
    rho = fluid.density_kg_m3
    head = fluid.ambient_pressure_pa + rho * GRAVITY * (depth - r[:, None] * np.cos(psi[None, :])) - fluid.vapour_pressure_pa
    sigma = head / (0.5 * rho * W**2)
    i, k = np.unravel_index(np.argmin(sigma), sigma.shape)
    rps = result['operating']['rpm'] / 60
    summary = {'thrust_n': result['performance']['thrust_n'], 'torque_nm': result['performance']['torque_nm'],
               'blade_thrust_variation': float((blade.max() - blade.min()) / abs(blade.mean())) if abs(blade.mean()) > 1e-12 else None,
               'blade_rate_hz': Z * rps, 'blade_rate_thrust_amplitude_pct': rows[0]['thrust_amplitude_pct'] if rows else None,
               'blade_rate_torque_amplitude_pct': rows[0]['torque_amplitude_pct'] if rows else None,
               'single_blade_first_harmonic_pct': float(B_s[1] / abs(blade.mean()) * 100),
               'minimum_local_cavitation_number': float(sigma[i, k]), 'minimum_sigma_r_over_R': float(disk['r_over_R'][i]),
               'minimum_sigma_angle_deg': float(disk['azimuth_deg'][k]),
               'inflow_ratio_min': result['inflow']['speed_ratio_min'], 'inflow_ratio_max': result['inflow']['speed_ratio_max'],
               'unsteady_model': unsteady}
    if reduced is not None:
        probe = int(np.argmin(np.abs(np.asarray(disk['r_over_R']) - 0.7)))
        summary['reduced_frequency_shaft_rate_07R'] = float(reduced[probe])
        summary['reduced_frequency_blade_rate_07R'] = float(reduced[probe] * Z)
        summary['sears_attenuation_blade_rate_07R'] = float(abs(sears(reduced[probe] * Z)))
    return {'summary': summary, 'harmonics': rows, 'rotation': rotation,
            'sigma': {'r_over_R': disk['r_over_R'], 'azimuth_deg': disk['azimuth_deg'], 'values': sigma.tolist()},
            # local incidence over the disk and the steady lift of each station (cavitation extent, underwater noise)
            'sections': {'alpha_deg': np.asarray(disk['alpha_deg']).tolist(),
                         'station_alpha_deg': [st['alpha_deg'] for st in result['stations']][:len(disk['r_over_R'])],
                         'station_cl': [st['cl'] for st in result['stations']][:len(disk['r_over_R'])],
                         'rpm': result['operating']['rpm'], 'speed_of_sound_m_s': fluid.speed_of_sound_m_s},
            'warnings': result['warnings']}
