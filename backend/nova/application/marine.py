"""Marine project sections: hull (System), propulsion and engine (Power), wake and cavitation (Dynamics).

One ``marine`` record per simulation (version) holds the hull resistance and interaction coefficients, the engine and
the propeller model of the propulsion, and the wake field. The propeller is the marine rotor specification of the
version (the Rotor section). Runs are fast and not stored. ``workflow`` turns the sections into a block workflow with
an optimiser already connected, so that any section value can become a design variable.
"""
import copy

from nova.blocks import marine as marine_blocks
from nova.blocks.catalog import BLOCKS
from nova.physics import bseries, marine, rotors


class MarineServiceError(ValueError):
    pass


def default():
    propulsion = copy.deepcopy(BLOCKS['self_propulsion']['defaults'])
    wake = copy.deepcopy(BLOCKS['wake_field_analysis']['defaults'])
    hull = copy.deepcopy(rotors.DEFAULTS['marine']['marine'])
    return {'hull': {'resistance': propulsion.pop('resistance'), 'wake_fraction': hull['wake_fraction'],
                     'thrust_deduction': hull['thrust_deduction'], 'relative_rotative_efficiency': hull['relative_rotative_efficiency'],
                     'shaft_depth_m': hull['shaft_depth_m'], 'keller_k': hull['keller_k'], 'resistance_model': 'table'},
            'propulsion': propulsion, 'wake': wake}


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
