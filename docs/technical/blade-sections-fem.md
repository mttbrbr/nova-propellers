# Blade sections and shell finite elements

## In brief

The *Blade layup* block turns the connected rotor (chord, twist and airfoil along the span) and a
simple layup — a shell, spar caps and shear webs, each with its modulus, shear modulus, density and
thickness — into a blade structure: mass, axial, bending, torsional and shear stiffness, inertias,
centre-of-mass offset and structural twist at every station. That record feeds every structural
block (modes, Campbell diagram, flexible performance) exactly like a hand-entered table.

The same layup also drives a 3-D shell finite-element model of the blade, solved for its natural
frequencies by **CalculiX** through an external adapter (*Blade shell modes* block). CalculiX is
installed independently (GPL-2.0) and configured in Settings → Integrations; Nova only writes the
input deck and reads the text output.

## In detail

### Section outline

The outline is a NACA four-digit airfoil (the rotor's section when it is a NACA name, otherwise a
44-series of the rotor's thickness, or the code you set), a circle at the root, or a linear blend of
the two over a transition length (`root_cylinder_fraction`, `transition_fraction`,
`root_diameter_m`). Coordinates: $y$ along the chord from the leading edge, $z$ normal to it.

### Thin-wall properties

The outline (NACA four-digit or any airfoil coordinate table, circle at the root) is the **outer**
surface: each wall lies inside it, its axial stiffness on the line at the stiffness-weighted depth of its ply
stack (half the thickness for a uniform wall), its mass at the mass-weighted depth, and its length and the
torsion cells are measured on that line.

The wall is split into straight segments of length $ds$, thickness $t$ and smeared isotropic
properties $E, G, \rho$ (the spar cap region is the shell plus the cap, with thickness-weighted
moduli and density). Then

$$
EA = \sum E t\,ds,\qquad (y_c, z_c) = \frac{1}{EA}\sum E t\,ds\,(y, z),
$$

$$
EI_{zz} = \sum E t\,ds\,(z - z_c)^2,\quad EI_{yy} = \sum E t\,ds\,(y - y_c)^2,\quad EI_{yz} = \sum E t\,ds\,(y - y_c)(z - z_c)
$$

(plus each segment's own bending about its mid-line), whose principal values are the flapwise
(smaller) and edgewise stiffnesses; the principal angle is added to the aerodynamic twist to give the
structural twist. Torsion uses the closed multi-cell Bredt–Batho theory: the webs split the section
into cells $k$ of enclosed area $A_k$; with $\delta_{kj} = \oint ds/(Gt)$ along the shared walls,

$$
\sum_j \delta_{kj}\, q_j = 2 A_k\, \theta',\qquad GJ = \sum_k 2 A_k\, q_k \big/ \theta' .
$$

Shear stiffnesses are $\sum G t\,ds \cos^2\alpha$ and $\sum G t\,ds \sin^2\alpha$ ($\alpha$ the wall
angle, no correction factor). Mass, centre of mass and mass moments of inertia per length follow from
$\rho t\,ds$. Laminate couplings, warping and the wall's through-thickness bending are neglected.

Checks (`backend/tests/test_layup_calculix.py`): a thin circular tube reproduces
$EI = \pi r^3 t E$, $GJ = 2\pi r^3 t G$ and $m = 2\pi r t\rho$ to 10⁻⁴ with $r$ the mid-surface radius, and a web on the diameter of a
tube carries no shear flow (two-cell $GJ$ equal to the single cell's).

### Composite layup

With `construction: composite` the walls come from a layup ply by ply. A **material** is orthotropic
($E_1, E_2, G_{12}, \nu_{12}$, density, optional ply strengths $X_t, X_c, Y_t, Y_c, S_{12}$) or
isotropic; a library holds typical glass, carbon, core, gelcoat and resin values (orders of magnitude of
published reference-blade data, to replace with the actual material data). A **component** places a stack
of plies (material, thickness, angle, count) on a chordwise interval of the upper, lower or both surfaces
(start/end, or centre and width as a chord fraction or in metres) over a spanwise interval: shell,
spar cap, leading- and trailing-edge reinforcements, sandwich cores, or any region. Every number may be
a span table, and `thickness_scale` tapers a whole component. Overlapping components stack (in list
order, outer surface first); **shear webs** are laminates at a chordwise position over a span interval.

Each wall gets its smeared membrane properties from classical lamination theory:
$A = \sum_k \bar Q(\theta_k)\,t_k$, $E_x = 1/(t\,a_{11})$, $G_{xy} = 1/(t\,a_{66})$ with $a = A^{-1}$;
mass per length is reported by material. The CalculiX deck gets one shell section per distinct laminate.
Bending–membrane coupling of the walls is neglected in the section properties. Checks
(`backend/tests/test_composite_layup.py`): unidirectional and angle-ply laminates against closed forms;
an isotropic composite reproduces the thin-wall layup exactly.

### Strength and deflection

The *Blade strength & deflection* block loads the blade with factored ($\gamma_f$) operating loads (BEMT
element loads at the operating point, weight edgewise, centrifugal tension) and parked extreme-wind
loads ($q = \tfrac12\rho V_e^2 c\,C_D$ flapwise); it integrates the flap and edge moments
$M(r) = \int_r^R q(s)(s - r)\,ds$, checks the outer-fibre strains
$\varepsilon = M_f d_z/EI_f + M_e d_y/EI_e\,(+N/EA)$ against the characteristic limits divided by
$\gamma_m$, and integrates the curvature twice for the tip deflection and the tower clearance.

With a composite layup two more checks run all around every section:

- **first-ply failure**: under the span strain $\varepsilon_x$ alone ($N_y = N_{xy} = 0$) each ply's
  stresses in its material axes follow from the laminate compliance, and the Tsai–Wu criterion
  ($F_{12} = -\tfrac12\sqrt{F_{11}F_{22}}$) gives the strain at first-ply failure in tension and in
  compression; materials without strength data (gelcoat) are not checked;
- **panel buckling**: the webs (and the leading and trailing edges) cut each surface into panels; a panel
  is a long, simply supported orthotropic plate of width $b$ (its arc length) under the span compression
  $N_x$, with $N_\text{cr} = \tfrac{2\pi^2}{b^2}(\sqrt{D_{11}D_{22}} + D_{12} + 2D_{66})$, $D^* = D - BA^{-1}B$
  of the ply stack averaged across the panel with the weight of the half-sine buckling mode. Curvature
  (which stiffens nose panels) and the shear load are neglected; stations without webs are skipped.

`reserve_factor` is the lowest of the strain, first-ply and buckling reserves, for constraints such as
`reserve_factor ≥ 1`. Checks (`backend/tests/test_loads_strength.py`): cantilever moment and deflection
under uniform load; first-ply failure of a unidirectional laminate at $X_t/E_1$ and $X_c/E_1$; the
bending stiffness of a plate and of a symmetric sandwich in closed form; a thicker trailing-edge core
raises the buckling reserve.

### Shell model for CalculiX

The outer surface is lofted through the section outlines (twisted about the pitch axis) and meshed
with four-node shells (S4); each web is a strip of shells between the upper and lower surfaces. Span
bands and regions (shell, spar cap, webs) get their own material and thickness; the spar cap tapers
linearly from root to tip. The root ring is clamped and a `*FREQUENCY` step extracts the requested
modes. The adapter runs `ccx -i` on two threads and reads the eigenvalue table of the `.dat` file. When
the beam modes are connected, each shell mode is paired with the nearest-frequency beam mode.

The adapter and the deck were tested with a stand-in executable; a test against a real CalculiX run is
included and runs when `NOVA_CCX` points to the solver. No CalculiX result was available while
writing this page.

### Code

- `backend/nova/physics/section_properties.py`: outlines and thin-wall properties.
- `backend/nova/physics/blade_shell.py`: CalculiX deck writer and `.dat` parser.
- `backend/nova/adapters/calculix.py`: external adapter.
- `backend/nova/physics/layup.py`: materials, laminates, components, Tsai–Wu, bending stiffness.
- `backend/nova/physics/strength.py`: loads, strains, deflection, first-ply failure and panel buckling.
- `backend/nova/blocks/fem.py`: *Blade layup*, *Blade strength & deflection* and *Blade shell modes* blocks.
