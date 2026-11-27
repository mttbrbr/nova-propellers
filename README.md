<p align="center">
  <img src="docs/media/brand/nova-wordmark.svg" alt="NOVA" width="320">
</p>

<p align="center">
  <b>Open-source, local-first workbench for designing and exploring propellers and rotors.</b>
</p>

<p align="center">
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-Apache--2.0-blue.svg" alt="License: Apache-2.0"></a>
  <a href="CHANGELOG.md"><img src="https://img.shields.io/badge/status-alpha-orange.svg" alt="Status: alpha"></a>
</p>

Nova (Nova Propellers) brings rotor sizing, blade geometry, low-order
aerodynamic analysis, project storage, STL export and block-based workflows into
one focused interface. It started as a propeller configurator and now covers air
propellers, marine propellers, horizontal-axis wind turbines (HAWT) and
vertical-axis wind turbines (VAWT). A design can be followed from its first
sizing estimate to a reproducible report, and Nova keeps units, solver maturity,
convergence information and warnings visible instead of hiding the engineering
behind a polished screen.

![Nova geometry workspace: draggable chord and twist, live 3-D blade](docs/media/screenshot-geometry.jpg)

> [!WARNING]
> Nova is alpha software intended for learning, experimentation and research.
> It is not a certified engineering tool. The built-in polar data are synthetic,
> and all results must be independently validated before manufacturing or flight.

## Screenshots

| Sizing | Geometry |
| --- | --- |
| ![Sizing: trade-off charts and actuator-disk estimate](docs/media/screenshot-sizing.jpg) | ![Geometry: chord and twist editing with live 3-D render](docs/media/screenshot-geometry.jpg) |
| **Results** | **Block workflow** |
| ![Results: technical report, spanwise distributions and convergence](docs/media/screenshot-results.jpg) | ![Workflow: executable block graph for a HAWT design](docs/media/screenshot-workflow.jpg) |
| **Rotor–tower Campbell diagram** | **Wind farm** |
| ![Coupled Campbell diagram with whirl modes, crossings and mode participation](docs/media/screenshot-campbell.jpg) | ![Wind-farm workflow: layout, wake losses and annual energy](docs/media/screenshot-wind-farm.jpg) |

**Structure workspace**: blade layup, hub, nacelle and tower beside the coupled Campbell
diagram, the animated turbine and the key structural results of a chosen aerodynamic run.

![Structure workspace: coupled Campbell diagram, 3-D turbine and structural results](docs/media/screenshot-structure.jpg)

## What you can do

- Choose the rotor family at project start (air propeller, marine propeller,
  HAWT, VAWT); the design sheet adapts to it.
- Size a rotor from thrust, power, RPM, wind or ship conditions.
- Build blade geometry with Bézier curves or Laguerre polynomials, with
  different airfoil sections along the span.
- Inspect the generated rotor in an interactive Three.js viewport, coloured by
  any spanwise result.
- Compare BEMT, lifting-line and experimental vortex-based methods.
- Optimize chord and twist distributions against a target thrust.
- Import UIUC/XFOIL-style `.dat` airfoil coordinates and spanwise lofts.
- Store complete projects locally, revisit reports and export STL geometry.
- Save multiple named simulation configurations in one project, with independent
  models/operating conditions, shared versioned geometry (locked once run) and
  reproducible execution history. See
  [Project and simulation context](docs/PROJECT_SIMULATIONS.md).
- Run saved solver configurations as a controlled comparison, or explore one/two
  parameters with frozen cases, result grids and CSV exports.
- Build or customise executable block workflows (rotor, operating point,
  corrections, solver, checks, report), run them in the background with
  progress and cancel, and share projects as portable `.nova` archives.
- Generate OpenFAST cases from a Nova rotor (rigid rotor, or flexible ElastoDyn
  models from structure blocks), run them and read channel statistics; import
  OpenFAST output and exchange standalone `.nova-run` external results.
  PyWake/OpenFAST execution uses independently installed software.
  See [Integrations](docs/EXTERNAL_INTEGRATIONS.md).
