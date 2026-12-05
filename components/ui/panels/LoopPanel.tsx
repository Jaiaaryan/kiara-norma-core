"use client";
// Agent loop (hero page): the program on the board, the spec, and the loop that closes itself:
// deploy -> plan -> probe -> measure -> judge -> fix -> deploy ... until the hardware agrees with the spec.
import { useMemo, useState } from "react";
import { LOOP_PHASES, resetLoop, startLoop, stopLoop, useLoop, type LoopIteration, type LoopPhase } from "@/lib/loop";
import { useBench } from "@/lib/store";
import { Btn, Chip, Section, Status, Title } from "../kit";
import { LogView } from "../LogView";
import { TimelineChart } from "../TimelineChart";

// ------------------------------------------------------------------------------------------ tiny line diff (LCS)
type DiffLine = { op: " " | "+" | "-"; text: string; n: number | null };
function lineDiff(prev: string | null, next: string): DiffLine[] {
  const b = next.replace(/\n$/, "").split("\n");
  if (prev == null) return b.map((text, i) => ({ op: " ", text, n: i + 1 }));
  const a = prev.replace(/\n$/, "").split("\n");
  const L: number[][] = Array.from({ length: a.length + 1 }, () => new Array<number>(b.length + 1).fill(0));
  for (let i = a.length - 1; i >= 0; i--) for (let j = b.length - 1; j >= 0; j--) L[i][j] = a[i] === b[j] ? L[i + 1][j + 1] + 1 : Math.max(L[i + 1][j], L[i][j + 1]);
  const out: DiffLine[] = [];
  let i = 0,
    j = 0;
  while (i < a.length || j < b.length) {
    if (i < a.length && j < b.length && a[i] === b[j]) {
      out.push({ op: " ", text: b[j], n: j + 1 });
      i++;
      j++;
    } else if (i < a.length && (j >= b.length || L[i + 1][j] >= L[i][j + 1])) out.push({ op: "-", text: a[i++], n: null });
    else out.push({ op: "+", text: b[j], n: ++j });
  }
  return out;
}

function Code({ code, prev }: { code: string; prev: string | null }) {
  const lines = useMemo(() => lineDiff(prev, code), [code, prev]);
  return (
    <div className="code py-1.5">
      {lines.map((l, i) => (
        <div key={i} className={`code-line ${l.op === "+" ? "add" : l.op === "-" ? "del" : ""}`}>
          <span className="n">{l.n ?? ""}</span>
          <span>{l.op === " " ? "" : l.op}</span>
          <span>{l.text || " "}</span>
        </div>
      ))}
    </div>
  );
}

// ------------------------------------------------------------------------------------------ stepper
const ORDER: LoopPhase[] = LOOP_PHASES.map((p) => p.id);

