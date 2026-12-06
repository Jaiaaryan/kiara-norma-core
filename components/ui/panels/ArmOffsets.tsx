"use client";
// Global per-arm offsets for the pin pipeline (real.driver: pinpipe). Offset [dx, dy, dz] in table mm (checkerboard
// axes, z up) is added to every target the pipeline drives that arm to. Measure it here: click a checkerboard corner,
// the arm goes there, jog the needle until it sits exactly on the corner, save. Backend: pinpipe_bridge.py cal_*,
// /api/armoffset/*, saved in sim/config/arm_offsets_<bench>.json.
import { useCallback, useEffect, useState } from "react";
import { simGet, simPost } from "@/lib/sim";
import { useBench } from "@/lib/store";
import { Btn, Row, Section, Segmented } from "../kit";

type V3 = [number, number, number];
type Info = {
  offsets: Record<string, V3>;
  checker: { nx: number; ny: number; square_mm: number };
  markers: Record<string, [number, number][]>;
  connected: boolean;
  arms: string[];
  targets: Record<string, V3>;
};
type CalState = { ok: boolean; error?: string; arm: string; model_tip_mm: V3; target_mm: V3 | null; offset_mm: V3; measured_offset_mm?: V3 };

// hackathon rig: follower = "links" (left), leader = "rechts" (right)
const ARM_LABEL: Record<string, string> = { follower: "Left · follower (black)", leader: "Right · leader (red)" };
const ARM_COLOR: Record<string, string> = { follower: "#e8e8e8", leader: "#ff4d4d" };
const fmt = (v?: number[] | null) => (v ? v.map((x) => x.toFixed(1)).join(" · ") : "-");

