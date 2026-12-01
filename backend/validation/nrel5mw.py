"""NREL 5-MW reference wind turbine (land-based): full-system natural frequencies, code-to-code.

Structural input: the ElastoDyn files of the OpenFAST regression tests (OpenFAST/r-test, Apache License 2.0), fetched at
a pinned commit and checked against their SHA-256 into the local-only ``validation/reference_data`` directory.
Reference values: Table 9-1 of

    J. Jonkman, S. Butterfield, W. Musial, G. Scott. Definition of a 5-MW Reference Wind Turbine for Offshore System
    Development. NREL/TP-500-38060, National Renewable Energy Laboratory, 2009. https://www.osti.gov/servlets/purl/947422

(FAST eigenanalysis of the stationary turbine, high-speed shaft brake engaged, blades at 0° pitch, no aerodynamics).
Only the frequencies are quoted. This is a code-to-code comparison, not a validation against measurements.
"""
from __future__ import annotations

import hashlib
import re
import urllib.request
from pathlib import Path

import numpy as np

REPOSITORY = 'OpenFAST/r-test'
COMMIT = 'dd5feaaaa500ba7283140107806300d551cff0a7'
FILES = {
    'glue-codes/openfast/5MW_Baseline/NRELOffshrBsline5MW_Blade.dat': '615b5352843f118e85c02616f8a0ae401e34c1df07d6dd3ed6f77bdd3d4198b5',
    'glue-codes/openfast/5MW_Baseline/NRELOffshrBsline5MW_Onshore_ElastoDyn_Tower.dat': '86821e9795ee5dff15914a71919bacd33debe14b276211c120e5289b821666c3',
    'glue-codes/openfast/5MW_Land_AeroMap/NRELOffshrBsline5MW_Onshore_ElastoDyn.dat': '3202241af15882e3256f456032a147b5b934343c32a85da3a3ee0d42e33773b4',
    'LICENSE': 'b40930bbcf80744c86c46a12bc9da056641d722716c378f5659b9e555ef833e1',
}
AERO_FILES = {
    'glue-codes/openfast/5MW_Land_AeroMap/5MW_Land_AeroMap.outb': None,
    'glue-codes/openfast/5MW_Land_AeroMap/5MW_Land_AeroMap.drv': None,
    'glue-codes/openfast/5MW_Baseline/NRELOffshrBsline5MW_AeroDyn_blade.dat': None,
    **{f'glue-codes/openfast/5MW_Baseline/Airfoils/{name}.dat': None
       for name in ('Cylinder1', 'Cylinder2', 'DU40_A17', 'DU35_A17', 'DU30_A17', 'DU25_A17', 'DU21_A17', 'NACA64_A17')},
}
AIRFOIL_ORDER = ('Cylinder1', 'Cylinder2', 'DU40_A17', 'DU35_A17', 'DU30_A17', 'DU25_A17', 'DU21_A17', 'NACA64_A17')  # AFID 1–8
LICENCE = 'Apache-2.0'
CITATION = ('Jonkman J., Butterfield S., Musial W., Scott G., Definition of a 5-MW Reference Wind Turbine for Offshore System '
            'Development, NREL/TP-500-38060, 2009 (Table 9-1). Structural input: OpenFAST/r-test, Apache-2.0.')
DIRECTORY = Path(__file__).resolve().parent / 'reference_data' / 'nrel5mw'
# Table 9-1, FAST column (Hz). Asymmetric pairs are compared as sorted pairs (Nova's backward/forward whirl at standstill).
REPORT = {'tower_fa_1': 0.3240, 'tower_ss_1': 0.3120, 'drivetrain_1': 0.6205, 'flap_asymmetric_1': (0.6664, 0.6675), 'flap_collective_1': 0.6993,
          'edge_asymmetric_1': (1.0793, 1.0898), 'flap_asymmetric_2': (1.9223, 1.9337), 'flap_collective_2': 2.0205,
          'tower_fa_2': 2.9003, 'tower_ss_2': 2.9361, 'blade_mass_kg': 17740.0, 'tower_mass_kg': 347460.0}


def acquire(directory: Path = DIRECTORY) -> Path:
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


def available(directory: Path = DIRECTORY) -> bool:
    return all((directory / Path(p).name).is_file() for p in FILES)


def _value(text, key):
    match = re.search(r'^\s*(\S+)\s+' + re.escape(key) + r'(?=\s|$)', text, re.M)
    if not match:
        raise ValueError(f'{key} not found')
    return float(match.group(1))


