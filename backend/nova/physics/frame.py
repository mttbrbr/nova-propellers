"""Space-frame finite elements for the structure of a multirotor: free-free modes of the whole vehicle.

Euler–Bernoulli frame elements of twelve degrees of freedom (axial, torsion and bending in two planes) with their
consistent mass matrices, as in J. S. Przemieniecki, *Theory of Matrix Structural Analysis* (1968), §5.6 and §11.3.
Bodies that do not deform (the central body, the motor on its mount) are rigid constraints: the degrees of freedom of a
slave node follow those of its master, u_s = u_m + θ_m × (x_s − x_m), θ_s = θ_m. Point masses with their inertia
tensors sit at nodes. The generalised eigenproblem K φ = ω² M φ of the free vehicle has six rigid-body modes, which are
dropped; the elastic modes are classified by the strain energy of their elements (axial, torsion, bending about each
section axis) and by the pattern of the arm tips (collective, when every tip moves the same way).

`multirotor` builds the vehicle: a rigid central body (mass and inertia of everything but the arms, motors and
propellers) with the arms clamped into it at a root radius, each arm a uniform round tube to the motor axis, the motor
and propeller a rigid mass whose centre sits above the arm. Gyroscopic coupling of the turning propellers and the
flexibility of the central plate are not modelled.
"""
import math

import numpy as np
from scipy.linalg import eigh


class FrameError(ValueError):
    pass


def tube_section(outer_diameter_m, wall_m):
    """Area, second moment (each axis) and torsion constant of a round tube."""
    D, t = float(outer_diameter_m), float(wall_m)
    if not 0 < t < D / 2:
        raise FrameError('Tube: 0 < wall < radius')
    d = D - 2 * t
    area = math.pi * (D**2 - d**2) / 4
    second = math.pi * (D**4 - d**4) / 64
    return area, second, 2 * second


def element_matrices(length, E, G, A, Iy, Iz, J, rho):
    """Local stiffness and consistent mass (12 × 12) of a frame element along x; v bends with Iz, w with Iy."""
    L = float(length)
    k = np.zeros((12, 12))
    k[0, 0] = k[6, 6] = E * A / L
    k[0, 6] = -E * A / L
    k[3, 3] = k[9, 9] = G * J / L
    k[3, 9] = -G * J / L
    a, b, c, d = 12 * E * Iz / L**3, 6 * E * Iz / L**2, 4 * E * Iz / L, 2 * E * Iz / L
    k[1, 1] = k[7, 7] = a
    k[1, 7] = -a
    k[1, 5] = k[1, 11] = b
    k[5, 7] = k[7, 11] = -b
    k[5, 5] = k[11, 11] = c
    k[5, 11] = d
    a, b, c, d = 12 * E * Iy / L**3, 6 * E * Iy / L**2, 4 * E * Iy / L, 2 * E * Iy / L
    k[2, 2] = k[8, 8] = a
    k[2, 8] = -a
    k[2, 4] = k[2, 10] = -b
    k[4, 8] = k[8, 10] = b
    k[4, 4] = k[10, 10] = c
    k[4, 10] = d
    k = np.triu(k) + np.triu(k, 1).T
    m = np.zeros((12, 12))
    f = rho * A * L / 420
    m[0, 0] = m[6, 6] = 140 * f
    m[0, 6] = 70 * f
    ip = rho * (Iy + Iz) * L
    m[3, 3] = m[9, 9] = ip / 3
    m[3, 9] = ip / 6
    m[1, 1] = m[7, 7] = 156 * f
    m[1, 5] = 22 * L * f
    m[1, 7] = 54 * f
    m[1, 11] = -13 * L * f
    m[5, 5] = m[11, 11] = 4 * L**2 * f
    m[5, 7] = 13 * L * f
    m[5, 11] = -3 * L**2 * f
    m[7, 11] = -22 * L * f
    m[2, 2] = m[8, 8] = 156 * f
    m[2, 4] = -22 * L * f
    m[2, 8] = 54 * f
    m[2, 10] = 13 * L * f
    m[4, 4] = m[10, 10] = 4 * L**2 * f
    m[4, 8] = -13 * L * f
    m[4, 10] = -3 * L**2 * f
    m[8, 10] = 22 * L * f
    m = np.triu(m) + np.triu(m, 1).T
    return k, m


