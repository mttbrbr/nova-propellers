"""Marine project sections: hull (System), propulsion and engine (Power), wake and cavitation (Dynamics), underwater
radiated noise (Acoustics).

One ``marine`` record per simulation (version) holds the hull resistance and interaction coefficients, the engine and
the propeller model of the propulsion, and the wake field. The propeller is the marine rotor specification of the
version (the Rotor section). Runs are fast and not stored. ``workflow`` turns the sections into a block workflow with
an optimiser already connected, so that any section value can become a design variable.
"""
import copy
import math

import numpy as np

from nova.blocks import marine as marine_blocks
from nova.blocks.catalog import BLOCKS
from nova.physics import bseries, marine, rotors, underwater_noise


class MarineServiceError(ValueError):
    pass


ACOUSTICS = {'thickness_ratio': 0.06, 'brown_k_db': 163.0, 'distance_m': 1000.0, 'ices_reference': True}


def default():
    propulsion = copy.deepcopy(BLOCKS['self_propulsion']['defaults'])
    wake = copy.deepcopy(BLOCKS['wake_field_analysis']['defaults'])
    hull = copy.deepcopy(rotors.DEFAULTS['marine']['marine'])
    return {'hull': {'resistance': propulsion.pop('resistance'), 'wake_fraction': hull['wake_fraction'],
                     'thrust_deduction': hull['thrust_deduction'], 'relative_rotative_efficiency': hull['relative_rotative_efficiency'],
                     'shaft_depth_m': hull['shaft_depth_m'], 'keller_k': hull['keller_k'], 'resistance_model': 'table'},
            'propulsion': propulsion, 'wake': wake, 'acoustics': dict(ACOUSTICS)}


def spec_with_hull(spec, config):
    spec = rotors.merged(spec)
    if spec['kind'] != 'marine':
        raise MarineServiceError('The marine sections need a marine propeller version')
    hull = config.get('hull') or {}
    spec['marine'] = {**spec.get('marine', {}), **{k: hull[k] for k in ('wake_fraction', 'thrust_deduction', 'relative_rotative_efficiency',
                                                                          'shaft_depth_m', 'keller_k') if k in hull}}
    return spec


def propulsion(spec, config):
    """Self-propulsion with the chosen propeller model, plus the B-series comparison of the propeller when it lies in
    the series' range."""
    spec = spec_with_hull(spec, config)
    hull, p = config.get('hull') or {}, config.get('propulsion') or {}
    try:
        out = marine_blocks.self_propulsion({'config': {**p, 'resistance': hull.get('resistance')}}, {'spec': spec})
    except (marine_blocks.MarineBlockError, ValueError) as exc:
        raise MarineServiceError(str(exc)) from exc
    comparison, notes = None, list(out['notes'])
    diagram = None
    engine = p.get('engine') or {}
    if engine.get('max_power_w') and engine.get('max_rpm'):
        try:  # the trial curve is the one just computed; only the heavy-running curve is added
            trial = {'rows': out['table']['rows'], 'notes': []}
            matched = marine.engine_matching(spec, hull.get('resistance'), [r['ship_speed_m_s'] for r in trial['rows']], engine,
                                             p.get('propeller_model', 'bemt'), float(p.get('service_resistance_pct', 15.0)),
                                             float(p.get('required_light_running_margin_pct', 5.0)), trial=trial)
            diagram = {'rows': matched['rows'], 'values': matched['summary']}
            notes += matched['notes']
        except ValueError as exc:
            notes.append(f'No propeller–engine diagram: {exc}')
    try:
        comparison = marine_blocks.bseries_propeller({'config': {'points': 17}}, {'spec': spec})
    except (marine_blocks.MarineBlockError, bseries.BSeriesError, ValueError) as exc:
        notes.append(f'No B-series comparison: {exc}')
    return {'rows': out['table']['rows'], 'values': out['values'], 'notes': notes, 'engine_diagram': diagram,
            'open_water': comparison and {'rows': comparison['table']['rows'], 'values': comparison['values']}}


