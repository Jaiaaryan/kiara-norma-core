"use client";
// Agent loop: code -> deploy -> probe -> measure -> judge -> (fix -> deploy -> measure ...) until the hardware agrees with the spec.
import { create } from "zustand";
import { deployDut, getDut, resetDut, type DeployResult } from "./dut";
import { aiPost, askOperator, evaluate, generatePlan, planFromVibe, runPlan, stopRun, SKILL_TEXT, type VibeTest } from "./executor";
import { expectedInterval, recordWindow, setRecordOverride, type Step, type Timeline } from "./plan";
import { useBench, useSettings } from "./store";
import { simGet } from "./sim";
import { describeTimeline, matchPattern, type Dwell } from "./timeline";

/** Vibe: generated program + what it must do. Regular toggling: `interval` (+ `duty`). Anything else (morse, bursts):
 *  `dwells` = one cycle of the pattern as the twin's interpreter runs it; the measured trace is matched against it. */
export interface PiProgram {
  code: string;
  interval: number | null;
  relay: number;
  duty?: number; // % on, regular toggling
  dwells?: Dwell[];
  pattern?: string; // plain-language description
  groundPad?: string; // follow-up: GND terminal for the black probe (board pad id)
  recordS?: number; // follow-up: meter recording length
  explanation?: string; // follow-up: what the AI changed
  test?: VibeTest | null; // robot test written by the coding agent together with the code
  cycle?: Dwell[]; // one cycle of the probed relay in the twin (regular toggles too)
}

/** Record window + number of complete dwells a pattern run must show. */
export function patternWindow(dwells: Dwell[]) {
  const period = dwells.reduce((a, [, d]) => a + d, 0);
  const maxd = Math.max(...dwells.map(([, d]) => d));
  const window = Math.min(60, Math.max(8, period + 2 * maxd + 3));
  const need = period + 2 * maxd + 1 <= window ? dwells.length : Math.max(2, Math.floor((dwells.length * (window - 2 * maxd)) / period));
  return { window: Math.round(window), need };
}

export type LoopPhase =
  | "idle"
  | "code" // vibe: program written + accepted by the twin's interpreter (before the run)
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
  { id: "code", label: "Code", hint: "python for the Pi" },
  { id: "deploy", label: "Deploy", hint: "program onto the Pi" },
  { id: "plan", label: "Plan", hint: "test from spec + code" },
  { id: "probe", label: "Probe", hint: "black on GND, red on signal" },
  { id: "measure", label: "Measure", hint: "DMM over time" },
  { id: "judge", label: "Verify", hint: "measured vs. spec" },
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
  author: "vibe" | "agent" | "demo";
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
  mode: "sim" | "real" | null;
  demo: boolean; // presentation mode: sim ground truth + instrument API (fast, no AI vision), same loop otherwise
  workflow: "vibe" | "repair";
  task: string; // what the coding agent was asked to build
  spec: string; // plain-language spec the hardware must meet
  iterations: LoopIteration[];
  maxIterations: number;
  message: string; // one-line live status for the HUD
  error: string | null;
  failedAt: LoopPhase | null; // phase that was running when the loop failed / stopped (action plan card)
  set: (p: Partial<LoopStore>) => void;
}

export const useLoop = create<LoopStore>((set) => ({
  phase: "idle",
  running: false,
  mode: null,
  demo: false,
  workflow: "repair",
  task: "Blink relay 1 on the Automation HAT: switch it once per second.",
  spec: "Relay 1 switches every 1.0 s (1 s on, 1 s off).",
  iterations: [],
  maxIterations: 3,
  message: "",
  error: null,
  failedAt: null,
  set: (p) => set(p),
}));

let cancelled = false;

export function loopBlocker(b = useBench.getState(), cams = useSettings.getState().cameras): string | null {
  if (!b.connected || !b.scene || !b.state) return "Waiting for the bench connection.";
  if (b.state.estop) return "Release the E-stop to run the test.";
  if (b.benchSwitching || b.running || b.planning || b.reporting || b.operator || Object.values(b.state.arms).some((arm) => arm.moving || arm.busy))
    return "Wait for the current bench operation to finish.";
  if (b.scene.board.id !== "automation_hat") return "Select the Automation HAT board in Settings.";
  if (b.state.mode === "real") {
    if (!b.state.hardware?.connected || !b.state.hardware.arms.length) return "Connect the physical ElRobots (Settings -> Real robot).";
    if (!b.aiConfigured) return "Configure OpenAI for physical camera readings and repairs.";
    // The WiFi top camera (cameras.overview.real.url) covers the board and the multimeter; a USB top cam is the fallback.
    const topCam = !!b.scene.cameras.overview?.real?.url;
    if (!topCam && (!cams.overview.enabled || !cams.overview.deviceId)) return "Assign the overview USB camera in Settings.";
    if (!topCam && (!b.scene.instruments?.dmm?.scpi || !useSettings.getState().useInstrumentApi)) return "No camera reads the multimeter: set up the WiFi top camera or a SCPI meter.";
  }
  return null;
}

