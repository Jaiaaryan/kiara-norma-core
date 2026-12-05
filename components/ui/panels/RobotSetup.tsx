"use client";
// Real robot: NormaCore Station link (servo buses, torque, tracking) and teaching where each arm stands on the desk.
// Backend: sim/benchsim/station.py (bridge), sim/benchsim/armcal.py (touch + fit), robot/ (the team's Station setup).
import { useCallback, useEffect, useState } from "react";
import { setBenchMode } from "@/lib/bench";
import { simGet, simPost } from "@/lib/sim";
import { useBench } from "@/lib/store";
import type { StationBus } from "@/lib/types";
import { Btn, Chip, Row, Section, Segmented } from "../kit";

type StationProbe = { url: string; reachable: boolean; connected: boolean; buses: StationBus[]; error?: string; configured?: Record<string, string | null>; driver?: string };

const R2D = 180 / Math.PI;

async function call<T>(label: string, fn: () => Promise<T>): Promise<T | null> {
  try {
    return await fn();
  } catch (e) {
    useBench.getState().addLog("error", `${label}: ${(e as Error).message}`);
    return null;
  }
}

/** Torque + twin sync buttons for one real arm (also used in Manual). */
export function ArmHardwareControls({ arm }: { arm: string }) {
  const hw = useBench((s) => s.state?.hardware);
  const st = hw?.arm_state?.[arm];
  if (!hw?.connected || !st) return null;
  const release = () => {
    if (!window.confirm(`Release torque on the real ${arm}?\nThe arm goes limp and DROPS. Hold it first.`)) return;
    call("release torque", () => simPost("/api/robot/torque", { arm, enabled: false }));
  };
  return (
    <div className="flex gap-2 items-center flex-wrap">
      {st.torque ? (
        <Btn size="sm" variant="danger" onClick={release} title="Limp arm: move it by hand, the twin follows">
          Release torque
        </Btn>
      ) : (
        <Btn size="sm" variant="cta" onClick={() => call("hold torque", () => simPost("/api/robot/torque", { arm, enabled: true }))} title="Hold the arm where it is now">
          Hold torque
        </Btn>
      )}
      <Btn size="sm" onClick={() => call("sync", () => simPost("/api/robot/sync", { arm }))} title="Twin <- measured joints">
        Sync twin
      </Btn>
      <span className="text-[11px] text-grey">
        {st.torque ? "holding" : "limp · twin follows the arm"} · lag {st.lag_deg ?? "-"}°
      </span>
    </div>
  );
}

