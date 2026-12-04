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


# ------------------------------------------------------------------ Formulation 1A of Farassat (thickness and loading)
#
# F. Farassat, Derivation of Formulations 1 and 1A of Farassat, NASA TM-2007-214853, 2007, eqs. (67)–(68): the
# Ffowcs Williams–Hawkings equation with surface sources, in the frame fixed to the medium, for a rigid blade surface
# (thickness noise) and the blade forces on the fluid (loading noise, compact along the chord: the sectional force per
# metre of span acts on the pitch axis). With r the source–observer distance at emission, r̂ its direction, M the
# source Mach vector, M_r = M·r̂ and the dots derivatives in source time,
#
#   4π p_T = ∫ [ρ₀ v̇_n / (r(1−M_r)²) + ρ₀ v_n Ṁ_r / (r(1−M_r)³)] dS + ∫ [ρ₀ c v_n (M_r − M²) / (r²(1−M_r)³)] dS,
#   4π p_L = (1/c) ∫ [l̇_r / (r(1−M_r)²) + l_r Ṁ_r / (r(1−M_r)³)] dS
#            + ∫ [(l_r − l_M) / (r²(1−M_r)²) + l_r (M_r − M²) / (r²(1−M_r)³)] dS,
#
# all at the retarded time, with v̇_n = a·n + v·ṅ. The rotor turns about +z at Ω and translates with the vehicle at
# V_h; the observer moves with the vehicle. Each blade element is followed through one revolution in source time and
# its pressure interpolated onto the observer-time grid (source-time-dominant algorithm); the blades are the first
# blade's signal shifted by T/B. The harmonics of the shaft frequency come from the Fourier series over one period.

def naca_half_thickness(x, thickness_ratio):
    """Half thickness over the chord of the NACA four-digit thickness form (closed trailing edge) at x = s/c."""
    x = np.asarray(x, dtype=float)
    return 5 * thickness_ratio * (0.2969 * np.sqrt(x) - 0.1260 * x - 0.3516 * x**2 + 0.2843 * x**3 - 0.1036 * x**4)


def blade_surface(radius_nodes_m, chord_m, pitch_rad, thickness_ratio, chordwise=16, pitch_axis=0.25):
    """Panels of the blade at azimuth zero (span along +x, motion along +y, thrust along +z): centres, outward unit
    normals and areas. Chord, pitch and thickness are given at the radius nodes; the section is the NACA four-digit
    thickness form about a straight chord (camber does not change the thickness noise to first order)."""
    rn = np.asarray(radius_nodes_m, dtype=float)
    c, th, tc = (np.broadcast_to(np.asarray(v, dtype=float), rn.shape) for v in (chord_m, pitch_rad, thickness_ratio))
    x = 0.5 * (1 - np.cos(np.linspace(0.0, math.pi, chordwise + 1)))  # cosine spacing, dense at both edges
    xb = np.stack([np.zeros_like(th), -np.cos(th), -np.sin(th)], axis=1)  # leading → trailing edge
    zb = np.stack([np.zeros_like(th), -np.sin(th), np.cos(th)], axis=1)   # toward the suction side
    base = np.stack([rn, np.zeros_like(rn), np.zeros_like(rn)], axis=1)
    centres, normals, areas = [], [], []
    for side in (1.0, -1.0):
        yt = naca_half_thickness(x[None, :], tc[:, None]) * c[:, None]
        pts = base[:, None, :] + ((x[None, :] - pitch_axis) * c[:, None])[..., None] * xb[:, None, :] + (side * yt)[..., None] * zb[:, None, :]
        p00, p10, p11, p01 = pts[:-1, :-1], pts[1:, :-1], pts[1:, 1:], pts[:-1, 1:]
        area_vec = 0.5 * np.cross(p11 - p00, p01 - p10)
        mid_z = 0.5 * (zb[:-1] + zb[1:])[:, None, :]
        flip = np.sign(np.einsum('ijk,ijk->ij', area_vec, np.broadcast_to(mid_z, area_vec.shape)))
        area_vec = area_vec * (side * np.where(flip == 0, 1.0, flip))[..., None]
        a = np.linalg.norm(area_vec, axis=-1)
        keep = a > 0
        centres.append(((p00 + p10 + p11 + p01) / 4)[keep])
        normals.append((area_vec[keep] / a[keep][:, None]))
        areas.append(a[keep])
    return np.concatenate(centres), np.concatenate(normals), np.concatenate(areas)


