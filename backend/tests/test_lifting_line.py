"""Propeller lifting line: induction factors, optimum circulation and analysis, verified against Biot–Savart, the
actuator disk, the Betz condition, the blade-element model and the DTMB 4119 experiment."""
import math

import numpy as np
import pytest

from nova.physics import lifting_line as ll
from nova.physics import marine, rotors

# DTMB 4119 (3 blades, hub 0.2 D, NACA 66 thickness, a = 0.8 meanline), geometry and open-water data of Jessup (1989)
# as tabulated by S. Öztürk, Design and performance analysis of a counter rotating propeller, MSc thesis, METU 2022,
# Tables 2.2–2.4; the OpenProp result at the design point is from the same Table 2.4.
X = np.array([0.2, 0.3, 0.4, 0.5, 0.6, 0.7, 0.8, 0.9, 0.95, 1.0])
C_D = np.array([0.320, 0.3625, 0.4048, 0.4392, 0.4610, 0.4622, 0.4347, 0.3613, 0.2775, 0.0])
P_D = np.array([1.105, 1.102, 1.098, 1.093, 1.088, 1.084, 1.081, 1.079, 1.077, 1.075])
F_C = np.array([0.01429, 0.02318, 0.02303, 0.02182, 0.02072, 0.02003, 0.01967, 0.01817, 0.01631, 0.01175])
EXPERIMENT = {0.7: (0.200, 0.0360, 0.632), 0.833: (0.146, 0.0280, 0.692), 0.9: (0.120, 0.0239, 0.725)}
D, N, RHO = 0.3048, 10.0, 1000.0
R = D / 2
SECTION_DRAG = 0.0085  # assumed model-scale section drag (not part of the published data)


def a08_section(alpha_deg, reynolds, r):
    """a = 0.8 meanline in thin-aerofoil theory (Abbott & von Doenhoff 1959): ideal lift C_Li = (f/c)/0.0679 at the ideal
    angle 1.54° C_Li, lift slope 2π."""
    camber = np.interp(np.asarray(r) / R, X, F_C)
    ideal = camber / 0.0679
    cl = ideal + 2 * math.pi * np.radians(np.asarray(alpha_deg) - 1.54 * ideal)
    return cl, np.full_like(cl, SECTION_DRAG)


def biot_savart(rc, rv, tan_bw, blades, turns=150, per_turn=200):
    """Axial and tangential velocity at (0, rc, 0) of `blades` unit helices of radius rv starting on the lifting line."""
    theta = np.linspace(0, 2 * math.pi * turns, turns * per_turn + 1)
    point, total = np.array([0.0, rc, 0.0]), np.zeros(3)
    for k in range(blades):
        angle = theta + 2 * math.pi * k / blades
        path = np.stack([rv * tan_bw * theta, rv * np.cos(angle), rv * np.sin(angle)], 1)
        dl, mid = np.diff(path, axis=0), 0.5 * (path[1:] + path[:-1])
        d = point - mid
        total += np.sum(np.cross(dl, d) / (4 * math.pi * np.linalg.norm(d, axis=1)[:, None] ** 3), axis=0)
    return total[0], total[2]


@pytest.mark.parametrize('rc, rv, tan_bw', [(0.5, 0.8, 0.3), (0.9, 0.6, 0.4), (0.7, 0.75, 0.35)])
def test_wrench_matches_biot_savart(rc, rv, tan_bw):
    """Wrench's formulae are asymptotic: within a few tenths of a per cent, closest to the vortex."""
    ua, ut = ll.wrench(rc, rv, tan_bw, 3)
    ba, bt = biot_savart(rc, rv, tan_bw, 3)
    assert float(ua) == pytest.approx(ba, rel=4e-3, abs=1e-4)
    assert float(ut) == pytest.approx(bt, rel=4e-3, abs=1e-4)


def _optimum(CT, blades=3, J=0.8, hub=0.2, **kw):
    V = 1.0
    return ll.optimum(blades=blades, tip_radius_m=1.0, hub_radius_m=hub, rho=1000.0, advance_speed_m_s=V, rpm=60 * V / (2 * J),
                      thrust_n=CT * 0.5 * 1000.0 * math.pi * V**2, panels=30, **kw)


def _efficiency(o):
    return o['thrust_n'] * 1.0 / (o['torque_nm'] * o['omega_rad_s'])


def test_light_loading_optimum_satisfies_betz_and_approaches_the_actuator_disk():
    o = _optimum(0.01, hub_image=False)
    r = o['radius_m']
    ratio = (1.0 / (o['omega_rad_s'] * r)) / np.tan(o['beta_i_rad'])  # tan β / tan β_i
    assert np.ptp(ratio[2:-2]) < 2e-3 * ratio.mean()
    assert _efficiency(o) == pytest.approx(2 / (1 + math.sqrt(1.01)), abs=2e-3)


def test_efficiency_stays_below_the_actuator_disk_and_grows_with_blades():
    for CT in (0.2, 0.5):
        etas = [_efficiency(_optimum(CT, blades=Z, hub=0.05)) for Z in (3, 7, 30)]
        assert etas[0] < etas[1] < etas[2] < 2 / (1 + math.sqrt(1 + CT))


