# Drones

## In brief

Nova sizes and analyses multirotor drones as block workflows: a **propeller** (the air-propeller rotor block, the
same blade-element model and polars as the Design stages), a **brushless motor**, a **battery** and a **multirotor
vehicle** feed the **drone performance** block. It returns hover rotor speed, throttle, power and endurance, the
thrust-to-weight ratio, the trimmed forward-flight sweep (power, endurance and range against speed), the control
allocation matrix and the roll, pitch and yaw moments available at hover. Template: *Quadcopter: hover, endurance and
forward flight*.

The **flight controller** and **multirotor flight dynamics** blocks put the same vehicle in the control simulation: a
cascade controller whose gains follow from loop bandwidths, with the rate-loop margins, and a six-degree-of-freedom
plant. Template: *Quadcopter: flight control, position step and gust*.

Layouts: single rotor, coaxial pair, quad, hexa and octo in X or +, Y6 and X8.

## In detail

### Rotor in forward flight

A drone in forward flight tilts its rotors into an edgewise flow. The axial blade-element momentum method of the
Design stages takes the flow component through the disk only, so it misses the translational lift. The drone rotor
model (`backend/nova/physics/drone.py`) solves, at every radius $r$, the induced velocity $v$ and the swirl $a'$ from

$$B\,\overline{dT}_\text{BE}(r) = 4\pi r \rho F\, v \sqrt{V_t^2 + (V_n + v)^2}, \qquad
B\,\overline{dF_t}(r) = 4\pi r^2 \rho F\, \Omega a' \sqrt{V_t^2 + (V_n + v)^2},$$

