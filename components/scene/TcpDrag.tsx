"use client";
// Manual page: drag-and-drop the probe tip (TCP) of either arm in the 3D view.
// Drag an X/Y/Z arrow = move along that axis only; drag the ring = move in the horizontal plane
// (hold Shift = up/down only). Esc / right-click = cancel.
// On release: straight-line jog (keeps the tool tilt); if that is blocked, a planned collision-free move_to.
import { Html } from "@react-three/drei";
import { useFrame, useThree, type ThreeEvent } from "@react-three/fiber";
import { useEffect, useMemo, useRef, useState } from "react";
import * as THREE from "three";
import { setDragCursor, setHoverCursor } from "@/lib/cursor";
import { skill } from "@/lib/sim";
import { useBench } from "@/lib/store";
import type { SceneMeta } from "@/lib/types";

const YELLOW = "#fff066";
const SNAP = 0.0005; // 0.5 mm
const MIN_MOVE = 0.0005;

type Axis = "x" | "y" | "z";
type Mode = Axis | "xy";
type Drag = { arm: string; p0: THREE.Vector3; goal: THREE.Vector3; mode: Mode; shift: boolean; base: THREE.Vector3; hit: THREE.Vector3 | null; plane: THREE.Plane };

const AXES: { axis: Axis; color: string; dir: THREE.Vector3; rot: [number, number, number] }[] = [
  { axis: "x", color: "#ff5f57", dir: new THREE.Vector3(1, 0, 0), rot: [0, 0, -Math.PI / 2] },
  { axis: "y", color: "#4be38a", dir: new THREE.Vector3(0, 1, 0), rot: [0, 0, 0] },
  { axis: "z", color: "#4ea4ff", dir: new THREE.Vector3(0, 0, 1), rot: [Math.PI / 2, 0, 0] },
];
// effective mode: Shift turns a plane drag into a Z drag
const modeOf = (d: Drag): Mode => (d.mode === "xy" && d.shift ? "z" : d.mode);

// one axis arrow (local units, drawn along +Y and rotated into place); the fat invisible cylinder is the grab area
function Arrow({ axis, color, rot, hot, onDown }: { axis: Axis; color: string; rot: [number, number, number]; hot: boolean; onDown: (axis: Axis, e: ThreeEvent<PointerEvent>) => void }) {
  const [hover, setHover] = useState(false);
  const c = hover || hot ? YELLOW : color;
  return (
    <group rotation={rot}>
      <mesh position={[0, 2.0, 0]}>
        <cylinderGeometry args={[0.07, 0.07, 2.4, 8]} />
        <meshBasicMaterial color={c} transparent opacity={0.95} depthTest={false} />
      </mesh>
      <mesh position={[0, 3.5, 0]}>
        <coneGeometry args={[0.24, 0.65, 14]} />
        <meshBasicMaterial color={c} transparent opacity={0.95} depthTest={false} />
      </mesh>
      <mesh
        position={[0, 2.4, 0]}
        onPointerDown={(e) => onDown(axis, e)}
        onPointerOver={(e) => {
          e.stopPropagation();
          setHover(true);
        }}
        onPointerMove={(e) => {
          e.stopPropagation();
          setHoverCursor("move");
        }}
        onPointerOut={() => {
          setHover(false);
          setHoverCursor(null);
        }}
      >
        <cylinderGeometry args={[0.35, 0.35, 3.4, 8]} />
        <meshBasicMaterial transparent opacity={0} depthTest={false} depthWrite={false} />
      </mesh>
      <Html center position={[0, 4.3, 0]} style={{ pointerEvents: "none" }} zIndexRange={[5, 0]}>
        <div className="t-span text-[10px]" style={{ color: c }}>{axis.toUpperCase()}</div>
      </Html>
    </group>
  );
}

function onLayer1(o: THREE.Object3D | null) {
  o?.traverse((c) => c.layers.set(1));
}
const snap = (v: number) => Math.round(v / SNAP) * SNAP;