export function ArmOffsets() {
  const scene = useBench((s) => s.scene);
  const mode = useBench((s) => s.state?.mode);
  const arms = scene?.arms.map((a) => a.name) ?? [];
  const [info, setInfo] = useState<Info | null>(null);
  const [arm, setArm] = useState<string>("");
  const [height, setHeight] = useState(2);
  const [step, setStep] = useState("1");
  const [withZ, setWithZ] = useState(false);
  const [cal, setCal] = useState<CalState | null>(null);
  const [edit, setEdit] = useState<Record<string, V3>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState("");

  const load = useCallback(() => {
    simGet<Info>("/api/armoffset")
      .then((r) => {
        setInfo(r);
        setEdit(r.offsets);
      })
      .catch((e) => setMsg((e as Error).message));
  }, []);
  useEffect(load, [load, mode]);
  useEffect(() => {
    if (!arm && arms.length) setArm(arms[0]);
  }, [arm, arms]);

  const run = async (label: string, path: string, body: object) => {
    setBusy(true);
    setMsg(`${label}…`);
    try {
      const r = await simPost<CalState>(path, { arm, ...body });
      if (!r.ok) setMsg(`${label}: ${r.error}`);
      else {
        setCal(r);
        setMsg("");
      }
      load();
    } catch (e) {
      setMsg(`${label}: ${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  const saveEdit = async (a: string, v: V3) => {
    const r = await simPost<{ ok: boolean }>("/api/armoffset/set", { arm: a, offset_mm: v }).catch((e) => (setMsg((e as Error).message), null));
    if (r?.ok) setMsg(`${a}: offset saved ${fmt(v)} mm`);
    load();
  };

  if (!info) return <Section label="Arm offsets (pin pipeline)"><p className="text-[11px] text-grey m-0">{msg || "loading…"}</p></Section>;

  const { nx, ny, square_mm: sq } = info.checker;
  const canMove = info.connected && info.arms.includes(arm) && !busy;
  const d = +step;
  const jog = (x: number, y: number, z: number) => run("jog", "/api/armoffset/jog", { x_mm: x * d, y_mm: y * d, z_mm: z * d });

  // top view in table mm: x right, y up (svg y flipped)
  const mk = Object.values(info.markers).flat();
  const xs = [-sq, nx * sq, ...mk.map((p) => p[0])];
  const ys = [-sq, ny * sq, ...mk.map((p) => p[1])];
  const pad = 10;
  const x0 = Math.min(...xs) - pad, x1 = Math.max(...xs) + pad, y0 = Math.min(...ys) - pad, y1 = Math.max(...ys) + pad;
  const squares = [];
  for (let i = -1; i < nx; i++) for (let j = -1; j < ny; j++) if ((i + j) % 2 === 0) squares.push(<rect key={`${i},${j}`} x={i * sq} y={j * sq} width={sq} height={sq} fill="#3a3a3a" />);
  const corners = [];
  for (let i = 0; i < nx; i++)
    for (let j = 0; j < ny; j++) {
      const x = i * sq, y = j * sq;
      const sel = cal?.target_mm && cal.arm === arm && cal.target_mm[0] === x && cal.target_mm[1] === y;
      corners.push(
        <circle
          key={`c${i},${j}`}
          cx={x}
          cy={y}
          r={sel ? 6 : 4.5}
          fill={sel ? "#fff066" : "rgba(255,240,102,0.25)"}
          stroke="#fff066"
          strokeWidth={1}
          style={{ cursor: canMove ? "pointer" : "not-allowed" }}
          onClick={() => canMove && run(`${arm} -> corner (${x}, ${y})`, "/api/armoffset/goto", { x_mm: x, y_mm: y, z_mm: height })}
        >
          <title>{`corner (${x}, ${y}) mm`}</title>
        </circle>,
      );
    }

  return (
    <Section
      label="Arm offsets (pin pipeline)"
      right={
        <div className="flex gap-2">
          <Segmented value={arm} options={arms.map((a) => ({ v: a, label: ARM_LABEL[a] ?? a }))} onChange={(a) => { setArm(a); setCal(null); }} />
        </div>
      }
    >
      <div className="flex gap-4 items-start">
        <svg viewBox={`${x0} ${-y1} ${x1 - x0} ${y1 - y0}`} className="w-[46%] shrink-0" style={{ background: "#1c1c1c" }} aria-label="checkerboard, click a corner">
          <g transform="scale(1,-1)">
            <rect x={-sq} y={-sq} width={(nx + 1) * sq} height={(ny + 1) * sq} fill="#cfcfcf" />
            {squares}
            {Object.entries(info.markers).map(([id, pts]) => (
              <g key={id}>
                <polygon points={pts.map((p) => p.join(",")).join(" ")} fill="none" stroke="#888" strokeWidth={1.5} />
              </g>
            ))}
            <line x1={0} y1={0} x2={50} y2={0} stroke="#ff4d4d" strokeWidth={2} />
            <line x1={0} y1={0} x2={0} y2={50} stroke="#4dff88" strokeWidth={2} />
            {Object.entries(info.targets).map(([a, t]) => (
              <circle key={a} cx={t[0]} cy={t[1]} r={9} fill="none" stroke={ARM_COLOR[a] ?? "#fff"} strokeWidth={1.5} strokeDasharray="3 2" />
            ))}
            {corners}
          </g>
          {Object.entries(info.markers).map(([id, pts]) => {
            const cx = pts.reduce((s, p) => s + p[0], 0) / pts.length, cy = pts.reduce((s, p) => s + p[1], 0) / pts.length;
            return <text key={id} x={cx} y={-cy} fill="#888" fontSize={18} textAnchor="middle" dominantBaseline="middle">{id}</text>;
          })}
          <text x={52} y={4} fill="#ff4d4d" fontSize={12}>+x</text>
          <text x={-6} y={-56} fill="#4dff88" fontSize={12}>+y</text>
        </svg>

        <div className="flex-1 min-w-0 flex flex-col gap-2 text-[11px]">
          {!info.connected && (
            <div className="text-yellow">{mode === "real" ? "Real mode is on but the pin pipeline is not connected." : "Switch to real mode (Settings -> Real robot) to move the arms. Offsets can be edited below."}</div>
          )}
          <div className="flex items-center gap-2">
            <span className="text-grey">needle height above the sheet, mm</span>
            <input className="field w-16" type="number" step={0.5} min={0} value={height} aria-label="height above sheet" onChange={(e) => setHeight(+e.target.value)} />
          </div>
          <div className="flex items-center gap-2 flex-wrap">
            <span className="text-grey">jog</span>
            <Segmented value={step} options={["0.5", "1", "2", "5"].map((v) => ({ v, label: `${v} mm` }))} onChange={setStep} />
          </div>
          <div className="grid grid-cols-4 gap-1 w-fit">
            <Btn size="sm" disabled={!canMove} onClick={() => jog(-1, 0, 0)}>-x</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => jog(1, 0, 0)}>+x</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => jog(0, 0, 1)}>up</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => run("lift", "/api/armoffset/lift", {})}>lift</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => jog(0, -1, 0)}>-y</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => jog(0, 1, 0)}>+y</Btn>
            <Btn size="sm" disabled={!canMove} onClick={() => jog(0, 0, -1)}>down</Btn>
          </div>
          <div>
            <Row k="target corner (x, y, h)" v={fmt(cal?.arm === arm ? cal.target_mm : null)} />
            <Row k="model tip (x, y, h)" v={fmt(cal?.arm === arm ? cal.model_tip_mm : null)} />
            <Row k="measured offset" v={fmt(cal?.arm === arm ? cal.measured_offset_mm : null)} accent />
            <Row k="saved offset" v={fmt(info.offsets[arm])} />
          </div>
          <label className="flex items-center gap-2">
            <input type="checkbox" checked={withZ} onChange={(e) => setWithZ(e.target.checked)} />
            <span>needle touches the sheet: save Z too</span>
          </label>
          <Btn size="sm" variant="cta" disabled={!canMove || !cal?.target_mm || cal.arm !== arm} onClick={() => run("save offset", "/api/armoffset/accept", { with_z: withZ })}>
            Needle is on the corner: save offset
          </Btn>
          {msg && <div className="text-yellow">{msg}</div>}
        </div>
      </div>

      <div className="mt-3 flex flex-col gap-1 text-[11px]">
        {arms.map((a) => {
          const v = edit[a] ?? [0, 0, 0];
          const set = (i: number, x: number) => setEdit({ ...edit, [a]: v.map((o, k) => (k === i ? x : o)) as V3 });
          return (
            <div key={a} className="flex items-center gap-2">
              <span className="w-48" style={{ color: ARM_COLOR[a] }}>{ARM_LABEL[a] ?? a}</span>
              {["dx", "dy", "dz"].map((n, i) => (
                <label key={n} className="flex items-center gap-1">
                  <span className="text-grey">{n}</span>
                  <input className="field w-16" type="number" step={0.1} value={v[i]} aria-label={`${a} ${n}`} onChange={(e) => set(i, +e.target.value)} />
                </label>
              ))}
              <Btn size="sm" onClick={() => saveEdit(a, v)}>Save</Btn>
              <Btn size="sm" variant="ghost" onClick={() => saveEdit(a, [0, 0, 0])}>Zero</Btn>
            </div>
          );
        })}
      </div>
      <p className="text-[10px] text-grey mb-0">
        Offset in mm along the checkerboard axes (z up), added to every target the pin pipeline sends that arm to. Click a corner: the arm goes there (with the
        current offset) at the set height. Jog until the needle is exactly over / on the corner, then save: offset = where the model thinks the tip is - the
        corner. Click the corner again to check. Leave Z alone unless the needle touches. Saved per bench in{" "}
        <span className="text-yellow">sim/config/arm_offsets_&lt;bench&gt;.json</span>.
      </p>
    </Section>
  );
}
