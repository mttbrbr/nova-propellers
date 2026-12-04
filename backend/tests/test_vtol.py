"""Lift + cruise VTOL (quadplane): drag polar, stall speed, best speeds, mission range."""
import math

import pytest
from test_drone import BATTERY, FRAME, MOTOR, SPEC

from nova.blocks import drone as blocks
from nova.physics import drone, vtol


def test_drag_polar_optimum():
    """At the best-range speed of the parabolic polar the induced drag equals the zero-lift drag and L/D is
    ½ √(π e AR / C_D0) (Anderson, Introduction to Flight)."""
    wing = vtol.wing_record({'stopped_rotor_drag_area_m2': 0.0})
    k = 1 / (math.pi * wing['oswald'] * wing['aspect_ratio'])
    cl = math.sqrt(wing['cd0'] / k)
    V = math.sqrt(2 * 3.0 * drone.G / (1.225 * wing['area_m2'] * cl))
    p = vtol.cruise_point(3.0, wing, V, 1.225, 1.0, 0.0)
    assert p['lift_to_drag'] == pytest.approx(0.5 / math.sqrt(wing['cd0'] * k))
    assert vtol.cruise_point(3.0, wing, 1.05 * V, 1.225, 1.0, 0.0)['lift_to_drag'] < p['lift_to_drag']


def test_quadplane_outflies_the_multirotor():
    vehicle = drone.vehicle_record(FRAME, MOTOR, BATTERY)
    out = vtol.performance(vehicle, SPEC, vtol.wing_record({}))
    s = out['summary']
    assert s['stall_speed_m_s'] == pytest.approx(math.sqrt(2 * s['mass_kg'] * drone.G / (1.225 * 0.4 * 1.3)), rel=0.01)
    assert s['best_range_speed_m_s'] >= s['best_endurance_speed_m_s']
    assert s['mission_range_km'] > s['multirotor_best_range_km']
    assert s['hover_power_w'] > drone.performance(vehicle, SPEC, [0.0])['summary']['hover_power_w']
    with pytest.raises(vtol.VTOLError):
        vtol.wing_record({'oswald': 1.5})


def test_quadplane_block():
    vehicle = drone.vehicle_record(FRAME, MOTOR, BATTERY)
    out = blocks.quadplane({'config': {'hover_s': 30.0}}, {'vehicle': vehicle, 'spec': SPEC})
    assert out['values']['mission_range_km'] > 0 and out['table']['rows']


def test_quadplane_template_runs():
    from nova.blocks import engine, templates
    out = engine.execute(templates.template('drone_quadplane'))
    assert all(b['status'] == 'succeeded' for b in out['blocks'].values()), out['blocks']
    v = out['blocks']['quadplane']['outputs']['values']
    assert v['mission_range_km'] > v['multirotor_best_range_km']


def test_wing_in_the_drone_service():
    from nova.application import drone as service
    c = service.default()
    c['propeller']['source'] = 'parametric'
    assert service.performance(c)['vtol'] is None
    c['wing'] = {**c['wing'], 'enabled': True}
    out = service.performance(c)
    assert out['vtol']['summary']['mission_range_km'] > out['vtol']['summary']['multirotor_best_range_km'] > 0
