"use client";
// The real place as the background of the twin: KIT maker space (event room, double-height hall with mezzanine,
// maker space with the electronics benches). Stylised and compressed, built from photos (public/venue/*.jpg).
// Lives in the MuJoCo frame (z up). The whole building moves so that the bench (world origin) stands at the anchor.
import { useTexture } from "@react-three/drei";
import { useMemo } from "react";
import * as THREE from "three";
import { useBench } from "@/lib/store";
import {
  anchorFor,
  anchorTransform,
  useVenue,
  X_E,
  X_ER,
  X_W,
  Y_BRICK,
  Y_EDGE,
  Y_ERN,
  Y_S,
  ZC,
  ZCE,
  ZG,
  ZU,
  type V3,
} from "./anchor";
import { BatchMeshes } from "./batch";
import { BANNER, BRICK_WINDOWS, buildVenue, DISPLAYS, ER_OPEN_Y, TIER_X, TIERS, WIN } from "./build";
import { bannerTexture, meshTexture, slideTexture, streetTexture, windowTexture } from "./textures";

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
  });
  return useMemo(() => {
    for (const [k, t] of Object.entries(tx)) {
      t.wrapS = t.wrapT = THREE.RepeatWrapping;
      t.anisotropy = 8;
      if (!k.endsWith("N") && !k.endsWith("R")) t.colorSpace = THREE.SRGBColorSpace;
    }
    const street = streetTexture();
    street.wrapS = THREE.RepeatWrapping;
    const mesh = meshTexture();
    const std = (o: THREE.MeshStandardMaterialParameters) => new THREE.MeshStandardMaterial(o);
    const win = windowTexture();
    return {
      parquet: std({ map: tx.parquet, normalMap: tx.parquetN, roughnessMap: tx.parquetR, roughness: 0.75, envMapIntensity: 0.6 }),
      brick: std({ map: yellowBrick(tx.brick), normalMap: tx.brickN, roughness: 0.9 }),
      concrete: std({ map: tx.concrete, normalMap: tx.concreteN, roughness: 0.95, color: "#cfccc6" }),
      ceiling: std({ map: tx.concrete, roughness: 1, color: "#8d8b87" }),
      white: std({ color: "#eceae4", roughness: 0.92 }),
      asphalt: std({ color: "#585b5f", roughness: 1 }),
      glass: std({ color: "#a9c0c9", transparent: true, opacity: 0.14, roughness: 0.04, metalness: 0.3, depthWrite: false, side: THREE.DoubleSide }),
      darkGlass: std({ map: win, emissiveMap: win, emissive: "#ffffff", emissiveIntensity: 0.55, roughness: 0.08, metalness: 0.55, envMapIntensity: 1.0 }),
      street: new THREE.MeshBasicMaterial({ map: street, fog: false, color: new THREE.Color(0.9, 0.9, 0.9) }),
      mesh: std({ map: mesh, transparent: true, alphaTest: 0.3, side: THREE.DoubleSide, roughness: 0.4, metalness: 0.7 }),
      banner: new THREE.MeshBasicMaterial({ map: bannerTexture(), color: new THREE.Color(0.92, 0.92, 0.92) }),
      slides: { title: new THREE.MeshBasicMaterial({ map: slideTexture("title") }), track: new THREE.MeshBasicMaterial({ map: slideTexture("track"), color: new THREE.Color(0.95, 0.95, 0.95) }) },
    };
  }, [tx]);
}

