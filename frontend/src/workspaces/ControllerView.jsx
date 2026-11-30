import { useEffect, useState } from 'react';
import { Play, X } from 'lucide-react';
import { formatValue, niceTicks } from '../lib/blade.js';
import LineChart, { useElementWidth } from '../ui/LineChart.jsx';
import { Button, Notice, Segmented, SelectField } from '../ui/controls.jsx';

// Full-screen view of an LQR / LQG block: the design goal on the left (one knob, then the physical limits that set the
// weights), closed-loop poles, gain schedule and margins in the centre, and the gust preview on the plant on the right.

const GOAL = { tuning: 0.5, speed_error_rpm: 0.5, pitch_excursion_deg: 2.0, torque_deviation_pct: 10.0, pitch_rate_deg_s: 8.0, tower_damping: 'medium' };
const field = 'h-8 w-full min-w-0 rounded-md border border-nv-edge bg-nv-chrome px-2 font-mono text-[12.5px] text-nv-ink focus:border-nv-accent focus:outline-none';
const POINT_COLOURS = ['#7A5230', '#9C6633', '#BF7A36', '#E08D3A', '#FF8533', '#FFA161', '#FFBE8F', '#FFD9BD'];

function Num({ label, value, unit, onChange, placeholder }) {
  const shown = value == null ? '' : String(value);
  const [text, setText] = useState(shown);
  useEffect(() => { setText(shown); }, [shown]);
  return <label className="grid grid-cols-[132px_minmax(0,1fr)_40px] items-center gap-2 text-[12.5px] text-nv-muted">{label}
    <input aria-label={label} inputMode="decimal" className={field} value={text} placeholder={placeholder} onChange={(e) => setText(e.target.value)}
      onBlur={() => { const t = text.trim(); const n = Number(t); if (t === '') onChange(null); else if (Number.isFinite(n) && n > 0) onChange(n); else setText(shown); }}
      onKeyDown={(e) => { if (e.key === 'Enter') e.currentTarget.blur(); }} /><span className="text-xs">{unit}</span></label>;
}

function PoleMap({ rows, points }) {
  const [box, width] = useElementWidth(420);
  const height = 300;
  const open = rows.filter((r) => r.loop === 'open'), closed = rows.filter((r) => r.loop === 'controller');
  const all = [...open, ...closed];
  if (!all.length) return <div ref={box} className="grid h-[300px] place-items-center text-xs text-nv-muted">No poles</div>;
  const reals = all.map((r) => r.real), imags = all.map((r) => r.imag);
  const xTicks = niceTicks(Math.min(...reals, 0), Math.max(...reals, 0), 4), yTicks = niceTicks(0, Math.max(...imags, 0.5), 3);
  const [x0, x1, y1] = [xTicks[0], xTicks.at(-1), yTicks.at(-1)];
  const m = { l: 44, r: 12, t: 12, b: 28 };
  const X = (v) => m.l + (v - x0) / (x1 - x0) * (width - m.l - m.r), Y = (v) => m.t + (1 - v / y1) * (height - m.t - m.b);
  const colour = (p) => POINT_COLOURS[Math.round(points.indexOf(p) / Math.max(points.length - 1, 1) * (POINT_COLOURS.length - 1))] || '#FF8533';
  return <div ref={box}>
    <svg width={width} height={height} role="img" aria-label={`Poles: ${open.length} open loop, ${closed.length} closed loop over ${points.length} design points`}>
      {xTicks.map((t) => <g key={`x${t}`}><line x1={X(t)} x2={X(t)} y1={m.t} y2={height - m.b} stroke={t === 0 ? '#3A424E' : '#171B21'} />
        <text x={X(t)} y={height - 8} textAnchor="middle" className="fill-nv-muted font-mono text-[11px]">{formatValue(t, 3)}</text></g>)}
      {yTicks.map((t) => <g key={`y${t}`}><line x1={m.l} x2={width - m.r} y1={Y(t)} y2={Y(t)} stroke="#171B21" />
        <text x={m.l - 6} y={Y(t) + 4} textAnchor="end" className="fill-nv-muted font-mono text-[11px]">{formatValue(t, 3)}</text></g>)}
      <text x={width - m.r} y={height - m.b - 6} textAnchor="end" className="fill-nv-muted text-[11px]">Re 1/s</text>
      <text x={m.l + 4} y={m.t + 12} className="fill-nv-muted text-[11px]">Im rad/s</text>
      {open.map((p, i) => <circle key={`o${i}`} cx={X(p.real)} cy={Y(p.imag)} r={5} fill="none" stroke={colour(p.design_point)} strokeWidth="1.6"><title>{`open loop at ${p.design_point}: ${formatValue(p.real, 3)} ± ${formatValue(p.imag, 3)}j`}</title></circle>)}
      {closed.map((p, i) => <circle key={`c${i}`} cx={X(p.real)} cy={Y(p.imag)} r={4.5} fill={colour(p.design_point)}><title>{`closed loop at ${p.design_point}: ζ ${formatValue(p.damping_ratio, 3)}`}</title></circle>)}
    </svg>
  </div>;
}

