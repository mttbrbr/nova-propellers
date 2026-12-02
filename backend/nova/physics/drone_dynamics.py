"""Multirotor flight dynamics and flight control for the control simulation.

Plant (`MultirotorPlant`)
-------------------------
Rigid body with six degrees of freedom: position and velocity in north–east–down axes, attitude as a unit quaternion
(body x forward, y right, z down), body rates with a diagonal inertia, Euler's equations J ω̇ = M − ω × Jω. Each rotor
turns at a speed that follows the steady speed of its throttle with a first-order lag τ; thrust and torque come from
the propeller's hover map T(n), Q(n) (blade-element momentum of the rotor block), so inflow changes in climb and
forward flight, rotor gyroscopic moments and blade flapping are left out. Body drag ½ ρ C_D A |v_rel| v_rel on the air
velocity, with the wind (north, east, down) read from signals. Fourth-order Runge–Kutta with sub-steps; the ground is
the plane at zero altitude (the vehicle stops there).

Throttle → steady speed: the motor with the throttle times the battery voltage, I = (dV − n/K_v)/R, balancing the
propeller torque, K_t (I − I₀) = Q(n).

Controller (`MultirotorController`)
-----------------------------------
Cascade: position (P) → velocity (PI) → acceleration → roll and pitch angle; angle (P) → body rate (PID) → moments;
altitude (PID on the vertical acceleration) → collective thrust. Mixer: the allocation matrix's pseudo-inverse; when a
rotor would leave 0 … T_max the yaw moment is scaled down first, then roll and pitch (thrust is kept). Thrust → speed
from the inverse map, speed → throttle from the steady motor equation, so the motor model is a feedforward.

Gains from bandwidths (rad/s = 2π f): rate loop K_p = J ω_r, K_i = K_p ω_r / 6, K_d = J · 0 (optional); angle K = ω_a;
velocity K_p = ω_v, K_i = ω_v² / 4; position K = ω_p; altitude ω_z with damping 0.8. The rate loop's crossover, phase
and gain margins are computed with the motor lag and one controller step of delay.
"""
import math

import numpy as np

G = 9.80665
MAX_SUBSTEPS = 50


class DynamicsError(ValueError):
    pass


# ------------------------------------------------------------------ model tables (built by the blocks)

def model(vehicle, rotor, points=16):
    """JSON-ready tables of a vehicle and its propeller: speed grid, hover thrust and torque, battery voltage."""
    from .drone import full_throttle
    motor, battery = vehicle['motor'], vehicle['battery']
    voltage = battery['open_circuit_v']
    top = full_throttle(rotor, motor, voltage)['rpm']
    rpm = np.linspace(0.04 * top, 1.08 * top, points)
    loads = [rotor.operate(n) for n in rpm]
    rpm = np.concatenate([[0.0], rpm])
    thrust = np.concatenate([[0.0], [p['thrust_n'] for p in loads]])
    torque = np.concatenate([[0.0], [p['torque_nm'] for p in loads]])
    rotors_ = vehicle['rotors']
    return {'mass_kg': vehicle['mass_kg'], 'inertia_kg_m2': list(vehicle['inertia_kg_m2']), 'drag_area_m2': vehicle['drag_area_m2'],
            'density_kg_m3': rotor.rho, 'positions_m': [r['position_m'] for r in rotors_], 'spins': [r['spin'] for r in rotors_],
            'rpm': rpm.tolist(), 'thrust_n': thrust.tolist(), 'torque_nm': torque.tolist(), 'battery_v': voltage,
            'kv_rpm_per_v': motor['kv_rpm_per_v'], 'resistance_ohm': motor['resistance_ohm'],
            'no_load_current_a': motor['no_load_current_a'], 'torque_constant_nm_per_a': motor['torque_constant_nm_per_a']}


