"""Drone sections API: the drone configuration of a project version, its performance and its flight simulation."""
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from nova.application import drone as service
from nova.infrastructure import library

router = APIRouter(prefix='/api/v2/simulations/{simulation_id}/drone', tags=['drone'])


class DroneRequest(BaseModel):
    config: dict
    expected_revision: int | None = None


class DroneRunRequest(BaseModel):
    config: dict | None = None
    canonical: dict | None = None
    airfoil: str | None = None
    compare: bool = False


def _simulation(simulation_id):
    try:
        return library.get('simulation', simulation_id)
    except (KeyError, ValueError) as exc:
        raise HTTPException(404, 'Simulation not found') from exc


def _record(simulation_id):
    found = [r for r in library.list_records('drone') if r.get('simulation_id') == simulation_id]
    return found[0] if found else None


@router.get('')
def get_drone(simulation_id: str):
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
def save_drone(simulation_id: str, request: DroneRequest):
    stored = _simulation(simulation_id)
    existing = _record(simulation_id)
    document = {'project_id': stored.get('project_id'), 'simulation_id': simulation_id, 'version': stored.get('version'),
                'config': request.config}
    try:
        return library.save('drone', document, existing['id'] if existing else None, request.expected_revision)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


def _config(simulation_id, request):
    if request.config is not None:
        return request.config
    record = _record(simulation_id)
    return record['config'] if record else service.default()


@router.post('/performance')
def drone_performance(simulation_id: str, request: DroneRunRequest):
    _simulation(simulation_id)
    try:
        return service.performance(_config(simulation_id, request), request.canonical, request.airfoil)
    except service.DroneServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/acoustics')
def drone_acoustics(simulation_id: str, request: DroneRunRequest):
    _simulation(simulation_id)
    try:
        return service.acoustics(_config(simulation_id, request), request.canonical, request.airfoil)
    except service.DroneServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/flight')
def drone_flight(simulation_id: str, request: DroneRunRequest):
    _simulation(simulation_id)
    try:
        return service.flight(_config(simulation_id, request), request.canonical, request.airfoil, compare=request.compare)
    except service.DroneServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/workflow')
def drone_workflow(simulation_id: str, request: DroneRunRequest):
    _simulation(simulation_id)
    try:
        return service.workflow(_config(simulation_id, request), request.canonical, request.airfoil)
    except service.DroneServiceError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post('/gazebo')
def drone_gazebo(simulation_id: str, request: DroneRunRequest):
    """The vehicle as a Gazebo (gz-sim) SDF world, with the rotor constants fitted to the propeller model."""
    _simulation(simulation_id)
    try:
        return service.gazebo_world(_config(simulation_id, request), request.canonical, request.airfoil)
    except service.DroneServiceError as exc:
        raise HTTPException(422, str(exc)) from exc