def _kinematics(points, omega, tau, hub_velocity):
    """Positions relative to the hub, velocities and accelerations (frame of the medium) of body points turning about +z."""
    ang = omega * tau[:, None]
    cos, sin = np.cos(ang), np.sin(ang)
    x0, y0, z0 = points[None, :, 0], points[None, :, 1], points[None, :, 2]
    rx, ry = cos * x0 - sin * y0, sin * x0 + cos * y0
    rz = np.broadcast_to(z0, rx.shape)
    pos = np.stack([rx, ry, rz], axis=-1)
    vel = np.stack([-omega * ry, omega * rx, np.zeros_like(rx)], axis=-1) + hub_velocity[None, None, :]
    acc = np.stack([-omega**2 * rx, -omega**2 * ry, np.zeros_like(rx)], axis=-1)
    return pos, vel, acc


def _rotate(vectors, omega, tau):
    ang = omega * tau[:, None]
    cos, sin = np.cos(ang), np.sin(ang)
    vx, vy, vz = vectors[..., 0], vectors[..., 1], vectors[..., 2]
    if vectors.ndim == 2:
        vx, vy, vz = vx[None, :], vy[None, :], vz[None, :]
    return np.stack([cos * vx - sin * vy, sin * vx + cos * vy, np.broadcast_to(vz, (cos * vx).shape)], axis=-1)


def _retarded(observer, hub_velocity, pos, c0):
    """Vector and distance from the source at emission to the observer at reception, the observer moving with the hub:
    |D + V_h s| = c s with D the hub-frame separation at emission and s the propagation time."""
    D = observer[None, None, :] - pos
    V2 = float(hub_velocity @ hub_velocity)
    DV = np.einsum('ijk,k->ij', D, hub_velocity)
    DD = np.einsum('ijk,ijk->ij', D, D)
    s = (DV + np.sqrt(DV**2 + (c0**2 - V2) * DD)) / (c0**2 - V2)
    rvec = D + hub_velocity[None, None, :] * s[..., None]
    return rvec, c0 * s


def _to_observer_time(tau, delay, signal, period, samples):
    """Interpolate each source's periodic signal onto a common observer-time grid of one period and sum them."""
    grid = np.linspace(0.0, period, samples, endpoint=False)
    t = tau[:, None] + delay
    out = np.zeros(samples)
    for j in range(signal.shape[1]):
        out += np.interp(grid, t[:, j], signal[:, j], period=period)
    return out


