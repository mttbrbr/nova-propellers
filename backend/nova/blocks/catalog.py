"""Block catalogue for constraint-driven engineering workflows.

Blocks are split in two families:

* general  – domain-free building blocks: parameters with limits, expressions,
             merges, constraints, sweeps, filters, selection, optimisation and
             reports. They operate on named quantities, so they work for any
             rotor and any future solver.
* specific – rotor engineering: rotor definitions (HAWT, VAWT, propeller,
             marine), operating conditions, correction models, solvers,
             performance curves (Cp–λ, K_T–J), marine conditions and domain
             design checks.

Port types: record (named scalars), rotor_spec, rotor_result, table,
report. A ``record`` is the universal currency between general blocks.
"""
import copy

from nova.physics.layup import default_composite
from nova.physics.rotors import DEFAULTS

TYPES = ('record', 'rotor_spec', 'rotor_result', 'table', 'report', 'openfast_case', 'hub', 'nacelle', 'tower', 'blade',
         'attachment', 'modal', 'layup', 'farm_turbine', 'farm_layout', 'wind_climate', 'dynamics', 'linear_model',
         'motor', 'battery', 'vehicle')


def port(name, kind, optional=False, label=None):
    return {'name': name, 'type': kind, 'optional': optional, 'label': label or name}


def _rotor_defaults(kind):
    d = copy.deepcopy(DEFAULTS[kind])
    config = {'geometry': d['geometry'], 'section': d['section'], 'method': d['method'], 'bindings': {}}
    if kind in ('hawt', 'propeller'):
        config['sections'] = []  # different sections along the span; empty = the single section above
    return config


