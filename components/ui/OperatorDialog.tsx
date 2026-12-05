"use client";
// "Please do this at the bench" dialog: instrument setup without SCPI (or Settings → Ask operator), scope Autoset.
import { useBench } from "@/lib/store";
import { Btn } from "./kit";

export function OperatorDialog() {
  const op = useBench((s) => s.operator);
  if (!op) return null;
  return (
    <div className="fixed inset-0 z-50 grid place-items-center bg-[#0e0e0eb3] backdrop-blur-sm fade-in">
      <div className="glass-strong px-corners p-6 max-w-[560px]">
        <div className="t-label mb-2">Operator action needed</div>
        <div className="t-title text-[24px] mb-3">{op.title}</div>
        <ul className="dash-list text-[13px] mb-5 font-[family-name:var(--font-sans-x)]">
          {op.text.split("; ").map((l, i) => (
            <li key={i}>{l}</li>
          ))}
        </ul>
        <div className="flex gap-2">
          <Btn variant="cta" arrow onClick={() => op.resolve(true)}>
            Done
          </Btn>
          <Btn variant="danger" onClick={() => op.resolve(false)}>
            Skip measurement
          </Btn>
        </div>
      </div>
    </div>
  );
}
