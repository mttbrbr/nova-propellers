"""Rotor wake as a skewed vortex cylinder, for the interference between the rotors of a multirotor.

The wake of a uniformly loaded actuator disk is a cylinder of vortex rings parallel to the disk, carried away with the
free stream and the induced velocity (R. P. Coleman, A. M. Feingold and C. W. Stempin, Evaluation of the induced-velocity
field of an idealized helicopter rotor, NACA ARR L5E10 / Wartime Report L-126, 1945; H. H. Heyson and S. Katzoff,
Induced velocities near a lifting rotor with nonuniform disk loading, NACA Report 1319, 1957). The velocity it induces at
another rotor's disk is found by the Biot–Savart law over rings of straight segments. The ring strength per unit depth is
set so that the mean normal velocity over the rotor's own disk is the momentum-theory induced velocity.

Axes: x along the flight direction in the disk plane, z along the thrust (up); a downwash is a negative z velocity.
"""
import math
from functools import lru_cache

import numpy as np

SEGMENTS = 32           # straight segments per ring
DEPTH_RADII = 40.0      # length of the wake along its axis, in radii
CORE = 1e-6             # cut-off of the segment formula (in radii) for points on a segment


def rings(skew_rad, ds=0.04, growth=1.04):
    """Ring centres (k, 3) and strengths per unit γ (k,) of a unit-radius wake with skew angle χ from the disk normal:
    the axis runs along (−sin χ, 0, −cos χ); the spacing grows downstream."""
    s, out, weights = 0.5 * ds, [], []
    while s < DEPTH_RADII:
        step = ds
        out.append(s)
        weights.append(step)
        s += step
        ds *= growth
    s = np.array(out)
    axis = np.array([-math.sin(skew_rad), 0.0, -math.cos(skew_rad)])
    # γ is per unit depth normal to the disk, so a ring of axial width Δs carries γ Δs cos χ
    return s[:, None] * axis[None, :], np.array(weights) * math.cos(skew_rad)


def wake_velocity(points, skew_rad, gamma=1.0):
    """Velocity at `points` (n, 3, in radii, origin at the disk centre) induced by the wake of a unit-radius disk."""
    centres, strength = rings(skew_rad)
    theta = np.linspace(0.0, 2 * math.pi, SEGMENTS + 1)
    circle = np.stack([np.cos(theta), np.sin(theta), np.zeros_like(theta)], axis=1)
    a = (centres[:, None, :] + circle[None, :-1, :]).reshape(-1, 3)
    b = (centres[:, None, :] + circle[None, 1:, :]).reshape(-1, 3)
    # rings turn so that the flow inside the wake is downwards (negative z): clockwise seen from above
    w = np.repeat(strength, SEGMENTS)
    out = np.zeros((len(points), 3))
    for start in range(0, len(points), 64):
        out[start:start + 64] = _segments(points[start:start + 64], b, a, w)
    return gamma * out


def _segments(points, a, b, w):
    """Velocity at `points` (n, 3) of straight segments a → b (m, 3) with circulations w (m,), summed: (n, 3)."""
    x1, y1, z1 = (points[:, None, k] - a[None, :, k] for k in range(3))
    x2, y2, z2 = (points[:, None, k] - b[None, :, k] for k in range(3))
    cx, cy, cz = y1 * z2 - z1 * y2, z1 * x2 - x1 * z2, x1 * y2 - y1 * x2
    c2 = cx * cx + cy * cy + cz * cz
    n1 = np.maximum(np.sqrt(x1 * x1 + y1 * y1 + z1 * z1), CORE)
    n2 = np.maximum(np.sqrt(x2 * x2 + y2 * y2 + z2 * z2), CORE)
    r0 = b - a
    dot = (r0[None, :, 0] * (x1 / n1 - x2 / n2) + r0[None, :, 1] * (y1 / n1 - y2 / n2) + r0[None, :, 2] * (z1 / n1 - z2 / n2))
    scale = np.where(c2 > CORE**2, w[None, :] * dot / (4 * math.pi * np.maximum(c2, CORE**2)), 0.0)
    return np.stack([(scale * cx).sum(axis=1), (scale * cy).sum(axis=1), (scale * cz).sum(axis=1)], axis=1)


