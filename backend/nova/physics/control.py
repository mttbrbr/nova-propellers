"""Signal-based time-domain simulation for control design (phase 6).

A system is an ordered list of elements that read and write *named signals* (any identifier): sources
(constant, step, ramp, sine, table), PID controllers with gain scheduling, saturation and anti-windup,
the kω² generator-torque law, lookup tables (e.g. pitch schedules), continuous transfer functions and
state-space models (discretised with the bilinear transform), FMUs (co-simulation through FMPy) and a
rotor–drivetrain plant whose aerodynamic torque and thrust come from a Cp(λ, β) / C_T(λ, β) table.

Every time step evaluates the elements in list order; an element reading a signal written by a later
element sees its value from the previous step (one-sample delay that breaks algebraic loops). The plant
integrates its state with a fourth-order Runge–Kutta step holding the inputs constant over the step.
"""
import math
import re

import numpy as np

NAME = re.compile(r'^[A-Za-z_][A-Za-z0-9_]{0,63}$')
MAX_STEPS = 200000


class ControlError(ValueError):
    pass


def _name(value, label):
    if not isinstance(value, str) or not NAME.match(value):
        raise ControlError(f'{label} must be a signal name (letters, digits, underscore)')
    return value


def _value(signals, ref, label='input'):
    """A number, or the current value of a named signal."""
    if isinstance(ref, (int, float)) and not isinstance(ref, bool):
        return float(ref)
    if isinstance(ref, str):
        if ref not in signals:
            raise ControlError(f'Signal {ref} is not defined (set an initial value or a source)')
        return signals[ref]
    raise ControlError(f'{label} must be a number or a signal name')


# ------------------------------------------------------------------ elements

class Source:
    def __init__(self, item):
        self.output = _name(item.get('output'), 'Source output')
        self.kind = item.get('kind', 'constant')
        if self.kind not in ('constant', 'step', 'ramp', 'sine', 'table'):
            raise ControlError('Source kind must be constant, step, ramp, sine or table')
        self.item = item
        if self.kind == 'table':
            t, v = item.get('times') or [], item.get('values') or []
            if len(t) < 2 or len(t) != len(v) or any(b <= a for a, b in zip(t, t[1:])):
                raise ControlError('A table source needs increasing times and matching values')

    def step(self, t, signals, dt):
        i = self.item
        base = float(i.get('value', 0.0))
        if self.kind == 'constant':
            value = base
        elif self.kind == 'step':
            value = base + (float(i.get('amplitude', 1.0)) if t >= float(i.get('time', 0.0)) else 0.0)
        elif self.kind == 'ramp':
            start, end = float(i.get('time', 0.0)), float(i.get('end_time', i.get('time', 0.0) + 1.0))
            value = base + float(i.get('amplitude', 1.0)) * min(max((t - start) / max(end - start, 1e-12), 0.0), 1.0)
        elif self.kind == 'sine':
            value = base + float(i.get('amplitude', 1.0)) * math.sin(2 * math.pi * float(i.get('frequency_hz', 0.1)) * t + float(i.get('phase', 0.0)))
        else:
            value = float(np.interp(t, i['times'], i['values']))
        signals[self.output] = value


class PID:
    def __init__(self, item):
        self.output = _name(item.get('output'), 'PID output')
        self.measurement = _name(item.get('measurement'), 'PID measurement')
        self.setpoint = item.get('setpoint', 0.0)
        self.kp, self.ki, self.kd = (float(item.get(k, 0.0)) for k in ('kp', 'ki', 'kd'))
        self.tf = float(item.get('derivative_filter_s', 0.0))
        self.low, self.high = item.get('min'), item.get('max')
        self.gain = item.get('gain_signal')
        self.reverse = bool(item.get('reverse', False))
        self.offset = float(item.get('offset', 0.0))
        self.integral, self.previous, self.derivative = 0.0, None, 0.0

    def step(self, t, signals, dt):
        error = _value(signals, self.setpoint, 'setpoint') - _value(signals, self.measurement)
        if self.reverse:
            error = -error
        scale = _value(signals, self.gain, 'gain_signal') if self.gain else 1.0
        if self.previous is not None and dt > 0:
            raw = (error - self.previous) / dt
            alpha = dt / (self.tf + dt) if self.tf > 0 else 1.0
            self.derivative += alpha * (raw - self.derivative)
        self.previous = error
        trial = self.integral + self.ki * error * dt
        u = self.offset + scale * (self.kp * error + trial + self.kd * self.derivative)
        clipped = min(max(u, self.low if self.low is not None else -math.inf), self.high if self.high is not None else math.inf)
        if clipped == u or (u > clipped and error < 0) or (u < clipped and error > 0):
            self.integral = trial  # conditional integration (anti-windup)
        signals[self.output] = clipped


