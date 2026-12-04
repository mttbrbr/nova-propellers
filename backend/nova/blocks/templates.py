"""Ready-made block workflows covering the main engineering cases."""
import copy


def _edge(source, source_port, target, target_port):
    return {'source': source, 'source_port': source_port, 'target': target, 'target_port': target_port}


def _node(id, type, config=None, x=0, y=0):
    return {'id': id, 'type': type, 'config': config or {}, 'position': {'x': x, 'y': y}}


_AOC_FRACTION = [i / 10 for i in range(11)]
_AOC_BLADE = [(8244850, 7643160, 49.75), (5729700, 10364760, 33.57), (2690000, 10999800, 21.68), (1923350, 12632760, 22.89),
              (1398800, 11158560, 18.99), (887700, 5896800, 16.80), (498995, 3832920, 15.59), (250170, 2336040, 12.37),
              (82314, 1174824, 11.24), (55818, 907200, 10.11), (29456, 641844, 8.98)]
_AOC_TOWER = [(151.1, 2.35e9), (141.7, 2.12e9), (135.6, 1.88e9), (132.2, 1.65e9), (130.7, 1.42e9), (130.3, 1.19e9),
              (130.3, 9.57e8), (129.8, 7.26e8), (128.2, 4.94e8), (124.6, 2.62e8), (118.4, 3.0e7)]

