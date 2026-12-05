# Marine propellers

## In brief

For the marine propeller NOVA computes open-water coefficients, hull interaction, cavitation risk
and the minimum expanded area. The blade outline follows the Wageningen B-series chord
distribution.

## In detail

### Hull interaction

The advance speed at the propeller depends on the wake fraction $w$, and the overall efficiency on
the thrust-deduction factor $t$:

$$
V_A = V_s\,(1 - w), \qquad
\eta_H = \frac{1 - t}{1 - w}, \qquad
\eta_D = \eta_0\,\eta_H\,\eta_R
$$ (eq-hull)

with $V_s$ the ship speed, $\eta_H$ the hull efficiency, $\eta_R$ the relative-rotative efficiency
and $\eta_D$ the propulsive efficiency.

### Cavitation and expanded area

NOVA computes the cavitation number at $0.7R$, Burrill's thrust loading $\tau_c$ with
$A_P/A_D \approx 1.067 - 0.229\,P/D$, Keller's minimum expanded area ratio and the local section
$\sigma$ at top dead centre.

```{warning}
Burrill acceptance lines are **not** hard-coded: published curve fits disagree. Read the limit for
the computed $\sigma_{0.7R}$ from your reference chart and enter it as a `burrill` constraint.
```

Inputs of a cavitation check: the propeller (B-series block: diameter, blades, expanded area ratio, pitch ratio),
the operating point (rotor speed and advance ratio or advance speed, sea water), the *Hull & immersion* block (shaft
immersion, wake fraction, thrust deduction) and the limits in a *Design checks* block: `keller` (expanded area ratio
above Keller's minimum), `burrill` (τ_c below the value read from the chart at the computed σ₀.₇R) and
`local_cavitation` (lowest local σ at top dead centre). Template: *Marine propeller cavitation check*.

### Wageningen B-series polynomials

Besides the blade-element model, Nova has the Wageningen B-series open-water polynomials (Oosterveld and van Oossanen,
*Further computer-analyzed data of the Wageningen B-screw series*, International Shipbuilding Progress 22(251), 1975,
Table 5): $K_T$ (39 terms) and $K_Q$ (47 terms) in $J$, $P/D$, $A_E/A_0$ and $Z$, for a Reynolds number of $2\cdot10^6$
and the series' standard blade thickness (the Reynolds-number correction of the paper's Table 6 is not applied). The
regression covers Z 2–7, A_E/A_0 0.30–1.05 and P/D 0.5–1.4; Nova refuses values outside it.

The 86 coefficients (`backend/nova/physics/bseries.py`) were checked one by one against a scan of the paper's Table 5
and an independent transcription (the MIT-licensed package *wageningen-bseries*). The evaluation reproduces the exact
solution of Kuiper's Example 1 printed by S. Helma, *Surprising behaviour of the Wageningen B-screw series
polynomials*, J. Mar. Sci. Eng. 8(3), 211, 2020 (CC BY 4.0), Table A3 — B4-55, $K_T/J^2 = 0.371310$: P/D 1.004,
J 0.7007, K_T 0.1823, K_Q 0.03124, η₀ 0.6509 — to every printed digit.

Blocks: *B-series open water* (the diagram for the geometry of the rotor block beside the BEMT of the same propeller,
and both at the operating point) and *B-series optimum pitch* (the pitch ratio of the highest η₀ for a thrust, advance
speed and diameter, with the Keller check). The *Self-propulsion* block takes either model (`propeller_model`).
Template: *Marine propeller: B-series selection and model comparison*. On the default B4-55 the BEMT with the synthetic
section polar is about 2–7 % above the series in η₀ — the series is the reference for a B-series propeller.

### Lifting line

The third model of the propeller ladder (B-series → BEMT → lifting line) is a vortex-lattice lifting line
(`backend/nova/physics/lifting_line.py`), written from the published equations:

- each blade is divided into M horseshoe panels with cosine spacing; the trailing vortices are helices and the velocity a
  set of Z semi-infinite helices induces on the key blade is Wrench's closed form (J. W. Wrench, *The calculation of
  propeller induction factors*, DTMB Report 1116, 1957);
- following Lerbs (*Moderately loaded propellers with a finite number of blades and an arbitrary distribution of
  circulation*, Trans. SNAME 60, 1952), the trailers seen from a control point have the hydrodynamic pitch
  $2\pi r_c \tan\beta_i$ of that point; the wake is aligned with the induced velocities (moderately loaded);
