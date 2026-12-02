"""Marine propeller blocks beyond the open-water point: propeller–hull matching (self-propulsion, speed–power curve,
engine margin) and the propeller in a ship wake field (blade-rate loads, local cavitation around the revolution)."""
import copy
import math

import numpy as np

from nova.physics import bseries, lifting_line, marine, rotors


class MarineBlockError(ValueError):
    pass


MODEL_NAMES = {'bseries': 'Wageningen B-series polynomials', 'bemt': 'propeller BEMT', 'lifting_line': 'propeller lifting line',
               'lifting_surface': 'propeller lifting surface (open-water table)'}


def self_propulsion(node, args):
    config = node.get('config', {})
    try:
        out = marine.self_propulsion(args['spec'], config.get('resistance'), config.get('speeds_m_s'), config.get('engine'),
                                     config.get('propeller_model', 'bemt'))
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineBlockError(str(exc)) from exc
    rows = out['rows']
    values = {**out['summary']}
    design = config.get('design_speed_m_s')
    if design is not None:
        if not rows[0]['ship_speed_m_s'] <= design <= rows[-1]['ship_speed_m_s']:
            raise MarineBlockError('design_speed_m_s must lie within the speeds')
        speeds = [r['ship_speed_m_s'] for r in rows]
        for key in ('rpm', 'J', 'KT', '10KQ', 'open_water_efficiency', 'delivered_power_w', 'brake_power_w', 'service_brake_power_w',
                    'propulsive_efficiency',
                    'cavitation_number_07R', 'thrust_loading_tau_c', 'keller_margin', 'minimum_local_cavitation_number'):
            column = [r[key] for r in rows]
            if all(v is not None for v in column):  # the B-series has no sections: no local cavitation number
                values[f'design_{key}'] = float(np.interp(design, speeds, column))
        if values.get('max_power_w'):
            values['design_engine_margin_pct'] = (1 - values['design_brake_power_w'] / values['max_power_w']) * 100
            values['design_service_load_pct'] = values['design_service_brake_power_w'] / values['max_power_w'] * 100
    model = out['summary']['propeller_model']
    notes = [f'Self-propulsion: thrust R/(1 − t) at the advance speed V_s (1 − w) from the '
             f'{MODEL_NAMES[model]}, delivered power '
             '2πnQ/η_R, brake power through the shaft efficiency; w, t and η_R from the Hull & immersion block, constant with speed; '
             f'service power with a {values["sea_margin_pct"]:g} % sea margin, service speed where it reaches '
             f'{values["service_rating_pct"]:g} % of the maximum engine power',
             *out['notes']]
    return {'table': {'kind': 'self_propulsion', 'rows': rows}, 'values': values, 'notes': notes}


def wake_field_analysis(node, args):
    config = node.get('config', {})
    model = config.get('model', 'parametric')
    try:
        if model == 'parametric':
            p = config.get('parametric') or {}
            field = marine.parametric_wake(p.get('peak_deficit', 0.4), p.get('peak_width_deg', 35.0), p.get('radial_decay', 1.0))
            source = (f'parametric wake shape (peak deficit {p.get("peak_deficit", 0.4):g} at top dead centre, width '
                      f'{p.get("peak_width_deg", 35.0):g}°): a shape for studies, not a measured field')
        elif model == 'table':
            field = config.get('field')
            source = 'wake field from the table given in the block'
        else:
            raise ValueError('model must be parametric or table')
        unsteady = config.get('unsteady', 'quasi_steady')
        out = marine.wake_field_analysis(args['spec'], field, int(config.get('azimuth_steps', 72)), int(config.get('harmonics', 3)),
                                         unsteady)
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineBlockError(str(exc)) from exc
    notes = [f'Propeller in a wake field: {source}; scaled so its area-weighted mean is the advance speed of the operating point. '
             + ('Each annulus is solved at every blade position (quasi-steady), then every shaft-rate harmonic of the load per metre '
                'is multiplied by the Sears function of its reduced frequency (Sears 1941: lift lag and attenuation of a convected '
                'gust, applied to the whole fluctuating load, without blade-to-blade interaction); '
                if unsteady == 'sears' else 'Each annulus is solved at every blade position (quasi-steady, no unsteady lift lag); ')
             + 'shaft-load harmonics at multiples of the blade rate; local cavitation number with the immersion at each blade position.',
             *out['warnings']]
    return {'table': {'kind': 'wake_rotation', 'rows': out['rotation']}, 'values': out['summary'],
            'harmonics': {'kind': 'harmonics', 'rows': out['harmonics']}, 'notes': notes}


