"use client";
// Settings: top camera (sim twin vs real), board placement (sim), instruments, AI, display.
import { useEffect, useState } from "react";
import { CAMERA_ROLES, listVideoDevices, stopUsb } from "@/lib/cameras";
import { getDut } from "@/lib/dut";
import { useLoop } from "@/lib/loop";
import { simGet, simPost } from "@/lib/sim";
import { useBench, useSettings } from "@/lib/store";
import type { CameraRole } from "@/lib/types";
import { BenchPage } from "../BenchPage";
import { Btn, Group, Row, Section, Segmented } from "../kit";
import { ArmOffsets } from "./ArmOffsets";
import { ArmTeach, RealRobot, TopCamUrl } from "./RobotSetup";

const ROLE_INFO: Record<CameraRole, string> = {
  overview: "the bench's only camera · ArUco fixture + PCB localisation, multimeter display crop",
};

function Cameras() {
  const cams = useSettings((s) => s.cameras);
  const setCamera = useSettings((s) => s.setCamera);
  const scene = useBench((s) => s.scene);
  const [devices, setDevices] = useState<MediaDeviceInfo[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const scan = () =>
    listVideoDevices()
      .then(setDevices)
      .catch((e) => setErr((e as Error).message));
  useEffect(() => {
    scan();
  }, []);
  return (
    <Section label="Camera" right={<Btn size="sm" onClick={scan}>Scan USB</Btn>}>
      <p className="text-[11px] text-grey mt-0">
        One top camera on every bench. Simulation renders it in the twin (pose from the bench yaml). Real mode uses the IP webcam
        (Top camera below) or, without one, the assigned USB webcam; set its vertical FOV for the ArUco pose estimate.
      </p>
      {err && <div className="text-red text-[11px] mb-2">{err}</div>}
      <div className="camera-settings-grid">{CAMERA_ROLES.filter((r) => !scene || r in scene.cameras).map((r) => {
        const c = cams[r];
        const meta = scene?.cameras[r];
        return (
          <div key={r} className="p-3" style={{ border: "1px solid var(--line)" }}>
            <div className="flex items-center gap-2 mb-1">
              <input type="checkbox" className="check" aria-label={`Enable ${r} camera`} checked={c.enabled} onChange={(e) => setCamera(r, { enabled: e.target.checked })} />
              <span className="uppercase tracking-[0.08em]">{r}</span>
              <span className="text-grey text-[10px] ml-auto">{meta ? `sim ${meta.resolution.join("×")} · ${meta.fovy_deg}°` : ""}</span>
            </div>
            <div className="text-[10px] text-grey mb-2">{meta?.label ? `${meta.label} · ` : ""}{ROLE_INFO[r]}</div>
            <div className="grid grid-cols-[minmax(0,1fr)_59px_59px_53px] gap-1 items-center text-[10px]">
              <span className="text-grey">USB device</span>
              <span className="text-grey">Width</span>
              <span className="text-grey">Height</span>
              <span className="text-grey">FOV °</span>
              <select
                className="field"
                aria-label={`${r} USB device`}
                value={c.deviceId}
                onChange={(e) => {
                  stopUsb(r);
                  setCamera(r, { deviceId: e.target.value });
                }}
              >
                <option value="">— USB device —</option>
                {devices.map((d) => (
                  <option key={d.deviceId} value={d.deviceId}>
                    {d.label || d.deviceId.slice(0, 10)}
                  </option>
                ))}
              </select>
              <input className="field" type="number" value={c.width} aria-label={`${r} width`} onChange={(e) => setCamera(r, { width: +e.target.value })} />
              <input className="field" type="number" value={c.height} aria-label={`${r} height`} onChange={(e) => setCamera(r, { height: +e.target.value })} />
              <input className="field" type="number" value={c.fovy} aria-label={`${r} vertical FOV in degrees`} onChange={(e) => setCamera(r, { fovy: +e.target.value })} />
            </div>
          </div>
        );
      })}</div>
    </Section>
  );
}

function BoardSetup() {
  const scene = useBench((s) => s.scene);
  const connected = useBench((s) => s.connected);
  const locked = useBench((s) => !s.connected || s.state?.mode !== "sim" || s.running || s.planning || s.reporting || s.benchSwitching || Object.values(s.state.arms).some((arm) => arm.moving || arm.busy));
  const loopRunning = useLoop((s) => s.running);
  const [boards, setBoards] = useState<{ id: string; name: string }[]>([]);
  const [id, setId] = useState(scene?.board.id ?? "");
  const [off, setOff] = useState<[number, number]>([0, 0]);
  const [yaw, setYaw] = useState(0);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ ok: boolean; text: string } | null>(null);
  useEffect(() => {
    if (!connected) return;
    simGet<{ id: string; name: string }[]>("/api/boards").then(setBoards).catch(() => undefined);
  }, [connected]);
  useEffect(() => {
    if (scene) setId(scene.board.id);
  }, [scene]);
  const apply = async () => {
    setBusy(true);
    setFeedback(null);
    try {
      await simPost("/api/board", { id, offset_mm: off, yaw_deg: yaw });
      useBench.setState({ pcb: null, plan: null, planSource: null, report: null, results: {}, targets: {}, manualTarget: null });
      await getDut();
      const text = `Board ${id} placed at (${off.join(", ")}) mm, ${yaw}°`;
      setFeedback({ ok: true, text });
      useBench.getState().addLog("ok", text);
    } catch (e) {
      const text = (e as Error).message;
      setFeedback({ ok: false, text });
      useBench.getState().addLog("error", text);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section label="Board on the fixture (simulation)">
      <select className="field mb-2" value={id} onChange={(e) => setId(e.target.value)}>
        {boards.map((b) => (
          <option key={b.id} value={b.id}>
            {b.name}
          </option>
        ))}
      </select>
      <div className="grid grid-cols-3 gap-1 mb-2">
        <label className="text-[10px] text-grey">
          offset x mm
          <input className="field" type="number" value={off[0]} onChange={(e) => setOff([+e.target.value, off[1]])} />
        </label>
        <label className="text-[10px] text-grey">
          offset y mm
          <input className="field" type="number" value={off[1]} onChange={(e) => setOff([off[0], +e.target.value])} />
        </label>
        <label className="text-[10px] text-grey">
          yaw °
          <input className="field" type="number" value={yaw} onChange={(e) => setYaw(+e.target.value)} />
        </label>
      </div>
      <div className="flex gap-2">
        <Btn size="sm" variant="cta" arrow disabled={busy || locked || loopRunning || !id} onClick={apply}>
          Place board
        </Btn>
        <Btn
          size="sm"
          disabled={busy || locked || loopRunning}
          onClick={() => {
            setOff([+(Math.random() * 30 - 15).toFixed(1), +(Math.random() * 20 - 10).toFixed(1)]);
            setYaw(+(Math.random() * 30 - 15).toFixed(0));
          }}
        >
          Randomise
        </Btn>
      </div>
      <p className="text-[10px] text-grey mb-0">With vision enabled, the top camera locates the fixture and board.</p>
      {feedback && <p role="status" className={feedback.ok ? "text-green" : "text-red"}>{feedback.text}</p>}
    </Section>
  );
}

function InstrumentsCfg() {
  const st = useBench((s) => s.state);
  const scene = useBench((s) => s.scene);
  const s = useSettings();
  return (
    <Section label="Instruments">
      <label className="flex items-center gap-2 mb-1">
        <input type="checkbox" className="check" checked={s.useInstrumentApi} onChange={(e) => s.set({ useInstrumentApi: e.target.checked })} /> read the instrument interface (SCPI / sim) as cross-check
      </label>
      <div className="flex items-center justify-between my-2">
        <span>Instrument setup per measurement</span>
        <Segmented
          value={s.instrumentSetup}
          options={[
            { v: "auto", label: "Auto (API/SCPI)" },
            { v: "operator", label: "Ask operator" },
          ]}
          onChange={(v) => s.set({ instrumentSetup: v })}
        />
      </div>
      <p className="text-[10px] text-grey mt-0">
        Auto sets DMM function and scope V/div, s/div, trigger from the plan, and presses Autoset when the signal doesn&apos;t fit. Without SCPI in real mode
        the operator is asked anyway.
      </p>
      {scene &&
        Object.entries(scene.instruments).map(([n, m]) => (
          <Row key={n} k={`${n} · ${m.model}`} v={m.scpi ? `SCPI ${m.scpi}` : m.has_api === false ? "no interface · camera" : "vision only"} />
        ))}
      <p className="text-[10px] text-grey mb-0">
        SCPI addresses: <span className="text-yellow">instruments.*.scpi</span> in bench.yaml (host:port).
      </p>
    </Section>
  );
}

function AiCfg() {
  const s = useSettings();
  const [h, setH] = useState<{ configured: boolean; model: string; fast_model: string } | null>(null);
  useEffect(() => {
    fetch("/api/ai/health")
      .then((r) => r.json())
      .then(setH)
      .catch(() => undefined);
  }, []);
  return (
    <Section label="AI agent">
      {h && (
        <>
          <Row k="OpenAI key" v={h.configured ? "configured" : "missing (.env OPENAI_API_KEY)"} accent={!h.configured} />
          <Row k="planner / report" v={h.model} />
          <Row k="vision reads" v={h.fast_model} />
        </>
      )}
      <label className="flex items-center gap-2 mt-2">
        <input type="checkbox" className="check" checked={s.aiUltraFast} onChange={(e) => s.set({ aiUltraFast: e.target.checked })} />{" "}
        <span className={s.aiUltraFast ? "text-yellow" : ""}>ultra fast mode</span> (OpenAI priority tier, low reasoning effort, costs more)
      </label>
      <label className="flex items-center gap-2 mt-1">
        <input type="checkbox" className="check" checked={s.aiReadInSim} onChange={(e) => s.set({ aiReadInSim: e.target.checked })} /> read rendered displays with AI vision in sim
      </label>
      <label className="flex items-center gap-2 mt-1">
        <input type="checkbox" className="check" checked={s.simGroundTruth} onChange={(e) => s.set({ simGroundTruth: e.target.checked })} /> sim: plan + pin positions from ground truth (test the robot
        without vision)
      </label>
    </Section>
  );
}

function Display() {
  const s = useSettings();
  return (
    <Section label="Display">
      <Group>Render quality</Group>
      <Segmented value={s.quality} options={(["high", "medium", "low"] as const).map((v) => ({ v, label: v }))} onChange={(v) => s.set({ quality: v })} />
      <div className="flex flex-col gap-1 mt-3">
        <label className="flex items-center gap-2">
          <input type="checkbox" className="check" checked={s.showKeepout} onChange={(e) => s.set({ showKeepout: e.target.checked })} /> planner keep-out box
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="check" checked={s.showTcp} onChange={(e) => s.set({ showTcp: e.target.checked })} /> probe tips (TCP)
        </label>
        <label className="flex items-center gap-2">
          <input type="checkbox" className="check" checked={s.camPreviews} onChange={(e) => s.set({ camPreviews: e.target.checked })} /> live camera previews
        </label>
      </div>
    </Section>
  );
}

function ProbeHolder() {
  const [deg, setDeg] = useState<number | null>(null);
  const [roll, setRoll] = useState(0);
  const [msg, setMsg] = useState("");
  useEffect(() => {
    simGet<{ mount_offset_deg: number; roll_deg: number }>("/api/holder")
      .then((r) => { setDeg(r.mount_offset_deg); setRoll(r.roll_deg); })
      .catch(() => setMsg("sim server not reachable"));
  }, []);
  const apply = async () => {
    if (deg === null) return;
    const r = await simPost<{ ok: boolean; error?: string; mount_offset_deg?: number }>("/api/holder", { mount_offset_deg: deg });
    setMsg(r.ok ? `applied: ${r.mount_offset_deg}°` : r.error ?? "failed");
  };
  return (
    <Section label="Probe holder">
      <div className="flex items-center gap-2">
        <span>Mount offset on the motor-7 horn (both arms), °</span>
        <input className="field w-20" type="number" step={5} value={deg ?? ""} aria-label="probe holder mount offset in degrees" onChange={(e) => setDeg(+e.target.value)} />
        <Btn size="sm" onClick={apply} disabled={deg === null}>Apply</Btn>
      </div>
      <p className="text-[10px] text-grey mb-0">
        Twin only: turns the holder about the motor-7 axis on top of its roll ({roll}°) and rebuilds the scene. Saved per bench. {msg && <span className="text-yellow">{msg}</span>}
      </p>
    </Section>
  );
}

function Hardware() {
  const hw = useBench((s) => s.state?.hardware);
  const scene = useBench((s) => s.scene);
  const dut = useBench((s) => s.dut);
  return (
    <Section label="Robot hardware (real mode)">
      <Row k="bridge" v={hw ? (hw.connected ? `connected: ${hw.arms.join(", ")}` : "not connected") : "sim mode"} />
      {scene?.gripper.style && <Row k="grippers" v={scene.gripper.style === "holder" ? "printed probe holder on the motor-7 horn" : scene.gripper.style === "stock" ? "stock gripper holding a plain probe" : "printed probe gripper (sprung, contact switch)"} />}
      {hw?.error && <div className="text-red text-[11px] mt-1">{hw.error}</div>}
      {dut && <Row k="Pi deployment" v={dut.sshConfigured ? "SSH upload and restart" : "operator deployment"} />}
      {scene?.arms.map((a) => (
        <Row key={a.name} k={`${a.name} (${a.tool})`} v={`base ${a.base.map((v) => (v * 1000).toFixed(0)).join(",")} mm · yaw ${a.yaw_deg}°`} />
      ))}
      <p className="text-[10px] text-grey mb-0">
        Serial ports + servo ids: <span className="text-yellow">sim/config/{scene?.bench?.id === "hackathon" ? "hackathon.yaml → arms[].hardware" : "bench.yaml → arm_hardware"}</span> · zero offsets: <span className="text-yellow">sim/config/calibration.yaml</span>
      </p>
      {dut && <p className="text-[10px] text-grey mb-0">Pi SSH host, path and restart command live under <code>dut.ssh</code> in the active bench profile.</p>}
    </Section>
  );
}

type TopCamStatus = {
  configured: boolean;
  url?: string;
  running: boolean;
  follow: boolean;
  source: "twin" | "real";
  template: boolean;
  calibration: null | { time: number; rms_checker_px: number; rms_markers_px: number; checker_square_mm: number; cam_pos_mm: number[]; fovy_deg: number; px_per_mm_desk: number; markers: { id: number; inferred?: boolean }[] };
  status: null | { state: string; error?: string; markers_used?: number[]; board?: { cx_mm: number; cy_mm: number; yaw_deg: number; inliers: number; resid_mm: number } };
};

/** Real top camera (phone with IP Webcam above the desk): calibration from the desk + live board tracking. */
function TopCam() {
  const [st, setSt] = useState<TopCamStatus | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const bench = useBench((s) => s.state?.bench);
  useEffect(() => {
    let alive = true;
    const poll = () => simGet<TopCamStatus>("/api/topcam/status").then((r) => alive && setSt(r)).catch(() => {});
    poll();
    const id = setInterval(poll, 1000);
    return () => {
      alive = false;
      clearInterval(id);
    };
  }, [bench]);
  if (!st?.configured) {
    return (
      <Section label="Top camera (real)">
        <p className="text-[11px] text-grey m-0">This bench has no network top camera (cameras.overview.real.url in its yaml).</p>
      </Section>
    );
  }
  const c = st.calibration;
  const s = st.status;
  const b = s?.board;
  const calibrate = async () => {
    setBusy(true);
    setMsg(null);
    try {
      const r = await simPost<{ ok: boolean; error?: string; rms_markers_px?: number }>("/api/topcam/calibrate");
      setMsg(r.ok ? `calibrated · ${r.rms_markers_px} px rms` : r.error ?? "failed");
    } catch (e) {
      setMsg((e as Error).message);
    } finally {
      setBusy(false);
    }
  };
  return (
    <Section
      label="Top camera (real)"
      right={
        <div className="flex gap-2">
          <Btn size="sm" on={st.follow} onClick={() => simPost("/api/topcam/follow", { on: !st.follow })}>
            {st.follow ? "Twin follows" : "Follow off"}
          </Btn>
          <Btn size="sm" title="One real frame -> twin board pose now" onClick={() => simPost<{ ok: boolean }>("/api/topcam/sync").then((r) => setMsg(r.ok ? "twin synced to the real board" : "sync: board not found"))}>
            Sync once
          </Btn>
          <Btn size="sm" disabled={busy} onClick={calibrate}>
            {busy ? "Calibrating…" : "Calibrate"}
          </Btn>
        </div>
      }
    >
      <TopCamUrl url={st.url} />
      <Row k="source" v={st.source === "real" ? "REAL: top camera drives the twin (View bar: Cam)" : "twin render (View bar: Cam -> real)"} accent={st.source === "real"} />
      <Row k="tracker" v={s?.state === "ok" ? `ok · markers ${s.markers_used?.join(",") || "calib pose"}` : (s?.state ?? "-") + (s?.error ? `: ${s.error}` : "")} accent={s?.state === "ok"} />
      <Row
        k="board (fixture)"
        v={b ? `x ${b.cx_mm.toFixed(1)} · y ${b.cy_mm.toFixed(1)} mm · ${b.yaw_deg.toFixed(1)}° · ${b.inliers} feat · ±${b.resid_mm} mm` : st.template ? "not in view" : "no template"}
        accent={!!b}
      />
      {c ? (
        <>
          <Row k="camera" v={`${c.cam_pos_mm.map((v) => v.toFixed(0)).join(", ")} mm · fovy ${c.fovy_deg.toFixed(1)}° · ${c.px_per_mm_desk.toFixed(2)} px/mm`} />
          <Row k="fit" v={`checker ${c.rms_checker_px} px · markers ${c.rms_markers_px} px · square ${c.checker_square_mm} mm`} />
          <Row k="markers" v={c.markers.map((m) => `${m.id}${m.inferred ? "?" : ""}`).join(" ")} />
        </>
      ) : (
        <Row k="calibration" v="none yet" />
      )}
      {msg && <div className="text-[11px] mt-1 text-yellow">{msg}</div>}
      <p className="text-[10px] text-grey mb-0">
        Calibrate with the 25 mm checkerboard clear (no board or arm on it) and the 80 mm ArUco sheets in view; only needed when the phone moved. A <span className="text-yellow">?</span> marker is
        hidden and only estimated: recalibrate once it is visible. Top cam tile: click <span className="text-yellow">twin / blend / real</span> to compare the twin with the camera.
      </p>
    </Section>
  );
}

const SECTIONS = [
  ["cameras", "Camera", Cameras],
  ["topcam", "Top camera", TopCam],
  ["board", "Board setup", BoardSetup],
  ["instruments", "Instruments", InstrumentsCfg],
  ["ai", "AI", AiCfg],
  ["display", "Display", Display],
  ["robot", "Real robot", RealRobot],
  ["armteach", "Arm position", ArmTeach],
  ["armoffset", "Arm offsets", ArmOffsets],
  ["holder", "Probe holder", ProbeHolder],
  ["hardware", "Robot hardware", Hardware],
] as const;

export function SettingsPanel() {
  return (
    <BenchPage title="Settings" description="Configure cameras, the fixture, instruments, AI and display for this bench." sections={SECTIONS.map(([id, label]) => [id, label])}>
      {SECTIONS.map(([id, , Content]) => <div key={id} id={id} className="bench-page-section"><Content /></div>)}
    </BenchPage>
  );
}
