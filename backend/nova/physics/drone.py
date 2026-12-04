"""Multirotor drones: rotor in forward flight, propulsion chain, vehicle trim, endurance and control allocation.

Rotor in edgewise flow (forward flight)
---------------------------------------
Blade-element momentum with Glauert's forward-flight momentum per annulus (Leishman, *Principles of Helicopter
Aerodynamics*, 2nd ed., 2006, ch. 2–3): at radius r the induced velocity v(r) through the disk satisfies

    B · mean_ψ dT_BE(r, ψ) = 4π r ρ F v √(V_t² + (V_n + v)²)

with V_n the free-stream component through the disk (positive from the thrust side, as in climb) and V_t the edgewise
component. The blade element at azimuth ψ (ψ = 90° advancing) sees U_T = Ω r (1 − a') + V_t sin ψ and U_P = V_n + v,
with the swirl a' from the angular momentum of the annulus, B · mean_ψ dF_t = 4π r² ρ F Ω a' √(V_t² + (V_n + v)²). The
radial flow component is left out and the induced velocity is uniform around each annulus; in hover and axial flow the
balance is the axial blade-element momentum method. Outputs: thrust, torque, the in-plane H-force
(opposing the edgewise flow), and the rolling and pitching moments of the azimuth-varying lift.

Propulsion chain
----------------
Brushless DC motor with constant K_v, winding resistance R and no-load current I₀: K_t = 60 / (2π K_v),
I = Q / K_t + I₀, V = Ω K_t + I R. The ESC is a switch with constant efficiency (throttle = V_motor / V_battery). The
battery is S cells with a nominal open-circuit voltage and an internal resistance per cell; the loaded voltage
follows from the power drawn, the flight time from the usable capacity and the battery current.

Vehicle
-------
Rotor layouts in body axes (x forward, y right, z down). Spin +1 is counter-clockwise seen from above; its reaction
yaws the body nose-right (+N). Coaxial pairs: equal thrust, the lower rotor in the slipstream of the upper one with
the momentum-theory interference factor κ_int = 1.281 on the pair's ideal induced power (Leishman 2006, §6.3).
Forward-flight trim: the thrust vector tilts forward until it balances weight and drag (body drag area plus the rotor
H-forces); rotor–rotor and rotor–body interference in forward flight are left out.
"""
import itertools
import math

import numpy as np
from scipy.optimize import brentq, linprog

from . import rotors, vortex_wake
from .axial import _coefficients

G = 9.80665
NOISE_DISTANCE_M = 10.0  # observer distance for the hover noise
COAXIAL_INTERFERENCE = 1.2808  # induced-power factor of a coaxial pair, lower rotor in the fully developed upper slipstream
AZIMUTHS = 16
BISECTIONS = 60

CONFIGURATIONS = {
    # name: (arm angles from the nose towards the right, deg; spins; coaxial)
    'single': ([0.0], [1], False),
    'coaxial': ([0.0], [1], True),
    'quad_x': ([45.0, 135.0, 225.0, 315.0], [1, -1, 1, -1], False),
    'quad_plus': ([0.0, 90.0, 180.0, 270.0], [1, -1, 1, -1], False),
    'hexa_x': ([30.0 + 60.0 * k for k in range(6)], [1, -1] * 3, False),
    'hexa_plus': ([60.0 * k for k in range(6)], [1, -1] * 3, False),
    # PPNNPN: the spin order that keeps hover controllable after most single-rotor failures (see rotor_failure_authority)
    'hexa_x_ppnnpn': ([30.0 + 60.0 * k for k in range(6)], [1, 1, -1, -1, 1, -1], False),
    'octo_x': ([22.5 + 45.0 * k for k in range(8)], [1, -1] * 4, False),
    'octo_plus': ([45.0 * k for k in range(8)], [1, -1] * 4, False),
    'y6': ([60.0, 180.0, 300.0], [1, 1, 1], True),
    'x8': ([45.0, 135.0, 225.0, 315.0], [1, -1, 1, -1], True),
}
LABELS = {'single': 'Single rotor', 'coaxial': 'Coaxial pair', 'quad_x': 'Quad X', 'quad_plus': 'Quad +', 'hexa_x': 'Hexa X',
          'hexa_x_ppnnpn': 'Hexa X (PPNNPN)',
          'hexa_plus': 'Hexa +', 'octo_x': 'Octo X', 'octo_plus': 'Octo +', 'y6': 'Y6 (coaxial)', 'x8': 'X8 (coaxial)'}


class DroneError(ValueError):
    pass


# ------------------------------------------------------------------ layout and allocation

def layout(configuration, arm_length_m):
    """Rotors of a configuration: position (body axes, m), spin (+1 counter-clockwise from above) and level."""
    if configuration not in CONFIGURATIONS:
        raise DroneError(f'configuration must be one of {", ".join(CONFIGURATIONS)}')
    angles, spins, coaxial = CONFIGURATIONS[configuration]
    radius = 0.0 if configuration in ('single', 'coaxial') else float(arm_length_m)
    out = []
    for angle, spin in zip(angles, spins):
        a = math.radians(angle)
        position = [radius * math.cos(a), radius * math.sin(a), 0.0]
        out.append({'position_m': position, 'spin': spin, 'level': 'upper' if coaxial else 'single', 'arm_deg': angle})
        if coaxial:
            out.append({'position_m': position, 'spin': -spin, 'level': 'lower', 'arm_deg': angle})
    return out


def allocation(rotor_list, torque_per_thrust_m):
    """Control-allocation matrix: [T, L, M, N] = A · [T₁ … T_n] (thrust up, body moments roll, pitch, yaw)."""
    A = np.zeros((4, len(rotor_list)))
    for i, r in enumerate(rotor_list):
        x, y, _ = r['position_m']
        A[:, i] = [1.0, -y, x, r['spin'] * torque_per_thrust_m]
    return A


def authority(A, hover_thrust_n, max_thrust_n):
    """Largest roll, pitch and yaw moments available while holding the hover thrust (each rotor 0 … T_max)."""
    n = A.shape[1]
    weight = hover_thrust_n * n
    out = {}
    for row, name in ((1, 'roll'), (2, 'pitch'), (3, 'yaw')):
        others = [k for k in (1, 2, 3) if k != row]
        equality = np.vstack([A[0], A[others]])
        result = linprog(-A[row], A_eq=equality, b_eq=[weight, 0.0, 0.0], bounds=[(0.0, max_thrust_n)] * n, method='highs')
        out[name] = float(-result.fun) if result.status == 0 else 0.0
    return out


def acai(A, u_min, u_max, point):
    """Available control authority index (G.-X. Du, Q. Quan, B. Yang and K.-Y. Cai, Controllability analysis for
    multirotor helicopter rotor degradation and failure, J. Guidance, Control, and Dynamics 38(5), 2015): the distance
    from the point [weight, 0, 0, 0] to the boundary of the attainable set A·[u_min, u_max] of thrust and moments,
    negative outside it. The set is a zonotope; in four dimensions each facet is normal to three of its generators, and
    the distance to a facet of normal ν is its support h(ν) = ν·c + Σ|ν·g_j| minus ν·point. Positive: hover is held with
    margin in every direction; zero or negative: some thrust/moment combination is lost (the units mix N and N·m, as
    in the paper — the sign is what decides)."""
    u_min, u_max = np.asarray(u_min, float), np.asarray(u_max, float)
    active = u_max > u_min
    generators = (A[:, active] * (u_max[active] - u_min[active]) / 2).T
    centre = A @ ((u_min + u_max) / 2)
    if generators.shape[0] < 4 or np.linalg.matrix_rank(generators.T) < 4:
        return 0.0  # a flat attainable set: no neighbourhood of hover
    best = math.inf
    for combo in itertools.combinations(range(generators.shape[0]), 3):
        face = generators[list(combo)]
        if np.linalg.matrix_rank(face) < 3:
            continue
        normal = np.linalg.svd(face)[2][-1]
        spread = float(np.sum(np.abs(generators @ normal)))
        best = min(best, normal @ centre + spread - normal @ point, -(normal @ centre) + spread + normal @ point)
    return float(0.0 if abs(best) < 1e-9 * max(1.0, abs(point[0])) else best)


