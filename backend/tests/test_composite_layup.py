"""Composite layup: classical lamination theory, components, equivalence with the thin-wall layup, CalculiX deck."""
import copy
import math
import unittest

import numpy as np

from nova.blocks import engine, fem
from nova.physics import blade_shell, rotors
from nova.physics.layup import LIBRARY, Laminate, Layup, LayupError, stiffness

UD = LIBRARY['glass_ud']


def _laminate(*plies):
    lam = Laminate()
    for material, angle, t in plies:
        Q, rho = stiffness(material, 'm')
        lam.add(Q, rho, t, angle, 'm')
    return lam.wall()


class LaminationTheory(unittest.TestCase):
    def test_unidirectional_along_and_across(self):
        self.assertAlmostEqual(_laminate((UD, 0.0, 1e-3))['E'], UD['E1_pa'], delta=1e-6 * UD['E1_pa'])
        self.assertAlmostEqual(_laminate((UD, 90.0, 1e-3))['E'], UD['E2_pa'], delta=1e-6 * UD['E2_pa'])
        self.assertAlmostEqual(_laminate((UD, 0.0, 1e-3))['G'], UD['G12_pa'], delta=1e-6 * UD['G12_pa'])

    def test_balanced_angle_ply_matches_closed_form(self):
        """[±θ]: E_x = 1 / a₁₁ t with A from the rotated reduced stiffnesses (checked against the textbook ±45 result)."""
        wall = _laminate((UD, 45.0, 1e-3), (UD, -45.0, 1e-3))
        E1, E2, G12, nu12 = UD['E1_pa'], UD['E2_pa'], UD['G12_pa'], UD['nu12']
        d = 1 - nu12 * nu12 * E2 / E1
        Q11, Q22, Q12, Q66 = E1 / d, E2 / d, nu12 * E2 / d, G12
        Qb11 = (Q11 + Q22 + 2 * Q12 + 4 * Q66) / 4
        Qb12 = (Q11 + Q22 + 2 * Q12 - 4 * Q66) / 4
        Qb66 = (Q11 + Q22 - 2 * Q12) / 4
        self.assertAlmostEqual(wall['E'], (Qb11**2 - Qb12**2) / Qb11, delta=1e-6 * wall['E'])
        self.assertAlmostEqual(wall['G'], Qb66, delta=1e-6 * Qb66)
        self.assertGreater(wall['G'], 2 * G12)  # ±45 plies carry shear

    def test_isotropic_material(self):
        wall = _laminate(({'E_pa': 7e10, 'G_pa': 2.6e10, 'density_kg_m3': 2700.0}, 30.0, 2e-3))
        self.assertAlmostEqual(wall['E'], 7e10, delta=1e-3 * 7e10)
        self.assertAlmostEqual(wall['G'], 2.6e10, delta=1e-6 * 2.6e10)
        self.assertAlmostEqual(wall['rho'], 2700.0)


def _run(config):
    return fem.blade_layup({'config': config}, {'spec': rotors.merged({'kind': 'hawt'})})


