"""Structure workspace: structural data of a project version and the structural run.

The structure is kept apart from the aerodynamic specification: it reads the version's rotor geometry
(chord, twist, sections) and one aerodynamic run chosen by the user (its operating point and its load
distribution), never changes them, and stores its own data and results:

* ``structure`` record (one per simulation/version): blade (layup or station table), and for wind turbines
  hub, nacelle and tower; analysis settings;
* ``structure_run`` record (immutable): sections, blade modes, Campbell diagram (rotor–tower coupled when
  the tower and nacelle are given), tower modes, deflection under the aerodynamic run's loads and, for wind
  turbines, the steady aeroelastic operating point and Cp–λ curve.
"""
import copy
import math

import numpy as np

from nova.adapters import openfast_structure as st
from nova.blocks import fem, performance, structural
from nova.blocks.catalog import BLOCKS
from nova.physics import aeroelastic, flexible, modal, rotors

FAMILIES = ('hawt', 'propeller', 'marine')
WIND = ('hawt',)
# Allowable stress: a typical design value (yield or proof strength; for the polymer and the wood a typical conditioned
# tensile or bending strength). They start the check: replace them with the values of the material certificate.
SOLID_MATERIALS = {'nylon_gf30': {'label': 'Nylon PA6 30 % glass', 'E_pa': 8.0e9, 'G_pa': 3.0e9, 'density_kg_m3': 1360.0,
                                  'allowable_pa': 110e6},
                   'aluminium_7075': {'label': 'Aluminium 7075-T6', 'E_pa': 71.7e9, 'G_pa': 26.9e9, 'density_kg_m3': 2810.0,
                                      'allowable_pa': 503e6},
                   'nickel_aluminium_bronze': {'label': 'Nickel-aluminium bronze', 'E_pa': 120e9, 'G_pa': 45e9, 'density_kg_m3': 7600.0,
                                               'allowable_pa': 250e6},
                   'birch_plywood': {'label': 'Birch (along grain)', 'E_pa': 12e9, 'G_pa': 0.8e9, 'density_kg_m3': 680.0,
                                     'allowable_pa': 60e6}}


class StructureError(ValueError):
    pass


def family(spec):
    kind = rotors.merged(spec)['kind']
    if kind not in FAMILIES:
        raise StructureError('The Structure workspace covers axial rotors: HAWT, air and marine propellers')
    return kind


def default(spec):
    """Starting structure for a family: a layup (or a solid section for propellers); masses and tower start empty."""
    kind = family(spec)
    layup = copy.deepcopy(BLOCKS['blade_layup']['defaults'])
    if kind != 'hawt':
        layup['construction'] = 'solid'
        # a propeller blade keeps aerofoil sections down to the hub (no circular root as on a wind-turbine blade)
        layup['root_cylinder_fraction'], layup['transition_fraction'] = 0.0, 0.0
        layup['solid'] = {k: v for k, v in SOLID_MATERIALS['nickel_aluminium_bronze' if kind == 'marine' else 'nylon_gf30'].items()
                          if k != 'label'}
    config = {'family': kind, 'blade': {'mode': 'layup', 'layup': layup, 'stations': []},
              'analysis': {'rpm_max': None, 'points': 15, 'curve_points': 11}}
    if kind in WIND:
        config['hub'] = {'mass_kg': None, 'inertia_kg_m2': None}
        config['nacelle'] = {'mass_kg': None, 'yaw_inertia_kg_m2': None, 'overhang_m': None, 'tower_top_to_shaft_m': None}
        config['tower'] = {'shape': 'tubular', 'height_m': None, 'base_diameter_m': None, 'top_diameter_m': None,
                           'wall_thickness_m': None, 'youngs_modulus_pa': 2.1e11, 'density_kg_m3': 7850.0, 'damping_pct': 1.0}
    return config


