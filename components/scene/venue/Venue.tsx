"use client";
// The real place as the background of the twin: KIT maker space (event room, double-height hall with mezzanine,
// maker space with the electronics benches). Stylised and compressed, built from photos (public/venue/*.jpg).
// Lives in the MuJoCo frame (z up). The whole building moves so that the bench (world origin) stands at the anchor.
import { useTexture } from "@react-three/drei";
import { useMemo } from "react";
import * as THREE from "three";
import { useBench } from "@/lib/store";
import {
  ANCHORS,
  anchorFor,
  anchorTransform,
  EVENT_STAGE_Z,
  useVenue,
  VESTIBULE_X,
  VESTIBULE_Y,
  X_E,
  X_ER,
  X_W,
  Y_BRICK,
  Y_EDGE,
  Y_ERN,
  Y_S,
  ZC,
  ZG,
  ZU,
  type V3,
} from "./anchor";
import { BatchMeshes } from "./batch";
import { BANNER, BRICK_WINDOWS, buildVenue, DEMO_DECK_X, DEMO_DECK_Y, eventDeck, STREET_FACADES_Y, STREET_Z, VESTIBULE_S, WIN } from "./build";
import { bannerTexture, entranceMatTexture, meshTexture, windowTexture } from "./textures";

type Face = "up" | "down" | "S" | "N" | "E" | "W"; // where the surface looks: S = -y, N = +y, E = +x, W = -x
const ROT: Record<Face, V3> = {
  up: [0, 0, 0],
  down: [Math.PI, 0, 0],
  S: [Math.PI / 2, 0, 0],
  N: [Math.PI / 2, Math.PI, 0],
  E: [Math.PI / 2, Math.PI / 2, 0],
  W: [Math.PI / 2, -Math.PI / 2, 0],
};

/** Flat rectangle with world-scale tiling (uv scaled, so materials are shared). */
function Surf({ face, p, size, mat, tile = size, receive = false }: { face: Face; p: V3; size: [number, number]; mat: THREE.Material; tile?: [number, number]; receive?: boolean }) {
  const geo = useMemo(() => {
    const g = new THREE.PlaneGeometry(size[0], size[1]);
    const uv = g.attributes.uv as THREE.BufferAttribute;
    for (let i = 0; i < uv.count; i++) uv.setXY(i, uv.getX(i) * (size[0] / tile[0]), uv.getY(i) * (size[1] / tile[1]));
    return g;
  }, [size[0], size[1], tile[0], tile[1]]); // eslint-disable-line react-hooks/exhaustive-deps
  return <mesh geometry={geo} material={mat} position={p} rotation={ROT[face]} receiveShadow={receive} />;
}

/** Recolour the (red) brick texture to the yellow brick of the building. */
function yellowBrick(src: THREE.Texture) {
  const img = src.image as HTMLImageElement;
  const cv = document.createElement("canvas");
  cv.width = img.width;
  cv.height = img.height;
  const c = cv.getContext("2d")!;
  c.drawImage(img, 0, 0);
  c.globalCompositeOperation = "color";
  c.fillStyle = "#cfa94e";
  c.fillRect(0, 0, cv.width, cv.height);
  c.globalCompositeOperation = "screen";
  c.fillStyle = "rgba(120,105,70,0.55)";
  c.fillRect(0, 0, cv.width, cv.height);
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  t.anisotropy = 8;
  return t;
}

