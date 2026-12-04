"""Blade layup (2-D section properties) and CalculiX shell modes (phase 4)."""
import math
import re

import numpy as np

from nova.adapters import openfast_structure as st
from nova.physics import rotors
from nova.physics.section_properties import SectionError, properties, solid_properties


class FemError(ValueError):
    pass


MATERIAL_KEYS = ('E_pa', 'G_pa', 'density_kg_m3', 'thickness_m')


def _material(config, key, extra=()):
    item = config.get(key)
    if not isinstance(item, dict):
        raise FemError(f'{key} must be an object with {", ".join(MATERIAL_KEYS + tuple(extra))}')
    for k in MATERIAL_KEYS + tuple(extra):
        v = item.get(k)
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) or v < 0:
            raise FemError(f'{key}.{k} must be a non-negative number')
    if item['E_pa'] <= 0 or item['G_pa'] <= 0:
        raise FemError(f'{key}: moduli must be positive')
    return dict(item)


def _airfoil(config, rotor):
    code = str(config.get('airfoil', 'auto'))
    if code != 'auto':
        return code
    name = rotor.section.name
    match = re.search(r'NACA\s*(\d{4})\b', name)
    if match:
        return match[1]
    thickness = max(6, min(40, round(float(rotor.section.thickness or 0.18) * 100)))
    return f'44{thickness:02d}'


