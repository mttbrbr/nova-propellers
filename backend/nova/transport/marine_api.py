"""Marine sections API: hull, propulsion and wake data of a marine version, their runs and the optimisation workflow."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from nova.application import marine as service
from nova.infrastructure import library

router = APIRouter(prefix='/api/v2/simulations/{simulation_id}/marine', tags=['marine'])


class MarineRequest(BaseModel):
    config: dict
    expected_revision: int | None = None


class MarineRunRequest(BaseModel):
    config: dict | None = None


def _simulation(simulation_id):
    try:
        stored = library.get('simulation', simulation_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, 'Simulation not found') from exc
    spec = (stored.get('configuration') or {}).get('spec') or {}
    if stored.get('kind') != 'rotor' or spec.get('kind') != 'marine':
        raise HTTPException(422, 'The marine sections need a marine propeller version')
    return stored


def _record(simulation_id):
    found = [r for r in library.list_records('marine') if r.get('simulation_id') == simulation_id]
    return found[0] if found else None


def _config(simulation_id, request):
    if request.config is not None:
        return request.config
    record = _record(simulation_id)
    return record['config'] if record else service.default()


@router.get('')
def get_marine(simulation_id: str):
    _simulation(simulation_id)
    record = _record(simulation_id)
    defaults = service.default()
    if record:
        stored = record['config']
        merged = {k: ({**v, **stored[k]} if isinstance(v, dict) and isinstance(stored.get(k), dict) else stored.get(k, v))
                  for k, v in defaults.items()}
        return {**record, 'config': {**stored, **merged}}
    return {'simulation_id': simulation_id, 'config': defaults, 'revision': None}


@router.put('')
def save_marine(simulation_id: str, request: MarineRequest):
    stored = _simulation(simulation_id)
    existing = _record(simulation_id)
    document = {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'version': stored.get('version'),
                'config': request.config}
    try:
        return library.save('marine', document, existing['id'] if existing else None, request.expected_revision)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _run(simulation_id, request, action):
    stored = _simulation(simulation_id)
    try:
        return action(stored['configuration']['spec'], _config(simulation_id, request))
    except service.MarineServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/propulsion')
def marine_propulsion(simulation_id: str, request: MarineRunRequest):
    return _run(simulation_id, request, service.propulsion)


@router.post('/wake')
def marine_wake(simulation_id: str, request: MarineRunRequest):
    return _run(simulation_id, request, service.wake)


@router.post('/workflow')
def marine_workflow(simulation_id: str, request: MarineRunRequest):
    return _run(simulation_id, request, service.workflow)
