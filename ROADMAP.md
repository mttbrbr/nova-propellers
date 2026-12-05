# Roadmap

Nova is maintained as a solo, part-time portfolio project. Milestones are
release gates, not promises of engineering qualification.

## v0.1.0-alpha.2 — Public Portfolio Alpha

- Apache-2.0 licensing, provenance and dependency review.
- Reproducible Docker startup and dependency locks.
- Backend, frontend, compliance and Compose CI checks.
- Truthful solver roles, maturity labels and limitations.
- Public documentation and original portfolio captures.

## v0.2 — Validation Foundation

- Canonical solver result and unit contract. Initial schema `1.0` implemented.
- Versioned API boundary.
- Open reference datasets with provenance and reusable licenses.
- BEMT convergence, polar interpolation and correction qualification. Initial
  convergence contract and supported numerical domain implemented; experimental
  reference qualification remains open.
- Physics invariants, golden cases and acceptance thresholds. Initial internal
  BEMT regression case implemented; experimental thresholds remain open.

Only a solver that passes the declared reference thresholds may move from
`preliminary` to `qualified`.

## v0.3 — Engineering Workflow

- Portable versioned project format.
- Operating-envelope sweeps and performance maps.
- Traceable reports and CSV exports.
- Design comparison, manufacturability checks and constrained optimization.
- Planform shaping beyond chord and twist: user-defined sweep (scimitar
  blades) and canted or swept tips (winglet-like). Today the STL mesh applies
  only a fixed cosmetic offset of 0.035·R·sin(π·span) and no solver accounts
  for sweep, so this needs geometry parameters, mesh support and solver
  treatment (or an explicit "not modelled" warning) together.

## v1.0 and later

- Observable long-running jobs and release qualification.
- Supported local or self-hosted distribution and recovery.
- Accessibility and complete user documentation.
- Authentication and multi-user hosting only if a hosted edition becomes a
  real project goal.

## NOVA architecture implementation

Implemented application foundations:

- Transport-independent geometry/analysis services and shared result contracts.
- Explicit imported polar assets, source retention and sparse-safe interpolation.
- Scientific input validation and convergence-aware optimization.
- Typed DAG validation/execution, immutable template cloning and headless CLI.
- Isolated local workers, cancellation, persisted run history and interruption.
- Stable project revisions, immutable assets/results and transactional `.nova`
  archive transfer including historical assets.
- Guided and editable workflow execution over the same engine; run-specific
  results, diagnostics, CSV/STL export and visible stale-state feedback.
- Desktop API session authentication, bounded startup/logs and graceful shutdown.

Verification completed on the development host: backend scientific/integration
suite, Rust tests/build, frontend lint/build, Chromium journey and frozen-sidecar
workflow smoke test. See `docs/NOVA_IMPLEMENTATION.md` for commands and limits.

Clean Arch and Ubuntu 24.04 package installation and actual desktop-launcher
lifecycle qualification now pass. The repeatable process is documented in
`docs/LINUX_QUALIFICATION.md`; physical graphics/Wayland testing and bit
reproducibility remain separate release concerns. Subsequent phases remain gated:
DUST, broader OpenFAST case qualification, richer validated external cases
and profiling-driven C++ acceleration.
External solver software is independently installed; no implementation is bundled.

### Studies and adapter framework increment

Implemented: bounded one-axis sweeps with case checkpoints, retained failures,
comparisons/CSV/case inspection, queued inverse design using canonical geometry,
and an independent adapter SDK with sequential stages and environment isolation.
The framework-only increment registered no production scientific adapter;
the subsequent user-requested PyWake/OpenFAST work is recorded below.

## PyWake and OpenFAST adapter increment

Implemented optional PyWake NOJ execution with explicit joint probabilities,
OpenFAST ASCII/binary import and execution of self-contained supplied cases.
Both use typed default graphs, isolated jobs, retained artifacts and the
Integrations UI. Real PyWake 2.6.20 and an official OpenFAST binary output were
checked. On 2026-10-21, independently installed OpenFAST 5.0.0 also completed
a shortened official AOC case through source and frozen backends: 101 samples × 30
channels exactly matched direct execution. This verifies one execution path;
controller-dependent cases and physical validation remain separate work.

Next bounded tasks: qualify additional OpenFAST configurations as needed;
extend saved wind-farm cases to portable exchange and suitable project types; evaluate
additional PyWake models/resource datasets only against validated use cases.
Cross-tool coupling, DUST, new native algorithms and C++ migration remain later
work. See `docs/EXTERNAL_INTEGRATIONS.md`.

