// Shapes of the sim server (sim/benchsim) JSON. MuJoCo world frame: metres, z up, quat = [w, x, y, z].
export type Vec2 = [number, number];
export type Vec3 = [number, number, number];
export type Quat = [number, number, number, number];

export interface GeomMeta {
  id: number;
  name: string;
  body: number;
  role: "robot" | "tool" | "cable";
  type: "box" | "capsule" | "cylinder" | "sphere" | "mesh" | "plane" | "other";
  size: number[];
  rgba: number[];
  pos: Vec3;
  quat: Quat;
  mesh?: string;
  mesh_url?: string;
  mesh_scale?: Vec3;
}

export interface CableMeta {
  name: string;
  from: { adapter?: "red" | "black"; instrument?: string; jack?: string };
  to: { arm?: string; instrument?: string; jack?: string };
  length: number;
  radius: number;
  segments?: number;
  color: string;
  static?: boolean;
  points?: Vec3[]; // static cables: world polyline
  clip_points?: Vec3[]; // probe leads: where a cable clip pins the lead to the bench
  clip_yaw?: number[]; // cable direction at each clip (rad, world z)
  total_length?: number;
  bodies: string[];
  body_ids: number[];
  anchor: Vec3;
  end_site: string | null;
  end_site_id: number;
}

/** Probe tool on an arm: red = signal, black = reference (GND). */
export interface ToolCfg {
  role: "signal" | "reference";
  carrier: string | null; // printed carrier mesh, if the tool uses one
  handle_color: string;
}

export interface WiringMeta {
  scope_channel: string;
  adapter: { instrument: string; jack: string; posts: Record<string, number>; out: number };
  reference_must_be_ground: boolean;
  jack_world: Vec3;
  out: Vec3;
  posts_world: Record<"red" | "black", Vec3>;
}

export interface ArmMeta {
  name: string;
  prefix: string;
  tool: string;
  tool_cfg: ToolCfg;
  joints: string[];
  home: number[];
  base: Vec3;
  yaw_deg: number;
  color?: string | null; // link colour; default = white print
}

export interface InstrumentMeta {
  model: string;
  kind: "oscilloscope" | "multimeter" | "handheld_dmm"; // handheld_dmm: e.g. Extech EX330 on its kickstand (hackathon bench)
  has_api?: boolean; // false: no remote interface, readings come from the camera (+ sim truth in sim mode)
  pos: Vec2 | Vec3; // optional z: standing on the baseboard
  yaw_deg: number;
  size: Vec3; // w, d, h
  tilt_deg: number;
  screen: { center: Vec2; size: Vec2 }; // front-face coords: x from centre, z from bottom
  jacks: Record<string, Vec2>;
  front_texture?: string;
  scpi: string | null;
  jacks_resolved: Record<string, { local: Vec3; world: Vec3 }>;
  screen_world: Vec3;
}

export interface CameraMeta {
  label: string;
  pos: Vec3;
  look_at: Vec3;
  up: Vec3;
  fovy_deg: number;
  resolution: Vec2;
  real?: { url: string; hz?: number; search_mm?: number[] }; // real camera served by the sim server (/api/topcam/*)
  calibrated?: boolean; // pose/FOV measured by the top-camera calibration
}

export interface BoardComponent {
  ref: string;
  type: string;
  pos: Vec2;
  rot: number;
  size: Vec3; // mm w, l, h
  [k: string]: unknown;
}

export interface BoardPad {
  id: string;
  ref: string;
  label: string;
  net: string;
  pos: Vec2;
  z: number;
  r: number;
  kind: "header_female" | "header_male" | "testpoint_loop" | "testpoint_pad" | "screw_terminal" | string;
}

/** Program on the board (board json "dut" block). Full record incl. source: GET /api/dut. */
export interface BoardDut {
  name: string;
  firmware: string;
  language: string;
  target: string;
  spec: { text: string; checks: { net: string; label: string; quantity: string; nominal: number; min: number; max: number; unit: string }[] };
  doc: string;
  setup: string[];
}

