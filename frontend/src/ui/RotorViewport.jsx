import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { useEffect, useMemo, useRef } from 'react';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import * as THREE from 'three';

// A simple 3-D picture of the rotor of a version: the blades as flat outlines from the chord along the span (HAWT, with
// the nacelle and the tower at the hub height of the site) or as wide skewed outlines from the area ratio (marine
// propeller, with the shaft). Not the solved geometry: a picture to recognise the machine and its proportions.
// zones: parts of the disk to mark (the cavitating sheet of a marine propeller), one per blade position
// {azimuth_deg, r_inner_over_R, r_outer_over_R}; 0° is the top of the disk.

const ORANGE = '#FF8533';

function Controls({ distance }) {
  const { camera, gl } = useThree();
  const controls = useRef(null);
  useEffect(() => {
    camera.position.set(distance * 0.75, distance * 0.35, distance * 0.9);
    const instance = new OrbitControls(camera, gl.domElement);
    instance.enableDamping = true;
    instance.minDistance = distance * 0.3;
    instance.maxDistance = distance * 3;
    instance.update();
    controls.current = instance;
    return () => instance.dispose();
  }, [camera, gl, distance]);
  useFrame(() => controls.current?.update());
  return null;
}

// Blade outline in the rotor plane (x along the span, y along the chord), as a flat shape.
function bladeShape(points) {
  const shape = new THREE.Shape();
  points.forEach(([x, y], i) => (i ? shape.lineTo(x, y) : shape.moveTo(x, y)));
  shape.closePath();
  return shape;
}

function Blades({ count, outline, pitchDeg, color, thickness }) {
  const geometry = useMemo(() => new THREE.ExtrudeGeometry(bladeShape(outline), { depth: thickness, bevelEnabled: false }), [outline, thickness]);
  useEffect(() => () => geometry.dispose(), [geometry]);
  return Array.from({ length: count }, (_, i) => (
    <group key={i} rotation={[0, 0, (2 * Math.PI * i) / count]}>
      <mesh geometry={geometry} rotation={[THREE.MathUtils.degToRad(pitchDeg), 0, 0]}>
        <meshStandardMaterial color={color} roughness={0.5} side={THREE.DoubleSide} />
      </mesh>
    </group>
  ));
}

function Zones({ zones }) {
  const marked = zones.filter((z) => z.r_inner_over_R != null && z.r_outer_over_R != null);
  if (!marked.length) return null;
  const step = (2 * Math.PI) / zones.length;
  return marked.map((z) => <mesh key={z.azimuth_deg} position={[0, 0, 0.06]}>
    <ringGeometry args={[z.r_inner_over_R, z.r_outer_over_R, 4, 1, Math.PI / 2 - THREE.MathUtils.degToRad(z.azimuth_deg) - step / 2, step]} />
    <meshBasicMaterial color={ORANGE} transparent opacity={0.55} side={THREE.DoubleSide} depthWrite={false} />
  </mesh>);
}