- Define the structure of a wind turbine in its own Structure workspace (blade
  layup, hub, nacelle, tower) on top of a chosen aerodynamic run.
- Structural dynamics without aerodynamics on a 3-D beam: blade and tower modes,
  rotor–tower coupled Campbell diagrams (collective, backward and forward whirl),
  verified against OpenFAST linearisation; blade layups to section properties and
  CalculiX shell models.
- Performance maps with response surfaces, Cp–λ with blade flexibility and wind
  shear, variable-speed operating strategies, annual energy, NREL cost model and
  LCOE, and optimisers (SQP, NSGA-II, multi-fidelity) over any computed quantity.
- Wind farms with a native NOJ wake model or PyWake, DUST mid-fidelity checks, and
  control design on named signals (PID, kω², schedules, transfer functions, FMUs)
  with a rotor–drivetrain plant.

Toroidal propellers are deliberately out of scope for the current alpha. Nova
only exposes methods that match the geometry and analysis paths implemented in
the codebase.

## Linux desktop application

Nova now has a Tauri 2 desktop shell for Linux x86_64. It starts a bundled
FastAPI sidecar on a dynamically selected loopback port, waits for the health
check, then opens the existing React interface. End users do not need Docker or
a separately configured Python environment.

The primary development platform is Arch Linux. Native Arch packages and
Ubuntu 24.04/Debian packages can be built from this repository; see the
[Linux desktop guide](docs/DESKTOP_LINUX.md) for exact development, packaging,
debugging and installation commands.

The Docker workflow remains supported during the desktop migration.

## Quick start with published images

You only need Docker Engine (or Docker Desktop) and Docker Compose v2.

```bash
git clone https://github.com/mttbrbr/nova-propellers.git
cd nova-propellers
docker compose pull
docker compose up --detach --no-build
```

This downloads the pre-built frontend and backend images from GitHub Container
Registry instead of compiling Nova on your machine. Nova is alpha software, so
`latest` currently points to the most recent alpha release.

Once both containers are healthy, open:

- Nova: <http://localhost:5173>
- interactive API documentation: <http://localhost:8000/docs>
- API health check: <http://localhost:8000/api/health>

Useful day-to-day commands:

```bash
docker compose ps
docker compose logs -f
docker compose down
```

To update to the newest published release:

```bash
git pull
docker compose pull
docker compose up --detach --no-build
```

To pin a specific release, copy `.env.example` to `.env` and set
`NOVA_IMAGE_TAG` to a published version such as `0.1.0-alpha.2`, then run the
pull and startup commands again. Published images are available as
`ghcr.io/mttbrbr/nova-propellers-backend` and
`ghcr.io/mttbrbr/nova-propellers-frontend`.

Projects and imported airfoils live in the `nova_backend_data` Docker volume,
so a normal restart or `docker compose down` keeps them. Running
`docker compose down --volumes` removes that local data as well.

If port 5173 or 8000 is already in use, copy `.env.example` to `.env` and
change `NOVA_FRONTEND_PORT` or `NOVA_BACKEND_PORT` before starting the stack.

## Typical workflow

1. Pick the rotor type, enter the operating point and let Nova estimate an
   initial size.
2. Define chord, twist and airfoil distribution in the geometry workspace; the
   3-D preview updates as you edit.
3. Export the geometry to STL if needed.
4. Run one or more aerodynamic methods, or a customised block workflow, and
   compare their results.
5. Review the technical report and save the project to the local database.

## Method status

| Method | Role | Maturity | Intended use |
| --- | --- | --- | --- |
| Actuator disk | Sizing reference | Ideal reference | Disk area and ideal induced power |
| BEMT | Analysis and optimization | Preliminary | Traditional propeller iteration with synthetic or imported polars |
| LLT | Analysis and optimization | Preliminary | Low-order trend comparison |
| VLM | Analysis and optimization | Experimental | Solver architecture experiments |
| BEM | Analysis and optimization | Experimental | Solver architecture experiments |

