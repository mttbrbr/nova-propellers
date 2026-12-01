"""Marine sections API: hull, propulsion and wake of a marine version, and the optimisation workflow they open."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import database
from main import app
from nova.blocks import engine
from nova.physics import rotors


class MarineApi(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DB_PATH', Path(self.directory.name) / 'library.sqlite')
        self.db.start()
        self.client = TestClient(app)
        self.client.__enter__()
        self.project = self.call('post', '/api/v2/projects', {'name': 'Marine'})
        self.simulation = self.call('post', '/api/v2/simulations', {'project_id': self.project['id'], 'name': 'B4', 'kind': 'rotor',
                                                                    'configuration': {'spec': rotors.merged({'kind': 'marine'})}})
        self.base = f"/api/v2/simulations/{self.simulation['id']}/marine"

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.db.stop()
        self.directory.cleanup()

    def call(self, method, path, body=None, status=200):
        response = getattr(self.client, method)(path, json=body) if body is not None else getattr(self.client, method)(path)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_sections_round_trip_and_runs(self):
        record = self.call('get', self.base)
        config = record['config']
        config['hull']['wake_fraction'] = 0.25
        self.call('put', self.base, {'config': config})
        self.assertEqual(self.call('get', self.base)['config']['hull']['wake_fraction'], 0.25)
        propulsion = self.call('post', f'{self.base}/propulsion', {})
        self.assertEqual(propulsion['values']['wake_fraction'], 0.25)
        self.assertGreater(len(propulsion['open_water']['rows']), 5)
        config['propulsion']['propeller_model'] = 'bseries'
        series = self.call('post', f'{self.base}/propulsion', {'config': config})
        self.assertEqual(series['values']['propeller_model'], 'bseries')
        wake = self.call('post', f'{self.base}/wake', {})
        self.assertGreater(wake['values']['blade_rate_hz'], 0)
        self.assertEqual(len(wake['field']['velocity_ratio']), len(wake['field']['r_over_R']))

    def test_workflow_optimises_the_pitch(self):
        workflow = self.call('post', f'{self.base}/workflow', {})
        out = engine.execute(workflow)
        self.assertEqual(out['status'], 'succeeded', {k: v.get('error') for k, v in out['blocks'].items()})
        best = out['blocks']['optimiser']['outputs']['values']
        self.assertGreaterEqual(best['design_keller_margin'], -1e-6)
        start = self.call('post', f'{self.base}/propulsion', {})['values']['design_brake_power_w']
        self.assertLessEqual(best['design_brake_power_w'], start * 1.0001)

    def test_other_kinds_and_project_deletion(self):
        other = self.call('post', '/api/v2/simulations', {'project_id': self.project['id'], 'name': 'hawt', 'kind': 'rotor',
                                                          'configuration': {'spec': rotors.merged({'kind': 'hawt'})}})
        self.call('get', f"/api/v2/simulations/{other['id']}/marine", status=422)
        self.call('put', self.base, {'config': self.call('get', self.base)['config']})
        from nova.infrastructure import library
        library.delete_project(self.project['id'])
        self.assertEqual(library.list_records('marine'), [])