class Tables:
    def __init__(self, m):
        self.m = m
        self.rpm, self.T, self.Q = (np.asarray(m[k], float) for k in ('rpm', 'thrust_n', 'torque_nm'))
        if np.any(np.diff(self.rpm) <= 0) or np.any(np.diff(self.T) <= 0):
            raise DynamicsError('The propeller map must increase with the rotor speed')
        self.max_rpm = float(self.rpm[-1])
        # steady speed against throttle from the motor balance, on a fine grid
        d = np.linspace(0.0, 1.0, 201)
        steady = [self._balance(x) for x in d]
        self.throttle_grid, self.steady_rpm = d, np.asarray(steady)

    def thrust(self, n):
        return np.interp(n, self.rpm, self.T)

    def torque(self, n):
        return np.interp(n, self.rpm, self.Q)

    def rpm_for_thrust(self, T):
        return np.interp(T, self.T, self.rpm)

    def _balance(self, d):
        m = self.m
        V = d * m['battery_v']
        lo, hi = 0.0, min(self.max_rpm, V * m['kv_rpm_per_v'])
        if hi <= 0:
            return 0.0
        def f(n):
            current = (V - n / m['kv_rpm_per_v']) / max(m['resistance_ohm'], 1e-9)
            return m['torque_constant_nm_per_a'] * (current - m['no_load_current_a']) - self.torque(n)
        if f(lo) <= 0:
            return 0.0
        if f(hi) > 0:
            return hi
        for _ in range(50):
            mid = 0.5 * (lo + hi)
            lo, hi = (mid, hi) if f(mid) > 0 else (lo, mid)
        return 0.5 * (lo + hi)

    def steady(self, d):
        return np.interp(np.clip(d, 0.0, 1.0), self.throttle_grid, self.steady_rpm)

    def throttle(self, n):
        """Throttle that holds a rotor speed in steady state (the motor equation)."""
        m = self.m
        current = self.torque(n) / m['torque_constant_nm_per_a'] + m['no_load_current_a']
        return np.clip((n / m['kv_rpm_per_v'] + current * m['resistance_ohm']) / m['battery_v'], 0.0, 1.0)

    @property
    def max_thrust(self):
        return float(self.thrust(self.steady(1.0)))


def allocation(m, kappa):
    A = np.zeros((4, len(m['spins'])))
    for i, ((x, y, _), s) in enumerate(zip(m['positions_m'], m['spins'])):
        A[:, i] = [1.0, -y, x, s * kappa]
    return A


def euler(q):
    """Roll, pitch, yaw (rad, ZYX) of a body-to-NED quaternion."""
    w, x, y, z = q
    roll = math.atan2(2 * (w * x + y * z), 1 - 2 * (x * x + y * y))
    pitch = math.asin(max(-1.0, min(1.0, 2 * (w * y - z * x))))
    yaw = math.atan2(2 * (w * z + x * y), 1 - 2 * (y * y + z * z))
    return roll, pitch, yaw


def _quat_from_euler(roll, pitch, yaw):
    cr, sr, cp, sp, cy, sy = (f(a / 2) for a in (roll, pitch, yaw) for f in (math.cos, math.sin))
    return np.array([cr * cp * cy + sr * sp * sy, sr * cp * cy - cr * sp * sy, cr * sp * cy + sr * cp * sy, cr * cp * sy - sr * sp * cy])


def _names(item, keys, defaults):
    return {k: str(item.get(f'{k}_signal') or defaults[k]) for k in keys}


PLANT_SIGNALS = {'north': 'north', 'east': 'east', 'altitude': 'altitude', 'velocity_north': 'velocity_north',
                 'velocity_east': 'velocity_east', 'climb_rate': 'climb_rate', 'roll': 'roll', 'pitch': 'pitch', 'yaw': 'yaw',
                 'roll_rate': 'roll_rate', 'pitch_rate': 'pitch_rate', 'yaw_rate': 'yaw_rate', 'thrust': 'thrust',
                 'wind_north': 'wind_north', 'wind_east': 'wind_east', 'wind_down': 'wind_down', 'motor_prefix': 'motor_'}


