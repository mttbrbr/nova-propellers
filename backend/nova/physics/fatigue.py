"""Fatigue of a load history: rainflow counting, damage-equivalent loads and Palmgren–Miner damage.

Rainflow counting follows ASTM E1049-85 (three-point method on the turning points, the residue counted as half
cycles). The damage-equivalent load of a signal for a Wöhler (S–N) exponent m is the constant-range load at an
equivalent frequency f_eq over the same duration T that causes the same Miner damage:

    DEL = (Σ n_i S_i^m / (f_eq T))^{1/m}

(no mean-stress correction; ranges are of the signal itself, e.g. a bending moment). With an S–N curve
N(S) = N_ref (S_ref / S)^m the damage of the history is D = Σ n_i / N(S_i), and a lifetime damage follows by
scaling with the share of the lifetime the history represents.
"""
import math

import numpy as np


class FatigueError(ValueError):
    pass


def turning_points(x):
    x = np.asarray(x, float)
    if x.size < 2:
        return x
    keep = np.concatenate([[True], np.diff(x) != 0])
    x = x[keep]
    if x.size < 3:
        return x
    d = np.diff(x)
    peaks = np.nonzero(d[:-1] * d[1:] < 0)[0] + 1
    return np.concatenate([[x[0]], x[peaks], [x[-1]]])


def rainflow(x):
    """Cycles as (range, mean, count) with count 1.0 for full cycles and 0.5 for the residue."""
    stack, cycles = [], []
    for point in turning_points(x):
        stack.append(float(point))
        while len(stack) >= 3:
            X = abs(stack[-1] - stack[-2])
            Y = abs(stack[-2] - stack[-3])
            if X < Y:
                break
            if len(stack) == 3:
                cycles.append((Y, 0.5 * (stack[-2] + stack[-3]), 0.5))
                stack.pop(0)
            else:
                cycles.append((Y, 0.5 * (stack[-2] + stack[-3]), 1.0))
                last = stack.pop()
                stack.pop()
                stack.pop()
                stack.append(last)
    for a, b in zip(stack, stack[1:]):
        cycles.append((abs(b - a), 0.5 * (a + b), 0.5))
    return cycles


def equivalent_load(x, m, duration_s, frequency_hz=1.0):
    if m <= 0 or duration_s <= 0 or frequency_hz <= 0:
        raise FatigueError('Wöhler exponent, duration and equivalent frequency must be positive')
    total = sum(n * s**m for s, _, n in rainflow(x))
    return (total / (frequency_hz * duration_s)) ** (1 / m)


def miner(x, m, reference_range, reference_cycles):
    if reference_range <= 0 or reference_cycles <= 0:
        raise FatigueError('The S–N reference range and cycles must be positive')
    return sum(n / (reference_cycles * (reference_range / s) ** m) for s, _, n in rainflow(x) if s > 0)


def lifetime_damage(damage, duration_s, *, lifetime_years=20.0, occurrence=1.0, availability=1.0):
    """Damage over the lifetime when the history represents `occurrence` of the time (e.g. a wind-speed bin probability)."""
    seconds = lifetime_years * 365.25 * 24 * 3600 * occurrence * availability
    return damage * seconds / duration_s


def histogram(cycles, bins=10):
    if not cycles:
        return []
    ranges = np.array([c[0] for c in cycles])
    counts = np.array([c[2] for c in cycles])
    edges = np.linspace(0.0, ranges.max() * (1 + 1e-12) if ranges.max() > 0 else 1.0, bins + 1)
    index = np.clip(np.searchsorted(edges, ranges, side='right') - 1, 0, bins - 1)
    return [{'range_from': float(edges[i]), 'range_to': float(edges[i + 1]), 'cycles': float(counts[index == i].sum())} for i in range(bins)]


def statistics(x, *, m, duration_s, frequency_hz=1.0):
    x = np.asarray(x, float)
    if not np.all(np.isfinite(x)):
        raise FatigueError('The signal has non-finite values')
    return {'del': equivalent_load(x, m, duration_s, frequency_hz), 'max': float(x.max()), 'min': float(x.min()),
            'range': float(np.ptp(x)), 'cycles': float(sum(n for _, _, n in rainflow(x)))}


def check_exponent(m, label):
    if isinstance(m, bool) or not isinstance(m, (int, float)) or not math.isfinite(m) or m <= 0:
        raise FatigueError(f'{label}: the Wöhler exponent must be a positive number')
    return float(m)
