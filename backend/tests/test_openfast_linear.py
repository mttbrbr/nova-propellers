"""OpenFAST structural linearisation: case switches, .lin reader, multi-blade transform and the block."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
from fastapi.testclient import TestClient

import database
from main import app
from nova.adapters import openfast_linear
from nova.blocks import engine, templates
from tests.test_openfast_rotor_case import EXAMPLE_ROTOR, example_structure

REAL = Path(os.path.expanduser('~/.local/share/nova-external/openfast/5.0.0/bin/openfast'))


def synthetic_lin(path, omega, azimuth, blade_hz, tower_hz):
    """A .lin file with one tower mode and three identical blades that do not interact (rotating frame)."""
    names = [('F', 'ED 1st tower fore-aft bending mode DOF (internal DOF index = DOF_TFA1), m')]
    names += [('T', f'ED 1st flapwise bending-mode DOF of blade {b} (internal DOF index = DOF_BF({b},1)), m') for b in (1, 2, 3)]
    states = names + [(r, 'ED First time derivative of ' + d[3:]) for r, d in names]
    n = len(names)
    stiffness = np.diag([(2 * np.pi * tower_hz) ** 2] + [(2 * np.pi * blade_hz) ** 2] * 3)
    A = np.block([[np.zeros((n, n)), np.eye(n)], [-stiffness, np.zeros((n, n))]])
    rows = '\n'.join(f'   {i + 1:8d}    0.000E+00                                 {r}               2         {d}'
                     for i, (r, d) in enumerate(states))
    matrix = '\n'.join(' '.join(f'{v: .15E}' for v in row) for row in A)
    Path(path).write_text(f"""
Linearized model: synthetic

Simulation information:
   Simulation time:                     0.0000 s
   Rotor Speed:                         {omega:.10f} rad/s
   Azimuth:                             {azimuth:.10f} rad
   Wind Speed:                          0.0000 m/s
   Number of continuous states:        {len(states)}
   Number of discrete states:           0
   Number of constraint states:         0
   Number of inputs:                    0
   Number of outputs:                   0
   Jacobians included in this file?    No

Order of continuous states:
   Row/Column Operating Point                     Rotating Frame? Derivative Order Description
   ---------- ---------------                     --------------- ---------------- -----------
{rows}


Linearized state matrices:

