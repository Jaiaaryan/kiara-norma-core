"use client";
// Helper overlays (layer 1 = visible in the main view only, never in the simulated camera images):
// planner keep-out box, TCP markers + contact glow, manual target, collision flash.
import { Line } from "@react-three/drei";
import { useFrame } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { useBench, useSettings } from "@/lib/store";
import { deg } from "@/lib/three-utils";
import type { SceneMeta } from "@/lib/types";

const YELLOW = "#fff066";

function onLayer1(o: THREE.Object3D | null) {
  o?.traverse((c) => c.layers.set(1));
}

function Keepout() {
  const show = useSettings((s) => s.showKeepout);
  const ref = useRef<THREE.Group>(null);
  const box = useMemo(() => new THREE.EdgesGeometry(new THREE.BoxGeometry(1, 1, 1)), []);
  useEffect(() => onLayer1(ref.current), []);
  useFrame(() => {
    const k = useBench.getState().state?.keepout;
    const g = ref.current;
    if (!g) return;
    g.visible = show && Boolean(k);
    if (!k) return;
    g.position.set(k.center[0], k.center[1], k.center[2]);
    g.scale.set(k.size[0], k.size[1], k.size[2]);
    g.rotation.set(0, 0, deg(k.yaw_deg));
  });
  return (
    <group ref={ref}>
      <lineSegments geometry={box}>
        <lineBasicMaterial color={YELLOW} transparent opacity={0.85} depthTest={false} />
      </lineSegments>
      <mesh>
        <boxGeometry args={[1, 1, 1]} />
        <meshBasicMaterial color={YELLOW} transparent opacity={0.05} depthWrite={false} />
      </mesh>
    </group>
  );
}

function Tcp({ arm }: { arm: string }) {
  const show = useSettings((s) => s.showTcp);
  const ref = useRef<THREE.Group>(null);
  const ring = useRef<THREE.Mesh>(null);
  useEffect(() => onLayer1(ref.current), []);
  useFrame(({ clock }) => {
    const a = useBench.getState().state?.arms[arm];
    const g = ref.current;
    if (!g || !a) return;
    g.visible = show;
    g.position.set(a.tcp[0], a.tcp[1], a.tcp[2]);
    if (ring.current) {
      const touching = a.contact.touching;
      const m = ring.current.material as THREE.MeshBasicMaterial;
      m.color.set(touching ? "#8dff8a" : YELLOW);
      const s = touching ? 1 + 0.25 * Math.sin(clock.elapsedTime * 10) : 0.6;
      ring.current.scale.setScalar(s);
      m.opacity = touching ? 0.95 : 0.6;
    }
  });
  return (
    <group ref={ref}>
      <mesh>
        <sphereGeometry args={[0.0012, 12, 8]} />
        <meshBasicMaterial color={YELLOW} depthTest={false} transparent />
      </mesh>
      <mesh ref={ring}>
        <ringGeometry args={[0.003, 0.0038, 32]} />
        <meshBasicMaterial color={YELLOW} transparent depthTest={false} side={THREE.DoubleSide} />
      </mesh>
    </group>
  );
}

function ManualTarget({ scene }: { scene: SceneMeta }) {
  const target = useBench((s) => s.manualTarget);
  const page = useBench((s) => s.page);
  const ref = useRef<THREE.Group>(null);
  useEffect(() => onLayer1(ref.current));
  if (!target || page !== "manual") return null;
  const fx = scene.fixture;
  const a = deg(fx.yaw_deg);
  const x = fx.pos[0] + (target.x_mm / 1000) * Math.cos(a) - (target.y_mm / 1000) * Math.sin(a);
  const y = fx.pos[1] + (target.x_mm / 1000) * Math.sin(a) + (target.y_mm / 1000) * Math.cos(a);
  const z = scene.board.top_z + 0.0003;
  const s = 0.004;
  return (
    <group ref={ref} position={[x, y, z]}>
      <Line points={[[-s, 0, 0], [s, 0, 0]]} color={YELLOW} lineWidth={2} depthTest={false} />
      <Line points={[[0, -s, 0], [0, s, 0]]} color={YELLOW} lineWidth={2} depthTest={false} />
      <Line points={[[0, 0, 0], [0, 0, 0.03]]} color={YELLOW} lineWidth={1} dashed dashSize={0.002} gapSize={0.0015} depthTest={false} />
    </group>
  );
}

export function Overlays({ scene }: { scene: SceneMeta }) {
  return (
    <group>
      <Keepout />
      {scene.arms.map((a) => (
        <Tcp key={a.name} arm={a.name} />
      ))}
      <ManualTarget scene={scene} />
    </group>
  );
}