def _geometry(spec):
    spec = rotors.merged(spec)
    if spec['kind'] != 'marine':
        raise MarineBlockError('The B-series blocks need a marine propeller')
    g = spec['geometry']
    return spec, float(g['diameter_m']), int(g['blades']), float(g['area_ratio']), float(g['pitch_ratio'])


def bseries_propeller(node, args):
    """Open-water diagram of the Wageningen B-series propeller with the geometry of the rotor block, beside the BEMT of
    the same propeller, and both at the operating point."""
    config = node.get('config', {})
    try:
        spec, D, Z, ear, pd = _geometry(args['spec'])
        curve = bseries.open_water(pd, ear, Z, int(config.get('points', 21)))
        result = rotors.analyze(spec)
        rpm, VA = result['operating']['rpm'], result['operating']['velocity_m_s']
        J = VA / (rpm / 60 * D)
        series = bseries.point(J, pd, ear, Z)
    except (ValueError, KeyError) as exc:
        raise MarineBlockError(str(exc)) from exc
    bemt = result['marine'] if 'marine' in result else result['coefficients']
    rows = []
    for row in curve:  # BEMT at the same advance ratios
        if row['J'] <= 0:
            rows.append({**row, 'KT_bemt': None, '10KQ_bemt': None, 'open_water_efficiency_bemt': None})
            continue
        case = {**spec, 'operating': {'rpm': rpm, 'advance_ratio': row['J']}}
        c = rotors.analyze(case)['coefficients']
        rows.append({**row, 'KT_bemt': c['KT'], '10KQ_bemt': 10 * c['KQ'], 'open_water_efficiency_bemt': c.get('efficiency')})
    eta_bemt = bemt.get('open_water_efficiency') or bemt.get('efficiency')
    values = {'J': J, 'KT_bseries': series['KT'], '10KQ_bseries': series['10KQ'], 'open_water_efficiency_bseries': series['open_water_efficiency'],
              'KT_bemt': bemt['KT'], '10KQ_bemt': 10 * bemt['KQ'], 'open_water_efficiency_bemt': eta_bemt,
              'open_water_efficiency_difference_pct': (eta_bemt / series['open_water_efficiency'] - 1) * 100 if eta_bemt else None,
              'zero_thrust_J': curve[-1]['J']}
    notes = [f'B{Z}-{round(ear * 100)} at P/D {pd:g}: {bseries.REFERENCE}; regression range Z 2–7, A_E/A_0 0.30–1.05, P/D 0.5–1.4. '
             'The BEMT columns are the same propeller with its section polars.']
    return {'table': {'kind': 'open_water', 'rows': rows}, 'values': values, 'notes': notes}


