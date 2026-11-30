"""Linear wind-turbine models for control design and LQR / Kalman (LQG) synthesis.

Model about a steady operating point (wind speed V₀, rotor speed Ω₀, collective pitch β₀, generator torque T₀),
in deviation coordinates, with the aerodynamic torque Q and thrust T from a smooth (bicubic) fit of Nova's
Cp(λ, β) and C_T(λ, β) tables:

* drivetrain (rigid, low-speed shaft): J δΩ̇ = Q_Ω δΩ + Q_β δβ + Q_V (δV − δẋ) − N δT_g;
* first fore-aft tower mode, as the tower-top displacement x (optional): m ẍ + c ẋ + k x = T_Ω δΩ + T_β δβ + T_V (δV − ẋ),
  so the aerodynamic damping −T_V ẋ is part of the model; m, k, c from the first fore-aft mode of the 3-D tower beam
  with the nacelle and the rotor as rigid bodies on top (or given directly);
* pitch actuator: first order (time constant) or second order (natural frequency, damping), or ideal;
* generator-torque actuator: first order or ideal; or the torque is not a control input but follows the
  constant-power (T_g = P / (η N Ω)) or the constant-torque law.

Inputs: pitch command [deg] and/or torque command [N·m, generator side]; disturbance: wind speed δV [m/s].
Outputs: rotor speed [rad/s], tower-top displacement, velocity and acceleration, pitch, generator torque,
electrical power and rotor thrust.

LQR: u = −K x − K_i z minimises ∫ (xᵀQx + zᵀQ_i z + uᵀRu) dt, with z the integral of the selected output
errors; the weights may be given as Bryson maximum deviations. Kalman: steady-state observer from the wind
disturbance intensity and the measurement-noise variances; optionally the wind speed is a random-walk state
of the observer (wind-speed estimator) and the controller can cancel its effect on the integrated outputs.
"""
import math

import numpy as np


class DesignError(ValueError):
    pass


STATE_SIGNALS = {'rotor_speed': 'rotor_speed', 'tower_fa': 'tower_top_fa', 'tower_fa_velocity': 'tower_top_fa_velocity',
                 'pitch': 'pitch', 'pitch_rate': 'pitch_rate', 'gen_torque': 'gen_torque', 'wind_speed': 'wind_speed'}


class AeroTable:
    """Smooth aerodynamic torque and thrust of the rotor from tabulated Cp(λ, β), C_T(λ, β)."""

    def __init__(self, tsr, pitch, cp, ct, radius_m, density_kg_m3):
        from scipy.interpolate import RectBivariateSpline
        tsr, pitch = np.asarray(tsr, float), np.asarray(pitch, float)
        k = (min(3, len(tsr) - 1), min(3, len(pitch) - 1))
        self.cp = RectBivariateSpline(tsr, pitch, np.asarray(cp, float), kx=k[0], ky=k[1])
        self.ct = RectBivariateSpline(tsr, pitch, np.asarray(ct, float), kx=k[0], ky=k[1])
        self.tsr, self.pitch = tsr, pitch
        self.R, self.rho = float(radius_m), float(density_kg_m3)
        self.area = math.pi * self.R**2

    def coefficients(self, lam, beta):
        lam = min(max(lam, self.tsr[0]), self.tsr[-1])
        beta = min(max(beta, self.pitch[0]), self.pitch[-1])
        return float(self.cp(lam, beta)[0, 0]), float(self.ct(lam, beta)[0, 0])

    def loads(self, V, omega, beta):
        """Aerodynamic torque [N·m] and thrust [N]."""
        V = max(V, 0.1)
        lam = omega * self.R / V
        cp, ct = self.coefficients(lam, beta)
        q = 0.5 * self.rho * self.area * V**2
        return q * V * cp / max(omega, 1e-6), q * ct

    def optimum(self, beta):
        grid = np.linspace(self.tsr[0], self.tsr[-1], 400)
        values = [self.coefficients(lam, beta)[0] for lam in grid]
        k = int(np.argmax(values))
        return float(grid[k]), float(values[k])


