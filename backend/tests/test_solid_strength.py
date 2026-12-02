"""Stresses of solid propeller blades (air and marine) and the stress amplitude of a marine blade in the ship wake."""
import math

import numpy as np
import pytest

from nova.application import structure
from nova.physics import rotors


def _run(kind, **solid):
    spec = rotors.merged({'kind': kind})
    config = structure.default(spec)
    config['blade']['layup']['solid'] = {**config['blade']['layup']['solid'], **solid}
    analysis = rotors.analyze(spec)
    return structure.run(spec, config, {'result': {'analysis': analysis}, 'inputs': {'spec': spec}}), analysis, spec


@pytest.fixture(scope='module')
def marine():
    return _run('marine')


def test_propeller_blades_have_aerofoil_sections_down_to_the_hub(marine):
    out, _, _ = marine
    assert all(row['blend'] == 1.0 for row in out['sections'])


def test_root_moment_and_stress_follow_the_loads(marine):
    out, analysis, spec = marine
    blades = spec['geometry']['blades']
    r = np.array([s['radius_m'] for s in analysis['stations']])
    q = np.array([s['d_thrust_n_m'] for s in analysis['stations']]) / blades
    root = out['solid_strength']['rows'][0]
    expected = np.trapezoid(q * (r - root['radius_m']), r)  # thrust per blade times its lever arm about the root section
    assert root['flap_moment_nm'] == pytest.approx(expected, rel=0.05)
    values = out['solid_strength']['values']
    assert values['stress_reserve_factor'] == pytest.approx(values['allowable_pa'] / values['max_stress_pa'])
    assert out['metrics']['max_stress_pa'] == pytest.approx(values['max_stress_pa'])


def test_marine_blade_in_the_wake(marine):
    values = marine[0]['solid_strength']['values']
    assert 0 < values['root_stress_amplitude_pa'] < values['root_mean_stress_pa']
    assert values['cycles_per_hour'] == pytest.approx(60 * rotors.merged({'kind': 'marine'})['operating']['rpm'])
    checked = _run('marine', fatigue_strength_pa=60e6, tensile_pa=600e6)[0]['solid_strength']['values']
    goodman = checked['root_stress_amplitude_pa'] / 60e6 + checked['root_mean_stress_pa'] / 600e6
    assert checked['fatigue_utilisation'] == pytest.approx(goodman)


def test_air_propeller_reserve_scales_with_the_allowable():
    base = _run('propeller')[0]['solid_strength']['values']
    double = _run('propeller', allowable_pa=2 * base['allowable_pa'])[0]['solid_strength']['values']
    assert double['stress_reserve_factor'] == pytest.approx(2 * base['stress_reserve_factor'])
    assert 'root_stress_amplitude_pa' not in base and math.isfinite(base['max_stress_pa'])
