"use client";
// Main-view camera presets (three coords: x right, y up, z towards the viewer = MuJoCo -y).
import type * as THREE from "three";

export const VIEW_PRESETS = {
  iso: { pos: [0.78, 0.7, 1.02], target: [0.1, 0.04, -0.06] },
  front: { pos: [0, 0.42, 0.82], target: [0, 0.08, 0.0] },
  top: { pos: [0, 0.75, 0.12], target: [0, 0.0, 0.08] },
  board: { pos: [0.0, 0.26, 0.32], target: [0, 0.0, 0.09] },
  cell: { pos: [1.35, 0.95, 1.7], target: [0, 0.15, -0.05] },
  lab: { pos: [3.01, 1.02, 3.28], target: [-2.5, 0.40, 1.73] },
} satisfies Record<string, { pos: [number, number, number]; target: [number, number, number] }>;
export type ViewName = keyof typeof VIEW_PRESETS;

interface ControlsLike {
  object: THREE.Camera;
  target: THREE.Vector3;
  update: () => void;
}
let controls: ControlsLike | null = null;
export const registerControls = (c: ControlsLike | null) => {
  controls = c;
  if (typeof window !== "undefined") Object.assign(window, { __controls: c }); // debug handle (screenshots)
};

export const getControls = () => controls;

export function setView(name: ViewName) {
  const c = controls;
  if (!c) return;
  const p = VIEW_PRESETS[name];
  const cam = c.object;
  const from = cam.position.clone();
  const fromT = c.target.clone();
  const to = from.clone().set(p.pos[0], p.pos[1], p.pos[2]);
  const toT = fromT.clone().set(p.target[0], p.target[1], p.target[2]);
  const t0 = performance.now();
  const step = () => {
    const k = Math.min(1, (performance.now() - t0) / 650);
    const e = 1 - Math.pow(1 - k, 4);
    cam.position.lerpVectors(from, to, e);
    c.target.lerpVectors(fromT, toT, e);
    c.update();
    if (k < 1) requestAnimationFrame(step);
  };
  step();
}
