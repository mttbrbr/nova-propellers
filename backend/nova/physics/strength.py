"""Static strength and stiffness checks of a blade: spanwise loads, bending moments, strains and tip deflection.

Loads per blade on the span, from one or more load cases:

* operating: the BEMT element loads of the connected operating point (thrust and tangential force per unit
  length divided by the number of blades), plus the blade weight acting edgewise (blade horizontal, the
  worst position) and the centrifugal axial force;
* parked: the blade standing still in an extreme wind V_e, drag q = ½ ρ V_e² c C_D flapwise (a conservative
  flat-plate estimate, C_D configurable), plus the weight edgewise.

Every load is multiplied by the partial safety factor for loads γ_f. Bending moments M(r) = ∫_r^R q(s)(s − r) ds
(flapwise from the out-of-plane load, edgewise from the in-plane load). Strain at the outer fibres of each
section (relative to the elastic centre, distances from the airfoil outline): ε = ± M_f d_z / EI_f ± M_e d_y / EI_e
+ N / EA (the centrifugal tension only relieves compression where it acts, and is ignored on the compressed
side). The reserve factor is the characteristic strain limit divided by γ_m times the strain. Tip deflection
from integrating the flapwise curvature M_f / EI_f twice from the clamped root (unfactored and factored);
the tower clearance is the unloaded clearance minus the factored tip deflection.

With a composite layup two more checks run on the same factored moments, at points all around each section:

* first-ply failure: the span strain ε(y, z) = −M_f (z − z_c)/EI_f ± M_e (y − y_c)/EI_e (+ N/EA in tension) against
  the laminate's Tsai–Wu allowable strains (see `layup`), reserve = ε_allow / (γ_m |ε|);
* panel buckling: each surface is cut into panels by the shear webs (and the leading and trailing edges); a panel is a
  long, simply supported orthotropic plate of width b (its arc length) under the span compression N_x = E t ε, with
  N_cr = 2π²/b² (√(D₁₁D₂₂) + D₁₂ + 2D₆₆), with the bending stiffness D* averaged across the panel weighted by the
  half-sine buckling mode sin²(π s/b) (a Ritz estimate for a panel whose laminate varies), reserve =
  N_cr / (γ_m max|N_x|). Curvature (which stiffens the nose panels) and the shear load are neglected; stations
  without webs are not checked.

Not modelled: principal-axis rotation of the loads, torsion and shear stresses, dynamic amplification (use the
time-domain blocks for that).
"""
import math

import numpy as np

from .section_properties import SectionError, _between, outline

G = 9.81
PANEL_SAMPLES = 20


class StrengthError(ValueError):
    pass


def _cumulative(y, x):
    out = np.zeros_like(y)
    out[1:] = np.cumsum(0.5 * (y[1:] + y[:-1]) * np.diff(x))
    return out


def moments(r, q):
    """M(r_i) = ∫_{r_i}^R q(s)(s − r_i) ds for a load per unit length q on stations r (trapezoidal)."""
    out = np.zeros_like(r)
    for i in range(len(r)):
        s = r[i:]
        out[i] = np.trapezoid(q[i:] * (s - r[i]), s) if len(s) > 1 else 0.0
    return out


def deflection(r, moment, stiffness):
    curvature = moment / np.maximum(stiffness, 1e-9)
    slope = _cumulative(curvature, r)
    return _cumulative(slope, r)


def fibre_distances(code, blend, chord, centre):
    """Largest distances of the outline from the elastic centre: (upwards, downwards, towards the leading edge, the trailing edge)."""
    try:
        upper, lower = outline(code, blend, 81)
    except SectionError as exc:
        raise StrengthError(str(exc)) from exc
    pts = np.vstack([upper, lower]) * chord
    yc, zc = centre
    return (float(pts[:, 1].max() - zc), float(zc - pts[:, 1].min()), float(yc - pts[:, 0].min()), float(pts[:, 0].max() - yc))


def analyse(*, r, mass, ei_flap, ei_edge, ea, flap_load, edge_load, omega, gamma_f, layup_stations, airfoil, hub_radius,
            strain_limits, gamma_m):
    """Factored moments, strains and deflection for one load distribution on the blade stations."""
    weight = mass * G
    q_flap = gamma_f * flap_load
    q_edge = gamma_f * (edge_load + weight)
    m_flap, m_edge = moments(r, q_flap), moments(r, q_edge)
    tension = np.array([np.trapezoid(mass[i:] * omega**2 * r[i:], r[i:]) if i < len(r) - 1 else 0.0 for i in range(len(r))])
    fractions = np.array([s['fraction'] for s in layup_stations])
    rows = []
    worst_t = worst_c = 0.0
    for i, radius in enumerate(r):
        x = (radius - hub_radius) / (r[-1] - hub_radius)
        k = int(np.argmin(np.abs(fractions - x)))
        station = layup_stations[k]
        up, down, lead, trail = fibre_distances(airfoil, station['blend'], station['chord_m'], station.get('elastic_centre_m') or (0.3 * station['chord_m'], 0.0))
        flap_up = m_flap[i] * up / ei_flap[i]      # thrust bends downwind: suction side (z > 0) in compression
        flap_down = m_flap[i] * down / ei_flap[i]
        edge = abs(m_edge[i]) * max(lead, trail) / ei_edge[i]
        axial = tension[i] / ea[i] if ea is not None and ea[i] > 0 else 0.0
        eps_t = max(flap_down, flap_up) + edge + axial
        eps_c = max(flap_down, flap_up) + edge
        worst_t, worst_c = max(worst_t, eps_t), max(worst_c, eps_c)
        rows.append({'radius_m': float(radius), 'flap_moment_nm': float(m_flap[i]), 'edge_moment_nm': float(m_edge[i]),
                     'axial_force_n': float(tension[i]), 'tension_strain': float(eps_t), 'compression_strain': float(eps_c),
                     'reserve_tension': strain_limits[0] / (gamma_m * eps_t) if eps_t > 0 else math.inf,
                     'reserve_compression': strain_limits[1] / (gamma_m * eps_c) if eps_c > 0 else math.inf})
    tip_factored = float(deflection(r, m_flap, ei_flap)[-1])
    return {'rows': rows, 'tip_deflection_factored_m': tip_factored, 'tip_deflection_m': tip_factored / gamma_f,
            'root_flap_moment_nm': float(m_flap[0]), 'root_edge_moment_nm': float(m_edge[0]),
            'max_tension_strain': worst_t, 'max_compression_strain': worst_c}


