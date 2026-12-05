"use client";
// Procedural textures of the venue (no photos with people, no brand logos).
import * as THREE from "three";
import { rng } from "@/lib/three-utils";

function fontFamily(v: string, fallback: string) {
  if (typeof document === "undefined") return fallback;
  const f = getComputedStyle(document.documentElement).getPropertyValue(v).trim();
  return f ? `${f}, ${fallback}` : fallback;
}

/** Canvas texture that redraws once the web fonts are in (pixel fonts on banners / displays). */
function tex(w: number, h: number, draw: (c: CanvasRenderingContext2D, title: string, mono: string) => void) {
  const cv = document.createElement("canvas");
  cv.width = w;
  cv.height = h;
  const ctx = cv.getContext("2d")!;
  const t = new THREE.CanvasTexture(cv);
  t.colorSpace = THREE.SRGBColorSpace;
  t.anisotropy = 8;
  const paint = () => {
    draw(ctx, fontFamily("--font-tiny5", "monospace"), fontFamily("--font-departure", "monospace"));
    t.needsUpdate = true;
  };
  paint();
  const f = fontFamily("--font-tiny5", "monospace");
  Promise.all([document.fonts.load(`80px ${f}`), document.fonts.load(`40px ${fontFamily("--font-departure", "monospace")}`)])
    .then(paint)
    .catch(() => {});
  return t;
}

/** Street seen through the glass: sky, a row of old-town facades, parked cars. */
export function streetTexture(seed = 7) {
  return tex(2048, 640, (c) => {
    const W = 2048,
      H = 640,
      r = rng(seed);
    const sky = c.createLinearGradient(0, 0, 0, H);
    sky.addColorStop(0, "#dfe7ec");
    sky.addColorStop(0.6, "#f3f4f2");
    c.fillStyle = sky;
    c.fillRect(0, 0, W, H);
    const ground = 470;
    const cols = ["#e9dccf", "#dcc9c3", "#f0eadf", "#cdbca9", "#e6d2cb", "#d6d2c8", "#e8c9b0"];
    let x = -20;
    while (x < W) {
      const bw = 190 + r() * 170;
      const bh = 300 + r() * 110;
      const top = ground - bh;
      c.fillStyle = cols[Math.floor(r() * cols.length)];
      c.fillRect(x, top, bw, bh);
      // roof
      c.fillStyle = "#6f5f58";
      c.fillRect(x - 4, top - 14, bw + 8, 16);
      // cornices
      c.fillStyle = "rgba(0,0,0,0.08)";
      const floors = 4;
      const fh = (bh - 90) / floors;
      for (let f = 0; f < floors; f++) c.fillRect(x, top + 10 + f * fh + fh - 6, bw, 4);
      // windows
      const n = Math.max(3, Math.round(bw / 55));
      for (let f = 0; f < floors; f++)
        for (let i = 0; i < n; i++) {
          const wx = x + 14 + (i * (bw - 28)) / n + 6;
          const wy = top + 22 + f * fh;
          c.fillStyle = "#f7f5ee";
          c.fillRect(wx - 3, wy - 3, 30, fh - 22);
          c.fillStyle = r() < 0.15 ? "#c9b98a" : "#4b5a66";
          c.fillRect(wx, wy, 24, fh - 28);
          c.fillStyle = "rgba(255,255,255,0.25)";
          c.fillRect(wx, wy, 11, (fh - 28) / 2);
        }
      // ground floor: shop fronts
      c.fillStyle = r() < 0.5 ? "#8b8f8a" : "#b9a892";
      c.fillRect(x, ground - 86, bw, 86);
      c.fillStyle = "#2d353c";
      for (let i = 0; i < 3; i++) c.fillRect(x + 12 + (i * (bw - 24)) / 3, ground - 72, (bw - 24) / 3 - 10, 62);
      if (r() < 0.45) {
        c.fillStyle = ["#c33a32", "#2a4e9a", "#e8b923"][Math.floor(r() * 3)];
        c.fillRect(x + 18, ground - 84, bw * 0.45, 12);
      }
      x += bw + 2;
    }
    // pavement + street
    c.fillStyle = "#c7c5bf";
    c.fillRect(0, ground, W, 40);
    c.fillStyle = "#63666a";
    c.fillRect(0, ground + 40, W, H - ground - 40);
    c.fillStyle = "#8a8d90";
    c.fillRect(0, ground + 108, W, 4);
    // bare trees
    c.strokeStyle = "#4d443c";
    for (let i = 0; i < 7; i++) {
      const tx = 120 + i * 300 + r() * 80;
      c.lineWidth = 7;
      c.beginPath();
      c.moveTo(tx, ground + 30);
      c.lineTo(tx, ground - 120);
      c.stroke();
      c.lineWidth = 2;
      for (let k = 0; k < 16; k++) {
        const a = -Math.PI / 2 + (r() - 0.5) * 2.2;
        const l = 50 + r() * 80;
        const sy = ground - 60 - r() * 60;
        c.beginPath();
        c.moveTo(tx, sy);
        c.lineTo(tx + Math.cos(a) * l, sy + Math.sin(a) * l);
        c.stroke();
      }
    }
    // parked cars
    const carCols = ["#f1f1ef", "#1f2226", "#9aa0a6", "#f1f1ef", "#3b4a5c", "#b9bcc0"];
    let cx = 30;
    while (cx < W - 200) {
      const cw = 200 + r() * 50;
      const cy = ground + 10;
      c.fillStyle = carCols[Math.floor(r() * carCols.length)];
      c.beginPath();
      c.roundRect(cx, cy, cw, 52, 14);
      c.fill();
      c.beginPath();
      c.roundRect(cx + cw * 0.18, cy - 34, cw * 0.56, 44, 16);
      c.fill();
      c.fillStyle = "#27313a";
      c.beginPath();
      c.roundRect(cx + cw * 0.22, cy - 28, cw * 0.48, 26, 8);
      c.fill();
      c.fillStyle = "#151515";
      for (const k of [0.2, 0.8]) {
        c.beginPath();
        c.arc(cx + cw * k, cy + 54, 17, 0, Math.PI * 2);
        c.fill();
      }
      cx += cw + 40 + r() * 160;
    }
    // overhead tram wires
    c.strokeStyle = "rgba(40,40,40,0.5)";
    c.lineWidth = 1.5;
    for (const y0 of [250, 268]) {
      c.beginPath();
      c.moveTo(0, y0);
      c.lineTo(W, y0 + 14);
      c.stroke();
    }
  });
}