def bseries_optimum(node, args):
    """Pitch ratio of the highest open-water efficiency for the thrust, advance speed and diameter given (the rotor
    speed follows), with the Keller area check at the shaft immersion of the Hull & immersion block."""
    config = node.get('config', {})
    try:
        spec, D, Z, ear, _ = _geometry(args['spec'])
        D = float(config.get('diameter_m') or D)
        _, _, fluid = rotors.build(spec)
        VA = float(config.get('advance_speed_m_s') or rotors.analyze(spec)['operating']['velocity_m_s'])
        thrust = float(config['thrust_n'])
        best = bseries.optimum_pitch(thrust, VA, D, ear, Z, fluid.density_kg_m3)
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineBlockError(str(exc)) from exc
    m = spec.get('marine') or {}
    static = fluid.ambient_pressure_pa + fluid.density_kg_m3 * 9.80665 * float(m.get('shaft_depth_m', 5.0)) - fluid.vapour_pressure_pa
    keller = (1.3 + 0.3 * Z) * thrust / (static * D**2) + float(m.get('keller_k', 0.2))
    values = {**{k: v for k, v in best.items() if isinstance(v, float)}, 'diameter_m': D, 'keller_minimum_area_ratio': keller,
              'keller_margin': ear - keller}
    notes = [f'Optimum pitch of B{Z}-{round(ear * 100)} at K_T/J² = {best["kt_over_j2"]:.4g} ({bseries.REFERENCE}).',
             *(['The expanded area ratio is below the Keller minimum: raise A_E/A_0 and repeat'] if ear < keller else [])]
    if not math.isfinite(best['rpm']):
        raise MarineBlockError('No finite rotor speed')
    return {'values': values, 'notes': notes}


