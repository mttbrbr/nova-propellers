"""Wind-turbine sections: site (Weibull at hub height, shear, IEC class) and power (curve, energy, levelised cost)."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import database
from main import app
from nova.application import wind
from nova.physics import rotors

HAWT = rotors.merged({'kind': 'hawt'})


def test_site_moves_the_weibull_to_the_hub_and_checks_the_class():
    config = wind.default()
    config['site'].update(measurement_height_m=10.0, hub_height_m=40.0, shear_exponent=0.2)
    out = wind.site(HAWT, config)
    v = out['values']
    A = 7.5 * 4.0**0.2
    assert v['weibull_a_hub_m_s'] == pytest.approx(A)
    assert v['mean_wind_hub_m_s'] == pytest.approx(A * math.gamma(1.5))
    assert v['power_density_w_m2'] == pytest.approx(0.5 * 1.225 * A**3 * math.gamma(2.5))
    assert sum(b['hours_per_year'] for b in out['bins']) == pytest.approx(8760, rel=1e-3)
    assert v['class_mean_limit_m_s'] == pytest.approx(7.5)  # class III: 0.2 × 37.5
    assert any('exceeds class III' in n for n in out['notes'])  # 8.0 m/s mean at 40 m
    config['site']['turbine_class'] = 'I'
    assert wind.site(HAWT, config)['values']['class_mean_margin_m_s'] > 0


def test_power_curve_energy_and_cost():
    config = wind.default()
    config['power'].update(capital_cost=40000.0, opex_per_year=800.0)
    out = wind.power(HAWT, config)
    v = out['values']
    rated = config['power']['rated_power_w']
    assert max(r['power_w'] for r in out['rows']) == pytest.approx(rated, rel=1e-6)
    assert any(r['region'].startswith('3') for r in out['rows'])
    assert v['capacity_factor'] == pytest.approx(v['aep_mwh'] * 1000 / (rated / 1000 * 8760))
    assert sum(b['energy_kwh'] for b in out['energy_by_bin']) / 1000 == pytest.approx(v['aep_mwh'], rel=0.03)
    crf = 0.06 * 1.06**20 / (1.06**20 - 1)
    assert v['lcoe_per_mwh'] == pytest.approx((40000 * crf + 800) / v['aep_mwh'])
    lossy = wind.power(HAWT, {**config, 'power': {**config['power'], 'losses': 0.15}})['values']['aep_mwh']
    assert lossy == pytest.approx(v['aep_mwh'] * 0.85 / 0.95, rel=1e-6)


def test_vertical_axis_and_inputs():
    vawt = wind.power(rotors.merged({'kind': 'vawt'}), {**wind.default(), 'power': {**wind.default()['power'], 'rated_power_w': 1000.0}})
    assert vawt['values']['aep_mwh'] > 0 and vawt['values']['cp_max'] < 0.593
    with pytest.raises(wind.WindServiceError, match='wind-turbine version'):
        wind.site(rotors.merged({'kind': 'marine'}), wind.default())
    with pytest.raises(wind.WindServiceError, match='Weibull shape'):
        wind.site(HAWT, {'site': {'weibull_k': 0.1}})


class WindApi(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DB_PATH', Path(self.directory.name) / 'library.sqlite')
        self.db.start()
        self.client = TestClient(app)
        self.client.__enter__()
        self.project = self.call('post', '/api/v2/projects', {'name': 'Wind'})
        self.simulation = self.call('post', '/api/v2/simulations', {'project_id': self.project['id'], 'name': 'H10', 'kind': 'rotor',
                                                                    'configuration': {'spec': HAWT}})
        self.base = f"/api/v2/simulations/{self.simulation['id']}/wind"

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.db.stop()
        self.directory.cleanup()

    def call(self, method, path, body=None, status=200):
        response = getattr(self.client, method)(path, json=body) if body is not None else getattr(self.client, method)(path)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_round_trip_runs_and_deletion(self):
        record = self.call('get', self.base)
        config = record['config']
        config['site']['hub_height_m'] = 36.0
        saved = self.call('put', self.base, {'config': config, 'expected_revision': None})
        self.assertEqual(self.call('get', self.base)['config']['site']['hub_height_m'], 36.0)
        site = self.call('post', f'{self.base}/site', {})
        self.assertEqual(site['values']['hub_height_m'], 36.0)
        power = self.call('post', f'{self.base}/power', {})
        self.assertGreater(power['values']['aep_mwh'], 0)
        self.call('put', self.base, {'config': {**config, 'site': {**config['site'], 'weibull_k': 0.1}}, 'expected_revision': saved['revision']})
        self.call('post', f'{self.base}/site', {}, status=422)
        marine = self.call('post', '/api/v2/simulations', {'project_id': self.project['id'], 'name': 'B4', 'kind': 'rotor',
                                                           'configuration': {'spec': rotors.merged({'kind': 'marine'})}})
        self.call('get', f"/api/v2/simulations/{marine['id']}/wind", status=422)
        self.call('delete', f"/api/v2/projects/{self.project['id']}")
        from nova.infrastructure import library
        self.assertEqual([r for r in library.list_records('wind') if r.get('simulation_id') == self.simulation['id']], [])


def test_pitch_control_through_rated():
    """Jonkman's PI gains on the linearised rotor: the speed returns to rated after a step through rated, the pitch settles
    near the steady value of the end wind, and the loop keeps a healthy margin."""
    out = wind.dynamics(HAWT, wind.default())
    v = out['values']
    J, zeta, wn, qb = v['rotor_inertia_kg_m2'], 0.7, 0.6, v['dQ_dpitch_nm_per_deg']
    assert v['kp_deg_per_rad_s'] == pytest.approx(2 * J * zeta * wn / (-qb))
    assert v['ki_deg_per_rad'] == pytest.approx(J * wn**2 / (-qb))
    assert v['pitch_loop_phase_margin_deg'] > 45
    assert 0 < v['rotor_speed_overshoot_pct'] < 25 and v['settling_time_s'] < 30
    assert v['final_pitch_deg'] == pytest.approx(v['steady_pitch_deg'], abs=0.6)
    assert v['max_power_ratio'] < 1.3
    with pytest.raises(wind.WindServiceError, match='horizontal-axis'):
        wind.dynamics(rotors.merged({'kind': 'vawt'}), wind.default())