def _table(path: Path, columns: int) -> np.ndarray:
    rows, inside = [], False
    for line in path.read_text(encoding='utf-8').splitlines():
        if 'DISTRIBUTED' in line:
            inside = True
            continue
        if inside and line.startswith('---'):
            break
        parts = line.split()
        if inside and len(parts) == columns:
            try:
                rows.append([float(v) for v in parts])
            except ValueError:
                continue
    return np.array(rows)


def records(directory: Path = DIRECTORY) -> dict:
    """Nova blade, tower, hub and nacelle records and a rotor specification from the ElastoDyn files."""
    from nova.adapters import openfast_structure as st
    from nova.physics import rotors
    if not available(directory):
        raise FileNotFoundError(f'NREL 5-MW files missing in {directory}: run python -m validation.nrel5mw')
    main = (directory / 'NRELOffshrBsline5MW_Onshore_ElastoDyn.dat').read_text(encoding='utf-8')
    blade_file = directory / 'NRELOffshrBsline5MW_Blade.dat'
    adjust = _value(blade_file.read_text(encoding='utf-8'), 'AdjBlMs')
    blade = _table(blade_file, 5)
    tower = _table(directory / 'NRELOffshrBsline5MW_Onshore_ElastoDyn_Tower.dat', 4)
    tip, hub_radius = _value(main, 'TipRad'), _value(main, 'HubRad')
    return {
        'blade': st.blade_record({'stations': [{'span_fraction': r[0], 'structural_twist_deg': r[1], 'mass_per_length_kg_m': r[2] * adjust,
                                                'flap_stiffness_nm2': r[3], 'edge_stiffness_nm2': r[4]} for r in blade],
                                  'tip_mass_kg': 0.0, 'flap_damping_pct': 0.0, 'edge_damping_pct': 0.0}),
        'tower': st.tower_record({'shape': 'table', 'height_m': _value(main, 'TowerHt'), 'base_height_m': _value(main, 'TowerBsHt'),
                                  'damping_pct': 0.0, 'stations': [{'height_fraction': r[0], 'mass_per_length_kg_m': r[1],
                                                                    'fore_aft_stiffness_nm2': r[2], 'side_side_stiffness_nm2': r[3]} for r in tower]}),
        'hub': st.hub_record({'mass_kg': _value(main, 'HubMass'), 'inertia_kg_m2': _value(main, 'HubIner'), 'cm_downwind_m': _value(main, 'HubCM'),
                              'precone_deg': _value(main, 'PreCone(1)')}),
        'nacelle': st.nacelle_record({'mass_kg': _value(main, 'NacMass'), 'yaw_inertia_kg_m2': _value(main, 'NacYIner'),
                                      'overhang_m': _value(main, 'OverHang'), 'shaft_tilt_deg': _value(main, 'ShftTilt'),
                                      'tower_top_to_shaft_m': _value(main, 'Twr2Shft'), 'cm_downwind_m': _value(main, 'NacCMxn'),
                                      'cm_lateral_m': _value(main, 'NacCMyn'), 'cm_up_m': _value(main, 'NacCMzn'),
                                      'drivetrain_stiffness_nm_rad': _value(main, 'DTTorSpr'), 'drivetrain_damping_nms_rad': 0.0,
                                      'generator_inertia_kg_m2': _value(main, 'GenIner'), 'gearbox_ratio': _value(main, 'GBRatio')}),
        'spec': rotors.merged({'kind': 'hawt', 'geometry': {'blades': 3, 'radius_m': tip, 'hub_radius_m': hub_radius, 'design_tsr': 7.0},
                               'operating': {'velocity_m_s': 11.4, 'rpm': 12.1}}),
        'blade_length_m': tip - hub_radius,
        'blade_mass_kg': float(np.trapezoid(blade[:, 2] * adjust, blade[:, 0] * (tip - hub_radius))),
        'tower_mass_kg': float(np.trapezoid(tower[:, 1], tower[:, 0] * _value(main, 'TowerHt'))),
    }


