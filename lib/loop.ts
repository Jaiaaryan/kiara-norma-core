"use client";
// Agent loop: code -> deploy -> probe -> measure -> judge -> (fix -> deploy -> measure ...) until the hardware agrees with the spec.
// CONTRACT: the store shape and the exported function signatures are shared by the Loop panel, the HUD and the presentation.
// PLACEHOLDER LOGIC: startLoop() below plays a scripted fake run (no robot, no sim calls) so the UI can be built against it.
//                    The real implementation replaces the function bodies, not the shapes.
import { create } from "zustand";
import type { Timeline } from "./plan";

export type LoopPhase =
  | "idle"
  | "deploy" // program goes onto the board (sim: interpreter, real: ssh / operator)
  | "plan" // test generated from spec + firmware + board doc
  | "probe" // locate board + points, black on GND, red on the signal, contact verified
  | "measure" // DMM timeline (instrument API or camera)
  | "judge" // measured vs. spec
  | "fix" // coding agent reads the measurement and patches the program
  | "done" // spec met
  | "failed" // gave up (max iterations / error)
  | "stopped";

/** Order of the phases inside one iteration (for steppers). "fix" only happens after a failed judge. */
export const LOOP_PHASES: { id: LoopPhase; label: string; hint: string }[] = [
  { id: "deploy", label: "Deploy", hint: "program onto the Pi" },
  { id: "plan", label: "Plan", hint: "test from spec + code" },
  { id: "probe", label: "Probe", hint: "black on GND, red on signal" },
  { id: "measure", label: "Measure", hint: "DMM over time" },
  { id: "judge", label: "Judge", hint: "measured vs. spec" },
  { id: "fix", label: "Fix", hint: "agent patches the code" },
];

export interface LoopCheck {
  quantity: string; // toggle_interval, vmax, ...
  label: string; // "Toggle interval"
  measured: number | null;
  unit: string;
  expected: string; // "1.0 s (0.85 – 1.15)"
  pass: boolean | null;
}

export interface LoopIteration {
  n: number; // 1-based
  version: number; // firmware version on the board (sim: /api/dut version)
  name: string; // relay_blink.py
  code: string; // source deployed in this iteration
  prevCode: string | null; // previous source (diff view); null for the first
  author: "vibe" | "agent"; // v1 was vibe-coded, later versions come from the fixing agent
  changeSummary: string; // what the agent changed ("" for the first)
  deployed: "sim" | "ssh" | "operator" | null;
  timeline: Timeline | null;
  checks: LoopCheck[];
  verdict: "pass" | "fail" | "error" | null; // null = still running
  measuredText: string; // "switches every 2.0 s"
  expectedText: string; // "every 1.0 s"
  diagnosis: string; // agent's explanation of the failure ("" when passing / not judged yet)
  startedAt: number;
  endedAt: number | null;
}

interface LoopStore {
  phase: LoopPhase;
  running: boolean;
  demo: boolean; // presentation mode: sim ground truth + instrument API (fast, no AI vision), same loop otherwise
  task: string; // what the coding agent was asked to build
  spec: string; // plain-language spec the hardware must meet
  iterations: LoopIteration[];
  maxIterations: number;
  message: string; // one-line live status for the HUD
  error: string | null;
  set: (p: Partial<LoopStore>) => void;
}

export const useLoop = create<LoopStore>((set) => ({
  phase: "idle",
  running: false,
  demo: false,
  task: "Blink relay 1 on the Automation HAT: switch it once per second.",
  spec: "Relay 1 switches every 1.0 s (1 s on, 1 s off).",
  iterations: [],
  maxIterations: 3,
  message: "",
  error: null,
  set: (p) => set(p),
}));

// ------------------------------------------------------------------------------------------ placeholder run
const BUGGY = `import time
import automationhat

INTERVAL_S = 2.0

while True:
    automationhat.relay.one.toggle()
    time.sleep(INTERVAL_S)
`;
const FIXED = BUGGY.replace("INTERVAL_S = 2.0", "INTERVAL_S = 1.0");
let token = 0;
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