def f1a(observer_m, rpm, blades, surface=None, loads=None, hub_velocity_m_s=(0.0, 0.0, 0.0), density_kg_m3=1.225,
        speed_of_sound_m_s=343.0, steps=360, samples=512):
    """Thickness and loading pressure (Pa) over one revolution at an observer in the rotor frame (m).

    ``surface``: (centres, normals, areas) of the first blade at azimuth zero (``blade_surface``).
    ``loads``: dict with ``points`` (n, 3) the force positions of the first blade at azimuth zero, and ``force`` the
    force on the fluid (N, the sectional force times the element width) in the blade frame, either (n, 3) constant or
    (n, azimuths, 3) on the azimuth grid ``psi`` (rad) for loads that vary around the revolution.
    Returns the observer-time grid and the thickness and loading pressures (both blades summed)."""
    omega = float(rpm) * math.pi / 30
    if omega <= 0:
        raise ValueError('Noise needs a positive rotor speed')
    B, c0, rho = int(blades), float(speed_of_sound_m_s), float(density_kg_m3)
    samples = int(math.ceil(samples / B) * B)  # the blades are whole-sample shifts of the first
    period = 2 * math.pi / omega
    tau = np.arange(steps) * period / steps
    obs = np.asarray(observer_m, dtype=float)
    vh = np.asarray(hub_velocity_m_s, dtype=float)
    p_thick = np.zeros(samples)
    p_load = np.zeros(samples)
    shift = lambda p: sum(np.roll(p, -b * samples // B) for b in range(B))  # noqa: E731

    if surface is not None:
        centres, normals, areas = surface
        pos, vel, acc = _kinematics(centres, omega, tau, vh)
        n = _rotate(normals, omega, tau)
        ndot = np.stack([-omega * n[..., 1], omega * n[..., 0], np.zeros(n.shape[:-1])], axis=-1)
        rvec, r = _retarded(obs, vh, pos, c0)
        rhat = rvec / r[..., None]
        M = vel / c0
        Mr = np.einsum('ijk,ijk->ij', M, rhat)
        Mdot_r = np.einsum('ijk,ijk->ij', acc / c0, rhat)
        M2 = np.einsum('ijk,ijk->ij', M, M)
        vn = np.einsum('ijk,ijk->ij', vel, n)
        vn_dot = np.einsum('ijk,ijk->ij', acc, n) + np.einsum('ijk,ijk->ij', vel, ndot)
        k = 1 - Mr
        integrand = (rho * vn_dot / (r * k**2) + rho * vn * Mdot_r / (r * k**3) + rho * c0 * vn * (Mr - M2) / (r**2 * k**3)) * areas[None, :]
        p_thick = shift(_to_observer_time(tau, r / c0, integrand / (4 * math.pi), period, samples))

    if loads is not None:
        points = np.asarray(loads['points'], dtype=float)
        pos, vel, acc = _kinematics(points, omega, tau, vh)
        force = np.asarray(loads['force'], dtype=float)
        if force.ndim == 2:
            body = np.broadcast_to(force[None, :, :], (steps, *force.shape))
            body_rate = np.zeros_like(body)
        else:  # loads on an azimuth grid: periodic interpolation to the emission azimuths and their rate of change
            grid = np.asarray(loads['psi'], dtype=float)
            psi = (omega * tau) % (2 * math.pi)
            body = np.stack([np.stack([np.interp(psi, grid, force[j, :, d], period=2 * math.pi) for d in range(3)], axis=-1)
                             for j in range(force.shape[0])], axis=1)
            dpsi = 2 * math.pi / steps
            body_rate = omega * (np.roll(body, -1, axis=0) - np.roll(body, 1, axis=0)) / (2 * dpsi)
        lvec = _rotate(body, omega, tau)
        spin = np.stack([-lvec[..., 1], lvec[..., 0], np.zeros(lvec.shape[:-1])], axis=-1) * omega
        ldot = _rotate(body_rate, omega, tau) + spin
        rvec, r = _retarded(obs, vh, pos, c0)
        rhat = rvec / r[..., None]
        M = vel / c0
        Mr = np.einsum('ijk,ijk->ij', M, rhat)
        Mdot_r = np.einsum('ijk,ijk->ij', acc / c0, rhat)
        M2 = np.einsum('ijk,ijk->ij', M, M)
        lr = np.einsum('ijk,ijk->ij', lvec, rhat)
        ldot_r = np.einsum('ijk,ijk->ij', ldot, rhat)
        lM = np.einsum('ijk,ijk->ij', lvec, M)
        k = 1 - Mr
        integrand = (ldot_r / (c0 * r * k**2) + lr * Mdot_r / (c0 * r * k**3) + (lr - lM) / (r**2 * k**2)
                     + lr * (Mr - M2) / (r**2 * k**3))
        p_load = shift(_to_observer_time(tau, r / c0, integrand / (4 * math.pi), period, samples))
    return np.linspace(0.0, period, samples, endpoint=False), p_thick, p_load


def harmonics_of(pressure, blades, rpm, count=10):
    """RMS pressure, frequency and level of the first harmonics of the blade-passing frequency of a periodic signal
    sampled over one revolution."""
    spectrum = np.fft.rfft(np.asarray(pressure, dtype=float)) / len(pressure)
    B = int(blades)
    rows = []
    for m in range(1, int(count) + 1):
        if m * B >= len(spectrum):
            break
        p = math.sqrt(2) * abs(spectrum[m * B])
        rows.append({'harmonic': m, 'frequency_hz': m * B * rpm / 60, 'pressure_pa': float(p),
                     'spl_db': float(20 * math.log10(max(p, 1e-30) / P_REF))})
    return rows


# ------------------------------------------------------------------ a rotor at an observer: tones and broadband

def rotor_noise(field, rpm, observer_m, V_n=0.0, V_t=0.0, harmonics=10, tripped=False, te_thickness_ratio=0.0,
                te_angle_deg=14.0, tip_rounded=False, chordwise=16, steps=360, broadband_azimuths=16):
    """Noise of one rotor at an observer (m, rotor frame: thrust along +z, the rotor turning about +z, the edgewise flow
    from +x): the harmonics of the blade-passing frequency from thickness and loading (Formulation 1A, the sectional
    loads of the blade-element model on the azimuth grid), and the one-third-octave broadband self-noise (BPM).

    ``field`` is the blade-element description of ``drone.Rotor.field`` at the same operating point."""
    from . import broadband
    B, c0, rho = int(field['blades']), float(field['speed_of_sound']), float(field['density'])
    r, dr, chord, pitch, tc = (np.asarray(field[k], dtype=float) for k in ('r', 'dr', 'chord', 'pitch', 'thickness_ratio'))
    nodes = np.asarray(field['nodes'], dtype=float)
    on_nodes = lambda v: np.interp(nodes, r, v)  # noqa: E731
    surface = blade_surface(nodes, on_nodes(chord), on_nodes(pitch), on_nodes(tc), chordwise=chordwise)
    normal, drag = np.atleast_2d(field['normal']), np.atleast_2d(field['drag'])
    force = np.stack([np.zeros_like(normal), drag, -normal], axis=-1) * dr[:, None, None]  # on the fluid, blade frame
    points = np.stack([r, np.zeros_like(r), np.zeros_like(r)], axis=1)
    loads = {'points': points, 'force': force[:, 0, :]} if normal.shape[1] == 1 else {'points': points, 'force': force, 'psi': field['psi']}
    hub_velocity = np.array([-float(V_t), 0.0, float(V_n)])
    t, p_thick, p_load = f1a(observer_m, rpm, B, surface, loads, hub_velocity, rho, c0, steps=steps)
    thick = harmonics_of(p_thick, B, rpm, harmonics)
    load = harmonics_of(p_load, B, rpm, harmonics)
    tones = harmonics_of(p_thick + p_load, B, rpm, harmonics)
    for row, a, b in zip(tones, thick, load):
        row['thickness_db'], row['loading_db'] = a['spl_db'], b['spl_db']
    bands, sources = broadband.rotor_spectrum(field, observer_m, rpm, B, c0, float(field['kinematic_viscosity']), tripped,
                                              te_thickness_ratio, te_angle_deg, tip_rounded, broadband_azimuths)
    tonal_db, tonal_dba = total_level(tones), total_level(tones, weighted=True)
    bb_db, bb_dba = broadband.overall(bands), broadband.overall(bands, weighted=True)
    combine = lambda *v: float(10 * math.log10(sum(10 ** (x / 10) for x in v)))  # noqa: E731
    return {'tones': tones, 'time_s': t, 'thickness_pa': p_thick, 'loading_pa': p_load,
            'bands_hz': broadband.BANDS_HZ, 'broadband_db': bands, 'broadband_sources_db': sources,
            'tonal_db': tonal_db, 'tonal_dba': tonal_dba, 'broadband_db_overall': bb_db, 'broadband_dba': bb_dba,
            'overall_db': combine(tonal_db, bb_db), 'overall_dba': combine(tonal_dba, bb_dba)}