class TorqueLaw:
    """Generator torque T = k ω² on the low-speed shaft, optional minimum speed and rated-torque cap."""

    def __init__(self, item):
        self.input = _name(item.get('input'), 'Torque-law input')
        self.output = _name(item.get('output'), 'Torque-law output')
        self.k = float(item['k'])
        self.rated = item.get('rated_torque_nm')

    def step(self, t, signals, dt):
        omega = signals[self.input] if self.input in signals else 0.0
        torque = self.k * omega * abs(omega)
        if self.rated is not None:
            torque = min(torque, float(self.rated))
        signals[self.output] = torque


class Lookup:
    def __init__(self, item):
        self.input = _name(item.get('input'), 'Lookup input')
        self.output = _name(item.get('output'), 'Lookup output')
        x, y = item.get('breakpoints') or [], item.get('values') or []
        if len(x) < 2 or len(x) != len(y) or any(b <= a for a, b in zip(x, x[1:])):
            raise ControlError('A lookup table needs increasing breakpoints and matching values')
        self.x, self.y = np.asarray(x, float), np.asarray(y, float)

    def step(self, t, signals, dt):
        signals[self.output] = float(np.interp(_value(signals, self.input), self.x, self.y))


class StateSpace:
    """Continuous LTI model discretised with the bilinear (Tustin) transform at the simulation step."""

    def __init__(self, item, A, B, C, D):
        self.inputs = [_name(n, 'State-space input') for n in item.get('inputs') or []]
        self.outputs = [_name(n, 'State-space output') for n in item.get('outputs') or []]
        A, B, C, D = (np.atleast_2d(np.asarray(m, float)) for m in (A, B, C, D))
        if A.shape[0] != A.shape[1] or B.shape != (A.shape[0], len(self.inputs)) or C.shape != (len(self.outputs), A.shape[0]) \
                or D.shape != (len(self.outputs), len(self.inputs)):
            raise ControlError('State-space dimensions do not match the inputs and outputs')
        self.continuous = (A, B, C, D)
        self.discrete = None
        self.x = np.asarray(item.get('initial_state') or np.zeros(A.shape[0]), float)

    def prepare(self, dt):
        from scipy.signal import cont2discrete
        A, B, C, D = self.continuous
        if A.shape[0] == 0:
            self.discrete = (A, B, C, D)
        else:
            Ad, Bd, Cd, Dd, _ = cont2discrete((A, B, C, D), dt, method='bilinear')
            self.discrete = (Ad, Bd, Cd, Dd)

    def step(self, t, signals, dt):
        u = np.array([_value(signals, n) for n in self.inputs])
        Ad, Bd, Cd, Dd = self.discrete
        y = Cd @ self.x + Dd @ u
        self.x = Ad @ self.x + Bd @ u
        for name, value in zip(self.outputs, y):
            signals[name] = float(value)


def transfer_function(item):
    from scipy.signal import tf2ss
    num, den = item.get('numerator') or [], item.get('denominator') or []
    if not num or not den or len(num) > len(den) or not float(den[0]):
        raise ControlError('A transfer function needs a proper numerator and a denominator with a non-zero leading coefficient')
    A, B, C, D = tf2ss(num, den)
    return StateSpace({'inputs': [item.get('input')], 'outputs': [item.get('output')]}, A, B, C, D)


