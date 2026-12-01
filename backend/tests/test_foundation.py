"""Foundation flexibility at the tower base: closed-form checks of the pile and of the springs."""
import math

import numpy as np
import pytest

from nova.adapters import openfast_structure as st
from nova.blocks import structural
from nova.physics import foundation, modal

E = 2.1e11


def _table_tower(height, mass, ei, foundation_config=None):
    config = {'shape': 'table', 'height_m': height,
              'stations': [{'height_fraction': x, 'mass_per_length_kg_m': mass, 'fore_aft_stiffness_nm2': ei,
                            'side_side_stiffness_nm2': ei} for x in (0.0, 0.5, 1.0)]}
    if foundation_config is not None:
        config['foundation'] = foundation_config
    return st.tower_record(config)


def _lowest(beam, family):
    found = modal.pick(modal.solve(beam, component='tower'), {family: 1})
    return found[family][0]['natural_hz']


def test_long_pile_matches_hetenyi(monkeypatch):
    """Semi-infinite Euler–Bernoulli beam on a uniform Winkler soil (Hetényi 1946): head compliance
    [[2β/k, 2β²/k], [2β²/k, 4β³/k]] with β = (k / 4EI)^¼."""
    monkeypatch.setattr(foundation, 'TUBE_SHEAR_FACTOR', 1e4)  # no shear flexibility: Euler–Bernoulli limit
    d, t, k = 2.0, 0.05, 5e7
    pile = foundation.record({'model': 'pile', 'embedment_m': 80.0, 'diameter_m': d, 'wall_thickness_m': t,
                              'youngs_modulus_pa': E, 'soil_modulus_n_m2': k})
    K, _ = foundation.matrices(pile)
    beta = (k / (4 * E * math.pi / 64 * (d**4 - (d - 2 * t) ** 4))) ** 0.25
    assert beta * 80.0 > 6  # long pile
    expected = np.array([[2 * beta / k, 2 * beta**2 / k], [2 * beta**2 / k, 4 * beta**3 / k]])
    fore_aft = np.linalg.inv([[K[2, 2], -K[2, 4]], [-K[2, 4], K[4, 4]]])
    side = np.linalg.inv([[K[1, 1], K[1, 5]], [K[1, 5], K[5, 5]]])
    np.testing.assert_allclose(fore_aft, expected, rtol=1e-4)
    np.testing.assert_allclose(side, expected, rtol=1e-4)
    assert foundation.summary(pile)['coupling_n'] < 0


def test_tip_mass_on_springs_matches_series_flexibility():
    """Light tower with a heavy top mass: f = 1 / (2π √(m δ)), δ = L³/3EI + C_uu + 2L C_uθ + L² C_θθ."""
    L, EI, top = 80.0, 4e11, 3e5
    K_L, K_R, K_LR = 2e9, 1.5e11, -1.0e10
    tower = _table_tower(L, 1.0, EI, {'model': 'springs', 'lateral_stiffness_n_m': K_L, 'rocking_stiffness_nm_rad': K_R,
                                      'coupling_n': K_LR})
    beam = modal.tower_beam(tower, [(top, (0.0, 0.0, 0.0), np.zeros((3, 3)))])
    C = np.linalg.inv([[K_L, K_LR], [K_LR, K_R]])
    delta = L**3 / (3 * EI) + C[0, 0] + 2 * L * C[0, 1] + L**2 * C[1, 1]
    expected = 1 / (2 * math.pi * math.sqrt((top + 0.24 * L) * delta))  # Rayleigh share of the light tower
    for family in ('fa', 'ss'):
        assert _lowest(beam, family) == pytest.approx(expected, rel=2e-3)


def test_stiff_springs_recover_the_clamped_tower():
    clamped = _table_tower(90.0, 4000.0, 5e11)
    stiff = _table_tower(90.0, 4000.0, 5e11, {'model': 'springs', 'lateral_stiffness_n_m': 1e15, 'rocking_stiffness_nm_rad': 1e18})
    soft = _table_tower(90.0, 4000.0, 5e11, {'model': 'springs', 'lateral_stiffness_n_m': 5e8, 'rocking_stiffness_nm_rad': 5e10})
    f = [_lowest(modal.tower_beam(t), 'fa') for t in (clamped, stiff, soft)]
    assert f[1] == pytest.approx(f[0], rel=1e-4)
    assert f[2] < 0.9 * f[0]


def test_softer_soil_lowers_the_frequency():
    def frequency(gradient):
        tower = _table_tower(100.0, 6000.0, 1e12, {'model': 'pile', 'embedment_m': 40.0, 'diameter_m': 8.0,
                                                    'wall_thickness_m': 0.08, 'soil_gradient_n_m3': gradient})
        return _lowest(modal.tower_beam(tower, [(5e5, (0.0, 0.0, 0.0), np.zeros((3, 3)))]), 'fa')
    clamped = _lowest(modal.tower_beam(_table_tower(100.0, 6000.0, 1e12), [(5e5, (0.0, 0.0, 0.0), np.zeros((3, 3)))]), 'fa')
    dense, loose = frequency(2e7), frequency(2e6)
    assert loose < dense < clamped


@pytest.mark.parametrize('config, message', [
    ({'model': 'springs', 'lateral_stiffness_n_m': 1e9, 'rocking_stiffness_nm_rad': 1e11, 'coupling_n': -1e10}, 'positive definite'),
    ({'model': 'springs', 'lateral_stiffness_n_m': 1e9}, 'rocking_stiffness_nm_rad is required'),
    ({'model': 'pile', 'embedment_m': 30, 'diameter_m': 6, 'wall_thickness_m': 3, 'soil_gradient_n_m3': 1e7}, 'half the diameter'),
    ({'model': 'pile', 'embedment_m': 30, 'diameter_m': 6, 'wall_thickness_m': 0.06}, 'soil modulus'),
    ({'model': 'raft'}, 'foundation.model'),
    ({'model': 'springs', 'lateral_stiffness_n_m': 1e9, 'rocking_stiffness_nm_rad': 1e11, 'colour': 1}, 'unsupported'),
])
def test_invalid_foundations_are_named(config, message):
    with pytest.raises(st.StructureError, match=message):
        _table_tower(90.0, 4000.0, 5e11, config)


def test_clamped_model_keeps_the_record_unchanged():
    assert 'foundation' not in _table_tower(90.0, 4000.0, 5e11, {'model': 'clamped'})


def test_tower_modes_block_reports_the_foundation():
    tower = _table_tower(90.0, 4000.0, 5e11, {'model': 'pile', 'embedment_m': 30.0, 'diameter_m': 6.0,
                                               'wall_thickness_m': 0.06, 'soil_gradient_n_m3': 5e6})
    out = structural.tower_modes({'config': {'modes': 1}}, {'tower': tower})
    assert any('embedded pile 30 m' in note for note in out['notes'])
    assert out['modal']['modes'][0]['shape'][0] > 0.01  # the base moves


def test_structure_workspace_keeps_a_clamped_tower_and_a_rigid_drivetrain():
    from nova.application import structure
    assert structure._filled({'height_m': 90.0, 'foundation': None})
    assert structure._filled({'mass_kg': 1.0, 'drivetrain_stiffness_nm_rad': None, 'generator_inertia_kg_m2': None})
    assert not structure._filled({'height_m': None, 'foundation': None})
