"use client";
// Probe leads (one MuJoCo capsule chain each, jack -> clips -> gripper, live) + DMM patch leads (static) as smooth tubes, with 4 mm stackable banana plugs
// and the BNC-to-dual-banana adapter on scope CH1 that feeds both instruments.
import { useFrame } from "@react-three/fiber";
import { useMemo, useRef } from "react";
import * as THREE from "three";
import { poses } from "@/lib/sim";
import type { CableMeta, SceneMeta } from "@/lib/types";

const RADIAL = 10;

/** Tube whose vertices are rewritten in place every frame (parallel-transport frames). */
class LiveTube {
  geo = new THREE.BufferGeometry();
  pos: Float32Array;
  nor: Float32Array;
  constructor(
    public samples: number,
    public radius: number,
  ) {
    const n = samples * (RADIAL + 1);
    this.pos = new Float32Array(n * 3);
    this.nor = new Float32Array(n * 3);
    const uv = new Float32Array(n * 2);
    const idx: number[] = [];
    for (let i = 0; i < samples; i++)
      for (let j = 0; j <= RADIAL; j++) {
        const k = i * (RADIAL + 1) + j;
        uv[k * 2] = i / (samples - 1);
        uv[k * 2 + 1] = j / RADIAL;
        if (i < samples - 1 && j < RADIAL) {
          const a = k,
            b = k + RADIAL + 1,
            c = b + 1,
            d = a + 1;
          idx.push(a, b, d, b, c, d);
        }
      }
    this.geo.setIndex(idx);
    this.geo.setAttribute("position", new THREE.BufferAttribute(this.pos, 3).setUsage(THREE.DynamicDrawUsage));
    this.geo.setAttribute("normal", new THREE.BufferAttribute(this.nor, 3).setUsage(THREE.DynamicDrawUsage));
    this.geo.setAttribute("uv", new THREE.BufferAttribute(uv, 2));
  }
  private T = new THREE.Vector3();
  private N = new THREE.Vector3();
  private B = new THREE.Vector3();
  private tmp = new THREE.Vector3();
  update(curve: THREE.Curve<THREE.Vector3>) {
    const { samples, radius, T, N, B, tmp } = this;
    const p = new THREE.Vector3();
    for (let i = 0; i < samples; i++) {
      const u = i / (samples - 1);
      curve.getPointAt(u, p);
      curve.getTangentAt(u, tmp);
      if (i === 0) {
        T.copy(tmp);
        // initial normal: any vector perpendicular to T
        N.set(0, 0, 1);
        if (Math.abs(T.z) > 0.9) N.set(1, 0, 0);
        B.crossVectors(T, N).normalize();
        N.crossVectors(B, T).normalize();
      } else {
        // parallel transport
        const axis = new THREE.Vector3().crossVectors(T, tmp);
        const s = axis.length();
        if (s > 1e-6) {
          axis.divideScalar(s);
          const ang = Math.acos(THREE.MathUtils.clamp(T.dot(tmp), -1, 1));
          N.applyAxisAngle(axis, ang);
        }
        T.copy(tmp);
        B.crossVectors(T, N).normalize();
        N.crossVectors(B, T).normalize();
      }
      for (let j = 0; j <= RADIAL; j++) {
        const a = (j / RADIAL) * Math.PI * 2;
        const cx = Math.cos(a),
          sx = Math.sin(a);
        const nx = cx * N.x + sx * B.x,
          ny = cx * N.y + sx * B.y,
          nz = cx * N.z + sx * B.z;
        const k = (i * (RADIAL + 1) + j) * 3;
        this.nor[k] = nx;
        this.nor[k + 1] = ny;
        this.nor[k + 2] = nz;
        this.pos[k] = p.x + radius * nx;
        this.pos[k + 1] = p.y + radius * ny;
        this.pos[k + 2] = p.z + radius * nz;
      }
    }
    this.geo.attributes.position.needsUpdate = true;
    this.geo.attributes.normal.needsUpdate = true;
    this.geo.computeBoundingSphere();
  }
}

const UP = new THREE.Vector3(0, 1, 0);

/** 4 mm stackable banana plug, local +y = along the cable (away from the socket). */
function BananaPlug({ color }: { color: string }) {
  return (
    <group>
      <mesh position={[0, -0.004, 0]}>
        <cylinderGeometry args={[0.002, 0.002, 0.008, 12]} />
        <meshStandardMaterial color="#d9c27a" metalness={0.9} roughness={0.25} />
      </mesh>
      <mesh position={[0, 0.011, 0]} castShadow>
        <cylinderGeometry args={[0.0042, 0.0048, 0.022, 20]} />
        <meshStandardMaterial color={color} roughness={0.45} />
      </mesh>
      {/* stack socket on the back of the plug */}
      <mesh position={[0, 0.0225, 0]}>
        <cylinderGeometry args={[0.0028, 0.0028, 0.001, 16]} />
        <meshStandardMaterial color="#0c0c0c" roughness={0.8} />
      </mesh>
    </group>
  );
}

