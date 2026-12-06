"use client";
import { Environment, OrbitControls } from "@react-three/drei";
import { Canvas, useFrame, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, N8AO, SMAA, ToneMapping } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import { Suspense, useEffect, useRef } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { PresentationCamera } from "@/components/presentation/PresentationCamera";
import { usePresentation } from "@/lib/presentation";
import { useBench, useSettings } from "@/lib/store";
import { attachCursor, setGestureCursor } from "@/lib/cursor";
import { registerControls, VIEW_PRESETS } from "@/lib/view";
import { Bench } from "./Bench";
import { boardTexture, BoardOnFixture, ExtraBoards } from "./Board";
import { Cables } from "./Cables";
import { CameraRigs } from "./CameraRigs";
import { Instruments } from "./Instruments";
import { Overlays } from "./Overlays";
import { RobotGhosts, Robots } from "./Robots";
import { TcpDrag } from "./TcpDrag";
import { Venue } from "./venue/Venue";

/** Everything below lives in MuJoCo coordinates (z up); this group maps them to three (y up). */
function MujocoRoot({ children }: { children: React.ReactNode }) {
  return <group rotation={[-Math.PI / 2, 0, 0]}>{children}</group>;
}

function Controls() {
  const ref = useRef<OrbitControlsImpl>(null);
  useEffect(() => {
    registerControls(ref.current);
    return () => registerControls(null);
  }, []);
  return (
    <OrbitControls
      ref={ref}
      makeDefault
      target={VIEW_PRESETS.iso.target}
      enableDamping
      dampingFactor={0.12}
      minDistance={0.12}
      maxDistance={7}
      maxPolarAngle={Math.PI * 0.495}
      zoomSpeed={0.8}
    />
  );
}

/** Canvas cursor: grab (idle) → grabbing while orbiting, move while panning (right / Shift+left / middle). */
function CursorManager() {
  const { gl } = useThree();
  useEffect(() => {
    const el = gl.domElement;
    attachCursor(el);
    const down = (e: PointerEvent) => {
      const pan = e.button === 2 || e.button === 1 || (e.button === 0 && (e.shiftKey || e.ctrlKey || e.metaKey));
      setGestureCursor(pan ? "move" : "grabbing");
    };
    const up = () => setGestureCursor(null);
    let wheelT = 0;
    const wheel = (e: WheelEvent) => {
      setGestureCursor(e.deltaY < 0 ? "zoom-in" : "zoom-out");
      clearTimeout(wheelT);
      wheelT = window.setTimeout(() => setGestureCursor(null), 250);
    };
    el.addEventListener("pointerdown", down);
    el.addEventListener("wheel", wheel, { passive: true });
    window.addEventListener("pointerup", up);
    window.addEventListener("blur", up);
    return () => {
      el.removeEventListener("pointerdown", down);
      el.removeEventListener("wheel", wheel);
      window.removeEventListener("pointerup", up);
      window.removeEventListener("blur", up);
      clearTimeout(wheelT);
      attachCursor(null);
    };
  }, [gl]);
  return null;
}

function Effects() {
  const quality = useSettings((s) => s.quality);
  if (quality === "low") return null;
  if (quality === "medium")
    return (
      <EffectComposer multisampling={0} enableNormalPass={false}>
        <Bloom mipmapBlur luminanceThreshold={1.3} intensity={0.15} />
        <ToneMapping mode={ToneMappingMode.NEUTRAL} />
        <SMAA />
      </EffectComposer>
    );
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      <N8AO halfRes aoRadius={0.06} distanceFalloff={0.6} intensity={2.2} quality="medium" />
      <Bloom mipmapBlur luminanceThreshold={1.3} intensity={0.15} />
      <ToneMapping mode={ToneMappingMode.NEUTRAL} />
      <SMAA />
    </EffectComposer>
  );
}

/** Compile every shader up front (also for objects outside the view) whenever the scene or the environment map
 *  changes, so a camera flight or a board swap does not freeze on first sight (slow on Mesa / ANGLE). */
function Precompile() {
  const { gl, scene, camera } = useThree();
  const sceneVersion = useBench((s) => s.sceneVersion);
  const seen = useRef({ v: -1, env: null as THREE.Texture | null });
  const clips = usePresentation((s) => s.clips);
  const warm = useRef<THREE.Texture[]>([]);
  useEffect(() => {
    // presentation: draw + upload the PCB textures of all recorded boards up front, one per frame
    warm.current = Object.values(clips).map((c) => boardTexture(c.scene.board));
  }, [clips]);
  useFrame(() => {
    const t = warm.current.shift();
    if (t) gl.initTexture(t);
    const k = seen.current;
    if (k.v === sceneVersion && k.env === scene.environment) return;
    k.v = sceneVersion;
    k.env = scene.environment;
    void gl.compileAsync(scene, camera).catch(() => {});
  });
  return null;
}

function RendererSetup() {
  const { gl } = useThree();
  const quality = useSettings((s) => s.quality);
  useEffect(() => {
    gl.shadowMap.enabled = quality !== "low";
    gl.shadowMap.type = THREE.PCFShadowMap;
    gl.toneMappingExposure = 1.0;
  }, [gl, quality]);
  return null;
}

export default function Scene({ paused = false }: { paused?: boolean }) {
  const scene = useBench((s) => s.scene);
  const sceneVersion = useBench((s) => s.sceneVersion);
  const quality = useSettings((s) => s.quality);
  return (
    <Canvas
      frameloop={paused ? "never" : "always"}
      shadows
      dpr={quality === "low" ? 1 : [1, quality === "medium" ? 1.5 : 1.75]}
      camera={{ position: VIEW_PRESETS.iso.pos, fov: 38, near: 0.01, far: 90 }}
      gl={{ antialias: quality === "low", powerPreference: "high-performance", preserveDrawingBuffer: false }}
      onCreated={({ gl, camera, raycaster }) => {
        gl.toneMapping = THREE.NeutralToneMapping; // AgX looked washed out / hazy
        camera.layers.enable(1);
        camera.layers.enable(2); // camera stand (Bench.tsx): main view only, not the offscreen top cam
        raycaster.layers.enable(1); // overlay handles (TCP drag) live on layer 1
      }}
      style={{ position: "absolute", inset: 0 }}
    >
      <RendererSetup />
      <Precompile />
      <CursorManager />
      <color attach="background" args={["#0d0d0c"]} />
      <Suspense fallback={null}>
        <Environment files="/hdri/university_workshop_2k.hdr" environmentIntensity={0.4} />
      </Suspense>
      <MujocoRoot>
        <Suspense fallback={null}>
          <Venue />
          {scene && <Bench scene={scene} />}
          {scene && (
            <group key={`scene-${sceneVersion}`}>
              <Instruments scene={scene} />
              <BoardOnFixture scene={scene} />
              <ExtraBoards scene={scene} />
              <Robots scene={scene} />
              <RobotGhosts scene={scene} />
              <Cables scene={scene} />
              <Overlays scene={scene} />
              <TcpDrag scene={scene} />
              <CameraRigs scene={scene} />
            </group>
          )}
        </Suspense>
      </MujocoRoot>
      <Controls />
      <PresentationCamera />
      <Effects />
    </Canvas>
  );
}
