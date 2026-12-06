// Test-plan + AI I/O schemas (shared by the API routes and the client executor).
// Strict structured outputs: every field is required; "optional" = nullable.
import { z } from "zod";

// Steps are NOT written by the AI: the executor compiles them from the measurements (lib/executor.ts compileSteps),
// so every run follows the same bench procedure: reference probe on GND -> signal probe -> verify -> read -> lift.
export const SKILLS = [
  "locate_pcb", // overview cam -> ArUco fixture pose -> rectified top view + board outline (updates planner keep-out)
  "locate_point", // vision: find a probe point on the rectified top view (coarse + zoom + snap)
  "setup_instruments", // DMM function + scope V/div, s/div, trigger for this measurement (auto via API or operator)
  "place_reference", // black probe (follower) onto a GND point from which the red probe can reach the signal
  "probe_signal", // red probe (leader) onto the signal point, leaning away from the black probe
  "point_at", // ONE probe touches a point, holds a moment, lifts (Quick Test: "point at / show / touch X", no reading)
  "verify_contact", // both contact switches closed + readings not floating (50 Hz hum / DMM drift) -> reseat
  "read_instruments", // autoset if clipped/untriggered, then read DMM + scope (top-cam crop + AI, API cross-check)
  "lift_signal",
  "lift_reference",
  "home",
] as const;
export type SkillName = (typeof SKILLS)[number];

export const TargetKind = z.enum(["header_female", "header_male", "testpoint_loop", "testpoint_pad", "smd_pad", "screw_terminal", "unknown"]);
export type TargetKind = z.infer<typeof TargetKind>;

/** Expected height of the contact point above the board top (mm) per target kind. */
export const KIND_HEIGHT_MM: Record<TargetKind, number> = {
  header_female: 8.5,
  header_male: 8.5,
  testpoint_loop: 5.0,
  testpoint_pad: 0.05,
  smd_pad: 0.05,
  screw_terminal: 7.0, // screw head in the terminal block (sim/boards/*.json pads carry the exact z)
  unknown: 0,
};

export const Expectation = z.object({
  quantity: z.enum(["voltage_dc", "voltage_ac_rms", "frequency", "duty_cycle", "vpp", "vmax", "vmin", "toggle_interval"]),
  nominal: z.number().nullable(),
  min: z.number().nullable(),
  max: z.number().nullable(),
  unit: z.string().describe("V, Hz, % (duty cycle in percent) or s (toggle_interval: seconds between two level changes)"),
});
export type Expectation = z.infer<typeof Expectation>;

export const ProbePoint = z.object({
  id: z.string().describe("short id: s1, s2 for signals, g1, g2 for ground points"),
  label: z.string().describe("short human label, e.g. '5V pin, power header'"),
  target_query: z
    .string()
    .describe("how to find the point visually on the top-down board image, e.g. 'pin labelled ~7 on the top-right digital header, 2nd from the right'"),
  target_kind: TargetKind,
  is_ground: z.boolean().describe("true for GND / 0 V points (black reference probe)"),
});
export type ProbePoint = z.infer<typeof ProbePoint>;

export const Measurement = z.object({
  id: z.string().describe("short id like m1, m2"),
  title: z.string().describe("human title, e.g. '5 V rail'"),
  signal_point: z.string().describe("id of the point the red probe touches"),
  reference_points: z.array(z.string()).describe("ids of GND points for the black probe, best first (2-3 candidates)"),
  signal_kind: z
    .enum(["dc_level", "waveform", "switching"])
    .describe("dc_level: rails, static levels. waveform: PWM, clocks, AC (> 5 Hz). switching: slow on/off (relays, blinkers, < 5 Hz), measured as a DMM timeline"),
  expectations: z.array(Expectation),
  why: z.string().describe("one sentence why this is measured"),
});
export type Measurement = z.infer<typeof Measurement>;

