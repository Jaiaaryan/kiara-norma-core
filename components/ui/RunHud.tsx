"use client";
// Compact top-centre status while a test plan or the agent loop runs: where we are, what the arms do, the live DMM value.
import { useEffect, useState } from "react";
import { SKILL_TEXT } from "@/lib/executor";
import { LOOP_PHASES, useLoop } from "@/lib/loop";
import { useBench } from "@/lib/store";

function useNow(active: boolean) {
  const [now, setNow] = useState(0); // set in the effect: no clock reads during prerender
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), 500);
    return () => clearInterval(id);
  }, [active]);
  return now;
}
const clock = (ms: number) => {
  const s = Math.max(0, Math.floor(ms / 1000));
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
};

export function RunHud({ shift = true }: { shift?: boolean }) {
  const running = useBench((s) => s.running);
  const plan = useBench((s) => s.plan);
  const current = useBench((s) => s.currentStep);
  const status = useBench((s) => s.stepStatus);
  const started = useBench((s) => s.runStartedAt);
  const dmm = useBench((s) => s.state?.instruments.dmm);
  const estop = useBench((s) => s.state?.estop);
  const lastError = useBench((s) => {
    for (let i = s.log.length - 1; i >= 0 && i > s.log.length - 12; i--) if (s.log[i].level === "error") return s.log[i];
    return null;
  });
  const loop = useLoop();
  const active = running || loop.running;
  const now = useNow(active);
  if (!active) return null;

  const step = running && plan && current >= 0 ? plan.steps[current] : null;
  const m = step?.measurement_id ? plan!.measurements.find((x) => x.id === step.measurement_id) : null;
  const pointLabel = step?.point_id ? plan!.points.find((x) => x.id === step.point_id)?.label : null;
  const done = status.filter((s) => s === "done" || s === "error" || s === "skipped").length;
  const total = plan?.steps.length ?? 0;
  const it = loop.iterations[loop.iterations.length - 1];
  const t0 = loop.running ? (loop.iterations[0]?.startedAt ?? now) : (started ?? now);
  const elapsed = now ? now - t0 : 0;
  const phase = LOOP_PHASES.find((p) => p.id === loop.phase);
  const err = lastError && lastError.t >= t0 ? lastError.msg : null;
  const pct = running && total ? (100 * done) / total : loop.running ? (100 * (LOOP_PHASES.findIndex((p) => p.id === loop.phase) + 1)) / LOOP_PHASES.length : 0;

  return (
    <div className={`absolute top-[52px] left-1/2 z-10 fade-in ${shift ? "-translate-x-[calc(50%+116px)]" : "-translate-x-1/2"}`} style={{ width: 560, maxWidth: "calc(100vw - 700px)" }}>
      <div className="glass-strong px-corners px-corners-sm px-4 py-2.5">
        <div className="flex items-center gap-3 text-[11px] whitespace-nowrap">
          {loop.running && (
            <span className="t-label">
              {loop.workflow === "vibe" ? "Vibe" : "Relay repair"}{it?.deployed ? ` · v${it.version}` : ""} · {phase?.label ?? loop.phase}
            </span>
          )}
          {running && (
            <span className={loop.running ? "text-grey tabular" : "t-label tabular"}>
              Step {String(Math.min(done + 1, total)).padStart(2, "0")}/{String(total).padStart(2, "0")}
            </span>
          )}
          <span className="flex-1" />
          {dmm && (
            <span className="tabular">
              <span className="text-grey">DMM</span> <span className={dmm.open ? "text-grey" : "text-yellow"}>{dmm.text}</span>
            </span>
          )}
          <span className="tabular text-grey">{clock(elapsed)}</span>
        </div>
        <div className="text-[14px] mt-1 truncate">
          {step ? SKILL_TEXT[step.skill] : loop.running ? loop.message || phase?.hint : "Starting…"}
          {(m || pointLabel) && <span className="text-grey"> · {m ? m.title : pointLabel}</span>}
        </div>
        <div className="mt-2 h-[3px]" style={{ background: "var(--line)" }}>
          <div className="h-full" style={{ width: `${pct}%`, background: estop || err ? "var(--red)" : "var(--yellow)", transition: "width 0.4s steps(8, end)" }} />
        </div>
        {(estop || err) && <div className="text-[11px] text-red mt-1.5 truncate" title={err ?? ""}>{estop ? "E-stop is latched. Release it to continue." : err}</div>}
      </div>
    </div>
  );
}