Glauert's forward-flight momentum per annulus (Leishman, *Principles of Helicopter Aerodynamics*, 2006). $V_n$ is the
free-stream component through the disk (positive from the thrust side, as in climb), $V_t$ the edgewise component and
the bars are averages over the azimuth of the blade-element loads with $U_T = \Omega r(1-a') + V_t \sin\psi$ and
$U_P = V_n + v$. In hover and axial flow this is the axial blade-element momentum balance: thrust and power agree with
the Design solver within 0.5 % (`backend/tests/test_drone.py`). The model also returns the H-force (in-plane drag of the
rotor) and the rolling and pitching moments of the azimuth-varying lift. It stops at an advance ratio of 0.6.

Not modelled: radial flow, non-uniform induced velocity around the annulus (no Pitt–Peters or Drees inflow),
interference between rotors and between rotors and body in forward flight, blade flapping.

### Propulsion chain

| Part | Model |
|---|---|
| Motor | constant $K_v$: $K_t = 60/(2\pi K_v)$, $I = Q/K_t + I_0$, $V = \Omega K_t + I R$ |
| ESC | switch with constant efficiency; throttle $= V_\text{motor}/V_\text{battery}$ |
| Battery | $S$ cells, open-circuit voltage minus the internal drop $I R$; flight time = usable capacity / current |

Full throttle: the rotor speed at which the motor torque with the whole battery voltage equals the propeller torque.

### Vehicle

Body axes $x$ forward, $y$ right, $z$ down. Spin $+1$ is counter-clockwise seen from above; its reaction torque yaws
the vehicle nose-right. The allocation matrix maps the rotor thrusts to the total thrust and the body moments,

$$\begin{bmatrix} T \\ L \\ M \\ N \end{bmatrix} = \begin{bmatrix} 1 & \cdots \\ -y_i & \cdots \\ x_i & \cdots \\
s_i\,\kappa & \cdots \end{bmatrix} \begin{bmatrix} T_1 \\ \vdots \\ T_n \end{bmatrix},$$

with $\kappa = Q/T$ of the propeller at hover. The authority is the largest moment about each axis while the total
thrust holds the weight and the other two moments stay zero, every rotor between zero and its full-throttle thrust (a
linear programme). Without a given inertia, Nova estimates it from motors and propellers at the arm tips and the rest
of the mass as a sphere of radius 0.3 × arm.

Coaxial pairs (coaxial, Y6, X8) carry equal thrust; the lower rotor works in the slipstream of the upper one, with the
momentum-theory interference factor $\kappa_\text{int} = 1.281$ on the pair's ideal induced power, all of it carried by
the lower rotor.

Forward-flight trim: the thrust vector tilts forward by $\theta = \arctan(D/W)$, with $D$ the body drag
$\tfrac12\rho V^2 (C_D A)$ plus the rotor H-forces, iterated with the rotor solution.

### Flight dynamics

`backend/nova/physics/drone_dynamics.py`. Rigid body with six degrees of freedom in north–east–down axes, attitude as a
unit quaternion, Euler's equations $J\dot\omega = M - \omega \times J\omega$ with a diagonal inertia. Every rotor
speed follows the steady speed of its throttle with a first-order lag $\tau$; the steady speed balances the motor (throttle
× battery voltage) against the propeller torque. Thrust and torque come from the propeller's hover map $T(n)$, $Q(n)$;
body drag acts on the air velocity with the wind read from signals. Fourth-order Runge–Kutta with sub-steps.

Not modelled: inflow change of the rotors in climb and forward flight inside the simulation, rotor gyroscopic moments,
blade flapping, battery sag during the flight, ground effect.

### Flight controller

| Loop | Law | Gain from the bandwidth $\omega = 2\pi f$ |
|---|---|---|
| Position | P → velocity command (limited) | $K = \omega_p$ |
| Velocity | PI → horizontal acceleration → roll and pitch (limited tilt) | $K_p = \omega_v$, $K_i = \omega_v^2/4$ |
| Attitude | P → body-rate command (limited) | $K = \omega_a$ |
| Body rate | PID → moments | $K_p = J\omega_r$, $K_i = K_p\omega_r/6$ |
| Altitude | PID → vertical acceleration → collective thrust | $\omega_z$, damping 0.8 |

Each loop must be at least twice as fast as the one around it. The mixer is the allocation matrix's pseudo-inverse; when a
rotor would leave $0 \ldots T_\text{max}$ the yaw moment yields first, then roll and pitch, while the collective thrust is
kept. Thrusts become rotor speeds through the inverse propeller map and throttles through the steady motor equation.
The block reports the crossover, phase and gain margins of the rate loops, $L(s) = C(s)\,e^{-s\,\Delta t} /
((\tau s + 1) J s)$, with the motor lag and one control period of delay, and warns below 40° of phase margin. The
controller's motor lag is its own setting: keep it equal to the plant's.

Default bandwidths (rate 3 Hz, attitude 1.2 Hz, velocity 0.4 Hz, position 0.12 Hz) give the example quadcopter a 49°
phase margin in roll and 63° in yaw with 30 ms motors.

### LQR

`architecture: "lqr"` replaces the cascade with full-state feedback on the linear hover model (in the heading frame):
position, velocity, roll, pitch and yaw, body rates, the collective thrust and moments realised through the motor
lag (first order, $\tau$), and the integrals of the position and yaw errors — 20 states, 4 inputs (collective thrust
and the three moments). The weights are Bryson's: each state and input divided by the largest value the goals accept
(position error, velocity, tilt, yaw error, body rate, the share of the thrust and of the hover control authority, the
integral time); one tuning knob $\rho = 10^{2t-1}$, $t \in [0, 1]$, scales the state weights. The realised thrust and
moments are estimated from the measured rotor speeds and the propeller map. The linear design holds for errors of the
order of its goals, so position errors are clipped (2 m by default) and the integrators stop while clipped.

The block reports the closed-loop poles (least damping, slowest time constant) and, for every input, the loop margins
with the loop broken at that input, the others closed, and one control period of delay. With ideal actuators an LQR
loop keeps at least 60° of phase margin (Safonov and Athans, *Gain and phase margin for multiloop LQG regulators*, IEEE
TAC 22(2), 1977); the motor lag and the delay take some of it: 65°, 62° and 56° in roll for tunings 0.2, 0.5 and 0.8
on the example quadcopter.

In the Control section *Also fly … and compare* flies the same scenario with the other architecture and overlays it.

### Mission

The *Drone mission* block flies a list of segments with the performance model and books the charge drawn from the
battery:

- **climb** (height, rate): the thrust balances the weight and the vertical body drag, and the climb rate flows through
  the disks;
- **cruise** (airspeed, distance or duration, headwind): the trimmed forward-flight point at the airspeed; the
  ground speed is the airspeed minus the headwind (a negative headwind is a tailwind);
- **hover** (duration);
- **descent** (height, rate): momentum theory has no solution in axial descent slower than about twice the hover
  induced velocity (vortex-ring and turbulent-wake states), so the hover power is used — a conservative value — and a
  note warns above half the induced velocity;
- **drop** (payload mass): the following segments fly lighter.

Results: time, distance, energy, charge, state of charge after every segment, the usable capacity left at landing
against a reserve (20 % by default), the largest throttle and motor current. The open-circuit voltage is constant
(no discharge curve or temperature). Template: *Quadcopter: delivery mission and battery reserve*. Tests: a hover
mission as long as the hover endurance empties the usable capacity exactly; headwind, drop and reserve; input checks.

### Waypoint tracking

The flight scenario can be a list of waypoints (time, north, east, altitude, heading) instead of the steps. The
straight legs between them pass a critically damped second-order reference model,
$\ddot x = \omega^2 (p - x) - 2\omega\dot x$ (exact discretisation, 0.25 Hz by default), so the reference position,
speed and acceleration are continuous: a corner of the path asks for about $0.37\,\omega\,\Delta v$ of acceleration
instead of an instantaneous change of speed. The reference speed is fed forward to the controllers
(`velocity_north_ref`, `velocity_east_ref`, `climb_rate_ref`): the cascade adds it to the velocity command, the LQR
regulates the velocity error. Metrics: tracking error (RMS, largest, at the end); the Control section draws the ground
track. On the default 10 m square with a climb, the cascade tracks within 0.4 m RMS and the LQR within 0.3 m with
tilts below 25°; without the feed-forward the error more than doubles (tests in `backend/tests/test_drone.py`).

### Rotor failures

**Static check.** The performance computes the *available control authority index* (ACAI) of G.-X. Du, Q. Quan,
B. Yang and K.-Y. Cai, *Controllability analysis for multirotor helicopter rotor degradation and failure*, J. Guidance,
Control, and Dynamics 38(5), 2015: the distance from the hover point $[mg, 0, 0, 0]$ to the boundary of the attainable
set of thrust and moments $\{A u : 0 \le u_i \le T_\text{max}\}$, a zonotope whose facets in four dimensions are normal
to three of its generators. It is computed for the intact vehicle and with each rotor stopped in turn. A positive value
means hover is held with margin in every direction; zero means some combination of moments is lost. The units mix N and
N·m as in the paper, so the sign is what decides. Results on the default frame:

| Layout | Single failures with hover still controllable |
|---|---|
| Quad X | 0 of 4 |
| Hexa X (alternating, PNPNPN) | 0 of 6 — the paper's conclusion for this arrangement |
| Hexa X (PPNNPN) | 4 of 6 |
| Octo X | 8 of 8 |

**Simulation.** The flight scenario can stop a motor (or leave it a share of its thrust and torque) at a given instant;
the controller is not told. The run reports the altitude loss, the largest tilt, the yaw rate at the end and whether the
vehicle recovered (altitude within 1 m, tilt below 15°, heading no longer spinning). The simulation agrees with the
index: the PPNNPN hexacopter recovers from the loss of rotor 1 and crashes after the loss of rotor 5; the octocopter
recovers; the alternating hexacopter with the LQR keeps its altitude but spins at several hundred degrees per second —
the yaw control that the index says is lost. Tests in `backend/tests/test_drone.py`.

### Arm vibration

With the arm tube given (outer diameter, wall, Young modulus, density), each arm is a uniform Euler–Bernoulli cantilever
clamped into the body at its root radius (by default a quarter of the arm length), with the motor and its propeller as a point mass at the end. Its first bending frequency is the
root of the exact characteristic equation:

$$1 + \cos\beta L\cosh\beta L + \mu\,\beta L(\cos\beta L\sinh\beta L - \sin\beta L\cosh\beta L) = 0,$$

with $\mu = M/(mL)$. The frequency is compared with the rotor speed between hover and full throttle (1P, the imbalance)
and with the blade passing in hover. A note warns when the arm lies inside the rotor band or within 15 % of an
excitation.

Tests: no tip mass gives the bare cantilever, βL = 1.8751, and a heavy tip mass gives Rayleigh's
$\sqrt{3EI/L^3/(M + 33\,mL/140)}$. The default 16 × 1 mm carbon tube (illustrative) bends at about 140 Hz, inside the
79–194 Hz band of the default quadcopter's rotors; a 30 × 2 mm tube clears it.

### Descent and ground effect

**Vortex-ring state.** The boundary is that of W. Johnson, *Model for vortex ring state influence on rotorcraft flight
dynamics* (NASA TP-2005-213477, 2005, Tables 3–4), built from helicopter and tiltrotor flight tests. With the hover
induced velocity $v_h = \sqrt{T/(2\rho A)}$:

- in vertical descent the unstable region lies between $V_z/v_h = -0.45$ and $-1.5$;
- with edgewise speed it closes, $V_{zN} = \bar V + \tfrac12\Delta(1-(V_x/0.95)^2)^{0.2}$ and
  $V_{zX} = \bar V - \tfrac12\Delta(1-(V_x/0.95)^2)^{1.5}$, with $\bar V = -0.975$ and $\Delta = 1.05$;
- it vanishes at $V_x/v_h = 0.95$.

The performance reports the vertical band in m/s. A mission descent inside it gets a note.

**Ground effect.** One rotor over flat ground, after Cheeseman and Bennett (ARC R&M 3021, 1955): the induced velocity at
constant thrust falls by $1-(R/4z)^2$, so the thrust at constant power grows by its inverse. It is given from half a
radius to three radii. The interaction of neighbouring rotors near the ground is not modelled.

Tests (`backend/tests/test_drone.py`): the vertical band −1.5 to −0.45 $v_h$; it narrows with edgewise speed and is gone
at 0.95 $v_h$; +6.7 % thrust at one radius; the effect fades with height.

### Rotor–rotor interference

In forward flight the rear rotors fly in the wakes of the front ones. Each wake is a skewed cylinder of vortex rings
parallel to the disk (Coleman, Feingold and Stempin, NACA ARR L5E10, 1945), carried away at the skew angle
$\tan\chi = V_t/(V_n + v)$ with Glauert's induced velocity $v$. The velocity at the other disks is integrated by the
Biot–Savart law (`backend/nova/physics/vortex_wake.py`); the ring strength is set so that the mean downwash over the
rotor's own disk is $v$. The extra downwash $\Delta v_i$ costs $T\,\Delta v_i$ of induced power on rotor $i$ (an upwash
saves it); it is added to the shaft power of every flight point and shown on the power chart. Not modelled: overlapping
disks (a note says so), the trim asymmetry between front and rear rotors, wake contraction and roll-up.