def rotor_failure_authority(A, weight_n, max_thrust_n):
    """ACAI of the intact vehicle and with each rotor stopped in turn."""
    n = A.shape[1]
    point = np.array([weight_n, 0.0, 0.0, 0.0])
    intact = acai(A, np.zeros(n), np.full(n, max_thrust_n), point)
    rows = []
    for i in range(n):
        top = np.full(n, max_thrust_n)
        top[i] = 0.0
        value = acai(A, np.zeros(n), top, point)
        rows.append({'failed_rotor': i + 1, 'acai': value, 'controllable': value > 0})
    return intact, rows


# ------------------------------------------------------------------ rotor in forward flight

class Rotor:
    """A propeller specification prepared for repeated operating-point evaluations."""

    def __init__(self, spec):
        spec = rotors.merged(spec)
        if spec['kind'] != 'propeller':
            raise DroneError('A drone needs an air propeller')
        built, self.rotor, self.fluid = rotors.build(spec)
        self.corrections = rotors.checked_corrections('propeller', built.get('corrections'))
        rotor = self.rotor
        inner = (rotor.radius_m > rotor.hub_radius_m + 1e-9) & (rotor.radius_m < rotor.tip_radius_m - 1e-9) & (rotor.chord_m > 0)
        self.r, self.chord = rotor.radius_m[inner], rotor.chord_m[inner]
        self.theta = np.radians(rotor.twist_deg[inner] + rotor.pitch_deg)
        self.R, self.B = float(rotor.tip_radius_m), int(rotor.blades)
        self.hub = float(rotor.hub_radius_m)
        self.diameter = 2 * self.R
        self.area = math.pi * self.R**2
        self.rho = self.fluid.density_kg_m3
        self.psi = (np.arange(AZIMUTHS) + 0.5) / AZIMUTHS * 2 * math.pi
        self.spec = spec

    def _elements(self, omega, V_n, V_t, v, swirl, detail=False):
        r = self.r[:, None]
        psi = (self.psi if V_t else np.array([0.0]))[None, :]  # axial flow: every azimuth is the same
        U_T = omega * r * (1 - swirl)[:, None] + V_t * np.sin(psi)
        U_P = np.broadcast_to((V_n + v)[:, None], U_T.shape)
        phi = np.arctan2(U_P, U_T)
        alpha = np.degrees(self.theta[:, None] - phi)
        W = np.hypot(U_T, U_P)
        chord = np.broadcast_to(self.chord[:, None], W.shape)
        cl, cd, _, mach = _coefficients(self.rotor, self.fluid, self.corrections, alpha.ravel(), np.broadcast_to(r, W.shape).ravel(),
                                        chord.ravel(), W.ravel(), 2 * math.pi, 0.0)
        cl, cd = cl.reshape(W.shape), cd.reshape(W.shape)
        q = 0.5 * self.rho * W**2 * chord
        normal = q * (cl * np.cos(phi) - cd * np.sin(phi))       # along the thrust, per metre of one blade
        drag = q * (cl * np.sin(phi) + cd * np.cos(phi))         # in the plane, opposing the rotation
        if detail:
            return {'normal': normal, 'drag': drag, 'W': W, 'alpha': alpha, 'phi': phi}
        return normal, drag, np.max(np.asarray(mach))

    def _tip_loss(self, omega, V_n, v):
        r = self.r
        phi = np.maximum(np.arctan2(V_n + v, omega * r), 1e-4)
        f_tip = self.B * (self.R - r) / (2 * r * np.sin(phi))
        F = 2 / math.pi * np.arccos(np.clip(np.exp(-f_tip), 0.0, 1.0))
        if self.hub > 0:
            f_hub = self.B * (r - self.hub) / (2 * r * np.sin(phi))
            F = F * 2 / math.pi * np.arccos(np.clip(np.exp(-f_hub), 0.0, 1.0))
        return np.maximum(F, 1e-3)

    def operate(self, rpm, V_n=0.0, V_t=0.0):
        """Loads at a rotor speed in a flow with components V_n (through the disk, from the thrust side) and V_t (edgewise)."""
        omega = rpm * math.pi / 30
        if omega <= 0:
            raise DroneError('Rotor speed must be positive')
        if V_t > 0.6 * omega * self.R:
            raise DroneError('Edgewise speed too high for the blade-element model (advance ratio above 0.6)')
        v, swirl = self._inflow(omega, V_n, V_t)
        normal, drag, mach = self._elements(omega, V_n, V_t, v, swirl)
        r = self.r
        tip_speed = omega * self.R
        psi = (self.psi if V_t else np.array([0.0]))[None, :]
        nodes = np.concatenate([[self.hub], r, [self.R]])
        pad = lambda f: np.concatenate([[0.0], f, [0.0]])  # noqa: E731
        integrate = lambda f: float(np.trapezoid(pad(f), nodes))  # noqa: E731
        thrust = self.B * integrate(normal.mean(axis=1))
        torque = self.B * integrate((drag * r[:, None]).mean(axis=1))
        h_force = self.B * integrate((drag * np.sin(psi)).mean(axis=1))
        roll = self.B * integrate((normal * r[:, None] * np.sin(psi)).mean(axis=1))
        pitch = -self.B * integrate((normal * r[:, None] * np.cos(psi)).mean(axis=1))
        power = torque * omega
        induced = float(np.trapezoid(pad(v * r), nodes) * 2 / (self.R**2 - self.hub**2))
        return {'rpm': float(rpm), 'thrust_n': thrust, 'torque_nm': torque, 'power_w': power, 'h_force_n': h_force,
                'roll_moment_nm': roll, 'pitch_moment_nm': pitch, 'induced_velocity_m_s': induced,
                'advance_ratio': V_t / tip_speed, 'tip_mach': float(mach)}

    def _inflow(self, omega, V_n, V_t):
        """Induced velocity and swirl of each annulus: blade-element loads against the momentum of the annulus."""
        r = self.r
        tip_speed = omega * self.R
        lo = np.full_like(r, -0.5 * max(V_n, 0.0))
        hi = np.full_like(r, 2.0 * tip_speed)
        swirl = np.zeros_like(r)
        for step in range(BISECTIONS):
            v = 0.5 * (lo + hi)
            normal, drag, _ = self._elements(omega, V_n, V_t, v, swirl)
            F = self._tip_loss(omega, V_n, v)
            through = np.sqrt(V_t**2 + (V_n + v) ** 2)
            element = self.B * normal.mean(axis=1)
            momentum = 4 * math.pi * r * self.rho * F * v * through
            high = element > momentum
            lo = np.where(high, v, lo)
            hi = np.where(high, hi, v)
            # angular momentum of the slipstream: B·dF_t = 4π r² ρ F Ω a' U (U the mass-flow velocity)
            target = self.B * drag.mean(axis=1) / np.maximum(4 * math.pi * r**2 * self.rho * F * omega * through, 1e-12)
            swirl = swirl + 0.5 * (np.clip(target, 0.0, 0.5) - swirl)
        return 0.5 * (lo + hi), swirl

    def field(self, rpm, V_n=0.0, V_t=0.0):
        """The blade elements at an operating point, for the noise models: radius, width, chord, pitch of the chord to
        the disk plane, thickness ratio, and on the azimuth grid ``psi`` the relative speed, the geometric angle of
        attack and the angle from zero lift (degrees), and the sectional forces per metre (along the thrust, and in the
        plane against the rotation)."""
        omega = rpm * math.pi / 30
        if omega <= 0:
            raise DroneError('Rotor speed must be positive')
        v, swirl = self._inflow(omega, V_n, V_t)
        d = self._elements(omega, V_n, V_t, v, swirl, detail=True)
        nodes = np.concatenate([[self.hub], 0.5 * (self.r[1:] + self.r[:-1]), [self.R]])
        section = self.rotor.section
        if hasattr(section, 'positions'):
            tc = np.interp(self.r / self.R, section.positions, [p.thickness for p in section.polars])
        else:
            tc = np.full_like(self.r, float(section.thickness))
        # zero-lift angle of each element's section at its Reynolds number
        W = d['W']
        reynolds = self.rho * W.mean(axis=1) * self.chord / self.fluid.viscosity_pa_s
        grid = np.linspace(-15.0, 15.0, 121)
        alpha0 = np.empty_like(self.r)
        for i in range(len(self.r)):
            cl = np.asarray(self.rotor.section(grid, np.full_like(grid, reynolds[i]), np.full_like(grid, self.r[i]))[0], dtype=float)
            j = np.flatnonzero((cl[:-1] <= 0) & (cl[1:] > 0))
            alpha0[i] = grid[j[0]] - cl[j[0]] * (grid[j[0] + 1] - grid[j[0]]) / (cl[j[0] + 1] - cl[j[0]]) if len(j) else 0.0
        return {'r': self.r, 'dr': np.diff(nodes), 'nodes': nodes, 'chord': self.chord, 'pitch': self.theta, 'thickness_ratio': tc,
                'psi': self.psi if V_t else np.array([0.0]), 'W': W, 'alpha_geo': d['alpha'], 'alpha_aero': d['alpha'] - alpha0[:, None],
                'normal': d['normal'], 'drag': d['drag'], 'blades': self.B, 'tip_radius': self.R,
                'speed_of_sound': self.fluid.speed_of_sound_m_s, 'density': self.rho,
                'kinematic_viscosity': self.fluid.viscosity_pa_s / self.rho}

    def for_thrust(self, thrust_n, V_n=0.0, V_t=0.0, rpm_max=None, guess=None):
        """Rotor speed that gives a thrust (bracketed root of the thrust–speed curve)."""
        if thrust_n <= 0:
            raise DroneError('Thrust per rotor must be positive')
        tip_limit = 0.85 * self.fluid.speed_of_sound_m_s
        high = rpm_max or tip_limit / self.R * 30 / math.pi
        low = max(1.0, 0.02 * high, (V_t / 0.6) / self.R * 30 / math.pi * 1.01)
        # thrust grows about as rpm²: a few scaled steps, then a bracketed root if they do not settle
        rpm = min(high, max(low, (guess or 0.5 * high)))
        for _ in range(8):
            point = self.operate(rpm, V_n, V_t)
            if point['thrust_n'] <= 0:
                break
            if abs(point['thrust_n'] - thrust_n) < 1e-5 * thrust_n:
                return point
            rpm = min(high, max(low, rpm * math.sqrt(thrust_n / point['thrust_n'])))
        f = lambda rpm: self.operate(rpm, V_n, V_t)['thrust_n'] - thrust_n  # noqa: E731
        if f(high) < 0:
            raise DroneError(f'The propeller cannot give {thrust_n:.3g} N below a tip Mach number of 0.85')
        if f(low) > 0:
            low = max(1.0, 0.25 * low)
        rpm = brentq(f, low, high, xtol=1e-3, rtol=1e-6)
        return self.operate(rpm, V_n, V_t)