TEMPLATES = {
    'hawt_rated_design': {
        'name': 'HAWT rated design with limits',
        'description': 'Size a small wind turbine from requirements, check rating, tip speed and Betz, and draw Cp–λ.',
        'nodes': [
            _node('requirements', 'parameter_set', {'values': [
                {'name': 'radius', 'value': 5.0, 'unit': 'm', 'min': 1.0, 'max': 30.0},
                {'name': 'wind', 'value': 8.0, 'unit': 'm/s', 'min': 3.0, 'max': 25.0},
                {'name': 'tsr', 'value': 7.0, 'unit': '-', 'min': 3.0, 'max': 11.0}]}, 0, 0),
            _node('rotor', 'rotor_hawt', {'bindings': {'geometry.radius_m': 'radius', 'geometry.hub_radius_m': '0.1 * radius',
                                                     'geometry.design_tsr': 'tsr'}}, 280, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 7.0},
                                                   'bindings': {'operating.velocity_m_s': 'wind', 'operating.tip_speed_ratio': 'tsr'}}, 560, 0),
            _node('corrections', 'corrections_axial', {'tip_loss': 'prandtl', 'hub_loss': 'prandtl', 'high_induction': 'buhl'}, 840, 0),
            _node('solver', 'solver', {'method': 'auto'}, 1120, -80),
            _node('curve', 'performance_curve', {'variable': 'auto', 'points': 21}, 1120, 120),
            _node('derived', 'expression', {'assignments': [{'name': 'power_kw', 'expression': 'power_w / 1000', 'unit': 'kW'}]}, 1400, -80),
            _node('checks', 'design_checks', {'checks': [{'preset': 'betz_limit'}, {'preset': 'rated_power', 'value': 10000},
                                                          {'preset': 'tip_speed', 'value': 80}], 'on_violation': 'report'}, 1680, -80),
            _node('report', 'report', {'title': 'HAWT design point'}, 1960, 0),
        ],
        'edges': [
            _edge('requirements', 'values', 'rotor', 'parameters'), _edge('rotor', 'spec', 'operating', 'spec'),
            _edge('requirements', 'values', 'operating', 'parameters'), _edge('operating', 'spec', 'corrections', 'spec'),
            _edge('corrections', 'spec', 'solver', 'spec'), _edge('corrections', 'spec', 'curve', 'spec'),
            _edge('solver', 'values', 'derived', 'values'), _edge('derived', 'values', 'checks', 'values'),
            _edge('checks', 'values', 'report', 'a'), _edge('curve', 'table', 'report', 'b'),
            _edge('checks', 'report', 'report', 'c'),
        ],
    },
    'vawt_dmst_study': {
        'name': 'VAWT DMST with corrections',
        'description': 'H-rotor analysed with double-multiple streamtube, dynamic stall and flow curvature; ripple and power limits.',
        'nodes': [
            _node('rotor', 'rotor_vawt', {}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 3.0}}, 280, 0),
            _node('corrections', 'corrections_vertical', {'finite_aspect_ratio': True, 'flow_curvature': True,
                                                          'dynamic_stall': 'gormont_berg', 'high_induction': 'glauert',
                                                          'strut_drag': True, 'shaft_wake': True}, 560, 0),
            _node('solver', 'solver', {'method': 'double_multiple_streamtube', 'azimuth_tubes': 36}, 840, -80),
            _node('curve', 'performance_curve', {'variable': 'tip_speed_ratio', 'start': 1.0, 'stop': 6.0, 'points': 11}, 840, 120),
            _node('checks', 'design_checks', {'checks': [{'preset': 'betz_limit'}, {'preset': 'torque_ripple', 'value': 2.0},
                                                          {'preset': 'minimum_power', 'value': 100}], 'on_violation': 'report'}, 1120, -80),
            _node('report', 'report', {'title': 'VAWT operating point'}, 1400, 0),
        ],
        'edges': [
            _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'corrections', 'spec'),
            _edge('corrections', 'spec', 'solver', 'spec'), _edge('corrections', 'spec', 'curve', 'spec'),
            _edge('solver', 'values', 'checks', 'values'), _edge('checks', 'values', 'report', 'a'),
            _edge('curve', 'table', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
        ],
    },
    'marine_cavitation': {
        'name': 'Marine propeller cavitation check',
        'description': 'B-series propeller behind a hull: open-water point, Keller, Burrill τc and local σ, stopping on violation.',
        'nodes': [
            _node('rotor', 'rotor_marine', {}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
            _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
            _node('solver', 'solver', {}, 840, -80),
            _node('curve', 'performance_curve', {'variable': 'advance_ratio', 'start': 0.1, 'stop': 1.1, 'points': 11}, 840, 120),
            _node('cavitation', 'design_checks', {'checks': [{'preset': 'keller'}, {'preset': 'burrill', 'value': 0.3},
                                                              {'preset': 'local_cavitation', 'value': 0.4, 'severity': 'soft'}],
                                                  'on_violation': 'stop'}, 1120, -80),
            _node('efficiency', 'design_checks', {'checks': [{'preset': 'min_open_water_efficiency', 'value': 0.55}]}, 1400, -80),
            _node('report', 'report', {'title': 'Propeller acceptance'}, 1680, 0),
        ],
        'edges': [
            _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'),
            _edge('hull', 'spec', 'solver', 'spec'), _edge('hull', 'spec', 'curve', 'spec'),
            _edge('solver', 'values', 'cavitation', 'values'), _edge('cavitation', 'values', 'efficiency', 'values'),
            _edge('efficiency', 'values', 'report', 'a'), _edge('curve', 'table', 'report', 'b'),
            _edge('cavitation', 'report', 'report', 'c'), _edge('efficiency', 'report', 'report', 'd'),
        ],
    },
    'hawt_constrained_optimization': {
        'name': 'HAWT constrained optimisation',
        'description': 'Maximise Cp over design tip-speed ratio and pitch with a thrust limit (COBYLA).',
        'nodes': [
            _node('rotor', 'rotor_hawt', {}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 7.0}}, 280, 0),
            _node('optimizer', 'optimizer', {'variables': [{'path': 'geometry.design_tsr', 'min': 4.0, 'max': 10.0},
                                                           {'path': 'operating.tip_speed_ratio', 'min': 4.0, 'max': 10.0},
                                                           {'path': 'geometry.pitch_deg', 'min': -3.0, 'max': 5.0}],
                                             'objective': 'CP', 'sense': 'maximize', 'method': 'cobyla', 'max_evaluations': 60,
                                             'checks': [{'quantity': 'thrust_n', 'operator': '<=', 'value': 2500, 'label': 'Tower thrust', 'unit': 'N'}]}, 560, 0),
            _node('checks', 'constraint', {'checks': [{'quantity': 'thrust_n', 'operator': '<=', 'value': 2500, 'label': 'Tower thrust', 'unit': 'N'},
                                                       {'quantity': 'CP', 'operator': '>=', 'value': 0.38, 'severity': 'soft', 'label': 'Target Cp'}]}, 840, 0),
            _node('report', 'report', {'title': 'Optimum rotor'}, 1120, 0),
        ],
        'edges': [
            _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'optimizer', 'spec'),
            _edge('optimizer', 'values', 'checks', 'values'), _edge('checks', 'values', 'report', 'a'),
            _edge('optimizer', 'history', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
        ],
    },
    'propeller_sweep': {
        'name': 'Propeller diameter sweep',
        'description': 'Sweep diameter at fixed rpm, keep designs meeting thrust and tip Mach, select the most efficient.',
        'nodes': [
            _node('rotor', 'rotor_propeller', {}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'rpm': 6000.0, 'velocity_m_s': 10.0}}, 280, 0),
            _node('sweep', 'sweep', {'path': 'geometry.diameter_m', 'start': 0.2, 'stop': 0.35, 'count': 7,
                                     'checks': [{'preset': 'min_thrust', 'value': 5.0}, {'preset': 'tip_mach', 'value': 0.6}]}, 560, 0),
            _node('feasible', 'filter', {'checks': [{'preset': 'min_thrust', 'value': 5.0}, {'preset': 'tip_mach', 'value': 0.6}]}, 840, 0),
            _node('best', 'select', {'objective': 'efficiency', 'sense': 'maximize'}, 1120, 0),
            _node('report', 'report', {'title': 'Selected propeller'}, 1400, 0),
        ],
        'edges': [
            _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'sweep', 'spec'),
            _edge('sweep', 'table', 'feasible', 'table'), _edge('feasible', 'table', 'best', 'table'),
            _edge('best', 'values', 'report', 'a'), _edge('feasible', 'table', 'report', 'b'),
        ],
    },
    'openfast_limits': {
        'name': 'OpenFAST run with limits',
        'description': 'Run a self-contained OpenFAST case, reduce channels to statistics and check them against limits.',
        'nodes': [
            _node('case', 'openfast_case', {'case_directory': '', 'input_file': 'AOC_WSt/AOC_WSt.fst', 'output_file': 'AOC_WSt/AOC_WSt.outb', 'timeout_seconds': 600.0}, 0, 0),
            _node('run', 'openfast_run', {'integration_id': '', 'start_time_s': 1.0, 'statistics': [
                {'channel': 'GenPwr', 'stat': 'mean', 'name': 'gen_power_kw', 'unit': 'kW'},
                {'channel': 'RotSpeed', 'stat': 'max', 'name': 'rotor_speed_rpm_max', 'unit': 'rpm'},
                {'channel': 'RootMFlp3', 'stat': 'max', 'name': 'root_flap_moment_knm_max', 'unit': 'kN·m'}]}, 280, 0),
            _node('limits', 'constraint', {'checks': [
                {'quantity': 'rotor_speed_rpm_max', 'operator': '<=', 'value': 80, 'severity': 'hard', 'label': 'Rotor speed', 'unit': 'rpm'},
                {'quantity': 'gen_power_kw', 'operator': '>=', 'value': 0, 'severity': 'soft', 'label': 'Positive mean power', 'unit': 'kW'}],
                'on_violation': 'report'}, 560, 0),
            _node('report', 'report', {'title': 'OpenFAST run'}, 840, 0),
        ],
        'edges': [_edge('case', 'case', 'run', 'case'), _edge('run', 'values', 'limits', 'values'),
                  _edge('run', 'table', 'report', 'b'), _edge('limits', 'report', 'report', 'c')],
    },
    'openfast_rigid_vs_bemt': {
        'name': 'OpenFAST rigid rotor vs Nova BEMT',
        'description': 'Write a rigid-rotor OpenFAST case from a wind-turbine rotor, run it and compare power, thrust and torque with Nova\'s BEMT.',
        'nodes': [
            _node('rotor', 'rotor_hawt', {}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 7.0}}, 280, 0),
            _node('case', 'openfast_rotor_case', {'duration_s': 10.0, 'dt_s': 0.02, 'timeout_seconds': 600.0}, 560, 0),
            _node('run', 'openfast_run', {'integration_id': '', 'start_time_s': 5.0, 'statistics': [
                {'channel': 'RtAeroPwr', 'stat': 'mean', 'name': 'openfast_power_w', 'unit': 'W'},
                {'channel': 'RtAeroFxh', 'stat': 'mean', 'name': 'openfast_thrust_n', 'unit': 'N'},
                {'channel': 'RtAeroMxh', 'stat': 'mean', 'name': 'openfast_torque_nm', 'unit': 'N·m'}]}, 840, 0),
            _node('both', 'merge', {}, 1120, 0),
            _node('difference', 'expression', {'assignments': [
                {'name': 'power_difference_pct', 'expression': '100 * (openfast_power_w - nova_power_w) / nova_power_w', 'unit': '%'},
                {'name': 'thrust_difference_pct', 'expression': '100 * (openfast_thrust_n - nova_thrust_n) / nova_thrust_n', 'unit': '%'},
                {'name': 'torque_difference_pct', 'expression': '100 * (openfast_torque_nm - nova_torque_nm) / nova_torque_nm', 'unit': '%'}]}, 1400, 0),
            _node('report', 'report', {'title': 'OpenFAST vs Nova BEMT'}, 1680, 0),
        ],
        'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'case', 'spec'),
                  _edge('case', 'case', 'run', 'case'), _edge('case', 'reference', 'both', 'a'), _edge('run', 'values', 'both', 'b'),
                  _edge('both', 'values', 'difference', 'values'), _edge('run', 'table', 'report', 'b'),
                  _edge('difference', 'values', 'report', 'a')],
    },
    'openfast_flexible_example': {
        'name': 'OpenFAST flexible rotor (AOC 15/50 example structure)',
        'description': 'Flexible ElastoDyn model: hub, nacelle, tower and blade structure feed the case block. The structural numbers are the NREL '
                       'AOC 15/50 test data (r-test, Apache-2.0) on a 7.49 m rotor: an example to replace with your own data, not a validated design.',
        'nodes': [
            _node('rotor', 'rotor_hawt', {'geometry': {'blades': 3, 'radius_m': 7.49, 'hub_radius_m': 0.28, 'design_tsr': 5.0, 'stations': 24}}, 0, 0),
            _node('operating', 'operating_point', {'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 10.0, 'rpm': 60.0}}, 280, 0),
            _node('hub', 'hub', {'mass_kg': 247.3, 'inertia_kg_m2': 9.0, 'cm_downwind_m': 0.0, 'precone_deg': 6.0}, 280, 220),
            _node('nacelle', 'nacelle', {'mass_kg': 1747.0, 'yaw_inertia_kg_m2': 976.3, 'overhang_m': 1.341, 'shaft_tilt_deg': 0.0,
                                         'tower_top_to_shaft_m': 0.6, 'cm_downwind_m': 0.0, 'cm_lateral_m': 0.0, 'cm_up_m': 0.6}, 280, 440),
            _node('tower', 'tower', {'shape': 'table', 'height_m': 24.4, 'base_height_m': 0.0, 'damping_pct': 3.0, 'stations': [
                {'height_fraction': x, 'mass_per_length_kg_m': m, 'fore_aft_stiffness_nm2': k, 'side_side_stiffness_nm2': k}
                for x, (m, k) in zip(_AOC_FRACTION, _AOC_TOWER)]}, 280, 660),
            _node('blade', 'blade_structure', {'tip_mass_kg': 5.9, 'flap_damping_pct': 4.0, 'edge_damping_pct': 4.0, 'stations': [
                {'span_fraction': x, 'mass_per_length_kg_m': m, 'flap_stiffness_nm2': fl, 'edge_stiffness_nm2': ed}
                for x, (fl, ed, m) in zip(_AOC_FRACTION, _AOC_BLADE)]}, 280, 880),
            _node('case', 'openfast_rotor_case', {'duration_s': 30.0, 'dt_s': 0.01, 'timeout_seconds': 900.0}, 560, 0),
            _node('run', 'openfast_run', {'integration_id': '', 'start_time_s': 20.0, 'statistics': [
                {'channel': 'RtAeroPwr', 'stat': 'mean', 'name': 'power_w', 'unit': 'W'},
                {'channel': 'RtAeroFxh', 'stat': 'mean', 'name': 'thrust_n', 'unit': 'N'},
                {'channel': 'TipDxb1', 'stat': 'max', 'name': 'tip_flap_m_max', 'unit': 'm'},
                {'channel': 'RootMFlp1', 'stat': 'max', 'name': 'root_flap_knm_max', 'unit': 'kN·m'},
                {'channel': 'TwrBsMyt', 'stat': 'max', 'name': 'tower_base_knm_max', 'unit': 'kN·m'}]}, 840, 0),
            _node('limits', 'constraint', {'checks': [
                {'quantity': 'tip_flap_m_max', 'operator': '<=', 'value': 0.75, 'severity': 'soft', 'label': 'Tip flap deflection (10 % of radius)', 'unit': 'm'}],
                'on_violation': 'report'}, 1120, 0),
            _node('report', 'report', {'title': 'Flexible OpenFAST run'}, 1400, 0),
        ],
        'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'case', 'spec'),
                  _edge('hub', 'hub', 'case', 'hub'), _edge('nacelle', 'nacelle', 'case', 'nacelle'),
                  _edge('tower', 'tower', 'case', 'tower'), _edge('blade', 'blade', 'case', 'blade'),
                  _edge('case', 'case', 'run', 'case'), _edge('run', 'values', 'limits', 'values'),
                  _edge('run', 'table', 'report', 'b'), _edge('limits', 'report', 'report', 'c')],
    },
}