# fields that may stay empty: no foundation (clamped base), no drivetrain data (rigid drivetrain)
OPTIONAL = ('stations', 'foundation', 'drivetrain_stiffness_nm_rad', 'drivetrain_damping_nms_rad', 'generator_inertia_kg_m2',
            'gearbox_ratio')


def _filled(record):
    return isinstance(record, dict) and all(v is not None for k, v in record.items() if k not in OPTIONAL)


def _records(config, spec):
    """Blade, hub, nacelle and tower records from the configuration (incomplete wind-turbine parts are left out)."""
    kind = family(spec)
    blade_config = config.get('blade') or {}
    notes = []
    if blade_config.get('mode', 'layup') == 'layup':
        out = fem.blade_layup({'config': blade_config.get('layup') or {}}, {'spec': spec})
        blade, sections, notes = out['blade'], out['table']['rows'], out['notes']
        layup_record, layup_values = out['layup'], out['values']
    else:
        try:
            blade = st.blade_record({'stations': blade_config.get('stations') or [], 'tip_mass_kg': blade_config.get('tip_mass_kg', 0.0)})
        except st.StructureError as exc:
            raise StructureError(str(exc)) from exc
        sections = []
        layup_record, layup_values = None, {}
    parts = {'blade': blade, '_layup': layup_record, '_layup_values': layup_values}
    if kind in WIND:
        for name, build in (('hub', st.hub_record), ('nacelle', st.nacelle_record), ('tower', st.tower_record)):
            item = config.get(name)
            if _filled(item):
                try:
                    parts[name] = build({**item, **({'stations': []} if name == 'tower' and item.get('shape') == 'tubular' else {})})
                except st.StructureError as exc:
                    raise StructureError(str(exc)) from exc
            elif item and any(v is not None for k, v in item.items()
                              if k not in ('youngs_modulus_pa', 'density_kg_m3', 'damping_pct', 'shape') + OPTIONAL):
                notes.append(f'{name.capitalize()} incomplete: left out until every value is given')
    return parts, sections, notes


def _loads(aero_run, rotor):
    """Distributed loads per blade (N/m out of plane and in plane) at the stations of an aerodynamic run."""
    analysis = (aero_run.get('result') or {}).get('analysis') or {}
    stations = analysis.get('stations') or []
    if not stations:
        raise StructureError('The selected aerodynamic run has no spanwise loads')
    r = np.array([s['radius_m'] for s in stations])
    B = int(rotor.blades)
    thrust = np.array([s['d_thrust_n_m'] for s in stations]) / B
    torque = np.array([s['d_torque_nm_m'] for s in stations]) / B
    return r, thrust, torque / np.maximum(r, 1e-9), analysis