A: {len(states)} x {len(states)}
{matrix}
""")


class TransformTests(unittest.TestCase):
    def test_independent_blades_give_collective_and_whirl(self):
        omega, blade, tower = 2 * np.pi * 0.5, 3.0, 1.2
        with tempfile.TemporaryDirectory() as folder:
            for k in range(6):
                synthetic_lin(Path(folder) / f'case.{k + 1}.lin', omega, 2 * np.pi * k / 6, blade, tower)
            found = {m['label']: m for m in openfast_linear.read_case(folder, 'case')}
        self.assertEqual(set(found), {'tower_fa1', 'collective_flap1', 'bw_flap1', 'fw_flap1'})
        self.assertAlmostEqual(found['tower_fa1']['frequency_hz'], tower, places=9)
        self.assertAlmostEqual(found['collective_flap1']['frequency_hz'], blade, places=9)
        self.assertAlmostEqual(found['bw_flap1']['frequency_hz'], blade - 0.5, places=9)
        self.assertAlmostEqual(found['fw_flap1']['frequency_hz'], blade + 0.5, places=9)
        for m in found.values():
            self.assertAlmostEqual(m['damping_ratio'], 0.0, places=9)
            self.assertGreater(m['share'], 0.99)

    def test_parked_rotor_has_two_cyclic_modes(self):
        with tempfile.TemporaryDirectory() as folder:
            synthetic_lin(Path(folder) / 'case.1.lin', 0.0, 0.0, 3.0, 1.2)
            labels = sorted(m['label'] for m in openfast_linear.read_case(folder, 'case'))
        self.assertEqual(labels, ['collective_flap1', 'cyclic_a_flap1', 'cyclic_b_flap1', 'tower_fa1'])

    def test_missing_files(self):
        with tempfile.TemporaryDirectory() as folder, self.assertRaisesRegex(openfast_linear.LinearizationError, r'no linearisation'):
            openfast_linear.read_case(folder, 'case')


class CaseTests(unittest.TestCase):
    def test_switches(self):
        with tempfile.TemporaryDirectory() as folder:
            info = openfast_linear.write_linearization_case(EXAMPLE_ROTOR, example_structure(), 45.0, folder)
            fst = (Path(folder) / info['input_file']).read_text()
            ed = (Path(folder) / f'{info["stem"]}_ElastoDyn.dat').read_text()
        for key, value in (('CompAero', '0'), ('CompInflow', '0'), ('Gravity', '0'), ('Linearize', 'True'), ('CalcSteady', 'True'),
                           ('NLinTimes', str(openfast_linear.AZIMUTHS))):
            self.assertRegex(fst, rf'(?m)^\s*{value}\s+{key}\s')
        self.assertRegex(ed, r'(?m)^45\s+RotSpeed\s')
        with tempfile.TemporaryDirectory() as folder:
            info = openfast_linear.write_linearization_case(EXAMPLE_ROTOR, example_structure(), 0.0, folder)
            fst = (Path(folder) / info['input_file']).read_text()
        self.assertRegex(fst, r'(?m)^\s*False\s+CalcSteady\s')
        self.assertRegex(fst, r'(?m)^\s*0\s+LinTimes\s')


class BlockTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.db = patch.object(database, 'DB_PATH', Path(self.directory.name) / 'library.sqlite')
        self.db.start()
        self.client = TestClient(app)
        self.client.__enter__()

    def tearDown(self):
        self.client.__exit__(None, None, None)
        self.db.stop()
        self.directory.cleanup()

    def workflow(self, rpm):
        t = templates.template('structural_campbell')
        nodes = [n for n in t['nodes'] if n['id'] in ('rotor', 'operating', 'hub', 'nacelle', 'tower', 'blade')]
        nodes.append({'id': 'lin', 'type': 'openfast_linearization', 'config': {'rpm': rpm}, 'position': {'x': 0, 'y': 0}})
        edges = [e for e in t['edges'] if e['source'] == 'rotor' and e['target'] == 'operating']
        edges += [{'source': 'operating', 'source_port': 'spec', 'target': 'lin', 'target_port': 'spec'}]
        edges += [{'source': k, 'source_port': k, 'target': 'lin', 'target_port': k} for k in ('hub', 'nacelle', 'tower', 'blade')]
        return {**t, 'nodes': nodes, 'edges': edges}

    def test_needs_an_executable(self):
        result = engine.execute(self.workflow([0]))
        self.assertEqual(result['blocks']['lin']['status'], 'failed')
        self.assertIn('Settings → Integrations', result['blocks']['lin']['error'])

    @unittest.skipUnless(REAL.exists(), 'OpenFAST 5.0.0 is not installed')
    def test_real_openfast_agrees_with_nova(self):
        response = self.client.post('/api/v1/adapters/openfast/configure', json={'executable': str(REAL), 'environment_kind': 'local_executable'})
        self.assertEqual(response.status_code, 200, response.text)
        result = engine.execute(self.workflow([60]))
        block = result['blocks']['lin']
        self.assertEqual(block['status'], 'succeeded', block.get('error'))
        rows = {r['mode']: r for r in block['outputs']['table']['rows']}
        for mode in ('tower_fa1', 'tower_ss1'):
            self.assertLess(abs(rows[mode]['difference_pct']), 2.0, rows[mode])
        for mode in ('bw_flap1', 'fw_flap1', 'collective_flap1', 'bw_edge1', 'fw_edge1', 'collective_edge1'):
            self.assertLess(abs(rows[mode]['difference_pct']), 8.0, rows[mode])
        self.assertAlmostEqual(rows['fw_flap1']['openfast_hz'] - rows['bw_flap1']['openfast_hz'], 2.0, delta=0.15)
        self.assertLess(block['outputs']['values']['max_difference_pct'], 12.0)


if __name__ == '__main__':
    unittest.main()