_FLEX = {n['id']: n for n in TEMPLATES['openfast_flexible_example']['nodes']}
TEMPLATES['structural_campbell'] = {
    'name': 'Structural modes and Campbell diagram (AOC 15/50 example structure)',
    'description': 'Clamped and rotating blade modes, tower modes and the Campbell diagram with 1P/3P/6P margins, no aerodynamics. '
                   'Same example structure as the flexible OpenFAST template: replace it with your own data.',
    'nodes': [
        *(copy.deepcopy(_FLEX[k]) for k in ('rotor', 'operating', 'hub', 'nacelle', 'tower', 'blade')),
        _node('blade_clamped', 'blade_modes', {'flap_modes': 3, 'edge_modes': 2}, 560, 0),
        _node('blade_rotating', 'rotating_blade_modes', {'flap_modes': 3, 'edge_modes': 2}, 560, 220),
        _node('tower_modes', 'tower_modes', {'modes': 2}, 560, 440),
        _node('campbell', 'campbell', {'rpm_max': 80.0, 'points': 41}, 560, 660),
        _node('margins', 'constraint', {'checks': [
            {'quantity': 'min_excitation_margin_pct', 'operator': '>=', 'value': 10.0, 'severity': 'soft',
             'label': 'Distance of every mode from 1P/3P/6P at the operating speed', 'unit': '%'}],
            'on_violation': 'report'}, 840, 660),
        _node('report', 'report', {'title': 'Structural modes'}, 1120, 660),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'),
              _edge('blade', 'blade', 'blade_clamped', 'blade'), _edge('operating', 'spec', 'blade_clamped', 'spec'),
              _edge('blade', 'blade', 'blade_rotating', 'blade'), _edge('operating', 'spec', 'blade_rotating', 'spec'),
              _edge('tower', 'tower', 'tower_modes', 'tower'), _edge('nacelle', 'nacelle', 'tower_modes', 'nacelle'),
              _edge('hub', 'hub', 'tower_modes', 'hub'), _edge('blade', 'blade', 'tower_modes', 'blade'),
              _edge('operating', 'spec', 'tower_modes', 'spec'),
              _edge('blade', 'blade', 'campbell', 'blade'), _edge('operating', 'spec', 'campbell', 'spec'),
              _edge('tower', 'tower', 'campbell', 'tower'), _edge('nacelle', 'nacelle', 'campbell', 'nacelle'),
              _edge('hub', 'hub', 'campbell', 'hub'),
              _edge('campbell', 'values', 'margins', 'values'), _edge('campbell', 'table', 'report', 'b'),
              _edge('margins', 'report', 'report', 'c')],
}