export function RealRobot() {
  const mode = useBench((s) => s.state?.mode);
  const hw = useBench((s) => s.state?.hardware);
  const scene = useBench((s) => s.scene);
  const [probe, setProbe] = useState<StationProbe | null>(null);
  const [busy, setBusy] = useState(false);
  const look = useCallback(() => {
    setBusy(true);
    simGet<StationProbe>("/api/robot/station")
      .then(setProbe)
      .catch((e) => setProbe({ url: "?", reachable: false, connected: false, buses: [], error: (e as Error).message }))
      .finally(() => setBusy(false));
  }, []);
  useEffect(() => {
    if (mode !== "real") look();
  }, [mode, look]);
  const buses = hw?.connected ? hw.buses ?? [] : probe?.buses ?? [];
  const configured = probe?.configured ?? Object.fromEntries((scene?.arms ?? []).map((a) => [a.name, hw?.arm_state?.[a.name]?.bus ?? null]));
  return (
    <Section
      label="Real robot (NormaCore Station)"
      right={
        <div className="flex gap-2">
          <Btn size="sm" disabled={busy || mode === "real"} onClick={look}>
            {busy ? "Looking…" : "Look for Station"}
          </Btn>
          <Btn size="sm" variant={mode === "real" ? "line" : "cta"} onClick={() => setBenchMode(mode === "real" ? "sim" : "real")}>
            {mode === "real" ? "Back to sim" : "Connect real"}
          </Btn>
        </div>
      }
    >
      <Row k="station" v={`${hw?.url ?? probe?.url ?? "-"} · ${hw?.connected ? "CONNECTED" : probe?.reachable ? "reachable" : "not reachable"}`} accent={!!hw?.connected || !!probe?.reachable} />
      {hw?.connected && <Row k="stream" v={`state ${hw.frame_age_ms ?? "-"} ms old · servo speed ${hw.speed} / accel ${hw.accel}`} />}
      {hw?.error && <div className="text-red text-[11px] mt-1">{hw.error}</div>}
      {hw?.fault && <div className="text-red text-[11px] mt-1">fault: {hw.fault}</div>}
      {hw?.skipped?.map((w) => (
        <div key={w} className="text-yellow text-[11px] mt-1">
          {w}
        </div>
      ))}
      {probe?.error && !hw?.connected && <div className="text-grey text-[11px] mt-1">{probe.error}</div>}
      <div className="mt-2">
        {buses.length === 0 && <p className="text-[11px] text-grey m-0">No servo buses seen{probe?.reachable ? " (arm powered and plugged in?)" : ""}.</p>}
        {buses.map((b) => (
          <div key={b.serial} className="flex items-center gap-2 text-[11px] mb-1 flex-wrap">
            <Chip tone={b.role === "follower" ? "green" : "violet"}>{b.role}</Chip>
            <span className="text-white">{b.serial}</span>
            <span className="text-grey">
              {b.voltage} V · {b.motors} motors · torque {b.torque ? "on" : "off"}
            </span>
            {(b.arm ?? Object.entries(configured).find(([, s]) => s === b.serial)?.[0]) && <Chip tone="yellow">{b.arm ?? Object.entries(configured).find(([, s]) => s === b.serial)?.[0]}</Chip>}
            {b.problem && <span className="text-red">{b.problem}</span>}
            {b.errors && b.errors.length > 0 && <span className="text-red">{b.errors.join("; ")}</span>}
          </div>
        ))}
      </div>
      {(scene?.arms ?? []).map((a) => {
        const st = hw?.arm_state?.[a.name];
        const bus = st?.bus ?? configured[a.name];
        return (
          <div key={a.name} className="mt-3">
            <Row
              k={a.name}
              v={bus ? `bus ${bus}${st ? ` · base yaw scale ${st.yaw_scale}` : ""}` : "no hardware.bus: twin only in real mode"}
              accent={!!st}
            />
            {st?.q && <div className="text-[10px] text-grey">measured {st.q.map((v) => (v * R2D).toFixed(1)).join(" · ")}°</div>}
            <div className="mt-1">
              <ArmHardwareControls arm={a.name} />
            </div>
          </div>
        );
      })}
      <p className="text-[10px] text-grey mb-0 mt-3">
        Start Station on the computer with the servo USB: <span className="text-yellow">robot/scripts/run-station.sh</span> (web UI :8889, calibrate each arm there once). Bus serials:{" "}
        <span className="text-yellow">arms.*.hardware.bus</span>, link + speeds: <span className="text-yellow">real:</span> in the bench yaml (env STATION_URL overrides). In real mode every
        skill, jog, drag and AI plan streams its joint trajectory to the arm (at real.vmax_scale of the sim speed); arms without a bus stay twin-only. Stop the kiara console / IK API first:
        only one program should command the arm.
      </p>
    </Section>
  );
}

type Target = { id: string; label: string; fixture_mm: number[]; world: number[] };
type Fit = { n: number; model: string; base: number[]; yaw_deg: number; yaw_scale: number; rms_mm: number; max_mm: number; residual_mm?: Record<string, number>; moved_mm: number; turned_deg: number; ok: boolean; source: string; marker_check_mm?: Record<string, number> };
type CalStatus = { arm: string; samples: { target: string; source: string; time: string }[]; base: number[]; yaw_deg: number; yaw_scale: number; taught?: { time: string; rms_mm: number; n: number; source: string } | null; fit?: Fit | null; kiara: boolean; targets: Target[] };

