import { useEffect, useRef, useState } from 'react';
import { ArrowDown, ArrowUp, Copy, Minus, Plus, Trash2 } from 'lucide-react';
import { request } from '../backend.js';
import { formatValue } from '../lib/blade.js';
import LineChart, { useElementWidth } from '../ui/LineChart.jsx';
import { Button, Disclosure, MenuItem, Popover, Segmented, SelectField } from '../ui/controls.jsx';

// Composite layup editor of the Structure workspace. A layup is a list of components (each a stack of plies placed on
// a chordwise and spanwise extent) plus shear webs; the editor shows them as rows with the ply count on a stepper and
// keeps every other setting one click away. The section, the ply stack and the mass come from the backend preview.

const field = 'h-8 w-full min-w-0 rounded-md border border-nv-edge bg-nv-chrome px-2 font-mono text-[12.5px] text-nv-ink focus:border-nv-accent focus:outline-none';
const REGION_COLOURS = { spar_cap: '#FF8533', le_reinforcement: '#4CC9F0', te_reinforcement: '#4CC9F0', root_buildup: '#7BD88F', adhesive: '#E58FB7', other: '#9AA3AE' };
const CORE_COLOURS = { balsa: '#F2B544', foam: '#B49CFB' };

export function componentColour(c) {
  if (!c) return '#9AA3AE';
  if (c.region === 'core') return CORE_COLOURS[c.plies?.[0]?.material] || '#B49CFB';
  if (c.region === 'shell') return c.plies?.[0]?.material === 'gelcoat' ? '#5B626D' : /inner/i.test(c.name || '') ? '#8B93A0' : '#C4CAD2';
  if (c.region === 'web') return '#46D19A';
  return REGION_COLOURS[c.region] || '#9AA3AE';
}

const mm = (m) => formatValue(m * 1000, 3);
const plyThickness = (p) => (Array.isArray(p.thickness_m) ? null : p.thickness_m);
const extent = (c) => c.centre != null ? `${formatValue(c.centre - (c.width ?? 0) / 2, 2)}–${formatValue(c.centre + (c.width ?? 0) / 2, 2)} c`
  : c.chord_start != null || c.chord_end != null ? `${formatValue(c.chord_start ?? 0, 2)}–${formatValue(c.chord_end ?? 1, 2)} c` : 'all around';
const spanText = (c) => `${Math.round((c.span_start ?? 0) * 100)}–${Math.round((c.span_end ?? 1) * 100)} %`;
const tapered = (c) => Array.isArray(c.thickness_scale);

function recipe(c) {
  return (c.plies || []).map((p) => {
    const t = plyThickness(p);
    return `${p.count > 1 ? `${p.count} × ` : ''}${t != null ? `${mm(t)} mm` : 'table'} ${p.material}${p.angle_deg ? ` ${p.angle_deg}°` : ''}`;
  }).join(' + ');
}

// Number typed in display units (SI = display × scale); commits on blur or Enter.
function Num({ label, value, unit, scale = 1, onChange, min, step }) {
  const shown = value == null ? '' : String(Number((value / scale).toPrecision(5)));
  const [text, setText] = useState(shown);
  useEffect(() => { setText(shown); }, [shown]);
  const commit = () => { const n = Number(text); if (text.trim() !== '' && Number.isFinite(n) && (min == null || n >= min)) onChange(n * scale); else setText(shown); };
  return <label className="flex min-w-0 flex-col gap-1 text-[11.5px] text-nv-muted">{label}
    <span className="flex items-center gap-1"><input aria-label={label} inputMode="decimal" className={field} value={text} step={step}
      onChange={(e) => setText(e.target.value)} onBlur={commit} onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} />
      {unit && <span className="w-7 shrink-0 text-[11px]">{unit}</span>}</span></label>;
}

function Stepper({ label, value, onChange, format = (v) => v, step = 1, min = 1, max = 400 }) {
  const set = (v) => onChange(Math.min(max, Math.max(min, Number(v.toFixed(6)))));
  return <span className="inline-flex shrink-0 items-center overflow-hidden rounded-md border border-nv-edge-strong">
    <button type="button" aria-label={`Fewer: ${label}`} className="grid h-7 w-7 place-items-center bg-nv-hover text-nv-ink hover:bg-nv-active hover:text-nv-accent" onClick={() => set(value - step)}><Minus size={13} /></button>
    <span aria-live="polite" aria-label={label} className="min-w-[52px] px-1 text-center font-mono text-[12.5px] text-nv-ink-strong">{format(value)}</span>
    <button type="button" aria-label={`More: ${label}`} className="grid h-7 w-7 place-items-center bg-nv-hover text-nv-ink hover:bg-nv-active hover:text-nv-accent" onClick={() => set(value + step)}><Plus size={13} /></button>
  </span>;
}

