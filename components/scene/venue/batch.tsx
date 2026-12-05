"use client";
// Cheap geometry for the venue: thousands of boxes / cylinders in a handful of instanced meshes.
import { useLayoutEffect, useMemo, useRef } from "react";
import * as THREE from "three";
import type { V3 } from "./anchor";

export type Kind = "matte" | "metal" | "gloss" | "glow";
type Shape = "box" | "cyl" | "cone" | "seat" | "carBody" | "carWindows" | "contact";
interface Item {
  m: THREE.Matrix4;
  c: string;
}
const d2r = (d: number) => (d * Math.PI) / 180;
const _q = new THREE.Quaternion();
const _e = new THREE.Euler();
const _a = new THREE.Vector3();
const _b = new THREE.Vector3();
const UPY = new THREE.Vector3(0, 1, 0);

export class Batch {
  items: Record<string, Item[]> = {};
  private stack: THREE.Matrix4[] = [new THREE.Matrix4()];
  private get top() {
    return this.stack[this.stack.length - 1];
  }
  private push(shape: Shape, kind: Kind, local: THREE.Matrix4, c: string) {
    (this.items[`${shape}:${kind}`] ??= []).push({ m: this.top.clone().multiply(local), c });
  }
  /** Run fn in a local frame (position + yaw in degrees about z). */
  at(p: V3, yawDeg: number, fn: () => void) {
    const m = new THREE.Matrix4().compose(new THREE.Vector3(...p), _q.setFromEuler(_e.set(0, 0, d2r(yawDeg))).clone(), new THREE.Vector3(1, 1, 1));
    this.stack.push(this.top.clone().multiply(m));
    fn();
    this.stack.pop();
  }
  /** Box: centre p, size s, optional euler r (degrees, XYZ). */
  box(kind: Kind, p: V3, s: V3, c: string, r?: V3) {
    const q = r ? _q.setFromEuler(_e.set(d2r(r[0]), d2r(r[1]), d2r(r[2]))).clone() : new THREE.Quaternion();
    this.push("box", kind, new THREE.Matrix4().compose(new THREE.Vector3(...p), q, new THREE.Vector3(...s)), c);
  }
  /** Cylinder between two points (unit cylinder is along Y). */
  rod(kind: Kind, a: V3, b: V3, radius: number, c: string, shape: Shape = "cyl") {
    _a.set(...a);
    _b.set(...b);
    const dir = _b.clone().sub(_a);
    const len = dir.length();
    const q = new THREE.Quaternion().setFromUnitVectors(UPY, dir.normalize());
    const mid = _a.clone().add(_b).multiplyScalar(0.5);
    this.push(shape, kind, new THREE.Matrix4().compose(mid, q, new THREE.Vector3(radius, len, radius)), c);
  }
  /** Square bar between two points. */
  bar(kind: Kind, a: V3, b: V3, w: number, c: string, d = w) {
    _a.set(...a);
    _b.set(...b);
    const dir = _b.clone().sub(_a);
    const len = dir.length();
    const q = new THREE.Quaternion().setFromUnitVectors(UPY, dir.normalize());
    const mid = _a.clone().add(_b).multiplyScalar(0.5);
    this.push("box", kind, new THREE.Matrix4().compose(mid, q, new THREE.Vector3(w, len, d)), c);
  }
  /** Cone / lamp shade standing along z: tip radius = 0.35 * r at the top. */
  cone(kind: Kind, p: V3, r: number, h: number, c: string) {
    this.rod(kind, [p[0], p[1], p[2] - h / 2], [p[0], p[1], p[2] + h / 2], r, c, "cone");
  }
  seat(c: string) {
    this.push("seat", "matte", new THREE.Matrix4(), c);
  }
  car(c: string) {
    this.push("carBody", "gloss", new THREE.Matrix4(), c);
    this.push("carWindows", "gloss", new THREE.Matrix4(), "#293438");
  }
  contact(p: V3, width: number, depth: number) {
    const m = new THREE.Matrix4().makeScale(width, depth, 1).setPosition(p[0], p[1], p[2] + 0.0015);
    this.push("contact", "matte", m, "#352b22");
  }
  count() {
    return Object.values(this.items).reduce((n, l) => n + l.length, 0);
  }
}

