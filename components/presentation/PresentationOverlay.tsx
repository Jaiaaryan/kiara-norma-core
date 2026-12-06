"use client";
import { useEffect } from "react";
import {
  finishPresentation, loadPresentation, nextStep, prevStep, resumeCamera, SHOWCASE, SHOWCASE_MS, startPresentation, STEPS, usePresentation,
} from "@/lib/presentation";
import { StepWindow } from "./windows";

const CSS = `
.pz-root{position:absolute;inset:0;z-index:60;pointer-events:none;color:var(--white)}
.pz-fade{position:absolute;inset:0;background:#070707;opacity:0;transition:opacity .42s ease}
.pz-fade.on{opacity:1}
.pz-vignette{position:absolute;inset:0;background:linear-gradient(0deg,#000b,transparent 34%)}
.pz-win{position:absolute;left:3vw;bottom:4vh;width:fit-content;max-width:min(62vw,940px,calc(94vw - 420px));animation:pz-in .42s var(--ease) both}
.pz-card{padding:clamp(14px,1.5vw,24px) clamp(18px,2.1vw,36px);background:#101010e8}
.pz-kicker{display:flex;gap:14px;align-items:center;font-family:var(--font-departure),monospace;font-size:clamp(11px,.85vw,14px);letter-spacing:.14em;text-transform:uppercase;color:var(--yellow);margin:0 0 10px}
.pz-count{color:var(--grey);letter-spacing:.08em}
.pz-title{font-family:var(--font-sans-x);font-size:clamp(28px,min(3.2vw,6.2vh),58px);font-weight:680;line-height:1.05;letter-spacing:-.043em;margin:0;text-wrap:balance}
.pz-win.hero .pz-title{font-size:clamp(46px,min(6.4vw,11vh),118px);letter-spacing:-.05em}
.pz-sub{margin:10px 0 0;font-size:clamp(15px,1.25vw,22px);color:var(--white);opacity:.86;text-wrap:balance}
.pz-win.hero .pz-sub{font-size:clamp(18px,1.7vw,30px)}
.pz-title em,.pz-sub em{font-style:normal;color:var(--yellow)}
.pz-ok{color:var(--yellow)}
.pz-swap{animation:pz-swap .34s var(--ease) both}
.pz-bar{display:flex;gap:5px;margin-top:14px}
.pz-bar i{flex:1;height:4px;min-width:26px;background:var(--line-strong);transition:background .3s}
.pz-bar i.done{background:#fff06688}.pz-bar i.on{background:var(--yellow)}
.pz-top{position:absolute;bottom:4vh;right:3vw;padding:9px 13px;font-size:12px;white-space:nowrap;display:flex;align-items:center;gap:12px}
.pz-top button{pointer-events:auto;color:inherit;cursor:pointer}.pz-top button:disabled{opacity:.45}.pz-pips{display:flex;gap:5px}
.pz-pips i{width:12px;height:5px;background:var(--line-strong)}
.pz-pips i.on{width:24px;background:var(--yellow)}
.pz-free{position:absolute;top:3vh;left:50%;transform:translateX(-50%);padding:9px 14px;font-size:12px;display:flex;gap:14px;align-items:center;animation:pz-in .3s var(--ease) both}
.pz-free button{pointer-events:auto;color:var(--black);background:var(--yellow);padding:3px 10px;cursor:pointer}
.pz-hint{position:absolute;top:3vh;right:3vw;font-size:11px;color:var(--grey);opacity:.75}
.pz-root kbd{font-family:inherit;color:var(--yellow)}
@keyframes pz-in{from{opacity:0;transform:translateY(16px)}to{opacity:1;transform:none}}
@keyframes pz-swap{from{opacity:0;transform:translateX(-14px)}to{opacity:1;transform:none}}
@media (max-width:1100px){.pz-pips{display:none}}
@media (prefers-reduced-motion: reduce){.pz-win,.pz-swap{animation:none}.pz-fade{transition:none}}
`;

const exitPresentation = finishPresentation;

/** Loads the recordings and starts (this tab is /present; it never talks to the sim server). */
function Driver() {
  const active = usePresentation((s) => s.active);
  const step = usePresentation((s) => s.step);
  const board = usePresentation((s) => s.board);
  const free = usePresentation((s) => s.free);
  const nav = usePresentation((s) => s.nav);
  useEffect(() => {
    let live = true;
    void loadPresentation().then((ok) => ok && live && startPresentation());
    return () => {
      live = false;
    };
  }, []);
  // montage: next board every SHOWCASE_MS (paused while the viewer looks around)
  useEffect(() => {
    if (!active || free || !STEPS[step].showcase || board >= SHOWCASE.length - 1) return;
    const t = setTimeout(() => usePresentation.setState((s) => ({ board: Math.min(SHOWCASE.length - 1, s.board + 1) })), board === 0 ? SHOWCASE_MS + 600 : SHOWCASE_MS);
    return () => clearTimeout(t);
  }, [active, free, step, board, nav]);
  useEffect(() => {
    if (!active) return;
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (t && (t.tagName === "INPUT" || t.tagName === "TEXTAREA" || t.isContentEditable)) return;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (e.key === "ArrowRight" || e.key === " " || e.key === "PageDown") {
        if (!e.repeat) nextStep();
      } else if (e.key === "ArrowLeft" || e.key === "PageUp") {
        if (!e.repeat) prevStep();
      } else if (e.key === "r" || e.key === "R") {
        resumeCamera();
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
  const free = usePresentation((s) => s.free);
  const error = usePresentation((s) => s.error);
  return (
    <>
      <Driver />
      {active && (
        <div className="pz-root">
          <style>{CSS}</style>
          <div className="pz-vignette" />
          {!fade && (nav > 0 || error) && <StepWindow key={step} step={step} />}
          <div className={`pz-fade ${fade ? "on" : ""}`} />
          {free ? (
            <div className="pz-free glass px-corners px-corners-sm">
              <span>Free camera · drag to orbit · scroll to zoom · right-drag to pan</span>
              <button onClick={resumeCamera}>Resume · R</button>
            </div>
          ) : (
            !fade && <div className="pz-hint">drag to look around</div>
          )}
          <div className="pz-top glass px-corners px-corners-sm" aria-label={`Slide ${step + 1} of ${STEPS.length}`}>
            <span className="pz-pips" aria-hidden="true">
              {STEPS.map((slide, i) => <i key={slide.id} className={i === step ? "on" : ""} />)}
            </span>
            <span>{step + 1} / {STEPS.length}</span>
            <button disabled={fade || step === 0} onClick={prevStep}>← Back</button>
            <button disabled={fade} onClick={nextStep}>{step === STEPS.length - 1 ? "Open twin →" : "Next →"}</button>
            <button onClick={exitPresentation}>Exit · Esc</button>
          </div>
        </div>
      )}
    </>
  );
}