def blade_layup(node, args):
    config = node.get('config', {})
    spec = rotors.merged(args['spec'])
    built, rotor, _ = rotors.build(spec)
    if built['kind'] not in ('hawt', 'propeller', 'marine'):
        raise FemError('The blade layup applies to axial rotors (HAWT, air and marine propellers)')
    construction = config.get('construction', 'thin_wall')
    if construction not in ('thin_wall', 'solid', 'composite'):
        raise FemError('construction must be thin_wall, solid or composite')
    composite = None
    if construction == 'composite':
        from nova.physics.layup import Layup, LayupError
        definition = {k: config.get(k) for k in ('materials', 'components', 'shear_webs')}
        try:
            composite = Layup(definition)
        except LayupError as exc:
            raise FemError(str(exc)) from exc
        shell, cap, webs = None, None, []
    elif construction == 'solid':
        solid = dict(config.get('solid') or {})
        for key in ('E_pa', 'G_pa', 'density_kg_m3'):
            if isinstance(solid.get(key), bool) or not isinstance(solid.get(key), (int, float)) or solid[key] <= 0:
                raise FemError(f'solid.{key} must be a positive number')
        for key in ('allowable_pa', 'fatigue_strength_pa', 'tensile_pa'):  # optional strengths for the stress checks
            if solid.get(key) is not None and (isinstance(solid[key], bool) or not isinstance(solid[key], (int, float)) or solid[key] <= 0):
                raise FemError(f'solid.{key} must be a positive number or empty')
        shell, cap, webs = None, None, []
    else:
        shell = _material(config, 'shell')
        cap = _material(config, 'spar_cap', ('centre', 'width', 'tip_thickness_m')) if config.get('spar_cap') else None
        webs = [_material({'w': w}, 'w', ('position',)) for w in config.get('webs') or []]
    count = config.get('stations', 11)
    if type(count) is not int or not 3 <= count <= 41:
        raise FemError('stations must be an integer in 3–41')
    root_cylinder = float(config.get('root_cylinder_fraction', 0.0))
    transition = float(config.get('transition_fraction', 0.15))
    root_diameter = config.get('root_diameter_m')
    pitch_axis = float(config.get('pitch_axis', 0.25))
    hub, tip = float(rotor.hub_radius_m), float(rotor.tip_radius_m)
    length = tip - hub
    code = _airfoil(config, rotor)
    radius, chord, twist = np.asarray(rotor.radius_m), np.asarray(rotor.chord_m), np.asarray(rotor.twist_deg) + float(rotor.pitch_deg)
    rows, sections, layup_stations = [], [], []
    for x in np.linspace(0.0, 1.0, count):
        r = hub + x * length
        c = float(np.interp(r, radius, chord))
        blend = 1.0 if x >= root_cylinder + transition else (0.0 if x <= root_cylinder else (x - root_cylinder) / transition)
        if blend < 1 and root_diameter is not None:
            c = blend * c + (1 - blend) * float(root_diameter)
        local_cap = None
        if cap:
            local_cap = {**cap, 'thickness_m': cap['thickness_m'] + x * (cap['tip_thickness_m'] - cap['thickness_m'])}
        try:
            if construction == 'solid':
                p = solid_properties(c, code, material=solid, blend=blend)
            elif composite is not None:
                region, station_webs = composite.station(float(x), c)
                p = properties(c, code, region=region, webs=station_webs, blend=blend)
            else:
                p = properties(c, code, shell=shell, spar_cap=local_cap, webs=webs, blend=blend)
        except (SectionError, ValueError) as exc:
            raise FemError(f'Station {x:.2f}: {exc}') from exc
        by_material = p.pop('mass_by_material_kg_m', {}) or {}
        aero = float(np.interp(r, radius, twist))
        sections.append({'fraction': float(x), 'radius_m': r, 'chord_m': c, 'blend': blend, **{k: v for k, v in p.items() if k != 'cells'},
                         **{f'mass_{name}_kg_m': value for name, value in by_material.items()}})
        rows.append({'span_fraction': float(x), 'mass_per_length_kg_m': p['mass_kg_m'], 'flap_stiffness_nm2': p['EI_flap_nm2'],
                     'edge_stiffness_nm2': p['EI_edge_nm2'], 'structural_twist_deg': aero + p['principal_angle_deg'],
                     'axial_stiffness_n': p['EA_n'], 'torsional_stiffness_nm2': p['GJ_nm2'], 'edge_shear_stiffness_n': p['GA_edge_n'],
                     'flap_shear_stiffness_n': p['GA_flap_n'], 'torsional_inertia_kg_m': p['torsional_inertia_kg_m'],
                     'flap_inertia_kg_m': p['flap_inertia_kg_m'], 'edge_inertia_kg_m': p['edge_inertia_kg_m'], 'cm_offset_m': p['cm_offset_m'],
                     'elastic_axis_offset_m': p['elastic_centre_m'][0] - 0.25 * c})
        layup_stations.append({'fraction': float(x), 'chord_m': c, 'twist_deg': aero, 'blend': blend,
                               'elastic_centre_m': list(p['elastic_centre_m'])})
    damping = {k: config.get(k, 1.0) for k in ('flap_damping_pct', 'edge_damping_pct')}
    try:
        blade = st.blade_record({'stations': rows, 'tip_mass_kg': float(config.get('tip_mass_kg', 0.0)), **damping})
    except st.StructureError as exc:
        raise FemError(str(exc)) from exc
    x = np.array([s['fraction'] for s in sections])
    mass = float(np.trapezoid([s['mass_kg_m'] for s in sections], x) * length)
    layup = {'kind': 'layup', 'construction': construction, 'airfoil': code, 'length_m': length, 'hub_radius_m': hub, 'pitch_axis': pitch_axis, 'shell': shell,
             'spar_cap': cap, 'webs': webs, 'stations': layup_stations, 'blades': int(rotor.blades)}
    values = {}
    if composite is not None:
        layup['composite'] = definition
        materials = sorted({k[5:-5] for s_ in sections for k in s_ if k.startswith('mass_') and k.endswith('_kg_m') and k != 'mass_kg_m'})
        for name in materials:
            values[f'blade_mass_{name}_kg'] = float(np.trapezoid([s_.get(f'mass_{name}_kg_m', 0.0) for s_ in sections],
                                                                 [s_['fraction'] for s_ in sections]) * length)
    notes = [f'Solid homogeneous sections (NACA {code}): polygon area properties, Saint-Venant torsion J ≈ A⁴/(4π² Ip), shear 5/6 G A; '
             'structural twist = aerodynamic twist + principal-axis angle'] if construction == 'solid' else \
        [f'Composite thin-walled sections (NACA {code}): {len(composite.components)} components and {len(composite.webs)} shear webs; '
         'every wall is the laminate of the components covering it, membrane E_x and G_xy from classical lamination theory '
         '(A matrix of the plies); E-weighted centroid and principal bending stiffnesses, multi-cell Bredt–Batho torsion, '
         'mass by material. Bending–membrane coupling, wall bending and warping are not modelled'] if composite is not None else \
        [f'Thin-walled sections (NACA {code}, smeared isotropic layers): E-weighted centroid and principal bending stiffnesses, '
         'multi-cell Bredt–Batho torsion with the webs, shear stiffness without correction factor; structural twist = aerodynamic '
         'twist + principal-axis angle. Laminate couplings and warping are not modelled']
    if root_cylinder or transition and root_diameter is not None:
        notes.append(f'Circular root to {root_cylinder:g} of the span, blended into the airfoil over {transition:g}')
    return {'blade': blade, 'layup': layup, 'table': {'kind': 'sections', 'rows': sections},
            'values': {**values, 'blade_mass_kg': mass, 'root_flap_stiffness_nm2': rows[0]['flap_stiffness_nm2'],
                       'tip_flap_stiffness_nm2': rows[-1]['flap_stiffness_nm2']}, 'notes': notes}


