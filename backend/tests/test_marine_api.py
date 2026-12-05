"""Marine sections API: hull, propulsion and wake of a marine version, and the optimisation workflow they open."""
import base64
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

    def test_acoustics_run_is_saved(self):
        config = self.call('get', self.base)['config']
        self.assertEqual(config['acoustics']['thickness_ratio'], 0.06)
        config['acoustics']['distance_m'] = 500.0
        self.call('put', self.base, {'config': config})
        out = self.call('post', f'{self.base}/acoustics', {})
        self.assertEqual(out['values']['receiver_distance_m'], 500.0)
        self.assertGreater(out['values']['blade_rate_tone_db'], 100)
        self.assertEqual(self.call('get', f'{self.base}/runs')['acoustics']['result']['values'], out['values'])

    def test_workflow_optimises_the_pitch(self):
        workflow = self.call('post', f'{self.base}/workflow', {})
        out = engine.execute(workflow)
        self.assertEqual(out['status'], 'succeeded', {k: v.get('error') for k, v in out['blocks'].items()})
        best = out['blocks']['optimiser']['outputs']['values']
        self.assertGreaterEqual(best['design_keller_margin'], -1e-6)
        start = self.call('post', f'{self.base}/propulsion', {})['values']['design_brake_power_w']
        self.assertLessEqual(best['design_brake_power_w'], start * 1.0001)
        # the optimum back in the sections: the pitch ratio is a change to the version's rotor (Design flow)
        optimiser = out['blocks']['optimiser']['outputs']
        applied = self.call('post', f'{self.base}/apply', {'block_settings': optimiser['block_settings'], 'spec': optimiser['spec']})
        self.assertAlmostEqual(applied['spec_changes']['geometry.pitch_ratio'], optimiser['spec']['geometry']['pitch_ratio'])
        self.assertTrue(all(k.startswith(('geometry.', 'operating.')) for k in applied['spec_changes']))
        stored = self.call('get', f"/api/v2/simulations/{applied['simulation_id']}")
        self.assertAlmostEqual(stored['configuration']['spec']['geometry']['pitch_ratio'], optimiser['spec']['geometry']['pitch_ratio'])
        self.assertEqual(self.call('get', f"/api/v2/simulations/{applied['simulation_id']}/marine")['revision'], applied['record']['revision'])

    def test_a_run_version_gets_the_optimum_as_a_new_version(self):
        config = self.call('get', self.base)['config']
        config['propulsion']['design_speed_m_s'] = 6.1
        self.call('put', self.base, {'config': config})
        self.call('post', f"/api/v2/simulations/{self.simulation['id']}/run", {})
        self.assertTrue(self.call('get', f"/api/v2/simulations/{self.simulation['id']}")['locked'])
        spec = self.call('get', f"/api/v2/simulations/{self.simulation['id']}")['configuration']['spec']
        best = {**spec, 'geometry': {**spec['geometry'], 'pitch_ratio': spec['geometry']['pitch_ratio'] + 0.05}}
        out = self.call('post', f'{self.base}/apply', {'block_settings': {'propulsion': {'design_speed_m_s': 6.4}}, 'spec': best})
        self.assertTrue(out['new_version'])
        moved = self.call('get', f"/api/v2/simulations/{out['simulation_id']}")
        self.assertAlmostEqual(moved['configuration']['spec']['geometry']['pitch_ratio'], best['geometry']['pitch_ratio'])
        self.assertEqual(self.call('get', f"/api/v2/simulations/{out['simulation_id']}/marine")['config']['propulsion']['design_speed_m_s'], 6.4)
        # the run version keeps its geometry and its settings
        self.assertAlmostEqual(self.call('get', f"/api/v2/simulations/{self.simulation['id']}")['configuration']['spec']['geometry']['pitch_ratio'],
                               spec['geometry']['pitch_ratio'])
        self.assertEqual(self.call('get', self.base)['config']['propulsion']['design_speed_m_s'], 6.1)
        # a plain new version starts with the settings of the sections
        copy = self.call('post', f"/api/v2/simulations/{self.simulation['id']}/new-version", {})
        self.assertEqual(self.call('get', f"/api/v2/simulations/{copy['id']}/marine")['config']['propulsion']['design_speed_m_s'], 6.1)

    def test_other_kinds_and_project_deletion(self):
        other = self.call('post', '/api/v2/simulations', {'project_id': self.project['id'], 'name': 'hawt', 'kind': 'rotor',
                                                          'configuration': {'spec': rotors.merged({'kind': 'hawt'})}})
        self.call('get', f"/api/v2/simulations/{other['id']}/marine", status=422)
        self.call('put', self.base, {'config': self.call('get', self.base)['config']})
        from nova.infrastructure import library
        library.delete_project(self.project['id'])
        self.assertEqual(library.list_records('marine'), [])

    def test_settings_and_saved_runs_travel_with_the_project_archive(self):
        config = self.call('get', self.base)['config']
        config['hull']['wake_fraction'] = 0.27
        self.call('put', self.base, {'config': config})
        before = self.call('post', f'{self.base}/propulsion', {})
        response = self.client.get(f"/api/v2/projects/{self.project['id']}/archive")
        self.assertEqual(response.status_code, 200, response.text)
        imported = self.call('post', '/api/v2/projects/import', {'content_base64': base64.b64encode(response.content).decode()})
        self.assertNotEqual(imported['id'], self.project['id'])
        copy = next(s for s in self.call('get', f"/api/v2/projects/{imported['id']}/simulations"))
        self.assertNotEqual(copy['id'], self.simulation['id'])
        base = f"/api/v2/simulations/{copy['id']}/marine"
        restored = self.call('get', base)
        self.assertEqual(restored['config']['hull']['wake_fraction'], 0.27)
        self.assertEqual(restored['simulation_id'], copy['id'])
        self.assertEqual(restored['project_id'], imported['id'])
        runs = self.call('get', f'{base}/runs')
        self.assertAlmostEqual(runs['propulsion']['result']['values']['design_brake_power_w'], before['values']['design_brake_power_w'])
        # the original keeps its own records
        self.assertEqual(self.call('get', self.base)['simulation_id'], self.simulation['id'])

