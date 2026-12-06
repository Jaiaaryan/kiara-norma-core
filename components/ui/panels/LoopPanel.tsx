"use client";
// Agent loop (hero page): the program on the board, the spec, and the loop that closes itself:
// deploy -> plan -> probe -> measure -> judge -> fix -> deploy ... until the hardware agrees with the spec.
import { useMemo, useState } from "react";
import { aiPost } from "@/lib/executor";
import { simPost } from "@/lib/sim";
import { loopBlocker, resetLoop, startLoop, stopLoop, useLoop, type LoopIteration, type PiProgram } from "@/lib/loop";
import { useBench, useSettings } from "@/lib/store";
import { ActionPlan, loopTodos } from "../ActionPlan";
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
type Generated = PiProgram & { fallback: string | null; source: "ai" | "template" };
type ChannelSummary = { toggle_interval_s?: number; static?: boolean; changes?: number; simple?: boolean; duty?: number; dwells?: [boolean, number][]; period_s?: number };
type Analysis = { relay: Record<string, ChannelSummary> };

/** Vibe skill "check_program": run the code in the twin's interpreter and take the expected behaviour of the probed relay
 *  from it (regular toggle -> interval + duty, anything else -> the on/off pattern of one cycle). Error text or the program. */
async function checkProgram(p: Generated): Promise<{ error: string } | { program: Generated; note: string | null }> {
  const r = await simPost<{ ok: boolean; error: string | null; analysis: Analysis | null }>("/api/dut/check", { code: p.code });
  if (!r.ok || !r.analysis) return { error: r.error ?? "rejected by the twin interpreter" };
  const s = r.analysis.relay[WORDS[p.relay - 1]];
  if (!s?.dwells?.length) {
    return { error: s?.changes ? `relay ${p.relay} switches ${s.changes}× but does not repeat: the program has to loop forever so the bench can catch it` : `relay ${p.relay} never switches in the twin` };
  }
  const others = WORDS.filter((w, i) => i !== p.relay - 1 && (r.analysis!.relay[w]?.changes ?? 0) > 1).map((w) => WORDS.indexOf(w) + 1);
  const note = others.length ? `Relay ${others.join(", ")} also switch; the bench probes relay ${p.relay}.` : null;
  const shortest = Math.min(...s.dwells.map(([, d]) => d));
  const slow = shortest < 0.4 ? ` Shortest on/off time is ${shortest} s: the meter may miss it.` : "";
  if (s.simple && s.toggle_interval_s) {
    return { program: { ...p, cycle: s.dwells, interval: s.toggle_interval_s, duty: s.duty != null ? Math.round(s.duty * 100) : undefined, dwells: undefined, pattern: p.pattern || `toggles every ${s.toggle_interval_s} s` }, note: (note ?? "") + slow || null };
  }
  return { program: { ...p, cycle: s.dwells, interval: null, dwells: s.dwells, pattern: p.pattern || `pattern, ${s.period_s} s cycle` }, note: (note ?? "") + slow || null };
}

/** What the coding agent needs to write the robot test: board, fixture wiring and every terminal by id. */
function boardContext(): string {
  const b = useBench.getState();
  const board = b.scene?.board;
  if (!board) return "";
  const pads = board.pads.map((x) => `${x.id}: ${x.label} (net ${x.net}, ${x.kind}, at ${x.pos[0].toFixed(0)},${x.pos[1].toFixed(0)} mm)`).join("\n");
  return [
    `BOARD: ${board.name}. Bench mode: ${b.state?.mode ?? "sim"}.`,
    b.dut?.doc ? `Board notes: ${b.dut.doc}` : "",
    b.dut?.setup?.length ? `Fixture / operator setup: ${b.dut.setup.join("; ")}` : "",
    `Board terminals (pad_id: label (net, kind, position)):\n${pads}`,
  ].filter(Boolean).join("\n");
}

