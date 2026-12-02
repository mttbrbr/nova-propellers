"""Air-propeller sections API: requirements, motor and installation of an air-propeller version and their runs."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from nova.application import drone as drone_service
from nova.application import propeller as service
from nova.infrastructure import library

router = APIRouter(prefix='/api/v2/simulations/{simulation_id}/propeller', tags=['propeller'])


class PropellerRequest(BaseModel):
    config: dict
    expected_revision: int | None = None


class PropellerRunRequest(BaseModel):
    config: dict | None = None
    canonical: dict | None = None
    airfoil: str | None = None


def _simulation(simulation_id):
    try:
        stored = library.get('simulation', simulation_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, 'Simulation not found') from exc
    spec = (stored.get('configuration') or {}).get('spec') or {}
    # an air propeller is a native propeller simulation (its blade from the Rotor section) or a rotor-engine propeller
    if stored.get('kind') not in ('propeller', 'rotor') or (stored.get('kind') == 'rotor' and spec.get('kind') != 'propeller'):
        raise HTTPException(422, 'The propeller sections need an air-propeller version')
    return stored


def _spec(stored, request):
    if stored.get('kind') == 'rotor':
        return stored['configuration']['spec']
    if not request.canonical or not request.canonical.get('stations'):
        raise HTTPException(422, 'The propeller has no geometry yet: design and preview it in the Rotor section')
    return drone_service.propeller_spec({'propeller': {'source': 'design'}}, request.canonical, request.airfoil)[0]


def _record(simulation_id):
    found = [r for r in library.list_records('propeller_sections') if r.get('simulation_id') == simulation_id]
    return found[0] if found else None


def _config(simulation_id, request):
    if request.config is not None:
        return request.config
    record = _record(simulation_id)
    return record['config'] if record else service.default()


@router.get('')
def get_propeller(simulation_id: str):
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
def save_propeller(simulation_id: str, request: PropellerRequest):
    stored = _simulation(simulation_id)
    existing = _record(simulation_id)
    document = {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'version': stored.get('version'),
                'config': request.config}
    try:
        return library.save('propeller_sections', document, existing['id'] if existing else None, request.expected_revision)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _run(simulation_id, request, action):
    stored = _simulation(simulation_id)
    try:
        return action(_spec(stored, request), _config(simulation_id, request))
    except service.PropellerServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/requirements')
def propeller_requirements(simulation_id: str, request: PropellerRunRequest):
    return _run(simulation_id, request, service.requirements)


@router.post('/motor')
def propeller_motor(simulation_id: str, request: PropellerRunRequest):
    return _run(simulation_id, request, service.motor_map)


@router.post('/installation')
def propeller_installation(simulation_id: str, request: PropellerRunRequest):
    return _run(simulation_id, request, service.installation)