- every trailer has an image of opposite strength inside the hub at $r_h^2/r_v$ (J. E. Kerwin and J. B. Hadler,
  *Principles of Naval Architecture — Propulsion*, SNAME 2010), so the hub is nearly a wall;
- forces by Kutta–Joukowski on the induced flow plus the section drag:
  $T = \rho Z \sum [\Gamma (\omega r + u_t) - \tfrac12 V^{*2} c C_D \sin\beta_i] \Delta r$,
  $Q = \rho Z \sum [\Gamma (V_A + u_a) + \tfrac12 V^{*2} c C_D \cos\beta_i] r \Delta r$.

**Analysis** of a given blade solves $\Gamma = \tfrac12 V^* c\, C_L(\theta - \beta_i)$ by Newton with backtracking;
the blade pitch is loaded gradually from zero incidence ($\theta_s = \beta + s(\theta - \beta)$) so that far from
design the solution stays on the attached branch. Points that do not converge (sections deep in stall) are reported
as such and the self-propulsion search moves away from them. Method `lifting_line` in the rotor solver, the Analysis
stage (propellers and marine propellers, axial inflow only) and the *Self-propulsion* block (`propeller_model`).

**Design** (*Lifting-line optimum* block): the circulation that delivers a thrust with the least torque — Coney's
variational method (W. B. Coney, *A method for the design of a class of optimum marine propulsors*, PhD thesis, MIT
1989): for a frozen wake $\partial(Q + \lambda T)/\partial\Gamma = 0$ is linear in Γ, the multiplier λ is found on
the thrust, and the wake is realigned until the circulation settles. The drag of each section enters thrust and torque
(first at the polar minimum, then at the design incidence) but not the variation. The pitch follows from the design
lift coefficient $C_L = 2\Gamma/(V^* c)$ of each section with the chord of the rotor; the block returns the rotor with
that pitch distribution (`geometry.pitch_distribution`), ready for the solver, the self-propulsion and the structure.
Template: *Marine propeller: lifting-line optimum and the designed blade*.

Verification (`backend/tests/test_lifting_line.py`):

| Check | Result |
|---|---|
| Wrench against a direct Biot–Savart integration of the helices | within 0.1–0.3 % |
| Light loading (C_T = 0.01): Betz condition tan β / tan β_i constant | spread < 0.2 % |
| Optimum efficiency below the actuator disk, rising with Z (3, 7, 30) | yes, at C_T 0.2 and 0.5 |
| DTMB 4119 design point (J 0.833, K_T 0.146), C_D 0.0085 assumed | K_Q 0.0272, η 0.711; experiment 0.0280, 0.692; OpenProp 0.0275, 0.704 |
| DTMB 4119 analysis, J 0.7 / 0.833 / 0.9 | η 0.618 / 0.692 / 0.720 against 0.632 / 0.692 / 0.725; K_T +35–40 % |
| Attached operation of the default B4-55 against the BEMT | thrust within 0.5 %, η₀ within 0.02 |
| Designed blade analysed at the design point | thrust within 1 % of the requirement |

DTMB 4119 geometry and the open-water data of S. D. Jessup (*An experimental investigation of viscous aspects of
propeller blade flow*, PhD thesis, Catholic University of America, 1989) as tabulated by S. Öztürk, *Design and
performance analysis of a counter rotating propeller*, MSc thesis, METU 2022, Tables 2.2–2.4 (which also gives the
OpenProp result). The sections are the a = 0.8 meanline in thin-aerofoil theory (Abbott and von Doenhoff 1959).

Limits. The sections are 2-D: a built propeller's camber already includes the lifting-surface correction, so analysing
it with its geometric camber over-predicts thrust and torque alike (4119: +35–40 %) while the efficiency stays within
2 %. In design the thrust is prescribed and torque and efficiency match within 3 %; the camber and pitch of the designed
blade still need lifting-surface corrections before manufacture (the next rung, the lifting surface below, analyses
it with them). There is no hub-vortex drag (OpenProp includes it: about 1 % on the 4119 efficiency), no skew or rake, and the
wake does not contract.

### Lifting surface

The fourth rung of the propeller ladder (`backend/nova/physics/lifting_surface.py`) is a vortex lattice on the blade.

