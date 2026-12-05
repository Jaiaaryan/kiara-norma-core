"use client";
import { useEffect, useRef } from "react";
import { nudgeBoard } from "@/lib/nudge";
import { usePresentation } from "@/lib/presentation";
import { simPost } from "@/lib/sim";
import { useBench } from "@/lib/store";
import { setView, VIEW_PRESETS, type ViewName } from "@/lib/view";

export function ViewBar() {
  const presenting = usePresentation((s) => s.active);
  const source = useBench((s) => s.state?.camera_source ?? "twin");
  const isLab = useBench((s) => s.scene?.bench?.id === "lab");
  const hasRealCam = useBench((s) => !!s.scene?.cameras.overview?.real?.url);
  const canNudge = useBench((s) => s.state?.mode === "sim" && s.scene?.board.id === "automation_hat") && source === "twin";
  const setSource = async (src: "twin" | "real") => {
    const r = await simPost<{ ok: boolean; error?: string }>("/api/topcam/source", { source: src }).catch((e) => ({ ok: false, error: (e as Error).message }));
    if (!r.ok) useBench.getState().addLog("error", `Top camera: ${r.error}`);
  };
  const moving = useBench((s) => s.benchSwitching);
  const lastView = useRef<ViewName>("iso");
  useEffect(() => {
    if (isLab || presenting || lastView.current !== "lab") return;
    lastView.current = "iso";
    setView("iso");
  }, [isLab, presenting]);

  if (presenting) return null; // the presentation owns the camera (and shows its own bar here)
  return (
    <div className="absolute top-[14px] left-1/2 -translate-x-[calc(50%+116px)] z-10 flex items-center text-[11px] glass" style={{ height: 30 }}>
      <span className="t-group m-0 px-3">View</span>
      {(Object.keys(VIEW_PRESETS) as ViewName[]).filter((k) => k !== "lab" || isLab).map((k) => (
        <button key={k} className="px-3 h-full uppercase tracking-[0.08em] hover:bg-yellow hover:text-black" onClick={() => {
          lastView.current = k;
          setView(k);
        }}>
          {k}
        </button>
      ))}
      {hasRealCam && (
        <>
          <span className="t-group m-0 px-3 border-l" style={{ borderColor: "var(--line)" }} title="Overview camera source: rendered twin, or the real top camera (its frames feed vision and move the twin's board)">
            Cam
          </span>
          {(["twin", "real"] as const).map((k) => (
            <button
              key={k}
              className={`px-3 h-full uppercase tracking-[0.08em] hover:bg-yellow hover:text-black ${source === k ? "bg-yellow text-black" : ""}`}
              onClick={() => source !== k && setSource(k)}
              title={k === "real" ? "Real top camera: live board pose -> twin, AI sees the real desk" : "Pure simulation (board at its configured placement)"}
            >
              {k}
            </button>
          ))}
        </>
      )}
      {canNudge && (
        <div className="absolute top-full left-0 mt-1.5 whitespace-nowrap glass flex items-center" style={{ height: 26 }}>
          <span className="t-group m-0 px-3">Board</span>
          <button className="px-3 h-full uppercase tracking-[0.08em] hover:bg-yellow hover:text-black disabled:opacity-40" disabled={moving} onClick={() => nudgeBoard("push")} title="Slide the board 3 mm away from you (↑)">
            ↑ Push
          </button>
          <button className="px-3 h-full uppercase tracking-[0.08em] hover:bg-yellow hover:text-black disabled:opacity-40" disabled={moving} onClick={() => nudgeBoard("pull")} title="Slide the board 3 mm towards you (↓)">
            ↓ Pull
          </button>
          <span className="px-3 text-grey">keys <kbd className="text-yellow">↑</kbd> <kbd className="text-yellow">↓</kbd></span>
        </div>
      )}
    </div>
  );
}
