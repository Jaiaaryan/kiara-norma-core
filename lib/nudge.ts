"use client";
// Sim only: Alt+click the board in the 3D view pushes it away from you, Shift+Alt+click pulls it slightly towards you
// (Ctrl works instead of Alt: some Linux desktops grab Alt+click). Tests the vision/robot loop against a moved board.
import { useLoop } from "./loop";
import { simPost } from "./sim";
import { useBench } from "./store";

export const PUSH_MM = 5;
export const PULL_MM = 2;
let busy = false;

/** Put the board centre at a fixture-frame point (mm), keeping its yaw. */
export async function placeBoard(cx_mm: number, cy_mm: number, what = "moved") {
  const bench = useBench.getState();
  if (!bench.connected || bench.state?.mode !== "sim") {
    bench.addLog("warn", "Moving the board is only available in simulation");
    return;
  }
  if (busy || bench.running || bench.planning || bench.benchSwitching || bench.operator || useLoop.getState().running) {
    bench.addLog("warn", "Board can't move while the bench is busy");
    return;
  }
  busy = true;
  try {
    const { moved } = await simPost<{ moved: boolean }>("/api/board/place", { cx_mm, cy_mm });
    bench.addLog(moved ? "ok" : "info", moved ? `Board ${what}: centre (${cx_mm.toFixed(0)}, ${cy_mm.toFixed(0)}) mm fixture` : "Board is at the edge of the plate");
  } catch (error) {
    bench.addLog("warn", (error as Error).message);
  } finally {
    busy = false;
  }
}
