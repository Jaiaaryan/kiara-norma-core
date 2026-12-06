"use client";
// Drop-in for drei's RoundedBox with the geometry cached by its parameters. drei rebuilds it and recomputes creased
// normals on every mount (~250 ms per presentation board swap, the scene remounts then).
import { forwardRef, useMemo } from "react";
import type { ThreeElements } from "@react-three/fiber";
import * as THREE from "three";
import { toCreasedNormals } from "three-stdlib";

const eps = 0.00001;
const cache = new Map<string, THREE.BufferGeometry>();

function roundedBoxGeometry(w: number, h: number, d: number, radius: number, smoothness: number, bevelSegments: number, steps: number, crease: number) {
  const key = [w, h, d, radius, smoothness, bevelSegments, steps, crease].join("|");
  let g = cache.get(key);
  if (!g) {
    const r = radius - eps;
    const shape = new THREE.Shape();
    shape.absarc(eps, eps, eps, -Math.PI / 2, -Math.PI, true);
    shape.absarc(eps, h - r * 2, eps, Math.PI, Math.PI / 2, true);
    shape.absarc(w - r * 2, h - r * 2, eps, Math.PI / 2, 0, true);
    shape.absarc(w - r * 2, eps, eps, 0, -Math.PI / 2, true);
    const e = new THREE.ExtrudeGeometry(shape, {
      depth: d - radius * 2,
      bevelEnabled: true,
      bevelSegments: bevelSegments * 2,
      steps,
      bevelSize: radius - eps,
      bevelThickness: radius,
      curveSegments: smoothness,
    });
    e.center();
    g = toCreasedNormals(e, crease);
    cache.set(key, g);
  }
  return g;
}

type Props = Omit<ThreeElements["mesh"], "args"> & {
  args?: [number?, number?, number?];
  radius?: number;
  smoothness?: number;
  bevelSegments?: number;
  steps?: number;
  creaseAngle?: number;
};

export const RoundedBox = forwardRef<THREE.Mesh, Props>(function RoundedBox(
  { args: [width = 1, height = 1, depth = 1] = [], radius = 0.05, smoothness = 4, bevelSegments = 4, steps = 1, creaseAngle = 0.4, children, ...rest },
  ref,
) {
  const geo = useMemo(
    () => roundedBoxGeometry(width, height, depth, radius, smoothness, bevelSegments, steps, creaseAngle),
    [width, height, depth, radius, smoothness, bevelSegments, steps, creaseAngle],
  );
  return (
    <mesh ref={ref} geometry={geo} {...rest}>
      {children}
    </mesh>
  );
});