def operating_point(aero, V, *, rated_power_w, rated_speed_rad_s, gearbox_ratio=1.0, efficiency=1.0, fine_pitch_deg=0.0,
                    min_speed_rad_s=0.0, max_pitch_deg=None, torque_law='constant_power'):
    """Steady operating point of a variable-speed, pitch-regulated turbine at wind speed V."""
    from scipy.optimize import brentq
    N = gearbox_ratio
    lam_opt, _ = aero.optimum(fine_pitch_deg)
    omega = min(max(lam_opt * V / aero.R, min_speed_rad_s), rated_speed_rad_s)
    Q, T = aero.loads(V, omega, fine_pitch_deg)
    power = Q * omega * efficiency
    if omega < rated_speed_rad_s - 1e-9 or power <= rated_power_w:
        region = '2' if omega < rated_speed_rad_s - 1e-9 else '2.5'
        if omega <= min_speed_rad_s + 1e-9 and min_speed_rad_s > 0:
            region = '1.5'
        return {'wind_speed': V, 'rotor_speed': omega, 'pitch': fine_pitch_deg, 'gen_torque': Q / N, 'aero_torque': Q, 'thrust': T,
                'power': power, 'region': region}
    omega = rated_speed_rad_s
    torque = rated_power_w / (efficiency * N * omega)
    high = max_pitch_deg if max_pitch_deg is not None else aero.pitch[-1]

    def residual(beta):
        return aero.loads(V, omega, beta)[0] - N * torque
    if residual(fine_pitch_deg) * residual(high) > 0:
        raise DesignError(f'No pitch angle up to {high:g}° holds rated power at {V:g} m/s (extend the pitch grid)')
    beta = brentq(residual, fine_pitch_deg, high, xtol=1e-6)
    Q, T = aero.loads(V, omega, beta)
    return {'wind_speed': V, 'rotor_speed': omega, 'pitch': beta, 'gen_torque': torque, 'aero_torque': Q, 'thrust': T,
            'power': rated_power_w, 'region': '3', 'torque_law': torque_law}


def derivatives(aero, op):
    """Central-difference partial derivatives of torque and thrust at the operating point."""
    V, w, b = op['wind_speed'], op['rotor_speed'], op['pitch']
    out = {}
    for name, (dv, dw, db) in (('V', (0.05, 0, 0)), ('omega', (0, 0.002 * max(w, 0.1), 0)), ('beta', (0, 0, 0.05))):
        h = dv or dw or db
        Qp, Tp = aero.loads(V + dv, w + dw, b + db)
        Qm, Tm = aero.loads(V - dv, w - dw, b - db)
        out[f'dQ_d{name}'], out[f'dT_d{name}'] = (Qp - Qm) / (2 * h), (Tp - Tm) / (2 * h)
    return out


