import { formatValue } from '../lib/blade.js';
import LineChart from '../ui/LineChart.jsx';

// Shared charts of the Acoustics section: directivity (total, tones, broadband), the spectrum in the loudest direction
// (one-third-octave broadband bands and the tones on a log-frequency axis), and the level against distance.
const ORANGE = '#FF8533';
const CYAN = '#4CC9F0';
const VIOLET = '#B49CFB';
const DECADES = { 1: '10', 2: '100', 3: '1k', 4: '10k' };

// levels below 0 dB(A) (a tone on the axis, where it vanishes) are left off the charts so the scale stays readable
const audible = (rows, key) => rows.filter((r) => r[key] > 0).map((r) => ({ x: r.angle_deg, y: r[key] }));

export function NoiseCharts({ directivity, spectrum, angle, angleLabel = 'angle °', byDistance }) {
  const top = Math.max(...directivity.map((r) => r.angle_deg), 180);
  const end = top > 180 ? 360 : 180;
  return <div className="grid grid-cols-1 gap-5 2xl:grid-cols-2">
    <LineChart title="Noise directivity" unit="dBA" xLabel={angleLabel} xDomain={[0, end]} xTicks={end === 360 ? [0, 90, 180, 270, 360] : [0, 90, 180]} legend
      series={[{ id: 'all', label: 'total', color: ORANGE, points: audible(directivity, 'overall_dba') },
        { id: 'tones', label: 'tones', color: CYAN, dashed: true, points: audible(directivity, 'tonal_dba') },
        { id: 'bb', label: 'broadband', color: VIOLET, dashed: true, points: audible(directivity, 'broadband_dba') }]} />
    <LineChart title={`Spectrum at ${formatValue(angle, 3)}°`} unit="dB" xLabel="Hz" xDomain={[Math.log10(20), Math.log10(20000)]}
      xTicks={[2, 3, 4]} formatXTick={(x) => DECADES[x] ?? x} legend digits={3}
      series={[{ id: 'bands', label: 'one-third octave', color: VIOLET, points: spectrum.bands.filter((b) => b.spl_db > -20).map((b) => ({ x: Math.log10(b.frequency_hz), y: b.spl_db })) },
        { id: 'tones', label: 'tones', color: CYAN, dashed: true, points: spectrum.tones.filter((t) => t.spl_db > -20).map((t) => ({ x: Math.log10(t.frequency_hz), y: t.spl_db })) }]} />
    {byDistance && <LineChart title="Level against distance, loudest direction" unit="dBA" xLabel="m"
      xDomain={[Math.log10(byDistance[0].distance_m), Math.log10(byDistance[byDistance.length - 1].distance_m)]}
      xTicks={[1, 2, 3].filter((x) => x >= Math.log10(byDistance[0].distance_m) - 1e-9 && x <= Math.log10(byDistance[byDistance.length - 1].distance_m) + 1e-9)}
      formatXTick={(x) => DECADES[x] ?? (x === 3 ? '1000' : x)} digits={3}
      series={[{ id: 'd', color: ORANGE, points: byDistance.map((r) => ({ x: Math.log10(r.distance_m), y: r.overall_dba })) }]} />}
  </div>;
}

export function SourceTable({ sources }) {
  const rows = Object.entries(sources || {}).filter(([, v]) => v > -20).sort((a, b) => b[1] - a[1]);
  if (!rows.length) return null;
  return <div className="flex flex-col gap-1.5 rounded-lg border border-nv-line p-3 text-[13px]">
    <span className="font-medium text-nv-ink-strong">Broadband sources, loudest direction</span>
    {rows.map(([k, v]) => <span key={k} className="flex justify-between text-nv-muted">{k.replaceAll('_', ' ')}<span className="font-mono text-nv-ink">{formatValue(v, 3)} dB</span></span>)}
    <span className="text-xs text-nv-muted">Brooks–Pope–Marcolini self-noise mechanisms of the blade sections.</span>
  </div>;
}
