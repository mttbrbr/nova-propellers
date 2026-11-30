"""Atmospheric boundary layer (ABL) inflow: mean profile, stability, veer, 3-D turbulence and IEC gusts.

Mean wind U(z) at height z, scaled so that U(z_hub) = U_hub:

* power law U ∝ z^α;
* logarithmic law U ∝ ln(z / z₀);
* Monin–Obukhov similarity, U ∝ ln(z / z₀) − ψ_m(z / L) (Businger–Dyer): unstable L < 0
  (ψ_m = 2 ln((1+x)/2) + ln((1+x²)/2) − 2 atan x + π/2, x = (1 − 16 z/L)^¼), stable L > 0 (ψ_m = −5 z/L),
  neutral |L| → ∞. Stability classes map to typical Obukhov lengths for the given roughness.

Wind veer: the direction turns linearly with height (degrees per metre, positive clockwise seen from above
going up), giving a lateral mean component V(z) = U(z) sin(Δθ(z)).

Turbulence: three components on a rectangular grid in the rotor plane, generated with Veers' method
(Veers 1988; as in TurbSim): for every frequency the cross-spectral matrix S_ij = √(S_i S_j) Coh_ij is factored
(Cholesky) and multiplied by unit random phasors; an inverse FFT gives periodic time series. Spectra: IEC
61400-1 Kaimal, S_k(f) = 4 σ_k² L_k/U / (1 + 6 f L_k/U)^{5/3}, with L₁ = 8.1 Λ, L₂ = 2.7 Λ, L₃ = 0.66 Λ,
Λ = 0.7 min(z_hub, 60 m), σ₂ = 0.8 σ₁, σ₃ = 0.5 σ₁. Coherence (IEC exponential model, applied to every
component with its own length scale): Coh = exp(−12 √((f r / U_hub)² + (0.12 r / L_c)²)), L_c = 8.1 Λ.
σ₁ from the IEC normal (NTM) or extreme (ETM) turbulence model of the turbulence class, the turbulent extreme
wind model (EWM, σ₁ = 0.11 V_hub, for parked and idling cases), or from a given turbulence intensity. Stability scales σ₁ by (1 − 16 z/L)^{1/3} when unstable and by (1 + 5 z/L)^{−1/2} when
stable, bounded to [0.6, 1.6] (an engineering approximation in the spirit of Panofsky–Dutton, not a fitted model).

Deterministic events (IEC 61400-1 ed. 3): extreme operating gust (EOG) on the hub-height speed.

Taylor's frozen-turbulence hypothesis advects the field with U_hub; a point upstream at distance d sees at
time t the field the rotor sees at t + d / U_hub (used by the LiDAR element).
"""
import functools
import json
import math

import numpy as np

CLASSES = {'A+': 0.18, 'A': 0.16, 'B': 0.14, 'C': 0.12}
STABILITY = {'very_unstable': -50.0, 'unstable': -200.0, 'neutral': math.inf, 'stable': 200.0, 'very_stable': 50.0}
MAX_POINTS = 400
MAX_SAMPLES = 2 ** 16


class WindFieldError(ValueError):
    pass


def _psi_m(zeta):
    if zeta < 0:
        x = (1 - 16 * zeta) ** 0.25
        return 2 * math.log((1 + x) / 2) + math.log((1 + x * x) / 2) - 2 * math.atan(x) + math.pi / 2
    return -5.0 * zeta


def profile_shape(z, *, kind='power', alpha=0.2, z0=0.03, obukhov_m=math.inf):
    """Unnormalised mean-speed profile at height z (metres above ground)."""
    z = max(float(z), 1e-3)
    if kind == 'power':
        return z ** alpha
    if kind == 'log':
        return math.log(max(z / z0, 1.0001))
    if kind == 'monin_obukhov':
        zeta = 0.0 if not math.isfinite(obukhov_m) else z / obukhov_m
        return max(math.log(max(z / z0, 1.0001)) - _psi_m(zeta), 1e-6)
    raise WindFieldError('profile must be power, log or monin_obukhov')


def iec_sigma(hub_speed, turbulence_class='B', model='NTM', average_speed=None):
    """Longitudinal standard deviation σ₁ [m/s] of the IEC normal or extreme turbulence model."""
    if turbulence_class not in CLASSES:
        raise WindFieldError(f'Turbulence class must be one of {", ".join(CLASSES)}')
    iref = CLASSES[turbulence_class]
    if model == 'NTM':
        return iref * (0.75 * hub_speed + 5.6)
    if model == 'ETM':
        c = 2.0
        vave = average_speed if average_speed is not None else 0.2 * 50.0  # class-I reference by default
        return c * iref * (0.072 * (vave / c + 3) * (hub_speed / c - 4) + 10)
    if model == 'EWM':
        return 0.11 * hub_speed
    raise WindFieldError('Turbulence model must be NTM, ETM or EWM')