def linear_model(aero, op, *, inertia_kg_m2, gearbox_ratio=1.0, efficiency=1.0, tower=None, pitch_actuator=None, torque_actuator=None,
                 controls=('pitch', 'torque'), torque_law=None):
    """State-space model (A, B, C, D) and disturbance input Bw about an operating point.

    tower: {'mass_kg', 'stiffness_n_m', 'damping_ns_m'} of the first fore-aft mode at the tower top, or None.
    pitch_actuator: None/ideal, {'kind': 'first_order', 'time_constant_s'} or {'kind': 'second_order', 'frequency_hz', 'damping'}.
    torque_actuator: None/ideal or {'kind': 'first_order', 'time_constant_s'}.
    controls: subset of ('pitch', 'torque'); without 'torque' the generator torque follows `torque_law`."""
    d = derivatives(aero, op)
    J, N = float(inertia_kg_m2), float(gearbox_ratio)
    if J <= 0:
        raise DesignError('The rotor inertia must be positive')
    controls = tuple(controls)
    if not controls or any(c not in ('pitch', 'torque') for c in controls):
        raise DesignError('controls must be pitch and/or torque')
    states = ['rotor_speed']
    if tower:
        states += ['tower_fa', 'tower_fa_velocity']
    pitch_kind = (pitch_actuator or {}).get('kind', 'ideal') if 'pitch' in controls else 'fixed'
    if pitch_kind == 'first_order':
        states += ['pitch']
    elif pitch_kind == 'second_order':
        states += ['pitch', 'pitch_rate']
    torque_kind = (torque_actuator or {}).get('kind', 'ideal') if 'torque' in controls else 'law'
    if torque_kind == 'first_order':
        states += ['gen_torque']
    inputs = [f'{c}_command' for c in controls]
    n, m = len(states), len(inputs)
    S = {s: i for i, s in enumerate(states)}
    U = {u: i for i, u in enumerate(inputs)}
    A, B, Bw = np.zeros((n, n)), np.zeros((n, m)), np.zeros((n, 1))

    # pitch and generator torque as linear combinations of states and inputs: value = Px·x + Pu·u
    def pitch_map():
        x, u = np.zeros(n), np.zeros(m)
        if 'pitch' in S:
            x[S['pitch']] = 1.0
        elif 'pitch_command' in U:
            u[U['pitch_command']] = 1.0
        return x, u

    def torque_map():
        x, u = np.zeros(n), np.zeros(m)
        if 'gen_torque' in S:
            x[S['gen_torque']] = 1.0
        elif 'torque_command' in U:
            u[U['torque_command']] = 1.0
        else:
            law = torque_law or ('constant_power' if op.get('region') == '3' else 'optimal')
            if law == 'constant_power':
                x[S['rotor_speed']] = -op['gen_torque'] / op['rotor_speed']
            elif law == 'optimal':  # T_g = k Ω², k = T₀ / Ω₀²
                x[S['rotor_speed']] = 2 * op['gen_torque'] / op['rotor_speed']
            elif law != 'constant_torque':
                raise DesignError('torque_law must be constant_power, constant_torque or optimal')
        return x, u
    px, pu = pitch_map()
    tx, tu = torque_map()
    w = S['rotor_speed']
    A[w, w] += d['dQ_domega'] / J
    A[w] += (d['dQ_dbeta'] * px - N * tx) / J
    B[w] += (d['dQ_dbeta'] * pu - N * tu) / J
    Bw[w, 0] = d['dQ_dV'] / J
    if tower:
        x, v = S['tower_fa'], S['tower_fa_velocity']
        mass, k, c = float(tower['mass_kg']), float(tower['stiffness_n_m']), float(tower.get('damping_ns_m', 0.0))
        if mass <= 0 or k <= 0:
            raise DesignError('Tower modal mass and stiffness must be positive')
        A[x, v] = 1.0
        A[v, x] = -k / mass
        A[v, v] = (-c - d['dT_dV']) / mass
        A[v, w] += d['dT_domega'] / mass
        A[v] += d['dT_dbeta'] * px / mass
        B[v] += d['dT_dbeta'] * pu / mass
        Bw[v, 0] = d['dT_dV'] / mass
        A[w, v] += -d['dQ_dV'] / J  # relative wind V − ẋ
    if pitch_kind == 'first_order':
        tau = float(pitch_actuator.get('time_constant_s', 0.1))
        if tau <= 0:
            raise DesignError('The pitch-actuator time constant must be positive')
        A[S['pitch'], S['pitch']] = -1 / tau
        B[S['pitch'], U['pitch_command']] = 1 / tau
    elif pitch_kind == 'second_order':
        wn = 2 * math.pi * float(pitch_actuator.get('frequency_hz', 1.6))
        zeta = float(pitch_actuator.get('damping', 0.8))
        p, r = S['pitch'], S['pitch_rate']
        A[p, r] = 1.0
        A[r, p], A[r, r] = -wn**2, -2 * zeta * wn
        B[r, U['pitch_command']] = wn**2
    if torque_kind == 'first_order':
        tau = float(torque_actuator.get('time_constant_s', 0.02))
        if tau <= 0:
            raise DesignError('The torque-actuator time constant must be positive')
        A[S['gen_torque'], S['gen_torque']] = -1 / tau
        B[S['gen_torque'], U['torque_command']] = 1 / tau
    # outputs
    outputs, C, D = [], [], []

    def add(name, cx, du):
        outputs.append(name)
        C.append(cx)
        D.append(du)
    e = np.eye(n)
    add('rotor_speed', e[w], np.zeros(m))
    if tower:
        add('tower_top_fa', e[S['tower_fa']], np.zeros(m))
        add('tower_top_fa_velocity', e[S['tower_fa_velocity']], np.zeros(m))
        add('tower_top_fa_acceleration', A[S['tower_fa_velocity']], B[S['tower_fa_velocity']])
    add('pitch', px, pu)
    add('gen_torque', tx, tu)
    eta = float(efficiency)
    add('power', eta * N * (op['gen_torque'] * e[w] + op['rotor_speed'] * tx), eta * N * op['rotor_speed'] * tu)
    thrust_x = d['dT_domega'] * e[w] + d['dT_dbeta'] * px
    if tower:
        thrust_x = thrust_x - d['dT_dV'] * e[S['tower_fa_velocity']]
    add('thrust', thrust_x, d['dT_dbeta'] * pu)
    C, D = np.array(C), np.array(D)
    Dw = np.zeros((len(outputs), 1))
    Dw[outputs.index('thrust'), 0] = d['dT_dV']
    if tower:
        Dw[outputs.index('tower_top_fa_acceleration'), 0] = Bw[S['tower_fa_velocity'], 0]
    x0 = np.array([{'rotor_speed': op['rotor_speed'], 'pitch': op['pitch'], 'gen_torque': op['gen_torque']}.get(s, 0.0) for s in states])
    u0 = np.array([op['pitch'] if u == 'pitch_command' else op['gen_torque'] for u in inputs])
    y0 = np.array([{'rotor_speed': op['rotor_speed'], 'pitch': op['pitch'], 'gen_torque': op['gen_torque'], 'power': op['power'],
                    'thrust': op['thrust']}.get(o, 0.0) for o in outputs])
    return {'states': states, 'inputs': inputs, 'outputs': outputs, 'A': A, 'B': B, 'Bw': Bw, 'C': C, 'D': D, 'Dw': Dw,
            'x0': x0, 'u0': u0, 'y0': y0, 'operating_point': op, 'derivatives': d}