function PlyRows({ plies, materials, onChange }) {
  const set = (i, patch) => onChange(plies.map((p, k) => k === i ? { ...p, ...patch } : p));
  const options = Object.entries(materials).map(([id, m]) => [id, m.label ? `${id} · ${m.label}` : id]);
  return <div className="flex flex-col gap-1.5">
    <span className="text-[11.5px] text-nv-muted">Plies, outer first</span>
    {plies.map((p, i) => <div key={i} className="grid grid-cols-[minmax(0,1.6fr)_minmax(0,1fr)_minmax(0,.8fr)_minmax(0,.7fr)_auto] items-end gap-1.5">
      <SelectField inline ariaLabel={`Ply ${i + 1} material`} value={p.material} options={options.some(([id]) => id === p.material) ? options : [[p.material, p.material], ...options]} onChange={(material) => set(i, { material })} />
      {Array.isArray(p.thickness_m) ? <span className="pb-2 text-[11.5px] text-nv-muted">table</span>
        : <Num label="mm" value={p.thickness_m} scale={1e-3} min={0} onChange={(thickness_m) => set(i, { thickness_m })} />}
      <Num label="count" value={p.count ?? 1} min={1} onChange={(count) => set(i, { count: Math.max(1, Math.round(count)) })} />
      <Num label="angle °" value={p.angle_deg ?? 0} onChange={(angle_deg) => set(i, { angle_deg })} />
      <button type="button" aria-label={`Remove ply ${i + 1}`} disabled={plies.length < 2} className="mb-1.5 grid h-7 w-7 place-items-center rounded text-nv-muted hover:text-nv-err-ink disabled:opacity-30"
        onClick={() => onChange(plies.filter((_, k) => k !== i))}><Trash2 size={13} /></button>
    </div>)}
    <button type="button" className="self-start text-xs text-nv-reference hover:text-nv-ink" onClick={() => onChange([...plies, { ...plies.at(-1) }])}>+ Ply</button>
  </div>;
}

function ComponentDetail({ c, materials, onChange, onMove, onDuplicate, onRemove, first, last }) {
  const centred = c.centre != null;
  const set = (patch) => onChange({ ...c, ...patch });
  return <div className="-mt-1.5 flex flex-col gap-2.5 rounded-b-[7px] border border-t-0 border-nv-accent bg-[#15120e] p-2.5">
    <label className="flex flex-col gap-1 text-[11.5px] text-nv-muted">Name<input aria-label="Component name" className={field} value={c.name || ''} onChange={(e) => set({ name: e.target.value })} /></label>
    <PlyRows plies={c.plies || []} materials={materials} onChange={(plies) => set({ plies })} />
    <div className="flex flex-col gap-1 text-[11.5px] text-nv-muted">Surface
      <Segmented label="Surface" size="sm" value={c.surface || 'both'} options={[['both', 'Both'], ['upper', 'Upper (suction)'], ['lower', 'Lower (pressure)']]} onChange={(surface) => set({ surface })} /></div>
    {c.region !== 'shell' && <div className="flex flex-col gap-1.5">
      <div className="flex items-center justify-between text-[11.5px] text-nv-muted">Chordwise position
        <Segmented label="Chordwise position" size="sm" value={centred ? 'centre' : 'range'} options={[['range', 'From–to'], ['centre', 'Centre + width']]}
          onChange={(mode) => mode === 'centre'
            ? set({ centre: ((c.chord_start ?? 0) + (c.chord_end ?? 1)) / 2, width: (c.chord_end ?? 1) - (c.chord_start ?? 0), chord_start: undefined, chord_end: undefined })
            : set({ chord_start: c.centre - (c.width ?? 0.1) / 2, chord_end: c.centre + (c.width ?? 0.1) / 2, centre: undefined, width: undefined, width_m: undefined })} /></div>
      <div className="grid grid-cols-2 gap-1.5">{centred ? <>
        <Num label="Centre" unit="c" value={c.centre} min={0} onChange={(centre) => set({ centre })} />
        {c.width_m != null ? <Num label="Width" unit="mm" scale={1e-3} value={c.width_m} min={0} onChange={(width_m) => set({ width_m })} />
          : <Num label="Width" unit="c" value={c.width} min={0} onChange={(width) => set({ width })} />}
      </> : <>
        <Num label="From" unit="c" value={c.chord_start ?? 0} min={0} onChange={(chord_start) => set({ chord_start })} />
        <Num label="To" unit="c" value={c.chord_end ?? 1} min={0} onChange={(chord_end) => set({ chord_end })} />
      </>}</div></div>}
    <div className="grid grid-cols-2 gap-1.5">
      <Num label="Span from" unit="%" scale={0.01} value={c.span_start ?? 0} min={0} onChange={(span_start) => set({ span_start })} />
      <Num label="Span to" unit="%" scale={0.01} value={c.span_end ?? 1} min={0} onChange={(span_end) => set({ span_end })} />
    </div>
    <p className="m-0 text-[11.5px] text-nv-muted">{tapered(c) ? 'Thickness tapers along the span: drag the handles in the chart, or type the values under it.'
      : <>Same thickness along the span. <button type="button" className="text-nv-reference underline-offset-2 hover:text-nv-ink hover:underline"
        onClick={() => set({ thickness_scale: [[c.span_start ?? 0, Number(c.thickness_scale ?? 1)], [c.span_end ?? 1, Number(c.thickness_scale ?? 1)]] })}>Add a taper</button></>}</p>
    <div className="flex items-center gap-1 border-t border-nv-line pt-2">
      <Button variant="ghost" className="!h-7 !px-2 text-xs" disabled={first} onClick={() => onMove(-1)} aria-label="Move outwards"><ArrowUp size={13} />Out</Button>
      <Button variant="ghost" className="!h-7 !px-2 text-xs" disabled={last} onClick={() => onMove(1)} aria-label="Move inwards"><ArrowDown size={13} />In</Button>
      <Button variant="ghost" className="!h-7 !px-2 text-xs" onClick={onDuplicate}><Copy size={13} />Duplicate</Button>
      <Button variant="danger" className="ml-auto !h-7 !px-2 text-xs" onClick={onRemove}><Trash2 size={13} />Remove</Button>
    </div>
  </div>;
}