def _axes(p, q):
    """Element axes: x along the element, y toward global z (vertical) where possible, z = x × y."""
    e1 = (q - p) / np.linalg.norm(q - p)
    ref = np.array([0.0, 0.0, 1.0]) if abs(e1[2]) < 0.9 else np.array([1.0, 0.0, 0.0])
    e2 = ref - np.dot(ref, e1) * e1
    e2 /= np.linalg.norm(e2)
    return np.array([e1, e2, np.cross(e1, e2)])


class Frame:
    """Nodes, elements, point masses and rigid constraints; `modes` solves the free (or supported) structure."""

    def __init__(self):
        self.nodes, self.elements, self.masses, self.rigid, self.fixed = [], [], {}, {}, set()

    def node(self, xyz):
        self.nodes.append(np.asarray(xyz, dtype=float))
        return len(self.nodes) - 1

    def element(self, i, j, E, G, A, Iy, Iz, J, rho, tag=''):
        self.elements.append((i, j, E, G, A, Iy, Iz, J, rho, tag))

    def mass(self, i, m, inertia=None):
        mi, Ii = self.masses.get(i, (0.0, np.zeros((3, 3))))
        self.masses[i] = (mi + float(m), Ii + (np.zeros((3, 3)) if inertia is None else np.asarray(inertia, dtype=float)))

    def tie(self, slave, master):
        self.rigid[slave] = master

    def _assemble(self):
        n = len(self.nodes)
        K, M = np.zeros((6 * n, 6 * n)), np.zeros((6 * n, 6 * n))
        for i, j, E, G, A, Iy, Iz, J, rho, _ in self.elements:
            p, q = self.nodes[i], self.nodes[j]
            k, m = element_matrices(np.linalg.norm(q - p), E, G, A, Iy, Iz, J, rho)
            T = np.kron(np.eye(4), _axes(p, q))
            dofs = np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]
            K[np.ix_(dofs, dofs)] += T.T @ k @ T
            M[np.ix_(dofs, dofs)] += T.T @ m @ T
        for i, (m, inertia) in self.masses.items():
            M[6 * i:6 * i + 3, 6 * i:6 * i + 3] += m * np.eye(3)
            M[6 * i + 3:6 * i + 6, 6 * i + 3:6 * i + 6] += inertia
        return K, M

    def _reduction(self):
        """Matrix from the independent degrees of freedom to all of them (rigid ties and supports)."""
        n = len(self.nodes)
        free = [i for i in range(n) if i not in self.rigid and i not in self.fixed]
        column = {i: 6 * k for k, i in enumerate(free)}
        T = np.zeros((6 * n, 6 * len(free)))
        for i in range(n):
            if i in self.fixed:
                continue
            if i in self.rigid:
                m = self.rigid[i]
                if m in self.rigid:
                    raise FrameError('A rigid tie must point to an independent node')
                if m in self.fixed:
                    continue
                r = self.nodes[i] - self.nodes[m]
                c = column[m]
                T[6 * i:6 * i + 3, c:c + 3] = np.eye(3)
                # u_s = u_m + θ_m × r = u_m − r × θ_m
                T[6 * i:6 * i + 3, c + 3:c + 6] = -np.array([[0, -r[2], r[1]], [r[2], 0, -r[0]], [-r[1], r[0], 0]])
                T[6 * i + 3:6 * i + 6, c + 3:c + 6] = np.eye(3)
            else:
                T[6 * i:6 * i + 6, column[i]:column[i] + 6] = np.eye(6)
        return T

    def modes(self, count=8):
        """Natural frequencies (Hz) and mode shapes (all degrees of freedom) of the elastic modes."""
        K, M = self._assemble()
        T = self._reduction()
        Kr, Mr = T.T @ K @ T, T.T @ M @ T
        w2, vec = eigh(Kr, Mr)
        rigid = 0 if self.fixed else 6
        scale = max(abs(w2[-1]), 1.0)
        start = rigid if rigid else 0
        if rigid and np.any(np.abs(w2[:rigid]) > 1e-6 * scale):
            start = int(np.sum(np.abs(w2) <= 1e-6 * scale))
        w2, vec = w2[start:start + count], vec[:, start:start + count]
        return np.sqrt(np.maximum(w2, 0.0)) / (2 * math.pi), T @ vec

    def strain_energy(self, shape):
        """Strain energy of each element split into axial, torsion, bending with v (about the section z axis) and with
        w (about y), for one mode shape."""
        out = []
        for i, j, E, G, A, Iy, Iz, J, rho, tag in self.elements:
            p, q = self.nodes[i], self.nodes[j]
            k, _ = element_matrices(np.linalg.norm(q - p), E, G, A, Iy, Iz, J, rho)
            T = np.kron(np.eye(4), _axes(p, q))
            u = T @ shape[np.r_[6 * i:6 * i + 6, 6 * j:6 * j + 6]]
            parts = {}
            for name, idx in (('axial', [0, 6]), ('torsion', [3, 9]), ('bending_v', [1, 5, 7, 11]), ('bending_w', [2, 4, 8, 10])):
                sub = np.ix_(idx, idx)
                parts[name] = 0.5 * float(u[idx] @ k[sub] @ u[idx])
            out.append((tag, parts))
        return out


