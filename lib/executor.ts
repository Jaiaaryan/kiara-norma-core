"use client";
// Plan executor. The AI plans WHAT to measure (points + measurements); the bench procedure is fixed and compiled
// here (compileSteps), like a test engineer would do it by hand:
//   survey: find every probe point (top cam -> AI -> snap)
//   per measurement: instruments auto setup -> black probe on a reachable GND -> red probe on the signal ->
//                    verify contact (switches + floating-input check, reseat) -> autoset if needed -> read -> lift red
//   end: lift black, park both arms.
import { captureCamera, grabDmmFromTopCam, topCamSeesDmm } from "./cameras";
import { getDut, type DutInfo } from "./dut";
import { DEFAULT_TOL, lintPlan } from "./lint";
import {
  KIND_HEIGHT_MM,
  expectedInterval,
  recordWindow,
  setupFor,
  type Expectation,
  type DmmReading,
  type LocateResult,
  type Measurement,
  type MeasurementResult,
  type Plan,
  type PlanAI,
  type Pointing,
  type ProbePoint,
  type Report,
  type Step,
  type Target,
  type TargetKind,
  type Timeline,
} from "./plan";
import { analyzeTimeline, describeTimeline, timelineSummary } from "./timeline";
import { simGet, simPost, skill } from "./sim";
import { useBench, useSettings, type LogLine, type PcbLocation, type StepStatus } from "./store";
import type { BoardPad, DmmState, ScopeState, SimState } from "./types";

const log = (level: LogLine["level"], msg: string, img?: string) =>
  useBench.getState().addLog(level, msg, img);
const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));
let stopFlag = false;

class AiOffline extends Error {}

export async function aiPost<T>(path: string, body: unknown): Promise<T> {
  const ultra: Record<string, string> = useSettings.getState().aiUltraFast ? { "x-ai-ultrafast": "1" } : {};
  const r = await fetch(path, { method: "POST", headers: { "content-type": "application/json", ...ultra }, body: JSON.stringify(body) });
  const data = await r.json().catch(() => ({ ok: false, error: `HTTP ${r.status}` }));
  if (r.status === 503) throw new AiOffline(data.error);
  if (!data.ok) throw new Error(data.error || `HTTP ${r.status}`);
  return data as T;
}

const isSim = () => (useBench.getState().state?.mode ?? "sim") === "sim";
/** Demo run (presentation / fast loop): sim ground truth + instrument interface, no AI vision. Set by generatePlan / runPlan. */
let demoMode = false;
let reuseMeterSetup = false;
/** Real mode always uses the real top camera + vision; sim mode always the twin's cameras. */
const noVision = () => false;
/** Real robot on the pin pipeline (real.driver: pinpipe, sim/pinpipe): it locates the points itself on the top-camera
 *  photo and drives the arms with its own inverse kinematics; the twin only gives the order and mirrors the arms. */
const pinPipeline = () => !isSim() && useBench.getState().state?.hardware?.driver === "pinpipe";
const groundTruth = () => noVision() || (isSim() && (demoMode || useSettings.getState().simGroundTruth || useBench.getState().aiConfigured === false));

// ------------------------------------------------------------------------------------------ bench capabilities
const sceneNow = () => useBench.getState().scene;
/** The hackathon bench has no oscilloscope: everything goes through the multimeter. */
export const hasScope = () => Boolean(sceneNow()?.instruments?.scope);
/** false: handheld DMM without a remote interface (Extech EX330). Real bench: camera only. Sim: the truth is still served. */
export const dmmHasApi = () => sceneNow()?.instruments?.dmm?.has_api !== false;
const useApi = () => useSettings.getState().useInstrumentApi || demoMode;
const aiVision = () => !demoMode && !noVision() && (isSim() ? useSettings.getState().aiReadInSim : true);
/** Honest name of where an interface reading comes from. */
const apiName = () => (!isSim() ? "SCPI" : dmmHasApi() ? "sim interface" : "sim truth (this meter has no interface, on the real bench the camera reads it)");

// ------------------------------------------------------------------------------------------ geometry
/** board-top height above the fixture plate (mm) */
const planeZ = () => {
  const sc = useBench.getState().scene!;
  return (sc.board.top_z - sc.fixture.top_z) * 1000;
};

/** World (MuJoCo, m) -> fixture frame (mm) */
function worldToFixture(x: number, y: number, z = 0) {
  const fx = useBench.getState().scene!.fixture;
  const a = (-fx.yaw_deg * Math.PI) / 180;
  const dx = x - fx.pos[0],
    dy = y - fx.pos[1];
  return {
    x: 1000 * (dx * Math.cos(a) - dy * Math.sin(a)),
    y: 1000 * (dx * Math.sin(a) + dy * Math.cos(a)),
    z: 1000 * (z - fx.top_z),
  };
}

/** Undo the parallax of a feature at `h_mm` above the board seen in a board-plane rectified image. */
function parallaxCorrect(xr: number, yr: number, hMm: number, cam: number[] | undefined) {
  if (!cam || hMm <= 0) return { x: xr, y: yr };
  const zp = planeZ();
  const zf = zp + hMm;
  const k = (cam[2] - zf) / (cam[2] - zp);
  return { x: cam[0] + (xr - cam[0]) * k, y: cam[1] + (yr - cam[1]) * k };
}

// ------------------------------------------------------------------------------------------ skills
export async function locatePcb(): Promise<PcbLocation> {
  log("info", "Top camera: locating fixture markers + PCB");
  const { sceneVersion } = useBench.getState();
  const shot = await captureCamera("overview");
  if (useBench.getState().sceneVersion !== sceneVersion) throw new Error("Board changed during camera capture");
  const res = await simPost<
    { ok: boolean; error?: string; camera_pos_mm: number[]; plane_z_mm: number } & Omit<PcbLocation, "crop">
  >("/api/vision/locate_pcb", { image: shot.image, fovy_deg: shot.fovy, px_per_mm: 8 });
  if (!res.ok) throw new Error(res.error || "fixture not found");
  const pcb: PcbLocation & { camera_pos_mm?: number[] } = { ...res };
  if (res.board) {
    const b = res.board;
    const crop = await simPost<{ image: string }>("/api/vision/crop", {
      image_id: res.image_id,
      center_mm: [b.cx_mm, b.cy_mm],
      size_mm: Math.max(b.w_mm, b.h_mm) + 12,
      out_px: 1024,
      grid_mm: 5,
    });
    pcb.crop = crop.image;
    log(
      "ok",
      `PCB at (${b.cx_mm.toFixed(1)}, ${b.cy_mm.toFixed(1)}) mm, ${b.w_mm.toFixed(1)} x ${b.h_mm.toFixed(1)} mm, ${b.yaw_deg.toFixed(1)} deg · markers ${res.markers_used.join(",")} · reproj ${res.reprojection_px.toFixed(2)} px`,
      crop.image,
    );
  } else log("warn", "Markers found but no board outline detected");
  if (useBench.getState().sceneVersion !== sceneVersion) throw new Error("Board changed during localization");
  useBench.setState({ pcb });
  return pcb;
}


// ------------------------------------------------------------------------------------------ probe points
const targetOf = (id: string) => useBench.getState().targets[id];
const setTarget = (id: string, t: Target & { crops?: string[] }) => useBench.setState((s) => ({ targets: { ...s.targets, [id]: t } }));
const patch = (id: string, p: Partial<MeasurementResult>) => useBench.getState().patchResult(id, p);

const padKind = (k: string): TargetKind =>
  k === "header_female" || k === "header_male" || k === "testpoint_loop" || k === "screw_terminal" ? k : "testpoint_pad";

/** Sim-only oracle: board ground truth -> fixture mm (used when no OpenAI key is configured). */
function oracleTarget(p: ProbePoint): Target | null {
  const tok = /\[pad:([^\]]+)\]/.exec(p.target_query)?.[1];
  const sc = useBench.getState().scene!;
  const pad = sc.board.pads.find((x) => x.id === tok);
  if (!pad) return null;
  const b = sc.board;
  const pose = useBench.getState().state?.board?.pose ?? b.pose; // live (top-camera tracked) pose when available
  const a = (pose.yaw_deg * Math.PI) / 180;
  const lx = pad.pos[0] / 1000 - b.size[0] / 2000,
    ly = pad.pos[1] / 1000 - b.size[1] / 2000;
  const wx = pose.pos[0] + lx * Math.cos(a) - ly * Math.sin(a);
  const wy = pose.pos[1] + lx * Math.sin(a) + ly * Math.cos(a);
  const f = worldToFixture(wx, wy);
  return { x_mm: +f.x.toFixed(2), y_mm: +f.y.toFixed(2), kind: padKind(pad.kind), confidence: 1, source: "sim-oracle", label: pad.label, height_mm: pad.z };
}

type Crop = { image: string; x0: number; y0: number; x1: number; y1: number };

