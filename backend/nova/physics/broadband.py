"""Broadband self-noise of blade segments: the Brooks–Pope–Marcolini (BPM) semi-empirical model.

T. F. Brooks, D. S. Pope and M. A. Marcolini, *Airfoil self-noise and prediction*, NASA Reference Publication 1218, 1989
(a public NASA report). The equations are those of its section 5, checked against the prediction code of its
appendix D; the boundary-layer thicknesses at the trailing edge are those of its section 3 (eqs. 2–16). For a segment
of chord c and span L in a flow of speed U (Mach M) at the angle of attack α* (degrees), the one-third-octave sound
pressure levels at a distance r in the direction (Θ, Φ) of the segment frame are the sum of:

- turbulent boundary layer at the trailing edge (pressure side, suction side and angle-of-attack parts, eqs. 25–27),
  and separated flow above the stall angle (eqs. 27–28);
- laminar boundary-layer vortex shedding (eqs. 53–60), for boundary layers that are not tripped;
- trailing-edge bluntness vortex shedding (eqs. 70–82) from a trailing edge of thickness h and solid angle Ψ;
- tip vortex formation (eqs. 61–67) at the blade tip.

Θ is measured from the chord line downstream of the trailing edge, Φ from the span in the plane normal to the chord;
the directivities D̄ₕ and D̄ₗ (eqs. B1, B2) include the convective amplification for a source moving at M.

`rotor_spectrum` sums the segments of a rotor blade around the revolution, after Appendix C of the report and
R. H. Schlinker and R. K. Amiet, *Helicopter rotor trailing edge noise*, NASA CR-3470, 1981: at each azimuth the
segment's spectrum is Doppler-shifted to the observer, f = f_source / (1 − M_r), and the mean-square pressures are
averaged in the observer's time (weight 1 − M_r), then multiplied by the number of blades (uncorrelated).
"""
import functools
import math

import numpy as np

P_REF = 20e-6

# one-third-octave band centres (Hz), 20 Hz – 20 kHz
BANDS_HZ = np.array([20, 25, 31.5, 40, 50, 63, 80, 100, 125, 160, 200, 250, 315, 400, 500, 630, 800, 1000, 1250, 1600,
                     2000, 2500, 3150, 4000, 5000, 6300, 8000, 10000, 12500, 16000, 20000], dtype=float)


def _db(x):
    return 10 * np.log10(np.maximum(x, 1e-30))


def boundary_layer(chord_m, speed_m_s, alpha_deg, tripped=False, viscosity_m2_s=1.5e-5):
    """Trailing-edge boundary-layer thickness of the pressure side, and the displacement thicknesses of the suction and
    pressure sides (m), from the NACA 0012 fits (eqs. 2–16)."""
    c, a = float(chord_m), float(alpha_deg)
    rc = max(speed_m_s * c / viscosity_m2_s, 1e3)
    lr = math.log10(rc)
    if tripped:
        delta0 = 10 ** (1.892 - 0.9045 * lr + 0.0596 * lr**2) * c
        dstar0 = (0.0601 * rc ** -0.114 if rc <= 3e5 else 10 ** (3.411 - 1.5397 * lr + 0.1059 * lr**2)) * c
    else:
        delta0 = 10 ** (1.6569 - 0.9045 * lr + 0.0596 * lr**2) * c
        dstar0 = 10 ** (3.0187 - 1.5397 * lr + 0.1059 * lr**2) * c
    delta_p = 10 ** (-0.04175 * a + 0.00106 * a**2) * delta0
    dstar_p = 10 ** (-0.0432 * a + 0.00113 * a**2) * dstar0
    if tripped:
        dstar_s = dstar0 * (10 ** (0.0679 * a) if a <= 5 else 0.381 * 10 ** (0.1516 * a) if a <= 12.5 else 14.296 * 10 ** (0.0258 * a))
    else:
        dstar_s = dstar0 * (10 ** (0.0679 * a) if a <= 7.5 else 0.0162 * 10 ** (0.3066 * a) if a <= 12.5 else 52.42 * 10 ** (0.0258 * a))
    return delta_p, dstar_s, dstar_p


def directivity_high(mach, theta_deg, phi_deg):
    """D̄ₕ: trailing-edge (cardioid) directivity with convective amplification (eq. B1)."""
    th, ph = np.radians(theta_deg), np.radians(phi_deg)
    mc = 0.8 * mach
    return 2 * np.sin(th / 2) ** 2 * np.sin(ph) ** 2 / ((1 + mach * np.cos(th)) * (1 + (mach - mc) * np.cos(th)) ** 2)