export interface BoardMeta {
  nudged?: boolean;
  id: string;
  name: string;
  size: Vec2; // mm
  thickness: number; // mm
  soldermask: string;
  silk: string;
  finish: string;
  components: BoardComponent[];
  pads: BoardPad[];
  silkscreen: { text: string; pos: Vec2; size: number; rot: number }[];
  nets: Record<string, Signal>;
  ground_pad: string;
  stack_below?: number; // mm from the board bottom to the lowest face of the stack underneath (Pi Zero + printed holder under a HAT)
  jumpers?: { from: string; to: string; color: string; note?: string }[]; // wire links between pads (visual)
  dut?: BoardDut | null;
  pose: { pos: Vec3; yaw_deg: number };
  top_z: number;
}

export interface FixtureMeta {
  pos: Vec2;
  yaw_deg: number;
  size: Vec3;
  standoff: number;
  marker_size: number;
  marker_ids: number[];
  markers: { id: number; center: Vec2; size: number; rot_deg?: number; inferred?: boolean }[];
  style?: "plate" | "baseboard"; // baseboard: white chipboard with taped A4 marker sheets (hackathon rig)
  sheets?: { center: Vec2; size: Vec2 }[]; // printed pages under the markers (visual)
  checker?: { center: Vec2; squares: [number, number]; square: number; rot_deg?: number }; // desk calibration checkerboard (visual)
  work_size?: Vec2; // area around the centre that is rectified for the AI (default: whole plate)
  top_z: number;
}

/** Bench profile (sim/config/<id>.yaml): "lab" = ELABO bench with scope + bench DMM (the end goal),
 *  "hackathon" = the rig we built: white table, horn-mounted probe holders, Extech EX330, camera pole. */
export interface BenchInfo {
  id: "lab" | "hackathon" | string;
  name: string;
  description: string;
}

/** Device under test: the program running on the board (sim: interpreted, real: on the Pi). */
export interface DutState {
  version: number; // increments with every deploy
  name: string; // file name, e.g. relay_blink.py
  running: boolean;
  relay: { one: boolean; two: boolean; three: boolean }; // sim truth, drives the relay LEDs of the twin only
}

export interface SceneMeta {
  bench?: BenchInfo; // missing = "lab"
  arms: ArmMeta[];
  cables: CableMeta[];
  fixture: FixtureMeta;
  instruments: Record<string, InstrumentMeta>;
  obstacles: { name: string; kind: string; pos: Vec2; yaw_deg: number; size: Vec3; color?: string }[];
  table: {
    size: Vec2;
    height: number;
    thickness: number;
    mat?: { size: Vec2; center: Vec2; thickness: number } | null;
    style?: "elabo" | "white";
    color?: string;
  };
  superstructure: {
    posts_x: Vec2;
    y: number;
    panel: { z: Vec2; depth: number };
    shelf: { z: number; depth: number };
    height: number;
  } | null; // null: plain table (hackathon bench)
  board: BoardMeta;
  cameras: Record<string, CameraMeta>;
  wiring: WiringMeta | null; // null: probe leads go straight into the DMM (no scope adapter)
  gripper: { axis_x: number; tip_y: number; carrier_d: number; compliance: Record<string, number>; style?: "printed" | "stock" | "holder" };
  sim: { timestep: number; stream_hz: number; state_hz: number };
  motion: Record<string, number | number[]>;
  bodies: { id: number; name: string; parent: number }[];
  geoms: GeomMeta[];
  nbody: number;
  pcb_body: number;
  fixture_body: number;
}

export type Signal =
  | { type: "dc"; v: number; noise?: number }
  | { type: "pwm"; freq: number; duty: number; high: number; low?: number; t0?: number; dut?: string } // t0: sim time of a rising edge
  | { type: "dut"; channel: string; high: number; low?: number } // board nets driven by the program (resolved to pwm/dc in the state)
  | { type: "sine"; freq: number; amp: number; offset: number }
  | { type: "noise"; amp: number };

