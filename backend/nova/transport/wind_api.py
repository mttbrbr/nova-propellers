"""Wind-turbine sections API: site and power data of a HAWT or VAWT version and their runs."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from nova.application import wind as service
from nova.infrastructure import library

router = APIRouter(prefix='/api/v2/simulations/{simulation_id}/wind', tags=['wind'])


class WindRequest(BaseModel):
    config: dict
    expected_revision: int | None = None


class WindRunRequest(BaseModel):
    config: dict | None = None


def _simulation(simulation_id):
    try:
        stored = library.get('simulation', simulation_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, 'Simulation not found') from exc
    spec = (stored.get('configuration') or {}).get('spec') or {}
    if stored.get('kind') != 'rotor' or spec.get('kind') not in ('hawt', 'vawt'):
        raise HTTPException(422, 'The wind sections need a wind-turbine version')
    return stored


def _record(simulation_id):
    found = [r for r in library.list_records('wind') if r.get('simulation_id') == simulation_id]
    return found[0] if found else None


def _config(simulation_id, request):
    if request.config is not None:
        return request.config
    record = _record(simulation_id)
    return record['config'] if record else service.default()


@router.get('')
def get_wind(simulation_id: str):
    _simulation(simulation_id)
    record = _record(simulation_id)
    defaults = service.default()
    if record:  # settings added after the record was saved start at their defaults (one level into every group)
        stored = record['config']
        merged = {k: ({**v, **stored[k]} if isinstance(v, dict) and isinstance(stored.get(k), dict) else stored.get(k, v))
                  for k, v in defaults.items()}
        return {**record, 'config': {**stored, **merged}}
    return {'simulation_id': simulation_id, 'config': defaults, 'revision': None}


@router.put('')
def save_wind(simulation_id: str, request: WindRequest):
    stored = _simulation(simulation_id)
    existing = _record(simulation_id)
    document = {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'version': stored.get('version'),
                'config': request.config}
    try:
        return library.save('wind', document, existing['id'] if existing else None, request.expected_revision)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _run(simulation_id, request, action):
    stored = _simulation(simulation_id)
    try:
        return action(stored['configuration']['spec'], _config(simulation_id, request))
    except service.WindServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/site')
def wind_site(simulation_id: str, request: WindRunRequest):
    return _run(simulation_id, request, service.site)


@router.post('/power')
def wind_power(simulation_id: str, request: WindRunRequest):
    return _run(simulation_id, request, service.power)


@router.post('/dynamics')
def wind_dynamics(simulation_id: str, request: WindRunRequest):
    return _run(simulation_id, request, service.dynamics)


@router.post('/acoustics')
def wind_acoustics(simulation_id: str, request: WindRunRequest):
    return _run(simulation_id, request, service.acoustics)