function Cable({ c, tail }: { c: CableMeta; tail: THREE.Vector3 }) {
  const tube = useMemo(() => new LiveTube((c.segments ?? 20) * 6, c.radius), [c]);
  const startPlug = useRef<THREE.Group>(null);
  const endPlug = useRef<THREE.Group>(null);
  const pts = useMemo(() => Array.from({ length: c.body_ids.length + 2 }, () => new THREE.Vector3()), [c]);
  const q = useMemo(() => new THREE.Quaternion(), []);
  const tmp = useMemo(() => new THREE.Vector3(), []);

  const lastPose = useRef(-1);
  useFrame(() => {
    if (!poses.nbody || poses.stamp === lastPose.current) return;
    lastPose.current = poses.stamp;
    // anchor, body origins, tail of the last capsule (skip near-duplicates: CatmullRom hates zero-length spans)
    const list: THREE.Vector3[] = [];
    const push = (x: number, y: number, z: number) => {
      const v = pts[list.length];
      v.set(x, y, z);
      if (!list.length || v.distanceToSquared(list[list.length - 1]) > 1e-6) list.push(v);
    };
    push(c.anchor[0], c.anchor[1], c.anchor[2]);
    for (const id of c.body_ids) push(poses.xpos[id * 3], poses.xpos[id * 3 + 1], poses.xpos[id * 3 + 2]);
    const last = c.body_ids[c.body_ids.length - 1];
    q.set(poses.xquat[last * 4 + 1], poses.xquat[last * 4 + 2], poses.xquat[last * 4 + 3], poses.xquat[last * 4]);
    tmp.copy(tail).applyQuaternion(q);
    push(poses.xpos[last * 3] + tmp.x, poses.xpos[last * 3 + 1] + tmp.y, poses.xpos[last * 3 + 2] + tmp.z);
    if (list.length < 2) return;
    const curve = new THREE.CatmullRomCurve3(list, false, "centripetal");
    tube.update(curve);
    if (startPlug.current) {
      startPlug.current.position.copy(list[0]);
      tmp.subVectors(list[1], list[0]).normalize();
      startPlug.current.quaternion.setFromUnitVectors(UP, tmp);
    }
    if (endPlug.current) {
      const n = list.length;
      endPlug.current.position.copy(list[n - 1]);
      tmp.subVectors(list[n - 2], list[n - 1]).normalize();
      endPlug.current.quaternion.setFromUnitVectors(UP, tmp);
    }
  });

  return (
    <group>
      <mesh geometry={tube.geo} castShadow receiveShadow frustumCulled={false}>
        <meshPhysicalMaterial color={c.color} roughness={0.45} clearcoat={0.25} clearcoatRoughness={0.5} />
      </mesh>
      <group ref={startPlug}>
        <BananaPlug color={c.color} />
      </group>
      {c.clip_points?.map((p, i) => <CableClip key={i} at={p} yaw={c.clip_yaw?.[i] ?? 0} radius={c.radius} />)}
      {/* strain relief where the lead enters the printed carrier */}
      <group ref={endPlug}>
        <mesh position={[0, 0.005, 0]} castShadow>
          <cylinderGeometry args={[c.radius * 1.15, c.radius * 1.9, 0.01, 14]} />
          <meshStandardMaterial color="#111" roughness={0.7} />
        </mesh>
      </group>
    </group>
  );
}

/** Adhesive cable clip on the bench (the sim pins the lead here; the rest of it moves freely). */
function CableClip({ at, yaw, radius }: { at: [number, number, number]; yaw: number; radius: number }) {
  // arch in the plane across the cable: local x = along the cable, the torus lies in local y-z
  return (
    <group position={[at[0], at[1], at[2] - radius]} rotation={[0, 0, yaw]}>
      <mesh position={[0, 0, 0.0006]} receiveShadow>
        <boxGeometry args={[0.014, 0.014, 0.0012]} />
        <meshStandardMaterial color="#e8e8e4" roughness={0.6} />
      </mesh>
      <group position={[0, 0, radius]} rotation={[0, 0, Math.PI / 2]}>
        <mesh rotation={[Math.PI / 2, 0, 0]} castShadow>
          <torusGeometry args={[radius + 0.0012, 0.0011, 8, 18, Math.PI]} />
          <meshStandardMaterial color="#e8e8e4" roughness={0.6} />
        </mesh>
      </group>
    </group>
  );
}

