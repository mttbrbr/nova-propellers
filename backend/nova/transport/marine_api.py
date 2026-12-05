"""Marine sections API: hull, propulsion and wake of a marine-propeller version and the optimisation workflow."""
from nova.application import marine as service
from nova.transport.section_api import rotor_kind, section_router, spec_of


def _on_spec(action):
    return lambda stored, request, config: action(spec_of(stored), config)


router = section_router('marine', 'marine', service, service.MarineServiceError, lambda s: rotor_kind(s) == 'marine',
                        {name: _on_spec(getattr(service, name)) for name in ('propulsion', 'wake', 'acoustics', 'workflow')},
                        'The marine sections need a marine propeller version',
                        apply=lambda stored, config, settings, spec: service.apply_optimum(spec_of(stored), config, settings, spec))
