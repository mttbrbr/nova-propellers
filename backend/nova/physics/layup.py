"""Composite blade layup: materials, laminates and the components that make up every wall of a section.

A *material* is orthotropic (E1, E2, G12, ν12, density; fibre direction 1) or isotropic (E, G, density).
A *laminate* is a list of plies (material, thickness, angle from the span axis). Its membrane stiffness
follows classical lamination theory: A = Σ Q̄(θ_k) t_k, and the smeared wall properties used by the
thin-walled section model are E_x = 1 / (t a₁₁) along the span and G_xy = 1 / (t a₆₆), with a = A⁻¹ and t
the laminate thickness (bending–membrane coupling and the laminate's own bending stiffness are neglected).

A *component* places a laminate on the section surface: shell (everywhere), spar cap, leading-edge or
trailing-edge reinforcement, core of a sandwich panel, or any named region. It covers a chordwise interval
on the upper, lower or both surfaces (start/end as chord fractions measured from the leading edge, or a
centre with a width as a chord fraction or in metres; positions and widths are chordwise projections, the
wall itself follows the curved surface) and a spanwise interval; every number may vary along
the span as a table [[span fraction, value], …] and `thickness_scale` multiplies all its ply thicknesses
(e.g. spar-cap tapering). Overlapping components stack: a wall's laminate is the union of the plies of every
component covering it. *Shear webs* are laminates between the surfaces at a chordwise position (which may
vary along the span) over a spanwise interval. Plies stack in the order of the components, from the outer surface
inwards (list the inner skin of a sandwich after its core).

Strength: a material may carry ply strengths (Xt_pa, Xc_pa along the fibres, Yt_pa, Yc_pa across, S12_pa in-plane
shear; an isotropic material Xt_pa, Xc_pa, S12_pa). Under a span strain ε_x with no other membrane load, each ply's
stresses in its material axes follow from the laminate compliance (ε₀ = a N, N = (N_x, 0, 0)) and the Tsai–Wu
criterion (F₁₂ = −½√(F₁₁F₂₂)) gives the strain at first-ply failure in tension and in compression. Materials
without strength data (gelcoat by default) are not checked. Bending stiffness D* = D − B A⁻¹ B of the stack about
its geometric mid-plane is used for panel buckling.
"""
import functools
import math

import numpy as np


class LayupError(ValueError):
    pass