def run(spec, config, aero_run):
    """Every structural result for a version and one of its aerodynamic runs."""
    kind = family(spec)
    spec = rotors.merged(copy.deepcopy(spec))
    operating = (aero_run.get('inputs') or {}).get('spec', {}).get('operating')
    if operating:
        spec['operating'] = copy.deepcopy(operating)
    parts, sections, notes = _records(config, spec)
    layup_record, layup_values = parts.pop('_layup'), parts.pop('_layup_values')
    blade = parts['blade']
    rotor_info = structural._rotor(spec)
    rpm = rotor_info['rpm']
    analysis_config = config.get('analysis') or {}
    results = {'family': kind, 'sections': sections, 'notes': list(notes)}
    clamped = structural.blade_modes({'config': {'flap_modes': 3, 'edge_modes': 2, 'torsion_modes': 1}}, {'blade': blade, 'spec': spec})
    rotating = structural.blade_modes({'config': {'flap_modes': 3, 'edge_modes': 2, 'torsion_modes': 1}}, {'blade': blade, 'spec': spec},
                                      rotating=True)
    results['blade_modes'] = clamped['modal']
    results['rotating_modes'] = rotating['modal']
    coupled = kind in WIND and all(k in parts for k in ('tower', 'nacelle'))
    rpm_max = analysis_config.get('rpm_max') or 1.25 * rpm
    campbell_config = {'rpm_max': float(rpm_max), 'points': int(analysis_config.get('points', 15)), 'flap_modes': 2, 'edge_modes': 1,
                       'tower_modes': 2, 'coupling': 'mbc' if coupled and rotor_info['blades'] >= 3 else 'none'}
    campbell_args = {'blade': blade, 'spec': spec, **{k: parts[k] for k in ('tower', 'nacelle', 'hub') if k in parts}}
    campbell = structural.campbell({'config': campbell_config}, campbell_args)
    results['campbell'] = campbell['modal']
    results['notes'] += campbell['notes'][1:]
    metrics = {'blade_mass_kg': clamped['values']['blade_mass_kg'], 'rpm': rpm,
               'first_flap_hz': rotating['values'].get('blade_flap1_hz'), 'first_edge_hz': rotating['values'].get('blade_edge1_hz'),
               'min_margin_pct': campbell['values'].get('min_excitation_margin_pct')}
    if 'tower' in parts:
        tower = structural.tower_modes({'config': {'modes': 2}}, {'tower': parts['tower'], 'spec': spec,
                                                                  **{k: parts[k] for k in ('nacelle', 'hub') if k in parts},
                                                                  **({'blade': blade} if 'nacelle' in parts else {})})
        results['tower_modes'] = tower['modal']
        metrics['first_tower_hz'] = min(m['frequency_hz'] for m in tower['modal']['modes']) if tower['modal']['modes'] else None
    # deflection under the selected aerodynamic run's loads (one way)
    _, rotor, _ = rotors.build(spec)
    r, out_of_plane, in_plane, analysis = _loads(aero_run, rotor)
    length = rotor_info['tip'] - rotor_info['hub']
    beam = modal.blade_beam(blade, length, rotor_info['twist'])
    positions = (r - rotor_info['hub']) / length
    x, w, v = flexible.deflection(beam, omega=rpm * math.pi / 30, hub_radius=rotor_info['hub'], positions=positions,
                                  loads_out=out_of_plane, loads_in=in_plane)
    results['deflection'] = {'x': x.tolist(), 'flap_m': w.tolist(), 'edge_m': v.tolist(), 'length_m': length,
                             'source': analysis.get('method_label') or 'aerodynamic run'}
    metrics['tip_deflection_m'] = float(w[-1])
    metrics['tip_edge_m'] = float(v[-1])
    if kind in WIND:
        steady = aeroelastic.solve(spec, blade, twist=rotor_info['twist'])
        results['aeroelastic'] = {k: v for k, v in steady.items() if k != 'stations'} | {'stations': steady['stations']}
        metrics['cp_loss_pct'] = (steady['CP_rigid'] - steady['CP']) / steady['CP_rigid'] * 100
        metrics['tip_twist_deg'] = steady['tip_twist_deg']
        velocity = steady['velocity_m_s']
        tsr = rpm * math.pi / 30 * rotor_info['tip'] / velocity
        count = int(analysis_config.get('curve_points', 11))
        curve = performance.cp_flexible({'config': {'start': max(1.0, 0.4 * tsr), 'stop': 1.6 * tsr, 'points': count, 'model': 'aeroelastic'}},
                                        {'spec': spec, 'blade': blade})
        results['curve'] = curve['table']
        metrics['cp_max'] = curve['values']['CP_max']
    else:
        results['notes'].append('Propellers: blade only (no hub, nacelle or tower); deflection under the aerodynamic run’s thrust and '
                                'torque, one way (the aerodynamics are not recomputed on the deflected blade)')
    if layup_record is not None and layup_record.get('construction') == 'solid':
        solid_config = ((config.get('blade') or {}).get('layup') or {}).get('solid') or {}
        checked = _solid_strength(spec, kind, sections, layup_record, solid_config, r, out_of_plane, in_plane, rpm, analysis_config)
        results['solid_strength'] = checked
        metrics.update({k: v for k, v in checked['values'].items() if k in ('max_stress_pa', 'stress_reserve_factor',
                                                                              'root_stress_amplitude_pa', 'fatigue_utilisation')})
    if layup_record is not None and layup_record.get('composite'):
        results['mass_by_material'] = {k[11:-3]: v for k, v in layup_values.items() if k.startswith('blade_mass_') and k != 'blade_mass_kg'}
        strength = fem.blade_strength({'config': (config.get('analysis') or {}).get('strength') or {}},
                                      {'spec': spec, 'blade': blade, 'layup': layup_record})
        finite = lambda row: {k: (v if not isinstance(v, float) or math.isfinite(v) else None) for k, v in row.items()}
        results['strength'] = {'rows': [finite(r) for r in strength['table']['rows']], 'values': finite(strength['values']),
                               'notes': strength['notes']}
        for key in ('reserve_factor', 'strain_reserve_factor', 'ply_reserve_factor', 'buckling_reserve_factor'):
            if key in strength['values']:
                metrics[key] = strength['values'][key]
        reserves = {key: strength['values'].get(f'{key}_reserve_factor') for key in ('strain', 'ply', 'buckling')}
        governing = min((k for k, v in reserves.items() if v is not None), key=lambda k: reserves[k])
        marker = {'ply': 'first-ply', 'buckling': 'buckling'}.get(governing)
        metrics['governing_check'] = next((n for n in strength['notes'] if marker and n.startswith('Lowest') and marker in n),
                                          'Governed by the outer-fibre strain against the characteristic limits')
    results['layout'] = results['campbell'].get('layout')
    results['metrics'] = {k: (float(v) if isinstance(v, (int, float)) else v) for k, v in metrics.items()}
    return results


