"use client";
// The DOM half of the presentation: black curtain for cuts, floating ka-ignite style windows, progress bar, keys.
import { useEffect, useState } from "react";
import { goToStep, LOOP_STEP, nextStep, prevStep, restartPresentation, startPresentation, STEPS, stopPresentation, TOTAL_S, usePresentation } from "@/lib/presentation";
import { useLoop } from "@/lib/loop";
import { useBench } from "@/lib/store";
import { setView } from "@/lib/view";
import { StepWindows } from "./windows";

const CSS = `
.pz-root{position:absolute;inset:0;z-index:60;pointer-events:none;font-family:var(--font-ui);color:var(--white)}
.pz-fade{position:absolute;inset:0;background:#070707;opacity:0;transition:opacity .42s ease}
.pz-fade.on{opacity:1}
.pz-vignette{position:absolute;inset:0;background:radial-gradient(ellipse at 50% 45%,transparent 55%,#00000070 100%)}
.pz-win{position:absolute;animation:pz-in .7s var(--ease) both}
.pz-win>.pz-float{animation:pz-float 7s ease-in-out infinite}
.pz-win:nth-of-type(2){animation-delay:.28s}.pz-win:nth-of-type(2)>.pz-float{animation-delay:-2.3s}
.pz-win:nth-of-type(3){animation-delay:.5s}.pz-win:nth-of-type(3)>.pz-float{animation-delay:-4.1s}
.pz-win:nth-of-type(4){animation-delay:.7s}.pz-win:nth-of-type(4)>.pz-float{animation-delay:-5.3s}
.pz-bar{display:flex;align-items:center;justify-content:space-between;gap:16px;padding:7px 14px;border-bottom:1px solid var(--line)}
.pz-dots{display:flex;gap:4px}.pz-dots i{width:6px;height:6px;background:var(--line-strong)}.pz-dots i:last-child{background:var(--yellow)}
.pz-body{padding:20px 26px 24px}
.pz-sentence{font-size:clamp(24px,2.55vw,50px);line-height:1.22;letter-spacing:-0.01em;margin:0;text-wrap:balance}
.pz-sentence em{font-style:normal;color:var(--yellow)}
.pz-sub{font-size:clamp(13px,1.05vw,20px);color:var(--grey);margin:12px 0 0}
.pz-huge{font-family:var(--font-title);text-transform:uppercase;line-height:.86;color:var(--yellow);font-size:clamp(90px,12.5vw,240px);margin:0;letter-spacing:.01em}
.pz-chip{display:inline-block;border:1px solid var(--line-strong);padding:3px 10px;font-size:clamp(10px,.8vw,14px);text-transform:uppercase;letter-spacing:.08em;color:var(--white)}
.pz-chip.y{background:var(--yellow);color:var(--black);border-color:var(--yellow)}
.pz-top{position:absolute;top:14px;left:50%;transform:translateX(-50%);display:flex;align-items:center;gap:14px;height:30px;padding:0 12px;pointer-events:auto;font-size:11px;white-space:nowrap}
.pz-pips{display:flex;gap:4px}.pz-pips button{width:18px;height:8px;background:var(--line);border:0;padding:0}
.pz-pips button.done{background:var(--white)}.pz-pips button.on{background:var(--yellow);width:30px}
.pz-key{border:1px solid var(--line-strong);padding:0 5px;color:var(--grey);font-size:10px}
.pz-blink{animation:pz-blink 1s steps(2,end) infinite}
.pz-type{overflow:hidden;white-space:nowrap;width:0;animation:pz-type 1.1s steps(28,end) forwards}
@keyframes pz-in{from{opacity:0;transform:translateY(22px)}to{opacity:1;transform:none}}
@keyframes pz-float{0%,100%{transform:translateY(0)}50%{transform:translateY(-5px)}}
@keyframes pz-blink{0%{opacity:1}50%{opacity:.15}}
@keyframes pz-type{to{width:100%}}
`;

function fmt(s: number) {
  const t = Math.max(0, Math.floor(s));
  return `${Math.floor(t / 60)}:${String(t % 60).padStart(2, "0")}`;
}