Tests (`backend/tests/test_vortex_wake.py`): on the axis of a straight wake the closed form
$\tfrac{\gamma}{2}(1 + z/\sqrt{z^2+R^2})$ within 2.5 %; across the disk the downwash gradient $\tan(\chi/2)$ of Coleman
et al. within 3 %; on a quadcopter a slight upwash in hover, downwash on the rear rotors and upwash on the front ones in
cruise, and a fading cost with longer arms. On the default quadcopter it costs up to about 2 % of the power at 10 m/s.

### Frame modes

The whole vehicle is also solved as a free space frame (`backend/nova/physics/frame.py`):

- Euler–Bernoulli frame elements of twelve degrees of freedom with consistent mass (Przemieniecki, *Theory of Matrix
  Structural Analysis*, 1968);
- the central body rigid, with the mass the arms, motors and propellers leave and the inertia of a sphere of radius
  0.3 × arm;
- the arms clamped into it at the root radius;
- the motor and propeller a rigid mass above the arm tip (20 mm by default), which couples bending and torsion.

The six rigid-body modes are dropped. Each elastic mode is named by the strain energy of its elements (arm bending out of
the rotor plane, in the plane, torsion) and by the arm tips: collective when all move together. The modes are compared
with the rotor speed and the blade passing between hover and full throttle. The arm root stress and the tip deflection
at full thrust (with the motor torque) give a safety factor when the tube strength is given. Not modelled: the
gyroscopic coupling of the turning propellers and the flexibility of the central plate.