function Stepper() {
  const phase = useLoop((s) => s.phase);
  const iterations = useLoop((s) => s.iterations);
  const max = useLoop((s) => s.maxIterations);
  const cur = ORDER.indexOf(phase);
  const it = iterations[iterations.length - 1];
  const finished = phase === "done" || phase === "failed";
  return (
    <div>
      <div className="grid grid-cols-6 gap-1">
        {LOOP_PHASES.map((p, i) => {
          const on = p.id === phase;
          // "fix" only lights up after a failed judge; before that it is the dimmed way back to deploy
          const done = finished ? p.id !== "fix" || iterations.length > 1 : cur >= 0 && i < cur;
          const cls = on ? "on" : done ? "done" : cur < 0 && !finished ? "off" : "";
          return (
            <div key={p.id} className={`loop-step ${cls}`} title={p.hint}>
              <div className="text-[9px] tabular" style={{ color: on ? "#0e0e0e99" : "var(--grey)" }}>
                {done && !on ? <span className="text-green">✓</span> : `0${i + 1}`}
              </div>
              <div className="uppercase tracking-[0.04em] text-[10px] truncate">{p.label}</div>
            </div>
          );
        })}
      </div>
      {/* the way back: fix feeds deploy again */}
      <div className="relative h-[20px] mx-[8%]" aria-hidden>
        <div className="absolute inset-x-0 top-0 h-[10px]" style={{ borderLeft: "1px dashed var(--line-dash)", borderRight: "1px dashed var(--line-dash)", borderBottom: "1px dashed var(--line-dash)" }} />
        <span className="absolute left-[-4px] top-[-6px] text-[9px] text-yellow">▲</span>
        <span className="absolute left-1/2 -translate-x-1/2 top-[3px] px-2 text-[9px] uppercase tracking-[0.08em] text-grey whitespace-nowrap" style={{ background: "#171717" }}>
          ↺ repeat until the spec is met
        </span>
      </div>
      <div className="flex justify-between text-[10px] text-grey mt-2">
        <span>{it ? `Iteration ${it.n} of max ${max}` : `Up to ${max} iterations`}</span>
        <span>{LOOP_PHASES.find((p) => p.id === phase)?.hint ?? (phase === "done" ? "spec met" : phase === "failed" ? "gave up" : phase === "stopped" ? "stopped" : "ready")}</span>
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ iteration card
function Iteration({ it, live }: { it: LoopIteration; live: boolean }) {
  const tone = it.verdict === "pass" ? "#8dff8a66" : it.verdict === "fail" || it.verdict === "error" ? "#ff5a4e88" : "var(--line)";
  const interval = it.checks.find((c) => c.quantity === "toggle_interval");
  const expected = interval ? parseFloat(interval.expected) : null;
  return (
    <div className="p-3" style={{ border: `1px solid ${tone}`, background: "#0e0e0e66" }}>
      <div className="flex items-center gap-2 mb-2">
        <span className="t-title text-[18px]">v{it.version}</span>
        <Chip tone={it.author === "agent" ? "yellow" : "default"}>{it.author === "agent" ? "Agent fix" : "Vibe-coded"}</Chip>
        <span className="flex-1" />
        {it.verdict ? <Status s={it.verdict === "error" ? "error" : it.verdict} /> : live ? <span className="text-yellow text-[11px] dot-blink">running…</span> : null}
      </div>
      {it.changeSummary && (
        <div className="text-[11px] mb-2">
          <span className="text-grey">Change:</span> {it.changeSummary}
        </div>
      )}
      {it.timeline && <TimelineChart timeline={it.timeline} expected={Number.isFinite(expected) ? expected : null} pass={it.verdict === "pass" ? true : it.verdict === "fail" ? false : null} className="mb-2" />}
      {(it.measuredText || it.expectedText) && (
        <div className="grid grid-cols-2 gap-3 text-[11px] mb-1">
          <div>
            <div className="t-group">Measured</div>
            <span className={it.verdict === "pass" ? "text-green" : it.verdict === "fail" ? "text-red" : "text-yellow"}>{it.measuredText || "–"}</span>
          </div>
          <div>
            <div className="t-group">Spec</div>
            {it.expectedText || "–"}
          </div>
        </div>
      )}
      {it.checks.map((c, i) => (
        <div key={i} className="text-[11px] tabular">
          <Status s={c.pass == null ? "not_measured" : c.pass ? "pass" : "fail"} /> {c.label}: {c.measured == null ? "–" : `${+c.measured.toPrecision(4)} ${c.unit}`} <span className="text-grey">(spec {c.expected})</span>
        </div>
      ))}
      {it.diagnosis && (
        <div className="mt-2 pl-3 text-[12px] font-[family-name:var(--font-sans-x)] leading-[1.5]" style={{ borderLeft: "2px solid var(--yellow)" }}>
          <div className="t-group mb-0.5">Agent diagnosis</div>
          {it.diagnosis}
        </div>
      )}
      <div className="text-[10px] text-grey mt-2 tabular">
        {it.deployed ? `deployed: ${it.deployed === "sim" ? "twin (interpreted)" : it.deployed === "ssh" ? "Pi over ssh" : "by the operator"}` : "not deployed yet"}
        {it.timeline ? ` · DMM read by ${it.timeline.source === "camera" ? "camera" : "instrument interface"}` : ""}
        {it.endedAt ? ` · ${((it.endedAt - it.startedAt) / 1000).toFixed(0)} s` : ""}
      </div>
    </div>
  );
}

// ------------------------------------------------------------------------------------------ panel
export function LoopPanel() {
  const loop = useLoop();
  const dut = useBench((s) => s.dut);
  const connected = useBench((s) => s.connected);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const estop = useBench((s) => s.state?.estop);
  const testRunning = useBench((s) => s.running);
  const dmm = useBench((s) => s.scene?.instruments?.dmm);
  const benchName = useBench((s) => s.scene?.bench?.name);
  const [fast, setFast] = useState(false);
  const last = loop.iterations[loop.iterations.length - 1];
  const code = last?.code ?? dut?.code ?? null;
  const fileName = last?.name ?? dut?.name ?? "program";
  const idle = !loop.running && loop.iterations.length === 0;
  const spec = dut?.spec.text || loop.spec;
  const banner =
    loop.phase === "done"
      ? { tone: "#8dff8a", text: loop.message || "Spec met." }
      : loop.phase === "failed"
        ? { tone: "#ff5a4e", text: loop.error || loop.message || "The loop gave up." }
        : loop.phase === "stopped"
          ? { tone: "#fff066", text: "Stopped." }
          : null;
  const camRead = dmm?.has_api === false;
  return (
    <div>
      <Title sub="Agents write code in minutes. Checking it on real hardware still needs a person with a multimeter. Here the robot does that part and tells the agent what it measured.">
        Agent <span className="text-yellow">Loop</span>
      </Title>

      <Section label="01 · Task and spec">
        <div className="text-[12px] mb-2">
          <span className="text-grey">Asked of the coding agent:</span> {loop.task}
        </div>
        <div className="p-3" style={{ borderLeft: "3px solid var(--yellow)", background: "#fff0660f" }}>
          <div className="t-group mb-1">Spec the hardware must meet</div>
          <div className="text-[14px]">{spec}</div>
          {dut && dut.setup.length > 0 && (
            <details className="mt-2 text-[11px] text-grey">
              <summary className="cursor-pointer">Test wiring on the board</summary>
              <ul className="dash-list mt-1">
                {dut.setup.map((s, i) => (
                  <li key={i}>{s}</li>
                ))}
              </ul>
            </details>
          )}
        </div>
      </Section>

      <Section label="02 · Loop">
        <Stepper />
        <div className="flex items-center gap-2 mt-3">
          {!loop.running ? (
            <Btn variant="cta" arrow disabled={!connected || estop || testRunning} onClick={() => startLoop({ demo: fast })}>
              {idle ? "Start loop" : "Run again"}
            </Btn>
          ) : (
            <Btn variant="danger" onClick={stopLoop}>
              Stop
            </Btn>
          )}
          <Btn disabled={loop.running || idle} onClick={() => resetLoop()} title="Put the original program back on the board and clear the history">
            Reset
          </Btn>
          <label className="flex items-center gap-2 text-[11px] text-grey ml-auto" title="Sim only: probe points from ground truth and readings over the instrument interface, no AI vision. Same loop, less waiting.">
            <input type="checkbox" className="check" checked={fast} disabled={loop.running || mode === "real"} onChange={(e) => setFast(e.target.checked)} /> fast demo
          </label>
        </div>
        {loop.running && loop.message && <div className="text-[12px] text-yellow mt-2">{loop.message}</div>}
        {estop && <div className="text-[11px] text-red mt-2">E-stop is latched. Release it in the bottom bar first.</div>}
        {banner && (
          <div className="mt-3 p-3 text-[13px]" style={{ background: `${banner.tone}1a`, border: `1px solid ${banner.tone}88` }}>
            {banner.text}
            {loop.phase === "done" && loop.iterations.length > 1 && <span className="text-grey"> {loop.iterations.length} versions, no human in between.</span>}
          </div>
        )}
      </Section>

      <Section
        label="03 · Program"
        right={
          code ? (
            <span className="flex items-center gap-1.5">
              <span className="text-[11px] text-grey">{fileName}</span>
              <Chip>v{last?.version ?? dut?.version ?? 1}</Chip>
              <span className="whitespace-nowrap">
                <Chip tone={last?.author === "agent" ? "yellow" : "default"}>{last?.author === "agent" ? "Agent fix" : "Vibe-coded"}</Chip>
              </span>
            </span>
          ) : undefined
        }
      >
        {code ? (
          <>
            <Code code={code} prev={last?.prevCode ?? null} />
            {last?.prevCode && <div className="text-[10px] text-grey mt-1">Red: removed by the agent. Green: added. Compared with v{last.version - 1}.</div>}
          </>
        ) : (
          <div className="text-[11px] text-grey p-3" style={{ border: "1px dashed var(--line-dash)" }}>
            No program found on this board. The loop needs a board with a program and a spec (Automation HAT). Start the loop to see it with the built-in example.
          </div>
        )}
      </Section>

      <Section label={`04 · Iterations${loop.iterations.length ? ` · ${loop.iterations.length}` : ""}`}>
        {loop.iterations.length === 0 ? (
          <div className="text-[11px] text-grey">Nothing measured yet. Each iteration shows what the multimeter saw over time, the verdict and what the agent changed.</div>
        ) : (
          <div className="flex flex-col gap-2">
            {[...loop.iterations].reverse().map((it, i) => (
              <Iteration key={it.n} it={it} live={loop.running && i === 0} />
            ))}
          </div>
        )}
      </Section>

      <Section label="How this run works">
        <ul className="dash-list text-[11px] text-grey">
          <li>
            <span className="text-white">{mode === "real" ? "Real bench" : "Simulation"}</span>
            {benchName ? ` · ${benchName}` : ""}
          </li>
          <li>
            <span className="text-white">Deploy:</span>{" "}
            {mode === "real" ? "the program is copied to the Pi over ssh (dut.ssh in the bench yaml). Without ssh you get a dialog and copy it yourself." : "the twin interprets the program and switches the relay of the simulated board."}
          </li>
          <li>
            <span className="text-white">Measure:</span> black probe on GND, red probe on the relay output, then the multimeter is watched for a few seconds.{" "}
            {camRead
              ? mode === "real"
                ? `The ${dmm?.model ?? "meter"} has no interface: the camera reads its display.`
                : `The ${dmm?.model ?? "meter"} has no interface. In simulation the reading comes from the sim, on the real bench the camera reads the display.`
              : mode === "real"
                ? "Read over SCPI when configured, else by camera."
                : "Read over the sim interface, the camera view is the cross-check."}
          </li>
          <li>
            <span className="text-white">Fix:</span> the coding agent gets the spec, the program and the measured numbers. Nothing else.
          </li>
        </ul>
      </Section>

      <Section label="Log">
        <LogView max={30} />
      </Section>
    </div>
  );
}