async function locatePoint(p: ProbePoint) {
  if (pinPipeline() && !noVision()) {
    // Our own vision (sim/pinpipe), with Settings -> AI -> "real: use cameras" on: Claude finds the described point on
    // the top-camera photo. Off (default): the pin comes from the twin's board model (placed by the top-cam
    // calibration) like any no-vision run; the pipeline still drives the arms. The board model only
    // supplies the feature height of a known pad; the position comes from the picture.
    const known = oracleTarget(p);
    const height = known?.height_mm ?? KIND_HEIGHT_MM[p.target_kind];
    const query = p.target_query.replace(/\s*\[pad:[^\]]+\]/, "");
    const r = await simPost<{ ok: boolean; found: boolean; x_mm: number | null; y_mm: number | null; confidence: string; label: string; error?: string }>("/api/pin/locate", { query, height_mm: height })
      .catch((e: Error) => ({ ok: false, found: false, x_mm: null, y_mm: null, confidence: "low", label: "", error: e.message }));
    if (!r.ok || !r.found || r.x_mm == null || r.y_mm == null) {
      // vision failed (no Claude CLI in docker, point not seen ...): the twin's board model (top-cam calibrated) knows the pad
      if (known) {
        setTarget(p.id, known);
        return log("warn", `${p.id} ${p.label}: pin vision failed (${r.error ?? `not found ${r.label}`}) → board model (${known.x_mm}, ${known.y_mm}) mm`);
      }
      throw new Error(`pin pipeline: ${r.error ?? `not found (${r.label})`}`);
    }
    if (known && Math.hypot(known.x_mm - r.x_mm, known.y_mm - r.y_mm) > 3) {
      setTarget(p.id, known);
      return log("warn", `${p.id} ${p.label}: pin vision (${r.x_mm}, ${r.y_mm}) is off the terminal → board model (${known.x_mm}, ${known.y_mm}) mm`);
    }
    const confidence = r.confidence === "high" ? 0.9 : r.confidence === "medium" ? 0.7 : 0.4;
    setTarget(p.id, { x_mm: r.x_mm, y_mm: r.y_mm, kind: known?.kind ?? p.target_kind, confidence, source: "pin-pipeline", label: r.label, height_mm: height });
    return log("ok", `${p.id} ${p.label}: pin pipeline (${r.x_mm}, ${r.y_mm}) mm · ${r.confidence} · "${r.label}"`);
  }
  if (groundTruth()) {
    const t = oracleTarget(p);
    if (t) {
      setTarget(p.id, t);
      return log("info", `${p.id} ${p.label}: sim ground truth (${t.x_mm}, ${t.y_mm})`);
    }
  }
  let pcb = useBench.getState().pcb as (PcbLocation & { camera_pos_mm?: number[] }) | null;
  if (!pcb) pcb = await locatePcb();
  if (!pcb?.board) throw new Error("PCB not located");
  const b = pcb.board;
  const crops: string[] = [];
  try {
    // pass 1: whole board
    const c1 = await simPost<Crop>("/api/vision/crop", { image_id: pcb.image_id, center_mm: [b.cx_mm, b.cy_mm], size_mm: Math.max(b.w_mm, b.h_mm) + 10, out_px: 1024, grid_mm: 5 });
    const r1 = (await aiPost<{ result: LocateResult }>("/api/ai/locate", { query: p.target_query.replace(/\s*\[pad:[^\]]+\]/, ""), kind_hint: p.target_kind, image: c1.image, extent: c1, pass: 1 })).result;
    crops.push(c1.image);
    if (!r1.found || r1.x_mm == null || r1.y_mm == null) throw new Error(`not found: ${r1.reasoning}`);
    log("ai", `${p.id} coarse: (${r1.x_mm.toFixed(1)}, ${r1.y_mm.toFixed(1)}) "${r1.label_seen}" · ${(r1.confidence * 100).toFixed(0)}%`);
    // pass 2: zoom
    const c2 = await simPost<Crop>("/api/vision/crop", { image_id: pcb.image_id, center_mm: [r1.x_mm, r1.y_mm], size_mm: 16, out_px: 900, grid_mm: 1, marks: [{ x: r1.x_mm, y: r1.y_mm }] });
    crops.push(c2.image);
    const r2 = (await aiPost<{ result: LocateResult }>("/api/ai/locate", { query: p.target_query.replace(/\s*\[pad:[^\]]+\]/, ""), kind_hint: p.target_kind, image: c2.image, extent: c2, pass: 2 })).result;
    let x = r2.found && r2.x_mm != null ? r2.x_mm : r1.x_mm;
    let y = r2.found && r2.y_mm != null ? r2.y_mm : r1.y_mm;
    const kind = r2.kind !== "unknown" ? r2.kind : p.target_kind;
    // snap to the nearest pad/hole/pin blob (rectified coords)
    const sn = await simPost<{ x_mm: number; y_mm: number; snapped: boolean }>("/api/vision/snap", { image_id: pcb.image_id, x_mm: x, y_mm: y, radius_mm: 1.2 });
    if (sn.snapped && Math.hypot(sn.x_mm - x, sn.y_mm - y) < 1.5) {
      x = sn.x_mm;
      y = sn.y_mm;
    }
    const c = parallaxCorrect(x, y, KIND_HEIGHT_MM[kind], pcb.camera_pos_mm);
    const known = oracleTarget(p);
    if (known && Math.hypot(known.x_mm - c.x, known.y_mm - c.y) > 3) {
      // vision picked another screw than the named terminal: the board model knows where that terminal is
      setTarget(p.id, { ...known, source: "board-model", crops });
      return log("warn", `${p.id} ${p.label}: vision (${c.x.toFixed(1)}, ${c.y.toFixed(1)}) is ${Math.hypot(known.x_mm - c.x, known.y_mm - c.y).toFixed(1)} mm off the terminal → board model (${known.x_mm}, ${known.y_mm}) mm`);
    }
    const target = { x_mm: +c.x.toFixed(2), y_mm: +c.y.toFixed(2), kind, confidence: r2.confidence, source: "overview", label: r2.label_seen, crops };
    setTarget(p.id, target);
    log("ok", `${p.id} ${p.label} → (${target.x_mm}, ${target.y_mm}) mm [${kind}]`, c2.image);
  } catch (e) {
    if (e instanceof AiOffline && isSim()) {
      const t = oracleTarget(p);
      if (!t) throw new Error("AI offline and no sim pad reference in the target query");
      setTarget(p.id, { ...t, crops });
      return log("warn", `${p.id}: AI offline → sim ground truth ${t.label} at (${t.x_mm}, ${t.y_mm})`);
    }
    const t = oracleTarget(p);
    if (t) {
      setTarget(p.id, { ...t, source: "board-model", crops });
      return log("warn", `${p.id} ${p.label}: vision failed (${(e as Error).message}) → board model (${t.x_mm}, ${t.y_mm}) mm`);
    }
    throw e;
  }
}

// ------------------------------------------------------------------------------------------ two-probe measurement
/** Which arm holds which probe (signal = red, reference = black). */
function armFor(role: "signal" | "reference"): string {
  const a = useBench.getState().scene?.arms.find((x) => x.tool_cfg?.role === role);
  return a?.name ?? (role === "signal" ? "leader" : "follower");
}

let refOn: { point_id: string; outcome: ProbeOutcome } | null = null; // black probe currently sitting on this GND point
let sigDown = false;
let sigFirst: string | null = null; // measurement whose red probe went down before the black one

const pt = (id: string) => {
  const t = targetOf(id);
  if (!t) throw new Error(`point ${id} was not located`);
  return { id, x: t.x_mm, y: t.y_mm, height_mm: t.height_mm ?? KIND_HEIGHT_MM[t.kind] };
};

type ProbeOutcome = NonNullable<MeasurementResult["signal"]>;
type ProbeRes = {
  touched: boolean;
  contact_height_mm?: number;
  plan?: { tilt_deg?: number };
  probe?: { force_n: number; switch: boolean };
  sim_truth?: { pad?: string | null; net?: string | null };
  yielded?: string[];
};

async function probeArm(arm: string, pointId: string, awayFrom: { x: number; y: number } | undefined, autoYield: boolean, what: string): Promise<ProbeOutcome> {
  const p = pt(pointId);
  const res = await skill<ProbeRes>("probe", {
    arm,
    x: p.x,
    y: p.y,
    frame: "fixture",
    label: pointId,
    height_mm: p.height_mm,
    away_from: awayFrom ? [awayFrom.x, awayFrom.y] : undefined,
    auto_yield: autoYield,
  });
  const out: ProbeOutcome = {
    point_id: pointId,
    touched: res.touched,
    force_n: res.probe?.force_n,
    contact_height_mm: res.contact_height_mm,
    tilt_deg: res.plan?.tilt_deg,
    truth: res.sim_truth,
  };
  const truth = res.sim_truth ? ` · sim: ${res.sim_truth.pad ? `on ${res.sim_truth.pad} (${res.sim_truth.net})` : "off copper"}` : "";
  log(
    res.touched ? "ok" : "warn",
    `${what} on ${pointId}: ${res.touched ? `contact, ${res.probe?.force_n?.toFixed(2) ?? "?"} N` : "NO contact"} · tilt ${res.plan?.tilt_deg?.toFixed(0) ?? 0}°${res.yielded?.length ? ` · ${res.yielded.join(",")} yielded` : ""}${truth}`,
  );
  return out;
}

export async function askOperator(title: string, text: string) {
  log("warn", `Operator: ${text}`);
  const ok = await new Promise<boolean>((resolve) => useBench.setState({ operator: { title, text, resolve } }));
  useBench.setState({ operator: null });
  if (!ok) throw new Error("operator cancelled");
}

/** DMM function + scope V/div, s/div, trigger from what the plan expects. Auto via API/SCPI, else the operator. */
async function setupInstruments(m: Measurement) {
  const want = setupFor(m, { hasScope: hasScope() });
  const operatorMode = useSettings.getState().instrumentSetup === "operator";
  const res = await simPost<{ applied: string[]; needs_operator: boolean; operator_text: string }>("/api/instruments/setup", want);
  const needs = (res.needs_operator && !(reuseMeterSetup && !hasScope())) || (!demoMode && operatorMode && !reuseMeterSetup);
  if (needs) await askOperator(`Instruments for ${m.title}`, res.operator_text);
  patch(m.id, { setup: { ...want, applied: res.applied, needs_operator: needs, operator_text: res.operator_text } });
  log("info", `${m.id} setup (${needs ? "operator" : "auto"}): ${res.operator_text}`);
}

/** Black probe onto a GND point from which the red probe can still reach the signal (planned for both arms).
 *  When one arm would block the other in that order, the red probe goes down first and the black one around it. */