// One row of the sheet: the name and summary toggle the details; the control on the right stays separate.
function Row({ open, colour, title, meta, onToggle, children }) {
  return <div className={`grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2 rounded-[7px] border pr-2 ${open ? 'border-nv-accent bg-[#1b1611]' : 'border-nv-line bg-nv-raised hover:border-nv-edge-strong'}`}>
    <button type="button" aria-expanded={open} onClick={onToggle} className="grid min-w-0 grid-cols-[10px_minmax(0,1fr)] items-center gap-x-2.5 gap-y-0.5 py-1.5 pl-2 text-left">
      <span aria-hidden="true" className="row-span-2 h-7 w-2.5 rounded-sm" style={{ background: colour }} />
      <span className="truncate text-[13px] font-medium text-nv-ink-strong">{title}</span>
      <span className="truncate text-[11.5px] text-nv-muted">{meta}</span>
    </button>
    {children}
  </div>;
}

// Main ply: the one the stepper counts (the thickest family of the recipe).
const mainPly = (c) => (c.plies || []).reduce((best, p, i, all) => ((p.count ?? 1) * (plyThickness(p) ?? 0) > (all[best].count ?? 1) * (plyThickness(all[best]) ?? 0) ? i : best), 0);

// "Size to loads": the backend thins or thickens the spar caps and panel cores until the strength reserves and the
// frequency margin are just met; the result replaces the layup (Undo restores it).
function Sizing({ layup, simulationId, aeroRunId, onChange }) {
  const [targets, setTargets] = useState({ reserve: 1.0, buckling: 1.0, frequency_margin: 0.2 });
  const [state, setState] = useState({ busy: false, error: '', summary: null });
  const run = async () => {
    setState({ busy: true, error: '', summary: null });
    try {
      const out = await request(`/v2/simulations/${simulationId}/structure/layup-sizing`, { layup, ...targets, aero_run_id: aeroRunId || null });
      onChange(out.layup);
      setState({ busy: false, error: '', summary: { ...out.summary, before: out.history[0]?.blade_mass_kg } });
    } catch (e) { setState({ busy: false, error: e.message, summary: null }); }
  };
  return <Disclosure title="Size to loads" summary={state.summary ? `${formatValue(state.summary.blade_mass_kg, 3)} kg` : 'spar caps and cores'}>
    <p className="m-0 text-[11.5px] text-nv-muted">Thins or thickens the spar caps and the panel cores until the reserves and the frequency margin are just met
      (loads of the strength check at the operating point of the chosen aerodynamic run, and parked extreme wind).</p>
    <div className="grid grid-cols-3 gap-1.5">
      <Num label="Reserve ≥" value={targets.reserve} min={0.5} onChange={(reserve) => setTargets((t) => ({ ...t, reserve }))} />
      <Num label="Buckling ≥" value={targets.buckling} min={0.5} onChange={(buckling) => setTargets((t) => ({ ...t, buckling }))} />
      <Num label="Flap above nP" unit="%" scale={0.01} value={targets.frequency_margin} min={0} onChange={(frequency_margin) => setTargets((t) => ({ ...t, frequency_margin }))} />
    </div>
    <Button variant="primary" disabled={state.busy || !simulationId} onClick={run}>{state.busy ? 'Sizing…' : 'Size to loads'}</Button>
    {state.error && <p className="m-0 text-xs text-nv-err-ink">{state.error}</p>}
    {state.summary && <p className="m-0 text-[11.5px] text-nv-reference">Blade {formatValue(state.summary.before, 3)} → {formatValue(state.summary.blade_mass_kg, 3)} kg,
      reserve {formatValue(state.summary.reserve_factor, 3)}, first flap {formatValue(state.summary.flap1_hz, 3)} Hz (≥ {formatValue(state.summary.target_flap_hz, 3)}).
      Undo restores the previous layup.</p>}
  </Disclosure>;
}

