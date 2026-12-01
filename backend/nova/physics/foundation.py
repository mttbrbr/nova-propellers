"""Foundation flexibility at the tower base: lumped springs or an embedded pile on a Winkler soil.

The tower beam (x up, y side-to-side, z fore-aft) is clamped at its base unless a foundation is given. A
foundation replaces the clamp with a 6×6 stiffness (and optionally mass) on the base node.

Lateral–rocking convention (both directions): a horizontal force H and an overturning moment M at the base,
the base displacement u and the tilt θ of the tower axis towards +u, are related by

    [H]   [K_L   K_LR] [u]
    [M] = [K_LR  K_R ] [θ]

For a pile the cross term K_LR is negative: a head force tilts the head towards the load. In the beam's degrees of
freedom the fore-aft tilt is −θ_y (u_z' = −θ_y) and the side-to-side tilt is +θ_z (u_y' = θ_z).

Embedded pile: a tubular steel beam of length `embedment_m` under the base, on lateral Winkler springs of modulus
k(z) = k₀ + n_h·z (N/m per m of pile, z the depth below the base), free at the toe in bending and supported
rigidly there axially and in torsion. Its stiffness and mass are condensed statically onto the head (Guyan): the
stiffness condensation is exact, the mass one is the usual low-frequency approximation. Not modelled: soil
damping and soil mass, non-linear p–y behaviour, water and hydrodynamic added mass.
"""
import math

import numpy as np

from . import modal

POISSON = 0.3
TUBE_SHEAR_FACTOR = 0.5
ELEMENTS = 16
FIELDS = {
    'springs': {'lateral_stiffness_n_m': 'positive', 'rocking_stiffness_nm_rad': 'positive', 'coupling_n': 'any',
                'vertical_stiffness_n_m': 'non_negative', 'torsional_stiffness_nm_rad': 'non_negative',
                'mass_kg': 'non_negative', 'rocking_inertia_kg_m2': 'non_negative'},
    'pile': {'embedment_m': 'positive', 'diameter_m': 'positive', 'wall_thickness_m': 'positive',
             'youngs_modulus_pa': 'positive', 'density_kg_m3': 'positive', 'soil_modulus_n_m2': 'non_negative',
             'soil_gradient_n_m3': 'non_negative'},
}
PILE_DEFAULTS = {'youngs_modulus_pa': 2.1e11, 'density_kg_m3': 7850.0, 'soil_modulus_n_m2': 0.0}
MODELS = ('clamped', 'springs', 'pile')


class FoundationError(ValueError):
    pass


def record(config):
    """Validated foundation record from a tower block's `foundation` field, or None for a clamped base."""
    if not config:
        return None
    if not isinstance(config, dict):
        raise FoundationError('foundation must be an object')
    model = config.get('model', 'clamped')
    if model not in MODELS:
        raise FoundationError(f'foundation.model must be one of {", ".join(MODELS)}')
    if model == 'clamped':
        return None
    fields = FIELDS[model]
    extra = set(config) - set(fields) - {'model'}
    if extra:
        raise FoundationError(f'foundation: unsupported fields {", ".join(sorted(extra))}')
    out = {'model': model}
    values = {**(PILE_DEFAULTS if model == 'pile' else {}), **{k: v for k, v in config.items() if k != 'model'}}
    for name, rule in fields.items():
        value = values.get(name)
        if value is None:
            if rule == 'positive':
                raise FoundationError(f'foundation.{name} is required')
            continue
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
            raise FoundationError(f'foundation.{name} must be a finite number')
        if (rule == 'positive' and value <= 0) or (rule == 'non_negative' and value < 0):
            raise FoundationError(f'foundation.{name} must be {"positive" if rule == "positive" else "zero or positive"}')
        out[name] = float(value)
    if model == 'springs' and out.get('coupling_n', 0.0) ** 2 >= out['lateral_stiffness_n_m'] * out['rocking_stiffness_nm_rad']:
        raise FoundationError('foundation: K_LR² must be less than K_L·K_R (the spring matrix must be positive definite)')
    if model == 'pile':
        if 2 * out['wall_thickness_m'] >= out['diameter_m']:
            raise FoundationError('foundation.wall_thickness_m must be less than half the diameter')
        if out['soil_modulus_n_m2'] <= 0 and out.get('soil_gradient_n_m3', 0.0) <= 0:
            raise FoundationError('foundation: give the soil modulus, its gradient with depth, or both')
    return out


