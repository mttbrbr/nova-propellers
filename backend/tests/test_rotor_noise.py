"""Rotor noise: the BPM broadband self-noise against the predictions printed in NASA RP-1218, Formulation 1A against
Garrick–Watkins (compact loading in axial flight) and against Formulation 1 (thickness), and the rotor wrapper on a
drone propeller."""
import math

import numpy as np
import pytest

from nova.application import drone as drone_app
from nova.physics import broadband, drone, noise

# the wind-tunnel conditions of the report's comparisons: span 45.72 cm, observer at 1.22 m normal to the trailing edge
RP1218 = dict(span_m=0.4572, distance_m=1.22, speed_of_sound_m_s=340.46, viscosity_m2_s=1.4529e-5)

# total predictions read from RP-1218 figure 11(a): 30.48-cm chord, tripped boundary layer, α* = 0°, U = 71.3 m/s
FIGURE_11A = {200: 50.4, 250: 52.3, 315: 54.2, 400: 56.1, 500: 57.9, 630: 59.4, 800: 61.1, 1000: 62.8, 1250: 63.8, 1600: 63.5,
              2000: 62.3, 2500: 60.8, 3150: 59.1, 4000: 57.5, 5000: 55.7, 6300: 54.0, 8000: 52.0, 10000: 50.0, 12500: 47.6,
              16000: 45.1, 20000: 42.4}
# total predictions read from RP-1218 figure 60(a): 10.16-cm chord, untripped, α* = 3.3°, U = 71.3 m/s (laminar shedding)
FIGURE_60A = {2000: 62.3, 2500: 65.9, 3150: 69.7, 4000: 73.8, 5000: 81.7, 6300: 90.6, 8000: 90.6, 10000: 82.1, 12500: 73.8,
              16000: 69.6, 20000: 65.8}


def test_bpm_turbulent_trailing_edge_reproduces_the_report():
    f = np.array(list(FIGURE_11A), dtype=float)
    p, s, a = broadband.tbl_te(f, 0.3048, RP1218['span_m'], 71.3, 0.0, RP1218['distance_m'], 90.0, 90.0, True,
                               RP1218['speed_of_sound_m_s'], RP1218['viscosity_m2_s'])
    total = broadband.total([p, s, a])
    assert np.max(np.abs(total - np.array(list(FIGURE_11A.values())))) < 0.6  # read off the printed figure
    assert np.allclose(p, s)  # at zero angle both sides are alike


def test_bpm_laminar_shedding_reproduces_the_report():
    f = np.array(list(FIGURE_60A), dtype=float)
    kw = dict(speed_of_sound_m_s=RP1218['speed_of_sound_m_s'], viscosity_m2_s=RP1218['viscosity_m2_s'])
    laminar = broadband.lbl_vs(f, 0.1016, RP1218['span_m'], 71.3, 3.3, RP1218['distance_m'], 90.0, 90.0, **kw)
    turbulent = broadband.tbl_te(f, 0.1016, RP1218['span_m'], 71.3, 3.3, RP1218['distance_m'], 90.0, 90.0, False, **kw)
    total = broadband.total([laminar, *turbulent])
    assert np.max(np.abs(total - np.array(list(FIGURE_60A.values())))) < 0.7


def test_bpm_scaling_and_stall():
    f = broadband.BANDS_HZ
    f = f[f >= 200]  # below, parts of the spectrum sit at the −100 dB floor of the fits
    base = broadband.total(broadband.tbl_te(f, 0.1, 0.2, 50.0, 2.0, 2.0, 90.0, 90.0, True))
    wider = broadband.total(broadband.tbl_te(f, 0.1, 0.4, 50.0, 2.0, 2.0, 90.0, 90.0, True))
    farther = broadband.total(broadband.tbl_te(f, 0.1, 0.2, 50.0, 2.0, 4.0, 90.0, 90.0, True))
    assert np.allclose(wider - base, 10 * math.log10(2), atol=1e-9)
    assert np.allclose(base - farther, 20 * math.log10(2), atol=1e-9)
    p, s, a = broadband.tbl_te(f, 0.1, 0.2, 50.0, 18.0, 2.0, 90.0, 90.0, True)  # stalled: only the separated-flow part
    assert np.all(p <= -99) and np.all(s <= -99) and np.max(a) > 40