# ------------------------------------------------------------------ propulsion chain

def motor_record(config):
    m = {k: config.get(k) for k in ('kv_rpm_per_v', 'resistance_ohm', 'no_load_current_a', 'max_current_a', 'mass_kg')}
    for key, value in m.items():
        if value is None or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise DroneError(f'Motor: {key} must be a non-negative number')
    if m['kv_rpm_per_v'] <= 0 or m['max_current_a'] <= 0:
        raise DroneError('Motor: Kv and the maximum current must be positive')
    m['name'] = config.get('name') or 'motor'
    m['torque_constant_nm_per_a'] = 60 / (2 * math.pi * m['kv_rpm_per_v'])
    return m


def battery_record(config):
    """Battery pack; with `specific_energy_wh_kg` and no mass, the mass follows the stored energy (so that a capacity
    can be optimised with its weight)."""
    config = dict(config)
    specific = config.get('specific_energy_wh_kg')
    if config.get('mass_kg') in (None, 0, 0.0) and specific:
        if not isinstance(specific, (int, float)) or not 20 <= specific <= 500:
            raise DroneError('Battery: specific_energy_wh_kg must be in 20–500')
        energy = float(config.get('cells') or 0) * float(config.get('cell_voltage_v') or 0) * float(config.get('capacity_mah') or 0) / 1000
        config['mass_kg'] = energy / specific
    b = {k: config.get(k) for k in ('cells', 'capacity_mah', 'cell_resistance_ohm', 'cell_voltage_v', 'usable_fraction', 'mass_kg')}
    for key, value in b.items():
        if value is None or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise DroneError(f'Battery: {key} must be a non-negative number')
    if int(b['cells']) != b['cells'] or not 1 <= b['cells'] <= 30:
        raise DroneError('Battery: cells must be an integer in 1–30')
    if not 0 < b['usable_fraction'] <= 1:
        raise DroneError('Battery: usable_fraction must be in (0, 1]')
    if b['capacity_mah'] <= 0 or b['cell_voltage_v'] <= 0:
        raise DroneError('Battery: capacity and cell voltage must be positive')
    b['name'] = config.get('name') or 'battery'
    b['open_circuit_v'] = b['cells'] * b['cell_voltage_v']
    b['resistance_ohm'] = b['cells'] * b['cell_resistance_ohm']
    b['energy_wh'] = b['open_circuit_v'] * b['capacity_mah'] / 1000
    b['discharge'] = discharge_model(config.get('discharge'), b['capacity_mah'] / 1000, b['cell_resistance_ohm'])
    return b


def discharge_model(points, capacity_ah, cell_resistance_ohm):
    """Cell discharge curve of O. Tremblay, L.-A. Dessaint and A.-I. Dekkiche, A generic battery model for the dynamic
    simulation of hybrid electric vehicles, IEEE Vehicle Power and Propulsion Conference 2007: no-load voltage
    E = E₀ − K Q/(Q − it) + A exp(−B it) after a charge it drawn, terminal voltage E − R i. The parameters follow from three
    points of a datasheet curve taken at a current i: fully charged (V_full), end of the exponential zone (V_exp after
    Q_exp) and end of the nominal zone (V_nom after Q_nom):
        A = V_full − V_exp,  B = 3/Q_exp,  K = [V_full − V_nom + A (exp(−B Q_nom) − 1)] (Q − Q_nom)/Q_nom,
        E₀ = V_full + K + R i − A.
    `points`: {full_v, exp_v, exp_fraction, nom_v, nom_fraction, rate_c, cutoff_v} per cell; None keeps the constant
    open-circuit voltage."""
    if not points:
        return None
    try:
        full, exp_v, nom = float(points['full_v']), float(points['exp_v']), float(points['nom_v'])
        q_exp, q_nom = float(points['exp_fraction']) * capacity_ah, float(points['nom_fraction']) * capacity_ah
        current = float(points.get('rate_c', 0.2)) * capacity_ah
        cutoff = float(points.get('cutoff_v', 3.3))
    except (KeyError, TypeError, ValueError) as exc:
        raise DroneError('Battery discharge curve: full_v, exp_v, exp_fraction, nom_v and nom_fraction are needed') from exc
    if not full > exp_v > nom > cutoff > 0 or not 0 < q_exp < q_nom < capacity_ah or current <= 0:
        raise DroneError('Battery discharge curve: need V_full > V_exp > V_nom > cutoff and 0 < exp_fraction < nom_fraction < 1')
    A, B = full - exp_v, 3.0 / q_exp
    K = (full - nom + A * (math.exp(-B * q_nom) - 1)) * (capacity_ah - q_nom) / q_nom
    if K <= 0:
        raise DroneError('Battery discharge curve: the points give no polarisation (K ≤ 0); check the nominal zone')
    return {'E0': full + K + cell_resistance_ohm * current - A, 'K': K, 'A': A, 'B': B, 'Q': capacity_ah, 'cutoff_v': cutoff,
            **{k: float(points[k]) for k in ('full_v', 'exp_v', 'exp_fraction', 'nom_v', 'nom_fraction')}}