def standstill_frequencies(directory: Path = DIRECTORY) -> dict:
    """Nova's coupled rotor–tower modes of the parked turbine (multi-blade coordinates, rotor speed ≈ 0)."""
    from nova.blocks import structural
    parts = records(directory)
    # Table 9-1: stationary turbine with the high-speed shaft brake engaged, no aerodynamics (drivetrain damping left out
    # like the other structural damping, so that frequencies are undamped)
    out = structural.campbell({'config': {'rpm_max': 0.5, 'points': 3, 'flap_modes': 2, 'edge_modes': 1, 'tower_modes': 2, 'coupling': 'mbc',
                                          'brake': True}},
                              {k: parts[k] for k in ('blade', 'spec', 'tower', 'nacelle', 'hub')})
    f = {c['label']: c['frequency_hz'][0] for c in out['modal']['campbell']['curves']}
    nova = {'tower_fa_1': f['Tower fore-aft 1'], 'tower_ss_1': f['Tower side-side 1'], 'drivetrain_1': f['Drivetrain torsion 1'],
            'flap_asymmetric_1': tuple(sorted((f['Blade flap BW 1'], f['Blade flap FW 1']))), 'flap_collective_1': f['Blade flap collective 1'],
            'edge_asymmetric_1': tuple(sorted((f['Blade edge BW 1'], f['Blade edge FW 1']))),
            'flap_asymmetric_2': tuple(sorted((f['Blade flap BW 2'], f['Blade flap FW 2']))), 'flap_collective_2': f['Blade flap collective 2'],
            'tower_fa_2': f['Tower fore-aft 2'], 'tower_ss_2': f['Tower side-side 2'],
            'blade_mass_kg': parts['blade_mass_kg'], 'tower_mass_kg': parts['tower_mass_kg']}
    errors = {}
    for key, ref in REPORT.items():
        value = nova[key]
        errors[key] = [(v / r - 1) * 100 for v, r in zip(value, ref)] if isinstance(ref, tuple) else (value / ref - 1) * 100
    return {'nova': nova, 'reference': REPORT, 'errors_pct': errors}


def _aero_directory(directory: Path) -> Path:
    return directory / 'aero'


def acquire_aero(directory: Path = DIRECTORY) -> Path:
    target_dir = _aero_directory(directory)
    target_dir.mkdir(parents=True, exist_ok=True)
    for path in AERO_FILES:
        target = target_dir / Path(path).name
        if not target.is_file():
            with urllib.request.urlopen(f'https://raw.githubusercontent.com/{REPOSITORY}/{COMMIT}/{path}', timeout=60) as response:  # noqa: S310
                target.write_bytes(response.read())
    return target_dir


def aero_available(directory: Path = DIRECTORY) -> bool:
    return all((_aero_directory(directory) / Path(p).name).is_file() for p in AERO_FILES)


def read_outb(path: Path) -> dict:
    """Channels of an OpenFAST binary output file (all FileFmtID variants)."""
    import struct
    data = path.read_bytes()
    pos = 0

    def take(fmt):
        nonlocal pos
        values = struct.unpack_from('<' + fmt, data, pos)
        pos += struct.calcsize('<' + fmt)
        return values
    file_id, = take('h')
    width = take('h')[0] if file_id == 4 else 10
    channels, steps = take('ii')
    take('dd')
    if file_id == 3:
        scale, offset = np.ones(channels), np.zeros(channels)
    else:
        scale, offset = np.array(take(f'{channels}f')), np.array(take(f'{channels}f'))
    length, = take('i')
    pos += length
    names = [data[pos + i * width:pos + (i + 1) * width].decode('ascii').strip() for i in range(channels + 1)]
    pos += 2 * (channels + 1) * width
    if file_id == 1:
        pos += 4 * steps
    raw = np.frombuffer(data, '<f8' if file_id == 3 else '<i2', steps * channels, pos).astype(float).reshape(steps, channels)
    values = raw if file_id == 3 else (raw - offset) / scale
    return {name: values[:, i] for i, name in enumerate(names[1:])}


def read_airfoil(path: Path) -> dict:
    """First table of an AeroDyn airfoil file: alpha (deg), cl, cd and the Reynolds number."""
    lines = path.read_text(encoding='utf-8').splitlines()
    reynolds = 1e6
    for i, line in enumerate(lines):
        parts = line.split()
        if len(parts) > 1 and parts[1] == 'Re':
            reynolds = float(parts[0]) * 1e6
        if len(parts) > 1 and parts[1] == 'NumAlf':
            count = int(parts[0])
            rows = [r.split() for r in lines[i + 1:] if r.strip() and not r.lstrip().startswith('!')][:count]
            table = np.array([[float(v) for v in r[:3]] for r in rows])
            return {'name': path.stem, 'alpha_deg': table[:, 0], 'cl': table[:, 1], 'cd': table[:, 2], 'reynolds': reynolds}
    raise ValueError(f'{path.name}: no airfoil table')


