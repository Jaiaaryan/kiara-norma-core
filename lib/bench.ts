"use client";
// Bench profiles: the sim server can swap the whole bench (sim/config/<id>.yaml) at runtime.
import { getDut } from "./dut";
import { simGet, simPost } from "./sim";
import { useBench } from "./store";
import type { BenchInfo } from "./types";

export const DEFAULT_BENCH = "lab";

export function currentBench(): string {
  return useBench.getState().scene?.bench?.id ?? DEFAULT_BENCH;
}

export async function setBenchMode(mode: "sim" | "real") {
  const bench = useBench.getState();
  if (mode === bench.state?.mode || bench.running || bench.planning || bench.benchSwitching) return;
  if (mode === "real" && !window.confirm("Switch to REAL robot?\nThe physical arms will follow every command. Keep a hand on the E-stop.")) return;
  useBench.setState({ benchSwitching: true });
  try {
    const result = await simPost<{ hardware?: { error?: string | null } }>("/api/mode", { mode });
    for (let i = 0; i < 30 && useBench.getState().state?.mode !== mode; i++) {
      await new Promise((resolve) => setTimeout(resolve, 100));
    }
    if (result.hardware?.error) bench.addLog("warn", `hardware: ${result.hardware.error}`);
  } catch (error) {
    bench.addLog("error", error instanceof Error ? error.message : String(error));
  } finally {
    useBench.setState({ benchSwitching: false });
  }
}

/** Bench profiles of the server (also kept in the store for the switcher). Older servers: empty list. */
export async function listBenches(): Promise<{ current: string; benches: BenchInfo[] }> {
  let res: { current: string; benches: BenchInfo[] };
  try {
    const r = await simGet<{ current?: string; benches?: BenchInfo[] }>("/api/benches");
    res = { current: r.current ?? currentBench(), benches: Array.isArray(r.benches) ? r.benches : [] };
  } catch {
    res = { current: currentBench(), benches: [] };
  }
  useBench.setState({ benches: res.benches });
  return res;
}

/** Switch the bench profile. Resolves true once the new scene has arrived over the WebSocket. */
export async function switchBench(id: string): Promise<boolean> {
  const s = useBench.getState();
  if (s.running || s.benchSwitching) return false;
  if (currentBench() === id) return true;
  const before = s.sceneVersion;
  useBench.setState({ benchSwitching: true });
  try {
    try {
      const r = (await simPost("/api/bench", { id })) as { ok?: boolean; error?: string };
      if (r?.ok === false) {
        s.addLog("error", `Bench switch failed: ${r.error ?? "?"}`);
        return false;
      }
    } catch (e) {
      s.addLog("error", `Bench switch failed: ${e instanceof Error ? e.message : e}`);
      return false;
    }
    // a new bench invalidates everything that was located or measured
    useBench.setState({ pcb: null, plan: null, planSource: null, lint: [], stepStatus: [], currentStep: -1, results: {}, targets: {}, report: null, manualTarget: null });
    for (let i = 0; i < 100; i++) {
      const b = useBench.getState();
      if (b.sceneVersion !== before && b.scene?.bench?.id === id) break;
      await new Promise((r) => setTimeout(r, 100));
    }
    const ok = currentBench() === id;
    if (ok) {
      void getDut();
      s.addLog("ok", `Bench: ${useBench.getState().scene?.bench?.name ?? id}`);
    } else s.addLog("warn", `Bench ${id}: the new scene did not arrive`);
    return ok;
  } finally {
    useBench.setState({ benchSwitching: false });
  }
}
