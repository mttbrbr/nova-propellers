"""OpenFAST structural linearisation block: coupled rotor–tower modes beside Nova's 3-D beam modes.

For every requested rotor speed the block writes Nova's flexible ElastoDyn case with aerodynamics,
inflow and gravity off, runs the configured OpenFAST executable, applies the multi-blade coordinate
transform and lists the fixed-frame modes. The same structure is solved by Nova's 3-D beam and each
OpenFAST mode is paired with its Nova counterpart (collective ↔ rotating-frame mode, backward/forward
whirl ↔ f ∓ Ω/2π, tower ↔ tower), so the two models can be compared mode by mode.
"""
import math
import shutil
import time
import uuid
from pathlib import Path

import numpy as np

from nova.adapters import openfast_linear
from nova.physics import modal

from . import structural

IDENTIFIED = 0.5  # minimum energy share for a mode to be compared with Nova
NOVA_KEYS = {'flap1': ('blade', 'flap', 0), 'flap2': ('blade', 'flap', 1), 'edge1': ('blade', 'edge', 0),
             'tower_fa1': ('tower', 'fa', 0), 'tower_fa2': ('tower', 'fa', 1), 'tower_ss1': ('tower', 'ss', 0),
             'tower_ss2': ('tower', 'ss', 1)}


class LinearizationBlockError(ValueError):
    pass


def _integration(config):
    from nova.infrastructure import library
    integrations = [r for r in library.list_records('integration') if r.get('adapter_id') == 'openfast']
    chosen = config.get('integration_id') or ''
    integration = next((r for r in integrations if r['id'] == chosen), None) if chosen else (integrations[0] if integrations else None)
    if integration is None:
        raise LinearizationBlockError('No OpenFAST executable is configured: add one in Settings → Integrations')
    return Path(integration['executable'])


def _speeds(config, operating):
    speeds = config.get('rpm') or ([0.0, operating] if operating else [0.0])
    if not isinstance(speeds, list) or not 1 <= len(speeds) <= 12:
        raise LinearizationBlockError('rpm must be a list of 1–12 rotor speeds')
    for value in speeds:
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or not 0 <= value <= 1e4:
            raise LinearizationBlockError('Rotor speeds must be numbers between 0 and 10000 rpm')
    return sorted({float(v) for v in speeds})


def _nova(args, rpm):
    """Nova 3-D beam frequencies for the ElastoDyn degrees of freedom at `rpm` (Hz)."""
    rotor = structural._rotor(args['spec'])
    length = rotor['tip'] - rotor['hub']
    blade = modal.blade_beam(args['blade'], length, rotor['twist'])
    found = modal.pick(modal.solve(blade, omega=rpm * math.pi / 30, hub_radius=rotor['hub']), {'flap': 2, 'edge': 1})
    bodies, _, _ = structural._top_bodies({}, args)
    tower = modal.tower_beam(args['tower'], bodies)
    tower_found = modal.pick(modal.solve(tower, component='tower'), {'fa': 2, 'ss': 2})
    values = {}
    for key, (component, family, k) in NOVA_KEYS.items():
        modes = (found if component == 'blade' else tower_found).get(family, [])
        if k < len(modes):
            values[key] = modes[k]['natural_hz']
    return values


def _counterpart(label, nova, rpm):
    base = label
    for prefix in ('collective_', 'bw_', 'fw_', 'cyclic_a_', 'cyclic_b_'):
        if label.startswith(prefix):
            base = label[len(prefix):]
            break
    f = nova.get(base)
    if f is None:
        return None
    if label.startswith('bw_'):
        return abs(f - rpm / 60.0)
    if label.startswith('fw_'):
        return f + rpm / 60.0
    return f


def run(node, args, cancelled=None, progress=None):
    import database
    from nova.adapters.process import ProcessCancelled, ProcessFailure, ProcessSpec, run_process
    config = node.get('config', {})
    executable = _integration(config)
    rotor = structural._rotor(args['spec'])
    speeds = _speeds(config, rotor['rpm'])
    timeout = config.get('timeout_seconds', 900.0)
    if isinstance(timeout, bool) or not isinstance(timeout, (int, float)) or not 10 <= timeout <= 3600:
        raise LinearizationBlockError('timeout_seconds must be between 10 and 3600')
    structure = {k: args[k] for k in ('hub', 'nacelle', 'tower', 'blade')}
    root = database.DB_PATH.parent / 'external-runs' / f'linearization-{uuid.uuid4()}'
    root.mkdir(parents=True)
    rows, notes = [], []
    try:
        for i, rpm in enumerate(speeds):
            if cancelled and cancelled():
                raise InterruptedError('Run cancelled')
            if progress:
                progress(f'OpenFAST linearisation {i + 1}/{len(speeds)} at {rpm:g} rpm')
            folder = root / f'rpm-{i + 1:02d}'
            try:
                case = openfast_linear.write_linearization_case(args['spec'], structure, rpm, folder)
            except openfast_linear.LinearizationError as exc:
                raise LinearizationBlockError(str(exc)) from exc
            if i == 0:
                notes += case['assumptions']
            started = time.monotonic()
            try:
                run_process(ProcessSpec(executable, (case['input_file'],), float(timeout)), folder,
                            cancelled=cancelled)
            except ProcessCancelled as exc:
                raise InterruptedError('Run cancelled') from exc
            except (ProcessFailure, OSError, ValueError) as exc:
                log = getattr(getattr(exc, 'result', None), 'log', '') or ''
                raise LinearizationBlockError(f'OpenFAST failed at {rpm:g} rpm: {exc} {log[-400:]}'.strip()) from exc
            try:
                found = openfast_linear.read_case(folder, case['stem'])
            except openfast_linear.LinearizationError as exc:
                raise LinearizationBlockError(str(exc)) from exc
            nova = _nova(args, rpm)
            for m in found:
                reference = _counterpart(m['label'], nova, rpm) if m['share'] >= IDENTIFIED else None
                rows.append({'rpm': rpm, 'mode': m['label'], 'openfast_hz': m['natural_hz'], 'damping_ratio': m['damping_ratio'],
                             'share': round(m['share'], 3), 'nova_hz': reference,
                             'difference_pct': None if not reference else (m['natural_hz'] - reference) / reference * 100.0,
                             'seconds': round(time.monotonic() - started, 2)})
    finally:
        if not config.get('keep_files', False):
            shutil.rmtree(root, ignore_errors=True)
    last = max(speeds)
    record = {f'openfast_{r["mode"]}_hz': r['openfast_hz'] for r in rows if r['rpm'] == last}
    compared = [abs(r['difference_pct']) for r in rows if r['difference_pct'] is not None]
    record['max_difference_pct'] = float(np.max(compared)) if compared else None
    record['rpm'] = last
    weak = sorted({r['mode'] for r in rows if r['share'] < IDENTIFIED})
    if weak:
        notes.append(f'Strongly coupled, not compared (energy share below {IDENTIFIED:g}): {", ".join(weak)}')
    notes.append('Nova column: 3-D beam with the same data (structural twist = aerodynamic twist, no precone); collective modes '
                 'are compared with the rotating-frame blade modes, backward/forward whirl with f ∓ Ω/2π')
    if args['hub'].get('precone_deg'):
        notes.append(f'OpenFAST includes the {args["hub"]["precone_deg"]:g}° precone, Nova does not')
    return {'table': {'kind': 'openfast_linearization', 'rows': rows}, 'values': record, 'notes': notes}
