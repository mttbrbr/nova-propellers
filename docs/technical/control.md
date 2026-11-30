# Control and co-simulation

## In brief

Control blocks exchange **named signals**: any block writes and reads signals by name, so a
controller is not tied to a particular plant. Each block appends one element to a chain received on
its `dynamics` port; the **Control simulation** block runs the chain in time and reports, for every
signal, its time series and its final, mean, minimum, maximum and standard deviation.

Elements: **Signal source** (constant, step, ramp, sine, time table), **PI / PID controller** (limits,
anti-windup, derivative filter, gain scheduling), **Torque law kω²**, **Schedule / lookup** (pitch
schedules, gain schedules, any static map), **Transfer function**, **State space**, **FMU** (FMI 2.0
co-simulation, e.g. exported from OpenModelica) and the **Rotor–drivetrain plant** of a Nova rotor.

For control design and loads: the **Turbine linear model** and the **LQR / LQG controller**, **Sensor**,
**Actuator** and **Signal filter** blocks, the **ABL wind field** (sheared, veered, turbulent inflow with
gusts) with a nacelle **LiDAR**, fatigue statistics in the simulation, and the **Design load cases**
block (fatigue, ultimate and extrapolated extremes over wind speeds and seeds).

## In detail

### Simulation

At every step the elements run in chain order. An element that reads a signal written later in the
chain sees its previous value (a one-step delay that breaks algebraic loops); plants publish their
initial outputs before the first step. Linear models are discretised with the bilinear (Tustin)
transform at the simulation step. The plant integrates with a fourth-order Runge–Kutta step,
subdivided, holding its inputs constant over the step.

### PID controller

$u = u_0 + g\,(k_p e + k_i\!\int e\,dt + k_d \dot e_f)$ with $e$ = setpoint − measurement (or the
opposite when `reverse` is set, e.g. pitch increasing with rotor speed), $g$ an optional
gain-scheduling signal, $\dot e_f$ the derivative through a first-order filter, and output limits with
conditional integration (the integrator stops when the output saturates in the direction of the
error).

### Torque law and rotor plant

The generator torque on the low-speed shaft is $T = k\,\omega^2$, capped at rated torque, with
$k = \tfrac12 \rho\pi R^5 C_{P,\max}/\lambda_\text{opt}^3$ from the connected rotor unless given. The
plant is $J\dot\omega = Q_\text{aero}(V, \omega, \beta) - N\,T_\text{gen} - c\,\omega$ with
$Q_\text{aero} = \tfrac12\rho\pi R^2 V^3 C_P(\lambda, \beta)/\omega$ and thrust from $C_T(\lambda, \beta)$;
the tables come from Nova's BEMT over a λ × pitch grid. The inertia is given, or computed from the
blade structure, hub and generator (reflected through the gearbox). Aerodynamics are quasi-steady (no
dynamic inflow); the drivetrain is rigid.

### Aeroelastic turbine (time domain)

The *Turbine dynamics (aeroelastic)* block turns the connected HAWT and its structure (blade, and optionally
tower, nacelle and hub) into a plant for the same simulation:

- **structure**: the rotor–tower model of the coupled Campbell diagram (tower modes and the rotating
  modes of every blade, second-order hub kinematics). The blade basis is taken at a reference speed and
  its stiffness and gyroscopic terms follow the actual speed,
  $K_b(\Omega) = \operatorname{diag}(\omega_\text{ref}^2) + (\Omega^2 - \Omega_\text{ref}^2)\,\Phi^\mathsf{T} S\,\Phi$,
  $G_b(\Omega) = (\Omega/\Omega_\text{ref})\,G_\text{ref}$; Newmark average-acceleration integration;
- **rotor speed**: $J\dot\Omega = Q_\text{aero} - N\,T_\text{gen}$ with $J$ from the blades, hub and
  generator (rigid drivetrain);
