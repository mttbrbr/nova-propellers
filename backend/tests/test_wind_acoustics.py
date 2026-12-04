"""Wind-turbine noise in the Acoustics section: BPM self-noise of the HAWT blade sections at the IEC 61400-11 position."""
import math

import pytest

from nova.application import wind
from nova.physics import rotors


def _spec():
    return rotors.merged({'kind': 'hawt'})


def test_hawt_noise_at_the_iec_position():
    out = wind.acoustics(_spec(), wind.default())
    v = out['values']
    R = _spec()['geometry']['radius_m']
    assert v['reference_distance_m'] == pytest.approx(wind.default()['site']['hub_height_m'] + R)
    H = wind.default()['site']['hub_height_m']
    slant = math.hypot(H, v['reference_distance_m'])
    assert v['sound_power_dba'] == pytest.approx(v['reference_level_dba'] - 6 + 10 * math.log10(4 * math.pi * slant**2))
    assert 70 < v['sound_power_dba'] < 110
    levels = [r['overall_dba'] for r in out['by_distance']]
    assert levels == sorted(levels, reverse=True)
    assert out['around'][0]['overall_dba'] == pytest.approx(out['around'][-1]['overall_dba'])


def test_hawt_noise_grows_with_wind_speed_and_tripping():
    base = wind.acoustics(_spec(), {**wind.default(), 'acoustics': {'wind_speed_m_s': 6.0}})['values']['sound_power_dba']
    fast = wind.acoustics(_spec(), {**wind.default(), 'acoustics': {'wind_speed_m_s': 10.0}})['values']['sound_power_dba']
    assert fast > base + 3  # self-noise grows about as the fifth power of the flow speed
    with pytest.raises(wind.WindServiceError):
        wind.acoustics(rotors.merged({'kind': 'vawt'}), wind.default())