_ROTOR = lambda: _node('rotor', 'rotor_hawt', {}, 0, 0)  # noqa: E731
_OPERATING = lambda x=280: _node('operating', 'operating_point', {'fluid': {'preset': 'air'},  # noqa: E731
                                                                  'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 7.0}}, x, 0)
_SITE = {'hub_height_m': 25.0, 'bos_per_kw': 600.0, 'opex_per_kw_yr': 45.0}

TEMPLATES['rotor_economics_chain'] = {
    'name': 'Performance map, layup, flexible Cp–λ, strategy, energy and cost',
    'description': 'Optimum λ and pitch on a refined grid with a response surface; blade layup sections; Cp–λ with blade flexibility and '
                   'wind shear; variable-speed strategy; annual energy; NREL cost model and LCOE (example site costs: replace them).',
    'nodes': [
        _ROTOR(), _OPERATING(),
        _node('map', 'performance_map', {'variables': [{'path': 'operating.tip_speed_ratio', 'min': 4.0, 'max': 10.0},
                                                       {'path': 'geometry.pitch_deg', 'min': -2.0, 'max': 4.0}],
                                         'points': 4, 'levels': 2, 'max_evaluations': 40}, 560, -220),
        _node('layup', 'blade_layup', {}, 560, 0),
        _node('modes', 'blade_modes', {'flap_modes': 2, 'edge_modes': 1, 'torsion_modes': 1}, 840, -120),
        _node('curve', 'cp_flexible', {'start': 3.0, 'stop': 11.0, 'points': 9, 'shear_exponent': 0.14, 'hub_height_m': 25.0,
                                       'azimuth_steps': 12}, 840, 80),
        _node('strategy', 'operating_strategy', {'rated_power_w': 20000.0, 'rpm_max': 150.0, 'points': 23}, 1120, 80),
        _node('energy', 'annual_energy', {'mean_wind_m_s': 6.5}, 1400, 80),
        _node('cost', 'cost_model', dict(_SITE), 1680, 80),
        _node('report', 'report', {'title': 'Rotor economics'}, 1960, 80),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'map', 'spec'), _edge('operating', 'spec', 'layup', 'spec'),
              _edge('layup', 'blade', 'modes', 'blade'), _edge('operating', 'spec', 'modes', 'spec'),
              _edge('operating', 'spec', 'curve', 'spec'), _edge('layup', 'blade', 'curve', 'blade'),
              _edge('operating', 'spec', 'strategy', 'spec'), _edge('curve', 'table', 'strategy', 'table'),
              _edge('strategy', 'table', 'energy', 'table'), _edge('operating', 'spec', 'cost', 'spec'),
              _edge('energy', 'values', 'cost', 'values'), _edge('cost', 'values', 'report', 'a'), _edge('cost', 'table', 'report', 'b')],
}

TEMPLATES['lcoe_optimization'] = {
    'name': 'LCOE optimisation over the whole chain',
    'description': 'The design optimiser varies the rotor radius; every candidate re-runs Cp–λ, the operating strategy, annual energy and '
                   'the cost model, and the LCOE is minimised under a tip-speed limit.',
    'nodes': [
        _ROTOR(), _OPERATING(),
        _node('optimizer', 'design_optimizer', {'variables': [{'path': 'geometry.radius_m', 'min': 3.0, 'max': 7.0, 'initial': 4.0}],
                                                'objectives': [{'expression': 'lcoe_usd_kwh', 'sense': 'minimize'}], 'method': 'cobyla',
                                                'max_evaluations': 12}, 560, 0),
        _node('curve', 'performance_curve', {'points': 9, 'start': 3.0, 'stop': 11.0}, 840, -100),
        _node('strategy', 'operating_strategy', {'rated_power_w': 20000.0, 'rpm_max': 200.0, 'points': 23}, 1120, 0),
        _node('energy', 'annual_energy', {'mean_wind_m_s': 6.5}, 1400, 0),
        _node('cost', 'cost_model', dict(_SITE), 1680, 0),
        _node('limits', 'constraint', {'checks': [{'quantity': 'lcoe_usd_kwh', 'operator': '<=', 'value': 1.0, 'severity': 'soft',
                                                   'label': 'LCOE target', 'unit': 'USD/kWh'}], 'on_violation': 'report'}, 1960, 0),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'optimizer', 'spec'),
              _edge('optimizer', 'spec', 'curve', 'spec'), _edge('optimizer', 'spec', 'strategy', 'spec'),
              _edge('curve', 'table', 'strategy', 'table'), _edge('strategy', 'table', 'energy', 'table'),
              _edge('optimizer', 'spec', 'cost', 'spec'), _edge('energy', 'values', 'cost', 'values'), _edge('cost', 'values', 'limits', 'values')],
}

TEMPLATES['wind_farm_aep'] = {
    'name': 'Wind farm: wake losses, energy and cost',
    'description': 'The rotor\'s power and thrust curves along its operating strategy, a 2 × 3 grid at 7 × 5 diameters, a 12-sector Weibull '
                   'climate and the native NOJ wake model (or PyWake); farm energy feeds the cost model.',
    'nodes': [
        _ROTOR(), _OPERATING(),
        _node('curve', 'performance_curve', {'points': 11, 'start': 3.0, 'stop': 11.0}, 560, -120),
        _node('strategy', 'operating_strategy', {'rated_power_w': 20000.0, 'rpm_max': 160.0, 'cut_in_m_s': 3.0, 'cut_out_m_s': 25.0, 'points': 12}, 840, 0),
        _node('turbine', 'farm_turbine', {'hub_height_m': 25.0}, 1120, 0),
        _node('layout', 'farm_layout', {'rows': 2, 'columns': 3}, 1400, -120),
        _node('climate', 'wind_climate', {'sectors': 12, 'mean_wind_m_s': 7.0, 'speed_step_m_s': 2.0}, 1120, 220),
        _node('farm', 'wind_farm', {}, 1680, 0),
        _node('cost', 'cost_model', {'hub_height_m': 25.0, 'rating_kw': 20.0, 'bos_per_kw': 600.0, 'opex_per_kw_yr': 45.0}, 1960, 0),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'curve', 'spec'), _edge('operating', 'spec', 'strategy', 'spec'),
              _edge('curve', 'table', 'strategy', 'table'), _edge('operating', 'spec', 'turbine', 'spec'), _edge('strategy', 'table', 'turbine', 'table'),
              _edge('turbine', 'turbine', 'layout', 'turbine'), _edge('turbine', 'turbine', 'farm', 'turbine'), _edge('layout', 'layout', 'farm', 'layout'),
              _edge('climate', 'climate', 'farm', 'climate'), _edge('operating', 'spec', 'cost', 'spec')],
}

TEMPLATES['turbine_control'] = {
    'name': 'Variable-speed, pitch-regulated turbine control',
    'description': 'Wind ramp through rated, kω² torque law up to rated torque, PI pitch controller on rotor speed, rotor–drivetrain plant with '
                   'BEMT Cp(λ, β); time series and statistics of every signal.',
    'nodes': [
        _ROTOR(), _OPERATING(),
        _node('wind', 'control_source', {'output': 'wind_speed', 'kind': 'ramp', 'value': 7.0, 'amplitude': 7.0, 'time': 5.0, 'end_time': 45.0}, 560, -120),
        _node('law', 'torque_law', {'rated_torque_nm': 1800.0}, 840, -120),
        _node('pitch', 'pid_controller', {'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 12.0, 'kp': 4.0, 'ki': 1.5, 'min': 0.0,
                                          'max': 30.0, 'reverse': True}, 1120, -120),
        _node('plant', 'rotor_dynamics', {'inertia_kg_m2': 300.0, 'tsr_grid': [1.0, 3.0, 5.0, 7.0, 9.0, 11.0, 13.0],
                                          'pitch_grid': [0.0, 4.0, 8.0, 14.0, 20.0, 30.0]}, 1400, -120),
        _node('simulation', 'control_simulation', {'duration_s': 60.0, 'dt_s': 0.02, 'initial': {'pitch': 0.0}, 'statistics_from_s': 50.0}, 1680, -120),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('wind', 'dynamics', 'law', 'dynamics'), _edge('operating', 'spec', 'law', 'spec'),
              _edge('law', 'dynamics', 'pitch', 'dynamics'), _edge('pitch', 'dynamics', 'plant', 'dynamics'), _edge('operating', 'spec', 'plant', 'spec'),
              _edge('plant', 'dynamics', 'simulation', 'dynamics')],
}

TEMPLATES['coupled_campbell'] = copy.deepcopy(TEMPLATES['structural_campbell'])
TEMPLATES['coupled_campbell'].update(
    name='Rotor–tower coupled Campbell diagram (AOC 15/50 example structure)',
    description='The structural Campbell template with rotor–tower coupling in multi-blade coordinates: collective, backward- and '
                'forward-whirl blade modes and tower modes in the fixed frame.')
for _n in TEMPLATES['coupled_campbell']['nodes']:
    if _n['id'] == 'campbell':
        _n['config'] = {**_n['config'], 'coupling': 'mbc', 'points': 21}


