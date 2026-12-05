"use client";
// Agent loop (hero page): the program on the board, the spec, and the loop that closes itself:
// deploy -> plan -> probe -> measure -> judge -> fix -> deploy ... until the hardware agrees with the spec.
import { useMemo, useState } from "react";
import { aiPost } from "@/lib/executor";
import { simPost } from "@/lib/sim";
import { LOOP_PHASES, loopBlocker, resetLoop, startLoop, stopLoop, useLoop, type LoopIteration, type LoopPhase, type PiProgram } from "@/lib/loop";
import { usePresentation } from "@/lib/presentation";
import { useBench, useSettings } from "@/lib/store";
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
  const vibe = useLoop((s) => s.workflow === "vibe");
  const phases = LOOP_PHASES.filter((step) => step.id !== (vibe ? "fix" : "code"));
  const cur = ORDER.indexOf(phase);
  const it = iterations[iterations.length - 1];
  const finished = phase === "done" || phase === "failed";
  return (
    <div>
      <div className="grid gap-1 grid-cols-6">
        {phases.map((p, i) => {
          const on = p.id === phase;
          // "fix" only lights up after a failed judge; before that it is the dimmed way back to deploy
          const done = p.id === "code" ? vibe : phase === "done" ? p.id !== "fix" || iterations.length > 1 : cur >= 0 && ORDER.indexOf(p.id) < cur;
          const cls = on ? "on" : done ? "done" : cur < 0 && !finished ? "off" : "";
          return (
            <div key={p.id} className={`loop-step ${cls}`} title={p.hint}>
              <div className="uppercase tracking-[0.04em] text-[10px] truncate">{p.label}</div>
            </div>
          );
        })}
      </div>
      {/* the way back: fix feeds deploy again */}
      {!vibe && <div className="relative h-[20px] mx-[8%]" aria-hidden>
        <div className="absolute inset-x-0 top-0 h-[10px]" style={{ borderLeft: "1px dashed var(--line-dash)", borderRight: "1px dashed var(--line-dash)", borderBottom: "1px dashed var(--line-dash)" }} />
        <span className="absolute left-[-4px] top-[-6px] text-[9px] text-yellow">▲</span>
        <span className="absolute left-1/2 -translate-x-1/2 top-[3px] px-2 text-[9px] uppercase tracking-[0.08em] text-grey whitespace-nowrap" style={{ background: "#171717" }}>
          ↺ repeat until the spec is met
        </span>
      </div>}
      <div className="flex justify-between text-[10px] text-grey mt-2">
        {!vibe && <span>{it ? `Iteration ${it.n} of max ${max}` : `Up to ${max} iterations`}</span>}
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
        <Chip tone={it.author === "agent" ? "yellow" : "default"}>{it.author === "agent" ? "Agent fix" : it.author === "demo" ? "Demo repair" : "Initial program"}</Chip>
        <span className="flex-1" />
        {it.verdict ? <Status s={it.verdict === "error" ? "error" : it.verdict} /> : live ? <span className="text-yellow text-[11px] dot-blink">running…</span> : null}
      </div>
      {it.changeSummary && (
        <div className="text-[11px] mb-2">
          <span className="text-grey">Change:</span> {it.changeSummary}
        </div>
      )}
      {it.timeline && <TimelineChart timeline={it.timeline} expected={Number.isFinite(expected) ? expected : null} pass={it.verdict === "pass" ? true : it.verdict === "fail" ? false : null} className="mb-2" />}
      {it.timeline?.image && (
        <details className="mb-2 text-[11px] text-grey">
          <summary className="cursor-pointer">Multimeter frames (top cam)</summary>
          <img src={it.timeline.image} alt="Timestamped multimeter capture samples in frame order" className="block w-full mt-2" />
        </details>
      )}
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
          <div className="t-group mb-0.5">Timing diagnosis</div>
          {it.diagnosis}
        </div>
      )}
      <div className="text-[10px] text-grey mt-2 tabular">
        {it.deployed ? `deployed: ${it.deployed === "sim" ? "twin (interpreted)" : it.deployed === "ssh" ? "Pi over ssh" : "by the operator"}` : "existing program"}
        {it.timeline ? ` · DMM read by ${it.timeline.source === "camera" ? "camera" : "instrument interface"}` : ""}
        {it.endedAt ? ` · ${((it.endedAt - it.startedAt) / 1000).toFixed(0)} s` : ""}
      </div>
    </div>
  );
}

const EXAMPLE = "Toggle relay 1 every 1 second.";
const WORDS = ["one", "two", "three"];
type Generated = PiProgram & { fallback: string; source: "ai" | "template" };
type Analysis = { relay: Record<string, { toggle_interval_s?: number; static?: boolean; changes?: number }> };