# Typical starting values (orders of magnitude of published reference-blade data); replace with the actual material data.
LIBRARY = {
    'glass_ud': {'E1_pa': 4.16e10, 'E2_pa': 1.49e10, 'G12_pa': 5.05e9, 'nu12': 0.28, 'density_kg_m3': 1940.0, 'Xt_pa': 9.7e8, 'Xc_pa': 7.0e8, 'Yt_pa': 5.4e7, 'Yc_pa': 1.65e8, 'S12_pa': 5.5e7,
                 'label': 'E-glass unidirectional (epoxy)'},
    'glass_biax': {'E1_pa': 1.36e10, 'E2_pa': 1.33e10, 'G12_pa': 1.18e10, 'nu12': 0.49, 'density_kg_m3': 1940.0, 'Xt_pa': 1.44e8, 'Xc_pa': 2.13e8, 'Yt_pa': 1.44e8, 'Yc_pa': 2.13e8, 'S12_pa': 1.0e8,
                   'label': 'E-glass biaxial ±45° (smeared)'},
    'glass_triax': {'E1_pa': 2.8e10, 'E2_pa': 1.4e10, 'G12_pa': 7.2e9, 'nu12': 0.39, 'density_kg_m3': 1940.0, 'Xt_pa': 4.8e8, 'Xc_pa': 3.9e8, 'Yt_pa': 1.0e8, 'Yc_pa': 1.6e8, 'S12_pa': 7.0e7,
                    'label': 'E-glass triaxial 0/±45° (smeared)'},
    'carbon_ud': {'E1_pa': 1.145e11, 'E2_pa': 8.39e9, 'G12_pa': 5.99e9, 'nu12': 0.27, 'density_kg_m3': 1220.0, 'Xt_pa': 1.55e9, 'Xc_pa': 1.05e9, 'Yt_pa': 5.0e7, 'Yc_pa': 1.5e8, 'S12_pa': 7.5e7,
                  'label': 'Carbon unidirectional (pultruded)'},
    'balsa': {'E_pa': 5.0e7, 'G_pa': 1.5e8, 'density_kg_m3': 150.0, 'Xt_pa': 6.5e6, 'Xc_pa': 6.5e6, 'S12_pa': 2.8e6, 'label': 'End-grain balsa core'},
    'foam': {'E_pa': 1.3e8, 'G_pa': 5.0e7, 'density_kg_m3': 130.0, 'Xt_pa': 3.5e6, 'Xc_pa': 2.2e6, 'S12_pa': 1.6e6, 'label': 'PVC foam core'},
    'gelcoat': {'E_pa': 3.44e9, 'G_pa': 1.38e9, 'density_kg_m3': 1235.0, 'label': 'Gelcoat'},
    'adhesive': {'E_pa': 3.5e9, 'G_pa': 1.3e9, 'density_kg_m3': 1250.0, 'Xt_pa': 4.0e7, 'Xc_pa': 8.0e7, 'S12_pa': 3.0e7,
                 'label': 'Bonding paste (epoxy)'},
    'resin': {'E_pa': 3.0e9, 'G_pa': 1.1e9, 'density_kg_m3': 1150.0, 'Xt_pa': 7.0e7, 'Xc_pa': 1.0e8, 'S12_pa': 5.0e7, 'label': 'Epoxy resin'},
}
STRENGTHS = ('Xt_pa', 'Xc_pa', 'Yt_pa', 'Yc_pa', 'S12_pa')
REGIONS = ('shell', 'spar_cap', 'le_reinforcement', 'te_reinforcement', 'core', 'root_buildup', 'adhesive', 'other')
SURFACES = ('both', 'upper', 'lower')


def _positive(value, label, allow_zero=False):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0 or (value == 0 and not allow_zero):
        raise LayupError(f'{label} must be a {"non-negative" if allow_zero else "positive"} number')
    return float(value)


def stiffness(material, label):
    """Reduced in-plane stiffness Q (3×3, Voigt order 11, 22, 12) of a ply in its material axes, and the density."""
    if 'E1_pa' in material:
        E1, E2 = _positive(material.get('E1_pa'), f'{label} E1'), _positive(material.get('E2_pa'), f'{label} E2')
        G12 = _positive(material.get('G12_pa'), f'{label} G12')
        nu12 = float(material.get('nu12', 0.3))
        nu21 = nu12 * E2 / E1
        if nu12 * nu21 >= 1:
            raise LayupError(f'{label}: Poisson ratios are not physical')
        d = 1 - nu12 * nu21
        Q = np.array([[E1 / d, nu12 * E2 / d, 0.0], [nu12 * E2 / d, E2 / d, 0.0], [0.0, 0.0, G12]])
    else:
        E, G = _positive(material.get('E_pa'), f'{label} E'), _positive(material.get('G_pa'), f'{label} G')
        nu = min(max(E / (2 * G) - 1, -0.9), 0.49)
        Q = E / (1 - nu * nu) * np.array([[1.0, nu, 0.0], [nu, 1.0, 0.0], [0.0, 0.0, (1 - nu) / 2]])
        Q[2, 2] = G
    return Q, _positive(material.get('density_kg_m3'), f'{label} density')


@functools.lru_cache(maxsize=512)
def _rotated_cached(key, angle_deg):
    return rotated(np.array(key).reshape(3, 3), angle_deg)


def rotated(Q, angle_deg):
    """Q̄ of a ply whose fibres are at angle θ from the laminate x axis (span)."""
    c, s = math.cos(math.radians(angle_deg)), math.sin(math.radians(angle_deg))
    T = np.array([[c * c, s * s, 2 * c * s], [s * s, c * c, -2 * c * s], [-c * s, c * s, c * c - s * s]])
    R = np.diag([1.0, 1.0, 2.0])
    return np.linalg.inv(T) @ Q @ R @ T @ np.linalg.inv(R)


