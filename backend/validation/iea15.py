"""IEA Wind 15-MW reference wind turbine: acquisition and code-to-code comparisons.

Source: IEA Wind TCP Task 37, IEA-15-240-RWT repository, Apache License 2.0
(https://github.com/IEAWindTask37/IEA-15-240-RWT). Cite as

    E. Gaertner, J. Rinker, L. Sethuraman, F. Zahle, B. Anderson, G. Barter, N. Abbas, F. Meng, P. Bortolotti,
    W. Skrzypinski, G. Scott, R. Feil, H. Bredmose, K. Dykes, M. Shields, C. Allen, A. Viselli. Definition of the
    IEA 15-Megawatt Offshore Reference Wind Turbine. NREL/TP-5000-75698, International Energy Agency, 2020.
    https://www.nrel.gov/docs/fy20osti/75698.pdf

The files are fetched at a pinned commit, checked against their SHA-256 and kept in the local-only
``validation/reference_data`` directory (ignored by Git), as for the UIUC data: they are not part of Nova's
source. The reference values are those of the turbine definition (its tabular summary computed with the
WISDEM/OpenFAST tool chain), so these are **code-to-code** comparisons, not validation against measurements.
"""
from __future__ import annotations

import hashlib
import math
import re
import urllib.request
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

import numpy as np

REPOSITORY = 'IEAWindTask37/IEA-15-240-RWT'
COMMIT = '28ae083f6e4d2e2e4ea35ac9100fcab104940484'
FILES = {
    'WT_Ontology/IEA-15-240-RWT.yaml': 'af51499e4d4b35293f9c6bca7701a9af6df0b3884c532891b1cc133efd420978',
    'Documentation/IEA-15-240-RWT_tabular.xlsx': '9ed6ee219a97c443d0b900498e3ef4fefa12d855d9a7c9e4c5b9bc0702b9078a',
    'LICENSE': 'c71d239df91726fc519c6eb72d318ec65820627232b2f796219e87dcf35d0ab4',
}
# The 2020 report (NREL/TP-5000-75698) describes release v1.0; the blade properties were revised afterwards, so the
# report's blade mass and frequencies are compared with the v1.0 files (BModes/ElastoDyn input of that release).
REPORT_COMMIT = '630f7cbc6a7092caf5b9c3d4401c8102a60728a4'  # tag v1.0
REPORT_FILES = {
    'OpenFAST/IEA-15-240-RWT/IEA-15-240-RWT_ElastoDyn_blade.dat': '8866041298a08bf92835e3377fe5a1daa7246f4feaf44d18246ab5973677a5b2',
    'Documentation/IEA-15-240-RWT_tabular.xlsx': '419c72a7a7993adcebf7541bee4a9d369efdac73ec0e464a5c8d6a1bc4de91d0',
}
# Values printed in the report (Table ES-2 and Section 3.2): design point from CCBlade (rigid, steady BEM), blade mass and
# first natural frequencies from the v1.0 structural model.
REPORT = {'design_tsr': 9.0, 'design_pitch_deg': 0.0, 'design_cp': 0.489, 'design_ct': 0.799, 'blade_mass_kg': 65250.0,
          'first_flap_hz': 0.555, 'first_edge_hz': 0.642, 'blade_length_m': 117.0,
          # Section 4 and Table 4-1: first tower–monopile mode with the soil springs of Appendix B.2 (dense sand or gravel)
          'tower_monopile_hz': 0.170, 'soil_shear_modulus_pa': 140e6, 'soil_poisson': 0.4, 'outfitting_factor': 1.07,
          'transition_piece_kg': 100e3}
LICENCE = 'Apache-2.0'
CITATION = ('Gaertner E. et al., Definition of the IEA 15-Megawatt Offshore Reference Wind Turbine, NREL/TP-5000-75698, '
            'International Energy Agency, 2020. Data: IEAWindTask37/IEA-15-240-RWT, Apache-2.0.')
DIRECTORY = Path(__file__).resolve().parent / 'reference_data' / 'iea15'


def acquire(directory: Path = DIRECTORY) -> Path:
    """Download the pinned files (only those missing) and verify every checksum."""
    directory.mkdir(parents=True, exist_ok=True)
    for path, digest in FILES.items():
        target = directory / Path(path).name
        if not target.is_file():
            url = f'https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{path}'
            with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (fixed https URL)
                target.write_bytes(response.read())
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(f'{target.name}: checksum {actual} does not match the pinned {digest}')
    return directory