class RotorPlant:
    """Rotor and drivetrain on the low-speed shaft: J dω/dt = Q_aero(V, ω, β) − N·T_gen − c ω."""

    def __init__(self, item):
        self.item = item
        self.names = {k: _name(item[k], k) for k in ('wind', 'generator_torque', 'pitch', 'speed', 'aero_torque', 'power', 'thrust', 'tsr')}
        self.radius, self.density = float(item['radius_m']), float(item['density_kg_m3'])
        self.inertia = float(item['inertia_kg_m2'])
        self.gear = float(item.get('gearbox_ratio', 1.0))
        self.efficiency = float(item.get('generator_efficiency', 1.0))
        self.friction = float(item.get('friction_nms', 0.0))
        self.tsr, self.pitch = np.asarray(item['tsr_grid'], float), np.asarray(item['pitch_grid'], float)
        self.cp, self.ct = np.asarray(item['cp'], float), np.asarray(item['ct'], float)
        self.omega = float(item.get('initial_speed_rad_s', 1.0))
        self.substeps = int(item.get('substeps', 4))

    def _table(self, table, lam, beta):
        lam = min(max(lam, self.tsr[0]), self.tsr[-1])
        beta = min(max(beta, self.pitch[0]), self.pitch[-1])
        i = min(max(np.searchsorted(self.tsr, lam) - 1, 0), len(self.tsr) - 2)
        j = min(max(np.searchsorted(self.pitch, beta) - 1, 0), len(self.pitch) - 2)
        u = (lam - self.tsr[i]) / (self.tsr[i + 1] - self.tsr[i])
        v = (beta - self.pitch[j]) / (self.pitch[j + 1] - self.pitch[j])
        return float((1 - u) * (1 - v) * table[i, j] + u * (1 - v) * table[i + 1, j] + (1 - u) * v * table[i, j + 1] + u * v * table[i + 1, j + 1])

    def aero(self, V, omega, beta):
        if V <= 0:
            return 0.0, 0.0, 0.0
        lam = max(omega, 0.0) * self.radius / V
        area = math.pi * self.radius**2
        cp, ct = self._table(self.cp, lam, beta), self._table(self.ct, lam, beta)
        power = 0.5 * self.density * area * V**3 * cp
        torque = power / omega if omega > 1e-6 else 0.5 * self.density * area * V**2 * self.radius * max(cp, 0.0) / max(lam, 0.1)
        return torque, 0.5 * self.density * area * V**2 * ct, lam

    def publish(self, signals):
        """Outputs of the initial state, so controllers earlier in the chain can read them at t = 0."""
        n = self.names
        signals.setdefault(n['speed'], self.omega)
        for key in ('aero_torque', 'thrust', 'tsr', 'power'):
            signals.setdefault(n[key], 0.0)

    def step(self, t, signals, dt):
        n = self.names
        V = _value(signals, n['wind'])
        beta = signals.get(n['pitch'], 0.0)
        load = self.gear * signals.get(n['generator_torque'], 0.0)
        h = dt / self.substeps

        def rate(omega):
            return (self.aero(V, omega, beta)[0] - load - self.friction * omega) / self.inertia
        for _ in range(self.substeps):
            k1 = rate(self.omega)
            k2 = rate(self.omega + h / 2 * k1)
            k3 = rate(self.omega + h / 2 * k2)
            k4 = rate(self.omega + h * k3)
            self.omega = max(self.omega + h / 6 * (k1 + 2 * k2 + 2 * k3 + k4), 0.0)
        torque, thrust, lam = self.aero(V, self.omega, beta)
        signals[n['speed']] = self.omega
        signals[n['aero_torque']] = torque
        signals[n['thrust']] = thrust
        signals[n['tsr']] = lam
        signals[n['power']] = load * self.omega * self.efficiency


class AeroelasticTurbine:
    """Aeroelastic turbine (``nova.physics.dynamics``) as a control element: reads wind, generator torque, pitch and
    (when the signal exists, else the configured constant) the yaw misalignment in degrees;
    writes rotor speed, power, thrust, tower-top motion, blade-tip flap deflection and root flap moment."""

    OUTPUTS = ('speed', 'power', 'aero_power', 'thrust', 'tower_top_fa', 'tower_top_ss', 'tip_flap', 'root_flap_moment', 'tsr',
               'tower_top_fa_velocity', 'tower_top_fa_acceleration')
    DEFAULTS = {'tower_top_fa_velocity': 'tower_top_fa_velocity', 'tower_top_fa_acceleration': 'tower_top_fa_acceleration',
                'yaw': 'yaw_misalignment'}

    def __init__(self, item):
        from . import dynamics
        self.names = {k: _name(item.get(k, self.DEFAULTS.get(k)), k) for k in ('wind', 'generator_torque', 'pitch', 'yaw', *self.OUTPUTS)}
        try:
            self.model = dynamics.Turbine(item['spec'], item['blade'], tower=item.get('tower'), nacelle=item.get('nacelle'), hub=item.get('hub'),
                                          rpm_ref=item.get('rpm_ref'), hub_height_m=item.get('hub_height_m'),
                                          shear_exponent=item.get('shear_exponent', 0.0), dynamic_inflow=item.get('dynamic_inflow', True),
                                          generator_inertia_kg_m2=item.get('generator_inertia_kg_m2', 0.0),
                                          gearbox_ratio=item.get('gearbox_ratio', 1.0), tower_shadow=item.get('tower_shadow', False),
                                          tower_diameter_m=item.get('tower_diameter_m'), dynamic_stall=item.get('dynamic_stall', False))
        except dynamics.DynamicsError as exc:
            raise ControlError(str(exc)) from exc
        if item.get('initial_rpm') is not None:
            self.model.omega = float(item['initial_rpm']) * math.pi / 30
        self.fixed = item.get('fixed_rpm')
        self.efficiency = float(item.get('generator_efficiency', 1.0))
        self.max_dt = float(item.get('max_step_s', 0.02))
        self.yaw = float(item.get('yaw_misalignment_deg', 0.0))
        self.field = None

    def attach_field(self, field):
        """Inflow from a 3-D wind field: every blade element samples it (the wind signal is then not used)."""
        self.field = field
        if self.model.hub_height is None:
            self.model.hub_height = field.zh

    def publish(self, signals):
        n = self.names
        signals.setdefault(n['speed'], self.model.omega)
        for key in self.OUTPUTS[1:]:
            signals.setdefault(n[key], 0.0)

    def step(self, t, signals, dt):
        n = self.names
        wind = self.field.hub(t) if self.field is not None else _value(signals, n['wind'])
        pitch = signals.get(n['pitch'], 0.0)
        torque = signals.get(n['generator_torque'], 0.0)
        yaw = signals.get(n['yaw'], self.yaw)
        steps = max(1, math.ceil(dt / self.max_dt - 1e-9))
        fixed = None if self.fixed is None else float(self.fixed) * math.pi / 30
        for k in range(steps):
            out = self.model.step(dt / steps, wind, pitch, torque, fixed_speed=fixed, field=self.field, t=t + k * dt / steps,
                                  yaw_deg=yaw)
        omega = self.model.omega
        signals[n['speed']] = omega
        signals[n['power']] = self.model.gear * torque * omega * self.efficiency
        signals[n['aero_power']] = out['aero_power']
        signals[n['thrust']] = out['thrust']
        signals[n['tower_top_fa']] = out['tower_top_fa']
        signals[n['tower_top_ss']] = out['tower_top_ss']
        signals[n['tower_top_fa_velocity']] = out['tower_top_fa_velocity']
        signals[n['tower_top_fa_acceleration']] = out['tower_top_fa_acceleration']
        signals[n['tip_flap']] = out['tip_flap_b1']
        signals[n['root_flap_moment']] = out['root_flap_moment_b1']
        signals[n['tsr']] = omega * self.model.R / max(wind, 1e-6)
        if self.field is not None:
            signals[n['wind']] = wind