class Laminate:
    """Membrane properties of a stack of plies: thickness, A matrix, mass per area, smeared E_x and G_xy."""

    def __init__(self):
        self.A = np.zeros((3, 3))
        self.t = 0.0
        self.mass = 0.0
        self.by_material = {}
        self.layers = []  # (material, angle, thickness, Q in material axes, Q̄, component), outer surface first
        self.densities = []
        self._allowable = None

    def add(self, Q, rho, thickness, angle, material, component=None):
        if thickness <= 0:
            return
        Qbar = _rotated_cached(tuple(Q.ravel()), float(angle))
        self.A += Qbar * thickness
        self.t += thickness
        self.mass += rho * thickness
        self.by_material[material] = self.by_material.get(material, 0.0) + rho * thickness
        self.layers.append((material, float(angle), thickness, Q, Qbar, component))
        self.densities.append(rho)

    def merge(self, other):
        self.A = self.A + other.A
        self.t += other.t
        self.mass += other.mass
        for k, v in other.by_material.items():
            self.by_material[k] = self.by_material.get(k, 0.0) + v
        self.layers += other.layers
        self.densities += other.densities

    def bending_stiffness(self):
        """Reduced bending stiffness D* = D − B A⁻¹ B (N m) about the geometric mid-plane of the stack."""
        B, D = np.zeros((3, 3)), np.zeros((3, 3))
        z = -self.t / 2
        for _, _, thickness, _, Qbar, _ in self.layers:
            z1 = z + thickness
            B += Qbar * (z1**2 - z**2) / 2
            D += Qbar * (z1**3 - z**3) / 3
            z = z1
        return D - B @ np.linalg.solve(self.A, B)

    def allowable_strains(self, strengths):
        """Span strain at first-ply failure (Tsai–Wu) in tension and compression: {'tension': (strain, material, angle), …}."""
        if self._allowable is not None:
            return self._allowable
        a = np.linalg.inv(self.A)
        eps0 = a[:, 0] / a[0, 0]  # mid-plane strains (ε_x, ε_y, γ_xy) for a unit ε_x under N_x alone
        out = {'tension': (math.inf, None, None), 'compression': (math.inf, None, None)}
        for material, angle, _, Q, _, _ in self.layers:
            s = strengths.get(material)
            if not s:
                continue
            c, n = math.cos(math.radians(angle)), math.sin(math.radians(angle))
            e1 = c * c * eps0[0] + n * n * eps0[1] + c * n * eps0[2]
            e2 = n * n * eps0[0] + c * c * eps0[1] - c * n * eps0[2]
            g12 = -2 * c * n * eps0[0] + 2 * c * n * eps0[1] + (c * c - n * n) * eps0[2]
            sigma = Q @ np.array([e1, e2, g12])
            for sign, mode in ((1.0, 'tension'), (-1.0, 'compression')):
                ratio = _tsai_wu_ratio(sign * sigma, s)
                if ratio < out[mode][0]:
                    out[mode] = (ratio, material, angle)
        self._allowable = out
        return out

    def wall(self):
        """Smeared wall: thickness t, E (span), G (in-plane shear), density, mass per area by material."""
        if self.t <= 0:
            return None
        a = np.linalg.inv(self.A)
        return {'t': self.t, 'E': 1.0 / (self.t * a[0, 0]), 'G': 1.0 / (self.t * a[2, 2]), 'rho': self.mass / self.t,
                'materials': dict(self.by_material), 'laminate': self, **self.depths()}

    def depths(self):
        """Depth below the outer surface of the axial-stiffness centroid (Q̄₁₁-weighted) and of the mass centroid of the stack."""
        z, stiff, mass, sk, sm = 0.0, 0.0, 0.0, 0.0, 0.0
        for (_, _, thickness, _, Qbar, _), rho in zip(self.layers, self.densities):
            middle = z + thickness / 2
            stiff += Qbar[0, 0] * thickness * middle
            sk += Qbar[0, 0] * thickness
            mass += rho * thickness * middle
            sm += rho * thickness
            z += thickness
        return {'depth': stiff / sk if sk > 0 else self.t / 2, 'mass_depth': mass / sm if sm > 0 else self.t / 2}