Tests (`backend/tests/test_drone.py`): with a very heavy body and the motor on the arm axis every mode equals the
cantilever with a tip mass (0.1 %); a lighter body raises the collective mode; a stiffer tube raises every mode. On the
default quadcopter the first frame mode is at 132 Hz, and 8 of the first 8 modes lie in a rotor band.

### Export to Gazebo

The System section of a drone exports the vehicle as a Gazebo (gz-sim) world (`backend/nova/physics/gazebo.py`). It holds
a model with a base link (mass and inertia of the vehicle without its propellers, a box and arm visuals), one link per
rotor on a revolute joint about the shaft, and one `gz::sim::systems::MulticopterMotorModel` system per rotor. The
parameter names are those of gz-sim's example world `examples/worlds/quadcopter.sdf`. Nova's propeller sets the
motor-model constants:

- **motor constant** $k_f = T/\omega^2$ and **moment constant** $k_m = Q/T$, fitted at hover;
- **rotor drag** and **rolling-moment coefficients**, $H = c_d\,\omega V$ and $M = c_r\,\omega V$, fitted to the
  forward-flight model at 2 m/s edgewise;
- **maximum rotor speed**: the full-throttle speed of the motor on the battery;
- **time constants**: the motor lag of the flight controller.

Nova's body axes (y right, z down) become SDF's (y left, z up), and a counter-clockwise rotor is `ccw`. The world also
carries the physics, user-command and scene-broadcaster systems and a ground plane. The motors are commanded in rad/s on
`/<name>/command/motor_speed` (`gz.msgs.Actuators`); that is where PX4 or ArduPilot connect. The quadratic rotor law is
exact only near hover: away from it the propeller map of Nova and the motor model of Gazebo differ. Nova checks the file
(well-formed SDF, one motor per joint, spin directions, the masses add up, the fitted law holds the weight at the hover
speed) but has not run it in Gazebo here.