export function LoopPanel() {
  const loop = useLoop();
  const dut = useBench((s) => s.dut);
  const cameras = useSettings((s) => s.cameras);
  const blocker = useBench((s) => loopBlocker(s, cameras));
  const ai = useBench((s) => s.aiConfigured);
  const mode = useBench((s) => s.state?.mode ?? "sim");
  const boardId = useBench((s) => s.scene?.board.id);
  const [request, setRequest] = useState(EXAMPLE);
  const [draft, setDraft] = useState<Generated | null>(null);
  const [checkNote, setCheckNote] = useState<string | null>(null);
  const [generating, setGenerating] = useState(false);
  const [generationError, setGenerationError] = useState<string | null>(null);
  const [fast, setFast] = useState(true);
  const [again, setAgain] = useState("");

  async function generate(feedback?: string): Promise<Generated | null> {
    setGenerating(true);
    setDraft(null);
    setGenerationError(null);
    setCheckNote(null);
    try {
      let g = await aiPost<Generated>("/api/ai/pi-program", { prompt: request.trim(), board: boardContext(), ...(feedback ? { feedback } : {}) });
      let checked = await checkProgram(g);
      // the twin rejected the code: give the error back to the AI once, then the plain template if there is one
      for (let attempt = 0; "error" in checked && attempt < 2 && g.source === "ai"; attempt++) {
        const why: string = checked.error;
        g = await aiPost<Generated>("/api/ai/pi-program", { prompt: request.trim(), board: boardContext(), feedback: `${feedback ? `${feedback}\n\n` : ""}Your previous program:\n${g.code}\nwas rejected by the checker: ${why}. Write it again so it passes.` });
        checked = await checkProgram(g);
      }
      if ("error" in checked && g.fallback) checked = await checkProgram({ ...g, code: g.fallback, source: "template" });
      if ("error" in checked) throw new Error(checked.error);
      setCheckNote([checked.program.explanation, checked.note].filter(Boolean).join(" ") || null);
      setDraft(checked.program);
      return checked.program;
    } catch (error) {
      setGenerationError(error instanceof Error ? error.message : String(error));
      return null;
    } finally {
      setGenerating(false);
    }
  }

  /** Follow-up after a failed run: the AI gets everything (request, code, failure, measurements, log, terminals) plus the
   *  user's new instruction and returns new code + test changes; then the whole run starts again. */
  async function followUp() {
    const it = loop.iterations.at(-1);
    const b = useBench.getState();
    const pads = (b.scene?.board.pads ?? []).filter((x) => /GND|RELAY/.test(x.net)).map((x) => `${x.id}: ${x.label} (${x.net})`).join("; ");
    const feedback = [
      `FOLLOW-UP. The user's new instruction: ${again.trim() || "fix it so the test passes"}`,
      `Previous test: relay ${draft?.relay ?? "?"}, ${draft?.pattern ?? ""}${draft?.groundPad ? `, black probe on ${draft.groundPad}` : ""}. Mode: ${mode}.`,
      `It failed at phase "${loop.failedAt ?? loop.phase}": ${loop.error || loop.message}`,
      it ? `Expected: ${it.expectedText}. Measured: ${it.measuredText || "–"}. Checks: ${it.checks.map((c) => `${c.label} = ${c.measured ?? "–"} ${c.unit} (expected ${c.expected}) ${c.pass == null ? "not judged" : c.pass ? "pass" : "FAIL"}`).join("; ") || "–"}` : "",
      `Bench log (latest last):\n${b.log.slice(-30).map((l) => `${l.level}: ${l.msg}`).join("\n")}`,
      `Board terminals (id: label (net)): ${pads}`,
      `Program that ran:\n${it?.code ?? draft?.code ?? ""}`,
    ].filter(Boolean).join("\n\n");
    const g = await generate(feedback);
    if (!g) return;
    setAgain("");
    const why = loopBlocker();
    if (why) return setGenerationError(why);
    await startLoop({ program: g, demo: mode === "sim" });
  }

  /** One click: write the program, check it on the twin, deploy it, probe, record and verify. */
  async function go() {
    const g = await generate();
    if (!g) return;
    const why = loopBlocker();
    if (why) return setGenerationError(why);
    await startLoop({ program: g, demo: mode === "sim" });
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
        <p className="text-grey text-[11px] mt-2 mb-3">Automation HAT · any relay program (blink, timing, morse, patterns) · the bench checks the probed relay against the twin</p>
        <div className="flex gap-2">
          <Btn variant="cta" arrow disabled={generating || loop.running || !request.trim()} onClick={() => void go()}>
            {generating ? "Writing the program…" : loop.running ? "Running…" : "Run"}
          </Btn>
          <Btn variant="line" disabled={generating || loop.running || !request.trim()} onClick={() => void generate()}>Code only</Btn>
        </div>
        {generationError && <p role="alert" className="text-red text-[11px] mb-0">{generationError}</p>}
      </Section>

      {(generating || draft || generationError || loop.running || loop.phase !== "idle") && (
        <ActionPlan
          title={loop.workflow === "repair" && loop.phase !== "idle" && !draft && !generating ? "Action plan · relay repair" : "Action plan"}
          items={loopTodos({
            vibe: loop.workflow === "vibe" || loop.phase === "idle" || generating,
            writing: generating,
            written: Boolean(draft) || (loop.workflow === "vibe" && loop.phase !== "idle"),
            writeError: Boolean(generationError) && !draft && !loop.running,
            phase: generating ? "idle" : loop.phase,
            failedAt: loop.failedAt,
            fixed: loop.iterations.length > 1,
            target: mode === "sim" ? "twin" : "Pi",
          })}
          note={generating ? "AI is writing the program…" : generationError && !loop.running && loop.phase === "idle" ? generationError : loop.error || loop.message || (draft ? "Program ready. Run it to test on the bench." : undefined)}
          noteTone={loop.phase === "done" ? "ok" : loop.phase === "failed" || (generationError && loop.phase === "idle") ? "error" : loop.running || generating ? "live" : undefined}
        />
      )}

      {draft && (
        <Section label="Generated program" right={<span className="text-grey text-[11px]">{draft.source === "ai" ? "AI" : "template"} · checked on the twin ✓</span>}>
          <Code code={draft.code} prev={null} />
          {checkNote && <p className="text-yellow text-[11px] mt-2 mb-0">{checkNote}</p>}
          {draft.test && (draft.test.measurements.length > 0 || draft.test.pointings.length > 0) && (
            <>
              <div className="t-group mt-3 mb-1">Robot test · written by the AI agent</div>
              <ol className="text-[11px] m-0 mb-2 pl-4 leading-[1.6]">
                {draft.test.measurements.map((m) => {
                  const pad = (id: string) => draft.test!.points.find((x) => x.id === id)?.pad_id ?? id;
                  return (
                    <li key={m.id}>
                      {m.title}: red on {pad(m.signal_point)}, black on {m.reference_points.map(pad).join(" / ")} · {m.signal_kind}
                      {m.expectations.length ? ` · ${m.expectations.map((e) => `${e.quantity.replaceAll("_", " ")} ${e.min ?? "…"}–${e.max ?? "…"} ${e.unit}`).join(", ")}` : ""}
                    </li>
                  );
                })}
                {draft.test.pointings.map((x) => <li key={x.id}>Point at {draft.test!.points.find((p) => p.id === x.point_id)?.pad_id ?? x.point_id} with the {x.probe} probe, {x.hold_s} s</li>)}
              </ol>
              {draft.test.notes.length > 0 && <p className="text-grey text-[11px] mt-0 mb-2">{draft.test.notes.join(" · ")}</p>}
            </>
          )}
          <div className="t-group mt-3 mb-1">Test procedure</div>
          <ol className="text-[11px] text-grey m-0 mb-3 pl-4 leading-[1.6]">
            <li>{mode === "sim" ? "Load the program into the twin" : dut?.sshConfigured ? "ssh to the Pi Zero, install the program, restart its service" : "Operator copies the program to the Pi"}</li>
            {mode === "real" && draft.relay !== 1 && <li>Operator moves the jumpers to relay {draft.relay} (5V → NO, GND → NC)</li>}
            <li>Black probe on {draft.groundPad ? `GND ${draft.groundPad}` : "GND"}, red probe on RELAY {draft.relay} COM, contact verified</li>
            <li>Record the multimeter over time</li>
            {draft.dwells ? (
              <li>Verify: {draft.pattern} · each on/off time as in the twin (±25 %), 4.5–5.5 V on, ±0.3 V off</li>
            ) : (
              <li>Verify: {draft.interval} s between transitions (±15%), 4.5–5.5 V on, ±0.3 V off, {draft.duty ?? 50} ±10 % on-time</li>
            )}
          </ol>
          <Btn variant="cta" arrow disabled={loop.running || Boolean(blocker) || !dut} onClick={() => startLoop({ program: draft, demo: mode === "sim" })}>
            {mode === "sim" ? "Run & test in twin" : dut?.sshConfigured ? "Upload to Pi, run & test" : "Deploy to Pi & test"}
          </Btn>
          {mode === "real" && !dut?.sshConfigured && <p className="text-grey text-[11px] mt-2 mb-0">Follow the operator prompt to copy and run the program on the Pi.</p>}
        </Section>
      )}

      {loop.running && <Btn variant="danger" className="mb-4" onClick={stopLoop}>Stop test</Btn>}
      {!loop.running && blocker && <p className="text-yellow text-[11px] mb-4">{blocker}</p>}

      {!loop.running && loop.workflow === "vibe" && (loop.phase === "done" || loop.phase === "failed") && (
        <div className="p-3 mb-4" style={{ border: `1px solid ${loop.phase === "done" ? "#8dff8a99" : "#ff5a4e99"}`, background: "#0e0e0e99" }} role="status">
          <div className={`t-title text-[20px] ${loop.phase === "done" ? "text-green" : "text-red"}`}>{loop.phase === "done" ? "PASS" : "FAIL"}</div>
          <div className="text-[12px] mt-1">{loop.error || loop.message}</div>
          {loop.iterations.at(-1)?.expectedText && <div className="text-[11px] text-grey mt-1">Spec: {loop.iterations.at(-1)!.expectedText}</div>}
          {loop.phase === "failed" && (
            <div className="mt-3">
              <label htmlFor="vibe-again" className="t-group block mb-1">Prompt again</label>
              <textarea
                id="vibe-again"
                className="field"
                rows={2}
                maxLength={2000}
                placeholder="What should change? (empty = let the AI fix it from the failure)"
                value={again}
                disabled={generating}
                onChange={(e) => setAgain(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter" && !e.shiftKey) {
                    e.preventDefault();
                    if (!generating) void followUp();
                  }
                }}
              />
              <p className="text-grey text-[11px] mt-1 mb-2">The AI gets the code, the failure, the measurements and the log, then updates the program and the test (relay, GND terminal, recording) and runs everything again.</p>
              <Btn variant="cta" arrow disabled={generating} onClick={() => void followUp()}>{generating ? "AI is updating…" : "Fix & run again"}</Btn>
            </div>
          )}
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
        <details className="wiki-topic mb-5">
          <summary>Relay repair demo</summary>
          <div>
            <p className="text-grey text-[11px]">Test the running program and repair a verified timing fault against the board specification.</p>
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
