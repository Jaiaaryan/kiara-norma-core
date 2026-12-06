"use client";
import dynamic from "next/dynamic";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";
import { DEFAULT_BENCH, listBenches, setBenchMode, switchBench } from "@/lib/bench";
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
      onScene: (scene) => useBench.setState((s) => ({
        scene,
        sceneVersion: s.sceneVersion + 1,
        ...(s.scene?.board.pose.pos.some((v, i) => v !== scene.board.pose.pos[i]) ||
          s.scene?.board.pose.yaw_deg !== scene.board.pose.yaw_deg
          ? { pcb: null, targets: {}, manualTarget: null }
          : {}),
      })),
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

/** The main page always opens in simulation on the hackathon bench: if the server was left in real mode or on
 *  the lab bench, switch it back once per load. Real stays one click away (bottom bar); the lab bench is only
 *  shown by the /present tab (recordings, never touches the server). */
function StartInSim() {
  const mode = useBench((s) => s.state?.mode);
  const benchId = useBench((s) => s.scene?.bench?.id);
  const [done, setDone] = useState(false);
  useEffect(() => {
    if (done || !mode || !benchId) return;
    setDone(true);
    void (async () => {
      if (mode === "real") await setBenchMode("sim");
      if (benchId !== DEFAULT_BENCH) await switchBench(DEFAULT_BENCH);
    })();
  }, [mode, benchId, done]);
  return null;
}

function PresentationLoading() {
  const scene = useBench((s) => s.scene);
  const error = usePresentation((s) => s.error);
  if (scene && !error) return null;
  return (
    <div className="absolute inset-0 grid place-items-center pointer-events-none">
      <div className="glass px-corners p-6 max-w-[460px] text-center fade-in">
        <div className="t-title text-[26px] mb-3">{error ? "Presentation unavailable" : "Loading"}</div>
        {error && <p className="text-grey m-0">{error}. Record them: tools/make_presentation.py</p>}
      </div>
    </div>
  );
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

export function SimulatorControls() {
  const presenting = usePresentation((s) => s.active);
  return (
    <>
      <Offline />
      <Chrome show={!presenting}><ViewBar /></Chrome>
      {!presenting && <RunHud />}
    </>
  );
}

export default function App({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const presenting = usePresentation((s) => s.active);
  const documentRoute = path === "/settings" || path === "/wiki";
  const document = documentRoute && !presenting;
  const [sceneReady, setSceneReady] = useState(false);
  useEffect(() => {
    if (!document) setSceneReady(true);
  }, [document]);
  const planning = useBench((s) => s.planning);
  // arms can move (or are stopped): keep an E-stop on screen even when the bottom bar is hidden
  const hot = useBench((s) => s.running || Boolean(s.state?.estop) || Object.values(s.state?.arms ?? {}).some((a) => a.moving || Boolean(a.busy)));
  const loopRunning = useLoop((s) => s.running);
  if (path === "/present") {
    // the pitch, in its own tab: recorded lab bench + the presentation overlay (no sim server, starts by itself)
    return (
      <main className="fixed inset-0 overflow-hidden">
        <Scene />
        <PresentationLoading />
        <PresentationOverlay />
      </main>
    );
  }
  return (
    <main className="fixed inset-0 overflow-hidden">
      <SimLink />
      <StartInSim />
      <EstopKey />
      {sceneReady && <Scene paused={document && !hot && !planning && !loopRunning} />}
      {document && <div className="absolute inset-0 bg-black" />}
      {(!documentRoute || document) && children}
      <Chrome show={!presenting}>
        <LeftRail path={path} />
        <BottomBar />
      </Chrome>
      <Chrome show={!presenting}>
        <div hidden={document}>
          <RightPanel />
          {!document && <CameraDock left={216} bottom={86} />}
        </div>
      </Chrome>
      {presenting && (hot || loopRunning) && <Estop floating />}
      <ReportOverlay />
      <OperatorDialog />
    </main>
  );
}
