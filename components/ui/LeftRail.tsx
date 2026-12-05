"use client";
import { switchBench } from "@/lib/bench";
import { useLoop } from "@/lib/loop";
import { startPresentation } from "@/lib/presentation";
import { useBench, type Page } from "@/lib/store";

const ITEMS: { id: Page; label: string; hint: string }[] = [
  { id: "loop", label: "Loop", hint: "code · verify · fix" },
  { id: "home", label: "Test", hint: "AI test run" },
  { id: "manual", label: "Manual", hint: "jog · probe · read" },
  { id: "settings", label: "Settings", hint: "cameras · board · AI" },
  { id: "wiki", label: "Wiki", hint: "how it works" },
];

/** Short names for the two bench profiles of the story. */
const BENCH_LABEL: Record<string, { label: string; hint: string }> = {
  lab: { label: "Lab", hint: "end goal" },
  hackathon: { label: "Hackathon", hint: "our rig" },
};

function BenchSwitch() {
  const benches = useBench((s) => s.benches);
  const cur = useBench((s) => s.scene?.bench?.id ?? "lab");
  const running = useBench((s) => s.running);
  const switching = useBench((s) => s.benchSwitching);
  const real = useBench((s) => s.state?.mode === "real");
  const loopRunning = useLoop((s) => s.running);
  if (benches.length < 2) return null;
  const locked = running || loopRunning || switching || real;
  return (
    <div className="glass px-corners px-3 py-3">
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

export function LeftRail() {
  const page = useBench((s) => s.page);
  const connected = useBench((s) => s.connected);
  const ai = useBench((s) => s.aiConfigured);
  const board = useBench((s) => s.scene?.board.name);
  const dut = useBench((s) => s.dut);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  return (
    <nav className="absolute left-[14px] top-[14px] bottom-[76px] w-[188px] flex flex-col gap-3 z-10">
      <div className="glass px-corners px-4 pt-4 pb-3">
        <div className="t-label mb-1.5">Team HardCoders</div>
        <div className="t-title text-[26px] leading-[0.95]">
          PCB <span className="text-yellow">Bench</span>
          <br />
          Twin
        </div>
        <div className="t-group mt-3 mb-0">ElRobot ×2 · MuJoCo · AI</div>
      </div>
      <button className="btn btn-cta px-corners w-full justify-between" style={{ height: 38 }} onClick={() => startPresentation()} title="The 2-minute story, told inside the twin">
        <span>▶ Present</span>
        <span className="text-[10px] opacity-70">2 min</span>
      </button>
      <div className="glass px-corners py-2 flex flex-col">
        {ITEMS.map((it, i) => {
          const on = page === it.id;
          return (
            <button
              key={it.id}
              onClick={() => useBench.setState({ page: it.id })}
              className="group text-left px-4 py-2 transition-colors"
              style={{ background: on ? "var(--yellow)" : "transparent", color: on ? "var(--black)" : "var(--white)" }}
              onMouseEnter={(e) => !on && (e.currentTarget.style.background = "#f6f5ee14")}
              onMouseLeave={(e) => !on && (e.currentTarget.style.background = "transparent")}
            >
              <div className="flex items-baseline gap-2">
                <span className="text-[10px]" style={{ color: on ? "var(--black)" : "var(--grey)" }}>
                  0{i + 1}
                </span>
                <span className="uppercase tracking-[0.08em] text-[13px]">{it.label}</span>
              </div>
              <div className="text-[10px] pl-[22px]" style={{ color: on ? "#0e0e0eaa" : "var(--grey)" }}>
                {it.hint}
              </div>
            </button>
          );
        })}
      </div>
      <BenchSwitch />
      <div className="flex-1" />
      <div className="glass px-corners px-4 py-3 text-[11px] flex flex-col gap-1.5">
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
