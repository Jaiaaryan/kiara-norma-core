"use client";
// Small "action plan" card: a todo list with checks + a progress bar. Used by Vibe and Quick Test.
import type { ReactNode } from "react";
import { LOOP_PHASES, type LoopPhase } from "@/lib/loop";
import type { Plan, Step } from "@/lib/plan";
import type { StepStatus } from "@/lib/store";

export type TodoStatus = "pending" | "running" | "done" | "error";
export interface Todo {
  label: string;
  detail?: string;
  status: TodoStatus;
}

function Box({ s }: { s: TodoStatus }) {
  const style: React.CSSProperties =
    s === "done" ? { background: "var(--green)", borderColor: "var(--green)", color: "#000" }
    : s === "error" ? { background: "var(--red)", borderColor: "var(--red)", color: "#000" }
    : s === "running" ? { borderColor: "var(--yellow)", color: "var(--yellow)" }
    : { borderColor: "var(--line-strong)" };
  return (
    <span className="grid place-items-center shrink-0 w-[16px] h-[16px] text-[11px] leading-none" style={{ border: "1px solid", ...style }} aria-hidden>
      {s === "done" ? "✓" : s === "error" ? "✕" : s === "running" ? <span className="dot-blink">■</span> : ""}
    </span>
  );
}

export function ActionPlan({ title = "Action plan", items, note, noteTone }: { title?: ReactNode; items: Todo[]; note?: ReactNode; noteTone?: "ok" | "error" | "live" }) {
  const done = items.filter((t) => t.status === "done").length;
  const failed = items.some((t) => t.status === "error");
  const pct = items.length ? (100 * done) / items.length : 0;
  const complete = items.length > 0 && done === items.length;
  return (
    <section className="mb-6 p-3 fade-in" style={{ border: `1px solid ${failed ? "#ff5a4e88" : complete ? "#8dff8a66" : "var(--line)"}`, background: "#0e0e0e99" }} aria-label="Action plan">
      <div className="flex items-center gap-2 mb-2">
        <span className="t-label">{title}</span>
        <span className="flex-1" />
        <span className={`tabular text-[11px] ${failed ? "text-red" : complete ? "text-green" : "text-grey"}`}>
          {done}/{items.length}
        </span>
      </div>
      <div className="h-[3px] mb-3" style={{ background: "var(--line)" }}>
        <div className="h-full" style={{ width: `${pct}%`, background: failed ? "var(--red)" : complete ? "var(--green)" : "var(--yellow)", transition: "width 0.4s steps(8, end)" }} />
      </div>
      <ul className="m-0 p-0 list-none flex flex-col gap-1.5">
        {items.map((t, i) => (
          <li key={i} className="flex items-start gap-2 text-[12px]" aria-current={t.status === "running" ? "step" : undefined}>
            <Box s={t.status} />
            <span className={`min-w-0 ${t.status === "done" ? "text-grey" : t.status === "running" ? "text-yellow" : t.status === "error" ? "text-red" : ""}`}>
              {t.label}
              {t.detail && <span className="text-grey"> · {t.detail}</span>}
            </span>
          </li>
        ))}
      </ul>
      {note && (
        <div role="status" className={`text-[11px] mt-3 pt-2 ${noteTone === "ok" ? "text-green" : noteTone === "error" ? "text-red" : noteTone === "live" ? "text-yellow" : "text-grey"}`} style={{ borderTop: "1px dashed var(--line)" }}>
          {note}
        </div>
      )}
    </section>
  );
}

// ------------------------------------------------------------------------------------------ Quick Test: plan steps -> todos
function groupOf(plan: Plan, s: Step): { key: string; label: string; detail?: string } {
  const point = s.point_id ? plan.points.find((p) => p.id === s.point_id)?.label : undefined;
  const m = s.measurement_id ? plan.measurements.find((x) => x.id === s.measurement_id) : undefined;
  switch (s.skill) {
    case "locate_pcb":
    case "locate_point":
      return { key: "locate", label: "Find the board and the points" };
    case "setup_instruments":
      return { key: `setup-${s.measurement_id}`, label: "Set up the instruments", detail: m?.title };
    case "place_reference":
      return { key: `ref-${s.point_id}`, label: "Black probe on ground", detail: point };
    case "probe_signal":
      return { key: `sig-${s.point_id}`, label: "Red probe on the signal", detail: point };
    case "point_at":
      return { key: `pt-${s.point_id}`, label: "Point at it", detail: point };
    case "verify_contact":
      return { key: `contact-${s.measurement_id}`, label: "Check the contact" };
    case "read_instruments":
      return { key: `read-${s.measurement_id}`, label: "Measure", detail: m?.title };
    default:
      return { key: "park", label: "Lift the probes and park" };
  }
}

export function planTodos(plan: Plan, status: StepStatus[]): Todo[] {
  const out: (Todo & { key: string; st: StepStatus[] })[] = [{ key: "plan", label: "Plan the test", status: "done", st: [] }];
  plan.steps.forEach((s, i) => {
    const g = groupOf(plan, s);
    const last = out[out.length - 1];
    if (last.key === g.key) last.st.push(status[i] ?? "pending");
    else out.push({ ...g, status: "pending", st: [status[i] ?? "pending"] });
  });
  return out.map(({ label, detail, st, status: s0 }) => ({
    label,
    detail,
    status: !st.length ? s0
      : st.includes("error") ? "error"
      : st.includes("running") ? "running"
      : st.every((x) => x === "done" || x === "skipped") ? "done"
      : st.some((x) => x === "done") ? "running"
      : "pending",
  }));
}

// ------------------------------------------------------------------------------------------ Vibe: loop phases -> todos
const VIBE_LABEL: Partial<Record<LoopPhase, string>> = {
  deploy: "Deploy the program",
  plan: "Plan the test",
  probe: "Probes on: black GND, red signal",
  measure: "Record the multimeter",
  judge: "Verify against the spec",
  fix: "Agent fixes the code",
};

export function loopTodos(opts: {
  vibe: boolean;
  writing: boolean; // AI is writing / checking the program
  written: boolean; // a checked program exists
  writeError?: boolean; // writing / checking the program failed
  phase: LoopPhase;
  failedAt: LoopPhase | null;
  fixed: boolean; // repair: a fix iteration happened
  target?: string; // "twin" | "Pi"
}): Todo[] {
  const { vibe, writing, written, writeError, phase, failedAt, fixed, target } = opts;
  const at = phase === "failed" || phase === "stopped" ? failedAt : phase;
  // "fix" only shows up once the agent actually repairs something
  const order = LOOP_PHASES.map((p) => p.id).filter((id) => id !== "code" && (id !== "fix" || (!vibe && (fixed || at === "fix"))));
  const cur = at ? order.indexOf(at) : -1;
  const items: Todo[] = [];
  if (vibe) {
    const st: TodoStatus = writing ? "running" : written ? "done" : writeError ? "error" : "pending";
    items.push({ label: "Write the Python program", detail: "AI", status: st });
    items.push({ label: "Check it on the twin", status: writing ? "pending" : st });
  }
  for (const [i, id] of order.entries()) {
    let s: TodoStatus = "pending";
    if (phase === "done" || (cur >= 0 && i < cur)) s = "done";
    else if (cur >= 0 && i === cur) s = phase === "failed" ? "error" : phase === "stopped" ? "pending" : "running";
    items.push({ label: VIBE_LABEL[id] ?? id, detail: id === "deploy" ? target : undefined, status: s });
  }
  return items;
}
