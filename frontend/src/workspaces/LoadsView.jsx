import { useEffect, useMemo, useState } from 'react';
import { Download, Play, X } from 'lucide-react';
import { formatValue, niceTicks } from '../lib/blade.js';
import LineChart, { useElementWidth } from '../ui/LineChart.jsx';
import { Button, Notice } from '../ui/controls.jsx';

// Full-screen view of a Design load cases block: the design figures first, then every simulation's time series on a
// shared time axis, where the fatigue damage comes from, and the design extremes with the case that sets them.

const COLOURS = ['#4CC9F0', '#FF8533', '#B49CFB', '#46D19A', '#F2B544', '#E58FB7', '#C4CAD2'];
const KIND = { fatigue: 'Fatigue', ultimate: 'Ultimate', extrapolation: 'Extrapolated' };
const label = (s) => s.replace(/_/g, ' ');
const UNITS = { wind_speed: 'm/s', rotor_speed: 'rad/s', pitch: '°', power: 'W', aero_power: 'W', thrust: 'N', root_flap_moment: 'N·m',
  tip_flap: 'm', tower_top_fa: 'm', tower_top_ss: 'm', gen_torque: 'N·m' };

function DamageChart({ rows, signal, m }) {
  const [box, width] = useElementWidth(600);
  const fatigue = rows.filter((r) => r.kind === 'fatigue' && r[`${signal}_del`] != null);
  const speeds = [...new Set(fatigue.map((r) => r.wind_speed_m_s))].sort((a, b) => a - b);
  const terms = speeds.map((V) => fatigue.filter((r) => r.wind_speed_m_s === V).reduce((s, r) => s + r.probability * r[`${signal}_del`] ** m, 0));
  const probability = speeds.map((V) => fatigue.filter((r) => r.wind_speed_m_s === V).reduce((s, r) => s + r.probability, 0));
  const total = terms.reduce((a, b) => a + b, 0);
  if (!speeds.length || !total) return <p ref={box} className="m-0 text-xs text-nv-muted">No fatigue case for {label(signal)}.</p>;
  const height = 170, m0 = { l: 12, r: 12, t: 18, b: 24 };
  const bw = (width - m0.l - m0.r) / speeds.length;
  const top = Math.max(...terms) / total, pTop = Math.max(...probability);
  const Y = (share) => m0.t + (1 - share / top) * (height - m0.t - m0.b);
  return <div ref={box}>
    <svg width={width} height={height} role="img" aria-label={`Share of the lifetime fatigue damage of ${label(signal)} by wind speed`}>
      {speeds.map((V, i) => { const share = terms[i] / total; const x = m0.l + i * bw;
        return <g key={V}><rect x={x + bw * 0.22} y={Y(share)} width={bw * 0.56} height={height - m0.b - Y(share)} rx="2" fill="#FF8533" />
          <text x={x + bw / 2} y={Y(share) - 5} textAnchor="middle" className="fill-nv-ink font-mono text-[11px]">{Math.round(share * 100)}%</text>
          <text x={x + bw / 2} y={height - 7} textAnchor="middle" className="fill-nv-muted font-mono text-[11px]">{formatValue(V, 3)}</text></g>; })}
      <polyline points={speeds.map((V, i) => `${m0.l + i * bw + bw / 2},${m0.t + (1 - probability[i] / pTop) * (height - m0.t - m0.b)}`).join(' ')}
        fill="none" stroke="#C4CAD2" strokeWidth="1.5" strokeDasharray="5 4" />
      <text x={width - m0.r} y={height - 7} textAnchor="end" className="fill-nv-muted text-[11px]">m/s</text>
    </svg>
  </div>;
}

function csv(rows) {
  const columns = [...new Set(rows.flatMap((r) => Object.keys(r)))];
  const cell = (v) => (v == null ? '' : typeof v === 'string' ? `"${v.replace(/"/g, '""')}"` : String(v));
  return [columns.join(','), ...rows.map((r) => columns.map((c) => cell(r[c])).join(','))].join('\n');
}