def wake(spec, config):
    spec = spec_with_hull(spec, config)
    try:
        out = marine_blocks.wake_field_analysis({'config': config.get('wake') or {}}, {'spec': spec})
    except (marine_blocks.MarineBlockError, ValueError) as exc:
        raise MarineServiceError(str(exc)) from exc
    return {'values': out['values'], 'harmonics': out['harmonics']['rows'], 'rotation': out['table']['rows'], 'notes': out['notes'],
            'field': marine.parametric_wake(**{k: v for k, v in ((config.get('wake') or {}).get('parametric') or {}).items()})
            if (config.get('wake') or {}).get('model', 'parametric') == 'parametric' else (config.get('wake') or {}).get('field')}


def _number(group, key, lo, hi, label):
    try:
        value = float(group.get(key))
    except (TypeError, ValueError) as exc:
        raise MarineServiceError(f'{label} must be a number') from exc
    if not (math.isfinite(value) and lo <= value <= hi):
        raise MarineServiceError(f'{label} must be within {lo:g}–{hi:g}')
    return value


def acoustics(spec, config):
    """Underwater radiated noise of the propeller in the wake of Dynamics at the operating point of the version: where
    the blades cavitate over the revolution, the broadband cavitation noise (Brown) and the blade-rate tones from the
    unsteady shaft thrust, against the ICES CRR 209 limit and with distance (see nova.physics.underwater_noise)."""
    spec = spec_with_hull(spec, config)
    a = {**ACOUSTICS, **(config.get('acoustics') or {})}
    t_c = _number(a, 'thickness_ratio', 0.005, 0.3, 'Blade thickness t/c')
    k_db = _number(a, 'brown_k_db', 140.0, 180.0, "Brown's constant K")
    distance = _number(a, 'distance_m', 1.0, 100000.0, 'Receiver distance')
    w = {**BLOCKS['wake_field_analysis']['defaults'], **(config.get('wake') or {})}
    try:
        if w.get('model', 'parametric') == 'table':
            field = w.get('field')
            if not field:
                raise MarineServiceError('Give the measured wake field in the Dynamics section or use the parametric shape')
            wake_source = 'measured wake field (Dynamics)'
        else:
            p = w.get('parametric') or {}
            field = marine.parametric_wake(p.get('peak_deficit', 0.4), p.get('peak_width_deg', 35.0), p.get('radial_decay', 1.0))
            wake_source = 'parametric wake shape (Dynamics)'
        out = marine.wake_field_analysis(spec, field, int(w.get('azimuth_steps', 72)), 3, w.get('unsteady', 'quasi_steady'))
    except (ValueError, KeyError, TypeError) as exc:
        raise MarineServiceError(str(exc)) from exc
    g = spec['geometry']
    D, Z = float(g['diameter_m']), int(g['blades'])
    sections = out['sections']
    n = float(sections['rpm']) / 60
    c = float(sections['speed_of_sound_m_s'] or 1500.0)
    sigma = out['sigma']
    cav = underwater_noise.cavitation_map(sigma['r_over_R'], sigma['azimuth_deg'], sigma['values'], sections['alpha_deg'],
                                          [x if x is not None else 0.0 for x in sections['station_alpha_deg']],
                                          [x if x is not None else 0.0 for x in sections['station_cl']], t_c)
    f = underwater_noise.BANDS_HZ
    lo, hi = underwater_noise.BROWN_RANGE_HZ
    inside = (f >= lo * 0.999) & (f <= hi * 1.001)
    density = underwater_noise.brown_spectral_density(f, Z, D, n, cav['area_ratio'], k_db)
    cavitation = np.where(inside, underwater_noise.band_level(density, f), -np.inf)
    tones = []
    for row in out['harmonics']:
        freq = row['harmonic_of_shaft_rate'] * n
        level = underwater_noise.dipole_tone(row['thrust_amplitude_n'], freq, c)
        if level is not None:
            tones.append({'harmonic': row['harmonic_of_shaft_rate'] // Z, 'frequency_hz': freq, 'thrust_amplitude_n': row['thrust_amplitude_n'],
                          'level_db': level})
    tonal = np.full(f.shape, -np.inf)
    for tone in tones:  # each tone into its decidecade band
        k = int(np.argmin(np.abs(np.log10(f) - math.log10(tone['frequency_hz']))))
        if abs(math.log10(f[k] / tone['frequency_hz'])) <= 0.051:
            tonal[k] = underwater_noise.db_sum([tonal[k], tone['level_db']]) if np.isfinite(tonal[k]) else tone['level_db']
    total = np.array([underwater_noise.db_sum([x, y]) if (np.isfinite(x) or np.isfinite(y)) else -np.inf for x, y in zip(cavitation, tonal)])
    limit = underwater_noise.band_level(underwater_noise.ices_limit(f), f)
    over = total - limit
    worst = int(np.argmax(np.where(np.isfinite(over), over, -np.inf))) if np.isfinite(over).any() else None
    absorption = underwater_noise.thorp_db_per_km(f)

    def received(r):
        return underwater_noise.db_sum(total - 20 * math.log10(r) - absorption * r / 1000)
    finite = lambda x: float(x) if np.isfinite(x) else None  # noqa: E731
    spectrum = [{'frequency_hz': float(fc), 'cavitation_db': finite(cv), 'tonal_db': finite(tn), 'total_db': finite(tt),
                 'ices_limit_db': float(li), 'at_receiver_db': finite(tt - 20 * math.log10(distance) - ab * distance / 1000)}
                for fc, cv, tn, tt, li, ab in zip(f, cavitation, tonal, total, limit, absorption)]
    broadband = underwater_noise.db_sum(cavitation)
    source = underwater_noise.db_sum(total)
    by_distance = [{'distance_m': float(r), 'level_db': received(r)} for r in np.logspace(0, 4.5, 28)] if source is not None else []
    cavitating_rows = [e for e in cav['extent'] if e['r_inner_over_R'] is not None]
    values = {'source_level_db': source, 'broadband_source_level_db': broadband,
              'blade_rate_tone_db': tones[0]['level_db'] if tones else None, 'blade_rate_hz': Z * n, 'rpm': n * 60,
              'cavitating_area_pct': cav['area_ratio'] * 100, 'inception_margin': cav['inception_margin'],
              'minimum_local_cavitation_number': out['summary']['minimum_local_cavitation_number'],
              'over_ices_db': finite(over[worst]) if worst is not None else None,
              'over_ices_frequency_hz': float(f[worst]) if worst is not None else None,
              'receiver_distance_m': distance, 'at_receiver_db': received(distance) if source is not None else None,
              'cavitating_sector_deg': 360.0 * len(cavitating_rows) / max(len(cav['extent']), 1),
              'cavitation_outer_r_over_R': max((e['r_outer_over_R'] for e in cavitating_rows), default=None),
              'cavitation_inner_r_over_R': min((e['r_inner_over_R'] for e in cavitating_rows), default=None),
              'thickness_ratio': t_c, 'blade_rate_thrust_amplitude_pct': out['summary']['blade_rate_thrust_amplitude_pct']}
    notes = [f'Propeller in the {wake_source} at {n * 60:.4g} rpm (J {spec["operating"].get("advance_ratio", float("nan")):.3g}), shaft '
             f'immersion {spec["marine"].get("shaft_depth_m", 5.0):g} m (System).',
             'Sheet cavitation where σ < −Cp,min, with −Cp,min = (1 + t/c + |C_L|/4)² − 1 (thin aerofoil: elliptic thickness, '
             f'uniform-load mean line), t/c {t_c:g} at every radius; cavitating area {cav["area_ratio"] * 100:.3g} % of the disk.',
             f'Broadband cavitation noise: Brown (1977) with K = {k_db:g} dB, 100 Hz–10 kHz, the upper bound of the measured '
             'spectra (Ekinci et al. 2010; Fujiyama and Nakashima 2017).',
             'Blade-rate tones: the shaft-thrust harmonics as a compact axial dipole (level on the axis).',
             'Source levels of an equivalent monopole in free field, dB re 1 µPa at 1 m; with distance: spherical spreading and the '
             'absorption of Thorp (1967). Not included: noise without cavitation (broadband), tip-vortex cavitation, the free '
             "surface (Lloyd's mirror), machinery and hull.", *out['warnings']]
    if not cav['area_ratio']:
        notes.insert(2, f'No sheet cavitation at this operating point (inception margin {cav["inception_margin"]:.3g}): '
                        'the broadband cavitation noise is not there; only the tones are computed.')
    return {'values': values, 'spectrum': spectrum, 'tones': tones, 'by_distance': by_distance,
            'cavitation': {'r_over_R': sigma['r_over_R'], 'azimuth_deg': sigma['azimuth_deg'],
                           'cavitating': cav['cavitating'].astype(int).tolist(), 'extent': cav['extent'],
                           'sigma': sigma['values'], 'cp_min': cav['cp_min'].tolist()},
            'ices_reference': bool(a.get('ices_reference', True)), 'notes': notes}


