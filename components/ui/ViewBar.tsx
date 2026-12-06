"use client";
import { useEffect, useRef } from "react";
import { usePresentation } from "@/lib/presentation";
import { useBench } from "@/lib/store";
import { setView, VIEW_PRESETS, type ViewName } from "@/lib/view";

export function ViewBar() {
  const presenting = usePresentation((s) => s.active);
  const isLab = useBench((s) => s.scene?.bench?.id === "lab");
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
    </div>
  );
}