function useMaterials() {
  const tx = useTexture({
    parquet: "/textures/rectangular_parquet_diff_1k.jpg",
    parquetN: "/textures/rectangular_parquet_nor_gl_1k.jpg",
    parquetR: "/textures/rectangular_parquet_rough_1k.jpg",
    brick: "/textures/brick_wall_10_diff_1k.jpg",
    brickN: "/textures/brick_wall_10_nor_gl_1k.jpg",
    concrete: "/textures/concrete_wall_001_diff_1k.jpg",
    concreteN: "/textures/concrete_wall_001_nor_gl_1k.jpg",
    pinkFacade: "/venue/ka-street-pink.webp",
    whiteFacade: "/venue/ka-street-white.webp",
  });
  return useMemo(() => {
    for (const [k, t] of Object.entries(tx)) {
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.anisotropy = 8;
      if (!k.endsWith("N") && !k.endsWith("R")) t.colorSpace = THREE.SRGBColorSpace;
    }
    const mesh = meshTexture();
    const std = (o: THREE.MeshStandardMaterialParameters) => new THREE.MeshStandardMaterial(o);
    const win = windowTexture();
    return {
      parquet: std({ map: tx.parquet, normalMap: tx.parquetN, normalScale: new THREE.Vector2(0.35, 0.35), roughnessMap: tx.parquetR, color: new THREE.Color(1.48, 1.39, 1.28), roughness: 0.8, envMapIntensity: 0.6 }),
      brick: std({ map: yellowBrick(tx.brick), normalMap: tx.brickN, roughness: 0.9 }),
      concrete: std({ map: tx.concrete, normalMap: tx.concreteN, roughness: 0.95, color: "#cfccc6" }),
      hallWall: std({ map: tx.concrete, normalMap: tx.concreteN, roughness: 0.95, color: "#ffffff", emissive: "#4a4844" }), // window wall in the hall faces away from the lights
      ceiling: std({ map: tx.concrete, roughness: 1, color: "#8d8b87" }),
      white: std({ color: "#eceae4", roughness: 0.92, normalMap: tx.concreteN, normalScale: new THREE.Vector2(0.14, 0.14) }),
      glass: std({ color: "#afc0c4", transparent: true, opacity: 0.10, roughness: 0.08, metalness: 0.15, depthWrite: false, side: THREE.DoubleSide }),
      darkGlass: std({ map: win, emissiveMap: win, emissive: "#ffffff", emissiveIntensity: 0.55, roughness: 0.08, metalness: 0.55, envMapIntensity: 1.0 }),
      sky: new THREE.MeshBasicMaterial({ color: "#c5d0da", toneMapped: false }),
      facade: [tx.pinkFacade, tx.whiteFacade].map((map) => new THREE.MeshBasicMaterial({ map, color: new THREE.Color(0.91, 0.93, 0.93) })),
      mesh: std({ map: mesh, transparent: true, alphaTest: 0.3, side: THREE.DoubleSide, roughness: 0.4, metalness: 0.7 }),
      banner: new THREE.MeshBasicMaterial({ map: bannerTexture(), color: new THREE.Color(0.92, 0.92, 0.92) }),
      entranceMat: std({ map: entranceMatTexture(), roughness: 0.93 }),
    };
  }, [tx]);
}

const PARQ: [number, number] = [1.50, 1.50];
const BRICK: [number, number] = [1.75, 1.5];
const CONC: [number, number] = [2.4, 2.4];
const DECK = eventDeck();
const HALL_N = Y_EDGE + 3; // back wall of the glazed rooms under the mezzanine
const STREET_X = [-24, -16, -8, 0, 8, 16, 24, 32];

