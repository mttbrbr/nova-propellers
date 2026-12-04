"""Air-propeller sections: requirement points with the motor, the motor map and the installation at an angle to the flow."""
import math
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import database
from main import app
from nova.application import propeller
from nova.physics import drone, rotors

SPEC = rotors.merged({'kind': 'propeller'})


def test_requirement_points_balance_thrust_and_motor():
    out = propeller.requirements(SPEC, propeller.default())
    rotor, motor = drone.Rotor(SPEC), drone.motor_record(propeller.default()['motor'])
    for row in out['rows']:
        point = rotor.operate(row['rpm'], row['speed_m_s'])
        assert point['thrust_n'] == pytest.approx(row['thrust_n'], rel=1e-3)  # the rotor speed delivers the thrust asked
        state = drone.motor_state(motor, row['rpm'], point['torque_nm'])
        assert row['current_a'] == pytest.approx(state['current_a'], rel=1e-3)
        assert row['available_thrust_n'] > row['thrust_n'] and row['feasible']
    cruise = out['rows'][-1]
    assert cruise['overall_efficiency'] == pytest.approx(cruise['propeller_efficiency'] * cruise['shaft_power_w'] / cruise['electrical_power_w'])
    hard = propeller.default()
    hard['requirements']['points'] = [{'name': 'Heavy', 'speed_m_s': 0.0, 'thrust_n': 40.0}]
    heavy = propeller.requirements(SPEC, hard)
    assert heavy['values']['points_met'] == 0 and any('limit' in n or 'cannot' in n for n in heavy['notes'] + [r.get('error', '') for r in heavy['rows']])


def test_motor_map_and_installation():
    curves = propeller.motor_map(SPEC, propeller.default())['curves']
    static = curves[0]['rows']
    assert [r['thrust_n'] for r in static] == sorted(r['thrust_n'] for r in static)  # more voltage, more thrust
    tilted = propeller.installation(SPEC, propeller.default())
    inst = tilted['values']
    assert inst['blade_thrust_1p_pct'] > 1
    straight_out = propeller.installation(SPEC, {**propeller.default(), 'installation': {'shaft_angle_deg': 0.0, 'point': 'Cruise'}})
    straight = straight_out['values']
    assert straight['blade_thrust_1p_pct'] < 0.5 < inst['blade_thrust_1p_pct']
    assert inst['blade_passing_hz'] == pytest.approx(2 * inst['rpm'] / 60)
    # noise: tones and broadband over the directions, the total never below either part
    for row in tilted['directivity']:
        assert row['overall_dba'] >= max(row['tonal_dba'], row['broadband_dba']) - 1e-9
    assert len(tilted['spectrum']['bands']) == 31 and tilted['spectrum']['tones'][0]['frequency_hz'] == pytest.approx(inst['blade_passing_hz'])
    assert math.isfinite(inst['overall_dba']) and 0 < inst['loudest_angle_deg'] < 180
    # the once-per-revolution load of the tilted shaft raises the higher harmonics of the tones
    assert tilted['spectrum']['tones'][4]['loading_db'] > straight_out['spectrum']['tones'][4]['loading_db'] or \
        inst['tonal_dba'] > straight['tonal_dba']
    with pytest.raises(propeller.PropellerServiceError, match='air-propeller version'):
        propeller.requirements(rotors.merged({'kind': 'marine'}), propeller.default())


class PropellerApi(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DB_PATH', Path(self.directory.name) / 'library.sqlite')
        self.db.start()
        self.client = TestClient(app)
        self.client.__enter__()
        project = self.client.post('/api/v2/projects', json={'name': 'Prop'}).json()
        self.simulation = self.client.post('/api/v2/simulations', json={'project_id': project['id'], 'name': 'P', 'kind': 'rotor',
                                                                          'configuration': {'spec': SPEC}}).json()
        self.base = f"/api/v2/simulations/{self.simulation['id']}/propeller"

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.db.stop()
        self.directory.cleanup()

    def test_round_trip_and_runs(self):
        config = self.client.get(self.base).json()['config']
        config['motor']['supply_voltage_v'] = 22.2
        saved = self.client.put(self.base, json={'config': config, 'expected_revision': None})
        self.assertEqual(saved.status_code, 200, saved.text)
        self.assertEqual(self.client.get(self.base).json()['config']['motor']['supply_voltage_v'], 22.2)
        for path in ('requirements', 'motor', 'installation'):
            response = self.client.post(f'{self.base}/{path}', json={})
            self.assertEqual(response.status_code, 200, response.text)