class MultirotorPlant:
    def __init__(self, item):
        self.m = item['model']
        self.tables = Tables(self.m)
        self.n = len(self.m['spins'])
        self.names = _names(item, PLANT_SIGNALS, PLANT_SIGNALS)
        self.tau = float(item.get('motor_time_constant_s', 0.03))
        if self.tau <= 0:
            raise DynamicsError('motor_time_constant_s must be positive')
        self.substeps = int(item.get('substeps', 4))
        if not 1 <= self.substeps <= MAX_SUBSTEPS:
            raise DynamicsError(f'substeps must be in 1–{MAX_SUBSTEPS}')
        self.mass = float(self.m['mass_kg'])
        hover = float(self.tables.rpm_for_thrust(self.mass * G / self.n))
        self.hover_throttle = float(self.tables.throttle(hover))
        self.x = np.concatenate([[0.0, 0.0, -float(item.get('initial_altitude_m', 10.0))], np.zeros(3),
                                 _quat_from_euler(0.0, 0.0, math.radians(float(item.get('initial_yaw_deg', 0.0)))), np.zeros(3),
                                 np.full(self.n, hover)])
        self.J = np.asarray(self.m['inertia_kg_m2'], float)
        if np.any(self.J <= 0):
            raise DynamicsError('The inertia must be positive')
        positions = np.asarray(self.m['positions_m'], float)
        self.xs, self.ys = positions[:, 0], positions[:, 1]
        self.spins = np.asarray(self.m['spins'], float)
        self.drag = 0.5 * self.m['density_kg_m3'] * self.m['drag_area_m2']
        # Fault injection: from `time_s` on, rotor `motor` (1-based) delivers only `effectiveness` of its thrust and torque
        # (a damaged propeller or a motor losing power); the controller is not told.
        self.effect = np.ones(self.n)
        failure = item.get('failure') or {}
        self.failure = None
        if failure.get('motor'):
            k = int(failure['motor'])
            e = float(failure.get('effectiveness', 0.0))
            if not 1 <= k <= self.n or not 0 <= e <= 1:
                raise DynamicsError(f'Failure: motor 1–{self.n} and effectiveness 0–1')
            self.failure = (k - 1, float(failure.get('time_s', 0.0)), e)

    # state vector: position (3, NED), velocity (3), quaternion (4), body rates (3), rotor speeds (n)
    def _derivative(self, x, steady, wind):
        n = x[13:]
        T = np.interp(n, self.tables.rpm, self.tables.T) * self.effect
        Q = np.interp(n, self.tables.rpm, self.tables.Q) * self.effect
        w0, w1, w2, w3 = x[6:10]
        total = T.sum()
        # body −z thrust in NED: −T × (third column of the rotation matrix)
        thrust = -total * np.array([2 * (w1 * w3 + w0 * w2), 2 * (w2 * w3 - w0 * w1), 1 - 2 * (w1 * w1 + w2 * w2)])
        rel = x[3:6] - wind
        drag = -self.drag * math.sqrt(rel @ rel) * rel
        a = (thrust + drag) / self.mass
        a[2] += G
        p, q, r = x[10:13]
        moment = np.array([-(self.ys @ T), self.xs @ T, self.spins @ Q])
        Jw = self.J * x[10:13]
        dw = (moment - np.array([q * Jw[2] - r * Jw[1], r * Jw[0] - p * Jw[2], p * Jw[1] - q * Jw[0]])) / self.J
        dq = 0.5 * np.array([-w1 * p - w2 * q - w3 * r, w0 * p + w2 * r - w3 * q, w0 * q - w1 * r + w3 * p, w0 * r + w1 * q - w2 * p])
        out = np.empty_like(x)
        out[0:3], out[3:6], out[6:10], out[10:13], out[13:] = x[3:6], a, dq, dw, (steady - n) / self.tau
        return out

    def publish(self, signals):
        x, n = self.x, self.names
        roll, pitch, yaw = euler(x[6:10])
        values = {'north': x[0], 'east': x[1], 'altitude': -x[2], 'velocity_north': x[3], 'velocity_east': x[4], 'climb_rate': -x[5],
                  'roll': math.degrees(roll), 'pitch': math.degrees(pitch), 'yaw': math.degrees(yaw), 'roll_rate': math.degrees(x[10]),
                  'pitch_rate': math.degrees(x[11]), 'yaw_rate': math.degrees(x[12]), 'thrust': float(self.tables.thrust(x[13:]).sum())}
        for key, value in values.items():
            signals[n[key]] = float(value)
        signals['thrust'] = float((self.tables.thrust(x[13:]) * self.effect).sum())
        for i in range(self.n):
            signals[f'{n["motor_prefix"]}{i + 1}_rpm'] = float(x[13 + i])
        for key in ('wind_north', 'wind_east', 'wind_down'):
            signals.setdefault(n[key], 0.0)
        for i in range(self.n):
            signals.setdefault(f'{n["motor_prefix"]}{i + 1}', self.hover_throttle)

    def step(self, t, signals, dt):
        n = self.names
        if self.failure and t >= self.failure[1]:
            self.effect[self.failure[0]] = self.failure[2]
        throttle = np.array([signals.get(f'{n["motor_prefix"]}{i + 1}', 0.0) for i in range(self.n)])
        steady = self.tables.steady(throttle)
        wind = np.array([signals.get(n['wind_north'], 0.0), signals.get(n['wind_east'], 0.0), signals.get(n['wind_down'], 0.0)])
        h = dt / self.substeps
        x = self.x
        f = self._derivative
        for _ in range(self.substeps):
            k1 = f(x, steady, wind)
            k2 = f(x + 0.5 * h * k1, steady, wind)
            k3 = f(x + 0.5 * h * k2, steady, wind)
            k4 = f(x + h * k3, steady, wind)
            x = x + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
            x[6:10] /= math.sqrt(x[6:10] @ x[6:10])
            np.clip(x[13:], 0.0, self.tables.max_rpm, out=x[13:])
            if x[2] > 0:  # ground
                x[2], x[3:6] = 0.0, 0.0
        self.x = x
        self.publish(signals)