def multirotor(rotor_positions, arm_length_m, tube, body_mass_kg, body_inertia_kg_m2, tip_mass_kg, tip_inertia_kg_m2,
               motor_height_m=0.02, root_radius_m=None, elements_per_arm=12):
    """The vehicle as a frame: rigid body at the origin, one tube arm per distinct rotor position (coaxial rotors share
    an arm and add their masses), the motor and propeller rigid above the arm tip. ``tube`` holds outer_diameter_m,
    wall_m, E_pa, density_kg_m3 and optionally G_pa (default E / 2.6)."""
    try:
        E, rho = float(tube['E_pa']), float(tube['density_kg_m3'])
        A, second, J = tube_section(tube['outer_diameter_m'], tube['wall_m'])
    except (KeyError, TypeError) as exc:
        raise FrameError('Arm tube: outer_diameter_m, wall_m, E_pa and density_kg_m3 are needed') from exc
    G = float(tube.get('G_pa') or E / 2.6)
    if min(E, rho, G) <= 0:
        raise FrameError('The tube needs positive moduli and density')
    L = float(arm_length_m)
    root = float(root_radius_m if root_radius_m is not None else 0.25 * L)
    if not 0 < root < L:
        raise FrameError('The arm root radius must be between zero and the arm length')
    frame = Frame()
    centre = frame.node([0.0, 0.0, 0.0])
    frame.mass(centre, body_mass_kg, np.diag(body_inertia_kg_m2))
    arms = {}
    for p in rotor_positions:
        xy = (round(float(p[0]), 9), round(float(p[1]), 9))
        arms[xy] = arms.get(xy, 0) + 1
    tips = []
    for (x, y), count in arms.items():
        direction = np.array([x, y, 0.0]) / math.hypot(x, y)
        nodes = [frame.node(direction * r) for r in np.linspace(root, L, elements_per_arm + 1)]
        frame.tie(nodes[0], centre)
        for a, b in zip(nodes[:-1], nodes[1:]):
            frame.element(a, b, E, G, A, second, second, J, rho, tag=f'arm {len(tips)}')
        motor = frame.node(direction * L + np.array([0.0, 0.0, float(motor_height_m)]))
        frame.tie(motor, nodes[-1])
        frame.mass(motor, count * tip_mass_kg, count * np.diag(tip_inertia_kg_m2))
        tips.append({'node': nodes[-1], 'direction': direction, 'rotors': count})
    return frame, tips


def classify(frame, tips, shape):
    """Kind of a mode from its strain energy (arm bending out of the rotor plane, in the plane, torsion, axial) and its
    pattern from the arm tips: collective when every tip moves the same way."""
    totals = {'axial': 0.0, 'torsion': 0.0, 'bending_v': 0.0, 'bending_w': 0.0}
    for _, parts in frame.strain_energy(shape):
        for k, v in parts.items():
            totals[k] += v
    dominant = max(totals, key=totals.get)
    total = sum(totals.values()) or 1.0
    kind = {'bending_v': 'arm bending out of plane', 'bending_w': 'arm bending in plane', 'torsion': 'arm torsion',
            'axial': 'arm axial'}[dominant]
    # motion of each tip along the coordinate that the kind moves most
    values = []
    for tip in tips:
        u = shape[6 * tip['node']:6 * tip['node'] + 6]
        d = tip['direction']
        tangent = np.array([-d[1], d[0], 0.0])
        values.append({'arm bending out of plane': u[2], 'arm bending in plane': float(np.dot(u[:3], tangent)),
                       'arm torsion': float(np.dot(u[3:], d)), 'arm axial': float(np.dot(u[:3], d))}[kind])
    values = np.asarray(values)
    big = np.abs(values) > 0.2 * np.max(np.abs(values)) if np.any(values) else np.zeros_like(values, dtype=bool)
    signs = np.sign(values[big])
    pattern = 'collective' if len(signs) and (np.all(signs > 0) or np.all(signs < 0)) and big.sum() == len(values) else 'differential'
    return kind, pattern, totals[dominant] / total