def acquire_report_release(directory: Path = DIRECTORY / 'v1.0') -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for path, digest in REPORT_FILES.items():
        target = directory / Path(path).name
        if not target.is_file():
            url = f'https://raw.githubusercontent.com/{REPOSITORY}/{REPORT_COMMIT}/{path}'
            with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310 (fixed https URL)
                target.write_bytes(response.read())
        actual = hashlib.sha256(target.read_bytes()).hexdigest()
        if actual != digest:
            raise ValueError(f'{target.name}: checksum {actual} does not match the pinned {digest}')
    return directory


def available(directory: Path = DIRECTORY) -> bool:
    return all((directory / Path(p).name).is_file() for p in FILES)


def report_release_available(directory: Path = DIRECTORY / 'v1.0') -> bool:
    return all((directory / Path(p).name).is_file() for p in REPORT_FILES)


# ------------------------------------------------------------------ readers

_NS = {'m': 'http://schemas.openxmlformats.org/spreadsheetml/2006/main',
       'r': 'http://schemas.openxmlformats.org/officeDocument/2006/relationships'}


def read_xlsx(path: Path) -> dict[str, list[list]]:
    """Cell values of every sheet (a minimal reader for the plain tabular workbook: no formulas evaluated)."""
    archive = zipfile.ZipFile(path)
    shared = []
    if 'xl/sharedStrings.xml' in archive.namelist():
        for item in ET.fromstring(archive.read('xl/sharedStrings.xml')).findall('m:si', _NS):
            shared.append(''.join(t.text or '' for t in item.iter(f'{{{_NS["m"]}}}t')))
    book = ET.fromstring(archive.read('xl/workbook.xml'))
    links = {r.get('Id'): r.get('Target') for r in ET.fromstring(archive.read('xl/_rels/workbook.xml.rels'))}
    sheets = {}
    for sheet in book.find('m:sheets', _NS):
        target = links[sheet.get(f'{{{_NS["r"]}}}id')].lstrip('/')
        rows = []
        for row in ET.fromstring(archive.read(target if target.startswith('xl/') else f'xl/{target}')).iter(f'{{{_NS["m"]}}}row'):
            cells = {}
            for cell in row.findall('m:c', _NS):
                column = 0
                for ch in re.match(r'[A-Z]+', cell.get('r')).group():
                    column = column * 26 + ord(ch) - 64
                value = cell.find('m:v', _NS)
                if value is None:
                    text = cell.find('m:is/m:t', _NS)
                    cells[column - 1] = text.text if text is not None else None
                elif cell.get('t') == 's':
                    cells[column - 1] = shared[int(value.text)]
                elif cell.get('t') in ('str', 'b', 'e'):
                    cells[column - 1] = value.text
                else:
                    cells[column - 1] = float(value.text)
            rows.append([cells.get(i) for i in range(max(cells) + 1)] if cells else [])
        sheets[sheet.get('name')] = rows
    return sheets


def load(directory: Path = DIRECTORY) -> dict:
    import yaml  # validation tooling only (requirements-dev)
    if not available(directory):
        raise FileNotFoundError(f'IEA-15MW reference files missing in {directory}: run validation.iea15.acquire()')
    with open(directory / 'IEA-15-240-RWT.yaml', encoding='utf-8') as handle:
        model = yaml.safe_load(handle)
    return {'model': model, 'tabular': read_xlsx(directory / 'IEA-15-240-RWT_tabular.xlsx')}


# ------------------------------------------------------------------ rotor

def _table(sheet, header_row=0):
    header = sheet[header_row]
    return [dict(zip(header, row)) for row in sheet[header_row + 1:] if row and isinstance(row[0], float)]


def _polar(airfoil, configuration='default'):
    polar = next(p for p in airfoil['polars'] if p.get('configuration', 'default') == configuration)
    points = []
    for re_set in polar['re_sets']:
        alpha = np.asarray(re_set['cl']['grid'], float)
        cl = np.interp(alpha, re_set['cl']['grid'], re_set['cl']['values'])
        cd = np.interp(alpha, re_set['cd']['grid'], re_set['cd']['values'])
        alpha_deg = np.degrees(alpha) if np.max(np.abs(alpha)) < 3.5 else alpha  # radians in some windIO files
        if alpha_deg.size < 3:  # e.g. the cylinder: constant coefficients given at ±180° only
            alpha_deg, cl, cd = np.array([-180.0, 0.0, 180.0]), np.interp([-180, 0, 180], alpha_deg, cl), np.interp([-180, 0, 180], alpha_deg, cd)
        points += [{'alpha_deg': float(a), 'cl': float(c), 'cd': float(d), 'reynolds': float(re_set['re'])}
                   for a, c, d in zip(alpha_deg, cl, cd)]
    return {'name': airfoil['name'], 'points': points, 'thickness': float(airfoil.get('rthick', airfoil.get('relative_thickness', 0.2)))}


