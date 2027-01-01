import { Canvas, useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
function Scene() {
  const g = useRef(), scan = useRef();
  const pts = useMemo(() => Float32Array.from({ length: 900 }, () => (Math.random() - .5) * 7), []);
  useFrame(({ clock }) => { g.current.rotation.y = clock.elapsedTime * .08; scan.current.position.y = Math.sin(clock.elapsedTime) * 1.8; });
  return <><group ref={g}>
    <points><bufferGeometry><bufferAttribute attach="attributes-position" array={pts} count={300} itemSize={3} /></bufferGeometry><pointsMaterial color="#00E5FF" size={.025} /></points>
    {[1.6, 2.1].map(r => <mesh key={r} position={[0, -2, 0]} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[r, .012, 8, 90]} /><meshBasicMaterial color="#32C8FF" /></mesh>)}
  </group><mesh ref={scan} rotation={[Math.PI / 2, 0, 0]}><torusGeometry args={[1.3, .008, 8, 90]} /><meshBasicMaterial color="#00E5FF" /></mesh></>;
}
export default function HoloScene() {
  if (matchMedia("(prefers-reduced-motion: reduce)").matches || !document.createElement("canvas").getContext("webgl2")) return null;
  return <Canvas className="holo" camera={{ position: [0, 0, 5] }}><Scene /></Canvas>;
}