def _tsai_wu_ratio(sigma, s):
    """Load factor λ at which the stress state λ σ (σ₁, σ₂, τ₁₂) reaches the Tsai–Wu envelope."""
    Xt, Xc, S = s['Xt_pa'], s['Xc_pa'], s['S12_pa']
    Yt, Yc = s.get('Yt_pa', Xt), s.get('Yc_pa', Xc)
    F1, F2 = 1 / Xt - 1 / Xc, 1 / Yt - 1 / Yc
    F11, F22, F66 = 1 / (Xt * Xc), 1 / (Yt * Yc), 1 / S**2
    F12 = -0.5 * math.sqrt(F11 * F22)
    s1, s2, s6 = sigma
    quad = F11 * s1 * s1 + F22 * s2 * s2 + F66 * s6 * s6 + 2 * F12 * s1 * s2
    lin = F1 * s1 + F2 * s2
    if quad <= 0:
        return math.inf if lin <= 0 else 1 / lin
    return (-lin + math.sqrt(lin * lin + 4 * quad)) / (2 * quad)


def _at(value, x, label):
    """A number, or a table [[span fraction, value], …] interpolated at x."""
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return float(value)
    if isinstance(value, list) and value and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in value):
        xs, ys = zip(*value)
        if any(b <= a for a, b in zip(xs, xs[1:])):
            raise LayupError(f'{label}: span fractions in the table must increase')
        return float(np.interp(x, xs, ys))
    raise LayupError(f'{label} must be a number or a table [[span fraction, value], …]')