def workflow(spec, config, objective='design_brake_power_w'):
    """The sections as a block workflow: the version's propeller, hull and propulsion, with a design optimiser on the pitch
    ratio (min design brake power, Keller and engine margins as hard checks). Every block setting can then be made a
    variable in the optimiser."""
    spec = spec_with_hull(spec, config)
    hull, p = config.get('hull') or {}, config.get('propulsion') or {}

    def node(id, type, cfg, x, y):
        return {'id': id, 'type': type, 'config': cfg, 'position': {'x': x, 'y': y}}

    def edge(a, ap, b, bp):
        return {'source': a, 'source_port': ap, 'target': b, 'target_port': bp}
    rotor_config = {'geometry': spec['geometry'], 'section': spec['section'], 'method': spec.get('method', 'bemt'), 'bindings': {}}
    nodes = [
        node('rotor', 'rotor_marine', rotor_config, 0, 0),
        node('operating', 'operating_point', {'fluid': spec['fluid'], 'operating': spec['operating']}, 280, 0),
        node('hull', 'marine_conditions', spec['marine'], 560, 0),
        node('optimiser', 'design_optimizer', {
            'variables': [{'path': 'geometry.pitch_ratio', 'min': 0.6, 'max': 1.3}],
            'objectives': [{'expression': objective, 'sense': 'minimize', 'weight': 1.0}],
            'checks': [{'quantity': 'design_keller_margin', 'operator': '>=', 'value': 0.0, 'severity': 'hard', 'label': 'Keller margin'}],
            'method': 'cobyla', 'max_evaluations': 40}, 840, 0),
        node('propulsion', 'self_propulsion', {**p, 'resistance': hull.get('resistance')}, 1120, 0),
        node('report', 'report', {'title': 'Marine propulsion optimisation'}, 1400, 0),
    ]
    edges = [edge('rotor', 'spec', 'operating', 'spec'), edge('operating', 'spec', 'hull', 'spec'), edge('hull', 'spec', 'optimiser', 'spec'),
             edge('optimiser', 'spec', 'propulsion', 'spec'), edge('propulsion', 'values', 'report', 'a'),
             edge('propulsion', 'table', 'report', 'b')]
    return {'schema_version': 2, 'kind': 'blocks', 'name': 'Marine propulsion optimisation', 'nodes': nodes, 'edges': edges}


def apply_optimum(spec, config, block_settings, optimum_spec):
    """The marine record with the optimum of its workflow: hull and propulsion settings in the record, the propeller
    geometry as changes to the version's rotor (applied in the Design flow)."""
    from nova.application import optimum

    def propulsion(cfg, path, value):
        if path == 'resistance' or path.startswith('resistance.'):
            optimum.set_path(cfg.setdefault('hull', {}), path, value)
        else:
            optimum.set_path(cfg.setdefault('propulsion', {}), path, value)
    config, applied, skipped = optimum.apply_settings(config, block_settings, {'hull': 'hull', 'propulsion': propulsion})
    return {'config': config, 'applied': applied, 'skipped': skipped, 'spec_changes': optimum.spec_changes(spec, optimum_spec), 'notes': []}
