import { AudioLines, Database, Fan, FlaskConical, Gauge, GitBranch, GitCompareArrows, Settings, Ship, Wrench, Zap } from 'lucide-react';
import { IconButton } from '../ui/controls.jsx';

// Every project type has the same seven sections, in the same order and with the same icon; only their content changes
// (a section without content for a type stays, with a note). The shared workspaces follow.
export const SECTIONS = ['system', 'design', 'power', 'structure', 'dynamics', 'acoustics', 'workflow'];
const BASE = {
  system: { label: 'System', icon: Ship },
  design: { label: 'Rotor', icon: Fan },
  power: { label: 'Power', icon: Zap },
  structure: { label: 'Structure', icon: Wrench },
  dynamics: { label: 'Dynamics', icon: Gauge },
  acoustics: { label: 'Acoustics', icon: AudioLines },
  workflow: { label: 'Workflow', icon: GitBranch },
};
// What each section holds for each project type (shown as the tooltip detail and in the section notes).
export const SECTION_CONTENT = {
  hawt: { system: 'Site and turbine', design: 'Rotor design and analysis', power: 'Drivetrain, power curve and energy',
    structure: 'Blade, hub, nacelle, tower and foundation', dynamics: 'Control and design loads', acoustics: 'Rotor noise at the receptors' },
  vawt: { system: 'Site and turbine', design: 'Rotor design and analysis', power: 'Energy', structure: 'Blades and struts', dynamics: 'Control and loads', acoustics: 'Rotor noise' },
  marine: { system: 'Hull: resistance and interaction', design: 'Propeller design and analysis', power: 'Propulsion and engine',
    structure: 'Propeller blade', dynamics: 'Wake field and cavitation', acoustics: 'Underwater radiated noise' },
  propeller: { system: 'Requirements', design: 'Propeller design and analysis', power: 'Motor', structure: 'Propeller blade',
    dynamics: 'Installation and inflow', acoustics: 'Propeller noise: tones and broadband' },
  drone: { system: 'Vehicle: layout, masses, performance', design: 'Propeller design and analysis', power: 'Motor and battery',
    structure: 'Frame: arm and body modes against the rotor bands', dynamics: 'Flight control', acoustics: 'Vehicle noise in hover and forward flight' },
  workflow: { system: 'Not used in a free workflow', design: 'Rotor design and analysis', power: 'Not used in a free workflow',
    structure: 'Structure of the open version', dynamics: 'Not used in a free workflow', acoustics: 'Not used in a free workflow' },
};
const SHARED = [
  { id: 'comparisons', label: 'Comparisons', icon: GitCompareArrows, detail: 'Compare runs across projects' },
  { id: 'studies', label: 'Studies', icon: FlaskConical, detail: 'Sweeps and solver comparisons' },
  { id: 'library', label: 'Library', icon: Database, detail: 'Airfoils, polars, models and archives' },
  { id: 'settings', label: 'Settings', icon: Settings, detail: 'Integrations and shortcuts' },
];

export function workspacesFor(projectType = 'propeller') {
  const content = SECTION_CONTENT[projectType] || SECTION_CONTENT.propeller;
  return [...SECTIONS.map((id) => ({ id, ...BASE[id], detail: id === 'workflow' ? 'Block workflows with constraints, templates and optimisers' : content[id] })),
    ...SHARED];
}

export const workspaces = workspacesFor('propeller');

export default function WorkspaceRail({ workspace, onSelect, projectType }) {
  const items = workspacesFor(projectType);
  return <nav aria-label="Workspaces" className="flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-nv-line px-3 py-1.5 md:w-14 md:flex-col md:overflow-visible md:border-b-0 md:border-r md:px-0 md:py-3">
    {items.map((item, index) => <span key={item.id} className={`${item.id === 'settings' ? 'md:mt-auto' : ''} ${index === SECTIONS.length ? 'md:mt-2 md:border-t md:border-nv-line md:pt-2' : ''}`}>
      <IconButton label={item.label} shortcut={item.detail} icon={item.icon} tooltipSide="right"
        active={workspace === item.id} aria-current={workspace === item.id ? 'page' : undefined} onClick={() => onSelect(item.id)}
        className={workspace === item.id ? '!text-nv-accent' : ''} /></span>)}
  </nav>;
}
