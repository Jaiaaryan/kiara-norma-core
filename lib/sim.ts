"use client";
// Client for the Python sim/robot server (sim/benchsim/server.py): REST + live WebSocket stream.
import type { SceneMeta, SimState } from "./types";

// Default: the sim server on port 8765 of whatever host serves the web app (works for localhost, LAN and docker).
export const SIM_URL = (
  process.env.NEXT_PUBLIC_SIM_URL ||
  (typeof window !== "undefined" ? `${window.location.protocol}//${window.location.hostname}:8765` : "http://localhost:8765")
).replace(/\/$/, "");
const WS_URL = SIM_URL.replace(/^http/, "ws") + "/ws";

/** Latest body poses (MuJoCo world frame). Mutated in place - read it inside useFrame, never in render. */
export const poses = {
  version: -1,
  t: 0,
  nbody: 0,
  xpos: new Float32Array(0),
  xquat: new Float32Array(0), // w x y z
  stamp: 0,
};

export async function simGet<T = unknown>(path: string): Promise<T> {
  const r = await fetch(SIM_URL + path, { cache: "no-store" });
  if (!r.ok) throw new Error(`${path}: ${r.status} ${await r.text()}`);
  return r.json() as Promise<T>;
}

export async function simPost<T = unknown>(path: string, body: unknown = {}): Promise<T> {
  const r = await fetch(SIM_URL + path, {
    method: "POST",
    headers: { "content-type": "application/json" },
    body: JSON.stringify(body),
  });
  const text = await r.text();
  let data: unknown;
  try {
    data = JSON.parse(text);
  } catch {
    data = { ok: false, error: text };
  }
  if (!r.ok) {
    const detail = (data as { detail?: string })?.detail ?? text;
    throw new Error(`${path}: ${r.status} ${typeof detail === "string" ? detail : JSON.stringify(detail)}`);
  }
  return data as T;
}

/** Run an atomic robot skill on the sim server. Throws if the skill reports ok:false. */
export async function skill<T = Record<string, unknown>>(name: string, args: Record<string, unknown> = {}) {
  const res = await simPost<{ ok?: boolean; error?: string } & T>(`/api/skills/${name}`, { args });
  if (res && res.ok === false) throw new Error(res.error || `${name} failed`);
  return res;
}

type Handlers = {
  onScene: (s: SceneMeta) => void;
  onState: (s: SimState) => void;
  onStatus: (connected: boolean) => void;
};

/** Connect with auto-reconnect. Returns a disposer. */
export function connectSim(h: Handlers): () => void {
  let ws: WebSocket | null = null;
  let closed = false;
  let retry: ReturnType<typeof setTimeout> | null = null;

  const open = () => {
    if (closed) return;
    ws = new WebSocket(WS_URL);
    ws.binaryType = "arraybuffer";
    ws.onopen = () => h.onStatus(true);
    ws.onclose = () => {
      h.onStatus(false);
      if (!closed) retry = setTimeout(open, 1500);
    };
    ws.onerror = () => ws?.close();
    ws.onmessage = (ev) => {
      if (typeof ev.data === "string") {
        const msg = JSON.parse(ev.data);
        if (msg.type === "scene") h.onScene(msg.scene as SceneMeta);
        else if (msg.type === "state") h.onState(msg as SimState);
        return;
      }
      const f = new Float32Array(ev.data as ArrayBuffer);
      const n = f[2] | 0;
      if (poses.nbody !== n) {
        poses.xpos = new Float32Array(n * 3);
        poses.xquat = new Float32Array(n * 4);
        poses.nbody = n;
      }
      poses.version = f[0];
      poses.t = f[1];
      poses.xpos.set(f.subarray(3, 3 + n * 3));
      poses.xquat.set(f.subarray(3 + n * 3, 3 + n * 7));
      poses.stamp = performance.now();
    };
  };
  open();
  return () => {
    closed = true;
    if (retry) clearTimeout(retry);
    ws?.close();
  };
}