const PARQ: [number, number] = [2.0, 2.0];
const BRICK: [number, number] = [1.75, 1.5];
const CONC: [number, number] = [2.4, 2.4];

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
      <Surf face="up" p={[(X_ER + X_E) / 2, (Y_S + Y_BRICK) / 2, ZU]} size={[X_E - X_ER, Y_BRICK - Y_S]} mat={m.parquet} tile={PARQ} />
      <Surf face="S" p={[midX, Y_BRICK, ZU + Hup / 2]} size={[X_E - X_W, Hup]} mat={m.brick} tile={BRICK} receive />
      {BRICK_WINDOWS.map((x) => (
        <Surf key={x} face="S" p={[x, Y_BRICK - 0.012, (WIN.z0 + WIN.z1) / 2]} size={[WIN.w, WIN.z1 - WIN.z0]} mat={m.darkGlass} />
      ))}
      <Surf face="down" p={[midX, (Y_S + Y_BRICK) / 2, ZC]} size={[X_E - X_W, Y_BRICK - Y_S]} mat={m.ceiling} tile={CONC} />
      <Surf face="E" p={[X_W, (Y_S + Y_BRICK) / 2, (ZG + ZC) / 2]} size={[Y_BRICK - Y_S, ZC - ZG]} mat={m.concrete} tile={CONC} />
      {/* railing mesh */}
      <Surf face="S" p={[(X_W + X_ER) / 2, Y_EDGE + 0.06, ZU + 0.6]} size={[X_ER - X_W - 0.3, 0.98]} mat={m.mesh} tile={[0.3, 0.3]} />
      <Surf face="W" p={[X_ER - 0.06, (Y_S + Y_EDGE) / 2, ZU + 0.6]} size={[Y_EDGE - Y_S - 0.3, 0.98]} mat={m.mesh} tile={[0.3, 0.3]} />

      {/* ---------------- facades: glass + the street outside ---------------- */}
      <Surf face="N" p={[midX, Y_S, (ZG + ZC) / 2]} size={[X_E - X_W, ZC - ZG]} mat={m.glass} tile={[1, 1]} />
      <Surf face="W" p={[X_E, (Y_S + Y_BRICK) / 2, (ZG + ZC) / 2]} size={[Y_BRICK - Y_S, ZC - ZG]} mat={m.glass} />
      <Surf face="N" p={[midX + 2, Y_S - 5, ZG - 2.6 + 4.75]} size={[X_E - X_W + 14, 9.5]} mat={m.street} tile={[30.4, 9.5]} />
      <Surf face="W" p={[X_E + 5, (Y_S + Y_BRICK) / 2 - 1.5, ZG - 2.6 + 4.75]} size={[Y_BRICK - Y_S + 14, 9.5]} mat={m.street} tile={[30.4, 9.5]} />
      <Surf face="up" p={[midX + 2, Y_S - 2.5, ZG - 0.06]} size={[X_E - X_W + 14, 5.2]} mat={m.asphalt} />
      <Surf face="up" p={[X_E + 2.5, (Y_S + Y_BRICK) / 2, ZG - 0.06]} size={[5.2, Y_BRICK - Y_S + 4]} mat={m.asphalt} />

      {/* ---------------- hall / Luftraum ---------------- */}
      <Surf face="up" p={[(X_W + X_ER) / 2, (Y_S + Y_EDGE) / 2, ZG]} size={[X_ER - X_W, Y_EDGE - Y_S]} mat={m.parquet} tile={PARQ} />
      <Surf face="S" p={[(X_W + X_ER) / 2, Y_EDGE - 0.04, (ZG + ZU - 0.38) / 2]} size={[X_ER - X_W, ZU - 0.38 - ZG]} mat={m.darkGlass} tile={[2.75, ZU - 0.38 - ZG]} />

      {/* ---------------- event room ---------------- */}
      <Surf face="up" p={[(X_ER + X_E) / 2, (Y_S + Y_ERN) / 2, ZG]} size={[X_E - X_ER, Y_ERN - Y_S]} mat={m.parquet} tile={PARQ} receive />
      {TIERS.map((t) => (
        <Surf key={t.h} face="up" p={[(TIER_X[0] + TIER_X[1]) / 2, (t.y0 + t.y1) / 2, ZG + t.h]} size={[TIER_X[1] - TIER_X[0], t.y1 - t.y0]} mat={m.parquet} tile={PARQ} />
      ))}
      <Surf face="down" p={[(X_ER + X_E) / 2, (Y_S + Y_ERN) / 2, ZCE]} size={[X_E - X_ER, Y_ERN - Y_S]} mat={m.ceiling} tile={CONC} />
      <Surf face="S" p={[(X_ER + X_E) / 2, Y_ERN, (ZG + ZCE) / 2]} size={[X_E - X_ER, ZCE - ZG]} mat={m.white} />
      <Surf face="E" p={[X_ER + 0.16, (ER_OPEN_Y + Y_ERN) / 2, (ZG + ZCE) / 2]} size={[Y_ERN - ER_OPEN_Y, ZCE - ZG]} mat={m.white} />
      {DISPLAYS.map((d) => (
        <Surf key={d.variant} face="N" p={[d.p[0], d.p[1] - 0.016, ZG + 1.62]} size={[1.62, 0.9]} mat={m.slides[d.variant]} />
      ))}
      <Surf face="N" p={[BANNER[0], BANNER[1], ZG + 1.06]} size={[0.85, 2.0]} mat={m.banner} />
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
      </group>
      {/* key light with shadows on the bench (stays with the bench, not with the building) */}
      <directionalLight
        position={[-0.9, -1.1, 2.4]}
        intensity={1.35}
        color="#fff4e6"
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
      <hemisphereLight args={["#f4f1ea", "#4a4036", 0.55]} position={[0, 0, 1]} />
    </group>
  );
}
