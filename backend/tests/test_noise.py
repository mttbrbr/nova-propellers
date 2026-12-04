"""Propeller tonal noise: Gutin's formula against the time-domain rotating force (Lowson), its limits, the A-weighting, and the
noise outputs of the drone performance and of the propeller-noise block."""
import math

import pytest

from nova.physics import noise

CASE = dict(thrust_n=10.0, torque_nm=0.25, rpm=6000.0, blades=2, effective_radius_m=0.1)


@pytest.mark.parametrize('theta', [30.0, 60.0, 90.0, 110.0, 150.0])
def test_gutin_matches_the_rotating_point_forces(theta):
    """In the far field Gutin's harmonics equal those of the rotating compact dipoles integrated at retarded time."""
    tones = noise.gutin(**CASE, distance_m=50.0, theta_deg=theta, harmonics=3)
    reference = noise.rotating_force_pressure(**CASE, distance_m=50.0, theta_deg=theta, harmonics=3)
    for a, b in zip(tones, reference):
        assert a['pressure_pa'] == pytest.approx(b['pressure_pa'], rel=2e-3, abs=1e-9)


def test_directivity_distance_and_sources():
    on_axis = noise.gutin(**CASE, distance_m=10.0, theta_deg=0.0)[0]['pressure_pa']
    assert on_axis == pytest.approx(0.0, abs=1e-15)  # no steady-loading tone on the axis
    levels = {th: noise.total_level(noise.gutin(**CASE, distance_m=10.0, theta_deg=th)) for th in range(5, 180, 5)}
    assert max(levels, key=levels.get) > 90  # thrust and torque terms add behind the disk plane
    near = noise.total_level(noise.gutin(**CASE, distance_m=10.0, theta_deg=100.0))
    far = noise.total_level(noise.gutin(**CASE, distance_m=20.0, theta_deg=100.0))
    assert near - far == pytest.approx(20 * math.log10(2), abs=1e-9)
    tones = noise.gutin(**CASE, distance_m=10.0, theta_deg=100.0)
    assert noise.total_level(tones, sources=4) - noise.total_level(tones) == pytest.approx(10 * math.log10(4), abs=1e-9)
    assert tones[0]['frequency_hz'] == pytest.approx(2 * 6000 / 60)


def test_a_weighting_values():
    """IEC 61672-1: 0 dB at 1 kHz, about −19.1 dB at 100 Hz and −2.5 dB at 10 kHz."""
    assert float(noise.a_weighting(1000.0)) == pytest.approx(0.0, abs=0.05)
    assert float(noise.a_weighting(100.0)) == pytest.approx(-19.1, abs=0.1)
    assert float(noise.a_weighting(10000.0)) == pytest.approx(-2.5, abs=0.1)


def test_drone_and_block_report_the_noise():
    from nova.blocks import drone as blocks
    from nova.blocks import engine, templates
    from nova.physics import rotors
    values = engine.execute(templates.template('drone_quad_performance'))['blocks']['performance']['outputs']['values']
    assert values['hover_noise_dba'] >= max(values['hover_tonal_dba'], values['hover_broadband_dba']) - 1e-9
    assert 0 < values['hover_noise_angle_deg'] < 180 and values['noise_distance_m'] == 10.0
    assert values['blade_passing_frequency_hz'] == pytest.approx(2 * values['hover_rpm'] / 60)
    near = blocks.propeller_noise({'config': {'distance_m': 5.0}}, {'spec': rotors.merged({'kind': 'propeller'})})
    far = blocks.propeller_noise({'config': {'distance_m': 10.0}}, {'spec': rotors.merged({'kind': 'propeller'})})
    assert len(near['table']['rows']) == 17 and 0 < near['values']['loudest_angle_deg'] < 180
    assert near['values']['max_overall_dba'] - far['values']['max_overall_dba'] == pytest.approx(20 * math.log10(2), abs=0.3)  # far field