/** Moulded seat, from the front lip to the rolled top of the backrest. */
function seatGeometry() {
  const profile = [
    [-0.245, 0.435, 0.18], [-0.22, 0.453, 0.215], [-0.08, 0.445, 0.214],
    [0.07, 0.439, 0.199], [0.13, 0.454, 0.188], [0.163, 0.51, 0.183],
    [0.192, 0.65, 0.188], [0.226, 0.813, 0.195], [0.231, 0.836, 0.177],
  ];
  const g = new THREE.PlaneGeometry(1, 1, 12, profile.length - 1);
  const pos = g.attributes.position;
  for (const [i, [y, z, width]] of profile.entries()) {
    for (let j = 0; j <= 12; j++) {
      const u = j / 6 - 1;
      const edge = u * u;
      pos.setXYZ(i * 13 + j, u * width, y - 0.026 * edge, z + (i > 6 ? -0.024 : 0.016) * edge);
    }
  }
  g.computeVertexNormals();
  return g;
}

function carProfile(points: [number, number][], width: number, bevel: number) {
  const outline = new THREE.Shape(points.map(([x, z]) => new THREE.Vector2(x, z)));
  return new THREE.ExtrudeGeometry(outline, { depth: width, bevelSegments: 2, bevelSize: bevel, bevelThickness: bevel })
    .translate(0, 0, -width / 2)
    .rotateX(Math.PI / 2);
}

function contactMaterial() {
  const size = 32;
  const data = new Uint8Array(size * size * 4);
  for (let y = 0; y < size; y++) for (let x = 0; x < size; x++) {
    const i = (y * size + x) * 4;
    const r = Math.hypot((x + 0.5) * 2 / size - 1, (y + 0.5) * 2 / size - 1);
    data.set([255, 255, 255, Math.round(68 * Math.max(0, 1 - r * r) ** 2)], i);
  }
  const map = new THREE.DataTexture(data, size, size);
  map.magFilter = map.minFilter = THREE.LinearFilter;
  map.needsUpdate = true;
  return new THREE.MeshBasicMaterial({ map, transparent: true, depthWrite: false });
}

const GEO: Record<Shape, () => THREE.BufferGeometry> = {
  box: () => new THREE.BoxGeometry(1, 1, 1),
  cyl: () => new THREE.CylinderGeometry(1, 1, 1, 14, 1),
  cone: () => new THREE.CylinderGeometry(0.35, 1, 1, 14, 1, true),
  seat: seatGeometry,
  carBody: () => carProfile([[-2.08, 0.21], [2.05, 0.21], [2.1, 0.48], [1.81, 0.65], [0.95, 0.76], [-1.76, 0.79], [-2.05, 0.66]], 1.63, 0.065),
  carWindows: () => carProfile([[-1.71, 0.75], [0.99, 0.72], [0.13, 1.26], [-0.39, 1.32], [-1.32, 1.28]], 1.46, 0.05),
  contact: () => new THREE.PlaneGeometry(1, 1),
};
const MAT: Record<Kind, () => THREE.Material> = {
  matte: () => new THREE.MeshStandardMaterial({ roughness: 0.82, metalness: 0 }),
  metal: () => new THREE.MeshStandardMaterial({ roughness: 0.36, metalness: 0.8 }),
  gloss: () => new THREE.MeshStandardMaterial({ roughness: 0.22, metalness: 0.15 }),
  glow: () => new THREE.MeshBasicMaterial({ color: new THREE.Color(2.6, 2.5, 2.3) }), // > 1: blooms with the composer
};

function Inst({ shape, kind, list }: { shape: Shape; kind: Kind; list: Item[] }) {
  const ref = useRef<THREE.InstancedMesh>(null);
  const geo = useMemo(() => GEO[shape](), [shape]);
  const mat = useMemo(() => {
    if (shape === "contact") return contactMaterial();
    const m = MAT[kind]();
    if (shape === "cone" || shape === "seat") m.side = THREE.DoubleSide;
    return m;
  }, [kind, shape]);
  useLayoutEffect(() => {
    const mesh = ref.current;
    if (!mesh) return;
    const col = new THREE.Color();
    list.forEach((it, i) => {
      mesh.setMatrixAt(i, it.m);
      mesh.setColorAt(i, col.set(it.c));
    });
    mesh.instanceMatrix.needsUpdate = true;
    if (mesh.instanceColor) mesh.instanceColor.needsUpdate = true;
    mesh.computeBoundingSphere();
    mesh.computeBoundingBox();
  }, [list]);
  return <instancedMesh ref={ref} args={[geo, mat, list.length]} castShadow={false} receiveShadow={false} />;
}

export function BatchMeshes({ batch }: { batch: Batch }) {
  return (
    <>
      {Object.entries(batch.items).map(([key, list]) => {
        const [shape, kind] = key.split(":") as [Shape, Kind];
        return <Inst key={key} shape={shape} kind={kind} list={list} />;
      })}
    </>
  );
}