function TopBar() {
  const step = usePresentation((s) => s.step);
  const autoplay = usePresentation((s) => s.autoplay);
  const startedAt = usePresentation((s) => s.startedAt);
  const [, tick] = useState(0);
  useEffect(() => {
    const id = setInterval(() => tick((n) => n + 1), 500);
    return () => clearInterval(id);
  }, []);
  const el = (Date.now() - startedAt) / 1000;
  return (
    <div className="pz-top glass px-corners px-corners-sm">
      <span className="t-label">HardCoders</span>
      <div className="pz-pips">
        {STEPS.map((s, i) => (
          <button key={s.id} title={s.kicker} className={i === step ? "on" : i < step ? "done" : ""} onClick={() => void goToStep(i)} />
        ))}
      </div>
      <span className="tabular" style={{ color: el > TOTAL_S ? "var(--red)" : "var(--white)" }}>
        {fmt(el)} <span className="text-grey">/ {fmt(TOTAL_S)}</span>
      </span>
      <button className={`pz-chip ${autoplay ? "y" : ""}`} style={{ fontSize: 10 }} onClick={() => usePresentation.setState({ autoplay: !autoplay })}>
        auto {autoplay ? "on" : "off"}
      </button>
      <span className="text-grey">
        <span className="pz-key">←</span> <span className="pz-key">→</span> <span className="pz-key">A</span> <span className="pz-key">R</span> <span className="pz-key">ESC</span>
      </span>
    </div>
  );
}

/** Keys + autoplay + ?present=1. */
function Driver() {
  const active = usePresentation((s) => s.active);
  useEffect(() => {
    const q = new URLSearchParams(window.location.search);
    if (!q.has("present")) return;
    let done = false;
    const go = () => {
      if (done || !useBench.getState().scene) return;
      done = true;
      startPresentation({ autoplay: q.get("autoplay") === "1" });
    };
    go();
    const off = useBench.subscribe(go);
    return off;
  }, []);
  useEffect(() => {
    if (!active) return;
    // capture phase: Esc must leave the presentation, not hit the E-stop shortcut of the app
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      const k = e.key;
      let hit = true;
      if (k === "ArrowRight" || k === " " || k === "PageDown" || k === "Enter") nextStep();
      else if (k === "ArrowLeft" || k === "PageUp") prevStep();
      else if (k === "Escape") leave();
      else if (k === "a" || k === "A") usePresentation.setState((s) => ({ autoplay: !s.autoplay }));
      else if (k === "r" || k === "R") restartPresentation();
      else hit = false;
      if (hit) {
        e.preventDefault();
        e.stopImmediatePropagation();
      }
    };
    window.addEventListener("keydown", key, true);
    const id = setInterval(() => {
      const s = usePresentation.getState();
      if (!s.active || !s.autoplay || s.fade) return;
      const def = STEPS[s.step];
      const el = (Date.now() - s.stepAt) / 1000;
      const loop = useLoop.getState();
      const wait = s.step === LOOP_STEP && loop.running && el < (def.maxHoldS ?? def.holdS);
      if (el >= def.holdS && !wait) nextStep();
    }, 250);
    return () => {
      window.removeEventListener("keydown", key, true);
      clearInterval(id);
    };
  }, [active]);
  // hand the camera back: ease into the normal iso view
  useEffect(() => {
    if (active) return;
    if (usePresentation.getState().nav > 0) setTimeout(() => setView("iso"), 30);
  }, [active]);
  return null;
}

function leave() {
  stopPresentation();
}

export function PresentationOverlay() {
  const active = usePresentation((s) => s.active);
  const fade = usePresentation((s) => s.fade);
  const step = usePresentation((s) => s.step);
  const nav = usePresentation((s) => s.nav);
  return (
    <>
      <Driver />
      {active && (
        <div className="pz-root">
          <style>{CSS}</style>
          <div className="pz-vignette" />
          {nav > 0 && !fade && <StepWindows key={`${step}-${nav}`} step={step} />}
          <div className={`pz-fade ${fade ? "on" : ""}`} />
          <TopBar />
        </div>
      )}
    </>
  );
}
