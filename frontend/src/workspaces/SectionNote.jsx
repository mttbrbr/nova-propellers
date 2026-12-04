import { GitBranch } from 'lucide-react';
import { SECTION_CONTENT } from '../shell/WorkspaceRail.jsx';
import { Button } from '../ui/controls.jsx';

// A section that has no dedicated page yet for the project type: what it will hold, and the ready-made block
// workflows that already cover it (they open in the Workflow section, where any value can be optimised).
const TEMPLATES = {
  hawt: {
    system: [['hawt_rated_design', 'Rated design with limits'], ['wind_farm_aep', 'Wind farm: wake losses, energy and cost']],
    power: [['rotor_economics_chain', 'Performance map, strategy, energy and cost'], ['lcoe_optimization', 'LCOE optimisation over the whole chain']],
    dynamics: [['turbine_control', 'Variable-speed, pitch-regulated control'], ['aeroelastic_turbine', 'Aeroelastic turbine in closed loop'],
      ['lqr_aeroelastic', 'LQR pitch control'], ['design_load_cases', 'Design load cases']],
  },
  vawt: { system: [], power: [['vawt_dmst_study', 'VAWT streamtube study with corrections']], dynamics: [] },
  propeller: { system: [['propeller_sweep', 'Propeller diameter sweep']], power: [['drone_quad_performance', 'Propeller, motor and battery (quadcopter)']],
    dynamics: [] },
  marine: { system: [], power: [], dynamics: [] },
  drone: { system: [], power: [], dynamics: [] },
  workflow: { system: [], power: [], dynamics: [] },
};

export default function SectionNote({ projectType = 'propeller', section, onOpenTemplate }) {
  const content = (SECTION_CONTENT[projectType] || SECTION_CONTENT.propeller)[section];
  const templates = (TEMPLATES[projectType] || {})[section] || [];
  const free = projectType === 'workflow';
  return <div className="mx-auto mt-16 flex w-full max-w-2xl flex-col gap-4 p-6">
    <h2 className="m-0 text-lg font-semibold text-nv-ink-strong">{{ system: 'System', power: 'Power', dynamics: 'Dynamics', acoustics: 'Acoustics' }[section]} · {content}</h2>
    <p className="m-0 text-[13px] leading-relaxed text-nv-muted">
      {free ? 'A free-workflow project has no guided sections: build the study in the Workflow section.'
        : 'This section does not have its own page for this project type yet. Every project type keeps the same sections in the same order, so it stays here; '
          + (templates.length ? 'meanwhile these ready-made workflows cover it, and any of their values can be optimised:' : 'its models are planned.')}
    </p>
    {templates.length > 0 && <ul className="m-0 flex list-none flex-col gap-2 p-0">
      {templates.map(([id, label]) => <li key={id} className="flex items-center justify-between gap-3 rounded-lg border border-nv-line px-3.5 py-2.5">
        <span className="text-[13px] text-nv-reference">{label}</span>
        <Button onClick={() => onOpenTemplate?.(id)}><GitBranch size={14} aria-hidden="true" /> Open in Workflow</Button>
      </li>)}
    </ul>}
  </div>;
}