class Components(unittest.TestCase):
    def test_isotropic_composite_reproduces_the_thin_wall_layup(self):
        base = copy.deepcopy(engine.BLOCKS['blade_layup']['defaults'])
        thin = _run(base)
        shell, cap, webs = base['shell'], base['spar_cap'], base['webs']
        iso = lambda m: {'E_pa': m['E_pa'], 'G_pa': m['G_pa'], 'density_kg_m3': m['density_kg_m3']}  # noqa: E731
        composite = {**base, 'construction': 'composite',
                     'materials': {'s': iso(shell), 'c': iso(cap), 'w': iso(webs[0])},
                     'components': [{'name': 'shell', 'region': 'shell', 'plies': [{'material': 's', 'thickness_m': shell['thickness_m']}]},
                                    {'name': 'cap', 'region': 'spar_cap', 'centre': cap['centre'], 'width': cap['width'],
                                     'plies': [{'material': 'c', 'thickness_m': [[0.0, cap['thickness_m']], [1.0, cap['tip_thickness_m']]]}]}],
                     'shear_webs': [{'position': w['position'], 'plies': [{'material': 'w', 'thickness_m': w['thickness_m']}]} for w in webs]}
        layered = _run(composite)
        for a, b in zip(thin['table']['rows'], layered['table']['rows']):
            for key in ('mass_kg_m', 'EA_n', 'EI_flap_nm2', 'EI_edge_nm2', 'GJ_nm2', 'principal_angle_deg'):
                self.assertAlmostEqual(a[key], b[key], delta=1e-6 * max(abs(a[key]), 1.0), msg=f'{key} at {a["fraction"]}')

    def test_default_composite_mass_by_material(self):
        out = _run({**engine.BLOCKS['blade_layup']['defaults'], 'construction': 'composite'})
        values = out['values']
        parts = sum(v for k, v in values.items() if k.startswith('blade_mass_') and k != 'blade_mass_kg')
        self.assertAlmostEqual(parts, values['blade_mass_kg'], delta=1e-9 * values['blade_mass_kg'])
        self.assertGreater(values['blade_mass_glass_ud_kg'], values['blade_mass_foam_kg'])

    def test_surface_span_and_width_in_metres(self):
        base = {**engine.BLOCKS['blade_layup']['defaults'], 'construction': 'composite', 'shear_webs': []}
        skin = {'name': 'skin', 'region': 'shell', 'plies': [{'material': 'glass_triax', 'thickness_m': 0.003}]}
        cap = {'name': 'cap', 'region': 'spar_cap', 'centre': 0.3, 'width_m': 0.1, 'plies': [{'material': 'carbon_ud', 'thickness_m': 0.01}]}
        both = _run({**base, 'components': [skin, cap]})['table']['rows']
        upper = _run({**base, 'components': [skin, {**cap, 'surface': 'upper'}]})['table']['rows']
        self.assertGreater(upper[5]['elastic_centre_m'][1], both[5]['elastic_centre_m'][1])  # stiff upper cap pulls the centroid up
        short = _run({**base, 'components': [skin, {**cap, 'span_end': 0.5}]})['table']['rows']
        self.assertAlmostEqual(short[2]['mass_kg_m'], both[2]['mass_kg_m'])
        self.assertLess(short[8]['mass_kg_m'], both[8]['mass_kg_m'])
        # cap mass per length ≈ 2 surfaces × width × thickness × density whatever the chord (the width is chordwise, the wall
        # follows the curved surface, so the arc is a few per cent longer)
        for row in both[1:-1]:
            self.assertAlmostEqual(row['mass_carbon_ud_kg_m'], 2 * 0.1 * 0.01 * 1220.0, delta=0.08 * 2 * 0.1 * 0.01 * 1220.0)

    def test_errors(self):
        with self.assertRaisesRegex(LayupError, 'unknown material'):
            Layup({'components': [{'region': 'shell', 'plies': [{'material': 'unobtainium', 'thickness_m': 1e-3}]}]})
        with self.assertRaisesRegex(LayupError, 'No laminate'):
            Layup({'components': [{'region': 'spar_cap', 'centre': 0.3, 'width': 0.2,
                                   'plies': [{'material': 'glass_ud', 'thickness_m': 1e-3}]}]}).station(0.5, 1.0)[0](0.9, 'upper')


class Deck(unittest.TestCase):
    def test_composite_deck_has_one_section_per_laminate(self):
        config = copy.deepcopy({**engine.BLOCKS['blade_layup']['defaults'], 'construction': 'composite'})
        for web in config['shear_webs']:
            web.update(span_start=0.1, span_end=0.9)
        out = _run(config)
        text, mesh = blade_shell.deck(out['layup'], span_elements=10, perimeter_points=24, modes=4)
        self.assertEqual(text.count('*SHELL SECTION'), text.count('*MATERIAL'))
        self.assertGreater(text.count('*SHELL SECTION'), 5)
        # the webs run from 10 % to 90 % of the span: the first and last span elements have no web elements
        self.assertEqual(mesh['elements'], 10 * 24 + 2 * 8 * 4)


if __name__ == '__main__':
    unittest.main()
