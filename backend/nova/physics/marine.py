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


def b_series_rotor(section, *, diameter_m, blades, area_ratio, pitch_ratio, hub_ratio=0.2, stations=25, pitch_deg=0.0):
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
    twist = np.degrees(np.arctan(pitch_ratio / (math.pi * x)))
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

def _resistance(table):
    rows = sorted((float(r['speed_m_s']), float(r['resistance_n'])) for r in table or [])
    if len(rows) < 2 or any(v <= 0 or R <= 0 for v, R in rows) or len({v for v, _ in rows}) != len(rows):
        raise ValueError('The resistance curve needs at least two points of positive, distinct speed and positive resistance')
    return np.array(rows)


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


def self_propulsion(spec, resistance, speeds=None, engine=None, model='bemt'):
    """Propeller–hull matching: at every ship speed the propeller speed that delivers the resistance divided by
    (1 − t) at the advance speed V_s (1 − w), with the open-water quantities, the delivered and brake power and the
    cavitation checks. `engine` {max_power_w, max_rpm, shaft_efficiency} adds the engine margin and the top speed.
    `model`: 'bemt' (the propeller's blade-element model) or 'bseries' (the Wageningen B-series polynomials of the
    same diameter, blade number, area and pitch ratio)."""
    if model not in ('bemt', 'bseries'):
        raise ValueError('The propeller model must be bemt or bseries')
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
    speeds = sorted(speeds) if speeds else np.linspace(curve[0, 0], curve[-1, 0], 8).tolist()
    if speeds[0] < curve[0, 0] - 1e-9 or speeds[-1] > curve[-1, 0] + 1e-9:
        raise ValueError('Speeds must lie within the resistance curve')
    rows, rpm, built_fluid = [], float(spec['operating'].get('rpm') or 100.0), []
    for Vs in speeds:
        R = float(np.interp(Vs, curve[:, 0], curve[:, 1]))
        required = R / (1 - t)
        VA = Vs * (1 - w)
        if model == 'bseries':
            if not built_fluid:
                built_fluid.append(rotors.build(spec)[2])
            found = _bseries_point(spec, built_fluid[0], VA, required)
            rpm = found['rpm']
            marine = found['marine']
            n = rpm / 60
            delivered = 2 * math.pi * n * found['torque_nm'] / eta_r
            rows.append(_row(Vs, R, required, VA, rpm, marine, delivered, shaft))
            continue
        result, previous = None, None
        for _ in range(20):  # secant step in log–log: thrust ≈ c n^p with p estimated from the last two points
            case = {**spec, 'operating': {'rpm': rpm, 'velocity_m_s': VA}}
            result = rotors.analyze(case)
            thrust = result['performance']['thrust_n']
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
    summary = {'wake_fraction': w, 'thrust_deduction': t, 'relative_rotative_efficiency': eta_r, 'hull_efficiency': (1 - t) / (1 - w),
               'shaft_efficiency': shaft, 'propeller_model': model}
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
    for r in rows:
        if r['keller_margin'] < 0:
            notes.append(f'{r["ship_speed_m_s"]:g} m/s: expanded area ratio below the Keller minimum')
            break
    return {'rows': rows, 'summary': summary, 'notes': notes}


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


def wake_field_analysis(spec, field, azimuth_steps=72, harmonics=3):
    """The propeller in a wake field: blade and shaft loads around the revolution, their harmonics at the blade rate,
    and the local cavitation number over the disk (immersion varies with the blade position)."""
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
               'blade_thrust_variation': result['performance']['blade_thrust_variation'],
               'blade_rate_hz': Z * rps, 'blade_rate_thrust_amplitude_pct': rows[0]['thrust_amplitude_pct'] if rows else None,
               'blade_rate_torque_amplitude_pct': rows[0]['torque_amplitude_pct'] if rows else None,
               'single_blade_first_harmonic_pct': float(B_s[1] / abs(blade.mean()) * 100),
               'minimum_local_cavitation_number': float(sigma[i, k]), 'minimum_sigma_r_over_R': float(disk['r_over_R'][i]),
               'minimum_sigma_angle_deg': float(disk['azimuth_deg'][k]),
               'inflow_ratio_min': result['inflow']['speed_ratio_min'], 'inflow_ratio_max': result['inflow']['speed_ratio_max']}
    return {'summary': summary, 'harmonics': rows, 'rotation': rotation,
            'sigma': {'r_over_R': disk['r_over_R'], 'azimuth_deg': disk['azimuth_deg'], 'values': sigma.tolist()},
            'warnings': result['warnings']}