def aero_spec(directory: Path = DIRECTORY) -> dict:
    """Nova HAWT specification of the NREL 5-MW rotor from the AeroDyn blade and airfoil files (one section per node)."""
    aero = _aero_directory(directory)
    main = (directory / 'NRELOffshrBsline5MW_Onshore_ElastoDyn.dat').read_text(encoding='utf-8')
    tip, hub = _value(main, 'TipRad'), _value(main, 'HubRad')
    rows, inside = [], False
    for line in (aero / 'NRELOffshrBsline5MW_AeroDyn_blade.dat').read_text(encoding='utf-8').splitlines():
        parts = line.split()
        if len(parts) >= 7:
            try:
                rows.append([float(v) for v in parts[:7]])
            except ValueError:
                continue
    nodes = np.array(rows)
    span, twist, chord, afid = nodes[:, 0], nodes[:, 4], nodes[:, 5], nodes[:, 6].astype(int)
    radius = hub + span
    foils = {i + 1: read_airfoil(aero / f'{name}.dat') for i, name in enumerate(AIRFOIL_ORDER)}
    sections, last = [], -1.0
    for r, k in zip(radius, afid):
        x = float(r / tip)
        if x <= last + 1e-6:
            continue
        last = x
        f = foils[int(k)]
        sections.append({'r_over_R': x, 'section': {'name': f['name'], 'thickness': 0.21,
                         'points': [{'alpha_deg': float(a), 'cl': float(c), 'cd': float(d), 'reynolds': f['reynolds']}
                                    for a, c, d in zip(f['alpha_deg'], f['cl'], f['cd'])]}})
    return {'kind': 'hawt', 'fluid': {'preset': 'air'},
            'geometry': {'blades': 3, 'radius_m': tip, 'hub_radius_m': hub, 'r_over_R': (radius / tip).tolist(),
                         'chord_over_R': (chord / tip).tolist(), 'twist_deg': twist.tolist(), 'pitch_deg': 0.0,
                         'precone_deg': abs(_value(main, 'PreCone(1)')), 'shaft_tilt_deg': abs(_value(main, 'ShftTilt'))},
            'sections': sections, 'method': 'bemt',
            'corrections': {'tip_loss': 'prandtl', 'hub_loss': 'prandtl', 'high_induction': 'buhl', 'rotational_augmentation': 'none',
                            'compressibility': 'none'}}


def compare_aeromap(directory: Path = DIRECTORY, flexible: bool = False) -> list[dict]:
    """Nova at the operating points of OpenFAST's steady-state aero map (rotor speed 8 rpm, tip-speed ratio 3–15.5,
    pitch 0–25°; OpenFAST with ElastoDyn deflections): power and thrust coefficients. Rigid BEM, or Nova's steady
    aeroelastic rotor with the ElastoDyn blade."""
    from nova.physics import aeroelastic, rotors
    reference = read_outb(_aero_directory(directory) / '5MW_Land_AeroMap.outb')
    spec = aero_spec(directory)
    parts = records(directory) if flexible else None
    rows = []
    for i in range(len(reference['Pitch'])):
        case = {**spec, 'geometry': {**spec['geometry'], 'pitch_deg': float(reference['Pitch'][i])},
                'operating': {'velocity_m_s': float(reference['WindSpeed'][i]), 'rpm': float(reference['RotorSpeed'][i])}}
        if flexible:
            g = case['geometry']
            out = aeroelastic.solve({**case, 'geometry': {k: v for k, v in g.items() if k not in ('precone_deg', 'shaft_tilt_deg')}},
                                    parts['blade'], precone_deg=-g['precone_deg'], tilt_deg=g['shaft_tilt_deg'])
            cp, ct = out['CP'], out['CT']
        else:
            coefficients = rotors.analyze(case)['coefficients']
            cp, ct = coefficients['CP'], coefficients['CT']
        rows.append({'pitch_deg': float(reference['Pitch'][i]), 'tsr': float(reference['TSR'][i]), 'cp': cp, 'ct': ct,
                     'cp_reference': float(reference['RtAeroCp'][i]), 'ct_reference': float(reference['RtAeroCt'][i])})
    return rows


if __name__ == '__main__':  # python -m validation.nrel5mw: fetch the pinned files and print the comparison
    acquire()
    acquire_aero()
    for key, err in standstill_frequencies()['errors_pct'].items():
        print(key, err)
