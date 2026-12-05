// Deterministic plan check that runs after the AI planner (and after the offline fallback).
// It repairs what can be repaired safely and says so; the rest becomes a warning in the plan view.
import type { Expectation, Measurement, PlanAI, ProbePoint } from "./plan";

export interface LintNote {
  level: "ok" | "fixed" | "warn";
  msg: string;
  measurement_id?: string;
}

export interface LintContext {
  hasScope: boolean;
  /** Pad positions (board mm) by pad id, when the plan carries [pad:ID] tokens (sim ground truth). */
  padPos?: Record<string, { x: number; y: number; kind: string }>;
}

type Q = Expectation["quantity"];
const UNIT: Record<Q, string> = {
  voltage_dc: "V",
  voltage_ac_rms: "V",
  vpp: "V",
  vmax: "V",
  vmin: "V",
  frequency: "Hz",
  duty_cycle: "%",
  toggle_interval: "s",
};
/** Factor to the base unit for the spellings a model (or a person) may use. */
const SCALE: Record<string, [string, number]> = {
  v: ["V", 1], volt: ["V", 1], volts: ["V", 1], mv: ["V", 1e-3], kv: ["V", 1e3],
  hz: ["Hz", 1], khz: ["Hz", 1e3], mhz: ["Hz", 1e6],
  "%": ["%", 1], percent: ["%", 1], pct: ["%", 1],
  s: ["s", 1], sec: ["s", 1], second: ["s", 1], seconds: ["s", 1], ms: ["s", 1e-3], us: ["s", 1e-6], "µs": ["s", 1e-6],
};
/** Default tolerance when the plan gives a nominal only. */
export const DEFAULT_TOL: Record<Q, { rel: number; abs: number; text: string }> = {
  voltage_dc: { rel: 0.05, abs: 0.02, text: "±5 %" },
  voltage_ac_rms: { rel: 0.05, abs: 0.02, text: "±5 %" },
  vpp: { rel: 0.1, abs: 0.05, text: "±10 %" },
  vmax: { rel: 0.1, abs: 0.05, text: "±10 %" },
  vmin: { rel: 0.1, abs: 0.2, text: "±0.2 V" },
  frequency: { rel: 0.05, abs: 0, text: "±5 %" },
  duty_cycle: { rel: 0, abs: 5, text: "±5 points" },
  toggle_interval: { rel: 0.15, abs: 0, text: "±15 %" },
};
const SCOPE_ONLY: Q[] = ["duty_cycle", "vpp", "vmax", "vmin"];
const r4 = (v: number) => +v.toPrecision(4);
const padToken = (p: ProbePoint) => /\[pad:([^\]]+)\]/.exec(p.target_query)?.[1];

