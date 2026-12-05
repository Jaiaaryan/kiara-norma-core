"use client";
// Presentation mode: the 2-minute story told inside the twin (camera flight + floating windows).
// CONTRACT (used by App / chrome components): `active` and `chrome`. Everything else belongs to the presentation.
import { create } from "zustand";
import { type AnchorName, useVenue, ZG, ZU, type V3 } from "@/components/scene/venue/anchor";
import { currentBench, switchBench } from "./bench";
import { resetLoop, startLoop, stopLoop, useLoop } from "./loop";

/** How much of the normal app UI stays visible while presenting:
 *  none  = cinema: scene + floating windows only
 *  panel = right panel + camera dock stay (live loop inside the story)
 *  full  = everything (hand-over to the live demo) */
export type PresentChrome = "none" | "panel" | "full";

/** Camera pose. frame "venue" = building coordinates (z up, see venue/anchor.ts), "bench" = MuJoCo world around the bench. */
export interface Shot {
  frame: "venue" | "bench";
  pos: V3;
  target: V3;
  fov?: number;
}

export interface PresentationStep {
  id: string;
  kicker: string; // window title
  sentence: string; // the one sentence. *stars* mark the accent words
  sub?: string;
  chrome: PresentChrome;
  anchor: AnchorName; // where the bench stands during this step
  cut?: boolean; // fade through black instead of flying in from the previous step
  path: Shot[]; // camera path, the flight ends on the last shot
  flightS: number;
  holdS: number; // autoplay: seconds on this step
  maxHoldS?: number; // loop step: wait for the loop up to this long
}

const E = ZG; // event room / hall floor
export const STEPS: PresentationStep[] = [
  {
    id: "thanks",
    kicker: "Thank you",
    sentence: "for this hackathon. Team *HardCoders*.",
    chrome: "none",
    anchor: "makerspace",
    cut: true,
    path: [
      { frame: "venue", pos: [16.2, -2.75, E + 2.55], target: [9.0, -9.6, E + 0.85], fov: 60 },
      { frame: "venue", pos: [15.4, -3.3, E + 2.4], target: [9.0, -9.6, E + 0.85], fov: 57 },
    ],
    flightS: 14,
    holdS: 12,
  },
  {
    id: "agents",
    kicker: "Software",
    sentence: "AI agents write our code *in minutes*.",
    chrome: "none",
    anchor: "makerspace",
    path: [
      { frame: "venue", pos: [11.0, -7.9, E + 1.75], target: [3.0, -8.6, E + 1.7], fov: 56 },
      { frame: "venue", pos: [5.6, -8.6, E + 1.8], target: [-1.0, -8.4, E + 2.6] },
      { frame: "venue", pos: [2.2, -8.7, E + 3.4], target: [-1.5, -6.0, ZU + 0.9] },
      { frame: "venue", pos: [0.9, -8.3, ZU + 1.95], target: [0.3, -2.5, ZU + 1.0] },
      { frame: "venue", pos: [0.7, -5.9, ZU + 1.9], target: [0, 0, 0.2], fov: 50 },
    ],
    flightS: 10,
    holdS: 12,
  },
  {
    id: "bottleneck",
    kicker: "Hardware",
    sentence: "The new bottleneck: *verifying it on real hardware*.",
    chrome: "none",
    anchor: "makerspace",
    path: [{ frame: "venue", pos: [1.1, -2.7, 0.85], target: [0, 0.1, 0.2], fov: 44 }],
    flightS: 5,
    holdS: 14,
  },
  {
    id: "loop",
    kicker: "Physical AI",
    sentence: "Physical AI *closes the loop*: ElRobots probe, cameras read, the agent fixes.",
    chrome: "panel",
    anchor: "makerspace",
    path: [{ frame: "bench", pos: [0.62, -1.5, 0.82], target: [-0.08, 0.02, -0.02], fov: 38 }],
    flightS: 4,
    holdS: 44,
    maxHoldS: 75,
  },
  {
    id: "goal",
    kicker: "Vision",
    sentence: "This is the *end goal*.",
    sub: "Every bench verifies its own hardware.",
    chrome: "none",
    anchor: "makerspace",
    path: [
      { frame: "venue", pos: [-0.6, -2.2, 1.0], target: [0.6, 0.2, 0.1], fov: 50 },
      { frame: "venue", pos: [-4.3, -2.2, 1.3], target: [0.8, 0.3, 0.05], fov: 54 },
    ],
    flightS: 6,
    holdS: 10,
  },
  {
    id: "rig",
    kicker: "Built this weekend",
    sentence: "What we built: *two arms, two probes, one multimeter*, cameras and AI.",
    chrome: "none",
    anchor: "eventroom",
    cut: true,
    path: [
      { frame: "bench", pos: [1.25, -2.3, 1.35], target: [0.3, 0.1, -0.3], fov: 46 },
      { frame: "bench", pos: [0.95, -1.75, 1.1], target: [0.3, 0.1, -0.3], fov: 44 },
    ],
    flightS: 10,
    holdS: 18,
  },
  {
    id: "demo",
    kicker: "Now",
    sentence: "*Live demo.*",
    sub: "Relay 1 should switch every second. Let the robots check.",
    chrome: "none",
    anchor: "eventroom",
    path: [{ frame: "bench", pos: [0.78, -1.02, 0.7], target: [0.1, 0.06, 0.04], fov: 38 }],
    flightS: 3,
    holdS: 10,
  },
];
export const LOOP_STEP = STEPS.findIndex((s) => s.id === "loop");
export const RIG_STEP = STEPS.findIndex((s) => s.id === "rig");
export const TOTAL_S = STEPS.reduce((n, s) => n + s.holdS, 0);

