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

motor and battery state during the simulation; fixed-wing VTOL; arm and frame modes against the motor frequencies; tonal noise; validation against public propeller measurements;
export of the vehicle to Gazebo.