- **aerodynamics per element**: local wind (power-law shear with the element height) minus the element's
  structural velocity (tower top and blade modes, hence aerodynamic damping); the equilibrium BEMT
  induction for that flow, warm-started from the previous step, drives Øye's dynamic-inflow filter on the
  axial induced velocity
  ($\tau_1 = 1.1/(1-1.3a)\,R/V$, $\tau_2 = (0.39 - 0.26 (r/R)^2)\,\tau_1$); loads from the polar at the
  resulting angle of attack; collective pitch from the controller. The loads are evaluated at the start of
  each step (loose coupling, step at most 0.02 s).

Optional effects (on by default in the block, except yaw, which is zero unless set):

- **yaw misalignment** $\gamma$ (constant `yaw_misalignment_deg`, or the signal named by `yaw`): the
  element sees $u\cos\gamma$ normal to the rotor and $u\sin\gamma$ in its plane (added to the tangential
  flow); the skewed wake raises the induced velocity on the downwind side,
  $W(\psi) = W\,(1 + \tfrac{15\pi}{32}\tfrac{r}{R}\tan\tfrac{\chi}{2}\,\sin\psi_y)$, $\chi = (0.6a + 1)\gamma$
  (Glauert / Pitt–Peters);
- **tower shadow** of an upwind rotor (negative overhang): potential flow around the tower of radius
  $R_t$ at the element height, $u = U\,(1 - R_t^2 (x^2 - y^2)/(x^2 + y^2)^2)$, $x$ the distance of the
  rotor plane upwind of the tower axis, $y$ the element's lateral position; a tower given as a table of
  stations needs `tower_diameter_m`; downwind rotors have no shadow model;
- **dynamic stall** (Øye): the separation point $f$ follows its static value $f_\text{st}$ (from
  $C_l = C_{l,\text{inv}}((1+\sqrt f)/2)^2$) with $\tau = 4c/W$, and
  $C_l = C_{l,\text{st}} + (f - f_\text{st})(C_{l,\text{inv}} - C_{l,\text{fs}})$; drag stays static;
- **parked or idling rotor**: below a tip-speed ratio of 1.5 the BEMT induction fades out linearly
  (none below 0.5), since momentum theory does not hold for a standing rotor.

With an ABL wind field in the chain every element samples the field at its own position and time.
Not modelled: gravity, drivetrain torsion, blade torsion, large-deflection geometry and the tower wake
of a downwind rotor.

Checks (`backend/tests/test_dynamics.py`, AOC 15/50 example structure): at fixed speed and constant wind
the mean power and thrust converge to the steady BEMT within 0.5 %; the free decay of the tower (no
aerodynamics) oscillates at the coupled fore-aft frequency of the multi-blade analysis within 2 %; with the
kω² law and a PI pitch controller the rotor holds its speed above rated. With dynamic stall the steady
power is unchanged (0.1 %) and a sudden rise of the angle of attack gives a lift overshoot that decays to
the static polar; 30° of yaw lowers the power between cos³ and cos of the angle and adds a once-per-revolution
root moment; an upwind tower lowers the power, adds a three-per-revolution thrust ripple and unloads the
blade passing in front of it. Template `aeroelastic_turbine`.

### Sensors, actuators and filters

A **sensor** turns a physical signal into a measurement: first-order lag, transport delay, gain error,
bias and drift, seeded Gaussian noise, quantisation, range limits, sample-and-hold at the sensor rate, and
an optional failure from a given time (stuck, zero, offset). Presets give typical chains (rotor-speed
encoder, generator speed, pitch encoder, nacelle anemometer, tower accelerometer, blade-root strain,
power meter); their values are starting points to replace with the datasheet. An **actuator** is
ideal, first order or second order, with rate and position limits and a delay. A **signal filter** is
a discretised low-pass (first or second order), high-pass, band-pass or notch.

### Linear model and LQR / LQG