class Layup:
    """A validated composite layup that answers: which laminate is at (span, chord position, surface)?"""

    def __init__(self, config):
        materials = {**LIBRARY, **(config.get('materials') or {})}
        self.materials = materials
        self.plies = {}
        for name, item in materials.items():
            if not isinstance(item, dict):
                raise LayupError(f'Material {name} must be an object')
            self.plies[name] = stiffness(item, f'Material {name}')
        self.strengths = {}
        for name, item in materials.items():
            given = {k: item[k] for k in STRENGTHS if item.get(k) is not None}
            if not given:
                continue
            missing = [k for k in (('Xt_pa', 'Xc_pa', 'S12_pa') + (('Yt_pa', 'Yc_pa') if 'E1_pa' in item else ())) if k not in given]
            if missing:
                raise LayupError(f'Material {name}: strength data needs {", ".join(missing)}')
            self.strengths[name] = {k: _positive(v, f'Material {name} {k}') for k, v in given.items()}
        self.components = [self._component(c, i) for i, c in enumerate(config.get('components') or [])]
        if not self.components:
            raise LayupError('The composite layup needs at least one component (e.g. the shell)')
        self.webs = [self._web(w, i) for i, w in enumerate(config.get('shear_webs') or [])]

    def _plies(self, plies, label):
        if not isinstance(plies, list) or not plies:
            raise LayupError(f'{label}: give at least one ply')
        out = []
        for k, ply in enumerate(plies):
            name = ply.get('material')
            if name not in self.plies:
                raise LayupError(f'{label} ply {k + 1}: unknown material {name!r}')
            count = ply.get('count', 1)
            if type(count) is not int or count < 1:
                raise LayupError(f'{label} ply {k + 1}: count must be a positive integer')
            thickness = ply.get('thickness_m')
            if isinstance(thickness, list):
                _at(thickness, 0.0, f'{label} ply {k + 1} thickness')
            else:
                _positive(thickness, f'{label} ply {k + 1} thickness', allow_zero=True)
            out.append({'material': name, 'thickness_m': thickness, 'angle_deg': float(ply.get('angle_deg', 0.0)), 'count': count})
        return out

    def _span(self, item, label):
        a, b = float(item.get('span_start', 0.0)), float(item.get('span_end', 1.0))
        if not 0 <= a < b <= 1:
            raise LayupError(f'{label}: span_start < span_end within 0–1')
        return a, b

    def _component(self, item, index):
        label = f'Component {item.get("name") or index + 1}'
        region = item.get('region', 'other')
        if region not in REGIONS:
            raise LayupError(f'{label}: region must be one of {", ".join(REGIONS)}')
        surface = item.get('surface', 'both')
        if surface not in SURFACES:
            raise LayupError(f'{label}: surface must be both, upper or lower')
        has_centre = item.get('centre') is not None
        if not has_centre and item.get('chord_start') is None and item.get('chord_end') is None and region != 'shell':
            raise LayupError(f'{label}: give chord_start/chord_end or centre with width (or width_m)')
        if has_centre and item.get('width') is None and item.get('width_m') is None:
            raise LayupError(f'{label}: a centre needs width (chord fraction) or width_m')
        return {'name': item.get('name') or f'component {index + 1}', 'region': region, 'surface': surface, 'span': self._span(item, label),
                'chord_start': item.get('chord_start'), 'chord_end': item.get('chord_end'), 'centre': item.get('centre'),
                'width': item.get('width'), 'width_m': item.get('width_m'), 'scale': item.get('thickness_scale', 1.0),
                'plies': self._plies(item.get('plies'), label), 'label': label}

    def _web(self, item, index):
        label = f'Shear web {item.get("name") or index + 1}'
        if item.get('position') is None:
            raise LayupError(f'{label}: give the chordwise position')
        return {'name': item.get('name') or f'web {index + 1}', 'position': item['position'], 'span': self._span(item, label),
                'scale': item.get('thickness_scale', 1.0), 'plies': self._plies(item.get('plies'), label), 'label': label}

    def _interval(self, c, x, chord):
        if c['centre'] is not None:
            centre = _at(c['centre'], x, f'{c["label"]} centre')
            width = _at(c['width_m'], x, f'{c["label"]} width_m') / chord if c['width_m'] is not None else _at(c['width'], x, f'{c["label"]} width')
            return centre - width / 2, centre + width / 2
        start = _at(c['chord_start'], x, f'{c["label"]} chord_start') if c['chord_start'] is not None else 0.0
        end = _at(c['chord_end'], x, f'{c["label"]} chord_end') if c['chord_end'] is not None else 1.0
        return start, end

    def _stack(self, laminate, item, x):
        scale = _at(item['scale'], x, f'{item["label"]} thickness_scale')
        for ply in item['plies']:
            Q, rho = self.plies[ply['material']]
            thickness = _at(ply['thickness_m'], x, f'{item["label"]} ply thickness') * scale
            for _ in range(ply['count']):
                laminate.add(Q, rho, thickness, ply['angle_deg'], ply['material'], item['name'])

    def thickness(self, item, x):
        """Total laminate thickness of a component or web at span fraction x (0 outside its span)."""
        if not item['span'][0] <= x <= item['span'][1]:
            return 0.0
        scale = _at(item['scale'], x, f'{item["label"]} thickness_scale')
        return sum(_at(p['thickness_m'], x, f'{item["label"]} ply thickness') * p['count'] for p in item['plies']) * max(scale, 0.0)

    def interval(self, item, x, chord):
        return self._interval(item, x, chord)

    def station(self, x, chord):
        """Region function region(y, surface) → wall for the station at span fraction x, plus the webs there."""
        active = []
        for c in self.components:
            if c['span'][0] <= x <= c['span'][1]:
                own = Laminate()
                self._stack(own, c, x)
                active.append((c, self._interval(c, x, chord), own))
        cache = {}

        def region(y, surface):
            if surface == 'te':
                surface = 'both'
            y = min(max(y, 0.0), 1.0)  # cambered noses reach slightly ahead of the chord origin
            key = (tuple(c['name'] for c, (a, b), _ in active if a - 1e-12 <= y <= b + 1e-12), surface)
            if key in cache:
                return cache[key]
            laminate = Laminate()
            names = []
            for c, (a, b), own in active:
                if a - 1e-12 <= y <= b + 1e-12 and (c['surface'] == 'both' or surface == 'both' or c['surface'] == surface):
                    laminate.merge(own)
                    names.append(c['name'])
            wall = laminate.wall()
            if wall is None:
                raise LayupError(f'No laminate at span {x:.3f}, chord {y:.3f} ({surface} surface): add a shell component covering it')
            wall['components'] = names
            cache[key] = wall
            return wall
        webs = []
        for w in self.webs:
            if w['span'][0] <= x <= w['span'][1]:
                laminate = Laminate()
                self._stack(laminate, w, x)
                wall = laminate.wall()
                if wall:
                    webs.append({'position': _at(w['position'], x, f'{w["label"]} position'), 'E_pa': wall['E'], 'G_pa': wall['G'],
                                 'density_kg_m3': wall['rho'], 'thickness_m': wall['t'], 'name': w['name'], 'materials': wall['materials']})
        return region, webs