export default function LoadsView({ result, blockId, onRun, running, onClose }) {
  const block = result?.blocks?.[blockId];
  const table = block?.outputs?.table;
  const values = block?.outputs?.values || {};
  const histories = useMemo(() => table?.histories || [], [table]);
  const [chosen, setChosen] = useState(0);
  const available = useMemo(() => [...new Set(histories.flatMap((h) => Object.keys(h.signals)))], [histories]);
  const [shown, setShown] = useState(null);
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
    window.addEventListener('keydown', key, true);
    return () => window.removeEventListener('keydown', key, true);
  }, [onClose]);
  if (!table) return null;
  const rows = table.rows || [];
  const fatigue = Object.entries(table.fatigue || {});
  const extremes = table.extremes || [];
  const signals = shown || available.filter((s) => ['wind_speed', 'rotor_speed', 'pitch', extremes[0] || fatigue[0]?.[0]].includes(s));
  const history = histories[chosen];
  const cases = [...new Set(rows.map((r) => r.case))];
  const governing = (signal) => {
    let best = null;
    for (const r of rows) {
      if (r.kind === 'fatigue' || r[`${signal}_max`] == null) continue;
      if (!best || r[`${signal}_max`] > best[`${signal}_max`]) best = r;
    }
    return best;
  };
  const extrapolated = (signal) => Object.entries(values).find(([k]) => k.startsWith(`${signal}_extrapolated_`))?.[1];
  const exportCsv = () => {
    const url = URL.createObjectURL(new Blob([csv(rows)], { type: 'text/csv' }));
    const link = document.createElement('a');
    link.href = url; link.download = `${blockId}-load-cases.csv`; link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  };
  const domain = history ? [history.time[0], history.time.at(-1)] : [0, 1];
  const ticks = niceTicks(domain[0], domain[1], 5).filter((t) => t >= domain[0] && t <= domain[1]);
  const [first] = fatigue;
  const firstExtreme = extremes[0];
  const kpi = (title, value, unit, sub, tone) => <div className="rounded-lg border border-nv-line p-2.5">
    <div className="truncate text-xs text-nv-muted">{title}</div>
    <div className="font-mono text-[20px] text-nv-ink-strong">{value != null ? formatValue(value, 4) : '—'}<span className="ml-1 text-xs text-nv-muted">{unit}</span></div>
    {sub && <div className={`truncate text-xs ${tone === 'warn' ? 'text-nv-warn-ink' : 'text-nv-muted'}`}>{sub}</div>}</div>;
  const gov = firstExtreme && governing(firstExtreme);
  const extrap = firstExtreme && extrapolated(firstExtreme);
  return <section role="dialog" aria-label="Load case view" className="absolute inset-0 z-40 flex flex-col bg-nv-canvas">
    <header className="flex flex-wrap items-center gap-3 border-b border-nv-line px-4 py-2.5">
      <h2 className="m-0 text-[15px] font-semibold text-nv-ink">Load cases · {blockId}</h2>
      <span className="text-[12.5px] text-nv-muted">{rows.length} simulations of {formatValue(table.duration_s, 3)} s · first {formatValue(table.transient_s, 3)} s discarded</span>
      <span className="ml-auto flex items-center gap-2">
        <Button onClick={exportCsv}><Download size={14} aria-hidden="true" />Export CSV</Button>
        <Button variant="primary" disabled={running} onClick={onRun}><Play size={14} aria-hidden="true" />{running ? 'Running…' : 'Re-run'}</Button>
        <button type="button" onClick={onClose} className="flex h-8 items-center gap-1.5 rounded-md border border-nv-edge bg-nv-chrome px-3 text-[12.5px] text-nv-ink hover:bg-nv-hover">
          <X size={14} aria-hidden="true" />Back to canvas</button></span>
    </header>
    <div className="grid min-h-0 flex-1 grid-cols-[300px_minmax(0,1fr)_auto]">
      <aside aria-label="Cases" className="flex min-h-0 flex-col gap-3 overflow-y-auto border-r border-nv-line p-4">
        {cases.map((name) => { const own = histories.map((h, i) => [h, i]).filter(([h]) => h.case === name); const kind = rows.find((r) => r.case === name)?.kind;
          return <div key={name} className="flex flex-col gap-1.5 rounded-lg border border-nv-line p-2.5">
            <div className="flex items-baseline gap-2"><span className="truncate text-[13px] font-medium text-nv-ink-strong">{name}</span>
              <span className="ml-auto shrink-0 text-[11.5px] text-nv-muted">{KIND[kind] || kind}</span></div>
            <div className="flex flex-wrap gap-1">{own.map(([h, i]) => <button key={i} type="button" aria-pressed={i === chosen} onClick={() => setChosen(i)}
              className={`h-7 rounded-md border px-2 font-mono text-[11.5px] ${i === chosen ? 'border-nv-accent bg-nv-accent/15 text-nv-ink' : 'border-nv-edge text-nv-reference hover:bg-nv-hover'}`}>
              {formatValue(h.wind_speed_m_s, 3)} m/s{own.filter(([o]) => o.wind_speed_m_s === h.wind_speed_m_s).length > 1 ? ` · s${h.seed}` : ''}</button>)}</div>
          </div>; })}
        <div className="flex flex-col gap-1.5 border-t border-nv-line pt-3">
          <span className="text-[12.5px] font-medium text-nv-ink">Signals</span>
          <div className="flex flex-wrap gap-1.5">{available.map((s) => { const on = signals.includes(s);
            return <button key={s} type="button" aria-pressed={on} onClick={() => setShown(on ? signals.filter((x) => x !== s) : [...signals, s])}
              className={`h-7 rounded-full border px-2.5 text-[11.5px] ${on ? 'border-nv-accent text-nv-ink' : 'border-nv-edge text-nv-muted hover:text-nv-ink'}`}>{label(s)}</button>; })}</div>
        </div>
        <p className="m-0 text-[11.5px] text-nv-muted">The block's values (lifetime DEL, design extremes, AEP) feed constraints and optimisers on the canvas.</p>
      </aside>
      <main className="flex min-w-0 flex-col gap-4 overflow-y-auto p-5">
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          {first ? kpi(`Lifetime DEL, ${label(first[0])} (m = ${first[1]})`, values[`${first[0]}_lifetime_del`], UNITS[first[0]] || '', 'Weibull-weighted fatigue cases') : kpi('Lifetime DEL', null, '', 'no fatigue signal')}
          {kpi(`50-year extreme, ${label(firstExtreme || '')}`, extrap, UNITS[firstExtreme] || '', extrap == null ? 'no extrapolation case'
            : values[`${firstExtreme}_extrapolation_reliable`] === 0 ? 'indicative: too little data (see note)' : 'extrapolated (DLC 1.1)',
            values[`${firstExtreme}_extrapolation_reliable`] === 0 ? 'warn' : undefined)}
          {kpi(`Design max, ${label(firstExtreme || '')}`, firstExtreme ? values[`${firstExtreme}_design_max`] : null, UNITS[firstExtreme] || '',
            table.design_sources?.[firstExtreme] || (gov ? `largest simulated in ${gov.case}` : ''), 'warn')}
          {kpi('Dynamic AEP', values.aep_dynamic_kwh != null ? values.aep_dynamic_kwh / 1000 : null, 'MWh', 'mean power of the fatigue cases')}
        </div>
        {(block.outputs.notes || []).filter((n) => n.startsWith('Extrapolation on too little data')).map((n) => <Notice key={n} tone="warn">{n}</Notice>)}
        <section aria-label="Time series" className="flex flex-col gap-2 rounded-xl border border-nv-line bg-nv-panel p-3">
          <h3 className="m-0 text-[13px] font-semibold text-nv-ink">{history ? `${history.case} · ${formatValue(history.wind_speed_m_s, 3)} m/s · seed ${history.seed}` : 'Time series'}</h3>
          {!history ? <Notice tone="info">This run kept no time series (store_histories off).</Notice>
            : signals.filter((s) => history.signals[s]).map((s, i) => <LineChart key={s} title={label(s)} unit={UNITS[s]} xLabel="s" xDomain={domain} xTicks={ticks} height={signals.length > 3 ? 130 : 170}
              series={[{ id: s, color: COLOURS[i % COLOURS.length], width: 1.4, points: history.time.map((t, k) => ({ x: t, y: history.signals[s][k] })) }]} />)}
        </section>
        {fatigue.map(([signal, m]) => <section key={signal} aria-label={`Fatigue of ${signal}`} className="rounded-xl border border-nv-line bg-nv-panel p-3">
          <div className="mb-1 flex flex-wrap items-baseline gap-3"><h3 className="m-0 text-[13px] font-semibold text-nv-ink">Where the fatigue of {label(signal)} comes from</h3>
            <span className="text-xs text-nv-muted">bars: share of the lifetime damage · dashed: Weibull probability</span></div>
          <DamageChart rows={rows} signal={signal} m={m} /></section>)}
      </main>
      <section aria-label="Design extremes" className="flex min-h-0 flex-col gap-3 overflow-y-auto border-l border-nv-line p-4" style={{ width: 'min(32vw, 480px)' }}>
        <h3 className="m-0 text-[13px] font-semibold text-nv-ink">Design extremes</h3>
        <table className="w-full text-left text-[12.5px] tabular-nums"><thead className="text-nv-muted"><tr><th className="py-1 font-normal">Signal</th>
          <th className="py-1 text-right font-normal">Design max</th></tr></thead>
          <tbody>{extremes.map((s) => <tr key={s} className="border-t border-nv-line"><td className="py-1.5">{label(s)}
            <div className="text-[11.5px] text-nv-muted">{table.design_sources?.[s] || ''}</div></td>
            <td className="py-1.5 text-right align-top font-mono">{formatValue(values[`${s}_design_max`], 4)} <span className="text-xs text-nv-muted">{UNITS[s] || ''}</span></td></tr>)}</tbody></table>
        <h3 className="m-0 mt-2 text-[13px] font-semibold text-nv-ink">Every simulation</h3>
        <div className="overflow-x-auto"><table className="w-full text-left text-[12px] tabular-nums"><thead className="text-nv-muted"><tr><th className="py-1 font-normal">Case</th><th className="py-1 text-right font-normal">m/s</th>
          {extremes.slice(0, 2).map((s) => <th key={s} className="py-1 text-right font-normal">{label(s)} max</th>)}</tr></thead>
          <tbody>{rows.map((r, i) => <tr key={i} onClick={() => setChosen(i)} className={`cursor-pointer border-t border-nv-line ${i === chosen ? 'text-nv-ink' : 'text-nv-reference hover:text-nv-ink'}`}>
            <td className="max-w-[140px] truncate py-1">{r.case}</td><td className="py-1 text-right font-mono">{formatValue(r.wind_speed_m_s, 3)}</td>
            {extremes.slice(0, 2).map((s) => <td key={s} className="py-1 text-right font-mono">{formatValue(r[`${s}_max`], 4)}</td>)}</tr>)}</tbody></table></div>
        {block.outputs.notes?.length > 0 && <details className="text-xs text-nv-muted"><summary className="cursor-pointer text-nv-reference">Model notes</summary>
          <div className="mt-2 flex flex-col gap-1.5">{block.outputs.notes.map((n) => <p key={n} className="m-0">{n}</p>)}</div></details>}
      </section>
    </div>
  </section>;
}