async function placeReference(m: Measurement) {
  const refArm = armFor("reference");
  const sig = pt(m.signal_point);
  const cands = m.reference_points.filter((id) => targetOf(id));
  if (!cands.length) throw new Error("no located GND point for the black probe");
  const order = refOn ? [refOn.point_id, ...cands.filter((c) => c !== refOn!.point_id)] : cands;
  const pair = await simPost<{ ok: boolean; reference: string | null; order?: "reference_first" | "signal_first" | null; tried: { id: string; order?: string; error: string }[] }>("/api/skills/check_pair", {
    args: { signal: sig, references: order.map(pt), frame: "fixture" },
  });
  const blocked = pair.tried?.filter((t) => t.order !== "signal_first").map((t) => t.id) ?? [];
  if (blocked.length) log("info", `${m.id}: black probe can't sit on ${blocked.join(", ")} while red reaches ${m.signal_point}`);
  if (!pair.ok || !pair.reference) throw new Error(`no GND point lets both probes reach ${m.signal_point}`);
  const st = await simGet<SimState>("/api/state");
  const redFirst = pair.order === "signal_first"; // no order (pin pipeline bridge): black first
  if (refOn && refOn.point_id === pair.reference && !redFirst && st.arms[refArm]?.probe?.switch) {
    log("info", `${m.id}: black probe stays on ${refOn.point_id}`);
    patch(m.id, { reference: refOn.outcome });
    return;
  }
  await liftReference();
  if (redFirst) {
    log("info", `${m.id}: red probe goes down first, black probe onto ${pair.reference} around it`);
    await probeSignal(m, pt(pair.reference), true);
    sigFirst = m.id;
  }
  const out = await probeArm(refArm, pair.reference, sig, !redFirst, "black probe");
  patch(m.id, { reference: out });
  if (!out.touched) {
    await skill("retract", { arm: refArm }).catch(() => undefined);
    throw new Error(`black probe found no contact on ${pair.reference}`);
  }
  refOn = { point_id: pair.reference, outcome: out };
  await sleep(200);
  const st2 = await simGet<SimState>("/api/state");
  if (st2.ground_fault) {
    await skill("retract", { arm: refArm }).catch(() => undefined);
    refOn = null;
    throw new Error(`${st2.ground_fault.msg} - black probe lifted`);
  }
}

async function probeSignal(m: Measurement, awayFrom?: { x: number; y: number }, autoYield = false) {
  if (sigFirst === m.id) {
    sigFirst = null; // already down (placed before the black probe)
    return;
  }
  if (!awayFrom && !refOn) throw new Error("black probe is not placed");
  sigDown = true;
  const out = await probeArm(armFor("signal"), m.signal_point, awayFrom ?? pt(refOn!.point_id), autoYield, "red probe");
  patch(m.id, { signal: out });
  if (!out.touched) throw new Error("red probe found no contact");
}

/** A floating input looks the same on the real bench: the DMM wanders by mV, the scope shows mains hum. */
async function floatingCheck(): Promise<{ floating: boolean; why: string }> {
  if (!useApi() || (!isSim() && !dmmHasApi())) return { floating: false, why: "no instrument interface, trusting the contact switches" };
  const vs: number[] = [];
  for (let i = 0; i < 5; i++) {
    const d = await simGet<{ ok: boolean; value?: number }>("/api/instruments/dmm").catch(() => null);
    if (d?.ok && typeof d.value === "number") vs.push(d.value);
    await sleep(120);
  }
  const sc = hasScope() ? await simGet<{ ok: boolean; measure?: Record<string, number | null> }>("/api/instruments/scope").catch(() => null) : null;
  const mean = vs.length ? vs.reduce((a, b) => a + b, 0) / vs.length : 0;
  const spread = vs.length ? Math.max(...vs) - Math.min(...vs) : 0;
  const drift = vs.length >= 3 && Math.abs(mean) < 0.15 && spread > 0.004;
  const f = sc?.measure?.freq,
    vpp = sc?.measure?.vpp;
  const hum = f != null && Math.abs(f - 50) < 2 && vpp != null && vpp < 0.6;
  return {
    floating: drift || hum,
    why: drift ? `DMM wandering (${(mean * 1000).toFixed(1)} mV, ${(spread * 1000).toFixed(1)} mV spread)` : hum ? "scope shows 50 Hz mains hum" : "",
  };
}

/** Switching signals: an open relay output can look dead for a moment. Wait for one driven level before blaming the contact. */
async function waitForLevel(seconds: number): Promise<boolean> {
  const end = Date.now() + seconds * 1000;
  while (Date.now() < end && !stopFlag) {
    const d = await simGet<{ ok: boolean; value?: number }>("/api/instruments/dmm").catch(() => null);
    if (d?.ok && typeof d.value === "number" && Math.abs(d.value) > 0.5) return true;
    await sleep(150);
  }
  return false;
}

async function verifyContact(m: Measurement) {
  const sigArm = armFor("signal"),
    refArm = armFor("reference");
  const scrub: [number, number][] = [
    [0.25, 0],
    [-0.25, 0.25],
    [0, -0.3],
  ];
  let why = "";
  for (let attempt = 0; attempt <= scrub.length; attempt++) {
    await sleep(250);
    const st = await simGet<SimState>("/api/state");
    if (st.ground_fault) throw new Error(st.ground_fault.msg);
    // Real arms have no contact sensor yet: the guarded descent to press depth counts as contact (skills._touched),
    // the meter reading (when there is one) confirms it.
    const real = !isSim();
    const sigSw = real || st.arms[sigArm]?.probe?.switch,
      refSw = real || st.arms[refArm]?.probe?.switch;
    let fl = { floating: true, why: `${!refSw ? "black" : "red"} probe contact switch open` };
    if (sigSw && refSw) {
      // Demo still requires simulated physical contact on the intended terminals.
      const expectedPad = (id: string) => /\[pad:([^\]]+)\]/.exec(useBench.getState().plan?.points.find((p) => p.id === id)?.target_query ?? "")?.[1];
      if (demoMode && refOn && expectedPad(m.signal_point) && expectedPad(refOn.point_id)) {
        const onPads = st.arms[sigArm].contact.pad === expectedPad(m.signal_point) && st.arms[refArm].contact.pad === expectedPad(refOn.point_id);
        fl = { floating: !onPads, why: onPads ? "" : "a probe missed its screw terminal" };
      } else {
        fl = await floatingCheck();
      }
    }
    if (!demoMode && fl.floating && sigSw && refSw && m.signal_kind === "switching") {
      log("info", `${m.id}: reading looks open, waiting for the signal to switch on before judging the contact`);
      const iv = expectedInterval(m);
      if (await waitForLevel(iv != null ? iv * 2.5 + 0.5 : recordWindow(m) / 2)) fl = { floating: false, why: "" };
    }
    if (!fl.floating) {
      patch(m.id, { contact: { ok: true, attempts: attempt, reason: attempt ? `ok after ${attempt} reseat(s)` : "ok" } });
      log("ok", `${m.id}: contact verified${attempt ? ` after ${attempt} reseat(s)` : ""}`);
      return;
    }
    why = fl.why;
    if (attempt === scrub.length) break;
    const arm = !refSw ? refArm : !sigSw ? sigArm : attempt < 2 ? sigArm : refArm;
    log("warn", `${m.id}: ${why} → reseat ${arm === sigArm ? "red" : "black"} probe`);
    const [dx, dy] = scrub[attempt];
    await skill("reseat", { arm, dx_mm: dx, dy_mm: dy });
  }
  patch(m.id, { contact: { ok: false, attempts: scrub.length, reason: why } });
  throw new Error(`no reliable contact: ${why}`);
}

async function readInstruments(m: Measurement) {
  const want = setupFor(m, { hasScope: hasScope() });
  if (m.signal_kind === "switching") {
    // relay / blinker: watch the multimeter over time instead of taking one reading
    const tl = await recordTimeline(m);
    patch(m.id, { timeline: tl });
    log(tl.toggle_interval_s != null ? "ok" : "warn", `Timeline ${m.id}: ${describeTimeline(tl)} · ${tl.transitions.length} level changes in ${tl.window_s.toFixed(0)} s · ${tl.source === "camera" ? "camera" : apiName()}`);
    await readDmm(m, want.dmm_mode); // one frame of the display as evidence
    if (hasScope()) await readScope(m);
    return;
  }
  if (hasScope()) {
    // the auto setup used the plan's expectations; if the signal doesn't fit or doesn't trigger, press Autoset
    const sc = await simGet<{ ok: boolean; clipped?: boolean; triggered?: boolean }>("/api/instruments/scope").catch(() => null);
    if (sc?.ok && (sc.clipped || (want.scope === "waveform" && !sc.triggered))) {
      log("info", `${m.id}: scope ${sc.clipped ? "clipped" : "not triggered"} → Autoset`);
      const r = await simPost<{ needs_operator: boolean; operator_text?: string }>("/api/instruments/scope/autoset");
      if (r.needs_operator) await askOperator("Scope", r.operator_text ?? "Press AUTOSET on the scope");
      patch(m.id, { autoset: true });
      await sleep(500);
    }
  }
  await readDmm(m, want.dmm_mode);
  if (hasScope()) await readScope(m);
}

/** Older sim servers have no record endpoint: poll the reading instead. */
async function pollDmm(seconds: number, hz: number): Promise<[number, number][]> {
  const out: [number, number][] = [];
  const t0 = performance.now();
  while (performance.now() - t0 < seconds * 1000 && !stopFlag) {
    const d = await simGet<{ ok: boolean; value?: number }>("/api/instruments/dmm").catch(() => null);
    if (d?.ok && typeof d.value === "number") out.push([(performance.now() - t0) / 1000, d.value]);
    await sleep(1000 / hz);
  }
  return out;
}

