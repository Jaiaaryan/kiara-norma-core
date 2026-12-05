"use client";
import { useBench } from "@/lib/store";
import { HomePanel } from "./panels/HomePanel";
import { LoopPanel } from "./panels/LoopPanel";
import { ManualPanel } from "./panels/ManualPanel";
import { SettingsPanel } from "./panels/SettingsPanel";
import { WikiPanel } from "./panels/WikiPanel";

export function RightPanel({ tall = false }: { tall?: boolean }) {
  const page = useBench((s) => s.page);
  return (
    <aside className="absolute right-[14px] top-[14px] w-[420px] z-10 flex flex-col glass px-corners" style={{ bottom: tall ? 14 : 76 }}>
      <div key={page} className="scroll-y flex-1 px-5 pt-5 pb-6 fade-in">
        {page === "loop" && <LoopPanel />}
        {page === "home" && <HomePanel />}
        {page === "manual" && <ManualPanel />}
        {page === "settings" && <SettingsPanel />}
        {page === "wiki" && <WikiPanel />}
      </div>
    </aside>
  );
}
