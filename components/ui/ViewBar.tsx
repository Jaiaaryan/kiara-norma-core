"use client";
import { startPresentation, usePresentation } from "@/lib/presentation";
import { setView, VIEW_PRESETS, type ViewName } from "@/lib/view";

export function ViewBar() {
  const presenting = usePresentation((s) => s.active);
  if (presenting) return null; // the presentation owns the camera (and shows its own bar here)
  return (
    <div className="absolute top-[14px] left-1/2 -translate-x-[calc(50%+116px)] z-10 flex items-center text-[11px] glass" style={{ height: 30 }}>
      <span className="t-group m-0 px-3">View</span>
      {(Object.keys(VIEW_PRESETS) as ViewName[]).map((k) => (
        <button key={k} className="px-3 h-full uppercase tracking-[0.08em] hover:bg-yellow hover:text-black" onClick={() => setView(k)}>
          {k}
        </button>
      ))}
      <button className="px-3 h-full uppercase tracking-[0.08em] bg-yellow hover:bg-white" style={{ color: "var(--black)" }} title="2-minute story inside the twin" onClick={() => startPresentation()}>
        ▶ Present
      </button>
    </div>
  );
}
