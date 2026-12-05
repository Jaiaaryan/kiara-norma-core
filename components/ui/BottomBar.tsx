"use client";
// Global bar: Simulation / Real switch, speed override, E-stop, live status.
import { useEffect, useRef, useState } from "react";
import { setBenchMode } from "@/lib/bench";
import { stopLoop, useLoop } from "@/lib/loop";
import { usePresentation } from "@/lib/presentation";
import { simPost, skill } from "@/lib/sim";
import { useBench } from "@/lib/store";

export function ModeSwitch() {
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const hw = useBench((s) => s.state?.hardware);
  const running = useBench((s) => s.running || s.planning || s.benchSwitching);
  const loopRunning = useLoop((s) => s.running);
  return (
    <div className="flex items-stretch h-full">
      {(["sim", "real"] as const).map((m) => {
        const on = mode === m;
        return (
          <button
            key={m}
            aria-pressed={on}
            disabled={running || loopRunning}
            onClick={() => setBenchMode(m)}
            className="px-4 uppercase tracking-[0.08em] text-[12px] transition-colors"
            style={{
              background: on ? (m === "real" ? "var(--red)" : "var(--yellow)") : "transparent",
              color: on ? "var(--black)" : "var(--white)",
            }}
          >
            {m === "sim" ? "Simulation" : "Real robot"}
            {m === "real" && on && hw && <span className="ml-2 text-[10px]">{hw.connected ? "● hw" : "○ mirror"}</span>}
          </button>
        );
      })}
    </div>
  );
}

function Override() {
  const remote = useBench((s) => s.state?.override ?? 0.6);
  const [v, setV] = useState(remote);
  const dragging = useRef(false);
  const timer = useRef<ReturnType<typeof setTimeout> | null>(null);
  useEffect(() => {
    if (!dragging.current) setV(remote);
  }, [remote]);
  const send = (x: number) => {
    if (timer.current) clearTimeout(timer.current);
    timer.current = setTimeout(() => simPost("/api/override", { value: x }).catch(() => undefined), 60);
  };
  const pct = Math.round(v * 100);
  return (
    <div className="flex items-center gap-3 px-4 h-full min-w-[300px]">
      <span className="t-group m-0">Override</span>
      <input
        type="range"
        className="slider flex-1"
        min={0}
        max={1}
        step={0.05}
        value={v}
        style={{ ["--pct" as string]: `${pct}%` }}
        onPointerDown={() => (dragging.current = true)}
        onPointerUp={() => (dragging.current = false)}
        onChange={(e) => {
          setV(+e.target.value);
          send(+e.target.value);
        }}
      />
      <span className="tabular w-[44px] text-right text-yellow">{pct}%</span>
      <div className="flex gap-1">
        {[0.1, 0.3, 0.6, 1].map((x) => (
          <button
            key={x}
            className="text-[10px] px-1.5 h-[20px] hover:bg-yellow hover:text-black"
            style={{ border: "1px solid var(--line)" }}
            onClick={() => {
              setV(x);
              send(x);
            }}
          >
            {x * 100}
          </button>
        ))}
      </div>
    </div>
  );
}

/** Home buttons: retract out of the keep-out box, then plan a collision-free move to the `home` pose from the bench
 *  yaml. "Both" parks leader then follower (same order as the executor's park steps). */
function Home() {
  const blocked = useBench((s) => s.running || s.planning || s.benchSwitching || (s.state?.estop ?? false));
  const loopRunning = useLoop((s) => s.running);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const go = async (id: string, arms: string[]) => {
    setBusy(id);
    setErr(null);
    try {
      for (const arm of arms) await skill("retract", { arm });
      for (const arm of arms) await skill("home", { arm });
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(null);
    }
  };
  const btns: [string, string, string[]][] = [
    ["both", "Both", ["leader", "follower"]],
    ["leader", "Red", ["leader"]],
    ["follower", "Black", ["follower"]],
  ];
  return (
    <div className="flex items-center gap-2 px-4 h-full" title={err ?? "Move the arms to their home pose"}>
      <span className={`t-group m-0 ${err ? "text-red" : ""}`}>Home</span>
      {btns.map(([id, label, arms]) => (
        <button
          key={id}
          disabled={blocked || loopRunning || busy !== null}
          onClick={() => void go(id, arms)}
          className="text-[10px] uppercase px-2 h-[22px] hover:bg-yellow hover:text-black disabled:opacity-40 disabled:hover:bg-transparent disabled:hover:text-inherit"
          style={{
            border: "1px solid var(--line)",
            ...(busy === id ? { background: "var(--yellow)", color: "var(--black)" } : {}),
          }}
        >
          {busy === id ? "…" : label}
        </button>
      ))}
    </div>
  );
}

