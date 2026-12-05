import { useEffect, useState } from 'react';
import { ChevronDown, ChevronRight, Minus, Play, Plus, Save, Sigma } from 'lucide-react';
import { request } from '../backend.js';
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

// The design-sheet page of the rotor Design section, for the section pages: on the left an accordion of sections with
// one open (status dot and one-line summary when closed), the open section's inputs below its title; centre views
// with tabs; on the right the latest-run card, a square picture and the data linked to the open view.
export function SheetLayout({ header, title, sections, open, onOpen, views, view, onView, centre, side }) {
  return <div className="relative flex min-h-0 flex-1 flex-col">
    {header}
    <div className="grid min-h-0 flex-1 grid-cols-1 md:grid-cols-[340px_minmax(0,1fr)] xl:grid-cols-[340px_minmax(0,1fr)_480px] xl:overflow-hidden wide:grid-cols-[360px_minmax(0,1fr)_600px]">
      <aside aria-label={`${title} sheet`} className="flex min-w-0 flex-col gap-2 border-b border-nv-line px-4 py-5 md:row-span-2 md:border-b-0 md:border-r xl:row-span-1 xl:h-full xl:overflow-y-auto">
        <div className="px-2 pb-2"><span className="text-[15px] font-semibold">{title}</span></div>
        <nav aria-label={`${title} sections`} className="flex flex-col gap-2">
          {sections.map((section) => {
            const isOpen = open === section.id;
            return <section key={section.id} aria-labelledby={`sheet-${section.id}`}
              className={`rounded-[10px] border ${isOpen ? 'border-nv-accent/70 bg-nv-panel' : 'border-nv-line bg-nv-chrome'}`}>
              <div className="flex cursor-pointer items-start gap-3 px-3.5 py-3" onClick={() => onOpen(section.id)}>
                <StatusDot tone={section.tone || 'ok'} className="mt-[7px]" />
                <div className="min-w-0 flex-1">
                  <h2 className="m-0 text-[13.5px] font-semibold leading-snug">
                    <button type="button" id={`sheet-${section.id}`} aria-expanded={isOpen}
                      onClick={(event) => { event.stopPropagation(); onOpen(section.id); }}
                      className="text-left hover:text-nv-ink-strong focus-visible:outline-none focus-visible:underline">{section.label}</button>
                  </h2>
                  <p className={`m-0 mt-0.5 truncate text-xs ${isOpen ? 'text-nv-muted' : 'text-nv-reference'}`}>{section.summary}</p>
                </div>
                {isOpen ? <ChevronDown size={15} className="mt-1 text-nv-muted" aria-hidden="true" /> : <ChevronRight size={15} className="mt-1 text-nv-muted" aria-hidden="true" />}
              </div>
              {isOpen && section.content && <div className="flex flex-col gap-2.5 border-t border-nv-line px-3.5 pb-4 pt-3.5">{section.content}</div>}
            </section>;
          })}
        </nav>
      </aside>
      <main aria-label={`${title} view`} className="flex min-w-0 flex-col gap-5 p-5 xl:h-full xl:overflow-y-auto">
        {views?.length > 1 && <div role="tablist" aria-label={`${title} views`} className="flex gap-1 border-b border-nv-line">
          {views.map(([id, label]) => <button key={id} type="button" role="tab" aria-selected={view === id} onClick={() => onView(id)}
            className={`-mb-px border-b-2 px-3 py-2 text-[13px] font-medium ${view === id ? 'border-nv-accent text-nv-ink-strong' : 'border-transparent text-nv-muted hover:text-nv-ink'}`}>{label}</button>)}
        </div>}
        {centre}
      </main>
      <section aria-label="Results and preview" className="flex min-w-0 flex-col gap-5 px-6 pb-6 md:col-start-2 xl:col-start-auto xl:h-full xl:overflow-y-auto xl:border-l xl:border-nv-line xl:py-6">
        {side}
      </section>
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

// Clock time of a saved run or optimisation (today) or its date.
export function savedAt(at) {
  if (!at) return '';
  const d = new Date(at);
  if (Number.isNaN(d.getTime())) return '';
  const today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) : d.toLocaleDateString();
}

const short = (x) => (x == null || !Number.isFinite(Number(x)) ? '—' : String(Number(Number(x).toPrecision(4))));

// The latest optimisation opened from this section, kept with the version until it is applied: what to change (now →
// optimum), the gain and the advice; Apply writes the optimum into the section (and the rotor into the version, or a new
// version when this one has been run), Open in workflow shows the workflow it came from.
export function OptimisationCard({ kept, section, simulationId, view, label, busy, onApplied, onShowWorkflow, onError }) {
  const [applying, setApplying] = useState(false);
  const result = kept?.result;
  if (!result || result.applied) return null;
  const advice = result.advice || {};
  const gain = advice.improvement_pct;
  const variables = (advice.variables || []).filter((v) => v.current !== v.optimum);
  const tip = (advice.recommendations || []).find((r) => !r.startsWith('Change ')) || null;
  const apply = async () => {
    setApplying(true);
    try {
      const out = await request(`/v2/simulations/${simulationId}/${section}/apply`, { block_settings: result.block_settings, spec: result.spec });
      await onApplied?.({ ...out, origin: { section, simulation_id: simulationId, view, label } });
    } catch (e) { onError?.(e.message); } finally { setApplying(false); }
  };
  return <section aria-label="Kept optimisation" className="flex flex-col gap-2.5 rounded-[10px] border border-nv-accent/50 bg-nv-chrome p-4 text-[12.5px]">
    <div className="flex items-baseline justify-between gap-3">
      <h2 className="m-0 flex items-center gap-2 text-[13.5px] font-semibold"><Sigma size={14} aria-hidden="true" className="text-nv-accent" />
        Optimisation{advice.objective ? ` · ${advice.objective.replaceAll('_', ' ')}` : ''}</h2>
      <span className="font-mono text-xs text-nv-muted">{savedAt(kept.at)}</span>
    </div>
    {variables.length > 0 && <dl className="m-0 grid grid-cols-[minmax(0,1fr)_auto_auto] items-baseline gap-x-3 gap-y-1.5">
      {variables.map((v) => <div key={v.path} className="contents">
        <dt className="truncate text-nv-muted" title={v.path}>{(v.label || v.path).replaceAll('_', ' ')}</dt>
        <dd className="m-0 text-right font-mono text-nv-muted line-through decoration-nv-muted/50">{short(v.current)}</dd>
        <dd className={`m-0 text-right font-mono ${v.at_limit ? 'text-nv-warn-ink' : 'text-nv-ink-strong'}`}>{short(v.optimum)}</dd>
      </div>)}
    </dl>}
    <p className="m-0 text-xs leading-relaxed text-nv-reference">
      {gain != null && <span className={gain > 0.1 ? 'text-nv-ok-ink' : ''}>{advice.objective?.replaceAll('_', ' ') || 'Objective'} {gain >= 0 ? '+' : ''}{short(gain)} % ({short(advice.current)} → {short(advice.optimum)}). </span>}
      {tip}
    </p>
    <div className="flex gap-2">
      <Button variant="primary" className="!h-8" disabled={busy || applying || !variables.length} onClick={apply}>{applying ? 'Applying…' : 'Apply'}</Button>
      {onShowWorkflow && <Button className="!h-8" onClick={onShowWorkflow}>Open in workflow</Button>}
    </div>
  </section>;
}