def rotor_spec(data: dict, stations: int = 40) -> dict:
    """Nova HAWT specification of the IEA-15MW rotor: chord, twist and the FFA-W3 polars along the span.

    The blade is straight in Nova: its span coordinate is projected with the 4° precone (radius r cos β, so the
    tip radius is that of the 241.35 m rotor) and the 4 m prebend is ignored; the airfoil polars are blended
    linearly in radius between the windIO airfoil stations (windIO interpolates in relative thickness)."""
    model = data['model']
    blade = model['components']['blade']
    shape = blade['outer_shape']
    cone = math.radians(float(model['components']['hub'].get('cone_angle', 0.0)))
    hub_radius = float(model['components']['hub']['diameter']) / 2
    length = float(blade['reference_axis']['z']['values'][-1])
    tip = (hub_radius + length) * math.cos(cone)
    s = np.linspace(0.0, 1.0, stations)
    radius = (hub_radius + s * length) * math.cos(cone)
    chord = np.interp(s, shape['chord']['grid'], shape['chord']['values'])
    twist = np.interp(s, shape['twist']['grid'], shape['twist']['values'])
    if np.max(np.abs(twist)) < 0.7:  # radians
        twist = np.degrees(twist)
    foils = {a['name']: a for a in model['airfoils']}
    sections, seen = [], set()
    for entry in shape['airfoils']:
        x = (hub_radius + float(entry['spanwise_position']) * length) * math.cos(cone) / tip
        if x in seen:
            continue
        seen.add(x)
        sections.append({'r_over_R': float(x), 'section': _polar(foils[entry['name']], (entry.get('configuration') or ['default'])[0])})
    return {'kind': 'hawt', 'fluid': {'preset': 'air'},
            'geometry': {'blades': int(model['assembly']['number_of_blades']), 'radius_m': tip, 'hub_radius_m': hub_radius * math.cos(cone),
                         'r_over_R': (radius / tip).tolist(), 'chord_over_R': (chord / tip).tolist(), 'twist_deg': twist.tolist(),
                         'pitch_deg': 0.0},
            'sections': sections, 'method': 'bemt',
            'corrections': {'tip_loss': 'prandtl', 'hub_loss': 'prandtl', 'high_induction': 'buhl', 'rotational_augmentation': 'none',
                            'compressibility': 'none'}}


def performance_reference(data: dict) -> list[dict]:
    """Steady operating points of the reference: wind, pitch, rotor speed and the aerodynamic power and thrust."""
    rows = _table(data['tabular']['Rotor Performance'])
    diameter = float(data['model']['assembly']['rotor_diameter'])
    area = math.pi * diameter**2 / 4
    out = []
    for r in rows:
        V = r['Wind [m/s]']
        q = 0.5 * 1.225 * area * V**2
        out.append({'wind_m_s': V, 'pitch_deg': r['Pitch [deg]'], 'rpm': r['Rotor Speed [rpm]'],
                    'aero_power_w': r['Aero Power Coefficient [-]'] * q * V, 'thrust_n': r['Thrust [MN]'] * 1e6,
                    'cp_aero': r['Aero Power Coefficient [-]'], 'ct': r['Thrust Coefficient [-]']})
    return out


def compare_performance(data: dict, stations: int = 40) -> dict:
    """Nova's rigid BEMT (4° precone, 6° tilt) at every reference operating point (same wind, pitch and rotor speed):
    aerodynamic power and thrust. The reference blades are flexible, so this measures the rigid-blade gap."""
    from nova.physics import rotors
    spec = rotor_spec(data, stations)
    rows = []
    for ref in performance_reference(data):
        case = {**spec, 'geometry': {**spec['geometry'], 'pitch_deg': ref['pitch_deg'], 'precone_deg': 4.0, 'shaft_tilt_deg': 6.0},
                'operating': {'velocity_m_s': ref['wind_m_s'], 'rpm': ref['rpm']}}
        result = rotors.analyze(case)
        perf = result['performance']
        rows.append({**ref, 'nova_power_w': float(perf['power_w']), 'nova_thrust_n': float(perf['thrust_n']),
                     'power_error_pct': (perf['power_w'] - ref['aero_power_w']) / ref['aero_power_w'] * 100,
                     'thrust_error_pct': (perf['thrust_n'] - ref['thrust_n']) / ref['thrust_n'] * 100,
                     'converged': bool(result.get('converged', True))})
    return {'rows': rows, 'source': CITATION, 'commit': COMMIT, 'licence': LICENCE}