def open_circuit_voltage(battery, used_ah=0.0):
    """Pack no-load voltage after a charge `used_ah` drawn (constant without a discharge curve)."""
    d = battery.get('discharge')
    if not d:
        return battery['open_circuit_v']
    used = min(max(used_ah, 0.0), 0.999 * d['Q'])
    return battery['cells'] * (d['E0'] - d['K'] * d['Q'] / (d['Q'] - used) + d['A'] * math.exp(-d['B'] * used))


def endurance_minutes(battery, power_w, steps=200):
    """Minutes at a constant electrical power until the usable charge is drawn (or the cut-off voltage is reached), with
    the current rising as the voltage falls along the discharge curve."""
    usable = battery['capacity_mah'] / 1000 * battery['usable_fraction']
    if not battery.get('discharge'):
        return usable / battery_state(battery, power_w)['current_a'] * 60
    grid = np.linspace(0.0, usable, steps + 1)
    hours = 0.0
    cutoff = battery['discharge']['cutoff_v'] * battery['cells']
    for a, b in zip(grid[:-1], grid[1:]):
        try:
            state = battery_state(battery, power_w, 0.5 * (a + b))
        except DroneError:
            break
        if state['voltage_v'] < cutoff:
            break
        hours += (b - a) / state['current_a']
    return hours * 60


def motor_state(motor, rpm, torque_nm):
    """Current, voltage and electrical power of the motor at a speed and shaft torque."""
    kt = motor['torque_constant_nm_per_a']
    current = torque_nm / kt + motor['no_load_current_a']
    voltage = rpm / motor['kv_rpm_per_v'] + current * motor['resistance_ohm']
    power = voltage * current
    shaft = torque_nm * rpm * math.pi / 30
    return {'current_a': current, 'voltage_v': voltage, 'electrical_power_w': power,
            'motor_efficiency': shaft / power if power > 0 else 0.0}


def battery_state(battery, power_w, used_ah=0.0):
    """Loaded voltage and current of the battery delivering a power (no-load voltage after the charge drawn, minus the
    internal drop)."""
    E, R = open_circuit_voltage(battery, used_ah), battery['resistance_ohm']
    if R <= 0:
        return {'voltage_v': E, 'current_a': power_w / E}
    disc = E**2 - 4 * R * power_w
    if disc < 0:
        raise DroneError(f'The battery cannot deliver {power_w:.4g} W (internal resistance)')
    current = (E - math.sqrt(disc)) / (2 * R)
    return {'voltage_v': E - current * R, 'current_a': current}


def full_throttle(rotor, motor, voltage_v, V_n=0.0, V_t=0.0):
    """Rotor speed and thrust with the full battery voltage on the motor."""
    kt, kv, R, i0 = motor['torque_constant_nm_per_a'], motor['kv_rpm_per_v'], motor['resistance_ohm'], motor['no_load_current_a']
    def balance(rpm):
        current = (voltage_v - rpm / kv) / R if R > 0 else motor['max_current_a']
        return kt * (current - i0) - rotor.operate(rpm, V_n, V_t)['torque_nm']
    top = voltage_v * kv * 0.999
    low = max(1.0, 0.05 * top)
    if balance(low) < 0:
        raise DroneError('The motor cannot turn the propeller at this voltage')
    if balance(top) > 0:  # at this voltage and flight speed the propeller windmills: no driven operating point
        raise DroneError('At this voltage and speed the propeller windmills (the flow drives it): no thrust from the motor')
    rpm = brentq(balance, low, top, xtol=1e-2)
    point = rotor.operate(rpm, V_n, V_t)
    return {**point, **motor_state(motor, rpm, point['torque_nm'])}


# ------------------------------------------------------------------ vehicle

def vehicle_record(config, motor, battery):
    configuration = config.get('configuration', 'quad_x')
    rotor_list = layout(configuration, config.get('arm_length_m', 0.0))
    n = len(rotor_list)
    for key in ('frame_mass_kg', 'payload_kg', 'drag_area_m2', 'avionics_power_w', 'propeller_mass_kg'):
        value = config.get(key, 0.0)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
            raise DroneError(f'{key} must be a non-negative number')
    esc = config.get('esc_efficiency', 0.95)
    if not 0 < esc <= 1:
        raise DroneError('esc_efficiency must be in (0, 1]')
    masses = {'frame': config.get('frame_mass_kg', 0.0), 'payload': config.get('payload_kg', 0.0),
              'motors': n * motor['mass_kg'], 'propellers': n * config.get('propeller_mass_kg', 0.0), 'battery': battery['mass_kg']}
    total = sum(masses.values())
    if total <= 0:
        raise DroneError('The vehicle has no mass')
    arm = config.get('arm_length_m', 0.0)
    inertia = config.get('inertia_kg_m2')
    estimated = inertia is None
    if estimated:
        # motors and propellers as points at the arm tips, the rest as a solid sphere of radius 0.3 × arm
        point = masses['motors'] / n + masses['propellers'] / n
        central = total - n * point
        ixx = sum(point * p['position_m'][1] ** 2 for p in rotor_list) + 0.4 * central * (0.3 * arm) ** 2
        iyy = sum(point * p['position_m'][0] ** 2 for p in rotor_list) + 0.4 * central * (0.3 * arm) ** 2
        izz = ixx + iyy
        inertia = [ixx, iyy, izz]
    return {'kind': 'multirotor', 'configuration': configuration, 'label': LABELS[configuration], 'rotors': rotor_list,
            'arm_length_m': arm, 'mass_kg': total, 'mass_breakdown_kg': masses, 'inertia_kg_m2': [float(v) for v in inertia],
            'inertia_estimated': estimated, 'drag_area_m2': config.get('drag_area_m2', 0.0),
            'avionics_power_w': config.get('avionics_power_w', 0.0), 'esc_efficiency': esc, 'motor': motor, 'battery': battery,
            'arm_tube': config.get('arm_tube')}