function patchIteration(partial: Partial<LoopIteration>) {
  useLoop.setState((s) => ({ iterations: s.iterations.map((it, i) => i === s.iterations.length - 1 ? { ...it, ...partial } : it) }));
}

async function confirmDeployment(result: DeployResult, code: string, commit: () => Promise<DeployResult>) {
  if (result.needs_operator) {
    await askOperator("Deploy to the Raspberry Pi", `${result.operator_text}\n\n${code}`);
    if (cancelled) throw new Error("Stopped");
    result = await commit();
  }
  if (!result.ok || result.version == null || !result.deployed) throw new Error(result.error ?? "Deployment did not confirm a program version.");
  return { version: result.version, deployed: result.deployed };
}

function statusForStep(step: Step) {
  const measuring = step.skill === "read_instruments";
  useLoop.setState({ phase: measuring ? "measure" : "probe", message: SKILL_TEXT[step.skill] });
}

export async function startLoop(opts: { demo?: boolean; resetDemo?: boolean; program?: PiProgram } = {}): Promise<void> {
  const S = useLoop.getState;
  if (S().running) return;
  const blocker = loopBlocker();
  if (blocker) {
    S().set({ error: blocker, phase: "failed" });
    return;
  }
  cancelled = false;
  const b = useBench.getState();
  const simulation = b.state?.mode === "sim";
  const fast = simulation && (Boolean(opts.demo) || !b.aiConfigured);
  const max = opts.program ? 1 : S().maxIterations;
  S().set({ running: true, workflow: opts.program ? "vibe" : "repair", mode: simulation ? "sim" : "real", demo: fast, iterations: [], error: null, failedAt: null, phase: "deploy", message: "Loading the Automation HAT program and spec" });
  try {
    const dut = await getDut();
    if (!dut?.original || !dut.spec.checks.length) throw new Error("The board has no program and structured specification.");
    const relay = opts.program?.relay ?? 1;
    if (!simulation && b.scene?.instruments?.dmm?.has_api === false) {
      await askOperator("Prepare the Automation HAT rig", dut.setup.join("\n"));
    }
    // The fixture is wired for relay 1 (5V -> NO, GND -> NC). Another relay needs the two jumpers moved.
    if (!simulation && relay !== 1) {
      await askOperator(`Wire relay ${relay}`, `Move the two jumpers to relay ${relay}: 5V -> RELAY ${relay} NO, GND -> RELAY ${relay} NC. The red probe will go on RELAY ${relay} COM.`);
    }
    if (cancelled) return;
    const deploy = async (n: number, code: string, previous: string | null, changeSummary = "") => {
      const it: LoopIteration = {
        n, version: n, name: dut.name, code, prevCode: previous, author: n === 1 ? "vibe" : fast ? "demo" : "agent",
        changeSummary, deployed: null, timeline: null, checks: [], verdict: null,
        measuredText: "", expectedText: !opts.program ? dut.spec.text : opts.program.dwells ? `Relay ${opts.program.relay}: ${opts.program.pattern || "pattern"} (each on/off time ±25%)` : `Relay ${opts.program.relay} toggles every ${opts.program.interval} s (±15%)`, diagnosis: "", startedAt: Date.now(), endedAt: null,
      };
      const existing = n === 1 && !opts.program && !(simulation && opts.resetDemo);
      if (existing) {
        it.version = dut.version;
        it.deployed = simulation ? "sim" : null;
      }
      useLoop.setState((s) => ({
        iterations: [...s.iterations, it],
        phase: existing ? "plan" : "deploy",
        message: existing ? "Checking the running program" : simulation ? "Deploying to the twin" : dut.sshConfigured ? "Uploading to the Pi over ssh and restarting the program" : "Deploying to the Raspberry Pi",
      }));
      if (existing) return;
      const commit = (confirmed = false) => n === 1 && !opts.program ? resetDut(confirmed) : deployDut(code, dut.name, confirmed);
      const deployment = await commit();
      if (!cancelled) patchIteration(await confirmDeployment(deployment, code, () => commit(true)));
    };

    let code = opts.program?.code ?? (simulation && opts.resetDemo ? dut.original : dut.code);
    await deploy(1, code, null);
    if (cancelled) return;
    S().set({ phase: "plan", message: "Compiling relay checks from the specification" });
    if (!useBench.getState().connected || useBench.getState().state?.estop) throw new Error("The bench is unavailable. Reconnect and check the E-stop.");
    // Vibe: the coding agent wrote the robot test too; the fixed spec plan is only the fallback
    const given = opts.program?.test ? planFromVibe(opts.program.test, opts.program.pattern ?? "") : null;
    if (opts.program?.test && !given) useBench.getState().addLog("warn", "AI robot test unusable (unknown terminals): using the standard relay test");
    const dwells = opts.program?.dwells ?? (given ? opts.program?.cycle : undefined);
    const pw = dwells?.length ? patternWindow(dwells) : null;
    setRecordOverride(opts.program?.recordS ?? pw?.window ?? null);
    const plan = await generatePlan({
      fromSpec: true, demo: fast, given,
      verification: opts.program ? { interval: opts.program.interval ?? undefined, relay, duty: opts.program.duty, pattern: Boolean(pw), groundPad: opts.program.groundPad } : undefined,
    });
    if (!plan || (!given && plan.measurements.length !== 1)) throw new Error("The Automation HAT needs a single relay measurement.");
    if (cancelled) return;
    const relayM = plan.measurements.find((m) => m.signal_kind === "switching") ?? plan.measurements[0];
    if (!relayM) {
      // AI test with pointings only: run the robot, nothing to judge
      await runPlan({ demo: fast, report: false, onStep: statusForStep });
      if (cancelled) return;
      if (useBench.getState().stepStatus.includes("error")) throw new Error("The robot run did not complete. Check the log.");
      S().set({ phase: "done", message: "Robot test done (no measurement in the plan)" });
      return;
    }
    const target = expectedInterval(relayM);
    if (target == null && !pw && relayM.signal_kind === "switching") throw new Error("The relay specification needs a toggle interval.");
    let passed: Timeline | null = null;
    await runPlan({
      demo: fast,
      report: false,
      reuseMeterSetup: !simulation && b.scene?.instruments?.dmm?.has_api === false,
      onStep: statusForStep,
      onReading: async (repeat) => {
        for (let n = 1; n <= max && !cancelled; n++) {
          if (useBench.getState().state?.estop) throw new Error("E-stop halted the test.");
          S().set({ phase: "judge", message: "Comparing measured relay behavior with the specification" });
          evaluate(plan, useBench.getState().results);
          const { results } = useBench.getState();
          const timeline = results[relayM.id]?.timeline ?? null;
          const checks: LoopCheck[] = plan.measurements.flatMap((m) => (results[m.id]?.checks ?? []).map((check) => ({
            quantity: check.quantity, label: `${m.title} · ${check.quantity.replaceAll("_", " ")}`, measured: check.value,
            unit: check.unit, expected: check.expected, pass: check.pass,
          })));
          if (pw && dwells && timeline) {
            const mp = matchPattern(timeline, dwells, pw.need);
            checks.push({ quantity: "pattern", label: `${relayM.title} · on/off pattern`, measured: mp.matched, unit: `of ${mp.total} match`,
              expected: `${opts.program?.pattern || "twin pattern"} · ${dwells.map(([on, d]) => `${on ? "on" : "off"} ${+d.toFixed(2)}`).join(", ")} s`, pass: results[relayM.id]?.contact?.ok ? mp.pass : null });
            patchIteration({ measuredText: mp.text });
          }
          patchIteration({ timeline, checks, ...(pw ? {} : { measuredText: timeline ? describeTimeline(timeline) : "" }), endedAt: Date.now() });
          const error = plan.measurements.map((m) => results[m.id]?.error).find(Boolean);
          if (error || (!timeline && relayM.signal_kind === "switching") || !checks.length || checks.some((check) => check.pass == null)) {
            throw new Error(error ?? "The bench did not complete the run with verified contact and usable evidence. Check the log.");
          }
          if (checks.every((check) => check.pass)) {
            patchIteration({ verdict: "pass" });
            passed = timeline ?? ({} as Timeline);
            return;
          }
          patchIteration({ verdict: "fail" });
          if (opts.program) return;
          const timing = checks.find((check) => check.quantity === "toggle_interval");
          const measured = timeline?.toggle_interval_s;
          // Repair only a measured cadence failure with valid voltage levels.
          const canRepair = timing?.pass === false && measured != null && measured > 0 && checks.filter((check) => check.quantity !== "toggle_interval" && check.quantity !== "duty_cycle").every((check) => check.pass);
          if (!canRepair || n >= max) {
            throw new Error(!canRepair ? "The meter did not isolate a software timing fault. Check the wiring and displayed levels." : "The relay is still outside its timing specification.");
          }
          S().set({ phase: "fix", message: fast ? "Applying the demo timing repair" : "Asking the coding agent to repair the measured timing fault" });
          if (!simulation && n === 1) {
            const source = await simGet<{ code: string | null }>("/api/dut/repair-source");
            if (source.code == null) {
              await askOperator("Confirm the running Pi program", "SSH is unconfigured. Compare the running file with this source. Continue only if they match.\n\n" + code);
            } else {
              code = source.code;
              patchIteration({ code });
            }
            if (cancelled) return;
          }
          const repair = fast
            ? { sleep_s: target, diagnosis: `The meter measured ${measured.toFixed(2)} s between transitions. The program waits a full cycle after each toggle.` }
            : await aiPost<{ sleep_s: number | null; diagnosis: string }>("/api/ai/relay-fix", { code, measured, expected: target });
          if (cancelled) return;
          patchIteration({ diagnosis: repair.diagnosis });
          const sleepCalls = [...code.matchAll(/^( +)time\.sleep\((\w+(?:\.\d+)?)\)[ 	]*$/gm)];
          const delay = repair.sleep_s;
          if (target == null || delay == null || !Number.isFinite(delay) || delay <= 0 || delay > recordWindow(relayM) || sleepCalls.length !== 1)
            throw new Error("No valid single-delay repair was proposed for this program.");
          const replacement = `${sleepCalls[0][1]}time.sleep(${Number.isInteger(delay) ? delay.toFixed(1) : delay})`;
          const previous = code;
          code = code.replace(sleepCalls[0][0], replacement);
          if (code === previous) throw new Error("The proposed repair leaves the relay timing unchanged.");
          await deploy(n + 1, code, previous, `${sleepCalls[0][0].trim()} → ${replacement.trim()}`);
          if (cancelled) return;
          S().set({ phase: "measure", message: "Recording again with both probes held in place" });
          await repeat();
        }
      },
    });
    if (cancelled) return;
    if (useBench.getState().state?.estop) throw new Error("E-stop halted the test.");
    const { results, stepStatus } = useBench.getState();
    if (opts.program && S().iterations.at(-1)?.verdict === "fail" && !stepStatus.includes("error")) {
      S().set({ phase: "failed", message: "The running program did not meet the verification limits.", failedAt: "judge" });
      return;
    }
    if (!passed || stepStatus.includes("error")) throw new Error(results[relayM.id]?.error ?? "The bench could not complete the run. Check the log.");
    S().set({ phase: "done", message: `${opts.program ? "Verified on the bench" : "Spec met"} · relay ${relay} ${pw ? "pattern matches the twin" : (passed as Timeline).samples ? describeTimeline(passed) : "checks passed"}` });
  } catch (e) {
    if (cancelled) return;
    const message = e instanceof Error ? e.message : String(e);
    const latest = S().iterations.at(-1);
    if (latest?.verdict === null) patchIteration({ verdict: "error", endedAt: Date.now() });
    S().set({ phase: "failed", error: message, message, failedAt: S().phase });
  } finally {
    setRecordOverride(null);
    S().set({ running: false, ...(cancelled ? { phase: "stopped", message: "Stopped" } : {}) });
  }
}

export function stopLoop(): void {
  if (!useLoop.getState().running || cancelled) return;
  cancelled = true;
  useLoop.setState((s) => ({ phase: "stopped", message: "Stopping the bench…", failedAt: s.phase }));
  if (useBench.getState().running) void stopRun();
  else useBench.getState().operator?.resolve(false);
}

export function resetLoop(): void {
  if (!useLoop.getState().running) useLoop.setState({ phase: "idle", iterations: [], message: "", error: null, failedAt: null });
}