def _gw(T, Q, rpm, B, Re, observer_axial, observer_radial, M, m, c0=343.0):
    """Garrick & Watkins (NACA Report 1198, 1954): RMS pressure of the m-th harmonic of compact steady loading in axial
    flight at Mach M, observer coordinates in the frame moving with the propeller (axial positive forward)."""
    from scipy.special import jv
    omega = rpm * math.pi / 30
    beta2 = 1 - M * M
    S0 = math.sqrt(observer_axial**2 + beta2 * observer_radial**2)
    k = m * B * omega / c0
    return m * B * omega / (2 * math.sqrt(2) * math.pi * c0 * S0) * abs(T / beta2 * (M + observer_axial / S0) - Q * c0 / (omega * Re**2)) \
        * abs(jv(m * B, k * Re * observer_radial / S0))


@pytest.mark.parametrize('mach', [0.0, 0.15])
@pytest.mark.parametrize('theta', [45.0, 90.0, 135.0])
def test_f1a_loading_matches_garrick_watkins(mach, theta):
    T, Q, rpm, B, Re, c0, r = 10.0, 0.25, 6000.0, 2, 0.1, 343.0, 60.0
    axial, radial = r * math.cos(math.radians(theta)), r * math.sin(math.radians(theta))
    loads = {'points': np.array([[Re, 0.0, 0.0]]), 'force': np.array([[0.0, Q / (B * Re), -T / B]])}
    _, _, p = noise.f1a([radial, 0.0, axial], rpm, B, None, loads, (0.0, 0.0, mach * c0), 1.225, c0, steps=720, samples=1024)
    for row in noise.harmonics_of(p, B, rpm, 3):
        assert row['pressure_pa'] == pytest.approx(_gw(T, Q, rpm, B, Re, axial, radial, mach, row['harmonic'], c0), rel=2e-3)


def _blade(tc=0.12):
    nodes = np.linspace(0.03, 0.127, 21)
    chord = 0.025 * (1.2 - 0.6 * (nodes - 0.03) / 0.097)
    pitch = np.radians(30.0 - 18.0 * (nodes - 0.03) / 0.097)
    return noise.blade_surface(nodes, chord, pitch, tc, chordwise=16)


def _formulation_1_thickness(surface, observer, rpm, B, hub_velocity, rho=1.225, c0=343.0, steps=360, samples=96):
    """Formulation 1: 4π p_T = ∂/∂t ∫ [ρ₀ v_n / (r |1 − M_r|)] dS at a point fixed in the medium, the time derivative
    taken numerically. The observer moves with the hub, so at each of its reception times the integral is evaluated at
    its position, frozen, a little before and after; every blade is followed (no shift between blades in flight)."""
    centres, normals, areas = surface
    omega = rpm * math.pi / 30
    period = 2 * math.pi / omega
    vh, x0 = np.asarray(hub_velocity, dtype=float), np.asarray(observer, dtype=float)
    blades = [(noise._rotate(centres, 2 * math.pi * b / B, np.ones(1))[0], noise._rotate(normals, 2 * math.pi * b / B, np.ones(1))[0])
              for b in range(B)]
    pts = np.concatenate([c for c, _ in blades])
    nrm = np.concatenate([n for _, n in blades])
    dS = np.tile(areas, B)
    delta = period / samples / 4
    out = np.empty(samples)
    for m in range(samples):
        t_m = m * period / samples
        x = x0 + vh * t_m  # the observer's position at reception, held fixed
        tau = t_m - np.linalg.norm(x0) / c0 + np.linspace(-0.6, 0.6, steps) * period
        pos, vel, _ = noise._kinematics(pts, omega, tau, vh)
        n = noise._rotate(nrm, omega, tau)
        R = x[None, None, :] - (pos + vh[None, None, :] * tau[:, None, None])
        r = np.linalg.norm(R, axis=-1)
        Mr = np.einsum('ijk,ijk->ij', vel / c0, R / r[..., None])
        q = rho * np.einsum('ijk,ijk->ij', vel, n) / (r * np.abs(1 - Mr)) * dS[None, :] / (4 * math.pi)
        t = tau[:, None] + r / c0
        values = []
        for target in (t_m - delta, t_m + delta):
            k = np.argmax(t > target, axis=0)
            cols = np.arange(t.shape[1])
            w = (target - t[k - 1, cols]) / (t[k, cols] - t[k - 1, cols])
            values.append(np.sum(q[k - 1, cols] * (1 - w) + q[k, cols] * w))
        out[m] = (values[1] - values[0]) / (2 * delta)
    return out


