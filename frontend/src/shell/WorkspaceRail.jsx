import { BatteryCharging, Database, Fan, FlaskConical, Gauge, GitBranch, GitCompareArrows, Layers3, Plane, Settings, Wrench } from 'lucide-react';
import { IconButton } from '../ui/controls.jsx';

export const workspaces = [
  { id: 'design', label: 'Design', icon: Layers3, detail: 'Sizing, geometry, analysis and results' },
  { id: 'structure', label: 'Structure', icon: Wrench, detail: 'Blade, hub, nacelle and tower: modes, Campbell, deflection' },
  { id: 'comparisons', label: 'Comparisons', icon: GitCompareArrows, detail: 'Compare runs across projects' },
  { id: 'studies', label: 'Studies', icon: FlaskConical, detail: 'Sweeps and solver comparisons' },
  { id: 'workflow', label: 'Workflow', icon: GitBranch, detail: 'Block workflows with constraints and templates' },
  { id: 'library', label: 'Library', icon: Database, detail: 'Airfoils, polars, models and archives' },
  { id: 'settings', label: 'Settings', icon: Settings, detail: 'Integrations and shortcuts' },
];

// A drone project opens its own sections: the vehicle first, the propeller design (the Design stages), propulsion,
// structure and control, then the shared workspaces.
export const droneWorkspaces = [
  { id: 'vehicle', label: 'Vehicle', icon: Plane, detail: 'Layout, masses and performance: hover, endurance, forward flight' },
  { id: 'design', label: 'Propeller', icon: Fan, detail: 'Propeller design: sizing, geometry, analysis and results' },
  { id: 'propulsion', label: 'Propulsion', icon: BatteryCharging, detail: 'Motor and battery' },
  { id: 'structure', label: 'Structure', icon: Wrench, detail: 'Propeller blade: sections, modes, deflection' },
  { id: 'control', label: 'Control', icon: Gauge, detail: 'Flight controller and closed-loop simulation' },
  ...workspaces.filter((w) => !['design', 'structure'].includes(w.id)),
];

export function workspacesFor(projectType) {
  return projectType === 'drone' ? droneWorkspaces : workspaces;
}

export default function WorkspaceRail({ workspace, onSelect, projectType }) {
  return <nav aria-label="Workspaces" className="flex shrink-0 items-center gap-1.5 overflow-x-auto border-b border-nv-line px-3 py-1.5 md:w-14 md:flex-col md:overflow-visible md:border-b-0 md:border-r md:px-0 md:py-3">
    {workspacesFor(projectType).map((item) => <span key={item.id} className={item.id === 'settings' ? 'md:mt-auto' : ''}><IconButton label={item.label} icon={item.icon} tooltipSide="right"
      active={workspace === item.id} aria-current={workspace === item.id ? 'page' : undefined} onClick={() => onSelect(item.id)}
      className={workspace === item.id ? '!text-nv-accent' : ''} /></span>)}
  </nav>;
}
