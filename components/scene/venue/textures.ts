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

/** Yellow graphic panel on the column at the workshop entrance. */
export function bannerTexture() {
  return tex(160, 1024, (c) => {
    c.fillStyle = "#e7bb10";
    c.fillRect(0, 0, 160, 1024);
    c.fillStyle = "#ebe8df";
    c.fillRect(0, 0, 160, 345);
    c.fillStyle = "#292723";
    c.fillRect(0, 0, 160, 203);
    c.textAlign = "center";
    c.fillStyle = "#f4f1e8";
    c.font = "bold 26px sans-serif";
    c.fillText("MAKER", 80, 102);
    c.fillText("SPACE", 80, 134);
    c.fillStyle = "#514a33";
    for (let i = 0; i < 7; i++) c.fillRect(15, 226 + i * 12, 118 - (i % 3) * 13, 3);
    c.fillStyle = "#eae8df";
    c.fillRect(51, 429, 58, 65);
    c.fillStyle = "#263b54";
    c.fillRect(66, 445, 27, 30);
  });
}

/** Narrow rubber strips with a dull aluminium channel between each strip. */
export function entranceMatTexture() {
  const t = tex(192, 192, (c) => {
    const random = rng(33);
    c.fillStyle = "#4e4c47";
    c.fillRect(0, 0, 192, 192);
    for (let y = 0; y < 192; y += 6) {
      c.fillStyle = "#323332";
      c.fillRect(0, y, 192, 4);
      c.fillStyle = "#77746b";
      c.fillRect(0, y + 4, 192, 1);
    }
    for (let i = 0; i < 900; i++) {
      c.fillStyle = random() > 0.5 ? "#ffffff0e" : "#00000018";
      c.fillRect(random() * 192, random() * 192, 1 + random() * 2, 1);
    }
  });
  t.wrapS = t.wrapT = THREE.RepeatWrapping;
  return t;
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
