"use client";
// Pitch walkthrough at /present (own tab). Arrow keys step through it; drag/scroll frees the camera, R resumes.
// Hard-coded: it plays recordings of the lab bench (public/presentation/*.json, made by tools/make_presentation.py)
// and never talks to the sim server. The live twin (/) is the real thing: AI, skills, simulation.
import { create } from "zustand";
import { VESTIBULE_X, VESTIBULE_Y, X_ER, ZU, type V3 } from "@/components/scene/venue/anchor";
import { poses } from "./sim";
import { useBench } from "./store";
import type { SceneMeta, SimState } from "./types";

/** Camera pose. frame "venue" = building coordinates (z up, see venue/anchor.ts), "bench" = MuJoCo world,
 *  "board" = MuJoCo axes with the origin under the board centre (works on every bench profile). */
export interface Shot {
  frame: "venue" | "bench" | "board";
  pos: V3;
  target: V3;
  fov?: number;
}

export interface PresentationStep {
  id: string;
  kicker?: string;
  title: string; // *stars* mark the accent words
  sub?: string;
  path: Shot[]; // camera path, the flight ends on the last shot
  flightS: number;
  cut?: boolean; // fade through black instead of flying in
  cutAwayFromLab?: boolean; // the flight only makes sense when the bench stands in the maker space
  linear?: boolean; // constant speed (slow orbits) instead of ease in/out
  showcase?: boolean;
}

/** Board montage: each board lands on the fixture at a random pose and the arms put the probes on the pins of its
 *  test (black on GND, red on the signal). Recorded with the twin's own planner: tools/make_presentation.py. */
export const SHOWCASE: { board: string; name: string; test: string }[] = [
  { board: "mcu_devboard", name: "Arduino Uno", test: "Blink: LED pin D13 toggles at *1 Hz*" },
  { board: "pico_board", name: "Raspberry Pi Pico", test: "PWM on GP15: *1 kHz, 50 %* duty" },
  { board: "power_board", name: "12 V buck converter", test: "Regulation: *5 V out* under load" },
  { board: "automation_hat", name: "Automation HAT + Pi Zero", test: "Relay *switches* on command" },
];
export const SHOWCASE_PLAY_MS = 3800; // the recorded arm motion, squeezed to this length
export const SHOWCASE_MS = SHOWCASE_PLAY_MS + 1300; // + a moment with both probes on the pins

const EYE = ZU + 1.64;
export const STEPS: PresentationStep[] = [
  {
    id: "title",
    title: "*HardCoders*",
    sub: "Vibe Coding for Hardware Projects",
    cut: true,
    path: [
      { frame: "venue", pos: [15.65, -4.06, EYE], target: [6.9, -6.83, ZU + 0.80], fov: 52 },
      { frame: "venue", pos: [13.95, VESTIBULE_Y, EYE], target: [6.1, -6.7, ZU + 0.98], fov: 52 },
    ],
    flightS: 7,
    linear: true,
  },
  {
    id: "situation",
    kicker: "Situation",
    title: "AI agents write code *in minutes*, from a prompt.",
    path: [
      { frame: "venue", pos: [9.0, VESTIBULE_Y, EYE], target: [X_ER, -5.4, ZU + 1.2], fov: 51 },
      { frame: "venue", pos: [X_ER + 0.55, VESTIBULE_Y, EYE], target: [VESTIBULE_X - 1.5, VESTIBULE_Y, ZU + 1.25] },
      { frame: "venue", pos: [VESTIBULE_X - 0.35, VESTIBULE_Y, EYE], target: [-2.3, -3.0, ZU + 1.13] },
      { frame: "venue", pos: [2.25, -2.97, EYE], target: [-2.75, -1.65, ZU + 1.15], fov: 50 },
    ],
    flightS: 8,
  },
  {
    id: "problem",
    kicker: "Problem",
    title: "Testing that code on *hardware* still takes time, and a human with *hands*.",
    cutAwayFromLab: true,
    path: [
      { frame: "board", pos: [1.1, -1.75, 0.9], target: [0, 0, 0.2], fov: 46 },
      { frame: "board", pos: [0.62, -0.95, 0.5], target: [0, 0.02, 0.1], fov: 42 },
    ],
    flightS: 6,
  },
  {
    id: "solution",
    kicker: "Solution",
    title: "AI agents *write the hardware tests*, and robots *run them*.",
    path: [
      { frame: "board", pos: [-0.32, -0.66, 0.42], target: [0, 0.03, 0.09], fov: 41 },
    ],
    flightS: 4,
  },
  {
    id: "boards",
    kicker: "Any board, any test",
    title: "",
    showcase: true,
    path: [
      { frame: "board", pos: [-0.2, -0.27, 0.27], target: [0, 0, 0.012], fov: 36 },
      { frame: "board", pos: [0, -0.31, 0.29], target: [0, 0, 0.012], fov: 36 },
      { frame: "board", pos: [0.2, -0.27, 0.27], target: [0, 0, 0.012], fov: 36 },
    ],
    flightS: (SHOWCASE.length * SHOWCASE_MS) / 1000 + 1.5,
    linear: true,
  },
  {
    id: "twin",
    kicker: "Live",
    title: "Now: the *digital twin*.",
    path: [{ frame: "board", pos: [1.05, -1.45, 0.82], target: [0, 0.05, 0.12], fov: 42 }],
    flightS: 3.5,
  },
];
const LAST = STEPS.length - 1;

