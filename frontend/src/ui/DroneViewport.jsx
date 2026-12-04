import { Canvas, useFrame, useThree } from '@react-three/fiber';
import { useEffect, useRef } from 'react';
import { OrbitControls } from 'three/examples/jsm/controls/OrbitControls.js';
import * as THREE from 'three';

// A simple 3-D picture of a drone: central body, arms, motors, propeller disks and, for a quadplane, the wing and the
// pusher. Scene axes: y up, −z forward (nose), x right. Sizes in metres scaled so the vehicle spans about 2 units.
// Every disk has its own colour (ROTOR_COLORS, by rotor index), the same as the rotor's series in the charts and its row
// in the tables, so a rotor is found at a glance in the picture and in the plots.

const ORANGE = '#FF8533';
export const ROTOR_COLORS = ['#FF8533', '#4CC9F0', '#B49CFB', '#7BD88F', '#F2C14E', '#E86A92', '#5FB0B7', '#C9A27E'];
export const rotorColor = (i) => ROTOR_COLORS[i % ROTOR_COLORS.length];

function Controls() {
  const { camera, gl } = useThree();
  const controls = useRef(null);
  useEffect(() => {
    camera.position.set(2.7, 2.1, 3.3);
    const instance = new OrbitControls(camera, gl.domElement);
    instance.enableDamping = true;
    instance.minDistance = 1;
    instance.maxDistance = 8;
    instance.target.set(0, 0, 0);
    instance.update();
    controls.current = instance;
    return () => instance.dispose();
  }, [camera, gl]);
  useFrame(() => controls.current?.update());
  return null;
}

function Rod({ from, to, radius, color }) {
  const a = new THREE.Vector3(...from), b = new THREE.Vector3(...to);
  const length = a.distanceTo(b);
  const mid = a.clone().add(b).multiplyScalar(0.5);
  const q = new THREE.Quaternion().setFromUnitVectors(new THREE.Vector3(0, 1, 0), b.clone().sub(a).normalize());
  return <mesh position={mid.toArray()} quaternion={q.toArray()}>
    <cylinderGeometry args={[radius, radius, length, 12]} /><meshStandardMaterial color={color} roughness={0.6} />
  </mesh>;
}

export default function DroneViewport({ rotors, armLength, propellerDiameter, wing }) {
  const span = Math.max(2 * armLength + propellerDiameter, wing ? wing.span_m : 0, 0.1);
  const k = 2 / span;
  const R = propellerDiameter / 2 * k;
  const body = Math.max(0.3 * armLength * k, 0.12);
  const chord = wing ? wing.area_m2 / wing.span_m * k : 0;
  return <Canvas camera={{ fov: 38, near: 0.05, far: 50 }} dpr={[1, 2]} aria-label="3-D view of the drone">
    <color attach="background" args={['#14171c']} />
    <ambientLight intensity={0.55} />
    <directionalLight position={[3, 5, 2]} intensity={1.1} />
    <Controls />
    <gridHelper args={[4, 16, '#2a3038', '#20252c']} position={[0, -0.35, 0]} />
    <mesh><boxGeometry args={[body * 1.2, body * 0.5, body * 1.6]} /><meshStandardMaterial color="#5b6470" roughness={0.5} /></mesh>
    <mesh position={[0, 0.02, -body * 0.9]}><coneGeometry args={[body * 0.18, body * 0.4, 12]} /><meshStandardMaterial color={ORANGE} /></mesh>
    {rotors.map((r, i) => {
      // body axes x forward, y right → scene −z forward, x right
      const p = [r.position_m[1] * k, (r.level === 'lower' ? -0.09 : 0.06), -r.position_m[0] * k];
      const color = rotorColor(i);
      return <group key={i}>
        {r.level !== 'lower' && <Rod from={[0, 0, 0]} to={[p[0], 0, p[2]]} radius={0.018} color="#3a424e" />}
        <mesh position={[p[0], p[1] - 0.03, p[2]]}><cylinderGeometry args={[0.035, 0.035, 0.06, 16]} /><meshStandardMaterial color="#2b3037" /></mesh>
        <mesh position={p} rotation={[-Math.PI / 2, 0, 0]}>
          <ringGeometry args={[R * 0.12, R, 48]} />
          <meshStandardMaterial color={color} transparent opacity={0.45} side={THREE.DoubleSide} />
        </mesh>
      </group>;
    })}
    {wing && <>
      <mesh position={[0, 0.03, 0]}><boxGeometry args={[wing.span_m * k, 0.025, chord]} /><meshStandardMaterial color="#c9ced6" roughness={0.4} /></mesh>
      <mesh position={[0, 0, body * 0.9 + 0.04]} rotation={[0, 0, 0]}>
        <ringGeometry args={[0.02, Math.max(R * 0.7, 0.08), 32]} /><meshStandardMaterial color={ORANGE} transparent opacity={0.45} side={THREE.DoubleSide} />
      </mesh>
    </>}
  </Canvas>;
}
