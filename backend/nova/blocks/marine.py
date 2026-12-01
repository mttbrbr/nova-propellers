"""Marine propeller blocks beyond the open-water point: propeller–hull matching (self-propulsion, speed–power curve,
engine margin) and the propeller in a ship wake field (blade-rate loads, local cavitation around the revolution)."""
from nova.physics import marine


class MarineBlockError(ValueError):
    pass


def self_propulsion(node, args):
    config = node.get('config', {})
    try:
        out = marine.self_propulsion(args['spec'], config.get('resistance'), config.get('speeds_m_s'), config.get('engine'))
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
            values[f'design_{key}'] = float(np.interp(design, speeds, [r[key] for r in rows]))
        if values.get('max_power_w'):
            values['design_engine_margin_pct'] = (1 - values['design_brake_power_w'] / values['max_power_w']) * 100
    notes = ['Self-propulsion: thrust R/(1 − t) at the advance speed V_s (1 − w) from the propeller BEMT, delivered power '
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