def calculix_blade_modes(node, args, cancelled=None):
    import uuid

    import database
    from nova.adapters.base import AdapterError, execute_adapter
    from nova.adapters.registry import get
    from nova.application.external import configuration
    from nova.infrastructure import library
    from nova.physics.blade_shell import ShellError, deck
    config = node.get('config', {})
    integrations = [r for r in library.list_records('integration') if r.get('adapter_id') == 'calculix']
    chosen = config.get('integration_id') or ''
    integration = next((r for r in integrations if r['id'] == chosen), None) if chosen else (integrations[0] if integrations else None)
    if integration is None:
        raise FemError('No CalculiX executable is configured: add one in Settings → Integrations')
    try:
        text, mesh = deck(args['layup'], span_elements=int(config.get('span_elements', 30)),
                          perimeter_points=int(config.get('perimeter_points', 48)), modes=int(config.get('modes', 10)))
    except ShellError as exc:
        raise FemError(str(exc)) from exc
    root = database.DB_PATH.parent / 'external-runs' / str(uuid.uuid4())
    source = root / 'calculix_source'
    source.mkdir(parents=True)
    (source / 'blade.inp').write_text(text)
    case = {'case_directory': str(source), 'input_file': 'blade.inp', 'timeout_seconds': float(config.get('timeout_seconds', 900.0))}
    try:
        output = execute_adapter(get('calculix'), configuration(integration), case, root, cancelled=cancelled)
    except AdapterError as exc:
        raise FemError(str(exc)) from exc
    return modes_outputs(output['data']['modes'], mesh, args.get('modal'))


def modes_outputs(found, mesh, modal_input=None):
    rows = [{'mode': m['mode'], 'frequency_hz': m['frequency_hz']} for m in found]
    record = {f'shell_mode{m["mode"]}_hz': m['frequency_hz'] for m in found}
    notes = [f'CalculiX shell model: {mesh["nodes"]} nodes, {mesh["elements"]} S4 elements, clamped root, no rotation; '
             'spar-cap regions as one smeared isotropic shell (membrane-equivalent), webs as shell strips']
    if modal_input and modal_input.get('modes'):
        beam = sorted(modal_input['modes'], key=lambda m: m['frequency_hz'])
        for row in rows:
            nearest = min(beam, key=lambda m: abs(m['frequency_hz'] - row['frequency_hz']))
            row['beam_mode'] = nearest['id']
            row['beam_hz'] = nearest['frequency_hz']
            row['difference_pct'] = (nearest['frequency_hz'] - row['frequency_hz']) / row['frequency_hz'] * 100
        notes.append('Each shell mode is paired with the nearest-frequency beam mode of the connected modal output (no shape matching)')
    return {'table': {'kind': 'shell_modes', 'rows': rows, 'mesh': mesh}, 'values': record, 'notes': notes}