const anyMotion = () => {
  const b = useBench.getState();
  return b.running || useLoop.getState().running || Object.values(b.state?.arms ?? {}).some((a) => a.moving || a.busy);
};

/** Esc = E-stop, always mounted (App). While presenting, Esc only stops the arms when something is actually moving:
 *  otherwise it just leaves the presentation. */
export function EstopKey() {
  useEffect(() => {
    const k = (e: KeyboardEvent) => {
      if (e.key !== "Escape") return;
      if (usePresentation.getState().active && !anyMotion()) return;
      void simPost("/api/estop", { on: true }).catch(() => undefined);
      stopLoop();
    };
    window.addEventListener("keydown", k);
    return () => window.removeEventListener("keydown", k);
  }, []);
  return null;
}

export function Estop({ floating = false, right = 14 }: { floating?: boolean; right?: number }) {
  const on = useBench((s) => s.state?.estop ?? false);
  const toggle = (v: boolean) => {
    void simPost("/api/estop", { on: v }).catch(() => undefined);
    if (v) stopLoop();
  };
  return (
    <button
      onClick={() => toggle(!on)}
      className={`${floating ? "absolute top-[14px] z-[70] h-[44px] px-corners px-corners-sm" : "h-full"} px-5 uppercase tracking-[0.1em] text-[12px] font-bold flex items-center gap-3`}
      style={{ background: on ? "var(--white)" : "var(--red)", color: "var(--black)", ...(floating ? { right } : {}) }}
      title="Esc = E-stop"
    >
      {on ? "Release E-stop" : "■ E-stop"}
      {!on && <span className="text-[9px] font-normal px-1" style={{ border: "1px solid #0e0e0e88" }}>ESC</span>}
    </button>
  );
}

function Status() {
  const st = useBench((s) => s.state);
  const running = useBench((s) => s.running);
  const loop = useLoop((s) => s.running);
  const coll = st?.collisions?.length ?? 0;
  const moving = st ? Object.entries(st.arms).filter(([, a]) => a.moving || a.busy) : [];
  return (
    <div className="flex items-center gap-4 px-4 h-full text-[11px] whitespace-nowrap">
      <span className="flex items-center gap-2">
        <span className={`dot ${running || loop ? "warn blink" : "ok"}`} />
        {loop ? "loop running" : running ? "test running" : "idle"}
      </span>
      {moving.map(([n, a]) => (
        <span key={n} className="text-yellow">
          {n}: {a.busy || "moving"}
        </span>
      ))}
      {coll > 0 && <span className="text-red">⚠ {coll} contact{coll > 1 ? "s" : ""}</span>}
      <span className="text-grey tabular">t={st ? st.t.toFixed(1) : "–"}s</span>
    </div>
  );
}

export function BottomBar() {
  return (
    <div
      className="absolute left-[14px] right-[14px] bottom-[14px] h-[52px] flex items-stretch z-20 text-[12px]"
      style={{ background: "var(--glass-strong)", border: "1px solid var(--line)", backdropFilter: "blur(10px)" }}
    >
      <ModeSwitch />
      <div className="w-px" style={{ background: "var(--line)" }} />
      <Override />
      <div className="w-px" style={{ background: "var(--line)" }} />
      <Home />
      <div className="w-px" style={{ background: "var(--line)" }} />
      <Status />
      <div className="flex-1" />
      <Estop />
    </div>
  );
}