## Project and simulation coherence increment

Implemented: persistent project/draft/model context, multiple named native
configurations per project, independent revision/save/clone controls, and frozen
execution lineage for analyses, studies and optimization. Project archives retain
configurations and historical references; legacy archives remain importable.
External integrations remain explicitly standalone. See
`docs/PROJECT_SIMULATIONS.md` for scope and verification.

Verification: 75 backend tests, both browser journeys, frontend lint/build and
updated Arch package installation/desktop/runtime checks passed. Ubuntu remains
at the earlier integration increment. Next coherence work can extend project
types and external-case persistence before connecting those cases to projects.

### Shared geometry and command simplification

Shared project geometry has immutable revisions and explicit adoption by selected
simulation configurations. Solver/operating variants reuse the same baseline;
historical results keep their earlier geometry. Legacy configurations/archives
remain compatible, and derived sizing/study/optimization outputs remain distinct
from the baseline reference.

One persistent Save/Run simulation/Cancel control set replaces duplicate native
commands. Project actions groups archive/new/close operations; New and Duplicate
simulation have distinct behavior, dirty transitions are protected, and workflow
customization/block addition/validation/log controls are more compact. External
integrations and the legacy propeller library retain their existing capabilities.

### Project explorer, solver comparisons and portable results

Implemented: searchable native project explorer; strict comparisons of 2–8 saved
solver configurations with frozen source revisions and explicit reference
differences; optional two-axis studies with bounded Cartesian cases, discrete
result matrices and exact-case inspection; `.nova-run` external result archives
with preserved scientific artifacts; persistent external job monitoring and
global cancellation across navigation. Scientific solver algorithms are unchanged.

Saved immutable PyWake cases now retain turbine curves, layout and wind inputs
independently of software, with explicit demonstration metadata, an equal-scale
layout preview and in-session draft retention across workspace changes.

Next: portable external-case exchange and suitable project types, broader OpenFAST case
qualification, optimization-history candidate inspection, then validated resource
models. General multiphysics coupling and native-language migration stay gated
by numerical baselines, profiling and demonstrated user needs.

## Engineering extensions (block-based)

Every capability below is delivered as workflow blocks; when a block needs new inputs, dedicated
input blocks are added (as `point_mass` and `spring_damper` were for structural dynamics).

### Phase 1 — Structural dynamics (done)

- 3-D coupled Timoshenko beam (spectral elements); clamped and rotating blade modes, tower modes, Campbell
  diagram with MAC tracking, margins and crossings, point masses, springs and dampers, template
  `structural_campbell`. See `docs/technical/structural-dynamics.md`.
- Rotor–tower coupled Campbell diagram in multi-blade coordinates (MBC3, collective/BW/FW), template
  `coupled_campbell`.
- OpenFAST linearisation block (ElastoDyn, aerodynamics off, MBC3) with a mode-by-mode comparison; on the
  AOC 15/50 example the first five coupled modes agree within 2.5 %, the second flap within about 7 %.
- Campbell chart, animated mode shapes and participation in the block result panel.
- Mode view with an animated 3-D turbine; Structure workspace (blade, hub, nacelle, tower) with structural runs on a
  chosen aerodynamic run; steady aeroelastic Cp–λ; aeroelastic time-domain turbine driven by the control blocks; the
  same controller in OpenFAST through a Nova DISCON library, compared in closed loop.

### Phase 2 — Performance curves and operating strategy (done)

- *Performance map*: progressive grid refinement around the optimum and a thin-plate RBF response surface
  whose optimum is verified.
- *Cp–λ flexible & sheared*: power-law shear (azimuthal BEMT) and steady flap deflection of the rotating
  3-D beam (cos³β coning). *Operating strategy*: rotor speed from λ and wind speed, limits, rated power,
  schedule. See `docs/technical/performance-strategy.md`.

### Phase 3 — Cost models and multidisciplinary optimisation (done)

- NREL Cost and Scaling Model (2015 mass–cost update, WISDEM coefficients), annual energy, LCOE.
- *Design optimiser* (SLSQP/COBYLA), *Pareto optimiser* (NSGA-II) and *Multi-fidelity optimiser* over any
  quantity computed downstream: every candidate re-runs the downstream blocks. See
  `docs/technical/economics-optimisation.md`.