def lateral_rocking(K_L, K_R, K_LR, vertical=0.0, torsional=0.0):
    """6×6 base stiffness in the beam's degrees of freedom (u_x, u_y, u_z, θ_x, θ_y, θ_z) from the
    lateral–rocking matrix of the module docstring, equal in both directions. Zero vertical or torsional
    stiffness leaves that motion rigid."""
    K = np.zeros((6, 6))
    K[0, 0], K[3, 3] = vertical, torsional
    K[1, 1] = K[2, 2] = K_L
    K[4, 4] = K[5, 5] = K_R
    K[1, 5] = K[5, 1] = K_LR     # side-to-side: θ = +θ_z
    K[2, 4] = K[4, 2] = -K_LR    # fore-aft: θ = −θ_y
    return K


def pile_beam(pile):
    """The embedded pile as a beam from the toe (x = 0) to the head (x = 1), with its Winkler springs added."""
    d, t, E, rho = pile['diameter_m'], pile['wall_thickness_m'], pile['youngs_modulus_pa'], pile['density_kg_m3']
    length = pile['embedment_m']
    area = math.pi / 4 * (d**2 - (d - 2 * t) ** 2)
    inertia = math.pi / 64 * (d**4 - (d - 2 * t) ** 4)
    G = E / (2 * (1 + POISSON))
    x = np.linspace(0.0, 1.0, ELEMENTS + 1)
    ones = np.ones_like(x)
    sections = modal.Sections(x, mass=rho * area * ones, ei_out=E * inertia * ones, ei_in=E * inertia * ones,
                              ea=E * area * ones, gj=G * 2 * inertia * ones, ga_in=TUBE_SHEAR_FACTOR * G * area * ones,
                              ga_out=TUBE_SHEAR_FACTOR * G * area * ones, i_torsion=rho * 2 * inertia * ones,
                              i_out=rho * inertia * ones, i_in=rho * inertia * ones)
    beam = modal.Beam(sections, length, elements=ELEMENTS)
    k0, nh = pile.get('soil_modulus_n_m2', 0.0), pile.get('soil_gradient_n_m3', 0.0)
    xi, w = np.polynomial.legendre.leggauss(beam.order + 2)
    n, _ = modal._lagrange(beam.ref, xi)
    for e in range(beam.elements):
        a, b = beam.edges[e], beam.edges[e + 1]
        jac = (b - a) * length / 2
        dofs = beam._element_dofs(e)
        for g in range(len(xi)):
            depth = (1.0 - (a + (xi[g] + 1) / 2 * (b - a))) * length
            k = k0 + nh * depth
            N = np.kron(n[g], np.eye(6))
            lateral = np.zeros((6, 6))
            lateral[1, 1] = lateral[2, 2] = k
            beam.K[np.ix_(dofs, dofs)] += N.T @ lateral @ N * w[g] * jac
    # toe: axial and torsional support (end bearing, shaft friction) taken as rigid
    beam.K[0, 0] += beam.penalty * length
    beam.K[3, 3] += beam.penalty * length**3
    return beam


def pile_head(pile):
    """Head stiffness and Guyan mass (6×6, beam degrees of freedom) of an embedded pile."""
    beam = pile_beam(pile)
    head = np.arange(beam.size - 6, beam.size)
    inner = np.arange(beam.size - 6)
    K, M = beam.K, beam.M
    Kii = K[np.ix_(inner, inner)]
    Kih = K[np.ix_(inner, head)]
    X = -np.linalg.solve(Kii, Kih)
    T = np.vstack([X, np.eye(6)])
    order = np.concatenate([inner, head])
    Kc = T.T @ K[np.ix_(order, order)] @ T
    Mc = T.T @ M[np.ix_(order, order)] @ T
    return (Kc + Kc.T) / 2, (Mc + Mc.T) / 2


def matrices(foundation):
    """(stiffness 6×6, mass 6×6 or None) of a validated foundation record."""
    if foundation['model'] == 'springs':
        K = lateral_rocking(foundation['lateral_stiffness_n_m'], foundation['rocking_stiffness_nm_rad'],
                            foundation.get('coupling_n', 0.0), foundation.get('vertical_stiffness_n_m', 0.0),
                            foundation.get('torsional_stiffness_nm_rad', 0.0))
        m, J = foundation.get('mass_kg', 0.0), foundation.get('rocking_inertia_kg_m2', 0.0)
        M = np.diag([m, m, m, 0.0, J, J]) if (m or J) else None
        return K, M
    if foundation['model'] == 'pile':
        return pile_head(foundation)
    raise FoundationError(f'Unknown foundation model {foundation["model"]}')


def support(beam, foundation):
    K, M = matrices(foundation)
    beam.set_base(K, M)


def summary(foundation):
    """K_L, K_R, K_LR (fore-aft, in the convention of the module docstring) and the condensed mass."""
    K, M = matrices(foundation)
    return {'lateral_stiffness_n_m': float(K[2, 2]), 'rocking_stiffness_nm_rad': float(K[4, 4]),
            'coupling_n': float(-K[2, 4]), 'mass_kg': float(M[2, 2]) if M is not None else 0.0}
