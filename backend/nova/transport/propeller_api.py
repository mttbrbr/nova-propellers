"""Air-propeller sections API: requirements, motor and installation of an air-propeller version."""
from fastapi import HTTPException

from nova.application import drone as drone_service
from nova.application import propeller as service
from nova.transport.section_api import rotor_kind, section_router, spec_of


def _accepts(stored):
    # a native propeller simulation (its blade from the Rotor section) or a rotor-engine propeller
    return stored.get('kind') == 'propeller' or rotor_kind(stored) == 'propeller'


def _spec(stored, request):
    if stored.get('kind') == 'rotor':
        return spec_of(stored)
    if not request.canonical or not request.canonical.get('stations'):
        raise HTTPException(422, 'The propeller has no geometry yet: design and preview it in the Rotor section')
    return drone_service.propeller_spec({'propeller': {'source': 'design'}}, request.canonical, request.airfoil)[0]


def _on_blade(action):
    return lambda stored, request, config: action(_spec(stored, request), config)


router = section_router('propeller', 'propeller_sections', service, service.PropellerServiceError, _accepts,
                        {'requirements': _on_blade(service.requirements), 'motor': _on_blade(service.motor_map),
                         'installation': _on_blade(service.installation)},
                        'The propeller sections need an air-propeller version')
