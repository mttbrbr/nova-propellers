import { useCallback, useEffect, useMemo, useState } from 'react';
import { request } from '../backend.js';
import { formatValue } from '../lib/blade.js';
import LineChart from '../ui/LineChart.jsx';
import { Button, Metric, Notice, Segmented, SelectField } from '../ui/controls.jsx';
import { Group, Notes, NumberInput, PointTable, SectionHeader, SectionLayout, SheetLayout } from './sectionKit.jsx';
import DroneViewport from '../ui/DroneViewport.jsx';
import RunCard from '../shell/RunCard.jsx';
import { NoiseCharts, SourceTable } from './acousticsKit.jsx';

// Drone project sections (Vehicle, Propulsion, Control): the drone record of the open version, its performance
// and its closed-loop flight. The propeller is the one of the Propeller (Design) section, or a parametric one.

const CONFIGURATIONS = [['quad_x', 'Quad X'], ['quad_plus', 'Quad +'], ['hexa_x', 'Hexa X'], ['hexa_x_ppnnpn', 'Hexa X (PPNNPN)'], ['hexa_plus', 'Hexa +'], ['octo_x', 'Octo X'],
  ['octo_plus', 'Octo +'], ['y6', 'Y6 (coaxial)'], ['x8', 'X8 (coaxial)'], ['coaxial', 'Coaxial pair'], ['single', 'Single rotor']];
const LAYOUT = { single: [[0], [1], false], coaxial: [[0], [1], true], quad_x: [[45, 135, 225, 315], [1, -1, 1, -1], false],
  quad_plus: [[0, 90, 180, 270], [1, -1, 1, -1], false], hexa_x: [[30, 90, 150, 210, 270, 330], [1, -1, 1, -1, 1, -1], false],
  hexa_x_ppnnpn: [[30, 90, 150, 210, 270, 330], [1, 1, -1, -1, 1, -1], false],
  hexa_plus: [[0, 60, 120, 180, 240, 300], [1, -1, 1, -1, 1, -1], false], octo_x: [[22.5, 67.5, 112.5, 157.5, 202.5, 247.5, 292.5, 337.5], [1, -1, 1, -1, 1, -1, 1, -1], false],
  octo_plus: [[0, 45, 90, 135, 180, 225, 270, 315], [1, -1, 1, -1, 1, -1, 1, -1], false], y6: [[60, 180, 300], [1, 1, 1], true],
  x8: [[45, 135, 225, 315], [1, -1, 1, -1], true] };
const ARM_TUBE = { outer_diameter_m: 0.016, wall_m: 0.001, E_pa: 70e9, density_kg_m3: 1600 };
const DISCHARGE = { full_v: 4.2, exp_v: 4.0, exp_fraction: 0.05, nom_v: 3.6, nom_fraction: 0.85, rate_c: 0.2, cutoff_v: 3.3 };
const ORANGE = '#FF8533';
const CYAN = '#4CC9F0';
const VIOLET = '#B49CFB';

function layoutRotors(configuration, arm) {
  const [angles, spins, coaxial] = LAYOUT[configuration] || LAYOUT.quad_x;
  const radius = ['single', 'coaxial'].includes(configuration) ? 0 : arm;
  return angles.flatMap((a, i) => {
    const position_m = [radius * Math.cos(a * Math.PI / 180), radius * Math.sin(a * Math.PI / 180), 0];
    const upper = { position_m, spin: spins[i], level: coaxial ? 'upper' : 'single' };
    return coaxial ? [upper, { position_m, spin: -spins[i], level: 'lower' }] : [upper];
  });
}

function TopView({ configuration }) {
  const [angles, spins, coaxial] = LAYOUT[configuration] || LAYOUT.quad_x;
  const centre = ['single', 'coaxial'].includes(configuration);
  const arm = centre ? 0 : 100;
  const radius = centre ? 70 : Math.min(46, 100 * Math.sin(Math.PI / angles.length) * 0.92);
  // body axes: x forward (up on screen), y right (right on screen)
  const rotors = angles.map((a, i) => ({ x: 150 + arm * Math.sin(a * Math.PI / 180), y: 150 - arm * Math.cos(a * Math.PI / 180), spin: spins[i] }));
  return <svg role="img" aria-label={`Top view, nose up: ${rotors.length * (coaxial ? 2 : 1)} rotors; orange counter-clockwise, cyan clockwise`} viewBox="0 0 300 300" className="h-auto w-full max-w-[320px]">
    {rotors.map((r, i) => <line key={`arm${i}`} x1="150" y1="150" x2={r.x} y2={r.y} stroke="#5B616B" strokeWidth="7" strokeLinecap="round" />)}
    <rect x="128" y="128" width="44" height="44" rx="8" fill="#22262D" stroke="#8B919A" />
    <path d="M150 112 L158 124 L142 124 Z" fill={ORANGE} />
    {rotors.map((r, i) => <g key={`r${i}`}>
      <circle cx={r.x} cy={r.y} r={radius} fill="none" stroke={r.spin > 0 ? ORANGE : CYAN} strokeWidth="2" />
      {coaxial && <circle cx={r.x} cy={r.y} r={radius - 6} fill="none" stroke={r.spin > 0 ? CYAN : ORANGE} strokeWidth="1.5" strokeDasharray="4 3" />}
      <text x={r.x} y={r.y + 4} textAnchor="middle" className="fill-nv-muted font-mono text-[11px]">{i + 1}</text>
    </g>)}
  </svg>;
}

function performanceCharts(result) {
  const rows = result.flight;
  const points = (key, scale = 1) => rows.map((r) => ({ x: r.speed_m_s, y: r[key] * scale }));
  const top = Math.max(...rows.map((r) => r.speed_m_s), 1);
  const ticks = [0, top / 2, top];
  return <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
    <LineChart title="Electrical power" unit="W" xLabel="speed m/s" xDomain={[0, top]} xTicks={ticks} legend
      series={[{ id: 'p', label: 'total', color: ORANGE, points: points('electrical_power_w') },
        { id: 'i', label: 'rotor–rotor interference', color: CYAN, dashed: true, points: points('interference_power_w') }]} />
    <LineChart title="Endurance" unit="min" xLabel="speed m/s" xDomain={[0, top]} xTicks={ticks} series={[{ id: 'e', color: CYAN, points: points('endurance_min') }]} />
    <LineChart title="Range" unit="km" xLabel="speed m/s" xDomain={[0, top]} xTicks={ticks} series={[{ id: 'r', color: VIOLET, points: points('range_km') }]} />
    <LineChart title="Throttle and tilt" unit="% / °" xLabel="speed m/s" xDomain={[0, top]} xTicks={ticks} legend
      series={[{ id: 't', label: 'throttle %', color: ORANGE, points: points('throttle', 100) }, { id: 'a', label: 'tilt °', color: CYAN, dashed: true, points: points('tilt_deg') }]} />
    {result.battery_curve?.length > 1 && <LineChart title="Battery voltage in hover" unit="V" xLabel="charge used %"
      xDomain={[0, result.battery_curve[result.battery_curve.length - 1].charge_used_pct]} xTicks={[0, 50, 100].filter((x) => x <= result.battery_curve[result.battery_curve.length - 1].charge_used_pct)} legend
      series={[{ id: 'vt', label: 'terminal', color: ORANGE, points: result.battery_curve.map((r) => ({ x: r.charge_used_pct, y: r.terminal_voltage_v })) },
        { id: 'v0', label: 'no load', color: CYAN, dashed: true, points: result.battery_curve.map((r) => ({ x: r.charge_used_pct, y: r.no_load_voltage_v })) }]} />}
  </div>;
}