- Not implemented: Sandia blade cost model (no published model with a licence found) and INNWIND.EU cost
  model (public deliverables without a reuse licence). Decision for the owner.

### Phase 4 — Sections and CalculiX (done, CalculiX run not qualified)

- *Blade layup*: thin-walled sections (NACA or circular root, shell, spar caps, webs; multi-cell torsion)
  producing the blade structure record.
- CalculiX adapter and *Blade shell modes* block (S4 shell model). Tested with a stand-in executable; a
  real-solver test runs with `NOVA_CCX`. See `docs/technical/blade-sections-fem.md`.

### Phase 5 — Aerodynamic integrations (done, DUST run not qualified)

- Wind-farm blocks: farm turbine, layout, Weibull climate, farm AEP with native NOJ or PyWake.
- DUST adapter and *DUST rotor* block (lifting-line rotor, vortex-particle wake, integral loads). Case
  syntax from the DUST examples; not yet run against a real DUST build. See
  `docs/technical/wind-farm-dust.md`.

### Phase 6 — Control and co-simulation (done, FMU run not qualified)

- Control blocks on named signals: sources, PI/PID with gain scheduling and anti-windup, kω² torque law,
  schedules, transfer function, state space, rotor–drivetrain plant, simulation. Templates
  `turbine_control`, `lcoe_optimization`, `wind_farm_aep`, `rotor_economics_chain`.
- FMI 2.0 co-simulation FMUs through optional FMPy (replaces a dedicated OpenModelica integration);
  tested with a stand-in FMPy module. See `docs/technical/control.md`.

### Phase 7 — Blade design loop: LQR, ABL inflow, composite layup, loads (backend done)

- *Control*: linear turbine model at a list of wind speeds (rotor speed, first fore-aft tower mode with aerodynamic
  damping, pitch/torque actuators); LQR / LQG block with Bryson weights, integral action, input-rate weights and rate
  limits, Kalman observer with wind-speed estimate, gain scheduling; sensor (presets, noise, delay, bias, drift,
  sampling, failures), actuator and filter blocks.
- *ABL inflow*: power/log/Monin–Obukhov profiles with stability, veer, 3-D Kaimal turbulence (Veers method, IEC
  coherence, NTM/ETM), extreme operating gust; the aeroelastic turbine samples the field per blade element; nacelle LiDAR.
- *Composite layup*: material library, laminates ply by ply (classical lamination theory), components (shell, spar caps,
  LE/TE reinforcements, cores) with chordwise/spanwise extents and spanwise tables, shear webs; mass by material;
  CalculiX deck per laminate.
- *Optimisation*: variables on settings of downstream blocks (`block:<id>:<setting path>`) and planform control points
  `geometry.chord_cp1…6`, `twist_cp1…6`.
- *Loads*: rainflow fatigue (DEL, Miner, lifetime damage) in the control simulation; blade strength block (factored
  operating and parked loads, strains with γ_m, tip deflection, tower clearance; with a composite layup Tsai–Wu
  first-ply failure and buckling of the panels between the webs); design load cases block (wind speeds × seeds,
  Weibull-weighted lifetime DEL, factored extremes, dynamic AEP).
- *Time domain*: yaw misalignment with skewed-wake correction, tower shadow (potential flow, upwind rotors), Øye
  dynamic stall; induction faded out for a parked or idling rotor; parked / idling load cases (controllers replaced by
  fixed pitch and no torque, EWM turbulence, yaw error); statistical extrapolation of extremes to a 50-year return
  level (DLC 1.1: peaks between mean up-crossings, Weibull tail, Weibull-weighted long-term distribution).
- *Interface*: composite layup editor in Structure (parametric components and plies, presets, section and taper
  views, ply stack, mass by material, strength reserves); controller view of the LQR block (one-knob tuning, poles,
  gain schedule, gust preview on the plant against the replaced controller); load-case view (design figures, time
  series, fatigue by wind speed, extremes); templates for the blade design loop, LQR on the aeroelastic turbine and
  the design load cases.
- Still open: gravity and the wake of a
  downwind rotor's tower in the time domain; shear stresses (torsion, transverse shear) in the blade strength check.
- Note: the OpenFAST structural linearisation listed in Phase 1 is the `openfast_lin` block; a second implementation
  (`openfast_linear`, commit da18335) was reverted in f9152b3.