/** Teach where an arm stands: put the needle on desk targets (markers, chessboard corners), record, fit, install. */
export function ArmTeach() {
  const scene = useBench((s) => s.scene);
  const mode = useBench((s) => s.state?.mode);
  const arms = scene?.arms.map((a) => a.name) ?? [];
  const [arm, setArm] = useState<string>("follower");
  const [st, setSt] = useState<CalStatus | null>(null);
  const [sel, setSel] = useState<string | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const load = useCallback(() => simGet<CalStatus>(`/api/armcal?arm=${arm}`).then(setSt).catch((e) => setMsg((e as Error).message)), [arm]);
  useEffect(() => {
    load();
  }, [load, scene?.arms]);
  const run = async (label: string, path: string, body: Record<string, unknown> = {}) => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await simPost<Record<string, unknown>>(path, { arm, ...body });
      if (r && r.ok === false) setMsg(`${label}: ${String(r.error)}`);
      await load();
      return r;
    } catch (e) {
      setMsg(`${label}: ${(e as Error).message}`);
      return null;
    } finally {
      setBusy(false);
    }
  };
  const done = new Set(st?.samples.map((s) => s.target));
  const fit = st?.fit;
  const next = st?.targets.find((t) => !done.has(t.id))?.id ?? null;
  const cur = sel ?? next;
  return (
    <Section label="Where the arms stand (teach by touching)" right={arms.length > 1 ? <Segmented value={arm} options={arms.map((a) => ({ v: a, label: a }))} onChange={setArm} /> : undefined}>
      <Row k="base now" v={st ? `${st.base.map((v) => (v * 1000).toFixed(1)).join(", ")} mm · yaw ${st.yaw_deg}° · yaw scale ${st.yaw_scale}` : "-"} />
      <Row k="taught" v={st?.taught ? `${st.taught.time} · ${st.taught.n} pts · rms ${st.taught.rms_mm} mm (${st.taught.source})` : "no (bench yaml)"} accent={!!st?.taught} />
      <p className="text-[11px] text-grey my-2">
        {mode === "real"
          ? "Release torque (holding the arm) or jog it, put the needle point on the target's cross, press Record. The arm's measured joints are stored."
          : "Sim mode: jog the twin's needle onto a target and record (rehearsal). Connect real for the actual arm."}{" "}
        3+ targets give a checked fit, 5+ also fit the base servo's yaw scale. Corners under the PCB can't be touched: skip them.
      </p>
      <div className="flex flex-wrap gap-1 mb-2">
        {st?.targets.map((t) => (
          <button
            key={t.id}
            className={`px-2 py-0.5 text-[11px] border ${t.id === cur ? "border-yellow text-yellow" : done.has(t.id) ? "border-green text-green" : "border-grey text-grey"}`}
            title={`${t.label} · fixture ${t.fixture_mm.join(", ")} mm`}
            onClick={() => setSel(t.id)}
          >
            {t.id}
            {fit?.residual_mm?.[t.id] != null ? ` ${fit.residual_mm[t.id]}` : done.has(t.id) ? " ✓" : ""}
          </button>
        ))}
      </div>
      {cur && (
        <div className="flex gap-2 flex-wrap items-center mb-2">
          <span className="text-[11px] text-white">{st?.targets.find((t) => t.id === cur)?.label}</span>
          <Btn size="sm" variant="cta" disabled={busy} onClick={() => run("record", "/api/armcal/record", { target: cur }).then(() => setSel(null))}>
            Needle is on it: record
          </Btn>
          <Btn size="sm" disabled={busy} onClick={() => run("go", "/api/armcal/goto", { target: cur, height_mm: 10 })} title="Planned move: needle straight down, 10 mm above the target (checks the current calibration)">
            Go 10 mm above
          </Btn>
          {done.has(cur) && (
            <Btn size="sm" variant="ghost" disabled={busy} onClick={() => run("remove", "/api/armcal/remove", { target: cur })}>
              Drop touch
            </Btn>
          )}
        </div>
      )}
      <div className="flex gap-2 flex-wrap">
        <Btn size="sm" disabled={busy || (st?.samples.length ?? 0) < 2} onClick={() => run("fit", "/api/armcal/fit")}>
          Fit ({st?.samples.length ?? 0})
        </Btn>
        {st?.kiara && (
          <Btn size="sm" disabled={busy} onClick={() => run("kiara", "/api/armcal/kiara")} title="Base pose from the kiara console's taught fit (robot/calibration/table_grid.yaml), via markers 0 and 1">
            From kiara teach
          </Btn>
        )}
        <Btn size="sm" variant={fit?.ok ? "cta" : "line"} disabled={busy || !fit} onClick={() => (fit?.ok || window.confirm("The fit is outside the limits. Install anyway?")) && run("install", "/api/armcal/install", { force: !fit?.ok })}>
          Install
        </Btn>
        <Btn size="sm" variant="ghost" disabled={busy || !st?.samples.length} onClick={() => window.confirm("Forget all touches of this arm?") && run("clear", "/api/armcal/remove", {})}>
          Clear touches
        </Btn>
        {st?.taught && (
          <Btn size="sm" variant="ghost" disabled={busy} onClick={() => window.confirm("Back to the bench yaml pose?") && run("reset", "/api/armcal/reset")}>
            Reset
          </Btn>
        )}
      </div>
      {fit && (
        <div className="mt-2">
          <Row k="fit" v={`${fit.model} · ${fit.n} pts · rms ${fit.rms_mm} mm · worst ${fit.max_mm} mm`} accent={fit.ok} />
          <Row k="new base" v={`${fit.base.map((v) => (v * 1000).toFixed(1)).join(", ")} mm · yaw ${fit.yaw_deg}° · yaw scale ${fit.yaw_scale}`} />
          <Row k="change" v={`moves ${fit.moved_mm} mm · turns ${fit.turned_deg}°`} />
          {fit.marker_check_mm && <Row k="marker check" v={Object.entries(fit.marker_check_mm).map(([k, v]) => `${k}: ${v} mm`).join(" · ")} />}
        </div>
      )}
      {msg && <div className="text-[11px] mt-2 text-red">{msg}</div>}
    </Section>
  );
}