export interface ScopeState {
  connected: boolean; // sim truth: both probes on copper (false -> the trace is mains hum)
  signal: Signal;
  vdiv: number;
  pos_div: number; // trace offset in divisions (0 V marker)
  tdiv: number;
  trig_level: number;
  coupling: string;
  probe: string;
  preset: string;
  // null = the scope can't measure it (clipped trace, < 1 period on screen)
  measure: { freq?: number | null; vpp?: number | null; vavg?: number | null; vmax?: number | null; vmin?: number | null; duty?: number | null };
  clipped: boolean;
  triggered: boolean;
  channel: string;
  probe_arm: string;
}

export interface DmmState {
  mode: "DCV" | "ACV" | "FREQ";
  value: number;
  unit: string;
  text: string;
  flags?: string[]; // LCD annunciators of the handheld DMM, e.g. ["AUTO", "DC"]
  overload: boolean;
  open: boolean; // sim truth: inputs floating
  probe_arm: string;
}

export interface ProbeState {
  compression_mm: number;
  force_n: number;
  switch: boolean; // hall contact switch in the carrier
  role: "signal" | "reference";
}

export interface ArmState {
  q: number[];
  q_cmd: number[];
  moving: boolean;
  busy: string;
  tcp: Vec3;
  tool_axis: Vec3;
  tilt_deg: number;
  contact: { touching: boolean; pad: string | null; net: string | null; geom: string | null; offset_mm?: number };
  probe: ProbeState;
}

export interface SimState {
  type: "state";
  t: number;
  mode: "sim" | "real";
  override: number;
  estop: boolean;
  dmm_mode: "DCV" | "ACV" | "FREQ";
  ground_fault: { net: string; msg: string } | null;
  arms: Record<string, ArmState>;
  instruments: { scope?: ScopeState; dmm: DmmState }; // no scope on the hackathon bench
  dut?: DutState;
  collisions: { arm: string; a: string; b: string; depth: number }[];
  bench?: string; // bench profile id
  board: { id: string; pose: { pos: Vec3; yaw_deg: number } };
  camera_source?: "twin" | "real"; // overview camera: rendered twin, or the real top camera driving the twin
  keepout: { center: Vec3; size: Vec3; yaw_deg: number } | null;
  extra_boards?: { id: string; cx_mm: number; cy_mm: number; yaw_deg: number }[]; // other boards the top cam sees (visual only)
  scene_version: number;
  events: { t: number; kind: string; msg: string }[];
  hardware: HardwareStatus | null;
  /** Per arm: body poses at the end of the motion it is running (drawn as a shadow). */
  ghost?: Record<string, { bodies: number[]; xpos: Vec3[]; xquat: [number, number, number, number][] }>;
}

/** Real-mode bridge (sim/benchsim/station.py: NormaCore Station; hardware.py: direct Feetech). arms = driven arms. */
export interface HardwareStatus {
  connected: boolean;
  arms: string[];
  error: string | null;
  driver?: "station" | "feetech" | "pinpipe";
  url?: string;
  fault?: string | null;
  skipped?: string[]; // configured arms left twin-only at connect (bus missing / not calibrated)
  frame_age_ms?: number | null;
  speed?: number;
  accel?: number;
  buses?: StationBus[];
  arm_state?: Record<string, { bus: string; torque: boolean; yaw_scale: number; q: number[] | null; lag_deg: number | null }>;
}

export interface StationBus {
  serial: string;
  role: "follower" | "leader";
  voltage: number;
  arm?: string | null;
  calibrated?: boolean;
  torque: boolean;
  motors: number;
  errors?: string[];
  problem?: string | null;
}

export type ArmName = "follower" | "leader";
/** Only one camera: the top (overview) camera. Twin: rendered; real: the IP webcam above the desk (or a USB cam). */
export type CameraRole = "overview";