**Geometry and wake**
- The blade between hub and tip is divided into M spanwise strips and N chordwise panels on the nose–tail helicoid of
  each section. The strips are uniform, with the tip vortex set in by a quarter strip.
- Each panel carries a horseshoe vortex: a bound segment at its quarter chord, two legs along the strip edges to the
  trailing edge, and two helical trailing vortices.
- The other blades are copies of this one, and the trailers have hub images, as in the lifting line.

**Solution**
- At three-quarter chord of every panel the flow is tangent to the mean camber surface. The condition is linearised on
  the helicoid, $(\mathbf U + \mathbf u)\cdot(\mathbf n - y_c'\,\mathbf e_c) = 0$ (J. E. Kerwin and C.-S. Lee,
  *Prediction of steady and unsteady marine propeller performance by numerical lifting-surface theory*, Trans. SNAME
  86, 1978).
- The camber is the NACA a = 0.8 meanline (Abbott and von Doenhoff 1959). A section given only as a polar takes the
  a = 0.8 camber with the same zero-lift angle.
- The trailing vortices take the hydrodynamic pitch of the induced flow of the spanwise circulation, computed with the
  lifting-line induction factors. The solution is repeated until the circulation settles within 0.1 %.
- The near wake is discretised finely, from steps of 0.25° growing to 15°; the result no longer depends on it.

**Forces**: Kutta–Joukowski on the bound segments with the local velocity, which carries the leading-edge suction,
plus the section drag at each strip's angle of attack.

Method `lifting_surface` in the rotor solver and the Analysis stage (axial inflow); about two seconds per point on the
default 12 × 8 lattice. The *Self-propulsion* block and the Power section use it through its open-water curve
($K_T$, $K_Q$ and the section speeds at ten advance ratios). Each speed then solves $K_T/J^2 = T/(\rho D^2 V_A^2)$ on
that curve, as in design practice. Thickness, skew, rake and wake contraction are not modelled.

**Verification** (`backend/tests/test_lifting_surface.py`):

| Check | Result |
|---|---|
| a = 0.8 meanline | maximum camber 0.0679 $C_{Li}$, zero-lift angle 1.54° − $C_{Li}$/2π (thin-aerofoil theory) |
| Narrow blades (chord × 0.1, × 0.05) | thrust within 1.5 % of the lifting line |
| Lattice 12 × 8 → 16 × 10 → 20 × 12 at J 0.833 | thrust coefficient 0.158 → 0.155 → 0.1545 (inviscid): converging |
| DTMB 4119, J 0.7 / 0.833 / 0.9, 12 × 8, C_D 0.0085 | K_T 0.199 / 0.154 / 0.130 against 0.200 / 0.146 / 0.120; 10K_Q 0.348 / 0.293 / 0.260 against 0.360 / 0.280 / 0.239; η 0.636 / 0.696 / 0.716 against 0.632 / 0.692 / 0.725 |
| DTMB 4119, J 0.833, 16 × 10 | K_T +3.5 %, K_Q +2.4 %, η 0.699 against 0.692 |
| Default B4-55 (P/D 1, synthetic a = 0.8 polar) against the Wageningen polynomials | K_T 0.224 / 0.224 at J 0.6, −4 % at J 0.4, +10 % at J 0.8; the BEMT is 20–30 % above |
| Self-propulsion of the B4-55 | shaft speed within 0.5 % of the B-series model |

At high loading (DTMB 4119 at J 0.5) the torque is 15 % low and near zero thrust (J 1.1) the error grows, as expected
for an inviscid model without wake contraction. On wide blades the lifting surface removes the lifting line's
over-prediction (+35–40 % on the 4119).

### Self-propulsion and speed–power curve

The *Self-propulsion* block matches the propeller to the hull over a resistance curve $R(V_s)$ (a table from model
tests, a regression or CFD). At every ship speed it finds the rotor speed whose thrust at the advance speed
$V_A = V_s(1-w)$ is $T = R/(1-t)$ (BEMT of the propeller; secant iteration in $\log T$–$\log n$) and returns

$$
P_E = R\,V_s, \qquad P_D = \frac{2\pi n Q}{\eta_R}, \qquad P_B = \frac{P_D}{\eta_S}, \qquad \eta_D = \frac{P_E}{P_D} = \eta_0\,\eta_H\,\eta_R,
$$