export default function RotorViewport({ spec, hubHeight, zones = null }) {
  const kind = spec?.kind;
  const g = spec?.geometry || {};
  const marine = kind === 'marine';
  const R = marine ? (g.diameter_m || 1) / 2 : g.radius_m || 1;
  const k = 1 / R; // scene units: the radius is 1
  const blades = g.blades || 3;
  const outline = useMemo(() => {
    if (marine) {
      // a wide blade: width from the expanded area ratio, skewed back toward the tip
      const width = Math.min(1.6, (g.area_ratio || 0.55) * Math.PI / blades * 1.25);
      const hub = 0.2, n = 12;
      const lead = [], trail = [];
      for (let i = 0; i <= n; i += 1) {
        const r = hub + (1 - hub) * i / n;
        const c = width * Math.sqrt(Math.max(1 - ((r - 0.55) / 0.47) ** 2, 0.02)) * 0.5;
        const skew = 0.25 * (r - hub) ** 2;
        lead.push([r, c - skew]); trail.push([r, -c - skew]);
      }
      return [...lead, ...trail.reverse()];
    }
    // chord along the span: the given chord/R, or the optimum rotor of the design tip-speed ratio (Burton et al., as the
    // rotor engine: φ = ⅔ atan(1/λ_r), c = 8πr(1 − cos φ)/(B c_l), with c_l ≈ 1 and at most 0.12 R)
    const hub = Math.max((g.hub_radius_m ?? 0.1 * R) * k, 0.04);
    const tsr = g.design_tsr || 7;
    const rows = Array.isArray(g.r_over_R) && Array.isArray(g.chord_over_R)
      ? g.r_over_R.map((x, i) => [x, g.chord_over_R[i]])
      : Array.from({ length: 16 }, (_, i) => {
        const x = hub + (1 - hub) * i / 15, phi = 2 / 3 * Math.atan(1 / (tsr * x));
        return [x, Math.min(8 * Math.PI * x * (1 - Math.cos(phi)) / blades, 0.12)];
      });
    const lead = rows.map(([x, c]) => [Math.max(x, hub), 0.25 * c]);
    const trail = rows.map(([x, c]) => [Math.max(x, hub), -0.75 * c]).reverse();
    return [...lead, ...trail];
  }, [marine, g.area_ratio, g.r_over_R, g.chord_over_R, g.design_tsr, g.hub_radius_m, blades, R, k]);
  const towerHeight = !marine && hubHeight ? hubHeight * k : 0;
  const distance = marine ? 3.4 : 3.6 + (towerHeight ? Math.min(towerHeight, 4) * 0.4 : 0);
  return <Canvas camera={{ fov: 38, near: 0.05, far: 200 }} dpr={[1, 2]} aria-label={`3-D view of the ${marine ? 'propeller' : 'turbine'}`}>
    <color attach="background" args={['#14171c']} />
    <ambientLight intensity={0.55} />
    <directionalLight position={[3, 5, 4]} intensity={1.1} />
    <Controls distance={distance} />
    <group position={[0, marine ? 0 : Math.min(towerHeight, 4) * 0.25, 0]}>
      {/* the rotor turns in the x–y plane; z along the shaft */}
      <Blades count={blades} outline={outline} pitchDeg={marine ? 35 + 20 * ((g.pitch_ratio || 1) - 1) : 8 + (g.pitch_deg || 0)} color={marine ? '#C9A27E' : '#D7DCE3'} thickness={marine ? 0.02 : 0.015} />
      <mesh rotation={[Math.PI / 2, 0, 0]}><cylinderGeometry args={[marine ? 0.2 : 0.07, marine ? 0.2 : 0.07, marine ? 0.35 : 0.12, 24]} /><meshStandardMaterial color="#5b6470" /></mesh>
      {marine
        ? <mesh position={[0, 0, -0.9]} rotation={[Math.PI / 2, 0, 0]}><cylinderGeometry args={[0.07, 0.07, 1.4, 16]} /><meshStandardMaterial color="#3a424e" /></mesh>
        : <>
          <mesh position={[0, 0, -0.22]}><boxGeometry args={[0.16, 0.16, 0.36]} /><meshStandardMaterial color="#9aa3ae" /></mesh>
          {towerHeight > 0 && <mesh position={[0, -Math.min(towerHeight, 4) / 2, -0.22]}>
            <cylinderGeometry args={[0.04, 0.08, Math.min(towerHeight, 4), 16]} /><meshStandardMaterial color="#c9ced6" /></mesh>}
        </>}
      {zones && <Zones zones={zones} />}
      <mesh position={[0, 0, 0.12]}><sphereGeometry args={[0.025, 12, 12]} /><meshStandardMaterial color={ORANGE} /></mesh>
    </group>
    <gridHelper args={[6, 24, '#2a3038', '#20252c']} position={[0, marine ? -1.3 : -Math.min(towerHeight, 4) * 0.75 - 0.01, 0]} />
  </Canvas>;
}
