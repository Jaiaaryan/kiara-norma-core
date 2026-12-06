"use client";
// Drives the main camera while the presentation is active (inside the R3F canvas).
// Flights: centripetal Catmull-Rom through the step's shots at constant camera speed (arc length), eased in/out.
// After a flight the camera keeps a slow orbit so a held shot never freezes. Dragging or scrolling hands the
// camera to OrbitControls ("free"); resume flies back from there.
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef } from "react";
import * as THREE from "three";
import { anchorFor, useVenue, venueToWorld, worldToThree, type V3 } from "@/components/scene/venue/anchor";
import { setAnchorProbe, type Shot, STEPS, usePresentation } from "@/lib/presentation";
import { useBench } from "@/lib/store";
import { getControls } from "@/lib/view";

const DEFAULT_FOV = 38;
const smoother = (k: number) => k * k * k * (k * (k * 6 - 15) + 10); // zero velocity + acceleration at both ends
const easeOut = (k: number) => 1 - Math.pow(1 - k, 3); // used when the camera is already moving
const easeInOutSine = (k: number) => 0.5 - Math.cos(Math.PI * k) / 2; // gentle start/stop for slow orbits
const DRIFT = 0.018; // rad/s about the look-at point once the shot has landed

const anchorNow = () => anchorFor(useBench.getState().scene?.bench?.id, useVenue.getState().override);

function toThree(s: Shot) {
  const b = useBench.getState().scene?.board.pose.pos ?? [0, 0, 0];
  const w = (p: V3): V3 =>
    s.frame === "venue" ? venueToWorld(p, anchorNow()) : s.frame === "board" ? [p[0] + b[0], p[1] + b[1], p[2]] : p;
  return { pos: worldToThree(w(s.pos)), target: worldToThree(w(s.target)) };
}

interface Flight {
  on: boolean;
  pos: THREE.CatmullRomCurve3 | null;
  tgt: THREE.CatmullRomCurve3 | null;
  ease: (k: number) => number;
  fov0: number;
  fov1: number;
  t0: number;
  dur: number;
  look: THREE.Vector3;
  arrived: number; // performance.now() when the flight ended, 0 while flying
  driftV: number;
  last: number;
  step: number;
}

type Grabbable = THREE.EventDispatcher<{ start: object }>;
const grab = () => {
  const s = usePresentation.getState();
  if (s.active && !s.free && !s.fade) usePresentation.setState({ free: true });
};

export function PresentationCamera() {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const fl = useRef<Flight>({
    on: false, pos: null, tgt: null, ease: smoother, fov0: DEFAULT_FOV, fov1: DEFAULT_FOV,
    t0: 0, dur: 1, look: new THREE.Vector3(), arrived: 0, driftV: 0, last: 0, step: -1,
  });

  useEffect(() => {
    setAnchorProbe(() => anchorNow() === "makerspace");
    const begin = () => {
      const s = usePresentation.getState();
      const def = STEPS[s.step];
      const f = fl.current;
      const pts = def.path.map(toThree);
      const P = pts.map((p) => p.pos);
      const T = pts.map((p) => p.target);
      const moving = f.on && !f.arrived; // interrupted mid-flight: keep the momentum
      const resume = !s.cut && !f.on && f.step === s.step; // came back from the free camera to the same shot
      f.step = s.step;
      if (!s.cut) {
        P.unshift(camera.position.clone());
        T.unshift(f.on ? f.look.clone() : (getControls()?.target.clone() ?? f.look.clone()));
        // a single far hop: one intermediate point lifted a little, so the camera arcs instead of sliding
        if (P.length === 2 && P[0].distanceTo(P[1]) > 0.4) {
          const mid = P[0].clone().lerp(P[1], 0.5);
          mid.y += P[0].distanceTo(P[1]) * 0.12;
          P.splice(1, 0, mid);
          T.splice(1, 0, T[0].clone().lerp(T[1], 0.5));
        }
      }
      if (P.length === 1) {
        P.push(P[0].clone());
        T.push(T[0].clone());
      }
      f.pos = new THREE.CatmullRomCurve3(P, false, "centripetal");
      f.tgt = new THREE.CatmullRomCurve3(T, false, "centripetal");
      f.pos.arcLengthDivisions = 400;
      f.ease = moving ? easeOut : def.linear ? easeInOutSine : smoother;
      f.fov0 = s.cut ? (def.path[0].fov ?? DEFAULT_FOV) : camera.fov;
      f.fov1 = def.path[def.path.length - 1].fov ?? DEFAULT_FOV;
      const dist = P[0].distanceTo(P[P.length - 1]);
      f.dur = 1000 * (resume && !def.linear ? THREE.MathUtils.clamp(1.4 + dist * 0.9, 1.6, 4.5) : def.flightS);
      f.t0 = performance.now();
      f.arrived = 0;
      f.driftV = 0;
      f.on = true;
    };
    const handBack = () => {
      const f = fl.current;
      if (!f.on) return;
      f.on = false;
      camera.fov = DEFAULT_FOV;
      camera.updateProjectionMatrix();
    };
    const st = usePresentation.getState();
    if (st.active && st.nav > 0) begin();
    const off = usePresentation.subscribe((s, p) => {
      if (s.active && s.nav !== p.nav) begin();
      if (s.free && !p.free) fl.current.on = false; // OrbitControls has the camera now
      if (!s.active && p.active) handBack();
    });
    return () => {
      off();
      grabbed.current?.removeEventListener("start", grab);
      grabbed.current = null;
    };
  }, [camera]);
  // the viewer grabs the camera (drag / wheel / touch): only user input fires "start"
  const grabbed = useRef<Grabbable | null>(null);

  useFrame(() => {
    const ctl = getControls() as unknown as Grabbable | null;
    if (ctl && grabbed.current !== ctl) {
      grabbed.current?.removeEventListener("start", grab);
      ctl.addEventListener("start", grab);
      grabbed.current = ctl;
    }
    const f = fl.current;
    if (!f.on || !f.pos || !f.tgt) return;
    const now = performance.now();
    const dt = Math.min(0.05, (now - (f.last || now)) / 1000);
    f.last = now;
    const k = Math.min(1, (now - f.t0) / f.dur);
    const e = f.ease(k);
    // constant camera speed along the path, target keeps its correspondence to the camera's control points
    const t = f.pos.getLength() > 1e-4 ? f.pos.getUtoTmapping(e, 0) : e;
    f.pos.getPoint(t, camera.position);
    f.tgt.getPoint(t, f.look);
    if (k >= 1) {
      if (!f.arrived) f.arrived = now;
      f.driftV = Math.min(1, f.driftV + dt / 2.5); // ease the orbit in over 2.5 s
      const ang = DRIFT * ((now - f.arrived) / 1000) * f.driftV;
      const off = camera.position.clone().sub(f.look).applyAxisAngle(THREE.Object3D.DEFAULT_UP, ang);
      camera.position.copy(f.look).add(off);
    }
    camera.lookAt(f.look);
    const c = getControls();
    if (c) c.target.copy(f.look); // a grab orbits around what the shot looks at
    const fov = f.fov0 + (f.fov1 - f.fov0) * e;
    if (Math.abs(camera.fov - fov) > 1e-3) {
      camera.fov = fov;
      camera.updateProjectionMatrix();
    }
  });
  return null;
}