interface PresentationStore {
  active: boolean;
  step: number;
  nav: number; // increments on every flight start (step change or resume)
  cut: boolean;
  fade: boolean; // black curtain during cuts
  free: boolean; // the viewer took the camera (drag / scroll)
  board: number; // showcase index
  clips: Record<string, Clip>;
  error: string | null;
}

export const usePresentation = create<PresentationStore>(() => ({
  active: false,
  step: 0,
  nav: 0,
  cut: false,
  fade: false,
  free: false,
  board: 0,
  clips: {},
  error: null,
}));

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
let token = 0;

async function goToStep(i: number, forceCut = false) {
  const st = usePresentation.getState();
  if (!st.active || !STEPS[i]) return;
  const my = ++token;
  const def = STEPS[i];
  const lab = isLabAnchor();
  const cut = forceCut || st.nav === 0 || Boolean(def.cut) || (def.cutAwayFromLab && !lab) || Math.abs(i - st.step) > 1;
  if (cut) {
    usePresentation.setState({ fade: true });
    await sleep(430);
    if (my !== token) return;
  }
  usePresentation.setState((s) => ({ step: i, nav: s.nav + 1, cut, free: false, board: 0 }));
  if (cut) {
    await sleep(160);
    if (my !== token) return;
    usePresentation.setState({ fade: false });
  }
}

/** Set by the camera (it knows the venue anchor); default: the lab bench in the maker space. */
let isLabAnchor = () => true;
export const setAnchorProbe = (f: () => boolean) => (isLabAnchor = f);

export function nextStep() {
  const { active, step, fade, board } = usePresentation.getState();
  if (!active || fade) return;
  if (STEPS[step].showcase && board < SHOWCASE.length - 1) {
    usePresentation.setState({ board: board + 1 });
    return;
  }
  if (step < LAST) void goToStep(step + 1);
  else finishPresentation();
}

export function prevStep() {
  const { step, fade } = usePresentation.getState();
  if (!fade && step > 0) void goToStep(step - 1);
}

/** Fly back from wherever the viewer moved the camera to the current shot. */
export function resumeCamera() {
  const { active, free, fade } = usePresentation.getState();
  if (!active || !free || fade) return;
  usePresentation.setState((s) => ({ free: false, cut: false, nav: s.nav + 1 }));
}

export function startPresentation() {
  usePresentation.setState({ active: true, step: 0, nav: 0, fade: true, free: false, board: 0, error: null });
  void goToStep(0);
}

// ------------------------------------------------------------------ recordings (public/presentation/<name>.json)

/** One recording: scene meta + sim state + body pose frames (same layout as the sim's binary pose stream). */
export interface Clip {
  name: string;
  scene: SceneMeta;
  state: SimState;
  nbody: number;
  frames: Float32Array[]; // xpos (nbody*3) + xquat (nbody*4) per frame
}

const CLIP_NAMES = ["lab", ...SHOWCASE.map((s) => s.board)];