class FMU:
    """FMI 2.0 co-simulation FMU through FMPy (optional dependency)."""

    def __init__(self, item):
        self.path = item.get('path', '')
        self.inputs = {_name(k, 'FMU input signal'): v for k, v in (item.get('inputs') or {}).items()}
        self.outputs = {_name(k, 'FMU output signal'): v for k, v in (item.get('outputs') or {}).items()}
        self.parameters = item.get('parameters') or {}
        self.instance = None

    def prepare(self, dt, start=0.0):
        try:
            from fmpy import extract, read_model_description
            from fmpy.fmi2 import FMU2Slave
        except ImportError as exc:
            raise ControlError('FMU import needs the optional FMPy package (pip install fmpy)') from exc
        description = read_model_description(self.path)
        if description.coSimulation is None:
            raise ControlError('Only co-simulation FMUs are supported')
        refs = {v.name: v.valueReference for v in description.modelVariables}
        missing = [v for v in [*self.inputs.values(), *self.outputs.values(), *self.parameters] if v not in refs]
        if missing:
            raise ControlError(f'FMU variables not found: {", ".join(missing)}')
        self.refs = refs
        self.instance = FMU2Slave(guid=description.guid, unzipDirectory=extract(self.path),
                                  modelIdentifier=description.coSimulation.modelIdentifier, instanceName='nova')
        self.instance.instantiate()
        self.instance.setupExperiment(startTime=start)
        self.instance.enterInitializationMode()
        for name, value in self.parameters.items():
            self.instance.setReal([refs[name]], [float(value)])
        self.instance.exitInitializationMode()

    def step(self, t, signals, dt):
        for signal, variable in self.inputs.items():
            self.instance.setReal([self.refs[variable]], [_value(signals, signal)])
        self.instance.doStep(currentCommunicationPoint=t, communicationStepSize=dt)
        for signal, variable in self.outputs.items():
            signals[signal] = float(self.instance.getReal([self.refs[variable]])[0])

    def close(self):
        if self.instance is not None:
            self.instance.terminate()
            self.instance.freeInstance()


# ------------------------------------------------------------------ sensors, actuators, filters, state feedback

def _number(item, key, default=None, low=None, label=None):
    value = item.get(key, default)
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ControlError(f'{label or key} must be a number')
    if low is not None and value < low:
        raise ControlError(f'{label or key} must be at least {low:g}')
    return float(value)


class _Delay:
    """Pure transport delay of a whole number of simulation steps (rounded)."""

    def __init__(self, seconds):
        self.seconds, self.buffer = seconds, None

    def prepare(self, dt):
        self.steps = int(round(self.seconds / dt)) if self.seconds else 0

    def __call__(self, value):
        if not self.steps:
            return value
        if self.buffer is None:
            self.buffer = [value] * self.steps
        self.buffer.append(value)
        return self.buffer.pop(0)