def directivity_low(mach, theta_deg, phi_deg):
    """D̄ₗ: dipole directivity of the low-frequency (separated-flow) noise (eq. B2)."""
    th, ph = np.radians(theta_deg), np.radians(phi_deg)
    return (np.sin(th) * np.sin(ph)) ** 2 / (1 + mach * np.cos(th)) ** 4


# ------------------------------------------------------------------ spectral shapes (eqs. 35–48)

def _a_min(a):
    x = np.abs(a)
    return np.where(x <= 0.204, np.sqrt(np.maximum(67.552 - 886.788 * x**2, 0.0)) - 8.219,
                    np.where(x <= 0.244, -32.665 * x + 3.981, -142.795 * x**3 + 103.656 * x**2 - 57.757 * x + 6.006))


def _a_max(a):
    x = np.abs(a)
    return np.where(x <= 0.13, np.sqrt(np.maximum(67.552 - 886.788 * x**2, 0.0)) - 8.219,
                    np.where(x <= 0.321, -15.901 * x + 1.098, -4.669 * x**3 + 3.491 * x**2 - 16.699 * x + 1.149))


def _b_min(b):
    x = np.abs(b)
    return np.where(x <= 0.13, np.sqrt(np.maximum(16.888 - 886.788 * x**2, 0.0)) - 4.109,
                    np.where(x <= 0.145, -83.607 * x + 8.138, -817.810 * x**3 + 355.210 * x**2 - 135.024 * x + 10.619))


def _b_max(b):
    x = np.abs(b)
    return np.where(x <= 0.10, np.sqrt(np.maximum(16.888 - 886.788 * x**2, 0.0)) - 4.109,
                    np.where(x <= 0.187, -31.330 * x + 1.854, -80.541 * x**3 + 44.174 * x**2 - 39.381 * x + 2.344))


def _a0(rc):
    return 0.57 if rc < 9.52e4 else 1.13 if rc >= 8.57e5 else -9.57e-13 * (rc - 8.57e5) ** 2 + 1.13


@functools.lru_cache(maxsize=4096)
def _a_ratio(rc):
    a0 = _a0(rc)
    lo, hi = float(_a_min(a0)), float(_a_max(a0))
    return (20 + lo) / (lo - hi)


@functools.lru_cache(maxsize=4096)
def _b_ratio(rc):
    b0 = 0.30 if rc < 9.52e4 else 0.56 if rc >= 8.57e5 else -4.48e-13 * (rc - 8.57e5) ** 2 + 0.56
    lo, hi = float(_b_min(b0)), float(_b_max(b0))
    return (20 + lo) / (lo - hi)


def _a_curve(a, rc):
    """Spectral shape A(a) at the chord Reynolds number: interpolation between the minimum and maximum curves (eqs. 35–40)."""
    lo = _a_min(a)
    return lo + _a_ratio(round(float(rc), -1)) * (_a_max(a) - lo)


def _b_curve(b, rc):
    lo = _b_min(b)
    return lo + _b_ratio(round(float(rc), -1)) * (_b_max(b) - lo)


# ------------------------------------------------------------------ sources

def tbl_te(freq_hz, chord_m, span_m, speed_m_s, alpha_deg, distance_m, theta_deg, phi_deg, tripped=False,
           speed_of_sound_m_s=343.0, viscosity_m2_s=1.5e-5):
    """Turbulent boundary layer – trailing edge and separation noise: pressure side, suction side and angle-of-attack
    levels (dB, one-third octave), eqs. 25–28."""
    f = np.asarray(freq_hz, dtype=float)
    U, a, L, r = float(speed_m_s), float(alpha_deg), float(span_m), float(distance_m)
    M = U / speed_of_sound_m_s
    rc = U * chord_m / viscosity_m2_s
    _, dstar_s, dstar_p = boundary_layer(chord_m, U, a, tripped, viscosity_m2_s)
    dh, dl = directivity_high(M, theta_deg, phi_deg), directivity_low(M, theta_deg, phi_deg)
    st1 = 0.02 * M ** -0.6
    st2 = st1 * (1.0 if a < 1.33 else 10 ** (0.0054 * (a - 1.33) ** 2) if a <= 12.5 else 4.72)
    st1_mean = (st1 + st2) / 2
    k1 = -4.31 * math.log10(rc) + 156.3 if rc < 2.47e5 else -9.0 * math.log10(rc) + 181.6 if rc <= 8e5 else 128.5
    gamma, beta = 27.094 * M + 3.31, 72.650 * M + 10.74
    gamma0, beta0 = 23.430 * M + 4.651, -34.190 * M - 13.820
    if a < gamma0 - gamma:
        k2 = k1 - 1000.0
    elif a <= gamma0 + gamma:
        k2 = k1 + math.sqrt(max(beta**2 - (beta / gamma) ** 2 * (a - gamma0) ** 2, 0.0)) + beta0
    else:
        k2 = k1 - 12.0
    st_p, st_s = f * dstar_p / U, f * dstar_s / U
    if a < gamma0 and a <= 12.5:  # attached: both sides, and the angle-of-attack part
        rdp = dstar_p * U / viscosity_m2_s
        dk1 = a * (1.43 * math.log10(rdp) - 5.29) if rdp <= 5000 else 0.0
        spl_p = _a_curve(np.log10(st_p / st1), rc) + k1 - 3 + _db(dstar_p * M**5 * L * dh / r**2) + dk1
        spl_s = _a_curve(np.log10(st_s / st1_mean), rc) + k1 - 3 + _db(dstar_s * M**5 * L * dh / r**2)
        spl_a = _b_curve(np.log10(st_s / st2), rc) + k2 + _db(dstar_s * M**5 * L * dh / r**2)
    else:  # separated (stall): only the low-frequency part, with the A curve at three times the Reynolds number
        spl_p = spl_s = np.full_like(f, -100.0)
        spl_a = _a_curve(np.log10(st_s / st2), 3 * rc) + k2 + _db(dstar_s * M**5 * L * dl / r**2)
    return np.maximum(spl_p, -100.0), np.maximum(spl_s, -100.0), np.maximum(spl_a, -100.0)