def _ply(material, thickness, count=1, angle=0.0):
    return {'material': material, 'thickness_m': thickness, 'angle_deg': angle, 'count': count}


SKIN_TAPER = [[0.0, 2.0], [0.2, 1.0], [1.0, 0.6]]
CORE_TAPER = [[0.0, 1.0], [1.0, 0.4]]

# Building blocks of a blade laminate, offered by "+ Component" (each a complete, editable starting point).
COMPONENTS = {
    'skin': {'name': 'Outer skin', 'region': 'shell', 'surface': 'both', 'plies': [_ply('glass_triax', 0.001, 2)], 'thickness_scale': SKIN_TAPER},
    'spar_cap': {'name': 'Spar cap', 'region': 'spar_cap', 'surface': 'both', 'centre': 0.3, 'width': 0.2, 'span_start': 0.0, 'span_end': 0.98,
                 'plies': [_ply('glass_ud', 0.001, 20)], 'thickness_scale': [[0.0, 0.4], [0.15, 1.0], [0.6, 0.7], [1.0, 0.2]]},
    'le_reinforcement': {'name': 'LE reinforcement', 'region': 'le_reinforcement', 'surface': 'both', 'chord_start': 0.0, 'chord_end': 0.05,
                         'plies': [_ply('glass_ud', 0.001, 2)]},
    'te_reinforcement': {'name': 'TE reinforcement', 'region': 'te_reinforcement', 'surface': 'both', 'chord_start': 0.85, 'chord_end': 1.0,
                         'span_start': 0.05, 'span_end': 0.9, 'plies': [_ply('glass_ud', 0.001, 4)]},
    'le_panel': {'name': 'LE panel (foam)', 'region': 'core', 'surface': 'both', 'chord_start': 0.05, 'chord_end': 0.2,
                 'plies': [_ply('foam', 0.01)], 'thickness_scale': CORE_TAPER},
    'te_panel': {'name': 'TE panel (balsa)', 'region': 'core', 'surface': 'both', 'chord_start': 0.4, 'chord_end': 0.85,
                 'plies': [_ply('balsa', 0.015)], 'thickness_scale': CORE_TAPER},
    'inner_skin': {'name': 'Inner skin', 'region': 'shell', 'surface': 'both', 'plies': [_ply('glass_triax', 0.001)], 'thickness_scale': SKIN_TAPER},
    'root_buildup': {'name': 'Root build-up', 'region': 'root_buildup', 'surface': 'both', 'chord_start': 0.0, 'chord_end': 1.0,
                     'span_start': 0.0, 'span_end': 0.15,
                     'plies': [_ply('glass_triax', 0.001, 6)], 'thickness_scale': [[0.0, 1.0], [0.05, 0.6], [0.15, 0.0]]},
    'le_bond': {'name': 'LE bond line', 'region': 'adhesive', 'surface': 'both', 'chord_start': 0.0, 'chord_end': 0.02,
                'span_start': 0.0, 'span_end': 0.98, 'plies': [_ply('adhesive', 0.003)]},
    'te_bond': {'name': 'TE bond line', 'region': 'adhesive', 'surface': 'both', 'chord_start': 0.97, 'chord_end': 1.0,
                'span_start': 0.02, 'span_end': 0.98, 'plies': [_ply('adhesive', 0.005)]},
    'gelcoat': {'name': 'Gelcoat', 'region': 'shell', 'surface': 'both', 'plies': [_ply('gelcoat', 0.0005)]},
}
WEB = {'name': 'web', 'position': 0.3, 'span_start': 0.05, 'span_end': 0.95,
       'plies': [_ply('glass_biax', 0.002), _ply('foam', 0.01), _ply('glass_biax', 0.002)]}