# ------------------------------------------------------------------ controller

def gains(m, goals):
    """Cascade gains from bandwidths (Hz) and the inertia."""
    J = np.asarray(m['inertia_kg_m2'], float)
    wr = 2 * math.pi * float(goals.get('rate_bandwidth_hz', 3.0))
    wa = 2 * math.pi * float(goals.get('attitude_bandwidth_hz', 1.2))
    wv = 2 * math.pi * float(goals.get('velocity_bandwidth_hz', 0.4))
    wp = 2 * math.pi * float(goals.get('position_bandwidth_hz', 0.12))
    wz = 2 * math.pi * float(goals.get('altitude_bandwidth_hz', 0.5))
    wy = 2 * math.pi * float(goals.get('yaw_rate_bandwidth_hz', 1.5))
    if min(wr, wa, wv, wp, wz, wy) <= 0:
        raise DynamicsError('Bandwidths must be positive')
    if not (wr > 2 * wa and wa > 2 * wv and wv > 1.5 * wp):
        raise DynamicsError('Each loop must be at least twice as fast as the one around it (rate > 2 × attitude > 4 × velocity)')
    kp_rate = np.array([J[0] * wr, J[1] * wr, J[2] * wy])
    return {'rate_kp': kp_rate.tolist(), 'rate_ki': (kp_rate * np.array([wr, wr, wy]) / 6).tolist(),
            'rate_kd': [float(goals.get('rate_kd_fraction', 0.0)) * k / max(w, 1e-9) for k, w in zip(kp_rate, (wr, wr, wy))],
            'angle_kp': wa, 'velocity_kp': wv, 'velocity_ki': wv**2 / 4, 'position_kp': wp,
            'altitude_kp': wz**2, 'altitude_kd': 2 * 0.8 * wz, 'altitude_ki': wz**3 / 10}


def rate_margins(m, g, tau, dt, axis=0):
    """Crossover, phase and gain margins of the rate loop: C(s) e^{−s dt} / ((τ s + 1) J s)."""
    J = m['inertia_kg_m2'][axis]
    w = np.logspace(-1, 4, 4000)
    s = 1j * w
    C = g['rate_kp'][axis] + g['rate_ki'][axis] / s + g['rate_kd'][axis] * s / (0.005 * s + 1)
    L = C * np.exp(-s * dt) / ((tau * s + 1) * J * s)
    mag, phase = np.abs(L), np.unwrap(np.angle(L))
    cross = np.where((mag[:-1] >= 1) & (mag[1:] < 1))[0]
    out = {'crossover_hz': None, 'phase_margin_deg': None, 'gain_margin_db': None}
    if cross.size:
        i = cross[0]
        out['crossover_hz'] = float(w[i] / (2 * math.pi))
        out['phase_margin_deg'] = float(180 + math.degrees(phase[i]))
    flip = np.where((phase[:-1] > -math.pi) & (phase[1:] <= -math.pi))[0]
    if flip.size:
        out['gain_margin_db'] = float(-20 * math.log10(mag[flip[0]]))
    return out


# Velocity references are optional feed-forward signals (zero when nothing writes them): a moving target is tracked
# without the lag of a pure position loop.
REFERENCE_SIGNALS = {'mode': 'position', 'north_ref': 'north_ref', 'east_ref': 'east_ref', 'altitude_ref': 'altitude_ref',
                     'yaw_ref': 'yaw_ref', 'roll_ref': 'roll_ref', 'pitch_ref': 'pitch_ref',
                     'velocity_north_ref': 'velocity_north_ref', 'velocity_east_ref': 'velocity_east_ref',
                     'climb_rate_ref': 'climb_rate_ref'}