/** Record the multimeter for a switching measurement: instrument interface first, camera as the fallback. */
export async function recordTimeline(m: Measurement): Promise<Timeline> {
  const seconds = recordWindow(m);
  log("info", `${m.id}: recording the multimeter for ${seconds.toFixed(0)} s`);
  let samples: [number, number][] | null = null;
  let why = "instrument interface switched off in the settings";
  if (useApi()) {
    try {
      const r = await simPost<{ ok: boolean; samples?: [number, number][]; error?: string }>("/api/instruments/dmm/record", { seconds, hz: 10 });
      if (r.ok && r.samples?.length) samples = r.samples;
      else why = r.error ?? "the meter has no interface";
    } catch (e) {
      why = (e as Error).message;
      if (isSim() && /\b40[45]\b/.test(why)) {
        samples = await pollDmm(seconds, 8); // sim server without /dmm/record
        if (samples.length < seconds * 4) log("warn", `${m.id}: only ${samples.length} readings in ${seconds.toFixed(0)} s (polling fallback). Timing is coarse.`);
      }
    }
  }
  if (stopFlag || useBench.getState().state?.estop) throw new Error("Recording stopped");
  if (samples) return analyzeTimeline(samples, { source: "api", window_s: seconds });
  log("info", `${m.id}: no interface recording (${why}) → camera`);
  return recordTimelineFromCamera(m, seconds);
}

/** Capture timestamps before OCR, so request latency never becomes relay timing. */
export async function recordTimelineFromCamera(m: Measurement, seconds: number): Promise<Timeline> {
  if (noVision()) throw new Error("real run without cameras: no meter timeline");
  // The only camera is the top cam: the sim server crops the meter out of its real frames (not available in the twin).
  if (!topCamSeesDmm()) throw new Error("No camera sees the multimeter: the real top camera reads it (needs the meter in its view)");
  const frames: { t: number; image: ImageBitmap }[] = [];
  const work = document.createElement("canvas");
  work.width = 320;
  work.height = 270; // top-cam crop of the meter is roughly square
  const frame = work.getContext("2d")!;
  const period = 160;
  try {
    const t0 = performance.now();
    for (let i = 0; i * period < seconds * 1000 && !stopFlag; i++) {
      const elapsed = performance.now() - t0;
      if (elapsed < i * period) await sleep(i * period - elapsed);
      if (stopFlag) break;
      // Skip slots missed by a stalled tab instead of timestamping duplicate frames in a burst.
      if (performance.now() - t0 >= (i + 1) * period) continue;
      const t = (performance.now() - t0) / 1000;
      const img = new Image();
      img.src = await grabDmmFromTopCam();
      await img.decode();
      frame.drawImage(img, 0, 0, work.width, work.height);
      frames.push({ t, image: await createImageBitmap(work) });
    }
    if (stopFlag) throw new Error("Recording stopped");
    log("ai", `${m.id}: reading ${frames.length} timestamped LCD frames`);
    const sheets = [];
    for (let base = 0; base < frames.length; base += 12) {
      const group = frames.slice(base, base + 12);
      const canvas = document.createElement("canvas");
      canvas.width = 3 * work.width;
      const row = work.height + 24;
      canvas.height = Math.ceil(group.length / 3) * row;
      const ctx = canvas.getContext("2d")!;
      ctx.fillStyle = "#141414";
      ctx.fillRect(0, 0, canvas.width, canvas.height);
      ctx.font = "18px monospace";
      ctx.fillStyle = "#fff";
      group.forEach(({ image }, i) => {
        const x = (i % 3) * work.width;
        const y = Math.floor(i / 3) * row;
        ctx.fillText(String(i + 1), x + 8, y + 18);
        ctx.drawImage(image, x, y + 24);
      });
      sheets.push({ group, image: canvas.toDataURL("image/jpeg", 0.9) });
    }
    const model = sceneNow()?.instruments?.dmm?.model ?? "DC voltage meter";
    const readings = await Promise.all(sheets.map(async ({ image, group }) => {
      const { frames: values } = await aiPost<{ frames: { index: number; volts: number | null }[] }>(
        "/api/ai/meter-frames", { image, count: group.length, model },
      );
      const unique = new Map<number, number>();
      for (const { index, volts } of values) {
        if (group[index - 1] && volts != null && Number.isFinite(volts)) unique.set(index, volts);
      }
      return group.flatMap(({ t }, i): [number, number][] => unique.has(i + 1) ? [[t, unique.get(i + 1)!]] : []);
    }));
    if (stopFlag) throw new Error("Recording stopped");
    const samples = readings.flat();
    const maxGap = Math.min(0.65, (expectedInterval(m) ?? 1) * 0.65);
    const gaps = samples.map(([t], i) => t - (samples[i - 1]?.[0] ?? 0));
    if (samples.length < seconds * 4 || Math.max(...gaps, seconds - (samples.at(-1)?.[0] ?? 0)) > maxGap) {
      throw new Error("The LCD was unreadable for too much of the capture. Keep the meter display face-up in the top camera's view, remove glare and lock the DC voltage range.");
    }
    return analyzeTimeline(samples, { source: "camera", window_s: seconds, image: sheets[0]?.image });
  } finally {
    frames.forEach(({ image }) => image.close());
  }
}

async function readDmm(m: Measurement, mode: string) {
  await sleep(600); // let the DMM settle
  const out: NonNullable<MeasurementResult["dmm"]> = {};
  if (useApi()) {
    const api = await simGet<{ ok: boolean } & Partial<DmmState>>("/api/instruments/dmm").catch(() => null);
    if (api?.ok) out.api = api as Record<string, unknown>;
  }
  // Vision only when needed (saves tokens): the top-cam crop of the meter, and only when no instrument interface
  // gave a value (the hackathon EX330 has none).
  const viaTop = topCamSeesDmm() && !out.api;
  if (viaTop && aiVision()) {
    try {
      const image = await grabDmmFromTopCam();
      out.image = image;
      const model = sceneNow()?.instruments?.dmm?.model;
      out.vision = (await aiPost<{ reading: DmmReading }>("/api/ai/read", {
        instrument: "dmm", image, detail: "low",
        hint: `expected mode ${mode}${model ? `, meter: ${model}` : ""}. Top-down crop of the meter lying on the desk (display may be rotated or partly cut off)`,
      })).reading;
      if (out.vision && !out.vision.readable && /[µu]?A\b|Ω|ohm/i.test(out.vision.display_text)) log("warn", `DMM ${m.id}: meter is not on volts (shows "${out.vision.display_text}") - turn the dial to V`);
    } catch (e) {
      if (!(e instanceof AiOffline)) log("warn", `DMM vision (top cam): ${(e as Error).message}`);
    }
  }
  patch(m.id, { dmm: out });
  log("ok", `DMM ${m.id}: top cam ${out.vision?.readable ? out.vision.display_text : "–"} · ${out.api ? `${apiName()} ${(out.api as { text?: string }).text ?? "–"}` : "no interface reading"}`, out.image);
}

async function readScope(m: Measurement) {
  await sleep(500);
  const out: NonNullable<MeasurementResult["scope"]> = {};
  if (useApi()) {
    const api = await simGet<{ ok: boolean } & Partial<ScopeState>>("/api/instruments/scope").catch(() => null);
    if (api?.ok) out.api = api as Record<string, unknown>;
  }
  // no scope camera: the scope is read through its interface (SCPI / sim)
  patch(m.id, { scope: out });
  const vv = out.vision;
  const am = (out.api as { measure?: ScopeState["measure"] } | undefined)?.measure;
  const fmt = (v: number | null | undefined, u: string) => (v == null ? "?" : `${+v.toPrecision(4)}${u}`);
  log(
    "ok",
    `Scope ${m.id}: camera ${vv?.readable ? `${vv.waveform} f=${fmt(vv.freq_hz, "Hz")} duty=${fmt(vv.duty_pct, "%")} mean=${fmt(vv.vavg, "V")}` : "–"} · interface ${am ? `f=${fmt(am.freq, "Hz")} duty=${am.duty != null ? fmt(am.duty * 100, "%") : "?"} mean=${fmt(am.vavg, "V")} pk-pk=${fmt(am.vpp, "V")}` : "–"}`,
    out.image,
  );
}

/** Quick Test "point at X": one probe touches the point, holds, lifts. The other arm yields if it is in the way. */
async function pointAt(p: ProbePoint, role: "signal" | "reference", holdS: number) {
  const arm = armFor(role);
  const what = role === "signal" ? "red probe" : "black probe";
  // a probe still sitting from a measurement must come up first
  if (role === "signal") await liftSignal();
  else await liftReference();
  log("info", `${what} points at ${p.id} ${p.label}`);
  await probeArm(arm, p.id, undefined, true, what);
  try {
    const end = Date.now() + holdS * 1000;
    while (Date.now() < end && !stopFlag) await sleep(100);
  } finally {
    await skill("retract", { arm });
  }
}

async function liftSignal() {
  if (!sigDown) return;
  await skill("retract", { arm: armFor("signal") });
  sigDown = false;
}

async function liftReference() {
  if (!refOn) return;
  await skill("retract", { arm: armFor("reference") });
  refOn = null;
}

async function runStep(step: Step, plan: Plan) {
  const m = step.measurement_id ? plan.measurements.find((x) => x.id === step.measurement_id) : undefined;
  const p = step.point_id ? plan.points.find((x) => x.id === step.point_id) : undefined;
  const needM = () => {
    if (!m) throw new Error(`step ${step.skill} needs a valid measurement_id`);
    return m;
  };
  const needP = () => {
    if (!p) throw new Error(`step ${step.skill} needs a valid point_id`);
    return p;
  };
  switch (step.skill) {
    case "locate_pcb":
      if (!groundTruth() && !pinPipeline()) await locatePcb();
      return;
    case "locate_point":
      return locatePoint(needP());
    case "setup_instruments":
      return setupInstruments(needM());
    case "place_reference":
      return placeReference(needM());
    case "probe_signal":
      return probeSignal(needM());
    case "point_at": {
      const q = needP();
      const role = step.arm === "follower" ? "reference" : "signal";
      const hold = (plan.pointings ?? []).find((x) => x.point_id === q.id && (x.probe === "black") === (role === "reference"))?.hold_s ?? 2;
      return pointAt(q, role, hold);
    }
    case "verify_contact":
      return verifyContact(needM());
    case "read_instruments":
      return readInstruments(needM());
    case "lift_signal":
      return liftSignal();
    case "lift_reference":
      return liftReference();
    case "home":
      await skill("home", { arm: step.arm ?? "leader" });
      return;
  }
}