The *Turbine linear model* block linearises the rotor about operating points in regions 2, 2.5 and 3
(steady wind speed, rotor speed, pitch and torque from the connected strategy): aerodynamic torque and
thrust come from a bicubic fit of the BEMT $C_P(\lambda,\beta)$, $C_T(\lambda,\beta)$ tables, the
first fore-aft tower mode enters as an equivalent tower-top mass, stiffness and damping (so the
aerodynamic damping $-T_V\dot x$ is in the model), and the pitch and torque actuators add their states.
The *LQR / LQG controller* computes, at every point, $u = -Kx - K_i z$ from the continuous Riccati
equation with Bryson weights (maximum deviations), optional integral action $z$ on chosen outputs, and
optional input-rate weights (the input becomes a state, so the design knows the actuator rate limits).
**Simple tuning** (`tuning_mode: goal`, the default for new blocks): the weights follow from a design goal,
the allowed rotor-speed error $\Delta\Omega$, pitch excursion, torque deviation (as a share of the largest
operating torque), pitch rate and a tower-damping level, as Bryson maxima; one knob $t \in [0, 1]$ scales
the speed, integral and tower maxima by $10^{1-2t}$ (smooth to tight). Explicit weights in the block
settings switch to `tuning_mode: weights`. Upstream controllers commanding the same signals are removed
from the chain (the LQR replaces them) and kept as the baseline of the **gust preview**: when the chain
holds the plant, the block simulates the response to an IEC extreme operating gust at a design point above
rated, with the LQR and with the replaced controllers, and reports speed error, peak pitch rate and
tower-top motion.
With `observer` the states come from a steady-state Kalman filter on the measured outputs, optionally
with the wind speed as a random-walk state (wind estimator). Gains are interpolated between points
(gain scheduling) on a scheduling signal; the observer keeps an absolute estimate so the scheduling does
not disturb it. Checks (`backend/tests/test_lqr_sensors.py`): scalar LQR and Kalman gains equal their
closed forms; the full-state LQR holds rated speed within 2 % through a gust, the LQG within 5 % with the
wind estimate within 0.6 m/s.

### ABL wind field and LiDAR

The *ABL wind field* block builds a 3-D wind box over the rotor: mean profile (power law, log law or
Monin–Obukhov with stability), wind veer, and three-component turbulence by the Veers method (as in
TurbSim) with IEC Kaimal spectra and the IEC exponential coherence; $\sigma_1$ from the IEC normal (NTM),
extreme (ETM) or turbulent extreme wind (EWM, $0.11\,V_\text{hub}$) model of the turbulence class, or a
given intensity, scaled by the atmospheric stability; optional extreme operating gust (EOG). Turbulence is
frozen (Taylor) for the **LiDAR**, which sees at a preview distance upstream now what reaches the rotor
after $d/U$, averaged over the range gate and the beams, with the line-of-sight reconstruction. Checks
(`backend/tests/test_wind_field.py`): component variances and coherence match the IEC models.

### Fatigue in the simulation

With `fatigue {signal: Wöhler exponent m}` the *Control simulation* counts the cycles of each signal by
rainflow (ASTM E1049-85, residue as half cycles) and reports the damage-equivalent load
$\text{DEL} = (\sum n_i S_i^m / (f_\text{eq} T))^{1/m}$; with an S–N curve also the Miner damage and its
lifetime value scaled by the share of time the history represents (`lifetime_years`, `occurrence`,
`availability`).

### Design load cases

The *Design load cases* block re-runs the connected chain (which contains an ABL wind field) for every
wind speed and seed of each case:

- **fatigue** (DLC 1.2): Weibull-weighted lifetime DEL, $\text{DEL}_\text{life}^m = \sum_i p_i\,\text{DEL}_i^m$,
  and the dynamic AEP from the mean power;
- **ultimate** (e.g. DLC 1.3 with ETM): the extremes times the safety factor;
- **extrapolation** (DLC 1.1): the 50-year return level of each extreme signal. Peaks are the maxima
  between mean up-crossings; above $\mu + 1.4\sigma$ they are fitted with a Weibull tail
  $S(x) = \exp(-a(x-\mu)^k)$ on the Weibull plot (a Gaussian load gives Rayleigh peaks, $k = 2$); the
  long-term probability that the largest value of one simulation length $T$ exceeds $x$ is
  $\sum_i p_i [1 - (1 - q_i(x))^{\bar n_i}]$ and the return level solves it equal to $T/50$ years; design
  value = safety factor (1.25 by default) × return level;