def tower_mode(tower, nacelle=None, top_mass_kg=0.0, damping_pct=None):
    """First fore-aft mode of the tower as an equivalent tower-top mass, stiffness and damping."""
    from . import coupled, modal
    bodies = []
    if nacelle:
        bodies.append((nacelle['mass_kg'], (nacelle['cm_up_m'], nacelle['cm_lateral_m'], nacelle['cm_downwind_m']),
                       np.diag([nacelle['yaw_inertia_kg_m2'], 0.0, 0.0])))
        offset = (nacelle['tower_top_to_shaft_m'], 0.0, nacelle['overhang_m'])
    else:
        offset = (0.0, 0.0, 0.0)
    if top_mass_kg:
        bodies.append((float(top_mass_kg), offset, np.zeros((3, 3))))
    ratio = (tower.get('damping_pct', 1.0) if damping_pct is None else damping_pct) / 100
    basis = coupled.Tower(modal.tower_beam(tower, bodies), {'fa': 1}, ratio)
    phi = float(basis.A_u[2, 0])
    if abs(phi) < 1e-12:
        raise DesignError('The first fore-aft tower mode has no tower-top motion')
    omega = float(basis.natural[0])
    mass = 1.0 / phi**2
    return {'mass_kg': mass, 'stiffness_n_m': mass * omega**2, 'damping_ns_m': 2 * ratio * mass * omega, 'frequency_hz': omega / (2 * math.pi)}


def _weights(names, spec, label):
    """Diagonal weights from {name: weight} or Bryson maxima {name: {'max': value}}; missing names get 0."""
    spec = spec or {}
    unknown = set(spec) - set(names)
    if unknown:
        raise DesignError(f'{label}: unknown names {", ".join(sorted(unknown))} (available: {", ".join(names)})')
    out = []
    for name in names:
        item = spec.get(name, 0.0)
        if isinstance(item, dict):
            peak = float(item.get('max', 0.0))
            if peak <= 0:
                raise DesignError(f'{label}: {name} maximum must be positive')
            out.append(1.0 / peak**2)
        else:
            value = float(item)
            if value < 0 or not math.isfinite(value):
                raise DesignError(f'{label}: {name} weight must be non-negative')
            out.append(value)
    return np.diag(out)