/** Vibe skill "check_program": the twin's interpreter must accept the code and see the requested relay toggling at the
 *  requested interval (and the other relays idle). Returns the reason it does not, or null. */
async function checkProgram(p: PiProgram): Promise<string | null> {
  const r = await simPost<{ ok: boolean; error: string | null; analysis: Analysis | null }>("/api/dut/check", { code: p.code });
  if (!r.ok || !r.analysis) return r.error ?? "rejected by the twin interpreter";
  const ti = r.analysis.relay[WORDS[p.relay - 1]]?.toggle_interval_s;
  if (ti == null || Math.abs(ti - p.interval) > 0.02 * p.interval) return `relay ${p.relay} does not toggle every ${p.interval} s in the twin (${ti ?? "static"})`;
  const other = WORDS.find((w, i) => i !== p.relay - 1 && (r.analysis!.relay[w]?.changes ?? 0) > 1);
  return other ? `the program also switches relay ${WORDS.indexOf(other) + 1}` : null;
}

export function LoopPanel() {
  const loop = useLoop();
  const dut = useBench((s) => s.dut);
  const cameras = useSettings((s) => s.cameras);
  const blocker = useBench((s) => loopBlocker(s, cameras));
  const ai = useBench((s) => s.aiConfigured);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const boardId = useBench((s) => s.scene?.board.id);
  const rigReady = usePresentation((s) => s.rigReady);
  const [request, setRequest] = useState(EXAMPLE);
  const [draft, setDraft] = useState<Generated | null>(null);
  const [checkNote, setCheckNote] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generationError, setGenerationError] = useState<string | null>(null);
  const [fast, setFast] = useState(true);
  const banner = loop.phase === "done" ? "text-green" : loop.phase === "failed" ? "text-red" : "text-yellow";

  async function generate(): Promise<Generated | null> {
    setGenerating(true);
    setDraft(null);
    setGenerationError(null);
    setCheckNote(null);
    try {
      const g = await aiPost<Generated>("/api/ai/pi-program", { prompt: request.trim() });
      const problem = await checkProgram(g);
      if (problem && g.source === "ai") {
        // the model's code is not acceptable: fall back to the plain template for the same relay + interval
        const fixed = { ...g, code: g.fallback, source: "template" as const };
        const again = await checkProgram(fixed);
        if (again) throw new Error(again);
        setCheckNote(`Generated code rejected (${problem}); using the template.`);
        setDraft(fixed);
        return fixed;
      } else if (problem) throw new Error(problem);
      setDraft(g);
      return g;
    } catch (error) {
      setGenerationError(error instanceof Error ? error.message : String(error));
      return null;
    } finally {
      setGenerating(false);
    }
  }

  /** One click: write the program, check it on the twin, deploy it, probe, record and verify. */
  async function go() {
    const g = await generate();
    if (!g) return;
    const why = loopBlocker();
    if (why) return setGenerationError(why);
    await startLoop({ program: { code: g.code, interval: g.interval, relay: g.relay }, demo: mode === "sim" });
  }

  return (
    <div>
      <Title sub="Describe a Raspberry Pi program, review its Python source, then deploy it and verify the output at the bench.">
        <span className="text-yellow">Vibe</span>
      </Title>
      <Section label={<label htmlFor="vibe-prompt">Program prompt</label>}>
        <textarea
          id="vibe-prompt"
          className="field"
          rows={3}
          maxLength={2000}
          value={request}
          disabled={generating || loop.running}
          onChange={(e) => {
            setRequest(e.target.value);
            setDraft(null);
            setGenerationError(null);
          }}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (!generating && !loop.running && request.trim()) void go();
            }
          }}
        />
        <p className="text-grey text-[11px] mt-2 mb-3">Automation HAT · Relay 1–3 · 0.75–3 s between transitions</p>
        <div className="flex gap-2">
          <Btn variant="cta" arrow disabled={generating || loop.running || !request.trim()} onClick={() => void go()}>
            {generating ? "Writing the program…" : loop.running ? "Running…" : "Run"}
          </Btn>
          <Btn variant="line" disabled={generating || loop.running || !request.trim()} onClick={() => void generate()}>Code only</Btn>
        </div>
        {generationError && <p role="alert" className="text-red text-[11px] mb-0">{generationError}</p>}
      </Section>

      {draft && (
        <Section label="Generated program" right={<span className="text-grey text-[11px]">{draft.source === "ai" ? "AI" : "template"} · checked on the twin ✓</span>}>
          <Code code={draft.code} prev={null} />
          {checkNote && <p className="text-yellow text-[11px] mt-2 mb-0">{checkNote}</p>}
          <div className="t-group mt-3 mb-1">Test procedure</div>
          <ol className="text-[11px] text-grey m-0 mb-3 pl-4 leading-[1.6]">
            <li>{mode === "sim" ? "Load the program into the twin" : dut?.sshConfigured ? "ssh to the Pi Zero, install the program, restart its service" : "Operator copies the program to the Pi"}</li>
            {mode === "real" && draft.relay !== 1 && <li>Operator moves the jumpers to relay {draft.relay} (5V → NO, GND → NC)</li>}
            <li>Black probe on GND, red probe on RELAY {draft.relay} COM, contact verified</li>
            <li>Record the multimeter over time</li>
            <li>Verify: {draft.interval} s between transitions (±15%), 4.5–5.5 V on, ±0.3 V off, 40–60 % duty</li>
          </ol>
          <Btn variant="cta" arrow disabled={loop.running || Boolean(blocker) || !dut} onClick={() => startLoop({ program: { code: draft.code, interval: draft.interval, relay: draft.relay }, demo: mode === "sim" })}>
            {mode === "sim" ? "Run & test in twin" : dut?.sshConfigured ? "Upload to Pi, run & test" : "Deploy to Pi & test"}
          </Btn>
          {mode === "real" && !dut?.sshConfigured && <p className="text-grey text-[11px] mt-2 mb-0">Follow the operator prompt to copy and run the program on the Pi.</p>}
        </Section>
      )}

      {loop.running && <Btn variant="danger" className="mb-4" onClick={stopLoop}>Stop test</Btn>}
      {!loop.running && blocker && <p className="text-yellow text-[11px] mb-4">{blocker}</p>}
      {(loop.running || loop.phase !== "idle") && (
        <Section label="Run progress">
          <div className={`text-[12px] mb-2 ${banner}`} role="status">{loop.error || loop.message}</div>
          <Stepper />
        </Section>
      )}

      {!loop.running && loop.workflow === "vibe" && (loop.phase === "done" || loop.phase === "failed") && (
        <div className="p-3 mb-4" style={{ border: `1px solid ${loop.phase === "done" ? "#8dff8a99" : "#ff5a4e99"}`, background: "#0e0e0e99" }} role="status">
          <div className={`t-title text-[20px] ${loop.phase === "done" ? "text-green" : "text-red"}`}>{loop.phase === "done" ? "PASS" : "FAIL"}</div>
          <div className="text-[12px] mt-1">{loop.error || loop.message}</div>
          {loop.iterations.at(-1)?.expectedText && <div className="text-[11px] text-grey mt-1">Spec: {loop.iterations.at(-1)!.expectedText}</div>}
        </div>
      )}

      <Section
        label="Verification results"
        right={loop.iterations.length > 0 && <Btn size="sm" disabled={loop.running} onClick={resetLoop}>Clear</Btn>}
      >
        {loop.iterations.length === 0 ? (
          <p className="text-grey text-[11px] m-0">The measured relay trace and pass/fail checks appear here after a run.</p>
        ) : (
          <div className="flex flex-col gap-2">
            {[...loop.iterations].reverse().map((it, i) => <Iteration key={it.n} it={it} live={loop.running && i === 0} />)}
            <details className="text-[11px] text-grey">
              <summary className="cursor-pointer">Source used in the latest run</summary>
              <Code code={loop.iterations.at(-1)!.code} prev={loop.iterations.at(-1)!.prevCode} />
            </details>
          </div>
        )}
      </Section>

      {boardId === "automation_hat" && (
        <details className="wiki-topic mb-5" open={rigReady || undefined}>
          <summary>Relay repair demo</summary>
          <div>
            <p className="text-grey text-[11px]">Test the running program and repair a verified timing fault against the board specification.</p>
            {rigReady && mode === "sim" && <p className="text-yellow text-[11px]">The demo rig is ready. Select Real robot in the bottom bar to connect.</p>}
            {mode === "sim" && (
              <label className="flex items-center gap-2 mb-3 text-[11px] text-grey">
                <input type="checkbox" className="check" checked={fast || ai !== true} disabled={loop.running || ai !== true} onChange={(e) => setFast(e.target.checked)} />
                Use simulator readings and built-in timing repair
              </label>
            )}
            <Btn size="sm" disabled={loop.running || Boolean(blocker)} onClick={() => startLoop({ demo: fast })}>Run relay verification</Btn>
          </div>
        </details>
      )}

      <Section label="Log"><LogView max={30} /></Section>
    </div>
  );
}
