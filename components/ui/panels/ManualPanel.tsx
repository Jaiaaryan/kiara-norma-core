"use client";
// Manual control: jog joints / Cartesian, click-to-probe on the PCB, sim pads, instruments, camera snapshots.
import { useEffect, useRef, useState } from "react";
import { captureCamera } from "@/lib/cameras";
import { locatePcb } from "@/lib/executor";
import { KIND_HEIGHT_MM, type TargetKind } from "@/lib/plan";
import { simPost, skill } from "@/lib/sim";
import { useBench } from "@/lib/store";
import type { ArmName, CameraRole } from "@/lib/types";
import { Btn, Group, Row, Section, Segmented, Title } from "../kit";
import { ArmHardwareControls } from "./RobotSetup";

const R2D = 180 / Math.PI;

async function act(label: string, fn: () => Promise<unknown>) {
  const { addLog } = useBench.getState();
  try {
    const r = (await fn()) as { elapsed_s?: number } | undefined;
    addLog("ok", `${label}${r?.elapsed_s != null ? ` (${r.elapsed_s}s)` : ""}`);
  } catch (e) {
    addLog("error", `${label}: ${(e as Error).message}`);
  }
}

function Joints({ arm }: { arm: ArmName }) {
  const a = useBench((s) => s.state?.arms[arm]);
  const [step, setStep] = useState(5);
  if (!a) return null;
  const jog = (j: number, d: number) => {
    const q = [...a.q_cmd];
    q[j] += (d * step) / R2D;
    act(`${arm} J${j + 1} ${d > 0 ? "+" : "-"}${step}°`, () => skill("move_joints", { arm, q }));
  };
  return (
    <Section label="Joints" right={<Segmented value={String(step)} options={[1, 5, 15].map((v) => ({ v: String(v), label: `${v}°` }))} onChange={(v) => setStep(+v)} />}>
      {a.q.map((q, j) => (
        <div key={j} className="flex items-center gap-2 py-0.5">
          <span className="text-grey w-[24px]">J{j + 1}</span>
          <div className="flex-1 h-[4px] relative" style={{ background: "var(--line)" }}>
            <div className="absolute top-[-3px] w-[3px] h-[10px] bg-yellow" style={{ left: `${((q + Math.PI) / (2 * Math.PI)) * 100}%` }} />
          </div>
          <span className="tabular w-[56px] text-right">{(q * R2D).toFixed(1)}°</span>
          <Btn size="sm" variant="line" onClick={() => jog(j, -1)} disabled={a.moving}>
            −
          </Btn>
          <Btn size="sm" variant="line" onClick={() => jog(j, 1)} disabled={a.moving}>
            +
          </Btn>
        </div>
      ))}
    </Section>
  );
}