BLOCKS = {
    # ------------------------------------------------------------ general
    'parameter': dict(
        family='general', category='Inputs', label='Parameter',
        description='Named value with engineering limits; the run fails if the value leaves its range.',
        inputs=[], outputs=[port('value', 'record')],
        defaults={'name': 'x', 'value': 1.0, 'unit': '', 'min': None, 'max': None}),
    'parameter_set': dict(
        family='general', category='Inputs', label='Parameter set',
        description='Several named values with optional limits, emitted as one record.',
        inputs=[], outputs=[port('values', 'record')],
        defaults={'values': [{'name': 'radius_m', 'value': 5.0, 'unit': 'm', 'min': 1.0, 'max': 60.0}]}),
    'expression': dict(
        family='general', category='Logic', label='Expression',
        description='Derive new quantities from a record (e.g. P_kW = power_w / 1000).',
        inputs=[port('values', 'record')], outputs=[port('values', 'record')],
        defaults={'assignments': [{'name': 'power_kw', 'expression': 'power_w / 1000', 'unit': 'kW'}]}),
    'merge': dict(
        family='general', category='Logic', label='Merge',
        description='Combine two records; the second wins on name clashes.',
        inputs=[port('a', 'record'), port('b', 'record')], outputs=[port('values', 'record')], defaults={}),
    'constraint': dict(
        family='general', category='Constraints', label='Constraints',
        description='Check any expression against limits. Hard violations make the design infeasible; '
                    '“stop” blocks every downstream block.',
        inputs=[port('values', 'record')], outputs=[port('values', 'record'), port('report', 'report')],
        defaults={'checks': [{'quantity': 'power_w', 'operator': '>=', 'value': 1000, 'severity': 'hard', 'label': 'Minimum power', 'unit': 'W'}],
                  'on_violation': 'report'}),
    'sweep': dict(
        family='general', category='Studies', label='Sweep',
        description='Vary one specification field over a list or range and tabulate every output.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table')],
        defaults={'path': 'geometry.radius_m', 'start': 3.0, 'stop': 8.0, 'count': 6, 'values': None, 'checks': []}),
    'filter': dict(
        family='general', category='Studies', label='Feasible filter',
        description='Keep the table rows that satisfy the constraints.',
        inputs=[port('table', 'table')], outputs=[port('table', 'table')],
        defaults={'checks': []}),
    'select': dict(
        family='general', category='Studies', label='Select best',
        description='Pick the row that maximises or minimises an expression.',
        inputs=[port('table', 'table')], outputs=[port('values', 'record')],
        defaults={'objective': 'CP', 'sense': 'maximize', 'feasible_only': True}),
    'optimizer': dict(
        family='general', category='Studies', label='Optimizer',
        description='Constrained optimisation of specification fields (grid, Nelder–Mead with penalty, COBYLA).',
        inputs=[port('spec', 'rotor_spec')],
        outputs=[port('spec', 'rotor_spec'), port('values', 'record'), port('history', 'table')],
        defaults={'variables': [{'path': 'geometry.design_tsr', 'min': 4.0, 'max': 10.0}],
                  'objective': 'CP', 'sense': 'maximize', 'checks': [], 'method': 'cobyla',
                  'max_evaluations': 80, 'grid_levels': 5}),
    'design_optimizer': dict(
        family='general', category='Studies', label='Design optimiser',
        description='Optimises specification fields (including the planform control points geometry.chord_cp1…6 and twist_cp1…6) '
                    'and settings of the blocks after it (block:<id>:<setting path>, e.g. a spar-cap ply thickness or a controller '
                    'weight) for one objective (or a weighted sum of several) over ANY quantity computed downstream '
                    '(mass, power, thrust, frequencies, cost, LCOE…): every candidate re-runs the blocks after this one. SQP (SLSQP) or '
                    'COBYLA; hard checks and downstream hard constraints are constraints.',
        inputs=[port('spec', 'rotor_spec')],
        outputs=[port('spec', 'rotor_spec'), port('values', 'record'), port('history', 'table')],
        defaults={'variables': [{'path': 'geometry.design_tsr', 'min': 5.0, 'max': 9.0}],
                  'objectives': [{'expression': 'CP', 'sense': 'maximize', 'weight': 1.0}], 'checks': [], 'method': 'slsqp',
                  'max_evaluations': 120, 'evaluate_downstream': True}),
    'pareto_optimizer': dict(
        family='general', category='Studies', label='Pareto optimiser (NSGA-II)',
        description='Two to four objectives over any downstream quantity, genetic NSGA-II with constrained domination. Emits the Pareto front '
                    'and the knee-point design.',
        inputs=[port('spec', 'rotor_spec')],
        outputs=[port('spec', 'rotor_spec'), port('values', 'record'), port('table', 'table')],
        defaults={'variables': [{'path': 'geometry.radius_m', 'min': 3.0, 'max': 8.0}, {'path': 'geometry.design_tsr', 'min': 5.0, 'max': 9.0}],
                  'objectives': [{'expression': 'power_w', 'sense': 'maximize'}, {'expression': 'thrust_n', 'sense': 'minimize'}],
                  'checks': [], 'population': 24, 'generations': 15, 'seed': 1, 'evaluate_downstream': True}),
    'multi_fidelity': dict(
        family='general', category='Studies', label='Multi-fidelity optimiser',
        description='Fidelity levels in sequence: cheap models (overrides such as fewer BEMT stations) far from the optimum, the full model in a '
                    'shrinking trust region, and the downstream chain (structure, cost, finite elements) only at the end. Each level may use '
                    'its own objective.',
        inputs=[port('spec', 'rotor_spec')],
        outputs=[port('spec', 'rotor_spec'), port('values', 'record'), port('history', 'table')],
        defaults={'variables': [{'path': 'geometry.design_tsr', 'min': 5.0, 'max': 9.0}],
                  'objectives': [{'expression': 'CP', 'sense': 'maximize', 'weight': 1.0}], 'checks': [],
                  'levels': [{'label': 'coarse', 'overrides': {'geometry.stations': 8}, 'evaluations': 40, 'trust_region': 1.0, 'downstream': False},
                             {'label': 'full BEMT', 'overrides': {}, 'evaluations': 30, 'trust_region': 0.3, 'downstream': False},
                             {'label': 'full chain', 'overrides': {}, 'evaluations': 15, 'trust_region': 0.1, 'downstream': True}]}),
    'report': dict(
        family='general', category='Outputs', label='Report',
        description='Collect values, tables and constraint reports into the run summary.',
        inputs=[port('a', 'record', True), port('b', 'table', True), port('c', 'report', True), port('d', 'report', True)],
        outputs=[port('report', 'report')], defaults={'title': 'Design summary'}),

    # ------------------------------------------------------------ specific
    'rotor_hawt': dict(
        family='specific', category='Rotors', label='HAWT rotor',
        description='Horizontal-axis wind/tidal rotor: optimum (Burton) or explicit blade.',
        inputs=[port('parameters', 'record', True)], outputs=[port('spec', 'rotor_spec')],
        defaults=_rotor_defaults('hawt')),
    'rotor_vawt': dict(
        family='specific', category='Rotors', label='VAWT rotor',
        description='Darrieus / H-rotor: blades, radius, height, chord, shape, struts and shaft.',
        inputs=[port('parameters', 'record', True)], outputs=[port('spec', 'rotor_spec')],
        defaults=_rotor_defaults('vawt')),
    'rotor_propeller': dict(
        family='specific', category='Rotors', label='Air propeller',
        description='Propeller blade from pitch ratio and chord distribution.',
        inputs=[port('parameters', 'record', True)], outputs=[port('spec', 'rotor_spec')],
        defaults=_rotor_defaults('propeller')),
    'rotor_marine': dict(
        family='specific', category='Rotors', label='Marine propeller',
        description='Wageningen B-series outline from Z, A_E/A_0 and P/D.',
        inputs=[port('parameters', 'record', True)], outputs=[port('spec', 'rotor_spec')],
        defaults=_rotor_defaults('marine')),
    'operating_point': dict(
        family='specific', category='Conditions', label='Operating point',
        description='Fluid (air, fresh or sea water) and velocity with rpm, tip-speed ratio or advance ratio.',
        inputs=[port('spec', 'rotor_spec'), port('parameters', 'record', True)], outputs=[port('spec', 'rotor_spec')],
        defaults={'fluid': {'preset': 'air'}, 'operating': {'velocity_m_s': 8.0, 'tip_speed_ratio': 6.0}, 'bindings': {}}),
    'marine_conditions': dict(
        family='specific', category='Conditions', label='Hull & immersion',
        description='Wake fraction, thrust deduction, relative rotative efficiency and shaft immersion.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('spec', 'rotor_spec')],
        defaults=copy.deepcopy(DEFAULTS['marine']['marine'])),
    'self_propulsion': dict(
        family='specific', category='Marine', label='Self-propulsion',
        description='Propeller–hull matching over a ship resistance curve: at every speed the propeller speed that delivers '
                    'R/(1 − t) at the advance speed, J, K_T, K_Q, η₀, delivered and brake power, propulsive efficiency and the '
                    'cavitation checks; with an engine (maximum power and speed) the top speed and the margin at the design speed, and with '
                    'the sea margin and the service rating (CSR as % of MCR) the service speed and the engine load in service. '
                    'propeller_model: bseries (Wageningen polynomials of the same geometry), bemt (the blade-element model) or '
                    'lifting_line (the vortex-lattice lifting line of the same blade) or lifting_surface (the vortex lattice on the blade, '
                    'through its open-water curve).',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'resistance': [{'speed_m_s': 4.0, 'resistance_n': 90e3}, {'speed_m_s': 5.0, 'resistance_n': 140e3},
                                 {'speed_m_s': 6.0, 'resistance_n': 210e3}, {'speed_m_s': 7.0, 'resistance_n': 310e3},
                                 {'speed_m_s': 8.0, 'resistance_n': 450e3}],
                  'speeds_m_s': [4.0, 5.0, 6.0, 7.0, 8.0], 'design_speed_m_s': 6.0, 'propeller_model': 'bemt',
                  'engine': {'max_power_w': 3.0e6, 'max_rpm': 130.0, 'shaft_efficiency': 0.98, 'sea_margin_pct': 15.0,
                             'service_rating_pct': 90.0}}),
    'engine_matching': dict(
        family='specific', category='Marine', label='Propeller–engine diagram',
        description='Brake power against shaft speed for the trial condition and for the service condition (resistance raised for '
                    'fouling, wind and waves: the heavy-running propeller), the engine maximum-torque line up to its rated speed, the '
                    'light running margin at the engine service power and the torque margin in service.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'resistance': [{'speed_m_s': 4.0, 'resistance_n': 90e3}, {'speed_m_s': 5.0, 'resistance_n': 140e3},
                                 {'speed_m_s': 6.0, 'resistance_n': 210e3}, {'speed_m_s': 7.0, 'resistance_n': 310e3},
                                 {'speed_m_s': 8.0, 'resistance_n': 450e3}],
                  'speeds_m_s': [4.0, 5.0, 6.0, 7.0, 8.0], 'propeller_model': 'bemt',
                  'engine': {'max_power_w': 3.0e6, 'max_rpm': 130.0, 'shaft_efficiency': 0.98, 'service_rating_pct': 90.0},
                  'service_resistance_pct': 15.0, 'required_light_running_margin_pct': 5.0}),
    'bseries_propeller': dict(
        family='specific', category='Marine', label='B-series open water',
        description='Wageningen B-series open-water diagram (Oosterveld and van Oossanen 1975 polynomials) for the blade number, area '
                    'and pitch ratio and diameter of the rotor block, beside the BEMT of the same propeller; both at the operating point.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')], defaults={'points': 21}),
    'lifting_line_design': dict(
        family='specific', category='Marine', label='Lifting-line optimum',
        description='Optimum propeller by the lifting line (Lerbs–Betz criterion, Coney\'s variational method): the circulation that '
                    'delivers the thrust with the least torque, the pitch distribution that realises it with the chord and sections of '
                    'the rotor, efficiency against the actuator disk, and the rotor with the designed pitch. Empty speed or rpm: those '
                    'of the operating point.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('spec', 'rotor_spec'), port('table', 'table'), port('values', 'record')],
        defaults={'thrust_n': 247e3, 'advance_speed_m_s': None, 'rpm': None, 'panels': 20, 'wake_profile': None}),
    'bseries_optimum': dict(
        family='specific', category='Marine', label='B-series optimum pitch',
        description='Pitch ratio and rotor speed of the highest open-water efficiency for a thrust, advance speed and diameter '
                    '(classical B-series selection at fixed K_T/J²), with the Keller area check. Empty diameter or speed: those of the '
                    'rotor block and the operating point.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('values', 'record')],
        defaults={'thrust_n': 247e3, 'advance_speed_m_s': None, 'diameter_m': None}),
    'wake_field_analysis': dict(
        family='specific', category='Marine', label='Wake field analysis',
        description='The propeller in a non-uniform ship wake: blade and shaft thrust and torque around the revolution, their '
                    'harmonics at the blade rate (bearing-force sources) and the local cavitation number over the disk. Wake from a '
                    'table V(r, θ)/V_s or a parametric single-screw shape. unsteady: quasi_steady, or sears (the fluctuating loads '
                    'lagged and attenuated by the Sears function of each section\'s reduced frequency).',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record'), port('harmonics', 'table')],
        defaults={'model': 'parametric', 'parametric': {'peak_deficit': 0.4, 'peak_width_deg': 35.0, 'radial_decay': 1.0},
                  'field': None, 'azimuth_steps': 72, 'harmonics': 3, 'unsteady': 'quasi_steady'}),
    'corrections_axial': dict(
        family='specific', category='Corrections', label='Axial corrections',
        description='Tip loss, hub loss, high induction, rotational augmentation, compressibility — only those applicable to the connected rotor are applied.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('spec', 'rotor_spec')],
        defaults=copy.deepcopy(DEFAULTS['hawt']['corrections'])),
    'corrections_vertical': dict(
        family='specific', category='Corrections', label='VAWT corrections',
        description='Finite aspect ratio, flow curvature, dynamic stall, high induction, struts, shaft wake.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('spec', 'rotor_spec')],
        defaults=copy.deepcopy(DEFAULTS['vawt']['corrections'])),
    'solver': dict(
        family='specific', category='Solvers', label='Rotor solver',
        description='BEMT for axial rotors, or the lifting line or lifting surface for propellers; single, double, multiple or '
                    'double-multiple streamtube for VAWT.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('result', 'rotor_result'), port('values', 'record')],
        defaults={'method': 'auto', 'azimuth_tubes': 36}),
    'performance_curve': dict(
        family='specific', category='Solvers', label='Performance curve',
        description='Cp–λ for turbines, K_T/K_Q/η–J for propellers; reports the optimum.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'variable': 'auto', 'start': None, 'stop': None, 'points': 21}),
    'performance_map': dict(
        family='specific', category='Solvers', label='Performance map',
        description='Optimum of any rotor output over one or two fields (e.g. CP over tip-speed ratio and pitch, efficiency over J): '
                    'a grid refined progressively around the best point, then an interpolating response surface whose optimum is '
                    'evaluated directly. Emits the best specification.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record'), port('spec', 'rotor_spec')],
        defaults={'variables': [{'path': 'operating.tip_speed_ratio', 'min': 3.0, 'max': 12.0},
                                {'path': 'geometry.pitch_deg', 'min': -4.0, 'max': 6.0}],
                  'objective': 'CP', 'sense': 'maximize', 'points': 5, 'levels': 4, 'shrink': 0.4, 'max_evaluations': 120}),
    'cp_flexible': dict(
        family='specific', category='Solvers', label='Cp–λ flexible & sheared',
        description='Cp–λ and C_T of a HAWT in power-law wind shear and with the connected blade structure deformed by its loads: '
                    'model "aeroelastic" iterates the BEMT on the deformed blade (cone, in-plane radius, elastic twist) with the 3-D beam; '
                    '"cone_factor" applies cos³β to the rigid loads. Next to the rigid uniform-inflow curve.',
        inputs=[port('spec', 'rotor_spec'), port('blade', 'blade', True), port('attachments', 'attachment', True)],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'start': 2.0, 'stop': 12.0, 'points': 21, 'shear_exponent': 0.0, 'hub_height_m': None, 'precone_deg': 0.0,
                  'azimuth_steps': 24, 'model': 'aeroelastic'}),
    'operating_strategy': dict(
        family='specific', category='Conditions', label='Operating strategy',
        description='Rotor speed from a tip-speed ratio and a wind speed (or the optimum λ of a connected Cp–λ table), with rotor-speed '
                    'limits and rated power; the schedule from cut-in to cut-out. Emits the rotor at that operating point.',
        inputs=[port('spec', 'rotor_spec'), port('table', 'table', True)],
        outputs=[port('spec', 'rotor_spec'), port('values', 'record'), port('table', 'table')],
        defaults={'tip_speed_ratio': None, 'wind_speed_m_s': 8.0, 'rpm_min': 0.0, 'rpm_max': None, 'rated_power_w': None,
                  'cut_in_m_s': 3.0, 'cut_out_m_s': 25.0, 'points': 23}),
    'annual_energy': dict(
        family='specific', category='Economics', label='Annual energy',
        description='Annual energy production of a power curve (table with wind_speed_m_s and power_w, e.g. the operating-strategy schedule) '
                    'under a Weibull wind distribution, with availability and losses; capacity factor.',
        inputs=[port('table', 'table')], outputs=[port('values', 'record')],
        defaults={'mean_wind_m_s': 7.0, 'weibull_k': 2.0, 'availability': 0.97, 'losses': 0.0}),
    'cost_model': dict(
        family='specific', category='Economics', label='Turbine cost (NREL CSM)',
        description='Component masses and costs of a land-based geared HAWT from the NREL Cost and Scaling Model (2015 mass–cost update, '
                    'WISDEM coefficients): rotor, drivetrain, nacelle, tower. With aep_kwh connected and site BOS and OpEx per kW, the LCOE.',
        inputs=[port('spec', 'rotor_spec', True), port('values', 'record', True)],
        outputs=[port('values', 'record'), port('table', 'table')],
        defaults={'rotor_diameter_m': None, 'blades': None, 'rating_kw': None, 'hub_height_m': None, 'max_tip_speed_m_s': None,
                  'drivetrain_efficiency': 0.95, 'turbine_class': 2, 'carbon_spar': False, 'main_bearings': 2, 'crane': False,
                  'blade_mass_kg': None, 'use_connected_blade_mass': True, 'tower_mass_kg': None, 'bos_per_kw': None,
                  'opex_per_kw_yr': None, 'fixed_charge_rate': 0.075, 'wake_losses': 0.0}),
    'farm_turbine': dict(
        family='specific', category='Wind farm', label='Farm turbine',
        description='Power and thrust curves of the connected HAWT along its operating-strategy schedule, with the hub height: the turbine '
                    'type placed in a wind farm.',
        inputs=[port('spec', 'rotor_spec'), port('table', 'table')],
        outputs=[port('turbine', 'farm_turbine'), port('table', 'table'), port('values', 'record')],
        defaults={'name': 'Nova rotor', 'hub_height_m': None}),
    'farm_layout': dict(
        family='specific', category='Wind farm', label='Farm layout',
        description='Turbine positions: a rotated, optionally staggered grid with spacings in rotor diameters, or explicit coordinates '
                    '(x east, y north, metres).',
        inputs=[port('turbine', 'farm_turbine', True)], outputs=[port('layout', 'farm_layout'), port('values', 'record')],
        defaults={'mode': 'grid', 'rows': 2, 'columns': 3, 'spacing_x_d': 7.0, 'spacing_y_d': 5.0, 'stagger': 0.0, 'angle_deg': 0.0,
                  'diameter_m': None, 'x_m': [], 'y_m': []}),
    'wind_climate': dict(
        family='specific', category='Wind farm', label='Wind climate',
        description='Direction sectors (frequencies) and a Weibull speed distribution binned into a joint probability table; '
                    'turbulence intensity for the external wake models.',
        inputs=[], outputs=[port('climate', 'wind_climate'), port('values', 'record')],
        defaults={'sectors': 12, 'frequencies': None, 'mean_wind_m_s': 8.0, 'weibull_k': 2.0, 'speed_min_m_s': 3.0, 'speed_max_m_s': 25.0,
                  'speed_step_m_s': 1.0, 'turbulence_intensity': 0.1}),
    'wind_farm': dict(
        family='specific', category='Wind farm', label='Wind farm AEP',
        description='Annual energy of the farm with wakes: native NOJ (Jensen) model, or PyWake through Settings → Integrations. Per-turbine '
                    'energy and wake efficiency, total wake loss, capacity factor; aep_kwh feeds the cost model.',
        inputs=[port('turbine', 'farm_turbine'), port('layout', 'farm_layout'), port('climate', 'wind_climate')],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'engine': 'native', 'wake_expansion': 0.1, 'availability': 1.0, 'integration_id': ''}),
    'dust_rotor': dict(
        family='specific', category='Solvers', label='DUST rotor (vortex particles)',
        description='Mid-fidelity check of the connected HAWT with DUST (lifting lines, vortex-particle wake) configured in Settings → '
                    'Integrations; mean thrust, torque and power over the last revolution next to Nova\'s BEMT.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'integration_id': '', 'revolutions': 4, 'steps_per_revolution': 48, 'span_elements': 24, 'particles': 60000,
                  'timeout_seconds': 3600.0}),
    'design_checks': dict(
        family='specific', category='Constraints', label='Design checks',
        description='Domain limits: Betz, rating, tip speed/Mach, thrust, Keller, Burrill, cavitation, ripple.',
        inputs=[port('values', 'record')], outputs=[port('values', 'record'), port('report', 'report')],
        defaults={'checks': [{'preset': 'tip_speed'}], 'on_violation': 'report'}),
    # ----------------------------------------------------------- OpenFAST
    'openfast_case': dict(
        family='specific', category='OpenFAST', label='OpenFAST case',
        description='Self-contained OpenFAST input folder (absolute path), its .fst file and the expected output. Inspected, never edited.',
        inputs=[], outputs=[port('case', 'openfast_case')],
        defaults={'case_directory': '', 'input_file': 'model.fst', 'output_file': 'model.outb', 'timeout_seconds': 600.0}),
    'hub': dict(
        family='specific', category='OpenFAST structure', label='Hub',
        description='Hub mass, inertia about the rotor axis, centre of mass and blade precone. Required values start empty: nothing is assumed.',
        inputs=[], outputs=[port('hub', 'hub')],
        defaults={'mass_kg': None, 'inertia_kg_m2': None, 'cm_downwind_m': 0.0, 'precone_deg': 0.0}),
    'nacelle': dict(
        family='specific', category='OpenFAST structure', label='Nacelle & shaft',
        description='Nacelle mass and yaw inertia, centre of mass from the tower top, rotor overhang, shaft tilt and tower-top-to-shaft height.',
        inputs=[], outputs=[port('nacelle', 'nacelle')],
        defaults={'mass_kg': None, 'yaw_inertia_kg_m2': None, 'overhang_m': None, 'shaft_tilt_deg': 0.0, 'tower_top_to_shaft_m': None,
                  'cm_downwind_m': 0.0, 'cm_lateral_m': 0.0, 'cm_up_m': 0.0, 'drivetrain_stiffness_nm_rad': None,
                  'drivetrain_damping_nms_rad': 0.0, 'generator_inertia_kg_m2': None, 'gearbox_ratio': 1.0}),
    'tower': dict(
        family='specific', category='OpenFAST structure', label='Tower',
        description='Tubular steel tower from diameters and wall (mass and stiffness follow from the material), or a table of mass and bending stiffness over the height. Clamped at the base, or on a foundation: lateral and rocking springs, or a pile embedded in a Winkler soil.',
        inputs=[], outputs=[port('tower', 'tower')],
        defaults={'shape': 'tubular', 'height_m': None, 'base_height_m': 0.0, 'base_diameter_m': None, 'top_diameter_m': None,
                  'wall_thickness_m': None, 'youngs_modulus_pa': 2.1e11, 'density_kg_m3': 7850.0, 'damping_pct': 1.0, 'stations': [],
                  'foundation': None}),
    'drone_motor': dict(
        family='specific', category='Drone', label='Motor (brushless)',
        description='Brushless DC motor: Kv, winding resistance, no-load current, current limit and mass. K_t = 60 / (2π K_v).',
        inputs=[], outputs=[port('motor', 'motor')],
        defaults={'name': 'motor', 'kv_rpm_per_v': 920.0, 'resistance_ohm': 0.08, 'no_load_current_a': 0.5, 'max_current_a': 40.0,
                  'mass_kg': 0.06}),
    'drone_battery': dict(
        family='specific', category='Drone', label='Battery',
        description='Battery pack: cells in series, capacity, internal resistance per cell, nominal cell voltage, usable fraction '
                    'of the capacity and mass; leave the mass empty and give the specific energy (Wh/kg) to make the mass follow '
                    'the capacity (for sizing and optimisation). discharge: three points of the cell discharge curve (full, end of '
                    'the exponential zone, end of the nominal zone; Tremblay et al. 2007 model) and the cut-off voltage; empty for '
                    'a constant voltage.',
        inputs=[], outputs=[port('battery', 'battery')],
        defaults={'name': 'battery', 'cells': 4, 'capacity_mah': 5000.0, 'cell_resistance_ohm': 0.004, 'cell_voltage_v': 3.7,
                  'usable_fraction': 0.8, 'mass_kg': 0.5, 'specific_energy_wh_kg': None,
                  # illustrative LiPo cell curve (Tremblay et al. 2007 model): replace the points with the cell's datasheet
                  'discharge': {'full_v': 4.2, 'exp_v': 4.0, 'exp_fraction': 0.05, 'nom_v': 3.6, 'nom_fraction': 0.85,
                                'rate_c': 0.2, 'cutoff_v': 3.3}}),
    'multirotor': dict(
        family='specific', category='Drone', label='Multirotor vehicle',
        description='Rotor layout (single, coaxial, quad, hexa, octo in X or +, Y6, X8), arm length, masses, body drag area, '
                    'avionics power and ESC efficiency; inertia estimated from the layout when not given.',
        inputs=[port('motor', 'motor'), port('battery', 'battery')],
        outputs=[port('vehicle', 'vehicle'), port('table', 'table'), port('values', 'record')],
        defaults={'configuration': 'quad_x', 'arm_length_m': 0.225, 'frame_mass_kg': 0.45, 'payload_kg': 0.2,
                  'propeller_mass_kg': 0.012, 'drag_area_m2': 0.02, 'avionics_power_w': 5.0, 'esc_efficiency': 0.95,
                  # illustrative roll-wrapped carbon tube: replace with the arm's data (empty: no arm vibration check)
                  'arm_tube': {'outer_diameter_m': 0.016, 'wall_m': 0.001, 'E_pa': 70e9, 'density_kg_m3': 1600.0},
                  'inertia_kg_m2': None}),
    'drone_performance': dict(
        family='specific', category='Drone', label='Drone performance',
        description='Hover and trimmed forward flight with the propeller of the rotor block: rotor speed, throttle, power, '
                    'battery current, endurance and range against speed; thrust-to-weight, figure of merit, control '
                    'allocation and the roll, pitch and yaw authority at hover; the available control authority index (Du et al. 2015) '
                    'of the intact vehicle and with each rotor stopped; the hover noise at 10 m (tones by Formulation 1A, broadband '
                    'self-noise by Brooks–Pope–Marcolini).',
        inputs=[port('vehicle', 'vehicle'), port('spec', 'rotor_spec')],
        outputs=[port('table', 'table'), port('values', 'record'), port('allocation', 'table'), port('failures', 'table')],
        defaults={'speeds_m_s': [0.0, 2.0, 4.0, 6.0, 8.0, 10.0, 12.0, 14.0, 16.0]}),
    'drone_mission': dict(
        family='specific', category='Drone', label='Drone mission',
        description='Energy over a mission of segments — climb (height, rate), cruise (airspeed, distance or duration, headwind), '
                    'hover (duration), descent (height, rate), drop (payload mass) — each at its trimmed operating point: charge '
                    'drawn, state of charge, time, distance and the reserve left at landing, with the throttle and motor-current '
                    'limits.',
        inputs=[port('vehicle', 'vehicle'), port('spec', 'rotor_spec')],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'segments': [{'kind': 'climb', 'height_m': 40.0, 'rate_m_s': 2.5},
                               {'kind': 'cruise', 'speed_m_s': 10.0, 'distance_m': 2000.0, 'headwind_m_s': 3.0},
                               {'kind': 'hover', 'duration_s': 30.0},
                               {'kind': 'drop', 'mass_kg': 0.2},
                               {'kind': 'cruise', 'speed_m_s': 10.0, 'distance_m': 2000.0, 'headwind_m_s': -3.0},
                               {'kind': 'descent', 'height_m': 40.0, 'rate_m_s': 1.0}],
                  'reserve_pct': 20.0}),
    'quadplane': dict(
        family='specific', category='Drone', label='Fixed-wing VTOL (quadplane)',
        description='Lift + cruise VTOL: the multirotor lifts it, a wing carries it in cruise with a pusher propeller and the lift '
                    'rotors stopped. Parabolic drag polar from C_D0, Oswald factor and aspect ratio; stall speed from C_L,max; '
                    'cruise power, endurance and range against speed, hover with the wing on board, and the range of a mission with '
                    'hover, two transitions and a reserve, compared with the multirotor alone.',
        inputs=[port('vehicle', 'vehicle'), port('spec', 'rotor_spec')],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'span_m': 2.0, 'area_m2': 0.4, 'cd0': 0.03, 'oswald': 0.8, 'cl_max': 1.3, 'stopped_rotor_drag_area_m2': 0.004,
                  'wing_mass_kg': 0.6, 'pusher_mass_kg': 0.15, 'propeller_efficiency': 0.7, 'motor_efficiency': 0.85,
                  'transition_s': 15.0, 'hover_s': 60.0, 'reserve_pct': 20.0, 'speeds_m_s': None}),
    'propeller_noise': dict(
        family='specific', category='Drone', label='Propeller noise',
        description='Noise of an air propeller at its operating point over the directions at a distance: tones from the blade '
                    'thickness and loads (Formulation 1A of Farassat) and the broadband self-noise of the blade sections (Brooks–Pope–'
                    'Marcolini), overall and A-weighted. trailing_edge_thickness_pct adds the bluntness noise; tripped for a turbulent '
                    'boundary layer from the leading edge.',
        inputs=[port('spec', 'rotor_spec')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'distance_m': 10.0, 'harmonics': 10, 'trailing_edge_thickness_pct': 0.0, 'tripped': False}),
    'flight_controller': dict(
        family='specific', category='Drone', label='Flight controller',
        description='Multirotor cascade: position → velocity (PI) → attitude (P) → body rate (PID) → mixer with yaw-first '
                    'desaturation, altitude PID → collective thrust. Gains from loop bandwidths (Hz) and the vehicle inertia; reports '
                    'the rate-loop crossover, phase and gain margins. Mode attitude takes roll_ref and pitch_ref instead of a position. '
                    'architecture lqr: full-state LQR on the hover model with integral action, Bryson weights from lqr_goals and '
                    'one tuning knob (0 gentle … 1 aggressive); reports closed-loop damping and the loop margins of every input.',
        inputs=[port('vehicle', 'vehicle'), port('spec', 'rotor_spec'), port('dynamics', 'dynamics', True)],
        outputs=[port('dynamics', 'dynamics'), port('values', 'record')],
        defaults={'architecture': 'cascade', 'mode': 'position', 'goals': {'rate_bandwidth_hz': 3.0, 'attitude_bandwidth_hz': 1.2, 'velocity_bandwidth_hz': 0.4,
                                                'position_bandwidth_hz': 0.12, 'altitude_bandwidth_hz': 0.5, 'yaw_rate_bandwidth_hz': 1.5},
                  'max_tilt_deg': 30.0, 'max_rate_deg_s': 220.0, 'max_speed_m_s': 10.0, 'motor_time_constant_s': 0.03,
                  'control_period_s': 0.004,
                  'lqr_goals': {'position_error_m': 0.5, 'velocity_m_s': 2.0, 'tilt_deg': 15.0, 'yaw_error_deg': 10.0,
                                'rate_deg_s': 90.0, 'thrust_fraction': 0.3, 'moment_fraction': 0.4, 'integral_time_s': 3.0,
                                'tuning': 0.5},
                  'max_position_error_m': 2.0}),
    'multirotor_dynamics': dict(
        family='specific', category='Drone', label='Multirotor flight dynamics',
        description='6-DOF multirotor plant for the control simulation: rigid body, motor speed lag, propeller map, body drag with '
                    'wind. Reads motor_<i> throttles and wind_north/east/down; writes position, attitude, rates and rotor speeds.',
        inputs=[port('vehicle', 'vehicle'), port('spec', 'rotor_spec'), port('dynamics', 'dynamics', True)],
        outputs=[port('dynamics', 'dynamics')],
        defaults={'initial_altitude_m': 10.0, 'initial_yaw_deg': 0.0, 'motor_time_constant_s': 0.03, 'substeps': 2}),
    'blade_structure': dict(
        family='specific', category='OpenFAST structure', label='Blade structure',
        description='Mass per length and flap/edge bending stiffness along the span (0 = root, 1 = tip), tip mass and damping. Optional columns for the '
                    '3-D beam: structural_twist_deg, axial_stiffness_n, torsional_stiffness_nm2, edge/flap_shear_stiffness_n, torsional/flap/edge_inertia_kg_m '
                    '(about the centre of mass), cm_offset_m (chordwise).',
        inputs=[], outputs=[port('blade', 'blade')],
        defaults={'stations': [], 'tip_mass_kg': 0.0, 'flap_damping_pct': 1.0, 'edge_damping_pct': 1.0}),
    'openfast_rotor_case': dict(
        family='specific', category='OpenFAST', label='OpenFAST case from rotor',
        description='Writes an OpenFAST case from the connected horizontal-axis rotor and its operating point. With only the rotor it is rigid '
                    '(Simplified ElastoDyn); connect hub, nacelle, tower and blade structure for a flexible ElastoDyn model at prescribed rotor speed. '
                    'Airfoil tables are Nova\'s own polars. Connect a control chain (kω² torque law, PI pitch, wind source) to free the '
                    'rotor speed: ServoDyn then runs the same controller compiled as a Nova DISCON library. Also emits Nova\'s BEMT result '
                    '(and the computed modal frequencies) as a reference.',
        inputs=[port('spec', 'rotor_spec'), port('hub', 'hub', True), port('nacelle', 'nacelle', True), port('tower', 'tower', True),
                port('blade', 'blade', True), port('dynamics', 'dynamics', True)],
        outputs=[port('case', 'openfast_case'), port('reference', 'record')],
        defaults={'duration_s': 10.0, 'dt_s': 0.02, 'hub_height_m': None, 'overhang_m': None, 'shaft_tilt_deg': 0.0,
                  'precone_deg': 0.0, 'flap_dof': True, 'edge_dof': True, 'tower_fa_dof': True, 'tower_ss_dof': True,
                  'timeout_seconds': 600.0}),
    'openfast_run': dict(
        family='specific', category='OpenFAST', label='OpenFAST run',
        description='Runs the case with the OpenFAST executable configured in Settings → Integrations, then reduces every channel to '
                    'statistics over the window from start_time_s. The named statistics feed constraints and reports.',
        inputs=[port('case', 'openfast_case')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'integration_id': '', 'start_time_s': 0.0,
                  'statistics': [{'channel': 'GenPwr', 'stat': 'mean', 'name': 'gen_power_kw', 'unit': 'kW'}]}),
    'openfast_linearization': dict(
        family='specific', category='OpenFAST', label='OpenFAST linearisation',
        description='Structural linearisation of a flexible ElastoDyn case (aerodynamics, control and gravity off, prescribed rotor speed) '
                    'over one revolution, then multi-blade coordinates (MBC3): fixed-frame frequencies and damping. Connect a coupled '
                    'Campbell diagram to compare Nova and OpenFAST mode by mode.',
        inputs=[port('case', 'openfast_case'), port('modal', 'modal', True)],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'integration_id': '', 'rpm': None, 'azimuths': 12, 'settle_time_s': 5.0, 'blades': 3}),
    # ------------------------------------------------------------ structural dynamics (no aerodynamics)
    'blade_layup': dict(
        family='specific', category='Structural dynamics', label='Blade layup (2-D sections)',
        description='Blade structure from the connected rotor (chord, twist, airfoil) and a layup. construction "composite": a material '
                    'library and laminates ply by ply (material, thickness, angle, count) placed as components — shell, spar caps, '
                    'leading- and trailing-edge reinforcements, sandwich cores or any region — on the upper/lower surface over chordwise '
                    'and spanwise intervals, with spanwise tables for positions, widths and thickness scales, and shear webs with their own '
                    'laminate and position. "thin_wall": one shell, one spar cap and isotropic webs. Thin-walled '
                    'section properties (mass, EA, principal EI, multi-cell GJ, GA, inertias, centre-of-mass offset, structural twist) feed the '
                    'modal, Campbell and flexible-performance blocks; the layup feeds the CalculiX shell model.',
        inputs=[port('spec', 'rotor_spec')],
        outputs=[port('blade', 'blade'), port('layup', 'layup'), port('table', 'table'), port('values', 'record')],
        defaults={'construction': 'thin_wall', 'solid': {'E_pa': 8.0e9, 'G_pa': 3.0e9, 'density_kg_m3': 1360.0},
                  'airfoil': 'auto', 'stations': 11, 'pitch_axis': 0.25, 'root_cylinder_fraction': 0.0, 'transition_fraction': 0.15,
                  'root_diameter_m': None, 'tip_mass_kg': 0.0, 'flap_damping_pct': 1.0, 'edge_damping_pct': 1.0,
                  'shell': {'E_pa': 2.0e10, 'G_pa': 4.0e9, 'density_kg_m3': 1900.0, 'thickness_m': 0.004},
                  'spar_cap': {'E_pa': 4.0e10, 'G_pa': 4.0e9, 'density_kg_m3': 1950.0, 'thickness_m': 0.02, 'tip_thickness_m': 0.004,
                               'centre': 0.3, 'width': 0.2},
                  'webs': [{'E_pa': 1.0e10, 'G_pa': 4.0e9, 'density_kg_m3': 1900.0, 'thickness_m': 0.008, 'position': 0.2},
                           {'E_pa': 1.0e10, 'G_pa': 4.0e9, 'density_kg_m3': 1900.0, 'thickness_m': 0.008, 'position': 0.4}],
                  **default_composite()}),
    'blade_strength': dict(
        family='specific', category='Structural dynamics', label='Blade strength & deflection',
        description='Static design check of the blade: factored operating loads (BEMT at the connected operating point, weight, '
                    'centrifugal tension) and parked extreme-wind loads; spanwise flap and edge moments, outer-fibre strains against '
                    'the characteristic limits with γ_m (reserve factor), tip deflection and tower clearance. With a composite layup also '
                    'Tsai–Wu first-ply failure all around the sections and buckling of the panels between the shear webs; reserve_factor '
                    'is the lowest of all. For constraints such as reserve_factor ≥ 1 and tower_clearance_m ≥ 0.',
        inputs=[port('spec', 'rotor_spec'), port('blade', 'blade'), port('layup', 'layup')],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'cases': ['operating', 'parked'], 'gamma_f': 1.35, 'gamma_m': 2.2, 'strain_limit_tension': 0.0157,
                  'strain_limit_compression': 0.011, 'extreme_wind_m_s': 50.0, 'parked_drag_coefficient': 1.5, 'unloaded_clearance_m': None}),
    'calculix_blade_modes': dict(
        family='specific', category='Structural dynamics', label='Blade shell modes (CalculiX)',
        description='3-D shell finite-element model of the blade from the layup (S4 shells, webs, clamped root), natural frequencies with the '
                    'CalculiX executable configured in Settings → Integrations. Connect the beam modes to pair them by frequency.',
        inputs=[port('layup', 'layup'), port('modal', 'modal', True)],
        outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'integration_id': '', 'modes': 10, 'span_elements': 30, 'perimeter_points': 48, 'timeout_seconds': 900.0}),
    'point_mass': dict(
        family='specific', category='Structural dynamics', label='Point mass',
        description='Concentrated mass and/or rotary inertia at a position along the blade or tower (0 = clamped end, 1 = free end). '
                    'Chain several attachment blocks: each appends its item to the list received upstream.',
        inputs=[port('attachments', 'attachment', True)], outputs=[port('attachments', 'attachment')],
        defaults={'target': 'blade', 'position': 1.0, 'mass_kg': 0.0, 'inertia_kg_m2': 0.0, 'direction': 'both'}),
    'spring_damper': dict(
        family='specific', category='Structural dynamics', label='Spring & damper',
        description='Grounded translational and/or rotational spring and viscous damper at a position along the blade or tower '
                    '(e.g. guy wires, tuned dampers, foundation). Any non-zero damper switches the solution to damped modes.',
        inputs=[port('attachments', 'attachment', True)], outputs=[port('attachments', 'attachment')],
        defaults={'target': 'tower', 'position': 1.0, 'stiffness_n_m': 0.0, 'damping_ns_m': 0.0, 'rotational_stiffness_nm_rad': 0.0,
                  'rotational_damping_nms_rad': 0.0, 'direction': 'both'}),
    'blade_modes': dict(
        family='specific', category='Structural dynamics', label='Blade modes (clamped)',
        description='Natural frequencies and coupled mode shapes (flap, edge, torsion) of the non-rotating blade clamped at the root, 3-D beam. '
                    'Length from the connected rotor (tip − hub radius) or length_m.',
        inputs=[port('blade', 'blade'), port('spec', 'rotor_spec', True), port('attachments', 'attachment', True)],
        outputs=[port('table', 'table'), port('values', 'record'), port('modal', 'modal')],
        defaults={'length_m': None, 'flap_modes': 3, 'edge_modes': 2, 'torsion_modes': 1, 'use_aerodynamic_twist': True}),
    'rotating_blade_modes': dict(
        family='specific', category='Structural dynamics', label='Blade modes (rotating)',
        description='Blade modes at a rotor speed: centrifugal stiffening, spin softening, Coriolis and propeller-moment terms (3-D beam). '
                    'rpm empty = operating speed of the connected rotor.',
        inputs=[port('blade', 'blade'), port('spec', 'rotor_spec', True), port('attachments', 'attachment', True)],
        outputs=[port('table', 'table'), port('values', 'record'), port('modal', 'modal')],
        defaults={'length_m': None, 'rpm': None, 'flap_modes': 3, 'edge_modes': 2, 'torsion_modes': 1, 'use_aerodynamic_twist': True}),
    'tower_modes': dict(
        family='specific', category='Structural dynamics', label='Tower modes',
        description='Fore-aft, side-to-side and torsion modes of the tower, clamped or on the foundation of the Tower block (3-D beam), with the nacelle (offset centre of mass, '
                    'yaw inertia) and the parked rotor as rigid bodies at the top, or top_mass_kg and top_inertia_kg_m2.',
        inputs=[port('tower', 'tower'), port('nacelle', 'nacelle', True), port('hub', 'hub', True), port('blade', 'blade', True),
                port('spec', 'rotor_spec', True), port('attachments', 'attachment', True)],
        outputs=[port('table', 'table'), port('values', 'record'), port('modal', 'modal')],
        defaults={'modes': 2, 'torsion_modes': 1, 'top_mass_kg': None, 'top_inertia_kg_m2': 0.0}),
    'campbell': dict(
        family='specific', category='Structural dynamics', label='Campbell diagram',
        description='Blade (rotating frame) and tower frequencies against rotor speed with the 1P, BP, 2BP excitation lines (or your '
                    'harmonics), crossings and the smallest margin at the operating speed. Modes are tracked between speeds by MAC. '
                    'coupling "mbc" couples rotor and tower in multi-blade coordinates (fixed frame: collective, backward and forward '
                    'whirl); it needs the tower and nacelle blocks and three or more blades. With a drivetrain stiffness in the nacelle '
                    'block the shaft torsion is a degree of freedom (brake: generator held, as in a parked eigenanalysis).',
        inputs=[port('blade', 'blade'), port('spec', 'rotor_spec'), port('tower', 'tower', True), port('nacelle', 'nacelle', True),
                port('hub', 'hub', True), port('attachments', 'attachment', True)],
        outputs=[port('table', 'table'), port('values', 'record'), port('modal', 'modal')],
        defaults={'rpm_min': 0.0, 'rpm_max': None, 'points': 31, 'operating_rpm': None, 'flap_modes': 2, 'edge_modes': 1,
                  'torsion_modes': 0, 'tower_modes': 2, 'tower_torsion_modes': 0, 'harmonics': [], 'use_aerodynamic_twist': True,
                  'top_mass_kg': None, 'top_inertia_kg_m2': 0.0, 'coupling': 'none', 'drivetrain': 'flexible', 'brake': False}),
    # ------------------------------------------------------------ control and co-simulation
    'control_source': dict(
        family='general', category='Control', label='Signal source',
        description='Writes a named signal: constant, step, ramp, sine or time table (e.g. a wind-speed history). Control blocks chain '
                    'through their dynamics port; signals connect them by name.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'output': 'wind_speed', 'kind': 'step', 'value': 8.0, 'amplitude': 2.0, 'time': 10.0, 'end_time': None,
                  'frequency_hz': 0.1, 'phase': 0.0, 'times': [], 'values': []}),
    'pid_controller': dict(
        family='general', category='Control', label='PI / PID controller',
        description='u = offset + g·(kp e + ki ∫e + kd ė) with e = setpoint − measurement (or reversed), output limits with anti-windup, '
                    'derivative filter and an optional gain-scheduling signal g. Setpoint is a number or a signal name.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'output': 'pitch', 'measurement': 'rotor_speed', 'setpoint': 10.0, 'kp': 1.0, 'ki': 0.1, 'kd': 0.0,
                  'derivative_filter_s': 0.0, 'min': 0.0, 'max': 30.0, 'gain_signal': None, 'reverse': True, 'offset': 0.0}),
    'torque_law': dict(
        family='specific', category='Control', label='Torque law kω²',
        description='Generator torque on the low-speed shaft T = k ω² from a speed signal, capped at rated torque; k from the connected '
                    'rotor\'s Cp_max and λ_opt when empty.',
        inputs=[port('dynamics', 'dynamics', True), port('spec', 'rotor_spec', True)], outputs=[port('dynamics', 'dynamics'), port('values', 'record')],
        defaults={'input': 'rotor_speed', 'output': 'gen_torque', 'k': None, 'rated_torque_nm': None}),
    'pitch_schedule': dict(
        family='general', category='Control', label='Schedule / lookup',
        description='Piecewise-linear table from one named signal to another: pitch against wind speed, controller gain against pitch '
                    '(gain scheduling), or any static map.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'input': 'pitch', 'output': 'pitch_gain', 'breakpoints': [0.0, 10.0, 20.0, 30.0], 'values': [1.0, 0.6, 0.4, 0.3]}),
    'transfer_function': dict(
        family='general', category='Control', label='Transfer function',
        description='Continuous SISO transfer function (numerator and denominator coefficients in s, highest power first) between two '
                    'named signals, discretised with the bilinear transform.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'input': 'u', 'output': 'y', 'numerator': [1.0], 'denominator': [1.0, 1.0]}),
    'state_space': dict(
        family='general', category='Control', label='State space',
        description='Continuous model ẋ = Ax + Bu, y = Cx + Du with named input and output signals, discretised with the bilinear transform.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'inputs': ['u'], 'outputs': ['y'], 'A': [[-1.0]], 'B': [[1.0]], 'C': [[1.0]], 'D': [[0.0]], 'initial_state': None}),
    'fmu_model': dict(
        family='general', category='Control', label='FMU (co-simulation)',
        description='FMI 2.0 co-simulation FMU (e.g. exported from OpenModelica) stepped with the simulation; maps Nova signal names to '
                    'FMU inputs and outputs and sets parameters. Needs the optional FMPy package.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'path': '', 'inputs': {}, 'outputs': {}, 'parameters': {}}),
    'rotor_dynamics': dict(
        family='specific', category='Control', label='Rotor–drivetrain plant',
        description='One-degree-of-freedom rotor and drivetrain: aerodynamic torque and thrust from a Cp(λ, β), C_T(λ, β) table computed '
                    'with Nova\'s BEMT, generator torque through the gearbox. Signal names are configurable.',
        inputs=[port('dynamics', 'dynamics', True), port('spec', 'rotor_spec'), port('blade', 'blade', True), port('hub', 'hub', True)],
        outputs=[port('dynamics', 'dynamics'), port('values', 'record')],
        defaults={'inertia_kg_m2': None, 'generator_inertia_kg_m2': 0.0, 'gearbox_ratio': 1.0, 'generator_efficiency': 1.0,
                  'friction_nms': 0.0, 'initial_rpm': None, 'tsr_grid': None, 'pitch_grid': None, 'substeps': 4, 'wind': 'wind_speed',
                  'generator_torque': 'gen_torque', 'pitch': 'pitch', 'speed': 'rotor_speed', 'aero_torque': 'aero_torque',
                  'power': 'power', 'thrust': 'thrust', 'tsr': 'tsr'}),
    'turbine_dynamics': dict(
        family='specific', category='Control', label='Turbine dynamics (aeroelastic)',
        description='Time-domain aeroelastic HAWT from the connected rotor and structure: rotor–tower modes, rotor-speed degree of '
                    'freedom, BEMT per element with structural velocities and Øye dynamic inflow, shear, collective pitch, yaw '
                    'misalignment (skewed wake), tower shadow and Øye dynamic stall. Reads the wind, generator-torque, pitch and '
                    '(optionally) yaw-misalignment signals; writes rotor speed, power, thrust, tower-top motion, tip deflection and '
                    'root flap moment.',
        inputs=[port('dynamics', 'dynamics', True), port('spec', 'rotor_spec'), port('blade', 'blade'), port('tower', 'tower', True),
                port('nacelle', 'nacelle', True), port('hub', 'hub', True)],
        outputs=[port('dynamics', 'dynamics')],
        defaults={'rpm_ref': None, 'initial_rpm': None, 'fixed_rpm': None, 'hub_height_m': None, 'shear_exponent': 0.0, 'dynamic_inflow': True,
                  'generator_inertia_kg_m2': 0.0, 'gearbox_ratio': 1.0, 'generator_efficiency': 1.0, 'max_step_s': 0.02,
                  'tower_shadow': True, 'tower_diameter_m': None, 'dynamic_stall': True, 'yaw_misalignment_deg': 0.0, 'yaw': 'yaw_misalignment',
                  'wind': 'wind_speed', 'generator_torque': 'gen_torque', 'pitch': 'pitch', 'speed': 'rotor_speed', 'power': 'power',
                  'aero_power': 'aero_power', 'thrust': 'thrust', 'tower_top_fa': 'tower_top_fa', 'tower_top_ss': 'tower_top_ss',
                  'tip_flap': 'tip_flap', 'root_flap_moment': 'root_flap_moment', 'tsr': 'tsr',
                  'tower_top_fa_velocity': 'tower_top_fa_velocity', 'tower_top_fa_acceleration': 'tower_top_fa_acceleration'}),
    'sensor': dict(
        family='general', category='Control', label='Sensor',
        description='Measurement of a signal as the controller sees it: bandwidth (first-order lag), delay, gain error, bias, drift, '
                    'Gaussian noise, resolution, range, sample rate and an optional failure (stuck, zero, offset) from a given time. Presets '
                    'for the rotor-speed encoder, generator speed, pitch encoder, nacelle anemometer, tower accelerometer, blade-root '
                    'strain gauge and power meter; set fields override the preset.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'preset': 'rotor_speed_encoder', 'input': None, 'output': None, 'gain': None, 'bias': None, 'drift_per_s': None,
                  'noise_std': None, 'time_constant_s': None, 'delay_s': None, 'sample_rate_hz': None, 'resolution': None, 'min': None,
                  'max': None, 'seed': 0, 'failure': None}),
    'actuator': dict(
        family='general', category='Control', label='Actuator',
        description='From a command to the applied value: ideal, first-order lag or second-order dynamics with rate and position limits '
                    'and a delay (pitch drive, generator torque converter, yaw drive).',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'input': 'pitch_command', 'output': 'pitch', 'kind': 'second_order', 'time_constant_s': 0.1, 'frequency_hz': 1.6,
                  'damping': 0.8, 'rate_limit': 8.0, 'min': 0.0, 'max': 90.0, 'delay_s': 0.0, 'initial': None}),
    'signal_filter': dict(
        family='general', category='Control', label='Filter',
        description='Low-pass (first or second order), high-pass, band-pass or notch filter between two signals (e.g. a notch at the '
                    'tower frequency on the measured rotor speed), discretised with the bilinear transform.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'input': 'rotor_speed_measured', 'output': 'rotor_speed_filtered', 'kind': 'lowpass2', 'frequency_hz': 1.0,
                  'damping': 0.7, 'notch_damping': 0.01}),
    'turbine_linear_model': dict(
        family='specific', category='Control', label='Linear turbine model',
        description='Linear models of the turbine for control design at a list of wind speeds: steady operating point (optimal λ below '
                    'rated, rated speed and power with pitch above), rotor speed, first fore-aft tower mode with aerodynamic damping, '
                    'pitch and torque actuators. Aerodynamic derivatives from the BEMT Cp(λ, β), C_T(λ, β).',
        inputs=[port('spec', 'rotor_spec'), port('blade', 'blade', True), port('tower', 'tower', True), port('nacelle', 'nacelle', True),
                port('hub', 'hub', True)],
        outputs=[port('model', 'linear_model'), port('table', 'table'), port('values', 'record')],
        defaults={'wind_speeds': [6.0, 8.0, 10.0, 12.0, 14.0, 17.0, 20.0, 24.0], 'rated_power_w': None, 'rated_rpm': None, 'min_rpm': 0.0,
                  'fine_pitch_deg': 0.0, 'region': 'all', 'controls': ['pitch', 'torque'], 'torque_law': None,
                  'pitch_actuator': {'kind': 'first_order', 'time_constant_s': 0.1}, 'torque_actuator': {'kind': 'ideal'},
                  'include_tower': True, 'tower_frequency_hz': None, 'tower_modal_mass_kg': None, 'tower_damping_pct': None,
                  'inertia_kg_m2': None, 'generator_inertia_kg_m2': 0.0, 'gearbox_ratio': 1.0, 'generator_efficiency': 1.0,
                  'tsr_grid': None, 'pitch_grid': None}),
    'lqr_controller': dict(
        family='general', category='Control', label='LQR / LQG controller',
        description='Linear-quadratic regulator on the connected linear model (or your A, B, C, D): weights on states and inputs (numbers '
                    'or Bryson maxima {"max": value}), optional weights on the input rates (actuator speed, e.g. pitch rate) and rate limits, optional integral action on outputs, full-state feedback or a Kalman observer on '
                    'the measured outputs (LQG, optional wind-speed estimate). With several model points the gains are scheduled on a '
                    'signal. Simple tuning (tuning_mode goal): one knob from smooth to tight and the allowed speed error, pitch excursion and torque '
                    'deviation give the weights. When the chain holds the plant, the response to an IEC gust is previewed against the '
                    'controllers it replaces. Upstream controllers commanding the same signals (e.g. a PI pitch loop) are replaced in the chain. '
                    'Emits the controller as a control element, the gains, the closed-loop poles and the preview.',
        inputs=[port('dynamics', 'dynamics', True), port('model', 'linear_model', True)],
        outputs=[port('dynamics', 'dynamics'), port('table', 'table'), port('values', 'record')],
        defaults={'feedback': 'kalman', 'state_weights': {'rotor_speed': {'max': 0.05}},
                  'input_weights': {'pitch_command': {'max': 2.0}, 'torque_command': {'max': 1.0e5}},
                  'integral_outputs': ['rotor_speed'], 'integral_weights': {'rotor_speed': {'max': 0.02}},
                  'measured_outputs': ['rotor_speed', 'pitch'], 'measurement_noise': {'rotor_speed': 1.0e-4, 'pitch': 1.0e-3},
                  'measurement_signals': {}, 'state_signals': {}, 'command_signals': {}, 'wind_intensity': 1.0, 'state_noise': None,
                  'estimate_wind': True, 'estimate_signals': {'wind_speed': 'wind_estimate'},
                  'input_rate_weights': None, 'rate_limits': {'pitch_command': 8.0},
                  'limits': {'pitch_command': [0.0, 90.0], 'torque_command': [0.0, None]}, 'schedule_signal': 'wind_estimate',
                  'A': None, 'B': None, 'C': None, 'D': None, 'Bw': None, 'x0': None, 'u0': None, 'y0': None,
                  'states': None, 'inputs': None, 'outputs': None, 'tuning_mode': 'goal',
                  'goal': {'tuning': 0.5, 'speed_error_rpm': 0.5, 'pitch_excursion_deg': 2.0, 'torque_deviation_pct': 10.0,
                           'pitch_rate_deg_s': 8.0, 'tower_damping': 'medium'},
                  'preview': {'enabled': True, 'wind_speed_m_s': None, 'duration_s': 30.0, 'dt_s': 0.02, 'gust_start_s': 5.0},
                  'replace_upstream': True}),
    'abl_wind': dict(
        family='specific', category='Control', label='ABL wind field',
        description='Atmospheric boundary-layer inflow for dynamic simulations: mean profile (power law, logarithmic or Monin–Obukhov '
                    'with stability class or Obukhov length), wind veer, 3-D turbulence (IEC Kaimal spectra and coherence, Veers method; '
                    'NTM/ETM turbulence class or a given intensity) and the IEC extreme operating gust. The aeroelastic turbine samples '
                    'the field at every blade element; the hub-height and rotor-averaged speeds are signals.',
        inputs=[port('dynamics', 'dynamics', True), port('spec', 'rotor_spec', True), port('tower', 'tower', True), port('nacelle', 'nacelle', True)],
        outputs=[port('dynamics', 'dynamics'), port('table', 'table'), port('values', 'record')],
        defaults={'hub_speed_m_s': 12.0, 'hub_height_m': None, 'width_m': None, 'profile': 'power', 'alpha': 0.2, 'z0_m': 0.03,
                  'stability': 'neutral', 'veer_deg_per_m': 0.0, 'turbulence': 'NTM', 'turbulence_class': 'B', 'turbulence_intensity': None,
                  'average_speed_m_s': None, 'grid_points': 9, 'duration_s': 600.0, 'dt_s': 0.1, 'seed': 1, 'components': 3, 'gust': None,
                  'output': 'wind_speed', 'rotor_average_output': 'rotor_wind'}),
    'lidar': dict(
        family='specific', category='Control', label='Nacelle LiDAR',
        description='Preview wind measurement from the ABL wind field upstream of the rotor (frozen turbulence): range gate, beams on a '
                    'cone, line-of-sight reconstruction. Chain a Sensor after it for noise, sample rate and availability.',
        inputs=[port('dynamics', 'dynamics', True)], outputs=[port('dynamics', 'dynamics')],
        defaults={'output': 'lidar_wind', 'distance_m': 80.0, 'cone_half_angle_deg': 15.0, 'range_gate_m': 30.0, 'beams': 4}),
    'load_cases': dict(
        family='specific', category='Control', label='Design load cases',
        description='IEC-style design load cases on the connected control chain (which must contain an ABL wind field): each case runs '
                    'every wind speed and turbulence seed (NTM fatigue as DLC 1.1/1.2, ETM as 1.3; operation parked or idling with EWM '
                    'turbulence, pitch_deg and yaw_misalignment_deg as 6.x; kind extrapolation as 1.1: 50-year return level of the '
                    'maxima from the peak statistics of every wind speed). Fatigue cases '
                    'give Weibull-weighted lifetime damage-equivalent loads (<signal>_lifetime_del) and the dynamic AEP; ultimate cases '
                    'the factored extremes (<signal>_design_max/min). For constraints and the optimisers (keep cases small: every '
                    'candidate re-runs them).',
        inputs=[port('dynamics', 'dynamics')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'cases': [{'name': 'DLC 1.2 fatigue', 'kind': 'fatigue', 'wind_speeds': [6.0, 10.0, 14.0, 18.0, 22.0], 'seeds': 1,
                             'turbulence': 'NTM'},
                            {'name': 'DLC 1.3 extreme turbulence', 'kind': 'ultimate', 'wind_speeds': [12.0, 18.0], 'seeds': 1,
                             'turbulence': 'ETM', 'safety_factor': 1.35}],
                  'weibull': {'mean_speed_m_s': 8.5, 'shape': 2.0, 'scale_m_s': None}, 'fatigue': {'root_flap_moment': 10.0},
                  'extremes': ['root_flap_moment', 'tower_top_fa', 'tip_flap'], 'power_signal': 'power', 'equivalent_frequency_hz': 1.0,
                  'duration_s': 120.0, 'dt_s': 0.02, 'transient_s': 20.0, 'initial': {}, 'initial_schedule': {}, 'initial_rpm_schedule': None,
                  'max_simulations': 60, 'return_period_years': 50.0, 'store_histories': True, 'history_points': 800}),
    'control_simulation': dict(
        family='general', category='Control', label='Control simulation',
        description='Time-domain simulation of the chained control elements: recorded signals as a time series and, for every signal, '
                    'final, mean, minimum, maximum and standard deviation (from statistics_from_s) for constraints and reports. '
                    'fatigue {signal: Wöhler exponent} adds rainflow damage-equivalent loads <signal>_del; with sn_curves '
                    '{signal: {reference_range, reference_cycles}} also Miner damage and the lifetime damage (occurrence = share of '
                    'the lifetime this case represents).',
        inputs=[port('dynamics', 'dynamics')], outputs=[port('table', 'table'), port('values', 'record')],
        defaults={'duration_s': 60.0, 'dt_s': 0.01, 'initial': {}, 'record': [], 'statistics_from_s': 0.0,
                  'fatigue': {}, 'equivalent_frequency_hz': 1.0, 'sn_curves': {}, 'lifetime_years': 20.0, 'occurrence': 1.0,
                  'availability': 1.0}),
}


def catalog():
    from .constraints import OPERATORS, preset_catalog
    return {
        'types': list(TYPES),
        'blocks': [{'type': key, **copy.deepcopy(spec)} for key, spec in BLOCKS.items()],
        'constraint_presets': preset_catalog(), 'operators': list(OPERATORS),
        'spec_paths': ['geometry.*', 'operating.*', 'fluid.*', 'corrections.*', 'marine.*', 'method', 'section.name'],
        'planform_paths': [f'geometry.chord_cp{i}' for i in range(1, 7)] + [f'geometry.twist_cp{i}' for i in range(1, 7)],
        'block_paths': 'block:<block id>:<setting>.<sub>.<index> (blocks downstream of the optimiser, e.g. '
                       'block:layup:components.2.plies.0.thickness_m)',
    }