def disk_points(rings_count=3, per_ring=8, extent=0.9):
    """Points over a unit disk (n, 3) with equal-area weights."""
    pts, w = [], []
    edges = np.sqrt(np.linspace(0, 1, rings_count + 1)) * extent
    for i in range(rings_count):
        r = 0.5 * (edges[i] + edges[i + 1])
        for k in range(per_ring):
            a = 2 * math.pi * (k + 0.5 * (i % 2)) / per_ring
            pts.append([r * math.cos(a), r * math.sin(a), 0.0])
            w.append((edges[i + 1] ** 2 - edges[i] ** 2) / per_ring)
    w = np.array(w)
    return np.array(pts), w / w.sum()


@lru_cache(maxsize=4096)
def _coefficients(skew_key, pairs):
    """Mean downwash over disks centred at the (dx, dy) of `pairs` (radii) from the wake of a disk at the origin, over
    its own mean induced velocity; `skew_key` is the wake skew in tenths of a degree."""
    pts, w = disk_points()
    cloud = np.concatenate([pts + np.array([dx, dy, 0.0]) for dx, dy in pairs] + [pts])
    vz = wake_velocity(cloud, math.radians(skew_key / 10))[:, 2].reshape(len(pairs) + 1, -1)
    own = -(vz[-1] * w).sum()
    return tuple(float(-(row * w).sum() / own) for row in vz[:-1])


def interference_matrix(skew_key, offsets):
    """k[i][j]: mean downwash over disk i from the wake of disk j, over j's own mean induced velocity. `offsets` are
    the disk centres in radii as ((x, y), …); overlapping disks and coaxial pairs are left out. The wake is symmetric in y."""
    n = len(offsets)
    index = {}
    for i, (xi, yi) in enumerate(offsets):
        for j, (xj, yj) in enumerate(offsets):
            dx, dy = round(xi - xj, 3), abs(round(yi - yj, 3))
            if math.hypot(dx, dy) >= 2.0:  # overlapping disks (and coaxial pairs) are outside the model
                index.setdefault((dx, dy), []).append((i, j))
    pairs = tuple(sorted(index))
    k = np.zeros((n, n))
    for pair, value in zip(pairs, _coefficients(skew_key, pairs)):
        for i, j in index[pair]:
            k[i, j] = value
    return k


def skew_angle(V_n, V_t, v):
    """Wake skew from the disk normal: tan χ = V_t / (V_n + v)."""
    return math.atan2(V_t, V_n + v)


def glauert_inflow(thrust_n, rho, area, V_n, V_t):
    """Mean induced velocity from Glauert's momentum theory, v = T / (2 ρ A √(V_t² + (V_n + v)²))."""
    vh = math.sqrt(max(thrust_n, 0.0) / (2 * rho * area))
    v = vh
    for _ in range(100):
        f = v - vh**2 / math.hypot(V_t, V_n + v)
        df = 1 + vh**2 * (V_n + v) / math.hypot(V_t, V_n + v) ** 3
        step = f / df
        v -= step
        if abs(step) < 1e-10 * max(vh, 1e-9):
            break
    return v


def interference(positions_m, radius_m, thrust_n, rho, V_n, V_t):
    """Extra mean downwash at each disk from the wakes of the others (m/s, negative = upwash) and the induced power it
    costs at constant thrust, Σ T Δv_i, for equal rotors in one plane; coaxial pairs (same centre) are left out."""
    area = math.pi * radius_m**2
    v = glauert_inflow(thrust_n, rho, area, V_n, V_t)
    chi = skew_angle(V_n, V_t, v)
    offsets = tuple((round(p[0] / radius_m, 3), round(p[1] / radius_m, 3)) for p in positions_m)
    # matrices on whole degrees of skew, interpolated linearly
    deg = min(math.degrees(chi), 89.0)
    low = math.floor(deg)
    frac = deg - low
    k = (1 - frac) * np.array(interference_matrix(low * 10, offsets)) + frac * np.array(interference_matrix((low + 1) * 10, offsets))
    dv = k.sum(axis=1) * v
    overlap = any(0 < math.hypot(a[0] - b[0], a[1] - b[1]) < 2.0 for a in offsets for b in offsets)
    return {'overlapping_disks': overlap, 'induced_velocity_m_s': v, 'skew_deg': math.degrees(chi), 'extra_downwash_m_s': dv.tolist(),
            'interference_power_w': float(thrust_n * dv.sum())}