with J, K_T, 10K_Q, η₀ and the cavitation checks at each speed. With an engine (maximum brake power, maximum rotor
speed, shaft efficiency η_S) it gives the top speed — where the brake power or the rotor speed reaches its limit —
and, at a design speed, the engine margin. In service the calm-water power is raised by a sea margin (15 % by default,
for wind, waves and fouling) and the engine runs continuously at its service rating (CSR, 90 % of the maximum
continuous rating by default): the service speed is where the two meet, and the engine load in service at the design
speed is checked by the template. The wake fraction, thrust deduction and relative-rotative efficiency are
those of the *Hull & immersion* block, constant with speed. Template: *Marine propeller: self-propulsion and
speed–power curve*.

### Propeller–engine diagram

The *Propeller–engine diagram* block (and the Power section, when the engine has a maximum power and a rated speed)
draws the brake power against the shaft speed twice: for the trial condition (the resistance curve as given) and for
the service condition, with the resistance raised by a heavy-running allowance (15 % by default: fouling, wind and
waves). At the engine service power (the service rating times the maximum power) the **light running margin** is how
much faster the trial propeller turns than the heavy one, $n_\text{trial}/n_\text{service} - 1$ (interpolated on
$\log P$–$\log n$, where a propeller curve is nearly a straight line); it is compared with a required value (5 % by
default, the usual design range being a few per cent). The engine envelope is simplified to its maximum torque,
$P = P_\text{MCR}\, n / n_\text{MCR}$ up to the rated speed: the torque margin in service tells whether the
heavy-running propeller can still absorb the service power at the speed where it needs it. The heavy-running curve
covers only the added resistance of the hull: propeller roughness and engine wear, which design practice also covers
with the light running margin, are not modelled, so the computed margin is the hull's share. Template: *Marine
propeller: propeller–engine diagram and light running margin*. Checks: no added resistance gives no margin; more
added resistance gives more; on the default B4-55 15 % gives about 1 %, as an estimate from $K_T/J^2$ and $K_Q(J)$ at
nearly constant advance ratio confirms; an engine rated at too high a speed for the propeller shows a negative torque
margin.

### Propeller in the wake field

Behind a hull the inflow is far from uniform: slow near the top of the disk, where the hull boundary layer passes.
The *Wake field analysis* block solves the propeller at every blade position (the resolved-inflow BEMT, each annulus at
each azimuth) in a wake field $V(r,\theta)/V_s$, given as a table — a measured nominal wake — or as a parametric
single-screw shape $1 - d(r)\,e^{-(\theta/\theta_w)^2}$ with $d(r) = d_0 (0.2/r)^k$, which is a shape for studies and
not data. The field is scaled so that its area-weighted mean over the disk is the advance speed of the operating
point: the hull interaction keeps its meaning and the field only redistributes the flow.

It returns the blade and shaft thrust and torque around the revolution, their harmonics at multiples of the blade
rate $Z n$ (the sources of the bearing forces and of the hull pressure pulses), the first harmonic of the single-blade
thrust, and the local cavitation number over the disk with the immersion at each blade position,

$$
\sigma(r,\theta) = \frac{p_\text{atm} + \rho g\,(h - r\cos\theta) - p_v}{\tfrac12 \rho W(r,\theta)^2}.
$$

By default the solution is quasi-steady. With `unsteady: sears` every shaft-rate harmonic $m$ of the load per metre of
each section is multiplied by the Sears function (W. R. Sears, *Some aspects of non-stationary airfoil theory and its
practical application*, J. Aeronaut. Sci. 8(3), 1941)

$$
S(k) = [J_0(k) - i J_1(k)]\,C(k) + i J_1(k), \qquad C(k) = \frac{H_1^{(2)}(k)}{H_1^{(2)}(k) + i H_0^{(2)}(k)}, \qquad
k = \frac{m \Omega c}{2 V^*},
$$

which delays and attenuates the response to a gust convected past the section; the mean load is unchanged. It is
applied to the whole fluctuating load (also the part from the dynamic pressure) and without blade-to-blade
interaction — a first-order correction, not a lifting-surface solution. Checks: $S(0) = 1$, the high-frequency limit
$|S| \to 1/\sqrt{2\pi k}$ with phase $k - \pi/4$, Liepmann's $|S|^2 \approx 1/(1 + 2\pi k)$ within 10 %. On the default
B4-55 in the parametric wake the blade-rate thrust fluctuation falls from 0.93 % to 0.24 % ($k \approx 1.6$ at 0.7 R).
The solution uses the nominal wake; the effective wake, modified by the propeller's own suction, is usually less deep. Template: *Marine
propeller in the ship wake field*.