/** Yellow roll-up banner. */
export function bannerTexture() {
  return tex(340, 800, (c, title) => {
    c.fillStyle = "#ffe52a";
    c.fillRect(0, 0, 340, 800);
    c.fillStyle = "#111";
    c.font = `400 64px ${title}`;
    c.textBaseline = "top";
    ["SPACE", "TO", "EXPLORE", "YOUR", "NEXT", "IDEA"].forEach((w, i) => c.fillText(w, 34, 190 + i * 62));
    c.fillRect(34, 110, 90, 12);
    c.font = `400 30px ${title}`;
    c.fillText("MAKER SPACE", 34, 690);
  });
}

/** Slide on the event room displays (our own pixel look). */
export function slideTexture(variant: "title" | "track") {
  return tex(1024, 576, (c, title, mono) => {
    const W = 1024,
      H = 576;
    const dark = variant === "title";
    c.fillStyle = dark ? "#0e0e0e" : "#fff066";
    c.fillRect(0, 0, W, H);
    c.fillStyle = dark ? "#fff066" : "#0e0e0e";
    // pixel corner blocks
    for (const [x, y] of [
      [0, 0],
      [W - 48, 0],
      [0, H - 48],
      [W - 48, H - 48],
    ])
      c.fillRect(x, y, 48, 48);
    c.textBaseline = "alphabetic";
    if (dark) {
      c.font = `400 150px ${title}`;
      c.fillText("HARD", 90, 250);
      c.fillStyle = "#f6f5ee";
      c.fillText("CODERS", 90, 380);
      c.font = `400 34px ${mono}`;
      c.fillStyle = "#8f8e86";
      c.fillText("CLOSING THE LOOP: CODE - VERIFY - FIX", 94, 460);
    } else {
      c.font = `400 170px ${title}`;
      c.fillText("PHYSICAL", 80, 270);
      c.fillText("AI", 80, 420);
      c.font = `400 34px ${mono}`;
      c.fillText("HACKATHON TRACK", 86, 490);
    }
  });
}

/** Steel-mesh railing infill (alpha). */
export function meshTexture() {
  const t = tex(128, 128, (c) => {
    c.clearRect(0, 0, 128, 128);
    c.strokeStyle = "rgba(200,205,208,0.85)";
    c.lineWidth = 2.2;
    for (let i = -128; i < 256; i += 32) {
      c.beginPath();
      c.moveTo(i, 0);
      c.lineTo(i + 64, 128);
      c.stroke();
      c.beginPath();
      c.moveTo(i + 64, 0);
      c.lineTo(i, 128);
      c.stroke();
    }
  });
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}

/** Dark interior window: a dim room behind glass with reflected ceiling lights. */
export function windowTexture() {
  const t = tex(512, 256, (c) => {
    const r = rng(5);
    const g = c.createLinearGradient(0, 0, 0, 256);
    g.addColorStop(0, "#22323a");
    g.addColorStop(1, "#111a1f");
    c.fillStyle = g;
    c.fillRect(0, 0, 512, 256);
    // shapes of the room behind
    for (let i = 0; i < 9; i++) {
      c.fillStyle = `rgba(${90 + r() * 60},${110 + r() * 50},${115 + r() * 50},${0.1 + r() * 0.12})`;
      const w = 30 + r() * 90,
        h = 40 + r() * 110;
      c.fillRect(r() * 512, 256 - h - r() * 30, w, h);
    }
    c.fillStyle = "rgba(20,30,34,0.55)";
    c.fillRect(0, 205, 512, 51);
    // reflected LED lines
    for (let i = 0; i < 7; i++) {
      const y = 22 + r() * 110,
        x = r() * 440,
        w = 46 + r() * 50;
      const gl = c.createLinearGradient(x, 0, x + w, 0);
      gl.addColorStop(0, "rgba(255,250,235,0)");
      gl.addColorStop(0.5, `rgba(255,250,235,${0.35 + r() * 0.3})`);
      gl.addColorStop(1, "rgba(255,250,235,0)");
      c.fillStyle = gl;
      c.fillRect(x, y, w, 3);
    }
  });
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
}
