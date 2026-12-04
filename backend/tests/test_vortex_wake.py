"""Skewed vortex-cylinder wake (Coleman, Feingold and Stempin, NACA ARR L5E10, 1945) and the rotor–rotor interference."""
import math

import numpy as np
import pytest

from nova.physics import drone
from nova.physics import vortex_wake as wake


@pytest.mark.parametrize('depth', [-0.5, 0.0, 0.5, 2.0])
def test_straight_cylinder_on_axis(depth):
    """A semi-infinite cylinder of ring vorticity γ: on its axis v = γ/2 (1 + z/√(z² + R²)), z the depth below the disk."""
    v = -wake.wake_velocity(np.array([[0.0, 0.0, -depth]]), 0.0)[0, 2]
    assert v == pytest.approx(0.5 * (1 + depth / math.hypot(depth, 1)), rel=0.025)


@pytest.mark.parametrize('skew', [20, 45, 70])
def test_longitudinal_gradient_of_the_skewed_wake(skew):
    """Coleman et al.: across the disk the downwash grows towards the rear as v₀ (1 + tan(χ/2) x/R)."""
    pts = np.array([[-0.1, 0, 0], [0, 0, 0], [0.1, 0, 0]])
    v = -wake.wake_velocity(pts, math.radians(skew))[:, 2]
    assert (v[0] - v[2]) / v[1] / 0.2 == pytest.approx(math.tan(math.radians(skew) / 2), rel=0.03)


def test_interference_on_a_quadcopter():
    """In hover the neighbours sit outside the wakes (a slight upwash); in forward flight the rear rotors fly in the front
    rotors' wakes and the front ones in their upwash, with a net power cost."""
    P = [r['position_m'] for r in drone.layout('quad_x', 0.18)]
    hover = wake.interference(P, 0.127, 5.0, 1.225, 0.0, 0.0)
    assert -0.01 < hover['extra_downwash_m_s'][0] / hover['induced_velocity_m_s'] < 0
    cruise = wake.interference(P, 0.127, 5.0, 1.225, 0.5, 8.0)
    rear = [dv for p, dv in zip(P, cruise['extra_downwash_m_s']) if p[0] < 0]
    front = [dv for p, dv in zip(P, cruise['extra_downwash_m_s']) if p[0] > 0]
    assert min(rear) > 0.1 * cruise['induced_velocity_m_s'] and max(front) < 0
    assert cruise['interference_power_w'] > 0
    far = wake.interference([r['position_m'] for r in drone.layout('quad_x', 2.0)], 0.127, 5.0, 1.225, 0.5, 8.0)
    assert far['interference_power_w'] < 0.2 * cruise['interference_power_w']


def test_glauert_inflow():
    v = wake.glauert_inflow(5.0, 1.225, math.pi * 0.127**2, 0.0, 0.0)
    assert v == pytest.approx(math.sqrt(5.0 / (2 * 1.225 * math.pi * 0.127**2)))
    fast = wake.glauert_inflow(5.0, 1.225, math.pi * 0.127**2, 0.0, 20.0)
    assert fast * 2 * 1.225 * math.pi * 0.127**2 * math.hypot(20.0, fast) == pytest.approx(5.0)