def lbl_vs(freq_hz, chord_m, span_m, speed_m_s, alpha_deg, distance_m, theta_deg, phi_deg, speed_of_sound_m_s=343.0,
           viscosity_m2_s=1.5e-5):
    """Laminar boundary layer – vortex shedding noise (eqs. 53–60), for boundary layers that are not tripped."""
    f = np.asarray(freq_hz, dtype=float)
    U, a = float(speed_m_s), float(alpha_deg)
    M = U / speed_of_sound_m_s
    rc = U * chord_m / viscosity_m2_s
    delta_p, _, _ = boundary_layer(chord_m, U, a, False, viscosity_m2_s)
    st1 = 0.18 if rc <= 1.3e5 else 0.001756 * rc**0.3931 if rc <= 4e5 else 0.28
    st_peak = st1 * 10 ** (-0.04 * a)
    rc0 = 10 ** (0.215 * a + 4.978) if a <= 3 else 10 ** (0.120 * a + 5.263)
    d = rc / rc0
    ld = math.log10(d)
    g2 = (77.852 * ld + 15.328 if d <= 0.3237 else 65.188 * ld + 9.125 if d <= 0.5689 else -114.052 * ld**2 if d <= 1.7579
          else -65.188 * ld + 9.125 if d <= 3.0889 else -77.852 * ld + 15.328)
    g3 = 171.04 - 3.03 * a
    le = np.log10(f * delta_p / U / st_peak)
    e = 10**le
    g1 = np.where(e < 0.5974, 39.8 * le - 11.12,
                  np.where(e <= 0.8545, 98.409 * le + 2.0,
                           np.where(e < 1.17, -5.076 + np.sqrt(np.maximum(2.484 - 506.25 * le**2, 0.0)),
                                    np.where(e < 1.674, -98.409 * le + 2.0, -39.8 * le - 11.12))))
    scale = _db(delta_p * M**5 * span_m * directivity_high(M, theta_deg, phi_deg) / distance_m**2)
    return g1 + g2 + g3 + scale


def _g5(h_dstar, eta):
    """Bluntness spectral shape G5 at a ratio h/δ*avg (eqs. 76–82, Ψ = 14°)."""
    x = h_dstar
    mu = 0.1211 if x < 0.25 else -0.2175 * x + 0.1755 if x <= 0.62 else -0.0308 * x + 0.0596 if x < 1.15 else 0.0242
    m = (0.0 if x <= 0.02 else 68.724 * x - 1.35 if x <= 0.5 else 308.475 * x - 121.23 if x <= 0.62
         else 224.811 * x - 69.354 if x <= 1.15 else 1583.28 * x - 1631.592 if x < 1.2 else 268.344)
    m = max(m, 0.0)
    eta0 = -math.sqrt(m * m * mu**4 / (6.25 + m * m * mu * mu))
    k = 2.5 * math.sqrt(max(1 - (eta0 / mu) ** 2, 0.0)) - 2.5 - m * eta0
    return np.where(eta <= eta0, m * eta + k,
                    np.where(eta <= 0, 2.5 * np.sqrt(np.maximum(1 - (eta / mu) ** 2, 0.0)) - 2.5,
                             np.where(eta <= 0.03616, np.sqrt(np.maximum(1.5625 - 1194.99 * eta**2, 0.0)) - 1.25, -155.543 * eta + 4.375)))


