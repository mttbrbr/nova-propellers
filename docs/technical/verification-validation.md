# Verification and validation

## In brief

NOVA distinguishes **software verification** from **validation against physical measurements**.
Today BEMT passes the software verification; it is **not** experimentally validated and stays
labelled *preliminary*.

```{warning}
Passing the tests means a supported build reproduces the declared baseline and satisfies the
consistency checks. It does not mean a prediction is validated, certified, or safe to manufacture
or fly.
```

## In detail

### Evidence levels

:::{table} Evidence levels and current BEMT status
:name: tab-evidence

| Level | Question | Status |
|---|---|---|
| Contract verification | Is a result complete and unambiguous? | Implemented |
| Numerical regression | Did the code change unintentionally? | One baseline case |
| Physics consistency | Do outputs satisfy expected identities and trends? | Initial set |
| Reference validation | Does the solver agree with independent measurements? | Not implemented |
| Qualification | Is accuracy acceptable over a declared domain? | Not achieved |
:::

### The gated process

The gates are deliberately ordered: a comparison with measurements is meaningless until the software
produces traceable, consistent and reproducible results.

```{algorithm} Gated verification and validation process
:name: algorithm-vv

define the result contract: inputs, outputs, units, version, warnings, convergence
freeze deterministic regression cases
check physics and accounting invariants, such as $P = Q\,\Omega$
study numerical sensitivity: station count, tolerance, interpolation
compare with independent measurements over a whole operating range
qualify a bounded domain, with metrics declared in advance
```

{numref}`algorithm-vv` is cumulative: a later gate does not replace an earlier one. Agreement with
one experiment cannot excuse a violated power identity, and a stable regression case does not
demonstrate agreement with reality.

### Calibration, validation and held-out data

If empirical constants or corrections are introduced, the reference data are split by purpose:
**calibration** data may guide parameters, **validation** data measure the error once the choices
are frozen, and **held-out** data are not inspected during tuning and give the strongest protection
against overfitting. NOVA does not report an accuracy obtained by tuning and evaluating on the same
points without labelling it as calibration performance.

### Evidence records

Every validation case keeps its inputs, expected or measured outputs, units, provenance,
transformation notes and tolerances. The report also records the NOVA version, the result-schema
version, the solver configuration and the pass/fail criteria.

The full protocol and the reviewed results are in `VALIDATION.md` and
`verification/bemt-pre-experimental-verification.md` in the repository.

### Code-to-code checks: IEA Wind 15-MW reference turbine

The definition of the IEA 15-MW reference turbine [Gaertner et al., NREL/TP-5000-75698, International Energy
Agency, 2020; data: IEA Wind TCP Task 37, `IEAWindTask37/IEA-15-240-RWT`, Apache-2.0] is a public, documented
turbine computed with other codes (CCBlade, PreComp/VABS, BModes, OpenFAST). Nova fetches the windIO definition,
the tabular summary and the v1.0 ElastoDyn blade file at pinned commits, checks their SHA-256 and keeps them in the
local-only reference-data folder (`python -m validation.iea15`); the case manifest
`validation/cases/iea15_reference_turbine.json` lists sources, licence, quoted values and tolerances declared
before the comparison. These are **code-to-code** checks, not validation against measurements.

:::{table} IEA 15-MW checks
:name: tab-iea15

| Check | Nova | Reference | Difference | Tolerance |
|---|---|---|---|---|
| Design-point CP (rigid steady BEM, TSR 9, pitch 0°) | 0.4878 | 0.489 (CCBlade, report) | −0.2 % | 1 % |
| Design-point CT | 0.7956 | 0.799 (CCBlade, report) | −0.4 % | 1 % |
| Blade mass, v1.0 properties | 65 208 kg | 65 250 kg (report) | −0.06 % | 1 % |
| First flapwise frequency, clamped, v1.0 | 0.558 Hz | 0.555 Hz (BModes, report) | +0.6 % | 2 % |
| First edgewise frequency, clamped, v1.0 | 0.645 Hz | 0.642 Hz (BModes, report) | +0.4 % | 2 % |
| Blade mass from Nova's composite sections (windIO layup) | 68.1 t | 66.9 t (beam properties) | +1.8 % | 5 % |
| First flap frequency, composite sections vs beam properties (same solver) | 0.532 Hz | 0.519 Hz | +2.5 % | 5 % |
| First edge frequency, composite sections vs beam properties (same solver) | 0.739 Hz | 0.726 Hz | +1.7 % | 5 % |
| Steady aeroelastic CP, region 2 (7.4 / 8.4 m/s) | 0.4706 / 0.4658 | 0.4616 (OpenFAST) | +1.9 / +0.9 % | 3 % |
| Steady aeroelastic CT, region 2 (7.4 / 8.4 m/s) | 0.7766 / 0.7702 | 0.7783 (OpenFAST) | −0.2 / −1.0 % | 3 % |
:::