function GainChart({ rows }) {
  const gains = rows.filter((r) => r.loop === 'gains');
  const keys = [...new Set(gains.flatMap((r) => Object.keys(r).filter((k) => /^Ki?_/.test(k))))];
  if (gains.length < 2) return <p className="m-0 text-xs text-nv-muted">One design point: no schedule.</p>;
  const xs = gains.map((r) => r.design_point);
  const colours = ['#FF8533', '#B49CFB', '#4CC9F0', '#46D19A', '#F2B544', '#E58FB7'];
  const scale = Math.max(...keys.flatMap((k) => gains.map((r) => Math.abs(r[k] || 0)))) || 1;
  const ticks = niceTicks(Math.min(...xs), Math.max(...xs), 3);
  return <LineChart title="Gains, each normalised to its largest value" xLabel="m/s" xDomain={[Math.min(...xs), Math.max(...xs)]} xTicks={ticks.filter((t) => t >= xs[0] && t <= xs.at(-1))} height={280} legend
    series={keys.slice(0, 6).map((k, i) => { const top = Math.max(...gains.map((r) => Math.abs(r[k] || 0))) || scale;
      return { id: k, label: k.replace('_command', '').replace(/_/g, ' '), color: colours[i], points: gains.map((r) => ({ x: r.design_point, y: (r[k] || 0) / top })) }; })} />;
}

function Preview({ preview }) {
  if (!preview) return <Notice tone="info">Connect the plant before the controller (turbine dynamics or rotor plant in the chain) to preview the response to a gust.</Notice>;
  const t = preview.time;
  const domain = [t[0], t.at(-1)];
  const ticks = niceTicks(domain[0], domain[1], 4).filter((v) => v >= domain[0] && v <= domain[1]);
  const base = preview.baseline;
  const chart = (key, title, unit, scale = 1) => preview.signals[key] && <LineChart key={key} title={title} unit={unit} xLabel="s" xDomain={domain} xTicks={ticks} height={150} legend={Boolean(base)}
    series={[{ id: 'lqr', label: 'LQR', color: '#FF8533', points: t.map((x, i) => ({ x, y: preview.signals[key][i] * scale })) },
      ...(base?.signals[key] ? [{ id: 'base', label: 'replaced controller', color: '#C4CAD2', dashed: true, points: base.time.map((x, i) => ({ x, y: base.signals[key][i] * scale })) }] : [])]} />;
  return <div className="flex flex-col gap-3">
    {chart('wind', 'Wind (IEC operating gust)', 'm/s')}
    {chart('rotor_speed', 'Rotor speed', 'rpm', 30 / Math.PI)}
    {chart('pitch', 'Pitch', '°')}
    {chart('tower_top_fa', 'Tower top fore-aft', 'mm', 1000)}
  </div>;
}

