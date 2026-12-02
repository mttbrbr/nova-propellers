# Interface

## In brief

The interface is designed for 16:9 desktop screens and adapts down to phone width. Every
engineering control stays available, but only what the current task needs is shown.

## In detail

### The design sheet

There is no stage bar: the design reads top to bottom as a **sheet** with four sections,
**Sizing**, **Geometry**, **Analysis** and **Results**. A closed section keeps a one-line summary
and a status dot:

- green: up to date;
- amber: needs attention, or changed since the last run;
- grey: not run yet.

The centre shows the active view (charts, formulas); the right shows the latest run and the 3D
render. The **selected station** along the blade (0 at the root, 1 at the tip) is the same
everywhere: clicking a chart or a row, or pressing ←/→, moves the dashed line, the labels and the
ring on the render together.

### Project type and the six sections

*New project* first asks what you are designing: a wind turbine (horizontal or vertical axis), a marine or air
propeller, a drone, or a free workflow. Every type has the **same six sections, in the same order and with the same
icon** — only what they hold changes:

| Section | HAWT | Marine | Air propeller | Drone |
|---|---|---|---|---|
| System | site and turbine | hull: resistance and interaction | requirements | vehicle: layout, masses, performance |
| Rotor | rotor design (Design stages) | propeller design | propeller design | propeller design |
| Power | drivetrain and energy | propulsion and engine | motor | motor and battery |
| Structure | blade, hub, nacelle, tower, foundation | propeller blade | propeller blade | propeller blade |
| Dynamics | control and loads | wake field and cavitation | installation and inflow | flight control |
| Workflow | block workflows | block workflows | block workflows | block workflows |

The shared workspaces (Comparisons, Studies, Library, Settings) follow. Every type now has its own System, Power and
Dynamics pages (the vertical-axis turbine's Dynamics page is planned); the free workflow keeps notes there. Hovering a section shows what it holds for the
open project. The type is remembered per project on this computer; a project without one follows its rotor family.

Section pages share one layout: the inputs in collapsible groups on the left, results in the centre, context on the
right, and in the header **Save**, **Optimise** and the run. *Optimise* opens the section as a block workflow with a
design optimiser already connected (drone: battery capacity for the longest hover; marine: pitch ratio for the least
brake power with the Keller check); in the Workflow any setting of any block of the section can be made a variable,
and every quantity it computes can be an objective or a constraint.

Drone sections: Vehicle (System), Propulsion (Power), Control (Dynamics: PID cascade or LQR, closed-loop scenario,
comparison of the two). Marine sections: Hull (System: resistance table, wake fraction, thrust deduction,
relative-rotative efficiency, immersion), Propulsion and engine (Power: propeller model B-series or BEMT, speed–power
curve, engine top speed and margin, open-water comparison of the two models), Wake and cavitation (Dynamics:
parametric or measured wake, blade-rate harmonics, local cavitation number). Wind-turbine sections: Site and turbine
(System: Weibull at hub height, shear, IEC class), Drivetrain and energy (Power: power curve, annual energy, capacity
factor, levelised cost with the costs given; *Optimise* opens the LCOE optimisation with this rotor), Control (Dynamics,
HAWT: pitch PI from the linearised rotor, response to a wind step through rated, loop margin). Air-propeller sections:
Requirements (System: thrust at flight speeds with the motor, efficiencies, tip Mach), Motor (Power: thrust and current
from part to full throttle), Installation (Dynamics: flow at an angle to the shaft, once-per-revolution blade load,
tones). The section data belongs to a project version: run the rotor once to create it.

### Workspaces

:::{table} Workspaces
:name: tab-workspaces

| Workspace | Contents |
|---|---|
| Library | Projects (search, filters, compare, export), airfoils and polars, physical models with maturity and warnings |
| Structure | Structure of the open version: blade (thin-walled layup, composite layup or solid section), and for wind turbines hub, nacelle and tower; structural run on a chosen aerodynamic run: modes, Campbell diagram, deflection, aeroelastic Cp–λ, strength reserves, mode view |
| Comparisons | Runs from any project overlaid, with a table against a baseline |
| Studies | Solver comparison, design comparison, parameter sweep |
| Workflow | Project graph or block workflows with constraints; full-screen views of the mode, controller (LQR) and load-case blocks |
| Integrations | External programs (PyWake, OpenFAST) and result import |
:::

### Composite layup editor

In Structure, choose *Composite layup* as the construction. The sheet lists the **components** of the
laminate from the outer surface inwards (gelcoat, skins, spar cap, root build-up, LE/TE reinforcements,
foam and balsa sandwich panels, inner skin, bond lines): each row shows its plies, chordwise and spanwise
extent, and the **− / +** stepper changes its ply count. Click a row to edit its plies (material,
thickness, count, angle), surface, position and span, to move it in the stack, duplicate or remove it.
**+ Component** adds a ready-made part, **+ Web** a shear web, *Materials* holds the library and your
own materials; a **preset** (glass with two webs, carbon caps, three webs, single web) replaces the
whole layup and **Undo** steps back.

The *Layup* tab draws the section at the station chosen with the slider (thickness to scale or
magnified, as noted): click a wall to select its component and see its ply stack on the right. The
chart below gives the thickness of every component along the span; for the selected one, drag the
handles or type the taper points. Mass by material updates as you edit; the strength reserves (strain,
Tsai–Wu first-ply failure, panel buckling) come with **Run structure**.

### Controller and load-case views

After a workflow run, the *Controller* button on an LQR block opens its view: one knob from smooth to
tight and the allowed speed error, pitch excursion, pitch rate and torque deviation set the weights;
the poles (open and closed loop), the gain schedule, the design points and the response to an IEC gust
on the connected plant (against the controller the LQR replaces) follow. **Design gains** re-runs the
workflow. The *Loads* button on a Design load cases block opens the design figures (lifetime DEL,
50-year extreme, design maxima, dynamic AEP), the time series of every simulation, the share of the
fatigue damage by wind speed and the design extremes; its values connect to constraints and optimisers.
Templates: *Blade design loop*, *LQR pitch control on the aeroelastic turbine*, *Design load cases*.

### Keyboard

:::{table} Keyboard shortcuts
:name: tab-keys

| Action | Keys |
|---|---|
| Run (opens the model chooser; Enter starts) | Ctrl+Enter |
| Open project | Ctrl+P |
| Save | Ctrl+S |
| Open design-sheet section 1–4 | Alt+1 … Alt+4 |
| Previous / next station | ← / → |
| Fit render to view | F |
| Close a menu | Esc |
:::

```{note}
**Run** is the only orange button. While a calculation, study or external job is active it becomes
**Cancel** and shows its state and progress.
```

### Protecting your edits

Switching to another project or configuration with unsaved changes offers *Save*, *Discard* or
*Keep editing*. The `.nova` export always uses the **saved** project: unsaved edits are not part
of it.