function flightCharts(result) {
  const s = result.series;
  const t = s.time_s;
  const end = t[t.length - 1];
  const ticks = [0, end / 2, end];
  const line = (key, color, label, dashed) => ({ id: key, color, label, dashed, points: t.map((x, i) => ({ x, y: s[key][i] })) });
  const other = result.comparison;
  const ghost = (key, color, label) => (other ? [{ id: `${key}-other`, color, label, dashed: true, points: other.series.time_s.map((x, i) => ({ x, y: other.series[key][i] })) }] : []);
  const otherName = other ? (other.architecture === 'lqr' ? 'LQR' : 'PID') : '';
  const track = result.scenario?.kind === 'waypoints' && s.east_ref;
  const span = track ? Math.max(1, ...s.east.map(Math.abs), ...s.east_ref.map(Math.abs)) : 1;
  const trackDomain = [-Math.ceil(span * 1.1), Math.ceil(span * 1.1)];
  const motors = Array.from({ length: result.rotors }, (_, i) => line(`motor_${i + 1}`, [ORANGE, CYAN, VIOLET, '#7BD88F', '#F2C14E', '#E86A92', '#9AA3AE', '#5FB0B7'][i % 8], `motor ${i + 1}`));
  return <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
    <LineChart title="Position" unit="m" xLabel="time s" xDomain={[0, end]} xTicks={ticks} legend
      series={[line('north', ORANGE, 'north'), line('north_ref', '#9AA3AE', 'north ref', true), line('east', CYAN, 'east'),
        ...(s.east_ref && s.east_ref.some((x) => x) ? [line('east_ref', '#5FB0B7', 'east ref', true)] : []),
        ...ghost('north', ORANGE, `north ${otherName}`), ...ghost('east', CYAN, `east ${otherName}`)]} />
    <LineChart title="Attitude" unit="°" xLabel="time s" xDomain={[0, end]} xTicks={ticks} legend
      series={[line('roll', ORANGE, 'roll'), line('pitch', CYAN, 'pitch'), line('yaw', VIOLET, 'yaw'), line('yaw_ref', '#9AA3AE', 'yaw ref', true),
        ...ghost('pitch', CYAN, `pitch ${otherName}`), ...ghost('yaw', VIOLET, `yaw ${otherName}`)]} />
    <LineChart title="Altitude" unit="m" xLabel="time s" xDomain={[0, end]} xTicks={ticks} legend
      series={[line('altitude', ORANGE, 'altitude'), line('altitude_ref', ORANGE, 'reference', true)]} />
    <LineChart title="Motor throttles" unit="0–1" xLabel="time s" xDomain={[0, end]} xTicks={ticks} legend series={motors} />
    {track && <LineChart title="Ground track (north against east)" unit="m north" xLabel="east m" xDomain={trackDomain} xTicks={[trackDomain[0], 0, trackDomain[1]]} legend
      series={[{ id: 'track', color: ORANGE, label: 'flown', points: s.east.map((x, i) => ({ x, y: s.north[i] })) },
        { id: 'track-ref', color: '#9AA3AE', label: 'reference', dashed: true, points: s.east_ref.map((x, i) => ({ x, y: s.north_ref[i] })) },
        ...(other ? [{ id: 'track-other', color: CYAN, label: otherName, dashed: true, points: other.series.east.map((x, i) => ({ x, y: other.series.north[i] })) }] : [])]} />}
  </div>;
}

function Comparison({ flight }) {
  const name = (a) => (a === 'lqr' ? 'LQR' : 'PID cascade');
  const rows = [['Step settling (±10 %)', 'north_settling_s', 's'], ['Overshoot', 'north_overshoot_pct', '%'],
    ['Tracking error (RMS)', 'tracking_error_rms_m', 'm'], ['Tracking error (max)', 'tracking_error_max_m', 'm'], ['Gust drift', 'gust_drift_m', 'm'],
    ['Largest tilt', 'max_tilt_deg', '°'], ['Altitude error', 'altitude_error_max_m', 'm'], ['Mixer saturated', 'saturation_pct', '%']]
    .filter(([, key]) => flight.metrics[key] != null || flight.comparison.metrics[key] != null);
  const value = (x) => (x == null ? '—' : formatValue(x, 3));
  return <table className="w-full border-collapse text-[12.5px]">
    <caption className="pb-2 text-left text-[13px] font-medium text-nv-ink-strong">Same scenario, both architectures (dashed: {name(flight.comparison.architecture)})</caption>
    <thead><tr className="text-nv-muted"><th className="py-1 text-left font-normal" scope="col">Quantity</th>
      <th className="py-1 text-right font-normal" scope="col">{name(flight.architecture)}</th><th className="py-1 text-right font-normal" scope="col">{name(flight.comparison.architecture)}</th></tr></thead>
    <tbody>{rows.map(([label, key, unit]) => <tr key={key} className="border-t border-nv-line">
      <th scope="row" className="py-1.5 text-left font-normal text-nv-reference">{label}</th>
      <td className="py-1.5 text-right font-mono">{value(flight.metrics[key])} {unit}</td>
      <td className="py-1.5 text-right font-mono">{value(flight.comparison.metrics[key])} {unit}</td></tr>)}</tbody>
  </table>;
}


// vortex-ring state boundary of W. Johnson (NASA TP-2005-213477, Tables 3–4), descent rates over v_h at an edgewise
// speed V_x/v_h; the same functions as the backend (nova.physics.drone.vortex_ring_band)
function vortexRingBand(x) {
  if (x >= 0.95) return null;
  const q = 1 - (x / 0.95) ** 2;
  return [0.975 + 0.525 * q ** 1.5, 0.975 - 0.525 * q ** 0.2];  // descent rates (positive down): upper, lower bound
}

function aerodynamicsCharts(result) {
  const s = result.summary;
  const vh = s.hover_induced_velocity_m_s;
  const xs = Array.from({ length: 20 }, (_, i) => 0.95 * i / 19);
  const band = xs.map((x) => [x * vh, vortexRingBand(x)]).filter(([, b]) => b);
  const rows = result.flight;
  const top = Math.max(...rows.map((r) => r.speed_m_s), 1);
  const ground = s.ground_effect || [];
  return <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
    <LineChart title="Vortex-ring state: descent rate against forward speed" unit="m/s down" xLabel="forward speed m/s" xDomain={[0, Math.ceil(vh)]}
      xTicks={[0, Math.ceil(vh) / 2, Math.ceil(vh)]} legend
      series={[{ id: 'hi', label: 'deepest', color: ORANGE, points: band.map(([x, b]) => ({ x, y: b[0] * vh })) },
        { id: 'lo', label: 'onset', color: ORANGE, dashed: true, points: band.map(([x, b]) => ({ x, y: b[1] * vh })) }]} />
    <LineChart title="Power against speed: total and rotor–rotor interference" unit="W" xLabel="speed m/s" xDomain={[0, top]} xTicks={[0, top / 2, top]} legend
      series={[{ id: 'p', label: 'total', color: ORANGE, points: rows.map((r) => ({ x: r.speed_m_s, y: r.electrical_power_w })) },
        { id: 'i', label: 'interference', color: CYAN, dashed: true, points: rows.map((r) => ({ x: r.speed_m_s, y: r.interference_power_w })) }]} />
    {ground.length > 1 && <LineChart title="Ground effect: thrust gain at constant power" unit="%" xLabel="height / radius" xDomain={[0.5, 3]} xTicks={[0.5, 1, 2, 3]}
      series={[{ id: 'g', color: VIOLET, points: ground.map((r) => ({ x: r.height_over_radius, y: r.thrust_gain_pct })) }]} />}
  </div>;
}

function cruiseCharts(result) {
  const rows = result.vtol.cruise;
  const lo = Math.min(...rows.map((r) => r.speed_m_s)), hi = Math.max(...rows.map((r) => r.speed_m_s));
  const ticks = [lo, (lo + hi) / 2, hi].map((x) => Number(x.toFixed(1)));
  return <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
    <LineChart title="Cruise power on the wing" unit="W" xLabel="airspeed m/s" xDomain={[lo, hi]} xTicks={ticks}
      series={[{ id: 'p', color: ORANGE, points: rows.map((r) => ({ x: r.speed_m_s, y: r.electrical_power_w })) }]} />
    <LineChart title="Range on the wing" unit="km" xLabel="airspeed m/s" xDomain={[lo, hi]} xTicks={ticks}
      series={[{ id: 'r', color: CYAN, points: rows.map((r) => ({ x: r.speed_m_s, y: r.range_km })) }]} />
    <LineChart title="Lift-to-drag ratio" unit="" xLabel="airspeed m/s" xDomain={[lo, hi]} xTicks={ticks}
      series={[{ id: 'l', color: VIOLET, points: rows.map((r) => ({ x: r.speed_m_s, y: r.lift_to_drag })) }]} />
  </div>;
}

