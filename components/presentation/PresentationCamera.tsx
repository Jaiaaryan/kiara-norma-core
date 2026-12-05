"use client";
// Drives the main camera while the presentation is active (inside the R3F canvas).
import { useFrame, useThree } from "@react-three/fiber";
import { useEffect, useRef } from "react";
import * as THREE from "three";
import { venueToWorld, worldToThree } from "@/components/scene/venue/anchor";
import { type Shot, STEPS, usePresentation } from "@/lib/presentation";
import { getControls, VIEW_PRESETS } from "@/lib/view";

const DEFAULT_FOV = 38;
const ease = (k: number) => (k < 0.5 ? 4 * k * k * k : 1 - Math.pow(-2 * k + 2, 3) / 2);

function toThree(s: Shot, anchor: (typeof STEPS)[number]["anchor"]) {
  const w = (p: [number, number, number]) => worldToThree(s.frame === "venue" ? venueToWorld(p, anchor) : p);
  return { pos: w(s.pos), target: w(s.target) };
}

export function PresentationCamera() {
  const camera = useThree((s) => s.camera) as THREE.PerspectiveCamera;
  const fl = useRef({
    on: false,
    pos: null as THREE.Curve<THREE.Vector3> | null,
    tgt: null as THREE.Curve<THREE.Vector3> | null,
    fov0: DEFAULT_FOV,
    fov1: DEFAULT_FOV,
    t0: 0,
    dur: 1,
    look: new THREE.Vector3(),
  });

  useEffect(() => {
    const begin = () => {
      const s = usePresentation.getState();
      const def = STEPS[s.step];
      const pts = def.path.map((p) => toThree(p, def.anchor));
      const f = fl.current;
      const P = pts.map((p) => p.pos);
      const T = pts.map((p) => p.target);
      if (!s.cut) {
        // fly in from wherever the camera is
        P.unshift(camera.position.clone());
        T.unshift(f.on ? f.look.clone() : (getControls()?.target.clone() ?? new THREE.Vector3()));
      }
      if (P.length === 1) {
        P.push(P[0].clone());
        T.push(T[0].clone());
      }
      f.pos = new THREE.CatmullRomCurve3(P, false, "centripetal");
      f.tgt = new THREE.CatmullRomCurve3(T, false, "centripetal");
      f.fov0 = s.cut ? (def.path[0].fov ?? DEFAULT_FOV) : camera.fov;
      f.fov1 = def.path[def.path.length - 1].fov ?? DEFAULT_FOV;
      f.t0 = performance.now();
      f.dur = def.flightS * 1000;
      f.on = true;
    };
    const handBack = () => {
      const f = fl.current;
      if (!f.on) return;
      f.on = false;
      const c = getControls();
      camera.fov = DEFAULT_FOV;
      camera.updateProjectionMatrix();
      if (c) {
        c.target.copy(f.look);
        c.update();
      }
    };
    const st = usePresentation.getState();
    if (st.active && st.nav > 0) begin();
    return usePresentation.subscribe((s, p) => {
      if (s.active && s.nav !== p.nav) begin();
      if (!s.active && p.active) handBack();
    });
  }, [camera]);

  useFrame(() => {
    const f = fl.current;
    if (!f.on || !f.pos || !f.tgt) return;
    const now = performance.now();
    const k = Math.min(1, (now - f.t0) / f.dur);
    const e = ease(k);
    f.pos.getPoint(e, camera.position);
    f.tgt.getPoint(e, f.look);
    // slow breathing so a held shot never freezes
    const d = camera.position.distanceTo(f.look);
    const t = now / 1000;
    camera.position.x += Math.sin(t * 0.21) * d * 0.006;
    camera.position.y += Math.sin(t * 0.17 + 1.3) * d * 0.004;
    camera.lookAt(f.look);
    const fov = f.fov0 + (f.fov1 - f.fov0) * e;
    if (Math.abs(camera.fov - fov) > 1e-3) {
      camera.fov = fov;
      camera.updateProjectionMatrix();
    }
  });
  return null;
}

/** Where the camera ends when the presentation hands over (same as the iso view preset). */
export const HANDOVER = VIEW_PRESETS.iso;
