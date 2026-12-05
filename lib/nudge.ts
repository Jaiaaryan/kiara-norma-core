"use client";
// Sim only (automation_hat bench): slide the Pi + HAT along fixture Y to test the vision/robot loop against a moved board.
// push = away from the operator (+Y), pull = towards the operator. Keys: ↑ / ↓ (hold to repeat), or the buttons under the view bar.
import { useLoop } from "./loop";
import { usePresentation } from "./presentation";
import { simPost } from "./sim";
import { useBench } from "./store";

let busy = false;

export function canNudge() {
  const b = useBench.getState();
  return Boolean(b.connected && b.scene?.board.id === "automation_hat" && b.state?.mode === "sim");
}

/** Alt/Ctrl+click in the 3D view: put the board centre at a fixture-frame point (mm). Sim only, any board. */
export async function placeBoard(cx_mm: number, cy_mm: number) {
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
    if (moved) bench.addLog("ok", `Board moved to (${cx_mm.toFixed(0)}, ${cy_mm.toFixed(0)}) mm fixture`);
  } catch (error) {
    bench.addLog("warn", (error as Error).message);
  } finally {
    busy = false;
  }
}

export async function nudgeBoard(direction: "push" | "pull") {
  const bench = useBench.getState();
  if (busy || !canNudge()) return;
  if (bench.running || bench.planning || bench.benchSwitching || bench.operator || useLoop.getState().running || usePresentation.getState().fade) {
    bench.addLog("warn", "Board can't move while the bench is busy");
    return;
  }
  busy = true;
  useBench.setState({ benchSwitching: true });
  try {
    const { moved } = await simPost<{ moved: boolean }>("/api/board/nudge", { direction });
    if (!moved) {
      bench.addLog("info", `Board is already at the ${direction === "push" ? "back" : "front"} limit`);
      return;
    }
    // wait for the new scene so the twin redraws before the next step
    for (let i = 0; i < 30 && useBench.getState().sceneVersion === bench.sceneVersion; i++) {
      await new Promise((resolve) => setTimeout(resolve, 50));
    }
  } catch (error) {
    bench.addLog("warn", (error as Error).message);
  } finally {
    busy = false;
    useBench.setState({ benchSwitching: false });
  }
}