function Handle({ arm, root, drag, pending, onStart }: {
  arm: string;
  root: React.RefObject<THREE.Group | null>;
  drag: Drag | null;
  pending: THREE.Vector3 | null;
  onStart: (arm: string, e: ThreeEvent<PointerEvent>, mode: Mode) => void;
}) {
  const { camera } = useThree();
  const knob = useRef<THREE.Group>(null);
  const ghost = useRef<THREE.Group>(null);
  const label = useRef<HTMLDivElement>(null);
  const [hover, setHover] = useState(false);
  const line = useMemo(() => {
    const g = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(6), 3));
    return new THREE.Line(g, new THREE.LineDashedMaterial({ color: YELLOW, dashSize: 0.002, gapSize: 0.0015, depthTest: false, transparent: true }));
  }, []);
  const drop = useMemo(() => {
    const g = new THREE.BufferGeometry().setAttribute("position", new THREE.BufferAttribute(new Float32Array(6), 3));
    return new THREE.Line(g, new THREE.LineBasicMaterial({ color: YELLOW, depthTest: false, transparent: true, opacity: 0.45 }));
  }, []);
  useEffect(() => onLayer1(knob.current));
  useEffect(() => onLayer1(ghost.current));
  const w = useMemo(() => new THREE.Vector3(), []);

  useFrame(() => {
    const st = useBench.getState();
    const a = st.state?.arms[arm];
    const k = knob.current;
    const gh = ghost.current;
    if (!a || !k || !gh || !root.current) return;
    k.position.set(a.tcp[0], a.tcp[1], a.tcp[2]);
    // constant on-screen size
    k.getWorldPosition(w);
    k.scale.setScalar(Math.max(0.4, w.distanceTo(camera.position)) * 0.015);
    const target = drag?.arm === arm ? drag.goal : pending;
    gh.visible = Boolean(target);
    line.visible = drop.visible = Boolean(target);
    if (!target) return;
    gh.position.copy(target);
    gh.scale.copy(k.scale);
    const lp = line.geometry.attributes.position as THREE.BufferAttribute;
    lp.setXYZ(0, a.tcp[0], a.tcp[1], a.tcp[2]);
    lp.setXYZ(1, target.x, target.y, target.z);
    lp.needsUpdate = true;
    line.computeLineDistances();
    const dp = drop.geometry.attributes.position as THREE.BufferAttribute;
    const floor = st.scene?.board.top_z ?? 0;
    dp.setXYZ(0, target.x, target.y, target.z);
    dp.setXYZ(1, target.x, target.y, Math.min(target.z, floor));
    dp.needsUpdate = true;
    if (label.current) {
      const d = drag?.arm === arm ? drag.goal.clone().sub(drag.p0) : null;
      label.current.textContent = d
        ? `${modeOf(drag!).toUpperCase()} Δ ${(d.x * 1000).toFixed(1)}, ${(d.y * 1000).toFixed(1)}, ${(d.z * 1000).toFixed(1)} mm · ${((target.z - floor) * 1000).toFixed(1)} mm above board`
        : "moving…";
    }
  });

  const busy = useBench((s) => Boolean(s.state?.arms[arm]?.moving) || s.running);
  const active = drag?.arm === arm;
  return (
    <>
      <group ref={knob}>
        <mesh
          onPointerDown={(e) => onStart(arm, e, "xy")}
          onPointerOver={(e) => {
            e.stopPropagation();
            setHover(true);
          }}
          onPointerMove={(e) => {
            e.stopPropagation(); // keep the PCB's crosshair from taking over
            setHoverCursor(busy ? "not-allowed" : "move");
          }}
          onPointerOut={() => {
            setHover(false);
            setHoverCursor(null);
          }}
        >
          <sphereGeometry args={[0.55, 20, 14]} />
          <meshBasicMaterial color={YELLOW} transparent opacity={active ? 0.15 : hover ? 0.5 : 0.3} depthTest={false} />
        </mesh>
        <mesh>
          <torusGeometry args={[0.6, hover ? 0.1 : 0.075, 6, 40]} />
          <meshBasicMaterial color={YELLOW} transparent opacity={hover || active ? 1 : 0.85} depthTest={false} />
        </mesh>
        <Html center position={[0, 0, 1.4]} style={{ pointerEvents: "none" }} zIndexRange={[5, 0]}>
          <div className="t-span text-[10px] whitespace-nowrap" style={{ color: YELLOW, opacity: hover && !active ? 1 : 0, transition: "opacity .15s" }}>
            {busy ? `${arm} busy` : `${arm} · drag ring = flat · arrows = one axis`}
          </div>
        </Html>
        {!busy &&
          AXES.map((a) => (
            <Arrow key={a.axis} axis={a.axis} color={a.color} rot={a.rot} hot={active && modeOf(drag!) === a.axis} onDown={(ax, e) => onStart(arm, e, ax)} />
          ))}
      </group>
      <group ref={ghost} visible={false}>
        <mesh>
          <sphereGeometry args={[0.35, 16, 10]} />
          <meshBasicMaterial color={YELLOW} transparent opacity={0.9} depthTest={false} />
        </mesh>
        <mesh>
          <torusGeometry args={[0.6, 0.05, 6, 40]} />
          <meshBasicMaterial color={YELLOW} transparent opacity={0.9} depthTest={false} />
        </mesh>
        <Html position={[0.9, 0, 0.9]} style={{ pointerEvents: "none" }} zIndexRange={[5, 0]}>
          <div ref={label} className="glass px-2 py-0.5 text-[10px] tabular whitespace-nowrap" style={{ color: YELLOW }} />
        </Html>
      </group>
      <primitive object={line} onUpdate={onLayer1} />
      <primitive object={drop} onUpdate={onLayer1} />
    </>
  );
}

