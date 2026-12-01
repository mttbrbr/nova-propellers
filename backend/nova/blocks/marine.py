"""Marine propeller blocks beyond the open-water point: propeller–hull matching (self-propulsion, speed–power curve,
engine margin) and the propeller in a ship wake field (blade-rate loads, local cavitation around the revolution)."""
import math

from nova.physics import bseries, marine, rotors


class MarineBlockError(ValueError):
    pass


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
        import numpy as np
        speeds = [r['ship_speed_m_s'] for r in rows]
        for key in ('rpm', 'J', 'KT', '10KQ', 'open_water_efficiency', 'delivered_power_w', 'brake_power_w', 'propulsive_efficiency',
                    'cavitation_number_07R', 'thrust_loading_tau_c', 'keller_margin', 'minimum_local_cavitation_number'):
            column = [r[key] for r in rows]
            if all(v is not None for v in column):  # the B-series has no sections: no local cavitation number
                values[f'design_{key}'] = float(np.interp(design, speeds, column))
        if values.get('max_power_w'):
            values['design_engine_margin_pct'] = (1 - values['design_brake_power_w'] / values['max_power_w']) * 100
    model = out['summary']['propeller_model']
    notes = [f'Self-propulsion: thrust R/(1 − t) at the advance speed V_s (1 − w) from the '
             f'{"Wageningen B-series polynomials" if model == "bseries" else "propeller BEMT"}, delivered power '
             '2πnQ/η_R, brake power through the shaft efficiency; w, t and η_R from the Hull & immersion block, constant with speed',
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
        out = marine.wake_field_analysis(args['spec'], field, int(config.get('azimuth_steps', 72)), int(config.get('harmonics', 3)))
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineBlockError(str(exc)) from exc
    notes = [f'Propeller in a wake field: {source}; scaled so its area-weighted mean is the advance speed of the operating point. '
             'Each annulus is solved at every blade position (quasi-steady, no unsteady lift lag); shaft-load harmonics at multiples '
             'of the blade rate; local cavitation number with the immersion at each blade position.', *out['warnings']]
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