def _flight_point(vehicle, rotor, V, guess=None, climb=0.0):
    """Trimmed flight at airspeed V and climb rate `climb`: tilt, per-rotor operating point, electrical chain. The
    thrust balances the weight, the body drag of both components and the rotor H-forces; the flow through the disks is
    V sin(tilt) + climb cos(tilt)."""
    m, n = vehicle['mass_kg'], len(vehicle['rotors'])
    weight = m * G
    rho = rotor.rho
    body_drag = 0.5 * rho * V**2 * vehicle['drag_area_m2']
    vertical = weight + 0.5 * rho * climb * abs(climb) * vehicle['drag_area_m2']
    coaxial = any(r['level'] == 'lower' for r in vehicle['rotors'])
    h = 0.0
    for _ in range(4):
        drag = body_drag + n * h
        tilt = math.atan2(drag, vertical)
        thrust = math.hypot(vertical, drag) / n
        point = rotor.for_thrust(thrust, V * math.sin(tilt) + climb * math.cos(tilt), V * math.cos(tilt) - climb * math.sin(tilt),
                                 guess=guess)
        guess = point['rpm']
        if abs(point['h_force_n'] - h) < 1e-3 * thrust:
            break
        h = point['h_force_n']
    torque = point['torque_nm']
    extra = 0.0
    if coaxial:
        ideal = thrust * math.sqrt(thrust / (2 * rho * rotor.area))
        extra = (COAXIAL_INTERFERENCE - 1) * 2 * ideal  # the pair's induced-power increase, carried by the lower rotor
    omega = point['rpm'] * math.pi / 30
    # interference between the rotors' wakes (skewed vortex cylinders): extra induced power T Δv_i on each rotor
    mutual = vortex_wake.interference([r['position_m'] for r in vehicle['rotors']], rotor.R, thrust, rho,
                               V * math.sin(tilt) + climb * math.cos(tilt), V * math.cos(tilt) - climb * math.sin(tilt)) \
        if n > 1 else {'extra_downwash_m_s': [0.0] * n, 'interference_power_w': 0.0}
    shaft = []
    for r, dv in zip(vehicle['rotors'], mutual['extra_downwash_m_s']):
        shaft.append(torque + ((extra if r['level'] == 'lower' else 0.0) + thrust * dv) / omega)
    motor = vehicle['motor']
    states = [motor_state(motor, point['rpm'], q) for q in shaft]
    electrical = sum(s['electrical_power_w'] for s in states) / vehicle['esc_efficiency'] + vehicle['avionics_power_w']
    battery = battery_state(vehicle['battery'], electrical)
    worst = max(states, key=lambda s: s['voltage_v'])
    throttle = worst['voltage_v'] / battery['voltage_v']
    minutes = endurance_minutes(vehicle['battery'], electrical)
    return {'speed_m_s': V, 'tilt_deg': math.degrees(tilt), 'thrust_per_rotor_n': thrust, 'rpm': point['rpm'],
            'shaft_power_w': sum(q * point['rpm'] * math.pi / 30 for q in shaft), 'electrical_power_w': electrical,
            'battery_current_a': battery['current_a'], 'battery_voltage_v': battery['voltage_v'], 'throttle': throttle,
            'motor_current_a': max(s['current_a'] for s in states), 'motor_efficiency': worst['motor_efficiency'],
            'endurance_min': minutes, 'range_km': V * minutes * 60 / 1000, 'advance_ratio': point['advance_ratio'],
            'h_force_n': point['h_force_n'], 'tip_mach': point['tip_mach'], 'body_drag_n': body_drag,
            'interference_power_w': mutual['interference_power_w'], 'interference_downwash_m_s': mutual['extra_downwash_m_s'],
            'feasible': throttle <= 1.0 and max(s['current_a'] for s in states) <= motor['max_current_a']}


# vortex-ring state boundary of W. Johnson, Model for vortex ring state influence on rotorcraft flight dynamics, NASA
# TP-2005-213477, Tables 3–4: in vertical descent the unstable region lies between V_z/v_h = −0.45 (point N) and −1.5
# (point X); it closes with the edgewise speed and vanishes at V_x/v_h = 0.95 (point M)
VRS_N, VRS_X, VRS_M = -0.45, -1.5, 0.95


def vortex_ring_band(vx_over_vh):
    """(V_z low, V_z high) over v_h of the vortex-ring state at an edgewise speed V_x/v_h (descent negative), or None."""
    x = abs(float(vx_over_vh))
    if x >= VRS_M:
        return None
    q = 1 - (x / VRS_M) ** 2
    mid, half = 0.5 * (VRS_N + VRS_X), 0.5 * (VRS_N - VRS_X)
    return (mid - half * q**1.5, mid + half * q**0.2)


def ground_effect(radius_m, heights_over_radius=(0.5, 0.75, 1.0, 1.5, 2.0, 3.0)):
    """Cheeseman and Bennett (ARC R&M 3021, 1955), the rotor's image under the ground: at height z the induced velocity
    at constant thrust falls by the factor 1 − (R/4z)², so the thrust at constant power grows by its inverse. One rotor
    over flat ground; the interaction of neighbouring rotors near the ground is not modelled."""
    rows = []
    for h in heights_over_radius:
        k = 1 - (1 / (4 * h)) ** 2
        rows.append({'height_over_radius': h, 'height_m': h * radius_m, 'induced_factor': k, 'thrust_gain_pct': (1 / k - 1) * 100})
    return rows


def frame_structure(vehicle, tube, hover_rpm, max_rpm, blades, max_thrust_n, max_torque_nm, propeller_diameter_m, propeller_mass_kg,
                    modes=8):
    """Free-free modes of the vehicle as a frame (rigid body, tube arms, motors above the arm tips) against the rotor
    speed (1P) and blade passing between hover and full throttle, and the arm root stress and tip deflection at full
    thrust (each arm a cantilever from the body)."""
    from . import frame
    L = float(vehicle['arm_length_m'])
    root = float(tube.get('root_radius_m') or 0.25 * L)
    height = float(tube.get('motor_height_m', 0.02) if tube.get('motor_height_m') is not None else 0.02)
    try:
        A, second, _ = frame.tube_section(tube['outer_diameter_m'], tube['wall_m'])
        rho, E = float(tube['density_kg_m3']), float(tube['E_pa'])
    except (KeyError, TypeError, frame.FrameError) as exc:
        raise DroneError(f'Arm tube: {exc}') from exc
    n = len(vehicle['rotors'])
    positions = [r['position_m'] for r in vehicle['rotors']]
    arms = len({(round(p[0], 9), round(p[1], 9)) for p in positions})
    m_motor = float(vehicle['motor']['mass_kg'])
    arm_mass = arms * rho * A * (L - root)
    body = vehicle['mass_kg'] - n * (m_motor + propeller_mass_kg) - arm_mass
    if body <= 0:
        raise DroneError(f'The arms ({arm_mass:.3g} kg) weigh more than the frame mass leaves for the body: check the tube or the frame mass')
    radius = 0.3 * L  # the body as a solid sphere, as in the inertia estimate
    body_inertia = [0.4 * body * radius**2] * 3
    # motor as a cylinder 14 mm in radius and 30 mm tall; propeller as a rod of its diameter, averaged over its turning
    r_m, h_m, D = 0.014, 0.03, float(propeller_diameter_m)
    lateral = m_motor * (3 * r_m**2 + h_m**2) / 12 + propeller_mass_kg * D**2 / 24
    tip_inertia = [lateral, lateral, m_motor * r_m**2 / 2 + propeller_mass_kg * D**2 / 12]
    try:
        model, tips = frame.multirotor(positions, L, tube, body, body_inertia, m_motor + propeller_mass_kg, tip_inertia, height, root)
        freqs, shapes = model.modes(modes)
    except frame.FrameError as exc:
        raise DroneError(str(exc)) from exc
    one_p = (hover_rpm / 60, max_rpm / 60)
    passing = (blades * hover_rpm / 60, blades * max_rpm / 60)
    rows = []
    for k, f in enumerate(freqs):
        kind, pattern, share = frame.classify(model, tips, shapes[:, k])
        band = 'rotor speed' if one_p[0] <= f <= one_p[1] else 'blade passing' if passing[0] <= f <= passing[1] else None
        rows.append({'frequency_hz': float(f), 'kind': kind, 'pattern': pattern, 'energy_share': share, 'in_band': band})
    free = L - root
    coaxial = max(sum(1 for p in positions if (round(p[0], 9), round(p[1], 9)) == key) for key in
                  {(round(p[0], 9), round(p[1], 9)) for p in positions})
    moment_out, moment_in = coaxial * max_thrust_n * free, coaxial * max_torque_nm
    stress = math.hypot(moment_out, moment_in) * float(tube['outer_diameter_m']) / 2 / second
    summary = {'frame_first_mode_hz': rows[0]['frequency_hz'] if rows else None,
               'frame_modes_in_band': sum(1 for r in rows if r['in_band']),
               'arm_root_stress_mpa': stress / 1e6, 'arm_tip_deflection_mm': coaxial * max_thrust_n * free**3 / (3 * E * second) * 1e3,
               'blade_passing_max_hz': passing[1]}
    if tube.get('strength_pa'):
        summary['arm_safety_factor'] = float(tube['strength_pa']) / stress
    notes = []
    for band, limits in (('rotor speed', one_p), ('blade passing', passing)):
        inside = [r['frequency_hz'] for r in rows if r['in_band'] == band]
        if inside:
            notes.append(f'Frame: {len(inside)} of the first {len(rows)} modes ({min(inside):.0f}–{max(inside):.0f} Hz) lie in the band of the '
                         f'{band} ({limits[0]:.0f}–{limits[1]:.0f} Hz)')
    if summary.get('arm_safety_factor') is not None and summary['arm_safety_factor'] < 2:
        notes.append(f'Arm root stress at full thrust {summary["arm_root_stress_mpa"]:.0f} MPa: safety factor {summary["arm_safety_factor"]:.2f} '
                     'on the tube strength')
    return {'summary': summary, 'modes': rows, 'notes': notes}