class MultirotorController:
    def __init__(self, item):
        self.m = item['model']
        self.tables = Tables(self.m)
        self.n = len(self.m['spins'])
        self.mode = item.get('mode', 'position')
        if self.mode not in ('position', 'attitude'):
            raise DynamicsError('mode must be position or attitude')
        self.g = item.get('gains') or gains(self.m, item.get('goals') or {})
        self.names = {**_names(item, PLANT_SIGNALS, PLANT_SIGNALS),
                      **{k: str(item.get(f'{k}_signal') or v) for k, v in REFERENCE_SIGNALS.items() if k != 'mode'}}
        self.max_tilt = math.radians(float(item.get('max_tilt_deg', 30.0)))
        self.max_rate = math.radians(float(item.get('max_rate_deg_s', 220.0)))
        self.max_speed = float(item.get('max_speed_m_s', 10.0))
        hover = self.m['mass_kg'] * G / self.n
        self.kappa = float(self.tables.torque(self.tables.rpm_for_thrust(hover)) / hover)
        self.A = allocation(self.m, self.kappa)
        self.Ainv = np.linalg.pinv(self.A)
        self.Tmax = self.tables.max_thrust
        self.i_rate = np.zeros(3)
        self.i_vel = np.zeros(2)
        self.i_alt = 0.0
        self.prev_rate_error = np.zeros(3)
        self.saturation_steps = 0
        self.steps = 0

    def _mix(self, collective, moments):
        """Rotor thrusts for a collective thrust and body moments; yaw yields first, then roll and pitch."""
        def thrusts(scale_rp, scale_y):
            return self.Ainv @ np.array([collective, scale_rp * moments[0], scale_rp * moments[1], scale_y * moments[2]])
        T = thrusts(1.0, 1.0)
        if T.min() >= 0 and T.max() <= self.Tmax:
            return T, False
        lo, hi = 0.0, 1.0
        if np.all((thrusts(1.0, 0.0) >= 0) & (thrusts(1.0, 0.0) <= self.Tmax)):
            for _ in range(20):
                mid = 0.5 * (lo + hi)
                ok = np.all((thrusts(1.0, mid) >= 0) & (thrusts(1.0, mid) <= self.Tmax))
                lo, hi = (mid, hi) if ok else (lo, mid)
            return thrusts(1.0, lo), True
        for _ in range(20):
            mid = 0.5 * (lo + hi)
            ok = np.all((thrusts(mid, 0.0) >= 0) & (thrusts(mid, 0.0) <= self.Tmax))
            lo, hi = (mid, hi) if ok else (lo, mid)
        return np.clip(thrusts(lo, 0.0), 0.0, self.Tmax), True

    def step(self, t, signals, dt):
        n, g = self.names, self.g
        roll, pitch, yaw = (math.radians(signals.get(n[k], 0.0)) for k in ('roll', 'pitch', 'yaw'))
        rates = np.radians([signals.get(n[k], 0.0) for k in ('roll_rate', 'pitch_rate', 'yaw_rate')])
        altitude, climb = signals.get(n['altitude'], 0.0), signals.get(n['climb_rate'], 0.0)
        yaw_ref = math.radians(signals.get(n['yaw_ref'], 0.0))
        if self.mode == 'position':
            pos = np.array([signals.get(n['north'], 0.0), signals.get(n['east'], 0.0)])
            vel = np.array([signals.get(n['velocity_north'], 0.0), signals.get(n['velocity_east'], 0.0)])
            ref = np.array([signals.get(n['north_ref'], 0.0), signals.get(n['east_ref'], 0.0)])
            v_cmd = g['position_kp'] * (ref - pos) + np.array([signals.get(n['velocity_north_ref'], 0.0), signals.get(n['velocity_east_ref'], 0.0)])
            speed = np.linalg.norm(v_cmd)
            if speed > self.max_speed:
                v_cmd *= self.max_speed / speed
            e_v = v_cmd - vel
            self.i_vel = np.clip(self.i_vel + e_v * dt, -5.0, 5.0)
            acc = g['velocity_kp'] * e_v + g['velocity_ki'] * self.i_vel       # NED horizontal acceleration
            fwd = acc[0] * math.cos(yaw) + acc[1] * math.sin(yaw)               # into the heading frame
            right = -acc[0] * math.sin(yaw) + acc[1] * math.cos(yaw)
            pitch_ref = max(-self.max_tilt, min(self.max_tilt, -math.atan2(fwd, G)))
            roll_ref = max(-self.max_tilt, min(self.max_tilt, math.atan2(right * math.cos(pitch_ref), G)))
        else:
            roll_ref = max(-self.max_tilt, min(self.max_tilt, math.radians(signals.get(n['roll_ref'], 0.0))))
            pitch_ref = max(-self.max_tilt, min(self.max_tilt, math.radians(signals.get(n['pitch_ref'], 0.0))))
        # altitude → collective thrust
        e_z = signals.get(n['altitude_ref'], altitude) - altitude
        self.i_alt = max(-5.0, min(5.0, self.i_alt + e_z * dt))
        a_up = g['altitude_kp'] * e_z + g['altitude_kd'] * (signals.get(n['climb_rate_ref'], 0.0) - climb) + g['altitude_ki'] * self.i_alt
        tilt = max(math.cos(roll) * math.cos(pitch), 0.5)
        collective = self.m['mass_kg'] * (G + a_up) / tilt
        collective = min(max(collective, 0.0), 0.95 * self.n * self.Tmax)
        # attitude → rates → moments
        yaw_error = (yaw_ref - yaw + math.pi) % (2 * math.pi) - math.pi
        rate_ref = np.clip(g['angle_kp'] * np.array([roll_ref - roll, pitch_ref - pitch, yaw_error]), -self.max_rate, self.max_rate)
        e_r = rate_ref - rates
        self.i_rate = np.clip(self.i_rate + e_r * dt, -0.5, 0.5)
        d_r = (e_r - self.prev_rate_error) / dt if self.steps else np.zeros(3)
        self.prev_rate_error = e_r
        moments = np.asarray(g['rate_kp']) * e_r + np.asarray(g['rate_ki']) * self.i_rate + np.asarray(g['rate_kd']) * d_r
        T, saturated = self._mix(collective, moments)
        self.steps += 1
        self.saturation_steps += int(saturated)
        throttle = self.tables.throttle(self.tables.rpm_for_thrust(np.clip(T, 0.0, self.Tmax)))
        for i in range(self.n):
            signals[f'{n["motor_prefix"]}{i + 1}'] = float(throttle[i])
        signals['mixer_saturated'] = float(saturated)
        signals['roll_ref_internal'], signals['pitch_ref_internal'] = math.degrees(roll_ref), math.degrees(pitch_ref)