/** One probe points at something: touch, hold, lift. No instruments, no ground probe. */
export const Pointing = z.object({
  id: z.string().describe("short id like p1, p2"),
  point_id: z.string().describe("id of the point (in points) the probe touches"),
  probe: z.enum(["red", "black"]).describe("which probe points: red (leader arm) unless the user asks for the black / other one"),
  hold_s: z.number().describe("seconds the needle stays on the point, default 2"),
  why: z.string().describe("one short sentence, e.g. 'shows the user where the 5 V pin is'"),
});
export type Pointing = z.infer<typeof Pointing>;

export const Step = z.object({
  skill: z.enum(SKILLS),
  arm: z.enum(["leader", "follower"]).nullable(),
  measurement_id: z.string().nullable(),
  point_id: z.string().nullable(),
  note: z.string(),
});
export type Step = z.infer<typeof Step>;

/** What the AI planner returns. */
export const PlanAI = z.object({
  board_summary: z.string().describe("what board this is and what you see (connectors, regulators, test points)"),
  assumptions: z.array(z.string()),
  points: z.array(ProbePoint),
  measurements: z.array(Measurement),
  pointings: z.array(Pointing).describe("one-probe touches without a reading ('point at', 'show me', 'touch', 'tap'). Empty unless asked."),
  safety_notes: z.array(z.string()),
});
export type PlanAI = z.infer<typeof PlanAI>;
export type Plan = PlanAI & { steps: Step[] };

/** Instrument setup derived from what we expect to see (the "auto" in auto setup). */
export interface InstrumentSetup {
  dmm_mode: "DCV" | "ACV" | "FREQ";
  scope: "dc" | "waveform";
  expect_v: number | null;
  expect_hz: number | null;
}
/** Expected value of an expectation: nominal, else the middle of the range, else the one bound that exists. */
export const expectedValue = (e?: Expectation | null) =>
  e ? (e.nominal ?? (e.min != null && e.max != null ? (e.min + e.max) / 2 : (e.max ?? e.min))) : null;

/** Expected seconds between two level changes of a switching measurement (from toggle_interval or frequency). */
export function expectedInterval(m: Measurement): number | null {
  const ti = expectedValue(m.expectations.find((e) => e.quantity === "toggle_interval"));
  if (ti != null && ti > 0) return ti;
  const f = expectedValue(m.expectations.find((e) => e.quantity === "frequency"));
  return f != null && f > 0 ? 1 / (2 * f) : null;
}

/** How long the DMM is recorded for a switching measurement: at least 3 level changes even when it is 2x too slow. */
let recordOverride: number | null = null;
/** Vibe programs with a long pattern (morse ...): record long enough for a full cycle. null = default. */
export function setRecordOverride(seconds: number | null) {
  recordOverride = seconds;
}
export function recordWindow(m: Measurement): number {
  if (recordOverride != null && m.signal_kind === "switching") return recordOverride;
  return Math.min(20, Math.max(6, 6 * (expectedInterval(m) ?? 1) + 2));
}

export function setupFor(m: Measurement, caps: { hasScope?: boolean } = {}): InstrumentSetup {
  const q = (k: Expectation["quantity"]) => m.expectations.find((e) => e.quantity === k);
  const val = expectedValue;
  const ac = q("voltage_ac_rms");
  const v = val(q("voltage_dc")) ?? val(q("vmax")) ?? val(q("vpp")) ?? (ac ? (val(ac) ?? 0) * 1.5 : null);
  if (m.signal_kind === "switching") {
    // relay / blinker: the DMM in DC V follows the level; the scope (if there is one) rolls slowly as a cross-check
    const iv = expectedInterval(m);
    return { dmm_mode: "DCV", scope: "waveform", expect_v: v != null ? Math.abs(v) : null, expect_hz: iv ? 1 / (2 * iv) : null };
  }
  const hz = val(q("frequency"));
  // without a scope the DMM's Hz function is the only way to see a frequency
  const freqOnDmm = caps.hasScope === false && m.signal_kind === "waveform" && q("frequency") != null && !ac;
  return {
    dmm_mode: ac ? "ACV" : freqOnDmm ? "FREQ" : "DCV", // on a PWM the DMM in DC V shows the average - a useful cross-check of the duty cycle
    scope: m.signal_kind === "waveform" ? "waveform" : "dc",
    expect_v: v != null ? Math.abs(v) : null,
    expect_hz: hz,
  };
}

