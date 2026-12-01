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

### Self-propulsion and speed–power curve

The *Self-propulsion* block matches the propeller to the hull over a resistance curve $R(V_s)$ (a table from model
tests, a regression or CFD). At every ship speed it finds the rotor speed whose thrust at the advance speed
$V_A = V_s(1-w)$ is $T = R/(1-t)$ (BEMT of the propeller; secant iteration in $\log T$–$\log n$) and returns

$$
P_E = R\,V_s, \qquad P_D = \frac{2\pi n Q}{\eta_R}, \qquad P_B = \frac{P_D}{\eta_S}, \qquad \eta_D = \frac{P_E}{P_D} = \eta_0\,\eta_H\,\eta_R,
$$

with J, K_T, 10K_Q, η₀ and the cavitation checks at each speed. With an engine (maximum brake power, maximum rotor
speed, shaft efficiency η_S) it gives the top speed — where the brake power or the rotor speed reaches its limit —
and, at a design speed, the engine margin. The wake fraction, thrust deduction and relative-rotative efficiency are
those of the *Hull & immersion* block, constant with speed. Template: *Marine propeller: self-propulsion and
speed–power curve*.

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

The solution is quasi-steady (no lag of the unsteady lift, Sears-type corrections are not applied) and uses the
nominal wake; the effective wake, modified by the propeller's own suction, is usually less deep. Template: *Marine
propeller in the ship wake field*.

### Checks

`backend/tests/test_marine_operation.py`: the thrust balances the resistance at every speed; η_D = η₀ η_H η_R; the
engine limit sets the top speed; a uniform field reproduces the axisymmetric propeller with no blade-rate loads; a
deeper wake peak raises the blade-rate loads; the lowest cavitation number is near the top of the disk, at the tip.
