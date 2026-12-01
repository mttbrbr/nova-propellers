"""Wageningen B-screw series: open-water polynomials and optimum propeller selection.

Source: M.W.C. Oosterveld and P. van Oossanen (1975), *Further computer-analyzed data of the Wageningen B-screw
series*, International Shipbuilding Progress 22(251), 251–262, Table 5: K_T and K_Q as polynomials in the advance
ratio J, the pitch ratio P/D, the expanded area ratio A_E/A_0 and the blade number Z, for a Reynolds number of 2·10⁶
(chord at 0.75 R) and the series' standard blade thickness. Each term is C · J^s (P/D)^t (A_E/A_0)^u Z^v.

The coefficients below were checked one by one against a scan of Table 5 and against an independent transcription
(the MIT-licensed package *wageningen-bseries*); the evaluation is checked against the exact solution of Kuiper's
"Example 1" given by S. Helma (2020), *Surprising behaviour of the Wageningen B-screw series polynomials*, J. Mar. Sci.
Eng. 8(3), 211 (CC BY 4.0), Table A3. The Reynolds-number correction of the paper's Table 6 is not applied.

Range of the regression: Z 2–7, A_E/A_0 0.30–1.05, P/D 0.5–1.4, J from 0 to the zero-thrust advance ratio.
"""
import math

import numpy as np

KT_TERMS = (
    (0.00880496, 0, 0, 0, 0), (-0.204554, 1, 0, 0, 0), (0.166351, 0, 1, 0, 0), (0.158114, 0, 2, 0, 0),
    (-0.147581, 2, 0, 1, 0), (-0.481497, 1, 1, 1, 0), (0.415437, 0, 2, 1, 0), (0.0144043, 0, 0, 0, 1),
    (-0.0530054, 2, 0, 0, 1), (0.0143481, 0, 1, 0, 1), (0.0606826, 1, 1, 0, 1), (-0.0125894, 0, 0, 1, 1),
    (0.0109689, 1, 0, 1, 1), (-0.133698, 0, 3, 0, 0), (0.00638407, 0, 6, 0, 0), (-0.00132718, 2, 6, 0, 0),
    (0.168496, 3, 0, 1, 0), (-0.0507214, 0, 0, 2, 0), (0.0854559, 2, 0, 2, 0), (-0.0504475, 3, 0, 2, 0),
    (0.010465, 1, 6, 2, 0), (-0.00648272, 2, 6, 2, 0), (-0.00841728, 0, 3, 0, 1), (0.0168424, 1, 3, 0, 1),
    (-0.00102296, 3, 3, 0, 1), (-0.0317791, 0, 3, 1, 1), (0.018604, 1, 0, 2, 1), (-0.00410798, 0, 2, 2, 1),
    (-0.000606848, 0, 0, 0, 2), (-0.0049819, 1, 0, 0, 2), (0.0025983, 2, 0, 0, 2), (-0.000560528, 3, 0, 0, 2),
    (-0.00163652, 1, 2, 0, 2), (-0.000328787, 1, 6, 0, 2), (0.000116502, 2, 6, 0, 2), (0.000690904, 0, 0, 1, 2),
    (0.00421749, 0, 3, 1, 2), (0.0000565229, 3, 6, 1, 2), (-0.00146564, 0, 3, 2, 2),
)
KQ_TERMS = (
    (0.00379368, 0, 0, 0, 0), (0.00886523, 2, 0, 0, 0), (-0.032241, 1, 1, 0, 0), (0.00344778, 0, 2, 0, 0),
    (-0.0408811, 0, 1, 1, 0), (-0.108009, 1, 1, 1, 0), (-0.0885381, 2, 1, 1, 0), (0.188561, 0, 2, 1, 0),
    (-0.00370871, 1, 0, 0, 1), (0.00513696, 0, 1, 0, 1), (0.0209449, 1, 1, 0, 1), (0.00474319, 2, 1, 0, 1),
    (-0.00723408, 2, 0, 1, 1), (0.00438388, 1, 1, 1, 1), (-0.0269403, 0, 2, 1, 1), (0.0558082, 3, 0, 1, 0),
    (0.0161886, 0, 3, 1, 0), (0.00318086, 1, 3, 1, 0), (0.015896, 0, 0, 2, 0), (0.0471729, 1, 0, 2, 0),
    (0.0196283, 3, 0, 2, 0), (-0.0502782, 0, 1, 2, 0), (-0.030055, 3, 1, 2, 0), (0.0417122, 2, 2, 2, 0),
    (-0.0397722, 0, 3, 2, 0), (-0.00350024, 0, 6, 2, 0), (-0.0106854, 3, 0, 0, 1), (0.00110903, 3, 3, 0, 1),
    (-0.000313912, 0, 6, 0, 1), (0.0035985, 3, 0, 1, 1), (-0.00142121, 0, 6, 1, 1), (-0.00383637, 1, 0, 2, 1),
    (0.0126803, 0, 2, 2, 1), (-0.00318278, 2, 3, 2, 1), (0.00334268, 0, 6, 2, 1), (-0.00183491, 1, 1, 0, 2),
    (0.000112451, 3, 2, 0, 2), (-0.0000297228, 3, 6, 0, 2), (0.000269551, 1, 0, 1, 2), (0.00083265, 2, 0, 1, 2),
    (0.00155334, 0, 2, 1, 2), (0.000302683, 0, 6, 1, 2), (-0.0001843, 0, 0, 2, 2), (-0.000425399, 0, 3, 2, 2),
    (0.0000869243, 3, 3, 2, 2), (-0.0004659, 0, 6, 2, 2), (0.0000554194, 1, 6, 2, 2),
)
RANGES = {'blades': (2, 7), 'area_ratio': (0.30, 1.05), 'pitch_ratio': (0.5, 1.4)}
REFERENCE = ('M.W.C. Oosterveld and P. van Oossanen, Further computer-analyzed data of the Wageningen B-screw series, '
             'International Shipbuilding Progress 22(251), 1975, Table 5 (Rn = 2e6)')