def test_dtmb4119_design_point():
    """Optimum circulation for the measured thrust at J = 0.833 with the 4119 chord: torque and efficiency against the
    experiment (K_Q 0.0280, η 0.692) and OpenProp (K_Q 0.0275, η 0.7041)."""
    J = 0.833
    V = J * N * D
    o = ll.optimum(blades=3, tip_radius_m=R, hub_radius_m=0.2 * R, rho=RHO, advance_speed_m_s=V, rpm=60 * N,
                   thrust_n=0.146 * RHO * N**2 * D**4, panels=20, chord=lambda r: np.interp(r / R, X, C_D * D),
                   drag_coefficient=SECTION_DRAG)
    assert o['converged']
    KQ = o['torque_nm'] / (RHO * N**2 * D**5)
    eta = J * 0.146 / (2 * math.pi * KQ)
    assert KQ == pytest.approx(0.0280, rel=0.03)
    assert eta == pytest.approx(0.692, rel=0.03)
    assert eta == pytest.approx(0.7041, rel=0.015)


def _analyse_4119(J):
    theta = np.degrees(np.arctan(P_D / (math.pi * X)))
    out = ll.analyse(blades=3, tip_radius_m=R, hub_radius_m=0.2 * R, radius_m=X * R, chord_m=np.maximum(C_D * D, 1e-4),
                     pitch_angle_deg=theta, section=a08_section, rho=RHO, viscosity=1e-3, advance_speed_m_s=J * N * D, rpm=60 * N)
    KT, KQ = out['thrust_n'] / (RHO * N**2 * D**4), out['torque_nm'] / (RHO * N**2 * D**5)
    return out, KT, KQ, J * KT / (2 * math.pi * KQ)


@pytest.mark.parametrize('J', sorted(EXPERIMENT))
def test_dtmb4119_analysis_efficiency_and_the_known_lift_bias(J):
    """With the geometric camber taken as 2-D camber (no lifting-surface correction) the lifting line over-predicts K_T
    and K_Q alike; the efficiency stays close to the experiment."""
    out, KT, KQ, eta = _analyse_4119(J)
    kt, kq, eta_exp = EXPERIMENT[J]
    assert out['converged']
    assert eta == pytest.approx(eta_exp, abs=0.02)
    assert 1.2 < KT / kt < 1.5 and 1.2 < KQ / kq < 1.5


MARINE = rotors.merged({'kind': 'marine'})


@pytest.mark.parametrize('rpm, V', [(100.0, 3.2), (120.0, 4.8), (100.0, 4.8)])
def test_attached_operation_agrees_with_the_blade_element_model(rpm, V):
    point = {**MARINE, 'operating': {'rpm': rpm, 'velocity_m_s': V}}
    bemt = rotors.analyze(point)
    lifting = rotors.analyze({**point, 'method': 'lifting_line'})
    assert lifting['converged'] and lifting['method'] == 'lifting_line'
    assert lifting['performance']['thrust_n'] == pytest.approx(bemt['performance']['thrust_n'], rel=0.03)
    assert lifting['marine']['open_water_efficiency'] == pytest.approx(bemt['marine']['open_water_efficiency'], abs=0.02)


def test_designed_blade_delivers_the_design_thrust():
    from nova.blocks import marine as blocks
    spec = {**MARINE, 'operating': {'rpm': 120.0, 'velocity_m_s': 4.8}}
    out = blocks.lifting_line_design({'config': {'thrust_n': 247e3}}, {'spec': spec})
    values = out['values']
    assert values['converged'] and values['open_water_efficiency'] < values['ideal_efficiency'] < values['actuator_disk_efficiency']
    check = rotors.analyze({**out['spec'], 'method': 'lifting_line'})
    assert check['performance']['thrust_n'] == pytest.approx(247e3, rel=0.01)
    assert check['performance']['torque_nm'] == pytest.approx(values['torque_nm'], rel=0.02)
    rows = out['table']['rows']
    assert rows[0]['r_over_R'] > 0.2 and rows[-1]['r_over_R'] < 1.0
    assert len(out['spec']['geometry']['pitch_distribution']) == len(rows)


def test_methods_are_checked():
    with pytest.raises(ValueError, match='wind turbines use the BEMT'):
        rotors.analyze({'kind': 'hawt', 'method': 'lifting_line'})
    with pytest.raises(ValueError, match='resolved inflow'):
        rotors.analyze({**MARINE, 'method': 'lifting_line', 'inflow': {'resolved': True}})
    with pytest.raises(ValueError, match='Propellers use one of'):
        rotors.analyze({**MARINE, 'method': 'panel'})
    with pytest.raises(ValueError, match='pitch distribution'):
        rotors.build({**MARINE, 'geometry': {**MARINE['geometry'], 'pitch_distribution': [{'r_over_R': 0.5, 'pitch_ratio': 1.0}]}})


def test_self_propulsion_with_the_lifting_line():
    resistance = [{'speed_m_s': 4.0, 'resistance_n': 90e3}, {'speed_m_s': 6.0, 'resistance_n': 210e3}]
    out = marine.self_propulsion(MARINE, resistance, [5.0, 6.0], model='lifting_line')
    bemt = marine.self_propulsion(MARINE, resistance, [5.0, 6.0], model='bemt')
    assert out['summary']['propeller_model'] == 'lifting_line'
    for a, b in zip(out['rows'], bemt['rows']):
        assert a['thrust_n'] == pytest.approx(b['thrust_n'])
        assert a['rpm'] == pytest.approx(b['rpm'], rel=0.03)


def test_lifting_line_template_runs():
    from nova.blocks import engine, templates
    out = engine.execute(templates.template('marine_lifting_line_design'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