### Phase 8 — Code-to-code verification on public reference turbines (in progress)

Public, licence-compliant references only (sources cited, files fetched at pinned commits with checksums, kept out of
Git): IEA Wind 15-MW (Apache-2.0, NREL/TP-5000-75698) and NREL 5-MW (OpenFAST/r-test Apache-2.0, NREL/TP-500-38060).

- Done: BEM design point (−0.2 % CP), NREL 5-MW aero map against OpenFAST (ΔCP ≤ 0.0074 in the operating envelope),
  steady aeroelastic rotor against OpenFAST in region 2 (≤ 2 %), blade mass and frequencies (≤ 0.6 %), NREL 5-MW
  full-system frequencies (≤ 2.5 %), composite sections from the windIO layup (blade mass and first frequencies
  ≤ 2.5 %), IEA 15-MW tower and monopile on the report's soil springs (first mode −0.5 / −1.4 % against 0.170 Hz).
- Model corrections it led to: walls inside the outer surface, airfoil coordinates, full-range polars as given,
  precone and tilt in the BEM, prebend and tilt in the steady aeroelastic rotor; layup sizing to loads; warnings on
  extrapolations from too little data; foundation flexibility (base springs or an embedded pile on a Winkler soil);
  element edges merged at stepped station tables; drivetrain torsion in the coupled model (NREL 5-MW 0.6233 Hz against
  FAST's 0.6205 Hz).
- Open: in-plane deflection in the steady aeroelastic rotor and the remaining high-pitch differences of 3–7 % (the
  reference is OpenFAST with ElastoDyn blades, which have no torsion: adding Nova's torsion with an estimated elastic
  axis made the region-2 agreement worse, so it is not the explanation); outboard edgewise stiffness of the
  thin-wall section model (−15 to −43 % on the outer 20 % of the IEA blade); time-domain comparison with OpenFAST
  (needs turbulent wind files and the controller); validation against measurements (wind turbine field or tunnel data
  with clear licences).

## Phase 9 — Drones

Owner decision (2026-12-01): every drone type, block workflows first; the project type chosen at the start will open
type-specific sections (propeller design, structure, control…); a Gazebo link later.

- Done: drone blocks — brushless motor, battery, multirotor vehicle (single, coaxial, quad/hexa/octo X and +, Y6, X8),
  drone performance (hover, full throttle, trimmed forward flight with a Glauert forward-flight blade-element model equal
  to the axial BEMT in hover, endurance and range, allocation matrix, roll/pitch/yaw authority); template
  *Quadcopter: hover, endurance and forward flight*. Flight controller (position → velocity → attitude → rate cascade,
  gains from loop bandwidths, yaw-first mixer desaturation, rate-loop margins) and 6-DOF multirotor plant in the control
  simulation; template *Quadcopter: flight control, position step and gust*. UI mockup approved: project type at the
  start, Drone sections Vehicle, Propeller, Propulsion, Structure, Control, Workflow.
- Done (interface): project type chosen at creation; Drone sections Vehicle, Propeller, Propulsion, Structure, Control
  with performance and closed-loop flight from the version's drone record; browser journey.
- Done: LQR for the multirotor (20-state hover model with motor lag and integral action, Bryson weights, loop margins per
  input) and the side-by-side comparison with the PID cascade in the Control section.
- Done: mission block (climb, cruise with headwind, hover, descent, payload drop; charge, state of charge, reserve) and
  template; waypoint scenario with a second-order reference model and speed feed-forward for the cascade and the LQR.
- Done: rotor failures — available control authority index (Du et al. 2015) per stopped rotor in the performance, the
  PPNNPN hexacopter layout, motor failure injection in the flight simulation with recovery metrics.
- Done: export of the vehicle to Gazebo (gz-sim SDF world with the MulticopterMotorModel systems, rotor constants fitted
  to the propeller model).
- Done: battery discharge curve (Tremblay et al. 2007) in endurance, range and missions; steady-loading tonal noise
  (Gutin, checked against the time-domain rotating force) in the performance and as a block.
- Done: arm vibration (cantilever with the motor at its end, exact frequency) against the rotor band; stresses of solid
  propeller blades and the stress amplitude of a marine blade in the wake (Structure).
- Done: rotor noise — tones from blade thickness and steady and unsteady loading (Formulation 1A of Farassat, checked
  against Garrick–Watkins and Formulation 1) and broadband self-noise (Brooks–Pope–Marcolini, checked against the
  predictions of NASA RP-1218) in the hover performance, the air-propeller installation page and the noise block.
- Done: frame modes of the free vehicle (space-frame elements, rigid body, motors above the arms) against the rotor
  bands, arm root stress and safety factor.
- Done: vortex-ring state boundary (Johnson, NASA TP-2005-213477) in the performance and the mission descents; ground
  effect of one rotor (Cheeseman–Bennett).
- Done: rotor–rotor interference in forward flight (skewed vortex-cylinder wakes, Coleman et al. 1945).
- Done: fixed-wing VTOL of the lift + cruise kind (quadplane block and template).
- Done: Acoustics as the seventh common section (drone vehicle noise in hover and forward flight; propeller noise).
- Done: drone System and Structure pages in the design-sheet layout, quadplane wing in System, simple 3-D view.
- Done: every drone page in the design-sheet layout.
- Done: HAWT noise in Acoustics (BPM self-noise, IEC 61400-11 position and apparent sound power).
- Done: wind and marine pages in the design-sheet layout with the 3-D view of the version; every section run saved
  with the version; the optimisation opened from a section kept there (advice, Apply, Open in workflow).
- Done: underwater radiated noise of marine propellers in Acoustics (sheet cavitation from the wake analysis, Brown's
  formula, blade-rate tones, ICES CRR 209 limit, Thorp absorption).
- Next: VAWT noise in Acoustics; tip-vortex cavitation and the free surface in the underwater noise; in the Drone project (mockup first), tilt-rotor and tail-sitter VTOLs; rotor–rotor and rotor–frame interaction noise; validation against public propeller and rotor-noise
  measurements; run the Gazebo export with a PX4/ArduPilot SITL bridge.

## Phase 10 — Marine propellers in operation

- Done: self-propulsion over a resistance curve (speed–power curve, engine top speed and margin, cavitation checks
  with speed); the propeller in a ship wake field (resolved-inflow BEMT with a tabulated or parametric field scaled to
  the advance speed, blade-rate harmonics of thrust and torque, local cavitation number over the disk); templates.
- Done: Wageningen B-series polynomials (Oosterveld and van Oossanen 1975), checked against Helma (2020) Table A3;
  open-water comparison with the BEMT, optimum pitch, B-series model in self-propulsion.
- Pending a source: Holtrop–Mennen resistance (the TU Delft repository copy refuses automated download).
- Done: System, Power and Dynamics pages for wind turbines (site and IEC class, power curve, energy and LCOE, pitch control
  through rated with Jonkman gains; VAWT dynamics planned) and air propellers (requirements with the motor, motor map,
  installation at an angle to the flow with the tones): every project type now has its own section pages.
- Done: the six common sections (System, Rotor, Power, Structure, Dynamics, Workflow) for every project type, the
  Marine sections (hull, propulsion and engine with the model comparison, wake and cavitation), notes with ready-made
  workflows where a type has no page yet; Optimise opens any drone or marine section as a workflow with an optimiser,
  and the optimiser can vary blocks on independent branches.
- Done: lifting line for propellers (Wrench induction factors, Lerbs wake pitch, hub images): analysis in the rotor
  solver and the self-propulsion, optimum circulation (Coney) with the designed pitch distribution; verified against
  Biot–Savart, Betz, the actuator disk and DTMB 4119 (Jessup 1989).
- Done: sea margin and service rating (service speed, engine load in service); Sears lag of the wake-field loads.
- Done: propeller–engine diagram (trial and heavy-running curves, engine torque limit, light running margin, torque
  margin in service) as a block, a template and in the Power section.
- Done: lifting surface (vortex lattice on the blade with camber, aligned helical wake), in the solver, the
  self-propulsion (through its open-water curve) and the Power section; verified on DTMB 4119 and the B-series.
- Next: panel method for thickness and cavitation buckets; effective wake; Holtrop–Mennen once its
  source is available; further validation against public open-water data with clear sources.

### Next

- Qualify the external runs: CalculiX shell modes against the beam, DUST against BEMT/OpenFAST, a real
  OpenModelica FMU.
- The Structure workspace for the air-propeller pipeline; dedicated result views for wind farms and control time series.

### To decide

- Hosting of the Sphinx documentation (GitHub Pages or Read the Docs): deferred; for now the
  site is built locally with `make -C docs html` (PDF manual: `make -C docs pdf`).
