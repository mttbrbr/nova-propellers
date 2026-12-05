"""Shared API of the project sections stored per simulation (version): drone, marine, wind and air-propeller.

Each section keeps one record per simulation with its ``config`` (GET with the defaults merged one level into every
group, PUT with an optimistic revision) and exposes runs as ``POST /<action>``: the action gets the stored simulation,
the run request and the config (the request's, else the saved one, else the defaults)."""
from fastapi import APIRouter, HTTPException
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel

from nova.infrastructure import library


class SectionRequest(BaseModel):
    config: dict
    expected_revision: int | None = None


class OptimumRequest(BaseModel):
    block_settings: dict = {}
    spec: dict | None = None
    expected_revision: int | None = None


class OptimisationRequest(BaseModel):
    advice: dict | None = None
    block_settings: dict = {}
    spec: dict | None = None
    workflow: str | None = None


class SectionRunRequest(BaseModel):
    config: dict | None = None
    canonical: dict | None = None  # the native propeller blade (drone and air-propeller sections)
    airfoil: str | None = None
    compare: bool = False


def section_router(name, record_kind, service, error, accepts, actions, unsuitable, apply=None, transient=('workflow', 'gazebo')):
    """``accepts(stored)`` tells whether the simulation suits the section, else 422 with ``unsuitable``;
    ``actions`` maps a path to ``action(stored, request, config)``; ``error`` is the service's error type (→ 422);
    ``apply(stored, config, block_settings, spec)`` brings a workflow optimum into the record (``POST /apply``, saved);
    the result of every action but the ``transient`` ones is stored (``GET /runs``)."""
    persisted = set(actions) - set(transient)
    router = APIRouter(prefix=f'/api/v2/simulations/{{simulation_id}}/{name}', tags=[name])

    def simulation(simulation_id):
        try:
            stored = library.get('simulation', simulation_id)
        except (KeyError, ValueError) as exc:
            raise HTTPException(404, 'Simulation not found') from exc
        if not accepts(stored):
            raise HTTPException(422, unsuitable)
        return stored

    def record(simulation_id):
        return next((r for r in library.list_records(record_kind) if r.get('simulation_id') == simulation_id), None)

    @router.get('', name=f'get_{name}')
    def get_section(simulation_id: str):
        simulation(simulation_id)
        found = record(simulation_id)
        defaults = service.default()
        if not found:
            return {'simulation_id': simulation_id, 'config': defaults, 'revision': None}
        # settings added after the record was saved start at their defaults (one level into every group)
        stored = found['config']
        merged = {k: ({**v, **stored[k]} if isinstance(v, dict) and isinstance(stored.get(k), dict) else stored.get(k, v))
                  for k, v in defaults.items()}
        return {**found, 'config': {**stored, **merged}}

    @router.put('', name=f'save_{name}')
    def save_section(simulation_id: str, request: SectionRequest):
        stored = simulation(simulation_id)
        existing = record(simulation_id)
        document = {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'version': stored.get('version'),
                    'config': request.config}
        try:
            return library.save(record_kind, document, existing['id'] if existing else None, request.expected_revision)
        except ValueError as exc:
            raise HTTPException(422, str(exc)) from exc

    @router.get('/runs', name=f'{name}_runs')
    def latest_runs(simulation_id: str):
        """The latest result of every run of the section for this version, with the settings it was computed with."""
        simulation(simulation_id)
        return {r['action']: {k: r[k] for k in ('result', 'config', 'at')}
                for r in library.find_records('section_run', simulation_id) if r.get('section') == name}

    def keep_run(stored, simulation_id, action, config, result):
        previous = next((r for r in library.find_records('section_run', simulation_id)
                         if r.get('section') == name and r.get('action') == action), None)
        return library.save('section_run', {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'section': name,
                                            'action': action, 'config': config, 'result': jsonable_encoder(result), 'at': library.now()},
                            previous['id'] if previous else None)

    @router.post('/optimisation', name=f'{name}_optimisation')
    def keep_optimisation(simulation_id: str, request: OptimisationRequest):
        """The latest optimisation opened from the section (its advice and optimum), shown in the section until applied."""
        stored = simulation(simulation_id)
        found = record(simulation_id)
        return keep_run(stored, simulation_id, 'optimisation', found['config'] if found else service.default(),
                        {**request.model_dump(), 'applied': False})

    def endpoint(path, action):
        def run(simulation_id: str, request: SectionRunRequest):
            stored = simulation(simulation_id)
            found = record(simulation_id)
            config = request.config if request.config is not None else found['config'] if found else service.default()
            try:
                result = action(stored, request, config)
            except error as exc:
                raise HTTPException(422, str(exc)) from exc
            if path in persisted:  # every run is kept (the latest per action), so leaving the page loses nothing
                keep_run(stored, simulation_id, path, config, result)
            return result
        return run

    if apply is not None:
        @router.post('/apply', name=f'{name}_apply')
        def apply_optimum(simulation_id: str, request: OptimumRequest):
            stored = simulation(simulation_id)
            existing = record(simulation_id)
            config = existing['config'] if existing else service.default()
            try:
                out = apply(stored, config, request.block_settings, request.spec)
            except error as exc:
                raise HTTPException(422, str(exc)) from exc
            target = stored
            if out['spec_changes'] and stored.get('kind') == 'rotor':
                # the rotor changes go to the version, or to a new version when this one has been run (geometry locked)
                from nova.transport.mixed_api import adopt_rotor_changes
                target = adopt_rotor_changes(simulation_id, out['spec_changes'])
                if target['id'] != simulation_id:
                    existing = record(target['id'])
            document = {'project_id': target.get('project_id'), 'simulation_id': target['id'], 'version': target.get('version'),
                        'config': out['config']}
            revision = (existing or {}).get('revision') if target['id'] != simulation_id or request.expected_revision is None \
                else request.expected_revision
            try:
                saved = library.save(record_kind, document, existing['id'] if existing else None, revision)
            except ValueError as exc:
                raise HTTPException(422, str(exc)) from exc
            kept = next((r for r in library.find_records('section_run', simulation_id)
                         if r.get('section') == name and r.get('action') == 'optimisation'), None)
            if kept:
                library.save('section_run', {**kept, 'result': {**kept['result'], 'applied': True}}, kept['id'])
            return {**out, 'record': saved, 'simulation_id': target['id'], 'version': target.get('version'),
                    'new_version': target['id'] != simulation_id}

    for path, action in actions.items():
        router.add_api_route(f'/{path}', endpoint(path, action), methods=['POST'], name=f'{name}_{path}')
    return router


def rotor_kind(stored):
    return ((stored.get('configuration') or {}).get('spec') or {}).get('kind') if stored.get('kind') == 'rotor' else None


def spec_of(stored):
    return stored['configuration']['spec']