def bluntness(freq_hz, chord_m, span_m, speed_m_s, alpha_deg, distance_m, theta_deg, phi_deg, te_thickness_m, te_angle_deg=14.0,
              tripped=False, speed_of_sound_m_s=343.0, viscosity_m2_s=1.5e-5):
    """Trailing-edge bluntness vortex-shedding noise (eqs. 70–82) of a trailing edge of thickness h and solid angle Ψ."""
    f = np.asarray(freq_hz, dtype=float)
    h, psi, U = float(te_thickness_m), float(te_angle_deg), float(speed_m_s)
    if h <= 0:
        return np.full_like(f, -100.0)
    M = U / speed_of_sound_m_s
    _, dstar_s, dstar_p = boundary_layer(chord_m, U, alpha_deg, tripped, viscosity_m2_s)
    hd = h / ((dstar_s + dstar_p) / 2)
    st_peak = ((0.212 - 0.0045 * psi) / (1 + 0.235 / hd - 0.0132 / hd**2) if hd >= 0.2 else 0.1 * hd + 0.095 - 0.00243 * psi)
    g4 = 17.5 * math.log10(hd) + 157.5 - 1.114 * psi if hd <= 5 else 169.7 - 1.114 * psi
    eta = np.log10(f * h / U / st_peak)
    g5_14 = _g5(hd, eta)
    g5_0 = _g5(6.724 * hd**2 - 4.019 * hd + 1.107, eta)
    g5 = g5_0 + 0.0714 * psi * (g5_14 - g5_0)
    g5 = np.minimum(np.minimum(g5, 0.0), _g5(0.25, eta))
    return g4 + g5 + _db(M**5.5 * h * span_m * directivity_high(M, theta_deg, phi_deg) / distance_m**2)


def tip_vortex(freq_hz, chord_m, speed_m_s, alpha_tip_deg, distance_m, theta_deg, phi_deg, rounded=False, speed_of_sound_m_s=343.0):
    """Tip vortex formation noise (eqs. 61–67): α_tip the tip's aerodynamic angle of attack, already corrected for the
    tip loading (the report uses 1.1 α for the rotor of its Appendix C)."""
    f = np.asarray(freq_hz, dtype=float)
    a = abs(float(alpha_tip_deg))
    M = speed_m_s / speed_of_sound_m_s
    c = float(chord_m)
    ell = 0.008 * a * c if rounded else ((0.023 + 0.0169 * a) * c if a <= 2 else (0.0378 + 0.0095 * a) * c)
    m_max = (1 + 0.036 * a) * M
    term = M**2 * m_max**3 * ell**2 * directivity_high(M, theta_deg, phi_deg) / distance_m**2
    if term <= 0:
        return np.full_like(f, -100.0)
    st = f * ell / (m_max * speed_of_sound_m_s)
    return 126 - 30.5 * (np.log10(st) + 0.3) ** 2 + _db(term)


def segment_spectrum(freq_hz, chord_m, span_m, speed_m_s, alpha_deg, distance_m, theta_deg, phi_deg, tripped=False,
                     te_thickness_m=0.0, te_angle_deg=14.0, alpha_geometric_deg=None, speed_of_sound_m_s=343.0, viscosity_m2_s=1.5e-5):
    """One-third-octave levels of one blade segment by source (dB). The boundary layer and the turbulent trailing-edge
    noise use the aerodynamic angle α*; the laminar vortex shedding uses the geometric angle (the report's Appendix C)."""
    kw = dict(speed_of_sound_m_s=speed_of_sound_m_s, viscosity_m2_s=viscosity_m2_s)
    a = abs(float(alpha_deg))  # the fits are for α* ≥ 0 (symmetric aerofoils): a negative angle uses its magnitude
    p, s, al = tbl_te(freq_hz, chord_m, span_m, speed_m_s, a, distance_m, theta_deg, phi_deg, tripped, **kw)
    out = {'pressure_side': p, 'suction_side': s, 'angle_of_attack': al}
    if not tripped:
        out['laminar_shedding'] = lbl_vs(freq_hz, chord_m, span_m, speed_m_s, abs(alpha_geometric_deg if alpha_geometric_deg is not None else a),
                                         distance_m, theta_deg, phi_deg, **kw)
    if te_thickness_m > 0:
        out['bluntness'] = bluntness(freq_hz, chord_m, span_m, speed_m_s, a, distance_m, theta_deg, phi_deg, te_thickness_m, te_angle_deg,
                                     tripped, **kw)
    return out


