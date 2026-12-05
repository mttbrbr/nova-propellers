"""Underwater radiated noise of a marine propeller in a wake field.

Levels are in dB re 1 µPa at 1 m (source levels of an equivalent monopole in free field); spectra in decidecade
(one-third octave) bands from 1 Hz to 20 kHz with base-10 centre frequencies.

* Sheet cavitation: the blade section cavitates where the local cavitation number σ falls below −C_p,min, the
  minimum pressure coefficient of the section. −C_p,min is estimated with thin-aerofoil superposition: thickness as an
  ellipse (peak speed V(1 + t/c), exact for the ellipse) and the load as the uniform-load mean line (ΔV/V = C_L/4), so
  −C_p,min = (1 + t/c + |C_L|/4)² − 1. The disk area swept by the cavitating sections over a revolution (A_c) enters the
  semi-empirical formula of Brown (1977, "Cavitation noise problems and solutions", Proc. International Symposium on
  Shipboard Acoustics, pp. 21–38) for the upper bound of the broadband cavitation noise, as given by Ekinci, Çelik and
  Guner (2010, Brodogradnja 61(4), 359–366, eq. 1) and by Fujiyama and Nakashima (SMP'17, eq. 16, K = 163):
      L_s(f) = K + 10 log₁₀(Z D⁴ n³ / f²) + 10 log₁₀(A_c / A_d)   [dB re 1 µPa²/Hz at 1 m],
  with D in m, n in rev/s, A_d = πD²/4. It is applied between 100 Hz and 10 kHz.
* Blade-rate tones: each harmonic of the shaft thrust at multiples of the blade rate radiates as a compact axial
  dipole, p = ω F / (4π c r) on the axis (amplitude; ω = 2πf, c the speed of sound in water).
* Reference: the radiated-noise limit of ICES Cooperative Research Report 209 (Mitson 1995) for research vessels, as
  given by Ekinci et al. (2010, eq. 4): 135 − 1.66 log₁₀ f for 1 Hz–1 kHz and 130 − 22 log₁₀(f/1000) for 1–100 kHz,
  dB re 1 µPa at 1 m in a 1 Hz band.
* Propagation: spherical spreading 20 log₁₀ r and the sea-water absorption of Thorp (1967, J. Acoust. Soc. Am. 41(2),
  270): α = 0.11 f²/(1 + f²) + 44 f²/(4100 + f²) + 2.75·10⁻⁴ f² + 0.003 dB/km with f in kHz.

Not included: broadband noise without cavitation, tip-vortex and hub-vortex cavitation, the free surface (Lloyd's
mirror), machinery and hull noise.
"""
import math

import numpy as np

# decidecade bands 1 Hz – 20 kHz (base-10 centre frequencies, 10^(n/10) kHz): the blade-rate tones of large
# propellers lie below 10 Hz
BANDS_HZ = 1000.0 * 10.0 ** (np.arange(-30, 14) / 10.0)
BANDWIDTH = 10 ** 0.05 - 10 ** -0.05  # Δf / f of a decidecade band (0.2308)
BROWN_RANGE_HZ = (100.0, 10000.0)


def db_sum(levels):
    levels = [x for x in np.ravel(levels) if x is not None and np.isfinite(x)]
    return 10 * math.log10(sum(10 ** (x / 10) for x in levels)) if levels else None


def minimum_pressure_coefficient(thickness_ratio, lift_coefficient):
    """−C_p,min of a section: thickness as an ellipse plus the uniform-load mean line (thin aerofoil theory)."""
    return (1 + thickness_ratio + np.abs(lift_coefficient) / 4) ** 2 - 1


def brown_spectral_density(frequency_hz, blades, diameter_m, rev_per_s, area_ratio_cavitating, k_db=163.0):
    """Brown's upper bound of the broadband cavitation noise, dB re 1 µPa²/Hz at 1 m."""
    f = np.asarray(frequency_hz, dtype=float)
    if area_ratio_cavitating <= 0:
        return np.full(f.shape, -np.inf)
    return k_db + 10 * np.log10(blades * diameter_m ** 4 * rev_per_s ** 3 / f ** 2) + 10 * math.log10(area_ratio_cavitating)


def ices_limit(frequency_hz):
    """ICES CRR 209 limit, dB re 1 µPa at 1 m in 1 Hz."""
    f = np.asarray(frequency_hz, dtype=float)
    return np.where(f <= 1000.0, 135 - 1.66 * np.log10(f), 130 - 22 * np.log10(f / 1000.0))


def band_level(spectral_density_db, frequency_hz):
    """Level of a decidecade band from the spectral density at its centre."""
    return np.asarray(spectral_density_db) + 10 * np.log10(BANDWIDTH * np.asarray(frequency_hz, dtype=float))


def thorp_db_per_km(frequency_hz):
    f = np.asarray(frequency_hz, dtype=float) / 1000.0
    return 0.11 * f ** 2 / (1 + f ** 2) + 44 * f ** 2 / (4100 + f ** 2) + 2.75e-4 * f ** 2 + 0.003


def dipole_tone(force_amplitude_n, frequency_hz, speed_of_sound_m_s=1500.0):
    """Source level (rms, dB re 1 µPa at 1 m) of a compact axial dipole on its axis."""
    p = 2 * math.pi * frequency_hz * force_amplitude_n / (4 * math.pi * speed_of_sound_m_s) / math.sqrt(2)
    return 20 * math.log10(p / 1e-6) if p > 0 else None


def cavitation_map(r_over_R, azimuth_deg, sigma, alpha_deg, station_alpha_deg, station_cl, thickness_ratio):
    """Where the sections cavitate over the disk: −C_p,min with the local lift (the steady lift of the station moved
    by the thin-aerofoil slope 2π with the local incidence), compared with σ. Returns the cavitating cells, the swept
    area ratio A_c/A_d (hub to tip, over the whole disk) and the inception margin min(σ / −C_p,min)."""
    x = np.asarray(r_over_R, dtype=float)
    psi = np.radians(np.asarray(azimuth_deg, dtype=float))
    cl = np.asarray(station_cl)[:, None] + 2 * math.pi * np.radians(np.asarray(alpha_deg) - np.asarray(station_alpha_deg)[:, None])
    cp_min = minimum_pressure_coefficient(thickness_ratio, cl)
    sigma = np.asarray(sigma, dtype=float)
    cavitating = sigma < cp_min
    edges = np.concatenate([[x[0] - 0.5 * (x[1] - x[0])], 0.5 * (x[1:] + x[:-1]), [min(1.0, x[-1] + 0.5 * (x[-1] - x[-2]))]])
    ring = 0.5 * (edges[1:] ** 2 - edges[:-1] ** 2)  # ∫ x dx per annulus (radius 1)
    dpsi = 2 * math.pi / psi.size
    area_ratio = float((cavitating * ring[:, None]).sum() * dpsi / math.pi)  # / (π · 1²)
    margin = float(np.min(sigma / np.maximum(cp_min, 1e-9)))
    extent = []
    for k, angle in enumerate(np.asarray(azimuth_deg, dtype=float)):
        on = np.flatnonzero(cavitating[:, k])
        extent.append({'azimuth_deg': float(angle), 'r_inner_over_R': float(edges[on[0]]) if on.size else None,
                       'r_outer_over_R': float(edges[on[-1] + 1]) if on.size else None})
    return {'cavitating': cavitating, 'area_ratio': area_ratio, 'inception_margin': margin, 'extent': extent,
            'cp_min': cp_min, 'edges': edges}