### Battery discharge curve

The battery can follow the cell discharge model of O. Tremblay, L.-A. Dessaint and A.-I. Dekkiche, *A generic battery
model for the dynamic simulation of hybrid electric vehicles*, IEEE VPPC 2007. After a charge $it$ drawn, the no-load
cell voltage is

$$E = E_0 - K\frac{Q}{Q - it} + A\,e^{-B\,it},$$

and the terminal voltage is $E - R\,i$. The parameters follow from three points of the datasheet curve at a current $i$:

- full charge, $V_\text{full}$;
- end of the exponential zone, $V_\text{exp}$ after $Q_\text{exp}$;
- end of the nominal zone, $V_\text{nom}$ after $Q_\text{nom}$.

From these points:

- $A = V_\text{full} - V_\text{exp}$ and $B = 3/Q_\text{exp}$;
- $K = [V_\text{full} - V_\text{nom} + A(e^{-BQ_\text{nom}} - 1)](Q - Q_\text{nom})/Q_\text{nom}$;
- $E_0 = V_\text{full} + K + Ri - A$.

The defaults are an illustrative LiPo shape (4.2 V full, 4.0 V after 5 %, 3.6 V after 85 % at 0.2 C, cut-off 3.3 V):
replace them with the cell's datasheet. At constant power the current rises as the voltage falls:

- **endurance** and **range** integrate the charge along the curve;
- the **mission** integrates each segment (midpoint rule) and reports the voltage at its end, the throttle needed to
  hold the rotor speed at that voltage, and the cut-off.

The Power section draws the voltage in hover against the charge used. With no curve the voltage stays at the nominal
value. Tests: the curve passes through the datasheet points and falls monotonically; a hover as long as the computed
endurance empties the usable charge; along a mission the voltage falls while the current and the throttle rise.

### Propeller noise

Each rotor's noise is the sum of its **tones** (harmonics of the blade-passing frequency) and its **broadband
self-noise**, with levels referred to 20 µPa and A-weighted per IEC 61672-1
(`backend/nova/physics/noise.py`, `backend/nova/physics/broadband.py`).

**Tones: Formulation 1A of Farassat.** The Ffowcs Williams–Hawkings equation with surface sources, in the time domain
(F. Farassat, *Derivation of Formulations 1 and 1A of Farassat*, NASA TM-2007-214853, 2007, eqs. 67–68). With the
thickness on the blade surface and the loads compact along the chord,

$$4\pi p_T = \int\!\left[\frac{\rho_0\dot v_n}{r(1-M_r)^2} + \frac{\rho_0 v_n\dot M_r}{r(1-M_r)^3}\right]\!dS + \int\!\left[\frac{\rho_0 c\,v_n(M_r-M^2)}{r^2(1-M_r)^3}\right]\!dS,$$

$$4\pi p_L = \frac1c\!\int\!\left[\frac{\dot l_r}{r(1-M_r)^2} + \frac{l_r\dot M_r}{r(1-M_r)^3}\right]\!dS + \int\!\left[\frac{l_r-l_M}{r^2(1-M_r)^2} + \frac{l_r(M_r-M^2)}{r^2(1-M_r)^3}\right]\!dS,$$