### Underwater radiated noise (Acoustics)

The Acoustics section of a marine project computes the noise of the propeller in the wake of Dynamics at the operating
point of the version (`backend/nova/physics/underwater_noise.py`). Levels are source levels of an equivalent monopole in
free field, dB re 1 µPa at 1 m, in decidecade bands (base-10 centre frequencies, $\Delta f/f = 10^{0.05} - 10^{-0.05}
\approx 0.2308$) from 1 Hz to 20 kHz.

*Where it cavitates.* A section cavitates where the local cavitation number of the wake analysis falls below its
$-C_{p,\min}$, estimated by thin-aerofoil superposition of an elliptic thickness (peak speed $V(1 + t/c)$) and the
uniform-load mean line ($\Delta V/V = C_L/4$):

$$
-C_{p,\min} = \left(1 + \frac{t}{c} + \frac{|C_L|}{4}\right)^2 - 1,
$$

with the local lift moved from the steady lift of the station by $2\pi\,\Delta\alpha$. $t/c$ is a setting (the same at
every radius). The disk area swept by the cavitating sections over a revolution is $A_c$; the inception margin is the
lowest $\sigma / (-C_{p,\min})$ (below 1 the blade cavitates).

*Cavitation noise.* The semi-empirical upper bound of Brown (N. A. Brown, *Cavitation noise problems and solutions*,
Proc. International Symposium on Shipboard Acoustics, 1976/77, pp. 21–38), as given by Ekinci, Çelik and Guner
(*A practical noise prediction method for cavitating marine propellers*, Brodogradnja 61(4), 2010, eq. 1) and by
Fujiyama and Nakashima (SMP'17, eq. 16, $K = 163$):

$$
L_s(f) = K + 10\log_{10}\frac{Z D^4 n^3}{f^2} + 10\log_{10}\frac{A_c}{A_d} \quad [\text{dB re } 1\,\mu\text{Pa}^2/\text{Hz at 1 m}],
\qquad A_d = \pi D^2/4,
$$

applied between 100 Hz and 10 kHz and turned into band levels with $10\log_{10}\Delta f$.

*Blade-rate tones.* Each shaft-thrust harmonic $F_k$ at $f_k = k Z n$ radiates as a compact axial dipole, on the axis
$p = \omega F_k / (4\pi c r)$ (amplitude; rms $p/\sqrt2$).

*Reference and distance.* The radiated-noise limit of ICES Cooperative Research Report 209 (R. B. Mitson, 1995) for
research vessels, as given by Ekinci et al. (2010, eq. 4): $135 - 1.66\log_{10} f$ for 1 Hz–1 kHz and
$130 - 22\log_{10}(f/1000)$ for 1–100 kHz, dB re 1 µPa at 1 m in 1 Hz. With distance: spherical spreading and the
absorption of Thorp (W. H. Thorp, J. Acoust. Soc. Am. 41(2), 1967),
$\alpha = 0.11 f^2/(1+f^2) + 44 f^2/(4100+f^2) + 2.75\cdot10^{-4} f^2 + 0.003$ dB/km with $f$ in kHz.

Not included: broadband noise without cavitation, tip-vortex and hub-vortex cavitation, the free surface (Lloyd's
mirror), machinery and hull noise. On the default B4-55 (120 rpm, J 0.6, 5 m immersion) the propeller does not cavitate
(margin 1.07) and only the blade-rate tone remains (134 dB at 8 Hz); at 160 rpm and 2.5 m about 30 % of the disk
cavitates and the source level reaches about 181 dB. Checks: `backend/tests/test_marine_acoustics.py`.

### Checks

`backend/tests/test_lifting_line.py` and `backend/tests/test_lifting_surface.py`: the lifting line and surface (tables
above). `backend/tests/test_marine_operation.py`: the B-series against Helma's Table A3 (evaluation and optimum pitch), its
range checks and the self-propulsion with the series; the thrust balances the resistance at every speed; η_D = η₀ η_H η_R; the
engine limit sets the top speed; a uniform field reproduces the axisymmetric propeller with no blade-rate loads; a
deeper wake peak raises the blade-rate loads; the lowest cavitation number is near the top of the disk, at the tip.