interface PresentationStore {
  active: boolean;
  step: number;
  chrome: PresentChrome;
  autoplay: boolean;
  fade: boolean; // black curtain (cuts)
  nav: number; // increments on every step change: the camera starts a new flight
  cut: boolean; // the current flight starts with a jump to the first shot
  startedAt: number;
  stepAt: number;
  set: (p: Partial<PresentationStore>) => void;
}

export const usePresentation = create<PresentationStore>((set) => ({
  active: false,
  step: 0,
  chrome: "full",
  autoplay: false,
  fade: false,
  nav: 0,
  cut: false,
  startedAt: 0,
  stepAt: 0,
  set: (p) => set(p),
}));

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let token = 0;

async function benchFor(anchor: AnchorName) {
  const venue = useVenue.getState();
  if (anchor === "eventroom") {
    stopLoop();
    const ok = await Promise.race([switchBench("hackathon"), sleep(5000).then(() => false)]);
    venue.setAnchor(ok ? null : "eventroom"); // without the hackathon profile the lab bench is shown in the event room
  } else {
    if (currentBench() === "hackathon") await Promise.race([switchBench("lab"), sleep(5000)]);
    venue.setAnchor(null);
  }
}

/** Go to a step: side effects (loop, bench profile, venue anchor), then the camera flight. */
export async function goToStep(i: number): Promise<void> {
  const S = usePresentation.getState();
  if (!S.active || i < 0 || i >= STEPS.length) return;
  const my = ++token;
  const from = S.nav === 0 ? -1 : S.step;
  const def = STEPS[i];
  const cut = from < 0 || Boolean(def.cut) || i !== from + 1 || STEPS[from].anchor !== def.anchor; // only "next" flies
  if (cut) {
    S.set({ fade: true });
    await sleep(430);
    if (my !== token) return;
  }
  if (i < LOOP_STEP || i >= RIG_STEP) {
    stopLoop();
    if (useLoop.getState().iterations.length && i < LOOP_STEP) await resetLoop();
  }
  const anchorNow = useVenue.getState().override ?? (currentBench() === "hackathon" ? "eventroom" : "makerspace");
  if (anchorNow !== def.anchor || (def.anchor === "makerspace" && currentBench() === "hackathon")) await benchFor(def.anchor);
  if (my !== token) return;
  if (i === LOOP_STEP) {
    await resetLoop();
    void startLoop({ demo: true });
  }
  usePresentation.setState((s) => ({ step: i, chrome: def.chrome, nav: s.nav + 1, cut, stepAt: Date.now() }));
  if (cut) {
    await sleep(160);
    if (my === token) usePresentation.setState({ fade: false });
  }
}

export function nextStep(): void {
  const s = usePresentation.getState();
  if (!s.active) return;
  if (s.step >= STEPS.length - 1) stopPresentation();
  else void goToStep(s.step + 1);
}
export function prevStep(): void {
  const s = usePresentation.getState();
  if (s.active && s.step > 0) void goToStep(s.step - 1);
}

export function startPresentation(opts: { autoplay?: boolean } = {}): void {
  usePresentation.setState({ active: true, step: 0, chrome: "none", nav: 0, fade: true, startedAt: Date.now(), stepAt: Date.now(), autoplay: Boolean(opts.autoplay) });
  void goToStep(0);
}
/** Leave the presentation. The app keeps the bench it is on; the camera goes back to the orbit controls. */
export function stopPresentation(): void {
  token++;
  const venue = useVenue.getState();
  // a forced event-room anchor only makes sense while presenting (the bench profile decides otherwise)
  if (venue.override && currentBench() !== "hackathon") venue.setAnchor(null);
  usePresentation.setState({ active: false, chrome: "full", fade: false, autoplay: false });
}
export function restartPresentation(): void {
  const a = usePresentation.getState().autoplay;
  usePresentation.setState({ startedAt: Date.now() });
  void goToStep(0).then(() => usePresentation.setState({ autoplay: a }));
}

/** For the app chrome: is this part of the normal UI visible right now? (rail = left rail, cams = camera dock, bottom = bottom bar) */
export type ChromePart = "rail" | "panel" | "cams" | "bottom" | "viewbar";
export function useChrome(part: ChromePart): boolean {
  const active = usePresentation((s) => s.active);
  const chrome = usePresentation((s) => s.chrome);
  if (!active || chrome === "full") return true;
  return chrome === "panel" && (part === "panel" || part === "cams");
}

if (typeof window !== "undefined") Object.assign(window, { __presentation: usePresentation }); // debug handle