at the retarded time, with $\dot v_n = \mathbf a\cdot\mathbf n + \mathbf v\cdot\dot{\mathbf n}$.

- The blade surface is the NACA four-digit thickness form at the section's thickness ratio on the chord and pitch of
  the Rotor section. Camber leaves the thickness noise unchanged to first order.
- The loads are the sectional forces of the blade-element model on its azimuth grid. In edgewise or tilted flow they
  vary around the revolution, which gives the unsteady loading. Each element is followed through one revolution in
  source time and its pressure carried to the observer's time.
- The rotor flies with the vehicle and the observer moves with it, in axial flight, edgewise flight or at an angle.

**Broadband: Brooks, Pope and Marcolini.** The semi-empirical self-noise of aerofoil sections (T. F. Brooks, D. S. Pope
and M. A. Marcolini, *Airfoil self-noise and prediction*, NASA RP-1218, 1989), transcribed from its section 5 and its
appendix D code. It covers five mechanisms:

- turbulent boundary layer at the trailing edge, on the pressure and suction sides;
- the angle-of-attack part and separated flow;
- laminar vortex shedding (boundary layers not tripped);
- trailing-edge bluntness (when a thickness is given);
- tip vortex formation.

It is applied element by element around the revolution, after the report's Appendix C:

- The boundary layer and the turbulent noise use the angle from zero lift. The laminar shedding uses the geometric
  angle.
- At each azimuth the spectrum is Doppler-shifted to the observer. The mean square is averaged in the observer's time
  (R. H. Schlinker and R. K. Amiet, NASA CR-3470, 1981).
- The blades are added as uncorrelated sources.

The BPM fits are for symmetric NACA 0012 sections and switch to separated flow at an angle from zero lift of about 8°.
A cambered propeller section near its maximum lift is therefore treated as separated. That is conservative.

**Where it appears.**

- The drone performance gives the hover noise at 10 m: the loudest direction overall, and the tones and the broadband
  each in its own loudest direction, with the rotors as uncorrelated sources.
- The air-propeller Dynamics page gives the directivity and the spectrum at a requirement point, with the shaft at an
  angle to the flow.
- The *Propeller noise* block gives the directivity of one propeller at its operating point.

**Checks** (`backend/tests/test_rotor_noise.py`, `test_noise.py`):

- *BPM against the report's own predictions.*
  - Figure 11(a), turbulent trailing edge: within 0.6 dB in every band from 200 Hz to 20 kHz.
  - Figure 60(a), laminar vortex shedding at 71 m/s: within 0.7 dB, values read off the printed figures.
  - Scaling with span and distance; the switch to separated flow.
- *Formulation 1A against Garrick–Watkins* (NACA Report 1198, 1954): compact steady loading in axial flight at Mach 0
  and 0.15, within 0.2 %.
- *Formulation 1A against Formulation 1*: the thickness noise in hover and in axial flight, with the time derivative
  taken numerically at a point fixed in the medium, within 1 %.
- *Thickness noise*: proportional to the thickness ratio, symmetric about the disk plane in hover, strongest in the disk
  plane.
- *Gutin* (NACA TM 1195) against Lowson's rotating point forces. On a drone propeller the loading tone of Formulation 1A
  is within 1.5 dB of Gutin at 0.8 R. Edgewise flow raises the higher harmonics.

**Not modelled.**

- The turbulence ingested by the rotor.
- Blade–vortex and rotor–rotor interaction, and the interaction with the frame (arms under the disk).
- The quadrupole sources of high tip Mach numbers.

Measured multirotor noise also contains these, so the values are those of an isolated rotor in clean flow. There is not
yet a comparison against measured drone-rotor spectra.

### Checks

`backend/tests/test_drone.py`, LQR: the 60° margin with ideal actuators; a higher tuning raises the crossover and lowers
the margin; the closed-loop template with the LQR reaches the step and holds the gust with a bounded tilt.

`backend/tests/test_drone.py`, flight dynamics: open-loop hover holds the altitude; free fall without thrust drops
$\tfrac12 g t^2$; differential thrust rolls the right way and the counter-clockwise rotors yaw the nose right; the rate
margins of a pure integrator loop (crossover $K_p/J$, 90°); loop separation; attitude mode tilts and accelerates forward;
the closed-loop template reaches the 5 m step, holds the side gust within 0.2 m and turns to the new heading.