class Sensor:
    """Measurement chain of a physical signal: first-order lag (sensor bandwidth), transport delay, gain error, bias and
    drift, Gaussian white noise, quantisation, range saturation, sample-and-hold at the sensor rate and an optional
    failure (stuck at the last value, zero output, constant offset) from a given time."""

    FAILURES = ('stuck', 'zero', 'offset')

    def __init__(self, item):
        self.input = _name(item.get('input'), 'Sensor input')
        self.output = _name(item.get('output'), 'Sensor output')
        self.gain = _number(item, 'gain', 1.0)
        self.bias = _number(item, 'bias', 0.0)
        self.drift = _number(item, 'drift_per_s', 0.0)
        self.noise = _number(item, 'noise_std', 0.0, 0.0)
        self.tau = _number(item, 'time_constant_s', 0.0, 0.0)
        self.resolution = _number(item, 'resolution', 0.0, 0.0)
        self.low, self.high = _number(item, 'min'), _number(item, 'max')
        rate = _number(item, 'sample_rate_hz', None, 0.0)
        self.period = 1.0 / rate if rate else 0.0
        self.delay = _Delay(_number(item, 'delay_s', 0.0, 0.0))
        self.rng = np.random.default_rng(int(item.get('seed', 0) or 0))
        failure = item.get('failure') or None
        if failure:
            if failure.get('mode') not in self.FAILURES:
                raise ControlError(f'Sensor failure mode must be one of {", ".join(self.FAILURES)}')
            _number(failure, 'time_s', 0.0, 0.0, 'Failure time')
        self.failure = failure
        self.state = None
        self.held, self.next_sample = None, 0.0

    def prepare(self, dt):
        self.delay.prepare(dt)

    def step(self, t, signals, dt):
        true = _value(signals, self.input)
        if self.state is None or not self.tau:
            self.state = true
        else:
            self.state += (1.0 - math.exp(-dt / self.tau)) * (true - self.state)
        value = self.delay(self.state)
        value = self.gain * value + self.bias + self.drift * t
        if self.noise:
            value += self.noise * float(self.rng.standard_normal())
        if self.resolution:
            value = self.resolution * round(value / self.resolution)
        if self.low is not None:
            value = max(value, self.low)
        if self.high is not None:
            value = min(value, self.high)
        if self.period:
            if self.held is None or t >= self.next_sample - 1e-12:
                self.held = value
                self.next_sample = t + self.period
            value = self.held
        if self.failure and t >= float(self.failure.get('time_s', 0.0)):
            mode = self.failure['mode']
            if mode == 'stuck':
                value = signals.get(self.output, value)
            elif mode == 'zero':
                value = 0.0
            else:
                value += float(self.failure.get('value', 0.0))
        signals[self.output] = value


class Actuator:
    """Actuator between a command and the applied value: ideal, first-order lag or second-order (natural frequency, damping)
    with rate and position limits and a transport delay (e.g. a pitch drive or the generator torque converter)."""

    def __init__(self, item):
        self.input = _name(item.get('input'), 'Actuator command')
        self.output = _name(item.get('output'), 'Actuator output')
        self.kind = item.get('kind', 'first_order')
        if self.kind not in ('ideal', 'first_order', 'second_order'):
            raise ControlError('Actuator kind must be ideal, first_order or second_order')
        self.tau = _number(item, 'time_constant_s', 0.1, 0.0)
        frequency = _number(item, 'frequency_hz', 1.6, 0.0)
        self.wn = 2 * math.pi * frequency
        self.zeta = _number(item, 'damping', 0.8, 0.0)
        if self.kind == 'second_order' and self.wn <= 0:
            raise ControlError('A second-order actuator needs a positive natural frequency')
        self.rate = _number(item, 'rate_limit', None, 0.0)
        self.low, self.high = _number(item, 'min'), _number(item, 'max')
        self.delay = _Delay(_number(item, 'delay_s', 0.0, 0.0))
        self.position = _number(item, 'initial', None)
        self.velocity = 0.0

    def prepare(self, dt):
        self.delay.prepare(dt)

    def publish(self, signals):
        if self.position is None:
            self.position = signals.get(self.output, signals.get(self.input, 0.0))
        signals.setdefault(self.output, self.position)

    def _limit(self, value):
        if self.low is not None:
            value = max(value, self.low)
        if self.high is not None:
            value = min(value, self.high)
        return value

    def step(self, t, signals, dt):
        command = self._limit(self.delay(_value(signals, self.input)))
        if self.position is None:
            self.position = command
        if self.kind == 'ideal':
            target = command
            if self.rate:
                target = self.position + max(min(target - self.position, self.rate * dt), -self.rate * dt)
            self.position = target
        elif self.kind == 'first_order':
            step = (command - self.position) * (1 - math.exp(-dt / self.tau)) if self.tau else command - self.position
            if self.rate:
                step = max(min(step, self.rate * dt), -self.rate * dt)
            self.position += step
        else:
            n = max(1, math.ceil(dt * self.wn / 0.2))
            h = dt / n
            for _ in range(n):
                acceleration = self.wn**2 * (command - self.position) - 2 * self.zeta * self.wn * self.velocity
                self.velocity += h * acceleration
                if self.rate:
                    self.velocity = max(min(self.velocity, self.rate), -self.rate)
                self.position += h * self.velocity
        limited = self._limit(self.position)
        if limited != self.position:
            self.position, self.velocity = limited, 0.0
        signals[self.output] = self.position


