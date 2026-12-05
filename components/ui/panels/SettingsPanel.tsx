"use client";
// Settings: cameras (sim twin vs USB webcams), board placement (sim), instruments, AI, display.
import { useEffect, useState } from "react";
import { CAMERA_ROLES, listVideoDevices, stopUsb } from "@/lib/cameras";
import { simGet, simPost } from "@/lib/sim";
import { useBench, useSettings } from "@/lib/store";
import type { CameraRole } from "@/lib/types";
import { Btn, Group, Row, Section, Segmented, Title } from "../kit";

const ROLE_INFO: Record<CameraRole, string> = {
  overview: "sees the markers and the board · ArUco fixture + PCB localisation",
  gripper: "on the follower gripper · close-up pin refinement",
  scope: "webcam on the oscilloscope screen",
  dmm: "webcam on the multimeter display (the only way to read a meter without an interface)",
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
    <Section label="Cameras" right={<Btn size="sm" onClick={scan}>Scan USB</Btn>}>
      <p className="text-[11px] text-grey mt-0">
        Simulation renders the twin&apos;s cameras (pose from <span className="text-yellow">sim/config/bench.yaml</span>). Real mode grabs the assigned USB webcam; set its vertical
        FOV for the ArUco pose estimate.
      </p>
      {err && <div className="text-red text-[11px] mb-2">{err}</div>}
      {CAMERA_ROLES.filter((r) => !scene || r in scene.cameras).map((r) => {
        const c = cams[r];
        const meta = scene?.cameras[r];
        return (
          <div key={r} className="mb-3 p-3" style={{ border: "1px solid var(--line)" }}>
            <div className="flex items-center gap-2 mb-1">
              <input type="checkbox" className="check" checked={c.enabled} onChange={(e) => setCamera(r, { enabled: e.target.checked })} />
              <span className="uppercase tracking-[0.08em]">{r}</span>
              <span className="text-grey text-[10px] ml-auto">{meta ? `sim ${meta.resolution.join("×")} · ${meta.fovy_deg}°` : ""}</span>
            </div>
            <div className="text-[10px] text-grey mb-2">{meta?.label ? `${meta.label} · ` : ""}{ROLE_INFO[r]}</div>
            <div className="grid grid-cols-[1fr_70px_70px_56px] gap-1 items-center">
              <select
                className="field"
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
              <input className="field" type="number" value={c.width} title="width" onChange={(e) => setCamera(r, { width: +e.target.value })} />
              <input className="field" type="number" value={c.height} title="height" onChange={(e) => setCamera(r, { height: +e.target.value })} />
              <input className="field" type="number" value={c.fovy} title="vertical FOV (deg)" onChange={(e) => setCamera(r, { fovy: +e.target.value })} />
            </div>
          </div>
        );
      })}
    </Section>
  );
}

function BoardSetup() {
  const scene = useBench((s) => s.scene);
  const [boards, setBoards] = useState<{ id: string; name: string }[]>([]);
  const [id, setId] = useState(scene?.board.id ?? "");
  const [off, setOff] = useState<[number, number]>([0, 0]);
  const [yaw, setYaw] = useState(0);
  const [busy, setBusy] = useState(false);
  useEffect(() => {
    simGet<{ id: string; name: string }[]>("/api/boards").then(setBoards).catch(() => undefined);
  }, []);
  useEffect(() => {
    if (scene) setId(scene.board.id);
  }, [scene]);
  const apply = async () => {
    setBusy(true);
    try {
      await simPost("/api/board", { id, offset_mm: off, yaw_deg: yaw });
      useBench.setState({ pcb: null, plan: null, report: null, results: {} });
      useBench.getState().addLog("ok", `Board ${id} placed at (${off.join(", ")}) mm, ${yaw}°`);
    } catch (e) {
      useBench.getState().addLog("error", (e as Error).message);
    }
    setBusy(false);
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
        <Btn size="sm" variant="cta" arrow disabled={busy} onClick={apply}>
          Place board
        </Btn>
        <Btn
          size="sm"
          disabled={busy}
          onClick={() => {
            setOff([+(Math.random() * 30 - 15).toFixed(1), +(Math.random() * 20 - 10).toFixed(1)]);
            setYaw(+(Math.random() * 30 - 15).toFixed(0));
          }}
        >
          Randomise
        </Btn>
      </div>
      <p className="text-[10px] text-grey mb-0">The vision pipeline never sees these numbers - it finds the board through the overview camera.</p>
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
        <input type="checkbox" className="check" checked={s.aiReadInSim} onChange={(e) => s.set({ aiReadInSim: e.target.checked })} /> read rendered displays with AI vision in sim
      </label>
      <label className="flex items-center gap-2 mt-1">
        <input type="checkbox" className="check" checked={s.refinePins} onChange={(e) => s.set({ refinePins: e.target.checked })} /> refine pins with the gripper camera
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

function Hardware() {
  const hw = useBench((s) => s.state?.hardware);
  const scene = useBench((s) => s.scene);
  return (
    <Section label="Robot hardware (real mode)">
      <Row k="bridge" v={hw ? (hw.connected ? `connected: ${hw.arms.join(", ")}` : "not connected") : "sim mode"} />
      {scene?.gripper.style && <Row k="grippers" v={scene.gripper.style === "stock" ? "stock gripper holding a plain probe" : "printed probe gripper (sprung, contact switch)"} />}
      {hw?.error && <div className="text-red text-[11px] mt-1">{hw.error}</div>}
      {scene?.arms.map((a) => (
        <Row key={a.name} k={`${a.name} (${a.tool})`} v={`base ${a.base.map((v) => (v * 1000).toFixed(0)).join(",")} mm · yaw ${a.yaw_deg}°`} />
      ))}
      <p className="text-[10px] text-grey mb-0">
        Serial ports + servo ids: <span className="text-yellow">arms.*.hardware</span> in bench.yaml · zero offsets: <span className="text-yellow">sim/config/calibration.yaml</span>
      </p>
    </Section>
  );
}

export function SettingsPanel() {
  return (
    <div>
      <Title sub="Stored in this browser (cameras, display) or on the sim server (board, instruments).">Settings</Title>
      <Cameras />
      <BoardSetup />
      <InstrumentsCfg />
      <AiCfg />
      <Display />
      <Hardware />
    </div>
  );
}
