import { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Button } from '../ui/controls.jsx';

// A new project starts by choosing its type: it decides which sections open in the rail and which blocks the
// workflow proposes. The sections keep the same names across types; their content changes.
export const PROJECT_TYPES = [
  { id: 'hawt', label: 'Wind turbine (horizontal axis)', detail: 'Rotor, structure with tower and foundation, control, loads, wind farm.',
    sections: 'Design · Structure · Workflow', family: 'hawt' },
  { id: 'vawt', label: 'Wind turbine (vertical axis)', detail: 'Darrieus and H-rotors: streamtube models.', sections: 'Design · Workflow', family: 'vawt' },
  { id: 'marine', label: 'Marine propeller', detail: 'B-series, hull interaction, cavitation, blade structure.', sections: 'Design · Structure · Workflow', family: 'marine' },
  { id: 'propeller', label: 'Air propeller', detail: 'One propeller: geometry, K_T–J performance, blade structure.', sections: 'Design · Structure · Workflow', family: 'propeller' },
  { id: 'drone', label: 'Drone', detail: 'Multirotor and coaxial vehicles: start from the vehicle; the propeller is designed inside the project.',
    sections: 'Vehicle · Propeller · Propulsion · Structure · Control · Workflow', family: 'propeller', badge: 'New' },
  { id: 'workflow', label: 'Free workflow', detail: 'Only the block canvas, without guided sections: for studies that follow no type.',
    sections: 'Workflow', family: 'propeller' },
];

export const DRONE_VEHICLES = [['quad_x', 'Multirotor'], ['x8', 'Coaxial (X8)'], ['y6', 'Coaxial (Y6)'], ['single', 'Thrust unit only']];

export default function ProjectTypeChooser({ initial = 'propeller', onCancel, onConfirm }) {
  const [type, setType] = useState(initial);
  const [vehicle, setVehicle] = useState('quad_x');
  const dialog = useRef(null);
  const cancel = useRef(onCancel);
  cancel.current = onCancel;
  useEffect(() => {
    dialog.current?.querySelector('[aria-pressed="true"]')?.focus();
    const onKey = (event) => { if (event.key === 'Escape') { event.preventDefault(); cancel.current(); } };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, []);

  return createPortal(<div className="fixed inset-0 z-50 grid place-items-center overflow-y-auto bg-black/70 p-6" onMouseDown={(event) => { if (event.target === event.currentTarget) onCancel(); }}>
    <div ref={dialog} role="dialog" aria-modal="true" aria-labelledby="project-type-title" className="flex w-[960px] max-w-full flex-col gap-5 rounded-xl border border-nv-edge bg-nv-panel p-6 shadow-2xl shadow-black/50">
      <div>
        <h2 id="project-type-title" className="m-0 text-lg font-semibold text-nv-ink-strong">What are you designing?</h2>
        <p className="m-0 mt-1 text-[13px] text-nv-muted">The project type decides which sections open on the left and which blocks the workflow proposes.</p>
      </div>
      <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
        {PROJECT_TYPES.map((t) => <button key={t.id} type="button" aria-pressed={type === t.id} onClick={() => setType(t.id)}
          onDoubleClick={() => onConfirm({ type: t.id, vehicle })}
          className={`flex flex-col gap-2 rounded-lg border p-4 text-left transition ${type === t.id ? 'border-nv-accent bg-nv-accent/10' : 'border-nv-edge hover:bg-nv-raised'}`}>
          <span className="flex items-center justify-between gap-2 text-[14px] font-medium text-nv-ink-strong">{t.label}
            {t.badge && <span className="rounded bg-nv-accent px-1.5 py-0.5 text-[10.5px] font-semibold text-nv-canvas">{t.badge}</span>}</span>
          <span className="text-[12.5px] leading-snug text-nv-muted">{t.detail}</span>
          <span className="font-mono text-[11.5px] text-nv-reference">{t.sections}</span>
        </button>)}
      </div>
      {type === 'drone' && <div className="flex flex-col gap-2">
        <span className="text-[13px] text-nv-reference">Vehicle type (it can be changed later in the Vehicle section)</span>
        <div className="flex flex-wrap gap-2">{DRONE_VEHICLES.map(([id, label]) => <button key={id} type="button" aria-pressed={vehicle === id} onClick={() => setVehicle(id)}
          className={`h-8 rounded-md border px-3 text-[13px] ${vehicle === id ? 'border-nv-accent text-nv-ink-strong' : 'border-nv-edge text-nv-muted hover:text-nv-ink'}`}>{label}</button>)}
          <span className="self-center text-xs text-nv-muted">Fixed-wing VTOL: coming later.</span></div>
      </div>}
      <div className="flex justify-end gap-2">
        <Button onClick={onCancel}>Cancel</Button>
        <Button variant="primary" onClick={() => onConfirm({ type, vehicle })}>Create project</Button>
      </div>
    </div>
  </div>, document.body);
}