def filter_coefficients(item):
    """Numerator and denominator (in s) of the standard filters: low-pass (1st/2nd order), high-pass, band-pass, notch."""
    kind = item.get('kind', 'lowpass')
    frequency = _number(item, 'frequency_hz', 1.0, 0.0)
    if not frequency:
        raise ControlError('The filter frequency must be positive')
    w = 2 * math.pi * frequency
    zeta = _number(item, 'damping', 0.7, 0.0)
    if kind == 'lowpass':
        return [w], [1.0, w]
    if kind == 'lowpass2':
        return [w * w], [1.0, 2 * zeta * w, w * w]
    if kind == 'highpass':
        return [1.0, 0.0], [1.0, w]
    if kind == 'bandpass':
        return [2 * zeta * w, 0.0], [1.0, 2 * zeta * w, w * w]
    if kind == 'notch':
        depth = _number(item, 'notch_damping', 0.01, 0.0)
        return [1.0, 2 * depth * w, w * w], [1.0, 2 * zeta * w, w * w]
    raise ControlError('Filter kind must be lowpass, lowpass2, highpass, bandpass or notch')


def signal_filter(item):
    num, den = filter_coefficients(item)
    return transfer_function({'input': item.get('input'), 'output': item.get('output'), 'numerator': num, 'denominator': den})


