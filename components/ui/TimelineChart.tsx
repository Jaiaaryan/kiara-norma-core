"use client";
// Step plot of a DMM timeline (slow switching signal): levels over time, level changes marked,
// the measured interval as a bracket on top and the spec as a ruler below.
import type { Timeline } from "@/lib/plan";

interface Props {
  timeline: Timeline;
  expected?: number | null; // spec: seconds between two level changes
  pass?: boolean | null; // tint: green / red / neutral
  height?: number;
  className?: string;
}

const W = 372;

export function TimelineChart({ timeline: t, expected, pass = null, height = 104, className = "" }: Props) {
  const H = height;
  const L = 34,
    R = 8,
    T = 18,
    B = 26;
  const s = t.samples;
  if (s.length < 2)
    return (
      <div className={`text-[11px] text-grey p-2 ${className}`} style={{ border: "1px dashed var(--line)" }}>
        No samples recorded.
      </div>
    );
  const tmax = Math.max(t.window_s, s[s.length - 1][0], 1);
  const vs = s.map((p) => p[1]);
  let v0 = Math.min(0, ...vs),
    v1 = Math.max(...vs, (t.high ?? 0) || 1);
  if (v1 - v0 < 0.5) v1 = v0 + 0.5;
  const pad = (v1 - v0) * 0.12;
  v0 -= pad;
  v1 += pad;
  const x = (tt: number) => L + ((W - L - R) * tt) / tmax;
  const y = (v: number) => T + (H - T - B) * (1 - (v - v0) / (v1 - v0));
  let d = `M${x(s[0][0]).toFixed(1)},${y(s[0][1]).toFixed(1)}`;
  for (let i = 1; i < s.length; i++) d += `H${x(s[i][0]).toFixed(1)}V${y(s[i][1]).toFixed(1)}`;
  d += `H${x(tmax).toFixed(1)}`;
  const col = pass == null ? "var(--white)" : pass ? "var(--green)" : "var(--red)";
  const tint = pass == null ? "#f6f5ee08" : pass ? "#8dff8a12" : "#ff5a4e14";
  const tickStep = tmax > 12 ? 2 : 1;
  const ticks: number[] = [];
  for (let k = 0; k <= tmax + 1e-6; k += tickStep) ticks.push(k);
  const tr = t.transitions;
  const fmtV = (v: number | null) => (v == null ? "" : `${Math.abs(v) < 0.05 ? "0" : v.toFixed(1)} V`);
  // spec ruler: marks every `expected` seconds, anchored on the first level change
  const ruler: number[] = [];
  if (expected && expected > 0 && tr.length) for (let k = tr[0]; k <= tmax + 1e-6 && ruler.length < 40; k += expected) ruler.push(k);
  const by = H - 9; // ruler baseline
  return (
    <svg viewBox={`0 0 ${W} ${H}`} className={`block w-full ${className}`} style={{ background: tint, border: `1px solid ${pass == null ? "var(--line)" : pass ? "#8dff8a55" : "#ff5a4e66"}` }} role="img" aria-label="Multimeter reading over time">
      {/* time grid */}
      {ticks.map((k) => (
        <g key={k}>
          <line x1={x(k)} x2={x(k)} y1={T} y2={H - B} stroke="#f6f5ee14" strokeWidth={1} />
          {k % (tickStep * 2) === 0 && (
            <text x={x(k)} y={H - B + 9} fontSize={7.5} fill="var(--grey)" textAnchor="middle">
              {k}s
            </text>
          )}
        </g>
      ))}
      {/* level labels */}
      {t.high != null && (
        <text x={L - 4} y={y(t.high) + 3} fontSize={8} fill="var(--grey)" textAnchor="end">
          {fmtV(t.high)}
        </text>
      )}
      {t.low != null && t.low !== t.high && (
        <text x={L - 4} y={y(t.low) + 3} fontSize={8} fill="var(--grey)" textAnchor="end">
          {fmtV(t.low)}
        </text>
      )}
      {/* level changes */}
      {tr.map((k, i) => (
        <line key={i} x1={x(k)} x2={x(k)} y1={T - 3} y2={H - B} stroke={col} strokeOpacity={0.45} strokeWidth={1} strokeDasharray="2 2" />
      ))}
      <path d={d} fill="none" stroke={col} strokeWidth={1.6} strokeLinejoin="miter" />
      {/* measured interval: bracket between the first two level changes */}
      {tr.length >= 2 && t.toggle_interval_s != null && (
        <g>
          <path d={`M${x(tr[0])},${T - 3}V${T - 8}H${x(tr[1])}V${T - 3}`} fill="none" stroke={col} strokeWidth={1} />
          <text x={(x(tr[0]) + x(tr[1])) / 2} y={T - 10} fontSize={8.5} fill={col} textAnchor="middle">
            {t.toggle_interval_s.toFixed(2)} s
          </text>
        </g>
      )}
      {/* spec ruler */}
      {ruler.length > 1 && (
        <g>
          <line x1={x(ruler[0])} x2={x(ruler[ruler.length - 1])} y1={by} y2={by} stroke="var(--yellow)" strokeWidth={1} />
          {ruler.map((k, i) => (
            <line key={i} x1={x(k)} x2={x(k)} y1={by - 4} y2={by + 1} stroke="var(--yellow)" strokeWidth={1} />
          ))}
          <text x={L - 4} y={by + 3} fontSize={7.5} fill="var(--yellow)" textAnchor="end">
            spec
          </text>
        </g>
      )}
      {tr.length < 2 && (
        <text x={(L + W - R) / 2} y={T - 6} fontSize={8.5} fill={col} textAnchor="middle">
          {tr.length === 0 ? "no level change" : "1 level change"} in {t.window_s.toFixed(0)} s
        </text>
      )}
    </svg>
  );
}