`backend/tests/test_drone.py`, performance: axial flow against the axial blade-element momentum method; motor and battery equations;
full-throttle balance; allocation of every layout (no moment at equal thrusts, except the single rotor's reaction
torque); quad X roll and yaw authority against the closed form $4\,a/\sqrt2\,\min(T_\text{max}-T_h, T_h)$; hover
endurance; translational lift in the forward-flight sweep; coaxial power above the flat octocopter.

### Next

motor and battery state during the simulation; fixed-wing VTOL; frame (plate) modes; rotor–rotor and rotor–frame interaction noise; validation against public propeller and rotor-noise measurements;
a controller in the Gazebo export (PX4/ArduPilot SITL bridge).


## Fixed-wing VTOL (quadplane)

`backend/nova/physics/vtol.py`, workflow block **Fixed-wing VTOL (quadplane)** and template *Fixed-wing VTOL: quadplane
range against the multirotor*. The lift + cruise kind: the multirotor of the vehicle port takes off, hovers and lands
with the wing and the pusher on board; in cruise the wing carries the weight, a pusher propeller overcomes the drag and the
lift rotors are stopped.

- Drag polar $C_D = C_{D0} + \Delta C_{D0} + C_L^2/(\pi e A\!R)$, with $\Delta C_{D0}$ the drag area of the stopped rotors,
  booms and pusher over the wing area (J. D. Anderson, *Introduction to Flight*, ch. 6; D. P. Raymer, *Aircraft Design: A
  Conceptual Approach*, ch. 12).
- Level flight: $L = W$; pusher electrical power $DV/(\eta_p\,\eta_m\,\eta_{ESC})$ plus the avionics.
- Stall speed from $C_{L,max}$; cruise speeds below 1.2 × stall are not used for the best speeds.
- Mission: the hover time and two transitions at the multirotor hover power (an upper bound: the wing unloads the rotors as
  it accelerates), then cruise at the best-range speed down to the reserve. The multirotor alone is reported alongside.

Tests (`backend/tests/test_vtol.py`): at the best-range point of the polar the induced and zero-lift drags are equal and
$L/D = \tfrac12\sqrt{\pi e A\!R/C_{D0}}$; the stall speed; the quadplane outflies the quadcopter it is built on; the template
runs. Not modelled: tilt-rotor and tail-sitter VTOLs, the transition dynamics, the wing structure.


## Acoustics section

Every project type has an **Acoustics** section in the rail (the seventh common section). For a drone it computes the
vehicle at one flight condition, hover or forward flight trimmed as in the performance
(`POST /api/v2/simulations/{id}/drone/acoustics`, `nova.application.drone.acoustics`):

- each rotor by Formulation 1A (tones) and Brooks–Pope–Marcolini (broadband), with the disk tilted by the trim;
- the rotors as uncorrelated sources at the vehicle centre ($+10\log_{10} n$);
- directivity on a circle in the vertical plane through the flight direction (0° above, 180° below; half the circle in
  hover, which is symmetric front to back), the spectrum in the loudest direction and its broadband sources;
- the level against distance by spherical spreading only (no air absorption, no ground reflection).

For an air propeller the section shows the noise of the installation run (the operating point and shaft angle of the
Dynamics section). Wind turbines and marine propellers show the section empty, with a note, until their models arrive.


## Drone pages in the interface

The System and Structure pages of a drone follow the layout of the rotor Design section: on the left an accordion of
sections (status dot and one-line summary when closed), in the centre the views, on the right the latest-run card, a
simple 3-D picture of the vehicle (drag to turn) and the data linked to the open view.

- **System**: Configuration, Masses, Body and avionics, Wing (VTOL), Analysis, Results; views Performance, Aerodynamics
  (vortex-ring boundary against forward speed, interference power, ground effect, the 3-D disks coloured by the extra
  downwash) and Cruise (wing), shown when the wing is on (`config.wing.enabled`, the quadplane model above).
- **Structure**: Arms, Central body, Results; the Campbell diagram of the frame modes against the rotor speed with the
  once-per-revolution and blade-passing lines and the operating range, the table of modes and the arm at full thrust.
- **Acoustics**: see above.