def lifting_line_design(node, args):
    """Optimum propeller by the lifting line: the circulation that delivers the thrust with the least torque (Lerbs–Betz
    optimum, Coney's variational method), the pitch distribution that realises it with the chord and sections of the
    rotor, and the rotor specification with that pitch (for the solver, the self-propulsion and the structure)."""
    config = node.get('config', {})
    try:
        spec, rotor, fluid = rotors.build(args['spec'])
        if spec['kind'] not in ('marine', 'propeller'):
            raise ValueError('The lifting-line design applies to propellers')
        V, rpm = rotors.resolve_operating(spec, rotor)
        V = float(config.get('advance_speed_m_s') or V)
        rpm = float(config.get('rpm') or rpm)
        thrust = config.get('thrust_n')
        if thrust is None:
            raise ValueError('Give the thrust to deliver (thrust_n)')
        solution, blade, cd, ideal = lifting_line.design_rotor(rotor, fluid, thrust_n=float(thrust), advance_speed_m_s=V, rpm=rpm,
                                                               panels=int(config.get('panels', 20)),
                                                               wake_profile=config.get('wake_profile'))
    except (ValueError, KeyError, TypeError, np.linalg.LinAlgError) as exc:
        raise MarineBlockError(str(exc)) from exc
    rho, R = fluid.density_kg_m3, rotor.tip_radius_m
    n, D = rpm / 60, 2 * R
    T, Q = solution['thrust_n'], solution['torque_nm']
    omega = solution['omega_rad_s']
    rc = solution['radius_m']
    x = rc / R
    CT = T / (0.5 * rho * math.pi * R**2 * V**2)
    values = {'J': V / (n * D), 'KT': T / (rho * n**2 * D**4), 'KQ': Q / (rho * n**2 * D**5), '10KQ': 10 * Q / (rho * n**2 * D**5),
              'open_water_efficiency': T * V / (Q * omega), 'ideal_efficiency': ideal['thrust_n'] * V / (ideal['torque_nm'] * omega),
              'actuator_disk_efficiency': 2 / (1 + math.sqrt(1 + CT)), 'thrust_loading_CT': CT, 'thrust_n': T, 'torque_nm': Q,
              'delivered_power_w': Q * omega, 'rpm': rpm, 'advance_speed_m_s': V,
              'design_pitch_ratio_07R': float(np.interp(0.7, x, blade['pitch_ratio'])),
              'max_design_lift_coefficient': float(np.max(blade['cl_design'])), 'converged': bool(solution['converged'])}
    sigma = None
    if spec['kind'] == 'marine' and fluid.vapour_pressure_pa is not None:
        depth = float((spec.get('marine') or {}).get('shaft_depth_m', 5.0))
        head = fluid.ambient_pressure_pa + rho * 9.80665 * (depth - rc) - fluid.vapour_pressure_pa
        sigma = head / (0.5 * rho * solution['relative_velocity_m_s'] ** 2)
        values['minimum_local_cavitation_number'] = float(np.min(sigma))
    rows = [{'r_over_R': float(x[i]), 'circulation_G': float(solution['circulation_m2_s'][i] / (2 * math.pi * R * V)),
             'circulation_m2_s': float(solution['circulation_m2_s'][i]), 'beta_i_deg': float(np.degrees(solution['beta_i_rad'][i])),
             'beta_deg': float(np.degrees(np.arctan2(V, omega * rc[i]))), 'ua_over_V': float(solution['ua_m_s'][i] / V),
             'ut_over_V': float(solution['ut_m_s'][i] / V), 'cl_design': float(blade['cl_design'][i]), 'cd': float(cd[i]),
             'alpha_deg': float(blade['alpha_deg'][i]), 'pitch_angle_deg': float(blade['pitch_angle_deg'][i]),
             'pitch_ratio': float(blade['pitch_ratio'][i]), 'chord_m': float(np.interp(rc[i], rotor.radius_m, rotor.chord_m)),
             **({'local_cavitation_number': float(sigma[i])} if sigma is not None else {})} for i in range(x.size)]
    designed = copy.deepcopy(spec)
    if spec['kind'] == 'marine':
        distribution = [{'r_over_R': r['r_over_R'], 'pitch_ratio': r['pitch_ratio']} for r in rows]
        designed['geometry'] = {**designed['geometry'], 'pitch_distribution': distribution,
                                'pitch_ratio': min(max(values['design_pitch_ratio_07R'], 0.5), 1.4)}
    else:
        designed['geometry'] = {**designed['geometry'], 'r_over_R': x.tolist(),
                                'twist_deg': (blade['pitch_angle_deg'] - float(designed['geometry'].get('pitch_deg', 0))).tolist()}
    designed['operating'] = {'rpm': rpm, 'velocity_m_s': V}
    notes = [f'Lifting-line optimum (Lerbs–Betz, Coney\'s variational method; Wrench induction factors, {len(rows)} panels, wake '
             'aligned with the induced flow, free hub): circulation for the thrust with the least torque, pitch from the design lift '
             'coefficient of each section. Lifting-surface corrections to camber and pitch are not applied: check the blade with '
             'the solver before manufacture.',
             f'Efficiency {values["open_water_efficiency"]:.3f} with section drag, {values["ideal_efficiency"]:.3f} inviscid, '
             f'{values["actuator_disk_efficiency"]:.3f} for the actuator disk at the same loading.']
    if not solution['converged']:
        notes.append('The wake alignment did not converge: the last iterate is reported')
    if values['max_design_lift_coefficient'] > 0.6:
        notes.append('Design lift coefficients above 0.6: wider blades lower the loading per section and the cavitation risk')
    return {'table': {'kind': 'lifting_line', 'rows': rows}, 'values': values, 'spec': designed, 'notes': notes}


def engine_matching(node, args):
    """Propeller–engine diagram: trial and heavy-running propeller curves, the engine torque limit, the light running
    margin at the service power and the torque margin of the engine in service."""
    config = node.get('config', {})
    try:
        out = marine.engine_matching(args['spec'], config.get('resistance'), config.get('speeds_m_s'), config.get('engine'),
                                     config.get('propeller_model', 'bemt'), float(config.get('service_resistance_pct', 15.0)),
                                     float(config.get('required_light_running_margin_pct', 5.0)))
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineBlockError(str(exc)) from exc
    notes = [f'Propeller–engine diagram ({MODEL_NAMES[out["summary"]["propeller_model"]]}): brake power against shaft speed in trial '
             f'and with the resistance raised by {out["summary"]["service_resistance_pct"]:g} % (heavy running); light running margin '
             'at the engine service power; engine envelope simplified to the maximum (MCR) torque up to the rated speed.', *out['notes']]
    return {'table': {'kind': 'engine_matching', 'rows': out['rows']},
            'values': {k: v for k, v in out['summary'].items() if isinstance(v, (int, float)) and v is not None}, 'notes': notes}