def design_point(data: dict, stations: int = 40) -> dict:
    """Rigid steady BEM at the design tip-speed ratio and pitch, against the report's CCBlade values (no tilt, cone or
    prebend in either: the design-point coefficients of the report are those of the aerodynamic design)."""
    from nova.physics import rotors
    spec = rotor_spec(data, stations)
    R = spec['geometry']['radius_m']
    V = 8.0
    case = {**spec, 'geometry': {**spec['geometry'], 'pitch_deg': REPORT['design_pitch_deg']},
            'operating': {'velocity_m_s': V, 'rpm': REPORT['design_tsr'] * V / R * 30 / math.pi}}
    perf = rotors.analyze(case)['performance']
    q = 0.5 * 1.225 * math.pi * R**2 * V**2
    cp, ct = perf['power_w'] / (q * V), perf['thrust_n'] / q
    return {'cp': cp, 'ct': ct, 'cp_reference': REPORT['design_cp'], 'ct_reference': REPORT['design_ct'],
            'cp_error_pct': (cp / REPORT['design_cp'] - 1) * 100, 'ct_error_pct': (ct / REPORT['design_ct'] - 1) * 100}


def elastodyn_blade(path: Path) -> list[dict]:
    """Distributed blade properties of an ElastoDyn blade file (fraction, pitch axis, structural twist, mass, EI flap, EI edge)."""
    rows, inside = [], False
    for line in path.read_text(encoding='utf-8').splitlines():
        if 'DISTRIBUTED BLADE PROPERTIES' in line:
            inside = True
            continue
        if inside and line.startswith('---'):
            break
        parts = line.split()
        if inside and len(parts) == 6:
            try:
                rows.append(dict(zip(('fraction', 'pitch_axis', 'twist_deg', 'mass_kg_m', 'flap_nm2', 'edge_nm2'), map(float, parts))))
            except ValueError:
                continue
    if len(rows) < 2:
        raise ValueError(f'{path.name}: no distributed blade properties found')
    return rows


def blade_modes_report(data: dict, directory: Path = DIRECTORY / 'v1.0') -> dict:
    """Blade mass and first clamped flap and edge frequencies of the v1.0 blade with Nova's beam, against the report."""
    from nova.adapters import openfast_structure as st
    from nova.blocks import structural
    rows = elastodyn_blade(directory / 'IEA-15-240-RWT_ElastoDyn_blade.dat')
    L = REPORT['blade_length_m']
    mass = float(np.trapezoid([r['mass_kg_m'] for r in rows], [r['fraction'] * L for r in rows]))
    blade = st.blade_record({'stations': [{'span_fraction': r['fraction'], 'mass_per_length_kg_m': r['mass_kg_m'], 'flap_stiffness_nm2': r['flap_nm2'],
                                           'edge_stiffness_nm2': r['edge_nm2'], 'structural_twist_deg': r['twist_deg']} for r in rows],
                             'tip_mass_kg': 0.0, 'flap_damping_pct': 0.0, 'edge_damping_pct': 0.0})
    out = structural.blade_modes({'config': {'flap_modes': 1, 'edge_modes': 1, 'torsion_modes': 0}}, {'blade': blade, 'spec': rotor_spec(data, 20)})
    modes = {m['label']: m['frequency_hz'] for m in out['modal']['modes']}
    flap, edge = modes['Blade flap 1'], modes['Blade edge 1']
    return {'blade_mass_kg': mass, 'first_flap_hz': flap, 'first_edge_hz': edge,
            'mass_error_pct': (mass / REPORT['blade_mass_kg'] - 1) * 100, 'flap_error_pct': (flap / REPORT['first_flap_hz'] - 1) * 100,
            'edge_error_pct': (edge / REPORT['first_edge_hz'] - 1) * 100}


# ------------------------------------------------------------------ composite blade sections

def _grid(item, x, default=None):
    if item is None:
        return default
    if isinstance(item, (int, float)):
        return float(item)
    return float(np.interp(x, item['grid'], item['values']))