/** Patch lead between two jacks (both ends fixed), drawn once. */
function FixedCable({ points, radius, color }: {
  points: NonNullable<CableMeta["points"]>; radius: number; color: string;
}) {
  const { geo, a, b } = useMemo(() => {
    const p = points.map((v) => new THREE.Vector3(...v));
    const curve = new THREE.CatmullRomCurve3(p, false, "centripetal");
    const n = p.length;
    const qa = new THREE.Quaternion().setFromUnitVectors(UP, p[1].clone().sub(p[0]).normalize());
    const qb = new THREE.Quaternion().setFromUnitVectors(UP, p[n - 2].clone().sub(p[n - 1]).normalize());
    return { geo: new THREE.TubeGeometry(curve, 160, radius, 10, false), a: { p: p[0], q: qa }, b: { p: p[n - 1], q: qb } };
  }, [points, radius]);
  return (
    <group>
      <mesh geometry={geo} castShadow receiveShadow>
        <meshPhysicalMaterial color={color} roughness={0.45} clearcoat={0.25} clearcoatRoughness={0.5} />
      </mesh>
      <group position={a.p} quaternion={a.q}>
        <BananaPlug color={color} />
      </group>
      <group position={b.p} quaternion={b.q}>
        <BananaPlug color={color} />
      </group>
    </group>
  );
}

/** BNC (male) to dual binding post adapter in scope CH1: red = BNC centre (probe tip), black = shell (earth). */
function Adapter({ w }: { w: NonNullable<SceneMeta["wiring"]> }) {
  const { q, at, posts } = useMemo(() => {
    const o = new THREE.Vector3(...w.out).normalize();
    const j = new THREE.Vector3(...w.jack_world);
    const side = new THREE.Vector3(...w.posts_world.red).sub(new THREE.Vector3(...w.posts_world.black)).normalize();
    const z = new THREE.Vector3().crossVectors(side, o).normalize();
    // local frame: x = side (black -> red), y = out of the scope, z = up-ish
    const q = new THREE.Quaternion().setFromRotationMatrix(new THREE.Matrix4().makeBasis(side, o, z));
    const at = (d: number) => j.clone().addScaledVector(o, d);
    return { q, at, posts: { red: new THREE.Vector3(...w.posts_world.red), black: new THREE.Vector3(...w.posts_world.black) } };
  }, [w]);
  const metal = <meshStandardMaterial color="#d3d6da" metalness={0.95} roughness={0.2} />;
  return (
    <group>
      {/* BNC plug body + bayonet sleeve */}
      <group position={at(0.006)} quaternion={q}>
        <mesh castShadow>
          <cylinderGeometry args={[0.0068, 0.0068, 0.012, 24]} />
          {metal}
        </mesh>
        <mesh position={[0, 0.002, 0]}>
          <torusGeometry args={[0.0069, 0.0006, 6, 24]} />
          {metal}
        </mesh>
      </group>
      {/* moulded body */}
      <group position={at(0.018)} quaternion={q}>
        <mesh castShadow>
          <boxGeometry args={[0.034, 0.012, 0.016]} />
          <meshStandardMaterial color="#141414" roughness={0.55} />
        </mesh>
      </group>
      {/* binding posts (4 mm sockets) */}
      {(["red", "black"] as const).map((k) => (
        <group key={k} position={posts[k]} quaternion={q}>
          <mesh position={[0, -0.005, 0]} castShadow>
            <cylinderGeometry args={[0.0052, 0.0058, 0.01, 20]} />
            <meshStandardMaterial color={k === "red" ? "#c41e1e" : "#1b1b1b"} roughness={0.4} />
          </mesh>
          <mesh position={[0, 0.0002, 0]}>
            <cylinderGeometry args={[0.0021, 0.0021, 0.001, 12]} />
            <meshStandardMaterial color="#d9c27a" metalness={0.9} roughness={0.3} />
          </mesh>
        </group>
      ))}
    </group>
  );
}

export function Cables({ scene }: { scene: SceneMeta }) {
  // capsule of the last segment: fromto 0 -> 2*geom_pos (body frame) = cable tail
  const tails = useMemo(() => {
    const m: Record<string, THREE.Vector3> = {};
    for (const c of scene.cables) {
      if (c.static) continue;
      const last = c.body_ids[c.body_ids.length - 1];
      const g = scene.geoms.find((x) => x.role === "cable" && x.body === last);
      m[c.name] = g ? new THREE.Vector3(g.pos[0] * 2, g.pos[1] * 2, g.pos[2] * 2) : new THREE.Vector3(0.02, 0, 0);
    }
    return m;
  }, [scene]);
  return (
    <group>
      {scene.wiring && <Adapter w={scene.wiring} />}
      {scene.cables.map((c) => (c.static
        ? c.points && <FixedCable key={c.name} points={c.points} radius={c.radius} color={c.color} />
        : <Cable key={c.name} c={c} tail={tails[c.name]} />))}
    </group>
  );
}
