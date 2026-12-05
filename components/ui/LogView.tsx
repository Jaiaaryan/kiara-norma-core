"use client";
import { useState } from "react";
import { useBench } from "@/lib/store";

const COLORS = { info: "var(--white)", ok: "var(--green)", warn: "var(--yellow)", error: "var(--red)", ai: "#c9a3ff" } as const;

export function LogView({ max = 60 }: { max?: number }) {
  const log = useBench((s) => s.log);
  const events = useBench((s) => s.state?.events);
  const [zoom, setZoom] = useState<string | null>(null);
  const lines = log.slice(-max).reverse();
  return (
    <div className="text-[11px] leading-[1.5]">
      {lines.length === 0 && <div className="text-grey">No activity yet.</div>}
      {lines.map((l, i) => (
        <div key={l.t + "-" + i} className="flex gap-2 py-0.5" style={{ borderBottom: "1px dashed #f6f5ee1f" }}>
          <span className="text-grey tabular shrink-0">{new Date(l.t).toTimeString().slice(0, 8)}</span>
          <span style={{ color: COLORS[l.level] }} className="flex-1 break-words">
            {l.msg}
          </span>
          {l.img && (
            // eslint-disable-next-line @next/next/no-img-element
            <img src={l.img} alt="" className="w-[44px] h-[44px] object-cover cursor-zoom-in shrink-0" onClick={() => setZoom(l.img!)} />
          )}
        </div>
      ))}
      {events && events.length > 0 && (
        <details className="mt-3">
          <summary className="t-group cursor-pointer">Robot server events</summary>
          {events
            .slice()
            .reverse()
            .map((e, i) => (
              <div key={i} className="text-grey">
                <span className="text-yellow">{e.kind}</span> {e.msg}
              </div>
            ))}
        </details>
      )}
      {zoom && (
        <div className="fixed inset-0 z-50 grid place-items-center bg-[#0e0e0ecc]" onClick={() => setZoom(null)}>
          {/* eslint-disable-next-line @next/next/no-img-element */}
          <img src={zoom} alt="" className="max-w-[80vw] max-h-[80vh]" style={{ imageRendering: "pixelated" }} />
        </div>
      )}
    </div>
  );
}