def blade_strength(node, args):
    """Static strength and stiffness of the blade under factored operating and parked extreme loads."""
    from nova.physics import strength

    from .catalog import BLOCKS
    config = {**BLOCKS['blade_strength']['defaults'], **node.get('config', {})}
    spec = rotors.merged(args['spec'])
    built, rotor, fluid = rotors.build(spec)
    if built['kind'] not in ('hawt', 'propeller', 'marine'):
        raise FemError('The strength check applies to axial rotors')
    blade, layup = args['blade'], args['layup']
    columns = list(zip(*blade['stations']))
    x = np.asarray(columns[0], float)
    hub, tip = float(rotor.hub_radius_m), float(rotor.tip_radius_m)
    r = hub + x * (tip - hub)
    mass, ei_flap, ei_edge = (np.asarray(c, float) for c in columns[1:4])
    ea = blade.get('extended', {}).get('axial_stiffness_n')
    ea = np.asarray(ea, float) if ea is not None and len(ea) == len(x) else None
    gamma_f, gamma_m = float(config['gamma_f']), float(config['gamma_m'])
    limits = (float(config['strain_limit_tension']), float(config['strain_limit_compression']))
    if min(gamma_f, gamma_m, *limits) <= 0:
        raise FemError('Safety factors and strain limits must be positive')
    cases = config.get('cases') or ['operating', 'parked']
    composite = None
    if layup.get('composite'):
        from nova.physics.layup import Layup, LayupError
        try:
            composite = Layup(layup['composite'])
        except LayupError as exc:
            raise FemError(str(exc)) from exc
    station_cache, worst = {}, {'ply': (math.inf, None), 'buckling': (math.inf, None)}
    common = dict(r=r, mass=mass, ei_flap=ei_flap, ei_edge=ei_edge, ea=ea, gamma_f=gamma_f, layup_stations=layup['stations'],
                  airfoil=layup['airfoil'], hub_radius=hub, strain_limits=limits, gamma_m=gamma_m)
    results, notes = {}, []
    for case in cases:
        if case == 'operating':
            result = rotors.analyze(spec)
            st_ = result['stations']
            rr = np.array([s['radius_m'] for s in st_])
            B = int(rotor.blades)
            flap = np.interp(r, rr, [s['d_thrust_n_m'] / B for s in st_], left=0.0, right=0.0)
            edge = np.interp(r, rr, [s['d_torque_nm_m'] / (B * s['radius_m']) for s in st_], left=0.0, right=0.0)
            omega = float(result['operating']['omega_rad_s'])
            notes.append(f'Operating: BEMT loads at {result["operating"]["velocity_m_s"]:g} m/s, {result["operating"]["rpm"]:.4g} rpm')
        elif case == 'parked':
            V = float(config['extreme_wind_m_s'])
            chord = np.interp(r, np.asarray(rotor.radius_m), np.asarray(rotor.chord_m))
            flap = 0.5 * fluid.density_kg_m3 * V**2 * chord * float(config['parked_drag_coefficient'])
            edge = np.zeros_like(r)
            omega = 0.0
            notes.append(f'Parked: extreme wind {V:g} m/s, drag coefficient {config["parked_drag_coefficient"]:g} flapwise')
        else:
            raise FemError('cases must be operating and/or parked')
        try:
            results[case] = strength.analyse(**common, flap_load=flap, edge_load=edge, omega=omega)
            if composite is not None:
                found = strength.laminate_checks(rows=results[case]['rows'], r=r, ei_flap=ei_flap, ei_edge=ei_edge, ea=ea, composite=composite,
                                                 layup_stations=layup['stations'], airfoil=layup['airfoil'], hub_radius=hub,
                                                 gamma_m=gamma_m, cache=station_cache)
                for key, (value, where) in found.items():
                    if value < worst[key][0]:
                        worst[key] = (value, f'{case}, {where}')
        except (strength.StrengthError, SectionError, ValueError) as exc:
            raise FemError(str(exc)) from exc
    rows = [{'case': case, **row} for case, res in results.items() for row in res['rows']]
    reserve = min(min(row['reserve_tension'], row['reserve_compression']) for row in rows)
    values = {'strain_reserve_factor': float(reserve),
              'max_tension_strain': float(max(res['max_tension_strain'] for res in results.values())),
              'max_compression_strain': float(max(res['max_compression_strain'] for res in results.values())),
              'tip_deflection_m': max(res['tip_deflection_m'] for res in results.values()),
              'tip_deflection_factored_m': max(res['tip_deflection_factored_m'] for res in results.values()),
              'root_flap_moment_design_nm': max(res['root_flap_moment_nm'] for res in results.values()),
              'root_edge_moment_design_nm': max(abs(res['root_edge_moment_nm']) for res in results.values())}
    for case, res in results.items():
        values[f'{case}_tip_deflection_m'] = res['tip_deflection_m']
        values[f'{case}_root_flap_moment_nm'] = res['root_flap_moment_nm']
    reserves = [reserve]
    if composite is not None:
        for key, label in (('ply', 'first-ply failure (Tsai–Wu)'), ('buckling', 'panel buckling')):
            value, where = worst[key]
            if where is not None:
                values[f'{key}_reserve_factor'] = float(value)
                reserves.append(value)
                notes.append(f'Lowest {label} reserve {value:.3g}: {where}')
    values['reserve_factor'] = float(min(reserves))
    if config.get('unloaded_clearance_m') is not None:
        values['tower_clearance_m'] = float(config['unloaded_clearance_m']) - values['tip_deflection_factored_m']
    notes.insert(0, f'Static check per blade with γ_f = {gamma_f:g} on the loads and γ_m = {gamma_m:g} on the characteristic strain limits '
                    f'({limits[0]:.3%} tension, {limits[1]:.3%} compression); bending about the flap and edge axes (no principal-axis '
                    'rotation), weight edgewise with the blade horizontal, centrifugal tension' +
                    ('; composite layup: Tsai–Wu first-ply failure all around the sections and long-plate buckling of the panels '
                     'between the webs' if composite is not None else '; per-ply strength and panel buckling need a composite layup'))
    return {'table': {'kind': 'blade_strength', 'rows': rows}, 'values': values, 'notes': notes}