async function loadClip(name: string): Promise<Clip> {
  const r = await fetch(`/presentation/${name}.json`);
  if (!r.ok) throw new Error(`${name}: ${r.status}`);
  const d = (await r.json()) as { scene: SceneMeta; state: SimState; nbody: number; frames: string };
  const bin = Uint8Array.from(atob(d.frames), (c) => c.charCodeAt(0));
  const all = new Float32Array(bin.buffer);
  const per = 3 + d.nbody * 7;
  const frames: Float32Array[] = [];
  for (let i = 0; i + per <= all.length; i += per) frames.push(all.subarray(i + 3, i + per));
  return { name, scene: d.scene, state: d.state, nbody: d.nbody, frames };
}

/** Load every recording (the twin can only render once the lab scene is in). */
export async function loadPresentation(): Promise<boolean> {
  try {
    const clips = await Promise.all(CLIP_NAMES.map(loadClip));
    usePresentation.setState({ clips: Object.fromEntries(clips.map((c) => [c.name, c])) });
    return true;
  } catch (e) {
    usePresentation.setState({ error: `presentation recordings missing (${e instanceof Error ? e.message : e})` });
    return false;
  }
}

let playing: { clip: Clip; t0: number; dur: number } | null = null;
let raf = 0;

function writePoses(clip: Clip, k: number) {
  const n = clip.nbody;
  const F = clip.frames;
  const x = Math.max(0, Math.min(1, k)) * (F.length - 1);
  const i = Math.min(F.length - 1, Math.floor(x));
  const j = Math.min(F.length - 1, i + 1);
  const u = x - i;
  const a = F[i], b = F[j];
  if (poses.nbody !== n) {
    poses.xpos = new Float32Array(n * 3);
    poses.xquat = new Float32Array(n * 4);
    poses.nbody = n;
  }
  for (let q = 0; q < n * 3; q++) poses.xpos[q] = a[q] + (b[q] - a[q]) * u;
  // quaternions: nlerp on the short arc (neighbouring frames are close)
  for (let q = 0; q < n; q++) {
    const o = n * 3 + q * 4;
    const s = a[o] * b[o] + a[o + 1] * b[o + 1] + a[o + 2] * b[o + 2] + a[o + 3] * b[o + 3] < 0 ? -1 : 1;
    let w = 0;
    for (let c = 0; c < 4; c++) w += (poses.xquat[q * 4 + c] = a[o + c] + (s * b[o + c] - a[o + c]) * u) ** 2;
    w = Math.sqrt(w) || 1;
    for (let c = 0; c < 4; c++) poses.xquat[q * 4 + c] /= w;
  }
  poses.version = clip.scene ? 1 : 0;
  poses.stamp = performance.now();
}

function tick() {
  raf = 0;
  if (!playing) return;
  const k = (performance.now() - playing.t0) / playing.dur;
  writePoses(playing.clip, k);
  if (k < 1) raf = requestAnimationFrame(tick);
  else playing = null;
}

/** Show a recording: its scene (bench + board) and its arm motion, played from the start. */
function showClip(name: string) {
  const clip = usePresentation.getState().clips[name];
  if (!clip) return;
  const b = useBench.getState();
  if (b.scene !== clip.scene) {
    useBench.setState((s) => ({ scene: clip.scene, sceneVersion: s.sceneVersion + 1, state: clip.state, connected: true }));
  }
  playing = { clip, t0: performance.now(), dur: clip.frames.length > 1 ? SHOWCASE_PLAY_MS : 1 };
  writePoses(clip, 0);
  if (!raf) raf = requestAnimationFrame(tick);
}

const clipFor = (s: PresentationStore) => (STEPS[s.step]?.showcase ? SHOWCASE[s.board].board : "lab");
usePresentation.subscribe((s, p) => {
  if (!s.active) return;
  if (clipFor(s) !== clipFor(p) || !p.active) showClip(clipFor(s));
});

export function stopPresentation() {
  token++;
  usePresentation.setState({ active: false, fade: false, free: false });
}

/** End of the pitch: this tab becomes the live twin. */
export function finishPresentation() {
  stopPresentation();
  window.location.assign("/");
}

if (typeof window !== "undefined") Object.assign(window, { __presentation: usePresentation });
