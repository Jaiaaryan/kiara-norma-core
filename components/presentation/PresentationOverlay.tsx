"use client";
import { useEffect } from "react";
import { nextStep, prevStep, startPresentation, STEPS, stopPresentation, usePresentation } from "@/lib/presentation";
import { useLoop } from "@/lib/loop";
import { useBench } from "@/lib/store";
import { simPost } from "@/lib/sim";
import { setView } from "@/lib/view";
import { StepWindow } from "./windows";

const CSS = `
.pz-root{position:absolute;inset:0;z-index:60;pointer-events:none;color:var(--white)}
.pz-fade{position:absolute;inset:0;background:#070707;opacity:0;transition:opacity .42s ease}
.pz-fade.on{opacity:1}
.pz-vignette{position:absolute;inset:0;background:linear-gradient(0deg,#000b,transparent 31%)}
.pz-win{position:absolute;left:3vw;bottom:4vh;width:fit-content;max-width:min(60vw,900px,calc(94vw - 325px));animation:pz-in .32s var(--ease) both}
.pz-card{padding:clamp(12px,1.35vw,22px) clamp(18px,2vw,34px);background:#101010e8}
.pz-title{font-family:var(--font-sans-x);font-size:clamp(28px,min(3.35vw,6.4vh),60px);font-weight:680;line-height:1.04;letter-spacing:-.043em;margin:0;text-wrap:pretty}
.pz-win.live .pz-title{font-size:clamp(24px,min(2.6vw,5.2vh),44px)}
.pz-title em,.pz-hint kbd{font-style:normal;color:var(--yellow)}
.pz-hint{margin:8px 0 0;color:var(--white);font-size:12px}
.pz-top{position:absolute;bottom:4vh;right:3vw;padding:9px 13px;font-size:12px;white-space:nowrap;display:flex;align-items:center;gap:12px}
.pz-top button{pointer-events:auto;color:inherit;cursor:pointer}.pz-top button:disabled{opacity:.45}.pz-pips{display:flex;gap:5px}
.pz-pips i{width:12px;height:5px;background:var(--line-strong)}
.pz-pips i.on{width:24px;background:var(--yellow)}
@keyframes pz-in{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
@media (max-width:1100px){.pz-pips{display:none}}
@media (prefers-reduced-motion: reduce){.pz-win{animation:none}.pz-fade{transition:none}}
`;

function exitPresentation() {
  const bench = useBench.getState();
  if (useLoop.getState().running || bench.running || Object.values(bench.state?.arms ?? {}).some((arm) => arm.moving || arm.busy)) {
    void simPost("/api/estop", { on: true }).catch(() => undefined);
  }
  stopPresentation();
}

function Driver() {
  const active = usePresentation((s) => s.active);
  useEffect(() => {
    if (!new URLSearchParams(window.location.search).has("present")) return;
    let done = false;
    const go = () => {
      if (done) return;
      startPresentation();
      done = usePresentation.getState().active;
    };
    go();
    return done ? undefined : useBench.subscribe(go);
  }, []);
  useEffect(() => {
    if (!active) {
      const { nav, rigReady } = usePresentation.getState();
      if (nav > 0) setView(rigReady ? "cell" : "iso");
      return;
    }
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowRight") {
        if (!e.repeat) nextStep();
      } else if (e.key === "ArrowLeft") {
        if (!e.repeat) prevStep();
      } else if (e.key === "Escape") {
        exitPresentation();
      } else return;
      e.preventDefault();
      e.stopImmediatePropagation();
    };
    window.addEventListener("keydown", key, true);
    return () => window.removeEventListener("keydown", key, true);
  }, [active]);
  return null;
}

export function PresentationOverlay() {
  const active = usePresentation((s) => s.active);
  const fade = usePresentation((s) => s.fade);
  const step = usePresentation((s) => s.step);
  const nav = usePresentation((s) => s.nav);
  const running = useLoop((s) => s.running);
  const error = usePresentation((s) => s.error);
  return (
    <>
      <Driver />
      {active && (
        <div className="pz-root">
          <style>{CSS}</style>
          <div className="pz-vignette" />
          {!fade && (nav > 0 || error) && <StepWindow key={nav} step={step} />}
          <div className={`pz-fade ${fade ? "on" : ""}`} />
          <div className="pz-top glass px-corners px-corners-sm" aria-label={`Slide ${step + 1} of ${STEPS.length}`}>
            <span className="pz-pips" aria-hidden="true">
              {STEPS.map((slide, i) => <i key={slide.id} className={i === step ? "on" : ""} />)}
            </span>
            <span>{step + 1} / {STEPS.length}</span>
            <button disabled={fade || step === 0} onClick={prevStep}>← Back</button>
            <button disabled={fade || (step === STEPS.length - 1 && running)} onClick={nextStep}>Next →</button>
            <button onClick={exitPresentation}>Exit · Esc</button>
          </div>
        </div>
      )}
    </>
  );
}
