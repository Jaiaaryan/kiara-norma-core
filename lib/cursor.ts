"use client";
// Cursor of the 3D view. Priority: active drag > orbit/pan gesture > hovered object > idle ("grab" = you can orbit).
let el: HTMLElement | null = null;
let hover: string | null = null;
let drag: string | null = null;
let gesture: string | null = null;

function apply() {
  if (el) el.style.cursor = drag ?? gesture ?? hover ?? "grab";
}

export function attachCursor(element: HTMLElement | null) {
  el = element;
  apply();
}
export function setHoverCursor(c: string | null) {
  hover = c;
  apply();
}
export function setDragCursor(c: string | null) {
  drag = c;
  apply();
}
export function setGestureCursor(c: string | null) {
  gesture = c;
  apply();
}
