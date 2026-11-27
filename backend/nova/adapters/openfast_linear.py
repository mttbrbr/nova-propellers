"""Structural linearisation with OpenFAST: case, `.lin` reader, multi-blade coordinate transform, modes.

The case is Nova's flexible ElastoDyn model with aerodynamics, inflow and gravity switched off, so
OpenFAST and Nova describe the same structure: only the beam theory differs (ElastoDyn assumed-mode
shapes against Nova's 3-D beam). At a positive rotor speed OpenFAST first finds the periodic steady
state (CalcSteady) and linearises at evenly spaced azimuths over one revolution; the rotating blade
states are then moved to the fixed frame with the multi-blade coordinate transform (MBC3, Bir 2008),
averaged over the azimuths, and the eigenvalues give coupled rotor–tower frequencies and damping.
"""
import math
import re
from pathlib import Path

import numpy as np
from scipy.optimize import linear_sum_assignment

from nova.adapters.openfast_case import CaseError, write_case

AZIMUTHS = 12
STEADY_REVOLUTIONS = 40
FST_SWITCHES = {'CompAero': '0', 'CompInflow': '0', 'Gravity': '0', 'Linearize': 'True', 'LinInputs': '0', 'LinOutputs': '0',
                'Twr_Kdmp': '0', 'Bld_Kdmp': '0'}


class LinearizationError(ValueError):
    pass


def _switch(text, key, value):
    text, count = re.subn(r'^(\s*)\S+(\s+' + re.escape(key) + r'\s)', lambda m: f'{value}{m.group(2)}', text, count=1, flags=re.M)
    if not count:
        raise LinearizationError(f'{key} not found in the generated OpenFAST input')
    return text


def write_linearization_case(spec, structure, rpm, directory):
    """Write Nova's flexible case for structural linearisation at `rpm` (aerodynamics, inflow and gravity off)."""
    if not math.isfinite(rpm) or rpm < 0:
        raise LinearizationError('Rotor speed must be zero or positive')
    try:
        info = write_case(spec, directory, {'duration_s': 10.0, 'dt_s': 0.01}, structure)
    except (CaseError, ValueError) as exc:
        raise LinearizationError(str(exc)) from exc
    root = Path(directory)
    fst = root / info['input_file']
    text = fst.read_text()
    for key, value in FST_SWITCHES.items():
        text = _switch(text, key, value)
    if rpm > 0:
        period = 60.0 / rpm
        text = _switch(text, 'CalcSteady', 'True')
        text = _switch(text, 'TrimCase', '3')
        text = _switch(text, 'NLinTimes', str(AZIMUTHS))
        text = _switch(text, 'TMax', f'{STEADY_REVOLUTIONS * period:.6g}')
    else:
        text = _switch(text, 'CalcSteady', 'False')
        text = _switch(text, 'NLinTimes', '1')
        text = re.sub(r'^.*\sLinTimes\s.*$', '          0    LinTimes        - List of times at which to linearize (s)', text, count=1, flags=re.M)
        text = _switch(text, 'TMax', '0.1')
    fst.write_text(text)
    elastodyn = root / f'{info["input_file"][:-4]}_ElastoDyn.dat'
    ed = elastodyn.read_text()
    ed = _switch(ed, 'RotSpeed', f'{rpm:.10g}')
    elastodyn.write_text(ed)
    stem = info['input_file'][:-4]
    return {**info, 'rpm': float(rpm), 'stem': stem,
            'assumptions': [*info['assumptions'], 'Linearisation: aerodynamics, inflow and gravity off; prescribed rotor speed']}


def read_lin(path):
    """Rotor speed (rad/s), azimuth (rad), continuous states and the A matrix of an OpenFAST `.lin` file."""
    lines = Path(path).read_text().splitlines()

    def number(label):
        for line in lines:
            if line.strip().startswith(label):
                return float(line.split(':', 1)[1].split()[0])
        raise LinearizationError(f'{label} missing in {Path(path).name}')

    omega, azimuth = number('Rotor Speed'), number('Azimuth')
    count = int(number('Number of continuous states'))
    start = next(i for i, line in enumerate(lines) if line.startswith('Order of continuous states:')) + 3
    states = []
    for line in lines[start:start + count]:
        parts = line.split(None, 4)
        states.append({'rotating': parts[2] == 'T', 'order': int(parts[3]), 'description': parts[4].strip()})
    head = next(i for i, line in enumerate(lines) if line.strip().startswith('A:'))
    if lines[head].split()[1:4:2] != [str(count), str(count)]:
        raise LinearizationError(f'Unexpected A matrix size in {Path(path).name}')
    A = np.array([[float(v) for v in lines[head + 1 + i].split()] for i in range(count)])
    return {'omega': omega, 'azimuth': azimuth, 'states': states, 'A': A}


BLADE = re.compile(r'\s+of blade (\d+)')
INTERNAL = re.compile(r'\s*\(internal DOF index[^)]*\)')


def _groups(states):
    """Split the displacement states (first half) into fixed ones and blade groups {name: [index per blade]}."""
    half = len(states) // 2
    fixed, groups = [], {}
    for i, state in enumerate(states[:half]):
        match = BLADE.search(state['description'])
        if state['rotating'] and match:
            name = BLADE.sub('', INTERNAL.sub('', state['description'])).strip()
            groups.setdefault(name, {})[int(match[1])] = i
        else:
            fixed.append(i)
    return half, fixed, {k: [v[b] for b in sorted(v)] for k, v in groups.items()}


