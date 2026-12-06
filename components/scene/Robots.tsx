"use client";
// ElRobot arms (follower + leader) from the real STL meshes, body poses streamed from MuJoCo.
import { useFrame, useLoader } from "@react-three/fiber";
import { useEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import { STLLoader } from "three/examples/jsm/loaders/STLLoader.js";
import { STEPS, usePresentation } from "@/lib/presentation";
import { poses } from "@/lib/sim";
import { useBench } from "@/lib/store";
import { mjQuat, smoothStl, Y_TO_Z } from "@/lib/three-utils";
import type { GeomMeta, SceneMeta } from "@/lib/types";

const matCache = new Map<string, THREE.Material>();
function geomMaterial(g: GeomMeta) {
  const [r, gg, b, a] = g.rgba;
  const key = `${g.role}|${r.toFixed(3)}|${gg.toFixed(3)}|${b.toFixed(3)}|${a}`;
  let m = matCache.get(key);
  if (!m) {
    const color = new THREE.Color(r, gg, b).convertSRGBToLinear();
    const dark = r + gg + b < 0.6;
    if (g.name.includes("probe_tip")) m = new THREE.MeshStandardMaterial({ color: "#d8dadd", metalness: 1, roughness: 0.18 });
    else if (g.role === "tool")
      m = new THREE.MeshPhysicalMaterial({ color, roughness: dark ? 0.42 : 0.5, clearcoat: dark ? 0.4 : 0, clearcoatRoughness: 0.35 });
    else if (dark) m = new THREE.MeshStandardMaterial({ color, roughness: 0.42, metalness: 0.05 }); // ST3215 servos
    else m = new THREE.MeshPhysicalMaterial({ color, roughness: 0.62, sheen: 0.3, sheenRoughness: 0.8, sheenColor: color }); // PLA
    matCache.set(key, m);
  }
  return m;
}

function PrimitiveGeom({ g }: { g: GeomMeta }) {
  const q = useMemo(() => mjQuat(g.quat), [g.quat]);
  const mat = geomMaterial(g);
  let geo: React.ReactNode = null;
  if (g.type === "capsule") geo = <capsuleGeometry args={[g.size[0], g.size[1] * 2, 6, 20]} />;
  else if (g.type === "cylinder") geo = <cylinderGeometry args={[g.size[0], g.size[0], g.size[1] * 2, 28]} />;
  else if (g.type === "box") geo = <boxGeometry args={[g.size[0] * 2, g.size[1] * 2, g.size[2] * 2]} />;
  else if (g.type === "sphere") geo = <sphereGeometry args={[g.size[0], 20, 14]} />;
  if (!geo) return null;
  const alongZ = g.type === "capsule" || g.type === "cylinder";
  return (
    <group position={g.pos} quaternion={q}>
      <mesh rotation={alongZ ? Y_TO_Z : [0, 0, 0]} material={mat} castShadow receiveShadow>
        {geo}
      </mesh>
    </group>
  );
}

function MeshGeom({ g, raw }: { g: GeomMeta; raw: THREE.BufferGeometry }) {
  const geo = useMemo(() => smoothStl(g.mesh_url!, raw), [g.mesh_url, raw]);
  const q = useMemo(() => mjQuat(g.quat), [g.quat]);
  const s = g.mesh_scale ?? [0.001, 0.001, 0.001];
  return (
    <mesh geometry={geo} position={g.pos} quaternion={q} scale={s as [number, number, number]} material={geomMaterial(g)} castShadow receiveShadow />
  );
}

export function Robots({ scene }: { scene: SceneMeta }) {
  const geoms = useMemo(() => scene.geoms.filter((g) => g.role === "robot" || g.role === "tool"), [scene]);
  const urls = useMemo(() => [...new Set(geoms.filter((g) => g.mesh_url).map((g) => g.mesh_url!))], [geoms]);
  const stls = useLoader(STLLoader, urls);
  const byUrl = useMemo(() => Object.fromEntries(urls.map((u, i) => [u, stls[i]])), [urls, stls]);
  const bodies = useMemo(() => {
    const m = new Map<number, GeomMeta[]>();
    for (const g of geoms) {
      if (!m.has(g.body)) m.set(g.body, []);
      m.get(g.body)!.push(g);
    }
    return [...m.entries()];
  }, [geoms]);
  const refs = useRef(new Map<number, THREE.Group>());

  useFrame(() => {
    if (!poses.nbody) return;
    for (const [id, grp] of refs.current) {
      if (id >= poses.nbody) continue;
      grp.position.set(poses.xpos[id * 3], poses.xpos[id * 3 + 1], poses.xpos[id * 3 + 2]);
      grp.quaternion.set(poses.xquat[id * 4 + 1], poses.xquat[id * 4 + 2], poses.xquat[id * 4 + 3], poses.xquat[id * 4]);
    }
  });

  return (
    <group>
      {bodies.map(([id, gs]) => (
        <group
          key={id}
          ref={(el) => {
            if (el) refs.current.set(id, el);
            else refs.current.delete(id);
          }}
        >
          {gs.map((g) => (g.type === "mesh" ? <MeshGeom key={g.id} g={g} raw={byUrl[g.mesh_url!]} /> : <PrimitiveGeom key={g.id} g={g} />))}
        </group>
      ))}
    </group>
  );
}

// Shadow of each arm at the end of the motion it is running (sim/benchsim/sim.py ghost_state).
const ghostMat = new THREE.MeshBasicMaterial({ color: "#fff066", transparent: true, opacity: 0.22, depthWrite: false });
const ghostEdge = new THREE.MeshBasicMaterial({ color: "#fff066", transparent: true, opacity: 0.5, wireframe: true, depthWrite: false });

function GhostMesh({ g, raw }: { g: GeomMeta; raw?: THREE.BufferGeometry }) {
  const q = useMemo(() => mjQuat(g.quat), [g.quat]);
  const geo = useMemo(() => (g.type === "mesh" && raw ? smoothStl(g.mesh_url!, raw) : null), [g, raw]);
  if (geo) {
    const s = (g.mesh_scale ?? [0.001, 0.001, 0.001]) as [number, number, number];
    return <mesh geometry={geo} position={g.pos} quaternion={q} scale={s} material={ghostMat} renderOrder={5} />;
  }
  let prim: React.ReactNode = null;
  if (g.type === "capsule") prim = <capsuleGeometry args={[g.size[0], g.size[1] * 2, 4, 10]} />;
  else if (g.type === "cylinder") prim = <cylinderGeometry args={[g.size[0], g.size[0], g.size[1] * 2, 12]} />;
  else if (g.type === "box") prim = <boxGeometry args={[g.size[0] * 2, g.size[1] * 2, g.size[2] * 2]} />;
  else if (g.type === "sphere") prim = <sphereGeometry args={[g.size[0], 10, 8]} />;
  if (!prim) return null;
  const alongZ = g.type === "capsule" || g.type === "cylinder";
  return (
    <group position={g.pos} quaternion={q}>
      <mesh rotation={alongZ ? Y_TO_Z : [0, 0, 0]} material={g.name.includes("probe_tip") ? ghostEdge : ghostMat} renderOrder={5}>
        {prim}
      </mesh>
    </group>
  );
}

export function RobotGhosts({ scene }: { scene: SceneMeta }) {
  const ghost = useBench((s) => s.state?.ghost);
  // presentation board montage: plain arms only, no end-of-motion shadow
  const montage = usePresentation((s) => s.active && Boolean(STEPS[s.step]?.showcase));
  const geoms = useMemo(() => scene.geoms.filter((g) => g.role === "robot" || g.role === "tool"), [scene]);
  const urls = useMemo(() => [...new Set(geoms.filter((g) => g.mesh_url).map((g) => g.mesh_url!))], [geoms]);
  const stls = useLoader(STLLoader, urls);
  const byUrl = useMemo(() => Object.fromEntries(urls.map((u, i) => [u, stls[i]])), [urls, stls]);
  const ref = useRef<THREE.Group>(null);
  // overlay layer: not in the offscreen camera renders the vision pipeline sees, and never picked by clicks
  useEffect(() =>
    ref.current?.traverse((o) => {
      o.layers.set(1);
      o.raycast = () => {};
    }),
  );
  if (!ghost || montage) return null;
  return (
    <group ref={ref}>
      {Object.entries(ghost).flatMap(([arm, gh]) =>
        gh.bodies.map((id, k) => {
          const [w, x, y, z] = gh.xquat[k];
          return (
            <group key={`${arm}-${id}`} position={gh.xpos[k]} quaternion={new THREE.Quaternion(x, y, z, w)}>
              {geoms
                .filter((g) => g.body === id)
                .map((g) => (
                  <GhostMesh key={g.id} g={g} raw={g.mesh_url ? byUrl[g.mesh_url] : undefined} />
                ))}
            </group>
          );
        }),
      )}
    </group>
  );
}