def _solid_strength(spec, kind, sections, layup, material, r_load, flap_load, edge_load, rpm, analysis_config):
    """Stresses of a solid blade under the aerodynamic run's loads: centrifugal tension plus flapwise and edgewise bending
    at the outer fibres of each section (beam theory on the same sections as the stiffness), the reserve on the
    material's allowable stress; for a marine propeller, the stress amplitude of a blade turning in the ship wake."""
    from nova.physics import strength
    E = float(material.get('E_pa') or 0)
    allowable = material.get('allowable_pa')
    if E <= 0:
        raise StructureError('The solid material needs a Young modulus')
    radius = np.array([s['radius_m'] for s in sections])
    stations = [{'fraction': s['fraction'], 'chord_m': s['chord_m'], 'blend': s['blend'], 'elastic_centre_m': s['elastic_centre_m']}
                for s in sections]
    omega = rpm * math.pi / 30
    out = strength.analyse(r=radius, mass=np.array([s['mass_kg_m'] for s in sections]),
                           ei_flap=np.array([s['EI_flap_nm2'] for s in sections]), ei_edge=np.array([s['EI_edge_nm2'] for s in sections]),
                           ea=np.array([s['EA_n'] for s in sections]), flap_load=np.interp(radius, r_load, flap_load, left=0.0, right=0.0),
                           edge_load=np.interp(radius, r_load, edge_load, left=0.0, right=0.0), omega=omega, gamma_f=1.0,
                           layup_stations=stations, airfoil=layup['airfoil'], hub_radius=float(layup['hub_radius_m']),
                           strain_limits=(1.0, 1.0), gamma_m=1.0)
    rows = [{'radius_m': row['radius_m'], 'flap_moment_nm': row['flap_moment_nm'], 'edge_moment_nm': row['edge_moment_nm'],
             'axial_force_n': row['axial_force_n'], 'stress_pa': E * row['tension_strain'],
             'reserve_factor': (float(allowable) / (E * row['tension_strain'])) if allowable and row['tension_strain'] > 0 else None}
            for row in out['rows']]
    worst = max(rows, key=lambda row: row['stress_pa'])
    values = {'max_stress_pa': worst['stress_pa'], 'max_stress_radius_m': worst['radius_m'],
              'root_flap_moment_nm': out['root_flap_moment_nm'], 'root_edge_moment_nm': out['root_edge_moment_nm']}
    notes = ['Solid blade: centrifugal tension plus flapwise and edgewise bending at the outer fibres of the stiffness sections '
             '(beam theory, loads of the aerodynamic run, no factors); the section thickness is that of the layup aerofoil.']
    if allowable:
        values['allowable_pa'] = float(allowable)
        values['stress_reserve_factor'] = float(allowable) / worst['stress_pa'] if worst['stress_pa'] > 0 else None
        notes.append(f'Reserve on an allowable stress of {float(allowable) / 1e6:.4g} MPa (a typical value of the material: use the '
                     'certificate\'s).')
    if kind == 'marine':
        from nova.physics import marine
        wake = analysis_config.get('wake') or {}
        field = marine.parametric_wake(float(wake.get('peak_deficit', 0.4)), float(wake.get('peak_width_deg', 35.0)),
                                       float(wake.get('radial_decay', 1.0)))
        around = marine.wake_field_analysis(spec, field, 72, 3, wake.get('unsteady', 'sears'))
        blade = np.array([row['blade_thrust_n'] for row in around['rotation']])
        ratio = (blade.max() - blade.min()) / (2 * abs(blade.mean())) if abs(blade.mean()) > 0 else 0.0
        root = rows[0]
        bending = root['stress_pa'] - root['axial_force_n'] / sections[0]['EA_n'] * E
        amplitude = ratio * bending  # the bending stress follows the blade thrust around the revolution
        values.update({'blade_thrust_fluctuation_ratio': float(ratio), 'root_stress_amplitude_pa': float(amplitude),
                       'root_mean_stress_pa': root['stress_pa'], 'cycles_per_hour': rpm * 60})
        fatigue = material.get('fatigue_strength_pa')
        if fatigue and allowable:
            values['fatigue_utilisation'] = amplitude / float(fatigue) + root['stress_pa'] / float(material.get('tensile_pa') or allowable)
            notes.append('Fatigue: modified Goodman line, amplitude over the fatigue strength plus mean over the tensile strength.')
        notes.append(f'In the wake (parametric single-screw shape, {wake.get("unsteady", "sears")} loads) the blade thrust swings by '
                     f'±{ratio * 100:.1f} % once per revolution: a root stress amplitude of {amplitude / 1e6:.3g} MPa about a mean of '
                     f'{root["stress_pa"] / 1e6:.3g} MPa, {rpm * 60:.0f} cycles an hour. Give the material a fatigue strength '
                     '(fatigue_strength_pa, in sea water) to check it.' if not (fatigue and allowable) else
                     f'In the wake the blade thrust swings by ±{ratio * 100:.1f} % once per revolution.')
    return {'rows': rows, 'values': values, 'notes': notes}