export function lintPlan(input: PlanAI, ctx: LintContext): { plan: PlanAI; notes: LintNote[] } {
  const notes: LintNote[] = [];
  const fixed = (msg: string, measurement_id?: string) => notes.push({ level: "fixed", msg, measurement_id });
  const warn = (msg: string, measurement_id?: string) => notes.push({ level: "warn", msg, measurement_id });

  // ---- points: ids must be unique
  const points: ProbePoint[] = [];
  for (const p of input.points) {
    if (!p.id?.trim()) {
      warn(`A probe point without an id was dropped (${p.label || "no label"}).`);
      continue;
    }
    if (points.some((x) => x.id === p.id)) {
      fixed(`Duplicate point id ${p.id} dropped (kept the first).`);
      continue;
    }
    points.push(p);
  }
  const byId = new Map(points.map((p) => [p.id, p]));
  const grounds = points.filter((p) => p.is_ground).map((p) => p.id);
  // ---- pointings (one probe, no reading): the point must exist, hold 0.5-10 s
  const pointings = (input.pointings ?? []).flatMap((x, i) => {
    if (!byId.has(x.point_id)) {
      warn(`Pointing ${x.id || i + 1} names an unknown point ${x.point_id}: dropped.`);
      return [];
    }
    return [{ ...x, id: x.id || `p${i + 1}`, hold_s: Math.min(10, Math.max(0.5, Number.isFinite(x.hold_s) ? x.hold_s : 2)) }];
  });
  if (!grounds.length && input.measurements.length) warn("The plan has no ground point: the black probe has nowhere to go.");

  // ---- measurements
  const seen = new Set<string>();
  const measurements: Measurement[] = [];
  for (const m0 of input.measurements) {
    let m: Measurement = { ...m0, expectations: m0.expectations.map((e) => ({ ...e })) };
    if (!m.id?.trim() || seen.has(m.id)) {
      const id = `m${measurements.length + 1}${seen.has(`m${measurements.length + 1}`) ? "b" : ""}`;
      fixed(`${m.id ? `Duplicate measurement id ${m.id}` : "Missing measurement id"} renamed to ${id}.`, id);
      m = { ...m, id };
    }
    seen.add(m.id);
    const sig = byId.get(m.signal_point);
    if (!sig) {
      warn(`${m.id} "${m.title}" dropped: its signal point ${m.signal_point || "?"} is not in the plan.`, m.id);
      continue;
    }
    if (sig.is_ground) warn(`${m.id}: the red probe point "${sig.label}" is marked as ground. A ground point reads 0 V.`, m.id);

    // ground candidates for the black probe
    let refs = m.reference_points.filter((r, i, a) => byId.has(r) && r !== m.signal_point && a.indexOf(r) === i);
    if (refs.length !== m.reference_points.length) fixed(`${m.id}: removed ground candidates that do not exist or equal the signal point.`, m.id);
    const notGround = refs.filter((r) => !byId.get(r)!.is_ground);
    if (notGround.length) {
      refs = refs.filter((r) => byId.get(r)!.is_ground);
      fixed(`${m.id}: ${notGround.join(", ")} is not a ground point and was removed from the black-probe candidates.`, m.id);
    }
    if (!refs.length && grounds.length) {
      refs = grounds.filter((g) => g !== m.signal_point);
      fixed(`${m.id}: no ground candidates given, using all ground points of the plan.`, m.id);
    }
    // the two wrists need room: drop grounds that sit right next to the signal (positions known in ground-truth plans)
    const sp = ctx.padPos?.[padToken(sig) ?? ""];
    if (sp && refs.length) {
      const minD = sp.kind === "screw_terminal" ? 6.9 : 5;
      const far = refs.filter((r) => {
        const gp = ctx.padPos?.[padToken(byId.get(r)!) ?? ""];
        return !gp || Math.hypot(gp.x - sp.x, gp.y - sp.y) >= minD;
      });
      if (far.length && far.length !== refs.length) {
        fixed(`${m.id}: dropped ground candidates closer than ${minD} mm to the signal (the two probes would collide).`, m.id);
        refs = far;
      } else if (!far.length) warn(`${m.id}: every ground candidate is closer than ${minD} mm to the signal. The probes may not fit side by side.`, m.id);
    }
    if (!refs.length) warn(`${m.id}: no ground point for the black probe. This measurement cannot run.`, m.id);
    m.reference_points = refs;

    // expectations
    for (const e of m.expectations) {
      const unit = UNIT[e.quantity];
      const key = (e.unit ?? "").trim().toLowerCase();
      const sc = e.unit?.trim() === "mHz" ? (["Hz", 1e-3] as [string, number]) : SCALE[key];
      if (e.unit !== unit) {
        if (sc && sc[0] === unit && sc[1] !== 1) {
          for (const k of ["nominal", "min", "max"] as const) if (e[k] != null) e[k] = r4(e[k]! * sc[1]);
          fixed(`${m.id}: ${e.quantity.replace(/_/g, " ")} converted from ${e.unit} to ${unit}.`, m.id);
        } else if (!sc || sc[0] !== unit) {
          if (e.unit?.trim()) fixed(`${m.id}: unit "${e.unit}" does not fit ${e.quantity.replace(/_/g, " ")}, using ${unit}.`, m.id);
        }
        e.unit = unit;
      }
      if (e.min != null && e.max != null && e.min > e.max) {
        [e.min, e.max] = [e.max, e.min];
        fixed(`${m.id}: min and max of ${e.quantity.replace(/_/g, " ")} were swapped.`, m.id);
      }
      if (e.nominal != null && e.min == null && e.max == null) {
        const t = DEFAULT_TOL[e.quantity];
        const d = Math.max(Math.abs(e.nominal) * t.rel, t.abs);
        e.min = r4(e.nominal - d);
        e.max = r4(e.nominal + d);
        if (e.quantity === "duty_cycle") {
          e.min = Math.max(0, e.min);
          e.max = Math.min(100, e.max);
        }
        fixed(`${m.id}: no tolerance for ${e.quantity.replace(/_/g, " ")}, default ${t.text} added (${e.min} to ${e.max} ${unit}).`, m.id);
      }
      if (e.nominal != null && e.min != null && e.max != null && (e.nominal < e.min || e.nominal > e.max))
        warn(`${m.id}: nominal ${e.nominal} ${unit} lies outside its own range ${e.min} to ${e.max}.`, m.id);
    }
    if (!m.expectations.length) warn(`${m.id}: nothing is expected, so nothing can pass or fail.`, m.id);

    // signal kind vs. quantities
    const has = (q: Q) => m.expectations.some((e) => e.quantity === q);
    const fExp = m.expectations.find((e) => e.quantity === "frequency");
    const fVal = fExp ? (fExp.nominal ?? fExp.max ?? fExp.min) : null;
    if (m.signal_kind !== "switching" && (has("toggle_interval") || (fVal != null && fVal > 0 && fVal < 5))) {
      m.signal_kind = "switching";
      fixed(`${m.id}: slow on/off signal, measured as a multimeter timeline (switching) instead of ${m0.signal_kind.replace("_", " ")}.`, m.id);
    }
    if (m.signal_kind === "switching" && !has("toggle_interval")) {
      if (fExp && fVal != null && fVal > 0) {
        const conv = (f: number | null) => (f != null && f > 0 ? r4(1 / (2 * f)) : null);
        m.expectations.push({ quantity: "toggle_interval", nominal: conv(fExp.nominal), min: conv(fExp.max), max: conv(fExp.min), unit: "s" });
        fixed(`${m.id}: toggle interval derived from the expected frequency (${fVal} Hz).`, m.id);
      } else {
        m.expectations.push({ quantity: "toggle_interval", nominal: null, min: null, max: null, unit: "s" });
        warn(`${m.id}: switching signal without an expected toggle interval. The check only verifies that it switches.`, m.id);
      }
    }

    // bench without a scope: the DMM can do DC, AC, Hz and slow timelines, nothing else
    if (!ctx.hasScope && m.signal_kind === "waveform") {
      const lost = m.expectations.filter((e) => SCOPE_ONLY.includes(e.quantity));
      if (lost.length) {
        const vmax = lost.find((e) => e.quantity === "vmax");
        const duty = m.expectations.find((e) => e.quantity === "duty_cycle");
        m.expectations = m.expectations.filter((e) => !SCOPE_ONLY.includes(e.quantity));
        if (vmax?.nominal != null && duty?.nominal != null && !has("voltage_dc")) {
          const avg = r4((vmax.nominal * duty.nominal) / 100);
          m.expectations.push({ quantity: "voltage_dc", nominal: avg, min: r4(avg * 0.9), max: r4(avg * 1.1), unit: "V" });
          fixed(`${m.id}: no scope on this bench. Duty cycle and level replaced by the DC average the multimeter shows (${avg} V ±10 %).`, m.id);
        } else warn(`${m.id}: ${lost.map((e) => e.quantity.replace(/_/g, " ")).join(", ")} need a scope and this bench has none. Removed from the checks.`, m.id);
      }
      if (has("frequency")) notes.push({ level: "ok", msg: `${m.id}: frequency is read with the multimeter's Hz function (no scope on this bench).`, measurement_id: m.id });
    }
    measurements.push(m);
  }

  // points nobody uses only cost time (locate + refine)
  const used = new Set([...measurements.flatMap((m) => [m.signal_point, ...m.reference_points]), ...pointings.map((x) => x.point_id)]);
  const unused = points.filter((p) => !used.has(p.id));
  const any = measurements.length + pointings.length;
  if (unused.length && any) fixed(`Unused probe point${unused.length > 1 ? "s" : ""} ${unused.map((p) => p.id).join(", ")} removed.`);
  const plan: PlanAI = { ...input, points: any ? points.filter((p) => used.has(p.id)) : points, measurements, pointings };

  if (!any) warn("The plan has nothing to do. Rephrase the request (e.g. 'measure the 5 V rail' or 'point at GND').");
  if (!notes.some((n) => n.level !== "ok"))
    notes.unshift({
      level: "ok",
      msg: `Plan check passed: ${[measurements.length && `${measurements.length} measurement${measurements.length === 1 ? "" : "s"} with ground reference and tolerances`, pointings.length && `${pointings.length} pointing${pointings.length === 1 ? "" : "s"}`].filter(Boolean).join(", ")}.`,
    });
  return { plan, notes };
}
