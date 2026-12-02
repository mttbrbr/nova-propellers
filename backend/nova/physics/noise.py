"""Tonal noise of a propeller from its steady loading.

Gutin's formula (L. Gutin, On the sound field of a rotating propeller, 1936; NACA TM 1195, 1948) gives the root-mean-square
pressure of the m-th harmonic of the blade-passing frequency in the far field of a propeller of B blades turning at Ω,
whose thrust T and torque Q act at an effective radius R_e, at distance r and angle θ from the forward axis:

    p_m = m B Ω / (2√2 π c₀ r) · | T cos θ − Q c₀ / (Ω R_e²) | · J_mB(m B Ω R_e sin θ / c₀),

at the frequency f_m = m B Ω / 2π. It is the far field of the blade forces as compact dipoles in uniform circular motion
(no forward speed, no thickness noise — small at the tip Mach numbers of drones and small propellers — and no broadband
noise). `rotating_force_pressure` integrates the same source in the time domain (Lowson's far-field formula for a moving
point force, M. V. Lowson, The sound field for singularities in motion, Proc. R. Soc. A 286, 1965) and serves as an
independent check. Sound pressure levels are referred to 20 µPa; the A-weighting is that of IEC 61672-1.
"""
import math

import numpy as np
from scipy.special import jv

P_REF = 20e-6


def gutin(thrust_n, torque_nm, rpm, blades, effective_radius_m, distance_m, theta_deg, harmonics=5, speed_of_sound_m_s=343.0):
    """RMS pressure (Pa), frequency (Hz) and level (dB) of the first harmonics of the blade-passing frequency."""
    omega = 2 * math.pi * float(rpm) / 60
    B, c0, Re, r = int(blades), float(speed_of_sound_m_s), float(effective_radius_m), float(distance_m)
    if omega <= 0 or r <= 0 or Re <= 0:
        raise ValueError('Noise needs a positive rotor speed, distance and effective radius')
    theta = math.radians(theta_deg)
    rows = []
    for m in range(1, int(harmonics) + 1):
        k = m * B * omega / c0
        p = m * B * omega / (2 * math.sqrt(2) * math.pi * c0 * r) * abs(thrust_n * math.cos(theta) - torque_nm * c0 / (omega * Re**2)) \
            * abs(jv(m * B, k * Re * math.sin(theta)))
        rows.append({'harmonic': m, 'frequency_hz': m * B * omega / (2 * math.pi), 'pressure_pa': float(p),
                     'spl_db': float(20 * math.log10(max(p, 1e-30) / P_REF))})
    return rows


def a_weighting(frequency_hz):
    """A-weighting correction in dB (IEC 61672-1)."""
    f2 = np.asarray(frequency_hz, float) ** 2
    ra = 12194.0**2 * f2**2 / ((f2 + 20.6**2) * np.sqrt((f2 + 107.7**2) * (f2 + 737.9**2)) * (f2 + 12194.0**2))
    return 20 * np.log10(ra) + 2.0


def total_level(rows, weighted=False, sources=1):
    """Overall level of the harmonics (incoherent sum, `sources` identical uncorrelated rotors)."""
    energy = sum(10 ** ((r['spl_db'] + (float(a_weighting(r['frequency_hz'])) if weighted else 0.0)) / 10) for r in rows)
    return float(10 * math.log10(max(energy * sources, 1e-30)))


def rotating_force_pressure(thrust_n, torque_nm, rpm, blades, effective_radius_m, distance_m, theta_deg, harmonics=5,
                            speed_of_sound_m_s=343.0, samples=4096):
    """The same source in the time domain: B point forces (thrust T/B along the axis, drag Q/(B R_e) along the motion)
    turning at R_e, their far-field pressure by Lowson's formula at retarded time, and the RMS amplitude of the harmonics
    of the blade-passing frequency."""
    omega = 2 * math.pi * float(rpm) / 60
    B, c0, Re = int(blades), float(speed_of_sound_m_s), float(effective_radius_m)
    theta = math.radians(theta_deg)
    observer = float(distance_m) * np.array([math.cos(theta), math.sin(theta), 0.0])  # x forward along the axis
    period = 2 * math.pi / omega
    tau = np.linspace(0.0, 2 * period, 2 * samples, endpoint=False)
    times, pressure = [], []
    for b in range(B):
        psi = omega * tau + 2 * math.pi * b / B
        y = np.stack([np.zeros_like(psi), Re * np.cos(psi), Re * np.sin(psi)], axis=1)
        tangent = np.stack([np.zeros_like(psi), -np.sin(psi), np.cos(psi)], axis=1)
        # force on the fluid: the reaction of the blade's thrust (backwards) and of its drag (along the motion)
        force = -thrust_n / B * np.array([1.0, 0.0, 0.0]) + torque_nm / (B * Re) * tangent
        dforce = torque_nm / (B * Re) * omega * np.stack([np.zeros_like(psi), -np.cos(psi), -np.sin(psi)], axis=1)
        mach = omega * Re / c0 * tangent
        dmach = omega**2 * Re / c0 * np.stack([np.zeros_like(psi), -np.cos(psi), -np.sin(psi)], axis=1)
        d = observer - y
        dist = np.linalg.norm(d, axis=1)
        unit = d / dist[:, None]
        mr = np.einsum('ij,ij->i', mach, unit)
        dmr = np.einsum('ij,ij->i', dmach, unit)
        p = np.einsum('ij,ij->i', unit, dforce + force * (dmr / (1 - mr))[:, None]) / (4 * math.pi * c0 * dist * (1 - mr) ** 2)
        times.append(tau + dist / c0)
        pressure.append(p)
    # sum the blades on a common observer-time grid covering one revolution
    start = max(t[0] for t in times)
    grid = start + np.linspace(0.0, period, samples, endpoint=False)
    total = sum(np.interp(grid, t, p) for t, p in zip(times, pressure))
    spectrum = np.fft.rfft(total) / samples
    return [{'harmonic': m, 'pressure_pa': float(math.sqrt(2) * abs(spectrum[m * B]))} for m in range(1, int(harmonics) + 1)]
