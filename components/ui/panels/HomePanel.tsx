"use client";
// Test: what to check (prompt, or straight from the program on the board + its spec) -> AI plan -> plan check ->
// edit -> run -> report.
import { useLoop } from "@/lib/loop";
import { useRef, useState } from "react";
import { ActionPlan, planTodos } from "../ActionPlan";
import { SKILL_TEXT, editPlan, generatePlan, isGroundNet, makeReport, runPlan, stopRun } from "@/lib/executor";
import type { LintNote } from "@/lib/lint";
import { expectedInterval, type Expectation, type Measurement } from "@/lib/plan";
import { useBench } from "@/lib/store";
import { Btn, Chip, Section, Status, Title } from "../kit";
import { LogView } from "../LogView";
import { TimelineChart } from "../TimelineChart";

function Upload() {
  const photo = useBench((s) => s.photo);
  const input = useRef<HTMLInputElement>(null);
  const load = (f: File | undefined) => {
    if (!f) return;
    const r = new FileReader();
    r.onload = () => {
      // downscale to <= 1600 px for the AI
      const img = new Image();
      img.onload = () => {
        const k = Math.min(1, 1600 / Math.max(img.width, img.height));
        const c = document.createElement("canvas");
        c.width = img.width * k;
        c.height = img.height * k;
        c.getContext("2d")!.drawImage(img, 0, 0, c.width, c.height);
        useBench.setState({ photo: c.toDataURL("image/jpeg", 0.9) });
      };
      img.src = r.result as string;
    };
    r.readAsDataURL(f);
  };
  return (
    <div
      className="relative cursor-pointer"
      onClick={() => input.current?.click()}
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        load(e.dataTransfer.files[0]);
      }}
      style={{ border: "1px dashed var(--line-dash)", minHeight: 96 }}
    >
      <input ref={input} type="file" accept="image/*" hidden onChange={(e) => load(e.target.files?.[0])} />
      {photo ? (
        <>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={photo} alt="PCB" className="block w-full max-h-[180px] object-contain bg-black" />
          <button
            className="absolute right-1 top-1 btn btn-ghost btn-sm"
            onClick={(e) => {
              e.stopPropagation();
              useBench.setState({ photo: null });
            }}
          >
            remove
          </button>
        </>
      ) : (
        <div className="p-4 text-grey text-[12px]">
          <span className="text-yellow">+ Drop a PCB photo</span> or click to upload (optional).
          <br />
          The top camera image of the fixture is always used too.
        </div>
      )}
    </div>
  );
}


// ------------------------------------------------------------------------------------------ suggested tests
/** Chips from what is on the fixture: the spec of the program (if any), the supply rails, slow or PWM outputs. */
function useSuggestions(): string[] {
  const dut = useBench((s) => s.dut);
  const board = useBench((s) => s.scene?.board);
  const out: string[] = [];
  for (const c of dut?.spec.checks ?? []) {
    const relay = /RELAY\s*(\d)/i.exec(`${c.net} ${c.label}`)?.[1];
    if (c.quantity === "toggle_interval") out.push(relay ? `does relay ${relay} switch every ${c.nominal ?? "?"} s?` : `check ${c.label.toLowerCase()}`);
  }
  if (board) {
    const rails = Object.entries(board.nets)
      .filter(([n, sig]) => sig.type === "dc" && sig.v > 1 && /^(VCC|5V|5V0|3V3|VIN|VBUS|12V|24V)$/i.test(n))
      .map(([n]) => n);
    if (rails.length > 1) out.push("measure all supply rails");
    for (const n of rails.slice(0, 2)) out.push(`check the ${n.replace(/^(\d)V(\d)$/, "$1.$2 V").replace(/^(\d+)V$/, "$1 V")} rail`);
    const pwm = Object.entries(board.nets).find(([n, sig]) => sig.type === "pwm" && sig.freq >= 5 && /^D\d+$/.test(n));
    if (pwm) out.push(`pwm signal on pin ${pwm[0].slice(1)}: frequency and duty cycle`);
  }
  if (!out.length) out.push("measure all supply rails", "check vcc voltage");
  // simple one-probe pointing
  const gnd = board ? Object.keys(board.nets).find((n) => /^GND/i.test(n)) : null;
  out.unshift(gnd ? `point at ${gnd}` : "point at GND");
  const rail = board && Object.entries(board.nets).find(([n, sig]) => sig.type === "dc" && sig.v > 1 && /^(5V|5V0|3V3|VCC)$/i.test(n))?.[0];
  if (rail) out.splice(1, 0, `show me the ${rail} pin`);
  return [...new Set(out)].slice(0, 6);
}