// Campbell diagram of the frame: the modes as horizontal lines against rotor speed, the once-per-revolution and the
// blade-passing lines, and the operating range between hover and full throttle
function campbell(summary) {
  const hover = summary.hover_rpm, max = summary.rotor_frequency_max_hz * 60;
  const blades = Math.round(summary.blade_passing_frequency_hz / (hover / 60));
  const top = Math.ceil(max * 1.15 / 1000) * 1000;
  const modes = summary.frame_modes || [];
  const fmax = Math.max(blades * top / 60, ...modes.map((m) => m.frequency_hz)) * 1.05;
  return <LineChart title="Campbell diagram: frame modes against rotor speed" unit="Hz" xLabel="rotor speed rpm" xDomain={[0, top]} xTicks={[0, top / 2, top]}
    yDomain={[0, fmax]} height={320} legend
    series={[{ id: '1p', label: '1P', color: CYAN, points: [{ x: 0, y: 0 }, { x: top, y: top / 60 }] },
      { id: 'bp', label: `${blades}P blade passing`, color: VIOLET, points: [{ x: 0, y: 0 }, { x: top, y: blades * top / 60 }] },
      { id: 'h', label: 'hover', color: '#8a93a0', dashed: true, points: [{ x: hover, y: 0 }, { x: hover, y: fmax }] },
      { id: 'm', label: 'full throttle', color: '#8a93a0', dashed: true, points: [{ x: max, y: 0 }, { x: max, y: fmax }] },
      ...modes.map((m, i) => ({ id: `f${i}`, label: i ? undefined : 'frame modes', color: m.in_band ? ORANGE : '#c9ced6', points: [{ x: 0, y: m.frequency_hz }, { x: top, y: m.frequency_hz }] }))]} />;
}

const downwashColor = (value, peak) => {
  if (!peak) return null;
  const t = Math.max(-1, Math.min(1, value / peak));
  return t >= 0 ? `hsl(24, 100%, ${70 - 35 * t}%)` : `hsl(195, 85%, ${70 + 25 * t}%)`;
};

