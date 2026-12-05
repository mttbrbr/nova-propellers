import { useCallback, useEffect, useMemo, useState } from 'react';
import { request } from '../backend.js';
import { formatValue } from '../lib/blade.js';
import LineChart from '../ui/LineChart.jsx';
import { Metric, Notice, Segmented } from '../ui/controls.jsx';
import RunCard from '../shell/RunCard.jsx';
import RotorViewport from '../ui/RotorViewport.jsx';
import { Notes, NumberInput, OptimisationCard, PointTable, SectionHeader, SheetLayout, savedAt } from './sectionKit.jsx';

// Marine project sections: System = hull (resistance, interaction), Power = propulsion and engine, Dynamics = wake field
// and cavitation. The propeller is the marine rotor of the version (Rotor section).

const ORANGE = '#FF8533';
const CYAN = '#4CC9F0';
const VIOLET = '#B49CFB';

function axis(values) {
  const lo = Math.min(...values), hi = Math.max(...values);
  return { domain: [lo, hi], ticks: [lo, (lo + hi) / 2, hi] };
}

// An axis on round numbers (steps of 1, 2 or 5 × 10ⁿ) around the values.
function roundAxis(values) {
  const lo = Math.min(...values), hi = Math.max(...values);
  const raw = (hi - lo) / 4 || 1;
  const power = 10 ** Math.floor(Math.log10(raw));
  const step = [1, 2, 5, 10].map((k) => k * power).find((k) => k >= raw);
  let start = Math.floor(lo / step) * step, end = Math.ceil(hi / step) * step;
  if (Math.round((end - start) / step) % 2) {  // an even number of steps puts the middle tick on a round number
    if (start - step >= 0 || lo < 0) start -= step; else end += step;
  }
  return { domain: [start, end], ticks: [start, (start + end) / 2, end] };
}

