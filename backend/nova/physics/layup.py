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
vary along the span) over a spanwise interval.
"""
import functools
import math

import numpy as np


class LayupError(ValueError):
    pass


# Typical starting values (orders of magnitude of published reference-blade data); replace with the actual material data.
LIBRARY = {
    'glass_ud': {'E1_pa': 4.16e10, 'E2_pa': 1.49e10, 'G12_pa': 5.05e9, 'nu12': 0.28, 'density_kg_m3': 1940.0,
                 'label': 'E-glass unidirectional (epoxy)'},
    'glass_biax': {'E1_pa': 1.36e10, 'E2_pa': 1.33e10, 'G12_pa': 1.18e10, 'nu12': 0.49, 'density_kg_m3': 1940.0,
                   'label': 'E-glass biaxial ±45° (smeared)'},
    'glass_triax': {'E1_pa': 2.8e10, 'E2_pa': 1.4e10, 'G12_pa': 7.2e9, 'nu12': 0.39, 'density_kg_m3': 1940.0,
                    'label': 'E-glass triaxial 0/±45° (smeared)'},
    'carbon_ud': {'E1_pa': 1.145e11, 'E2_pa': 8.39e9, 'G12_pa': 5.99e9, 'nu12': 0.27, 'density_kg_m3': 1220.0,
                  'label': 'Carbon unidirectional (pultruded)'},
    'balsa': {'E_pa': 5.0e7, 'G_pa': 1.5e8, 'density_kg_m3': 150.0, 'label': 'End-grain balsa core'},
    'foam': {'E_pa': 1.3e8, 'G_pa': 5.0e7, 'density_kg_m3': 130.0, 'label': 'PVC foam core'},
    'gelcoat': {'E_pa': 3.44e9, 'G_pa': 1.38e9, 'density_kg_m3': 1235.0, 'label': 'Gelcoat'},
    'resin': {'E_pa': 3.0e9, 'G_pa': 1.1e9, 'density_kg_m3': 1150.0, 'label': 'Epoxy resin'},
}
REGIONS = ('shell', 'spar_cap', 'le_reinforcement', 'te_reinforcement', 'core', 'other')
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

    def add(self, Q, rho, thickness, angle, material):
        if thickness <= 0:
            return
        self.A += _rotated_cached(tuple(Q.ravel()), float(angle)) * thickness
        self.t += thickness
        self.mass += rho * thickness
        self.by_material[material] = self.by_material.get(material, 0.0) + rho * thickness

    def merge(self, other):
        self.A = self.A + other.A
        self.t += other.t
        self.mass += other.mass
        for k, v in other.by_material.items():
            self.by_material[k] = self.by_material.get(k, 0.0) + v

    def wall(self):
        """Smeared wall: thickness t, E (span), G (in-plane shear), density, mass per area by material."""
        if self.t <= 0:
            return None
        a = np.linalg.inv(self.A)
        return {'t': self.t, 'E': 1.0 / (self.t * a[0, 0]), 'G': 1.0 / (self.t * a[2, 2]), 'rho': self.mass / self.t,
                'materials': dict(self.by_material)}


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
                laminate.add(Q, rho, thickness, ply['angle_deg'], ply['material'])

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


def default_composite():
    """A complete starting layup (gelcoat, triax skins, spar caps, LE/TE reinforcements, sandwich panels, two webs)."""
    return {
        'materials': {},
        'components': [
            {'name': 'gelcoat', 'region': 'shell', 'surface': 'both', 'plies': [{'material': 'gelcoat', 'thickness_m': 0.0005, 'angle_deg': 0.0}]},
            {'name': 'skin', 'region': 'shell', 'surface': 'both',
             'plies': [{'material': 'glass_triax', 'thickness_m': 0.002, 'angle_deg': 0.0}],
             'thickness_scale': [[0.0, 2.0], [0.2, 1.0], [1.0, 0.6]]},
            {'name': 'spar cap', 'region': 'spar_cap', 'surface': 'both', 'centre': 0.3, 'width': 0.2, 'span_start': 0.0, 'span_end': 0.98,
             'plies': [{'material': 'glass_ud', 'thickness_m': 0.001, 'angle_deg': 0.0, 'count': 20}],
             'thickness_scale': [[0.0, 0.4], [0.15, 1.0], [0.6, 0.7], [1.0, 0.2]]},
            {'name': 'LE reinforcement', 'region': 'le_reinforcement', 'surface': 'both', 'chord_start': 0.0, 'chord_end': 0.05,
             'plies': [{'material': 'glass_ud', 'thickness_m': 0.001, 'angle_deg': 0.0, 'count': 2}]},
            {'name': 'TE reinforcement', 'region': 'te_reinforcement', 'surface': 'both', 'chord_start': 0.85, 'chord_end': 1.0,
             'span_start': 0.05, 'span_end': 0.9, 'plies': [{'material': 'glass_ud', 'thickness_m': 0.001, 'angle_deg': 0.0, 'count': 4}]},
            {'name': 'LE panel core', 'region': 'core', 'surface': 'both', 'chord_start': 0.05, 'chord_end': 0.2,
             'plies': [{'material': 'foam', 'thickness_m': 0.01, 'angle_deg': 0.0}], 'thickness_scale': [[0.0, 1.0], [1.0, 0.4]]},
            {'name': 'TE panel core', 'region': 'core', 'surface': 'both', 'chord_start': 0.4, 'chord_end': 0.85,
             'plies': [{'material': 'balsa', 'thickness_m': 0.015, 'angle_deg': 0.0}], 'thickness_scale': [[0.0, 1.0], [1.0, 0.4]]},
        ],
        'shear_webs': [
            {'name': 'front web', 'position': 0.2, 'span_start': 0.05, 'span_end': 0.95,
             'plies': [{'material': 'glass_biax', 'thickness_m': 0.002, 'angle_deg': 0.0},
                       {'material': 'foam', 'thickness_m': 0.01, 'angle_deg': 0.0},
                       {'material': 'glass_biax', 'thickness_m': 0.002, 'angle_deg': 0.0}]},
            {'name': 'rear web', 'position': 0.4, 'span_start': 0.05, 'span_end': 0.95,
             'plies': [{'material': 'glass_biax', 'thickness_m': 0.002, 'angle_deg': 0.0},
                       {'material': 'foam', 'thickness_m': 0.01, 'angle_deg': 0.0},
                       {'material': 'glass_biax', 'thickness_m': 0.002, 'angle_deg': 0.0}]},
        ],
    }