class WindIOBlade:
    """The windIO blade structure resolved at a span station: airfoil outline, laminate at every point of the outline
    (layers placed by their non-dimensional arc position, from the suction-side trailing edge, s = 0, round the leading
    edge to the pressure-side trailing edge, s = 1) and the shear webs."""

    def __init__(self, model: dict):
        from nova.physics.layup import stiffness
        blade = model['components']['blade']
        self.shape = blade['outer_shape']
        self.structure = blade['structure']
        self.length = float(blade['reference_axis']['z']['values'][-1])
        self.anchors = {a['name']: a for a in self.structure['anchors']}
        for web in self.structure['webs']:
            for a in web.get('anchors') or []:
                self.anchors.setdefault(a['name'], a)
        self.plies = {}
        for m in model['materials']:
            if m['name'] not in {layer['material'] for layer in self.structure['layers']}:
                continue
            if m.get('orth'):
                E, G, nu = m['E'], m['G'], m['nu']
                material = {'E1_pa': E[0], 'E2_pa': E[1], 'G12_pa': G[0], 'nu12': nu[0], 'density_kg_m3': m['rho']}
            else:
                material = {'E_pa': m['E'], 'G_pa': m['G'], 'density_kg_m3': m['rho']}
            self.plies[m['name']] = stiffness(material, m['name'])
        foils = {a['name']: a for a in model['airfoils']}
        family = sorted({e['name'] for e in self.shape['airfoils']}, key=lambda n: foils[n]['rthick'])
        self.family = [(foils[n]['rthick'], foils[n]['coordinates']) for n in family]

    def _arc(self, ref, x, handle):
        if isinstance(ref, dict) and 'anchor' in ref:
            anchor = self.anchors[ref['anchor']['name']]
            return _grid(anchor[ref['anchor']['handle']], x)
        return _grid(ref, x)

    def coordinates(self, x, points=161):
        """Airfoil at span fraction x, blended in relative thickness between the two neighbouring airfoils of the family."""
        from nova.physics.section_properties import coordinate_outline
        t = _grid(self.shape['rthick'], x)
        ts = [f[0] for f in self.family]
        t = min(max(t, ts[0]), ts[-1])
        k = int(np.clip(np.searchsorted(ts, t) - 1, 0, len(ts) - 2))
        w = (t - ts[k]) / (ts[k + 1] - ts[k]) if ts[k + 1] > ts[k] else 0.0
        (ua, la), (ub, lb) = (coordinate_outline(self.family[i][1], points) for i in (k, k + 1))
        upper, lower = (1 - w) * ua + w * ub, (1 - w) * la + w * lb
        loop = np.vstack([upper[::-1], lower[1:]])
        return {'x': loop[:, 0].tolist(), 'y': loop[:, 1].tolist()}

    def section(self, x, points=161):
        """Arguments of nova.physics.section_properties.properties for the station at span fraction x."""
        from nova.physics.layup import Laminate
        from nova.physics.section_properties import coordinate_outline
        chord = _grid(self.shape['chord'], x)
        coords = self.coordinates(x, points)
        upper, lower = coordinate_outline(coords, 400)

        def arcs(curve):
            return np.concatenate([[0.0], np.cumsum(np.hypot(*np.diff(curve, axis=0).T))])
        su, sl = arcs(upper), arcs(lower)
        total = su[-1] + sl[-1]

        def nd_arc(y, surface):
            if surface == 'upper':
                return (su[-1] - np.interp(y, upper[:, 0], su)) / total
            return (su[-1] + np.interp(y, lower[:, 0], sl)) / total

        def chord_at(s):
            arc = s * total
            if arc <= su[-1]:
                return float(np.interp(su[-1] - arc, su, upper[:, 0])), 'upper'
            return float(np.interp(arc - su[-1], sl, lower[:, 0])), 'lower'

        shell = []
        for layer in self.structure['layers']:
            if 'web' in layer:
                continue
            t = _grid(layer.get('thickness'), x, 0.0)
            if t <= 0:
                continue
            a, b = self._arc(layer['start_nd_arc'], x, 'start'), self._arc(layer['end_nd_arc'], x, 'end')
            shell.append((min(a, b), max(a, b), t, _grid(layer.get('fiber_orientation'), x, 0.0), layer['material']))
        cache = {}

        def region(y, surface):
            s = 0.0 if surface == 'te' else nd_arc(min(max(y, 0.0), 1.0), surface)
            key = tuple(i for i, (a, b, *_rest) in enumerate(shell) if a - 1e-9 <= s <= b + 1e-9)
            if key not in cache:
                laminate = Laminate()
                for i in key:
                    a, b, t, angle, material = shell[i]
                    Q, rho = self.plies[material]
                    laminate.add(Q, rho, t, angle, material)
                wall = laminate.wall()
                if wall is None:
                    raise ValueError(f'No laminate at span {x:.3f}, arc {s:.3f}')
                wall['components'] = [shell[i][4] for i in key]
                cache[key] = wall
            return cache[key]

        webs = []
        for web in self.structure['webs']:
            layers = [l for l in self.structure['layers'] if l.get('web') == web['name']]
            laminate = Laminate()
            for layer in layers:
                t = _grid(layer.get('thickness'), x, 0.0)
                if t > 0:
                    Q, rho = self.plies[layer['material']]
                    laminate.add(Q, rho, t, _grid(layer.get('fiber_orientation'), x, 0.0), layer['material'])
            wall = laminate.wall()
            if wall is None:
                continue
            start, end = self._arc(web['start_nd_arc'], x, 'start'), self._arc(web['end_nd_arc'], x, 'end')
            (ys, _), (yp, _) = chord_at(start), chord_at(end)
            webs.append({'position': 0.5 * (ys + yp), 'E_pa': wall['E'], 'G_pa': wall['G'], 'density_kg_m3': wall['rho'],
                         'thickness_m': wall['t'], 'materials': wall['materials'], 'name': web['name']})
        return {'chord': chord, 'code': coords, 'region': region, 'webs': webs}