export default function DroneWorkspace({ context, view: section = 'system', canonical, airfoil, initialVehicle, onOpenPropeller, onOpenWorkflow }) {
  const view = { system: 'vehicle', power: 'propulsion', dynamics: 'control' }[section] || section;
  const simulation = context?.simulation;
  const [record, setRecord] = useState(null);
  const [config, setConfig] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [performance, setPerformance] = useState(null);
  const [gazebo, setGazebo] = useState(null);
  const [flight, setFlight] = useState(null);
  const [compare, setCompare] = useState(false);
  const [acoustics, setAcoustics] = useState(null);
  const [sheetOpen, setSheetOpen] = useState(null);
  const [lens, setLens] = useState('performance');

  const load = useCallback(async () => {
    if (!simulation?.id) return;
    setError('');
    try {
      const stored = await request(`/v2/simulations/${simulation.id}/drone`);
      setRecord(stored);
      // a new drone project starts from the vehicle type chosen when it was created
      setConfig(stored.revision == null && initialVehicle
        ? { ...stored.config, vehicle: { ...stored.config.vehicle, configuration: initialVehicle } } : stored.config);
    } catch (e) { setError(e.message); }
  }, [simulation?.id, initialVehicle]);
  useEffect(() => { setPerformance(null); setFlight(null); load(); }, [load]);

  const dirty = useMemo(() => record && config && JSON.stringify(record.config) !== JSON.stringify(config), [record, config]);
  if (!simulation) return <div className="mx-auto mt-16 max-w-xl p-6"><Notice tone="info">The drone data belongs to a project version: save the project
    (Ctrl+S) to create its first version, or open one from the Library.</Notice></div>;
  if (!config) return <div className="grid flex-1 place-items-center p-8 text-[13px] text-nv-muted">{error || 'Loading the drone…'}</div>;

  const set = (group, key, value) => setConfig((c) => ({ ...c, [group]: { ...c[group], [key]: value } }));
  const setGoal = (key, value) => setConfig((c) => ({ ...c, control: { ...c.control, goals: { ...c.control.goals, [key]: value } } }));
  const setLqr = (key, value) => setConfig((c) => ({ ...c, control: { ...c.control, lqr_goals: { ...(c.control.lqr_goals || {}), [key]: value } } }));
  const designGeometry = canonical?.stations?.length ? canonical : null;
  const body = { config, canonical: designGeometry, airfoil };
  const save = async () => {
    const saved = await request(`/v2/simulations/${simulation.id}/drone`, { config, expected_revision: record.revision ?? null }, 'PUT');
    setRecord(saved); return saved;
  };
  const act = async (kind) => {
    setBusy(true); setError('');
    try {
      if (dirty || record.revision == null) await save();
      if (kind === 'acoustics') setAcoustics(await request(`/v2/simulations/${simulation.id}/drone/acoustics`, body));
      else if (kind === 'flight') setFlight(await request(`/v2/simulations/${simulation.id}/drone/flight`, { ...body, compare }));
      else setPerformance(await request(`/v2/simulations/${simulation.id}/drone/performance`, body));
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };

  const exportGazebo = async () => {
    setBusy(true); setError('');
    try {
      const out = await request(`/v2/simulations/${simulation.id}/drone/gazebo`, body);
      const url = URL.createObjectURL(new Blob([out.sdf], { type: 'application/xml' }));
      const link = Object.assign(document.createElement('a'), { href: url, download: out.filename });
      link.click();
      URL.revokeObjectURL(url);
      setGazebo(out);
    } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const optimise = async () => {
    setBusy(true); setError('');
    try { onOpenWorkflow?.(await request(`/v2/simulations/${simulation.id}/drone/workflow`, body)); } catch (e) { setError(e.message); } finally { setBusy(false); }
  };
  const v = config.vehicle, m = config.motor, b = config.battery, c = config.control, sc = config.scenario, p = config.propeller;
  const waypoints = sc.kind === 'waypoints';
  const summary = performance?.summary;
  const masses = performance?.vehicle?.mass_breakdown_kg;
  const parametric = p.source === 'parametric';
  const runKind = view === 'control' ? 'flight' : view === 'acoustics' ? 'acoustics' : 'performance';
  const ac = config.acoustics || { distance_m: 10, speed_m_s: 0, tripped: false, trailing_edge_thickness_pct: 0 };
  const setAc = (key, value) => setConfig((cfg) => ({ ...cfg, acoustics: { ...ac, [key]: value } }));

  const acousticsSheet = <>
    <Group title="Flight condition" summary={ac.speed_m_s ? `forward flight at ${formatValue(ac.speed_m_s, 3)} m/s` : 'hover'} defaultOpen>
      <NumberInput label="Airspeed" unit="m/s" value={ac.speed_m_s} onChange={(x) => setAc('speed_m_s', x ?? 0)} />
      <p className="m-0 text-xs text-nv-muted">0 for hover; in forward flight the vehicle is trimmed (tilt, rotor speed) as in the performance.</p>
    </Group>
    <Group title="Observer" summary={`${formatValue(ac.distance_m, 3)} m from the vehicle`} defaultOpen>
      <NumberInput label="Distance" unit="m" value={ac.distance_m} onChange={(x) => setAc('distance_m', x)} />
      <p className="m-0 text-xs text-nv-muted">Observers on a circle in the vertical plane through the flight direction: 0° above, 180° below.</p>
    </Group>
    <Group title="Blade surface" summary={`${ac.tripped ? 'tripped' : 'natural'} · trailing edge ${formatValue(ac.trailing_edge_thickness_pct, 2)} % c`}>
      <NumberInput label="Trailing edge thickness" unit="% c" value={ac.trailing_edge_thickness_pct} onChange={(x) => setAc('trailing_edge_thickness_pct', x ?? 0)} />
      <SelectField label="Boundary layer" value={ac.tripped ? 'tripped' : 'natural'} onChange={(x) => setAc('tripped', x === 'tripped')}
        options={[['natural', 'Natural transition'], ['tripped', 'Tripped (rough)']]} />
    </Group>
  </>;

  const w = config.wing || { enabled: false };
  const setWing = (key, value) => setConfig((cfg) => ({ ...cfg, wing: { ...w, [key]: value } }));
  const vtolOut = performance?.vtol;
  const vehicleSections = [
    { id: 'configuration', label: 'Configuration', tone: parametric || designGeometry ? 'ok' : 'warn',
      summary: `${CONFIGURATIONS.find(([id]) => id === v.configuration)?.[1]} · arm ${formatValue(v.arm_length_m * 1000, 3)} mm · ${parametric ? 'parametric propeller' : designGeometry ? `propeller Ø ${formatValue(designGeometry.diameter_m * 1000, 3)} mm` : 'no propeller geometry yet'}`,
      content: <>
      <SelectField label="Configuration" value={v.configuration} onChange={(x) => set('vehicle', 'configuration', x)} options={CONFIGURATIONS} />
      <NumberInput label="Arm (motor to centre)" unit="mm" scale={1e-3} value={v.arm_length_m} onChange={(x) => set('vehicle', 'arm_length_m', x)} />
      <Segmented label="Propeller source" value={p.source} onChange={(x) => set('propeller', 'source', x)}
        options={[['design', 'Propeller section'], ['parametric', 'Parametric']]} />
      {!parametric && !designGeometry && <p className="m-0 text-xs text-nv-muted">Design the propeller in the Propeller section and preview its geometry; it is used here as is.
        {onOpenPropeller && <> <button type="button" className="text-nv-accent hover:underline" onClick={onOpenPropeller}>Open Propeller</button></>}</p>}
      {parametric && <>
        <NumberInput label="Diameter" unit="mm" scale={1e-3} value={p.geometry.diameter_m} onChange={(x) => set('propeller', 'geometry', { ...p.geometry, diameter_m: x })} />
        <NumberInput label="Blades" unit="" value={p.geometry.blades} onChange={(x) => set('propeller', 'geometry', { ...p.geometry, blades: x })} />
        <NumberInput label="Pitch / diameter" unit="" value={p.geometry.pitch_ratio} onChange={(x) => set('propeller', 'geometry', { ...p.geometry, pitch_ratio: x })} />
      </>}
      </> },
    { id: 'masses', label: 'Masses', summary: summary ? `${formatValue(summary.mass_kg, 3)} kg all-up · payload ${formatValue(v.payload_kg * 1000, 3)} g` : `frame ${formatValue(v.frame_mass_kg * 1000, 3)} g · payload ${formatValue(v.payload_kg * 1000, 3)} g`,
      content: <>
      <NumberInput label="Frame" unit="g" scale={1e-3} value={v.frame_mass_kg} onChange={(x) => set('vehicle', 'frame_mass_kg', x)} />
      <NumberInput label="Payload" unit="g" scale={1e-3} value={v.payload_kg} onChange={(x) => set('vehicle', 'payload_kg', x)} />
      <NumberInput label="Propeller (each)" unit="g" scale={1e-3} value={v.propeller_mass_kg} onChange={(x) => set('vehicle', 'propeller_mass_kg', x)} />
      <p className="m-0 text-xs text-nv-muted">Motors and battery come from the Propulsion section.</p>
      </> },
    { id: 'body', label: 'Body and avionics', summary: `C_D·A ${formatValue(v.drag_area_m2, 3)} m² · ${formatValue(v.avionics_power_w, 3)} W`, content: <>
      <NumberInput label="Drag area C_D·A" unit="m²" value={v.drag_area_m2} onChange={(x) => set('vehicle', 'drag_area_m2', x)} />
      <NumberInput label="Avionics power" unit="W" value={v.avionics_power_w} onChange={(x) => set('vehicle', 'avionics_power_w', x)} />
      <NumberInput label="ESC efficiency" unit="%" scale={0.01} value={v.esc_efficiency} onChange={(x) => set('vehicle', 'esc_efficiency', x)} />
      </> },
    { id: 'wing', label: 'Wing (VTOL)', tone: w.enabled ? 'ok' : 'muted',
      summary: w.enabled ? `quadplane · span ${formatValue(w.span_m, 3)} m · ${formatValue(w.area_m2, 3)} m²` : 'off · lift + cruise quadplane',
      content: <>
        <Segmented label="Wing" value={w.enabled ? 'on' : 'off'} onChange={(x) => setWing('enabled', x === 'on')} options={[['off', 'Multirotor only'], ['on', 'Quadplane']]} />
        {w.enabled && <>
          <NumberInput label="Span" unit="m" value={w.span_m} onChange={(x) => setWing('span_m', x)} />
          <NumberInput label="Area" unit="m²" value={w.area_m2} onChange={(x) => setWing('area_m2', x)} />
          <NumberInput label="Zero-lift drag C_D0" unit="" value={w.cd0} onChange={(x) => setWing('cd0', x)} />
          <NumberInput label="Oswald factor" unit="" value={w.oswald} onChange={(x) => setWing('oswald', x)} />
          <NumberInput label="C_L,max" unit="" value={w.cl_max} onChange={(x) => setWing('cl_max', x)} />
          <NumberInput label="Stopped rotors C_D·A" unit="m²" value={w.stopped_rotor_drag_area_m2} onChange={(x) => setWing('stopped_rotor_drag_area_m2', x)} />
          <NumberInput label="Wing mass" unit="g" scale={1e-3} value={w.wing_mass_kg} onChange={(x) => setWing('wing_mass_kg', x)} />
          <NumberInput label="Pusher mass" unit="g" scale={1e-3} value={w.pusher_mass_kg} onChange={(x) => setWing('pusher_mass_kg', x)} />
          <NumberInput label="Pusher η propeller" unit="%" scale={0.01} value={w.propeller_efficiency} onChange={(x) => setWing('propeller_efficiency', x)} />
          <NumberInput label="Pusher η motor" unit="%" scale={0.01} value={w.motor_efficiency} onChange={(x) => setWing('motor_efficiency', x)} />
          <NumberInput label="Hover in the mission" unit="s" value={w.hover_s} onChange={(x) => setWing('hover_s', x)} />
          <NumberInput label="Each transition" unit="s" value={w.transition_s} onChange={(x) => setWing('transition_s', x)} />
          <NumberInput label="Reserve" unit="%" value={w.reserve_pct} onChange={(x) => setWing('reserve_pct', x)} />
          <p className="m-0 text-xs text-nv-muted">The multirotor lifts it; in cruise the wing carries it, pushed by a separate propeller, with the lift rotors stopped.</p>
        </>}
      </> },
    { id: 'analysis', label: 'Analysis', summary: `speeds 0–${formatValue(Math.max(...(config.speeds_m_s || [0])), 3)} m/s`, content: <>
      <NumberInput label="Highest speed" unit="m/s" value={Math.max(...(config.speeds_m_s || [16]))}
        onChange={(x) => setConfig((cfg) => ({ ...cfg, speeds_m_s: x ? Array.from({ length: 9 }, (_, i) => Number((x * i / 8).toFixed(2))) : cfg.speeds_m_s }))} />
      <p className="m-0 text-xs text-nv-muted">Hover and trimmed forward flight on nine speeds; the frame, the descent limits, the ground effect and the rotor–rotor interference come with them.</p>
    </> },
    { id: 'results', label: 'Results', tone: summary ? 'ok' : 'muted', summary: summary ? `hover ${formatValue(summary.hover_endurance_min, 3)} min · range ${formatValue(summary.best_range_km, 3)} km` : 'not computed yet' },
  ];
  const structureSections = [
    { id: 'arms', label: 'Arms', tone: summary?.frame_modes_in_band ? 'warn' : 'ok',
      summary: v.arm_tube ? `tube Ø ${formatValue(v.arm_tube.outer_diameter_m * 1000, 3)} × ${formatValue(v.arm_tube.wall_m * 1000, 2)} mm` : 'not checked', content: <>
      <Segmented label="Arm vibration" value={v.arm_tube ? 'tube' : 'none'} onChange={(x) => set('vehicle', 'arm_tube', x === 'tube' ? { ...ARM_TUBE } : null)}
        options={[['none', 'Not checked'], ['tube', 'Round tube']]} />
      {v.arm_tube && <>
        <NumberInput label="Outer diameter" unit="mm" scale={1e-3} value={v.arm_tube.outer_diameter_m} onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, outer_diameter_m: x })} />
        <NumberInput label="Wall" unit="mm" scale={1e-3} value={v.arm_tube.wall_m} onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, wall_m: x })} />
        <NumberInput label="Young's modulus" unit="GPa" scale={1e9} value={v.arm_tube.E_pa} onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, E_pa: x })} />
        <NumberInput label="Density" unit="kg/m³" value={v.arm_tube.density_kg_m3} onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, density_kg_m3: x })} />
        <NumberInput label="Strength" unit="MPa" scale={1e6} value={v.arm_tube.strength_pa ?? null} onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, strength_pa: x })} />
        <NumberInput label="Root radius" unit="mm" scale={1e-3} value={v.arm_tube.root_radius_m ?? null} placeholder="¼ arm"
          onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, root_radius_m: x })} />
        <NumberInput label="Motor above arm" unit="mm" scale={1e-3} value={v.arm_tube.motor_height_m ?? 0.02}
          onChange={(x) => set('vehicle', 'arm_tube', { ...v.arm_tube, motor_height_m: x })} />
        <p className="m-0 text-xs text-nv-muted">Each arm as a cantilever with the motor and propeller at its end; its first bending frequency should stay out
          of the rotor speeds between hover and full throttle and away from the blade passing. The defaults are an illustrative carbon tube.</p>
      </>}
      </> },
    { id: 'body', label: 'Central body', summary: 'rigid · the mass left by arms, motors and propellers', content:
      <p className="m-0 text-xs text-nv-muted">The body is rigid, with the inertia of a solid sphere of radius 0.3 × arm; the motor and propeller are a rigid mass above each arm tip.</p> },
    { id: 'results', label: 'Results', tone: summary?.frame_modes ? (summary.frame_modes_in_band ? 'warn' : 'ok') : 'muted',
      summary: summary?.frame_modes ? `first mode ${formatValue(summary.frame_first_mode_hz, 3)} Hz · ${summary.frame_modes_in_band} in band` : 'not computed yet' },
  ];

  const propulsionSheet = <>
    <Group title="Motor" summary={`${formatValue(m.kv_rpm_per_v, 4)} Kv · ${formatValue(m.max_current_a, 3)} A`} defaultOpen>
      <NumberInput label="Kv" unit="rpm/V" value={m.kv_rpm_per_v} onChange={(x) => set('motor', 'kv_rpm_per_v', x)} />
      <NumberInput label="Winding resistance" unit="mΩ" scale={1e-3} value={m.resistance_ohm} onChange={(x) => set('motor', 'resistance_ohm', x)} />
      <NumberInput label="No-load current" unit="A" value={m.no_load_current_a} onChange={(x) => set('motor', 'no_load_current_a', x)} />
      <NumberInput label="Maximum current" unit="A" value={m.max_current_a} onChange={(x) => set('motor', 'max_current_a', x)} />
      <NumberInput label="Mass (each)" unit="g" scale={1e-3} value={m.mass_kg} onChange={(x) => set('motor', 'mass_kg', x)} />
    </Group>
    <Group title="Battery" summary={`${b.cells}S · ${formatValue(b.capacity_mah, 4)} mAh`} defaultOpen>
      <NumberInput label="Cells in series" unit="S" value={b.cells} onChange={(x) => set('battery', 'cells', x)} />
      <NumberInput label="Capacity" unit="mAh" value={b.capacity_mah} onChange={(x) => set('battery', 'capacity_mah', x)} />
      <NumberInput label="Cell resistance" unit="mΩ" scale={1e-3} value={b.cell_resistance_ohm} onChange={(x) => set('battery', 'cell_resistance_ohm', x)} />
      <NumberInput label="Cell voltage" unit="V" value={b.cell_voltage_v} onChange={(x) => set('battery', 'cell_voltage_v', x)} />
      <NumberInput label="Usable capacity" unit="%" scale={0.01} value={b.usable_fraction} onChange={(x) => set('battery', 'usable_fraction', x)} />
      <NumberInput label="Mass" unit="g" scale={1e-3} value={b.mass_kg} onChange={(x) => set('battery', 'mass_kg', x)} />
    </Group>
    <Group title="Discharge curve" summary={b.discharge ? `${formatValue(b.discharge.full_v, 3)} → ${formatValue(b.discharge.nom_v, 3)} V per cell` : 'constant voltage'}>
      <Segmented label="Cell voltage" value={b.discharge ? 'curve' : 'constant'} onChange={(x) => set('battery', 'discharge', x === 'curve' ? { ...DISCHARGE } : null)}
        options={[['constant', 'Constant'], ['curve', 'Discharge curve']]} />
      {b.discharge && <>
        <NumberInput label="Full" unit="V" value={b.discharge.full_v} onChange={(x) => set('battery', 'discharge', { ...b.discharge, full_v: x })} />
        <NumberInput label="End of exponential" unit="V" value={b.discharge.exp_v} onChange={(x) => set('battery', 'discharge', { ...b.discharge, exp_v: x })} />
        <NumberInput label="… after" unit="% Q" scale={0.01} value={b.discharge.exp_fraction} onChange={(x) => set('battery', 'discharge', { ...b.discharge, exp_fraction: x })} />
        <NumberInput label="End of nominal" unit="V" value={b.discharge.nom_v} onChange={(x) => set('battery', 'discharge', { ...b.discharge, nom_v: x })} />
        <NumberInput label="… after" unit="% Q" scale={0.01} value={b.discharge.nom_fraction} onChange={(x) => set('battery', 'discharge', { ...b.discharge, nom_fraction: x })} />
        <NumberInput label="Curve current" unit="C" value={b.discharge.rate_c} onChange={(x) => set('battery', 'discharge', { ...b.discharge, rate_c: x })} />
        <NumberInput label="Cut-off" unit="V" value={b.discharge.cutoff_v} onChange={(x) => set('battery', 'discharge', { ...b.discharge, cutoff_v: x })} />
        <p className="m-0 text-xs text-nv-muted">Three points of the cell's datasheet discharge curve (Tremblay et al. 2007 model). The defaults are an
          illustrative LiPo shape: replace them with your cell's datasheet.</p>
      </>}
    </Group>
  </>;
  const lqr = (c.architecture || 'cascade') === 'lqr';
  const lg = c.lqr_goals || {};
  const controlSheet = <>
    <Group title="Architecture" summary={lqr ? 'LQR (full state)' : c.mode === 'position' ? 'PID cascade' : 'PID attitude'} defaultOpen>
      <Segmented label="Controller architecture" value={c.architecture || 'cascade'} onChange={(x) => set('control', 'architecture', x)}
        options={[['cascade', 'PID cascade'], ['lqr', 'LQR']]} />
      {!lqr && <Segmented label="Controller mode" value={c.mode} onChange={(x) => set('control', 'mode', x)} options={[['position', 'Position'], ['attitude', 'Attitude']]} />}
      <label className="flex items-center gap-2 text-[12.5px] text-nv-muted"><input type="checkbox" checked={compare} onChange={(e) => setCompare(e.target.checked)} />
        Also fly the {lqr ? 'PID cascade' : 'LQR'} and compare</label>
    </Group>
    {lqr && <Group title="LQR goals" summary={`tuning ${formatValue(lg.tuning, 2)}`} defaultOpen>
      <label className="grid grid-cols-[132px_minmax(0,1fr)_48px] items-center gap-2 text-[12.5px] text-nv-muted">Tuning
        <input aria-label="Tuning" type="range" min="0" max="1" step="0.05" value={lg.tuning ?? 0.5} onChange={(e) => setLqr('tuning', Number(e.target.value))} />
        <span className="font-mono text-xs">{formatValue(lg.tuning ?? 0.5, 2)}</span></label>
      <p className="m-0 -mt-1 text-xs text-nv-muted">0 gentle, larger margins · 1 aggressive, faster</p>
      <NumberInput label="Position error" unit="m" value={lg.position_error_m} onChange={(x) => setLqr('position_error_m', x)} />
      <NumberInput label="Velocity" unit="m/s" value={lg.velocity_m_s} onChange={(x) => setLqr('velocity_m_s', x)} />
      <NumberInput label="Tilt" unit="°" value={lg.tilt_deg} onChange={(x) => setLqr('tilt_deg', x)} />
      <NumberInput label="Yaw error" unit="°" value={lg.yaw_error_deg} onChange={(x) => setLqr('yaw_error_deg', x)} />
      <NumberInput label="Body rate" unit="°/s" value={lg.rate_deg_s} onChange={(x) => setLqr('rate_deg_s', x)} />
      <NumberInput label="Thrust use" unit="%" scale={0.01} value={lg.thrust_fraction} onChange={(x) => setLqr('thrust_fraction', x)} />
      <NumberInput label="Moment use" unit="%" scale={0.01} value={lg.moment_fraction} onChange={(x) => setLqr('moment_fraction', x)} />
      <NumberInput label="Integral time" unit="s" value={lg.integral_time_s} onChange={(x) => setLqr('integral_time_s', x)} />
      <NumberInput label="Error clip" unit="m" value={c.max_position_error_m} onChange={(x) => set('control', 'max_position_error_m', x)} />
      <p className="m-0 text-xs text-nv-muted">Largest acceptable values (Bryson weights): the controller keeps each quantity within about these.</p>
    </Group>}
    {!lqr && <Group title="Goals" summary={`rate ${formatValue(c.goals.rate_bandwidth_hz, 2)} Hz`} defaultOpen>
      <NumberInput label="Rate bandwidth" unit="Hz" value={c.goals.rate_bandwidth_hz} onChange={(x) => setGoal('rate_bandwidth_hz', x)} />
      <NumberInput label="Attitude bandwidth" unit="Hz" value={c.goals.attitude_bandwidth_hz} onChange={(x) => setGoal('attitude_bandwidth_hz', x)} />
      <NumberInput label="Velocity bandwidth" unit="Hz" value={c.goals.velocity_bandwidth_hz} onChange={(x) => setGoal('velocity_bandwidth_hz', x)} />
      <NumberInput label="Position bandwidth" unit="Hz" value={c.goals.position_bandwidth_hz} onChange={(x) => setGoal('position_bandwidth_hz', x)} />
      <NumberInput label="Altitude bandwidth" unit="Hz" value={c.goals.altitude_bandwidth_hz} onChange={(x) => setGoal('altitude_bandwidth_hz', x)} />
      <NumberInput label="Yaw bandwidth" unit="Hz" value={c.goals.yaw_rate_bandwidth_hz} onChange={(x) => setGoal('yaw_rate_bandwidth_hz', x)} />
      <p className="m-0 text-xs text-nv-muted">Each loop at least twice as fast as the one around it; gains follow from these and the inertia.</p>
    </Group>}
    <Group title="Limits and motors" summary={`tilt ${formatValue(c.max_tilt_deg, 2)}° · τ ${formatValue(c.motor_time_constant_s * 1000, 2)} ms`}>
      <NumberInput label="Maximum tilt" unit="°" value={c.max_tilt_deg} onChange={(x) => set('control', 'max_tilt_deg', x)} />
      <NumberInput label="Maximum rate" unit="°/s" value={c.max_rate_deg_s} onChange={(x) => set('control', 'max_rate_deg_s', x)} />
      <NumberInput label="Maximum speed" unit="m/s" value={c.max_speed_m_s} onChange={(x) => set('control', 'max_speed_m_s', x)} />
      <NumberInput label="Motor time constant" unit="ms" scale={1e-3} value={c.motor_time_constant_s} onChange={(x) => set('control', 'motor_time_constant_s', x)} />
    </Group>
    <Group title="Scenario" summary={waypoints ? `${(sc.waypoints || []).length} waypoints · ${formatValue(sc.duration_s, 3)} s`
      : `step ${formatValue(sc.north_step_m, 2)} m · gust ${formatValue(sc.gust_east_m_s, 2)} m/s`}>
      <Segmented label="Scenario" value={sc.kind || 'steps'} onChange={(x) => set('scenario', 'kind', x)}
        options={[['steps', 'Steps and gust'], ['waypoints', 'Waypoints']]} />
      {waypoints ? <>
        <PointTable rowLabel="waypoint" addLabel="Add a waypoint" rows={sc.waypoints || []} onChange={(rows) => set('scenario', 'waypoints', rows)}
          columns={[{ key: 'time_s', label: 't s' }, { key: 'north_m', label: 'N m' }, { key: 'east_m', label: 'E m' },
            { key: 'altitude_m', label: 'Alt m' }, { key: 'yaw_deg', label: 'Yaw °' }]}
          newRow={(last) => ({ ...(last || {}), time_s: (last?.time_s ?? 0) + 4 })} />
        <NumberInput label="Reference filter" unit="Hz" value={sc.reference_filter_hz ?? 0.25} onChange={(x) => set('scenario', 'reference_filter_hz', x)} />
        <Segmented label="Speed feed-forward" value={sc.feedforward === false ? 'off' : 'on'} onChange={(x) => set('scenario', 'feedforward', x === 'on')}
          options={[['on', 'On'], ['off', 'Off']]} />
        <p className="m-0 text-xs text-nv-muted">Straight legs between the waypoints, smoothed by a critically damped reference model; its speed is fed
          forward to the controller. The vehicle starts at the origin at the first altitude.</p>
      </> : <>
        <NumberInput label="Step north" unit="m" value={sc.north_step_m} onChange={(x) => set('scenario', 'north_step_m', x)} />
        <NumberInput label="Altitude" unit="m" value={sc.altitude_m} onChange={(x) => set('scenario', 'altitude_m', x)} />
        <NumberInput label="Heading change" unit="°" value={sc.heading_step_deg} onChange={(x) => set('scenario', 'heading_step_deg', x)} />
      </>}
      <NumberInput label="Side gust" unit="m/s" value={sc.gust_east_m_s} onChange={(x) => set('scenario', 'gust_east_m_s', x)} />
      <NumberInput label="Gust at" unit="s" value={sc.gust_time_s} onChange={(x) => set('scenario', 'gust_time_s', x)} />
      <NumberInput label="Duration" unit="s" value={sc.duration_s} onChange={(x) => set('scenario', 'duration_s', x)} />
    </Group>
    <Group title="Motor failure" summary={sc.failure_motor ? `motor ${sc.failure_motor} at ${formatValue(sc.failure_time_s, 2)} s` : 'none'}>
      <NumberInput label="Failed motor" unit="no." value={sc.failure_motor ?? 0} onChange={(x) => set('scenario', 'failure_motor', Math.max(0, Math.round(x ?? 0)))} />
      <NumberInput label="Failure at" unit="s" value={sc.failure_time_s ?? 6} onChange={(x) => set('scenario', 'failure_time_s', x)} />
      <NumberInput label="Thrust left" unit="%" scale={0.01} value={sc.failure_effectiveness ?? 0} onChange={(x) => set('scenario', 'failure_effectiveness', x)} />
      <p className="m-0 text-xs text-nv-muted">Motor 0: no failure. From that instant the rotor gives only this share of its thrust and torque; the controller is not told.
        Motors are numbered as in the top view. Whether hover can survive is decided by the control authority index (System).</p>
    </Group>
  </>;

  const margins = flight?.margins;
  const metrics = flight?.metrics;
  const av = acoustics?.values;
  const centre = view === 'acoustics'
    ? (acoustics ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Noise, loudest direction" value={formatValue(av.overall_dba, 3)} unit="dBA" sub={`${formatValue(av.loudest_angle_deg, 3)}° from above, ${formatValue(av.distance_m, 3)} m`} />
        <Metric label="Straight below" value={av.below_dba == null ? '—' : formatValue(av.below_dba, 3)} unit="dBA" sub={`${av.rotors} rotors`} />
        <Metric label="Tones" value={formatValue(av.tonal_dba, 3)} unit="dBA" sub={`blade passing ${formatValue(av.blade_passing_hz, 4)} Hz`} />
        <Metric label="Broadband" value={formatValue(av.broadband_dba, 3)} unit="dBA" sub={av.speed_m_s ? `${formatValue(av.speed_m_s, 3)} m/s · tilt ${formatValue(av.tilt_deg, 2)}°` : `hover · ${formatValue(av.rpm, 4)} rpm`} />
      </dl>
      <NoiseCharts directivity={acoustics.directivity} spectrum={acoustics.spectrum} angle={av.loudest_angle_deg} angleLabel="from above °" byDistance={acoustics.by_distance} />
    </> : <p className="m-0 text-[13px] text-nv-muted">Compute the noise of the vehicle in hover or in forward flight.</p>)
    : view === 'control'
    ? (flight ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label={flight.architecture === 'lqr' ? 'Roll input phase margin' : 'Roll rate phase margin'} value={formatValue(margins.roll_rate_phase_margin_deg, 3)} unit="°" sub={`at ${formatValue(margins.roll_rate_crossover_hz, 3)} Hz`} />
        <Metric label={flight.architecture === 'lqr' ? 'Yaw input phase margin' : 'Yaw rate phase margin'} value={formatValue(margins.yaw_rate_phase_margin_deg, 3)} unit="°" sub={`GM ${formatValue(margins.yaw_rate_gain_margin_db, 3)} dB`} />
        {metrics.tracking_error_rms_m != null
          ? <Metric label="Tracking error (RMS)" value={formatValue(metrics.tracking_error_rms_m, 3)} unit="m" sub={`max ${formatValue(metrics.tracking_error_max_m, 3)} m · end ${formatValue(metrics.final_position_error_m, 2)} m`} />
          : <Metric label="Step settling (±10 %)" value={metrics.north_settling_s == null ? '—' : formatValue(metrics.north_settling_s, 3)} unit="s" sub={`overshoot ${formatValue(metrics.north_overshoot_pct, 3)} %`} />}
        <Metric label="Gust drift" value={metrics.gust_drift_m == null ? '—' : formatValue(metrics.gust_drift_m, 3)} unit={metrics.gust_drift_m == null ? 'gust after end' : 'm'} sub={`saturated ${formatValue(metrics.saturation_pct, 2)} %`} />
      </dl>
      {metrics.failure_recovered != null && <Notice tone={metrics.failure_recovered ? 'ok' : 'err'}>
        Motor {flight.scenario.failure_motor} failure at {formatValue(flight.scenario.failure_time_s, 2)} s: {metrics.failure_recovered ? 'recovered' : 'not recovered'} —
        altitude loss {formatValue(metrics.failure_altitude_loss_m, 3)} m, largest tilt {formatValue(metrics.failure_max_tilt_deg, 3)}°,
        yaw rate at the end {formatValue(metrics.failure_final_yaw_rate_deg_s, 3)} °/s.</Notice>}
      {flight.comparison && <Comparison flight={flight} />}
      {flightCharts(flight)}
    </> : <p className="m-0 text-[13px] text-nv-muted">Simulate the scenario to see the closed-loop response, the margins and the motor commands.</p>)
    : (performance ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Hover endurance" value={formatValue(summary.hover_endurance_min, 3)} unit="min" sub={`battery ${formatValue(summary.hover_current_a, 3)} A`} />
        <Metric label="Hover throttle" value={formatValue(summary.hover_throttle * 100, 3)} unit="%" sub={`${formatValue(summary.hover_rpm, 4)} rpm`} />
        <Metric label="Thrust / weight" value={formatValue(summary.thrust_to_weight, 3)} sub={`FoM ${formatValue(summary.figure_of_merit, 2)}`} />
        <Metric label="Best range" value={summary.best_range_km == null ? '—' : formatValue(summary.best_range_km, 3)} unit="km" sub={summary.best_range_speed_m_s == null ? '' : `at ${formatValue(summary.best_range_speed_m_s, 3)} m/s`} />
      </dl>
      {performanceCharts(performance)}
    </> : <p className="m-0 text-[13px] text-nv-muted">Compute the performance to see hover, endurance and forward flight.</p>);

  const card = (title, rows, note, warn) => <div className={`flex flex-col gap-1.5 rounded-lg border p-3 text-[13px] ${warn ? 'border-nv-warn/50' : 'border-nv-line'}`}>
    <span className="font-medium text-nv-ink-strong">{title}</span>
    {rows.map(([label, value, hot]) => <span key={label} className="flex justify-between gap-3 text-nv-muted">{label}<span className={`font-mono ${hot ? 'text-nv-warn-ink' : 'text-nv-ink'}`}>{value}</span></span>)}
    {note && <span className="text-xs text-nv-muted">{note}</span>}
  </div>;
  const worst = performance ? performance.flight.reduce((a, r) => (r.interference_power_w > (a?.interference_power_w ?? -Infinity) ? r : a), null) : null;
  const peakDownwash = worst ? Math.max(...worst.interference_downwash_m_s.map(Math.abs), 1e-9) : 0;
  const lensView = lens === 'cruise' && !vtolOut ? 'performance' : lens;
  const sheetViews = [['performance', 'Performance'], ['aerodynamics', 'Aerodynamics'], ...(vtolOut ? [['cruise', 'Cruise (wing)']] : [])];
  const vehicleCentre = !performance ? <p className="m-0 text-[13px] text-nv-muted">Compute the performance to see hover, endurance, forward flight and the aerodynamics.</p>
    : lensView === 'aerodynamics' ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Vortex-ring state, vertical" value={formatValue(summary.vortex_ring_descent_m_s[0], 2)} unit="m/s" sub={`onset; deepest ${formatValue(summary.vortex_ring_descent_m_s[1], 2)} m/s`} />
        <Metric label="Rotor–rotor interference" value={summary.interference_power_pct_max == null ? '—' : formatValue(summary.interference_power_pct_max, 2)} unit="%"
          sub={summary.interference_speed_m_s == null ? '' : `of the power at ${formatValue(summary.interference_speed_m_s, 3)} m/s`} />
        <Metric label="Ground effect at one radius" value={`+${formatValue(summary.ground_effect.find((r) => r.height_over_radius === 1)?.thrust_gain_pct, 2)}`} unit="%" sub="thrust at constant power" />
        <Metric label="Hover induced velocity" value={formatValue(summary.hover_induced_velocity_m_s, 3)} unit="m/s" sub="v_h, the scale of the descent limits" />
      </dl>
      {aerodynamicsCharts(performance)}
    </> : lensView === 'cruise' ? <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Mission range" value={formatValue(vtolOut.summary.mission_range_km, 3)} unit="km" sub={`${formatValue(w.hover_s, 3)} s hover · 2 transitions · ${formatValue(w.reserve_pct, 2)} % reserve`} />
        <Metric label="Multirotor alone" value={formatValue(vtolOut.summary.multirotor_best_range_km, 3)} unit="km" sub="best range, no wing" />
        <Metric label="Stall speed" value={formatValue(vtolOut.summary.stall_speed_m_s, 3)} unit="m/s" sub={`wing loading ${formatValue(vtolOut.summary.wing_loading_n_m2, 3)} N/m²`} />
        <Metric label="Max lift / drag" value={formatValue(vtolOut.summary.max_lift_to_drag, 3)} sub={`AR ${formatValue(vtolOut.summary.aspect_ratio, 3)}`} />
      </dl>
      {cruiseCharts(performance)}
    </> : <>
      <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
        <Metric label="Hover endurance" value={formatValue(summary.hover_endurance_min, 3)} unit="min" sub={`battery ${formatValue(summary.hover_current_a, 3)} A`} />
        <Metric label="Hover throttle" value={formatValue(summary.hover_throttle * 100, 3)} unit="%" sub={`${formatValue(summary.hover_rpm, 4)} rpm`} />
        <Metric label="Thrust / weight" value={formatValue(summary.thrust_to_weight, 3)} sub={`FoM ${formatValue(summary.figure_of_merit, 2)}`} />
        <Metric label="Best range" value={summary.best_range_km == null ? '—' : formatValue(summary.best_range_km, 3)} unit="km" sub={summary.best_range_speed_m_s == null ? '' : `at ${formatValue(summary.best_range_speed_m_s, 3)} m/s`} />
      </dl>
      {performanceCharts(performance)}
    </>;
  const runCard = <RunCard title="Latest performance" when="" stale={dirty && !!performance} onRun={() => act('performance')}
    metrics={summary ? [['Hover', formatValue(summary.hover_endurance_min, 3), 'min'], ['Throttle', formatValue(summary.hover_throttle * 100, 3), '%'],
      [vtolOut ? 'Mission' : 'Range', formatValue(vtolOut ? vtolOut.summary.mission_range_km : summary.best_range_km, 3), 'km']] : null}
    empty="Not computed yet: Compute performance." />;
  const viewport = <div className="aspect-square w-full shrink-0 overflow-hidden rounded-lg border border-nv-line">
    <DroneViewport rotors={performance?.vehicle?.rotors || layoutRotors(v.configuration, v.arm_length_m)} armLength={v.arm_length_m}
      propellerDiameter={(designGeometry && !parametric ? designGeometry.diameter_m : p.geometry.diameter_m) || 0.25}
      wing={w.enabled ? w : null}
      rotorColors={view === 'vehicle' && lensView === 'aerodynamics' && worst ? worst.interference_downwash_m_s.map((x) => downwashColor(x, peakDownwash)) : null} />
  </div>;
  const vehicleLinked = !performance ? null : lensView === 'aerodynamics' && worst ? card(`Extra downwash per rotor at ${formatValue(worst.speed_m_s, 3)} m/s`,
    worst.interference_downwash_m_s.map((x, i) => [`rotor ${i + 1}${performance.vehicle.rotors[i].position_m[0] < 0 ? ' (rear)' : ' (front)'}`, `${x >= 0 ? '+' : ''}${formatValue(x, 2)} m/s`, x > 0]),
    'Orange disks fly in the wakes of the others (more power), cyan in their upwash. Skewed vortex-cylinder wakes (Coleman et al. 1945).')
    : lensView === 'cruise' && vtolOut ? card('Quadplane', [['all-up mass', `${formatValue(vtolOut.summary.mass_kg, 3)} kg`], ['hover throttle', `${formatValue(vtolOut.summary.hover_throttle * 100, 3)} %`],
      ['cruise power', `${formatValue(vtolOut.summary.cruise_power_w, 3)} W`], ['best range speed', `${formatValue(vtolOut.summary.best_range_speed_m_s, 3)} m/s`]])
    : <>
      {masses && card('Mass breakdown', Object.entries(masses).map(([k, x]) => [k, `${formatValue(x * 1000, 4)} g`]))}
      {summary?.rotor_failures_controllable != null && card('Rotor failure tolerance', [['single failures still controllable', `${summary.rotor_failures_controllable} of ${summary.rotors}`]],
        `Available control authority index (Du et al. 2015), intact ${formatValue(summary.control_authority_index, 3)}.`)}
      {card('Control authority at hover', [['roll', `${formatValue(summary.max_roll_moment_nm, 3)} N·m`], ['pitch', `${formatValue(summary.max_pitch_moment_nm, 3)} N·m`], ['yaw', `${formatValue(summary.max_yaw_moment_nm, 3)} N·m`]])}
    </>;
  const structureCentre = !summary?.frame_modes ? <p className="m-0 text-[13px] text-nv-muted">{v.arm_tube ? 'Compute the frame to see its modes against the rotor bands.' : 'Give the arm tube in Arms to compute the frame.'}</p> : <>
    <dl className="m-0 grid grid-cols-2 gap-4 rounded-lg border border-nv-line p-4 lg:grid-cols-4">
      <Metric label="First frame mode" value={formatValue(summary.frame_first_mode_hz, 3)} unit="Hz" sub={summary.frame_modes[0]?.kind} />
      <Metric label="Modes in a rotor band" value={`${summary.frame_modes_in_band} / ${summary.frame_modes.length}`} sub={`1P ${formatValue(summary.hover_rpm / 60, 3)}–${formatValue(summary.rotor_frequency_max_hz, 3)} Hz`} />
      <Metric label="Arm root stress" value={formatValue(summary.arm_root_stress_mpa, 3)} unit="MPa" sub={summary.arm_safety_factor != null ? `safety factor ${formatValue(summary.arm_safety_factor, 2)}` : 'give the strength for a safety factor'} />
      <Metric label="Arm tip deflection" value={formatValue(summary.arm_tip_deflection_mm, 3)} unit="mm" sub="full thrust and torque" />
    </dl>
    {campbell(summary)}
    <table className="w-full border-collapse text-[12.5px]"><caption className="pb-2 text-left text-[13px] font-medium text-nv-ink-strong">Frame modes</caption>
      <thead><tr className="text-nv-muted">{['#', 'Kind', 'Pattern', 'Frequency Hz', 'Energy in the arms', 'Band'].map((h) => <th key={h} scope="col" className="py-1 text-right font-normal first:text-left">{h}</th>)}</tr></thead>
      <tbody>{summary.frame_modes.map((r, i) => <tr key={i} className="border-t border-nv-line">
        <th scope="row" className="py-1.5 text-left font-normal">{i + 1}</th><td className="py-1.5 text-right">{r.kind}</td><td className="py-1.5 text-right">{r.pattern}</td>
        <td className={`py-1.5 text-right font-mono ${r.in_band ? 'text-nv-warn-ink' : ''}`}>{formatValue(r.frequency_hz, 4)}</td>
        <td className="py-1.5 text-right font-mono">{r.energy_share == null ? '—' : `${formatValue(r.energy_share * 100, 3)} %`}</td>
        <td className="py-1.5 text-right">{r.in_band || '—'}</td></tr>)}</tbody></table>
  </>;
  if (view === 'vehicle' || view === 'structure') {
    const structure = view === 'structure';
    const sections = structure ? structureSections : vehicleSections;
    const open = sections.some((x) => x.id === sheetOpen) ? sheetOpen : sections[0].id;
    return <SheetLayout
      header={<SectionHeader title={structure ? 'Structure · frame' : 'System · vehicle'} context={context} kind="drone" busy={busy} dirty={dirty}
        onSave={() => save().catch((e) => setError(e.message))} onOptimise={onOpenWorkflow ? optimise : null}
        runLabel={structure ? 'Compute frame' : 'Compute performance'} onRun={() => act('performance')} />}
      title={structure ? 'Frame' : 'Vehicle'} sections={sections} open={open} onOpen={(id) => { setSheetOpen(id); if (id === 'wing' && vtolOut) setLens('cruise'); }}
      views={structure ? null : sheetViews} view={lensView} onView={setLens}
      centre={<>{error && <Notice tone="err">{error}</Notice>}{structure ? structureCentre : vehicleCentre}</>}
      side={<>
        {runCard}
        {viewport}
        <p className="m-0 text-xs text-nv-muted">Drag to turn. Nose marked orange; disks orange counter-clockwise, cyan clockwise{view === 'vehicle' && lensView === 'aerodynamics' ? ' — here coloured by the extra downwash' : ''}.</p>
        {structure ? (summary?.frame_modes ? card('Arm at full thrust', [['root stress', `${formatValue(summary.arm_root_stress_mpa, 3)} MPa`], ['tip deflection', `${formatValue(summary.arm_tip_deflection_mm, 3)} mm`],
          ['blade passing', `${formatValue(summary.blade_passing_frequency_hz, 3)}–${formatValue(summary.blade_passing_max_hz, 3)} Hz`]],
          'Free vehicle: Euler–Bernoulli space frame with a rigid body; highlighted modes lie in a rotor band.', summary.frame_modes_in_band > 0) : null) : vehicleLinked}
        {!structure && <div className="flex flex-col gap-1.5">
          <Button disabled={busy} onClick={exportGazebo}>Export to Gazebo (SDF)</Button>
          {gazebo && <span className="text-xs text-nv-muted">{gazebo.filename}: T = {formatValue(gazebo.constants.motor_constant, 3)} ω²,
            Q = {formatValue(gazebo.constants.moment_constant, 3)} T; motors on {gazebo.constants.command_topic} (rad/s).</span>}
        </div>}
        <Notes notes={performance?.notes || []} />
      </>} />;
  }

  const notes = (view === 'control' ? flight?.notes : view === 'acoustics' ? acoustics?.notes : performance?.notes) || [];
  const titles = { vehicle: 'System · vehicle', propulsion: 'Power · motor and battery', control: 'Dynamics · flight control', acoustics: 'Acoustics · vehicle noise' };
  return <SectionLayout
    header={<SectionHeader title={titles[view]} context={context} kind="drone" busy={busy} dirty={dirty}
      onSave={() => save().catch((e) => setError(e.message))} onOptimise={onOpenWorkflow ? optimise : null}
      runLabel={runKind === 'flight' ? 'Simulate' : runKind === 'acoustics' ? 'Compute noise' : 'Compute performance'} onRun={() => act(runKind)} />}
    sheet={view === 'propulsion' ? propulsionSheet : view === 'acoustics' ? acousticsSheet : controlSheet}
    centre={<>{error && <Notice tone="err">{error}</Notice>}{centre}</>}
    side={<>
        <div className="grid place-items-center rounded-lg border border-nv-line bg-nv-chrome p-3"><TopView configuration={v.configuration} /></div>
        {view === 'vehicle' && <div className="flex flex-col gap-1.5">
          <Button disabled={busy} onClick={exportGazebo}>Export to Gazebo (SDF)</Button>
          {gazebo && <span className="text-xs text-nv-muted">{gazebo.filename}: T = {formatValue(gazebo.constants.motor_constant, 3)} ω²,
            Q = {formatValue(gazebo.constants.moment_constant, 3)} T; motors on {gazebo.constants.command_topic} (rad/s).</span>}
        </div>}
        <p className="m-0 text-xs text-nv-muted">Nose up; orange rotors turn counter-clockwise seen from above, cyan clockwise; dashed: the lower rotor of a coaxial pair.</p>
        {view !== 'acoustics' && masses && <div className="flex flex-col gap-1.5 rounded-lg border border-nv-line p-3 text-[13px]">
          <span className="font-medium text-nv-ink-strong">Mass breakdown</span>
          {Object.entries(masses).map(([k, x]) => <span key={k} className="flex justify-between text-nv-muted">{k}<span className="font-mono text-nv-ink">{formatValue(x * 1000, 4)} g</span></span>)}
        </div>}
        {view !== 'acoustics' && summary?.rotor_failures_controllable != null && <div className="flex flex-col gap-1.5 rounded-lg border border-nv-line p-3 text-[13px]">
          <span className="font-medium text-nv-ink-strong">Rotor failure tolerance</span>
          <span className="text-nv-muted">{summary.rotor_failures_controllable} of {summary.rotors} single failures keep hover controllable</span>
          <span className="flex flex-wrap gap-1.5">{(performance.failures || []).map((r) => <span key={r.failed_rotor}
            className={`rounded px-1.5 py-0.5 font-mono text-xs ${r.controllable ? 'bg-nv-ok/15 text-nv-ok' : 'bg-nv-err/15 text-nv-err'}`}
            title={`ACAI ${formatValue(r.acai, 3)}`}>{r.failed_rotor}</span>)}</span>
          <span className="text-xs text-nv-muted">Available control authority index (Du et al. 2015), intact {formatValue(summary.control_authority_index, 3)}.</span>
        </div>}
        {view === 'acoustics' && acoustics && <SourceTable sources={acoustics.spectrum.sources} />}
        {view !== 'acoustics' && summary && <div className="flex flex-col gap-1.5 rounded-lg border border-nv-line p-3 text-[13px]">
          <span className="font-medium text-nv-ink-strong">Control authority at hover</span>
          <span className="flex justify-between text-nv-muted">roll<span className="font-mono text-nv-ink">{formatValue(summary.max_roll_moment_nm, 3)} N·m</span></span>
          <span className="flex justify-between text-nv-muted">pitch<span className="font-mono text-nv-ink">{formatValue(summary.max_pitch_moment_nm, 3)} N·m</span></span>
          <span className="flex justify-between text-nv-muted">yaw<span className="font-mono text-nv-ink">{formatValue(summary.max_yaw_moment_nm, 3)} N·m</span></span>
        </div>}
        <Notes notes={notes} />
      </>} />;
}