TEMPLATES['aeroelastic_turbine'] = {
    'name': 'Aeroelastic turbine in closed loop (AOC 15/50 example structure)',
    'description': 'Time-domain aeroelastic simulation: rotor–tower modes, rotor speed, BEMT with dynamic inflow; wind ramp through '
                   'rated, kω² torque law and PI pitch control. Rotor speed, power, thrust, tower-top motion, tip deflection and root '
                   'moment as time series.',
    'nodes': [
        *(copy.deepcopy(_FLEX[k]) for k in ('rotor', 'operating', 'hub', 'nacelle', 'tower', 'blade')),
        _node('wind', 'control_source', {'output': 'wind_speed', 'kind': 'ramp', 'value': 8.0, 'amplitude': 6.0, 'time': 3.0,
                                         'end_time': 20.0}, 560, -200),
        _node('law', 'torque_law', {'rated_torque_nm': 7000.0}, 840, -200),
        _node('pitch', 'pid_controller', {'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 6.8, 'kp': 8.0, 'ki': 3.0,
                                          'min': 0.0, 'max': 30.0, 'reverse': True}, 1120, -200),
        _node('plant', 'turbine_dynamics', {'initial_rpm': 55.0}, 1400, -200),
        _node('simulation', 'control_simulation', {'duration_s': 30.0, 'dt_s': 0.04, 'initial': {'pitch': 0.0, 'gen_torque': 0.0},
                                                   'record': ['wind_speed', 'rotor_speed', 'pitch', 'power', 'thrust', 'tower_top_fa',
                                                              'tip_flap', 'root_flap_moment'], 'statistics_from_s': 22.0}, 1680, -200),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'law', 'spec'), _edge('operating', 'spec', 'plant', 'spec'),
              _edge('blade', 'blade', 'plant', 'blade'), _edge('tower', 'tower', 'plant', 'tower'), _edge('nacelle', 'nacelle', 'plant', 'nacelle'),
              _edge('hub', 'hub', 'plant', 'hub'), _edge('wind', 'dynamics', 'law', 'dynamics'), _edge('law', 'dynamics', 'pitch', 'dynamics'),
              _edge('pitch', 'dynamics', 'plant', 'dynamics'), _edge('plant', 'dynamics', 'simulation', 'dynamics')],
}


TEMPLATES['openfast_closed_loop'] = copy.deepcopy(TEMPLATES['aeroelastic_turbine'])
TEMPLATES['openfast_closed_loop'].update(
    name='Closed loop: Nova aeroelastic vs OpenFAST with the same controller',
    description='The aeroelastic template, plus an OpenFAST case written from the same rotor, structure, wind and controller (Nova '
                'DISCON library through ServoDyn), run with the executable configured in Settings → Integrations.')
TEMPLATES['openfast_closed_loop']['nodes'] += [
    _node('case', 'openfast_rotor_case', {'duration_s': 30.0, 'dt_s': 0.005, 'timeout_seconds': 1800.0}, 1680, 80),
    _node('run', 'openfast_run', {'integration_id': '', 'start_time_s': 22.0, 'statistics': [
        {'channel': 'RotSpeed', 'stat': 'mean', 'name': 'of_rotor_rpm', 'unit': 'rpm'},
        {'channel': 'BldPitch1', 'stat': 'mean', 'name': 'of_pitch_deg', 'unit': 'deg'},
        {'channel': 'GenPwr', 'stat': 'mean', 'name': 'of_power_kw', 'unit': 'kW'},
        {'channel': 'YawBrTDxp', 'stat': 'max', 'name': 'of_tower_top_fa_max_m', 'unit': 'm'}]}, 1960, 80),
    _node('report', 'report', {'title': 'Nova vs OpenFAST'}, 2240, -60),
]
TEMPLATES['openfast_closed_loop']['edges'] += [
    _edge('operating', 'spec', 'case', 'spec'), _edge('hub', 'hub', 'case', 'hub'), _edge('nacelle', 'nacelle', 'case', 'nacelle'),
    _edge('tower', 'tower', 'case', 'tower'), _edge('blade', 'blade', 'case', 'blade'), _edge('plant', 'dynamics', 'case', 'dynamics'),
    _edge('case', 'case', 'run', 'case'), _edge('simulation', 'values', 'report', 'a'), _edge('run', 'table', 'report', 'b'),
]


_AOC_PARTS = ('rotor', 'operating', 'hub', 'nacelle', 'tower', 'blade')
_AOC_EDGES = lambda target: [_edge(k, k, target, k) for k in ('blade', 'tower', 'nacelle', 'hub')]  # noqa: E731

TEMPLATES['blade_design_loop'] = {
    'name': 'Blade design loop: composite layup, strength and modes, minimum mass',
    'description': 'Composite layup (spar caps, LE/TE reinforcements, sandwich panels, webs), static strength (strain, Tsai–Wu first-ply '
                   'failure, panel buckling, tip deflection) and blade modes; the optimiser thins the spar cap and the trailing-edge core '
                   'for minimum mass under the reserve-factor and frequency limits.',
    'nodes': [
        _ROTOR(), _OPERATING(),
        _node('optimizer', 'design_optimizer', {
            'variables': [{'path': 'block:layup:components.2.plies.0.thickness_m', 'min': 0.0003, 'max': 0.0015, 'initial': 0.001},
                          {'path': 'block:layup:components.7.plies.0.thickness_m', 'min': 0.005, 'max': 0.025, 'initial': 0.015}],
            'objectives': [{'expression': 'blade_mass_kg', 'sense': 'minimize'}],
            'checks': [{'quantity': 'reserve_factor', 'operator': '>=', 'value': 1.5, 'severity': 'hard', 'label': 'Strength reserve'},
                       {'quantity': 'blade_flap1_hz', 'operator': '>=', 'value': 8.0, 'severity': 'hard', 'label': 'First flap frequency', 'unit': 'Hz'}],
            'method': 'cobyla', 'max_evaluations': 30, 'evaluate_downstream': True}, 560, 0),
        _node('layup', 'blade_layup', {'construction': 'composite', 'stations': 9}, 840, 0),
        _node('strength', 'blade_strength', {}, 1120, -120),
        _node('modes', 'blade_modes', {'flap_modes': 2, 'edge_modes': 1, 'torsion_modes': 0}, 1120, 120),
        _node('report', 'report', {'title': 'Blade design'}, 1400, 0),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'optimizer', 'spec'),
              _edge('optimizer', 'spec', 'layup', 'spec'), _edge('optimizer', 'spec', 'strength', 'spec'),
              _edge('layup', 'blade', 'strength', 'blade'), _edge('layup', 'layup', 'strength', 'layup'),
              _edge('optimizer', 'spec', 'modes', 'spec'), _edge('layup', 'blade', 'modes', 'blade'),
              _edge('strength', 'values', 'report', 'a'), _edge('strength', 'table', 'report', 'b')],
}