def hover_noise(rotor, rpm, rotors_count=1, distance_m=None, angles=(15, 35, 55, 75, 90, 105, 125, 145, 165)):
    """Hover noise of the vehicle in the loudest direction: tones (Formulation 1A) and broadband self-noise (BPM) of one
    rotor, then the rotors added as uncorrelated sources. A coarse sweep, cheap enough for the optimisers."""
    from . import noise
    distance = float(distance_m or NOISE_DISTANCE_M)
    field = rotor.field(rpm)
    rows = []
    for angle in angles:
        th = math.radians(angle)
        out = noise.rotor_noise(field, rpm, distance * np.array([math.sin(th), 0.0, math.cos(th)]), harmonics=8, chordwise=10, steps=180,
                                broadband_azimuths=8)
        rows.append((out['overall_dba'], float(angle), out))
    level, angle, out = max(rows, key=lambda r: r[0])
    many = 10 * math.log10(max(int(rotors_count), 1))
    tonal = max(rows, key=lambda r: r[2]['tonal_dba'])
    return {'hover_noise_dba': level + many, 'hover_noise_db': out['overall_db'] + many, 'hover_noise_angle_deg': angle,
            'hover_tonal_dba': tonal[2]['tonal_dba'] + many, 'hover_tonal_angle_deg': tonal[1],
            'hover_broadband_dba': max(r[2]['broadband_dba'] for r in rows) + many, 'noise_distance_m': distance}


def performance(vehicle, spec, speeds=None):
    """Hover, full-throttle margins, forward-flight sweep, endurance and range, control allocation and authority."""
    rotor = Rotor(spec)
    speeds = list(speeds) if speeds is not None else [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0]
    if any(v < 0 for v in speeds):
        raise DroneError('Speeds must be non-negative')
    rows, notes = [], []
    for V in sorted(set([0.0] + speeds)):
        try:
            rows.append(_flight_point(vehicle, rotor, V, rows[-1]['rpm'] if rows else None))
        except DroneError as exc:
            notes.append(f'{V:g} m/s: {exc}')
            break
    hover = rows[0]
    battery = vehicle['battery']
    top = full_throttle(rotor, vehicle['motor'], hover['battery_voltage_v'])
    n = len(vehicle['rotors'])
    weight = vehicle['mass_kg'] * G
    hover_point = rotor.for_thrust(hover['thrust_per_rotor_n'], guess=hover['rpm'])
    kappa = hover_point['torque_nm'] / hover_point['thrust_n']
    A = allocation(vehicle['rotors'], kappa)
    reach = authority(A, hover['thrust_per_rotor_n'], top['thrust_n'])
    intact_acai, failures = rotor_failure_authority(A, vehicle['mass_kg'] * G, top['thrust_n']) if n >= 4 else (None, [])
    Ixx, Iyy, Izz = vehicle['inertia_kg_m2']
    ideal = hover['thrust_per_rotor_n'] * math.sqrt(hover['thrust_per_rotor_n'] / (2 * rotor.rho * rotor.area))
    feasible = [r for r in rows if r['feasible']]
    best_endurance = max(feasible, key=lambda r: r['endurance_min']) if feasible else None
    best_range = max(feasible, key=lambda r: r['range_km']) if feasible else None
    summary = {
        'mass_kg': vehicle['mass_kg'], 'rotors': n, 'disk_loading_n_m2': hover['thrust_per_rotor_n'] / rotor.area,
        'hover_rpm': hover['rpm'], 'hover_throttle': hover['throttle'], 'hover_power_w': hover['electrical_power_w'],
        'hover_current_a': hover['battery_current_a'], 'hover_endurance_min': hover['endurance_min'],
        'figure_of_merit': ideal / hover_point['power_w'], 'thrust_to_weight': n * top['thrust_n'] / weight,
        'max_thrust_per_rotor_n': top['thrust_n'], 'full_throttle_current_a': top['current_a'],
        'max_roll_moment_nm': reach['roll'], 'max_pitch_moment_nm': reach['pitch'], 'max_yaw_moment_nm': reach['yaw'],
        'max_roll_acceleration_deg_s2': math.degrees(reach['roll'] / Ixx) if Ixx > 0 else None,
        'max_pitch_acceleration_deg_s2': math.degrees(reach['pitch'] / Iyy) if Iyy > 0 else None,
        'max_yaw_acceleration_deg_s2': math.degrees(reach['yaw'] / Izz) if Izz > 0 else None,
        'best_endurance_speed_m_s': best_endurance['speed_m_s'] if best_endurance else None,
        'best_endurance_min': best_endurance['endurance_min'] if best_endurance else None,
        'best_range_speed_m_s': best_range['speed_m_s'] if best_range else None,
        'best_range_km': best_range['range_km'] if best_range else None,
        'battery_energy_wh': battery['energy_wh'], 'torque_per_thrust_m': kappa,
        'control_authority_index': intact_acai,
        'rotor_failures_controllable': sum(r['controllable'] for r in failures) if failures else None,
        'rotor_failure_authority_min': min(r['acai'] for r in failures) if failures else None,
    }
    positions = [r['position_m'] for r in vehicle['rotors']]
    if any(0 < math.dist(a[:2], b[:2]) < 2 * rotor.R for a in positions for b in positions):
        notes.append('Neighbouring propeller disks overlap: their interference is not modelled (it needs the overlapping-rotor '
                     'aerodynamics); lengthen the arms or use smaller propellers')
    shares = [(r['interference_power_w'] / r['electrical_power_w'], r['speed_m_s']) for r in rows if r['speed_m_s'] > 0]
    if shares:
        share, at = max(shares)
        summary['interference_power_pct_max'] = 100 * share
        summary['interference_speed_m_s'] = at
        if share > 0.01:
            notes.append(f'Rotor–rotor interference: the rear rotors fly in the front rotors\' wakes, up to {100 * share:.1f} % of the '
                         f'power at {at:g} m/s (skewed vortex-cylinder wakes, Coleman et al. 1945)')
    if hover['throttle'] > 0.75:
        notes.append(f'Hover throttle {hover["throttle"]:.0%}: little margin for control and gusts (aim for 40–60 %)')
    if summary['thrust_to_weight'] < 1.5:
        notes.append(f'Thrust-to-weight {summary["thrust_to_weight"]:.2f} below 1.5: the vehicle can barely manoeuvre')
    if top['current_a'] > vehicle['motor']['max_current_a']:
        notes.append(f'Full throttle draws {top["current_a"]:.1f} A per motor, above the motor limit {vehicle["motor"]["max_current_a"]:g} A')
    if vehicle['inertia_estimated']:
        notes.append('Inertia estimated: motors and propellers at the arm tips, the rest as a sphere of radius 0.3 × arm')
    if any(r['level'] == 'lower' for r in vehicle['rotors']):
        notes.append(f'Coaxial pairs: lower rotor with the momentum interference factor {COAXIAL_INTERFERENCE} on the induced power')
    if failures and not any(r['controllable'] for r in failures):
        notes.append('No single rotor can fail with hover still controllable (available control authority index 0 for every '
                     'failure): an octocopter or a hexacopter with the PPNNPN spin order tolerates failures')
    if vehicle.get('arm_tube') and vehicle.get('arm_length_m'):
        vibration = arm_vibration(vehicle, vehicle['arm_tube'], hover['rpm'], top['rpm'], rotor.B)
        summary.update({k: v for k, v in vibration.items() if k in ('arm_frequency_hz', 'arm_frequency_margin_pct', 'arm_in_rotor_band',
                                                                     'rotor_frequency_max_hz')})
        if vibration['arm_in_rotor_band']:
            notes.append(f'Arm bending at {vibration["arm_frequency_hz"]:.0f} Hz lies between the rotor speed in hover and at full throttle '
                         f'({vibration["rotor_frequency_hover_hz"]:.0f}–{vibration["rotor_frequency_max_hz"]:.0f} Hz): the rotor imbalance will '
                         'excite it — stiffen the arm or move the band')
        elif vibration['arm_frequency_margin_pct'] < 15:
            notes.append(f'Arm bending at {vibration["arm_frequency_hz"]:.0f} Hz is within {vibration["arm_frequency_margin_pct"]:.0f} % of a '
                         'rotor excitation (rotor speed or blade passing)')
        structure = frame_structure(vehicle, vehicle['arm_tube'], hover['rpm'], top['rpm'], rotor.B, top['thrust_n'], top['torque_nm'],
                                    rotor.diameter, vehicle['mass_breakdown_kg'].get('propellers', 0.0) / n)
        summary.update(structure['summary'])
        summary['frame_modes'] = structure['modes']
        notes.extend(structure['notes'])
    # hover noise at 10 m: each rotor's tones (thickness and loading, Formulation 1A) and broadband self-noise (BPM) over
    # the directions from the thrust axis, the rotors uncorrelated; the interaction of the rotors with each other and with
    # the frame, and the turbulence ingested, are not modelled
    summary.update(hover_noise(rotor, hover_point['rpm'], n))
    v_h = math.sqrt(hover['thrust_per_rotor_n'] / (2 * rotor.rho * rotor.area))
    summary['hover_induced_velocity_m_s'] = v_h
    summary['vortex_ring_descent_m_s'] = [-VRS_N * v_h, -VRS_X * v_h]
    summary['ground_effect'] = ground_effect(rotor.R)
    summary['blade_passing_frequency_hz'] = rotor.B * hover_point['rpm'] / 60
    curve = []
    if battery.get('discharge'):  # terminal voltage along the discharge at the hover power
        for fraction in np.linspace(0.0, min(0.98, battery['usable_fraction'] + 0.1), 41):
            try:
                state = battery_state(battery, hover['electrical_power_w'], fraction * battery['capacity_mah'] / 1000)
            except DroneError:
                break
            curve.append({'charge_used_pct': float(fraction * 100), 'terminal_voltage_v': state['voltage_v'],
                          'no_load_voltage_v': open_circuit_voltage(battery, fraction * battery['capacity_mah'] / 1000),
                          'current_a': state['current_a']})
    return {'summary': summary, 'flight': rows, 'allocation': A.tolist(), 'full_throttle': top, 'failures': failures,
            'battery_curve': curve, 'notes': notes}


