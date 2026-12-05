"use client";
// Where the twin's bench (world origin) stands inside the venue.
// Venue frame "V": metres, z up, identical to the MuJoCo world when the anchor is "makerspace".
import { create } from "zustand";
import * as THREE from "three";

export type V3 = [number, number, number];
export type AnchorName = "makerspace" | "teamroom";

// Levels (V frame). The lab bench stands upstairs: table top z = 0, floor z = -0.75.
export const ZU = -0.75; // upper floor (maker space)
export const ZG = -3.55; // lower workshop floor visible from the maker-space railing
export const ZC = 2.55; // ceiling of the upper floor / the double-height hall
export const Y_BRICK = 0.85; // brick wall behind the bench row
export const Y_EDGE = -6.5; // mezzanine edge (railing), hall void south of it
export const Y_S = -10.5; // street facade
export const X_W = -11;
export const X_ER = 5; // glass partition between the event room and maker space
export const X_E = 17;
export const Y_ERN = -3.4; // event room north wall
export const EVENT_STAGE_Z = ZU - 0.60;
export const VESTIBULE_X = X_ER - 1.65;
export const VESTIBULE_Y = -4.25; // center of the doorway on the upper event aisle

/** V-frame point that becomes the world origin + yaw of the venue about z. */
export const ANCHORS: Record<AnchorName, { at: V3; yaw: number; label: string }> = {
  makerspace: { at: [0, 0, 0], yaw: 0, label: "Maker space, electronics benches" },
  teamroom: { at: [9.6, -1.15, ZU + 0.75], yaw: 0, label: "First-floor team room" },
};

interface VenueStore {
  override: AnchorName | null; // presentation / debug override; null = follow the bench profile
  setAnchor: (a: AnchorName | null) => void;
}
export const useVenue = create<VenueStore>((set) => ({ override: null, setAnchor: (override) => set({ override }) }));
if (typeof window !== "undefined") Object.assign(window, { __venue: { setAnchor: (a: AnchorName | null) => useVenue.getState().setAnchor(a), ANCHORS } });

export const anchorFor = (benchId: string | undefined, override: AnchorName | null): AnchorName =>
  override ?? (benchId === "hackathon" ? "teamroom" : "makerspace");

/** Venue point -> world (MuJoCo frame) for the given anchor. */
export function venueToWorld(p: V3, anchor: AnchorName): V3 {
  const a = ANCHORS[anchor];
  const x = p[0] - a.at[0],
    y = p[1] - a.at[1];
  const c = Math.cos(a.yaw),
    s = Math.sin(a.yaw);
  return [c * x - s * y, s * x + c * y, p[2] - a.at[2]];
}
/** MuJoCo world (z up) -> three world (y up). */
export const worldToThree = (p: V3) => new THREE.Vector3(p[0], p[2], -p[1]);

/** Transform of the venue group (inside the z-up MuJoCo root). */
export function anchorTransform(anchor: AnchorName): { position: V3; rotation: V3 } {
  const o = venueToWorld([0, 0, 0], anchor);
  return { position: o, rotation: [0, 0, ANCHORS[anchor].yaw] };
}
