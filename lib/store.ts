"use client";
import { create } from "zustand";
import { persist } from "zustand/middleware";
import type { DutInfo } from "./dut";
import type { LintNote } from "./lint";
import type { MeasurementResult, Plan, Report, Target } from "./plan";
import type { BenchInfo, CameraRole, SceneMeta, SimState } from "./types";

export type Page = "loop" | "home" | "manual"; // Vibe, Quick Test, Manual

export type StepStatus = "pending" | "running" | "done" | "error" | "skipped";
export interface LogLine {
  t: number;
  level: "info" | "ok" | "warn" | "error" | "ai";
  msg: string;
  img?: string;
}

export interface PcbLocation {
  image_id: string;
  rectified: string; // data url (whole fixture, 8 px/mm)
  extent_mm: { x_min: number; x_max: number; y_min: number; y_max: number };
  board: { cx_mm: number; cy_mm: number; w_mm: number; h_mm: number; yaw_deg: number } | null;
  markers_used: number[];
  reprojection_px: number;
  crop?: string; // board crop with grid (sent to the planner)
}

interface BenchStore {
  connected: boolean;
  scene: SceneMeta | null;
  sceneVersion: number;
  state: SimState | null;
  manualTarget: { x_mm: number; y_mm: number } | null;
  page: Page;
  aiConfigured: boolean | null;
  benches: BenchInfo[]; // bench profiles the sim server offers (empty: older server, no switcher)
  benchSwitching: boolean;
  dut: DutInfo | null; // program on the board + its spec (null: board without a DUT / older server)
  // run
  prompt: string;
  photo: string | null;
  pcb: PcbLocation | null;
  plan: Plan | null;
  planSource: "ai" | "netlist" | "spec" | "quick" | "verification" | null;
  lint: LintNote[]; // deterministic plan check (lib/lint.ts)
  stepStatus: StepStatus[];
  currentStep: number;
  running: boolean;
  runStartedAt: number | null;
  planning: boolean;
  results: Record<string, MeasurementResult>;
  targets: Record<string, Target & { crops?: string[] }>; // located probe points (by point id)
  operator: { title: string; text: string; resolve: (ok: boolean) => void } | null; // "please do X" dialog
  report: Report | null;
  reportOpen: boolean;
  reporting: boolean;
  log: LogLine[];
  lastCapture: Partial<Record<CameraRole, string>>;
  set: (p: Partial<BenchStore>) => void;
  addLog: (level: LogLine["level"], msg: string, img?: string) => void;
  patchResult: (id: string, p: Partial<MeasurementResult>) => void;
}

export const useBench = create<BenchStore>((set) => ({
  connected: false,
  scene: null,
  sceneVersion: 0,
  state: null,
  manualTarget: null,
  page: "loop",
  aiConfigured: null,
  benches: [],
  benchSwitching: false,
  dut: null,
  prompt: "",
  photo: null,
  pcb: null,
  plan: null,
  planSource: null,
  lint: [],
  stepStatus: [],
  currentStep: -1,
  running: false,
  runStartedAt: null,
  planning: false,
  results: {},
  targets: {},
  operator: null,
  report: null,
  reportOpen: false,
  reporting: false,
  log: [],
  lastCapture: {},
  set: (p) => set(p),
  addLog: (level, msg, img) => set((s) => ({ log: [...s.log.slice(-300), { t: Date.now(), level, msg, img }] })),
  patchResult: (id, p) => set((s) => ({ results: { ...s.results, [id]: { ...(s.results[id] ?? { id }), ...p } } })),
}));

// ------------------------------------------------------------------------------------- settings (persisted)
export interface CameraSetting {
  deviceId: string; // USB webcam for real mode ("" = none)
  width: number;
  height: number;
  fovy: number; // vertical FOV of the real camera (used for ArUco PnP / rectification)
  enabled: boolean;
}

interface SettingsStore {
  cameras: Record<CameraRole, CameraSetting>;
  quality: "high" | "medium" | "low";
  showCollision: boolean;
  showKeepout: boolean;
  showTcp: boolean;
  camPreviews: boolean;
  useInstrumentApi: boolean;
  aiReadInSim: boolean;
  refinePins: boolean;
  simGroundTruth: boolean; // sim only: plan from the netlist + exact pin positions (tests the robot part without vision)
  realCameras: boolean; // real mode: use the top camera + AI vision (default off: plan + pins from the twin, no readings)
  instrumentSetup: "auto" | "operator"; // auto: API/SCPI sets DMM + scope per measurement; operator: dialog asks a person
  set: (p: Partial<Omit<SettingsStore, "set" | "setCamera">>) => void;
  setCamera: (role: CameraRole, p: Partial<CameraSetting>) => void;
}

const cam = (fovy: number, enabled = true): CameraSetting => ({ deviceId: "", width: 1280, height: 720, fovy, enabled });

export const useSettings = create<SettingsStore>()(
  persist(
    (set) => ({
      cameras: { overview: { ...cam(40), width: 1920, height: 1080 }, gripper: cam(58), scope: cam(20), dmm: cam(16) },
      quality: "medium",
      showCollision: false,
      showKeepout: false,
      showTcp: true,
      camPreviews: true,
      useInstrumentApi: true,
      aiReadInSim: true,
      refinePins: true,
      instrumentSetup: "auto",
      simGroundTruth: false,
      realCameras: false,
      set: (p) => set(p),
      setCamera: (role, p) => set((s) => ({ cameras: { ...s.cameras, [role]: { ...s.cameras[role], ...p } } })),
    }),
    {
      name: "bench-settings-v1",
      version: 1,
      // v1: keep-out box hidden by default (was on)
      migrate: (old, v) => (v < 1 ? { ...(old as object), showKeepout: false } : old) as SettingsStore,
    },
  ),
);