/** Top camera address (phone with IP Webcam on the WiFi): its IP changes per network, so it is set here. */
export function TopCamUrl({ url }: { url?: string }) {
  const [v, setV] = useState(url ?? "");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => setV(url ?? ""), [url]);
  const save = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await simPost<{ ok: boolean; url: string; size?: number[]; error?: string }>("/api/topcam/url", { url: v });
      setMsg(r.ok ? { ok: true, text: `ok · ${r.size?.join("×")} from ${r.url}` } : { ok: false, text: r.error ?? "failed" });
      if (r.ok) setV(r.url);
    } catch (e) {
      setMsg({ ok: false, text: (e as Error).message });
    } finally {
      setBusy(false);
    }
  };
  return (
    <div className="mb-2">
      <div className="flex gap-2 items-center">
        <span className="t-span text-[11px] text-grey w-[110px] shrink-0">camera url</span>
        <input
          className="flex-1 bg-transparent border border-grey text-white text-[11px] px-2 py-1"
          value={v}
          placeholder="phone IP from IP Webcam, e.g. 10.172.200.15"
          onChange={(e) => setV(e.target.value)}
          onKeyDown={(e) => e.key === "Enter" && save()}
        />
        <Btn size="sm" disabled={busy || !v.trim()} onClick={save}>
          {busy ? "Testing…" : "Use"}
        </Btn>
      </div>
      {msg && <div className={`text-[11px] mt-1 ${msg.ok ? "text-green" : "text-red"}`}>{msg.text}</div>}
    </div>
  );
}