def stability_factor(hub_height, obukhov_m):
    """Scale of σ₁ with the atmospheric stability (1 for neutral), bounded to [0.6, 1.6]."""
    if not math.isfinite(obukhov_m):
        return 1.0
    zeta = hub_height / obukhov_m
    factor = (1 - 16 * zeta) ** (1 / 3) if zeta < 0 else 1 / math.sqrt(1 + 5 * zeta)
    return min(max(factor, 0.6), 1.6)


def eog(t, hub_speed, *, start_s, rotor_diameter_m, hub_height_m, turbulence_class='B', reference_speed=50.0, sigma=None):
    """IEC extreme operating gust (ed. 3, eq. 16) added to the hub-height speed, zero outside [start, start + T]."""
    T = 10.5
    if not start_s <= t <= start_s + T:
        return 0.0
    lam = 0.7 * min(hub_height_m, 60.0)
    s1 = sigma if sigma is not None else iec_sigma(hub_speed, turbulence_class)
    ve1 = 0.8 * 1.4 * reference_speed
    gust = min(1.35 * (ve1 - hub_speed), 3.3 * s1 / (1 + 0.1 * rotor_diameter_m / lam))
    tau = t - start_s
    return -0.37 * gust * math.sin(3 * math.pi * tau / T) * (1 - math.cos(2 * math.pi * tau / T))


def _settings(config):
    out = dict(config)
    out.setdefault('profile', 'power')
    out.setdefault('alpha', 0.2)
    out.setdefault('z0_m', 0.03)
    out.setdefault('stability', 'neutral')
    out.setdefault('veer_deg_per_m', 0.0)
    out.setdefault('turbulence', 'NTM')
    out.setdefault('turbulence_class', 'B')
    out.setdefault('turbulence_intensity', None)
    out.setdefault('grid_points', 9)
    out.setdefault('duration_s', 600.0)
    out.setdefault('dt_s', 0.1)
    out.setdefault('seed', 1)
    out.setdefault('components', 3)
    out.setdefault('gust', None)
    return out