# ------------------------------------------------------------------ LQR

# State of the hover model, in the heading frame (x forward along the heading, y right, z down):
#   0–2 position, 3–5 velocity, 6–8 roll, pitch, yaw, 9–11 body rates,
#   12–15 realised thrust deviation and moments (first-order motor lag), 16–19 integrals of the x, y, z and yaw errors.
LQR_STATES = ('x', 'y', 'z', 'u', 'v', 'w', 'roll', 'pitch', 'yaw', 'p', 'q', 'r', 'thrust', 'roll_moment', 'pitch_moment',
              'yaw_moment', 'int_x', 'int_y', 'int_z', 'int_yaw')
LQR_GOALS = {'position_error_m': 0.5, 'velocity_m_s': 2.0, 'tilt_deg': 15.0, 'yaw_error_deg': 10.0, 'rate_deg_s': 90.0,
             'thrust_fraction': 0.3, 'moment_fraction': 0.4, 'integral_time_s': 3.0, 'tuning': 0.5}


def hover_model(m, tau):
    """Linear hover model ẋ = A x + B u, u = (collective thrust deviation, roll, pitch, yaw moment commands)."""
    mass = float(m['mass_kg'])
    J = np.asarray(m['inertia_kg_m2'], float)
    A = np.zeros((20, 20))
    B = np.zeros((20, 4))
    for i in range(3):
        A[i, 3 + i] = 1.0                       # position ← velocity
        A[6 + i, 9 + i] = 1.0                   # Euler angles ← body rates (small angles)
    A[3, 7] = -G                                 # nose down accelerates forward
    A[4, 6] = G                                  # right wing down accelerates right
    A[5, 12] = -1.0 / mass                       # more thrust climbs (z down)
    A[9, 13], A[10, 14], A[11, 15] = 1 / J[0], 1 / J[1], 1 / J[2]
    for k in range(4):
        A[12 + k, 12 + k] = -1.0 / tau
        B[12 + k, k] = 1.0 / tau
    A[16, 0], A[17, 1], A[18, 2], A[19, 8] = 1.0, 1.0, 1.0, 1.0
    return A, B