def beam_reference(data: dict) -> list[dict]:
    """Section properties of the repository's beam model (BeamDyn 6×6 matrices at the reference axis), reduced to the
    quantities of a thin-wall section analysis: mass per length, EA, the principal bending stiffnesses about the
    neutral axis (Schur complement of the axial term) and the torsional stiffness about the shear centre."""
    sheet = data['tabular']['Blade Structural Properties']
    header = sheet[1]
    out = []
    for row in sheet[2:]:
        if not row or not isinstance(row[0], float):
            continue
        r = dict(zip(['s'] + header[1:], row))
        K = np.array([[r[f'K_{min(i, j)}{max(i, j)}'] for j in range(1, 7)] for i in range(1, 7)])
        axial = K[2, 2]
        bending = K[3:5, 3:5] - np.outer(K[2, 3:5], K[2, 3:5]) / axial
        lo, hi = np.linalg.eigvalsh(bending)
        shear = K[0:2, 0:2]
        torsion = K[5, 5] - K[5, 0:2] @ np.linalg.solve(shear, K[0:2, 5])
        out.append({'fraction': r['s'], 'mass_kg_m': r['M_11'], 'EA_n': axial, 'EI_flap_nm2': lo, 'EI_edge_nm2': hi, 'GJ_nm2': torsion})
    return out


def compare_sections(data: dict, points: int = 161) -> list[dict]:
    """Nova's thin-wall composite section (classical lamination theory, multi-cell torsion) from the windIO layup,
    against the repository's beam properties at the same span stations."""
    from nova.physics.section_properties import properties
    blade = WindIOBlade(data['model'])
    rows = []
    for ref in beam_reference(data):
        x = ref['fraction']
        args = blade.section(x, points)
        p = properties(args['chord'], args['code'], region=args['region'], webs=args['webs'], points=points)
        row = {'fraction': x, 'chord_m': args['chord'], 'webs': len(args['webs'])}
        for key in ('mass_kg_m', 'EA_n', 'EI_flap_nm2', 'EI_edge_nm2', 'GJ_nm2'):
            row[key] = p[key]
            row[f'{key}_reference'] = ref[key]
            row[f'{key}_error_pct'] = (p[key] / ref[key] - 1) * 100
        rows.append(row)
    return rows


def composite_blade(data: dict) -> dict:
    """Blade-level effect of the section model: mass and first clamped flap and edge frequencies of the blade built from
    Nova's composite sections, against the same beam solver fed with the repository's beam properties."""
    from nova.adapters import openfast_structure as st
    from nova.blocks import structural
    rows = compare_sections(data)
    reference = beam_reference(data)
    spec = rotor_spec(data, 20)
    length = float(data['model']['components']['blade']['reference_axis']['z']['values'][-1])

    def evaluate(items):
        stations = [{'span_fraction': r['fraction'], 'mass_per_length_kg_m': r['mass_kg_m'], 'flap_stiffness_nm2': r['EI_flap_nm2'],
                     'edge_stiffness_nm2': r['EI_edge_nm2']} for r in items]
        blade = st.blade_record({'stations': stations, 'tip_mass_kg': 0.0, 'flap_damping_pct': 0.0, 'edge_damping_pct': 0.0})
        out = structural.blade_modes({'config': {'flap_modes': 1, 'edge_modes': 1, 'torsion_modes': 0}}, {'blade': blade, 'spec': spec})
        modes = {m['label']: m['frequency_hz'] for m in out['modal']['modes']}
        mass = float(np.trapezoid([s['mass_per_length_kg_m'] for s in stations], [s['span_fraction'] * length for s in stations]))
        return {'mass_kg': mass, 'flap_hz': modes['Blade flap 1'], 'edge_hz': modes['Blade edge 1']}
    nova, ref = evaluate(rows), evaluate(reference)
    return {'nova': nova, 'reference': ref, 'sections': rows,
            **{f'{k}_error_pct': (nova[k] / ref[k] - 1) * 100 for k in nova}}


