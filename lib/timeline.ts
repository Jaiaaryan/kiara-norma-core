// Slow switching signals (relay, blinker): turn a list of DMM samples into levels, transitions and timing.
// Pure functions, no I/O: used by the executor (instrument API or camera samples) and by the charts.
import type { Timeline } from "./plan";

export interface TimelineOpts {
  source?: Timeline["source"];
  window_s?: number;
  /** Smallest difference between the two levels that counts as switching (V). */
  minSwing?: number;
  image?: string;
}

const median = (a: number[]) => {
  if (!a.length) return NaN;
  const s = [...a].sort((x, y) => x - y);
  const m = s.length >> 1;
  return s.length % 2 ? s[m] : (s[m - 1] + s[m]) / 2;
};
const quantile = (sorted: number[], q: number) => sorted[Math.min(sorted.length - 1, Math.max(0, Math.round(q * (sorted.length - 1))))];
const round = (v: number, d = 3) => +v.toFixed(d);

/**
 * Two-level clustering with hysteresis.
 * - levels: 10 % / 90 % quantiles, then the median of the samples in each state
 * - a level change needs two consecutive samples on the new side (one-sample glitches, e.g. autorange, are ignored)
 * - works on timestamps, so a missing sample only costs time resolution
 * - fewer than 2 level changes: toggle_interval_s / frequency_hz / duty_pct are null
 */
export function analyzeTimeline(input: [number, number][], opts: TimelineOpts = {}): Timeline {
  const samples = input.filter((s) => Number.isFinite(s[0]) && Number.isFinite(s[1])).sort((a, b) => a[0] - b[0]);
  const t0 = samples[0]?.[0] ?? 0;
  const norm: [number, number][] = samples.map(([t, v]) => [round(t - t0), v]);
  const span = norm.length ? norm[norm.length - 1][0] : 0;
  const base: Timeline = {
    samples: norm,
    source: opts.source ?? "api",
    window_s: opts.window_s ?? round(span, 2),
    low: null,
    high: null,
    transitions: [],
    toggle_interval_s: null,
    frequency_hz: null,
    duty_pct: null,
    image: opts.image,
  };
  if (norm.length < 3) return base;
  const sorted = norm.map((s) => s[1]).sort((a, b) => a - b);
  const lo = quantile(sorted, 0.1),
    hi = quantile(sorted, 0.9);
  const swing = hi - lo;
  if (swing < (opts.minSwing ?? Math.max(0.3, 0.1 * Math.abs(hi)))) {
    // static level: nothing switches inside the window
    const lvl = round(median(sorted));
    return { ...base, low: lvl, high: lvl };
  }
  const up = lo + 0.65 * swing,
    down = lo + 0.35 * swing;
  const side = (v: number, cur: 0 | 1): 0 | 1 => (cur === 0 ? (v > up ? 1 : 0) : v < down ? 0 : 1);
  let state: 0 | 1 = norm[0][1] > (lo + hi) / 2 ? 1 : 0;
  const states: (0 | 1)[] = [state];
  const transitions: number[] = [];
  for (let i = 1; i < norm.length; i++) {
    const next = side(norm[i][1], state);
    if (next !== state) {
      const confirmed = i + 1 < norm.length && side(norm[i + 1][1], state) === next;
      if (confirmed) {
        transitions.push(round((norm[i - 1][0] + norm[i][0]) / 2)); // the DMM steps: the change happened between the two samples
        state = next;
      }
    }
    states.push(state);
  }
  const low = round(median(norm.filter((_, i) => states[i] === 0).map((s) => s[1])));
  const high = round(median(norm.filter((_, i) => states[i] === 1).map((s) => s[1])));
  const out: Timeline = { ...base, low: Number.isFinite(low) ? low : null, high: Number.isFinite(high) ? high : null, transitions };
  if (transitions.length < 2) return out;
  const n = transitions.length;
  const interval = (transitions[n - 1] - transitions[0]) / (n - 1);
  out.toggle_interval_s = round(interval);
  // dwell times between level changes; the state after transition k is known from the first state
  const first = norm[0][1] > (lo + hi) / 2 ? 1 : 0;
  const highDwell: number[] = [],
    lowDwell: number[] = [];
  for (let k = 0; k + 1 < n; k++) {
    const st = (first + k + 1) % 2; // state between transition k and k+1
    (st ? highDwell : lowDwell).push(transitions[k + 1] - transitions[k]);
  }
  const mean = (a: number[]) => a.reduce((x, y) => x + y, 0) / a.length;
  if (highDwell.length && lowDwell.length) {
    const h = mean(highDwell),
      l = mean(lowDwell);
    out.frequency_hz = round(1 / (h + l), 4);
    out.duty_pct = round((100 * h) / (h + l), 1);
  } else {
    out.frequency_hz = round(1 / (2 * interval), 4); // one dwell only: assume a symmetric on/off cycle
  }
  return out;
}

/** Numbers for reports and AI prompts (no samples). */
export function timelineSummary(t: Timeline) {
  return {
    source: t.source,
    window_s: t.window_s,
    samples: t.samples.length,
    low_v: t.low,
    high_v: t.high,
    level_changes: t.transitions.length,
    toggle_interval_s: t.toggle_interval_s,
    frequency_hz: t.frequency_hz,
    duty_pct: t.duty_pct,
  };
}

/** Plain-language one-liner: "switches every 2.0 s (0 V / 5.02 V)". */
export function describeTimeline(t: Timeline): string {
  const v = (x: number | null) => (x == null ? "?" : `${+x.toFixed(2)} V`);
  if (t.toggle_interval_s == null) {
    if (t.low != null && t.high != null && t.low === t.high) return `no switching in ${t.window_s.toFixed(0)} s (steady ${v(t.low)})`;
    return `${t.transitions.length} level change${t.transitions.length === 1 ? "" : "s"} in ${t.window_s.toFixed(0)} s (too few to time)`;
  }
  return `switches every ${t.toggle_interval_s.toFixed(2)} s (${v(t.low)} / ${v(t.high)})`;
}