// ------------------------------------------------------------------------------------------ plan view
const KIND: Record<Measurement["signal_kind"], { label: string; tone: "red" | "violet" | "yellow" }> = {
  dc_level: { label: "DC level", tone: "red" },
  waveform: { label: "Waveform", tone: "violet" },
  switching: { label: "Switching", tone: "yellow" },
};

function LintNotes({ notes }: { notes: LintNote[] }) {
  if (!notes.length) return null;
  const icon = { ok: ["✓", "text-green"], fixed: ["✎", "text-yellow"], warn: ["!", "text-red"] } as const;
  const nf = notes.filter((n) => n.level === "fixed").length,
    nw = notes.filter((n) => n.level === "warn").length;
  return (
    <div className="mb-3 p-2.5 text-[11px]" style={{ border: `1px solid ${nw ? "#ff5a4e88" : nf ? "#fff06666" : "#8dff8a55"}`, background: "#0e0e0e66" }}>
      <div className="t-group mb-1 flex justify-between">
        <span>Plan check</span>
        <span>{nw ? `${nw} warning${nw > 1 ? "s" : ""}` : nf ? `${nf} fixed automatically` : "all good"}</span>
      </div>
      {notes.map((n, i) => (
        <div key={i} className="flex gap-2 py-[1px]">
          <span className={`${icon[n.level][1]} w-[10px] shrink-0 text-center`}>{icon[n.level][0]}</span>
          <span className={n.level === "ok" ? "text-grey" : ""}>{n.msg}</span>
        </div>
      ))}
    </div>
  );
}

function ExpectationRow({ m, e, index, locked }: { m: Measurement; e: Expectation; index: number; locked: boolean }) {
  const set = (k: "nominal" | "min" | "max", raw: string) => {
    const v = raw.trim() === "" ? null : Number(raw);
    if (v != null && !Number.isFinite(v)) return;
    editPlan((p) => ({
      ...p,
      measurements: p.measurements.map((x) => (x.id !== m.id ? x : { ...x, expectations: x.expectations.map((y, i) => (i === index ? { ...y, [k]: v } : y)) })),
    }));
  };
  const bad = e.min != null && e.max != null && e.min > e.max;
  const cell = (k: "nominal" | "min" | "max") => (
    <input className="field-num" type="number" step="any" disabled={locked} value={e[k] ?? ""} placeholder="–" aria-label={`${e.quantity} ${k}`} onChange={(ev) => set(k, ev.target.value)} style={bad && k !== "nominal" ? { borderColor: "var(--red)" } : undefined} />
  );
  return (
    <div className="grid grid-cols-[1fr_58px_58px_58px_18px] gap-1 items-center text-[11px] py-[2px]">
      <span className="truncate">{e.quantity.replace(/_/g, " ")}</span>
      {cell("nominal")}
      {cell("min")}
      {cell("max")}
      <span className="text-grey">{e.unit}</span>
    </div>
  );
}