export function CompositeSheet({ layup, catalogue, selected, onSelect, onChange, onUndo, canUndo, simulationId, aeroRunId }) {
  const materials = { ...(catalogue?.materials || {}), ...(layup.materials || {}) };
  const components = layup.components || [];
  const webs = layup.shear_webs || [];
  const setComponents = (list) => onChange({ ...layup, components: list });
  const setWebs = (list) => onChange({ ...layup, shear_webs: list });
  const update = (i, next) => setComponents(components.map((c, k) => k === i ? next : c));
  const presetId = (catalogue?.presets || []).find((p) => JSON.stringify(p.composite.components) === JSON.stringify(components) && JSON.stringify(p.composite.shear_webs) === JSON.stringify(webs))?.id || '';
  const uniqueName = (base, list) => { let name = base, n = 2; while (list.some((c) => c.name === name)) name = `${base} ${n++}`; return name; };
  return <div className="flex flex-col gap-2">
    <div className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-2">
      <SelectField inline ariaLabel="Layup preset" value={presetId} onChange={(id) => { const p = catalogue.presets.find((x) => x.id === id); if (p) onChange({ ...layup, ...structuredClone(p.composite) }); }}
        options={[['', presetId ? '' : 'Custom layup', true], ...(catalogue?.presets || []).map((p) => [p.id, p.label])].filter(([id, label]) => id || label)} />
      <Button className="!h-[34px]" disabled={!canUndo} onClick={onUndo}>Undo</Button>
    </div>
    <p className="m-0 text-[11.5px] text-nv-muted">Components stack from the outer surface inwards. Click one to edit it; − / + change its plies.</p>
    <ul aria-label="Layup components" className="m-0 flex list-none flex-col gap-1.5 p-0">
      {components.map((c, i) => {
        const open = selected === `c${i}`;
        const k = mainPly(c);
        const ply = c.plies?.[k] || { count: 1 };
        return <li key={i} className="flex flex-col">
          <Row open={open} colour={componentColour(c)} title={c.name || `Component ${i + 1}`} meta={`${recipe(c)} · ${extent(c)} · ${spanText(c)}${tapered(c) ? ' · tapered' : ''}`}
            onToggle={() => onSelect(open ? null : `c${i}`)}>
            <Stepper label={`${c.name} plies`} value={ply.count ?? 1} format={(v) => `${v} ${v === 1 ? 'ply' : 'plies'}`}
              onChange={(count) => update(i, { ...c, plies: c.plies.map((p, n) => n === k ? { ...p, count } : p) })} />
          </Row>
          {open && <ComponentDetail c={c} materials={materials} first={i === 0} last={i === components.length - 1}
            onChange={(next) => update(i, next)}
            onMove={(d) => { const list = [...components]; [list[i], list[i + d]] = [list[i + d], list[i]]; setComponents(list); onSelect(`c${i + d}`); }}
            onDuplicate={() => { const list = [...components]; list.splice(i + 1, 0, { ...structuredClone(c), name: uniqueName(c.name || 'Component', components) }); setComponents(list); onSelect(`c${i + 1}`); }}
            onRemove={() => { setComponents(components.filter((_, n) => n !== i)); onSelect(null); }} />}
        </li>;
      })}
    </ul>
    <Popover label="Add component" width="w-80" trigger={({ ref, toggle, open }) => <button ref={ref} type="button" aria-expanded={open} onClick={toggle}
      className="flex h-8 w-full items-center justify-center gap-1.5 rounded-[7px] border border-dashed border-nv-edge-strong text-[12.5px] text-nv-muted hover:border-nv-accent hover:text-nv-ink"><Plus size={14} />Component</button>}>
      {(close) => <div className="flex flex-col gap-0.5 p-1.5">{Object.entries(catalogue?.components || {}).map(([key, t]) =>
        <MenuItem key={key} hint={extent(t)} onClick={() => {
          close();
          const at = Math.max(0, components.findIndex((c) => /inner/i.test(c.name || '')));
          const list = [...components];
          const index = key === 'inner_skin' || key.endsWith('bond') || at < 0 ? list.length : at;
          list.splice(index, 0, { ...structuredClone(t), name: uniqueName(t.name, components) });
          setComponents(list); onSelect(`c${index}`);
        }}><span className="inline-block h-2.5 w-2.5 rounded-sm" style={{ background: componentColour(t) }} />{t.name}</MenuItem>)}</div>}
    </Popover>
    <Disclosure title={`Shear webs · ${webs.length}`} summary={webs.map((w) => `${formatValue(Number(w.position), 2)} c`).join(', ') || 'none'} defaultOpen>
      {webs.map((w, i) => {
        const open = selected === `w${i}`;
        return <div key={i} className="flex flex-col">
          <Row open={open} colour="#46D19A" title={w.name || `Web ${i + 1}`} meta={`${recipe(w)} · ${spanText(w)}`} onToggle={() => onSelect(open ? null : `w${i}`)}>
            {Array.isArray(w.position) ? <span className="text-xs text-nv-muted">varies</span>
              : <Stepper label={`${w.name} position`} value={Number(w.position)} step={0.01} min={0.02} max={0.98} format={(v) => `${v.toFixed(2)} c`}
                onChange={(position) => setWebs(webs.map((x, n) => n === i ? { ...x, position } : x))} />}
          </Row>
          {open && <div className="-mt-1.5 flex flex-col gap-2.5 rounded-b-[7px] border border-t-0 border-nv-accent bg-[#15120e] p-2.5">
            <PlyRows plies={w.plies || []} materials={materials} onChange={(plies) => setWebs(webs.map((x, n) => n === i ? { ...x, plies } : x))} />
            <div className="grid grid-cols-2 gap-1.5">
              <Num label="Span from" unit="%" scale={0.01} value={w.span_start ?? 0} min={0} onChange={(span_start) => setWebs(webs.map((x, n) => n === i ? { ...x, span_start } : x))} />
              <Num label="Span to" unit="%" scale={0.01} value={w.span_end ?? 1} min={0} onChange={(span_end) => setWebs(webs.map((x, n) => n === i ? { ...x, span_end } : x))} />
            </div>
            <Button variant="danger" className="self-end !h-7 !px-2 text-xs" onClick={() => { setWebs(webs.filter((_, n) => n !== i)); onSelect(null); }}><Trash2 size={13} />Remove web</Button>
          </div>}
        </div>;
      })}
      <button type="button" className="flex h-8 items-center justify-center gap-1.5 rounded-[7px] border border-dashed border-nv-edge-strong text-[12.5px] text-nv-muted hover:border-nv-accent hover:text-nv-ink"
        onClick={() => { const t = catalogue?.web || webs.at(-1); const used = webs.map((w) => Number(w.position)); let p = 0.3; while (used.some((u) => Math.abs(u - p) < 0.05) && p < 0.9) p += 0.1;
          setWebs([...webs, { ...structuredClone(t), name: `web ${webs.length + 1}`, position: Number(p.toFixed(2)) }]); onSelect(`w${webs.length}`); }}><Plus size={14} />Web</button>
    </Disclosure>
    <Sizing layup={layup} simulationId={simulationId} aeroRunId={aeroRunId} onChange={onChange} />
    <MaterialsEditor layup={layup} library={catalogue?.materials || {}} onChange={onChange} />
  </div>;
}

