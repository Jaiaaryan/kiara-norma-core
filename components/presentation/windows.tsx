"use client";
// Floating windows of the presentation: one sentence per step, ka-ignite look (black glass, pixel corners, one yellow).
import type { CSSProperties, ReactNode } from "react";
import { LOOP_PHASES, useLoop, type LoopIteration } from "@/lib/loop";
import { STEPS } from "@/lib/presentation";

const num = (i: number) => String(i + 1).padStart(2, "0");

function Win({ title, style, children, pad = true }: { title: string; style?: CSSProperties; children: ReactNode; pad?: boolean }) {
  return (
    <div className="pz-win" style={style}>
      <div className="pz-float">
        <div className="glass-strong px-corners">
          <div className="pz-bar">
            <span className="t-label">{title}</span>
            <span className="pz-dots">
              <i />
              <i />
              <i />
            </span>
          </div>
          <div className={pad ? "pz-body" : ""}>{children}</div>
        </div>
      </div>
    </div>
  );
}

/** "*accent*" -> yellow */
function Sentence({ text, sub }: { text: string; sub?: string }) {
  return (
    <>
      <p className="pz-sentence">{text.split("*").map((s, i) => (i % 2 ? <em key={i}>{s}</em> : <span key={i}>{s}</span>))}</p>
      {sub && <p className="pz-sub">{sub}</p>}
    </>
  );
}

