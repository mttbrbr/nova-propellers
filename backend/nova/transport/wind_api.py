"""Wind-turbine sections API: site, power, dynamics and noise of a HAWT or VAWT version."""
from nova.application import wind as service
from nova.transport.section_api import rotor_kind, section_router, spec_of


def _on_spec(action):
    return lambda stored, request, config: action(spec_of(stored), config)


router = section_router('wind', 'wind', service, service.WindServiceError, lambda s: rotor_kind(s) in ('hawt', 'vawt'),
                        {name: _on_spec(getattr(service, name)) for name in ('site', 'power', 'dynamics', 'acoustics')},
                        'The wind sections need a wind-turbine version',
                        apply=lambda stored, config, settings, spec: service.apply_optimum(spec_of(stored), config, settings, spec))
