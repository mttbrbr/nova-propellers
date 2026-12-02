"""Propeller lifting surface: meanline, Biot–Savart segments, the narrow-blade limit (the lifting line), grid convergence,
the DTMB 4119 experiment and the Wageningen B-series."""
import math

import numpy as np
import pytest

from nova.physics import bseries, marine, rotors
from nova.physics import lifting_line as ll
from nova.physics import lifting_surface as ls
from tests.test_lifting_line import C_D, F_C, P_D, RHO, D, N, R, X, a08_section

THETA = np.degrees(np.arctan(P_D / (math.pi * X)))
EXPERIMENT = {0.7: (0.200, 0.0360, 0.632), 0.833: (0.146, 0.0280, 0.692), 0.9: (0.120, 0.0239, 0.725)}


def _surface(J, chord_scale=1.0, drag=0.0085, **grid):
    return ls.analyse(blades=3, tip_radius_m=R, hub_radius_m=0.2 * R, radius_m=X * R, chord_m=np.maximum(C_D * D * chord_scale, 1e-4),
                      pitch_angle_deg=THETA, camber_ratio=F_C, rho=RHO, advance_speed_m_s=J * N * D, rpm=60 * N,
                      drag=(lambda r, a, vc: np.full(np.shape(r), drag)) if drag else None, **grid)


def test_a08_meanline():
    """Abbott & von Doenhoff: maximum camber 0.0679 C_Li near mid-chord; thin-aerofoil zero-lift angle α_i − C_Li/2π."""
    x = np.linspace(0, 1, 20001)
    y = ls.meanline(x)
    assert y.max() == pytest.approx(0.0679, abs=1e-4) and 0.45 < x[np.argmax(y)] < 0.55
    theta = np.linspace(0, math.pi, 40001)[1:-1]
    xs = 0.5 * (1 - np.cos(theta))
    alpha0 = -np.trapezoid(ls.meanline_slope(xs) * (np.cos(theta) - 1), theta) / math.pi
    assert math.degrees(alpha0) == pytest.approx(1.54 - math.degrees(1 / (2 * math.pi)), abs=0.02)
    assert ls.camber_from_zero_lift(math.degrees(alpha0)) == pytest.approx(0.0679, rel=2e-3)


def test_straight_segment_matches_the_infinite_line():
    """A long segment seen from its middle induces Γ/(2πd), perpendicular to it and to the distance."""
    v = ls._segments_velocity(np.array([[0.0, 0.5, 0.0]]), np.array([[-1e4, 0.0, 0.0]]), np.array([[1e4, 0.0, 0.0]]), 1e-9)
    assert v[0] == pytest.approx([0.0, 0.0, 1 / (2 * math.pi * 0.5)], rel=1e-6, abs=1e-12)  # right-hand rule: x̂ × ŷ = ẑ


def test_narrow_blades_tend_to_the_lifting_line():
    J = 0.833
    for scale, tolerance in ((0.1, 0.03), (0.05, 0.03)):
        surface = _surface(J, scale, drag=0.0)['thrust_n']
        line = ll.analyse(blades=3, tip_radius_m=R, hub_radius_m=0.2 * R, radius_m=X * R, chord_m=np.maximum(C_D * D * scale, 1e-4),
                          pitch_angle_deg=THETA, section=lambda a, re, r: (a08_section(a, re, r)[0], np.zeros(np.shape(a))),
                          rho=RHO, viscosity=1e-3, advance_speed_m_s=J * N * D, rpm=60 * N)['thrust_n']
        assert surface == pytest.approx(line, rel=tolerance)
    assert _surface(J, 1.0, drag=0.0)['thrust_n'] < 0.8 * ll.analyse(
        blades=3, tip_radius_m=R, hub_radius_m=0.2 * R, radius_m=X * R, chord_m=np.maximum(C_D * D, 1e-4), pitch_angle_deg=THETA,
        section=lambda a, re, r: (a08_section(a, re, r)[0], np.zeros(np.shape(a))), rho=RHO, viscosity=1e-3,
        advance_speed_m_s=J * N * D, rpm=60 * N)['thrust_n']  # wide blades: the chordwise loading lowers the lift


def test_grid_convergence():
    kt = [_surface(0.833, drag=0.0, spanwise=m, chordwise=n)['thrust_n'] for m, n in ((12, 8), (16, 10), (20, 12))]
    assert abs(kt[2] - kt[1]) < abs(kt[1] - kt[0]) and abs(kt[2] - kt[1]) < 0.01 * kt[2]


@pytest.mark.parametrize('J', sorted(EXPERIMENT))
def test_dtmb4119_against_the_experiment(J):
    """Geometry and Jessup's (1989) open-water data as tabulated by Öztürk (METU 2022): thrust and torque within 10 %
    and efficiency within 0.02 between J 0.7 and 0.9 (the lifting line over-predicts both by 35–40 %)."""
    out = _surface(J)
    KT, KQ = out['thrust_n'] / (RHO * N**2 * D**4), out['torque_nm'] / (RHO * N**2 * D**5)
    kt, kq, eta = EXPERIMENT[J]
    assert out['converged']
    assert KT == pytest.approx(kt, rel=0.10) and KQ == pytest.approx(kq, rel=0.10)
    assert J * KT / (2 * math.pi * KQ) == pytest.approx(eta, abs=0.02)


MARINE = rotors.merged({'kind': 'marine'})


def test_b4_55_thrust_against_the_series():
    """On the default B4-55 (P/D 1) with the synthetic a = 0.8 polar the lifting surface follows the series' thrust within
    5 % at J 0.6, where the blade-element model is 20 % above."""
    point = {**MARINE, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}
    surface = rotors.analyze({**point, 'method': 'lifting_surface'})['marine']['KT']
    element = rotors.analyze(point)['marine']['KT']
    series = bseries.point(0.6, 1.0, 0.55, 4)['KT']
    assert surface == pytest.approx(series, rel=0.05)
    assert element > 1.15 * series


def test_self_propulsion_through_the_open_water_table():
    resistance = [{'speed_m_s': 4.0, 'resistance_n': 90e3}, {'speed_m_s': 6.0, 'resistance_n': 210e3}]
    out = marine.self_propulsion(MARINE, resistance, [4.0, 6.0], model='lifting_surface')
    series = marine.self_propulsion(MARINE, resistance, [4.0, 6.0], model='bseries')
    for a, b in zip(out['rows'], series['rows']):
        assert a['rpm'] == pytest.approx(b['rpm'], rel=0.03)
        assert a['minimum_local_cavitation_number'] > 0
    assert out['summary']['propeller_model'] == 'lifting_surface'