function Building() {
  const m = useMaterials();
  const batch = useMemo(buildVenue, []);
  const midX = (X_W + X_E) / 2;
  const Hup = ZC - ZU;
  return (
    <group>
      <BatchMeshes batch={batch} />

      {/* ---------------- maker space (upper floor) ---------------- */}
      <Surf face="up" p={[(X_W + X_ER) / 2, (Y_EDGE + Y_BRICK) / 2, ZU]} size={[X_ER - X_W, Y_BRICK - Y_EDGE]} mat={m.parquet} tile={PARQ} receive />
      <Surf face="up" p={[(X_ER + X_E) / 2, (Y_ERN + Y_BRICK) / 2, ZU]} size={[X_E - X_ER, Y_BRICK - Y_ERN]} mat={m.parquet} tile={PARQ} receive />
      <Surf face="up" p={[(DEMO_DECK_X + X_ER) / 2, (DEMO_DECK_Y + Y_EDGE) / 2, ZU]} size={[X_ER - DEMO_DECK_X, Y_EDGE - DEMO_DECK_Y]} mat={m.parquet} tile={PARQ} />
      <Surf face="S" p={[midX, Y_BRICK, ZU + Hup / 2]} size={[X_E - X_W, Hup]} mat={m.brick} tile={BRICK} receive />
      {BRICK_WINDOWS.map((x) => (
        <Surf key={x} face="S" p={[x, Y_BRICK - 0.012, (WIN.z0 + WIN.z1) / 2]} size={[WIN.w, WIN.z1 - WIN.z0]} mat={m.darkGlass} />
      ))}
      <Surf face="down" p={[midX, (Y_S + Y_BRICK) / 2, ZC]} size={[X_E - X_W, Y_BRICK - Y_S]} mat={m.ceiling} tile={CONC} />
      <Surf face="E" p={[X_W, (Y_S + Y_BRICK) / 2, (ZG + ZC) / 2]} size={[Y_BRICK - Y_S, ZC - ZG]} mat={m.concrete} tile={CONC} />
      {/* railing mesh */}
      <Surf face="S" p={[(X_W + DEMO_DECK_X) / 2, Y_EDGE + 0.06, ZU + 0.6]} size={[DEMO_DECK_X - X_W - 0.25, 0.98]} mat={m.mesh} tile={[0.28, 0.23]} />
      <Surf face="S" p={[(DEMO_DECK_X + X_ER) / 2, DEMO_DECK_Y + 0.06, ZU + 0.6]} size={[X_ER - DEMO_DECK_X - 0.1, 0.98]} mat={m.mesh} tile={[0.28, 0.23]} />
      <Surf face="W" p={[DEMO_DECK_X + 0.06, (DEMO_DECK_Y + Y_EDGE) / 2, ZU + 0.6]} size={[Y_EDGE - DEMO_DECK_Y, 0.98]} mat={m.mesh} tile={[0.28, 0.23]} />

      {/* ---------------- facades: glass + the street outside ---------------- */}
      <Surf face="N" p={[midX, Y_S, (ZG + ZC) / 2]} size={[X_E - X_W, ZC - ZG]} mat={m.glass} tile={[1, 1]} />
      <Surf face="W" p={[X_E, (Y_S + Y_BRICK) / 2, (ZG + ZC) / 2]} size={[Y_BRICK - Y_S, ZC - ZG]} mat={m.glass} />
      {STREET_X.map((x, i) => (
        <group key={x}>
          <Surf face="N" p={[x, STREET_FACADES_Y, STREET_Z + 1.88]} size={[8, 3.76]} mat={m.facade[i % 2]} tile={[i % 2 ? 2 : 4, 3.76]} />
          <Surf face="N" p={[x, STREET_FACADES_Y, STREET_Z + 5.28]} size={[8, 3.04]} mat={m.facade[1 - i % 2]} tile={[2.67, 3.04]} />
        </group>
      ))}
      <Surf face="N" p={[midX, STREET_FACADES_Y - 9, 7]} size={[100, 25]} mat={m.sky} />
      <Surf face="W" p={[X_E + 14, -4.5, 6]} size={[44, 21]} mat={m.sky} />

      {/* ---------------- hall / Luftraum + the glazed rooms under the mezzanine ---------------- */}
      <Surf face="N" p={[(X_W + X_ER) / 2, Y_S + 0.152, (ZG + EVENT_STAGE_Z) / 2]} size={[X_ER - X_W, EVENT_STAGE_Z - ZG]} mat={m.hallWall} tile={CONC} receive />
      <Surf face="up" p={[(X_W + X_ER) / 2, (Y_S + HALL_N) / 2, ZG]} size={[X_ER - X_W, HALL_N - Y_S]} mat={m.parquet} tile={PARQ} receive />
      <Surf face="S" p={[(X_W + DEMO_DECK_X) / 2, Y_EDGE - 0.03, (ZG + ZG + 2.05) / 2]} size={[DEMO_DECK_X - X_W, 2.05]} mat={m.glass} />
      <Surf face="W" p={[DEMO_DECK_X - 0.03, (DEMO_DECK_Y + Y_EDGE) / 2, (ZG + ZG + 2.05) / 2]} size={[Y_EDGE - DEMO_DECK_Y, 2.05]} mat={m.glass} />
      <Surf face="S" p={[(DEMO_DECK_X + X_ER) / 2, DEMO_DECK_Y - 0.03, (ZG + ZG + 2.05) / 2]} size={[X_ER - DEMO_DECK_X, 2.05]} mat={m.glass} />
      <Surf face="down" p={[(X_W + X_ER) / 2, (Y_EDGE + HALL_N) / 2, ZU - 0.38]} size={[X_ER - X_W, HALL_N - Y_EDGE]} mat={m.white} tile={CONC} />
      <Surf face="down" p={[(DEMO_DECK_X + X_ER) / 2, (DEMO_DECK_Y + Y_EDGE) / 2, ZU - 0.38]} size={[X_ER - DEMO_DECK_X, Y_EDGE - DEMO_DECK_Y]} mat={m.white} tile={CONC} />
      <Surf face="S" p={[(X_W + X_ER) / 2, HALL_N, (ZG + ZU - 0.38) / 2]} size={[X_ER - X_W, ZU - 0.38 - ZG]} mat={m.white} tile={CONC} />
      <Surf face="W" p={[X_ER, (DEMO_DECK_Y + HALL_N) / 2, (ZG + ZU - 0.38) / 2]} size={[HALL_N - DEMO_DECK_Y, ZU - 0.38 - ZG]} mat={m.white} tile={CONC} />
      <Surf face="W" p={[X_ER, (Y_S + DEMO_DECK_Y) / 2, (ZG + EVENT_STAGE_Z) / 2]} size={[DEMO_DECK_Y - Y_S, EVENT_STAGE_Z - ZG]} mat={m.concrete} tile={CONC} />

      {/* ---------------- event room ---------------- */}
      {DECK.map(({ x0, x1, y0, y1, z }) => (
        <Surf key={`${x0}:${y0}`} face="up" p={[(x0 + x1) / 2, (y0 + y1) / 2, z]} size={[x1 - x0, y1 - y0]} mat={m.parquet} tile={PARQ} receive />
      ))}
      <Surf face="S" p={[(X_ER + X_E) / 2, Y_ERN, (ZU + ZC) / 2]} size={[X_E - X_ER, ZC - ZU]} mat={m.white} tile={CONC} />
      <Surf face="N" p={[(X_ER + X_E) / 2, Y_ERN, (ZU + ZC) / 2]} size={[X_E - X_ER, ZC - ZU]} mat={m.white} tile={CONC} />
      <Surf face="E" p={[X_ER, (Y_S + VESTIBULE_S) / 2, (EVENT_STAGE_Z + 0.4 + ZC - 0.37) / 2]} size={[VESTIBULE_S - Y_S, ZC - 0.77 - EVENT_STAGE_Z]} mat={m.glass} />
      <Surf face="E" p={[BANNER[0] + 0.017, BANNER[1], ZU + 1.46]} size={[0.41, 2.72]} mat={m.banner} />
      <Surf face="up" p={[(VESTIBULE_X + X_ER) / 2, VESTIBULE_Y, ZU + 0.003]} size={[X_ER - VESTIBULE_X, Y_ERN - VESTIBULE_S]} mat={m.entranceMat} tile={[0.73, 0.72]} />
      <Surf face="S" p={[(VESTIBULE_X + X_ER) / 2, Y_ERN, (ZU + ZC) / 2]} size={[X_ER - VESTIBULE_X, ZC - ZU]} mat={m.brick} tile={BRICK} />
      <Surf face="N" p={[(VESTIBULE_X + X_ER) / 2, VESTIBULE_S, ZU + 1.17]} size={[X_ER - VESTIBULE_X, 2.27]} mat={m.glass} />
      <Surf face="S" p={[X_ER - 0.34, VESTIBULE_S + 0.072, ZU + 1.14]} size={[0.62, 2.1]} mat={m.glass} />
      <Surf face="S" p={[VESTIBULE_X + 0.34, Y_ERN - 0.072, ZU + 1.14]} size={[0.62, 2.1]} mat={m.glass} />
      <Surf face="E" p={[4.64, -7.68, ZU + 0.95]} size={[1.2, 1.49]} mat={m.glass} />
    </group>
  );
}