def lqr(model, *, state_weights, input_weights, integral_outputs=(), integral_weights=None, input_rate_weights=None):
    """Continuous LQR with optional integral action on outputs. Returns K, Ki and the closed-loop poles.

    With `input_rate_weights` the inputs become states and their rates the control variables (u̇ = v), so the design
    penalises how fast the actuators move (pitch rate); then `input_weights` act on the input levels and may be zero,
    and the result also holds Ku, the feedback of the current input deviation."""
    from scipy.linalg import solve_continuous_are
    A, B, C, D = model['A'], model['B'], model['C'], model['D']
    n, m = B.shape
    Q = _weights(model['states'], state_weights, 'State weights')
    R = _weights(model['inputs'], input_weights, 'Input weights')
    rate = input_rate_weights is not None
    if rate:
        Rv = _weights(model['inputs'], input_rate_weights, 'Input-rate weights')
        if np.any(np.diag(Rv) <= 0):
            raise DesignError('Every control input needs a positive rate weight')
        A = np.block([[A, B], [np.zeros((m, n + m))]])
        Q = np.block([[Q, np.zeros((n, m))], [np.zeros((m, n)), R]])
        C = np.hstack([C, D])
        D = np.zeros_like(D)
        B = np.vstack([np.zeros((n, m)), np.eye(m)])
        R = Rv
    elif np.any(np.diag(R) <= 0):
        raise DesignError('Every control input needs a positive weight')
    size = A.shape[0]
    rows = []
    for name in integral_outputs:
        if name not in model['outputs']:
            raise DesignError(f'Integral output {name} is not a model output ({", ".join(model["outputs"])})')
        rows.append(model['outputs'].index(name))
    k = len(rows)
    if k:
        if np.any(np.abs(D[rows]) > 0):
            raise DesignError('Integrated outputs must not depend directly on the inputs')
        Aa = np.zeros((size + k, size + k))
        Aa[:size, :size] = A
        Aa[size:, :size] = C[rows]
        Ba = np.vstack([B, np.zeros((k, m))])
        Qa = np.zeros((size + k, size + k))
        Qa[:size, :size] = Q
        Qa[size:, size:] = _weights(list(integral_outputs), integral_weights, 'Integral weights')
    else:
        Aa, Ba, Qa = A, B, Q
    try:
        P = solve_continuous_are(Aa, Ba, Qa, R)
    except (np.linalg.LinAlgError, ValueError) as exc:
        raise DesignError(f'Riccati equation has no stabilising solution ({exc}); check that the weighted states are controllable') from exc
    Ka = np.linalg.solve(R, Ba.T @ P)
    poles = np.linalg.eigvals(Aa - Ba @ Ka)
    if np.any(poles.real >= 0):
        raise DesignError('The LQR closed loop is not stable; increase the state or integral weights')
    return {'K': Ka[:, :n], 'Ku': Ka[:, n:size] if rate else None, 'Ki': Ka[:, size:] if k else None, 'poles': poles,
            'integral_rows': rows}


def kalman(model, *, measured, measurement_noise, wind_intensity, state_noise=None, estimate_wind=False):
    """Steady-state Kalman observer on the measured outputs. Returns the observer model and its gain L."""
    from scipy.linalg import solve_continuous_are
    A, B, C, D, Bw, Dw = model['A'], model['B'], model['C'], model['D'], model['Bw'], model['Dw']
    rows = []
    for name in measured:
        if name not in model['outputs']:
            raise DesignError(f'Measured output {name} is not a model output ({", ".join(model["outputs"])})')
        rows.append(model['outputs'].index(name))
    if not rows:
        raise DesignError('The observer needs at least one measured output')
    Cm, Dm = C[rows], D[rows]
    states = list(model['states'])
    if estimate_wind:
        n = A.shape[0]
        A = np.block([[A, Bw], [np.zeros((1, n + 1))]])
        B = np.vstack([B, np.zeros((1, B.shape[1]))])
        Cm = np.hstack([Cm, Dw[rows]])
        G = np.zeros((n + 1, 1))
        G[-1, 0] = 1.0  # wind random walk
        states.append('wind_speed')
    else:
        G = Bw
    W = np.atleast_2d(float(wind_intensity))
    if W[0, 0] <= 0:
        raise DesignError('wind_intensity must be positive')
    Qn = G @ W @ G.T
    if state_noise:
        Qn = Qn + _weights(states, state_noise, 'State noise')
    Qn = Qn + 1e-9 * np.eye(A.shape[0]) * max(np.max(np.abs(Qn)), 1e-12)
    noise = measurement_noise or {}
    variances = []
    for name in measured:
        value = float(noise.get(name, 0.0))
        if value <= 0:
            raise DesignError(f'Measurement-noise variance of {name} must be positive')
        variances.append(value)
    Rn = np.diag(variances)
    try:
        P = solve_continuous_are(A.T, Cm.T, Qn, Rn)
    except (np.linalg.LinAlgError, ValueError) as exc:
        raise DesignError(f'Kalman Riccati equation has no solution ({exc}); check that the states are observable') from exc
    L = P @ Cm.T @ np.linalg.inv(Rn)
    poles = np.linalg.eigvals(A - L @ Cm)
    return {'A': A, 'B': B, 'C': Cm, 'D': Dm, 'L': L, 'states': states, 'poles': poles, 'measured': list(measured)}


def poles_table(poles):
    rows = []
    for p in sorted(poles, key=lambda z: (abs(z), z.imag)):
        if p.imag < -1e-12:
            continue
        wn = abs(p)
        rows.append({'real': float(p.real), 'imag': float(p.imag), 'frequency_hz': float(wn / (2 * math.pi)),
                     'damping_ratio': float(-p.real / wn) if wn > 0 else 1.0})
    return rows
