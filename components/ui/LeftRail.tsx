"use client";
import Link from "next/link";
import { switchBench } from "@/lib/bench";
import { useLoop } from "@/lib/loop";
import { startPresentation } from "@/lib/presentation";
import { useBench, type Page } from "@/lib/store";

const ITEMS: { id: Page; label: string; hint: string }[] = [
  { id: "loop", label: "Vibe", hint: "Program the Pi" },
  { id: "home", label: "Quick Test", hint: "Define a measurement" },
  { id: "manual", label: "Manual", hint: "Jog, probe and read" },
];
const DOCUMENTS = [{ path: "/settings", label: "Settings" }, { path: "/wiki", label: "Wiki" }];

/** Short names for the two bench profiles of the story. */
const BENCH_LABEL: Record<string, { label: string; hint: string }> = {
  lab: { label: "Lab", hint: "end goal" },
  hackathon: { label: "Hackathon", hint: "our rig" },
};

function BenchSwitch() {
  const benches = useBench((s) => s.benches);
  const cur = useBench((s) => s.scene?.bench?.id ?? "lab");
  const running = useBench((s) => s.running || s.planning || s.reporting);
  const switching = useBench((s) => s.benchSwitching);
  const real = useBench((s) => s.state?.mode === "real");
  const loopRunning = useLoop((s) => s.running);
  if (benches.length < 2) return null;
  const locked = running || loopRunning || switching || real;
  return (
    <div className="px-3 py-3 border-t border-[var(--line)]">
      <div className="t-group mb-2 px-1 flex justify-between">
        <span>Bench</span>
        {switching && <span className="text-yellow">loading…</span>}
      </div>
      <div className="flex gap-1">
        {benches.map((b) => {
          const on = b.id === cur;
          const l = BENCH_LABEL[b.id] ?? { label: b.name, hint: "" };
          return (
            <button
              key={b.id}
              disabled={locked && !on}
              title={real ? "Switch back to Simulation to change the bench" : b.description}
              onClick={() => !on && switchBench(b.id)}
              className="flex-1 text-left px-2 py-1.5 transition-colors disabled:opacity-40"
              style={{ background: on ? "var(--yellow)" : "transparent", color: on ? "var(--black)" : "var(--white)", boxShadow: on ? "none" : "inset 0 0 0 1px var(--line)" }}
            >
              <div className="uppercase tracking-[0.06em] text-[11px] truncate">{l.label}</div>
              <div className="text-[9px] truncate" style={{ color: on ? "#0e0e0eaa" : "var(--grey)" }}>
                {l.hint}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}

export function LeftRail({ path }: { path: string }) {
  const page = useBench((s) => s.page);
  const running = useBench((s) => s.running || s.planning || s.reporting || s.benchSwitching);
  const loopRunning = useLoop((s) => s.running);
  const connected = useBench((s) => s.connected);
  const ai = useBench((s) => s.aiConfigured);
  const board = useBench((s) => s.scene?.board.name);
  const dut = useBench((s) => s.dut);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const inSimulator = path === "/";
  return (
    <nav aria-label="Bench navigation" className="absolute left-[14px] top-[14px] bottom-[76px] w-[188px] flex flex-col z-10 glass-strong px-corners scroll-y">
      <div className="px-4 pt-4 pb-3 border-b border-[var(--line)]">
        <div className="t-title text-[19px] whitespace-nowrap">PCB Bench Twin</div>
        <div className="text-grey mt-1 text-[10px]">Team HardCoders</div>
      </div>
      {inSimulator && (
        <button className="rail-link mt-2 flex justify-between" disabled={!connected || mode === "real" || running || loopRunning} onClick={startPresentation} title="Walk through the twin with the arrow keys">
          <span>▶ Present</span><span className="text-[10px] opacity-70">← →</span>
        </button>
      )}
      <div className="py-2 flex flex-col gap-1">
        {ITEMS.map((it) => {
          const on = inSimulator && page === it.id;
          const locked = (running || loopRunning) && page !== it.id;
          const content = <><span>{it.label}</span><small>{it.hint}</small></>;
          return (
            inSimulator || locked
              ? <button key={it.id} aria-current={on ? "true" : undefined} disabled={locked} className="rail-link" onClick={() => useBench.setState({ page: it.id })}>{content}</button>
              : <Link key={it.id} href="/" className="rail-link" onClick={() => useBench.setState({ page: it.id })}>{content}</Link>
          );
        })}
      </div>
      <div className="py-2 flex flex-col gap-1 border-t border-[var(--line)]">
        {DOCUMENTS.map((item) => <Link key={item.path} className="rail-link" href={item.path} aria-current={path === item.path ? "page" : undefined}>{item.label}</Link>)}
      </div>
      <BenchSwitch />
      <div className="flex-1" />
      <div className="px-4 py-3 text-[11px] flex flex-col gap-1.5 border-t border-[var(--line)]">
        <div className="flex items-center gap-2">
          <span className={`dot ${connected ? "ok" : "err blink"}`} /> {mode === "real" ? "robot server · real" : "sim server"}
        </div>
        <div className="flex items-center gap-2">
          <span className={`dot ${ai ? "ok" : ai === false ? "warn" : ""}`} /> openai {ai === false ? "(no key)" : ""}
        </div>
        {dut && (
          <div className="flex items-center gap-2 truncate" title={`${dut.name} v${dut.version} on ${dut.target}`}>
            <span className="dot ok" /> <span className="truncate">{dut.name} v{dut.version}</span>
          </div>
        )}
        {board && (
          <div className="text-grey truncate" title={board}>
            {board}
          </div>
        )}
      </div>
    </nav>
  );
}
