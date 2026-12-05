"use client";
import { Environment, OrbitControls, PerformanceMonitor } from "@react-three/drei";
import { Canvas, useThree } from "@react-three/fiber";
import { Bloom, EffectComposer, N8AO, SMAA, ToneMapping } from "@react-three/postprocessing";
import { ToneMappingMode } from "postprocessing";
import { Suspense, useEffect, useRef } from "react";
import * as THREE from "three";
import type { OrbitControls as OrbitControlsImpl } from "three-stdlib";
import { PresentationCamera } from "@/components/presentation/PresentationCamera";
import { usePresentation } from "@/lib/presentation";
import { useBench, useSettings } from "@/lib/store";
import { registerControls, VIEW_PRESETS } from "@/lib/view";
import { Bench } from "./Bench";
import { BoardOnFixture } from "./Board";
import { Cables } from "./Cables";
import { CameraRigs } from "./CameraRigs";
import { Instruments } from "./Instruments";
import { Overlays } from "./Overlays";
import { Robots } from "./Robots";
import { Venue } from "./venue/Venue";

/** Everything below lives in MuJoCo coordinates (z up); this group maps them to three (y up). */
function MujocoRoot({ children }: { children: React.ReactNode }) {
  return <group rotation={[-Math.PI / 2, 0, 0]}>{children}</group>;
}

function Controls() {
  const ref = useRef<OrbitControlsImpl>(null);
  const presenting = usePresentation((s) => s.active);
  useEffect(() => {
    registerControls(ref.current);
    return () => registerControls(null);
  }, []);
  return (
    <OrbitControls
      ref={ref}
      makeDefault
      enabled={!presenting}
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

function Effects() {
  const quality = useSettings((s) => s.quality);
  if (quality === "low") return null;
  if (quality === "medium")
    return (
      <EffectComposer multisampling={0} enableNormalPass={false}>
        <Bloom mipmapBlur luminanceThreshold={1.0} intensity={0.35} />
        <ToneMapping mode={ToneMappingMode.AGX} />
        <SMAA />
      </EffectComposer>
    );
  return (
    <EffectComposer multisampling={0} enableNormalPass={false}>
      <N8AO halfRes aoRadius={0.06} distanceFalloff={0.6} intensity={2.2} quality="medium" />
      <Bloom mipmapBlur luminanceThreshold={1.0} intensity={0.35} />
      <ToneMapping mode={ToneMappingMode.AGX} />
      <SMAA />
    </EffectComposer>
  );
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

export default function Scene() {
  const scene = useBench((s) => s.scene);
  const sceneVersion = useBench((s) => s.sceneVersion);
  const quality = useSettings((s) => s.quality);
  return (
    <Canvas
      shadows
      dpr={quality === "low" ? 1 : [1, 1.75]}
      camera={{ position: VIEW_PRESETS.iso.pos, fov: 38, near: 0.01, far: 90 }}
      gl={{ antialias: quality === "low", powerPreference: "high-performance", preserveDrawingBuffer: false }}
      onCreated={({ gl, camera }) => {
        gl.toneMapping = THREE.AgXToneMapping;
        camera.layers.enable(1);
      }}
      style={{ position: "absolute", inset: 0 }}
    >
      <RendererSetup />
      <PerformanceMonitor />
      <color attach="background" args={["#0d0d0c"]} />
      <Suspense fallback={null}>
        <Environment files="/hdri/university_workshop_2k.hdr" environmentIntensity={0.55} />
      </Suspense>
      <MujocoRoot>
        <Suspense fallback={null}>
          <Venue />
          {scene && <Bench scene={scene} />}
          {scene && (
            <group key={`scene-${sceneVersion}`}>
              <Instruments scene={scene} />
              <BoardOnFixture scene={scene} />
              <Robots scene={scene} />
              <Cables scene={scene} />
              <Overlays scene={scene} />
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