# ------------------------------------------------------------------ mission

SEGMENT_KINDS = ('climb', 'cruise', 'hover', 'descent', 'drop')


def _segment(item, index):
    kind = item.get('kind')
    if kind not in SEGMENT_KINDS:
        raise DroneError(f'Segment {index + 1}: kind must be one of {", ".join(SEGMENT_KINDS)}')

    def number(key, default=None, positive=True):
        value = item.get(key, default)
        if value is None or not isinstance(value, (int, float)) or not math.isfinite(value) or (value <= 0 if positive else value < 0):
            raise DroneError(f'Segment {index + 1} ({kind}): {key} must be a {"positive" if positive else "non-negative"} number')
        return float(value)
    if kind in ('climb', 'descent'):
        return {'kind': kind, 'height_m': number('height_m'), 'rate_m_s': number('rate_m_s')}
    if kind == 'hover':
        return {'kind': kind, 'duration_s': number('duration_s')}
    if kind == 'drop':
        return {'kind': kind, 'mass_kg': number('mass_kg')}
    segment = {'kind': kind, 'speed_m_s': number('speed_m_s'), 'headwind_m_s': float(item.get('headwind_m_s') or 0.0)}
    if item.get('distance_m') is not None:
        segment['distance_m'] = number('distance_m')
    else:
        segment['duration_s'] = number('duration_s')
    return segment