function fakeTimeline(interval: number): Timeline {
  const samples: [number, number][] = [];
  const transitions: number[] = [];
  let level = 0;
  for (let i = 0; i <= 80; i++) {
    const t = i * 0.1;
    const l = Math.floor((t + 0.35) / interval) % 2;
    if (l !== level && i > 0) transitions.push(t);
    level = l;
    samples.push([t, level ? 5.02 : 0.0]);
  }
  return { samples, source: "api", window_s: 8, low: 0, high: 5.02, transitions, toggle_interval_s: interval, frequency_hz: 1 / (2 * interval), duty_pct: 50 };
}

/** Run the loop until the spec is met (or maxIterations). demo = presentation mode. */
export async function startLoop(opts: { demo?: boolean } = {}): Promise<void> {
  const my = ++token;
  const S = useLoop.getState;
  const alive = () => my === token;
  const patch = (p: Partial<LoopIteration>) => useLoop.setState((s) => ({ iterations: s.iterations.map((it, i) => (i === s.iterations.length - 1 ? { ...it, ...p } : it)) }));
  S().set({ running: true, demo: Boolean(opts.demo), iterations: [], error: null, phase: "deploy", message: "Deploying relay_blink.py" });
  const versions = [
    { code: BUGGY, interval: 2.0 },
    { code: FIXED, interval: 1.0 },
  ];
  for (let n = 0; n < versions.length; n++) {
    const v = versions[n];
    const it: LoopIteration = {
      n: n + 1, version: n + 1, name: "relay_blink.py", code: v.code, prevCode: n ? versions[n - 1].code : null, author: n ? "agent" : "vibe",
      changeSummary: n ? "INTERVAL_S 2.0 → 1.0" : "", deployed: null, timeline: null, checks: [], verdict: null, measuredText: "", expectedText: "every 1.0 s",
      diagnosis: "", startedAt: Date.now(), endedAt: null,
    };
    useLoop.setState((s) => ({ iterations: [...s.iterations, it], phase: "deploy", message: `Deploying v${n + 1}` }));
    await sleep(900); if (!alive()) return;
    patch({ deployed: "sim" });
    if (n === 0) {
      S().set({ phase: "plan", message: "Generating the test from spec + code" });
      await sleep(900); if (!alive()) return;
      S().set({ phase: "probe", message: "Black probe on GND, red probe on RELAY 1 COM" });
      await sleep(1800); if (!alive()) return;
    }
    S().set({ phase: "measure", message: "Recording the multimeter for 8 s" });
    await sleep(1800); if (!alive()) return;
    const ok = v.interval === 1.0;
    patch({ timeline: fakeTimeline(v.interval), measuredText: `switches every ${v.interval.toFixed(1)} s` });
    S().set({ phase: "judge", message: "Comparing with the spec" });
    await sleep(700); if (!alive()) return;
    patch({
      checks: [{ quantity: "toggle_interval", label: "Toggle interval", measured: v.interval, unit: "s", expected: "1.0 s (0.85 – 1.15)", pass: ok }],
      verdict: ok ? "pass" : "fail", endedAt: Date.now(),
      diagnosis: ok ? "" : "The relay switches every 2.0 s, the spec says 1.0 s: the sleep between toggles is twice as long as it should be.",
    });
    if (ok) break;
    S().set({ phase: "fix", message: "Agent is patching the program" });
    await sleep(1500); if (!alive()) return;
  }
  S().set({ phase: "done", running: false, message: "Spec met: relay 1 switches every 1.0 s" });
}

export function stopLoop(): void {
  token++;
  if (useLoop.getState().running) useLoop.setState({ running: false, phase: "stopped", message: "Stopped" });
}

/** Back to the start: original (buggy) program on the board, history cleared. */
export async function resetLoop(): Promise<void> {
  token++;
  useLoop.setState({ running: false, phase: "idle", iterations: [], message: "", error: null });
}