/** Easter egg: framed team photo (hackathon, 2026-12-06) on the team-room partition, right of the TV. */
function TeamPhoto() {
  const map = useTexture("/venue/team_photo.jpg");
  map.colorSpace = THREE.SRGBColorSpace;
  map.anisotropy = 8;
  const [ax, ay] = ANCHORS.teamroom.at;
  const W = 0.56, H = 0.42; // 4:3 print
  const p: V3 = [ax + 1.45, ay + 0.958, ZU + 1.3]; // panel front face at local y = 0.96
  return (
    <group position={p}>
      {/* black frame + white passe-partout, photo in front */}
      <mesh position={[0, 0.006, 0]}>
        <boxGeometry args={[W + 0.09, 0.012, H + 0.09]} />
        <meshStandardMaterial color="#141414" roughness={0.5} />
      </mesh>
      <mesh position={[0, -0.0005, 0]} rotation={ROT.S}>
        <planeGeometry args={[W + 0.05, H + 0.05]} />
        <meshStandardMaterial color="#f1efe9" roughness={0.9} />
      </mesh>
      <mesh position={[0, -0.001, 0]} rotation={ROT.S}>
        <planeGeometry args={[W, H]} />
        <meshStandardMaterial map={map} roughness={0.35} />
      </mesh>
    </group>
  );
}

export function Venue() {
  const benchId = useBench((s) => s.scene?.bench?.id);
  const override = useVenue((s) => s.override);
  const t = anchorTransform(anchorFor(benchId, override));
  return (
    <group>
      <group position={t.position} rotation={t.rotation} ref={(g) => void (g && Object.assign((window as unknown as { __venue: object }).__venue, { group: g }))}>
        <Building />
        <TeamPhoto />
      </group>
      {/* key light with shadows on the bench (stays with the bench, not with the building) */}
      <directionalLight
        position={[-0.9, -1.1, 2.4]}
        intensity={1.7}
        color="#fff5ed"
        castShadow
        shadow-mapSize={[2048, 2048]}
        shadow-bias={-0.0002}
        shadow-normalBias={0.015}
        shadow-camera-left={-1.1}
        shadow-camera-right={1.1}
        shadow-camera-top={1.1}
        shadow-camera-bottom={-1.1}
        shadow-camera-near={0.5}
        shadow-camera-far={6}
      />
      <directionalLight position={[0.7, -5.8, 1.4]} intensity={0.65} color="#dce8f4" />
      <hemisphereLight args={["#f3f5f6", "#7d6e5e", 0.35]} position={[0, 0, 1]} />
    </group>
  );
}