def mission(vehicle, spec, segments, reserve_pct=20.0):
    """Energy over a mission: each segment flown at its trimmed operating point (climb at its rate, cruise at its
    airspeed against a headwind, hover, descent, payload drop), the charge drawn from the battery, its state of charge
    and the reserve left at landing. With a discharge curve the voltage falls along the mission (the current and the
    throttle rise, and the cut-off voltage is checked); without one it stays at the open-circuit value."""
    if not isinstance(segments, list) or not 1 <= len(segments) <= 40:
        raise DroneError('A mission needs 1–40 segments')
    if not 0 <= reserve_pct < 100:
        raise DroneError('The reserve must be in 0–100 %')
    plan = [_segment(item, i) for i, item in enumerate(segments)]
    rotor = Rotor(spec)
    battery = vehicle['battery']
    capacity_ah = battery['capacity_mah'] / 1000
    usable_ah = capacity_ah * battery['usable_fraction']
    current_vehicle = dict(vehicle)
    payload = vehicle['mass_breakdown_kg'].get('payload', 0.0)
    hover = _flight_point(current_vehicle, rotor, 0.0)
    v_hover = math.sqrt(hover['thrust_per_rotor_n'] / (2 * rotor.rho * rotor.area))
    rows, notes, used_ah, energy_wh, clock, distance, altitude = [], [], 0.0, 0.0, 0.0, 0.0, 0.0
    for i, seg in enumerate(plan):
        if seg['kind'] == 'drop':
            if seg['mass_kg'] > payload + 1e-9:
                raise DroneError(f'Segment {i + 1}: dropping {seg["mass_kg"]:g} kg but only {payload:g} kg of payload is left')
            payload -= seg['mass_kg']
            current_vehicle = {**current_vehicle, 'mass_kg': current_vehicle['mass_kg'] - seg['mass_kg']}
            rows.append({'segment': i + 1, 'kind': 'drop', 'duration_s': 0.0, 'distance_m': 0.0, 'altitude_m': altitude,
                         'mass_kg': current_vehicle['mass_kg'], 'electrical_power_w': 0.0, 'battery_current_a': 0.0, 'throttle': None,
                         'charge_used_ah': 0.0, 'state_of_charge_pct': (1 - used_ah / capacity_ah) * 100, 'feasible': True})
            continue
        if seg['kind'] == 'climb':
            point = _flight_point(current_vehicle, rotor, 0.0, climb=seg['rate_m_s'])
            duration, ground = seg['height_m'] / seg['rate_m_s'], 0.0
            altitude += seg['height_m']
        elif seg['kind'] == 'descent':
            # Momentum theory has no solution in axial descent slower than about twice the induced velocity (vortex-ring
            # and turbulent-wake states): the hover power is used, a conservative value.
            point = _flight_point(current_vehicle, rotor, 0.0)
            duration, ground = seg['height_m'] / seg['rate_m_s'], 0.0
            altitude -= seg['height_m']
            forward = float(seg.get('speed_m_s') or 0.0)
            band = vortex_ring_band(forward / v_hover)
            if band and band[0] <= -seg['rate_m_s'] / v_hover <= band[1]:
                notes.append(f'Segment {i + 1}: descent at {seg["rate_m_s"]:g} m/s ({seg["rate_m_s"] / v_hover:.2f} times the hover induced '
                             f'velocity) lies in the vortex-ring state ({-band[1]:.2f}–{-band[0]:.2f} times it at this forward speed, Johnson '
                             '2005): descend slower than the lower bound or with forward speed')
        elif seg['kind'] == 'hover':
            point = _flight_point(current_vehicle, rotor, 0.0)
            duration, ground = seg['duration_s'], 0.0
        else:
            point = _flight_point(current_vehicle, rotor, seg['speed_m_s'])
            ground_speed = seg['speed_m_s'] - seg['headwind_m_s']
            if ground_speed <= 0:
                raise DroneError(f'Segment {i + 1}: the headwind is not slower than the airspeed')
            duration = seg['distance_m'] / ground_speed if 'distance_m' in seg else seg['duration_s']
            ground = ground_speed * duration
        # the segment's constant electrical power drawn along the discharge curve: the voltage falls, the current rises
        power = point['electrical_power_w']
        steps = 12 if battery.get('discharge') else 1
        charge, lowest, delivered = 0.0, math.inf, True
        for _ in range(steps):
            try:  # midpoint rule in the charge drawn
                start = battery_state(battery, power, used_ah + charge)
                state = battery_state(battery, power, used_ah + charge + 0.5 * start['current_a'] * duration / steps / 3600)
                end = battery_state(battery, power, used_ah + charge + state['current_a'] * duration / steps / 3600)
            except DroneError:
                delivered = False
                break
            charge += state['current_a'] * duration / steps / 3600
            lowest = min(lowest, end['voltage_v'])
        if not delivered or not math.isfinite(lowest):
            lowest = 0.0
            notes.append(f'Segment {i + 1}: the battery can no longer deliver {power:.4g} W')
        throttle = point['throttle'] * point['battery_voltage_v'] / lowest if lowest > 0 else math.inf
        below_cutoff = bool(battery.get('discharge')) and lowest < battery['discharge']['cutoff_v'] * battery['cells']
        used_ah += charge
        energy_wh += power * duration / 3600
        clock += duration
        distance += ground
        rows.append({'segment': i + 1, 'kind': seg['kind'], 'duration_s': duration, 'distance_m': ground, 'altitude_m': altitude,
                     'mass_kg': current_vehicle['mass_kg'], 'speed_m_s': seg.get('speed_m_s', 0.0),
                     'electrical_power_w': power, 'battery_current_a': charge * 3600 / duration if duration > 0 else 0.0,
                     'battery_voltage_end_v': lowest, 'throttle': throttle, 'motor_current_a': point['motor_current_a'],
                     'charge_used_ah': charge, 'state_of_charge_pct': (1 - used_ah / capacity_ah) * 100,
                     'feasible': point['feasible'] and delivered and throttle <= 1.0 and not below_cutoff})
    if abs(altitude) > 1e-6:
        notes.append(f'The mission ends {altitude:+.3g} m from the take-off altitude')
    remaining = (usable_ah - used_ah) / usable_ah * 100
    flown = [r for r in rows if r['throttle'] is not None]
    summary = {'mission_time_min': clock / 60, 'mission_distance_km': distance / 1000, 'energy_used_wh': energy_wh,
               'charge_used_ah': used_ah, 'usable_capacity_used_pct': used_ah / usable_ah * 100,
               'remaining_usable_pct': remaining, 'reserve_pct': reserve_pct, 'reserve_margin_pct': remaining - reserve_pct,
               'final_state_of_charge_pct': (1 - used_ah / capacity_ah) * 100,
               'max_throttle': max(r['throttle'] for r in flown) if flown else None,
               'max_motor_current_a': max(r['motor_current_a'] for r in flown) if flown else None,
               'min_battery_voltage_v': min(r['battery_voltage_end_v'] for r in flown) if flown else None,
               'hover_induced_velocity_m_s': v_hover,
               'feasible': float(all(r['feasible'] for r in rows) and remaining >= reserve_pct)}
    if remaining < 0:
        notes.append(f'The mission needs {used_ah / usable_ah * 100:.0f} % of the usable capacity: the battery is empty before the end')
    elif remaining < reserve_pct:
        notes.append(f'Only {remaining:.0f} % of the usable capacity is left, below the {reserve_pct:g} % reserve')
    if any(not r['feasible'] for r in rows):
        notes.append('At least one segment exceeds full throttle or the motor current limit')
    return {'rows': rows, 'summary': summary, 'notes': notes}



# ------------------------------------------------------------------ arm vibration

def cantilever_tip_mass_frequency(ei_nm2, mass_per_length_kg_m, length_m, tip_mass_kg):
    """First bending frequency (Hz) of a uniform Euler–Bernoulli cantilever with a point mass at its free end: the root
    βL of 1 + cos βL cosh βL + μ βL (cos βL sinh βL − sin βL cosh βL) = 0, μ = M/(mL), and ω = (βL)² √(EI/(m L⁴)).
    μ = 0 gives βL = 1.8751 (the bare cantilever)."""
    from scipy.optimize import brentq
    if min(ei_nm2, mass_per_length_kg_m, length_m) <= 0 or tip_mass_kg < 0:
        raise DroneError('The arm needs positive stiffness, mass and length')
    mu = tip_mass_kg / (mass_per_length_kg_m * length_m)

    def characteristic(x):
        return 1 + math.cos(x) * math.cosh(x) + mu * x * (math.cos(x) * math.sinh(x) - math.sin(x) * math.cosh(x))
    root = brentq(characteristic, 1e-6, 1.8751041)
    return root**2 * math.sqrt(ei_nm2 / (mass_per_length_kg_m * length_m**4)) / (2 * math.pi)


def arm_vibration(vehicle, tube, hover_rpm, max_rpm, blades):
    """First bending frequency of an arm (a round tube clamped into the body at its root radius, by default a quarter of
    the arm length, the motor and propeller at its end) against
    the rotor speed (1P) between hover and full throttle and the blade-passing frequency at hover. `tube`: outer diameter,
    wall thickness, Young modulus and density."""
    try:
        D, t = float(tube['outer_diameter_m']), float(tube['wall_m'])
        E, rho = float(tube['E_pa']), float(tube['density_kg_m3'])
    except (KeyError, TypeError, ValueError) as exc:
        raise DroneError('Arm tube: outer_diameter_m, wall_m, E_pa and density_kg_m3 are needed') from exc
    if not 0 < t < D / 2 or E <= 0 or rho <= 0:
        raise DroneError('Arm tube: 0 < wall < radius and positive modulus and density')
    d = D - 2 * t
    second_moment = math.pi * (D**4 - d**4) / 64
    area = math.pi * (D**2 - d**2) / 4
    length = float(vehicle['arm_length_m']) - float(tube.get('root_radius_m') or 0.25 * float(vehicle['arm_length_m']))
    n = len(vehicle['rotors'])
    tip = vehicle['motor']['mass_kg'] + vehicle['mass_breakdown_kg'].get('propellers', 0.0) / n
    f = cantilever_tip_mass_frequency(E * second_moment, rho * area, length, tip)
    one_p = (hover_rpm / 60, max_rpm / 60)
    passing = blades * hover_rpm / 60
    inside = one_p[0] <= f <= one_p[1]
    margin = min(abs(f - x) / x for x in (*one_p, passing)) * 100
    return {'arm_frequency_hz': f, 'rotor_frequency_hover_hz': one_p[0], 'rotor_frequency_max_hz': one_p[1],
            'blade_passing_hover_hz': passing, 'arm_in_rotor_band': float(inside), 'arm_frequency_margin_pct': -margin if inside else margin,
            'arm_mass_kg': rho * area * length, 'arm_tip_mass_kg': tip}