export default function ControllerView({ result, blockId, config, onConfig, onRun, running, onClose }) {
  const block = result?.blocks?.[blockId];
  const table = block?.outputs?.table;
  const values = block?.outputs?.values || {};
  useEffect(() => {
    const key = (e) => { if (e.key === 'Escape') { e.stopPropagation(); onClose(); } };
    window.addEventListener('keydown', key, true);
    return () => window.removeEventListener('keydown', key, true);
  }, [onClose]);
  if (!table) return null;
  const rows = table.rows || [];
  const points = [...new Set(rows.map((r) => r.design_point))];
  const goal = { ...GOAL, ...(config.goal || {}) };
  const setGoal = (patch) => onConfig({ ...config, tuning_mode: 'goal', goal: { ...goal, ...patch } });
  const simple = (config.tuning_mode || table.tuning_mode) === 'goal';
  const preview = table.preview;
  const minDamping = (p) => Math.min(...rows.filter((r) => r.loop === 'controller' && r.design_point === p).map((r) => r.damping_ratio));
  const slowest = (p) => Math.max(...rows.filter((r) => r.loop === 'controller' && r.design_point === p).map((r) => r.real));
  const kpi = (label, value, unit, reference, better = 'lower') => <div className="rounded-lg border border-nv-line p-2.5">
    <div className="text-xs text-nv-muted">{label}</div>
    <div className="font-mono text-[20px] text-nv-ink-strong">{value != null ? formatValue(value, 3) : '—'}<span className="ml-1 text-xs text-nv-muted">{unit}</span></div>
    {reference != null && <div className={`text-xs ${(better === 'lower' ? value <= reference : value >= reference) ? 'text-nv-ok-ink' : 'text-nv-warn-ink'}`}>replaced controller {formatValue(reference, 3)} {unit}</div>}
  </div>;
  return <section role="dialog" aria-label="Controller view" className="absolute inset-0 z-40 flex flex-col bg-nv-canvas">
    <header className="flex flex-wrap items-center gap-3 border-b border-nv-line px-4 py-2.5">
      <h2 className="m-0 text-[15px] font-semibold text-nv-ink">Controller · {blockId}</h2>
      <span className="text-[12.5px] text-nv-muted">{table.weights && simple ? 'simple tuning' : 'explicit weights'} · {points.length} design point{points.length === 1 ? '' : 's'}</span>
      <span className="ml-auto flex items-center gap-2">
        <Button variant="primary" disabled={running} onClick={onRun}><Play size={14} aria-hidden="true" />{running ? 'Designing…' : 'Design gains'}</Button>
        <button type="button" onClick={onClose} className="flex h-8 items-center gap-1.5 rounded-md border border-nv-edge bg-nv-chrome px-3 text-[12.5px] text-nv-ink hover:bg-nv-hover">
          <X size={14} aria-hidden="true" />Back to canvas</button></span>
    </header>
    <div className="grid min-h-0 flex-1 grid-cols-[340px_minmax(0,1fr)_auto]">
      <aside aria-label="Design goal" className="flex min-h-0 flex-col gap-4 overflow-y-auto border-r border-nv-line p-4">
        <div className="flex flex-col gap-2">
          <h3 className="m-0 text-[13px] font-semibold text-nv-ink">Goal</h3>
          {!simple && <Notice tone="info" action={<Button className="!h-7 !px-2 text-xs" onClick={() => setGoal({})}>Use simple tuning</Button>}>Explicit weights from the block settings are in use.</Notice>}
          <label className="flex flex-col gap-1.5 text-[12.5px] text-nv-muted">Speed regulation against actuator effort
            <span className="grid grid-cols-[48px_minmax(0,1fr)_40px] items-center gap-2 text-xs">Smooth
              <input type="range" aria-label="Tuning, smooth to tight" min="0" max="1" step="0.05" value={goal.tuning} disabled={!simple}
                onChange={(e) => setGoal({ tuning: Number(e.target.value) })} className="accent-[#FF8533]" />Tight</span></label>
          <Num label="Allowed speed error" unit="rpm" value={goal.speed_error_rpm} onChange={(v) => v && setGoal({ speed_error_rpm: v })} />
          <Num label="Pitch excursion" unit="°" value={goal.pitch_excursion_deg} onChange={(v) => v && setGoal({ pitch_excursion_deg: v })} />
          <Num label="Pitch rate limit" unit="°/s" value={goal.pitch_rate_deg_s} placeholder="none" onChange={(v) => setGoal({ pitch_rate_deg_s: v })} />
          <Num label="Torque deviation" unit="%" value={goal.torque_deviation_pct} onChange={(v) => v && setGoal({ torque_deviation_pct: v })} />
          <SelectField label="Tower damping" value={goal.tower_damping} onChange={(tower_damping) => setGoal({ tower_damping })}
            options={[['off', 'Off'], ['low', 'Low'], ['medium', 'Medium'], ['high', 'High']]} />
          <p className="m-0 text-[11.5px] text-nv-muted">The limits become Bryson weights; the knob scales the speed and tower weights tenfold either way.</p>
        </div>
        <div className="flex flex-col gap-2 border-t border-nv-line pt-3">
          <h3 className="m-0 text-[13px] font-semibold text-nv-ink">Feedback</h3>
          <Segmented label="Feedback" value={config.feedback || 'kalman'} onChange={(feedback) => onConfig({ ...config, feedback })}
            options={[['full_state', 'Full state'], ['kalman', 'Kalman (LQG)']]} />
          {(config.feedback || 'kalman') === 'kalman' && <label className="flex items-center gap-2 text-[12.5px] text-nv-reference">
            <input type="checkbox" checked={Boolean(config.estimate_wind)} onChange={(e) => onConfig({ ...config, estimate_wind: e.target.checked })} className="accent-[#FF8533]" />
            Estimate the wind speed</label>}
        </div>
        <div className="flex flex-col gap-2 border-t border-nv-line pt-3">
          <h3 className="m-0 text-[13px] font-semibold text-nv-ink">Gust preview</h3>
          <Num label="Wind speed" unit="m/s" value={config.preview?.wind_speed_m_s} placeholder="first above rated" onChange={(v) => onConfig({ ...config, preview: { ...(config.preview || {}), wind_speed_m_s: v } })} />
          <label className="flex items-center gap-2 text-[12.5px] text-nv-reference">
            <input type="checkbox" checked={config.preview?.enabled !== false} onChange={(e) => onConfig({ ...config, preview: { ...(config.preview || {}), enabled: e.target.checked } })} className="accent-[#FF8533]" />
            Simulate the gust on the plant (a few seconds on the aeroelastic model)</label>
        </div>
        <p className="m-0 text-[11.5px] text-nv-muted">Changes apply when you press Design gains; every other setting stays in the block settings on the canvas.</p>
      </aside>
      <main className="flex min-w-0 flex-col gap-4 overflow-y-auto p-5">
        <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
          {kpi('Speed error in the gust', values.preview_speed_error_pct, '%', values.baseline_speed_error_pct)}
          {kpi('Peak pitch rate', values.preview_peak_pitch_rate_deg_s, '°/s', values.baseline_peak_pitch_rate_deg_s)}
          {kpi('Tower top, max', values.preview_tower_top_fa_max_m != null ? values.preview_tower_top_fa_max_m * 1000 : null, 'mm', values.baseline_tower_top_fa_max_m != null ? values.baseline_tower_top_fa_max_m * 1000 : null)}
          {kpi('Least damped closed-loop pole', values.closed_loop_min_damping != null ? values.closed_loop_min_damping * 100 : null, '%')}
        </div>
        <div className="grid grid-cols-1 gap-4 2xl:grid-cols-2">
          <section aria-label="Poles" className="rounded-xl border border-nv-line bg-nv-panel p-3">
            <div className="mb-1 flex flex-wrap items-baseline gap-3"><h3 className="m-0 text-[13px] font-semibold text-nv-ink">Poles</h3>
              <span className="text-xs text-nv-muted">○ open loop · ● closed loop · darker = lower wind speed</span></div>
            <PoleMap rows={rows} points={points} /></section>
          <section aria-label="Gain schedule" className="rounded-xl border border-nv-line bg-nv-panel p-3"><GainChart rows={rows} /></section>
        </div>
        <section aria-label="Design points" className="rounded-xl border border-nv-line bg-nv-panel p-3">
          <h3 className="m-0 mb-2 text-[13px] font-semibold text-nv-ink">Design points</h3>
          <table className="w-full text-left text-[12.5px] tabular-nums"><thead className="text-nv-muted"><tr>
            <th className="p-1.5 font-normal">Wind</th><th className="p-1.5 text-right font-normal">Rotor speed</th><th className="p-1.5 text-right font-normal">Pitch</th>
            <th className="p-1.5 text-right font-normal">Slowest pole</th><th className="p-1.5 text-right font-normal">Least damping</th></tr></thead>
            <tbody>{points.map((p, i) => { const op = table.operating_points?.[i]; const z = minDamping(p);
              return <tr key={p} className="border-t border-nv-line"><td className="p-1.5">{formatValue(p, 3)} m/s</td>
                <td className="p-1.5 text-right font-mono">{op ? `${formatValue(op.rotor_speed * 30 / Math.PI, 3)} rpm` : '—'}</td>
                <td className="p-1.5 text-right font-mono">{op ? `${formatValue(op.pitch, 3)}°` : '—'}</td>
                <td className="p-1.5 text-right font-mono">{formatValue(slowest(p), 3)} 1/s</td>
                <td className={`p-1.5 text-right font-mono ${z < 0.1 ? 'text-nv-warn-ink' : ''}`}>{formatValue(z * 100, 3)} %</td></tr>; })}</tbody></table>
        </section>
        {block.outputs.notes?.length > 0 && <details className="text-xs text-nv-muted"><summary className="cursor-pointer text-nv-reference">Model notes</summary>
          <div className="mt-2 flex flex-col gap-1.5">{block.outputs.notes.map((n) => <p key={n} className="m-0">{n}</p>)}</div></details>}
      </main>
      <section aria-label="Gust preview" className="flex min-h-0 flex-col gap-3 overflow-y-auto border-l border-nv-line p-4" style={{ width: 'min(36vw, 560px)' }}>
        <div className="flex items-baseline justify-between gap-3"><h3 className="m-0 text-[13px] font-semibold text-nv-ink">Gust response</h3>
          {preview && <span className="text-xs text-nv-muted">{formatValue(preview.wind_speed_m_s, 3)} m/s · {preview.plant}</span>}</div>
        <Preview preview={preview} />
      </section>
    </div>
  </section>;
}