def total(levels):
    """Sum of levels on a mean-square basis (dB), elementwise over the bands."""
    return _db(sum(10 ** (np.asarray(v) / 10) for v in levels))


def overall(band_levels, weighted=False):
    """Overall level of one-third-octave band levels at BANDS_HZ (dB or dBA)."""
    from .noise import a_weighting
    lv = np.asarray(band_levels, dtype=float)
    if weighted:
        lv = lv + np.array([a_weighting(f) for f in BANDS_HZ])
    return float(_db(np.sum(10 ** (lv / 10))))


def rotor_spectrum(sections, observer_m, rpm, blades, speed_of_sound_m_s=343.0, viscosity_m2_s=1.5e-5, tripped=False,
                   te_thickness_ratio=0.0, te_angle_deg=14.0, tip_rounded=False, azimuths=24):
    """One-third-octave spectrum (dB at BANDS_HZ) of the broadband self-noise of a rotor at an observer.

    ``sections`` holds the blade elements: radius r, width dr, chord, the pitch angle θ of the chord to the disk plane
    (rad), and for each azimuth ψ (``psi``, rad) the relative speed W and the aerodynamic and geometric angles of attack
    (degrees), arrays of shape (elements, azimuths) or (elements, 1) in axial flow. The rotor turns about +z at Ω > 0
    (the blade at ψ moves along (−sin ψ, cos ψ, 0)) and its thrust is along +z; the observer is in the rotor frame (m).
    Returns the total and the spectrum of each source."""
    r, dr, chord, pitch = (np.asarray(sections[k], dtype=float) for k in ('r', 'dr', 'chord', 'pitch'))
    W, a_aero, a_geo = (np.atleast_2d(np.asarray(sections[k], dtype=float)) for k in ('W', 'alpha_aero', 'alpha_geo'))
    psi_table = np.asarray(sections.get('psi', [0.0]), dtype=float)
    x_obs = np.asarray(observer_m, dtype=float)
    omega = rpm * math.pi / 30
    c0 = speed_of_sound_m_s
    sources = {}
    weight_sum = 0.0
    n_el = len(r)
    tip = n_el - 1
    psis = (np.arange(azimuths) + 0.5) / azimuths * 2 * math.pi
    for psi in psis:
        k = int(np.argmin(np.abs(np.angle(np.exp(1j * (psi_table - psi)))))) if W.shape[1] > 1 else 0
        radial = np.array([math.cos(psi), math.sin(psi), 0.0])
        tangential = np.array([-math.sin(psi), math.cos(psi), 0.0])
        for i in range(n_el):
            y = r[i] * radial
            R = x_obs - y
            dist = float(np.linalg.norm(R))
            # segment frame: x along the chord toward the trailing edge, y along the span, z normal to the chord
            xb = -math.cos(pitch[i]) * tangential - math.sin(pitch[i]) * np.array([0.0, 0.0, 1.0])
            zb = -math.sin(pitch[i]) * tangential + math.cos(pitch[i]) * np.array([0.0, 0.0, 1.0])
            cos_t = float(np.dot(R, xb)) / dist
            theta = math.degrees(math.acos(max(-1.0, min(1.0, cos_t))))
            ry, rz = float(np.dot(R, radial)), float(np.dot(R, zb))
            phi = math.degrees(math.atan2(abs(rz), ry)) if (ry or rz) else 90.0
            mr = omega * r[i] * float(np.dot(tangential, R)) / dist / c0  # rotational Mach number toward the observer
            doppler = 1.0 / max(1.0 - mr, 0.05)
            f_src = BANDS_HZ / doppler  # the source frequency heard in each observer band
            Wi, ai, gi = float(W[i, k]), float(a_aero[i, k]), float(a_geo[i, k])
            if Wi <= 0:
                continue
            levels = segment_spectrum(f_src, chord[i], dr[i], Wi, ai, dist, theta, phi, tripped, te_thickness_ratio * chord[i], te_angle_deg,
                                      gi, c0, viscosity_m2_s)
            if i == tip:
                levels['tip_vortex'] = tip_vortex(f_src, chord[i], Wi, 1.1 * ai, dist, theta, phi, tip_rounded, c0)
            w = 1.0 - mr
            for name, lv in levels.items():
                sources[name] = sources.get(name, 0.0) + w * 10 ** (np.asarray(lv) / 10)
        weight_sum += 1.0
    out = {name: _db(blades * v / weight_sum) for name, v in sources.items()}
    out_total = total(out.values()) if out else np.full_like(BANDS_HZ, -100.0)
    return out_total, out