function PlanView() {
  const plan = useBench((s) => s.plan)!;
  const source = useBench((s) => s.planSource);
  const lint = useBench((s) => s.lint);
  const status = useBench((s) => s.stepStatus);
  const current = useBench((s) => s.currentStep);
  const results = useBench((s) => s.results);
  const targets = useBench((s) => s.targets);
  const testRunning = useBench((s) => s.running);
  const loopRunning = useLoop((s) => s.running);
  const running = testRunning || loopRunning;
  const label = (id: string) => plan.points.find((p) => p.id === id)?.label ?? id;
  const remove = (id: string) => editPlan((p) => ({ ...p, measurements: p.measurements.filter((x) => x.id !== id) }));
  return (
    <>
      <Section label="Plan" right={source && <Chip>{source === "quick" ? "Defined test" : source === "ai" ? "AI planner" : source === "spec" ? "Board specification" : "Sim netlist"}</Chip>}>
        <p className="m-0 mb-3 text-[12px]">{plan.board_summary}</p>
        <LintNotes notes={lint} />
        {plan.assumptions.length > 0 && (
          <ul className="dash-list text-[11px] text-grey mb-3">
            {plan.assumptions.map((a, i) => (
              <li key={i}>{a}</li>
            ))}
          </ul>
        )}
        <div className="t-group mb-1">Probe points</div>
        <div className="grid grid-cols-2 gap-x-3 gap-y-1 mb-3 text-[11px]">
          {plan.points.map((p) => {
            const t = targets[p.id];
            return (
              <div key={p.id} className="flex gap-2 items-baseline truncate" title={p.target_query.replace(/\s*\[pad:[^\]]+\]/, "")}>
                <span className={p.is_ground ? "text-grey" : "text-yellow"}>{p.id}</span>
                <span className="truncate">{p.label}</span>
                {t && <span className="text-green tabular ml-auto">⌖</span>}
              </div>
            );
          })}
        </div>
        {(plan.pointings ?? []).length > 0 && (
          <div className="flex flex-col gap-1 mb-3">
            {plan.pointings.map((x) => (
              <div key={x.id} className="p-2 text-[11px]" style={{ border: "1px solid var(--line)", background: "#0e0e0e66" }}>
                <span className="text-yellow">{x.id}</span> point at {label(x.point_id)} with the{" "}
                <span style={{ color: x.probe === "red" ? "#ff6b5e" : undefined }} className={x.probe === "black" ? "text-grey" : ""}>● {x.probe}</span> probe · {x.hold_s} s
                {x.why && <div className="text-grey mt-0.5">{x.why}</div>}
              </div>
            ))}
          </div>
        )}
        {plan.measurements.length === 0 && !(plan.pointings ?? []).length && <div className="text-[11px] text-grey">Nothing left to do. Generate a new plan.</div>}
        <div className="flex flex-col gap-2">
          {plan.measurements.map((m) => {
            const r = results[m.id];
            const ivCheck = r?.checks?.find((c) => c.quantity === "toggle_interval");
            return (
              <div key={m.id} className="p-3" style={{ border: "1px solid var(--line)", background: "#0e0e0e66" }}>
                <div className="flex items-center gap-2 mb-1">
                  <span className="text-yellow text-[11px]">{m.id}</span>
                  <span className="flex-1">{m.title}</span>
                  <Chip tone={KIND[m.signal_kind].tone}>{KIND[m.signal_kind].label}</Chip>
                  <button className="btn btn-ghost" style={{ height: 20, padding: "0 5px" }} disabled={running} title="Remove this measurement" onClick={() => remove(m.id)}>
                    ✕
                  </button>
                </div>
                <div className="text-[11px]">
                  <span style={{ color: "#ff6b5e" }}>● red</span> {label(m.signal_point)} <span className="text-grey mx-1">vs</span>
                  <span className="text-grey">● black</span> {r?.reference ? label(r.reference.point_id) : m.reference_points.map(label).join(" / ") || "no ground point"}
                </div>
                {m.why && <div className="text-[11px] text-grey mt-1">{m.why}</div>}
                <div className="mt-2">
                  <div className="grid grid-cols-[1fr_58px_58px_58px_18px] gap-1 t-group mb-0.5">
                    <span>Expect</span>
                    <span className="text-right">nominal</span>
                    <span className="text-right">min</span>
                    <span className="text-right">max</span>
                    <span />
                  </div>
                  {m.expectations.map((e, i) => (
                    <ExpectationRow key={`${e.quantity}-${i}`} m={m} e={e} index={i} locked={running} />
                  ))}
                </div>
                {r?.contact && (
                  <div className={`text-[11px] mt-2 ${r.contact.ok ? "text-green" : "text-red"}`}>
                    contact {r.contact.ok ? "verified" : "failed"} · {r.contact.reason}
                    {r.signal?.force_n != null && ` · red ${r.signal.force_n.toFixed(2)} N`}
                    {r.autoset && " · scope autoset"}
                  </div>
                )}
                {r?.error && !r.contact && <div className="text-[11px] mt-2 text-red">{r.error}</div>}
                {r?.timeline && <TimelineChart timeline={r.timeline} expected={expectedInterval(m)} pass={ivCheck?.pass ?? null} className="mt-2" />}
                {r?.checks?.map((c, i) => (
                  <div key={i} className="text-[11px] tabular mt-0.5">
                    <Status s={c.pass == null ? "not_measured" : c.pass ? "pass" : "fail"} /> {c.quantity.replace(/_/g, " ")}: {c.value == null ? "–" : `${+c.value.toPrecision(4)} ${c.unit}`}{" "}
                    <span className="text-grey">
                      ({c.source}, exp. {c.expected})
                    </span>
                    {c.note && <span className={c.pass === false ? "text-red" : "text-grey"}> · {c.note}</span>}
                  </div>
                ))}
              </div>
            );
          })}
        </div>
      </Section>
      <Section label={`Procedure · ${plan.steps.length} steps`}>
        <ol className="m-0 p-0 list-none text-[12px]">
          {plan.steps.map((s, i) => (
            <li
              key={i}
              className="flex gap-2 py-1 px-1"
              style={{ background: i === current ? "#fff06622" : "transparent", borderBottom: "1px dashed var(--line)" }}
              title={s.skill}
            >
              <span className="text-grey tabular w-[22px] shrink-0">{String(i + 1).padStart(2, "0")}</span>
              <Status s={status[i] ?? "pending"} />
              <span className="shrink-0">{SKILL_TEXT[s.skill]}</span>
              <span className="text-grey truncate">
                {[s.measurement_id, s.point_id].filter(Boolean).join(" · ")} {s.note && `· ${s.note}`}
              </span>
            </li>
          ))}
        </ol>
      </Section>
    </>
  );
}