export const LocateResult = z.object({
  found: z.boolean(),
  x_mm: z.number().nullable().describe("fixture x in mm, read off the grid labels"),
  y_mm: z.number().nullable().describe("fixture y in mm, read off the grid labels"),
  kind: TargetKind,
  confidence: z.number().describe("0..1"),
  label_seen: z.string().describe("silkscreen text or feature you matched"),
  reasoning: z.string(),
});
export type LocateResult = z.infer<typeof LocateResult>;

export const DmmReading = z.object({
  readable: z.boolean(),
  display_text: z.string(),
  value: z.number().nullable().describe("value in base units (V or Hz)"),
  unit: z.enum(["V", "Hz", "unknown"]),
  mode: z.enum(["DCV", "ACV", "FREQ", "unknown"]),
  overload: z.boolean(),
  confidence: z.number(),
});
export type DmmReading = z.infer<typeof DmmReading>;

export const ScopeReading = z.object({
  readable: z.boolean(),
  channel: z.string(),
  volts_per_div: z.number().nullable(),
  seconds_per_div: z.number().nullable(),
  waveform: z.enum(["flat_dc", "square_pwm", "sine", "noise", "other", "none"]),
  freq_hz: z.number().nullable(),
  duty_pct: z.number().nullable(),
  vpp: z.number().nullable(),
  vavg: z.number().nullable(),
  vmax: z.number().nullable(),
  vmin: z.number().nullable(),
  confidence: z.number(),
  notes: z.string(),
});
export type ScopeReading = z.infer<typeof ScopeReading>;

export const ReportItem = z.object({
  measurement_id: z.string(),
  title: z.string(),
  status: z.enum(["pass", "fail", "warn", "not_measured"]),
  measured: z.string().describe("short measured value(s) with units"),
  expected: z.string(),
  explanation: z.string().describe("one or two plain-language sentences, no jargon"),
});
export const Report = z.object({
  verdict: z.enum(["pass", "fail", "partial"]),
  headline: z.string().describe("one short sentence a non-engineer understands"),
  summary: z.string(),
  items: z.array(ReportItem),
  next_steps: z.array(z.string()),
});
export type Report = z.infer<typeof Report>;
export type ReportItem = z.infer<typeof ReportItem>;

export interface Target {
  x_mm: number;
  y_mm: number;
  kind: TargetKind;
  confidence: number;
  source: string;
  label?: string;
  height_mm?: number; // exact contact height above the board top when known (sim ground truth), else KIND_HEIGHT_MM
}

export interface ProbeOutcome {
  point_id: string;
  touched: boolean;
  force_n?: number;
  contact_height_mm?: number;
  tilt_deg?: number;
  truth?: { pad?: string | null; net?: string | null };
}

/** Slow switching signal (relay, blinker) recorded over time with the DMM: instrument API or camera frames. */
export interface Timeline {
  samples: [number, number][]; // [seconds since start, volts]
  source: "api" | "camera";
  window_s: number;
  low: number | null; // the two levels (V)
  high: number | null;
  transitions: number[]; // times (s) of level changes
  toggle_interval_s: number | null; // mean time between two level changes
  frequency_hz: number | null; // full on/off cycles per second
  duty_pct: number | null;
  image?: string;
}

/** What the executor records per measurement. */
export interface MeasurementResult {
  id: string;
  setup?: InstrumentSetup & { applied: string[]; needs_operator: boolean; operator_text: string };
  reference?: ProbeOutcome;
  signal?: ProbeOutcome;
  contact?: { ok: boolean; attempts: number; reason: string };
  autoset?: boolean;
  dmm?: { vision?: DmmReading; api?: Record<string, unknown>; image?: string };
  scope?: { vision?: ScopeReading; api?: Record<string, unknown>; image?: string };
  timeline?: Timeline;
  checks?: { quantity: string; value: number | null; unit: string; pass: boolean | null; expected: string; source: string; note?: string }[];
  error?: string;
}