/** The fixed bench procedure for a set of measurements. */
export function compileSteps(plan: PlanAI): Step[] {
  const st = (skill: Step["skill"], o: Partial<Step> = {}): Step => ({ skill, arm: null, measurement_id: null, point_id: null, note: "", ...o });
  const pts = new Map(plan.points.map((p) => [p.id, p]));
  const used: string[] = [];
  const pointings = (plan.pointings ?? []).filter((x) => pts.has(x.point_id));
  for (const id of [...pointings.map((x) => x.point_id), ...plan.measurements.flatMap((m) => [m.signal_point, ...m.reference_points])])
    if (pts.has(id) && !used.includes(id)) used.push(id);
  const steps: Step[] = [st("locate_pcb", { note: "top cam: fixture markers + board" })];
  for (const id of used) steps.push(st("locate_point", { point_id: id, note: pts.get(id)!.label }));
  for (const x of pointings)
    steps.push(st("point_at", { point_id: x.point_id, arm: x.probe === "black" ? "follower" : "leader", note: `${x.probe} probe → ${pts.get(x.point_id)!.label} · ${x.hold_s} s` }));
  for (const m of plan.measurements) {
    const mid = m.id;
    const kind = m.signal_kind === "waveform" ? "waveform" : m.signal_kind === "switching" ? "switching (DMM over time)" : "DC level";
    steps.push(
      st("setup_instruments", { measurement_id: mid, note: `${kind} setup` }),
      st("place_reference", { measurement_id: mid, arm: "follower", note: `black probe → GND (${m.reference_points.join(" / ")})` }),
      st("probe_signal", { measurement_id: mid, arm: "leader", point_id: m.signal_point, note: `red probe → ${pts.get(m.signal_point)?.label ?? m.signal_point}` }),
      st("verify_contact", { measurement_id: mid, note: "switches + floating-input check" }),
      st("read_instruments", { measurement_id: mid, note: m.signal_kind === "switching" ? `${m.title} · record ${recordWindow(m).toFixed(0)} s` : m.title }),
      st("lift_signal", { measurement_id: mid, arm: "leader", note: "red probe up" }),
    );
  }
  steps.push(st("lift_reference", { arm: "follower", note: "black probe up" }), st("home", { arm: "leader", note: "park" }), st("home", { arm: "follower", note: "park" }));
  return steps;
}

/** What a skill does, in plain words (HUD, procedure list). */
export const SKILL_TEXT: Record<Step["skill"], string> = {
  locate_pcb: "Finding the board with the top camera",
  locate_point: "Finding the probe point",
  setup_instruments: "Setting up the instruments",
  place_reference: "Black probe onto ground",
  probe_signal: "Red probe onto the signal",
  point_at: "Pointing at it with one probe",
  verify_contact: "Checking the contact",
  read_instruments: "Reading the instruments",
  lift_signal: "Lifting the red probe",
  lift_reference: "Lifting the black probe",
  home: "Parking the arm",
};

// ------------------------------------------------------------------------------------------ checks
type ScopeApi = { measure?: Record<string, number | null> };
type Check = NonNullable<MeasurementResult["checks"]>[number];

const num = (v: number) => `${+v.toPrecision(4)}`;
/** "1 s (0.85 … 1.15)" */
export function expectedText(e: Expectation): string {
  const u = e.unit;
  if (e.min != null && e.max != null) return e.nominal != null ? `${num(e.nominal)} ${u} (${num(e.min)} … ${num(e.max)})` : `${num(e.min)} … ${num(e.max)} ${u}`;
  if (e.min != null) return `at least ${num(e.min)} ${u}`;
  if (e.max != null) return `at most ${num(e.max)} ${u}`;
  if (e.nominal != null) return `${num(e.nominal)} ${u} ${DEFAULT_TOL[e.quantity].text}`;
  return e.quantity === "toggle_interval" ? "switching" : "signal present";
}

export function evaluate(plan: Plan, results: Record<string, MeasurementResult>) {
  for (const m of plan.measurements) {
    const r = results[m.id];
    const checks: Check[] = [];
    const dmmMode = r?.setup?.dmm_mode ?? "DCV";
    const dv = r?.dmm?.vision?.readable ? r.dmm.vision.value : null;
    const da = (r?.dmm?.api as { value?: number } | undefined)?.value ?? null;
    const dmm = dv ?? da;
    const dSrc = dv != null ? "DMM (camera)" : `DMM (${isSim() ? "sim" : "SCPI"})`;
    const sv = r?.scope?.vision?.readable ? r.scope.vision : null;
    const sa = (r?.scope?.api as ScopeApi | undefined)?.measure;
    const scope = (vis: number | null | undefined, api: number | null | undefined) =>
      vis != null ? { v: vis, src: "scope (camera)" } : api != null ? { v: api, src: `scope (${isSim() ? "sim" : "SCPI"})` } : { v: null, src: "scope" };
    const tl = m.signal_kind === "switching" ? r?.timeline : undefined;
    const tSrc = `DMM over ${tl?.window_s.toFixed(0) ?? "?"} s (${tl?.source === "camera" ? "camera" : isSim() ? "sim" : "SCPI"})`;
    for (const e of m.expectations) {
      let got: { v: number | null; src: string } = { v: null, src: "" };
      let note: string | undefined;
      if (m.signal_kind === "switching") {
        const pick: Partial<Record<Expectation["quantity"], number | null | undefined>> = {
          toggle_interval: tl?.toggle_interval_s,
          frequency: tl?.frequency_hz,
          duty_cycle: tl?.duty_pct,
          vmax: tl?.high,
          voltage_dc: tl?.high,
          vmin: tl?.low,
          vpp: tl?.high != null && tl.low != null ? tl.high - tl.low : null,
        };
        got = { v: pick[e.quantity] ?? null, src: tSrc };
      } else
        switch (e.quantity) {
          case "voltage_dc":
            got = dmmMode === "DCV" && dmm != null ? { v: dmm, src: dSrc } : scope(sv?.vavg, sa?.vavg);
            break;
          case "voltage_ac_rms":
            got = dmmMode === "ACV" && dmm != null ? { v: dmm, src: dSrc } : { v: null, src: "DMM" };
            break;
          case "frequency":
            got = scope(sv?.freq_hz, sa?.freq);
            if (got.v == null && dmmMode === "FREQ" && dmm != null) got = { v: dmm, src: dSrc };
            break;
          case "duty_cycle":
            got = scope(sv?.duty_pct, sa?.duty != null ? sa.duty * 100 : null);
            break;
          case "vpp":
            got = scope(sv?.vpp, sa?.vpp);
            break;
          case "vmax":
            got = scope(sv?.vmax, sa?.vmax);
            break;
          case "vmin":
            got = scope(sv?.vmin, sa?.vmin);
            break;
        }
      const v = got.v;
      let pass: boolean | null = null;
      if (v != null) {
        if (e.min != null || e.max != null) pass = (e.min == null || v >= e.min) && (e.max == null || v <= e.max);
        else if (e.nominal != null) {
          const t = DEFAULT_TOL[e.quantity];
          pass = Math.abs(v - e.nominal) <= Math.max(Math.abs(e.nominal) * t.rel, t.abs) + 1e-9;
        } else pass = e.quantity === "frequency" || e.quantity === "toggle_interval" ? v > 0 : e.quantity === "duty_cycle" ? v > 0 && v < 100 : Math.abs(v) > 0.05;
        if (pass === false && e.quantity === "toggle_interval" && e.nominal) {
          const k = v / e.nominal;
          note = k > 1 ? `${k.toFixed(1)}× slower than the spec` : `${(1 / k).toFixed(1)}× faster than the spec`;
        }
      } else if (tl && ["toggle_interval", "frequency", "duty_cycle"].includes(e.quantity)) {
        // the meter was watched long enough and the signal did not switch (often enough): that is a result, not "not measured"
        note = describeTimeline(tl);
        if (tl.window_s >= 2.5 * (expectedInterval(m) ?? 1)) pass = false;
      }
      if (!r?.contact?.ok) pass = null; // no verified contact -> nothing to judge
      checks.push({ quantity: e.quantity, value: r?.contact?.ok ? v : null, unit: e.unit, pass, expected: expectedText(e), source: got.src, ...(note ? { note } : {}) });
    }
    patch(m.id, { checks });
  }
}

function offlineReport(plan: Plan, results: Record<string, MeasurementResult>): Report {
  const items = plan.measurements.map((m) => {
    const r = results[m.id];
    const cs = r?.checks ?? [];
    const label = (c: Check) => c.quantity.replace(/_/g, " ");
    const measured = cs.map((c) => (c.value == null ? (c.note ?? "–") : `${label(c)} ${+c.value.toPrecision(4)} ${c.unit}`)).join(", ") || "–";
    const status: Report["items"][number]["status"] = !cs.length || cs.some((c) => c.pass === null) ? "not_measured" : cs.every((c) => c.pass) ? "pass" : "fail";
    const bad = cs.filter((c) => c.pass === false);
    return {
      measurement_id: m.id,
      title: m.title,
      status,
      measured,
      expected: cs.map((c) => `${label(c)} ${c.expected}`).join(", "),
      explanation:
        status === "pass"
          ? "Within the expected range."
          : status === "fail"
            ? `${bad.map((c) => `${label(c)} is ${c.value == null ? "missing" : `${+c.value.toPrecision(4)} ${c.unit}`}, expected ${c.expected}${c.note ? ` (${c.note})` : ""}`).join("; ")}.${
                m.signal_kind === "switching" ? " The program on the board does not do what the spec says." : " Check this part of the circuit."
              }`
            : `Could not be measured reliably${r?.error ? `: ${r.error}` : ""}.`,
    };
  });
  const fails = items.filter((i) => i.status === "fail").length;
  const nm = items.filter((i) => i.status === "not_measured").length;
  return {
    verdict: fails ? "fail" : nm ? "partial" : "pass",
    headline: fails ? `${fails} of ${items.length} checks failed.` : nm ? `${items.length - nm} of ${items.length} checks passed, ${nm} not measured.` : "All checks passed.",
    summary: "Offline report (no OpenAI key configured) built from the automatic checks.",
    items,
    next_steps: fails ? ["Compare the failing value with the spec and fix the cause (program or circuit)", "Run the test again after the fix"] : [],
  };
}