@pytest.mark.parametrize('flight', [0.0, 30.0])
@pytest.mark.parametrize('theta', [60.0, 90.0])
def test_f1a_thickness_matches_formulation_1(flight, theta):
    surface, rpm, B, distance = _blade(), 9000.0, 2, 3.0
    observer = distance * np.array([math.sin(math.radians(theta)), 0.0, math.cos(math.radians(theta))])
    _, p1a, _ = noise.f1a(observer, rpm, B, surface, None, (0.0, 0.0, flight), steps=720, samples=96)
    p1 = _formulation_1_thickness(surface, observer, rpm, B, (0.0, 0.0, flight))
    for a, b in zip(noise.harmonics_of(p1a, B, rpm, 4), noise.harmonics_of(p1, B, rpm, 4)):
        assert a['pressure_pa'] == pytest.approx(b['pressure_pa'], rel=1e-2)


def test_thickness_noise_scales_with_thickness_and_is_symmetric_in_hover():
    rpm, B = 9000.0, 2
    level = lambda tc, th: noise.harmonics_of(noise.f1a(5.0 * np.array([math.sin(math.radians(th)), 0.0, math.cos(math.radians(th))]),  # noqa: E731
                                                       rpm, B, _blade(tc), None)[1], B, rpm, 1)[0]['spl_db']
    assert level(0.24, 80.0) - level(0.12, 80.0) == pytest.approx(20 * math.log10(2), abs=0.05)
    assert level(0.12, 60.0) == pytest.approx(level(0.12, 120.0), abs=0.05)
    assert level(0.12, 90.0) > level(0.12, 45.0) + 3  # thickness noise radiates mostly in the disk plane


@pytest.fixture(scope='module')
def propeller():
    config = drone_app.default()
    config['propeller']['source'] = 'parametric'
    spec, _ = drone_app.propeller_spec(config)
    return drone.Rotor(spec)


def test_rotor_noise_on_a_drone_propeller(propeller):
    point = propeller.for_thrust(5.0)
    field = propeller.field(point['rpm'])
    assert propeller.B * float(np.sum(field['normal'][:, 0] * field['dr'])) == pytest.approx(point['thrust_n'], rel=0.05)
    observer = 10.0 * np.array([math.sin(math.radians(110)), 0.0, math.cos(math.radians(110))])
    out = noise.rotor_noise(field, point['rpm'], observer)
    gutin = noise.gutin(point['thrust_n'], point['torque_nm'], point['rpm'], propeller.B, 0.8 * propeller.R, 10.0, 110.0, 1,
                        propeller.fluid.speed_of_sound_m_s)
    assert out['tones'][0]['loading_db'] == pytest.approx(gutin[0]['spl_db'], abs=1.5)  # Gutin lumps the load at 0.8 R
    assert out['tones'][0]['frequency_hz'] == pytest.approx(propeller.B * point['rpm'] / 60)
    assert len(out['broadband_db']) == len(broadband.BANDS_HZ) and out['broadband_sources_db']
    assert out['overall_dba'] >= max(out['tonal_dba'], out['broadband_dba'])
    # edgewise flow at the same thrust: the blade load varies once per revolution (higher on the advancing side), which
    # raises the higher harmonics everywhere and all of them ahead of the rotor (the vehicle moves toward −x)
    edge = propeller.for_thrust(5.0, 0.0, 8.0)
    ahead = 10.0 * np.array([-math.sin(math.radians(110)), 0.0, math.cos(math.radians(110))])
    hover_ahead = noise.rotor_noise(field, point['rpm'], ahead)
    out_edge = noise.rotor_noise(propeller.field(edge['rpm'], 0.0, 8.0), edge['rpm'], ahead, V_t=8.0)
    assert out_edge['tones'][0]['loading_db'] > hover_ahead['tones'][0]['loading_db'] + 3
    assert out_edge['tones'][4]['loading_db'] > hover_ahead['tones'][4]['loading_db'] + 15