Section by section the thin-wall composite model differs from the reference beam properties by about ±11 % in
mass and axial stiffness, +1 to +10 % in flapwise stiffness (+17 % in the root transition), within ±15 % in
edgewise stiffness up to 80 % span but −15 to −43 % on the outer blade, and −21 to +15 % in torsion; at the
root cylinder, where thin-wall theory is exact, every quantity agrees within 0.1 %. The tabulated steady-state
performance of the repository comes from OpenFAST with flexible blades, 6° tilt, 4° precone and 4 m prebend: Nova's
rigid BEM with tilt and precone is 3.5 % higher in power and 1.3 % in thrust in region 2; the steady aeroelastic
model (flexible blade, prebend) closes most of the gap (table above) and stays within +3 to +7 % at high pitch
(17–25 m/s), where blade torsion and in-plane deflection, not modelled, matter more. These comparisons led to four
model changes: shell walls lie inside the outer surface at the stiffness centroid of their stack (their lengths and
the torsion cells measured there); imported polars that cover ±180° are used as given; the BEM accounts for precone
and shaft tilt; the steady aeroelastic model accounts for prebend and tilt.


### Code-to-code checks: NREL 5-MW reference turbine

The land-based NREL 5-MW turbine [Jonkman J. et al., *Definition of a 5-MW Reference Wind Turbine for Offshore System
Development*, NREL/TP-500-38060, 2009] is built from the ElastoDyn files of the OpenFAST regression tests
(`OpenFAST/r-test`, Apache-2.0, pinned commit, `python -m validation.nrel5mw`). Nova's coupled rotor–tower model
(multi-blade coordinates, parked rotor) is compared with the FAST eigenanalysis of Table 9-1 (stationary turbine,
brake engaged, no aerodynamics); manifest `validation/cases/nrel5mw_standstill_modes.json`, tolerance 3 % declared
before the comparison.

:::{table} NREL 5-MW full-system natural frequencies (Hz)
:name: tab-nrel5mw

| Mode | Nova | FAST (report) | Difference |
|---|---|---|---|
| 1st tower fore-aft | 0.3206 | 0.3240 | −1.0 % |
| 1st tower side-to-side | 0.3183 | 0.3120 | +2.0 % |
| 1st drivetrain torsion | 0.6233 | 0.6205 | +0.5 % |
| 1st blade asymmetric flapwise (pair) | 0.6753 / 0.6776 | 0.6664 / 0.6675 | +1.3 / +1.5 % |
| 1st blade collective flap | 0.7067 | 0.6993 | +1.1 % |
| 1st blade asymmetric edgewise (pair) | 1.0861 / 1.1010 | 1.0793 / 1.0898 | +0.6 / +1.0 % |
| 2nd blade asymmetric flapwise (pair) | 1.9005 / 1.9538 | 1.9223 / 1.9337 | −1.1 / +1.0 % |
| 2nd blade collective flap | 1.9783 | 2.0205 | −2.1 % |
| 2nd tower fore-aft / side-to-side | 2.9078 / 2.9536 | 2.9003 / 2.9361 | +0.3 / +0.6 % |
:::

The aerodynamics are compared with OpenFAST's steady-state aero map of the same turbine (r-test regression baseline:
8 rpm, tip-speed ratio 3–15.5, pitch 0–25°, AeroDyn blade and DU/NACA64 airfoil tables): Nova's rigid BEM with
2.5° precone and 5° tilt is within 0.0074 in CP and 0.0042 in CT over the operating envelope (CP > 0, pitch ≤ 10°,
λ ≤ 10.5), for example CP 0.4800 against 0.4831 at λ = 8 and 0° pitch; in the propeller-brake states (negative power,
high pitch and λ) the coefficients are 1–5 % smaller in magnitude.

Blade and tower masses agree within 0.7 % and 0.0001 %. The drivetrain is the ElastoDyn shaft spring between rotor and
generator, with the generator held by the brake as in the report; it was added after the first comparison (until then the
drivetrain was rigid, the mode had no counterpart and the side-to-side tower mode was +2.5 %). The drivetrain mode
repels the nearby collective flap mode (structural twist couples flap and edge), which moves from −0.2 % to +1.1 %.

### Code-to-code checks: IEA 15-MW tower and monopile