const METRICS = {
  voltage_dc: { label: "DC voltage", unit: "V" },
  toggle_interval: { label: "Toggle interval", unit: "s" },
  frequency: { label: "Frequency", unit: "Hz" },
} as const;

function TestDefinition({ disabled }: { disabled: boolean }) {
  const board = useBench((s) => s.scene?.board);
  const [terminal, setTerminal] = useState("");
  const [quantity, setQuantity] = useState<keyof typeof METRICS>("voltage_dc");
  const [lower, setLower] = useState("");
  const [upper, setUpper] = useState("");
  const [error, setError] = useState<string | null>(null);
  const signals = (board?.pads ?? []).filter((p) => p.net && !isGroundNet(p.net));
  const padId = signals.some((pad) => pad.id === terminal) ? terminal : "";
  const { unit } = METRICS[quantity];

  async function runDefinedTest() {
    const min = lower === "" ? null : Number(lower);
    const max = upper === "" ? null : Number(upper);
    if (!padId || (min == null && max == null) || (min != null && !Number.isFinite(min)) || (max != null && !Number.isFinite(max)) || (min != null && max != null && min > max)) {
      setError("Select a terminal and set at least one limit. Minimum cannot exceed maximum.");
      return;
    }
    if (quantity !== "voltage_dc" && ((min != null && min <= 0) || (max != null && max <= 0))) {
      setError("Timing and frequency limits must be positive.");
      return;
    }
    setError(null);
    const plan = await generatePlan({ quick: { padId, expectation: { quantity, unit, nominal: null, min, max } } });
    if (!plan?.measurements.length) {
      setError("Could not compile this test. Check the log for details.");
      return;
    }
    if (!useBench.getState().state?.estop) await runPlan();
  }

  return (
    <Section label="Define a measurement by hand" right={board && <span className="text-[11px] text-grey">{board.name}</span>}>
      <form onSubmit={(event) => { event.preventDefault(); void runDefinedTest(); }}>
        <fieldset disabled={disabled} className="min-w-0 m-0 p-0 border-0 space-y-3">
          <div>
            <label htmlFor="quick-terminal" className="block text-[11px] text-grey">Signal terminal</label>
            <select id="quick-terminal" className="field mt-1" required value={padId} onChange={(e) => setTerminal(e.target.value)}>
              <option value="">Select a terminal</option>
              {signals.map((p) => <option key={p.id} value={p.id}>{p.label} ({p.ref}) · {p.net}</option>)}
            </select>
          </div>
          <div>
            <label htmlFor="quick-quantity" className="block text-[11px] text-grey">Measure</label>
            <select id="quick-quantity" className="field mt-1" value={quantity} onChange={(e) => {
              setQuantity(e.target.value as keyof typeof METRICS);
              setLower("");
              setUpper("");
            }}>
              {Object.entries(METRICS).map(([key, metric]) => <option key={key} value={key}>{metric.label}</option>)}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <label className="text-[11px] text-grey">Minimum ({unit})<input className="field mt-1" type="number" step="any" value={lower} onChange={(e) => setLower(e.target.value)} /></label>
            <label className="text-[11px] text-grey">Maximum ({unit})<input className="field mt-1" type="number" step="any" value={upper} onChange={(e) => setUpper(e.target.value)} /></label>
          </div>
          <Btn type="submit" variant="cta" arrow disabled={!padId}>Run test</Btn>
        </fieldset>
        {error && <p className="text-red text-[11px] mb-0" role="alert">{error}</p>}
      </form>
    </Section>
  );
}