def _component(key, **changes):
    import copy
    return {**copy.deepcopy(COMPONENTS[key]), **changes}


def _web(name, position, **changes):
    import copy
    return {**copy.deepcopy(WEB), 'name': name, 'position': position, **changes}


def default_composite():
    """A complete starting layup, outer surface first: gelcoat, outer triax skin, spar caps,
    root build-up, LE/TE reinforcements, sandwich panels (foam at the nose, balsa aft), inner skin, LE/TE bond lines, two shear webs."""
    keys = ('gelcoat', 'skin', 'spar_cap', 'root_buildup', 'le_reinforcement', 'te_reinforcement', 'le_panel', 'te_panel', 'inner_skin',
            'le_bond', 'te_bond')
    return {'materials': {}, 'components': [_component(k) for k in keys],
            'shear_webs': [_web('front web', 0.2), _web('rear web', 0.4)]}


def _preset_carbon():
    out = default_composite()
    for c in out['components']:
        if c['region'] == 'spar_cap':
            c.update(name='Spar cap (carbon)', width=0.16, plies=[_ply('carbon_ud', 0.001, 8)])
    out['shear_webs'] = [_web('front web', 0.22), _web('rear web', 0.38)]
    return out


def _preset_three_webs():
    out = default_composite()
    for c in out['components']:
        if c['name'] == 'TE panel (balsa)':
            c['chord_end'] = 0.6
    te = out['components'].index(next(c for c in out['components'] if c['name'] == 'TE panel (balsa)'))
    out['components'].insert(te + 1, _component('te_panel', name='Aft TE panel (foam)', chord_start=0.6, chord_end=0.85,
                                                plies=[_ply('foam', 0.012)]))
    out['shear_webs'].append(_web('trailing-edge web', 0.6, span_start=0.1, span_end=0.75))
    return out


def _preset_single_web():
    out = default_composite()
    for c in out['components']:
        if c['region'] == 'spar_cap':
            c.update(centre=0.3, width=0.12)
        if c['name'] == 'LE panel (foam)':
            c['chord_end'] = 0.24
        if c['name'] == 'TE panel (balsa)':
            c['chord_start'] = 0.36
    out['shear_webs'] = [_web('box web', 0.3, plies=[_ply('glass_biax', 0.003), _ply('foam', 0.012), _ply('glass_biax', 0.003)])]
    return out


PRESETS = {
    'glass_two_webs': ('Glass, two webs', 'Glass spar caps between two webs, foam and balsa sandwich panels', default_composite),
    'carbon_caps': ('Carbon spar caps', 'Narrower pultruded carbon caps, fewer plies, glass shell', _preset_carbon),
    'three_webs': ('Three webs (large blade)', 'Extra trailing-edge web over the inner span, split aft panel', _preset_three_webs),
    'single_web': ('Single web (small blade)', 'One web in the middle of a narrow spar cap', _preset_single_web),
}


def presets():
    return [{'id': key, 'label': label, 'description': text, 'composite': build()} for key, (label, text, build) in PRESETS.items()]


def catalogue():
    """What an editor needs: materials, component templates, a web template and the presets."""
    import copy
    return {'materials': copy.deepcopy(LIBRARY), 'components': copy.deepcopy(COMPONENTS), 'web': copy.deepcopy(WEB), 'presets': presets(),
            'regions': list(REGIONS)}
