"use client";
// Arrow-key walkthrough inside the twin, followed by the physical bench controls.
import { create } from "zustand";
import { type AnchorName, useVenue, VESTIBULE_X, VESTIBULE_Y, X_ER, ZU, type V3 } from "@/components/scene/venue/anchor";
import { currentBench, switchBench } from "./bench";
import { resetLoop, startLoop, stopLoop, useLoop } from "./loop";
import { useBench } from "./store";

/** Camera pose. frame "venue" = building coordinates (z up, see venue/anchor.ts), "bench" = MuJoCo world around the bench. */
export interface Shot {
  frame: "venue" | "bench";
  pos: V3;
  target: V3;
  fov?: number;
}

export interface PresentationStep {
  id: string;
  sentence: string; // the one sentence. *stars* mark the accent words
  anchor: AnchorName; // where the bench stands during this step
  cut?: boolean; // fade through black instead of flying in from the previous step
  path: Shot[]; // camera path, the flight ends on the last shot
  flightS: number;
}

const EYE = ZU + 1.64;
export const STEPS: PresentationStep[] = [
  {
    id: "thanks",
    sentence: "*Thank you*, ka-ignite.",
    anchor: "makerspace",
    cut: true,
    path: [
      { frame: "venue", pos: [15.65, -4.06, EYE], target: [6.9, -6.83, ZU + 0.80], fov: 52 },
      { frame: "venue", pos: [13.95, VESTIBULE_Y, EYE], target: [6.1, -6.7, ZU + 0.98], fov: 52 },
    ],
    flightS: 5,
  },
  {
    id: "agents",
    sentence: "Agents write code *in minutes*.",
    anchor: "makerspace",
    path: [
      { frame: "venue", pos: [9.0, VESTIBULE_Y, EYE], target: [X_ER, -5.4, ZU + 1.2], fov: 51 },
      { frame: "venue", pos: [X_ER + 0.55, VESTIBULE_Y, EYE], target: [VESTIBULE_X - 1.5, VESTIBULE_Y, ZU + 1.25] },
      { frame: "venue", pos: [VESTIBULE_X - 0.35, VESTIBULE_Y, EYE], target: [-2.3, -3.0, ZU + 1.13] },
      { frame: "venue", pos: [2.25, -2.97, EYE], target: [-2.75, -1.65, ZU + 1.15] },
      { frame: "venue", pos: [0.7, -2.15, EYE], target: [0, 0, 0.23], fov: 49 },
    ],
    flightS: 10,
  },
  {
    id: "bottleneck",
    sentence: "*Testing hardware* still takes hands.",
    anchor: "makerspace",
    path: [{ frame: "venue", pos: [1.04, -1.8, 0.85], target: [0, 0.1, 0.2], fov: 44 }],
    flightS: 5,
  },
  {
    id: "goal",
    sentence: "Let agents *verify what they build*.",
    anchor: "makerspace",
    path: [{ frame: "bench", pos: [0.31, -0.79, 0.59], target: [0, -0.015, 0.09], fov: 43 }],
    flightS: 5,
  },
  {
    id: "loop",
    sentence: "Probe. *Repair.* Verify.",
    anchor: "makerspace",
    path: [{ frame: "bench", pos: [0.16, -0.61, 0.44], target: [0, -0.012, 0.11], fov: 41 }],
    flightS: 2,
  },
];
const LOOP_STEP = STEPS.length - 1;

interface PresentationStore {
  active: boolean;
  step: number;
  fade: boolean; // black curtain during cuts
  nav: number; // increments on each step change so the camera starts a new flight
  cut: boolean;
  openingRig: boolean;
  rigReady: boolean;
  error: string | null;
}

export const usePresentation = create<PresentationStore>(() => ({
  active: false,
  step: 0,
  fade: false,
  nav: 0,
  cut: false,
  openingRig: false,
  rigReady: false,
  error: null,
}));

const sleep = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms));
let token = 0;
let simulation: Promise<void> | undefined;

async function handoffToRig() {
  const { active, step, openingRig } = usePresentation.getState();
  const loop = useLoop.getState();
  if (!active || step !== LOOP_STEP || openingRig || loop.running || loop.phase !== "done") return;
  const my = token;
  usePresentation.setState({ openingRig: true, error: null });
  const ready = await switchBench("hackathon");
  if (my !== token) return;
  if (!ready) {
    usePresentation.setState({ openingRig: false, error: "Could not open the hackathon rig." });
    return;
  }
  useVenue.getState().setAnchor(null);
  resetLoop();
  useBench.setState({ page: "loop" });
  usePresentation.setState({ active: false, openingRig: false, rigReady: true });
}

async function goToStep(i: number) {
  const { active, fade, step, nav, openingRig } = usePresentation.getState();
  if (!active || (nav > 0 && fade) || openingRig || useBench.getState().benchSwitching || !STEPS[i]) return;
  const my = ++token;
  const def = STEPS[i];
  const cut = nav === 0 || Boolean(def.cut) || i !== step + 1;
  usePresentation.setState({ fade: cut, error: null });
  if (cut) {
    await sleep(430);
    if (my !== token) return;
  }
  if (step === LOOP_STEP) stopLoop();
  if (currentBench() !== "lab" || i === LOOP_STEP) {
    await simulation;
    if (my !== token) return;
  }
  if (currentBench() !== "lab") {
    const ready = await switchBench("lab");
    if (my !== token) return;
    if (!ready) {
      usePresentation.setState({ fade: false, error: "Could not open the lab simulation." });
      return;
    }
  }
  useVenue.getState().setAnchor(null);
  usePresentation.setState({ step: i, nav: nav + 1, cut });
  if (cut) {
    await sleep(160);
    if (my !== token) return;
    usePresentation.setState({ fade: false });
  }
  if (i === LOOP_STEP) {
    resetLoop();
    const run = (async () => {
      // Let the camera settle on both probe tips before starting the placement sequence.
      if (!cut) await sleep(def.flightS * 1000);
      if (my !== token) return;
      const moved = useBench.getState().scene?.board.nudged;
      await startLoop({ demo: !moved, resetDemo: true });
    })();
    simulation = run;
    try {
      await run;
    } finally {
      if (simulation === run) simulation = undefined;
    }
  }
}

export function nextStep() {
  const { active, step, nav, fade, openingRig } = usePresentation.getState();
  if (!active || fade || openingRig) return;
  if (nav === 0) void goToStep(0);
  else if (step < LOOP_STEP) void goToStep(step + 1);
  else if (useLoop.getState().phase === "done") void handoffToRig();
  else if (!simulation && !useLoop.getState().running) void goToStep(step);
}

export function prevStep() {
  const { step } = usePresentation.getState();
  if (step > 0) void goToStep(step - 1);
}

export function startPresentation() {
  const bench = useBench.getState();
  if (!bench.connected || !bench.scene || bench.state?.mode !== "sim" || bench.running || bench.benchSwitching || useLoop.getState().running) return;
  usePresentation.setState({ active: true, step: 0, nav: 0, fade: true, openingRig: false, rigReady: false, error: null });
  void goToStep(0);
}

export function stopPresentation() {
  token++;
  stopLoop();
  useVenue.getState().setAnchor(null);
  usePresentation.setState({ active: false, fade: false, openingRig: false });
}

if (typeof window !== "undefined") Object.assign(window, { __presentation: usePresentation });