def mbc3(lins):
    """Azimuth-averaged fixed-frame state matrix and the meaning of every transformed displacement state."""
    states = lins[0]['states']
    half, fixed, groups = _groups(states)
    blades = {len(v) for v in groups.values()}
    if len(blades) > 1 or (blades and blades.pop() < 3):
        raise LinearizationError('The multi-blade transform needs three or more blades with the same states')
    columns = [('fixed', i, None) for i in fixed]
    for name, indices in groups.items():
        columns += [(name, indices, 'collective'), (name, indices, 'cos'), (name, indices, 'sin')]
    average = np.zeros((2 * half, 2 * half))
    for lin in lins:
        if lin['states'] != states:
            raise LinearizationError('All linearisation files must have the same states')
        T, dT, ddT = (np.zeros((half, half)) for _ in range(3))
        for c, (_, index, kind) in enumerate(columns):
            if kind is None:
                T[index, c] = 1.0
                continue
            count = len(index)
            for b, row in enumerate(index):
                psi = lin['azimuth'] + 2 * np.pi * b / count
                if kind == 'collective':
                    T[row, c] = 1.0
                elif kind == 'cos':
                    T[row, c], dT[row, c], ddT[row, c] = np.cos(psi), -np.sin(psi), -np.cos(psi)
                else:
                    T[row, c], dT[row, c], ddT[row, c] = np.sin(psi), np.cos(psi), -np.sin(psi)
        # x = [q; q̇] = Tx z with q = T q̃ and q̇ = T q̃̇ + Ω T' q̃ (T' = dT/dψ, ψ̇ = Ω)
        w = lin['omega']
        Z = np.zeros((half, half))
        Tx = np.block([[T, Z], [w * dT, T]])
        dTx = w * np.block([[dT, Z], [w * ddT, dT]])
        average += np.linalg.solve(Tx, lin['A'] @ Tx - dTx)
    meaning = [_describe(states[i]['description']) if kind is None else (_describe(name), kind) for name, i, kind in
               [(n, idx, k) for n, idx, k in columns]]
    return average / len(lins), meaning


def _describe(description):
    """Short name of an ElastoDyn degree of freedom: tower fa1/ss2, flap1/flap2/edge1, …"""
    text = description.lower()
    order = re.search(r'(1st|2nd|3rd)', text)
    k = {'1st': 1, '2nd': 2, '3rd': 3}[order[1]] if order else 1
    if 'tower fore-aft' in text:
        return f'tower_fa{k}'
    if 'tower side-to-side' in text:
        return f'tower_ss{k}'
    if 'flapwise' in text:
        return f'flap{k}'
    if 'edgewise' in text:
        return f'edge{k}'
    return re.sub(r'\W+', '_', text).strip('_')[:40]


def modes(A, meaning, omega):
    """Eigenmodes of the fixed-frame system with labels.

    Every fixed state yields one mode and every blade group three (collective, backward and forward whirl,
    or two cyclic modes when the rotor is parked), so labels are assigned to modes one to one by maximising
    the share of each mode's displacement energy in the label's coordinates (Hungarian assignment); for the
    cyclic labels the whirl direction (sine coordinate lagging the cosine: forward) breaks the tie.
    """
    half = len(meaning)
    values, vectors = np.linalg.eig(A)
    keep = [k for k in np.argsort(np.abs(values)) if values[k].imag > 1e-9]
    labels = []
    for m in meaning:
        if isinstance(m, str):
            labels.append((m, m, None))
        elif m[1] == 'collective':
            labels.append((f'collective_{m[0]}', m[0], 'collective'))
        elif m[1] == 'cos':
            first, second = ('bw', 'fw') if omega > 0 else ('cyclic_a', 'cyclic_b')
            labels += [(f'{first}_{m[0]}', m[0], first), (f'{second}_{m[0]}', m[0], second)]
    score = np.zeros((len(keep), len(labels)))
    for r, k in enumerate(keep):
        q = vectors[:half, k]
        energy = np.abs(q) ** 2
        total = energy.sum() or 1.0
        for c, (_, name, kind) in enumerate(labels):
            if kind is None:
                score[r, c] = energy[meaning.index(name)] / total
                continue
            if kind == 'collective':
                score[r, c] = energy[meaning.index((name, 'collective'))] / total
                continue
            ic, js = meaning.index((name, 'cos')), meaning.index((name, 'sin'))
            share = (energy[ic] + energy[js]) / total
            lag = np.angle(q[js] / q[ic]) if abs(q[ic]) > 1e-12 else 0.0
            forward = lag < 0
            bonus = 0.0 if omega <= 0 else (0.25 if (kind == 'fw') == forward else -0.25)
            score[r, c] = share + bonus * share
    rows, cols = linear_sum_assignment(-score)
    out = []
    for r, c in sorted(zip(rows, cols)):
        lam = values[keep[r]]
        q = vectors[:half, keep[r]]
        energy = np.abs(q) ** 2
        name, _, kind = labels[c]
        if kind in (None, 'collective'):
            share = score[r, c]
        else:
            ic, js = meaning.index((labels[c][1], 'cos')), meaning.index((labels[c][1], 'sin'))
            share = (energy[ic] + energy[js]) / (energy.sum() or 1.0)
        out.append({'label': name, 'natural_hz': float(abs(lam) / (2 * np.pi)), 'frequency_hz': float(lam.imag / (2 * np.pi)),
                    'damping_ratio': float(-lam.real / abs(lam)), 'share': float(share)})
    return out


def read_case(directory, stem):
    """Modes of a finished linearisation run in `directory`."""
    files = sorted(Path(directory).glob(f'{stem}.*.lin'), key=lambda p: int(p.suffixes[-2][1:]))
    if not files:
        raise LinearizationError('OpenFAST wrote no linearisation (.lin) files')
    lins = [read_lin(f) for f in files]
    A, meaning = mbc3(lins)
    return modes(A, meaning, lins[0]['omega'])