def _station_points(code, blend, chord, points=61):
    """Mid-points of the wall segments on both surfaces: [(surface, curve, chord fractions, y, z)] in metres."""
    upper, lower = outline(code, blend, points)
    out = []
    for curve, surface in ((upper, 'upper'), (lower, 'lower')):
        mid = (curve[1:] + curve[:-1]) / 2
        out.append((surface, curve, np.clip(mid[:, 0], 0.0, 1.0), mid[:, 0] * chord, mid[:, 1] * chord))
    return out


def _arc(curve, a, b, chord):
    seg = _between(curve, a, b) * chord
    return float(np.sum(np.hypot(*np.diff(seg, axis=0).T)))


def laminate_checks(*, rows, r, ei_flap, ei_edge, ea, composite, layup_stations, airfoil, hub_radius, gamma_m, cache=None):
    """First-ply failure and panel buckling reserves per station of `rows` (from `analyse`); updates the rows in place."""
    fractions = np.array([s['fraction'] for s in layup_stations])
    cache = {} if cache is None else cache
    strengths = composite.strengths
    worst = {'ply': (math.inf, None), 'buckling': (math.inf, None)}
    for i, row in enumerate(rows):
        x = (r[i] - hub_radius) / (r[-1] - hub_radius)
        k = int(np.argmin(np.abs(fractions - x)))
        station = layup_stations[k]
        if k not in cache:
            chord = station['chord_m']
            region, webs = composite.station(station['fraction'], chord)
            cache[k] = (region, webs, _station_points(airfoil, station['blend'], chord))
        region, webs, surfaces = cache[k]
        chord = station['chord_m']
        yc, zc = station.get('elastic_centre_m') or (0.3 * chord, 0.0)
        axial = row['axial_force_n'] / ea[i] if ea is not None and ea[i] > 0 else 0.0
        ply = (math.inf, None)
        buckling = (math.inf, None)
        panel_chord = None
        boundaries = sorted({0.0, 1.0, *(w['position'] for w in webs)})
        for surface, curve, yf, y, z in surfaces:
            flap = -row['flap_moment_nm'] * (z - zc) / ei_flap[i]
            edge = abs(row['edge_moment_nm']) * np.abs(y - yc) / ei_edge[i]
            tension, compression = flap + edge + axial, flap - edge
            walls = [region(float(v), surface) for v in yf]
            for j, wall in enumerate(walls):
                allow = wall['laminate'].allowable_strains(strengths)
                for strain, mode in ((tension[j], 'tension'), (-compression[j], 'compression')):
                    limit, material, angle = allow[mode]
                    if strain > 0 and material is not None:
                        reserve = limit / (gamma_m * strain)
                        if reserve < ply[0]:
                            ply = (reserve, f'{material} {angle:g}° ({mode}, {surface} surface at {yf[j]:.2f} c; {", ".join(wall["components"])})')
            if not webs:
                continue
            for a, b in zip(boundaries, boundaries[1:]):
                inside = (yf > a) & (yf < b)
                if b - a < 1e-6 or not inside.any():
                    continue
                n_x = max(-walls[j]['E'] * walls[j]['t'] * compression[j] for j in np.nonzero(inside)[0])
                if n_x <= 0:
                    continue
                width = _arc(curve, a, b, chord)
                xi = (np.arange(PANEL_SAMPLES) + 0.5) / PANEL_SAMPLES
                weight = np.sin(math.pi * xi) ** 2
                D = sum(w * region(float(a + (b - a) * f), surface)['laminate'].bending_stiffness() for f, w in zip(xi, weight)) / weight.sum()
                critical = 2 * math.pi**2 / width**2 * (math.sqrt(max(D[0, 0] * D[1, 1], 0.0)) + D[0, 1] + 2 * D[2, 2])
                reserve = critical / (gamma_m * n_x)
                if reserve < buckling[0]:
                    buckling = (reserve, f'{surface} panel {a:.2f}–{b:.2f} c, width {width:.3g} m')
                    panel_chord = [float(a), float(b)]
        row['reserve_ply'], row['critical_ply'] = ply
        row['reserve_buckling'], row['critical_panel'] = buckling
        row['critical_panel_chord'] = panel_chord
        for key, value in (('ply', ply), ('buckling', buckling)):
            if value[0] < worst[key][0]:
                worst[key] = (value[0], f'r = {r[i]:.3g} m: {value[1]}')
    return worst
