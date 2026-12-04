# Wind-turbine and air-propeller sections

## In brief

A wind-turbine project (HAWT or VAWT) gets the same three sections as the Drone and Marine projects: **System** (site
and turbine), **Power** (drivetrain, power curve, energy and cost) and **Dynamics** (control and its response). This page
describes the computations behind them (`backend/nova/application/wind.py`, API under
`/api/v2/simulations/{id}/wind`) and the pages that show them (`frontend/src/workspaces/WindWorkspace.jsx`). The VAWT
uses System and Power; its Dynamics page is planned.

## In detail

### System: site and turbine

The Weibull scale $A$ measured at a height $h$ moves to the hub height with the power-law shear,
$A_\text{hub} = A\,(h_\text{hub}/h)^\alpha$, keeping the shape $k$. Results:

- the mean speed $A\,\Gamma(1 + 1/k)$;
- the power density $\tfrac12\rho A^3\Gamma(1 + 3/k)$;
- the hours per 1 m/s bin and the hours between cut-in and cut-out;
- the shear profile.

The IEC 61400-1 classes set the reference speed: 50, 42.5 and 37.5 m/s for classes I, II and III. The annual mean at
hub height may be at most $0.2\,V_\text{ref}$. The turbulence categories are A+ 0.18, A 0.16, B 0.14 and C 0.12.

### Power: power curve, energy and cost

The rotor's Cp–λ curve (Rotor section) drives the variable-speed strategy: the optimum λ between the speed limits, with
the rotor power capped so that the electrical power reaches the rated value (pitch regulated above rated). The
drivetrain has constant mechanical and generator efficiencies.

The annual energy integrates the power curve over the hub-height Weibull, with availability and losses. The capacity
factor and the full-load hours follow. With capital and yearly O&M costs, the levelised cost is
$(C\,\text{CRF} + O)/\text{AEP}$, with $\text{CRF} = r(1+r)^n/((1+r)^n - 1)$.

### Dynamics: control through rated (HAWT)

Below rated the generator follows the $k\omega^2$ torque law. Above rated a PI loop on rotor speed drives the
collective pitch. Its gains come from the rotor linearised at a wind speed above rated (J. Jonkman et al., *Definition
of a 5-MW reference wind turbine for offshore system development*, NREL/TP-500-38060, 2009):

$$K_P = \frac{2J\zeta\omega_n}{-\partial Q/\partial\beta}, \qquad K_I = \frac{J\omega_n^2}{-\partial Q/\partial\beta},$$

with $J$ the rotor inertia. By default $J$ comes from the default blade layup of the Structure section. $\partial Q/\partial\beta$
comes from the rotor's Cp(λ, β) table.

The service simulates a wind step from below to above rated on the rotor–drivetrain plant. It reports:

- the rotor-speed overshoot and the settling time;
- the pitch against its steady value;
- the peak power;
- the phase margin of the pitch loop, $L(s) = (-Q_\beta)(K_P + K_I/s)/(Js - Q_\Omega)$.

The gains are single, with no scheduling, and the drivetrain is rigid. The aeroelastic and OpenFAST runs and the load
cases remain available as blocks.

### Checks

`backend/tests/test_wind.py`:

- **Site:** the Weibull moves to the hub height as $(h_\text{hub}/h)^\alpha$, with its mean and power density; the
  hours add up to 8760; the class limit.
- **Power:** the rated power is never exceeded; the capacity factor and the energy by bin agree with the annual
  energy; the LCOE matches its formula; losses scale the energy.
- **Dynamics:** the PI gains follow the formula; with the default HAWT the speed returns to rated after the step,
  with an overshoot below 25 % and settling within 30 s; the pitch approaches its steady value; the phase margin is
  above 45°.
- **API:** round trip and runs; a marine version is refused; deleting the project removes the record.

## Air-propeller sections

An air-propeller project (one propeller: test stand, aircraft, fan) has its own System, Power and Dynamics pages
(`backend/nova/application/propeller.py`, `/api/v2/simulations/{id}/propeller`, `PropellerWorkspace.jsx`). The blade is
that of the Rotor section, and the propeller model is the one of the drone projects: blade elements with momentum, and
Glauert in edgewise flow.

- **System (requirements).** Each operating point (thrust at a flight speed, 0 for static) is solved for the rotor
  speed, the shaft power and, through the motor (constant Kv, R, I₀), the current and voltage. The page also gives the
  throttle on the supply voltage, the propeller and overall efficiencies, the thrust available at full voltage and the
  tip Mach number. A point is met when voltage, current and tip Mach stay within their limits.
- **Power (motor).** Thrust, current and rotor speed from part to full throttle at each requirement speed. When the
  propeller would windmill at low voltage and high speed, that point is reported as such.
- **Dynamics (installation).** The propeller at a requirement point with the flow at an angle to the shaft is resolved
  around the revolution, giving the blade thrust once per revolution. The noise over the directions at a distance is
  given as the tones from thickness and loading (Formulation 1A) and the broadband self-noise (Brooks–Pope–Marcolini).
  The spectrum is given in the loudest direction. See [Drones](drones.md#propeller-noise).

Tests: `backend/tests/test_propeller_sections.py`:

- each point's rotor speed gives the asked thrust, and the current matches the motor equation;
- an impossible point is not met;
- thrust grows with the voltage;
- a straight shaft has no once-per-revolution load, a tilted one does;
- the total noise is never below its tonal or broadband part in any direction.

The browser journeys `tests/wind-project.mjs` and `tests/propeller-project.mjs` run the three sections of each type.



## Acoustics (HAWT)

`POST /api/v2/simulations/{id}/wind/acoustics`, `nova.application.wind.acoustics`. The rotor of the version at a wind
speed and its design tip-speed ratio, solved by the BEMT; each blade section radiates the broadband self-noise of Brooks,
Pope and Marcolini (NASA RP-1218: turbulent boundary layer at the trailing edge, separation, laminar vortex shedding,
trailing-edge bluntness, tip vortex), summed over the azimuth with the Doppler factor (`nova.physics.broadband`).

- Position of IEC 61400-11: on the ground downwind at $R_0 = H + D/2$, on a hard board (+6 dB).
- Apparent sound power $L_{WA} = L_{Aeq} - 6 + 10\log_{10}(4\pi R_1^2)$, $R_1$ the slant distance from the hub.
- Level around the turbine on the ground at $R_0$, and against distance by hemispherical spreading.
- Not modelled: inflow-turbulence noise, tower passage, air absorption, terrain; the zero-lift angle uses a $2\pi$ slope.

Tests (`backend/tests/test_wind_acoustics.py`): the IEC position and the sound-power relation, the level falls with
distance, the pattern is periodic around the turbine, the sound power grows with the wind speed (about the fifth power
of the flow speed), VAWT refused. VAWT noise is planned.
