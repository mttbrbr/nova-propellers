"""Statistical extrapolation of extreme loads to a return period (IEC 61400-1 ed. 3, DLC 1.1 approach).

For every wind speed V_i the simulated histories of a load are cut at their mean up-crossings and the largest value
between two up-crossings is a *peak* (the global maxima of IEC 61400-1 Annex G). The peaks above the threshold
u = μ + 1.4 σ of the histories are fitted with a Weibull tail anchored at the mean, S(x) = exp(−a (x − μ)^k), by
least squares on the Weibull plot (ln(−ln S) against ln(x − μ), S the empirical exceedance probability of each
peak): a Gaussian load has Rayleigh peaks (k = 2), heavier tails give k < 2. The shape is kept within
[0.5, 4]. A peak exceeds x > u with probability q_i(x) = s_i exp(−a_i ((x − μ_i)^k_i − (u_i − μ_i)^k_i)), s_i the
share of peaks above u_i; below its threshold a wind speed contributes with its empirical peak distribution. With
n̄_i peaks per simulation of length T, the largest value in T exceeds x with probability 1 − (1 − q_i(x))^{n̄_i},
and over the wind climate

    P_T(x) = Σ_i p_i [1 − (1 − q_i(x))^{n̄_i}],

with p_i the Weibull probability of the bin. The return level x_N solves P_T(x_N) = T / N years (bisection).
"""
import math

import numpy as np

YEAR_S = 365.25 * 24 * 3600
THRESHOLD_SIGMAS = 1.4
MIN_EXCEEDANCES = 5
SHAPE_LIMITS = (0.5, 4.0)


class ExtremesError(ValueError):
    pass


def peaks(x):
    """Largest value between successive mean up-crossings."""
    x = np.asarray(x, float)
    if x.size < 3:
        return np.array([])
    d = x - x.mean()
    up = np.nonzero((d[:-1] < 0) & (d[1:] >= 0))[0] + 1
    if up.size < 2:
        return np.array([x.max()])
    return np.array([x[a:b].max() for a, b in zip(up[:-1], up[1:])])


def fit(histories):
    """Peak model of one wind speed from its simulated histories (same duration each)."""
    histories = [np.asarray(h, float) for h in histories]
    found = np.concatenate([peaks(h) for h in histories])
    if found.size < MIN_EXCEEDANCES:
        raise ExtremesError('Too few load cycles to fit the peak distribution: lengthen the simulations')
    pooled = np.concatenate(histories)
    mean = float(pooled.mean())
    threshold = mean + THRESHOLD_SIGMAS * float(pooled.std())
    ordered = np.sort(found)[::-1]
    survival = np.arange(1, ordered.size + 1) / (ordered.size + 1)
    tail = ordered > threshold
    if np.count_nonzero(tail) < MIN_EXCEEDANCES:
        tail = np.zeros(ordered.size, bool)
        tail[:MIN_EXCEEDANCES] = True
        tail &= ordered > mean
        if np.count_nonzero(tail) < 3:
            raise ExtremesError('Too few peaks above the mean to fit the tail: lengthen the simulations')
        threshold = float(ordered[tail].min()) - 1e-12
    X, Y = np.log(ordered[tail] - mean), np.log(-np.log(survival[tail]))
    if np.ptp(X) <= 0:
        raise ExtremesError('The peaks above the threshold are all equal: the tail cannot be fitted')
    shape, intercept = np.polyfit(X, Y, 1)
    shape = float(min(max(shape, SHAPE_LIMITS[0]), SHAPE_LIMITS[1]))
    intercept = float(np.mean(Y - shape * X))
    return {'peaks': np.sort(found), 'mean': mean, 'threshold': float(threshold), 'shape': shape, 'a': math.exp(intercept),
            'tail_share': float(np.count_nonzero(found > threshold)) / found.size, 'per_history': found.size / len(histories),
            'max': float(found.max())}


def peak_exceedance(model, x):
    """Probability that one peak exceeds x."""
    if x >= model['threshold']:
        u, mu, k = model['threshold'], model['mean'], model['shape']
        return model['tail_share'] * math.exp(-model['a'] * ((x - mu) ** k - (u - mu) ** k))
    p = model['peaks']
    return float(np.count_nonzero(p > x)) / p.size


def exceedance(models, probabilities, x):
    """Probability that the largest value of one period exceeds x, over the wind climate."""
    total = 0.0
    for model, weight in zip(models, probabilities):
        q = min(peak_exceedance(model, x), 1.0)
        total += weight * -math.expm1(model['per_history'] * math.log1p(-q)) if q < 1 else weight
    return total


def return_level(models, probabilities, duration_s, years=50.0):
    """Load whose largest value in a period of duration_s is exceeded once in `years` over the wind climate."""
    if duration_s <= 0 or years <= 0:
        raise ExtremesError('Duration and return period must be positive')
    target = duration_s / (years * YEAR_S)
    if sum(probabilities) <= target:
        raise ExtremesError('The wind-speed bins carry too little probability for this return period')
    lo = min(m['threshold'] for m in models)
    hi = max(m['max'] for m in models)
    step = max(max(m['max'] - m['mean'] for m in models) * 0.1, 1e-12)
    while exceedance(models, probabilities, hi) > target:
        hi += step
        step *= 2
    while exceedance(models, probabilities, lo) < target:
        lo -= max(abs(lo), 1.0)
    for _ in range(200):
        mid = 0.5 * (lo + hi)
        if exceedance(models, probabilities, mid) > target:
            lo = mid
        else:
            hi = mid
        if hi - lo <= 1e-9 * max(abs(hi), 1.0):
            break
    return 0.5 * (lo + hi)