class StateFeedback:
    """Linear state-feedback controller about an operating point (LQR / LQG designed by ``nova.physics.control_design``).

    In deviation coordinates: δx̂ comes either directly from measured states or from a steady-state Kalman observer
    driven by the measured outputs, z integrates the selected output errors, and u = u₀ − K δx̂ − K_i z, saturated
    per input (integration stops while an input saturates in the direction of the error). With several design points
    the gains, the operating point and the observer are interpolated linearly in a scheduling signal."""

    def __init__(self, item):
        self.inputs = [_name(i['signal'], 'Controller output signal') for i in item.get('inputs') or []]
        if not self.inputs:
            raise ControlError('The state-feedback controller needs at least one output signal')
        self.limits = [(i.get('min'), i.get('max')) for i in item['inputs']]
        self.rates = [i.get('rate') for i in item['inputs']]
        self.measurements = [_name(m, 'Measured signal') for m in item.get('measurements') or []]
        self.full_state = bool(item.get('full_state', False))
        self.integral_signals = [_name(s, 'Integrated signal') for s in item.get('integral_signals') or []]
        self.schedule = item.get('schedule_signal')
        points = item.get('points') or []
        if not points:
            raise ControlError('The controller has no design point')
        self.values = np.array([float(p.get('value', 0.0)) for p in points])
        if len(points) > 1 and (not self.schedule or np.any(np.diff(self.values) <= 0)):
            raise ControlError('Several design points need a scheduling signal and increasing scheduling values')
        self.points = [{k: np.atleast_1d(np.asarray(v, float)) if k in ('x0', 'u0', 'y0', 'r', 'xo') else np.atleast_2d(np.asarray(v, float))
                        for k, v in p.items() if k != 'value' and v is not None} for p in points]
        n_u = len(self.inputs)
        for p in self.points:
            if p['K'].shape[0] != n_u or p['u0'].shape != (n_u,):
                raise ControlError('Gain matrix rows must match the controller outputs')
            if self.full_state and p['K'].shape[1] != len(self.measurements):
                raise ControlError('Full-state feedback needs one measured signal per state')
            if not self.full_state and 'A' not in p:
                raise ControlError('Output feedback needs the observer model (A, B, C, D, L)')
            if self.integral_signals and p.get('Ki') is None:
                raise ControlError('Integral action needs the integral gains')
        self.estimates = [(int(e['index']), _name(e['signal'], 'Estimate signal')) for e in item.get('estimates') or []]
        self.xhat = None
        self.z = np.zeros(len(self.integral_signals))
        self.u = None  # absolute command, integrated from the rate when the design weights input rates
        self.discrete = None

    def _blend(self, s):
        if len(self.points) == 1:
            return self.points[0], 0
        s = min(max(s, self.values[0]), self.values[-1])
        i = int(min(max(np.searchsorted(self.values, s) - 1, 0), len(self.values) - 2))
        w = (s - self.values[i]) / (self.values[i + 1] - self.values[i])
        a, b = self.points[i], self.points[i + 1]
        return {k: (1 - w) * a[k] + w * b[k] for k in a if k in b}, i if w < 0.5 else i + 1

    def prepare(self, dt):
        from scipy.linalg import expm
        if self.full_state:
            return
        self.discrete = []
        for p in self.points:
            A, B, C, D, L = p['A'], p['B'], p['C'], p['D'], p['L']
            F = A - L @ C
            G = np.hstack([B - L @ D, L])
            n, m = F.shape[0], G.shape[1]
            block = np.zeros((n + m, n + m))
            block[:n, :n], block[:n, n:] = F * dt, G * dt
            E = expm(block)
            self.discrete.append((E[:n, :n], E[:n, n:]))

    def step(self, t, signals, dt):
        point, nearest = self._blend(_value(signals, self.schedule, 'schedule signal') if self.schedule else 0.0)
        y = np.array([_value(signals, m) for m in self.measurements])
        if self.full_state:
            dx = y - point['x0']
        else:
            if self.xhat is None:  # absolute estimate, so a moving scheduled operating point stays consistent
                self.xhat = point['xo'].copy()
            dx = self.xhat - point['xo']
        law = -point['K'] @ dx
        if self.integral_signals:
            law -= point['Ki'] @ self.z
        saturated = np.zeros(len(self.inputs), bool)
        if 'Ku' in point:
            if self.u is None:
                self.u = np.array([signals.get(name, u0) for name, u0 in zip(self.inputs, point['u0'])], float)
            rate = law - point['Ku'] @ (self.u - point['u0'])
            for k, limit in enumerate(self.rates):
                if limit is not None and abs(rate[k]) > limit:
                    rate[k], saturated[k] = math.copysign(limit, rate[k]), True
            u = self.u + rate * dt
        else:
            u = point['u0'] + law
        for k, (low, high) in enumerate(self.limits):
            clipped = min(max(u[k], low if low is not None else -math.inf), high if high is not None else math.inf)
            saturated[k] |= clipped != u[k]
            u[k] = clipped
        if self.u is not None:
            self.u = u.copy()
        for name, value in zip(self.inputs, u):
            signals[name] = float(value)
        if self.integral_signals:
            error = np.array([_value(signals, s) for s in self.integral_signals]) - point['r']
            if not saturated.any():
                self.z += error * dt
        if not self.full_state:
            Ad, Gd = self.discrete[nearest]
            self.xhat = point['xo'] + Ad @ dx + Gd @ np.concatenate([u - point['u0'], y - point['y0']])
            for index, name in self.estimates:
                signals[name] = float(self.xhat[index])


class WindFieldSource:
    """3-D ABL wind field (``nova.physics.wind_field``) in the simulation: writes the hub-height speed and the
    rotor-averaged speed, and is the inflow of every aeroelastic turbine and LiDAR in the same chain."""

    def __init__(self, item):
        from . import wind_field
        self.output = _name(item.get('output', 'wind_speed'), 'Wind output')
        self.average = item.get('rotor_average_output')
        if self.average:
            _name(self.average, 'Rotor-average output')
        self.radius = float(item.get('rotor_radius_m') or 0.0)
        try:
            self.field = wind_field.field(item['field'])
        except (wind_field.WindFieldError, KeyError, TypeError) as exc:
            raise ControlError(f'Wind field: {exc}') from exc

    def publish(self, signals):
        signals[self.output] = self.field.hub(0.0)
        if self.average:
            signals[self.average] = self.field.rotor_average(0.0, self.radius) if self.radius else self.field.hub(0.0)

    def step(self, t, signals, dt):
        signals[self.output] = self.field.hub(t)
        if self.average:
            signals[self.average] = self.field.rotor_average(t, self.radius) if self.radius else signals[self.output]


