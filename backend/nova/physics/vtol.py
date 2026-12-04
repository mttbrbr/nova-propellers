"""Fixed-wing VTOL of the lift + cruise kind (quadplane): the multirotor lifts it in take-off, landing and hover; a wing
carries it in cruise, pushed by a separate propeller, with the lift rotors stopped.

Cruise: steady level flight, lift = weight, drag polar C_D = C_D0 + C_L²/(π e AR) (J. D. Anderson, Introduction to
Flight, chapter 6; D. P. Raymer, Aircraft Design: A Conceptual Approach, chapter 12). The stopped lift rotors, their
booms and the pusher add to C_D0 through a drag area. The pusher power is D V / (η_prop η_motor η_esc). The stall speed
follows from C_L,max. Transition is counted as a hover lasting the given time at the multirotor's hover power (a
conservative upper bound: the wing unloads the rotors as it accelerates).
"""
import math

from . import drone

G = drone.G


class VTOLError(ValueError):
    pass


def wing_record(config):
    def number(key, default=None, low=0.0, high=math.inf, open_low=True):
        value = config.get(key, default)
        if not isinstance(value, (int, float)) or not math.isfinite(value) or (value <= low if open_low else value < low) or value > high:
            raise VTOLError(f'{key} must be a number in {"(" if open_low else "["}{low:g}, {high:g}]')
        return float(value)
    wing = {'span_m': number('span_m', 2.0), 'area_m2': number('area_m2', 0.4), 'cd0': number('cd0', 0.03, high=0.5),
            'oswald': number('oswald', 0.8, high=1.0), 'cl_max': number('cl_max', 1.3, high=3.0),
            'stopped_rotor_drag_area_m2': number('stopped_rotor_drag_area_m2', 0.004, open_low=False),
            'wing_mass_kg': number('wing_mass_kg', 0.6, open_low=False), 'pusher_mass_kg': number('pusher_mass_kg', 0.15, open_low=False),
            'propeller_efficiency': number('propeller_efficiency', 0.7, high=1.0),
            'motor_efficiency': number('motor_efficiency', 0.85, high=1.0),
            'transition_s': number('transition_s', 15.0, open_low=False)}
    wing['aspect_ratio'] = wing['span_m'] ** 2 / wing['area_m2']
    return wing


def cruise_point(mass_kg, wing, V, rho, esc_efficiency, avionics_w):
    q = 0.5 * rho * V**2
    weight = mass_kg * G
    cl = weight / (q * wing['area_m2'])
    k = 1 / (math.pi * wing['oswald'] * wing['aspect_ratio'])
    cd = wing['cd0'] + wing['stopped_rotor_drag_area_m2'] / wing['area_m2'] + k * cl**2
    drag = q * wing['area_m2'] * cd
    shaft = drag * V / wing['propeller_efficiency']
    electrical = shaft / (wing['motor_efficiency'] * esc_efficiency) + avionics_w
    return {'speed_m_s': V, 'cl': cl, 'cd': cd, 'lift_to_drag': cl / cd, 'drag_n': drag, 'shaft_power_w': shaft,
            'electrical_power_w': electrical, 'stalled': cl > wing['cl_max']}


def performance(vehicle, spec, wing, speeds=None, hover_s=60.0, reserve_pct=20.0, multirotor_range_km=None):
    """Cruise sweep, best-endurance and best-range speeds, hover with the wing's mass, and the range of a mission that
    hovers `hover_s` in all (take-off, landing) plus two transitions and keeps `reserve_pct` of the charge."""
    mass = vehicle['mass_kg'] + wing['wing_mass_kg'] + wing['pusher_mass_kg']
    lifted = {**vehicle, 'mass_kg': mass}
    rotor = drone.Rotor(spec)
    rho = rotor.rho
    hover = drone._flight_point(lifted, rotor, 0.0)
    stall = math.sqrt(2 * mass * G / (rho * wing['area_m2'] * wing['cl_max']))
    speeds = list(speeds) if speeds else [round(stall * f, 2) for f in (1.1, 1.2, 1.3, 1.45, 1.6, 1.8, 2.0, 2.3, 2.6)]
    battery = vehicle['battery']
    rows = []
    for V in sorted(speeds):
        if V <= 0:
            raise VTOLError('Cruise speeds must be positive')
        p = cruise_point(mass, wing, V, rho, vehicle['esc_efficiency'], vehicle['avionics_power_w'])
        p['endurance_min'] = float(drone.endurance_minutes(battery, p['electrical_power_w']))
        p['range_km'] = V * p['endurance_min'] * 60 / 1000
        p['below_stall_margin'] = V < 1.2 * stall
        rows.append(p)
    flyable = [r for r in rows if not r['stalled'] and not r['below_stall_margin']]
    if not flyable:
        raise VTOLError('Every cruise speed is below 1.2 × the stall speed: raise the speeds or the wing area')
    best_e = max(flyable, key=lambda r: r['endurance_min'])
    best_r = max(flyable, key=lambda r: r['range_km'])
    usable_ah = battery['capacity_mah'] / 1000 * battery['usable_fraction']
    vertical_s = hover_s + 2 * wing['transition_s']
    vertical_ah = hover['battery_current_a'] * vertical_s / 3600
    cruise_current = drone.battery_state(battery, best_r['electrical_power_w'])['current_a']
    cruise_ah = usable_ah * (1 - reserve_pct / 100) - vertical_ah
    mission_km = max(cruise_ah, 0.0) / cruise_current * 3600 * best_r['speed_m_s'] / 1000
    multirotor_range = multirotor_range_km if multirotor_range_km is not None else \
        drone.performance(vehicle, spec, [0.0, 4.0, 8.0, 12.0, 16.0])['summary']['best_range_km']
    k = 1 / (math.pi * wing['oswald'] * wing['aspect_ratio'])
    cd0 = wing['cd0'] + wing['stopped_rotor_drag_area_m2'] / wing['area_m2']
    summary = {'mass_kg': mass, 'wing_loading_n_m2': mass * G / wing['area_m2'], 'aspect_ratio': wing['aspect_ratio'],
               'stall_speed_m_s': stall, 'max_lift_to_drag': 0.5 / math.sqrt(cd0 * k),
               'hover_power_w': hover['electrical_power_w'], 'hover_throttle': hover['throttle'],
               'best_endurance_speed_m_s': best_e['speed_m_s'], 'best_endurance_min': best_e['endurance_min'],
               'best_range_speed_m_s': best_r['speed_m_s'], 'best_range_km': best_r['range_km'],
               'cruise_power_w': best_r['electrical_power_w'], 'vertical_charge_ah': vertical_ah,
               'mission_range_km': mission_km, 'multirotor_best_range_km': multirotor_range}
    summary = {k: (float(v) if v is not None else None) for k, v in summary.items()}
    notes = [f'Mission: {hover_s:g} s of hover and two transitions of {wing["transition_s"]:g} s at the hover power, '
             f'cruise at {best_r["speed_m_s"]:.3g} m/s, {reserve_pct:g} % reserve']
    if cruise_ah <= 0:
        notes.append('The vertical phases use the whole usable charge: no cruise is left')
    if hover['throttle'] > 0.75:
        notes.append(f'Hover throttle {hover["throttle"]:.0%} with the wing and pusher on board: little control margin')
    if multirotor_range and mission_km < multirotor_range:
        notes.append('The wing does not pay for its mass and drag: the multirotor alone flies further')
    return {'summary': summary, 'cruise': rows, 'notes': notes}