The report gives one first tower–monopile frequency, 0.170 Hz (Section 4, WISDEM), for the v1.0 tower and monopile
on soil springs of a dense sand or gravel ($G_s$ = 140 MPa, $\nu_s$ = 0.4, Table 4-1; spring formulas of Appendix
B.2 after Arya, O'Neill and Pincus 1979). Nova builds the structure from the v1.0 tabular file (monopile from its toe
at −75 m, 45 m embedded, tower to 144.6 m, 7 % outfitting mass, 100 t transition piece at 15 m) with the parked
rotor–nacelle assembly as a rigid body (1016.6 t at its centre of mass, the rotor's rotary inertia), and places the
report's springs at ten depths along the embedded pile as WISDEM's monopile model does (`wisdem/fixed_bottomse`,
Apache-2.0, read but not copied).

:::{table} IEA 15-MW first tower–monopile mode (Hz)
:name: tab-iea15-tower

| Base | Fore-aft | Side-to-side | Report |
|---|---|---|---|
| Soil springs (report) | 0.1692 (−0.5 %) | 0.1676 (−1.4 %) | 0.170 |
| Clamped at the mud line | 0.1766 (+3.9 %) | 0.1748 (+2.8 %) | — |
:::

Structure mass 2177 t against 2177.5 t (tower 859.8 t plus monopile and transition piece 1317.7 t). The tolerance (3 %)
was set after a first exploratory run, for the hub and nacelle rotary inertias and the hydrodynamic added mass that
Nova leaves out. The v1.0 OpenFAST model clamps the monopile at the mud line, which the second row reproduces.

### Reference data: DTMB 4119 propeller (lifting line)

The propeller lifting line is compared with the open-water measurements of the DTMB 4119 propeller (S. D. Jessup,
PhD thesis, Catholic University of America, 1989), using the geometry and data tabulated by S. Öztürk (MSc thesis,
METU 2022, Tables 2.2–2.4). The sections are the a = 0.8 meanline in thin-aerofoil theory with an assumed drag
coefficient of 0.0085; no parameter was tuned on the data.

| Case | NOVA | Experiment | Note |
|---|---|---|---|
| Design, J 0.833, K_T 0.146 prescribed: K_Q / η | 0.0272 / 0.711 | 0.0280 / 0.692 | OpenProp 0.0275 / 0.704 |
| Analysis, J 0.7: η | 0.618 | 0.632 | K_T 0.271 against 0.200 |
| Analysis, J 0.833: η | 0.692 | 0.692 | K_T 0.204 against 0.146 |
| Analysis, J 0.9: η | 0.720 | 0.725 | K_T 0.168 against 0.120 |

The analysis bias in K_T and K_Q (+35–40 %) is the expected one of a lifting line fed with the geometric camber of a
built blade (which includes the lifting-surface camber correction); it is declared, not corrected. Tests:
`backend/tests/test_lifting_line.py`. Details in [Marine propellers](marine-propellers.md).

With the **lifting surface** (vortex lattice on the blade, 12 × 8 panels, same drag) the same propeller gives:

| J | K_T NOVA / experiment | 10K_Q NOVA / experiment | η NOVA / experiment |
|---|---|---|---|
| 0.7 | 0.199 / 0.200 | 0.348 / 0.360 | 0.636 / 0.632 |
| 0.833 | 0.154 / 0.146 | 0.293 / 0.280 | 0.696 / 0.692 |
| 0.9 | 0.130 / 0.120 | 0.260 / 0.239 | 0.716 / 0.725 |

The chordwise loading of the wide blades removes the lifting line's bias; at J 0.5 the torque is 15 % low (high
loading, no viscous or wake-contraction effects). Tests: `backend/tests/test_lifting_surface.py`.

### Reference predictions: BPM airfoil self-noise (NASA RP-1218)

The broadband self-noise model is checked against the predictions printed in its source report (T. F. Brooks, D. S. Pope
and M. A. Marcolini, NASA RP-1218, 1989). The wind-tunnel conditions are a 45.72 cm span, with the observer at 1.22 m
normal to the trailing edge. The values were read off the figures, so this is a code-to-code check of the
transcription.

| Case | Bands | Largest difference |
|---|---|---|
| Fig. 11(a): 30.48 cm chord, tripped, α* = 0°, 71.3 m/s, turbulent trailing edge | 200 Hz – 20 kHz | 0.3 dB |
| Fig. 60(a): 10.16 cm chord, untripped, α* = 3.3°, 71.3 m/s, laminar vortex shedding | 2 – 20 kHz | 0.5 dB |

Tests: `backend/tests/test_rotor_noise.py` (tolerances 0.6 and 0.7 dB). The tonal noise (Formulation 1A) is checked
against Garrick–Watkins in axial flight (0.2 %) and against Formulation 1 for thickness (1 %). Details are in
[Drones](drones.md#propeller-noise).