class Lidar:
    """Nacelle LiDAR: the hub-height (or rotor-averaged) longitudinal wind at a preview distance upstream, from the
    frozen turbulence of the wind field (the point upstream sees now what reaches the rotor after d / U), averaged
    over the range gate and the beams; the line-of-sight speed is reconstructed as longitudinal, so lateral and vertical
turbulence leak in through the cone angle as in a real instrument."""

    def __init__(self, item):
        self.output = _name(item.get('output', 'lidar_wind'), 'LiDAR output')
        self.distance = _number(item, 'distance_m', 80.0, 0.0)
        self.cone = math.radians(_number(item, 'cone_half_angle_deg', 15.0, 0.0))
        self.gate = _number(item, 'range_gate_m', 30.0, 0.0)
        self.beams = int(item.get('beams', 4))
        if not 1 <= self.beams <= 16:
            raise ControlError('LiDAR beams must be 1–16')
        self.field = None

    def attach_field(self, field):
        self.field = field

    def _measure(self, t):
        f = self.field
        lead = self.distance / f.U
        gates = (-0.5, 0.0, 0.5) if self.gate else (0.0,)
        total = 0.0
        for g in gates:
            d = self.distance + g * self.gate
            radius = d * math.tan(self.cone)
            for b in range(self.beams):
                a = 2 * math.pi * b / self.beams
                u, v, w = f.sample(radius * math.sin(a), f.zh + radius * math.cos(a), t + d / f.U)
                los = u * math.cos(self.cone) + (v * math.sin(a) + w * math.cos(a)) * math.sin(self.cone)
                total += los / math.cos(self.cone)  # longitudinal reconstruction assuming no lateral or vertical flow
        return total / (len(gates) * self.beams), lead

    def publish(self, signals):
        if self.field is None:
            raise ControlError('The LiDAR needs a wind field earlier in the chain')
        signals[self.output] = self._measure(0.0)[0]

    def step(self, t, signals, dt):
        signals[self.output] = self._measure(t)[0]


def build(elements):
    out = []
    for item in elements:
        kind = item.get('element')
        if kind == 'source':
            out.append(Source(item))
        elif kind == 'pid':
            out.append(PID(item))
        elif kind == 'torque_law':
            out.append(TorqueLaw(item))
        elif kind == 'lookup':
            out.append(Lookup(item))
        elif kind == 'transfer_function':
            out.append(transfer_function(item))
        elif kind == 'state_space':
            out.append(StateSpace(item, item.get('A') or [], item.get('B') or [], item.get('C') or [], item.get('D') or []))
        elif kind == 'rotor_plant':
            out.append(RotorPlant(item))
        elif kind == 'fmu':
            out.append(FMU(item))
        elif kind == 'aeroelastic_turbine':
            out.append(AeroelasticTurbine(item))
        elif kind == 'sensor':
            out.append(Sensor(item))
        elif kind == 'actuator':
            out.append(Actuator(item))
        elif kind == 'filter':
            out.append(signal_filter(item))
        elif kind == 'state_feedback':
            out.append(StateFeedback(item))
        elif kind == 'wind_field':
            out.append(WindFieldSource(item))
        elif kind == 'lidar':
            out.append(Lidar(item))
        elif kind in ('multirotor_plant', 'multirotor_controller', 'multirotor_lqr'):
            from . import drone_dynamics
            try:
                out.append({'multirotor_plant': drone_dynamics.MultirotorPlant, 'multirotor_controller': drone_dynamics.MultirotorController,
                            'multirotor_lqr': drone_dynamics.MultirotorLQR}[kind](item))
            except drone_dynamics.DynamicsError as exc:
                raise ControlError(str(exc)) from exc
        else:
            raise ControlError(f'Unknown control element {kind!r}')
    fields = [e.field for e in out if isinstance(e, WindFieldSource)]
    if len(fields) > 1:
        raise ControlError('Use one wind field per simulation')
    for element in out:
        if fields and hasattr(element, 'attach_field'):
            element.attach_field(fields[0])
    return out


def simulate(elements, *, duration, dt, initial=None, record=None, cancelled=None):
    """Run the system; returns the time vector and the recorded signals."""
    if not 0 < dt <= duration:
        raise ControlError('Time step must be positive and not longer than the duration')
    steps = int(round(duration / dt))
    if steps > MAX_STEPS:
        raise ControlError(f'At most {MAX_STEPS} time steps')
    signals = {_name(k, 'Initial signal'): float(v) for k, v in (initial or {}).items()}
    system = build(elements)
    for element in system:
        if hasattr(element, 'prepare'):
            element.prepare(dt)
        if hasattr(element, 'publish'):
            element.publish(signals)
    times, history = [], {}
    try:
        for k in range(steps + 1):
            if cancelled and k % 500 == 0 and cancelled():
                raise InterruptedError('Run cancelled')
            t = k * dt
            for element in system:
                element.step(t, signals, dt)
            times.append(t)
            for name in (record or signals):
                if name in signals:
                    history.setdefault(name, []).append(signals[name])
    finally:
        for element in system:
            if hasattr(element, 'close'):
                element.close()
    return np.asarray(times), {k: np.asarray(v) for k, v in history.items()}