TEMPLATES['lqr_aeroelastic'] = {
    'name': 'LQR pitch control on the aeroelastic turbine (AOC 15/50 example structure)',
    'description': 'Linear models above rated with the tower mode, LQR tuned with one knob, previewed on an IEC gust against the PI '
                   'pitch loop it replaces, then a closed-loop aeroelastic simulation through rated.',
    'nodes': [
        *(copy.deepcopy(_FLEX[k]) for k in _AOC_PARTS),
        _node('wind', 'control_source', {'output': 'wind_speed', 'kind': 'ramp', 'value': 11.0, 'amplitude': 6.0, 'time': 5.0,
                                         'end_time': 25.0}, 560, -200),
        _node('law', 'torque_law', {'rated_torque_nm': 7000.0}, 840, -200),
        _node('pitch', 'pid_controller', {'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 6.8, 'kp': 8.0, 'ki': 3.0,
                                          'min': 0.0, 'max': 30.0, 'reverse': True}, 1120, -200),
        _node('plant', 'turbine_dynamics', {'initial_rpm': 64.0}, 1400, -200),
        _node('linear', 'turbine_linear_model', {'wind_speeds': [12.0, 14.0, 17.0, 20.0], 'rated_power_w': 47600.0, 'rated_rpm': 64.9,
                                                 'controls': ['pitch'], 'pitch_actuator': {'kind': 'ideal'}}, 1120, 80),
        _node('lqr', 'lqr_controller', {'feedback': 'full_state', 'estimate_wind': False, 'estimate_signals': {}, 'schedule_signal': 'wind_speed',
                                        'measured_outputs': ['rotor_speed'], 'limits': {'pitch_command': [0.0, 30.0]}}, 1680, -60),
        _node('simulation', 'control_simulation', {'duration_s': 30.0, 'dt_s': 0.04, 'initial': {'pitch': 4.0, 'gen_torque': 7000.0},
                                                   'record': ['wind_speed', 'rotor_speed', 'pitch', 'power', 'thrust', 'tower_top_fa',
                                                              'root_flap_moment'], 'statistics_from_s': 25.0}, 1960, -60),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'law', 'spec'), _edge('operating', 'spec', 'plant', 'spec'),
              *_AOC_EDGES('plant'), _edge('operating', 'spec', 'linear', 'spec'), *_AOC_EDGES('linear'),
              _edge('wind', 'dynamics', 'law', 'dynamics'), _edge('law', 'dynamics', 'pitch', 'dynamics'),
              _edge('pitch', 'dynamics', 'plant', 'dynamics'), _edge('plant', 'dynamics', 'lqr', 'dynamics'),
              _edge('linear', 'model', 'lqr', 'model'), _edge('lqr', 'dynamics', 'simulation', 'dynamics')],
}

TEMPLATES['design_load_cases'] = {
    'name': 'Design load cases on the aeroelastic turbine (AOC 15/50 example structure)',
    'description': 'Turbulent ABL inflow; fatigue (DLC 1.2), extreme turbulence (1.3), extrapolated extremes (1.1) and parked storm '
                   '(6.1) on the closed-loop aeroelastic turbine; lifetime DEL, design extremes and dynamic AEP feed a constraint, '
                   'and from there an optimiser. Short simulations to keep it quick: lengthen them for design use.',
    'nodes': [
        *(copy.deepcopy(_FLEX[k]) for k in _AOC_PARTS),
        _node('wind', 'abl_wind', {'grid_points': 5, 'duration_s': 80.0, 'dt_s': 0.1}, 560, -200),
        _node('law', 'torque_law', {'rated_torque_nm': 7000.0}, 840, -200),
        _node('pitch', 'pid_controller', {'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 6.8, 'kp': 8.0, 'ki': 3.0,
                                          'min': 0.0, 'max': 30.0, 'reverse': True}, 1120, -200),
        _node('plant', 'turbine_dynamics', {'initial_rpm': 60.0, 'max_step_s': 0.04}, 1400, -200),
        _node('loads', 'load_cases', {
            'cases': [{'name': 'DLC 1.2 fatigue', 'kind': 'fatigue', 'wind_speeds': [8.0, 12.0, 16.0], 'seeds': 1, 'turbulence': 'NTM'},
                      {'name': 'DLC 1.3 extreme turbulence', 'kind': 'ultimate', 'wind_speeds': [14.0], 'turbulence': 'ETM', 'safety_factor': 1.35},
                      {'name': 'DLC 1.1 extrapolation', 'kind': 'extrapolation', 'wind_speeds': [10.0, 14.0], 'seeds': 1, 'turbulence': 'NTM'},
                      {'name': 'DLC 6.1 parked', 'kind': 'ultimate', 'operation': 'parked', 'wind_speeds': [36.0], 'turbulence': 'EWM',
                       'yaw_misalignment_deg': 8.0, 'safety_factor': 1.35}],
            'weibull': {'mean_speed_m_s': 7.0, 'shape': 2.0, 'scale_m_s': None}, 'fatigue': {'root_flap_moment': 10.0},
            'extremes': ['root_flap_moment', 'tip_flap', 'tower_top_fa', 'thrust'], 'duration_s': 60.0, 'dt_s': 0.04, 'transient_s': 10.0,
            'initial': {'pitch': 0.0, 'gen_torque': 0.0}, 'initial_rpm_schedule': [[8.0, 50.0], [12.0, 64.0], [16.0, 64.9]]}, 1680, -200),
        _node('limits', 'constraint', {'checks': [
            {'quantity': 'tip_flap_design_max', 'operator': '<=', 'value': 0.75, 'severity': 'soft', 'label': 'Tip deflection, design', 'unit': 'm'}],
            'on_violation': 'report'}, 1960, -200),
        _node('report', 'report', {'title': 'Design loads'}, 2240, -200),
    ],
    'edges': [_edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'wind', 'spec'), _edge('tower', 'tower', 'wind', 'tower'),
              _edge('nacelle', 'nacelle', 'wind', 'nacelle'), _edge('operating', 'spec', 'law', 'spec'), _edge('operating', 'spec', 'plant', 'spec'),
              *_AOC_EDGES('plant'), _edge('wind', 'dynamics', 'law', 'dynamics'), _edge('law', 'dynamics', 'pitch', 'dynamics'),
              _edge('pitch', 'dynamics', 'plant', 'dynamics'), _edge('plant', 'dynamics', 'loads', 'dynamics'),
              _edge('loads', 'values', 'limits', 'values'), _edge('loads', 'table', 'report', 'b'), _edge('limits', 'report', 'report', 'c')],
}


TEMPLATES['drone_quad_performance'] = {
    'name': 'Quadcopter: hover, endurance and forward flight',
    'description': 'A 10-inch two-blade propeller, a brushless motor and a 4S battery on a quad X frame: hover throttle and '
                   'endurance, thrust-to-weight, power, endurance and range against speed, control authority.',
    'nodes': [
        _node('propeller', 'rotor_propeller', {}, 0, 0),
        _node('motor', 'drone_motor', {}, 0, 160),
        _node('battery', 'drone_battery', {}, 0, 320),
        _node('vehicle', 'multirotor', {}, 300, 220),
        _node('performance', 'drone_performance', {}, 600, 100),
    ],
    'edges': [
        _edge('motor', 'motor', 'vehicle', 'motor'), _edge('battery', 'battery', 'vehicle', 'battery'),
        _edge('vehicle', 'vehicle', 'performance', 'vehicle'), _edge('propeller', 'spec', 'performance', 'spec'),
    ],
}


