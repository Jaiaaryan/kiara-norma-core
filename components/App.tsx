"use client";
import dynamic from "next/dynamic";
import { useEffect } from "react";
import { listBenches, switchBench } from "@/lib/bench";
import { captureCamera } from "@/lib/cameras";
import { deployDut, getDut, resetDut } from "@/lib/dut";
import { generatePlan, runPlan } from "@/lib/executor";
import { lintPlan } from "@/lib/lint";
import { resetLoop, startLoop, stopLoop, useLoop } from "@/lib/loop";
import { usePresentation } from "@/lib/presentation";
import { connectSim, simPost, skill } from "@/lib/sim";
import { useBench, useSettings } from "@/lib/store";
import { analyzeTimeline } from "@/lib/timeline";
import { PresentationOverlay } from "./presentation/PresentationOverlay";
import { BottomBar, Estop, EstopKey } from "./ui/BottomBar";
import { CameraDock } from "./ui/CameraDock";
import { LeftRail } from "./ui/LeftRail";
import { OperatorDialog } from "./ui/OperatorDialog";
import { RightPanel } from "./ui/RightPanel";
import { ReportOverlay } from "./ui/ReportOverlay";
import { RunHud } from "./ui/RunHud";
import { ViewBar } from "./ui/ViewBar";

const Scene = dynamic(() => import("./scene/Scene"), { ssr: false });

function SimLink() {
  const connected = useBench((s) => s.connected);
  const boardId = useBench((s) => s.scene?.board.id);
  const benchId = useBench((s) => s.scene?.bench?.id);
  useEffect(() => {
    // dev/debug handle (headless checks, console poking)
    Object.assign(window, {
      __bench: useBench,
      __settings: useSettings,
      __loop: useLoop,
      __present: usePresentation,
      __debug: { captureCamera, skill, simPost, generatePlan, runPlan, startLoop, stopLoop, resetLoop, switchBench, getDut, deployDut, resetDut, analyzeTimeline, lintPlan },
    });
    const off = connectSim({
      onScene: (scene) => useBench.setState((s) => ({ scene, sceneVersion: s.sceneVersion + 1 })),
      onState: (state) => useBench.setState({ state }),
      onStatus: (connected) => useBench.setState({ connected }),
    });
    fetch("/api/ai/health")
      .then((r) => r.json())
      .then((h) => useBench.setState({ aiConfigured: Boolean(h.configured) }))
      .catch(() => useBench.setState({ aiConfigured: false }));
    return off;
  }, []);
  // bench profiles + the program on the board: ask again whenever the server (re)connects or the board / bench changes
  useEffect(() => {
    if (!connected) return;
    void listBenches();
    void getDut();
  }, [connected, boardId, benchId]);
  return null;
}

function Offline() {
  const connected = useBench((s) => s.connected);
  const scene = useBench((s) => s.scene);
  if (connected && scene) return null;
  return (
    <div className="absolute inset-0 grid place-items-center pointer-events-none">
      <div className="glass px-corners p-6 max-w-[460px] text-center fade-in">
        <div className="t-title text-[26px] mb-3">{connected ? "Loading twin" : "Sim server offline"}</div>
        <p className="text-grey m-0">
          {connected ? (
            "Receiving scene…"
          ) : (
            <>
              Start it with <span className="text-yellow">npm run dev</span> (web + sim) or <span className="text-yellow">npm run sim</span>. Reconnecting…
            </>
          )}
        </p>
      </div>
    </div>
  );
}

/** A group of UI that fades out while the presentation runs in cinema mode. */
function Chrome({ show, children }: { show: boolean; children: React.ReactNode }) {
  return <div className={`chrome-layer ${show ? "" : "off"}`}>{children}</div>;
}

export default function App() {
  // presentation: "none" = cinema (scene + floating windows), "panel" = right panel + cameras stay, "full" = normal app
  const chrome = usePresentation((s) => (s.active ? s.chrome : "full"));
  const presenting = usePresentation((s) => s.active);
  const full = chrome === "full";
  const panel = chrome !== "none";
  // arms can move (or are stopped): keep an E-stop on screen even when the bottom bar is hidden
  const hot = useBench((s) => s.running || Boolean(s.state?.estop) || Object.values(s.state?.arms ?? {}).some((a) => a.moving || Boolean(a.busy)));
  const loopRunning = useLoop((s) => s.running);
  return (
    <main className="fixed inset-0 overflow-hidden">
      <SimLink />
      <EstopKey />
      <Scene />
      <Offline />
      <Chrome show={full}>
        <LeftRail />
        <BottomBar />
      </Chrome>
      <Chrome show={!presenting}>
        <ViewBar />
      </Chrome>
      <Chrome show={panel}>
        <RightPanel tall={!full} />
        <CameraDock left={full ? 216 : 14} bottom={full ? 78 : hot || loopRunning ? 68 : 14} />
      </Chrome>
      {panel && <RunHud shift={!presenting} />}
      {!full && (hot || loopRunning) && <Estop floating right={panel ? 448 : 14} />}
      <ReportOverlay />
      <OperatorDialog />
      <PresentationOverlay />
    </main>
  );
}