def lqr_design(m, goals=None, tau=0.03, dt=0.004):
    """Gains, closed-loop poles and per-channel loop margins of the hover LQR from Bryson weights."""
    from scipy.linalg import solve_continuous_are
    g = {**LQR_GOALS, **(goals or {})}
    for key, value in g.items():
        if not isinstance(value, (int, float)) or value <= 0 and key != 'tuning':
            raise DynamicsError(f'LQR goal {key} must be positive')
    if not 0 <= g['tuning'] <= 1:
        raise DynamicsError('LQR tuning must be between 0 (gentle) and 1 (aggressive)')
    A, B = hover_model(m, tau)
    mass = float(m['mass_kg'])
    tables = Tables(m)
    n = len(m['spins'])
    hover = mass * G / n
    kappa = float(tables.torque(tables.rpm_for_thrust(hover)) / hover)
    reach = drone_authority(m, kappa, hover, tables.max_thrust)
    tilt, rate, yaw = math.radians(g['tilt_deg']), math.radians(g['rate_deg_s']), math.radians(g['yaw_error_deg'])
    pos, vel, integral = g['position_error_m'], g['velocity_m_s'], g['position_error_m'] * g['integral_time_s']
    state_max = [pos, pos, pos, vel, vel, vel, tilt, tilt, yaw, rate, rate, rate,
                 g['thrust_fraction'] * mass * G, g['moment_fraction'] * reach[0], g['moment_fraction'] * reach[1],
                 g['moment_fraction'] * reach[2], integral, integral, integral, yaw * g['integral_time_s']]
    input_max = [g['thrust_fraction'] * mass * G, g['moment_fraction'] * reach[0], g['moment_fraction'] * reach[1],
                 g['moment_fraction'] * reach[2]]
    rho = 10 ** (2 * g['tuning'] - 1)            # 0.1 … 10: a heavier state weight is a faster, harder controller
    Q = rho * np.diag(1 / np.square(state_max))
    R = np.diag(1 / np.square(input_max))
    try:
        P = solve_continuous_are(A, B, Q, R)
    except (np.linalg.LinAlgError, ValueError) as exc:
        raise DynamicsError(f'The LQR has no stabilising solution ({exc})') from exc
    K = np.linalg.solve(R, B.T @ P)
    poles = np.linalg.eigvals(A - B @ K)
    margins = {}
    w = np.logspace(-2, 3.5, 1500)
    for k, name in enumerate(('thrust', 'roll', 'pitch', 'yaw')):
        others = [j for j in range(4) if j != k]
        Ak = A - B[:, others] @ K[others]
        L = np.array([K[k] @ np.linalg.solve(1j * x * np.eye(20) - Ak, B[:, k]) * np.exp(-1j * x * dt) for x in w])
        mag, phase = np.abs(L), np.unwrap(np.angle(L))
        cross = np.where((mag[:-1] >= 1) & (mag[1:] < 1))[0]
        flip = np.where((phase[:-1] > -math.pi) & (phase[1:] <= -math.pi))[0]
        margins[name] = {'crossover_hz': float(w[cross[-1]] / (2 * math.pi)) if cross.size else None,
                         'phase_margin_deg': _phase_margin(phase[cross[-1]]) if cross.size else None,
                         'gain_margin_db': float(-20 * math.log10(mag[flip[-1]])) if flip.size else None}
    slowest = poles[np.argmax(poles.real)]
    return {'K': K.tolist(), 'states': list(LQR_STATES), 'goals': g,
            'poles': [[float(p.real), float(p.imag)] for p in poles],
            'min_damping': float(min(-p.real / abs(p) for p in poles if abs(p) > 1e-9)),
            'slowest_time_constant_s': float(-1 / slowest.real), 'margins': margins, 'kappa': kappa}


def _phase_margin(phase_rad):
    """180° + ∠L of a negative-feedback loop, in (−180°, 180°]."""
    pm = (math.degrees(phase_rad) + 180.0) % 360.0
    return float(pm - 360.0 if pm > 180.0 else pm)


def drone_authority(m, kappa, hover, max_thrust):
    from .drone import authority
    A = allocation(m, kappa)
    reach = authority(A, hover, max_thrust)
    return reach['roll'], reach['pitch'], reach['yaw']