- **parked / idling** operation (DLC 6.x): the elements that command pitch or generator torque are
  replaced by constants (blades at `pitch_deg`, 90° by default, no torque), the rotor is held (parked) or
  free (idling), with EWM turbulence and a yaw error if set.

Checks (`backend/tests/test_loads_strength.py`): the ASTM rainflow example; Weibull bin probabilities;
the return level of a Weibull tail in closed form and of a Gaussian process within 15 % of the Rayleigh
value; a feathered parked rotor carries far less thrust than a flat one and the pitch controller is
replaced.

### The same controller in OpenFAST

Connect the control chain to *OpenFAST case from rotor* (with the hub, nacelle, tower and blade structure) to
free the rotor speed in OpenFAST: ElastoDyn gets the generator degree of freedom, gearbox ratio and
generator inertia; ServoDyn runs `PCMode = VSContrl = 5` with **Nova DISCON**, a small Bladed-style library
(`backend/nova/adapters/discon/nova_discon.c`, Apache-2.0) that implements exactly the kω² law with its
rated-torque cap and the PI pitch controller with limits, conditional anti-windup and gain schedule of the
control blocks. Nova compiles it once with the system C compiler (cached by the source hash) and copies it
into the case with its parameter file; the wind source becomes an InflowWind uniform wind file. Elements
without an OpenFAST counterpart (transfer functions, state space, FMUs, a derivative term) are refused.

On the AOC 15/50 example, with a wind ramp from 8 to 14 m/s (`backend/tests/test_openfast_controller.py`
checks a shorter step):

| t | Rotor speed Nova / OpenFAST | Pitch | Power | Tower-top fore-aft |
| --- | --- | --- | --- | --- |
| 15 s | 68.69 / 68.56 rpm | 7.7 / 8.0° | 48.1 / 47.9 kW | 16.6 / 16.6 mm |
| 25 s | 65.72 / 65.63 rpm | 13.0 / 12.8° | 42.2 / 42.0 kW | 11.9 / 13.0 mm |
| 40 s | 64.95 / 64.95 rpm | 13.3 / 13.0° | 40.7 / 40.7 kW | 11.7 / 13.0 mm |

Above rated Nova's thrust is about 9 % higher than AeroDyn's (low incidence on the pitched blade, where the
two inflow models differ most); OpenFAST also includes gravity, which Nova does not. Template
`openfast_closed_loop`.

### FMU import

FMUs are run through FMPy (BSD-2, optional: `pip install fmpy`), co-simulation only: Nova sets the
mapped inputs, calls `doStep` with the simulation step and reads the mapped outputs; parameters are
set during initialisation. This replaces a dedicated OpenModelica integration: any tool that exports
an FMI 2.0 co-simulation FMU works the same way. The wrapper is tested against a stand-in FMPy module;
no real FMU was available in this session.

### Checks

`backend/tests/test_control.py`: a PI controller ($k_p = k_i = 1$) on $1/(s+1)$ follows
$y = 1 - e^{-t}$; a state-space model matches its transfer function; saturation with anti-windup; the
kω² law settles the rotor at $\lambda_\text{opt}$ and recovers $C_{P,\max}$; a PI pitch controller
holds rated speed through a wind step.

### Code

- `backend/nova/physics/control.py`, `backend/nova/blocks/control.py`.
- `backend/nova/physics/control_design.py`: linear model, LQR, Kalman.
- `backend/nova/physics/dynamics.py`: aeroelastic turbine.
- `backend/nova/physics/wind_field.py`: ABL wind field.
- `backend/nova/physics/fatigue.py`, `backend/nova/physics/extremes.py`: rainflow, DEL, return levels.