def steady_aeroelastic(data: dict, winds=None) -> list[dict]:
    """Nova's steady aeroelastic rotor (BEM on the deflected blade, rotating beam with the repository's beam properties,
    4° precone, 6° shaft tilt, the 4 m prebend) at the reference operating points, against the repository's steady-state
    performance (OpenFAST with flexible blades and ROSCO)."""
    from nova.adapters import openfast_structure as st
    from nova.physics import aeroelastic
    model = data['model']
    blade_def = model['components']['blade']
    shape = blade_def['outer_shape']
    stations = [{'span_fraction': r['fraction'], 'mass_per_length_kg_m': r['mass_kg_m'], 'flap_stiffness_nm2': r['EI_flap_nm2'],
                 'edge_stiffness_nm2': r['EI_edge_nm2']} for r in beam_reference(data)]
    blade = st.blade_record({'stations': stations, 'tip_mass_kg': 0.0, 'flap_damping_pct': 3.0, 'edge_damping_pct': 3.0})
    axis = blade_def['reference_axis']['x']
    cone = float(model['components']['hub'].get('cone_angle', 0.0))
    tilt = float(model['components'].get('drivetrain', {}).get('outer_shape', {}).get('uptilt', math.radians(6.0)))
    tilt = math.degrees(tilt) if tilt < 1.0 else tilt
    spec = rotor_spec(data)
    rows = []
    for ref in performance_reference(data):
        if winds is not None and not any(abs(ref['wind_m_s'] - w) < 0.05 for w in winds):
            continue
        case = {**spec, 'geometry': {**spec['geometry'], 'pitch_deg': ref['pitch_deg']}, 'operating': {'velocity_m_s': ref['wind_m_s'], 'rpm': ref['rpm']}}
        out = aeroelastic.solve(case, blade, precone_deg=cone, tilt_deg=tilt,
                                twist=lambda x: np.interp(x, shape['twist']['grid'], shape['twist']['values']),
                                prebend=(np.asarray(axis['grid'], float), np.asarray(axis['values'], float)))
        rows.append({'wind_m_s': ref['wind_m_s'], 'cp': out['CP'], 'ct': out['CT'], 'cp_reference': ref['cp_aero'], 'ct_reference': ref['ct'],
                     'cp_error_pct': (out['CP'] / ref['cp_aero'] - 1) * 100, 'ct_error_pct': (out['CT'] / ref['ct'] - 1) * 100,
                     'tip_flap_m': out['tip_flap_m'], 'converged': out['converged']})
    return rows


# ------------------------------------------------------------------ tower and monopile

SOIL_POINTS = 10  # spring sets along the embedded pile, as in WISDEM's monopile model


def embedded_springs(depth, diameter, shear_modulus, poisson):
    """Spring constants of an embedded circular foundation at embedment `depth` (Arya, O'Neill & Pincus 1979, as written
    in Appendix B.2 of the report and in WISDEM's TowerSoil): lateral N/m, rocking N·m/rad, vertical N/m, torsional N·m/rad."""
    G, nu, r0 = shear_modulus, poisson, diameter / 2
    h = depth / r0
    vertical = 4 * G * r0 * (1 + 0.6 * (1 - nu) * h) / (1 - nu)
    lateral = 32 * (1 - nu) * G * r0 * (1 + 0.55 * (2 - nu) * h) / (7 - 8 * nu)
    rocking = 8 * G * r0**3 * (1 + 1.2 * (1 - nu) * h + 0.2 * (2 - nu) * h**3) / (3 * (1 - nu))
    torsional = 16 * G * r0**3 / 3
    return lateral, rocking, vertical, torsional


def _support_stations(directory: Path):
    sheet = read_xlsx(directory / 'IEA-15-240-RWT_tabular.xlsx')['Tower Properties']
    rows = [r for r in sheet[1:] if r and isinstance(r[1], (int, float))]
    return {name: np.array([float(r[i]) for r in rows]) for i, name in
            ((1, 'z'), (2, 'od'), (4, 'mass'), (5, 'inertia'), (7, 'ei'), (9, 'gj'), (10, 'ea'))}