function Chips({ items, first = false }: { items: string[]; first?: boolean }) {
  return (
    <div style={{ display: "flex", gap: 8, flexWrap: "wrap", marginTop: 18 }}>
      {items.map((c, i) => (
        <span key={c} className={`pz-chip ${first && i === 0 ? "y" : ""}`}>
          {c}
        </span>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ step 2: terminal
function Terminal() {
  const line = (delay: number, children: ReactNode, color = "var(--white)") => (
    <div className="pz-type" style={{ animationDelay: `${delay}s`, color }}>
      {children}
    </div>
  );
  return (
    <div style={{ fontSize: "clamp(12px,1vw,17px)", lineHeight: 1.7 }}>
      {line(0.9, <>$ agent &quot;switch relay 1 once per second&quot;</>, "var(--yellow)")}
      {line(2.2, "reading the Automation HAT docs ...", "var(--grey)")}
      {line(3.4, "writing relay_blink.py ...", "var(--grey)")}
      {line(4.6, "deployed to the Raspberry Pi")}
      {line(5.8, <>done in 41 s. looks right to me.</>)}
      <div className="pz-type" style={{ animationDelay: "7s", marginTop: 10 }}>
        <span className="pz-chip y">but does the relay agree?</span>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ step 3: the open loop
function OpenLoop() {
  const box = (x: number, y: number, t: string, s: string, o: { accent?: boolean; human?: boolean } = {}) => (
    <g>
      <rect
        x={x}
        y={y}
        width={196}
        height={62}
        fill={o.accent ? "var(--yellow)" : "#0e0e0e"}
        stroke={o.human ? "var(--red)" : o.accent ? "var(--yellow)" : "var(--line-strong)"}
        strokeWidth={o.human ? 2 : 1}
        strokeDasharray={o.human ? "6 5" : undefined}
      />
      <text x={x + 14} y={y + 27} fontSize={14} fill={o.accent ? "var(--black)" : o.human ? "var(--red)" : "var(--white)"} style={{ letterSpacing: "0.06em" }}>
        {t}
      </text>
      <text x={x + 14} y={y + 47} fontSize={11} fill={o.accent ? "#0e0e0eaa" : "var(--grey)"}>
        {s}
      </text>
    </g>
  );
  const arrow = (d: string, dashed = false) => <path d={d} fill="none" stroke={dashed ? "var(--red)" : "var(--line-strong)"} strokeWidth={1.5} strokeDasharray={dashed ? "5 5" : undefined} markerEnd="url(#pz-arr)" />;
  return (
    <svg viewBox="0 0 470 262" width="100%" style={{ display: "block", fontFamily: "var(--font-ui)" }}>
      <defs>
        <marker id="pz-arr" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="8" markerHeight="8" orient="auto">
          <path d="M0 0 L8 4 L0 8 z" fill="var(--white)" />
        </marker>
      </defs>
      {box(10, 14, "AGENT CODES", "minutes", { accent: true })}
      {box(264, 14, "FLASH", "copy, run, wait")}
      {box(264, 186, "MEASURE BY HAND", "probes, multimeter, scope", { human: true })}
      {box(10, 186, "PROMPT AGAIN", "type what you saw", { human: true })}
      {arrow("M210 45 H258")}
      {arrow("M362 80 V180", true)}
      {arrow("M258 217 H212", true)}
      {arrow("M108 180 V82", true)}
      {/* pixel person in the middle */}
      <g fill="var(--red)" transform="translate(218 96)">
        <rect x={10} y={0} width={14} height={14} />
        <rect x={4} y={18} width={26} height={22} />
        <rect x={-3} y={18} width={5} height={18} />
        <rect x={32} y={18} width={5} height={18} />
        <rect x={6} y={42} width={9} height={18} />
        <rect x={19} y={42} width={9} height={18} />
      </g>
      <text x={235} y={176} fontSize={11} textAnchor="middle" fill="var(--red)" style={{ letterSpacing: "0.1em" }}>
        A HUMAN CLOSES IT
      </text>
    </svg>
  );
}

// ------------------------------------------------------------------------------------------ step 4: live loop
function Spark({ it }: { it: LoopIteration }) {
  const tl = it.timeline;
  if (!tl || tl.samples.length < 2) return <div style={{ height: 26 }} />;
  const W = 320,
    hi = tl.high ?? 5,
    lo = tl.low ?? 0,
    mid = (hi + lo) / 2,
    T = tl.window_s || tl.samples[tl.samples.length - 1][0] || 1;
  let d = "";
  let py = 0;
  tl.samples.forEach(([t, v], i) => {
    const x = (t / T) * W,
      y = v > mid ? 4 : 22;
    d += i === 0 ? `M${x.toFixed(1)} ${y}` : `H${x.toFixed(1)}${y !== py ? ` V${y}` : ""}`;
    py = y;
  });
  return (
    <svg viewBox={`0 0 ${W} 26`} width="100%" height={26} preserveAspectRatio="none" style={{ display: "block" }}>
      <path d={d} fill="none" stroke={it.verdict === "pass" ? "var(--green)" : it.verdict === "fail" ? "var(--red)" : "var(--white)"} strokeWidth={2} vectorEffect="non-scaling-stroke" />
    </svg>
  );
}

function LiveLoop() {
  const phase = useLoop((s) => s.phase);
  const its = useLoop((s) => s.iterations);
  const message = useLoop((s) => s.message);
  const spec = useLoop((s) => s.spec);
  const done = phase === "done";
  const idx = LOOP_PHASES.findIndex((p) => p.id === phase);
  return (
    <div style={{ fontSize: "clamp(11px,.85vw,14px)" }}>
      <div style={{ display: "flex", gap: 4, flexWrap: "wrap" }}>
        {LOOP_PHASES.map((p, i) => {
          const on = p.id === phase;
          return (
            <span
              key={p.id}
              className="pz-chip"
              style={{
                background: on ? "var(--yellow)" : "transparent",
                color: on ? "var(--black)" : done || i < idx ? "var(--white)" : "var(--grey)",
                borderColor: on ? "var(--yellow)" : done || i < idx ? "var(--line-strong)" : "var(--line)",
              }}
            >
              {p.label}
            </span>
          );
        })}
      </div>
      <div className="text-grey" style={{ margin: "10px 0 4px" }}>
        SPEC <span style={{ color: "var(--white)" }}>{spec}</span>
      </div>
      {its.map((it) => (
        <div key={it.n} style={{ borderTop: "1px dashed var(--line-dash)", padding: "8px 0 4px" }}>
          <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
            <span style={{ color: "var(--yellow)" }}>v{it.version}</span>
            <span className="text-grey" style={{ textTransform: "uppercase", letterSpacing: "0.06em" }}>
              {it.author === "vibe" ? "vibe-coded" : `agent fix${it.changeSummary ? `: ${it.changeSummary}` : ""}`}
            </span>
            <span style={{ flex: 1 }} />
            <span
              className="pz-chip"
              style={
                it.verdict === "pass"
                  ? { background: "var(--green)", color: "var(--black)", borderColor: "var(--green)" }
                  : it.verdict === "fail" || it.verdict === "error"
                    ? { background: "var(--red)", color: "var(--black)", borderColor: "var(--red)" }
                    : {}
              }
            >
              {it.verdict ? it.verdict : <span className="pz-blink">measuring</span>}
            </span>
          </div>
          <Spark it={it} />
          <div style={{ fontSize: "clamp(14px,1.25vw,22px)", minHeight: "1.4em" }}>
            {it.measuredText ? (
              <>
                measured: <span style={{ color: it.verdict === "pass" ? "var(--green)" : it.verdict === "fail" ? "var(--red)" : "var(--white)" }}>{it.measuredText}</span>
              </>
            ) : (
              <span className="text-grey">…</span>
            )}
          </div>
        </div>
      ))}
      <div style={{ borderTop: "1px dashed var(--line-dash)", paddingTop: 8, display: "flex", gap: 8, alignItems: "center", minHeight: 30 }}>
        {done ? <span className="pz-chip" style={{ background: "var(--green)", color: "var(--black)", borderColor: "var(--green)" }}>loop closed</span> : <span className="dot pz-blink" style={{ width: 8, height: 8, background: "var(--yellow)", display: "inline-block" }} />}
        <span>{message || "starting"}</span>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ the steps
const LOW_LEFT: CSSProperties = { left: "4vw", bottom: "9vh", width: "min(54vw, 940px)" };

export function StepWindows({ step }: { step: number }) {
  const def = STEPS[step];
  const title = `${num(step)} · ${def.kicker}`;
  let body: ReactNode = null;
  switch (def.id) {
    case "thanks":
      body = (
        <Win title={`${num(step)} · ka-ignite hackathon`} style={{ right: "3.5vw", bottom: "7vh", width: "min(44vw, 800px)" }}>
          <h1 className="pz-huge" style={{ fontSize: "clamp(70px,8.6vw,170px)" }}>
            Thank
            <br />
            you
          </h1>
          <div style={{ height: 18 }} />
          <Sentence text={def.sentence} />
          <Chips items={["Track: Physical AI", "NormaCore ElRobot", "KIT maker space"]} first />
        </Win>
      );
      break;
    case "agents":
      body = (
        <>
          <Win title={title} style={LOW_LEFT}>
            <Sentence text={def.sentence} />
          </Win>
          <Win title="agent · terminal" style={{ right: "4vw", top: "15vh", width: "min(34vw, 520px)" }}>
            <Terminal />
          </Win>
        </>
      );
      break;
    case "bottleneck":
      body = (
        <>
          <Win title={title} style={LOW_LEFT}>
            <Sentence text={def.sentence} />
          </Win>
          <Win title="today · the loop is open" style={{ right: "4vw", top: "13vh", width: "min(34vw, 520px)" }}>
            <OpenLoop />
          </Win>
        </>
      );
      break;
    case "loop":
      body = (
        <div style={{ position: "absolute", left: "1.6vw", top: 58, width: "min(35vw, 580px)", display: "flex", flexDirection: "column", gap: 12 }}>
          <Win title={title} style={{ position: "relative" }}>
            <p className="pz-sentence" style={{ fontSize: "clamp(20px,1.9vw,38px)" }}>
              {def.sentence.split("*").map((s, i) => (i % 2 ? <em key={i}>{s}</em> : <span key={i}>{s}</span>))}
            </p>
          </Win>
          <Win title="live · agent loop on the twin" style={{ position: "relative" }}>
            <LiveLoop />
          </Win>
        </div>
      );
      break;
    case "goal":
      body = (
        <Win title={title} style={{ left: 0, right: 0, bottom: "10vh", margin: "0 auto", width: "fit-content", maxWidth: "80vw" }}>
          <p className="pz-sentence" style={{ fontSize: "clamp(34px,4.4vw,86px)" }}>
            {def.sentence.split("*").map((s, i) => (i % 2 ? <em key={i}>{s}</em> : <span key={i}>{s}</span>))}
          </p>
          <p className="pz-sub">{def.sub}</p>
        </Win>
      );
      break;
    case "rig":
      body = (
        <>
          <Win title={title} style={{ left: "4vw", bottom: "6vh", width: "min(66vw, 1160px)" }}>
            <Sentence text={def.sentence} />
            <Chips items={["2 x ElRobot", "2 probes", "Extech EX330", "cameras + AI", "Automation HAT"]} />
          </Win>
          <Win title="the real rig · photo" style={{ right: "4vw", top: "11vh", width: "min(24vw, 400px)" }} pad={false}>
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src="/venue/rig_overview.jpg" alt="The hackathon rig: ElRobot, Automation HAT, Extech multimeter, marker sheets" style={{ display: "block", width: "100%", aspectRatio: "3 / 3.4", objectFit: "cover", objectPosition: "50% 60%" }} />
          </Win>
        </>
      );
      break;
    case "demo":
      body = (
        <Win title={title} style={{ left: 0, right: 0, bottom: "12vh", margin: "0 auto", width: "fit-content", maxWidth: "86vw" }}>
          <h1 className="pz-huge" style={{ fontSize: "clamp(70px,9vw,180px)" }}>
            Live demo
          </h1>
          <p className="pz-sub">{def.sub}</p>
          <div style={{ marginTop: 14 }} className="text-grey">
            <span className="pz-key">→</span> hands over to the app
          </div>
        </Win>
      );
      break;
  }
  return <div style={{ position: "absolute", inset: 0 }}>{body}</div>;
}