function Cartesian({ arm }: { arm: ArmName }) {
  const a = useBench((s) => s.state?.arms[arm]);
  const [step, setStep] = useState(10);
  const mv = (dx: number, dy: number, dz: number) =>
    act(`${arm} move ${[dx, dy, dz].map((v) => v * step).join("/")} mm`, () =>
      skill("move_relative", { arm, dx: (dx * step) / 1000, dy: (dy * step) / 1000, dz: (dz * step) / 1000 }),
    );
  // keyboard jog: ←/→ = X, ↑/↓ = Y, Shift+↑/↓ or PgUp/PgDn = Z. One move at a time (held keys don't queue up).
  const mvRef = useRef(mv);
  mvRef.current = mv;
  useEffect(() => {
    let inFlight = false;
    const key = (e: KeyboardEvent) => {
      const t = e.target as HTMLElement | null;
      if (e.altKey || e.ctrlKey || e.metaKey) return;
      if (t?.isContentEditable || t?.closest("input, textarea, select, [role=dialog]")) return;
      const z = e.shiftKey || e.key.startsWith("Page");
      const d: Record<string, [number, number, number]> = {
        ArrowLeft: [-1, 0, 0],
        ArrowRight: [1, 0, 0],
        ArrowUp: z ? [0, 0, 1] : [0, 1, 0],
        ArrowDown: z ? [0, 0, -1] : [0, -1, 0],
        PageUp: [0, 0, 1],
        PageDown: [0, 0, -1],
      };
      const v = d[e.key];
      if (!v) return;
      e.preventDefault();
      const st = useBench.getState();
      if (inFlight || st.running || st.state?.arms[arm]?.moving) return;
      inFlight = true;
      void mvRef.current(...v).finally(() => (inFlight = false));
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [arm]);
  return (
    <Section label="Tool (world)" right={<Segmented value={String(step)} options={[1, 5, 10, 30].map((v) => ({ v: String(v), label: `${v}mm` }))} onChange={(v) => setStep(+v)} />}>
      {a && (
        <div className="text-[11px] text-grey mb-2 tabular">
          tcp {a.tcp.map((v) => (v * 1000).toFixed(1)).join(", ")} mm · tilt {a.tilt_deg.toFixed(0)}°
          <br />
          probe {a.probe?.compression_mm.toFixed(2) ?? "–"} mm · {a.probe?.force_n.toFixed(2) ?? "–"} N ·{" "}
          <span className={a.probe?.switch ? "text-green" : ""}>switch {a.probe?.switch ? "CLOSED" : "open"}</span>
          {a.contact.touching && <span className="text-green"> · on {a.contact.pad ?? a.contact.geom}</span>}
        </div>
      )}
      <p className="text-[11px] text-grey mt-0 mb-2">
        Or drag the gizmo at either probe tip in the 3D view: <span className="text-red">X</span>/<span className="text-green">Y</span>/<span style={{ color: "#4ea4ff" }}>Z</span> arrow = move along that axis, <span className="text-yellow">yellow ring</span> = move flat (hold <kbd className="text-yellow">Shift</kbd> = height), <kbd className="text-yellow">Esc</kbd> = cancel.
        Keys: <kbd className="text-yellow">←/→</kbd> X, <kbd className="text-yellow">↑/↓</kbd> Y, <kbd className="text-yellow">Shift+↑/↓</kbd> Z (one step each).
        <kbd className="text-yellow">Alt+click</kbd> (or Ctrl+click) on the fixture moves the PCB there (sim).
      </p>
      <div className="grid grid-cols-3 gap-1 w-[240px]">
        <span />
        <Btn size="sm" onClick={() => mv(0, 1, 0)}>
          +Y back
        </Btn>
        <Btn size="sm" onClick={() => mv(0, 0, 1)}>
          +Z up
        </Btn>
        <Btn size="sm" onClick={() => mv(-1, 0, 0)}>
          −X
        </Btn>
        <span />
        <Btn size="sm" onClick={() => mv(1, 0, 0)}>
          +X
        </Btn>
        <span />
        <Btn size="sm" onClick={() => mv(0, -1, 0)}>
          −Y front
        </Btn>
        <Btn size="sm" onClick={() => mv(0, 0, -1)}>
          −Z down
        </Btn>
      </div>
      <div className="flex gap-2 mt-3">
        <Btn size="sm" onClick={() => act(`${arm} home`, () => skill("home", { arm }))}>
          Home
        </Btn>
        <Btn size="sm" onClick={() => act(`${arm} retract`, () => skill("retract", { arm }))}>
          Retract
        </Btn>
        <Btn size="sm" onClick={() => act(`${arm} reseat`, () => skill("reseat", { arm, dx_mm: 0.25, dy_mm: 0 }))}>
          Reseat
        </Btn>
        <Btn size="sm" variant="danger" onClick={() => simPost("/api/halt")}>
          Halt
        </Btn>
      </div>
    </Section>
  );
}

function ProbeHere({ arm }: { arm: ArmName }) {
  const target = useBench((s) => s.manualTarget);
  const board = useBench((s) => s.scene?.board);
  const [kind, setKind] = useState<TargetKind>("header_female");
  const [pad, setPad] = useState("");
  return (
    <Section label="Probe">
      <Group>Click the PCB in the 3D view to set a target</Group>
      <div className="flex items-center gap-2 mb-2">
        <span className="tabular text-yellow flex-1">{target ? `(${target.x_mm.toFixed(1)}, ${target.y_mm.toFixed(1)}) mm fixture` : "no target"}</span>
        <select className="field !w-[150px]" value={kind} onChange={(e) => setKind(e.target.value as TargetKind)}>
          {Object.keys(KIND_HEIGHT_MM).map((k) => (
            <option key={k} value={k}>
              {k} ({KIND_HEIGHT_MM[k as TargetKind]}mm)
            </option>
          ))}
        </select>
      </div>
      <Btn
        variant="cta"
        size="sm"
        arrow
        disabled={!target}
        onClick={() =>
          act(`${arm} probe (${target!.x_mm}, ${target!.y_mm})`, async () => {
            const r = await skill<{ touched: boolean; sim_truth?: { pad?: string; net?: string } }>("probe", {
              arm,
              x: target!.x_mm,
              y: target!.y_mm,
              frame: "fixture",
              height_mm: KIND_HEIGHT_MM[kind],
              label: "manual",
              lean: true, // leaves room for the other probe
            });
            useBench.getState().addLog(r.touched ? "ok" : "warn", `touched=${r.touched} ${r.sim_truth?.pad ? `on ${r.sim_truth.pad} (${r.sim_truth.net})` : ""}`);
            return r;
          })
        }
      >
        Probe here with {arm}
      </Btn>
      {board && (
        <div className="mt-4">
          <Group>Sim ground truth (debug)</Group>
          <div className="flex gap-2">
            <select className="field" value={pad} onChange={(e) => setPad(e.target.value)}>
              <option value="">pad…</option>
              {board.pads.map((p) => (
                <option key={p.id} value={p.id}>
                  {p.id} · {p.label} · {p.net}
                </option>
              ))}
            </select>
            <Btn size="sm" disabled={!pad} onClick={() => act(`${arm} probe_pad ${pad}`, () => skill("probe_pad", { arm, pad_id: pad }))}>
              Probe
            </Btn>
          </div>
        </div>
      )}
    </Section>
  );
}

function InstrumentsBox() {
  const st = useBench((s) => s.state);
  const dmm = st?.instruments.dmm;
  const sc = st?.instruments.scope;
  const hasScope = useBench((s) => !s.scene || Boolean(s.scene.instruments?.scope));
  const fmt = (v: number | null | undefined, u: string, k = 1) => (v == null ? "?" : `${+(v * k).toPrecision(4)} ${u}`);
  const setup = (scope: "dc" | "waveform") =>
    act(`auto setup ${scope}`, async () => {
      const r = await simPost<{ operator_text: string; needs_operator: boolean }>("/api/instruments/setup", { dmm_mode: "DCV", scope, expect_v: 5, expect_hz: scope === "waveform" ? 1000 : null });
      useBench.getState().addLog(r.needs_operator ? "warn" : "info", `${r.needs_operator ? "Operator: " : ""}${r.operator_text}`);
    });
  return (
    <Section label="Instruments">
      <p className="text-[11px] text-grey mt-0">
        {hasScope
          ? "Red probe (leader) and black probe (follower) feed both the DMM (V/COM) and scope CH1 through the BNC-to-banana adapter. The black probe must sit on GND."
          : "Red probe (leader) and black probe (follower) go straight into the multimeter (V/COM). There is no scope on this bench."}
      </p>
      {st?.ground_fault && <div className="text-red text-[11px] mb-2">⚠ {st.ground_fault.msg}</div>}
      <div className="flex items-center justify-between mb-2">
        <Group>DMM</Group>
        <Segmented value={st?.dmm_mode ?? "DCV"} options={["DCV", "ACV", "FREQ"].map((v) => ({ v, label: v }))} onChange={(v) => simPost("/api/instruments/dmm/mode", { mode: v })} />
      </div>
      <div className="t-title text-[28px] text-yellow mb-3 tabular">{dmm?.text ?? "–"}</div>
      {hasScope && <div className="flex items-center justify-between mb-1">
        <Group>Scope CH1</Group>
        <div className="flex gap-1">
          <Btn size="sm" onClick={() => setup("dc")}>
            DC setup
          </Btn>
          <Btn size="sm" onClick={() => setup("waveform")}>
            Waveform setup
          </Btn>
          <Btn size="sm" variant="cta" onClick={() => act("scope autoset", () => simPost("/api/instruments/scope/autoset"))}>
            Autoset
          </Btn>
        </div>
      </div>}
      {sc && (
        <div className="text-[12px]">
          <Row k="setup" v={`${sc.preset} · ${fmt(sc.vdiv, "V")}/div · ${fmt(sc.tdiv, "ms", 1000)}/div · trig ${fmt(sc.trig_level, "V")}`} />
          <Row k="status" v={`${sc.clipped ? "CLIPPED" : "fits"} · ${sc.triggered ? "trig'd" : "auto (untriggered)"}`} accent={sc.clipped} />
          <Row k="freq / duty" v={`${fmt(sc.measure.freq, "Hz")} / ${fmt(sc.measure.duty, "%", 100)}`} />
          <Row k="mean / pk-pk" v={`${fmt(sc.measure.vavg, "V")} / ${fmt(sc.measure.vpp, "V")}`} />
        </div>
      )}
    </Section>
  );
}

function Snapshots() {
  const last = useBench((s) => s.lastCapture);
  const pcb = useBench((s) => s.pcb);
  const sceneCams = useBench((s) => s.scene?.cameras);
  const [busy, setBusy] = useState(false);
  const snap = async (r: CameraRole) => {
    setBusy(true);
    await act(`capture ${r}`, () => captureCamera(r));
    setBusy(false);
  };
  return (
    <Section label="Vision">
      <div className="flex flex-wrap gap-1 mb-2">
        <Btn size="sm" variant="cta" disabled={busy} onClick={() => act("locate PCB", locatePcb)}>
          Locate PCB (ArUco)
        </Btn>
        {(["overview", "gripper", "scope", "dmm"] as CameraRole[]).filter((r) => !sceneCams || r in sceneCams).map((r) => (
          <Btn key={r} size="sm" disabled={busy} onClick={() => snap(r)}>
            {r}
          </Btn>
        ))}
      </div>
      {pcb?.crop && (
        <>
          <Group>Rectified board (fixture mm grid)</Group>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={pcb.crop} alt="" className="w-full mb-2" />
        </>
      )}
      <div className="grid grid-cols-2 gap-1">
        {Object.entries(last).map(([r, src]) => (
          <div key={r} className="relative">
            {/* eslint-disable-next-line @next/next/no-img-element */}
            <img src={src} alt={r} className="w-full" />
            <span className="absolute left-0 top-0 t-span text-[10px]">{r}</span>
          </div>
        ))}
      </div>
    </Section>
  );
}

/** Real mode: is this arm physical, and its torque / sync controls. */
function RealArm({ arm }: { arm: ArmName }) {
  const hw = useBench((s) => (s.state?.mode === "real" ? s.state.hardware : null));
  if (!hw) return null;
  const real = hw.arms.includes(arm);
  return (
    <Section label={real ? "Real arm" : "Twin only"}>
      {real ? <ArmHardwareControls arm={arm} /> : <p className="text-[11px] text-grey m-0">This arm has no Station bus (arms.*.hardware.bus): it only moves in the twin.</p>}
    </Section>
  );
}

export function ManualPanel() {
  const [arm, setArm] = useState<ArmName>("leader");
  return (
    <div>
      <Title sub="Jog either arm, place a probe and read the instruments directly.">
        <span className="text-yellow">Manual</span>
      </Title>
      <div className="mb-5">
        <Segmented
          size="md"
          value={arm}
          onChange={setArm}
          options={[
            { v: "leader", label: "Leader · red probe" },
            { v: "follower", label: "Follower · black probe + cam" },
          ]}
        />
      </div>
      <RealArm arm={arm} />
      <ProbeHere arm={arm} />
      <Cartesian arm={arm} />
      <Joints arm={arm} />
      <InstrumentsBox />
      <Snapshots />
    </div>
  );
}