function MaterialsEditor({ layup, library, onChange }) {
  const custom = layup.materials || {};
  const [name, setName] = useState('');
  const used = new Set([...(layup.components || []), ...(layup.shear_webs || [])].flatMap((c) => (c.plies || []).map((p) => p.material)));
  const set = (id, patch) => onChange({ ...layup, materials: { ...custom, [id]: { ...custom[id], ...patch } } });
  const rows = [['E1_pa', 'E₁', 'GPa', 1e9], ['E2_pa', 'E₂', 'GPa', 1e9], ['G12_pa', 'G₁₂', 'GPa', 1e9], ['nu12', 'ν₁₂', '', 1], ['density_kg_m3', 'Density', 'kg/m³', 1],
    ['Xt_pa', 'Xt', 'MPa', 1e6], ['Xc_pa', 'Xc', 'MPa', 1e6], ['Yt_pa', 'Yt', 'MPa', 1e6], ['Yc_pa', 'Yc', 'MPa', 1e6], ['S12_pa', 'S₁₂', 'MPa', 1e6]];
  return <Disclosure title="Materials" summary={`${used.size} used · ${Object.keys(custom).length} custom`}>
    <table className="w-full text-left text-[11.5px] tabular-nums"><thead className="text-nv-muted"><tr><th className="py-1 font-normal">Material</th><th className="py-1 text-right font-normal">E₁ GPa</th><th className="py-1 text-right font-normal">ρ kg/m³</th><th className="py-1 text-right font-normal">Xt MPa</th></tr></thead>
      <tbody>{Object.entries({ ...library, ...custom }).map(([id, m]) => <tr key={id} className={`border-t border-nv-line ${used.has(id) ? 'text-nv-ink' : 'text-nv-muted'}`}>
        <td className="py-1" title={m.label}>{id}{custom[id] ? ' ·  custom' : ''}</td><td className="py-1 text-right font-mono">{formatValue((m.E1_pa ?? m.E_pa) / 1e9, 3)}</td>
        <td className="py-1 text-right font-mono">{formatValue(m.density_kg_m3, 4)}</td><td className="py-1 text-right font-mono">{m.Xt_pa ? formatValue(m.Xt_pa / 1e6, 3) : '—'}</td></tr>)}</tbody></table>
    <p className="m-0 text-[11.5px] text-nv-muted">Library values are typical starting points: replace them with the data of your materials.</p>
    {Object.entries(custom).map(([id, m]) => <div key={id} className="flex flex-col gap-1.5 rounded-md border border-nv-line p-2">
      <span className="flex items-center text-[12.5px] text-nv-ink">{id}<button type="button" aria-label={`Remove ${id}`} disabled={used.has(id)} className="ml-auto text-nv-muted hover:text-nv-err-ink disabled:opacity-30"
        onClick={() => { const next = { ...custom }; delete next[id]; onChange({ ...layup, materials: next }); }}><Trash2 size={13} /></button></span>
      <div className="grid grid-cols-3 gap-1.5">{rows.map(([key, label, unit, scale]) => <Num key={key} label={`${label}${unit ? ` ${unit}` : ''}`} value={m[key]} scale={scale} min={0} onChange={(v) => set(id, { [key]: v })} />)}</div>
    </div>)}
    <div className="grid grid-cols-[minmax(0,1fr)_auto] gap-1.5">
      <input aria-label="New material name" placeholder="new material, e.g. my_ud" className={field} value={name} onChange={(e) => setName(e.target.value.replace(/[^\w-]/g, '_'))} />
      <Button className="!h-8" disabled={!name || library[name] || custom[name]} onClick={() => { onChange({ ...layup, materials: { ...custom, [name]: { ...library.glass_ud, label: name } } }); setName(''); }}>Add</Button>
    </div>
  </Disclosure>;
}