def _station_geometry(layup, rotor, x):
    """Chord and root blend at span fraction x, as the Blade layup block computes them."""
    hub, tip = float(rotor.hub_radius_m), float(rotor.tip_radius_m)
    r = hub + x * (tip - hub)
    chord = float(np.interp(r, np.asarray(rotor.radius_m), np.asarray(rotor.chord_m)))
    root_cylinder = float(layup.get('root_cylinder_fraction', 0.0) or 0.0)
    transition = float(layup.get('transition_fraction', 0.15))
    blend = 1.0 if x >= root_cylinder + transition else (0.0 if x <= root_cylinder else (x - root_cylinder) / transition)
    if blend < 1 and layup.get('root_diameter_m') is not None:
        chord = blend * chord + (1 - blend) * float(layup['root_diameter_m'])
    return r, chord, blend


def layup_preview(spec, layup, station=0.3, point=None):
    """What the composite layup editor draws, without the structural analysis: the walls of the section at one span
    station (component, thickness), the webs there, the ply stack at one point, the thickness of every component
    along the span and the blade mass by material."""
    from nova.physics.layup import Layup, LayupError
    from nova.physics.section_properties import SectionError, outline
    family(spec)
    spec = rotors.merged(copy.deepcopy(spec))
    _, rotor, _ = rotors.build(spec)
    if layup.get('construction') != 'composite':
        raise StructureError('The layup preview needs the composite construction')
    try:
        composite = Layup({k: layup.get(k) for k in ('materials', 'components', 'shear_webs')})
    except LayupError as exc:
        raise StructureError(str(exc)) from exc
    x = min(max(float(station), 0.0), 1.0)
    r, chord, blend = _station_geometry(layup, rotor, x)
    code = fem._airfoil(layup, rotor)
    try:
        region, webs = composite.station(x, chord)
        upper, lower = outline(code, blend, 81)
        walls = []
        for curve, surface in ((upper, 'upper'), (lower, 'lower')):
            for a, b in zip(curve[:-1], curve[1:]):
                wall = region(float((a[0] + b[0]) / 2), surface)
                walls.append({'surface': surface, 'from': [float(a[0]), float(a[1])], 'to': [float(b[0]), float(b[1])],
                              'thickness_m': wall['t'], 'components': wall['components']})
        point = point or {}
        at, side = min(max(float(point.get('chord', 0.3)), 0.0), 1.0), point.get('surface', 'upper')
        laminate = region(at, side)['laminate']
    except (LayupError, SectionError, ValueError) as exc:
        raise StructureError(f'Station {x:.2f}: {exc}') from exc
    stack = [{'material': m, 'angle_deg': angle, 'thickness_m': t, 'component': owner} for m, angle, t, _, _, owner in laminate.layers]
    fractions = np.linspace(0.0, 1.0, 41)
    span = [{'name': c['name'], 'region': c['region'], 'thickness_m': [composite.thickness(c, float(f)) for f in fractions]}
            for c in composite.components]
    span += [{'name': w['name'], 'region': 'web', 'thickness_m': [composite.thickness(w, float(f)) for f in fractions]} for w in composite.webs]
    try:
        built = fem.blade_layup({'config': {**layup, 'stations': int(layup.get('stations', 11))}}, {'spec': spec})
    except (fem.FemError, ValueError) as exc:
        raise StructureError(str(exc)) from exc
    values = built['values']
    return {'station': x, 'radius_m': r, 'chord_m': chord, 'airfoil': code, 'walls': walls,
            'webs': [{'name': w['name'], 'position': w['position'], 'thickness_m': w['thickness_m'],
                      'top': float(np.interp(w['position'], upper[:, 0], upper[:, 1])),
                      'bottom': float(np.interp(w['position'], lower[:, 0], lower[:, 1]))} for w in webs],
            'point': {'chord': at, 'surface': side, 'thickness_m': laminate.t}, 'stack': stack,
            'span': {'fraction': fractions.tolist(), 'components': span},
            'mass_kg': values['blade_mass_kg'],
            'mass_by_material': {k[11:-3]: v for k, v in values.items() if k.startswith('blade_mass_') and k != 'blade_mass_kg'}}