// ------------------------------------------------------------------------------------------ public API
/** What the planner may know about the bench (no positions, no netlist). */
export function benchCaps() {
  const sc = sceneNow();
  return {
    id: sc?.bench?.id ?? "lab",
    name: sc?.bench?.name ?? "Lab bench",
    has_scope: hasScope(),
    instruments: Object.entries(sc?.instruments ?? {}).map(([name, m]) => ({ name, kind: m.kind, model: m.model, has_api: m.has_api !== false })),
    reference_must_be_ground: sc?.wiring ? sc.wiring.reference_must_be_ground : false,
    pad_kinds: [...new Set((sc?.board.pads ?? []).map((p) => padKind(p.kind)))],
    board_name: sc?.board.name ?? "",
  };
}
const dutForPlanner = (d: DutInfo) => ({ name: d.name, target: d.target, language: d.language, code: d.code, spec: d.spec, doc: d.doc, setup: d.setup });

function lintContext() {
  const pads = sceneNow()?.board.pads ?? [];
  return { hasScope: hasScope(), padPos: Object.fromEntries(pads.map((p) => [p.id, { x: p.pos[0], y: p.pos[1], kind: p.kind }])) };
}

/**
 * Plan the test. fromSpec: no prompt needed, the tests come from the program on the board and its spec.
 * demo: presentation / fast loop (sim ground truth, no AI vision).
 */
interface QuickCheck {
  padId: string;
  expectation: Expectation;
}

export async function generatePlan(opts: { fromSpec?: boolean; demo?: boolean; verification?: { interval?: number; relay?: number; duty?: number; pattern?: boolean; groundPad?: string }; given?: PlanAI | null; quick?: QuickCheck } = {}): Promise<Plan | undefined> {
  const st = useBench.getState();
  if (st.planning || st.running || st.benchSwitching) return;
  demoMode = Boolean(opts.demo);
  useBench.setState({ planning: true, plan: null, planSource: null, lint: [], report: null, results: {}, targets: {}, stepStatus: [], currentStep: -1 });
  try {
    const dut = st.dut ?? (opts.quick ? null : await getDut());
    const fromSpec = Boolean(opts.fromSpec && dut);
    if (opts.fromSpec && !dut) throw new Error("The current board has no program specification.");
    const prompt = fromSpec ? "" : st.prompt;
    let ai: PlanAI;
    let source: NonNullable<typeof st.planSource> = "ai";
    if (opts.given) {
      ai = opts.given; // Vibe: the coding agent wrote the robot test together with the program
      log("ai", `Robot test written by the AI agent: ${ai.measurements.length} measurement(s), ${ai.pointings?.length ?? 0} pointing(s)`);
    } else if (opts.quick) {
      ai = fallbackPlan("", { quick: opts.quick, visual: !groundTruth() });
      source = "quick";
    } else if (fromSpec && dut?.spec.checks.length) {
      // The board maps named nets to labeled terminals. The firmware cannot change the acceptance criteria.
      ai = fallbackPlan("", { fromSpec: true, interval: opts.verification?.interval, relay: opts.verification?.relay, duty: opts.verification?.duty, pattern: opts.verification?.pattern, groundPad: opts.verification?.groundPad, visual: !groundTruth() });
      source = opts.verification ? "verification" : "spec";
    } else if (groundTruth()) {
      log("info", isSim() ? "Sim ground-truth mode: plan from the board netlist" : "Real run without cameras: plan + pin positions from the twin's board model");
      ai = fallbackPlan(prompt, { fromSpec });
      source = "netlist";
      // The keyword planner did not understand the request: ask the AI, then pin its points to the board model's pads.
      if (!ai.measurements.length && !ai.pointings?.length && prompt.trim() && st.aiConfigured) {
        log("ai", "Planning the request with the AI (board model terminals)…");
        const pads = st.scene!.board.pads.map((x) => `${x.label} (${x.ref}, net ${x.net})`).join("; ");
        const aiPlan = (
          await aiPost<{ plan: PlanAI }>("/api/ai/plan", {
            prompt: `${prompt}\n\nTerminals on this board (use these exact labels in point labels and target queries): ${pads}`,
            photo: st.photo,
            top_view: null,
            from_spec: false,
            dut: dut ? dutForPlanner(dut) : null,
            bench: benchCaps(),
          })
        ).plan;
        ai = snapToPads(aiPlan);
        source = "ai";
      }
    } else
      try {
        let pcb = st.pcb;
        try {
          pcb = await locatePcb();
        } catch (e) {
          log("warn", `Board not found by the overview camera (${(e as Error).message}). Planning from the photo only.`);
        }
        log("ai", fromSpec ? "Deriving the tests from the program on the board and its spec…" : "Planning the test from the board image and your request…");
        ai = (
          await aiPost<{ plan: PlanAI }>("/api/ai/plan", {
            prompt,
            photo: st.photo,
            top_view: pcb?.crop ?? null,
            from_spec: fromSpec,
            dut: dut ? dutForPlanner(dut) : null,
            bench: benchCaps(),
          })
        ).plan;
        ai = snapToPads(ai); // known board: tie each AI point to its terminal (vision is checked against it)
      } catch (e) {
        if (!(e instanceof AiOffline)) throw e;
        if (!isSim()) throw new Error("OPENAI_API_KEY missing - required in real mode");
        log("warn", "No OpenAI key: offline plan from the sim netlist");
        ai = fallbackPlan(prompt, { fromSpec });
        source = "netlist";
      }
    const { plan: linted, notes } = lintPlan(ai, lintContext());
    const plan: Plan = { ...linted, steps: compileSteps(linted) };
    useBench.setState({ plan, planSource: source, lint: notes, stepStatus: plan.steps.map(() => "pending") });
    const nf = notes.filter((n) => n.level === "fixed").length,
      nw = notes.filter((n) => n.level === "warn").length;
    log(nw ? "warn" : "ok", `Plan: ${plan.measurements.length} measurements${plan.pointings?.length ? ` + ${plan.pointings.length} pointing${plan.pointings.length > 1 ? "s" : ""}` : ""} on ${plan.points.length} points, ${plan.steps.length} steps · plan check: ${nf} fixed, ${nw} warning${nw === 1 ? "" : "s"}`);
    return plan;
  } catch (e) {
    log("error", `Planning failed: ${(e as Error).message}`);
  } finally {
    useBench.setState({ planning: false });
  }
}

/** Edit the plan by hand (expectation values, remove a measurement): steps are compiled again, old results are dropped. */
export function editPlan(change: (p: PlanAI) => PlanAI) {
  const st = useBench.getState();
  if (!st.plan || st.running) return;
  const { steps: _steps, ...cur } = st.plan;
  void _steps;
  const next = change(cur);
  const used = new Set([...next.measurements.flatMap((m) => [m.signal_point, ...m.reference_points]), ...(next.pointings ?? []).map((x) => x.point_id)]);
  const ai: PlanAI = { ...next, points: next.points.filter((p) => used.has(p.id)) };
  const plan: Plan = { ...ai, steps: compileSteps(ai) };
  const ids = new Set(plan.measurements.map((m) => m.id));
  useBench.setState({
    plan,
    lint: st.lint.filter((n) => !n.measurement_id || ids.has(n.measurement_id)),
    stepStatus: plan.steps.map(() => "pending"),
    currentStep: -1,
    results: {},
    report: null,
  });
}

const ALWAYS = new Set<Step["skill"]>(["lift_signal", "lift_reference", "home"]);

/** Run the plan. demo: presentation / fast loop (sim ground truth + instrument interface, no AI vision). report: false skips the report. */
export async function runPlan(opts: { demo?: boolean; report?: boolean; reuseMeterSetup?: boolean; onStep?: (step: Step) => void; onReading?: (repeat: () => Promise<void>) => Promise<void> } = {}) {
  const { plan, running, benchSwitching } = useBench.getState();
  if (!plan || running || benchSwitching) return;
  const bench = useBench.getState();
  if (bench.state?.mode === "real") {
    // Station bridge: arms with a bus are driven, the rest move in the twin only (lets one real arm run a full plan).
    const driven = bench.state.hardware?.arms ?? [];
    if (!bench.state.hardware?.connected || driven.length === 0) {
      log("error", "No physical ElRobot connected (Settings -> Real robot).");
      return;
    }
    const twinOnly = (bench.scene?.arms ?? []).filter((arm) => !driven.includes(arm.name)).map((arm) => arm.name);
    if (twinOnly.length) log("warn", `Real run with ${twinOnly.join(", ")} in the twin only: its probe readings are not physical.`);
    const limp = driven.filter((arm) => bench.state?.hardware?.arm_state?.[arm]?.torque === false);
    if (limp.length) {
      log("error", `Torque is off on ${limp.join(", ")}: hold torque first (Settings -> Real robot).`);
      return;
    }
  }
  demoMode = Boolean(opts.demo);
  stopFlag = false;
  reuseMeterSetup = Boolean(opts.reuseMeterSetup);
  refOn = null;
  sigDown = false;
  sigFirst = null;
  useBench.setState({ running: true, runStartedAt: Date.now(), report: null, results: {}, stepStatus: plan.steps.map(() => "pending"), currentStep: -1 });
  const failed = new Set<string>();
  for (let i = 0; i < plan.steps.length; i++) {
    if (stopFlag) break;
    const step = plan.steps[i];
    const setStatus = (s: StepStatus) => useBench.setState((x) => ({ stepStatus: x.stepStatus.map((v, k) => (k === i ? s : v)) }));
    if (step.measurement_id && failed.has(step.measurement_id) && !ALWAYS.has(step.skill)) {
      setStatus("skipped");
      continue;
    }
    opts.onStep?.(step);
    useBench.setState({ currentStep: i });
    setStatus("running");
    try {
      await runStep(step, plan);
      if (step.skill === "read_instruments" && opts.onReading && !stopFlag) {
        const measurement = plan.measurements.find((m) => m.id === step.measurement_id)!;
        await opts.onReading(async () => {
          if (stopFlag) throw new Error("Stopped");
          await verifyContact(measurement);
          await readInstruments(measurement);
        });
      }
      setStatus("done");
    } catch (e) {
      const msg = (e as Error).message;
      setStatus("error");
      log("error", `Step ${i + 1}, ${SKILL_TEXT[step.skill].toLowerCase()}${step.measurement_id ? ` (${step.measurement_id})` : step.point_id ? ` (${step.point_id})` : ""}: ${msg}`);
      if (step.measurement_id) {
        failed.add(step.measurement_id);
        patch(step.measurement_id, { error: `${step.skill}: ${msg}` });
      }
      if (useBench.getState().state?.estop) break;
    }
  }
  useBench.setState({ running: false, currentStep: -1, operator: null });
  if (stopFlag) {
    log("warn", "Run stopped");
    return;
  }
  if (opts.report === false) {
    evaluate(plan, useBench.getState().results);
    return;
  }
  if (!plan.measurements.length) {
    log("ok", "Done (pointing only, nothing measured)");
    return;
  }
  await makeReport();
}