export default function MarineWorkspace({ context, view = 'system', onOpenWorkflow, onShowWorkflow, onApplied }) {
  const simulation = context?.simulation;
  const spec = simulation?.configuration?.spec;
  const [record, setRecord] = useState(null);
  const [config, setConfig] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [propulsion, setPropulsion] = useState(null);
  const [wake, setWake] = useState(null);
  const [times, setTimes] = useState({});  // when each result was computed (saved with the version)
  const [optimisation, setOptimisation] = useState(null);  // the latest optimisation opened from this section
  const [sheetOpen, setSheetOpen] = useState(null);
  const [lens, setLens] = useState('speed');

  const load = useCallback(async () => {
    if (!simulation?.id || spec?.kind !== 'marine') return;
    setError('');
    try {
      const [stored, runs] = await Promise.all([request(`/v2/simulations/${simulation.id}/marine`), request(`/v2/simulations/${simulation.id}/marine/runs`)]);
      setRecord(stored); setConfig(stored.config);
      const keep = (saved) => (current) => current || saved?.result || null;  // a run finished meanwhile wins
      setPropulsion(keep(runs.propulsion)); setWake(keep(runs.wake));  // the saved runs of this version
      setTimes((t) => ({ ...Object.fromEntries(Object.entries(runs).map(([k, r]) => [k, r.at])), ...t }));
      setOptimisation(runs.optimisation || null);
    } catch (e) { setError(e.message); }
  }, [simulation?.id, spec?.kind]);
  useEffect(() => { setPropulsion(null); setWake(null); load(); }, [load]);
  const dirty = useMemo(() => record && config && JSON.stringify(record.config) !== JSON.stringify(config), [record, config]);

  if (!simulation) return <div className="mx-auto mt-16 max-w-xl p-6"><Notice tone="info">The marine data belongs to a project version: run the propeller
    in the Rotor section to create the first version, or open one from the Library.</Notice></div>;
  if (spec?.kind !== 'marine') return <div className="mx-auto mt-16 max-w-xl p-6"><Notice tone="info">This version is not a marine propeller of the rotor
    engine: open a marine version to define its hull, propulsion and wake.</Notice></div>;
  if (!config) return <div className="grid flex-1 place-items-center p-8 text-[13px] text-nv-muted">{error || 'Loading the marine sections…'}</div>;

  const set = (group, key, value) => setConfig((c) => ({ ...c, [group]: { ...c[group], [key]: value } }));
  const h = config.hull, p = config.propulsion, w = config.wake;
  const save = async () => {
    const saved = await request(`/v2/simulations/${simulation.id}/marine`, { config, expected_revision: record.revision ?? null }, 'PUT');
    setRecord(saved); return saved;
  };
  const act = async (kind) => {
    setBusy(true); setError('');
    try {
      if (dirty || record.revision == null) await save();
      if (kind === 'wake') setWake(await request(`/v2/simulations/${simulation.id}/marine/wake`, { config }));
      else setPropulsion(await request(`/v2/simulations/${simulation.id}/marine/propulsion`, { config }));
      setTimes((t) => ({ ...t, [kind]: new Date().toISOString() }));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const optimise = async () => {
    setBusy(true); setError('');
    try {
      if (dirty || record.revision == null) await save();  // the optimum is applied to the saved settings
      const workflow = await request(`/v2/simulations/${simulation.id}/marine/workflow`, { config });
      onOpenWorkflow?.({ ...workflow, origin: { section: 'marine', simulation_id: simulation.id, view, label: 'Marine' } });
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const resistance = h.resistance || [];
  const sheets = {
    system: [
      { id: 'resistance', label: 'Resistance', summary: `${resistance.length} points · ${h.resistance_model === 'table' ? 'table' : h.resistance_model}`, content: <>
      <Segmented wrap label="Resistance model" value={h.resistance_model || 'table'} onChange={(x) => set('hull', 'resistance_model', x)}
        options={[['table', 'Table R(V)'], ['holtrop', 'Holtrop–Mennen', true, 'Planned: waiting for a verifiable public source'], ['cfd', 'Hull CFD', true, 'External, through integrations']]} />
      <PointTable columns={[{ key: 'speed_m_s', label: 'Speed m/s' }, { key: 'resistance_n', label: 'Resistance kN', scale: 1e3 }]} rows={resistance}
        minRows={2} rowLabel="point" onChange={(rows) => set('hull', 'resistance', rows)}
        newRow={(last) => ({ speed_m_s: last.speed_m_s + 1, resistance_n: last.resistance_n * 1.3 })} />
      <p className="m-0 text-xs text-nv-muted">From model tests, a regression or CFD. Holtrop–Mennen is planned; hull CFD runs through the integrations.</p>
      </> },
      { id: 'hull-propeller-interaction', label: 'Hull–propeller interaction', summary: `w ${formatValue(h.wake_fraction, 2)} · t ${formatValue(h.thrust_deduction, 2)}`, content: <>
      <NumberInput label="Wake fraction w" unit="" value={h.wake_fraction} onChange={(x) => set('hull', 'wake_fraction', x)} />
      <NumberInput label="Thrust deduction t" unit="" value={h.thrust_deduction} onChange={(x) => set('hull', 'thrust_deduction', x)} />
      <NumberInput label="Relative rotative η_R" unit="" value={h.relative_rotative_efficiency} onChange={(x) => set('hull', 'relative_rotative_efficiency', x)} />
      <NumberInput label="Shaft immersion" unit="m" value={h.shaft_depth_m} onChange={(x) => set('hull', 'shaft_depth_m', x)} />
      <NumberInput label="Keller constant K" unit="" value={h.keller_k} onChange={(x) => set('hull', 'keller_k', x)} />
      </> },
    ],
    power: [
      { id: 'propeller-model', label: 'Propeller model', summary: { bseries: 'Wageningen B-series', lifting_line: 'Lifting line', lifting_surface: 'Lifting surface' }[p.propeller_model] || 'BEMT', content: <>
      <Segmented wrap label="Propeller model" value={p.propeller_model || 'bemt'} onChange={(x) => set('propulsion', 'propeller_model', x)}
        options={[['bseries', 'B-series'], ['bemt', 'BEMT'], ['lifting_line', 'Lifting line'], ['lifting_surface', 'Lifting surface'], ['cfd', 'CFD', true, 'External, through integrations']]} />
      <p className="m-0 text-xs text-nv-muted">Ordered from the fastest to the most faithful. The lifting line resolves the finite blades with a helical
        vortex wake (a few seconds per curve); the lifting surface also the loading along the chord of wide blades (about twenty seconds,
        through its open-water curve). The open-water comparison on the right is B-series against BEMT.</p>
      </> },
      { id: 'engine', label: 'Engine', summary: `${formatValue((p.engine?.max_power_w || 0) / 1e6, 3)} MW · ${formatValue(p.engine?.max_rpm, 3)} rpm`, content: <>
      <NumberInput label="Maximum power" unit="kW" scale={1e3} value={p.engine?.max_power_w} onChange={(x) => set('propulsion', 'engine', { ...p.engine, max_power_w: x })} />
      <NumberInput label="Maximum speed" unit="rpm" value={p.engine?.max_rpm} onChange={(x) => set('propulsion', 'engine', { ...p.engine, max_rpm: x })} />
      <NumberInput label="Shaft efficiency" unit="%" scale={0.01} value={p.engine?.shaft_efficiency} onChange={(x) => set('propulsion', 'engine', { ...p.engine, shaft_efficiency: x })} />
      <NumberInput label="Sea margin" unit="%" value={p.engine?.sea_margin_pct ?? 15} onChange={(x) => set('propulsion', 'engine', { ...p.engine, sea_margin_pct: x })} />
      <NumberInput label="Service rating" unit="% MCR" value={p.engine?.service_rating_pct ?? 90} onChange={(x) => set('propulsion', 'engine', { ...p.engine, service_rating_pct: x })} />
      <NumberInput label="Heavy running" unit="% R" value={p.service_resistance_pct ?? 15} onChange={(x) => set('propulsion', 'service_resistance_pct', x)} />
      <NumberInput label="Required light running" unit="%" value={p.required_light_running_margin_pct ?? 5} onChange={(x) => set('propulsion', 'required_light_running_margin_pct', x)} />
      <p className="m-0 text-xs text-nv-muted">Sea margin: extra power for wind, waves and fouling over the calm-water curve. Service rating: the share of the
        maximum power the engine runs at continuously; the service speed is where the two meet. Heavy running: the resistance
        increase in service (fouling, weather) that loads the propeller; the light running margin is how much faster the clean
        propeller turns at the service power.</p>
      </> },
      { id: 'speeds', label: 'Speeds', summary: `design ${formatValue(p.design_speed_m_s, 3)} m/s`, content: <>
      <NumberInput label="Design speed" unit="m/s" value={p.design_speed_m_s} onChange={(x) => set('propulsion', 'design_speed_m_s', x)} />
      <p className="m-0 text-xs text-nv-muted">The curve is computed at the speeds of the resistance table (System).</p>
      </> },
    ],
    dynamics: [
      { id: 'wake-field', label: 'Wake field', summary: w.model === 'parametric' ? 'parametric shape' : 'table', content: <>
      <Segmented label="Wake model" value={w.model || 'parametric'} onChange={(x) => set('wake', 'model', x)}
        options={[['parametric', 'Parametric shape'], ['table', 'Measured table', !w.field, 'Paste a measured field V(r, θ)/V_s in the Workflow block']]} />
      {w.model !== 'table' && <>
        <NumberInput label="Peak deficit" unit="" value={w.parametric?.peak_deficit} onChange={(x) => set('wake', 'parametric', { ...w.parametric, peak_deficit: x })} />
        <NumberInput label="Peak width" unit="°" value={w.parametric?.peak_width_deg} onChange={(x) => set('wake', 'parametric', { ...w.parametric, peak_width_deg: x })} />
        <NumberInput label="Radial decay" unit="" value={w.parametric?.radial_decay} onChange={(x) => set('wake', 'parametric', { ...w.parametric, radial_decay: x })} />
        <p className="m-0 text-xs text-nv-muted">A shape for studies, not a measured wake. It is scaled to the mean advance speed.</p>
      </>}
      </> },
      { id: 'model-around-the-revolution', label: 'Model around the revolution', summary: w.unsteady === 'sears' ? 'BEMT with the Sears lag' : 'quasi-steady BEMT', content: <>
      <Segmented wrap label="Unsteady model" value={w.unsteady || 'quasi_steady'} onChange={(x) => set('wake', 'unsteady', x)}
        options={[['quasi_steady', 'Quasi-steady'], ['sears', 'Sears lag'], ['surface', 'Lifting surface', true, 'Planned']]} />
      <p className="m-0 text-xs text-nv-muted">Sears: each harmonic of the load is attenuated and delayed according to the reduced frequency
        ωc/2V of its section; at the blade rate the quasi-steady model overstates the fluctuation of wide blades.</p>
      </> },
    ],
  };
  const sections = sheets[view] || sheets.system;
  const openId = sections.some((x) => x.id === sheetOpen) ? sheetOpen : sections[0].id;

  const rows = propulsion?.rows || [];
  const v = propulsion?.values;
  const sp = (key, scale = 1) => rows.map((r) => ({ x: r.ship_speed_m_s, y: r[key] * scale }));
  const speedAxis = rows.length ? axis(rows.map((r) => r.ship_speed_m_s)) : null;
  const diagram = propulsion?.engine_diagram;
  const dv = diagram?.values;
  const diagramAxis = diagram ? roundAxis([...diagram.rows.flatMap((r) => [r.trial_rpm, r.service_rpm]), dv.rated_rpm]) : null;
  const resistanceAxis = resistance.length > 1 ? axis(resistance.map((r) => r.speed_m_s)) : null;
  let centre;
  if (view === 'system') {
    centre = resistanceAxis ? <LineChart title="Resistance and effective power" unit="kN / MW" xLabel="speed m/s" xDomain={resistanceAxis.domain} xTicks={resistanceAxis.ticks} legend
      series={[{ id: 'r', label: 'R kN', color: ORANGE, points: resistance.map((r) => ({ x: r.speed_m_s, y: r.resistance_n / 1e3 })) },
        { id: 'pe', label: 'P_E MW', color: CYAN, dashed: true, points: resistance.map((r) => ({ x: r.speed_m_s, y: r.resistance_n * r.speed_m_s / 1e6 })) }]} /> : null;
  } else if (view === 'power') {
    centre = v ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Top speed (trial)" value={v.top_speed_m_s == null ? '—' : formatValue(v.top_speed_m_s, 3)} unit="m/s"
          sub={`service ${v.service_speed_m_s == null ? '—' : formatValue(v.service_speed_m_s, 3)} m/s · engine ${formatValue(v.max_power_w / 1e6, 3)} MW`} />
        <Metric label="Brake power at design" value={v.design_brake_power_w == null ? '—' : formatValue(v.design_brake_power_w / 1e6, 3)} unit="MW"
          sub={v.design_engine_margin_pct == null ? '' : `margin ${formatValue(v.design_engine_margin_pct, 3)} %`} />
        <Metric label="Propulsive efficiency" value={formatValue(v.design_propulsive_efficiency, 3)} sub={`η₀ ${formatValue(v.design_open_water_efficiency, 3)} · η_H ${formatValue(v.hull_efficiency, 3)}`} />
        <Metric label="Rotor speed at design" value={formatValue(v.design_rpm, 3)} unit="rpm" sub={`J ${formatValue(v.design_J, 3)}`} />
      </dl>
      {lens === 'speed' && <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
        <LineChart title="Brake power" unit="MW" xLabel="speed m/s" xDomain={speedAxis.domain} xTicks={speedAxis.ticks}
          legend series={[{ id: 'pb', label: 'calm water', color: ORANGE, points: sp('brake_power_w', 1e-6) },
            ...(rows[0]?.service_brake_power_w != null ? [{ id: 'ps', label: 'with sea margin', color: ORANGE, dashed: true, points: sp('service_brake_power_w', 1e-6) }] : []),
            ...(v.max_power_w ? [{ id: 'csr', label: 'service rating', color: '#9AA3AE', dashed: true,
              points: speedAxis.domain.map((x) => ({ x, y: v.max_power_w * (v.service_rating_pct ?? 90) / 100 / 1e6 })) }] : [])]} />
        <LineChart title="Efficiencies" unit="" xLabel="speed m/s" xDomain={speedAxis.domain} xTicks={speedAxis.ticks} legend
          series={[{ id: 'e0', label: 'η₀', color: VIOLET, points: sp('open_water_efficiency') }, { id: 'ed', label: 'η_D', color: ORANGE, points: sp('propulsive_efficiency') }]} />
      </div>}
      {lens === 'engine' && <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
        {diagram ? <div className="flex flex-col gap-1.5">
          <LineChart title="Propeller–engine diagram" unit="MW" xLabel="shaft speed rpm" xDomain={diagramAxis.domain} xTicks={diagramAxis.ticks} legend
            series={[{ id: 'trial', label: 'trial', color: ORANGE, points: diagram.rows.map((r) => ({ x: r.trial_rpm, y: r.trial_brake_power_w / 1e6 })) },
              { id: 'heavy', label: `+${formatValue(dv.service_resistance_pct, 2)} % resistance`, color: ORANGE, dashed: true,
                points: diagram.rows.map((r) => ({ x: r.service_rpm, y: r.service_brake_power_w / 1e6 })) },
              { id: 'torque', label: 'engine torque limit', color: '#9AA3AE', points: [{ x: diagramAxis.domain[0], y: dv.max_power_w * diagramAxis.domain[0] / dv.rated_rpm / 1e6 },
                { x: dv.rated_rpm, y: dv.max_power_w / 1e6 }] },
              { id: 'service', label: 'service power', color: CYAN, dashed: true, points: diagramAxis.domain.map((x) => ({ x, y: dv.service_power_w / 1e6 })) }]} />
          <p className="m-0 text-xs text-nv-muted">Light running margin {dv.light_running_margin_pct == null ? '—' : `${formatValue(dv.light_running_margin_pct, 3)} %`} (required {formatValue(dv.required_light_running_margin_pct, 2)} %)
            · engine torque margin in service {dv.service_torque_margin_pct == null ? '—' : `${formatValue(dv.service_torque_margin_pct, 3)} %`}</p>
        </div> : <LineChart title="Rotor speed" unit="rpm" xLabel="speed m/s" xDomain={speedAxis.domain} xTicks={speedAxis.ticks}
          series={[{ id: 'n', color: CYAN, points: sp('rpm') }]} />}
        <LineChart title="Keller margin" unit="A_E/A_0" xLabel="speed m/s" xDomain={speedAxis.domain} xTicks={speedAxis.ticks}
          series={[{ id: 'k', color: CYAN, points: sp('keller_margin') }]} />
      </div>}
      {lens === 'water' && propulsion.open_water && <LineChart title="Open water: B-series (solid) and BEMT (dashed)" unit="" xLabel="J"
        xDomain={[0, propulsion.open_water.values.zero_thrust_J]} xTicks={[0, propulsion.open_water.values.zero_thrust_J / 2, propulsion.open_water.values.zero_thrust_J]} legend
        series={[['KT', ORANGE], ['10KQ', CYAN], ['open_water_efficiency', VIOLET]].flatMap(([key, color]) => [
          { id: key, label: key === 'open_water_efficiency' ? 'η₀' : key, color, points: propulsion.open_water.rows.map((r) => ({ x: r.J, y: r[key] })) },
          { id: `${key}-bemt`, label: `${key === 'open_water_efficiency' ? 'η₀' : key} BEMT`, color, dashed: true,
            points: propulsion.open_water.rows.filter((r) => r[`${key}_bemt`] != null).map((r) => ({ x: r.J, y: r[`${key}_bemt`] })) }])} />}
    </> : <p className="m-0 text-[13px] text-nv-muted">Compute the propulsion for the speed–power curve, the engine margins and the model comparison.</p>;
  } else {
    const rot = wake?.rotation || [];
    centre = wake ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Blade thrust over a revolution" value={`±${formatValue(wake.values.blade_thrust_variation * 50, 3)}`} unit="%" />
        <Metric label="Blade-rate thrust" value={formatValue(wake.values.blade_rate_thrust_amplitude_pct, 3)} unit="%"
          sub={wake.values.unsteady_model === 'sears' ? `at ${formatValue(wake.values.blade_rate_hz, 3)} Hz · k ${formatValue(wake.values.reduced_frequency_blade_rate_07R, 2)} · |S| ${formatValue(wake.values.sears_attenuation_blade_rate_07R, 2)}`
            : `at ${formatValue(wake.values.blade_rate_hz, 3)} Hz`} />
        <Metric label="Lowest local σ" value={formatValue(wake.values.minimum_local_cavitation_number, 3)}
          sub={`r/R ${formatValue(wake.values.minimum_sigma_r_over_R, 2)} · ${formatValue(wake.values.minimum_sigma_angle_deg, 3)}°`} />
        <Metric label="Hull pressure pulses" value="—" sub="Holden: planned" />
      </dl>
      <LineChart title="Thrust around the revolution" unit="kN" xLabel="angle °" xDomain={[0, 360]} xTicks={[0, 180, 360]} legend
        series={[{ id: 'b', label: 'one blade', color: ORANGE, points: rot.map((r) => ({ x: r.azimuth_deg, y: r.blade_thrust_n / 1e3 })) },
          { id: 'r', label: 'shaft ÷ blades', color: CYAN, points: rot.map((r) => ({ x: r.azimuth_deg, y: r.rotor_thrust_n / 1e3 / (spec.geometry?.blades || 1) })) }]} />
    </> : <p className="m-0 text-[13px] text-nv-muted">Analyse the propeller in the wake for the blade-rate loads and the cavitation around the revolution.</p>;
  }

  const titles = { system: 'System · hull', power: 'Power · propulsion and engine', dynamics: 'Dynamics · wake and cavitation' };
  const kind = view === 'dynamics' ? 'wake' : 'propulsion';
  const runLabel = view === 'dynamics' ? 'Analyse in the wake' : 'Compute propulsion';
  const result = kind === 'wake' ? wake : propulsion;
  const metrics = kind === 'wake'
    ? (wake ? [['Blade-rate T', formatValue(wake.values.blade_rate_thrust_amplitude_pct, 3), '%'], ['Lowest σ', formatValue(wake.values.minimum_local_cavitation_number, 3), ''],
      ['Over a rev', `±${formatValue(wake.values.blade_thrust_variation * 50, 3)}`, '%']] : null)
    : (v ? [['P brake', v.design_brake_power_w == null ? '—' : formatValue(v.design_brake_power_w / 1e6, 3), 'MW'], ['η prop.', formatValue(v.design_propulsive_efficiency, 3), ''],
      ['Top speed', v.top_speed_m_s == null ? '—' : formatValue(v.top_speed_m_s, 3), 'm/s']] : null);
  const side = <>
    <RunCard title="Latest run" when={result ? savedAt(times[kind]) : ''} stale={dirty && !!result} onRun={() => act(kind)} runDisabled={busy}
      metrics={metrics} empty={`Not computed yet: ${runLabel}.`} />
    {result && <p className="m-0 -mt-3 text-xs text-nv-muted">Saved with the version: change section and it is still here.</p>}
    <div className="aspect-[4/3] w-full shrink-0 overflow-hidden rounded-lg border border-nv-line"><RotorViewport spec={spec} /></div>
    <p className="m-0 text-xs text-nv-muted">Propeller of this version: B{spec.geometry?.blades}-{Math.round((spec.geometry?.area_ratio || 0) * 100)},
      Ø {formatValue(spec.geometry?.diameter_m, 3)} m, P/D {formatValue(spec.geometry?.pitch_ratio, 3)} (Rotor section); drag to turn.</p>
    <OptimisationCard kept={optimisation} section="marine" simulationId={simulation.id} view={view} label="Marine" busy={busy}
      onApplied={async (out) => { await onApplied?.(out); load(); }} onShowWorkflow={onShowWorkflow} onError={setError} />
    {view === 'power' && rows.length > 0 && <>
    <table className="w-full border-collapse text-[12.5px]"><caption className="pb-2 text-left text-[13px] font-medium text-nv-ink-strong">Speed–power</caption>
      <thead><tr className="text-nv-muted"><th scope="col" className="text-left font-normal">V m/s</th><th scope="col" className="text-right font-normal">P_B MW</th>
        <th scope="col" className="text-right font-normal">rpm</th><th scope="col" className="text-right font-normal">Keller</th></tr></thead>
      <tbody>{rows.map((r) => <tr key={r.ship_speed_m_s} className="border-t border-nv-line"><td className="py-1">{formatValue(r.ship_speed_m_s, 3)}</td>
        <td className="py-1 text-right font-mono">{formatValue(r.brake_power_w / 1e6, 3)}</td><td className="py-1 text-right font-mono">{formatValue(r.rpm, 3)}</td>
        <td className={`py-1 text-right font-mono ${r.keller_margin < 0 ? 'text-nv-warn' : ''}`}>{formatValue(r.keller_margin, 2)}</td></tr>)}</tbody></table>
      <Notes notes={propulsion.notes} />
    </>}
    {view === 'dynamics' && wake && <>
    <table className="w-full border-collapse text-[12.5px]"><caption className="pb-2 text-left text-[13px] font-medium text-nv-ink-strong">Shaft harmonics</caption>
      <thead><tr className="text-nv-muted"><th scope="col" className="text-left font-normal">× shaft rate</th><th scope="col" className="text-right font-normal">thrust %</th>
        <th scope="col" className="text-right font-normal">torque %</th></tr></thead>
      <tbody>{wake.harmonics.map((r) => <tr key={r.harmonic_of_shaft_rate} className="border-t border-nv-line"><td className="py-1">{r.harmonic_of_shaft_rate}</td>
        <td className="py-1 text-right font-mono">{formatValue(r.thrust_amplitude_pct, 3)}</td><td className="py-1 text-right font-mono">{formatValue(r.torque_amplitude_pct, 3)}</td></tr>)}</tbody></table>
      <Notes notes={wake.notes} />
    </>}
  </>;

  return <SheetLayout
    header={<SectionHeader title={titles[view]} context={context} kind="marine" busy={busy} dirty={dirty}
      onSave={() => save().catch((e) => setError(e.message))} onOptimise={onOpenWorkflow ? optimise : null}
      runLabel={runLabel} onRun={() => act(kind)} />}
    title={{ system: 'Hull', power: 'Propulsion', dynamics: 'Wake' }[view]} sections={sections} open={openId} onOpen={setSheetOpen}
    views={view === 'power' && propulsion ? [['speed', 'Speed–power'], ['engine', 'Engine'], ...(propulsion.open_water ? [['water', 'Open water']] : [])] : null}
    view={lens} onView={setLens}
    centre={<>{error && <Notice tone="err">{error}</Notice>}{centre}</>}
    side={side} />;
}