class MultirotorLQR(MultirotorController):
    """Full-state feedback on the hover model, integral action on position and yaw, the same mixer and motor feedforward
    as the cascade. Thrust and moments realised by the rotors are estimated from the measured rotor speeds."""

    def __init__(self, item):
        super().__init__({**item, 'mode': 'position', 'gains': item.get('gains') or {'unused': True}})
        design = item.get('lqr') or lqr_design(self.m, item.get('lqr_goals'), float(item.get('motor_time_constant_s', 0.03)))
        self.K = np.asarray(design['K'], float)
        if self.K.shape != (4, 20):
            raise DynamicsError('The LQR gain must be a 4 × 20 matrix')
        self.integral = np.zeros(4)
        # the linear design holds for errors of the order of its goals: larger position errors are clipped, which
        # turns a far target into an approach at bounded tilt (as a shaped reference would)
        self.max_error = float(item.get('max_position_error_m', 2.0))
        if self.max_error <= 0:
            raise DynamicsError('max_position_error_m must be positive')
        self.positions = np.asarray(self.m['positions_m'], float)
        self.spins = np.asarray(self.m['spins'], float)

    def step(self, t, signals, dt):
        n = self.names
        roll, pitch, yaw = (math.radians(signals.get(n[k], 0.0)) for k in ('roll', 'pitch', 'yaw'))
        rates = np.radians([signals.get(n[k], 0.0) for k in ('roll_rate', 'pitch_rate', 'yaw_rate')])
        north, east = signals.get(n['north'], 0.0), signals.get(n['east'], 0.0)
        vn, ve = signals.get(n['velocity_north'], 0.0), signals.get(n['velocity_east'], 0.0)
        e_n = north - signals.get(n['north_ref'], 0.0)
        e_e = east - signals.get(n['east_ref'], 0.0)
        c, s = math.cos(yaw), math.sin(yaw)
        ex, ey = c * e_n + s * e_e, -s * e_n + c * e_e               # into the heading frame
        vn -= signals.get(n['velocity_north_ref'], 0.0)                 # velocity errors: the reference speed is fed forward
        ve -= signals.get(n['velocity_east_ref'], 0.0)
        u, v = c * vn + s * ve, -s * vn + c * ve
        ez = -(signals.get(n['altitude'], 0.0) - signals.get(n['altitude_ref'], 0.0))
        w = -(signals.get(n['climb_rate'], 0.0) - signals.get(n['climb_rate_ref'], 0.0))
        e_yaw = (yaw - math.radians(signals.get(n['yaw_ref'], 0.0)) + math.pi) % (2 * math.pi) - math.pi
        rpm = np.array([signals.get(f'{n["motor_prefix"]}{i + 1}_rpm', 0.0) for i in range(self.n)])
        T = self.tables.thrust(rpm)
        Q = self.tables.torque(rpm)
        actual = np.array([T.sum() - self.m['mass_kg'] * G, -(self.positions[:, 1] @ T), self.positions[:, 0] @ T, self.spins @ Q])
        clipped = abs(ex) > self.max_error or abs(ey) > self.max_error or abs(ez) > self.max_error
        ex, ey, ez = (max(-self.max_error, min(self.max_error, e)) for e in (ex, ey, ez))
        limits = np.array([20.0, 20.0, 20.0, 2.0])
        if not clipped:  # no integral wind-up while far from the target
            self.integral = np.clip(self.integral + np.array([ex, ey, ez, e_yaw]) * dt, -limits, limits)
        x = np.concatenate([[ex, ey, ez, u, v, w, roll, pitch, e_yaw], rates, actual, self.integral])
        command = -self.K @ x
        tilt = max(math.cos(roll) * math.cos(pitch), 0.5)
        collective = min(max((self.m['mass_kg'] * G + command[0]) / tilt, 0.0), 0.95 * self.n * self.Tmax)
        thrusts, saturated = self._mix(collective, command[1:])
        self.steps += 1
        self.saturation_steps += int(saturated)
        throttle = self.tables.throttle(self.tables.rpm_for_thrust(np.clip(thrusts, 0.0, self.Tmax)))
        for i in range(self.n):
            signals[f'{n["motor_prefix"]}{i + 1}'] = float(throttle[i])
        signals['mixer_saturated'] = float(saturated)