/** Prompt -> AI plan -> run. Simple requests: "point at GND", "measure the 5 V rail". */
function PromptTest({ busy }: { busy: boolean }) {
  const prompt = useBench((s) => s.prompt);
  const planning = useBench((s) => s.planning);
  const suggestions = useSuggestions();
  async function go(runIt: boolean) {
    const plan = await generatePlan();
    if (runIt && plan && (plan.measurements.length || plan.pointings?.length) && !useBench.getState().state?.estop) await runPlan();
  }
  return (
    <Section label="What should the robot do?">
      <form onSubmit={(e) => { e.preventDefault(); void go(true); }}>
        <textarea
          className="field"
          rows={2}
          value={prompt}
          onChange={(e) => useBench.setState({ prompt: e.target.value })}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              if (!busy && prompt.trim()) void go(true);
            }
          }}
          placeholder="e.g. point at GND · show me the 5 V pin · measure the 3.3 V rail"
        />
        <div className="flex flex-wrap gap-1 mt-2">
          {suggestions.map((x) => (
            <button type="button" key={x} className="text-[10px] px-2 py-0.5 text-grey hover:text-black hover:bg-yellow" style={{ border: "1px solid var(--line)" }} onClick={() => useBench.setState({ prompt: x })}>
              {x}
            </button>
          ))}
        </div>
        <div className="flex gap-2 mt-3">
          <Btn type="submit" variant="cta" arrow disabled={busy || !prompt.trim()}>{planning ? "Planning…" : "Run"}</Btn>
          <Btn type="button" variant="line" disabled={busy || !prompt.trim()} onClick={() => void go(false)}>Plan only</Btn>
        </div>
      </form>
    </Section>
  );
}

/** Compact todo list of the current plan: what the robot will do, ticked off while it runs. */
function QuickPlanCard() {
  const plan = useBench((s) => s.planSource === "verification" ? null : s.plan);
  const planning = useBench((s) => s.planning);
  const status = useBench((s) => s.stepStatus);
  const running = useBench((s) => s.running);
  const report = useBench((s) => s.report);
  if (planning || !plan) {
    return <ActionPlan items={[{ label: "Plan the test", detail: "AI picks the points", status: "running" }]} note="Planning…" noteTone="live" />;
  }
  const items = planTodos(plan, status);
  const failed = items.some((t) => t.status === "error");
  const finished = !running && items.length > 1 && items.every((t) => t.status === "done");
  return (
    <ActionPlan
      items={items}
      note={running ? "Running…" : failed ? "A step failed. See the log." : finished ? (report ? report.headline : "Done") : "Ready. Run the plan to start."}
      noteTone={running ? "live" : failed ? "error" : finished ? "ok" : undefined}
    />
  );
}