export async function makeReport() {
  const { plan, planSource, prompt, dut } = useBench.getState();
  if (!plan) return;
  evaluate(plan, useBench.getState().results);
  const res = useBench.getState().results;
  useBench.setState({ reporting: true });
  try {
    const slim = Object.fromEntries(
      Object.entries(res).map(([k, r]) => [
        k,
        {
          setup: r.setup && { dmm_mode: r.setup.dmm_mode, scope: hasScope() ? r.setup.scope : "none", autoset_needed: Boolean(r.autoset) },
          red_probe: r.signal && { point: r.signal.point_id, touched: r.signal.touched, force_n: r.signal.force_n },
          black_probe: r.reference && { point: r.reference.point_id, touched: r.reference.touched },
          contact: r.contact,
          dmm: { vision: r.dmm?.vision, api: r.dmm?.api },
          scope: hasScope() ? { vision: r.scope?.vision, api: r.scope?.api && { ...r.scope.api, signal: undefined } } : undefined,
          timeline: r.timeline && timelineSummary(r.timeline),
          checks: r.checks,
          error: r.error,
        },
      ]),
    );
    let report: Report;
    try {
      if (demoMode) throw new AiOffline("demo run");
      report = (
        await aiPost<{ report: Report }>("/api/ai/report", {
          prompt: planSource === "quick" ? "Evaluate the manually defined measurement and its limits." : prompt || (dut ? `Verify the program against its spec: ${dut.spec.text}` : ""),
          plan: { ...plan, steps: undefined },
          results: slim,
          board_summary: plan.board_summary,
          spec: planSource === "quick" ? null : dut?.spec.text ?? null,
        })
      ).report;
    } catch (e) {
      if (!(e instanceof AiOffline)) log("warn", `AI report failed: ${(e as Error).message}`);
      report = offlineReport(plan, res);
    }
    useBench.setState({ report, reportOpen: !demoMode });
    log(report.verdict === "pass" ? "ok" : "warn", `Report: ${report.headline}`);
  } finally {
    useBench.setState({ reporting: false });
  }
}

export async function stopRun() {
  stopFlag = true;
  useBench.getState().operator?.resolve(false);
  await simPost("/api/halt").catch(() => undefined);
}