class BSeriesError(ValueError):
    pass


def check(pitch_ratio, area_ratio, blades):
    for name, value in (('pitch_ratio', pitch_ratio), ('area_ratio', area_ratio), ('blades', blades)):
        lo, hi = RANGES[name]
        if not lo - 1e-9 <= value <= hi + 1e-9:
            raise BSeriesError(f'B-series {name.replace("_", " ")} {value:g} outside the regression range {lo:g}–{hi:g}')
    if int(blades) != blades:
        raise BSeriesError('The blade number must be an integer')


def _sum(terms, J, pitch_ratio, area_ratio, blades):
    J = np.asarray(J, dtype=float)
    return sum(C * J**s * pitch_ratio**t * area_ratio**u * blades**v for C, s, t, u, v in terms)


def kt(J, pitch_ratio, area_ratio, blades):
    return _sum(KT_TERMS, J, pitch_ratio, area_ratio, blades)


def kq(J, pitch_ratio, area_ratio, blades):
    return _sum(KQ_TERMS, J, pitch_ratio, area_ratio, blades)


def _polynomial(terms, pitch_ratio, area_ratio, blades):
    """Coefficients of the cubic in J (lowest power first) at fixed P/D, A_E/A_0 and Z."""
    c = np.zeros(4)
    for C, s, t, u, v in terms:
        c[s] += C * pitch_ratio**t * area_ratio**u * blades**v
    return c


def zero_thrust_J(pitch_ratio, area_ratio, blades):
    roots = np.roots(_polynomial(KT_TERMS, pitch_ratio, area_ratio, blades)[::-1])
    real = roots[np.isreal(roots)].real
    positive = real[real > 0]
    if not positive.size:
        raise BSeriesError('No zero-thrust advance ratio: the propeller is outside the series')
    return float(positive.min())


def open_water(pitch_ratio, area_ratio, blades, points=41):
    """K_T, 10 K_Q and η₀ from J = 0 to the zero-thrust advance ratio."""
    check(pitch_ratio, area_ratio, blades)
    J = np.linspace(0.0, zero_thrust_J(pitch_ratio, area_ratio, blades), points)
    t, q = kt(J, pitch_ratio, area_ratio, blades), kq(J, pitch_ratio, area_ratio, blades)
    eta = np.where(q > 0, J * t / (2 * math.pi * np.maximum(q, 1e-12)), 0.0)
    return [{'J': float(a), 'KT': float(b), '10KQ': float(10 * c), 'open_water_efficiency': float(e)}
            for a, b, c, e in zip(J, t, q, eta)]


def point(J, pitch_ratio, area_ratio, blades):
    check(pitch_ratio, area_ratio, blades)
    t, q = float(kt(J, pitch_ratio, area_ratio, blades)), float(kq(J, pitch_ratio, area_ratio, blades))
    return {'J': float(J), 'KT': t, 'KQ': q, '10KQ': 10 * q, 'open_water_efficiency': J * t / (2 * math.pi * q) if q > 0 else 0.0}


def j_for_loading(ratio, pitch_ratio, area_ratio, blades):
    """Advance ratio where K_T / J² equals `ratio` (thrust, speed and diameter fixed): the smallest positive root of
    K_T(J) − ratio·J² = 0, a cubic in J."""
    c = _polynomial(KT_TERMS, pitch_ratio, area_ratio, blades)
    c[2] -= ratio
    roots = np.roots(c[::-1])
    real = roots[np.isreal(roots)].real
    positive = real[real > 1e-9]
    if not positive.size:
        raise BSeriesError('This propeller cannot deliver the thrust at any rotor speed')
    return float(positive.min())


def optimum_pitch(thrust_n, advance_speed_m_s, diameter_m, area_ratio, blades, density_kg_m3=1025.0, steps=901):
    """Pitch ratio of the highest open-water efficiency for a given thrust, advance speed and diameter (the rotor
    speed follows): the classical B-series selection at fixed K_T/J² = T / (ρ D² V_A²)."""
    if min(thrust_n, advance_speed_m_s, diameter_m) <= 0:
        raise BSeriesError('Thrust, advance speed and diameter must be positive')
    ratio = thrust_n / (density_kg_m3 * diameter_m**2 * advance_speed_m_s**2)
    best = None
    for pd in np.linspace(*RANGES['pitch_ratio'], steps):
        try:
            J = j_for_loading(ratio, pd, area_ratio, blades)
        except BSeriesError:
            continue
        p = point(J, pd, area_ratio, blades)
        if best is None or p['open_water_efficiency'] > best['open_water_efficiency']:
            best = {**p, 'pitch_ratio': float(pd)}
    if best is None:
        raise BSeriesError('No pitch ratio of the series delivers the thrust')
    n = advance_speed_m_s / (best['J'] * diameter_m)
    return {**best, 'kt_over_j2': ratio, 'rpm': n * 60, 'torque_nm': best['KQ'] * density_kg_m3 * n**2 * diameter_m**5,
            'delivered_power_w': 2 * math.pi * n * best['KQ'] * density_kg_m3 * n**2 * diameter_m**5}
