"use client";
// Full test report (printable): verdict, per-measurement results with evidence images.
import { expectedInterval } from "@/lib/plan";
import { useBench } from "@/lib/store";
import { Btn, Status } from "./kit";
import { TimelineChart } from "./TimelineChart";

export function ReportOverlay() {
  const open = useBench((s) => s.reportOpen);
  const report = useBench((s) => s.report);
  const plan = useBench((s) => s.plan);
  const results = useBench((s) => s.results);
  const targets = useBench((s) => s.targets);
  const prompt = useBench((s) => s.prompt);
  const board = useBench((s) => s.scene?.board.name);
  const bench = useBench((s) => s.scene?.bench?.name);
  const hasScope = useBench((s) => Boolean(s.scene?.instruments?.scope));
  const dut = useBench((s) => s.dut);
  const mode = useBench((s) => s.state?.mode);
  if (!open || !report || !plan) return null;
  const tone = report.verdict === "pass" ? "var(--green)" : report.verdict === "fail" ? "var(--red)" : "var(--yellow)";
  return (
    <div className="fixed inset-0 z-40 bg-[#0e0e0ed9] backdrop-blur-sm overflow-y-auto fade-in" onClick={() => useBench.setState({ reportOpen: false })}>
      <div className="max-w-[920px] mx-auto my-10 glass-strong px-corners p-8" onClick={(e) => e.stopPropagation()}>
        <div className="flex items-start justify-between gap-6 mb-6">
          <div>
            <div className="t-label mb-2">Test report · {new Date().toLocaleString()}</div>
            <h1 className="t-title text-[44px] m-0" style={{ color: tone }}>
              {report.verdict}
            </h1>
            <p className="text-[18px] mt-3 mb-0 max-w-[620px] font-[family-name:var(--font-sans-x)]">{report.headline}</p>
          </div>
          <div className="flex gap-2 no-print">
            <Btn size="sm" onClick={() => window.print()}>
              Print / PDF
            </Btn>
            <Btn size="sm" variant="cta" onClick={() => useBench.setState({ reportOpen: false })}>
              Close
            </Btn>
          </div>
        </div>
        <div className="grid grid-cols-3 gap-4 text-[11px] mb-6">
          <div>
            <div className="t-group">Board</div>
            {board}
          </div>
          <div>
            <div className="t-group">Request</div>
            {prompt || (dut ? `Verify ${dut.name} against its spec: ${dut.spec.text}` : "basic power-up check")}
          </div>
          <div>
            <div className="t-group">Mode</div>
            {mode === "real" ? "Real robot" : "Simulation (digital twin)"}
            {bench ? ` · ${bench}` : ""}
          </div>
        </div>
        <p className="text-[13px] leading-[1.6] font-[family-name:var(--font-sans-x)] mb-6">{report.summary}</p>
        <hr className="hr-dash" />
        <div className="flex flex-col gap-5">
          {report.items.map((it, idx) => {
            // the report model may split one measurement into several items: evidence (images, chart) only on the first
            const first = report.items.findIndex((x) => x.measurement_id === it.measurement_id) === idx;
            const r = results[it.measurement_id];
            const m = plan.measurements.find((x) => x.id === it.measurement_id);
            const sigT = m ? targets[m.signal_point] : undefined;
            const imgs = first ? ([sigT?.crops?.[sigT.crops.length - 1], r?.dmm?.image, r?.scope?.image].filter(Boolean) as string[]) : [];
            const lbl = (id?: string) => plan.points.find((p) => p.id === id)?.label ?? id;
            return (
              <div key={`${it.measurement_id}-${idx}`} className="grid grid-cols-[1fr_auto] gap-5">
                <div>
                  <div className="flex items-center gap-3 mb-1">
                    <Status s={it.status} />
                    <span className="t-title text-[20px]">{it.title}</span>
                  </div>
                  <div className="grid grid-cols-2 gap-3 text-[12px] my-2">
                    <div>
                      <div className="t-group">Measured</div>
                      <span className="text-yellow">{it.measured}</span>
                    </div>
                    <div>
                      <div className="t-group">Expected</div>
                      {it.expected}
                    </div>
                  </div>
                  <p className="m-0 text-[13px] font-[family-name:var(--font-sans-x)] leading-[1.55]">{it.explanation}</p>
                  {first && r?.timeline && m && (
                    <div className="max-w-[460px] mt-2">
                      <TimelineChart timeline={r.timeline} expected={expectedInterval(m)} pass={r.checks?.find((c) => c.quantity === "toggle_interval")?.pass ?? null} />
                    </div>
                  )}
                  {m && first && (
                    <div className="text-[10px] text-grey mt-1 tabular">
                      red on {lbl(m.signal_point)}
                      {sigT && ` (${sigT.x_mm}, ${sigT.y_mm}) mm via ${sigT.source}`} · black on {lbl(r?.reference?.point_id) ?? "–"}
                      {r?.signal?.tilt_deg ? ` · tilt ${r.signal.tilt_deg.toFixed(0)}°` : ""}
                      {r?.contact ? ` · contact ${r.contact.ok ? "verified" : "failed"}${r.contact.attempts ? ` (${r.contact.attempts} reseat)` : ""}` : ""}
                      {r?.setup ? ` · DMM ${r.setup.dmm_mode}${hasScope ? `, scope ${r.setup.scope}${r.autoset ? " + autoset" : ""}` : ""}` : ""}
                      {r?.timeline ? ` · recorded ${r.timeline.window_s.toFixed(0)} s (${r.timeline.source === "camera" ? "camera" : "instrument interface"})` : ""}
                    </div>
                  )}
                </div>
                <div className="flex gap-2">
                  {imgs.map((src, i) => (
                    // eslint-disable-next-line @next/next/no-img-element
                    <img key={i} src={src} alt="" className="w-[132px] h-[100px] object-cover" style={{ border: "1px solid var(--line)" }} />
                  ))}
                </div>
              </div>
            );
          })}
        </div>
        {report.next_steps.length > 0 && (
          <>
            <hr className="hr-dash" />
            <div className="t-label mb-2">Next steps</div>
            <ul className="dash-list text-[13px] font-[family-name:var(--font-sans-x)]">
              {report.next_steps.map((s, i) => (
                <li key={i}>{s}</li>
              ))}
            </ul>
          </>
        )}
      </div>
    </div>
  );
}