/** Ground-truth runs: give each AI point the [pad:id] of the board pad its label names (longest label wins, net as fallback). */
function snapToPads(plan: PlanAI): PlanAI {
  const pads = useBench.getState().scene!.board.pads;
  const norm = (t: string) => t.toLowerCase().replace(/[^a-z0-9]+/g, " ").trim();
  const points = plan.points.map((pt) => {
    if (/\[pad:/.test(pt.target_query)) return pt;
    const text = ` ${norm(`${pt.label} ${pt.target_query}`)} `;
    const hits = pads.filter((x) => text.includes(` ${norm(x.label)} `) || text.includes(` ${norm(x.net)} `)).sort((a, c) => c.label.length - a.label.length);
    const pad = hits.find((x) => isGroundNet(x.net) === pt.is_ground) ?? hits[0];
    return pad ? { ...pt, target_query: `${pt.target_query} [pad:${pad.id}]` } : pt;
  });
  return { ...plan, points };
}

/** How vision should find a board pad (also the label of AI-written points). */
function padQuery(boardId: string, pad: BoardPad, ground: boolean): string {
  const ordinal = Number(pad.id.split(".").at(-1));
  const relayCom = /^RELAY(\d)_COM$/.exec(pad.net)?.[1];
  if (boardId === "automation_hat" && relayCom)
    return `Center screw (COM) of the terminal block for relay ${relayCom}. Read the RELAY ${relayCom} and COM markings. Target the center of the screw head.`;
  if (boardId === "automation_hat" && ground)
    return pad.ref === "T1"
      ? `GND screw in the paired power GND terminals, ${ordinal === 10 ? "closer to" : "farther from"} the relay terminals. Target the screw head.`
      : `GND screw next to the ${ordinal === 4 ? "digital output" : "digital input"} group. Target the screw head.`;
  return `${pad.label} on ${pad.ref}`;
}

/** Robot test written by the Vibe coding agent (points by board pad id) -> executor plan. null if it is unusable. */
export type VibeTest = {
  points: { id: string; pad_id: string; is_ground: boolean }[];
  measurements: Measurement[];
  pointings: Pointing[];
  notes: string[];
};
export function planFromVibe(test: VibeTest | null | undefined, summary: string): PlanAI | null {
  const b = useBench.getState().scene?.board;
  if (!test || !b) return null;
  const points: ProbePoint[] = [];
  for (const p of test.points) {
    const pad = b.pads.find((x) => x.id === p.pad_id);
    if (!pad) {
      log("warn", `AI test: unknown terminal ${p.pad_id} (${p.id}) dropped`);
      continue;
    }
    const ground = isGroundNet(pad.net);
    points.push({ id: p.id, label: `${pad.label} (${pad.ref})`, target_query: `${padQuery(b.id, pad, ground)} [pad:${pad.id}]`, target_kind: padKind(pad.kind), is_ground: ground });
  }
  const ids = new Set(points.map((p) => p.id));
  const measurements = test.measurements
    .map((m) => ({ ...m, reference_points: m.reference_points.filter((r) => ids.has(r)) }))
    .filter((m) => ids.has(m.signal_point) && m.reference_points.length);
  const pointings = test.pointings.filter((x) => ids.has(x.point_id));
  if (!measurements.length && !pointings.length) return null;
  return { board_summary: `${b.name} · ${summary}`, assumptions: test.notes, points, measurements, pointings, safety_notes: [] };
}

// ------------------------------------------------------------------------------------------ offline plan
export const isGroundNet = (n: string | null) => ["GND", "AGND", "DGND", "PGND", "0V", "VSS"].includes((n ?? "").toUpperCase()) || (n ?? "").toUpperCase().startsWith("GND");
const RELAY_WORDS = ["one", "two", "three"];

/** Keyword plan using the sim's ground-truth netlist (demo without an OpenAI key, ground-truth mode). */
export function fallbackPlan(prompt: string, opts: { fromSpec?: boolean; visual?: boolean; interval?: number; relay?: number; duty?: number; pattern?: boolean; groundPad?: string; quick?: QuickCheck } = {}): PlanAI {
  const b = useBench.getState().scene?.board;
  if (!b) throw new Error("No board is loaded.");
  const dut = useBench.getState().dut;
  // German / spelled-out words the operator uses ("relais 2", "relay two", "ausgang 1")
  const p = prompt
    .toLowerCase()
    .replace(/\brelais\b/g, "relay")
    .replace(/\bausgang\b/g, "output")
    .replace(/\beingang\b/g, "input")
    .replace(/\b(relay|output|input|adc)\s*#?\s*(one|two|three)\b/g, (_m, w: string, n: string) => `${w} ${RELAY_WORDS.indexOf(n) + 1}`);
  type Pad = (typeof b.pads)[number];
  const points: ProbePoint[] = [];
  const ms: Measurement[] = [];
  const pointIds = new Map<string, string>();
  const pointFor = (pad: Pad, ground: boolean) => {
    const have = pointIds.get(pad.id);
    if (have) return have;
    const id = `${ground ? "g" : "s"}${points.filter((x) => x.is_ground === ground).length + 1}`;
    const query = padQuery(b.id, pad, ground);
    points.push({ id, label: `${pad.label} (${pad.ref})`, target_query: `${query} [pad:${pad.id}]`, target_kind: padKind(pad.kind), is_ground: ground });
    pointIds.set(pad.id, id);
    return id;
  };
  const grounds = b.pads.filter((x) => isGroundNet(x.net));
  // black probe candidates: nearest GND points at least 2 pitches away (two wrists can't share a 2.54 mm / 3.5 mm gap)
  const refsFor = (pad: Pad) =>
    grounds
      .map((g) => ({ g, d: Math.hypot(g.pos[0] - pad.pos[0], g.pos[1] - pad.pos[1]) }))
      .filter((o) => o.d > (pad.kind === "screw_terminal" ? 6.9 : 5))
      .sort((a, c) => {
        // follow-up prompt: the AI picked the black probe's GND terminal
        if (opts.groundPad) {
          const chosen = Number(c.g.id === opts.groundPad) - Number(a.g.id === opts.groundPad);
          if (chosen) return chosen;
        }
        // The separated side-terminal ground gives the two Automation HAT wrists clearance.
        if (/^RELAY\d_COM$/.test(pad.net)) {
          const preference = Number(c.g.id === "T2.4") - Number(a.g.id === "T2.4");
          if (preference) return preference;
        }
        return a.d - c.d;
      })
      .slice(0, 3)
      .map((o) => pointFor(o.g, true));
  const doneNets = new Set<string>();
  const push = (pad: Pad, title: string, why: string, signal_kind: Measurement["signal_kind"], expectations: Expectation[]) => {
    if (doneNets.has(pad.net)) return;
    doneNets.add(pad.net);
    const s = pointFor(pad, false);
    ms.push({ id: `m${ms.length + 1}`, title, signal_point: s, reference_points: refsFor(pad), signal_kind, expectations, why });
  };
  const add = (pad: Pad, title: string, why: string) => {
    const sig = b.nets[pad.net] as { type: string; v?: number; freq?: number; high?: number } | undefined;
    const slow = sig?.type === "dut" || (sig?.type === "pwm" && (sig.freq ?? 0) < 5);
    push(
      pad,
      title,
      why,
      slow ? "switching" : sig && sig.type !== "dc" ? "waveform" : "dc_level",
      slow
        ? [
            { quantity: "toggle_interval", nominal: null, min: null, max: null, unit: "s" },
            { quantity: "vmax", nominal: sig?.high ?? null, min: null, max: null, unit: "V" },
          ]
        : sig?.type === "dc"
          ? (sig.v ?? 0) > 0.5
            ? [{ quantity: "voltage_dc", nominal: Math.round(sig.v! * 10) / 10, min: +(sig.v! * 0.95).toFixed(3), max: +(sig.v! * 1.05).toFixed(3), unit: "V" }]
            : [{ quantity: "voltage_dc", nominal: null, min: null, max: 0.4, unit: "V" }]
          : sig?.type === "pwm"
            ? [
                { quantity: "frequency", nominal: null, min: null, max: null, unit: "Hz" },
                { quantity: "duty_cycle", nominal: null, min: null, max: null, unit: "%" },
                { quantity: "vmax", nominal: sig.high ?? null, min: null, max: null, unit: "V" },
              ]
            : [{ quantity: "vpp", nominal: null, min: null, max: null, unit: "V" }],
    );
  };

  if (opts.quick) {
    const { padId, expectation } = opts.quick;
    const pad = b.pads.find((item) => item.id === padId);
    if (!pad || isGroundNet(pad.net)) throw new Error("Select a signal terminal on the current board.");
    const { quantity } = expectation;
    const kind = quantity === "toggle_interval" ? "switching" : quantity === "frequency" ? "waveform" : "dc_level";
    push(pad, `${pad.label} (${pad.ref})`, "Measure the selected terminal against ground.", kind, [expectation]);
    if (!ms[0].reference_points.length) throw new Error("The selected terminal has no ground point with sufficient probe clearance.");
    return { board_summary: b.name, assumptions: [], points, measurements: ms, pointings: [], safety_notes: [] };
  }

  // 0) "point at the 5V pin / show me GND": one red probe touches the named pad(s), nothing else
  if (/\b(point|show|touch|tap|where|zeig|wo)\b/.test(p) && !/\b(measure|check|volt|test)\b/.test(p)) {
    const pointings: PlanAI["pointings"] = [];
    // left arm (links) = follower = black probe; right arm (rechts) = leader = red probe
    const black = /\b(black|left|links)\b/.test(p);
    const word = (t: string) => t.length > 1 && new RegExp(`(^|[^a-z0-9])${t.toLowerCase().replace(/[.*+?^${}()|[\]\\]/g, "\\$&")}([^a-z0-9]|$)`).test(p);
    const seen = new Set<string>();
    // "relay 2" / "output 1": a terminal group by its name; relays default to COM unless NO/NC is named
    for (const hit of p.matchAll(/\b(relay|output|input|adc)\s*(\d)\b/g)) {
      const group = `${hit[1]} ${hit[2]}`;
      const inGroup = b.pads.filter((x) => x.label.toLowerCase() === group || x.label.toLowerCase().startsWith(`${group} `));
      const pad = inGroup.find((x) => / no$/i.test(x.label) && /\bno\b/.test(p)) ?? inGroup.find((x) => / nc$/i.test(x.label) && /\bnc\b/.test(p)) ?? inGroup.find((x) => /com$/i.test(x.label)) ?? inGroup[0];
      if (!pad || seen.has(pad.net) || pointings.length >= 3) continue;
      seen.add(pad.net);
      pointings.push({ id: `p${pointings.length + 1}`, point_id: pointFor(pad, isGroundNet(pad.net)), probe: black ? "black" : "red", hold_s: 2, why: `Points at ${pad.label} (${pad.ref}).` });
    }
    for (const pad of b.pads) {
      if (pointings.length >= 3 || seen.has(pad.net) || !(word(pad.label) || word(pad.net) || word(pad.id))) continue;
      seen.add(pad.net);
      const id = pointFor(pad, isGroundNet(pad.net));
      pointings.push({ id: `p${pointings.length + 1}`, point_id: id, probe: black ? "black" : "red", hold_s: 2, why: `Points at ${pad.label} (${pad.ref}).` });
    }
    if (pointings.length)
      return { board_summary: `${b.name} · sim netlist`, assumptions: [], points, measurements: [], pointings, safety_notes: [] };
  }

  // 1) program on the board + spec: one measurement per net named in the spec checks
  const relayN = /relay\s*#?\s*([123]|one|two|three)/.exec(p)?.[1];
  const relayIdx = relayN ? (/\d/.test(relayN) ? +relayN : RELAY_WORDS.indexOf(relayN) + 1) : null;
  const wantsSpec = opts.fromSpec || !p.trim() || /relay|switch|toggl|blink|firmware|program|spec|code/.test(p);
  // Vibe on relay 2/3: same acceptance limits as the board's relay 1 spec, moved to that relay's terminals
  // Vibe with any pattern (morse ...): only the levels come from the spec; the timing is checked against the twin's pattern
  const specChecks = (dut?.spec.checks ?? []).filter((c) => !opts.pattern || (c.quantity !== "toggle_interval" && c.quantity !== "duty_cycle")).map((c) => {
    const moved = opts.relay && opts.relay !== 1
      ? { ...c, net: c.net.replace("RELAY1", `RELAY${opts.relay}`), label: c.label.replace("Relay 1", `Relay ${opts.relay}`) }
      : c;
    // vibe with its own on/off ratio: duty from the twin, ±10 %
    return opts.duty != null && c.quantity === "duty_cycle" ? { ...moved, nominal: opts.duty, min: Math.max(0, opts.duty - 10), max: Math.min(100, opts.duty + 10) } : moved;
  });
  if (specChecks.length && wantsSpec) {
    const nets = [...new Set(specChecks.map((c) => c.net))].filter((n) => !relayIdx || !/RELAY\d/.test(n) || n.includes(`RELAY${relayIdx}`));
    for (const net of nets) {
      const pad = b.pads.find((x) => x.net === net);
      const cs = specChecks.filter((c) => c.net === net);
      if (!pad) {
        if (opts.fromSpec) throw new Error(`No probe point for spec net ${net}`);
        continue;
      }
      if (opts.fromSpec && !refsFor(pad).length) throw new Error(`No GND point for spec net ${net}`);
      const switching = Boolean(opts.pattern) || cs.some((c) => c.quantity === "toggle_interval");
      const interval = opts.interval;
      push(
        pad,
        cs.find((c) => c.quantity === "toggle_interval")?.label.replace(/\s*toggle interval/i, " switching") ?? (opts.pattern ? `Relay ${opts.relay ?? 1} pattern` : cs[0].label),
        `Verify ${net} against the specification.`,
        switching ? "switching" : "dc_level",
        cs.map((c) => interval != null && c.quantity === "toggle_interval"
          ? { quantity: c.quantity, nominal: interval, min: null, max: null, unit: c.unit }
          : { quantity: c.quantity, nominal: c.nominal, min: c.min, max: c.max, unit: c.unit }),
      );
    }
  }
  // 2) "relay 2" without a spec for it: watch the relay output switch
  if (relayIdx && ![...doneNets].some((n) => n.startsWith(`RELAY${relayIdx}`))) {
    const pad = b.pads.find((x) => x.net === `RELAY${relayIdx}_COM`) ?? b.pads.find((x) => x.net.startsWith(`RELAY${relayIdx}`));
    if (pad) add(pad, `Relay ${relayIdx} output`, "relay check");
  }
  // 3) supply rails
  const rails = ["VCC", "5V", "5V0", "VBUS", "3V3", "VIN"].filter((n) => b.nets[n]?.type === "dc" && (b.nets[n] as { v: number }).v > 1);
  if (/vcc|vdd|supply|power|rail|5v|3v3|volt/.test(p) || (!opts.fromSpec && !p.trim() && !ms.length))
    for (const n of rails.slice(0, /vcc/.test(p) ? 1 : 3)) {
      const pad = b.pads.find((x) => x.net === n);
      if (pad) add(pad, `${n} rail`, "supply rail");
    }
  // 4) "pin 7"
  for (const hit of p.matchAll(/(?:pin|\bd|io|gpio)\s*~?(\d+)/g)) {
    const pin = hit[1];
    const pad = b.pads.find((x) => [`D${pin}`, `IO${pin}`, `~${pin}`, pin].includes(x.label) || x.net === `D${pin}` || x.net === `IO${pin}`);
    if (pad) add(pad, `Signal on pin ${pin}`, "signal check");
  }
  return {
    board_summary: opts.fromSpec ? `${b.name} · ${opts.pattern ? `Relay ${opts.relay ?? 1} pattern` : opts.interval == null ? dut?.spec.text ?? "" : `Relay ${opts.relay ?? 1} toggles every ${opts.interval} s`}` : `${b.name} · sim netlist`,
    assumptions: [
      ...(opts.fromSpec ? dut?.setup ?? [] : []),
      opts.visual ? "The cameras locate named terminals on the physical board." : "The simulator supplies the coordinates of the named probe points.",
    ],
    points,
    measurements: ms,
    pointings: [],
    safety_notes: [],
  };
}