SIZING_POINTS = (0.0, 0.1, 0.2, 0.35, 0.5, 0.7, 0.85, 1.0)
RELAXATION = 0.6  # share of the fully-stressed correction applied per iteration (caps and panels are coupled)


def _as_table(scale, start, end):
    """A component's thickness scale as a span table on the sizing points within its span."""
    points = [x for x in SIZING_POINTS if start - 1e-9 <= x <= end + 1e-9]
    points = sorted({start, end, *points})
    if isinstance(scale, list):
        xs, ys = zip(*scale)
        return [[x, float(np.interp(x, xs, ys))] for x in points]
    return [[x, float(scale if scale is not None else 1.0)] for x in points]


def size_layup(spec, layup, *, reserve=1.0, buckling=1.0, frequency_margin=0.2, iterations=8, minimum_cap_m=0.001,
               minimum_core_m=0.003, strength=None):
    """Size a composite layup to its loads (fully-stressed design of the spar caps, buckling-sized panel cores):

    * spar caps: at each sizing point the thickness scale is multiplied by (target / reserve) of the governing strain or
      first-ply reserve there (the cap carries the bending, so the strain falls about as 1 / thickness);
    * sandwich cores: multiplied by √(target / buckling reserve) of the panels they stiffen (the panel bending stiffness
      grows with the square of the core thickness);
    * then the caps are thickened uniformly until the first flapwise frequency of the rotating blade is at least
      (1 + margin) × the blade-passing frequency nP (B × rotor speed).

    Thicknesses stay above a manufacturing minimum. The loads are those of the blade strength check (operating point of
    the specification and parked extreme wind). Returns the sized layup and the history of the iterations."""
    from nova.blocks import structural as blocks_structural
    from nova.physics.layup import Layup
    spec = rotors.merged(copy.deepcopy(spec))
    layup = copy.deepcopy(layup)
    if layup.get('construction') != 'composite':
        raise StructureError('Sizing applies to the composite construction')
    caps = [c for c in layup['components'] if c.get('region') == 'spar_cap']
    cores = [c for c in layup['components'] if c.get('region') == 'core']
    if not caps:
        raise StructureError('The layup has no spar cap to size')
    for c in caps + cores:
        c['thickness_scale'] = _as_table(c.get('thickness_scale', 1.0), float(c.get('span_start', 0.0)), float(c.get('span_end', 1.0)))
    _, rotor, _ = rotors.build(spec)
    hub, tip = float(rotor.hub_radius_m), float(rotor.tip_radius_m)
    base = lambda c: sum((p['thickness_m'] if not isinstance(p['thickness_m'], list) else max(v for _, v in p['thickness_m'])) * p.get('count', 1)
                         for p in c['plies'])  # noqa: E731
    history = []

    def evaluate():
        built = fem.blade_layup({'config': layup}, {'spec': spec})
        check = fem.blade_strength({'config': strength or {}}, {'spec': spec, 'blade': built['blade'], 'layup': built['layup']})
        modes = blocks_structural.blade_modes({'config': {'flap_modes': 1, 'edge_modes': 1, 'torsion_modes': 0}},
                                              {'blade': built['blade'], 'spec': spec}, rotating=True)
        return built, check, modes

    def per_station(rows, keys):
        fractions, values = [], []
        for row in rows:
            x = (row['radius_m'] - hub) / (tip - hub)
            vals = [row[k] for k in keys if row.get(k) is not None and math.isfinite(row[k])]
            if vals:
                fractions.append(x)
                values.append(min(vals))
        out = {}
        for x, v in zip(fractions, values):
            out[x] = min(out.get(x, math.inf), v)
        return sorted(out.items())

    rpm = rotors.resolve_operating(spec, rotor)[1]
    passing = int(rotor.blades) * rpm / 60

    def interval(c, x, chord_m):
        try:
            return Layup({'materials': layup.get('materials'), 'components': [c]}).interval(Layup({'materials': layup.get('materials'), 'components': [c]}).components[0], x, chord_m)
        except Exception:  # noqa: BLE001 (a component the layup accepts always has an interval)
            return (0.0, 1.0)

    for step in range(iterations):
        built, check, modes = evaluate()
        rows = check['table']['rows']
        stations = {s_['fraction']: s_['chord_m'] for s_ in built['layup']['stations']}
        history.append({'step': step, 'blade_mass_kg': built['values']['blade_mass_kg'], 'reserve_factor': check['values']['reserve_factor'],
                        'flap1_hz': modes['values'].get('blade_flap1_hz')})
        # required thickness factor per span fraction, for every sized component
        need = {id(c): {} for c in caps + cores}
        for row in rows:
            x = (row['radius_m'] - hub) / (tip - hub)
            chord_m = float(np.interp(x, list(stations), list(stations.values())))
            local = [row[k] for k in ('reserve_tension', 'reserve_compression', 'reserve_ply') if row.get(k) is not None and math.isfinite(row[k])]
            for c in caps:
                if float(c.get('span_start', 0)) <= x <= float(c.get('span_end', 1)) and local:
                    f = reserve / min(local)
                    need[id(c)][x] = max(need[id(c)].get(x, 0.0), f)
            panel, rb = row.get('critical_panel_chord'), row.get('reserve_buckling')
            if panel and rb is not None and math.isfinite(rb) and rb > 0:
                for c, power in [(c, 1 / 3) for c in caps] + [(c, 1 / 2) for c in cores]:
                    if not float(c.get('span_start', 0)) <= x <= float(c.get('span_end', 1)):
                        continue
                    lo, hi = interval(c, x, chord_m)
                    if min(hi, panel[1]) - max(lo, panel[0]) > 0.02:
                        need[id(c)][x] = max(need[id(c)].get(x, 0.0), (buckling / rb) ** power)
        moved = 0.0
        for c in caps + cores:
            table = need[id(c)]
            if not table:
                continue
            xs, fs = zip(*sorted(table.items()))
            minimum = (minimum_cap_m if c in caps else minimum_core_m) / max(base(c), 1e-9)
            for point in c['thickness_scale']:
                factor = min(max(float(np.interp(point[0], xs, fs)), 0.5), 2.0) ** RELAXATION
                new = max(point[1] * factor, minimum)
                moved = max(moved, abs(new / point[1] - 1) if point[1] else 1.0)
                point[1] = new
        if moved < 0.02:
            break
    built, check, modes = evaluate()
    # feasibility: the coupled caps and panels may stop short of the targets; thicken them together until met
    goal = min(reserve, buckling)
    for _ in range(10):
        worst = check['values']['reserve_factor']
        if worst >= goal * 0.995:
            break
        boost = min((goal / worst) ** (1 / 3) * 1.01, 1.5)
        for c in caps + cores:
            for point in c['thickness_scale']:
                point[1] *= boost
        built, check, modes = evaluate()
    target_hz = (1 + frequency_margin) * passing
    for _ in range(12):
        flap = modes['values'].get('blade_flap1_hz')
        if flap is None or flap >= target_hz:
            break
        boost = min((target_hz / flap) ** 2 * 1.02, 2.0)  # f ∝ √(EI/m): EI grows with the caps, mass less
        for c in caps:
            for point in c['thickness_scale']:
                point[1] *= boost
        built, check, modes = evaluate()
    history.append({'step': 'final', 'blade_mass_kg': built['values']['blade_mass_kg'], 'reserve_factor': check['values']['reserve_factor'],
                    'flap1_hz': modes['values'].get('blade_flap1_hz')})
    summary = {'blade_mass_kg': built['values']['blade_mass_kg'], 'reserve_factor': check['values']['reserve_factor'],
               'flap1_hz': modes['values'].get('blade_flap1_hz'), 'passing_hz': passing, 'target_flap_hz': target_hz,
               'tip_deflection_m': check['values'].get('tip_deflection_m')}
    for c in caps + cores:
        c['thickness_scale'] = [[float(x), float(round(v, 4))] for x, v in c['thickness_scale']]
    return {'layup': layup, 'summary': summary, 'history': history,
            'notes': [f'Sized for reserve ≥ {reserve:g} (strain, first ply), buckling ≥ {buckling:g} and first rotating flap frequency ≥ '
                      f'{1 + frequency_margin:g} × {int(rotor.blades)}P ({target_hz:.3g} Hz); loads of the blade strength check']}
