import { useEffect, useState } from 'react';
import { Minus, Play, Plus, Save, Sigma } from 'lucide-react';
import { Button, Disclosure, StatusDot } from '../ui/controls.jsx';

// Shared pieces of the section pages (System, Power, Dynamics) so that every project type looks and works alike:
// a sheet of collapsible groups on the left, results in the centre, context on the right, and in the header the same
// three actions — Save, Optimise (opens the section as a workflow with an optimiser) and the run.

const field = 'h-8 w-full min-w-0 rounded-md border border-nv-edge bg-nv-chrome px-2 font-mono text-[12.5px] text-nv-ink focus:border-nv-accent focus:outline-none';

// Number in display units (SI = display × scale); empty stays null.
export function NumberInput({ label, unit, value, scale = 1, onChange, placeholder = 'not given' }) {
  const shown = value == null ? '' : String(Number((value / scale).toPrecision(6)));
  const [text, setText] = useState(shown);
  useEffect(() => { setText(shown); }, [shown]);
  return <label className="grid grid-cols-[132px_minmax(0,1fr)_48px] items-center gap-2 text-[12.5px] text-nv-muted">{label}
    <input aria-label={label} inputMode="decimal" className={`${field} ${value == null ? 'border-nv-warn/40' : ''}`} value={text} placeholder={placeholder}
      onChange={(e) => setText(e.target.value)}
      onBlur={() => { const t = text.trim(); const n = Number(t); onChange(t === '' ? null : Number.isFinite(n) ? n * scale : value); }} />
    <span className="text-xs">{unit}</span></label>;
}

export function Group({ title, summary, tone = 'ok', defaultOpen, children }) {
  return <Disclosure title={<span className="inline-flex items-center gap-2"><StatusDot tone={tone} />{title}</span>} summary={summary} defaultOpen={defaultOpen}>
    <div className="flex flex-col gap-2">{children}</div></Disclosure>;
}

export function SectionHeader({ title, context, kind, busy, dirty, onSave, onOptimise, runLabel, onRun }) {
  return <header className="flex flex-wrap items-center gap-3 border-b border-nv-line px-4 py-2.5">
    <span className="text-[13px] font-medium text-nv-ink-strong">{title}</span>
    <span className="text-[12.5px] text-nv-muted">{context.simulationName} · v {context.version} · {kind}</span>
    <span className="flex-1" />
    <Button disabled={busy || !dirty} onClick={onSave}><Save size={14} aria-hidden="true" /> Save</Button>
    {onOptimise && <Button disabled={busy} onClick={onOptimise}><Sigma size={14} aria-hidden="true" /> Optimise</Button>}
    <Button variant="primary" disabled={busy} onClick={onRun}><Play size={14} aria-hidden="true" /> {busy ? 'Running…' : runLabel}</Button>
  </header>;
}

export function SectionLayout({ header, sheet, centre, side }) {
  return <div className="relative flex min-h-0 flex-1 flex-col">
    {header}
    <div className="flex min-h-0 flex-1 flex-col lg:flex-row">
      <aside className="w-full shrink-0 overflow-y-auto border-b border-nv-line px-4 lg:w-[380px] lg:border-b-0 lg:border-r">{sheet}</aside>
      <main className="flex min-h-0 min-w-0 flex-1 flex-col gap-5 overflow-y-auto p-5">{centre}</main>
      <aside className="flex w-full shrink-0 flex-col gap-4 overflow-y-auto border-t border-nv-line p-4 lg:w-[360px] lg:border-l lg:border-t-0">{side}</aside>
    </div>
  </div>;
}

export function Notes({ notes }) {
  if (!notes?.length) return null;
  return <ul className="m-0 flex list-none flex-col gap-1.5 p-0 text-xs text-nv-muted">{notes.map((n) => <li key={n}>{n}</li>)}</ul>;
}

function NumberCell({ label, value, scale = 1, onChange }) {
  const shown = value == null ? '' : String(Number((value / scale).toPrecision(6)));
  const [text, setText] = useState(shown);
  useEffect(() => { setText(shown); }, [shown]);
  return <input aria-label={label} inputMode="decimal" value={text} onChange={(e) => setText(e.target.value)}
    onBlur={() => { const n = Number(text); onChange(Number.isFinite(n) && text.trim() !== '' ? n * scale : value); }}
    className={`${field} px-1.5`} />;
}

// A table of numeric points edited in place: + adds a row continuing the last one, − removes a row (down to minRows).
// columns: [{ key, label, scale }]; each cell shows value / scale.
export function PointTable({ columns, rows, onChange, minRows = 1, newRow, addLabel = 'Add a point', rowLabel = 'point' }) {
  const set = (i, key, value) => onChange(rows.map((r, j) => (j === i ? { ...r, [key]: value } : r)));
  const grid = { gridTemplateColumns: `repeat(${columns.length}, minmax(0, 1fr)) 32px` };
  return <div className="flex flex-col gap-1.5">
    <div className="grid gap-1.5 text-xs text-nv-muted" style={grid}>{columns.map((c) => <span key={c.key}>{c.label}</span>)}<span /></div>
    {rows.map((r, i) => <div key={i} className="grid items-center gap-1.5" style={grid}>
      {columns.map((c) => <NumberCell key={c.key} label={`${c.label} ${i + 1}`} value={r[c.key]} scale={c.scale} onChange={(v) => set(i, c.key, v)} />)}
      <button type="button" aria-label={`Remove ${rowLabel} ${i + 1}`} disabled={rows.length <= minRows} onClick={() => onChange(rows.filter((_, j) => j !== i))}
        className="grid h-8 w-8 place-items-center rounded-md text-nv-muted hover:bg-nv-hover disabled:opacity-30"><Minus size={14} aria-hidden="true" /></button>
    </div>)}
    <button type="button" onClick={() => onChange([...rows, newRow(rows[rows.length - 1])])}
      className="inline-flex h-8 items-center gap-1.5 self-start rounded-md px-2 text-[12.5px] text-nv-accent hover:bg-nv-hover"><Plus size={14} aria-hidden="true" /> {addLabel}</button>
  </div>;
}