TEMPLATES['drone_delivery_mission'] = {
    'name': 'Quadcopter: delivery mission and battery reserve',
    'description': 'The quadcopter of the performance template on a delivery: climb, 2 km out against a 3 m/s headwind, hover, '
                   'drop the payload, 2 km back with the wind, descent; charge used, state of charge and the reserve at landing.',
    'nodes': [
        _node('propeller', 'rotor_propeller', {}, 0, 0),
        _node('motor', 'drone_motor', {}, 0, 160),
        _node('battery', 'drone_battery', {}, 0, 320),
        _node('vehicle', 'multirotor', {}, 300, 220),
        _node('mission', 'drone_mission', {}, 600, 100),
        _node('checks', 'design_checks', {'checks': [
            {'quantity': 'reserve_margin_pct', 'operator': '>=', 'value': 0.0, 'label': 'Battery reserve at landing', 'unit': '%'},
            {'quantity': 'max_throttle', 'operator': '<=', 'value': 0.85, 'severity': 'soft', 'label': 'Throttle headroom'}]}, 900, 100),
        _node('report', 'report', {'title': 'Delivery mission'}, 1200, 100),
    ],
    'edges': [
        _edge('motor', 'motor', 'vehicle', 'motor'), _edge('battery', 'battery', 'vehicle', 'battery'),
        _edge('vehicle', 'vehicle', 'mission', 'vehicle'), _edge('propeller', 'spec', 'mission', 'spec'),
        _edge('mission', 'values', 'checks', 'values'), _edge('mission', 'values', 'report', 'a'),
        _edge('mission', 'table', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
    ],
}

TEMPLATES['drone_quadplane'] = {
    'name': 'Fixed-wing VTOL: quadplane range against the multirotor',
    'description': 'The quadcopter of the performance template with a 2 m wing and a pusher: stall speed, cruise power, '
                   'endurance and range against speed, and the range of a mission with a minute of hover and two transitions, '
                   'compared with the quadcopter alone.',
    'nodes': [
        _node('propeller', 'rotor_propeller', {}, 0, 0),
        _node('motor', 'drone_motor', {}, 0, 160),
        _node('battery', 'drone_battery', {}, 0, 320),
        _node('vehicle', 'multirotor', {}, 300, 220),
        _node('quadplane', 'quadplane', {}, 600, 100),
        _node('report', 'report', {'title': 'Quadplane'}, 900, 100),
    ],
    'edges': [
        _edge('motor', 'motor', 'vehicle', 'motor'), _edge('battery', 'battery', 'vehicle', 'battery'),
        _edge('vehicle', 'vehicle', 'quadplane', 'vehicle'), _edge('propeller', 'spec', 'quadplane', 'spec'),
        _edge('quadplane', 'values', 'report', 'a'), _edge('quadplane', 'table', 'report', 'b'),
    ],
}

TEMPLATES['drone_flight_control'] = {
    'name': 'Quadcopter: flight control, position step and gust',
    'description': 'The quadcopter of the performance template in closed loop: cascade flight controller with gains from loop '
                   'bandwidths, 6-DOF plant; a 5 m step north, a 5 m/s side gust and a 45° heading change; margins and time series.',
    'nodes': [
        _node('propeller', 'rotor_propeller', {}, 0, 0),
        _node('motor', 'drone_motor', {}, 0, 160),
        _node('battery', 'drone_battery', {}, 0, 320),
        _node('vehicle', 'multirotor', {}, 300, 220),
        _node('north', 'control_source', {'output': 'north_ref', 'kind': 'step', 'value': 0.0, 'amplitude': 5.0, 'time': 1.0}, 300, -160),
        _node('altitude', 'control_source', {'output': 'altitude_ref', 'kind': 'constant', 'value': 10.0}, 560, -160),
        _node('gust', 'control_source', {'output': 'wind_east', 'kind': 'step', 'value': 0.0, 'amplitude': 5.0, 'time': 5.0}, 820, -160),
        _node('heading', 'control_source', {'output': 'yaw_ref', 'kind': 'step', 'value': 0.0, 'amplitude': 45.0, 'time': 8.0}, 1080, -160),
        _node('controller', 'flight_controller', {}, 1080, 100),
        _node('plant', 'multirotor_dynamics', {}, 1340, 100),
        _node('simulation', 'control_simulation', {'duration_s': 12.0, 'dt_s': 0.004, 'record': [
            'north', 'east', 'altitude', 'roll', 'pitch', 'yaw', 'roll_rate', 'pitch_rate', 'yaw_rate', 'thrust', 'motor_1', 'motor_2',
            'motor_3', 'motor_4', 'mixer_saturated', 'north_ref', 'altitude_ref', 'yaw_ref', 'wind_east']}, 1600, 100),
    ],
    'edges': [
        _edge('motor', 'motor', 'vehicle', 'motor'), _edge('battery', 'battery', 'vehicle', 'battery'),
        _edge('north', 'dynamics', 'altitude', 'dynamics'), _edge('altitude', 'dynamics', 'gust', 'dynamics'),
        _edge('gust', 'dynamics', 'heading', 'dynamics'), _edge('heading', 'dynamics', 'controller', 'dynamics'),
        _edge('vehicle', 'vehicle', 'controller', 'vehicle'), _edge('propeller', 'spec', 'controller', 'spec'),
        _edge('controller', 'dynamics', 'plant', 'dynamics'), _edge('vehicle', 'vehicle', 'plant', 'vehicle'),
        _edge('propeller', 'spec', 'plant', 'spec'), _edge('plant', 'dynamics', 'simulation', 'dynamics'),
    ],
}


TEMPLATES['marine_self_propulsion'] = {
    'name': 'Marine propeller: self-propulsion and speed–power curve',
    'description': 'B-series propeller behind a hull over a ship resistance curve: propeller speed, open-water efficiency, '
                   'delivered and brake power against speed, top speed with the engine, cavitation checks at the design speed.',
    'nodes': [
        _node('rotor', 'rotor_marine', {}, 0, 0),
        _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
        _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
        _node('propulsion', 'self_propulsion', {}, 840, 0),
        _node('checks', 'design_checks', {'checks': [
            {'quantity': 'design_keller_margin', 'operator': '>=', 'value': 0.0, 'label': 'Keller margin at the design speed'},
            {'quantity': 'design_engine_margin_pct', 'operator': '>=', 'value': 10.0, 'label': 'Engine margin at the design speed', 'unit': '%'},
            {'quantity': 'design_service_load_pct', 'operator': '<=', 'value': 90.0, 'label': 'Engine load in service (sea margin)', 'unit': '%'},
            {'quantity': 'design_open_water_efficiency', 'operator': '>=', 'value': 0.55, 'severity': 'soft', 'label': 'Open-water efficiency'}]},
              1120, 0),
        _node('report', 'report', {'title': 'Self-propulsion'}, 1400, 0),
    ],
    'edges': [
        _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'), _edge('hull', 'spec', 'propulsion', 'spec'),
        _edge('propulsion', 'values', 'checks', 'values'), _edge('checks', 'values', 'report', 'a'),
        _edge('propulsion', 'table', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
    ],
}

TEMPLATES['marine_engine_matching'] = {
    'name': 'Marine propeller: propeller–engine diagram and light running margin',
    'description': 'The propeller curve in trial and heavy running (15 % more resistance), the engine torque limit up to its rated '
                   'speed, the light running margin at the service power and the torque margin of the engine in service.',
    'nodes': [
        _node('rotor', 'rotor_marine', {}, 0, 0),
        _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
        _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
        _node('matching', 'engine_matching', {}, 840, 0),
        _node('checks', 'design_checks', {'checks': [
            {'quantity': 'light_running_margin_excess_pct', 'operator': '>=', 'value': 0.0, 'severity': 'soft',
             'label': 'Light running margin above the required one', 'unit': '%'},
            {'quantity': 'service_torque_margin_pct', 'operator': '>=', 'value': 0.0, 'label': 'Engine torque in service', 'unit': '%'}]},
              1120, 0),
        _node('report', 'report', {'title': 'Propeller–engine matching'}, 1400, 0),
    ],
    'edges': [
        _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'), _edge('hull', 'spec', 'matching', 'spec'),
        _edge('matching', 'values', 'checks', 'values'), _edge('checks', 'values', 'report', 'a'),
        _edge('matching', 'table', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
    ],
}

TEMPLATES['marine_wake_field'] = {
    'name': 'Marine propeller in the ship wake field',
    'description': 'The B-series propeller in a single-screw wake (parametric shape, replace it with a measured table): blade '
                   'and shaft loads around the revolution, blade-rate harmonics and the local cavitation number over the disk.',
    'nodes': [
        _node('rotor', 'rotor_marine', {}, 0, 0),
        _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
        _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
        _node('wake', 'wake_field_analysis', {}, 840, 0),
        _node('checks', 'design_checks', {'checks': [
            {'quantity': 'blade_rate_thrust_amplitude_pct', 'operator': '<=', 'value': 5.0, 'label': 'Blade-rate thrust fluctuation', 'unit': '%'},
            {'quantity': 'minimum_local_cavitation_number', 'operator': '>=', 'value': 0.4, 'severity': 'soft', 'label': 'Local cavitation number'}]},
              1120, 0),
        _node('report', 'report', {'title': 'Wake field'}, 1400, 0),
    ],
    'edges': [
        _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'), _edge('hull', 'spec', 'wake', 'spec'),
        _edge('wake', 'values', 'checks', 'values'), _edge('checks', 'values', 'report', 'a'), _edge('wake', 'harmonics', 'report', 'b'),
        _edge('checks', 'report', 'report', 'c'),
    ],
}


TEMPLATES['marine_bseries_selection'] = {
    'name': 'Marine propeller: B-series selection and model comparison',
    'description': 'Open-water diagram of the B-series propeller from the Wageningen polynomials beside the BEMT of the same '
                   'geometry, and the pitch ratio of the highest efficiency for the required thrust at the advance speed.',
    'nodes': [
        _node('rotor', 'rotor_marine', {}, 0, 0),
        _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
        _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
        _node('open_water', 'bseries_propeller', {}, 840, -80),
        _node('optimum', 'bseries_optimum', {'thrust_n': 247e3}, 840, 120),
        _node('both', 'merge', {}, 1120, 0),
        _node('report', 'report', {'title': 'B-series selection'}, 1400, 0),
    ],
    'edges': [
        _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'), _edge('hull', 'spec', 'open_water', 'spec'),
        _edge('hull', 'spec', 'optimum', 'spec'), _edge('open_water', 'values', 'both', 'a'), _edge('optimum', 'values', 'both', 'b'),
        _edge('both', 'values', 'report', 'a'), _edge('open_water', 'table', 'report', 'b'),
    ],
}


TEMPLATES['marine_lifting_line_design'] = {
    'name': 'Marine propeller: lifting-line optimum and the designed blade',
    'description': 'The circulation that delivers the thrust at the design speed with the least torque (Lerbs–Betz optimum), the '
                   'pitch distribution that realises it on the B-series outline, and the designed propeller behind the hull over '
                   'the resistance curve, analysed with the lifting line.',
    'nodes': [
        _node('rotor', 'rotor_marine', {}, 0, 0),
        _node('operating', 'operating_point', {'fluid': {'preset': 'sea_water'}, 'operating': {'rpm': 120.0, 'advance_ratio': 0.6}}, 280, 0),
        _node('hull', 'marine_conditions', {'shaft_depth_m': 5.0, 'wake_fraction': 0.2, 'thrust_deduction': 0.15}, 560, 0),
        _node('design', 'lifting_line_design', {'thrust_n': 247e3}, 840, 0),
        _node('propulsion', 'self_propulsion', {'propeller_model': 'lifting_line'}, 1120, -80),
        _node('checks', 'design_checks', {'checks': [
            {'quantity': 'max_design_lift_coefficient', 'operator': '<=', 'value': 0.6, 'severity': 'soft', 'label': 'Design lift coefficient'},
            {'quantity': 'minimum_local_cavitation_number', 'operator': '>=', 'value': 0.4, 'severity': 'soft', 'label': 'Local cavitation number'}]},
              1120, 120),
        _node('report', 'report', {'title': 'Lifting-line design'}, 1400, 0),
    ],
    'edges': [
        _edge('rotor', 'spec', 'operating', 'spec'), _edge('operating', 'spec', 'hull', 'spec'), _edge('hull', 'spec', 'design', 'spec'),
        _edge('design', 'spec', 'propulsion', 'spec'), _edge('design', 'values', 'checks', 'values'),
        _edge('propulsion', 'values', 'report', 'a'), _edge('design', 'table', 'report', 'b'), _edge('checks', 'report', 'report', 'c'),
    ],
}

TEMPLATES['drone_battery_optimisation'] = {
    'name': 'Quadcopter: battery size for the longest hover',
    'description': 'The optimiser varies the battery capacity (its mass follows from a specific energy of 150 Wh/kg) and the '
                   'blocks of the vehicle and of the performance re-run for every candidate: a heavier battery stores more energy '
                   'but needs more power, so the longest hover lies inside the range.',
    'nodes': [
        _node('propeller', 'rotor_propeller', {}, 0, 0),
        _node('optimiser', 'design_optimizer', {
            'variables': [{'path': 'block:battery:capacity_mah', 'min': 2000.0, 'max': 40000.0}],
            'objectives': [{'expression': 'hover_endurance_min', 'sense': 'maximize', 'weight': 1.0}],
            'checks': [{'quantity': 'hover_throttle', 'operator': '<=', 'value': 0.75, 'severity': 'hard', 'label': 'Hover throttle'}],
            'method': 'cobyla', 'max_evaluations': 60}, 280, 0),
        _node('motor', 'drone_motor', {}, 0, 200),
        _node('battery', 'drone_battery', {'mass_kg': None, 'specific_energy_wh_kg': 150.0}, 0, 380),
        _node('vehicle', 'multirotor', {}, 280, 300),
        _node('performance', 'drone_performance', {'speeds_m_s': [0.0]}, 560, 100),
    ],
    'edges': [
        _edge('propeller', 'spec', 'optimiser', 'spec'), _edge('optimiser', 'spec', 'performance', 'spec'),
        _edge('motor', 'motor', 'vehicle', 'motor'), _edge('battery', 'battery', 'vehicle', 'battery'),
        _edge('vehicle', 'vehicle', 'performance', 'vehicle'),
    ],
}


def templates():
    return [{'id': key, 'name': t['name'], 'description': t['description']} for key, t in TEMPLATES.items()]


def layout(nodes, edges, columns=4):
    """Layered left-to-right layout that wraps long chains into bands."""
    depth = {n['id']: 0 for n in nodes}
    for _ in nodes:
        for e in edges:
            depth[e['target']] = max(depth[e['target']], depth[e['source']] + 1)
    counts = {}
    for node in nodes:
        level = depth[node['id']]
        slot = (level // columns, level % columns)
        counts[slot] = counts.get(slot, 0) + 1
    offsets, top = {}, 0  # a band starts below the tallest column of the band above it
    for band in sorted({b for b, _ in counts}):
        offsets[band] = top
        top += max(n for (b, _), n in counts.items() if b == band) * 150 + 60
    rows = {}
    for node in nodes:
        level = depth[node['id']]
        slot = (level // columns, level % columns)
        row = rows.get(slot, 0)
        rows[slot] = row + 1
        node['position'] = {'x': slot[1] * 270, 'y': offsets[slot[0]] + row * 150}
    return nodes


def template(key):
    if key not in TEMPLATES:
        raise ValueError(f'Unknown block template {key!r}')
    from nova.blocks.catalog import BLOCKS
    t = copy.deepcopy(TEMPLATES[key])
    for node in t['nodes']:  # every setting is visible and editable, including those the template leaves at their default
        node['config'] = {**copy.deepcopy(BLOCKS[node['type']]['defaults']), **node['config']}
    layout(t['nodes'], t['edges'])
    return {'schema_version': 2, 'kind': 'blocks', 'template': key, **t}