export function HomePanel() {
  const prompt = useBench((s) => s.prompt);
  const plan = useBench((s) => s.planSource === "verification" ? null : s.plan);
  const planning = useBench((s) => s.planning);
  const testRunning = useBench((s) => s.running);
  const loopRunning = useLoop((s) => s.running);
  const running = testRunning || loopRunning;
  const report = useBench((s) => s.report);
  const reporting = useBench((s) => s.reporting);
  const connected = useBench((s) => s.connected);
  const estop = useBench((s) => s.state?.estop);
  const dut = useBench((s) => s.dut);
  const board = useBench((s) => s.scene?.board.name);
  const ai = useBench((s) => s.aiConfigured);
  const mode = useBench((s) => s.state?.mode);
  const switching = useBench((s) => s.benchSwitching);
  const moving = useBench((s) => Object.values(s.state?.arms ?? {}).some((arm) => arm.moving || arm.busy));
  const hasResults = useBench((s) => Object.keys(s.results).length > 0);
  const suggestions = useSuggestions();
  const busy = !connected || !mode || planning || running || reporting || switching || moving || Boolean(estop);
  return (
    <div>
      <Title sub="Say it in a few words: point at a pin with one probe, or measure a signal. The AI picks the points, the robot does the rest.">
        Quick <span className="text-yellow">Test</span>
      </Title>

      <PromptTest busy={busy} />
      {(planning || plan) && <QuickPlanCard />}
      {estop && <p className="text-yellow text-[11px]">Release the E-stop to run a test.</p>}
      {testRunning && !loopRunning && <Btn variant="danger" className="mb-4" onClick={stopRun}>Stop test</Btn>}
      <div className="text-[10px] text-grey mb-4">
        {ai === false ? "No OpenAI key: the plan comes from the simulator's netlist (simulation only)." : "The AI picks points and expectations. The bench procedure is fixed and the plan is checked before it runs."}
      </div>

      <details className="wiki-topic mb-3">
        <summary>Define a measurement by hand</summary>
        <div>
          <TestDefinition key={board} disabled={busy || (mode === "real" && !ai)} />
          {mode === "real" && !ai && <p className="text-yellow text-[11px]">Configure OpenAI for physical camera readings.</p>}
        </div>
      </details>

      <details className="wiki-topic mb-5">
        <summary>Board, photo and specification</summary>
        <div>
          <Section label="Board">
            <div className="text-[12px] mb-2">{board ?? "No board yet"}</div>
            {dut && (
              <div className="p-3 mb-2" style={{ borderLeft: "3px solid var(--yellow)", background: "#fff0660f" }}>
                <div className="flex items-center gap-2 mb-1">
                  <span className="t-group m-0">Program on the board</span>
                  <Chip>
                    {dut.name} v{dut.version}
                  </Chip>
                </div>
                <div className="text-[12px]">
                  <span className="text-grey">Spec:</span> {dut.spec.text}
                </div>
                <div className="mt-2">
                  <Btn variant="cta" size="sm" arrow disabled={busy} onClick={() => generatePlan({ fromSpec: true })} title="Compile the board’s acceptance criteria into a test">
                    {planning ? "Planning…" : "Generate from board spec"}
                  </Btn>
                </div>
              </div>
            )}
            <details>
              <summary className="t-group cursor-pointer">Add a photo of the board (optional)</summary>
              <div className="mt-2">
                <Upload />
              </div>
            </details>
          </Section>

        </div>
      </details>

      {plan && !running && (
        <Btn className="mb-5" variant="line" arrow disabled={busy || (plan.measurements.length === 0 && !plan.pointings?.length)} onClick={() => runPlan()}>
          {hasResults ? "Run plan again" : "Run reviewed plan"}
        </Btn>
      )}

      {plan && report && (
        <Section label="Result">
          <button
            className="w-full text-left p-3"
            style={{
              background: report.verdict === "pass" ? "#8dff8a1a" : report.verdict === "fail" ? "#ff5a4e1f" : "#fff0661a",
              border: `1px solid ${report.verdict === "pass" ? "#8dff8a66" : report.verdict === "fail" ? "#ff5a4e88" : "#fff06666"}`,
            }}
            onClick={() => useBench.setState({ reportOpen: true })}
          >
            <div className="flex items-center gap-2 mb-1">
              <Status s={report.verdict} />
              <span className="t-title text-[18px]">{report.headline}</span>
            </div>
            <div className="text-[11px] text-grey">Open full report →</div>
          </button>
        </Section>
      )}
      {plan && !running && !report && hasResults && (
        <Btn size="sm" disabled={reporting} onClick={makeReport} className="mb-6">
          {reporting ? "Writing report…" : "Make report"}
        </Btn>
      )}

      {plan && <PlanView />}

      <Section label="Log">
        <LogView />
      </Section>
    </div>
  );
}