// Backend preview of the layup, refreshed shortly after the last edit.
export function useLayupPreview(simulationId, layup, station, point) {
  const [state, setState] = useState({ preview: null, error: '', loading: false });
  const key = JSON.stringify([layup, station, point]);
  const latest = useRef(0);
  useEffect(() => {
    if (!simulationId || layup?.construction !== 'composite') { setState({ preview: null, error: '', loading: false }); return undefined; }
    const id = ++latest.current;
    setState((s) => ({ ...s, loading: true }));
    const timer = setTimeout(() => {
      request(`/v2/simulations/${simulationId}/structure/layup-preview`, { layup, station, point })
        .then((preview) => { if (id === latest.current) setState({ preview, error: '', loading: false }); })
        .catch((e) => { if (id === latest.current) setState((s) => ({ preview: s.preview, error: e.message, loading: false })); });
    }, 250);
    return () => clearTimeout(timer);
    // the key holds every input of the request
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [simulationId, key]);
  return state;
}

function owner(names, components) {
  // the most specific component of a wall: anything but a skin wins over the skins
  const found = names.map((n) => components.find((c) => c.name === n)).filter(Boolean);
  return found.find((c) => c.region !== 'shell') || found.find((c) => !/gelcoat/i.test(c.name)) || found[0];
}

function SectionDrawing({ preview, components, selectedName, onPick }) {
  const [box, width] = useElementWidth(600);
  const height = Math.max(220, Math.min(340, width * 0.42));
  if (!preview) return <div ref={box} className="grid place-items-center text-xs text-nv-muted" style={{ height }}>Loading the section…</div>;
  const ys = preview.walls.flatMap((w) => [w.from[1], w.to[1]]);
  const span = Math.max(...ys) - Math.min(...ys);
  const chordPx = Math.min(width - 60, (height - 70) / Math.max(span, 0.1));
  const ox = (width - chordPx) / 2, oy = height / 2 + (Math.max(...ys) + Math.min(...ys)) / 2 * chordPx;
  const maxT = Math.max(...preview.walls.map((w) => w.thickness_m), 1e-4);
  const exaggeration = Math.max(1, 16 / (maxT / preview.chord_m * chordPx));
  const px = (t) => Math.max(1.2, t / preview.chord_m * chordPx * exaggeration);
  const X = (x) => ox + x * chordPx, Y = (y) => oy - y * chordPx;
  return <div ref={box}>
    <svg width={width} height={height} role="img" aria-label={`Section at ${formatValue(preview.station, 2)} of the span, chord ${formatValue(preview.chord_m, 3)} m; click a wall to select its component`} className="block select-none">
      {preview.walls.map((w, i) => {
        const c = owner(w.components, components);
        const on = c && c.name === selectedName;
        const mid = (w.from[0] + w.to[0]) / 2;
        return <line key={i} x1={X(w.from[0])} y1={Y(w.from[1])} x2={X(w.to[0])} y2={Y(w.to[1])} stroke={componentColour(c)} strokeWidth={px(w.thickness_m)}
          opacity={selectedName && !on ? 0.45 : 1} className="cursor-pointer" onClick={() => onPick(c?.name, { chord: Number(mid.toFixed(3)), surface: w.surface })}>
          <title>{`${w.components.join(' + ')} · ${mm(w.thickness_m)} mm`}</title></line>;
      })}
      {preview.webs.map((w) => <g key={w.name}><line x1={X(w.position)} x2={X(w.position)} y1={Y(w.top) + 4} y2={Y(w.bottom) - 4} stroke="#46D19A" strokeWidth={px(w.thickness_m)} opacity={selectedName && selectedName !== w.name ? 0.45 : 1} />
        <text x={X(w.position)} y={Y(w.bottom) + 22} textAnchor="middle" className="fill-nv-muted text-[11px]">{w.name}</text></g>)}
      <circle cx={X(preview.point.chord)} cy={Y(preview.walls.find((w) => w.surface === preview.point.surface && w.from[0] <= preview.point.chord && w.to[0] >= preview.point.chord)?.from[1] ?? 0)} r={5} fill="none" stroke="#F2F4F6" strokeWidth="1.5" />
      <text x={8} y={height - 8} className="fill-nv-muted font-mono text-[11px]">c {formatValue(preview.chord_m, 3)} m · r {formatValue(preview.radius_m, 3)} m · thickness × {formatValue(exaggeration, 2)}</text>
    </svg>
  </div>;
}

// Centre view of the Layup tab: section at a station, then the thickness of every component along the span.
export function LayupView({ layup, preview, loading, error, station, onStation, selected, onSelect, onPoint, onChange }) {
  const components = layup.components || [];
  const index = selected?.startsWith('c') ? Number(selected.slice(1)) : null;
  const chosen = index != null ? components[index] : null;
  const webIndex = selected?.startsWith('w') ? Number(selected.slice(1)) : null;
  const selectedName = chosen?.name || (webIndex != null ? layup.shear_webs?.[webIndex]?.name : null);
  const span = preview?.span;
  const series = span ? span.components.filter((c) => c.thickness_m.some((t) => t > 0)).map((c) => {
    const own = components.find((k) => k.name === c.name);
    const on = c.name === selectedName;
    const colour = own ? componentColour(own) : '#46D19A';
    return { id: c.name, label: on ? c.name : undefined, color: on ? '#FF8533' : selectedName ? `${colour}55` : colour, width: on ? 2.5 : 1.2, dashed: !on && !own,
      points: span.fraction.map((x, i) => ({ x, y: c.thickness_m[i] * 1000 })) };
  }).sort((a, b) => (b.id === selectedName) - (a.id === selectedName)) : [];
  const base = chosen ? (chosen.plies || []).reduce((s, p) => s + (plyThickness(p) ?? 0) * (p.count ?? 1), 0) : 0;
  const table = chosen && tapered(chosen) ? chosen.thickness_scale : null;
  const setTable = (rows) => onChange({ ...layup, components: components.map((c, k) => k === index ? { ...c, thickness_scale: rows } : c) });
  const pick = (name, point) => {
    const i = components.findIndex((c) => c.name === name);
    if (i >= 0) onSelect(`c${i}`);
    onPoint(point);
  };
  return <div className="flex flex-col gap-4">
    <section aria-label="Section" className="rounded-xl border border-nv-line bg-nv-panel p-3">
      <div className="mb-1 flex flex-wrap items-center gap-3">
        <h3 className="m-0 text-[13px] font-semibold text-nv-ink">Section at r/L {formatValue(station, 2)}</h3>
        <span className="text-xs text-nv-muted">click a wall to select its component and see its plies</span>
        {loading && <span className="ml-auto text-xs text-nv-muted">updating…</span>}
      </div>
      {error && <p className="m-0 text-xs text-nv-err-ink">{error}</p>}
      <SectionDrawing preview={preview} components={components} selectedName={selectedName} onPick={pick} />
      <label className="flex items-center gap-3 text-xs text-nv-muted">root
        <input type="range" aria-label="Span station" min="0" max="1" step="0.01" value={station} onChange={(e) => onStation(Number(e.target.value))} className="flex-1 accent-[#FF8533]" />tip
        <span className="w-12 text-right font-mono text-nv-ink">{formatValue(station, 2)}</span></label>
    </section>
    <section aria-label="Thickness along the span" className="rounded-xl border border-nv-line bg-nv-panel p-3">
      <LineChart title={chosen ? `${chosen.name}: laminate thickness` : 'Laminate thickness of every component along the span'} unit="mm" xLabel="r/L" height={230} legend={Boolean(chosen)}
        series={series} selection={station} onSelect={onStation}
        controlPoints={table && base ? table.map(([x, s]) => ({ x, y: s * base * 1000 })) : undefined}
        onMovePoint={table && base ? (i, y) => setTable(table.map((row, k) => k === i ? [row[0], Number((y / 1000 / base).toFixed(3))] : row)) : undefined}
        empty="Loading…" />
      {chosen && (table ? <div className="mt-2 flex flex-col gap-1.5">
        <span className="text-[11.5px] text-nv-muted">Taper points: span position and thickness factor (× {mm(base)} mm)</span>
        <div className="flex flex-wrap gap-2">{table.map(([x, s], i) => <div key={i} className="flex items-end gap-1 rounded-md border border-nv-line p-1.5">
          <div className="w-[70px]"><Num label="r/L" value={x} min={0} onChange={(v) => setTable(table.map((r, k) => k === i ? [Math.min(1, v), r[1]] : r).sort((a, b) => a[0] - b[0]))} /></div>
          <div className="w-[70px]"><Num label="×" value={s} min={0} onChange={(v) => setTable(table.map((r, k) => k === i ? [r[0], v] : r))} /></div>
          <button type="button" aria-label={`Remove taper point ${i + 1}`} disabled={table.length < 3} className="mb-1.5 text-nv-muted hover:text-nv-err-ink disabled:opacity-30" onClick={() => setTable(table.filter((_, k) => k !== i))}><Trash2 size={13} /></button>
        </div>)}
          <Button className="!h-8 self-end" onClick={() => { const xs = table.map((r) => r[0]); let gap = 0, at = 0;
            xs.forEach((x, i) => { if (i && x - xs[i - 1] > gap) { gap = x - xs[i - 1]; at = i; } });
            const mid = [(xs[at - 1] + xs[at]) / 2, (table[at - 1][1] + table[at][1]) / 2];
            setTable([...table.slice(0, at), mid, ...table.slice(at)]); }}><Plus size={13} />Point</Button>
          <Button variant="ghost" className="!h-8 self-end" onClick={() => onChange({ ...layup, components: components.map((c, k) => k === index ? { ...c, thickness_scale: 1 } : c) })}>Uniform</Button>
        </div></div> : <p className="mt-2 text-[11.5px] text-nv-muted">{chosen.name} has the same thickness along the span; add a taper from its row on the left.</p>)}
    </section>
  </div>;
}

export function LayupSide({ preview, layup, metrics }) {
  const components = layup.components || [];
  const stack = preview?.stack || [];
  const total = preview?.point?.thickness_m || 1;
  const mass = preview?.mass_by_material || {};
  const massTotal = Object.values(mass).reduce((a, b) => a + b, 0) || 1;
  const colourOf = (name) => componentColour(components.find((c) => c.name === name) || (layup.shear_webs || []).find((w) => w.name === name) && { region: 'web' });
  // consecutive plies of one component and material are shown as one band
  const bands = [];
  for (const layer of stack) {
    const last = bands.at(-1);
    if (last && last.component === layer.component && last.material === layer.material && last.angle_deg === layer.angle_deg) { last.count += 1; last.thickness_m += layer.thickness_m; }
    else bands.push({ ...layer, count: 1 });
  }
  return <>
    {preview && <section aria-label="Ply stack" className="rounded-lg border border-nv-line p-2.5">
      <h3 className="m-0 text-[12.5px] font-semibold text-nv-ink">Stack at the selected wall</h3>
      <p className="m-0 mb-2 text-[11.5px] text-nv-muted">{preview.point.surface} surface, {formatValue(preview.point.chord, 2)} c, r/L {formatValue(preview.station, 2)} · {mm(preview.point.thickness_m)} mm, outer first</p>
      <div className="flex flex-col gap-1">{bands.map((b, i) => <div key={i} className="grid grid-cols-[96px_minmax(0,1fr)_76px] items-center gap-2 text-[11.5px]">
        <span className="truncate text-nv-muted" title={b.component}>{b.component}</span>
        <span className="rounded-sm" style={{ height: Math.max(5, b.thickness_m / total * 110), background: colourOf(b.component) }} title={`${b.material} ${b.angle_deg}°`} />
        <span className="text-right font-mono text-nv-ink">{b.count > 1 ? `${b.count} × ${mm(b.thickness_m / b.count)}` : mm(b.thickness_m)} mm</span></div>)}</div>
    </section>}
    {preview && <section aria-label="Mass by material" className="rounded-lg border border-nv-line p-2.5">
      <h3 className="m-0 mb-2 text-[12.5px] font-semibold text-nv-ink">Blade mass {formatValue(preview.mass_kg, 3)} kg</h3>
      <div className="flex flex-col gap-1">{Object.entries(mass).sort((a, b) => b[1] - a[1]).map(([k, v]) => <div key={k} className="grid grid-cols-[86px_minmax(0,1fr)_64px] items-center gap-2 text-[11.5px]">
        <span className="truncate text-nv-muted">{k}</span><span className="h-1.5 overflow-hidden rounded-full bg-nv-line"><span className="block h-full bg-nv-accent" style={{ width: `${v / massTotal * 100}%` }} /></span>
        <span className="text-right font-mono text-nv-ink">{formatValue(v, 3)} kg</span></div>)}</div>
    </section>}
    {metrics?.reserve_factor != null && <section aria-label="Strength" className={`rounded-lg border p-2.5 ${metrics.reserve_factor < 1 ? 'border-nv-err/50' : metrics.reserve_factor < 1.2 ? 'border-nv-warn/50' : 'border-nv-line'}`}>
      <h3 className="m-0 text-[12.5px] font-semibold text-nv-ink">Reserve factor <span className="font-mono">{formatValue(metrics.reserve_factor, 3)}</span> <span className="text-[11.5px] font-normal text-nv-muted">last run</span></h3>
      <p className="m-0 mt-1 text-[11.5px] text-nv-muted">Strain {formatValue(metrics.strain_reserve_factor, 3)} · first ply {formatValue(metrics.ply_reserve_factor, 3)} · buckling {formatValue(metrics.buckling_reserve_factor, 3)}</p>
      {metrics.governing_check && <p className="m-0 mt-1 text-[11.5px] text-nv-reference">{metrics.governing_check}</p>}
    </section>}
  </>;
}