export function TcpDrag({ scene }: { scene: SceneMeta }) {
  const page = useBench((s) => s.page);
  const { camera, gl, controls } = useThree();
  const root = useRef<THREE.Group>(null);
  const [drag, setDragState] = useState<Drag | null>(null);
  const [pending, setPending] = useState<Record<string, THREE.Vector3>>({});
  const dragRef = useRef<Drag | null>(null);
  const setDrag = (d: Drag | null) => {
    dragRef.current = d;
    setDragState(d ? { ...d } : null);
  };

  // pointer -> ray in MuJoCo coords (z up)
  const rayAt = (clientX: number, clientY: number) => {
    const r = gl.domElement.getBoundingClientRect();
    const rc = new THREE.Raycaster();
    rc.setFromCamera(new THREE.Vector2(((clientX - r.left) / r.width) * 2 - 1, -((clientY - r.top) / r.height) * 2 + 1), camera);
    const inv = root.current!.matrixWorld.clone().invert();
    return rc.ray.applyMatrix4(inv);
  };
  const axisDir = (m: Mode) => AXES.find((a) => a.axis === m)?.dir ?? null;
  // drag plane: horizontal for "xy"; for an axis, the plane through the axis that faces the camera best
  const planeFor = (d: Drag, ray: THREE.Ray) => {
    const a = axisDir(modeOf(d));
    if (!a) return new THREE.Plane(new THREE.Vector3(0, 0, 1), -d.goal.z);
    let n = ray.direction.clone().sub(a.clone().multiplyScalar(ray.direction.dot(a)));
    if (n.lengthSq() < 1e-8) n = a.z ? new THREE.Vector3(1, 0, 0) : new THREE.Vector3(0, 0, 1);
    return new THREE.Plane().setFromNormalAndCoplanarPoint(n.normalize(), d.goal);
  };
  const hitFor = (d: Drag, ray: THREE.Ray) => ray.intersectPlane(d.plane, new THREE.Vector3());

  const onStart = (arm: string, e: ThreeEvent<PointerEvent>, mode: Mode) => {
    if (e.button !== 0) return;
    e.stopPropagation();
    const st = useBench.getState();
    const a = st.state?.arms[arm];
    if (!a || a.moving || st.running) return;
    const p0 = new THREE.Vector3(...a.tcp);
    const d: Drag = { arm, p0, goal: p0.clone(), mode, shift: e.shiftKey, base: p0.clone(), hit: null, plane: new THREE.Plane() };
    const ray = rayAt(e.clientX, e.clientY);
    d.plane = planeFor(d, ray);
    d.hit = hitFor(d, ray);
    setDrag(d);
  };

  useEffect(() => {
    if (!drag) return;
    const ctl = controls as unknown as { enabled: boolean } | null;
    if (ctl) ctl.enabled = false;
    const cursor = () => setDragCursor(dragRef.current && modeOf(dragRef.current) === "z" ? "ns-resize" : "grabbing");
    cursor();
    let last = { x: 0, y: 0 };
    const update = (clientX: number, clientY: number, shift: boolean) => {
      const d = dragRef.current;
      if (!d) return;
      last = { x: clientX, y: clientY };
      const ray = rayAt(clientX, clientY);
      if (d.mode === "xy" && shift !== d.shift) {
        // switching mode: restart the gesture from the current goal so nothing jumps
        d.shift = shift;
        d.base = d.goal.clone();
        d.plane = planeFor(d, ray);
        d.hit = hitFor(d, ray);
        cursor();
      }
      const hit = hitFor(d, ray);
      if (!hit || !d.hit) return;
      const delta = hit.sub(d.hit);
      const g = d.base.clone();
      const a = axisDir(modeOf(d));
      if (a) g.addScaledVector(a, delta.dot(a));
      else {
        g.x += delta.x;
        g.y += delta.y;
      }
      g.set(d.p0.x + snap(g.x - d.p0.x), d.p0.y + snap(g.y - d.p0.y), Math.max(0.003, d.p0.z + snap(g.z - d.p0.z)));
      d.goal.copy(g);
      setDragState({ ...d });
    };
    const move = (e: PointerEvent) => update(e.clientX, e.clientY, e.shiftKey);
    const key = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        e.stopImmediatePropagation();
        finish(false);
      } else if (e.key === "Shift") update(last.x, last.y, e.type === "keydown");
    };
    const finish = (commit: boolean) => {
      const d = dragRef.current;
      setDrag(null);
      if (!d || !commit || d.goal.distanceTo(d.p0) < MIN_MOVE) return;
      const goal = d.goal.clone();
      const delta = goal.clone().sub(d.p0);
      setPending((p) => ({ ...p, [d.arm]: goal }));
      const log = useBench.getState().addLog;
      const txt = `${d.arm} drag Δ ${[delta.x, delta.y, delta.z].map((v) => (v * 1000).toFixed(1)).join("/")} mm`;
      (async () => {
        try {
          try {
            await skill("move_relative", { arm: d.arm, dx: delta.x, dy: delta.y, dz: delta.z });
            log("ok", txt);
          } catch {
            // the straight line is blocked (or leaves the workspace): let the planner find a way, tool vertical
            const r = await skill<{ elapsed_s?: number }>("move_to", { arm: d.arm, xyz: [goal.x, goal.y, goal.z] });
            log("ok", `${txt} (planned move${r.elapsed_s != null ? `, ${r.elapsed_s}s` : ""})`);
          }
        } catch (err) {
          log("error", `${txt}: ${(err as Error).message}`);
        } finally {
          setPending((p) => {
            const n = { ...p };
            delete n[d.arm];
            return n;
          });
        }
      })();
    };
    const up = (e: PointerEvent) => {
      if (e.button === 0) finish(true);
      else finish(false); // right-click while dragging cancels
    };
    const blur = () => finish(false);
    window.addEventListener("pointermove", move);
    window.addEventListener("pointerup", up);
    window.addEventListener("keydown", key, true);
    window.addEventListener("keyup", key, true);
    window.addEventListener("blur", blur);
    return () => {
      window.removeEventListener("pointermove", move);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("keydown", key, true);
      window.removeEventListener("keyup", key, true);
      window.removeEventListener("blur", blur);
      if (ctl) ctl.enabled = true;
      setDragCursor(null);
    };
    // re-run only when a drag starts/ends, not on every goal update
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [drag?.arm]);

  useEffect(() => () => setHoverCursor(null), [page]);
  if (page !== "manual") return null;
  return (
    <group ref={root}>
      {scene.arms.map((a) => (
        <Handle key={a.name} arm={a.name} root={root} drag={drag} pending={pending[a.name] ?? null} onStart={onStart} />
      ))}
    </group>
  );
}