class WindField:
    """Mean ABL profile plus a periodic 3-D turbulence box; sample(y, z, t) gives (u, v, w)."""

    def __init__(self, config):
        c = _settings(config)
        self.config = c
        self.U = float(c['hub_speed_m_s'])
        self.zh = float(c['hub_height_m'])
        width = float(c['width_m'])
        if self.U <= 0 or self.zh <= 0 or width <= 0:
            raise WindFieldError('Hub speed, hub height and grid width must be positive')
        if width / 2 >= self.zh:
            raise WindFieldError('The grid reaches the ground: reduce the width or raise the hub')
        stability = c['stability']
        if isinstance(stability, str):
            if stability not in STABILITY:
                raise WindFieldError(f'Stability must be one of {", ".join(STABILITY)} or an Obukhov length in metres')
            self.L = STABILITY[stability]
        else:
            self.L = float(stability) if stability else math.inf
        self.kind = c['profile']
        shape = functools.partial(profile_shape, kind=self.kind, alpha=float(c['alpha']), z0=float(c['z0_m']), obukhov_m=self.L)
        self.shape = shape
        self.shape_hub = shape(self.zh)
        self.veer = math.radians(float(c['veer_deg_per_m']))
        n = int(c['grid_points'])
        if not 3 <= n or n * n > MAX_POINTS:
            raise WindFieldError(f'grid_points must be ≥ 3 with at most {MAX_POINTS} points in the grid')
        self.y = np.linspace(-width / 2, width / 2, n)
        self.z = self.zh + np.linspace(-width / 2, width / 2, n)
        self.dt = float(c['dt_s'])
        steps = int(round(float(c['duration_s']) / self.dt))
        steps += steps % 2
        if not 16 <= steps <= MAX_SAMPLES:
            raise WindFieldError(f'duration_s / dt_s must give 16–{MAX_SAMPLES} samples')
        self.steps = steps
        self.period = steps * self.dt
        ti = c.get('turbulence_intensity')
        if c['turbulence'] == 'none':
            self.sigma = 0.0
        elif ti is not None:
            self.sigma = float(ti) * self.U
        else:
            self.sigma = iec_sigma(self.U, c['turbulence_class'], c['turbulence'], c.get('average_speed_m_s'))
        self.sigma *= stability_factor(self.zh, self.L)
        self.box = self._turbulence(int(c['seed']), int(c['components'])) if self.sigma > 0 else None
        self.gust = c.get('gust') or None
        if self.gust and self.gust.get('kind') != 'EOG':
            raise WindFieldError('Only the IEC extreme operating gust (kind EOG) is available')

    def mean(self, z):
        u = self.U * self.shape(z) / self.shape_hub
        turn = self.veer * (z - self.zh)
        return u * math.cos(turn), u * math.sin(turn)

    def _turbulence(self, seed, components):
        lam = 0.7 * min(self.zh, 60.0)
        scales = (8.1 * lam, 2.7 * lam, 0.66 * lam)
        sigmas = (self.sigma, 0.8 * self.sigma, 0.5 * self.sigma)
        Y, Z = np.meshgrid(self.y, self.z, indexing='ij')
        points = np.column_stack([Y.ravel(), Z.ravel()])
        P = len(points)
        r = np.hypot(points[:, None, 0] - points[None, :, 0], points[:, None, 1] - points[None, :, 1])
        freq = np.fft.rfftfreq(self.steps, self.dt)[1:]
        df = 1.0 / self.period
        rng = np.random.default_rng(seed)
        box = np.zeros((3, len(self.y), len(self.z), self.steps))
        Lc = 8.1 * lam
        for k in range(min(components, 3)):
            Lk, sk = scales[k], sigmas[k]
            S = 4 * sk**2 * Lk / self.U / (1 + 6 * freq * Lk / self.U) ** (5 / 3)
            coeff = np.zeros((P, len(freq) + 1), complex)
            phases = np.exp(2j * math.pi * rng.random((len(freq), P)))
            for i, f in enumerate(freq):
                coh = np.exp(-12 * np.sqrt((f * r / self.U) ** 2 + (0.12 * r / Lc) ** 2))
                H = np.linalg.cholesky(coh + 1e-10 * np.eye(P))
                coeff[:, i + 1] = math.sqrt(S[i] * df / 2) * (H @ phases[i])
            series = np.fft.irfft(coeff, n=self.steps, axis=1) * self.steps
            # exact target variance (the discrete spectrum misses the tail beyond the Nyquist frequency)
            std = series.std(axis=1, keepdims=True).mean()
            if std > 0:
                series *= sk / std
            box[k] = series.reshape(len(self.y), len(self.z), self.steps)
        return box

    def _interp_box(self, y, z, t):
        box = self.box
        fy = np.clip((y - self.y[0]) / (self.y[1] - self.y[0]), 0, len(self.y) - 1 - 1e-9)
        fz = np.clip((z - self.z[0]) / (self.z[1] - self.z[0]), 0, len(self.z) - 1 - 1e-9)
        ft = (t % self.period) / self.dt
        i, j, k = int(fy), int(fz), int(ft)
        a, b, c = fy - i, fz - j, ft - k
        k2 = (k + 1) % self.steps
        out = np.zeros(3)
        for di, wi in ((0, 1 - a), (1, a)):
            for dj, wj in ((0, 1 - b), (1, b)):
                w = wi * wj
                if w:
                    out += w * ((1 - c) * box[:, i + di, j + dj, k] + c * box[:, i + di, j + dj, k2])
        return out

    def sample(self, y, z, t):
        """Wind (u along the mean wind, v lateral, w vertical) at lateral position y and height z at time t."""
        u, v = self.mean(z)
        w = 0.0
        if self.box is not None:
            du, dv, dw = self._interp_box(y, z, t)
            u, v, w = u + du, v + dv, dw
        if self.gust:
            u += eog(t, self.U, start_s=float(self.gust.get('start_s', 0.0)), rotor_diameter_m=float(self.gust['rotor_diameter_m']),
                     hub_height_m=self.zh, turbulence_class=self.config['turbulence_class'],
                     reference_speed=float(self.gust.get('reference_speed_m_s', 50.0)), sigma=self.sigma or None)
        return u, v, w

    def hub(self, t):
        return self.sample(0.0, self.zh, t)[0]

    def rotor_average(self, t, radius, rings=3, spokes=8):
        """Disk-averaged longitudinal speed (area-weighted) over a rotor of the given radius."""
        total = weight = 0.0
        for i in range(rings):
            r = radius * (i + 0.5) / rings
            for k in range(spokes):
                a = 2 * math.pi * k / spokes
                total += r * self.sample(r * math.sin(a), self.zh + r * math.cos(a), t)[0]
                weight += r
        return total / weight


@functools.lru_cache(maxsize=8)
def _cached(key):
    return WindField(json.loads(key))


def field(config):
    """Generate (or reuse) the wind field for a configuration; identical settings give the identical field."""
    return _cached(json.dumps(config, sort_keys=True))


def statistics(fld, duration=None):
    """Hub-height statistics of a generated field (for the block result)."""
    t = np.arange(0.0, duration or fld.period, fld.dt)
    u = np.array([fld.hub(x) for x in t])
    return {'hub_mean_m_s': float(u.mean()), 'hub_std_m_s': float(u.std()), 'turbulence_intensity': float(u.std() / u.mean()),
            'sigma_target_m_s': float(fld.sigma), 'hub_max_m_s': float(u.max()), 'hub_min_m_s': float(u.min())}
