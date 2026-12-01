"""Optimiser variables on downstream block settings and planform control points."""
import copy
import math
import unittest

import numpy as np

from nova.blocks import engine, fem, optimization
from nova.physics import rotors


def _edge(a, ap, b, bp):
    return {'source': a, 'source_port': ap, 'target': b, 'target_port': bp}


class Planform(unittest.TestCase):
    def test_control_points_scale_chord_and_offset_twist(self):
        base = rotors.merged({'kind': 'hawt'})
        _, plain, _ = rotors.build(base)
        shaped = copy.deepcopy(base)
        shaped['geometry'].update({'chord_cp1': 1.2, 'chord_cp6': 0.8, 'twist_cp3': 2.0})
        _, rotor, _ = rotors.build(shaped)
        self.assertAlmostEqual(rotor.chord_m[0] / plain.chord_m[0], 1.2)
        self.assertAlmostEqual(rotor.chord_m[-1] / plain.chord_m[-1], 0.8)
        self.assertTrue(np.all(rotor.twist_deg - plain.twist_deg >= -1e-12))
        unchanged = copy.deepcopy(base)
        unchanged['geometry'].update({'chord_cp2': 1.0, 'twist_cp4': 0.0})
        np.testing.assert_allclose(rotors.build(unchanged)[1].chord_m, plain.chord_m)


class BlockSettings(unittest.TestCase):
    def test_paths_and_labels(self):
        self.assertEqual(optimization.block_path('block:layup:components.2.plies.0.thickness_m'),
                         ('layup', ['components', '2', 'plies', '0', 'thickness_m']))
        self.assertIsNone(optimization.block_path('geometry.radius_m'))
        self.assertEqual(optimization.variable_label('block:layup:components.2.plies.0.thickness_m'), 'layup_components_2_plies_0_thickness_m')
        with self.assertRaises(optimization.OptimizationError):
            optimization.block_path('block:layup:components..x')

    def test_with_settings_starts_from_defaults(self):
        node = engine.with_settings({'id': 'l', 'type': 'blade_layup', 'config': {'construction': 'composite'}},
                                    {'components.2.plies.0.thickness_m': 0.002})
        self.assertEqual(node['config']['components'][2]['plies'][0]['thickness_m'], 0.002)
        with self.assertRaisesRegex(engine.BlockError, 'does not exist'):
            engine.with_settings(node, {'components.40.plies.0.thickness_m': 1.0})

    def test_minimum_mass_spar_cap_for_a_frequency_target(self):
        layup = {**copy.deepcopy(engine.BLOCKS['blade_layup']['defaults']), 'construction': 'composite', 'stations': 7}
        target = 10.0  # the 1 mm starting plies give about 10.2 Hz
        nodes = [{'id': 'rotor', 'type': 'rotor_hawt', 'config': engine.BLOCKS['rotor_hawt']['defaults']},
                 {'id': 'opt', 'type': 'design_optimizer', 'config': {
                     'variables': [{'path': 'block:layup:components.2.plies.0.thickness_m', 'min': 0.0002, 'max': 0.002},
                                   {'path': 'geometry.chord_cp6', 'min': 0.8, 'max': 1.2}],
                     'objectives': [{'expression': 'blade_mass_kg', 'sense': 'minimize', 'weight': 1.0}],
                     'checks': [{'quantity': 'blade_flap1_hz', 'operator': '>=', 'value': target, 'label': 'first flap'}],
                     'method': 'cobyla', 'max_evaluations': 40, 'evaluate_downstream': True}},
                 {'id': 'layup', 'type': 'blade_layup', 'config': layup},
                 {'id': 'modes', 'type': 'blade_modes', 'config': {'flap_modes': 1, 'edge_modes': 1, 'torsion_modes': 0}}]
        edges = [_edge('rotor', 'spec', 'opt', 'spec'), _edge('opt', 'spec', 'layup', 'spec'), _edge('layup', 'blade', 'modes', 'blade'),
                 _edge('opt', 'spec', 'modes', 'spec')]
        result = engine.execute({'schema_version': 2, 'kind': 'blocks', 'name': 'mass', 'nodes': nodes, 'edges': edges})
        self.assertEqual(result['status'], 'succeeded', {k: v.get('error') for k, v in result['blocks'].items()})
        best = result['blocks']['opt']['outputs']
        thickness = best['values']['layup_components_2_plies_0_thickness_m']
        self.assertLess(thickness, 0.001)  # thinner than the 1 mm starting ply
        self.assertEqual(best['block_settings'], {'layup': {'components.2.plies.0.thickness_m': thickness}})
        # the blocks after the optimiser ran with the optimum and meet the target
        modes = result['blocks']['modes']['outputs']['values']
        self.assertGreaterEqual(modes['blade_flap1_hz'], target * 0.995)
        # (the record holds the beam-integrated mass of blade_modes, which differs from the layup's by the quadrature)
        mass = best['values']['blade_mass_kg']
        self.assertAlmostEqual(result['blocks']['modes']['outputs']['values']['blade_mass_kg'], mass, delta=1e-9 * mass)
        self.assertAlmostEqual(result['blocks']['layup']['outputs']['values']['blade_mass_kg'], mass, delta=1e-6 * mass)
        reference = fem.blade_layup({'config': layup}, {'spec': engine._rotor({'type': 'rotor_hawt', 'config': engine.BLOCKS['rotor_hawt']['defaults']}, {})['spec']})['values']['blade_mass_kg']
        self.assertLess(best['values']['blade_mass_kg'], reference)  # lighter than the 1 mm starting plies


if __name__ == '__main__':
    unittest.main()
