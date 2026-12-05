"""Drone sections API: configuration per version, performance and flight simulation."""
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi.testclient import TestClient

import database
from main import app
from nova.physics import rotors

CANONICAL = {'diameter_m': 0.254, 'blades': 2,
             'stations': [{'radius_m': 0.254 / 2 * x, 'chord_m': 0.127 * (0.20 - 0.1 * (x - 0.15)),
                           'twist_deg': 40.0 - 28.0 * (x - 0.15) / 0.85} for x in (0.15, 0.3, 0.45, 0.6, 0.75, 0.9, 1.0)]}


class DroneApi(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DB_PATH', Path(self.directory.name) / 'library.sqlite')
        self.db.start()
        self.client = TestClient(app)
        self.client.__enter__()
        project = self.project = self.call('post', '/api/v2/projects', {'name': 'Drone'})
        self.simulation = self.call('post', '/api/v2/simulations', {'project_id': project['id'], 'name': 'quad', 'kind': 'rotor',
                                                                    'configuration': {'spec': rotors.merged({'kind': 'propeller'})}})
        self.base = f"/api/v2/simulations/{self.simulation['id']}/drone"

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.db.stop()
        self.directory.cleanup()

    def call(self, method, path, body=None, status=200):
        response = getattr(self.client, method)(path, json=body) if body is not None else getattr(self.client, method)(path)
        self.assertEqual(response.status_code, status, response.text)
        return response.json()

    def test_optimum_of_the_workflow_back_in_the_section(self):
        """Optimise from the section, run the workflow, apply the optimum: the section reads the optimised settings."""
        saved = self.call('put', self.base, {'config': self.call('get', self.base)['config']})
        workflow = self.call('post', f'{self.base}/workflow', {'canonical': CANONICAL})
        for n in workflow['nodes']:
            if n['type'] == 'design_optimizer':
                n['config']['max_evaluations'] = 12
        run = self.call('post', '/api/v1/blocks/run', {'workflow': workflow})
        optimiser = next(b['outputs'] for b in run['blocks'].values() if 'block_settings' in (b.get('outputs') or {}))
        best = optimiser['block_settings']['battery']['capacity_mah']
        advice = optimiser['advice']  # measured against the current design, with what to change
        self.assertEqual(advice['variables'][0]['current'], saved['config']['battery']['capacity_mah'])
        self.assertGreater(advice['improvement_pct'], 0)
        self.assertTrue(advice['recommendations'][0].startswith('Change '))
        self.assertEqual([v['label'] for v in advice['variables']], ['battery capacity (mAh)', 'motor Kv (rpm/V)'])  # readable names
        self.assertIn('battery capacity (mAh)', advice['recommendations'][0])
        before = saved['config']['battery']
        # the optimisation is kept in the section (its advice) until applied
        self.call('post', f'{self.base}/optimisation', {'advice': advice, 'block_settings': optimiser['block_settings'], 'spec': optimiser['spec']})
        kept = self.call('get', f'{self.base}/runs')['optimisation']['result']
        self.assertFalse(kept['applied'])
        self.assertEqual(kept['advice']['improvement_pct'], advice['improvement_pct'])
        out = self.call('post', f'{self.base}/apply', {'block_settings': optimiser['block_settings'], 'spec': optimiser['spec']})
        self.assertTrue(self.call('get', f'{self.base}/runs')['optimisation']['result']['applied'])
        self.assertIn('battery.capacity_mah', out['applied'])
        after = self.call('get', self.base)['config']['battery']
        self.assertAlmostEqual(after['capacity_mah'], best)
        if before.get('mass_kg'):  # the mass follows the capacity at the pack's specific energy
            self.assertAlmostEqual(after['mass_kg'] / after['capacity_mah'], before['mass_kg'] / before['capacity_mah'])
        self.assertEqual(out['record']['revision'], saved['revision'] + 1)

    def test_runs_are_kept_with_their_settings(self):
        """A section run is stored with the settings it used: leaving the page and coming back loses nothing."""
        self.assertEqual(self.call('get', f'{self.base}/runs'), {})
        out = self.call('post', f'{self.base}/performance', {'canonical': CANONICAL})
        again = self.call('post', f'{self.base}/performance', {'canonical': CANONICAL})
        runs = self.call('get', f'{self.base}/runs')
        self.assertEqual(set(runs), {'performance'})  # the latest per action
        self.assertEqual(runs['performance']['result']['summary'], again['summary'])
        self.assertEqual(runs['performance']['result']['summary'], out['summary'])
        self.assertIn('vehicle', runs['performance']['config'])
        self.call('post', f'{self.base}/workflow', {'canonical': CANONICAL})
        self.assertEqual(set(self.call('get', f'{self.base}/runs')), {'performance'})  # a workflow is not a run
        self.call('delete', f"/api/v2/projects/{self.project['id']}")
        from nova.infrastructure import library
        self.assertEqual(library.find_records('section_run', self.simulation['id']), [])

    def test_save_and_reload_the_configuration(self):
        record = self.call('get', self.base)
        self.assertIsNone(record['revision'])
        config = record['config']
        config['vehicle']['configuration'] = 'hexa_x'
        saved = self.call('put', self.base, {'config': config})
        again = self.call('get', self.base)
        self.assertEqual(again['config']['vehicle']['configuration'], 'hexa_x')
        self.assertEqual(again['revision'], saved['revision'])

    def test_performance_with_the_design_propeller_or_a_parametric_one(self):
        config = self.call('get', self.base)['config']
        missing = self.client.post(f'{self.base}/performance', json={'config': config})
        self.assertEqual(missing.status_code, 422)
        self.assertIn('Propeller section has no geometry', missing.text)
        out = self.call('post', f'{self.base}/performance', {'config': config, 'canonical': CANONICAL, 'airfoil': 'Unknown foil'})
        self.assertGreater(out['summary']['hover_endurance_min'], 1)
        self.assertTrue(any('no polar' in n for n in out['notes']))
        config['propeller']['source'] = 'parametric'
        out = self.call('post', f'{self.base}/performance', {'config': config})
        self.assertTrue(any('Parametric propeller' in n for n in out['notes']))

    def test_flight_simulation(self):
        config = self.call('get', self.base)['config']
        config['propeller']['source'] = 'parametric'
        config['scenario'].update(duration_s=4.0, heading_step_time_s=3.0, gust_time_s=2.5)
        out = self.call('post', f'{self.base}/flight', {'config': config})
        self.assertGreater(out['margins']['roll_rate_phase_margin_deg'], 40)
        self.assertEqual(len(out['series']['time_s']), len(out['series']['north']))
        self.assertIn('motor_4', out['series'])
        self.assertLess(out['metrics']['gust_drift_m'], 0.3)
        both = self.call('post', f'{self.base}/flight', {'config': config, 'compare': True})
        self.assertEqual(both['comparison']['architecture'], 'lqr')
        self.assertEqual(len(both['comparison']['series']['north']), len(both['series']['north']))
        short = self.call('post', f'{self.base}/flight', {'config': {**config, 'scenario': {**config['scenario'], 'duration_s': 2.0}}})
        self.assertIsNone(short['metrics']['gust_drift_m'])  # the gust comes after the end
        bad = self.client.post(f'{self.base}/flight', json={'config': {**config, 'scenario': {**config['scenario'], 'dt_s': 0.5}}})
        self.assertEqual(bad.status_code, 422)

    def test_deleting_the_project_removes_its_drone_data(self):
        from nova.infrastructure import library
        self.call('put', self.base, {'config': self.call('get', self.base)['config']})
        self.assertEqual(len(library.list_records('drone')), 1)
        library.delete_project(self.project['id'])
        self.assertEqual(library.list_records('drone'), [])

    def test_workflow_from_the_sections_runs_the_optimiser(self):
        from nova.blocks import engine
        config = self.call('get', self.base)['config']
        config['propeller']['source'] = 'parametric'
        workflow = self.call('post', f'{self.base}/workflow', {'config': config})
        out = engine.execute(workflow)
        self.assertEqual(out['status'], 'succeeded', {k: v.get('error') for k, v in out['blocks'].items()})
        best = out['blocks']['optimiser']['outputs']['values']
        self.assertLessEqual(best['hover_throttle'], 0.75 + 1e-6)
        self.assertGreater(best['hover_endurance_min'], 15.0)