The deterministic benchmark checks software consistency and expected trends;
it is not experimental validation. The assumptions and provenance of each
method are documented in [docs/ALGORITHMS.md](docs/ALGORITHMS.md).
The validation protocol, current BEMT evidence and exact claim boundaries are
documented in [docs/VALIDATION.md](docs/VALIDATION.md).
The latest reviewed pre-experimental result is
[PASS](docs/verification/bemt-pre-experimental-verification.md).

## Development

Build self-contained images from the checked-out source with:

```bash
docker compose up --build --detach
```

Add the development override for source mounts and automatic reload:

```bash
docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build
```

Run the same checks used by CI:

```bash
# Backend
docker compose run --rm --no-deps backend python -m unittest discover -s tests -v
docker compose run --rm --no-deps backend python -m inverse_design.benchmark
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps backend python -m validation.runner
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps --user 1000:1000 backend python -m validation.sensitivity --output-dir /app/reports/bemt-sensitivity
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps --user 1000:1000 backend python -m validation.relaxation_study --output-dir /app/reports/bemt-relaxation
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps --user 1000:1000 backend python -m validation.low_re_study --output-dir /app/reports/bemt-low-re
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps --user 1000:1000 backend python -m validation.root_induction_study --output-dir /app/reports/bemt-root-induction
docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm --no-deps --user 1000:1000 backend python -m validation.verification_report --output-dir /app/reports/bemt-verification

# Frontend
docker compose run --rm --no-deps frontend npm run lint
docker compose run --rm --no-deps frontend npm run build

# Source and dependency policy
python tools/check_licenses.py
python tools/check_source_archive.py
```

## Architecture

Experimental-validation process, data governance and Benchmark 1 are
documented in [VALIDATION.md](docs/VALIDATION.md),
[THIRD_PARTY_DATA.md](docs/THIRD_PARTY_DATA.md), and
[VALIDATION_BENCHMARK_1.md](docs/VALIDATION_BENCHMARK_1.md).

```text
frontend/            React, Vite and Three.js interface
backend/             FastAPI application and SQLite persistence
  desktop_launcher.py Loopback-only standalone desktop entrypoint
  inverse_design/    Geometry, solvers, optimizer and benchmark
  airfoil_management/ Coordinate import, normalization and lofting
src-tauri/            Tauri 2 shell and backend lifecycle manager
packaging/            Arch PKGBUILD, Debian builder and Linux integration
docs/                Algorithm notes and project media
tools/               Build, packaging, smoke and release checks
```

In web/Docker mode the frontend sends `/api` requests through Vite's local
proxy. In desktop mode it discovers the sidecar endpoint from Tauri. FastAPI
owns the canonical geometry used by analysis, persistence and export, while
SQLite keeps projects, airfoils and polar sets on the local machine.

See [Architecture and integration paths](docs/ARCHITECTURE.md) for the current
desktop/server boundaries, API automation examples, and the proposed path for
remote solvers and a future OpenFOAM executor.

## Project status

The current source release is `v0.1.0-alpha.2`. Work towards a trustworthy
engineering workflow is tracked in the [roadmap](ROADMAP.md), and user-visible
changes are recorded in the [changelog](CHANGELOG.md).

Issues and focused pull requests are welcome. Please read
[CONTRIBUTING.md](CONTRIBUTING.md) before contributing and use the private
reporting route described in [SECURITY.md](SECURITY.md) for vulnerabilities.

Nova is available under the [Apache License 2.0](LICENSE). Dependency licenses
and source/media provenance are recorded in
[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) and
[PROVENANCE.md](PROVENANCE.md).

## Workflow engine

The guided design workflow shares a typed execution engine with an
editable workflow view. Projects support explicit polar import, immutable runs,
job cancellation, and portable `.nova` archives. See
[implementation and verification](docs/NOVA_IMPLEMENTATION.md) for the user
journey, headless commands, test procedure, and remaining release gates.

## Optional scientific integrations

PyWake wind-farm NOJ analysis and OpenFAST `.out/.outb` import/existing-case
execution are available in Integrations. External software is installed separately.
See [setup and qualification limits](docs/EXTERNAL_INTEGRATIONS.md).
