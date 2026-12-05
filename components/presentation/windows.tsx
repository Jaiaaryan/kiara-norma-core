"use client";
import { useEffect } from "react";
import { useLoop, type LoopPhase } from "@/lib/loop";
import { STEPS, usePresentation } from "@/lib/presentation";
import { SIM_URL } from "@/lib/sim";

const liveHeadings: Record<LoopPhase, string> = {
  idle: "Check *relay 1*",
  code: "Write the *program*",
  deploy: "Load the *relay program*",
  plan: "Target interval *1 s*",
  probe: "Probe *relay 1*",
  measure: "Measure the *switching interval*",
  judge: "Check the *timing*",
  fix: "Repair the *delay*",
  done: "Relay timing *verified*",
  failed: "Verification *failed*",
  stopped: "Simulation *stopped*",
};

function Heading({ text }: { text: string }) {
  return <h1 className="pz-title">{text.split("*").map((part, i) => i % 2 ? <em key={i}>{part}</em> : part)}</h1>;
}

function LiveHeading() {
  const phase = useLoop((s) => s.phase);
  const running = useLoop((s) => s.running);
  const interval = useLoop((s) => s.iterations.at(-1)?.timeline?.toggle_interval_s);
  const probeStep = useLoop((s) => s.phase === "probe" ? s.message : "");
  const failure = useLoop((s) => s.error);
  useEffect(() => {
    if (!running) return;
    const clock = new WebSocket(SIM_URL.replace(/^http/, "ws") + "/ws/presentation");
    return () => clock.close();
  }, [running]);
  const text = phase === "done" && interval != null
    ? `Verified *${interval.toFixed(2)} s*`
    : probeStep ? probeStep.replace(/\b(board|probe point|ground|signal|contact|probes)\b/i, "*$&*") : liveHeadings[phase];
  return <div aria-live="polite" title={failure ?? undefined}><Heading text={text} /></div>;
}

export function StepWindow({ step }: { step: number }) {
  const { id, sentence } = STEPS[step];
  const error = usePresentation((s) => s.error);
  const live = id === "loop";
  return (
    <section className={`pz-win ${live ? "live" : ""}`}>
      <div className="pz-card px-corners">
        {error ? <div title={error}><Heading text="Bench *unavailable*" /></div> : live ? <LiveHeading /> : <Heading text={sentence} />}
        {!error && id === "goal" && <p className="pz-hint"><kbd>↑</kbd> push the board · <kbd>↓</kbd> pull</p>}
      </div>
    </section>
  );
}