def support_structure_modes(data: dict, directory: Path = DIRECTORY / 'v1.0', base: str = 'soil') -> dict:
    """First fore-aft and side-to-side modes of the v1.0 tower and monopile with the parked rotor–nacelle assembly.

    `base`: 'soil' — the monopile from its toe with the report's soil springs at SOIL_POINTS depths along the embedded
    length (WISDEM's arrangement); 'mudline' — clamped at the mud line. Tabulated mass and rotary inertia are of the
    bare steel tube, so they are multiplied by the report's 7 % outfitting factor; the 100 t transition piece sits at
    the tower base. The rotor–nacelle assembly is a rigid body at its centre of mass (tabular overview) whose rotary
    inertia is the rotor's (v1.0 blades, about the shaft and half of it about the two other axes); hub and nacelle
    rotary inertias are left out. No hydrodynamic added mass."""
    from nova.adapters import openfast_structure as st
    from nova.physics import modal
    s = _support_stations(directory)
    overview = {str(r[0]): r[1] for r in read_xlsx(directory / 'IEA-15-240-RWT_tabular.xlsx')['Overview'] if r and len(r) > 1}
    rna_mass = float(overview['RNA mass [t]']) * 1e3
    cm = [float(v) for v in str(overview['RNA center of mass from tower top [m]']).strip('[]').split(',')]
    embedment = float(overview['Monopile embedment depth [m]'])
    toe = float(s['z'][0])
    mudline = toe + embedment
    start = toe if base == 'soil' else mudline
    keep = s['z'] >= start - 1e-9
    z = s['z'][keep]
    height = float(z[-1] - z[0])
    out = REPORT['outfitting_factor']
    stations = [{'height_fraction': float((zi - z[0]) / height), 'mass_per_length_kg_m': out * m, 'fore_aft_stiffness_nm2': ei,
                 'side_side_stiffness_nm2': ei, 'axial_stiffness_n': ea, 'torsional_stiffness_nm2': gj,
                 'fore_aft_inertia_kg_m': out * i, 'side_side_inertia_kg_m': out * i, 'torsional_inertia_kg_m': 2 * out * i}
                for zi, m, ei, ea, gj, i in zip(z, s['mass'][keep], s['ei'][keep], s['ea'][keep], s['gj'][keep], s['inertia'][keep])]
    config = {'shape': 'table', 'height_m': height, 'stations': stations}
    springs = []
    if base == 'soil':
        diameter = float(s['od'][0])
        args = (diameter, REPORT['soil_shear_modulus_pa'], REPORT['soil_poisson'])
        lateral, rocking, vertical, torsional = embedded_springs(embedment, *args)
        config['foundation'] = {'model': 'springs', 'lateral_stiffness_n_m': lateral, 'rocking_stiffness_nm_rad': rocking,
                                'vertical_stiffness_n_m': vertical, 'torsional_stiffness_nm_rad': torsional}
        for depth in np.linspace(embedment, 0.0, SOIL_POINTS)[1:]:
            lateral, rocking, vertical, torsional = embedded_springs(depth, *args)
            springs.append(((embedment - depth) / height, (vertical, lateral, lateral, torsional, rocking, rocking)))
    tower = st.tower_record(config)
    blade = elastodyn_blade(directory / 'IEA-15-240-RWT_ElastoDyn_blade.dat')
    span = np.array([b['fraction'] for b in blade]) * REPORT['blade_length_m']
    radius = rotor_spec(data)['geometry']['hub_radius_m'] + span
    polar = 3 * float(np.trapezoid(np.array([b['mass_kg_m'] for b in blade]) * radius**2, span))
    # tower frame: x up, y lateral, z downwind; the tabulated centre of mass is (downwind, lateral, up)
    beam = modal.tower_beam(tower, [(rna_mass, (cm[2], cm[1], cm[0]), np.diag([polar / 2, polar / 2, polar]))])
    beam.add_body((REPORT_TRANSITION_Z - z[0]) / height, mass=REPORT['transition_piece_kg'])
    for position, stiffness in springs:
        beam.add_spring(position, stiffness)
    found = modal.pick(modal.solve(beam, component='tower'), {'fa': 1, 'ss': 1})
    fa, ss = found['fa'][0]['natural_hz'], found['ss'][0]['natural_hz']
    reference = REPORT['tower_monopile_hz']
    return {'base': base, 'fore_aft_hz': fa, 'side_side_hz': ss, 'reference_hz': reference,
            'fore_aft_error_pct': (fa / reference - 1) * 100, 'side_side_error_pct': (ss / reference - 1) * 100,
            'structure_mass_kg': beam.mass_kg - rna_mass, 'rna_mass_kg': rna_mass, 'rotor_polar_inertia_kg_m2': polar}


REPORT_TRANSITION_Z = 15.0  # transition piece height, m (tabular overview)


if __name__ == '__main__':  # python -m validation.iea15: fetch the pinned reference files and print the checks
    acquire()
    acquire_report_release()
    reference = load()
    print('design point', design_point(reference))
    print('blade (v1.0)', blade_modes_report(reference))
    for base in ('soil', 'mudline'):
        print(f'tower and monopile, {base}', support_structure_modes(reference, base=base))
