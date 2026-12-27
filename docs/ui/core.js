// 镜头、手势、丝线传递和场景调度
"use strict";
const W = 300,
  H = 533,
  CX = 150,
  CY = 266.5;

const SXF = [0.68, 0.54, 0.12];
const DPR = Math.min(2, window.devicePixelRatio || 1);
let Q = 1;
const REDUCE = matchMedia("(prefers-reduced-motion: reduce)").matches;

let CALMING = false;
const SERIF = '"Noto Serif SC","Noto Serif CJK SC","Songti SC","STSong",serif';
const INK = "239,234,219",
  WARM = "252,236,196",
  GOLD = "236,200,122",
  RED = "222,98,72",
  BLUE = "168,202,230",
  FOG = "7,11,9",
  MOSS = "150,170,152",
  MOON = "206,222,226";

const TH = { white: false, bg: null, over: null, box: "9,13,11", haze: "16,24,20", fog: "7,11,9", fogK: 1 };
const dk = (c) =>
  TH.white
    ? c
        .split(",")
        .map((v) => Math.round(+v * 0.34))
        .join(",")
    : c;

const clamp = (v, a, b) => (v < a ? a : v > b ? b : v);
const lerp = (a, b, u) => a + (b - a) * u;
const ease = (u) => u * u * (3 - 2 * u);
const lin = (k, a, b) => clamp((k - a) / (b - a), 0, 1);
const seg = (k, a, b) => ease(lin(k, a, b));
const bump = (k, a, b) => Math.sin(lin(k, a, b) * Math.PI);

const BREEZE = (() => {
  const S = [],
    A = [],
    h = (n) => {
      const x = Math.sin(n * 127.1 + 311.7) * 43758.5453;
      return x - Math.floor(x);
    };
  const env = (u) =>
    u <= 0 ? 0 : u < 0.9 ? ease(u / 0.9) : u < 1.9 ? 1 : u < 4.9 ? 1 - ease((u - 1.9) / 3) : 0;
  return (t, lag = 0) => {
    t -= lag;
    if (t < 0) return 0;
    while (!S.length || S[S.length - 1] < t + 5) {
      const k = S.length;
      S.push((k ? S[k - 1] : 4) + 8 + 7 * h(k));
      A.push(0.55 + 0.45 * h(k + 0.37));
    }
    let v = 0;
    for (let k = S.length - 1; k >= 0 && S[k] > t - 6; k--) v = Math.max(v, A[k] * env(t - S[k]));
    return v;
  };
})();
const hold = (k, a, b, c, d) => seg(k, a, b) * (1 - seg(k, c, d));
const col = (c, a) => "rgba(" + c + "," + (a <= 0 ? 0 : a >= 1 ? 1 : Math.round(a * 1000) / 1000) + ")";
const mixP = (p, q, u) => [lerp(p[0], q[0], u), lerp(p[1], q[1], u)];
const qb = (p, q, u, lift = -36) => {
  const mx = (p[0] + q[0]) / 2,
    my = (p[1] + q[1]) / 2 + lift,
    v = 1 - u;
  return [v * v * p[0] + 2 * v * u * mx + u * u * q[0], v * v * p[1] + 2 * v * u * my + u * u * q[1]];
};
const rng = (seed) => {
  let s = seed >>> 0 || 1;
  return () => (s = (s * 16807) % 2147483647) / 2147483647;
};
const along = (pts, u) => {
  let L = 0;
  const ls = [];
  for (let i = 1; i < pts.length; i++) {
    const l = Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
    ls.push(l);
    L += l;
  }
  let d = clamp(u, 0, 1) * L;
  for (let i = 0; i < ls.length; i++) {
    if (d <= ls[i] || i === ls.length - 1) {
      const f = ls[i] ? Math.min(1, d / ls[i]) : 0;
      return mixP(pts[i], pts[i + 1], f);
    }
    d -= ls[i];
  }
  return pts[pts.length - 1];
};

function canvas(n, m = n) {
  const c = document.createElement("canvas");
  c.width = n;
  c.height = m;
  return c;
}

function softBmp(x, y, w, h, s, paint, rad, rgb, gain = 1) {
  const cw = Math.max(2, Math.ceil(w * s)),
    ch = Math.max(2, Math.ceil(h * s)),
    cv = canvas(cw, ch),
    g = cv.getContext("2d");
  g.scale(s, s);
  g.translate(-x, -y);
  paint(g);
  if (rad > 0) {
    const im = g.getImageData(0, 0, cw, ch),
      D = im.data,
      A = new Float32Array(cw * ch),
      T = new Float32Array(cw * ch),
      R = Math.max(1, Math.round(rad));
    for (let i = 0; i < A.length; i++) A[i] = D[i * 4 + 3];
    const pass = (src, dst, n, m, stride, step) => {
      for (let o = 0; o < m; o++) {
        const b0 = o * stride;
        let acc = 0;
        for (let i = -R; i <= R; i++) acc += src[b0 + clamp(i, 0, n - 1) * step];
        for (let i = 0; i < n; i++) {
          dst[b0 + i * step] = acc / (2 * R + 1);
          acc += src[b0 + Math.min(n - 1, i + R + 1) * step] - src[b0 + Math.max(0, i - R) * step];
        }
      }
    };
    for (let it = 0; it < 3; it++) {
      pass(A, T, cw, ch, cw, 1);
      pass(T, A, ch, cw, 1, cw);
    }
    const [r0, g0, b0] = rgb.split(",").map(Number);
    for (let i = 0; i < A.length; i++) {
      D[i * 4] = r0;
      D[i * 4 + 1] = g0;
      D[i * 4 + 2] = b0;
      D[i * 4 + 3] = Math.min(255, A[i] * gain);
    }
    g.putImageData(im, 0, 0);
  }
  return { cv, x, y, w, h };
}
const drawBmp = (g, B, a = 1, add = false) => {
  if (a <= 0.01) return;
  const o = g.globalCompositeOperation;
  if (add) g.globalCompositeOperation = "lighter";
  g.globalAlpha = Math.min(1, a);
  g.drawImage(B.cv, B.x, B.y, B.w, B.h);
  g.globalAlpha = 1;
  g.globalCompositeOperation = o;
};
function radial(c, stops, n = 64, sy = 1) {
  const cv = canvas(n, Math.round(n * sy)),
    g = cv.getContext("2d");
  g.scale(1, sy);
  const gr = g.createRadialGradient(n / 2, n / 2, 0, n / 2, n / 2, n / 2);
  for (const [o, a] of stops) gr.addColorStop(o, col(c, a));
  g.fillStyle = gr;
  g.fillRect(0, 0, n, n);
  return cv;
}
function pearlSpr(n = 64) {
  const cv = canvas(n),
    g = cv.getContext("2d"),
    r = n / 2;
  let gr = g.createRadialGradient(r, r, r * 0.5, r, r, r);
  gr.addColorStop(0, col(WARM, 0.3));
  gr.addColorStop(1, col(WARM, 0));
  g.fillStyle = gr;
  g.fillRect(0, 0, n, n);
  gr = g.createRadialGradient(r * 0.8, r * 0.74, r * 0.03, r, r, r * 0.56);
  gr.addColorStop(0, "rgba(255,253,244,1)");
  gr.addColorStop(0.32, "rgba(238,230,208,.96)");
  gr.addColorStop(0.82, "rgba(146,150,134,.94)");
  gr.addColorStop(1, "rgba(66,74,66,.92)");
  g.fillStyle = gr;
  g.beginPath();
  g.arc(r, r, r * 0.56, 0, 7);
  g.fill();
  g.strokeStyle = "rgba(255,238,206,.6)";
  g.lineWidth = n * 0.03;
  g.beginPath();
  g.arc(r, r, r * 0.45, 0.35, 1.9);
  g.stroke();
  return cv;
}
function dropSpr(n = 48) {
  const cv = canvas(n),
    g = cv.getContext("2d"),
    r = n / 2;
  const gr = g.createRadialGradient(r, r * 1.2, r * 0.1, r, r, r * 0.9);
  gr.addColorStop(0, "rgba(210,220,206,.42)");
  gr.addColorStop(0.62, "rgba(26,36,32,.55)");
  gr.addColorStop(0.9, "rgba(232,236,222,.8)");
  gr.addColorStop(1, "rgba(232,236,222,0)");
  g.fillStyle = gr;
  g.beginPath();
  g.arc(r, r, r * 0.92, 0, 7);
  g.fill();
  g.fillStyle = "rgba(255,255,250,.92)";
  g.beginPath();
  g.arc(r * 0.7, r * 0.6, r * 0.13, 0, 7);
  g.fill();
  return cv;
}
const GLOW = [
  [0, 1],
  [0.14, 0.62],
  [0.38, 0.17],
  [0.7, 0.04],
  [1, 0],
];

const BKS = {},
  CUR = { ex: CX, ey: CY, ez: 1, k: 1 };

function bokSpr(c) {
  const key = c;
  if (BKS[key]) return BKS[key];
  const n = 96,
    cv = canvas(n),
    g = cv.getContext("2d"),
    r = n / 2;
  const gr = g.createRadialGradient(r, r, 0, r, r, r);
  [
    [0, 0.95],
    [0.18, 0.78],
    [0.38, 0.46],
    [0.58, 0.2],
    [0.78, 0.06],
    [1, 0],
  ].forEach(([o, a]) => gr.addColorStop(o, col(c, a)));
  g.fillStyle = gr;
  g.fillRect(0, 0, n, n);
  return (BKS[key] = cv);
}

const BOKW = new Map(),
  bokW = (c) => {
    let v = BOKW.get(c);
    if (!v) {
      v = c
        .split(",")
        .map((x, k) => Math.round(+x * 0.34 + [226, 226, 234][k] * 0.66))
        .join(",");
      BOKW.set(c, v);
    }
    return v;
  };
function bokeh(g, x, y, R, e, c = WARM) {
  if (e <= 0.003 || R < 0.6) return;
  const a = Math.min(0.9, e * 1.25 * Math.pow(3.4 / (R + 0.9), 1.2));
  if (a < 0.004) return;
  const sp = bokSpr(TH.white ? bokW(c) : c),
    Rr = R * 1.15,
    o = g.globalCompositeOperation;

  g.globalCompositeOperation = TH.white ? "source-over" : "lighter";
  g.globalAlpha = TH.white ? Math.min(0.4, a * 3) : a;
  g.drawImage(sp, x - Rr, y - Rr, Rr * 2, Rr * 2);
  g.globalAlpha = 1;
  g.globalCompositeOperation = o;
}
function glintSpr(n = 48) {
  const cv = canvas(n),
    g = cv.getContext("2d"),
    r = n / 2;
  for (const [w, h] of [
    [r, 1.1],
    [1.1, r],
  ]) {
    const gr = g.createRadialGradient(r, r, 0, r, r, r);
    gr.addColorStop(0, "rgba(255,250,236,1)");
    gr.addColorStop(1, "rgba(255,250,236,0)");
    g.fillStyle = gr;
    g.fillRect(r - w, r - h, w * 2, h * 2);
  }
  const gr = g.createRadialGradient(r, r, 0, r, r, r * 0.3);
  gr.addColorStop(0, "rgba(255,255,250,1)");
  gr.addColorStop(1, "rgba(255,255,250,0)");
  g.fillStyle = gr;
  g.fillRect(0, 0, n, n);
  return cv;
}
const HAZE = "16,24,20";
const SPR = {
  warm: radial(WARM, GLOW),
  gold: radial(GOLD, GLOW),
  red: radial(RED, GLOW),
  blue: radial(BLUE, GLOW),
  ink: radial(INK, GLOW),
  moon: radial(MOON, GLOW),
  glint: glintSpr(),
  hole: radial(
    HAZE,
    [
      [0, 0],
      [0.42, 0.03],
      [0.72, 0.4],
      [0.93, 0.92],
      [1, 1],
    ],
    160,
  ),
  mist: radial(
    "176,192,180",
    [
      [0, 0.22],
      [0.55, 0.08],
      [1, 0],
    ],
    256,
    0.22,
  ),
  pearl: pearlSpr(),
  drop: dropSpr(),
};
function glow(g, x, y, r, a, s = SPR.warm) {
  if (a <= 0.01 || r <= 0) return;
  const o = g.globalCompositeOperation;
  g.globalCompositeOperation = "lighter";
  g.globalAlpha = Math.min(1, a);
  g.drawImage(s, x - r, y - r, r * 2, r * 2);
  g.globalAlpha = 1;
  g.globalCompositeOperation = o;
}
function pearl(g, x, y, r, a = 1) {
  if (a <= 0.01) return;
  const R = r / 0.56;
  g.globalAlpha = Math.min(1, a);
  g.drawImage(SPR.pearl, x - R, y - R, R * 2, R * 2);
  g.globalAlpha = 1;
}

function bead(g, x, y, r, b, a = 1, tint = "warm") {
  if (a <= 0.01) return;
  const cw = clamp(1 - (b - 1.2) / 3, 0, 1);
  if (cw > 0) pearl(g, x, y, r, a * cw);
  if (cw < 1) bokeh(g, x, y, r + b, a * (1 - cw) * 0.8, tint === "red" ? RED : tint === "blue" ? BLUE : WARM);
}

function bail(g, x, y, R, rot, a) {
  if (a < 0.02 || R < 2) return;
  const w = TH.white,
    k = R / 10;
  g.save();
  g.translate(x, y);
  g.rotate(rot);
  g.translate(0, -R);
  g.globalAlpha = Math.min(1, a);
  g.fillStyle = w ? "#dcdee5" : "#767980";
  g.strokeStyle = w ? "rgba(108,112,128,.85)" : "rgba(16,18,20,.9)";
  g.lineWidth = 0.35 * k;
  g.beginPath();
  g.moveTo(-2.3 * k, 1 * k);
  g.quadraticCurveTo(-2.1 * k, -1.2 * k, 0, -1.4 * k);
  g.quadraticCurveTo(2.1 * k, -1.2 * k, 2.3 * k, 1 * k);
  g.closePath();
  g.fill();
  g.stroke();
  g.beginPath();
  g.ellipse(0, -2.7 * k, 1.1 * k, 1.35 * k, 0, 0, 7);
  g.lineWidth = 0.6 * k;
  g.strokeStyle = w ? "#aeb2be" : "#8f9299";
  g.stroke();
  g.fillStyle = w ? "rgba(255,255,255,.95)" : "rgba(238,234,222,.75)";
  g.beginPath();
  g.ellipse(-0.8 * k, -0.45 * k, 0.6 * k, 0.35 * k, -0.4, 0, 7);
  g.fill();
  g.restore();
  g.globalAlpha = 1;
}

let PUD_SPR = null;
function puddle(g, x, y, rx, ry, a) {
  if (a < 0.01) return;
  const S =
    PUD_SPR ||
    (PUD_SPR = radial(
      "2,4,4",
      [
        [0, 0.8],
        [0.55, 0.7],
        [0.82, 0.32],
        [1, 0],
      ],
      64,
    ));
  g.save();
  g.translate(x, y);
  g.scale(1, ry / rx);
  g.globalAlpha = Math.min(1, a);
  g.drawImage(S, -rx * 1.15, -rx * 1.15, rx * 2.3, rx * 2.3);
  g.restore();
  g.globalAlpha = 1;
  g.strokeStyle = col(INK, 0.13 * a);
  g.lineWidth = 0.45;
  g.beginPath();
  g.ellipse(x, y, rx * 0.96, ry * 0.9, 0, Math.PI * 1.12, Math.PI * 1.88);
  g.stroke();
}

const IMG = {};
if (typeof ATLAS !== "undefined")
  for (const k of ["beads", "drops", "sed", "gems", "spider", "sedW", "bloomW", "sedD"])
    if (ATLAS[k]) {
      const im = new Image();
      im.onload = () => {
        if (k === "drops") {
          const cv = canvas(im.naturalWidth, im.naturalHeight),
            g = cv.getContext("2d"),
            R0 = ATLAS.drops.meta.drop * BT,
            R2 = ATLAS.drops.meta.dropW * BT;
          g.drawImage(im, 0, 0);
          g.clearRect(0, R0, cv.width, BT);
          g.globalAlpha = 0.55;
          g.drawImage(im, 0, R0, cv.width, BT, 0, R0, cv.width, BT);
          g.globalCompositeOperation = "lighter";
          g.globalAlpha = 0.45;
          g.drawImage(im, 0, R2, cv.width, BT, 0, R0, cv.width, BT);
          IMG.drops = cv;
        }

        if ((k === "beads" || k === "gems") && !(ATLAS[k].extra && ATLAS[k].extra.white)) {
          const W = im.naturalWidth,
            H = im.naturalHeight,
            cv = canvas(W, H),
            g = cv.getContext("2d");
          g.drawImage(im, 0, 0);
          const X1 = k === "beads" ? Math.round(W / 3) : W,
            id = g.getImageData(0, 0, X1, H),
            P = id.data,
            LUT = new Uint8ClampedArray(256);
          for (let v = 0; v < 256; v++) LUT[v] = v < 150 ? v * 0.94 : 141 + (v - 150) * 1.75;
          for (let i = 0; i < P.length; i += 4) {
            P[i] = LUT[P[i]];
            P[i + 1] = LUT[P[i + 1]];
            P[i + 2] = LUT[P[i + 2]];
          }
          g.putImageData(id, 0, 0);
          IMG[k] = cv;
          try {
            if (typeof IMGS !== "undefined" && IMGS && IMGS.dark && IMGS.dark[k] === im) {
              IMGS.dark[k] = cv;
              if (typeof CUR_TH !== "undefined" && CUR_TH === "white") IMG[k] = IMGS.white[k];
            }
          } catch (e) {}
        }
        cards.forEach((c) => {
          if (!c.vis) c.frame(0);
        });
      };
      im.src = ATLAS[k].url;
      IMG[k] = im;
    }
const BT = 128,
  BLV = [0, 6, 14];

const PTINT = {
  you: "232,240,248",
  mom: "150,136,232",
  zhou: "176,186,198",
  dou: "150,214,230",
  lin: "84,196,164",
  qing: "96,136,236",
  pearl: "246,236,214",
  seed: "206,212,218",
  drop: "232,230,218",
  pend: "214,230,238",
  dropW: "255,230,192",
  lens: "236,226,206",
  oval: "236,226,206",
  trail: "236,226,206",
};
const EN = {
  pearl: 0.62,
  seed: 0.3,
  drop: 0.7,
  pend: 0.6,
  dropW: 0.85,
  lens: 0.5,
  oval: 0.5,
  trail: 0.45,
  crys: 0.9,
  gold: 0.8,
  bugle: 0.4,
  tiny: 0.35,
};
const energyOf = (k) => (k.endsWith("_f") ? 0.45 : EN[k] != null ? EN[k] : 0.72),
  tintOf = (k) => PTINT[k.replace("_f", "")] || WARM;
const ready = (at) => {
  const im = IMG[at];
  return !!im && im.complete !== false && (im.naturalWidth || im.width) > 0;
};

function xfa(g, a, w) {
  if (g.globalCompositeOperation === "lighter") return [a * (1 - w), a * w];
  const a1 = a * w,
    q = 1 - a1;
  return [q < 1e-3 ? 1 : Math.min(1, (a * (1 - w)) / q), a1];
}

const XF = { pool: [], i: 0 };
function xfd(g, im, sx0, sy0, sx1, sy1, sw, sh, dx, dy, dw, dh, a, w) {
  if (a <= 0.003) return;
  const o = g.globalAlpha;
  if (w < 0.003 || w > 0.997 || g.globalCompositeOperation === "lighter") {
    const [a0, a1] =
      g.globalCompositeOperation === "lighter" ? [a * (1 - w), a * w] : w < 0.5 ? [a, 0] : [0, a];
    if (a0 > 0.003) {
      g.globalAlpha = a0;
      g.drawImage(im, sx0, sy0, sw, sh, dx, dy, dw, dh);
    }
    if (a1 > 0.003) {
      g.globalAlpha = a1;
      g.drawImage(im, sx1, sy1, sw, sh, dx, dy, dw, dh);
    }
    g.globalAlpha = o;
    return;
  }
  const m = g.getTransform(),
    k = Math.hypot(m.a, m.b),
    n = Math.max(4, Math.min(sw, Math.ceil(dw * k * 1.25))),
    nh = Math.max(4, Math.ceil((n * sh) / sw));
  XF.i = (XF.i + 1) % 6;
  let P = XF.pool[XF.i];
  if (!P || P.cv.width < n + 2 || P.cv.height < nh + 2) {
    const cv = canvas(Math.max(n + 2, P ? P.cv.width : 0), Math.max(nh + 2, P ? P.cv.height : 0));
    P = XF.pool[XF.i] = { cv, q: cv.getContext("2d") };
  }
  const q = P.q;
  q.globalCompositeOperation = "source-over";
  q.globalAlpha = 1;
  q.clearRect(0, 0, n + 2, nh + 2);
  q.globalAlpha = 1 - w;
  q.drawImage(im, sx0, sy0, sw, sh, 0, 0, n, nh);
  q.globalCompositeOperation = "lighter";
  q.globalAlpha = w;
  q.drawImage(im, sx1, sy1, sw, sh, 0, 0, n, nh);
  q.globalCompositeOperation = "source-over";
  g.globalAlpha = Math.min(1, a);
  g.drawImage(P.cv, 0, 0, n, nh, dx, dy, dw, dh);
  g.globalAlpha = o;
}
function gem(g, key, x, y, r, b, a = 1, at = "beads") {
  if (a <= 0.01 || r <= 0) return;
  if (!ready(at) || ATLAS[at].meta[key] == null) {
    bead(g, x, y, r * 0.8, b, a);
    return;
  }
  const row = ATLAS[at].meta[key],
    s = r / ATLAS.R_PX,
    bt = b / s,
    far = clamp((bt - BLV[2]) / (BLV[2] * 1.5), 0, 1);
  if (far < 1) {
    let l0 = 0,
      l1 = 1,
      u = bt / BLV[1];
    if (bt > BLV[1]) {
      l0 = 1;
      l1 = 2;
      u = Math.min(1, (bt - BLV[1]) / (BLV[2] - BLV[1]));
    }
    const sz = BT * s,
      h = sz / 2,
      aa = Math.min(1, a) * (1 - far),
      im = IMG[at];

    const [a0, a1] = xfa(g, aa, u);
    if (a0 > 0.003) {
      g.globalAlpha = a0;
      g.drawImage(im, l0 * BT, row * BT, BT, BT, x - h, y - h, sz, sz);
    }
    if (a1 > 0.003) {
      g.globalAlpha = a1;
      g.drawImage(im, l1 * BT, row * BT, BT, BT, x - h, y - h, sz, sz);
    }
    g.globalAlpha = 1;
  }
  if (far > 0) bokeh(g, x, y, r + b, a * far * energyOf(key), tintOf(key));
}

function glint(g, x, y, r, t, seed, a = 1) {
  const ph = Math.sin(t * 0.9 + seed * 12.9898 + x * 0.05 + CUR.ex * 0.08) * 0.5 + 0.5,
    k = Math.pow(ph, 40);
  if (k < 0.02) return;
  glow(g, x - r * 0.35, y - r * 0.38, r * 1.6, k * a * 0.75, SPR.glint);
}

const F = (s, w = 400) => w + " " + s + "px " + SERIF;
function tx(g, s, x, y, size, c, a = 1, al = "center", w = 400) {
  if (a <= 0.01) return;
  g.font = F(size, w);
  g.textAlign = al;
  g.textBaseline = "middle";
  g.fillStyle = col(dk(c), a);
  g.fillText(s, x, y);
}
function vtx(g, s, x, y, size, c, a) {
  for (let i = 0; i < s.length; i++) tx(g, s[i], x, y + i * size * 1.18, size, c, a);
}
function tag(g, s, x, y, size, c, a, al = "left") {
  if (a <= 0.01) return;
  g.font = F(size);
  const w = g.measureText(s).width,
    x0 = al === "left" ? x : al === "right" ? x - w : x - w / 2;
  g.fillStyle = col(TH.box, 0.66 * a);
  g.fillRect(x0 - 3, y - size * 0.75, w + 6, size * 1.5);
  tx(g, s, x, y, size, c, a, al);
}
function rr(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y);
  g.arcTo(x + w, y, x + w, y + h, r);
  g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r);
  g.arcTo(x, y, x + w, y, r);
  g.closePath();
}
function bubble(g, s, x, y, a, size = 10.5, c = INK) {
  if (a <= 0.01) return;
  g.font = F(size);
  const w = g.measureText(s).width + 18,
    h = size + 11,
    x0 = clamp(x - w / 2, 8, W - 8 - w);
  g.globalAlpha = Math.min(1, a);
  g.fillStyle = col(TH.box, 0.88);
  g.strokeStyle = col(dk(c), 0.3);
  g.lineWidth = 0.7;
  rr(g, x0, y - h / 2, w, h, 6);
  g.fill();
  g.stroke();
  g.globalAlpha = 1;
  tx(g, s, x0 + w / 2, y + 0.5, size, c, a);
}

const SAY_Y = 52,
  REPLY_Y = 80,
  REPLY_HOT = [2, 7];
function chatB(g, s, side, y, a, c, hot = null, hk = 0) {
  if (a <= 0.01) return;
  const size = 10.5;
  g.font = F(size);
  const tw = g.measureText(s).width,
    w = tw + 18,
    h = size + 11,
    x0 = side === "r" ? W - 12 - w : 12;

  g.globalAlpha = Math.min(1, a);
  g.fillStyle = col(TH.box, 0.9);
  rr(g, x0, y - h / 2, w, h, 6);
  g.fill();
  if (side === "r") {
    g.strokeStyle = col(dk(c), 0.28);
    g.lineWidth = 0.7;
    g.stroke();
  }
  g.globalAlpha = 1;
  tx(g, s, x0 + 9, y + 0.5, size, c, a, "left");
  if (hot && hk > 0.01) {
    const xa = x0 + 9 + g.measureText(s.slice(0, hot[0])).width,
      xb = x0 + 9 + g.measureText(s.slice(0, hot[1])).width;
    g.strokeStyle = col(TH.white ? "178,134,52" : GOLD, 0.9 * Math.min(1, a));
    g.lineWidth = 0.9;
    g.beginPath();
    g.moveTo(xa, y + 7.2);
    g.lineTo(lerp(xa, xb, hk), y + 7.2);
    g.stroke();
  }
}

function dialog(g, k, pts) {
  chatB(g, SAY, "r", SAY_Y, hold(k, 0.2, 0.5, 8.8, 9.3) * (1 - 0.55 * seg(k, 5.8, 6.3)), INK);
  g.font = F(10.5);
  const rw = g.measureText(REPLY).width + 18,
    hx =
      21 +
      g.measureText(REPLY.slice(0, REPLY_HOT[0])).width +
      g.measureText(REPLY.slice(REPLY_HOT[0], REPLY_HOT[1])).width / 2;
  pts.forEach((p, i) => {
    if (!p) return;
    const v = seg(k, 5.55 + i * 0.12, 6.25 + i * 0.12);
    if (v <= 0 || v >= 1) return;
    const d = i === 0 ? [hx, REPLY_Y + 1] : [12 + rw * (0.55 + 0.2 * i), REPLY_Y],
      q = qb(p, d, v, -46);
    glow(g, q[0], q[1], 10 - 4 * v, 0.55 + 0.3 * Math.sin(v * Math.PI));
    const tq = qb(p, d, Math.max(0, v - 0.08), -46);
    glow(g, tq[0], tq[1], 6, 0.25);
  });
  const arrive = pts.length ? seg(k, 6.1, 6.35) * (1 - seg(k, 6.4, 7)) : 0;
  if (arrive > 0.01) glow(g, hx, REPLY_Y, 22, 0.5 * arrive);
  chatB(g, REPLY, "l", REPLY_Y, hold(k, 6.15, 6.45, 8.8, 9.3), WARM, REPLY_HOT, seg(k, 6.45, 6.9));
}

function beam(g, x0, y0, x1, y1, r0, r1, a, rgb = WARM) {
  if (a <= 0.01) return;
  const dx = x1 - x0,
    dy = y1 - y0,
    L = Math.hypot(dx, dy);
  if (L < 4) return;
  const nx = -dy / L,
    ny = dx / L;

  if (TH.white) {
    a *= 0.45;
    rgb = "255,222,160";
  }
  const o = g.globalCompositeOperation;
  g.globalCompositeOperation = TH.white ? "source-over" : "lighter";
  const gr = g.createLinearGradient(x0, y0, x1, y1);
  gr.addColorStop(0, col(rgb, a * 0.9));
  gr.addColorStop(0.75, col(rgb, a * 0.45));
  gr.addColorStop(1, col(rgb, 0));
  g.fillStyle = gr;
  g.beginPath();
  g.moveTo(x0 + nx * r0, y0 + ny * r0);
  g.lineTo(x1 + nx * r1, y1 + ny * r1);
  g.quadraticCurveTo(x1 + (dx / L) * r1 * 1.2, y1 + (dy / L) * r1 * 1.2, x1 - nx * r1, y1 - ny * r1);
  g.lineTo(x0 - nx * r0, y0 - ny * r0);
  g.closePath();
  g.fill();
  g.globalCompositeOperation = o;
  if (!TH.white) glow(g, x1, y1, r1 * 1.6, a * 1.4);
}

function flame(g, x, y, s, t, lv = 1) {
  if (lv <= 0.01) return;
  const f = 1 + Math.sin(t * 7.3) * 0.06 + Math.sin(t * 13.1 + 1) * 0.04,
    h = 5.2 * s * f * (0.7 + 0.3 * lv),
    w = 1.9 * s;
  glow(g, x, y - h * 0.35, 26 * s * (0.6 + 0.4 * lv), 0.32 * lv);
  glow(g, x, y - h * 0.3, 9 * s, 0.55 * lv, SPR.gold);
  g.fillStyle = col(GOLD, 0.85 * Math.min(1, lv + 0.2));
  g.beginPath();
  g.moveTo(x, y - h);
  g.quadraticCurveTo(x + w, y - h * 0.35, x, y);
  g.quadraticCurveTo(x - w, y - h * 0.35, x, y - h);
  g.fill();
  g.fillStyle = col(WARM, 0.95 * Math.min(1, lv + 0.3));
  g.beginPath();
  g.moveTo(x, y - h * 0.62);
  g.quadraticCurveTo(x + w * 0.45, y - h * 0.2, x, y);
  g.quadraticCurveTo(x - w * 0.45, y - h * 0.2, x, y - h * 0.62);
  g.fill();
}

function attention(card, k, mode) {
  const lv = mode === "night" ? lerp(1, 0.45, hold(k, 0.6, 1.8, 13.4, 14.6)) : 1;
  return {
    lv,
    say: mode === "say" ? hold(k, 2.4, 3, 6.6, 7.4) : 0,
    tap: card.pop && card.user ? hold(card.t - card.pop.t0, 0, 0.25, 1.6, 2.6) : 0,
  };
}
function steps(g, names, cur, a = 1) {
  g.font = F(11);
  const gap = 13,
    ws = names.map((n) => g.measureText(n).width),
    tot = ws.reduce((s, v) => s + v, 0) + gap * (names.length - 1);
  let x = (W - tot) / 2;
  const y = 18;
  {
    const gr = g.createLinearGradient(0, 0, 0, y + 20);
    gr.addColorStop(0, col(TH.box, 0.66 * a));
    gr.addColorStop(0.6, col(TH.box, 0.42 * a));
    gr.addColorStop(1, col(TH.box, 0));
    g.fillStyle = gr;
    g.fillRect(0, 0, W, y + 20);
  }
  names.forEach((n, i) => {
    const on = i === cur;
    tx(g, n, x + ws[i] / 2, y, on ? 12 : 11, on ? WARM : INK, a * (on ? 1 : i < cur ? 0.5 : 0.24));
    if (on) {
      g.fillStyle = col(dk(WARM), a);
      g.beginPath();
      g.arc(x + ws[i] / 2, y + 9, 1.4, 0, 7);
      g.fill();
    }
    x += ws[i] + gap;
  });
}
function tick(g, x, y, a, bad) {
  if (a <= 0.01) return;
  g.lineWidth = 1.1;
  g.beginPath();
  if (bad) {
    g.strokeStyle = col(RED, a);
    g.moveTo(x - 2.4, y - 2.4);
    g.lineTo(x + 2.4, y + 2.4);
    g.moveTo(x + 2.4, y - 2.4);
    g.lineTo(x - 2.4, y + 2.4);
  } else {
    g.strokeStyle = col(WARM, a);
    g.moveTo(x - 2.6, y);
    g.lineTo(x - 0.6, y + 2.2);
    g.lineTo(x + 2.8, y - 2.4);
  }
  g.stroke();
}
function poly(g, pts, c, a, w = 1) {
  if (a <= 0.01) return;
  g.beginPath();
  g.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) g.lineTo(pts[i][0], pts[i][1]);
  g.strokeStyle = col(c, a);
  g.lineWidth = w;
  g.stroke();
}
function bird(g, x, y, s, ph, a, c = INK) {
  if (a <= 0.01) return;
  const f = Math.sin(ph) * 0.9;
  g.beginPath();
  g.moveTo(x - s, y - s * 0.35 - f * s * 0.5);
  g.quadraticCurveTo(x - s * 0.45, y - s * 0.25 - f * s * 0.2, x, y);
  g.quadraticCurveTo(x + s * 0.45, y - s * 0.25 - f * s * 0.2, x + s, y - s * 0.35 - f * s * 0.5);
  g.strokeStyle = col(c, a);
  g.lineWidth = Math.max(0.7, s * 0.16);
  g.stroke();
}

const PEOPLE = [
  ["you", "你"],
  ["mom", "妈妈"],
  ["zhou", "老周"],
  ["dou", "豆子"],
  ["lin", "林医生"],
  ["qing", "阿青"],
];
const PN = Object.fromEntries(PEOPLE);
const M3 = ["怕黑，留一盏小灯", "生日 3 月 2 日", "青霉素过敏", "豆子是 2019 年冬天捡的", "不喜欢被叫全名"];
const M3S = ["怕黑留灯", "生日 3/2", "青霉素过敏", "豆子 2019 冬", "别叫全名"];
const M2 = [
  ["在出版社做排版", "zhou", "you"],
  ["每周三和妈妈视频", "mom", "you"],
  ["咖啡只喝美式", "you"],
  ["阿青在杭州", "qing"],
  ["老周是带你的前辈", "zhou"],
  ["豆子不吃鱼干", "dou"],
  ["住在离公司两站", "you"],
  ["妈妈在学游泳", "mom"],
  ["打雷的晚上睡不着", "you"],
  ["周末常去旧书店", "you"],
  ["有个弟弟在读大学", "you"],
  ["在找房子", "you"],
];
const M1 = [
  ["10/26 加班到十一点", "zhou", 26, "you"],
  ["10/25 豆子吐了一次", "dou", 25],
  ["10/25 和阿青吃火锅", "qing", 25],
  ["10/24 妈妈寄了柿子", "mom", 24],
  ["10/23 失眠到三点", "you", 23],
  ["10/22 封面改了三版", "zhou", 22],
  ["10/21 口腔溃疡又犯了", "lin", 21, "you"],
  ["10/20 豆子学会开柜门", "dou", 20],
  ["10/20 老周请喝奶茶", "zhou", 20],
  ["10/19 买了两本旧书", "you", 19],
  ["10/18 跑了 3 公里", "you", 18],
  ["10/18 想换个发型", "you", 18],
  ["10/17 下雨没带伞", "you", 17],
  ["10/16 新耳机到了", "you", 16],
  ["10/15 妈妈游泳会换气了", "mom", 15],
  ["10/14 阿青换了工作", "qing", 14],
  ["10/13 流水 17", "you", 13],
  ["10/12 流水 18", "you", 12],
];
const SEDN = [
  ["梦", "梦的本子"],
  ["旧", "旧版本"],
  ["否", "否决日志"],
  ["档", "归档"],
  ["收", "先不提的"],
];
const SAY = "妈妈说柿子快熟了",
  REPLY = "上周她寄的那箱吃完了吗？";
const GLY =
  "今天又加班到十一点先吃点东西再睡豆子把柜门打开了它学会了妈妈寄的柿子到了她上周三就说要寄嘴里又起溃疡了阿青说下个月来你们好久没见了我没有弟弟啦上次说错了最近不喝美式了改喝茶梦见下雪的操场";

const FOUND2 = 1,
  FOUND1 = 3;
const N_MERGE = 0,
  N_REPL = 2,
  N_VETO = 10,
  N_ARCH = 17,
  N_PROMO = 0;
const N_REPL_NEW = "最近改喝茶",
  N_DREAM = "梦见下雪的操场",
  N_ADD = "10/27 阿青说下个月来",
  N_PROMO_T = "常常加班到十一点";

const LINKS = [
  ["L1:0", "L1:4"],
  ["L1:4", "L1:6"],
  ["L1:6", "L3:2"],
  ["L1:3", "L2:1"],
  ["L2:1", "L2:7"],
  ["L1:3", "S:0"],
  ["L1:2", "L2:3"],
  ["L1:7", "L3:3"],
];

const LEN = { day: 12, say: 9.5, night: 15 };

const isoMD = (s) => {
  if (!s) return "";
  const [y, m, d] = s.split("-").map(Number);
  return (y === 2026 ? "" : y === 2025 ? "去年 " : "前年 ") + m + "/" + d;
};
const memText = (id) => {
  const m = id && MEM.all[id];
  return m ? m.text : "";
};
function sedWhy(b, x) {
  if (!x) return {};
  if (b === "dream") return { d: isoMD(x.date), t: x.near && x.near[0] ? "连着：" + memText(x.near[0]) : "" };
  if (b === "old" || b === "veto") return { t: x.why || "" };
  if (b === "fold")
    return { d: x.from ? isoMD(x.from) + "–" + isoMD(x.to).replace(/^(去年|前年) /, "") : "" };
  return {};
}
function nightWhy(k) {
  const N = MEM.night;
  if (!N) return "";
  if (k === "换新" && N.replace) return `凭据：最近一个月 ${N.replace.evidence.length} 条流水都在喝茶`;
  if (k === "撤回" && N.veto) return memText(N.veto.right) ? `对的是“${memText(N.veto.right)}”` : "";
  if (k === "记梦" && N.dream) return N.dream.why || "";
  if (k === "新增" && N.add) return memText(N.add.fact) ? `挂到“${memText(N.add.fact)}”那条上` : "";
  if (k === "归档" && N.archive) return memText(N.archive.id) ? `“${memText(N.archive.id)}”` : "";
  if (k === "升格" && N.promote) return `凭据：最近两个月提了 ${N.promote.evidence.length} 次`;
  return "";
}
const NIGHT_SUM = !DEMO
  ? []
  : [
      ["合并", "“加班到十一点”又多了一次，那条重了一点"],
      ["换新", "只喝美式 → 最近改喝茶（旧的放进沉淀）"],
      ["撤回", "“有个弟弟在读大学”——你说过不对"],
      ["记梦", "梦见下雪的操场"],
      ["新增", "10/27 阿青说下个月来"],
      ["归档", "最久没提起的一条流水"],
      ["升格", "常常加班到十一点：从流水变成事实"],
    ];
const SAYN = ["听到", "想起", "掂量", "带上", "回你"];
const NIGHTN = ["读日记", "拆成条", "核对", "合并换新", "记下来", "升格"];
const sayStep = (k) => (k < 1.4 ? 0 : k < 2.4 ? 1 : k < 3.3 ? 2 : k < 6 ? 3 : 4);
const nightStep = (k) => (k < 2.6 ? 0 : k < 4 ? 1 : k < 5.4 ? 2 : k < 9 ? 3 : k < 11 ? 4 : 5);

const NT = {
  merge: [5.4, 6.2],
  repl: [5.8, 6.8],
  replFall: [6.8, 8],
  veto: [6.2, 7],
  vetoFall: [7, 8.2],
  dream: [6.6, 7.8],
  add: [9, 9.8],
  arch: [9.3, 10.8],
  promo: [11, 13],
};
const splitAt = (i) => 2.6 + i * 0.2;
const checkAt = (i) => 4.05 + i * 0.24;
function checks(g, pos, k) {
  for (let i = 0; i < 5; i++) {
    const [x, y] = pos(i),
      t = checkAt(i),
      a = seg(k, t, t + 0.2) * (1 - seg(k, 5.4 + i * 0.1, 5.8 + i * 0.1));
    if (i === 2) {
      tick(g, x, y + 8, a * (1 - seg(k, 4.9, 5.05)), true);
      tick(g, x, y + 8, a * seg(k, 5.05, 5.2));
    } else tick(g, x, y + 8, a);
  }
}

class Sp {
  constructor(v, k = 4, z = 1) {
    this.v = this.t = v;
    this.s = 0;
    this.k = k;
    this.z = z;
  }
  step(dt) {
    const k = this.k,
      d = this.t - this.v;
    this.s += (d * k * k - 2 * this.z * k * this.s) * dt;
    this.v += this.s * dt;
  }
  set(v) {
    this.v = this.t = v;
    this.s = 0;
  }
}

class Wob {
  constructor(w = 5, z = 0.12) {
    this.x = 0;
    this.v = 0;
    this.w = w;
    this.z = z;
  }
  kick(a) {
    this.v += a;
  }
  step(dt) {
    const a = -this.w * this.w * this.x - 2 * this.z * this.w * this.v;
    this.v += a * dt;
    this.x += this.v * dt;
  }
}

const FEEL = {
  L3: { w: 2.6, z: 0.16, rise: 2.6, fade: 0.32, carry: 1, light: WARM, f: 330, dur: 2.4 },
  L2: { w: 4.2, z: 0.1, rise: 4.5, fade: 0.5, carry: 1, light: WARM, f: 523, dur: 1.5 },
  L1: { w: 6.2, z: 0.07, rise: 7, fade: 0.85, carry: 1, light: WARM, f: 659, dur: 1.3 },
  S: { w: 3, z: 0.2, rise: 2, fade: 0.6, carry: 0, stop: true, light: MOON, f: 247, dur: 2 },
};
const feelOf = (id) => FEEL[String(id).split(":")[0]] || FEEL.L2;

class Spread {
  constructor(links) {
    this.links = links;
    this.adj = {};
    for (const [a, b] of links) {
      (this.adj[a] = this.adj[a] || []).push(b);
      (this.adj[b] = this.adj[b] || []).push(a);
    }
    this.tgt = {};
    this.act = {};
    this.sparks = [];
    this.on = null;
    this.dist = null;
    this.carry = null;
    this.skip = (id) => {
      const m = typeof MEM !== "undefined" && MEM.all[id];
      return m ? hidden(m.pid) : false;
    };
  }

  fire(id, amt = 1, now = 0, from = null, thresh = 0.22, depth = 0) {
    if (from && this.skip(id)) return;
    const f = feelOf(id);
    this.tgt[id] = Math.min(1.2, Math.max(this.tgt[id] || 0, amt));
    if (this.on) this.on(id, amt, from);
    // Preserve energy decay while bounding work on dense graphs.
    if (amt < thresh || f.stop || depth >= 3) return;
    amt = Math.min(amt, 1.35);
    const cr = this.carry ? this.carry(id) : 1;

    const nb = (this.adj[id] || [])
      .filter((o) => o !== from && !this.skip(o) && MEM.all[o])
      .map((o) => [o, this.dist ? this.dist(id, o) : 120])
      .sort((a, b) => a[1] - b[1])
      .slice(0, 6);

    for (const [o, d] of nb) {
      if (depth > 0 && this.sparks.length >= 48) break;
      if (this.sparks.length >= 64) break;
      if (this.sparks.some((s) => s.a === id && s.b === o && now - s.t0 < 0.4)) continue;
      this.sparks.push({
        a: id,
        b: o,
        t0: now,
        d: clamp(0.55 + d / 200, 0.7, 1.9) / clamp(amt, 0.7, 1),
        amt: amt * 0.62 * cr,
        th: thresh,
        depth,
        pressed: thresh === 0.12,
      });
    }
  }
  step(dt, now) {
    for (const k in this.tgt) {
      const f = feelOf(k);
      this.tgt[k] *= Math.exp(-dt * f.fade);
      const a = this.act[k] || 0,
        t = this.tgt[k];
      const rate = t > a ? f.rise * (0.4 + t) : f.fade * 1.7;
      this.act[k] = a + (t - a) * (1 - Math.exp(-dt * rate));
      if (t < 0.006 && this.act[k] < 0.006) {
        delete this.tgt[k];
        delete this.act[k];
      }
    }
    // Detach arrivals before firing them. Filtering the live array would
    // discard the next wave enqueued by fire() while the filter was running.
    const arrived = [];
    this.sparks = this.sparks.filter((s) => {
      if (now - s.t0 < s.d) return true;
      arrived.push(s);
      return false;
    });
    for (const s of arrived) this.fire(s.b, s.amt, now, s.a, s.th, s.depth + 1);
  }
  a(id) {
    return this.act[id] || 0;
  }
  clear() {
    this.tgt = {};
    this.act = {};
    this.sparks = [];
  }
}
let VISV = 0;
const hashS = (str) => {
  let h = 2166136261;
  for (let i = 0; i < str.length; i++) {
    h ^= str.charCodeAt(i);
    h = Math.imul(h, 16777619);
  }
  return h >>> 0;
};

const zOf = (D) => 1 / (1 - D);
const aim = (d, x, y) => [CX + (x - CX) / d, CY + (y - CY) / d];
const colMix = (c1, c2, u, a) => {
  const A = c1.split(","),
    B = c2.split(","),
    v = clamp(u, 0, 1);
  return (
    "rgba(" +
    Math.round(lerp(+A[0], +B[0], v)) +
    "," +
    Math.round(lerp(+A[1], +B[1], v)) +
    "," +
    Math.round(lerp(+A[2], +B[2], v)) +
    "," +
    clamp(a, 0, 1).toFixed(3) +
    ")"
  );
};

const OPT = {
  light: "moon",
  thread: "silver",
  dust: "on",
  fire: "new",
  sky: "bright",
  label: "line",
  flowers: "real",
  mist: "on",
  box: "open",
  stand: "plain",
  altar: "none",
  tint: "same",
  focus: "fixed",
  gem: "clear",
  bloom: "new",
  floor: "bush",
  moonc: "cool",
  glass: "soft",
  sedcam: "sink",
  dbox: "new",
  dui: "cool",
  idxn: "under",
  sgem: "cool",
  pose: "near",
  wdeep: "on",
  webn: "new",
  bfx: "disp",
  efog: "on",
  brim: "soft",
  webl: "less",
};

const OPT_DEF = Object.assign({}, OPT);

const OPT_GRP = [
  ["光影", ["light", "sky", "tint", "mist", "dust", "glass", "wdeep"]],
  ["珠帘", ["pose", "thread", "gem", "fire", "label", "focus"]],
  ["色散 · 雾", ["bfx", "brim", "efog"]],
  ["花", ["flowers", "floor", "bloom"], "flora"],
  ["沉淀", ["sedcam", "sgem", "box", "stand", "altar"]],
  ["暗版", ["moonc", "dbox", "dui"], "dark"],
  ["蛛网", ["webn", "webl"]],
  ["底栏", ["idxn"]],
];

const OPT_ONLY = {
  sky: "skyd",
  flowers: "flora",
  floor: "flora",
  bloom: "flora",
  box: "box",
  stand: "box",
  altar: "box",
  glass: "prism",
  moonc: "darkbox",
  dbox: "darkbox",
  dui: "dark",
  wdeep: "white",
};

const OPT_C = ["curtainW", "curtain"],
  OPT_CARD = {
    light: [...OPT_C, "web"],
    thread: [...OPT_C, "web"],
    dust: OPT_C,
    fire: [...OPT_C, "web"],
    sky: OPT_C,
    flowers: OPT_C,
    floor: OPT_C,
    bloom: OPT_C,
    mist: OPT_C,
    box: OPT_C,
    stand: OPT_C,
    altar: OPT_C,
    tint: OPT_C,
    focus: OPT_C,
    gem: OPT_C,
    moonc: ["curtain"],
    glass: [...OPT_C, "web"],
    sedcam: [...OPT_C, "web"],
    dbox: ["curtain"],
    dui: ["curtain", "web"],
    sgem: [...OPT_C, "web"],
    pose: OPT_C,
    wdeep: ["curtainW"],
    webn: ["web"],
    bfx: OPT_C,
    efog: OPT_C,
    brim: ["curtain"],
    webl: ["web"],
  };
const OPT_ONLY_T = {
  white: "白版才有",
  skyd: "暗版在花窗里才有",
  flora: "花窗里才有",
  box: "月光、彩窗里才有",
  prism: "彩窗里才有",
  dark: "暗版才有",
  darkbox: "暗版的月光、彩窗里才有",
};

const optOk = (only, theme) =>
  !only ||
  (only === "flora"
    ? OPT.light === "flora"
    : only === "box"
      ? OPT.light !== "flora"
      : only === "prism"
        ? OPT.light === "prism"
        : only === "dark"
          ? theme !== "white"
          : only === "white"
            ? theme !== "dark"
            : only === "darkbox"
              ? theme !== "white" && OPT.light !== "flora"
              : only === "skyd"
                ? theme !== "dark" || OPT.light === "flora"
                : true);
const OPTS = [
  [
    "light",
    "光",
    [
      ["moon", "月光"],
      ["prism", "彩窗"],
      ["flora", "花窗"],
    ],
  ],
  [
    "thread",
    "丝线",
    [
      ["silver", "银白"],
      ["gold", "浅金"],
      ["blood", "血红"],
    ],
  ],
  [
    "dust",
    "灰尘",
    [
      ["on", "飘着"],
      ["off", "没有"],
    ],
  ],
  [
    "fire",
    "火彩",
    [
      ["new", "新"],
      ["old", "旧"],
    ],
  ],
  [
    "sky",
    "天色",
    [
      ["bright", "明亮"],
      ["dim", "柔暗"],
      ["deep", "幽暗"],
    ],
  ],
  [
    "label",
    "标签",
    [
      ["line", "细字"],
      ["box", "卡片"],
    ],
  ],
  [
    "flowers",
    "两侧花",
    [
      ["real", "认得出"],
      ["new", "疏密"],
      ["old", "原来"],
    ],
  ],
  [
    "mist",
    "雾",
    [
      ["on", "薄雾"],
      ["off", "没有"],
    ],
  ],
  [
    "box",
    "首饰盒",
    [
      ["open", "开着"],
      ["shut", "点开才掀"],
    ],
  ],
  [
    "stand",
    "盒子下面",
    [
      ["plain", "素台"],
      ["cloth", "铺台布"],
      ["none", "没有台"],
    ],
  ],
  [
    "altar",
    "窗下",
    [
      ["none", "空着"],
      ["table", "长案"],
    ],
  ],
  [
    "tint",
    "底色",
    [
      ["same", "统一"],
      ["light", "随光"],
    ],
  ],
  [
    "focus",
    "对焦",
    [
      ["fixed", "固定"],
      ["breath", "呼吸"],
    ],
  ],
  [
    "gem",
    "宝石",
    [
      ["clear", "清透"],
      ["pale", "原来"],
    ],
  ],
  [
    "bloom",
    "地上的花",
    [
      ["new", "立体"],
      ["old", "原来"],
    ],
  ],
  [
    "floor",
    "地上",
    [
      ["bush", "花丛"],
      ["ring", "花环"],
    ],
  ],
  [
    "moonc",
    "月光",
    [
      ["cool", "冷银"],
      ["old", "原来"],
    ],
  ],
  [
    "glass",
    "彩窗",
    [
      ["soft", "柔和"],
      ["old", "原来"],
    ],
  ],
  [
    "sedcam",
    "点沉淀",
    [
      ["sink", "镜头下沉"],
      ["still", "不动"],
    ],
  ],
  [
    "dbox",
    "盒子",
    [
      ["new", "中性"],
      ["old", "原来"],
    ],
  ],
  [
    "dui",
    "界面",
    [
      ["cool", "冷色"],
      ["old", "原来"],
    ],
  ],
  [
    "idxn",
    "底栏数字",
    [
      ["under", "名字下面"],
      ["none", "不显示"],
    ],
  ],
  [
    "sgem",
    "浮起的宝石",
    [
      ["cool", "冷色整块"],
      ["old", "原来"],
    ],
  ],
  [
    "pose",
    "平时镜头",
    [
      ["near", "推近"],
      ["old", "原来"],
    ],
  ],
  [
    "wdeep",
    "白版深色",
    [
      ["on", "压一处"],
      ["old", "原来"],
    ],
  ],
  [
    "webn",
    "蛛网",
    [
      ["new", "新"],
      ["old", "原来"],
    ],
  ],
  [
    "webl",
    "杂线",
    [
      ["less", "少一点"],
      ["old", "原来"],
    ],
  ],
  [
    "bfx",
    "珠子",
    [
      ["disp", "淡色散"],
      ["off", "没有"],
    ],
  ],
  [
    "brim",
    "亮边",
    [
      ["soft", "收淡"],
      ["old", "原来"],
    ],
  ],
  [
    "efog",
    "四周",
    [
      ["on", "灰白薄雾"],
      ["off", "没有"],
    ],
  ],
];
const THREAD = { silver: "238,238,230", gold: "236,198,116", blood: "150,18,28" };

const THREAD_W = { silver: "253,253,255", gold: "168,124,46", blood: "140,20,30" };
const THREAD_SPR = {},
  thrSpr = (k) => THREAD_SPR[k] || (THREAD_SPR[k] = radial(THREAD[k], GLOW));
const RAIN_C = { silver: INK, gold: "228,190,110", blood: "132,14,24" };
const rainCol = () => RAIN_C[OPT.thread];
const rainA = () => (OPT.thread === "blood" ? 3.6 : OPT.thread === "gold" ? 3 : 1);

const beatOf = (t) => {
  const u = t % 1.15;
  return Math.exp(-Math.pow((u - 0.08) * 14, 2)) + 0.6 * Math.exp(-Math.pow((u - 0.34) * 14, 2));
};

const polLUT = (() => {
  const LAM = [440, 470, 500, 530, 560, 590, 620, 650],
    WT = [
      [0.25, 0, 1],
      [0, 0.2, 1],
      [0, 0.7, 0.6],
      [0.2, 1, 0.1],
      [0.6, 1, 0],
      [1, 0.7, 0],
      [1, 0.25, 0],
      [0.9, 0, 0],
    ],
    SUM = [0, 1, 2].map((c) => WT.reduce((a, w) => a + w[c], 0)),
    cache = new Map();
  return (th) => {
    const key = Math.round(th * 160);
    let L = cache.get(key);
    if (L) return L;
    L = new Uint8Array(256 * 3);
    const t2 = key / 160,
      c2 = Math.cos(t2) ** 2,
      cc = Math.cos(2 * t2);
    for (let q = 0; q < 256; q++) {
      const G = 120 + (q / 255) * 2200;
      let R = 0,
        Gn = 0,
        B = 0;
      for (let l = 0; l < 8; l++) {
        const sn = Math.sin((Math.PI * G) / LAM[l]),
          T = c2 - cc * sn * sn;
        R += T * WT[l][0];
        Gn += T * WT[l][1];
        B += T * WT[l][2];
      }
      R /= SUM[0];
      Gn /= SUM[1];
      B /= SUM[2];
      const m = (R + Gn + B) / 3;
      R = m + (R - m) * 1.6;
      Gn = m + (Gn - m) * 1.6;
      B = m + (B - m) * 1.6;
      const mx = Math.max(R, Gn, B, 0.05),
        k2 = 0.5 + 0.5 / mx;
      L[q * 3] = clamp(R * k2, 0, 1) * 255;
      L[q * 3 + 1] = clamp(Gn * k2, 0, 1) * 255;
      L[q * 3 + 2] = clamp(B * k2, 0, 1) * 255;
    }
    if (cache.size > 300) cache.clear();
    cache.set(key, L);
    return L;
  };
})();

function blurRGBA(A, w, h, r) {
  const R = Math.max(0, Math.round(r));
  if (!R) return A;
  const inv = 1 / (2 * R + 1),
    st = w * 4,
    a = new Float32Array(A),
    b = new Float32Array(A.length);
  for (let pass = 0; pass < 3; pass++) {
    for (let y = 0; y < h; y++) {
      const row = y * st;
      let s0 = 0,
        s1 = 0,
        s2 = 0,
        s3 = 0;
      for (let x = -R; x <= R; x++) {
        const o = row + (x < 0 ? 0 : x > w - 1 ? w - 1 : x) * 4;
        s0 += a[o];
        s1 += a[o + 1];
        s2 += a[o + 2];
        s3 += a[o + 3];
      }
      for (let x = 0; x < w; x++) {
        const o = row + x * 4,
          xi = x + R + 1,
          xo = x - R,
          oi = row + (xi > w - 1 ? w - 1 : xi) * 4,
          oo = row + (xo < 0 ? 0 : xo) * 4;
        b[o] = s0 * inv;
        b[o + 1] = s1 * inv;
        b[o + 2] = s2 * inv;
        b[o + 3] = s3 * inv;
        s0 += a[oi] - a[oo];
        s1 += a[oi + 1] - a[oo + 1];
        s2 += a[oi + 2] - a[oo + 2];
        s3 += a[oi + 3] - a[oo + 3];
      }
    }
    for (let x = 0; x < w; x++) {
      const cx = x * 4;
      let s0 = 0,
        s1 = 0,
        s2 = 0,
        s3 = 0;
      for (let y = -R; y <= R; y++) {
        const o = (y < 0 ? 0 : y > h - 1 ? h - 1 : y) * st + cx;
        s0 += b[o];
        s1 += b[o + 1];
        s2 += b[o + 2];
        s3 += b[o + 3];
      }
      for (let y = 0; y < h; y++) {
        const o = y * st + cx,
          yi = y + R + 1,
          yo = y - R,
          oi = (yi > h - 1 ? h - 1 : yi) * st + cx,
          oo = (yo < 0 ? 0 : yo) * st + cx;
        a[o] = s0 * inv;
        a[o + 1] = s1 * inv;
        a[o + 2] = s2 * inv;
        a[o + 3] = s3 * inv;
        s0 += b[oi] - b[oo];
        s1 += b[oi + 1] - b[oo + 1];
        s2 += b[oi + 2] - b[oo + 2];
        s3 += b[oi + 3] - b[oo + 3];
      }
    }
  }
  return a;
}

const TOLIN = Float32Array.from({ length: 256 }, (_, i) => Math.pow(i / 255, 2.2)),
  TOGAM = Float32Array.from({ length: 4097 }, (_, i) => Math.pow(i / 4096, 1 / 2.2) * 255);

function makeGlass(kind, tw, th, opt = {}) {
  tw = Math.round(tw);
  th = Math.round(th);
  const N = tw * th,
    cv = canvas(tw, th),
    g = cv.getContext("2d"),
    im = g.createImageData(tw, th);
  const mk = canvas(tw, th),
    mg = mk.getContext("2d"),
    cx = tw / 2;
  const outline = (q) => {
    q.beginPath();
    if (kind === "rose") {
      q.arc(cx, th / 2, tw / 2 - 1, 0, 7);
      return;
    }
    const a = kind === "cathedral" ? 0.3 : 0.26;
    q.moveTo(1, th - 1);
    q.lineTo(1, th * a);
    q.quadraticCurveTo(1, th * a * 0.3, cx, 1);
    q.quadraticCurveTo(tw - 1, th * a * 0.3, tw - 1, th * a);
    q.lineTo(tw - 1, th - 1);
    q.closePath();
  };
  mg.fillStyle = "#fff";
  outline(mg);
  mg.fill();
  const MASK = mg.getImageData(0, 0, tw, th).data;

  mg.clearRect(0, 0, tw, th);
  mg.strokeStyle = "#fff";
  mg.lineWidth = 2.4;
  outline(mg);
  mg.stroke();
  mg.lineWidth = 1.8;
  const rose = (x, y, r, n) => {
    mg.beginPath();
    mg.arc(x, y, r, 0, 7);
    mg.stroke();
    mg.beginPath();
    mg.arc(x, y, r * 0.34, 0, 7);
    mg.stroke();
    mg.beginPath();
    mg.arc(x, y, r * 0.7, 0, 7);
    mg.stroke();
    mg.beginPath();
    for (let i = 0; i < n; i++) {
      const a = (i / n) * Math.PI * 2;
      mg.moveTo(x + Math.cos(a) * r * 0.34, y + Math.sin(a) * r * 0.34);
      mg.lineTo(x + Math.cos(a) * r, y + Math.sin(a) * r);
    }
    mg.stroke();
  };
  if (kind === "rose") rose(cx, th / 2, tw / 2 - 1, 12);
  if (kind === "cathedral") {
    const ry = th * 0.25,
      rr = tw * 0.36;
    rose(cx, ry, rr, 8);
    mg.beginPath();
    for (const f of [1 / 3, 2 / 3]) {
      mg.moveTo(tw * f, th * 0.5);
      mg.lineTo(tw * f, th);
    }
    mg.moveTo(1, th * 0.48);
    mg.lineTo(tw - 1, th * 0.48);
    mg.stroke();
    mg.beginPath();
    for (let j = 0; j < 3; j++) {
      const x0 = (tw * j) / 3,
        x1 = (tw * (j + 1)) / 3;
      mg.moveTo(x0, th * 0.58);
      mg.quadraticCurveTo(x0, th * 0.5, (x0 + x1) / 2, th * 0.49);
      mg.quadraticCurveTo(x1, th * 0.5, x1, th * 0.58);
    }
    mg.stroke();
  }
  if (kind === "lancet") {
    rose(cx, th * 0.19, tw * 0.3, 6);
  }
  const FIX = mg.getImageData(0, 0, tw, th).data;

  const fixCv = canvas(tw, th);
  fixCv.getContext("2d").drawImage(mk, 0, 0);
  const fixDark = canvas(Math.max(4, Math.round(tw / 2)), Math.max(4, Math.round(th / 2)));
  {
    const q = fixDark.getContext("2d");
    q.drawImage(fixCv, 0, 0, fixDark.width, fixDark.height);
    q.globalCompositeOperation = "source-in";
    q.fillStyle = "rgb(4,6,5)";
    q.fillRect(0, 0, fixDark.width, fixDark.height);
  }

  const BANDS = [
    [0.3, 340, 460],
    [0.15, 470, 490],
    [0.15, 760, 800],
    [0.15, 1270, 1300],
    [0.15, 1380, 1440],
    [0.1, 1240, 1255],
  ];
  const palG = (v) => {
    let a = 0;
    for (const [w, g0, g1] of BANDS) {
      if (v < a + w) {
        const G = g0 + ((v - a) / w) * (g1 - g0);
        return Math.round(((G - 120) / 2200) * 255);
      }
      a += w;
    }
    return 40;
  };
  let sd = tw * 131 + th * 7 + kind.length;
  const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647,
    cs = Math.max(7, Math.min(tw, th) / 9),
    S = [];
  if (kind === "rose") {
    const R = tw / 2;
    for (let rr = cs * 0.6; rr < R; rr += cs * 0.8) {
      const n = 1 + Math.floor((rr * 0.5) / cs),
        G0 = rnd();
      for (let j = 0; j < n; j++) {
        const a = ((j + 0.5 + (rnd() - 0.5) * 0.5) / n) * (Math.PI / 6),
          r2 = rr + (rnd() - 0.5) * cs * 0.4,
          G = palG(G0 * 0.6 + rnd() * 0.4);
        for (let k = 0; k < 12; k++) {
          const aa = a + (k * Math.PI) / 6;
          S.push([cx + Math.cos(aa) * r2, th / 2 + Math.sin(aa) * r2, G]);
        }
      }
    }
  } else
    for (let y = cs / 2; y < th; y += cs)
      for (let x = cs / 2; x < cx + cs / 2; x += cs) {
        const px = Math.min(cx - 1, x + (rnd() - 0.5) * cs * 0.8),
          py = y + (rnd() - 0.5) * cs * 0.8,
          G = palG(rnd());
        S.push([px, py, G]);
        S.push([tw - px, py, G]);
      }
  const B = new Map(),
    bk = (x, y) => Math.floor(x / cs) + "," + Math.floor(y / cs);
  S.forEach((q, i) => {
    const k = bk(q[0], q[1]);
    if (!B.has(k)) B.set(k, []);
    B.get(k).push(i);
  });
  const CI = new Int16Array(N),
    LEAD = new Uint8Array(N),
    BR = S.map(() => 0.72 + rnd() * 0.28);
  for (let y = 0; y < th; y++)
    for (let x = 0; x < tw; x++) {
      const k = y * tw + x;
      if (MASK[k * 4 + 3] < 128) {
        CI[k] = -1;
        continue;
      }
      let d1 = 1e9,
        d2 = 1e9,
        i1 = 0;
      const bx = Math.floor(x / cs),
        by = Math.floor(y / cs);
      for (let j = -2; j <= 2; j++)
        for (let i = -2; i <= 2; i++) {
          const L = B.get(bx + i + "," + (by + j));
          if (!L) continue;
          for (const n of L) {
            const d = Math.hypot(S[n][0] - x, S[n][1] - y);
            if (d < d1) {
              d2 = d1;
              d1 = d;
              i1 = n;
            } else if (d < d2) d2 = d;
          }
        }
      CI[k] = i1;
      LEAD[k] = d2 - d1 < 1.15 || FIX[k * 4 + 3] > 90 ? 1 : 0;
    }
  const sw = Math.max(6, Math.round(tw / 5)),
    sh = Math.max(6, Math.round(th / 5)),
    soft = canvas(sw, sh),
    sg = soft.getContext("2d"),
    mid = canvas(Math.round(tw / 2), Math.round(th / 2)),
    mdg = mid.getContext("2d");

  const pw = Math.max(4, Math.round(tw / 3)),
    ph2 = Math.max(4, Math.round(th / 3)),
    pool = canvas(pw, ph2),
    pg = pool.getContext("2d"),
    pim = pg.createImageData(pw, ph2),
    poolS = canvas(Math.max(3, Math.round(pw / 3)), Math.max(3, Math.round(ph2 / 3))),
    psg = poolS.getContext("2d");

  const wb = canvas(tw, th),
    wbg = wb.getContext("2d"),
    wim = wbg.createImageData(wb.width, wb.height);
  const bl1 = canvas(Math.max(3, Math.round(tw / 4)), Math.max(3, Math.round(th / 4))),
    b1g = bl1.getContext("2d"),
    bl2 = canvas(Math.max(2, Math.round(tw / 8)), Math.max(2, Math.round(th / 8))),
    b2g = bl2.getContext("2d");
  const hot = canvas(wb.width, wb.height),
    hg = hot.getContext("2d");
  let hotKey = null;
  const cookie = canvas(96, 40),
    ckg = cookie.getContext("2d"),
    feather = canvas(96, 40);

  const ckT = TH.white ? canvas(96, 40) : null,
    ctg = ckT && ckT.getContext("2d");
  {
    const q = feather.getContext("2d"),
      fi = q.createImageData(96, 40),
      Dd = fi.data,
      sm = (e, x) => {
        const t2 = clamp(x / e, 0, 1);
        return t2 * t2 * (3 - 2 * t2);
      };
    for (let y = 0; y < 40; y++)
      for (let x = 0; x < 96; x++) {
        const u = (x + 0.5) / 96,
          v = (y + 0.5) / 40,
          o = (y * 96 + x) * 4;
        Dd[o] = Dd[o + 1] = Dd[o + 2] = 255;
        Dd[o + 3] = 255 * sm(0.14, u) * sm(0.14, 1 - u) * sm(0.22, v) * sm(0.1, 1 - v);
      }
    q.putImageData(fi, 0, 0);
  }

  const hotspot = (az, el) => {
    const key = Math.round(az * 40) + "," + Math.round(el * 40);
    if (key === hotKey) return hot;
    hotKey = key;
    const w2 = hot.width,
      h2 = hot.height;
    hg.globalCompositeOperation = "source-over";
    hg.clearRect(0, 0, w2, h2);
    const gr = hg.createRadialGradient(
      w2 * (0.5 - az * 0.32),
      h2 * (0.32 + el * 0.16),
      0,
      w2 * (0.5 - az * 0.32),
      h2 * (0.32 + el * 0.16),
      w2 * 1.1,
    );
    gr.addColorStop(0, "rgba(222,230,244,1)");
    gr.addColorStop(0.5, "rgba(222,230,244,.35)");
    gr.addColorStop(1, "rgba(222,230,244,0)");
    hg.fillStyle = gr;
    hg.fillRect(0, 0, w2, h2);
    hg.globalCompositeOperation = "destination-in";
    hg.drawImage(wb, 0, 0);
    hg.globalCompositeOperation = "source-over";
    return hot;
  };
  let last = null;
  const blobs = [];
  let ckVer = 0;
  const paint = (a) => {
    if (last != null && Math.abs(a - last) < 0.02) return;
    last = a;
    const L = polLUT(a),
      D = im.data;
    for (let k = 0; k < N; k++) {
      const o = k * 4,
        ci = CI[k];
      if (ci < 0) {
        D[o + 3] = 0;
        continue;
      }
      if (LEAD[k]) {
        D[o] = 8;
        D[o + 1] = 10;
        D[o + 2] = 9;
        D[o + 3] = 235;
        continue;
      }

      const q = S[ci][2] * 3,
        b = BR[ci] * 0.78;
      D[o] = L[q] * b * 0.72 + 170 * 0.28 * b;
      D[o + 1] = L[q + 1] * b * 0.72 + 186 * 0.28 * b;
      D[o + 2] = L[q + 2] * b * 0.72 + 214 * 0.28 * b;
      D[o + 3] = 238;
    }
    g.putImageData(im, 0, 0);
    mdg.clearRect(0, 0, mid.width, mid.height);
    mdg.drawImage(cv, 0, 0, mid.width, mid.height);
    sg.clearRect(0, 0, sw, sh);
    sg.drawImage(mid, 0, 0, sw, sh);

    {
      const md = D,
        mw = tw,
        mh = th,
        PH = new Float32Array(mw * mh * 4);
      for (let k = 0; k < mw * mh; k++) {
        const o = k * 4,
          al = md[o + 3] / 255;
        if (al < 0.002) continue;
        const r = TOLIN[md[o]],
          gg = TOLIN[md[o + 1]],
          bb = TOLIN[md[o + 2]],
          lw = 0.3 * r + 0.59 * gg + 0.11 * bb,
          bo = 1 + 1.6 * clamp((lw - 0.08) / 0.3, 0, 1);
        PH[o] = r * bo * al;
        PH[o + 1] = gg * bo * al;
        PH[o + 2] = bb * bo * al;
        PH[o + 3] = al;
      }
      const B = blurRGBA(PH, mw, mh, opt.winBlur != null ? opt.winBlur : 3),
        W2 = wim.data;
      for (let k = 0; k < mw * mh; k++) {
        const o = k * 4,
          al = B[o + 3];
        W2[o + 3] = Math.min(1, al) * 255;
        if (al > 0.001) {
          const ia = 4096 / al;
          for (let c = 0; c < 3; c++) {
            const q = B[o + c] * ia;
            W2[o + c] = TOGAM[q > 4096 ? 4096 : q | 0];
          }
        }
      }
      wbg.putImageData(wim, 0, 0);
      b1g.clearRect(0, 0, bl1.width, bl1.height);
      b1g.drawImage(wb, 0, 0, bl1.width, bl1.height);
      b2g.clearRect(0, 0, bl2.width, bl2.height);
      b2g.drawImage(bl1, 0, 0, bl2.width, bl2.height);
      hotKey = null;
    }

    {
      const F = opt.floor || { wN: 120, wF: 50, y0: 0, y1: 44 },
        CW = cookie.width,
        CH = cookie.height,
        Hs = Math.max(20, F.y1 - F.y0);
      ckg.globalCompositeOperation = "source-over";
      ckg.globalAlpha = 1;
      ckg.clearRect(0, 0, CW, CH);
      ckg.globalCompositeOperation = "lighter";
      blobs.length = 0;
      ckVer++;
      if (ctg) {
        ctg.globalCompositeOperation = "source-over";
        ctg.globalAlpha = 1;
        ctg.clearRect(0, 0, CW, CH);
        ctg.globalCompositeOperation = "lighter";
      }
      for (let i = 0; i < S.length; i++) {
        const hs = (((i * 2654435761) >>> 0) % 1000) / 1000;
        if (hs > (opt.blobKeep || 0.32)) continue;
        const u = S[i][0] / tw,
          v = S[i][1] / th,
          kk =
            Math.min(th - 1, Math.max(0, Math.floor(S[i][1]))) * tw +
            Math.min(tw - 1, Math.max(0, Math.floor(S[i][0])));
        if (CI[kk] < 0) continue;
        const q = S[i][2] * 3,
          br = Math.min(1, BR[i] * 1.15),
          r0 = L[q] * br,
          g0 = L[q + 1] * br,
          b0 = L[q + 2] * br,
          lum = (0.3 * r0 + 0.59 * g0 + 0.11 * b0) / 255,
          tr = (0.15 + 0.85 * Math.pow(lum, 1.3)) * ((i * 7919) % 100 < 15 ? 0.12 : 1);
        const dist = 1 - v,
          ws = F.wF + (F.wN - F.wF) * (1 - v),
          bw = (opt.blobW || 7) * (1 + 1.2 * dist),
          rx = bw / (ws / CW),
          ry = (bw * 0.5) / (Hs / CH),
          al = Math.min(1, (((opt.blobA || 1.2) * tr) / Math.pow(1 + 1.2 * dist, 2)) * 2.2);
        const gr = ckg.createRadialGradient(0, 0, 0, 0, 0, 1),
          rgb = Math.round(r0) + "," + Math.round(g0) + "," + Math.round(b0);
        gr.addColorStop(0, col(rgb, al));
        gr.addColorStop(0.45, col(rgb, al * 0.6));
        gr.addColorStop(1, col(rgb, 0));
        ckg.save();
        ckg.translate(u * CW, v * CH);
        ckg.scale(rx, ry);
        ckg.fillStyle = gr;
        ckg.fillRect(-1, -1, 2, 2);
        ckg.restore();
        blobs.push([u * CW, v * CH, rx, ry, r0, g0, b0, al]);

        if (ctg) {
          const m = Math.max(r0, g0, b0, 1),
            pv = (v) => Math.round((v / m) * 255 * 0.6 + 255 * 0.4),
            rgbN = pv(r0) + "," + pv(g0) + "," + pv(b0),
            gt = ctg.createRadialGradient(0, 0, 0, 0, 0, 1);
          gt.addColorStop(0, col(rgbN, al));
          gt.addColorStop(0.45, col(rgbN, al * 0.6));
          gt.addColorStop(1, col(rgbN, 0));
          ctg.save();
          ctg.translate(u * CW, v * CH);
          ctg.scale(rx, ry);
          ctg.fillStyle = gt;
          ctg.fillRect(-1, -1, 2, 2);
          ctg.restore();
        }
      }
      ckg.globalCompositeOperation = "destination-out";
      ckg.globalAlpha = 0.5;
      ckg.drawImage(fixCv, 0, 0, CW, CH);
      ckg.globalAlpha = 1;
      ckg.globalCompositeOperation = "destination-in";
      ckg.drawImage(feather, 0, 0);
      ckg.globalCompositeOperation = "source-over";
      if (ctg) {
        ctg.globalCompositeOperation = "destination-out";
        ctg.globalAlpha = 0.5;
        ctg.drawImage(fixCv, 0, 0, CW, CH);
        ctg.globalAlpha = 1;
        ctg.globalCompositeOperation = "destination-in";
        ctg.drawImage(feather, 0, 0);
        ctg.globalCompositeOperation = "source-over";
      }
    }
    {
      const P2 = pim.data;
      for (let y = 0; y < ph2; y++)
        for (let x = 0; x < pw; x++) {
          const k =
              Math.min(th - 1, Math.floor(((y + 0.5) * th) / ph2)) * tw +
              Math.min(tw - 1, Math.floor(((x + 0.5) * tw) / pw)),
            ci = CI[k],
            o = (y * pw + x) * 4;
          if (ci < 0) {
            P2[o + 3] = 0;
            continue;
          }
          const q = S[ci][2] * 3,
            b = BR[ci];
          P2[o] = L[q] * b;
          P2[o + 1] = L[q + 1] * b;
          P2[o + 2] = L[q + 2] * b;
          P2[o + 3] = 255;
        }
      pg.putImageData(pim, 0, 0);
      psg.clearRect(0, 0, poolS.width, poolS.height);
      psg.drawImage(pool, 0, 0, poolS.width, poolS.height);
    }
  };

  const colorAt = (u, v) => {
    const x = Math.floor(clamp(u, 0, 0.999) * tw),
      y = Math.floor(clamp(v, 0, 0.999) * th),
      ci = CI[y * tw + x];
    if (ci < 0) return null;
    const L = polLUT(last || 0),
      q = S[ci][2] * 3;
    return [L[q], L[q + 1], L[q + 2]];
  };

  const rays = [];
  for (let n = 0; n < 400 && rays.length < 26; n++) {
    const u = 0.08 + rnd() * 0.84,
      v = 0.06 + rnd() * 0.9,
      k = Math.floor(v * th) * tw + Math.floor(u * tw);
    if (CI[k] < 0 || LEAD[k]) continue;
    rays.push({ u, v, w: 0.015 + Math.pow(rnd(), 2) * 0.07, ph: rnd() * 6.28, sp: 0.2 + rnd() * 0.5 });
  }

  const vol = canvas(48, 128);
  {
    const col2 = new Float32Array(48);
    for (let x = 0; x < tw; x++) {
      let sum = 0;
      for (let y = 0; y < th; y++) {
        const k = y * tw + x;
        if (CI[k] >= 0 && !(FIX[k * 4 + 3] > 90)) sum += LEAD[k] ? 0.35 : 1;
      }
      col2[Math.min(47, Math.floor((x / tw) * 48))] += sum;
    }
    let mx = 0;
    for (const v of col2) mx = Math.max(mx, v);
    const sm = Array.from(col2, (v, i) => ((col2[i - 1] ?? v) + v * 2 + (col2[i + 1] ?? v)) / 4 / (mx || 1));
    const q = vol.getContext("2d"),
      vi = q.createImageData(48, 128),
      VD = vi.data;
    for (let j = 0; j < 128; j++) {
      const v = j / 127,
        along = Math.min(1, v / 0.07) * Math.max(0.35, Math.exp(-1.1 * v)) * Math.min(1, (1 - v) / 0.04),
        spread = 0.5 + 0.5 * v;
      for (let i = 0; i < 48; i++) {
        const u = (i + 0.5) / 48,
          prof =
            Math.pow(sm[i], 1.6) * (1 - spread * 0.5) +
            spread * 0.5 * Math.pow(sm.reduce((a2, b2) => a2 + b2, 0) / 48, 1.6),
          edge = Math.exp(-Math.pow(u - 0.5, 2) / (2 * 0.3 * 0.3)),
          o = (j * 48 + i) * 4;
        VD[o] = 198;
        VD[o + 1] = 210;
        VD[o + 2] = 230;
        VD[o + 3] = 255 * along * prof * edge;
      }
    }
    q.putImageData(vi, 0, 0);
  }

  const ckAt = (u, v) => {
    const x = u * cookie.width,
      y = v * cookie.height;
    let R = 0,
      Gs = 0,
      B = 0,
      A = 0;
    for (const [bx, by, rx, ry, r0, g0, b0, al] of blobs) {
      const dx = (x - bx) / rx,
        dy = (y - by) / ry,
        d2 = dx * dx + dy * dy;
      if (d2 >= 1) continue;
      const d = Math.sqrt(d2),
        w = al * (d < 0.45 ? 1 - (0.4 * d) / 0.45 : (0.6 * (1 - d)) / 0.55);
      R += r0 * w;
      Gs += g0 * w;
      B += b0 * w;
      A += w;
    }
    return A > 0.001
      ? [Math.min(255, R / A) | 0, Math.min(255, Gs / A) | 0, Math.min(255, B / A) | 0, Math.min(1, A)]
      : [0, 0, 0, 0];
  };
  return {
    cv,
    wb,
    bl1,
    bl2,
    fixDark,
    hotspot,
    cookie,
    cookieT: ckT,
    soft,
    pool,
    poolS,
    paint,
    colorAt,
    rays,
    vol,
    ckAt,
    ver: () => ckVer,
  };
}

function quadImage(g, img, P00, P10, P01, P11, n = 1) {
  const iw = img.width,
    ih = img.height;
  for (let i = 0; i < n; i++) {
    const v0 = i / n,
      v1 = (i + 1) / n,
      vm = (v0 + v1) / 2,
      M0 = mixP(mixP(P00, P01, v0), mixP(P10, P11, v0), 0.5),
      M1 = mixP(mixP(P00, P01, v1), mixP(P10, P11, v1), 0.5),
      L = mixP(P00, P01, vm),
      Rr = mixP(P10, P11, vm),
      hx = Rr[0] - L[0],
      hy = Rr[1] - L[1];
    g.save();
    g.transform(hx, hy, M1[0] - M0[0], M1[1] - M0[1], M0[0] - hx / 2, M0[1] - hy / 2);
    g.drawImage(img, 0, v0 * ih, iw, (v1 - v0) * ih, 0, 0, 1, 1);
    g.restore();
  }
}
const glassOf = (cfg) =>
  cfg._g || (cfg._g = makeGlass(cfg.kind, cfg.rect[2] * (cfg.res || 1), cfg.rect[3] * (cfg.res || 1), cfg));
const glassK = (c) => (c.card.pz ? c.card.pz.k.v : 0);

function beamTex(G) {
  const v = G.ver();
  if (G._bt && G._bt.v === v) return G._bt;

  const W2 = G.wb.width,
    H2 = G.wb.height,
    sm = canvas(W2, Math.max(4, Math.round(H2 / 10))),
    sq = sm.getContext("2d");
  sq.drawImage(G.wb, 0, 0, W2, sm.height);
  sq.globalAlpha = 0.6;
  sq.drawImage(G.cv, 0, 0, W2, sm.height);
  sq.globalAlpha = 1;
  const cv = canvas(W2, H2),
    q = cv.getContext("2d");
  q.imageSmoothingQuality = "high";
  q.drawImage(sm, 0, 0, W2, H2);

  {
    const fm = canvas(W2, sm.height),
      fq = fm.getContext("2d");
    fq.drawImage(G.fixDark, 0, 0, W2, sm.height);
    q.globalCompositeOperation = "destination-out";
    q.globalAlpha = 0.55;
    q.drawImage(fm, 0, 0, W2, H2);
    q.globalAlpha = 1;
  }

  q.globalCompositeOperation = "source-atop";
  for (const [x0, rgb] of [
    [0, "255,150,110"],
    [1, "120,170,255"],
  ]) {
    const gr = q.createLinearGradient(x0 ? W2 : 0, 0, x0 ? W2 * 0.78 : W2 * 0.22, 0);
    gr.addColorStop(0, `rgba(${rgb},.55)`);
    gr.addColorStop(1, `rgba(${rgb},0)`);
    q.fillStyle = gr;
    q.fillRect(0, 0, W2, H2);
  }
  q.globalCompositeOperation = "source-over";

  if ("filter" in q) {
    const t2 = canvas(W2, H2),
      tq = t2.getContext("2d");
    tq.filter = "saturate(1.7)";
    tq.drawImage(cv, 0, 0);
    q.clearRect(0, 0, W2, H2);
    q.drawImage(t2, 0, 0);
  }
  const cw = canvas(W2, H2),
    wq = cw.getContext("2d");
  wq.drawImage(cv, 0, 0);
  wq.globalCompositeOperation = "screen";
  wq.fillStyle = "rgb(140,140,150)";
  wq.fillRect(0, 0, W2, H2);
  wq.globalCompositeOperation = "destination-in";
  wq.drawImage(cv, 0, 0);
  return (G._bt = { v, cv, cw });
}

let GSOFT = null;

function winMask(G, rgb) {
  const M = G._mask || (G._mask = {});
  if (M[rgb]) return M[rgb];
  const cv = canvas(G.wb.width, G.wb.height),
    q = cv.getContext("2d");
  q.drawImage(G.wb, 0, 0);
  q.globalCompositeOperation = "source-in";
  q.fillStyle = `rgb(${rgb})`;
  q.fillRect(0, 0, cv.width, cv.height);
  return (M[rgb] = cv);
}
function glassSoft(G, k) {
  const W2 = Math.max(2, G.cv.width >> 1),
    H2 = Math.max(2, G.cv.height >> 1);
  if (!GSOFT || GSOFT.width !== W2 || GSOFT.height !== H2) GSOFT = canvas(W2, H2);
  const q = GSOFT.getContext("2d");
  q.globalCompositeOperation = "source-over";
  q.clearRect(0, 0, W2, H2);
  q.imageSmoothingQuality = "high";
  q.drawImage(G.cv, 0, 0, W2, H2);
  q.globalCompositeOperation = "saturation";
  q.globalAlpha = k;
  q.fillStyle = "#808080";
  q.fillRect(0, 0, W2, H2);
  q.globalAlpha = 1;
  q.globalCompositeOperation = "destination-in";
  q.drawImage(G.cv, 0, 0, W2, H2);
  q.globalCompositeOperation = "source-over";
  return GSOFT;
}
function glassWin(c, cfg, a = 1) {
  const pz = c.card.pz,
    K = glassK(c) * a;
  if (K < 0.01) return;
  const G = glassOf(cfg),
    g = c.g;
  G.paint(pz.th.v);
  const [x, y, w, h] = cfg.rect,
    f = pz.f.v,
    wa = (cfg.winA || 1) * K,
    SO = OPT.glass === "soft",
    GC = SO ? glassSoft(G, TH.white ? 0.25 : 0.55) : G.cv;

  if (TH.white) {
    c.W(cfg.d);

    {
      const HL = winHalo(G);
      if (HL) {
        g.globalAlpha = Math.min(1, 0.8 * wa);
        g.drawImage(HL.cv, x - w * HL.px, y - h * HL.py, w * (1 + HL.px * 2), h * (1 + HL.py * 2));
      }
    }
    g.globalAlpha = Math.min(1, 0.95 * wa);
    g.drawImage(skyWin(G), x, y, w, h);

    g.globalAlpha = Math.min(1, (0.08 + 0.03 * f) * wa * (SO ? 1.6 : 1));
    g.drawImage(G.wb, x, y, w, h);
    g.globalAlpha = Math.min(1, 0.3 * wa * (SO ? 0.75 : 1));
    g.drawImage(GC, x, y, w, h);
    g.globalAlpha = Math.min(1, 0.2 * wa * (SO ? 0.6 : 1));
    g.drawImage(G.fixDark, x, y, w, h);

    g.globalCompositeOperation = "lighter";
    g.globalAlpha = Math.min(1, (0.1 + 0.03 * f) * wa);
    g.drawImage(G.bl1, x - w * 0.08, y - h * 0.08, w * 1.16, h * 1.16);
    g.globalAlpha = Math.min(1, (0.07 + 0.02 * f) * wa);
    g.drawImage(G.bl2, x - w * 0.45, y - h * 0.45, w * 1.9, h * 1.9);
    g.globalAlpha = Math.min(1, 0.08 * wa);
    g.drawImage(G.hotspot(pz.az || 0, pz.el || 0), x, y, w, h);
    g.globalAlpha = Math.min(1, 0.1 * wa);
    g.drawImage(skyWin(G), x, y, w, h);
    g.globalCompositeOperation = "source-over";
    if (SO) {
      g.globalAlpha = Math.min(1, 0.26 * wa);
      g.drawImage(winMask(G, "240,240,246"), x, y, w, h);
    }
    g.globalAlpha = 1;
    return;
  }

  c.W(cfg.d);
  g.globalAlpha = Math.min(1, 0.3 * wa * (SO ? 0.8 : 1));
  g.drawImage(GC, x, y, w, h);
  g.globalAlpha = Math.min(1, 0.15 * wa * (SO ? 2 : 1));
  g.drawImage(G.wb, x, y, w, h);
  g.globalAlpha = Math.min(1, 0.6 * wa * (SO ? 0.55 : 1));
  g.drawImage(G.fixDark, x, y, w, h);
  g.globalCompositeOperation = "lighter";
  g.globalAlpha = Math.min(1, (0.3 + 0.06 * f) * wa * (SO ? 0.62 : 1));
  g.drawImage(GC, x, y, w, h);
  g.globalAlpha = Math.min(1, 0.1 * wa * (SO ? 1.8 : 1));
  g.drawImage(G.wb, x, y, w, h);
  g.globalAlpha = Math.min(1, (0.08 + 0.04 * f) * wa);
  g.drawImage(G.hotspot(pz.az || 0, pz.el || 0), x, y, w, h);
  g.globalAlpha = (0.07 + 0.03 * f) * wa * (SO ? 1.5 : 1);
  g.drawImage(G.bl1, x - w * 0.15, y - h * 0.15, w * 1.3, h * 1.3);
  g.globalAlpha = (0.035 + 0.02 * f) * wa * (SO ? 1.4 : 1);
  g.drawImage(G.bl2, x - w * 0.5, y - h * 0.5, w * 2, h * 2);
  g.globalCompositeOperation = "source-over";
  if (SO) {
    g.globalAlpha = Math.min(1, 0.28 * wa);
    g.drawImage(winMask(G, TH.fog), x, y, w, h);
  }
  g.globalAlpha = 1;
}

const HALO_P = 0.5;
function winHalo(G) {
  if (G._halo) return G._halo;
  if (!(G.ver() > 0)) return null;
  const w0 = G.wb.width,
    h0 = G.wb.height,
    s0 = 96 / Math.max(w0, h0),
    w = Math.round(w0 * s0),
    h = Math.round(h0 * s0),
    px = Math.round(w * HALO_P),
    py = Math.round((h * HALO_P * w0) / h0);
  const cv = canvas(w + px * 2, h + py * 2),
    q = cv.getContext("2d");
  q.drawImage(G.wb, px, py, w, h);
  q.globalCompositeOperation = "source-in";
  q.fillStyle = "rgb(255,255,255)";
  q.fillRect(0, 0, cv.width, cv.height);
  q.globalCompositeOperation = "source-over";
  let out = cv;
  for (let i = 0; i < 4; i++) {
    const b = canvas(cv.width, cv.height),
      bq = b.getContext("2d");
    if ("filter" in bq) {
      bq.filter = `blur(${Math.round(w * 0.09)}px)`;
      bq.drawImage(out, 0, 0);
    } else {
      const sm = canvas(Math.max(2, cv.width >> 3), Math.max(2, cv.height >> 3));
      sm.getContext("2d").drawImage(out, 0, 0, sm.width, sm.height);
      bq.drawImage(sm, 0, 0, cv.width, cv.height);
    }
    out = b;
    if ("filter" in bq) break;
  }
  return (G._halo = { cv: out, px: px / w, py: py / h });
}

function skyWin(G) {
  if (G._sky) return G._sky;
  const W2 = G.wb.width,
    H2 = G.wb.height,
    cv = canvas(W2, H2),
    q = cv.getContext("2d");
  const gr = q.createLinearGradient(0, 0, 0, H2);
  gr.addColorStop(0, "#dfe8f5");
  gr.addColorStop(0.55, "#eef2f9");
  gr.addColorStop(1, "#f6f7fb");
  q.fillStyle = gr;
  q.fillRect(0, 0, W2, H2);
  let sd = 5;
  const rr = () => (sd = (sd * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 9; i++) {
    const cx = rr() * W2,
      cy = H2 * (0.15 + rr() * 0.6),
      rx = W2 * (0.18 + rr() * 0.25),
      ry = rx * (0.35 + rr() * 0.2),
      g2 = q.createRadialGradient(0, 0, 0, 0, 0, 1);
    g2.addColorStop(0, "rgba(255,255,255,.95)");
    g2.addColorStop(0.6, "rgba(255,255,255,.5)");
    g2.addColorStop(1, "rgba(255,255,255,0)");
    q.save();
    q.translate(cx, cy);
    q.scale(rx, ry);
    q.fillStyle = g2;
    q.fillRect(-1, -1, 2, 2);
    q.restore();
  }
  q.globalCompositeOperation = "destination-in";
  q.drawImage(G.wb, 0, 0);
  q.globalCompositeOperation = "source-over";
  return (G._sky = cv);
}

function glassQuads(c, cfg) {
  const pz = c.card.pz,
    [x, y, w, h] = cfg.rect,
    F = cfg.floor,
    P = (d, X, Y) => c.P(d, X, Y);

  const win = [P(cfg.d, x, y), P(cfg.d, x + w, y), P(cfg.d, x, y + h), P(cfg.d, x + w, y + h)],
    f = pz.f.v,
    sq = 1 - 0.12 * f,
    az = pz.az || 0,
    el = pz.el || 0;
  const sk = F.sk + az * (F.ask || 46),
    sh = az * (F.ax || 56),
    len = clamp(1 - 0.38 * el, 0.5, 1.5),
    yF = F.y0 - el * 5,
    yN = yF + (F.y1 - F.y0) * len * sq,
    wN = F.wN * (1 - 0.12 * el) * sq,
    wF = F.wF * sq;
  const xF = F.x + sh * 0.45 - sk / 2,
    xN = F.x + sh + sk / 2;
  const fw = [
      [xN - wN / 2, yN],
      [xN + wN / 2, yN],
      [xF - wF / 2, yF],
      [xF + wF / 2, yF],
    ],
    flo = fw.map(([X, Y]) => P(F.d, X, Y));
  return { win, flo, fw };
}

function floorWarp(G, Q) {
  const [nl, nr, fl, fr] = Q,
    x0 = Math.min(nl[0], fl[0]) - 1,
    x1 = Math.max(nr[0], fr[0]) + 1,
    yT = Math.min(fl[1], nl[1]),
    yB = Math.max(fl[1], nl[1]);
  const key = Q.map((p) => Math.round(p[0] * 2) + "," + Math.round(p[1] * 2)).join(";") + "|" + G.ver();
  const C = G._fw;
  if (C && C.key === key) return C;
  const R = 2,
    w = Math.max(2, Math.ceil((x1 - x0) * R)),
    h = Math.max(2, Math.ceil((yB - yT) * R));
  let cv = C && C.cv;
  if (!cv || cv.width < w || cv.height < h)
    cv = canvas(Math.max(w, cv ? cv.width : 0) + 16, Math.max(h, cv ? cv.height : 0) + 8);
  const g = cv.getContext("2d"),
    CW = G.cookie.width,
    CH = G.cookie.height;
  g.setTransform(1, 0, 0, 1, 0, 0);
  g.globalCompositeOperation = "source-over";
  g.globalAlpha = 1;
  g.clearRect(0, 0, cv.width, cv.height);
  for (let j = 0; j < h; j++) {
    const y = yT + (j + 0.5) / R,
      v = clamp((nl[1] - y) / (nl[1] - fl[1] || 1), 0, 1),
      xl = lerp(nl[0], fl[0], v),
      xr = lerp(nr[0], fr[0], v);
    if (xr - xl < 0.2) continue;
    g.drawImage(
      G.cookieT || G.cookie,
      0,
      clamp(v * CH - 0.5, 0, CH - 1),
      CW,
      1,
      (xl - x0) * R,
      j,
      (xr - xl) * R,
      1,
    );
  }
  return (G._fw = { key, cv, x: x0, y: yT, w: w / R, h: h / R, sw: w, sh: h });
}

function glassFloor(c, cfg, a = 1) {
  const pz = c.card.pz,
    K = glassK(c) * a;
  if (K < 0.01) return;
  const G = glassOf(cfg),
    g = c.g,
    { flo, fw } = glassQuads(c, cfg),
    f = pz.f.v,
    F = cfg.floor;

  {
    const Wp = floorWarp(G, fw);
    c.W(F.d);
    g.globalCompositeOperation = TH.white ? "multiply" : "lighter";
    g.globalAlpha = Math.min(1, (0.85 + 0.15 * f) * K * (cfg.floorA || 1) * (TH.white ? 0.32 : 1.5));
    g.drawImage(Wp.cv, 0, 0, Wp.sw, Wp.sh, Wp.x, Wp.y, Wp.w, Wp.h);

    if (TH.white) {
      g.globalCompositeOperation = "screen";
      g.globalAlpha = Math.min(1, 0.5 * K);
      g.drawImage(Wp.cv, 0, 0, Wp.sw, Wp.sh, Wp.x, Wp.y, Wp.w, Wp.h);
    }
  }

  if (cfg.reflY) {
    const [x, y, w, h] = cfg.rect,
      BT = beamTex(G),
      o = g.globalCompositeOperation;
    c.W(cfg.d);
    g.save();
    g.translate(0, cfg.reflY);
    g.scale(1, -0.62);
    g.translate(0, -cfg.reflY);
    g.globalCompositeOperation = TH.white ? "multiply" : "lighter";
    const fadeA = TH.white ? 0.3 : 0.2;
    for (let i = 0; i < 4; i++) {
      const s = i / 4;
      g.globalAlpha = fadeA * K * (1 - s) * 0.5;
      g.drawImage(BT.cv, x + w * 0.04, y + h * s * 0.3, w * 0.92, h);
    }
    g.globalCompositeOperation = o;
    g.restore();
  }
  if (false && cfg.reflY) {
    const [x, y, w, h] = cfg.rect;
    c.W(cfg.d);
    g.save();
    g.translate(0, cfg.reflY);
    g.scale(1, -0.2);
    g.translate(0, -cfg.reflY);
    g.globalAlpha = 0.07 * K;
    g.drawImage(G.bl1, x - w * 0.05, y, w * 1.1, h);
    g.restore();
  }

  {
    const fx = (flo[2][0] + flo[3][0]) / 2,
      fy = Math.min(flo[2][1], flo[3][1]),
      ww = Math.abs(flo[3][0] - flo[2][0]) * 1.8 + 30;
    c.scr();
    g.globalAlpha = 0.05 * K;
    g.drawImage(G.bl2, fx - ww / 2, fy - 34, ww, 40);
  }

  g.globalCompositeOperation = TH.white ? "source-over" : "multiply";
  c.W(F.d);
  if (!TH.white) {
    g.globalAlpha = Math.min(1, 0.55 * K);
    g.drawImage(floorTiles(), -40, F.y0 - 14, 380, F.y1 - F.y0 + 40);
  }

  if (cfg.props) {
    const [x, y, w] = cfg.rect,
      wcx = x + w / 2,
      el = pz.el || 0;
    for (const P of cfg.props()) {
      const [px, py, pw] = P,
        dx = (px - wcx) * 0.18 + (pz.az || 0) * -6,
        L = pw * (1.1 + 0.7 * (1 - el)),
        cx2 = px + dx * 0.5,
        cy2 = py + L * 0.35;
      g.save();
      g.translate(cx2, cy2);
      g.rotate(Math.atan2(dx, L) * -0.6);
      g.scale(pw * 0.7, L * 0.55);
      g.globalAlpha = Math.min(1, (TH.white ? 0.4 : 0.9) * K);
      g.drawImage(TH.white ? SHADOW_W() : SHADOW_S(), -1, -1, 2, 2);
      g.restore();
    }
  }
  g.globalCompositeOperation = "source-over";
  g.globalAlpha = 1;
}

let SHADOW_C = null;
const SHADOW_S = () =>
  SHADOW_C ||
  (SHADOW_C = (() => {
    const cv = canvas(64),
      g = cv.getContext("2d"),
      gr = g.createRadialGradient(32, 32, 0, 32, 32, 32);
    gr.addColorStop(0, "rgb(96,100,108)");
    gr.addColorStop(0.6, "rgb(170,174,180)");
    gr.addColorStop(1, "rgb(255,255,255)");
    g.fillStyle = gr;
    g.fillRect(0, 0, 64, 64);
    return cv;
  })());
let SHADOW_WC = null;
const SHADOW_W = () =>
  SHADOW_WC ||
  (SHADOW_WC = radial(
    "96,100,114",
    [
      [0, 0.55],
      [0.6, 0.22],
      [1, 0],
    ],
    64,
  ));

const SPILL_C = new Map();
const spillSpr = (r, g2, b) => {
  const key = (r >> 4) + "," + (g2 >> 4) + "," + (b >> 4);
  let cv = SPILL_C.get(key);
  if (cv) return cv;
  if (SPILL_C.size > 200) SPILL_C.clear();
  cv = radial(
    (r >> 4) * 16 + 8 + "," + ((g2 >> 4) * 16 + 8) + "," + ((b >> 4) * 16 + 8),
    [
      [0, 1],
      [1, 0],
    ],
    32,
  );
  SPILL_C.set(key, cv);
  return cv;
};

let FLOOR_T = null;
function floorTiles() {
  if (FLOOR_T) return FLOOR_T;
  const w = 380,
    h = 80,
    cv = canvas(w * 2, h * 2),
    g = cv.getContext("2d");
  g.scale(2, 2);
  g.fillStyle = "#fff";
  g.fillRect(0, 0, w, h);
  let sd = 9;
  const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647;
  for (let i = 0; i < 900; i++) {
    g.fillStyle = `rgba(0,0,0,${0.03 + rnd() * 0.05})`;
    g.fillRect(rnd() * w, rnd() * h, 1 + rnd() * 2, 1);
  }
  g.strokeStyle = "rgba(40,40,40,.55)";
  g.lineWidth = 0.6;
  let y = 6,
    dy = 4;
  while (y < h) {
    g.beginPath();
    g.moveTo(0, y);
    g.lineTo(w, y);
    g.stroke();
    y += dy;
    dy *= 1.32;
  }
  for (let i = -12; i <= 12; i++) {
    g.beginPath();
    g.moveTo(w / 2 + i * 9, 0);
    g.lineTo(w / 2 + i * 34, h);
    g.stroke();
  }
  return (FLOOR_T = cv);
}

function glassSpill(c, cfg, a = 1) {
  const pz = c.card.pz,
    K = glassK(c) * a;
  if (K < 0.01 || !cfg.props) return;
  const G = glassOf(cfg),
    g = c.g,
    { flo } = glassQuads(c, cfg),
    F = cfg.floor;
  const nL = flo[0],
    nR = flo[1],
    fL = flo[2],
    fR = flo[3];
  for (const P of cfg.props()) {
    const [px, py, pw, ph] = P,
      sp = c.P(F.d, px, py),
      v = clamp((nL[1] - sp[1]) / (nL[1] - fL[1] || 1), -0.2, 1.2);
    if (v < 0 || v > 1) continue;
    const xl = lerp(nL[0], fL[0], v),
      xr = lerp(nR[0], fR[0], v),
      u = (sp[0] - xl) / (xr - xl || 1);
    if (u < -0.05 || u > 1.05) continue;
    const q = G.ckAt(clamp(u, 0, 1), clamp(v, 0, 1)),
      al = q[3];
    if (al < 0.05) continue;
    const top = c.P(F.d, px, py - ph * 0.55),
      r2 = Math.max(6, pw * c.s(F.d) * 0.9);
    c.scr();
    g.globalCompositeOperation = "lighter";
    g.globalAlpha = Math.min(1, 0.22 * al * K);
    g.drawImage(spillSpr(q[0], q[1], q[2]), top[0] - r2, top[1] - r2, r2 * 2, r2 * 2);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
  }
}

const HUES = Array.from({ length: 12 }, (_, i) => {
  const h = i / 12,
    f = (n) => {
      const k2 = (n + h * 12) % 12;
      return 0.62 - 0.5 * Math.max(-1, Math.min(k2 - 3, 9 - k2, 1));
    };
  return radial([f(0), f(8), f(4)].map((v) => Math.round(clamp(v, 0, 1) * 255)).join(","), GLOW, 32);
});

const FACET_C = [];
function facetSpr(hi) {
  if (FACET_C[hi]) return FACET_C[hi];
  const n = 40,
    cv = canvas(n),
    g = cv.getContext("2d"),
    h = hi / 12,
    f = (k) => {
      const t = (k + h * 12) % 12;
      return 0.62 - 0.5 * Math.max(-1, Math.min(t - 3, 9 - t, 1));
    };
  const c = [f(0), f(8), f(4)].map((v) => Math.round(clamp(v, 0, 1) * 255)),
    cw = c.map((v) => Math.round(v * 0.55 + 255 * 0.45)).join(","),
    cs = c.join(",");

  g.translate(n / 2, n / 2);
  g.beginPath();
  g.moveTo(0, -19);
  g.lineTo(5, -3);
  g.lineTo(1, 19);
  g.lineTo(-5, 2);
  g.closePath();
  const gr = g.createRadialGradient(0, 0, 0, 0, 0, 19);
  gr.addColorStop(0, `rgba(${cw},1)`);
  gr.addColorStop(0.5, `rgba(${cs},.9)`);
  gr.addColorStop(1, `rgba(${cs},0)`);
  g.fillStyle = gr;
  g.fill();
  return (FACET_C[hi] = cv);
}

function fireFacets(g, x, y, r, a, seed, ph) {
  if (a < 0.02 || r <= 0) return;
  const px = r * (CUR.k || 1);
  if (px < 16) {
    const hue = ((Math.floor((seed % 1) * 12 + ph * 1.6) % 12) + 12) % 12,
      ga0 = g.globalAlpha,
      rr = r * (0.8 + 0.3 * Math.min(1, px / 16));
    g.globalAlpha = Math.min(1, a * 0.4 * Math.min(1, px / 5));
    g.drawImage(HUES[hue], x - rr, y - rr * 1.05, rr * 2, rr * 2);
    g.globalAlpha = ga0;
    return;
  }

  const s = seed % 1,
    n = 4 + (Math.floor(seed * 97) % 4),
    ga = g.globalAlpha;
  for (let i = 0; i < n; i++) {
    const u = (s * 7.31 + i * 0.618) % 1,
      v = (s * 3.17 + i * 0.382) % 1,
      ang = u * 6.283 + TILT.a * (1 + v) + ph * (0.08 + 0.05 * v),
      d = r * (0.12 + 0.55 * v),
      hue = Math.floor(u * 12 + ph * 0.9 * (v > 0.5 ? 1 : -1) + 120) % 12,
      tw = Math.pow(Math.sin(ph * (1.1 + v) + i * 2.1) * 0.5 + 0.5, 2),
      sz = r * (0.16 + 0.12 * u);
    if (tw < 0.08) continue;
    g.save();
    g.globalAlpha = Math.min(1, a * tw);
    g.translate(x + Math.cos(ang) * d, y + Math.sin(ang) * d * 0.85);
    g.rotate(u * 9 + ph * 0.2);
    g.drawImage(facetSpr(hue), -sz / 2, -sz * 0.55, sz, sz * 1.1);
    g.restore();
  }
  g.globalAlpha = ga;
}

const RAYSPR = (() => {
  const mk = (rgb, wd = 32, ht = 128, sig = 0.26) => {
    const cv = canvas(wd, ht),
      g = cv.getContext("2d"),
      im = g.createImageData(wd, ht),
      D = im.data,
      [r, gg, b] = rgb;
    for (let j = 0; j < ht; j++) {
      const v = j / (ht - 1),
        along = Math.min(1, v / 0.07) * Math.max(0.35, Math.exp(-1.1 * v)) * Math.min(1, (1 - v) / 0.04);
      for (let i = 0; i < wd; i++) {
        const u = (i + 0.5) / wd - 0.5,
          across = Math.exp(-(u * u) / (2 * sig * sig)),
          o = (j * wd + i) * 4;
        D[o] = r;
        D[o + 1] = gg;
        D[o + 2] = b;
        D[o + 3] = 255 * across * along;
      }
    }
    g.putImageData(im, 0, 0);
    return cv;
  };
  const moon = [198, 210, 230],
    hues = Array.from({ length: 8 }, (_, i) => {
      const h = i / 8,
        f = (n) => {
          const k2 = (n + h * 12) % 12;
          return 0.55 - 0.45 * Math.max(-1, Math.min(k2 - 3, 9 - k2, 1));
        };
      return [f(0), f(8), f(4)].map((v) => clamp(v, 0, 1) * 255);
    });

  return {
    tint: hues.map((c) => mk(moon.map((m, k) => Math.round(m * 0.85 + c[k] * 0.15)))),
    moon: mk(moon),
    vol: mk(moon, 48, 128, 0.3),
    tintW: hues.map((c) =>
      mk(
        c.map((v) => Math.round(v * 0.5 + 255 * 0.5)),
        32,
        128,
        0.18,
      ),
    ),
    moonW: mk([236, 240, 252], 32, 128, 0.2),
  };
})();
const raySprFor = (C) => {
  const r = C[0] / 255,
    g = C[1] / 255,
    b = C[2] / 255,
    mx = Math.max(r, g, b),
    mn = Math.min(r, g, b);
  if (mx - mn < 0.08) return TH.white ? RAYSPR.moonW : RAYSPR.moon;
  let h = mx === r ? ((g - b) / (mx - mn)) % 6 : mx === g ? (b - r) / (mx - mn) + 2 : (r - g) / (mx - mn) + 4;
  h = (h / 6 + 1) % 1;
  return (TH.white ? RAYSPR.tintW : RAYSPR.tint)[Math.round(h * 8) % 8];
};

const slowN = (t) =>
  0.5 + 0.23 * Math.sin(t) + 0.17 * Math.sin(t * 2.31 + 1.7) + 0.1 * Math.sin(t * 3.7 + 0.4);

const GYRO = { az: 0, el: 0, saz: 0, sel: 0, g0: null, b0: null, t: 0, on: false, asked: false };

const TILT = { a: 0, e: 0, v: 0 };
function gyroAsk() {}
function gyroStep(dt) {
  if (!GYRO.on) return;
  const k = 1 - Math.exp(-(dt || 0.016) / 0.3);
  GYRO.saz += (GYRO.az - GYRO.saz) * k;
  GYRO.sel += (GYRO.el - GYRO.sel) * k;
}

function beamWTex(G) {
  if (G._bw) return G._bw;

  const vd = G.vol.getContext("2d").getImageData(0, 12, 48, 1).data,
    pr = Array.from({ length: 48 }, (_, i) => vd[i * 4 + 3] / 255),
    mx = Math.max(...pr, 0.01),
    avg = pr.reduce((a, b) => a + b, 0) / 48 / mx;
  const W2 = 48,
    H2 = 128,
    cv = canvas(W2, H2),
    q = cv.getContext("2d"),
    im = q.createImageData(W2, H2),
    D = im.data;
  for (let j = 0; j < H2; j++) {
    const v = j / (H2 - 1),
      along = Math.min(1, v / 0.05) * (1 - 0.62 * v) * Math.min(1, (1 - v) / 0.06),
      sp = Math.min(1, v * 1.4);
    for (let i = 0; i < W2; i++) {
      const u = (i + 0.5) / W2,
        p0 = Math.pow(pr[i] / mx, 0.7),
        pv = p0 * (1 - sp * 0.6) + avg * sp * 0.6,
        edge = Math.min(1, u / 0.12) * Math.min(1, (1 - u) / 0.12),
        o = (j * W2 + i) * 4;
      const warm = clamp((0.3 - u) / 0.3, 0, 1),
        cool = clamp((u - 0.7) / 0.3, 0, 1);
      D[o] = 255 - cool * 22;
      D[o + 1] = 255 - warm * 20 - cool * 16;
      D[o + 2] = 255 - warm * 12;
      D[o + 3] = 255 * pv * along * edge;
    }
  }
  q.putImageData(im, 0, 0);
  return (G._bw = cv);
}

const BXPAD = 14,
  BXN = 64;
function beamXTex(G, rgbTop, rgbBot, fringe) {
  const key = rgbTop + "|" + rgbBot + "|" + fringe;
  G._bx = G._bx || {};
  if (G._bx[key]) return G._bx[key];
  const fd = G.fixDark,
    fw = fd.width,
    fh = fd.height,
    FD = fd.getContext("2d").getImageData(0, 0, fw, fh).data,
    y0 = Math.floor(fh * 0.56),
    y1 = Math.floor(fh * 0.97);
  const col = new Float32Array(BXN);
  for (let i = 0; i < BXN; i++) {
    const xa = Math.floor((i / BXN) * fw),
      xb = Math.max(xa + 1, Math.floor(((i + 1) / BXN) * fw));
    let s2 = 0,
      n = 0;
    for (let x = xa; x < xb; x++)
      for (let y = y0; y < y1; y++) {
        s2 += FD[(y * fw + x) * 4 + 3] / 255;
        n++;
      }
    col[i] = n ? s2 / n : 0;
  }
  const W2 = BXN + BXPAD * 2,
    H2 = 128,
    base = new Float32Array(W2);
  for (let i = 0; i < BXN; i++) {
    const b2 = Math.max(col[i], col[i - 1] || 0, col[i + 1] || 0),
      ns = 0.5 + 0.5 * Math.sin(i * 1.71 + 2) * Math.sin(i * 0.63 + 0.4);
    base[i + BXPAD] = (1 - 0.78 * clamp(b2 * 1.6, 0, 1)) * (0.84 + 0.16 * ns);
  }
  base[BXPAD] *= 0.5;
  base[BXPAD + BXN - 1] *= 0.5;
  const A = rgbTop.split(",").map(Number),
    B = rgbBot.split(",").map(Number),
    cv = canvas(W2, H2),
    q = cv.getContext("2d"),
    im = q.createImageData(W2, H2),
    D = im.data,
    row = new Float32Array(W2);
  for (let j = 0; j < H2; j++) {
    const v = j / (H2 - 1),
      along = smooth(clamp(v / 0.14, 0, 1)) * (1 - 0.58 * v) * smooth(clamp((1 - v) / 0.1, 0, 1)),
      sg = 0.5 + v * 6.5,
      R = Math.ceil(sg * 2.6);
    let ws = 0;
    const ker = [];
    for (let k = -R; k <= R; k++) {
      const w = Math.exp(-(k * k) / (2 * sg * sg));
      ker.push(w);
      ws += w;
    }
    for (let i = 0; i < W2; i++) {
      let a = 0;
      for (let k = -R; k <= R; k++) {
        const ii = i + k;
        if (ii >= 0 && ii < W2) a += base[ii] * ker[k + R];
      }
      row[i] = a / ws;
    }
    const cc = A.map((x, k) => lerp(x, B[k], v));
    for (let i = 0; i < W2; i++) {
      const u = (i + 0.5) / W2,
        warm = clamp((0.3 - u) / 0.2, 0, 1) * fringe,
        cool = clamp((u - 0.7) / 0.2, 0, 1) * fringe,
        o = (j * W2 + i) * 4;
      D[o] = cc[0] - cool * 30;
      D[o + 1] = cc[1] - warm * 22 - cool * 14;
      D[o + 2] = cc[2] - warm * 26;
      D[o + 3] = 255 * clamp(row[i] * along, 0, 1);
    }
  }
  q.putImageData(im, 0, 0);
  return (G._bx[key] = cv);
}

function beamX(g, T, win, flo, vTop) {
  const ex = BXPAD / BXN,
    wide = (P, Q2) => [P[0] + (P[0] - Q2[0]) * ex, P[1] + (P[1] - Q2[1]) * ex];
  const L0 = mixP(win[0], win[2], vTop),
    R0 = mixP(win[1], win[3], vTop);
  warpDraw(g, T, wide(L0, R0), wide(R0, L0), wide(flo[0], flo[1]), wide(flo[1], flo[0]));
}

const WARP_C = new Map();
function warpDraw(g, T, P00, P10, P01, P11) {
  const tf = g.getTransform(),
    R = Math.max(0.5, Math.hypot(tf.a, tf.b) * 0.5),
    yT = Math.min(P00[1], P10[1]),
    yB = Math.max(P01[1], P11[1]);
  if (yB - yT < 1) return;
  const x0 = Math.min(P00[0], P01[0]) - 1,
    x1 = Math.max(P10[0], P11[0]) + 1,
    w = Math.max(2, Math.ceil((x1 - x0) * R)),
    h = Math.max(2, Math.ceil((yB - yT) * R));
  const key =
    [P00, P10, P01, P11].map((p) => Math.round(p[0] * 2) + "," + Math.round(p[1] * 2)).join(";") +
    "|" +
    R.toFixed(2);
  let C = WARP_C.get(T);
  if (!C || C.key !== key) {
    let cv = C && C.cv;
    if (!cv || cv.width < w || cv.height < h)
      cv = canvas(Math.max(w, cv ? cv.width : 0) + 8, Math.max(h, cv ? cv.height : 0) + 8);
    const q = cv.getContext("2d"),
      TW = T.width,
      TH2 = T.height;
    q.setTransform(1, 0, 0, 1, 0, 0);
    q.clearRect(0, 0, cv.width, cv.height);
    q.imageSmoothingEnabled = true;
    for (let j = 0; j < h; j++) {
      const y = yT + (j + 0.5) / R,
        vl = clamp((y - P00[1]) / (P01[1] - P00[1] || 1), 0, 1),
        vr = clamp((y - P10[1]) / (P11[1] - P10[1] || 1), 0, 1),
        v = (vl + vr) / 2,
        xl = lerp(P00[0], P01[0], vl),
        xr = lerp(P10[0], P11[0], vr);
      if (xr - xl < 0.2) continue;
      q.drawImage(T, 0, clamp(v * TH2 - 0.5, 0, TH2 - 1), TW, 1, (xl - x0) * R, j, (xr - xl) * R, 1.02);
    }
    C = { key, cv, w, h };
    WARP_C.set(T, C);
    if (WARP_C.size > 8) WARP_C.delete(WARP_C.keys().next().value);
  }
  g.drawImage(C.cv, 0, 0, C.w, C.h, x0, yT, C.w / R, C.h / R);
}
let SHAFT_W = null;
const shaftW = () =>
  SHAFT_W ||
  (SHAFT_W = (() => {
    const wd = 32,
      ht = 128,
      cv = canvas(wd, ht),
      q = cv.getContext("2d"),
      im = q.createImageData(wd, ht),
      D = im.data;
    for (let j = 0; j < ht; j++) {
      const v = j / (ht - 1),
        along = Math.min(1, v / 0.12) * Math.exp(-1.6 * v) * Math.min(1, (1 - v) / 0.06);
      for (let i = 0; i < wd; i++) {
        const u = (i + 0.5) / wd - 0.5,
          o = (j * wd + i) * 4;
        D[o] = 255;
        D[o + 1] = 254;
        D[o + 2] = 252;
        D[o + 3] = 255 * Math.exp(-(u * u) / (2 * 0.22 * 0.22)) * along;
      }
    }
    q.putImageData(im, 0, 0);
    return cv;
  })());

const BEAM_SPR = new Map();
function beamSpr(top, bot) {
  const key = top + "|" + bot;
  let cv = BEAM_SPR.get(key);
  if (cv) return cv;
  const wd = 32,
    ht = 160,
    im = new ImageData(wd, ht),
    D = im.data,
    A = top.split(",").map(Number),
    B = bot.split(",").map(Number);
  for (let j = 0; j < ht; j++) {
    const v = j / (ht - 1),
      up = 0.2 + 0.8 * smooth(clamp(v / 0.3, 0, 1)),
      down = v < 0.3 ? 1 : Math.pow(clamp(1 - (v - 0.3) / 0.55, 0, 1), 1.4),
      al = up * down,
      cc = A.map((x, k) => Math.round(lerp(x, B[k], v)));
    for (let i = 0; i < wd; i++) {
      const u = (i + 0.5) / wd - 0.5,
        o = (j * wd + i) * 4;
      D[o] = cc[0];
      D[o + 1] = cc[1];
      D[o + 2] = cc[2];
      D[o + 3] = 255 * al * Math.exp(-(u * u) / (2 * 0.25 * 0.25));
    }
  }
  cv = canvas(wd, ht);
  cv.getContext("2d").putImageData(im, 0, 0);
  BEAM_SPR.set(key, cv);
  return cv;
}
const smooth = (x) => x * x * (3 - 2 * x);
function threeBeams(c, cfg, K, win, flo, now, spr, a0) {
  const g = c.g,
    bil = (Q, u, v) => mixP(mixP(Q[0], Q[1], u), mixP(Q[2], Q[3], u), v);
  for (const [k, u] of [
    [0, 0.23],
    [1, 0.5],
    [2, 0.77],
  ]) {
    const br = 1 + 0.06 * Math.sin(now * (0.55 + k * 0.13) + k * 2.1);
    const t0 = bil(win, u - 0.14, 0.45),
      t1 = bil(win, u + 0.14, 0.45),
      ub = 0.5 + (u - 0.5) * 1.7,
      n0 = mixP(flo[0], flo[1], ub - 0.17),
      n1 = mixP(flo[0], flo[1], ub + 0.17);
    g.globalAlpha = Math.min(1, a0 * K * br);
    quadImage(g, spr, t0, t1, n0, n1, 8);
  }
}
function glassBeamsW(c, cfg, K, G, win, flo, f, now) {
  const g = c.g,
    cloud = 0.82 + 0.18 * slowN(now * 0.21);
  if (typeof window !== "undefined" && window.__noBeam) return;
  c.scr();
  g.globalCompositeOperation = "source-over";

  g.globalAlpha = Math.min(1, 0.74 * K * cloud * (1 + 0.1 * f));
  beamX(g, beamXTex(G, "255,253,249", "246,246,252", 0.5), win, flo, 0.9);
  g.globalAlpha = 1;
}
function glassBeams(c, cfg, a = 1) {
  const pz = c.card.pz,
    K = glassK(c) * a;
  if (K < 0.01) return;
  const G = glassOf(cfg),
    g = c.g,
    { win, flo } = glassQuads(c, cfg),
    f = pz.f.v,
    now = c.card.t;
  if (TH.white) {
    glassBeamsW(c, cfg, K, G, win, flo, f, now);
    return;
  }

  c.scr();
  g.globalCompositeOperation = TH.white ? "source-over" : "lighter";
  const cloud = 0.7 + 0.3 * slowN(now * 0.21);

  {
    const T = beamWTex(G),
      P00 = mixP(win[0], win[2], 0.6),
      P10 = mixP(win[1], win[3], 0.6);
    g.globalAlpha = Math.min(1, 0.12 * K * cloud);
    quadImage(g, T, P00, P10, flo[0], flo[1], 8);
    threeBeams(c, cfg, K * cloud * (1 + 0.4 * f), win, flo, now, beamSpr("196,184,228", "160,146,204"), 0.26);
  }
  if (false) {
    const N = 14,
      BT = beamTex(G),
      im = TH.white ? BT.cw : BT.cv,
      base = ((cfg.volA || 0.06) * (TH.white ? 2.6 : 1.05) * K * cloud * (1 + 0.5 * f) * 3.4) / N;
    for (let i = 0; i < N; i++) {
      const s = (i + 0.5) / N,
        q = [0, 1, 2, 3].map((j) => mixP(win[j], flo[j], s));
      g.globalAlpha = Math.min(
        1,
        base * (1 - 0.6 * s) * (TH.white ? clamp((s - 0.28) * 2.6, 0, 1) : Math.min(1, s * 6)),
      );
      quadImage(g, im, q[0], q[1], q[2], q[3], 3);
    }

    if (false && TH.white) {
      g.globalCompositeOperation = "lighter";
      const b2 = (base / (1 + 0.5 * f)) * 0.45;
      for (let i = 0; i < N; i++) {
        const s = (i + 0.5) / N,
          q = [0, 1, 2, 3].map((j) => mixP(win[j], flo[j], s));
        g.globalAlpha = Math.min(0.12, b2 * (1 - 0.5 * s) * clamp((s - 0.3) * 2.6, 0, 1));
        quadImage(g, im, q[0], q[1], q[2], q[3], 3);
      }
    }
  }

  const bil = (Q, u, v) => mixP(mixP(Q[0], Q[1], u), mixP(Q[2], Q[3], u), v);
  for (const R of G.rays) {
    const C = G.colorAt(R.u, R.v);
    if (!C) continue;
    const al =
      (cfg.rayA || 0.12) *
      (TH.white ? 2.8 : 0.55) *
      K *
      cloud *
      (0.25 + 0.75 * slowN(now * R.sp + R.ph)) *
      (TH.white ? 1 : 1 + 0.6 * f);
    if (al < 0.004) continue;

    if (TH.white) g.globalCompositeOperation = "source-over";
    const p1 = bil(flo, R.u, R.v),
      p0 = TH.white ? mixP(bil(win, R.u, R.v), p1, 0.3) : bil(win, R.u, R.v),
      dx = p1[0] - p0[0],
      dy = p1[1] - p0[1],
      L = Math.hypot(dx, dy) || 1,
      nx = -dy / L,
      ny = dx / L,
      w0 = (2 + R.w * cfg.rect[2] * 2.2) * c.s(cfg.d),
      w1 = w0 * 2.4;
    g.globalAlpha = Math.min(1, al);
    quadImage(
      g,
      raySprFor(C),
      [p0[0] - nx * w0, p0[1] - ny * w0],
      [p0[0] + nx * w0, p0[1] + ny * w0],
      [p1[0] - nx * w1, p1[1] - ny * w1],
      [p1[0] + nx * w1, p1[1] + ny * w1],
      5,
    );
  }
  g.globalAlpha = 1;

  g.globalCompositeOperation = "source-over";
  g.globalAlpha = 1;
}

function makeDust(n, seed, d0, d1) {
  const r = rng(seed);
  return Array.from({ length: n }, () => {
    const q = r(),
      sp = q < 0.68 ? 0.5 + r() * 1.1 : q < 0.93 ? 1.8 + r() * 2.2 : 4.5 + r() * 4;
    return {
      x: r() * 360 - 30,
      y: r() * 560 - 20,
      d: d0 + Math.pow(r(), 0.8) * (d1 - d0),
      sp,
      a: r() * 6.283,
      w1: 0.05 + r() * 0.12,
      w2: 0.13 + r() * 0.22,
      p1: r() * 6.283,
      p2: r() * 6.283,
      fy: (r() - 0.6) * 0.45,
      tw: r() < 0.45 ? 1 + r() * 2.6 : 0,
      tp: r() * 6.283,
      s: 0.55 + Math.pow(r(), 2.2) * 1.1,
    };
  });
}

const DUST_SPR = new Map(),
  dustSpr = (rgb) => {
    const k = rgb || MOON;
    let s = DUST_SPR.get(k);
    if (!s) {
      s = radial(
        k,
        [
          [0, 1],
          [0.18, 0.8],
          [0.42, 0.22],
          [0.7, 0.05],
          [1, 0],
        ],
        24,
      );
      DUST_SPR.set(k, s);
    }
    return s;
  };
function drawDust(c, D, lightAt, A = 1) {
  if (OPT.dust === "off" || A < 0.01 || !D) return;
  const g = c.g,
    dt = Math.min(c.dt || 0, 0.05),
    t = c.card.t;
  c.scr();
  for (const p of D) {
    const th = p.a + 1.4 * Math.sin(t * p.w1 + p.p1) + 0.9 * Math.sin(t * p.w2 + p.p2);
    p.x += Math.cos(th) * p.sp * dt;
    p.y += (Math.sin(th) * 0.7 + p.fy) * p.sp * dt;
    if (p.x < -30) p.x += 360;
    else if (p.x > 330) p.x -= 360;
    if (p.y < -20) p.y += 560;
    else if (p.y > 540) p.y -= 560;
    const v = c.vis(p.d);
    if (v < 0.05) continue;
    const q = c.P(p.d, p.x, p.y);
    if (q[0] < -8 || q[0] > W + 8 || q[1] < -8 || q[1] > H + 8) continue;
    const near = clamp((p.d - 1) / 0.4, 0, 1),
      L = lightAt(q[0], q[1]),
      tw = p.tw ? 0.5 + 0.5 * Math.sin(t * p.tw + p.tp) : 1;
    const a = (0.04 + 0.95 * Math.pow(L[0], 0.8)) * tw * (1 - 0.65 * near) * v * A;
    p.li = L[0];
    p.al = a;
    if (a < 0.008) continue;
    glow(g, q[0], q[1], p.s * c.s(p.d) * (1 + 1.4 * near) * 1.5, a, dustSpr(L[1]));
  }
}

const MIST_T = {};
const mistTex = (rgb = "198,208,214") =>
  MIST_T[rgb] ||
  (MIST_T[rgb] = (() => {
    const Wt = 256,
      Ht = 96,
      cv = canvas(Wt, Ht),
      q = cv.getContext("2d"),
      r = rng(913);
    for (let i = 0; i < 54; i++) {
      const x = r() * Wt,
        y = Ht * (0.3 + r() * 0.5),
        rx = 10 + r() * 34,
        ry = rx * (0.35 + r() * 0.3),
        a = 0.05 + r() * 0.1;
      for (const dx of [-Wt, 0, Wt]) {
        q.save();
        q.translate(x + dx, y);
        q.scale(1, ry / rx);
        const gr = q.createRadialGradient(0, 0, 0, 0, 0, rx);
        gr.addColorStop(0, `rgba(${rgb},${a})`);
        gr.addColorStop(1, `rgba(${rgb},0)`);
        q.fillStyle = gr;
        q.fillRect(-rx, -rx, rx * 2, rx * 2);
        q.restore();
      }
    }
    q.globalCompositeOperation = "destination-in";
    const fg = q.createLinearGradient(0, 0, 0, Ht);
    fg.addColorStop(0, "rgba(0,0,0,0)");
    fg.addColorStop(0.35, "rgba(0,0,0,1)");
    fg.addColorStop(0.75, "rgba(0,0,0,.85)");
    fg.addColorStop(1, "rgba(0,0,0,0)");
    q.fillStyle = fg;
    q.fillRect(0, 0, Wt, Ht);
    return cv;
  })());

function mistDraw(c, d, y, h, sp, a, rgb, one) {
  if (OPT.mist === "off" || a < 0.005) return;
  const v = c.vis ? c.vis(d) : 1;
  if (v < 0.05) return;
  const g = c.g,
    T = mistTex(rgb),
    TW = 420,
    s = c.s(d),
    t = c.card.t;
  c.scr();
  for (const [k2, f, ph] of one
    ? [[0, 1, 0]]
    : [
        [0, 1, 0],
        [1, 0.55, 2.3],
      ]) {
    const off = (((t * sp * f + k2 * 173) % TW) + TW) % TW,
      yy = y + Math.sin(t * 0.13 + ph) * 3 * (k2 ? -1 : 1),
      hh = h * (1 + 0.08 * Math.sin(t * 0.09 + ph * 2));
    g.globalAlpha = Math.min(1, a * v * 0.62);
    for (let k = -1; k <= 1; k++) {
      const x0 = -60 + off + k * TW,
        p = c.P(d, x0, yy);
      if (p[0] > W || p[0] + TW * s < 0) continue;
      g.drawImage(T, p[0], p[1], TW * s, hh * s);
    }
  }
  g.globalAlpha = 1;
}

function glassDust(c, cfg, sx, sy, Q) {
  const K = glassK(c);
  if (K < 0.01) return [0, null];
  const { win, flo } = Q,
    yT = (win[0][1] + win[1][1]) / 2,
    yB = (flo[0][1] + flo[1][1]) / 2,
    v = (sy - yT) / (yB - yT || 1);
  if (v <= 0 || v >= 1) return [0, null];
  const xl = lerp(win[0][0], flo[0][0], v),
    xr = lerp(win[1][0], flo[1][0], v),
    u = (sx - xl) / (xr - xl || 1);
  if (u <= 0 || u >= 1) return [0, null];
  const C = glassOf(cfg).colorAt(u, 0.25 + 0.5 * v),
    qz = (x) => Math.min(255, Math.round((x * 0.7 + 255 * 0.3) / 32) * 32);
  return [
    K * Math.pow(Math.sin(Math.PI * u), 0.7) * Math.sin(Math.PI * Math.pow(v, 0.8)) * 0.9,
    C ? qz(C[0]) + "," + qz(C[1]) + "," + qz(C[2]) : null,
  ];
}

function glassGlints(c, cfg, list, a = 1, only = null) {
  const pz = c.card.pz,
    K = glassK(c) * a;
  if (K < 0.01 || !list) return;
  const g = c.g,
    { win, flo } = glassQuads(c, cfg),
    now = c.card.t;
  const top = mixP(win[0], win[1], 0.5),
    bot = mixP(flo[0], flo[1], 0.5),
    wTop = Math.hypot(win[1][0] - win[0][0], win[1][1] - win[0][1]) / 2,
    wBot = Math.hypot(flo[1][0] - flo[0][0], flo[1][1] - flo[0][1]) / 2;
  const ax = bot[0] - top[0],
    ay = bot[1] - top[1],
    AL = Math.hypot(ax, ay) || 1,
    ux = ax / AL,
    uy = ay / AL,
    cloud = 0.7 + 0.3 * slowN(now * 0.21);

  let n = 0;
  g.globalCompositeOperation = TH.white ? "multiply" : "lighter";
  const fo = c.card.user && c.card.pop && c.card.pop.it;
  for (const it of list) {
    if (n >= (cfg.glintN || 14)) break;
    if (only && !only.includes(it.L)) continue;
    if (it.sx == null || it.hide > 0.5 || it.vf < 0.3) continue;
    if (fo && fo !== it && Math.abs(it.sx - fo.sx) < 60 && Math.abs(it.sy - fo.sy) < 60) continue;
    const px = it.sx - top[0],
      py = it.sy - top[1],
      along = (px * ux + py * uy) / AL;
    if (along < 0.02 || along > 1) continue;
    const off = Math.abs(-px * uy + py * ux),
      half = wTop + (wBot - wTop) * along;
    if (off > half * 0.62) continue;
    const hh = it.h != null ? it.h : (it.h = (hashS(it.id) % 997) / 997),
      tw = Math.pow(Math.max(0, Math.sin(now * (0.5 + hh * 0.7) + hh * 50 + pz.az * 4)), 14);
    if (tw < 0.3) continue;
    n++;
    const core = 1 - off / (half * 0.62),
      hue = HUES[Math.floor(((hh * 7 + pz.th.v * 1.9 + it.sx * 0.02) % 12) + 12) % 12],
      s2 = (cfg.glintR || 1) * (it.z ? Math.min(1.6, Math.max(0.7, 1 / it.z)) : 1),
      A = 0.22 * tw * K * core * cloud;
    if (TH.white) {
      const R = (2 + 2.2 * tw) * s2;
      g.globalAlpha = Math.min(1, A * 2.2);
      g.drawImage(hue, it.sx - R, it.sy - R, R * 2, R * 2);
      g.globalAlpha = 1;
      continue;
    }
    glow(g, it.sx, it.sy, (2 + 2.2 * tw) * s2, A, hue);
    if (tw > 0.85 && core > 0.5) {
      g.globalAlpha = A * 0.9;
      const r2 = 3.6 * s2;
      g.drawImage(SPR.glint, it.sx - r2, it.sy - r2, r2 * 2, r2 * 2);
      g.globalAlpha = 1;
    }
  }
  g.globalCompositeOperation = "source-over";
}

function convex(P) {
  const p = P.slice().sort((a, b) => a[0] - b[0] || a[1] - b[1]),
    cr = (o, a, b) => (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0]),
    lo = [],
    up = [];
  for (const q of p) {
    while (lo.length >= 2 && cr(lo[lo.length - 2], lo[lo.length - 1], q) <= 0) lo.pop();
    lo.push(q);
  }
  for (let i = p.length - 1; i >= 0; i--) {
    const q = p[i];
    while (up.length >= 2 && cr(up[up.length - 2], up[up.length - 1], q) <= 0) up.pop();
    up.push(q);
  }
  lo.pop();
  up.pop();
  return lo.concat(up);
}

function linkCurve(c, A, B, sag = 22, n = 10) {
  const pts = [],
    hasW = A.wx != null && B.wx != null && A.d != null && B.d != null;
  for (let i = 0; i <= n; i++) {
    const u = i / n,
      s2 = Math.sin(u * Math.PI) * sag;
    pts.push(
      hasW
        ? c.P(lerp(A.d, B.d, u), lerp(A.wx, B.wx, u), lerp(A.wy, B.wy, u) + s2)
        : [lerp(A.sx, B.sx, u), lerp(A.sy, B.sy, u) + s2],
    );
  }
  return pts;
}
// A bright rim on the shadow side keeps a clear bead visible against the white curtain.
// Cache the highlight and refraction once per thread colour instead of once per frame.
const dropPaint = new Map();
function drawWaterDrop(g, x, y, r, alpha, thread) {
  if (alpha < 0.03 || !Number.isFinite(x + y + r)) return;
  const key = (TH.white ? "light" : "dark") + thread;
  let tile = dropPaint.get(key);
  if (!tile) {
    tile = canvas(48);
    const b = tile.getContext("2d");
    b.translate(24, 24);
    const color = thread === "blood" ? "137,35,63" : thread === "gold" ? "174,115,39" : "64,101,155";
    const shade = b.createRadialGradient(-4, -7, 0, 0, 0, 19);
    shade.addColorStop(0, "rgba(255,255,255,.82)");
    shade.addColorStop(0.37, "rgba(221,241,255,.32)");
    shade.addColorStop(0.8, col(color, 0.66));
    shade.addColorStop(1, "rgba(246,254,255,.96)");
    b.beginPath();
    b.arc(0, 0, 18, 0, Math.PI * 2);
    b.fillStyle = shade;
    b.fill();
    b.lineWidth = 2.4;
    b.strokeStyle = TH.white ? col(color, 0.88) : "rgba(220,241,255,.96)";
    b.stroke();
    b.lineCap = "round";
    b.lineWidth = 3.8;
    b.strokeStyle = "#fff";
    b.beginPath();
    b.arc(0, 0, 13, 0.28, 1.6);
    b.stroke();
    b.beginPath();
    b.arc(-6, -7, 4.8, 0, Math.PI * 2);
    b.fillStyle = "#fff";
    b.fill();
    dropPaint.set(key, tile);
  }
  g.save();
  g.globalCompositeOperation = "source-over";
  g.globalAlpha = Math.min(1, alpha);
  g.drawImage(tile, x - r, y - r, 2 * r, 2 * r);
  g.restore();
}
function drawLinks(c, spread, items, links, base = 0.05, sag = 22) {
  const g = c.g,
    now = c.card.t,
    H2 = c.card.idxB ? 470 : H;

  const onS = (it) =>
    it.sx > -6 &&
    it.sx < W + 6 &&
    it.sy > -6 &&
    it.sy < H2 &&
    (it.vf == null || it.vf > 0.3) &&
    !(it.hide > 0.5);

  const TK = OPT.thread,
    TC = (TH.white ? THREAD_W : THREAD)[TK],
    TS = thrSpr(TK),
    beat = TK === "blood" ? 1 + 0.5 * beatOf(now) : 1,
    ka = TK === "blood" ? 1.6 : 1;
  const stroke = (pts, a, w = 1) => {
    if (pts.length < 2 || a < 0.01) return;
    g.beginPath();
    pts.forEach((p, i) => g[i ? "lineTo" : "moveTo"](p[0], p[1]));

    if (TH.white && TK === "silver") {
      g.strokeStyle = col("255,255,255", Math.min(0.7, a * 1.1));
      g.lineWidth = 2.4 * w;
      g.stroke();
      g.strokeStyle = col("158,142,206", Math.min(0.85, a * 1.3));
      g.lineWidth = 0.9 * w;
      g.stroke();
      return;
    }
    g.globalCompositeOperation = "lighter";
    g.strokeStyle = col(TC, a * 0.14 * beat * ka);
    g.lineWidth = 2 * w;
    g.stroke();
    g.globalCompositeOperation = "source-over";
    g.strokeStyle = col(TC, a * 0.8 * ka * (TK === "blood" ? 0.8 + 0.25 * beat : 1));
    g.lineWidth = 0.55 * w * (TK === "blood" ? 1.25 : 1);
    g.stroke();
  };

  const flow = (pts, a, h) => {
    if (TK === "silver" || a < 0.05) return;
    const m = pts.length - 1,
      n = TK === "gold" ? 2 : 1;
    for (let q = 0; q < n; q++) {
      const u = ((now * (TK === "gold" ? 0.22 : 0.12) + (h % 97) / 97 + q / n) % 1) * m,
        j = Math.min(m - 1, Math.floor(u)),
        p = mixP(pts[j], pts[j + 1], u - j);
      if (TK === "gold") glow(g, p[0], p[1], 3.2, a * 0.9 * (0.6 + 0.4 * Math.sin(now * 9 + q * 2 + h)), TS);
      else glow(g, p[0], p[1], 5, a * 0.7 * beat, TS);
    }
  };

  const stub = (pts, a) => {
    let len = 0;
    const out = [pts[0]];
    for (let i = 1; i < pts.length && len < 30; i++) {
      len += Math.hypot(pts[i][0] - pts[i - 1][0], pts[i][1] - pts[i - 1][1]);
      out.push(pts[i]);
    }
    for (let i = 1; i < out.length; i++) stroke([out[i - 1], out[i]], a * (1 - i / out.length));
  };
  const curve = (A, B) => {
    const oa = onS(A),
      ob = onS(B);
    if (!oa && !ob) return null;
    const pts = linkCurve(c, A, B, sag);
    return { pts: oa ? pts : pts.slice().reverse(), both: oa && ob };
  };
  for (const [a, b] of links) {
    const A = items[a],
      B = items[b];
    if (!A || !B) continue;
    const act = Math.min(spread.a(a), spread.a(b));
    if (act < 0.03) continue;
    const C = curve(A, B);
    if (!C) continue;

    if (C.both) {
      stroke(C.pts, 0.08 + act * 0.4);
      flow(C.pts, 0.08 + act * 0.4, hashS(a + b));
    }
  }
  for (const sp of spread.sparks) {
    const A = items[sp.a],
      B = items[sp.b];
    if (!A || !B || A.hide > 0.5 || B.hide > 0.5 || spread.skip(sp.a) || spread.skip(sp.b)) continue;
    const startVisible = onS(A),
      endVisible = onS(B);
    if (!startVisible && !endVisible) continue;
    const direct = sp.depth === 0,
      active = direct && sp.pressed;
    let pts = linkCurve(c, A, B, sag);
    if (!pts.every(([x, y]) => Number.isFinite(x + y))) continue;
    // When one endpoint is out of sight, let the water run along the visible
    // portion of this exact connection. Fade it before the unseen endpoint.
    if (!startVisible || !endVisible) {
      if (!active) continue;
      if (!startVisible) pts.reverse();
      let len = 0,
        n = 0;
      for (; n < pts.length - 1; n++) {
        const [x, y] = pts[n + 1];
        len += Math.hypot(x - pts[n][0], y - pts[n][1]);
        if (x < 0 || x > W || y < 0 || y > H2 || len > 95) break;
      }
      pts = pts.slice(0, n + 2);
      if (!startVisible) pts.reverse();
    }
    const u = clamp((now - sp.t0) / sp.d, 0, 1);
    const phase = 0.4 * u + 0.6 * ease(u),
      m = pts.length - 1,
      pos = phase * m;
    const at = (v) => {
      const i = clamp(Math.floor(v), 0, m - 1);
      return mixP(pts[i], pts[i + 1], clamp(v - i, 0, 1));
    };
    const head = at(pos);
    const alpha =
      clamp(Math.sin(Math.PI * u) * 2.6, 0, 1) * (direct ? 1 : 0.65) * Math.min(1, sp.amt * 2 + 0.25);
    if (active) stroke(pts, alpha * 0.46, 0.94);
    const w = active ? 1.44 : 0.95;
    for (let i = 0; i < 4; i++) {
      const d = m * 0.045;
      stroke([at(pos - d * i), at(pos - d * (i + 1))], alpha * (4 - i) * 0.19, w * (1 - 0.12 * i));
    }
    glow(g, head[0], head[1], active ? 10 : 6.5, alpha * (TH.white ? 0.28 : 0.62) * ka, TS);
    drawWaterDrop(g, head[0], head[1], active ? 4.9 : direct ? 3.6 : 2.6, alpha, TK);
  }
}

const AU = { on: false, ctx: null };

let MIRRORING = false;
function ding(f = 600, dur = 1.2, vol = 0.07, pan = 0, lp = 9000) {
  if (!AU.on || MIRRORING) return;
  {
    const now = performance.now();
    if (now - (AU.last || 0) < 110) return;
    AU.last = now;
  }
  f = clamp(f, 220, 1100);
  dur = Math.max(dur, 1.1);
  try {
    const ac = AU.ctx || (AU.ctx = new (window.AudioContext || window.webkitAudioContext)());
    if (ac.state === "suspended") ac.resume();
    const t = ac.currentTime,
      out = ac.createGain(),
      fl = ac.createBiquadFilter();
    out.gain.value = vol;
    fl.type = "lowpass";
    fl.frequency.value = lp;
    out.connect(fl);
    if (ac.createStereoPanner) {
      const pn = ac.createStereoPanner();
      pn.pan.value = clamp(pan, -1, 1);
      fl.connect(pn);
      pn.connect(ac.destination);
    } else fl.connect(ac.destination);
    for (const [m, a, dd, dt2] of [
      [1, 1, 1, 0],
      [1.003, 0.5, 0.9, 0],
      [2.32, 0.3, 0.5, 0],
      [4.25, 0.1, 0.28, 0],
    ]) {
      const o = ac.createOscillator(),
        gg = ac.createGain();
      o.type = "sine";
      o.frequency.value = f * m;
      gg.gain.setValueAtTime(0, t);
      gg.gain.linearRampToValueAtTime(a, t + 0.008);
      gg.gain.exponentialRampToValueAtTime(0.0001, t + dur * dd);
      o.connect(gg);
      gg.connect(out);
      o.start(t);
      o.stop(t + dur * dd + 0.05);
    }
    {
      const n = Math.floor(ac.sampleRate * 0.012),
        bf = ac.createBuffer(1, n, ac.sampleRate),
        d = bf.getChannelData(0);
      for (let i = 0; i < n; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / n, 3);
      const src = ac.createBufferSource(),
        bp = ac.createBiquadFilter(),
        gg = ac.createGain();
      src.buffer = bf;
      bp.type = "bandpass";
      bp.frequency.value = Math.min(6000, f * 4);
      bp.Q.value = 3;
      gg.gain.value = 0.25;
      src.connect(bp);
      bp.connect(gg);
      gg.connect(out);
      src.start(t);
    }
  } catch (e) {}
}
const dingFor = (id, sx = CX, age = 0, vol = 0.07) => {
  const f = feelOf(id);
  ding(
    f.f * (1 + ((String(id).length * 7) % 5) * 0.06),
    f.dur,
    vol,
    ((sx - CX) / CX) * 0.7,
    9000 - age * 7000,
  );
};
const buzz = () => {};

const IDX_TOP = 492;
const MODES = [
  ["day", "平时"],
  ["say", "你说一句"],
  ["night", "夜里"],
];
const cards = [];
let hot = null;
class Card {
  constructor(def, i) {
    this.def = def;
    this.i = i;
    const el = (this.el = document.createElement("article"));
    el.className = "card";
    el.id = def.id;
    el.innerHTML = `<h2>${def.name}<i>${def.sub}</i></h2><p class="tag">${def.tag}</p>
      <div class="stage"><canvas role="img" aria-label="${def.name}：动画示意"></canvas></div>
      <div class="modes" role="group" aria-label="三种时刻"></div><div class="opts" role="group" aria-label="光、丝线、灰尘"></div><p class="cap"></p>
      <dl class="map">${def.map.map(([a, b]) => `<dt>${a}</dt><dd>${b}</dd>`).join("")}</dl><p class="how">${def.how}</p>`;
    this.cv = el.querySelector("canvas");
    this.g = this.cv.getContext("2d");
    this.capEl = el.querySelector(".cap");
    this.capS = null;
    const md = el.querySelector(".modes");
    this.btns = MODES.map(([m, n]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.textContent = n;
      b.addEventListener("click", () => {
        hot = this;
        this.goMode(m, false);
      });
      md.appendChild(b);
      return b;
    });

    const op = el.querySelector(".opts");
    this.optB = [];

    const byK = new Map(OPTS.map((o) => [o[0], o])),
      used = new Set(),
      grps = OPT_GRP.map(([n, ks, only]) => [n, ks.filter((k) => byK.has(k)), only]).filter(
        (G) => G[1].length,
      );
    grps.forEach((G) => G[1].forEach((k) => used.add(k)));
    const rest = OPTS.map((o) => o[0]).filter((k) => !used.has(k));
    if (rest.length) grps.push(["其他", rest]);
    this.optS = [];
    grps.forEach(([gn, ks, only], gi) => {
      const d = document.createElement("details"),
        sm = document.createElement("summary"),
        bd = document.createElement("div");
      d.className = "og";
      bd.className = "obody";
      if (gi === 0) d.open = true;
      sm.innerHTML = `<b>${gn}</b><i></i>`;
      d.appendChild(sm);
      d.appendChild(bd);
      this.optS.push([sm.querySelector("i"), ks, d, only]);

      sm.addEventListener("click", (e) => {
        e.preventDefault();
        if (d._an) d._an.cancel();
        const E = "cubic-bezier(.2,.8,.2,1)";
        if (!d.open) {
          d.open = true;
          this.optDots(d);
          const h = bd.scrollHeight;
          d._an = bd.animate(
            [
              { height: "0px", opacity: 0 },
              { height: h + "px", opacity: 1 },
            ],
            { duration: 340, easing: E },
          );
        } else {
          const h = bd.scrollHeight;
          d.classList.add("closing");
          d._an = bd.animate(
            [
              { height: h + "px", opacity: 1 },
              { height: "0px", opacity: 0 },
            ],
            { duration: 260, easing: E },
          );
          d._an.onfinish = () => {
            d.open = false;
            d.classList.remove("closing");
            d._an = null;
          };
        }
      });
      for (const k of ks) {
        const [, nm, vs] = byK.get(k),
          row = document.createElement("div");
        row.className = "orow";
        row.dataset.k = k;
        row.innerHTML = `<b>${nm}</b>`;
        for (const [v, t] of vs) {
          const b = document.createElement("button");
          b.type = "button";
          b.dataset.k = k;
          b.dataset.v = v;
          b.textContent = t;
          b.addEventListener("click", () => {
            hot = this;
            setOpt(k, v);
          });
          row.appendChild(b);
          this.optB.push(b);
        }
        row.appendChild(document.createElement("em"));
        {
          const dt = document.createElement("i");
          dt.className = "odot";
          row.appendChild(dt);
        }
        bd.appendChild(row);
      }
      op.appendChild(d);
    });
    {
      const rs = document.createElement("button");
      rs.type = "button";
      rs.className = "oreset";
      rs.textContent = "全部回到默认";
      rs.addEventListener("click", () => {
        hot = this;
        for (const k in OPT_DEF) setOpt(k, OPT_DEF[k]);
      });
      op.appendChild(rs);
      this.optR = rs;
    }
    this.markOpt();

    this.pz = {
      az: 0,
      el: 0,
      daz: new Sp(0, 2.6),
      del: new Sp(0, 2.6),
      th: new Sp(0.22, 1.8),
      ang: new Sp(0, 1.6),
      x: new Sp(0, 2.4),
      y: new Sp(0, 2.4),
      f: new Sp(0, 3),
      k: new Sp(OPT.light === "prism" ? 1 : 0, 2.2),
      ft: 0,
      ox: 0,
      oy: 0,
      kq: 0,
      bo: 0,
    };
    this.sc = def.make();
    this.markOpt();
    this.t = 0;
    this.mt = 0;
    this.k = 0;
    this.user = null;
    this.vis = false;
    this.pend = 0;
    this.ms = 0;
    this.press = null;
    this.pressIt = null;
    this.pop = null;
    this.fx = [];
    this.bias = null;
    this.lbl = new Map();
    this.req = [];

    this.camPre = { x: new Sp(CX, 5), y: new Sp(CY, 5), z: new Sp(1, 5) };
    this.cam = { x: new Sp(CX, 3.2), y: new Sp(CY, 3.2), z: new Sp(1, 3.2) };
    this.sp = {
      x: new Sp(CX, 3),
      y: new Sp(CY, 3),
      rx: new Sp(200, 3),
      ry: new Sp(300, 3),
      a: new Sp(0.6, 3),
    };
    this.orb = { x: new Sp(0, 2.4), y: new Sp(0, 2.4) };
    this.springs = [
      ...Object.values(this.camPre),
      ...Object.values(this.cam),
      ...Object.values(this.sp),
      ...Object.values(this.orb),
    ];
    const g = this.g;
    this.c = {
      g,
      k: 0,
      t: 0,
      dt: 0,
      mode: "day",
      cx: CX,
      cy: CY,
      cz: 1,
      S: 1,
      card: this,
      cap: "",
      ex: 0,
      ey: 0,
      ez: 1,
      breath: 0,

      ox: 0,
      oy: 0,
      od: 1,
      s(d = 1) {
        const den = 1 - (1 - 1 / Math.max(0.5, this.cz)) * d;
        return (den > 0.04 ? 1 / den : 25) * (1 + this.breath * d);
      },
      vis(d = 1) {
        const den = 1 - (1 - 1 / Math.max(0.5, this.cz)) * d;
        return clamp((den - 0.25) / 0.35, 0, 1);
      },
      W(d = 1) {
        const ez = this.s(d),
          ex = CX + (this.cx - CX) * d - this.ox * (d - this.od),
          ey = CY + (this.cy - CY) * d - this.oy * (d - this.od),
          S = this.S;
        this.ex = CUR.ex = ex;
        this.ey = CUR.ey = ey;
        this.ez = CUR.ez = ez;
        CUR.k = S * ez;
        g.setTransform(S * ez, 0, 0, S * ez, S * (CX - ex * ez), S * (CY - ey * ez));
        return this.vis(d);
      },
      P(d, x, y) {
        const ez = this.s(d),
          ex = CX + (this.cx - CX) * d - this.ox * (d - this.od),
          ey = CY + (this.cy - CY) * d - this.oy * (d - this.od);
        return [CX + (x - ex) * ez, CY + (y - ey) * ez];
      },

      L(d, sx, sy) {
        const ez = this.s(d),
          ex = CX + (this.cx - CX) * d - this.ox * (d - this.od),
          ey = CY + (this.cy - CY) * d - this.oy * (d - this.od);
        return [ex + (sx - CX) / ez, ey + (sy - CY) / ez];
      },
      scr() {
        CUR.ex = CX;
        CUR.ey = CY;
        CUR.ez = 1;
        CUR.k = this.S;
        g.setTransform(this.S, 0, 0, this.S, 0, 0);
      },
      label: (key, text, x, y, prio = 1, color = INK, a = 1) => {
        if (a > 0.05) this.req.push({ key, text, x, y, prio, color });
      },

      lblOn: (key) => {
        const L = this.lbl.get(key);
        return !!(L && L.gone == null && L.rank < 3);
      },
    };

    const cv = this.cv,
      pos = (e) => {
        const r = cv.getBoundingClientRect();
        return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H];
      };
    cv.addEventListener("contextmenu", (e) => e.preventDefault());
    cv.addEventListener("pointerdown", (e) => {
      hot = this;
      gyroAsk();
      const [sx, sy] = pos(e);
      this.press = {
        started: performance.now(),
        x0: sx,
        y0: sy,
        x: sx,
        y: sy,
        t0: this.t,
        moved: false,
        holdN: 0,
        wx: this.toW(sx, sy),
        v: 0,
      };
      try {
        cv.setPointerCapture(e.pointerId);
      } catch (er) {}
      this.fx.push({ x: sx, y: sy, t0: this.t, k: "down" });
      this.pressIt = this.sc.down ? this.sc.down(sx, sy, this) : null;
      buzz(6);
      if (!this.vis) this.frame(0);
    });
    cv.addEventListener("pointermove", (e) => {
      const [sx, sy] = pos(e),
        p = this.press;

      if (
        p &&
        !p.car &&
        this.carOpen() &&
        Math.abs(sx - p.x0) > 8 &&
        Math.abs(sx - p.x0) > Math.abs(sy - p.y0) * 1.2
      ) {
        p.car = true;
        p.moved = true;
        this.pressIt = null;
        p.cx = sx;
        this.carW = this.cv.getBoundingClientRect().width;
      }
      if (p && p.car) {
        const now = performance.now();
        if (p.lt) p.v = p.v * 0.5 + ((sx - p.lx) / Math.max(1, now - p.lt)) * 0.5;
        p.lx = sx;
        p.lt = now;
        this.carMove(sx - p.cx);
        p.x = sx;
        p.y = sy;
        return;
      }

      if (p) {
        if (Math.hypot(sx - p.x0, sy - p.y0) > (p.holdN ? 16 : 8)) p.moved = true;
        if (p.moved) {
          if (this.sc.move) this.sc.move(sx, sy, sx - p.x, sy - p.y, this, true);
          this.pz.bo += clamp(sx - p.x, -12, 12) * 0.008;
          this.pz.daz.t = clamp(this.pz.daz.t + clamp(sx - p.x, -12, 12) * 0.011, -1.1, 1.1);
        }
        p.x = sx;
        p.y = sy;
      } else if (e.pointerType === "mouse" && this.sc.move) {
        const l = this.hover || [sx, sy];
        this.sc.move(sx, sy, sx - l[0], sy - l[1], this, false);
        this.hover = [sx, sy];
      }
    });
    const end = (e, cancel) => {
      const p = this.press;
      this.press = null;
      this.pressIt = null;
      if (p && p.car) {
        const [sx2] = pos(e);
        this.carEnd(cancel ? 0 : sx2 - p.cx, cancel ? 0 : p.v || 0);
        return;
      }
      if (!p || cancel) return;
      const [sx, sy] = pos(e);
      if (!p.moved && !p.holdN && performance.now() - p.started < 500) this.tapAt(sx, sy);
      else if (p.holdN && this.sc.release) this.sc.release(this);
    };
    cv.addEventListener("pointerup", (e) => end(e));
    cv.addEventListener("pointercancel", (e) => end(e, true));
    cv.addEventListener("pointerleave", () => {
      this.hover = null;
    });
    this.el.addEventListener("pointerenter", () => {
      hot = this;
    });
    this.sel = null;
    this.sheetK = null;
    if (def.index) this.mkIndex();
    this.setMode("day", true);
  }

  mkIndex() {
    const st = this.el.querySelector(".stage"),
      nav = document.createElement("nav");
    nav.className = "idx";
    nav.setAttribute("aria-label", "分类索引");
    const T = [
      ["L3", "核心", MEM.count.L3],
      ["L2", "事实", MEM.count.L2],
      ["L1", "流水", MEM.count.L1],
      ["S", "沉淀", MEM.count.S],
      ["P", "人", MEM.count.P],
    ];
    this.idxB = T.map(([k, n, c]) => {
      const b = document.createElement("button");
      b.type = "button";
      b.dataset.k = k;
      b.dataset.n = n;
      b.innerHTML = `<span>${n}<small>${c.toLocaleString("en")}</small></span>`;
      b.addEventListener("click", (e) => {
        if (this.scrubEat) {
          this.scrubEat = false;
          e.preventDefault();
          return;
        }
        this.pickIdx(k);
      });
      nav.appendChild(b);
      return b;
    });

    const ind = (this.idxInd = document.createElement("i"));
    ind.className = "ind";
    nav.prepend(ind);
    {
      let sc = null;
      const near = (x) => {
        let bi = 0,
          bd = 1e9;
        this.idxB.forEach((b, i) => {
          const c = b.offsetLeft + b.offsetWidth / 2,
            d = Math.abs(c - x);
          if (d < bd) {
            bd = d;
            bi = i;
          }
        });
        return bi;
      };
      const lx = (e) => e.clientX - nav.getBoundingClientRect().left;
      const wheel = (x) =>
        this.idxB.forEach((b) => {
          const d = Math.abs(b.offsetLeft + b.offsetWidth / 2 - x),
            s = 1 + 0.16 * Math.max(0, 1 - d / 70);
          b.style.transform = `scale(${s.toFixed(3)})`;
          b.style.color = d < 30 ? "var(--accent)" : "";
        });
      nav.addEventListener("pointerdown", (e) => {
        sc = { x0: lx(e), on: false, i: -1, id: e.pointerId };
      });
      nav.addEventListener("pointermove", (e) => {
        if (!sc || e.pointerId !== sc.id) return;
        const x = lx(e);
        if (!sc.on && Math.abs(x - sc.x0) > 9) {
          sc.on = true;
          nav.classList.add("scrub");
          try {
            nav.setPointerCapture(e.pointerId);
          } catch (er) {}
        }
        if (!sc.on) return;
        const w = nav.clientWidth,
          bw = this.idxB[0].offsetWidth,
          xx = clamp(x, bw / 2, w - bw / 2),
          i = near(xx),
          v = Math.min(0.35, Math.abs(xx - (sc.px == null ? xx : sc.px)) / 60);
        sc.px = xx;
        ind.style.width = bw + "px";
        ind.style.transform = `translateX(${(xx - bw / 2).toFixed(1)}px) scaleX(${(1 + v).toFixed(3)})`;
        ind.style.opacity = 1;
        wheel(xx);
        if (i !== sc.i) {
          if (sc.i >= 0) buzz(3);
          sc.i = i;
        }
      });
      const end = (e) => {
        if (!sc || e.pointerId !== sc.id) return;
        const s2 = sc;
        sc = null;
        if (!s2.on) return;
        nav.classList.remove("scrub");
        this.idxB.forEach((b) => {
          b.style.transform = "";
          b.style.color = "";
        });
        this.scrubEat = e.type === "pointerup";
        const k = this.idxB[s2.i].dataset.k,
          cur = this.sheetK || (this.sel && this.sel.k);
        if (e.type === "pointerup" && k !== cur) {
          hot = this;
          this.pickIdx(k);
        } else this.mark();
        setTimeout(() => {
          this.scrubEat = false;
        }, 400);
      };
      nav.addEventListener("pointerup", end);
      nav.addEventListener("pointercancel", end);
    }
    st.appendChild(nav);
    const sh = (this.sheet = document.createElement("div"));
    sh.className = "sheet";
    sh.hidden = true;
    st.appendChild(sh);

    const cr = (this.crumb = document.createElement("button"));
    cr.type = "button";
    cr.className = "crumb off";
    cr.setAttribute("aria-label", "退回上一层");
    st.appendChild(cr);
    cr.addEventListener("click", () => {
      hot = this;
      this.back();
    });

    const lv = (this.live = document.createElement("p"));
    lv.className = "sr";
    lv.setAttribute("aria-live", "polite");
    st.appendChild(lv);
    sh.addEventListener("click", (e) => {
      const b = e.target.closest("button");
      if (!b) return;
      const d = b.dataset;
      if (d.act === "close") {
        this.closeSheet();
        return;
      }
      if (d.act === "who") {
        this.closeSheet();
        this.setSel({ k: "P", pid: d.pid });
        return;
      }

      if (d.act === "exp") {
        this.pOpen = this.pOpen === d.pid ? null : d.pid;
        this.openSheet("P");
        return;
      }
      if (d.act === "vset") {
        VIS[d.pid] = d.v;
        VISV++;
        document.dispatchEvent(new CustomEvent("vis-changed"));
        this.openSheet("P");
        cards.forEach((c) => {
          if (!c.vis) c.frame(0);
        });
        return;
      }
      if (d.act === "more") {
        this.showHid = !this.showHid;
        this.openSheet("P");
        return;
      }
    });

    const sx = (this.sx = document.createElement("div"));
    sx.className = "sedx";
    sx.hidden = true;
    st.appendChild(sx);

    const yn = (this.yn = document.createElement("button"));
    yn.type = "button";
    yn.className = "ynite";
    yn.innerHTML = `<i>☾</i><b>昨夜整理了 ${NIGHT_SUM.length} 件</b><em>${NIGHT_SUM.length}</em>`;
    yn.setAttribute("aria-label", `昨夜整理了 ${NIGHT_SUM.length} 件，点一下放一遍`);
    st.appendChild(yn);

    yn.addEventListener("click", () => {
      hot = this;
      this.goMode("night", true);
    });

    const ns = (this.ns = document.createElement("div"));
    ns.className = "nsum";
    ns.hidden = true;
    st.appendChild(ns);
    ns.addEventListener("click", () => this.hideSum());

    sx.addEventListener("click", (e) => {
      if (this.sxDrag) {
        this.sxDrag = false;
        return;
      }
      if (e.target.closest("[data-act=x]")) {
        hot = this;
        this.sedBack();
        return;
      }
      if (e.target.closest("[data-act=unveil]")) {
        this.foldOpen = true;
        const ol = this.sx.querySelector(".sx-l.fold");
        if (ol) ol.classList.remove("veil");
        e.target.closest("[data-act=unveil]").remove();
        return;
      }
      const tb = e.target.closest(".sx-tab");
      if (tb) {
        hot = this;
        if (this.sel && tb.dataset.box !== this.sel.box) {
          const i2 = SEDBOX.findIndex((r) => r[0] === tb.dataset.box);
          this.setSel({ k: "S", box: tb.dataset.box, back: this.sel.back });
          buzz(6);
          if (AU.on) ding(260 + i2 * 37, 0.7, 0.05, 0, 1400);
        }
        return;
      }
      if (e.target.closest(".sx-bar")) {
        hot = this;
        this.sxPos(this.sxF > SXF[1] + 0.01 ? SXF[1] : this.sxF < SXF[1] - 0.01 ? SXF[1] : SXF[2], true);
        buzz(4);
      }
    });

    {
      const toL = (cx, cy) => {
        const r = this.cv.getBoundingClientRect();
        return [((cx - r.left) / r.width) * W, ((cy - r.top) / r.height) * H, r];
      };
      let q = null;
      const begin = (cx, cy, id, target) => {
        const col = target && target.closest ? target.closest(".sx-col") : null,
          [x, y, r] = toL(cx, cy);
        q = {
          id,
          x0: x,
          y0: y,
          cy0: cy,
          lx: x,
          ly: cy,
          lt: performance.now(),
          vx: 0,
          vy: 0,
          mode: null,
          col,
          f0: this.sxF,
          hw: Math.max(1, sx.getBoundingClientRect().height),
          cw: r.width,
        };
        this.sxDrag = false;
      };
      const move = (cx, cy, e) => {
        if (!q) return;
        const [x, y] = toL(cx, cy),
          now = performance.now(),
          dt = Math.max(1, now - q.lt);
        q.vx = q.vx * 0.4 + ((x - q.lx) / dt) * 0.6;
        q.vy = q.vy * 0.4 + ((cy - q.ly) / dt) * 0.6;
        q.lx = x;
        q.ly = cy;
        q.lt = now;
        const hi = this.sxF <= SXF[2] + 0.005,
          dx = x - q.x0,
          dyC = cy - q.cy0,
          ax = Math.abs(dx),
          ay = Math.abs(y - q.y0),
          canScroll = hi && q.col && q.col.scrollHeight > q.col.clientHeight + 1;
        if (!q.mode) {
          if (canScroll && ay >= ax && (q.col.scrollTop > 0 || dyC < 0)) q.mode = "scroll";
          else if (ax < 5 && ay < 5) {
            if (e && e.cancelable && !canScroll) e.preventDefault();
            return;
          } else if (ax > ay * 1.15 && this.carOpen()) {
            q.mode = "car";
            q.cx = x;
            this.carW = q.cw;
          } else {
            q.mode = "sheet";
            q.cy = cy;
            q.f0 = this.sxF;
          }
          if (q.mode !== "scroll") this.sxDrag = true;
        }
        if (q.mode === "scroll") return;
        if (e && e.cancelable) e.preventDefault();
        if (q.mode === "car") {
          this.carMove(x - q.cx);
          return;
        }
        const f = q.f0 + (cy - q.cy) / q.hw,
          lo = SXF[2],
          hi2 = SXF[0];
        this.sxPos(f < lo ? lo - (lo - f) * 0.3 : f > hi2 ? hi2 + (f - hi2) * 0.3 : f, false);
      };
      const end = (cancel) => {
        if (!q) return;
        const Q = q;
        q = null;
        if (!Q.mode || Q.mode === "scroll") return;
        if (performance.now() - Q.lt > 90) {
          Q.vx = 0;
          Q.vy = 0;
        }
        if (Q.mode === "car") {
          this.carEnd(cancel ? 0 : Q.lx - Q.cx, cancel ? 0 : Q.vx);
          return;
        }

        const v = cancel ? 0 : (Q.vy / Q.hw) * 1000,
          f = this.sxF,
          proj = f + v * 0.16;
        let best = SXF[1],
          bd = 9;

        {
          const fromLow = Q.f0 >= SXF[0] - 0.01;
          if (
            !cancel &&
            (f > SXF[0] + 0.04 || (fromLow && (f > SXF[0] + 0.015 || v > 0.5)) || proj > SXF[0] + 0.2)
          ) {
            this.sedBack();
            buzz(4);
            return;
          }
        }
        for (const s2 of SXF) {
          const d2 = Math.abs(s2 - proj);
          if (d2 < bd) {
            bd = d2;
            best = s2;
          }
        }
        if (Math.abs(v) > 0.9 && Math.abs(best - Q.f0) < 0.01) {
          const ord2 = [...SXF].sort((a, b) => a - b),
            i0 = ord2.findIndex((s2) => Math.abs(s2 - Q.f0) < 0.01);
          if (i0 >= 0) best = ord2[clamp(i0 + Math.sign(v), 0, ord2.length - 1)];
        }
        this.sxPos(best, true);
        if (Math.abs(best - Q.f0) > 0.01) buzz(4);
      };
      sx.addEventListener(
        "touchstart",
        (e) => {
          if (e.touches.length !== 1) {
            end(true);
            return;
          }
          const t = e.touches[0];
          begin(t.clientX, t.clientY, t.identifier, e.target);
        },
        { passive: true },
      );
      sx.addEventListener(
        "touchmove",
        (e) => {
          if (!q) return;
          const t = [...e.changedTouches].find((t2) => t2.identifier === q.id);
          if (t) move(t.clientX, t.clientY, e);
        },
        { passive: false },
      );
      sx.addEventListener("touchend", () => end(false));
      sx.addEventListener("touchcancel", () => end(true));

      sx.addEventListener("pointerdown", (e) => {
        if (e.pointerType !== "mouse" || e.button !== 0 || e.target.closest("button")) return;
        begin(e.clientX, e.clientY, "m", e.target);
        try {
          sx.setPointerCapture(e.pointerId);
        } catch (er) {}
      });
      sx.addEventListener("pointermove", (e) => {
        if (e.pointerType === "mouse" && q && q.id === "m") move(e.clientX, e.clientY, null);
      });
      sx.addEventListener("pointerup", (e) => {
        if (e.pointerType === "mouse" && q && q.id === "m") end(false);
      });
      sx.addEventListener("pointercancel", (e) => {
        if (e.pointerType === "mouse" && q && q.id === "m") end(true);
      });
      let wl = 0;
      sx.addEventListener(
        "wheel",
        (e) => {
          const col = e.target.closest && e.target.closest(".sx-col"),
            hi = this.sxF <= SXF[2] + 0.005;
          if (hi && col && (e.deltaY > 0 || col.scrollTop > 0)) return;
          e.preventDefault();
          const now = performance.now();
          if (now - wl < 420 || Math.abs(e.deltaY) < 4) return;
          wl = now;
          const ord2 = [...SXF].sort((a, b) => a - b),
            i0 = ord2.reduce(
              (bi, s2, i) => (Math.abs(s2 - this.sxF) < Math.abs(ord2[bi] - this.sxF) ? i : bi),
              0,
            );
          this.sxPos(ord2[clamp(i0 + (e.deltaY > 0 ? -1 : 1), 0, ord2.length - 1)], true);
        },
        { passive: false },
      );
      window.addEventListener("resize", () => {
        if (this.sx && !this.sx.hidden) this.sxPos(this.sxF, false);
      });
    }
  }

  optDots(d) {
    for (const row of d.querySelectorAll(".orow")) {
      const dot = row.querySelector(".odot"),
        b =
          row.querySelector('button[aria-pressed="true"]') ||
          [...row.querySelectorAll("button")].find((x) => OPT[x.dataset.k] === x.dataset.v);
      if (!dot || !b || !b.offsetWidth) continue;
      const x = b.offsetLeft + b.offsetWidth / 2;
      if (!dot._x) dot.style.transition = "none";
      dot.style.transform = `translateX(${x.toFixed(1)}px)`;
      if (!dot._x) {
        void dot.offsetWidth;
        dot.style.transition = "";
      }
      dot._x = x;
    }
  }
  markOpt() {
    if (this.el && this.def.theme !== "white") this.el.classList.toggle("ncool", OPT.dui === "cool");
    if (this.el) this.el.classList.toggle("idxn0", OPT.idxn === "none");

    const VI = this.visIds,
      cardOk = (k) => !VI || !OPT_CARD[k] || OPT_CARD[k].some((id) => VI.has(id)),
      show = (e, on) => {
        if (!e) return;
        const was = e.hidden;
        e.hidden = !on;
        if (was && on && e.animate)
          e.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 320, easing: "ease-out" });
      };
    if (this.optS) {
      let n = 0;
      for (const [el, ks, d, only] of this.optS) {
        const ch = ks
          .filter((k) => OPT[k] !== OPT_DEF[k])
          .map((k) => {
            const o = OPTS.find((o) => o[0] === k),
              v = o[2].find((x) => x[0] === OPT[k]);
            return o[1] + (v ? v[1] : "");
          });
        n += ch.length;
        const th = this.panelTh || this.def.theme,
          na = !optOk(only, th);
        el.textContent = ch.length ? "改了：" + ch.join("、") : "默认";
        let vis = 0;
        if (d)
          for (const row of d.querySelectorAll(".orow")) {
            const k = row.dataset.k,
              ok = optOk(OPT_ONLY[k], th) && cardOk(k);
            show(row, ok);
            row.classList.remove("na");
            if (ok) vis++;
            const t = row.querySelector("em");
            if (t) t.textContent = "";
          }
        el.classList.toggle("chg", ch.length > 0);
        if (d) {
          d.classList.remove("na");
          show(d, !na && vis > 0);
        }
      }
      if (this.optR) this.optR.disabled = n === 0;
    }
    if (this.optS) for (const S of this.optS) if (S[2] && S[2].open) this.optDots(S[2]);
    this.optB.forEach((b) => {
      b.setAttribute("aria-pressed", OPT[b.dataset.k] === b.dataset.v);
      if (b.dataset.k === "light" && VI) {
        const cur = OPT_C.some((id) => VI.has(id));
        b.hidden = (b.dataset.v === "flora" && !cur) || (b.dataset.v === "prism" && !cur && !VI.has("web"));
        if (!cur && OPT.light === "flora" && b.dataset.v === "moon") b.setAttribute("aria-pressed", true);
      }
      if (b.dataset.v === "prism" && this.sc && this.sc.prismK === 0) {
        b.disabled = true;
        b.title = "该场景使用月光";
      }
      if (b.dataset.k === "sky") {
        const th = this.panelTh || this.def.theme,
          off = th === "dark" && OPT.light !== "flora";
        b.disabled = off;
        b.title = off ? "暗版的天色在花窗里" : "";
      }
    });
  }

  showLinks() {
    const D = this.sc.dbg && this.sc.dbg();
    if (!D || !D.spread || !D.list || !D.items) return;
    const ok = (it) =>
      it && it.sx > 30 && it.sx < 270 && it.sy > 60 && it.sy < 430 && !(it.hide > 0.5) && !(it.vf < 0.3);
    let best = null,
      bn = 0;
    for (const it of D.list) {
      if (!ok(it)) continue;
      const nb = (D.spread.adj[it.id] || []).filter((id) => ok(D.items[id])).length;
      if (nb > bn) {
        bn = nb;
        best = it;
      }
    }
    if (best) {
      D.spread.fire(best.id, 1, this.t);
      if (!this.vis) this.frame(0);
    }
  }

  pzKick(sx, sy, amt = 1) {
    const pz = this.pz,
      cfg = this.sc.glass;
    pz.ft = Math.min(1, pz.ft + amt);
    pz.ox = pz.oy = 0;
    if (!cfg) return;
    const { win, flo } = glassQuads(this.c, cfg),
      top = mixP(win[0], win[1], 0.5),
      bot = mixP(flo[0], flo[1], 0.5),
      u = clamp((sy - top[1]) / (bot[1] - top[1] || 1), 0.15, 1),
      axX = lerp(top[0], bot[0], u);
    const per = u * ((cfg.floor.ax || 56) + (cfg.floor.ask || 46) / 2) * this.c.s(cfg.floor.d);
    pz.daz.t = clamp(pz.daz.t + ((sx - axX) / (per || 1)) * 0.55, -1.1, 1.1);
  }
  prism(c) {
    const g = this.g,
      pz = this.pz,
      K = pz.k.v,
      f = pz.f.v;
    PZ.paint(pz.th.v);
    const cz = this.cam.z.v,
      sx = CX + (this.sp.x.v - this.cam.x.v) * cz,
      sy = CY + (this.sp.y.v - this.cam.y.v) * cz,
      R0 = Math.max(this.sp.rx.v, this.sp.ry.v) * cz;
    const R = R0 * 0.95,
      cx = sx + pz.x.v,
      cy = sy + pz.y.v,
      rot = this.t * 0.015 + pz.th.v * 0.1;

    g.save();
    g.translate(cx, cy);
    g.rotate(rot);
    g.scale(R, R * 1.1);
    g.globalCompositeOperation = "color";
    g.globalAlpha = Math.min(1, 0.3 * K * (1 - 0.5 * f));
    g.drawImage(PZ.soft, -1, -1, 2, 2);
    g.restore();

    if (f > 0.02) {
      const Rf = R0 * (0.95 - 0.62 * f);
      g.save();
      g.translate(cx, cy);
      g.rotate(rot + (1 - f) * 0.3);
      g.scale(Rf, Rf * 1.1);
      g.globalCompositeOperation = "color";
      g.globalAlpha = Math.min(1, 0.62 * K * f);
      g.drawImage(PZ.cv, -1, -1, 2, 2);
      g.globalCompositeOperation = "lighter";
      g.globalAlpha = 0.1 * K * f;
      g.drawImage(PZ.cv, -1, -1, 2, 2);
      g.restore();
    }

    {
      const ax = cx + R * 0.25,
        ay = cy - R * 1.05,
        a0 = 2.02 + 0.22 * Math.sin(pz.th.v * 0.8);
      for (const [da, w, L, a] of [
        [0, 0.34, 2.3, 0.06],
        [0.4, 0.2, 1.9, 0.04],
      ]) {
        g.save();
        g.translate(ax, ay);
        g.rotate(a0 + da - Math.PI / 2);
        g.globalCompositeOperation = "lighter";
        g.globalAlpha = a * K * (1 + 0.7 * f);
        g.drawImage(PZ.beam, (-R * w) / 2, 0, R * w, R * L);
        g.restore();
      }
    }

    const F = this.sc.prismFloor;
    if (F) {
      const fy = c.P(F[0], 150, F[1])[1];
      if (fy > 0 && fy < H + 40) {
        g.save();
        g.translate(cx * 0.7 + CX * 0.3, fy);
        g.scale(1, 0.24);
        g.rotate(rot * 1.3 + 0.4);
        g.scale(R * 1.2, R * 1.2);
        g.globalCompositeOperation = "lighter";
        g.globalAlpha = (0.09 + 0.06 * f) * K;
        g.drawImage(PZ.soft, -1, -1, 2, 2);
        g.globalAlpha = 0.08 * f * K;
        g.drawImage(PZ.cv, -1, -1, 2, 2);
        g.restore();
      }
    }
    g.globalCompositeOperation = "source-over";
    g.globalAlpha = 1;
  }
  pickIdx(k) {
    hot = this;

    if (k === "S") {
      this.closeSheet();
      this.setSel(this.sel && this.sel.k === "S" ? null : { k: "S" });
      return;
    }

    if (k === "P" && this.sel && this.sel.k === "S") this.setSel(null);
    if (k === "P") {
      if (this.sheetK === k) {
        this.closeSheet();
        if (this.sel && this.sel.k === k) this.setSel(null);
        return;
      }
      if (this.sel && this.sel.k === k) {
        this.setSel(null);
        return;
      }
      this.openSheet(k);
      return;
    }
    this.closeSheet();
    this.setSel(this.sel && this.sel.k === k ? null : { k });
  }

  drawerIn(el) {
    if (!el || !el.animate || REDUCE) return;
    el.getAnimations().forEach((a) => a.cancel());
    el.animate(
      [
        { clipPath: "inset(100% 0 0 0 round 20px 20px 0 0)" },
        { clipPath: "inset(0% 0 0 0 round 20px 20px 0 0)" },
      ],
      { duration: 460, easing: "cubic-bezier(.2,.85,.25,1)" },
    );
  }
  drawerOut(el, ms = 260) {
    if (!el || !el.animate || REDUCE) return;
    el.getAnimations().forEach((a) => a.cancel());
    el.animate(
      [
        { clipPath: "inset(0% 0 0 0 round 20px 20px 0 0)", opacity: 1 },
        { clipPath: "inset(100% 0 0 0 round 20px 20px 0 0)", opacity: 0.6 },
      ],
      { duration: ms, easing: "cubic-bezier(.4,0,.8,.4)", fill: "forwards" },
    );
  }
  openSheet(k) {
    const sh = this.sheet,
      fresh = sh.hidden || sh.classList.contains("leave");
    this.sheetK = k;
    clearTimeout(this.shT);
    sh.classList.remove("leave");
    this.mark();

    const cnt = (pid) =>
        MEM.L3.filter((m) => m.pid === pid).length +
        MEM.L2.filter((m) => m.pid === pid).length +
        MEM.L1.filter((m) => m.pid === pid).length,
      rel = { self: "自己", close: "亲近", normal: "普通", avoid: "不想看见" },
      U = this.def.unit || "珠子",
      vn = [
        ["mark", "只认" + U],
        ["name", "标上名字"],
        ["hide", "不显示"],
      ];
    const row = (p) => {
      const op = this.pOpen === p.pid;
      return (
        `<li class="${op ? "open" : ""}"><button type="button" class="row" data-act="exp" data-pid="${p.pid}" aria-expanded="${op}"><i style="background:rgb(${PTINT[p.bead] || INK})"></i><b>${safeLabel(p.name)}</b><small>${DEMO ? rel[p.rel] + " · " : ""}${cnt(p.pid)}</small></button>` +
        (op
          ? `<div class="pv"><span>画面上</span>${vn.map(([v, t]) => `<button type="button" data-act="vset" data-pid="${p.pid}" data-v="${v}" aria-pressed="${VIS[p.pid] === v}">${t}</button>`).join("")}<button type="button" class="go" data-act="who" data-pid="${p.pid}">看 TA 在哪 ›</button></div>`
          : "") +
        "</li>"
      );
    };
    const shown = PPL.filter((p) => !hidden(p.pid)),
      hid = PPL.filter((p) => hidden(p.pid));
    sh.innerHTML =
      `<div class="sh-h"><b>人</b><span>点一个人，看 TA 在哪儿</span></div><ul>` +
      shown.map(row).join("") +
      (hid.length
        ? `<li><button type="button" class="row more" data-act="more"><b>不显示的人 · ${hid.length}</b><small>${this.showHid ? "再藏起来" : "点开才列出来"}</small></button></li>` +
          (this.showHid ? hid.map(row).join("") : "")
        : "") +
      "</ul>";

    if (fresh) {
      sh.querySelectorAll(".sh-h,li").forEach((e, j) =>
        e.style.setProperty("--d", 120 + Math.min(j, 12) * 40),
      );
      sh.hidden = false;
      sh.classList.remove("on");
      void sh.offsetWidth;
      sh.classList.add("on");
      sh.scrollTop = 0;
      this.drawerIn(sh);
    }
  }

  closeSheet() {
    if (!this.sheet) return;
    const k = this.sheetK,
      sh = this.sheet;
    this.sheetK = null;

    if (!sh.hidden && !sh.classList.contains("leave")) {
      sh.classList.add("leave");
      this.drawerOut(sh);
      clearTimeout(this.shT);
      this.shT = setTimeout(() => {
        sh.hidden = true;
        sh.classList.remove("leave", "on");
        sh.getAnimations().forEach((a) => a.cancel());
      }, 280);
    }
    if (k === "S" && this.sel && this.sel.k === "S") this.setSel(null);
    this.mark();
  }

  mark() {
    if (!this.idxB) return;
    const s = this.sel;
    let at = null;
    this.idxB.forEach((b) => {
      const k = b.dataset.k,
        on = (s && s.k === k) || this.sheetK === k;
      b.setAttribute("aria-pressed", on);
      if (on) {
        b.setAttribute("aria-current", "true");
        at = b;
      } else b.removeAttribute("aria-current");
    });

    const ind = this.idxInd;
    if (ind && !(ind.parentNode && ind.parentNode.classList.contains("scrub"))) {
      if (at) {
        ind.style.width = at.offsetWidth + "px";
        ind.style.transform = `translateX(${at.offsetLeft.toFixed(1)}px)`;
        ind.style.opacity = 1;
      } else ind.style.opacity = 0;
    }
  }

  back() {
    if (this.sheetK) {
      this.closeSheet();
      buzz(4);
      return;
    }
    if (this.user && this.pop && this.pop.it) {
      this.pop = null;
      this.user = this.sel ? this.clampU(this.focusSel()) : null;
      buzz(4);
      if (!this.vis) this.frame(0);
      return;
    }
    if (this.sel) {
      this.setSel(null);
      buzz(4);
      return;
    }
    if (this.user) {
      this.user = null;
      if (!this.vis) this.frame(0);
    }
  }
  crumbText() {
    if (this.mode !== "day" || this.dipTo || (this.ns && !this.ns.hidden)) return "";
    const s = this.sel,
      IDN = { L3: "核心", L2: "事实", L1: "流水" };
    let t = "";
    if (s) {
      if (IDN[s.k]) t = IDN[s.k];
      else if (s.k === "P") t = "人 · " + PBY[s.pid].name;
      else if (s.k === "S") t = "沉淀" + (s.box ? " · " + SEDBOX.find((x) => x[0] === s.box)[1] : "");
    } else if (this.sheetK === "P") t = "人";
    const it = this.user && this.pop && this.pop.it;
    if (it && it.text) {
      const x = it.text.length > 11 ? it.text.slice(0, 10) + "…" : it.text;
      t = t ? t + " · " + x : x;
    } else if (!t && this.user) t = "回去";
    return t ? "‹ " + t : "";
  }
  setSel(sel) {
    this.pop = null;
    const was = this.carOpen(),
      was0 = this.sel;
    this.sel = sel ? Object.assign({ t0: this.t }, sel) : null;
    if (this.carOpen() && !was) {
      this.sxF = SXF[1];
      this.camFastT = this.t;
    } else if (sel && sel.k === "S" && !(was0 && was0.k === "S")) this.camFastT = this.t;
    this.user = this.clampU(sel && this.sc.focusFor ? this.focusSel() : null);
    this.mark();
    this.sedSync();
    this.announce(null);
    if (!this.vis) this.frame(0);
  }

  sedViewOf(f) {
    if (f >= SXF[1]) {
      const t = Math.min(1.3, (f - SXF[1]) / (SXF[0] - SXF[1]));
      return { dy: 66 * t, zk: 1 + 0.1 * t };
    }
    const t = Math.min(1.3, (SXF[1] - f) / (SXF[1] - SXF[2]));
    return { dy: -36 * t, zk: 1 - 0.06 * t };
  }
  focusSel() {
    if (!this.sel || !this.sc.focusFor) return null;
    if (!this.carOpen()) return this.sc.focusFor(this.sel, this);
    const v0 = SED_VIEW;
    SED_VIEW = this.sedViewOf(this.sxF == null ? SXF[1] : this.sxF);
    try {
      return this.sc.focusFor(this.sel, this);
    } finally {
      SED_VIEW = v0;
    }
  }
  sedView() {
    if (!this.carOpen()) return;
    this.user = this.clampU(this.focusSel());
    if (!this.vis) this.frame(0);
  }

  sxPos(f, anim) {
    this.sxF = f;
    const sh = this.sx && this.sx.querySelector(".sx-sheet");
    if (!sh) return;
    const hw = this.sx.getBoundingClientRect().height || this.cv.getBoundingClientRect().height - 58;
    sh.style.transition = anim ? "transform .46s cubic-bezier(.2,.85,.25,1)" : "none";
    sh.style.transform = `translate3d(0,${((f - SXF[2]) * hw).toFixed(1)}px,0)`;
    sh.style.setProperty("--o", clamp((SXF[1] - f) / (SXF[1] - SXF[2]), 0, 1).toFixed(3));
    sh.classList.toggle("hi", f <= SXF[2] + 0.005);
    if (f > SXF[2] + 0.005)
      for (const col of sh.querySelectorAll(".sx-col")) if (col.scrollTop) col.scrollTop = 0;
    this.sedView();
  }

  sedSync() {
    const s = this.sel,
      i = s && s.k === "S" && s.box ? SEDBOX.findIndex((r) => r[0] === s.box) : -1,
      L = this.sedFx || (this.sedFx = []),
      cur = L.find((x) => x.tc == null);
    if (cur && cur.i !== i) cur.tc = this.t;
    if (i >= 0 && (!cur || cur.i !== i)) L.push({ i, t0: this.t, tc: null });
    if (this.sx) {
      if (i >= 0) this.renderSedX(i);
      else this.hideSedX();
    }
    if (this.shint) {
      const on = !!(s && s.k === "S" && !s.box),
        el = this.shint;
      clearTimeout(this.shT2);
      if (on) {
        el.innerHTML = `<b>沉淀</b> ${MEM.count.S} 条 · 不浮上来，但都还在<br>点地上一样，打开看看`;
        el.hidden = false;
        el.classList.remove("on");
        void el.offsetWidth;
        el.classList.add("on");
      } else if (!el.hidden) {
        el.classList.remove("on");
        this.shT2 = setTimeout(() => {
          el.hidden = true;
        }, 400);
      }
    }
  }

  sedBack() {
    this.setSel(null);
  }

  goMode(m, replay) {
    if (!DEMO && m !== "day") return;
    if (!this.vis) {
      this.setMode(m);
      this.replay = !!replay;
      return;
    }
    this.dipTo = m;
    this.dipRp = !!replay;
    this.dipT = this.t;
    this.btns.forEach((b, i) => b.setAttribute("aria-pressed", MODES[i][0] === m));
    if (this.yn) this.yn.classList.add("away");
  }

  renderSedX(i) {
    const el = this.sx,
      ord = this.sc.sedOrd || [0, 1, 2, 3, 4],
      k = Math.max(0, ord.indexOf(i));
    clearTimeout(this.sxT);
    if (el.hidden || !el.firstChild || el.classList.contains("out")) {
      const tabs = ord
        .map(
          (j, q) =>
            `<button type="button" class="sx-tab${q === k ? " on" : ""}" role="tab" aria-selected="${q === k}" data-box="${SEDBOX[j][0]}">${SEDBOX[j][1]}</button>`,
        )
        .join("");

      el.innerHTML = `<div class="sx-sheet"><div class="sx-bar" aria-hidden="true"><i class="sx-grab"></i></div><div class="sx-tabs" role="tablist">${tabs}</div><div class="sx-strip">${ord.map((j, q) => this.sedCol(j, q, ord.length)).join("")}</div></div>`;
      el.hidden = false;
      el.classList.remove("on");
      el.classList.add("out");
      this.sxTabK = k;
      this.sxSet(k, false);
      const cc = el.querySelectorAll(".sx-col")[k];
      if (cc) cc.classList.add("cur");
      const f = this.sxF == null ? SXF[1] : this.sxF;
      this.sxPos(f, false);
      void el.offsetWidth;
      el.classList.remove("out");
      el.classList.add("on");
      clearTimeout(this.sxInT);
      const fr = !this._sxOpen;
      this._sxOpen = true;
      if (fr) this.drawerIn(el);
    } else this.sxSet(k, true);
  }
  sedCol(i, q, n) {
    const [b, nm] = SEDBOX[i],
      L = MEM.S[b],
      X = MEM.Sx && MEM.Sx[b];

    const rows = L.map((x, j) => {
      let t = x.replace(/^(旧|否|档|收起)：/, ""),
        d = "";
      const m = t.match(/^((?:去年 |前年 )?\d+\/\d+) (.*)$/);
      if (m) {
        d = m[1];
        t = m[2];
      }
      const w = sedWhy(b, X && X[j]);
      if (!d && w.d) d = w.d;
      return `<li style="--d:${300 + Math.min(j, 12) * 45}"><span>${t}${w.t ? `<i class="sx-why">${w.t}</i>` : ""}</span>${d ? `<small>${b === "veto" ? "你说不对 · " : ""}${d}</small>` : ""}</li>`;
    }).join("");
    const veil = b === "fold" && !this.foldOpen;
    return `<div class="sx-col" role="tabpanel" aria-label="${nm}"><p class="sx-h" style="--d:240">${L.length} 条 · ${SED_DESC[b]}</p>${veil ? '<button type="button" class="sx-veil" data-act="unveil">点开看</button>' : ""}<ol class="sx-l ${b}${veil ? " veil" : ""}">${rows}</ol></div>`;
  }
  sxSet(k, anim, px = 0) {
    const st = this.sx && this.sx.querySelector(".sx-strip");
    this.sxK = k;
    if (!st) return;
    if (this.sxTabK !== k) {
      this.sxTabK = k;
      this.sx.querySelectorAll(".sx-tab").forEach((b, j) => {
        b.classList.toggle("on", j === k);
        b.setAttribute("aria-selected", j === k);
      });
    }
    st.style.transition = anim ? "transform .55s cubic-bezier(.22,.8,.24,1)" : "none";
    st.style.transform = `translate3d(calc(${-k * 100}% + ${px.toFixed(1)}px),0,0)`;
  }
  carOpen() {
    const s = this.sel;
    return !!(s && s.k === "S" && s.box && this.sc.sedOrd && this.sc.sedPt);
  }

  carMove(dx) {
    if (!this.carOpen()) return;
    const ord = this.sc.sedOrd,
      n = ord.length,
      k = this.sxK || 0;
    let f = -dx / W;
    const p0 = k + f;
    if (p0 < 0) f = -k + p0 * 0.25;
    else if (p0 > n - 1) f = n - 1 - k + (p0 - n + 1) * 0.25;
    const pos = clamp(k + f, 0, n - 1),
      a = Math.floor(pos),
      b = Math.min(n - 1, a + 1),
      u = pos - a,
      A = this.sc.sedPt(ord[a]),
      B = this.sc.sedPt(ord[b]);
    const v0 = SED_VIEW;
    SED_VIEW = this.sedViewOf(this.sxF == null ? SXF[1] : this.sxF);
    this.user = this.clampU(sedAim(A[0], lerp(A[1], B[1], u), lerp(A[2], B[2], u), SED_Z, A[3]));
    SED_VIEW = v0;
    this.sxSet(k, false, -f * (this.carW || this.cv.getBoundingClientRect().width));
    if (!this.vis) this.frame(0);
  }

  carEnd(dx, v) {
    if (!this.carOpen()) return;
    const ord = this.sc.sedOrd,
      n = ord.length,
      k = this.sxK || 0,
      f = -dx / W;
    let k2 = Math.abs(f) > 0.18 ? k + Math.sign(f) * Math.max(1, Math.round(Math.abs(f))) : k;
    if (k2 === k && Math.abs(v) > 0.22 && Math.abs(dx) > 10 && Math.sign(v) === Math.sign(dx))
      k2 = k - Math.sign(v);
    k2 = clamp(k2, 0, n - 1);
    if (k2 !== k) {
      this.setSel({ k: "S", box: SEDBOX[ord[k2]][0], back: this.sel.back });
      buzz(6);
      if (AU.on) ding(260 + ord[k2] * 37, 0.7, 0.05, 0, 1400);
    } else {
      this.sxSet(k, true);
      this.user = this.clampU(this.focusSel());
      if (!this.vis) this.frame(0);
    }
  }
  showSum() {
    const el = this.ns;
    if (!el) return;
    clearTimeout(this.nsT);
    el.innerHTML = `<h5>昨夜整理了 ${NIGHT_SUM.length} 件<small>都还在，什么都没删 · 点一下收起</small></h5><ol>${NIGHT_SUM.map(
      ([k, v], j) => {
        const w = nightWhy(k);
        return `<li style="--d:${120 + j * 70}"><b>${k}</b><span>${v}${w ? `<i class="nw">${w}</i>` : ""}</span></li>`;
      },
    ).join("")}</ol>`;
    el.hidden = false;
    el.classList.remove("on", "out");
    void el.offsetWidth;
    el.classList.add("on");
  }
  hideSum(now) {
    const el = this.ns;
    if (!el || el.hidden) return;
    clearTimeout(this.nsT);
    if (now) {
      el.hidden = true;
      return;
    }
    el.classList.add("out");
    this.nsT = setTimeout(() => {
      el.hidden = true;
      el.classList.remove("out", "on");
    }, 400);
  }
  hideSedX() {
    this.foldOpen = false;
    this._sxOpen = false;
    const el = this.sx;
    if (!el || el.hidden) return;
    el.classList.add("out");
    el.classList.remove("on");
    this.drawerOut(el, 300);
    clearTimeout(this.sxT);
    this.sxT = setTimeout(() => {
      el.hidden = true;
      el.innerHTML = "";
      el.classList.remove("out");
      el.getAnimations().forEach((a) => a.cancel());
    }, 320);
  }

  clampU(u) {
    const F = this.sc.frame;
    if (!u || !F) return u;
    const den = 1 - (1 - 1 / Math.max(0.5, u.z)) * F.d,
      s = den > 0.05 ? 1 / den : 20,
      hw = W / 2 / s,
      hh = H / 2 / s;
    const ax = (x0, x1, h, c) => (x1 - x0 < 2 * h ? (x0 + x1) / 2 : clamp(c, x0 + h, x1 - h));

    const hb = this.idxB ? (IDX_TOP - CY) / s : hh,
      ay = (y0, y1, c) => (y1 - y0 < hh + hb ? (y0 + hh + y1 - hb) / 2 : clamp(c, y0 + hh, y1 - hb));
    const ex = CX + (u.x - CX) * F.d,
      ey = CY + (u.y - CY) * F.d,
      ex2 = ax(F.x0, F.x1, hw, ex),
      ey2 = ay(F.y0, this.sel && this.sel.k === "S" && F.y1S ? F.y1S : F.y1, ey);

    return Object.assign({}, u, {
      x: CX + (ex2 - CX) / F.d,
      y: CY + (ey2 - CY) / F.d,
      fx: u.x,
      fy: u.y,
      ox: (ex - ex2) * 0.45,
      oy: (ey - ey2) * 0.45,
    });
  }

  selOf(m) {
    const s = this.sel;
    if (!s || !m) return -1;
    const ok = s.k === "P" ? m.pid === s.pid : s.k === "S" ? m.L === "S" : m.L === s.k;
    return ok ? 1 : 0;
  }
  selHi(m, sx = CX, sy = CY) {
    if (this.selOf(m) !== 1) return 0;
    const h = m.h != null ? m.h : (m.h = (hashS(m.id) % 997) / 997);
    return seg(this.t - this.sel.t0 - Math.hypot(sx - CX, sy - CY) / 380 - h * 0.35, 0, 0.7);
  }
  selDim() {
    return this.sel ? 0.62 * seg(this.t - this.sel.t0, 0, 0.6) : 0;
  }
  toW(sx, sy) {
    const cz = this.cam.z.v;
    return [this.cam.x.v + (sx - CX) / cz, this.cam.y.v + (sy - CY) / cz];
  }
  tapAt(sx, sy) {
    if (MIRRORING && this._tapFix) {
      [sx, sy] = this._tapFix;
    }
    this._tapFix = null;
    const [wx, wy] = this.toW(sx, sy);
    this.fx.push({ x: sx, y: sy, t0: this.t, k: "tap" });
    this.pzKick(sx, sy);

    const so = this.sel && this.sel.k === "S" && this.sel.box;
    if (so && this.t - this.sel.t0 < 0.3) return;
    if (this.sheetK) {
      this.closeSheet();
      return;
    }
    if (this.sc.poke && this.sc.poke(sx, sy, this)) {
      buzz(5);
      if (!this.vis) this.frame(0);
      return;
    }
    let si = this.sc.sedHit ? this.sc.sedHit(sx, sy, this) : -1;

    if (si < 0 && this.sc.sedHit && this.camHist) {
      const c = this.c,
        keep = { cx: c.cx, cy: c.cy, cz: c.cz, ox: c.ox, oy: c.oy, od: c.od, breath: c.breath },
        now = performance.now();
      for (let j = this.camHist.length - 1; j >= 0 && si < 0; j--) {
        const h = this.camHist[j];
        if (now - h.t > 380) break;
        Object.assign(c, h.s);
        si = this.sc.sedHit(sx, sy, this);
      }
      Object.assign(c, keep);

      if (si < 0 && this.sel && this.sel.k === "S" && !this.sel.box && this.t - (this.sel.t0 || 0) < 1.6)
        si = this.sc.sedHit(sx, sy, this, 1.7);
    }

    if (si >= 0 && !so && this.sel && this.sel.k !== "S" && this.sc.probe) {
      const pr = this.sc.probe(sx, sy, this);
      if (pr && pr.k === "item") si = -1;
    }
    if (so) {
      if (si >= 0 && SEDBOX[si][0] !== this.sel.box) {
        this.setSel({ k: "S", box: SEDBOX[si][0], back: this.sel.back });
        buzz(8);
        if (AU.on) ding(260 + si * 37, 0.7, 0.05, ((sx - CX) / CX) * 0.6, 1400);
      } else this.sedBack();
      return;
    }
    if (si >= 0) {
      const back = !!(this.sel && this.sel.k === "S");
      this.closeSheet();
      this.setSel({ k: "S", box: SEDBOX[si][0], back });
      buzz(8);
      if (AU.on) ding(260 + si * 37, 0.7, 0.05, ((sx - CX) / CX) * 0.6, 1400);
      return;
    }

    {
      const fo = this.user && this.pop && this.pop.it,
        pr = fo && this.sc.probe ? this.sc.probe(sx, sy, this) : null;
      if (pr && pr.id === fo.id) {
        this.pop = null;
        this.closeSheet();
        this.user = this.sel ? this.clampU(this.focusSel()) : null;
        buzz(4);
        if (!this.vis) this.frame(0);
        return;
      }
    }
    const res = this.sc.tap ? this.sc.tap(wx, wy, sx, sy, this) : undefined;
    if (this.sel && this.sel.k === "S" && res) {
      this.sel = null;
      this.mark();
      this.sedSync();
    }
    if (this.sel && (res === undefined || res === null)) {
      this.setSel(null);
      return;
    }
    if (res === undefined && this.user) this.pop = null;

    this.user = this.clampU(res !== undefined ? res : null);
    if (!this.vis) this.frame(0);
  }

  scaleOf(it) {
    let s = 1;
    if (this.press && this.pressIt === it) s *= 1 + 0.08 * seg(this.t - this.press.t0, 0, 0.15);
    if (this.pop && this.pop.it === it) {
      const u = this.t - this.pop.t0;
      s *= 1 + 0.14 * Math.exp(-u * 5) * Math.sin(u * 15 + 0.2);
    }
    return s;
  }
  popIt(it) {
    if (this.press && this.press.holdN > 1 && this.pop && this.pop.it === it) return;
    this.pop = { it, t0: this.t };
    this.announce(it);
  }

  announce(it) {
    if (!this.parked)
      document.dispatchEvent(
        new CustomEvent("focus-memory", { detail: { card: this, id: it?.id, sel: this.sel } }),
      );
    if (!this.live) return;
    let t = "";
    if (it && it.text) {
      const lk = MEM.links
        .filter(([a, b]) => a === it.id || b === it.id)
        .slice(0, 3)
        .map(([a, b]) => {
          const m = MEM.all[a === it.id ? b : a];
          return m ? m.text : null;
        })
        .filter(Boolean);
      t = "在看：" + it.text + (lk.length ? "。连着：" + lk.join("；") : "");
    } else if (this.sel) {
      const s = this.sel,
        IDN = { L3: "核心", L2: "事实", L1: "流水" };
      t = IDN[s.k]
        ? "推到" + IDN[s.k] + "这一层，" + MEM.count[s.k] + " 条"
        : s.k === "P"
          ? "在看" + PBY[s.pid].name + "的那几串"
          : s.k === "S" && s.box
            ? "打开沉淀里的" + SEDBOX.find((x) => x[0] === s.box)[1] + "，" + MEM.S[s.box].length + " 条"
            : "沉淀";
    } else t = "回到平时";
    if (t !== this.liveS) {
      this.liveS = t;
      this.live.textContent = t;
    }
  }
  setMode(m, quiet) {
    if (!DEMO && m !== "day") return;
    this.mode = m;
    this.mt = 0;
    this.user = null;
    this.sel = null;
    this.closeSheet();
    this.sedFx = [];
    this.hideSedX();
    this.mark();
    this.sc.reset && this.sc.reset(m, this);
    if (this.yn) this.yn.hidden = m !== "day";
    if (m !== "day") this.hideSum(true);
    this.btns.forEach((b, i) => b.setAttribute("aria-pressed", MODES[i][0] === m));
    if (!quiet && !this.vis) this.frame(0);
  }
  size() {
    const r = this.cv.getBoundingClientRect();
    if (!r.width) return;
    const w = Math.round(r.width * DPR * Q),
      h = Math.round(r.height * DPR * Q);
    if (w !== this.cv.width || h !== this.cv.height) {
      this.cv.width = w;
      this.cv.height = h;
    }
    this.c.S = this.cv.width / W;
  }
  frame(dt) {
    if (this.dipTo && this.t - this.dipT >= 0.22) {
      const m = this.dipTo,
        rp = this.dipRp;
      this.dipTo = null;
      this.setMode(m);
      this.replay = rp;
      this.dipIn = this.t;
    }
    const t0 = performance.now(),
      sc = this.sc,
      len = LEN[this.mode];
    this.t += dt * (REDUCE ? 0.5 : 1);
    this.mt += dt;
    if (this.sedFx && this.sedFx.length)
      this.sedFx = this.sedFx.filter((x) => x.tc == null || this.t - x.tc < 0.6);
    if (this.replay && this.mode === "night" && this.mt >= LEN.night - 0.06) {
      this.replay = false;
      this.setMode("day");
      this.dipIn = this.t;
      this.showSum();
    }

    {
      const p0 = this.press,
        on = !!(p0 && !p0.moved && !p0.car && this.t - p0.t0 > 0.2),
        vs = this.vs == null ? 1 : this.vs;
      this.vs = vs + ((on ? 0 : 1) - vs) * (1 - Math.exp(-dt / 0.3));
      this.vt = this.vt == null ? this.t : this.vt + dt * (REDUCE ? 0.5 : 1) * this.vs;
    }
    const k = (this.k = this.mt % len),
      v = sc.view(this.mode, k, this.vt, this),
      u = this.user,
      C = this.cam,
      Q = this.camPre,
      P = this.sp,
      pr = this.press;

    if (CALMING) {
      if (!this.biasHold) this.biasHold = this.bias || [0, 0, 0];
    } else this.biasHold = null;
    const BI = this.biasHold ? (this.biasHold.length === 3 ? null : this.biasHold) : this.bias;
    const bx = u && BI ? (BI[0] - u.x) * 0.3 : 0,
      by = u && BI ? (BI[1] - u.y) * 0.3 : 0;
    const ub =
      u && (bx || by)
        ? this.clampU({ x: (u.fx != null ? u.fx : u.x) + bx, y: (u.fy != null ? u.fy : u.y) + by, z: u.z })
        : u;
    Q.x.t = u ? ub.x : v.x;
    Q.y.t = u ? ub.y : v.y;
    Q.z.t = u ? u.z : v.z;
    C.x.t = Q.x.v;
    C.y.t = Q.y.v;
    C.z.t = Q.z.v;
    this.orb.x.t = u && ub.ox ? ub.ox : 0;
    this.orb.y.t = u && ub.oy ? ub.oy : 0;
    P.x.t = u ? (u.fx != null ? u.fx : u.x) : v.sx;
    P.y.t = u ? (u.fy != null ? u.fy : u.y) : v.sy;
    P.rx.t = u ? u.rx : v.rx;
    P.ry.t = u ? u.ry : v.ry;
    P.a.t = v.fog * (u ? 1.08 : 1);
    if (pr && !pr.moved) {
      const [wx, wy] = this.toW(pr.x, pr.y),
        h = seg(this.t - pr.t0, 0, 0.25) * 0.45;
      P.x.t = lerp(P.x.t, wx, h);
      P.y.t = lerp(P.y.t, wy, h);
    }

    CALMING = !!(pr && !pr.moved && !pr.car && this.t - pr.t0 > 0.2);
    if (pr && this.pressIt && !pr.moved && performance.now() - pr.started >= 450 + pr.holdN * 600) {
      pr.holdN++;
      if (sc.hold) sc.hold(pr, pr.holdN, this);
      if (pr.holdN === 1) {
        this.fx.push({ x: pr.x, y: pr.y, t0: this.t, k: "hold" });
        buzz(4);
      }
    }

    {
      const fast = this.camFastT != null && this.t - this.camFastT < 1.6;
      if (fast !== this.camFastOn) {
        this.camFastOn = fast;
        for (const s2 of Object.values(this.camPre)) s2.k = fast ? 7.5 : 5;
        for (const s2 of Object.values(this.cam)) s2.k = fast ? 5.4 : 3.2;
      }
    }
    const n = dt > 0.04 ? 2 : 1;
    for (let j = 0; j < n; j++) for (const s of this.springs) s.step(dt / n);

    if (REDUCE) {
      const far = Math.abs(Q.x.t - C.x.v) + Math.abs(Q.y.t - C.y.v) + Math.abs(Q.z.t - C.z.v) * 120;
      if (far > 4) {
        for (const s of [...Object.values(this.camPre), ...Object.values(this.orb)]) {
          s.v = s.t;
          s.s = 0;
        }
        for (const ax of ["x", "y", "z"]) {
          C[ax].v = C[ax].t = Q[ax].v;
          C[ax].s = 0;
        }
        this.rmDip = this.t;
      }
    }
    const g = this.g,
      c = this.c;

    {
      const H = this.camHist || (this.camHist = []);
      H.push({
        t: performance.now(),
        s: { cx: c.cx, cy: c.cy, cz: c.cz, ox: c.ox, oy: c.oy, od: c.od, breath: c.breath },
      });
      if (H.length > 30) H.shift();
    }
    c.k = k;
    c.t = this.t;
    c.dt = dt;
    c.mode = this.mode;
    c.cx = C.x.v;
    c.cy = C.y.v;
    c.cz = C.z.v;
    c.ox = this.orb.x.v;
    c.oy = this.orb.y.v;
    c.od = sc.frame ? sc.frame.d : 1;
    c.cap = "";
    c.breath = 0;
    this.req.length = 0;
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
    if (TH.bg) TH.bg(this, g);
    else {
      g.fillStyle = sc.bg || "#070a08";
      g.fillRect(0, 0, this.cv.width, this.cv.height);
    }
    TILT.a = this.pz.az || 0;
    TILT.e = this.pz.el || 0;
    TILT.v = Math.min(1, this.pz.tv || 0);
    sc.draw(c);
    c.scr();
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";

    {
      const pz = this.pz;
      if (pr && pr.holdN) pz.bo += dt * 0.9;
      else {
        if (Math.abs(pz.bo) > 0.8) {
          const q = Math.round(pz.bo / (Math.PI / 2));
          pz.kq += q;
          pz.bo -= (q * Math.PI) / 2;
        }
        pz.bo *= Math.exp(-dt / 1.3);
      }

      pz.th.t = 0.2 + (pz.az || 0) * 0.45 + (pz.el || 0) * 0.12 + pz.bo * 0.5;
      pz.ft *= Math.exp(-dt / 1.5);
      pz.f.t = pz.ft;
      pz.x.t = pz.ox * pz.ft;
      pz.y.t = pz.oy * pz.ft;
      pz.k.t =
        OPT.light === "prism" ? (this.mode === "night" ? 0.65 : 1) * (sc.prismK != null ? sc.prismK : 1) : 0;

      pz.daz.t *= Math.exp(-dt / 9);
      pz.del.t *= Math.exp(-dt / 9);

      gyroStep(dt);
      {
        const a0 = pz.az || 0;
        pz.az = clamp(pz.daz.v + GYRO.saz * 0.95, -1.2, 1.2);
        pz.tv = (pz.tv || 0) * Math.exp(-(dt || 0.016) / 0.5) + Math.abs(pz.az - a0) * 6;
      }
      pz.el = clamp(
        0.42 * Math.sin(this.t * 0.075 + 2.1) + 0.16 * Math.sin(this.t * 0.2) + pz.del.v + GYRO.sel * 0.7,
        -1,
        1,
      );
      for (const s of [pz.th, pz.ang, pz.f, pz.k, pz.daz, pz.del]) s.step(Math.min(dt, 0.05));
    }
    this.fog(P.a.v);
    if (TH.under) TH.under(this, g);
    if (TH.over) TH.over(this, g);
    {
      const it = this.pop && this.pop.it;
      if (this.user && it && it.sx != null && !(it.hide > 0.5) && it.text && this.t - this.pop.t0 < 20)
        c.label(
          it.id,
          (VIS[it.pid] === "name" && it.pid !== "you" && PBY[it.pid] ? PBY[it.pid].name + " · " : "") +
            it.text,
          it.sx,
          it.sy,
          9,
          WARM,
        );
    }
    this.drawLabels();
    this.drawFx();

    if (this.mode !== "day") {
      const f = Math.max(1 - k / 0.6, (k - (len - 1.1)) / 1.1, 0);
      if (f > 0) {
        g.fillStyle = col(TH.fog, ease(Math.min(1, f)) * 0.35);
        g.fillRect(0, 0, W, H);
      }
    }

    {
      const DK = 0.8;
      let fd = 0;
      if (this.dipTo) fd = DK * ease(clamp((this.t - this.dipT) / 0.22, 0, 1));
      else if (this.dipIn != null) {
        const u = (this.t - this.dipIn) / 0.5;
        if (u < 1) fd = DK * (1 - ease(u));
      }
      if (fd > 0.005) {
        g.fillStyle = col(TH.white ? "224,222,232" : "14,18,26", fd);
        g.fillRect(0, 0, W, H);
      }
    }

    {
      const bz = this.mode !== "day";
      if (bz !== this._busy) {
        this._busy = bz;
        this.cv.parentNode.classList.toggle("busy", bz);
      }
    }
    if (this.yn) {
      const away = !!(
          this.sel ||
          this.user ||
          this.sheetK ||
          this.dipTo ||
          this.mode !== "day" ||
          (this.ns && !this.ns.hidden)
        ),
        mini = this.t > 6,
        s = (away ? "a" : "") + (mini ? "m" : "");
      if (s !== this.ynS) {
        this.ynS = s;
        this.yn.classList.toggle("away", away);
        this.yn.classList.toggle("mini", mini);
      }
    }
    if (this.rmDip != null) {
      const u = (this.t - this.rmDip) / 0.1;
      if (u < 1) {
        g.setTransform(this.c.S, 0, 0, this.c.S, 0, 0);
        g.fillStyle = col(TH.fog, 0.7 * (1 - u));
        g.fillRect(0, 0, W, H);
      } else this.rmDip = null;
    }
    if (this.crumb) {
      const ct = this.crumbText();
      if (ct !== this.crS) {
        this.crS = ct;
        if (ct) this.crumb.textContent = ct;
        this.crumb.classList.toggle("off", !ct);
      }
    }
    sc.over(c);
    if (c.cap !== this.capS) {
      this.capS = c.cap;
      this.capEl.textContent = c.cap;
    }
    this.ms = this.ms * 0.9 + (performance.now() - t0) * 0.1;
  }

  drawFx() {
    const g = this.g;
    this.fx = this.fx.filter((f) => this.t - f.t0 < 1.2);

    {
      const p = this.press;
      if (p && !p.moved && !p.car && this.pressIt) {
        const u = (performance.now() - p.started) / 1000,
          a0 = clamp((u - 0.12) / 0.1, 0, 1);
        if (a0 > 0) {
          const fill = p.holdN ? 1 : clamp((u - 0.12) / 0.33, 0, 1),
            r = 15 + 2 * (p.holdN ? Math.min(1, p.holdN) : 0);
          g.strokeStyle = col(dk(WARM), 0.14 * a0);
          g.lineWidth = 0.8;
          g.beginPath();
          g.arc(p.x, p.y, r, 0, 7);
          g.stroke();
          g.strokeStyle = col(dk(WARM), (p.holdN ? 0.38 : 0.55) * a0);
          g.lineWidth = 1.1;
          g.beginPath();
          g.arc(p.x, p.y, r, -Math.PI / 2, -Math.PI / 2 + fill * Math.PI * 2);
          g.stroke();
          const angle = -Math.PI / 2 + 2 * Math.PI * fill + (p.holdN && !REDUCE ? 0.85 * (u - 0.45) : 0);
          drawWaterDrop(g, p.x + r * Math.cos(angle), p.y + r * Math.sin(angle), 4.6, a0, OPT.thread);
        }
      }
    }
    for (const f of this.fx) {
      const u = this.t - f.t0;

      const L = f.k === "tap" ? 0.9 : f.k === "hold" ? 1.2 : 0.45,
        v = clamp(u / L, 0, 1),
        e = 1 - Math.pow(1 - v, 3),
        R = (f.k === "down" ? 14 : 18) + (f.k === "down" ? 10 : f.k === "tap" ? 34 : 26) * e;
      glow(g, f.x, f.y, R, (f.k === "down" ? 0.22 : f.k === "tap" ? 0.26 : 0.14) * Math.pow(1 - v, 1.6));
    }
  }

  drawLabels() {
    const sticky = (r) => {
        const L0 = this.lbl.get(r.key);
        return (r.prio < 5 || (this.mode === "day" && r.prio < 7)) && L0 && L0.gone == null && L0.rank < 3
          ? 1.5
          : 0;
      },
      seenT = new Set();
    const g = this.g,
      now = this.t,
      seen = new Set(),
      req = this.req
        .sort((a, b) => b.prio + sticky(b) - (a.prio + sticky(a)))
        .filter((r) => !seen.has(r.key) && !seenT.has(r.text) && seen.add(r.key) && seenT.add(r.text));
    req.forEach((r, i) => {
      let L = this.lbl.get(r.key);
      if (!L) {
        L = { born: now };
        this.lbl.set(r.key, L);
      }
      Object.assign(L, r, { gone: null, rank: i });
    });
    for (const [key, L] of this.lbl) {
      if (!seen.has(key)) {
        if (L.gone == null) L.gone = now;
        if (now - L.gone > 0.35) {
          this.lbl.delete(key);
          continue;
        }
      }
    }
    const FS = 10,
      X0 = 19,
      X1 = W - 19,
      Y0 = this.mode === "day" ? 10 : this.mode === "say" ? (this.k > 6 ? 104 : 76) : 42,
      Y1 = this.idxB ? IDX_TOP : H - 10,
      placed = [],
      segs = [];
    const all = [...this.lbl.values()].sort((a, b) => (a.gone != null) - (b.gone != null) || a.rank - b.rank);

    const fo = this.user && this.pop && this.pop.it,
      fr = 5;
    let foKey = null;
    if (fo && fo.sx != null && !(fo.hide > 0.5)) foKey = fo.id;
    const segHit = (a, b, c2, d) => {
      const o = (p, q, r) => (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0]);
      return o(a, b, c2) * o(a, b, d) < 0 && o(c2, d, a) * o(c2, d, b) < 0;
    };
    const segNear = (a, b, c2, d) => {
      let m = 1e9;
      for (let i = 0; i <= 6; i++) {
        const p = mixP(a, b, i / 6);
        for (let j = 0; j <= 6; j++) {
          const q = mixP(c2, d, j / 6);
          m = Math.min(m, Math.hypot(p[0] - q[0], p[1] - q[1]));
        }
      }
      return m;
    };
    const segBox = (a, b, o) => {
      for (let i = 1; i < 8; i++) {
        const u = i / 8,
          x = lerp(a[0], b[0], u),
          y = lerp(a[1], b[1], u);
        if (x > o.x0 - 1 && x < o.x1 + 1 && y > o.y0 - 1 && y < o.y1 + 1) return true;
      }
      return false;
    };
    g.font = F(FS);
    for (const L of all) {
      const out = L.gone != null ? 1 - (now - L.gone) / 0.35 : 1,
        age = now - L.born;
      if (L.x < 4 || L.x > W - 4 || L.y < Y0 - 2 || L.y > Y1 + 4) continue;
      const dot = () => {
        g.fillStyle = col(dk(L.color), 0.5 * out);
        g.beginPath();
        g.arc(L.x + 4, L.y - 4, 1, 0, 7);
        g.fill();
      };
      if (L.rank >= 3 && L.gone == null) {
        if (L.rank <= 6) dot();
        continue;
      }
      const LN = OPT.label !== "box",
        tw = g.measureText(L.text).width,
        bw = tw + (LN ? 8 : 12),
        bh = FS + 8,
        isF = L.key === foKey;
      const box = (q) => {
        const dx = q & 1 ? -1 : 1,
          dy = q & 2 ? 1 : -1,
          ax = L.x + dx * (isF ? 12 : 9),
          ay = L.y + dy * (isF ? 12 : 10),
          x0 = clamp(dx > 0 ? ax : ax - bw, X0, X1 - bw),
          y0 = clamp(ay - bh / 2, Y0, Y1 - bh);
        const b = { q, ax, ay, x0, y0, x1: x0 + bw, y1: y0 + bh };
        b.e = [q & 1 ? b.x1 : b.x0, LN ? b.y1 - 1.5 : b.y0 + bh / 2];
        const ang = Math.atan2(b.e[1] - L.y, b.e[0] - L.x);
        b.s = isF ? [L.x + Math.cos(ang) * fr, L.y + Math.sin(ang) * fr] : [L.x, L.y];
        return b;
      };
      const hit = (b) =>
        placed.some((o) => b.x0 < o.x1 + 2 && b.x1 > o.x0 - 2 && b.y0 < o.y1 + 1 && b.y1 > o.y0 - 1) ||
        segs.some(
          (sg) =>
            segBox(sg[0], sg[1], b) || segHit(sg[0], sg[1], b.s, b.e) || segNear(sg[0], sg[1], b.s, b.e) < 4,
        ) ||
        placed.some((o) => segBox(b.s, b.e, o));
      const pref = L.q != null ? [L.q, 0, 1, 2, 3] : L.x > W * 0.62 ? [1, 0, 3, 2] : [0, 1, 2, 3];
      let B = null;
      for (const q of pref) {
        const b = box(q);
        if (!hit(b)) {
          B = b;
          break;
        }
      }
      if (!B) {
        dot();
        continue;
      }
      L.q = B.q;
      placed.push(B);
      segs.push([B.s, B.e]);
      if (LN) {
        const tc = dk(L.color),
          hl = TH.white ? "250,250,252" : "8,10,16",
          rgt = !(B.q & 1),
          lp = seg(age, 0, 0.14),
          up = seg(age, 0.1, 0.26),
          fa = ease(clamp((age - 0.16) / 0.22, 0, 1)) * out;
        g.lineCap = "round";
        g.strokeStyle = col(tc, 0.5 * out);
        g.lineWidth = 0.55;
        g.beginPath();
        g.moveTo(B.s[0], B.s[1]);
        g.lineTo(lerp(B.s[0], B.e[0], lp), lerp(B.s[1], B.e[1], lp));
        g.stroke();
        if (up > 0) {
          const ux = rgt ? B.e[0] + (bw - 3) * ease(up) : B.e[0] - (bw - 3) * ease(up),
            ug = g.createLinearGradient(B.e[0], 0, rgt ? B.x1 : B.x0, 0);
          ug.addColorStop(0, col(tc, 0.5 * out));
          ug.addColorStop(1, col(tc, 0.08 * out));
          g.strokeStyle = ug;
          g.beginPath();
          g.moveTo(B.e[0], B.e[1]);
          g.lineTo(ux, B.e[1]);
          g.stroke();
        }
        if (fa <= 0.01) continue;
        const lift = 1.5 * (1 - fa),
          tx = rgt ? B.x0 + 3 : B.x1 - 3,
          ty = B.y0 + bh / 2 - 1 + lift;
        g.textAlign = rgt ? "left" : "right";
        g.textBaseline = "middle";

        g.save();
        g.shadowColor = `rgba(${hl},${(TH.white ? 0.7 : 0.72) * fa})`;
        g.shadowBlur = (TH.white ? 3.2 : 4) * (g.getTransform().a || 1);
        g.lineJoin = "round";
        g.strokeStyle = `rgba(${hl},${(TH.white ? 0.42 : 0.5) * fa})`;
        g.lineWidth = TH.white ? 1.7 : 1.5;
        g.strokeText(L.text, tx, ty);
        g.restore();
        g.fillStyle = col(tc, 0.97 * fa);
        g.fillText(L.text, tx, ty);
        continue;
      }
      const lp = seg(age, 0, 0.12);
      g.strokeStyle = col(dk(L.color), 0.45 * out);
      g.lineWidth = 0.6;
      g.beginPath();
      g.moveTo(B.s[0], B.s[1]);
      g.lineTo(lerp(B.s[0], B.e[0], lp), lerp(B.s[1], B.e[1], lp));
      g.stroke();
      if (lp < 1) continue;
      const fa = ease(clamp((age - 0.12) / 0.18, 0, 1)) * out;
      if (fa <= 0.01) continue;
      const lift = 2 * (1 - fa);
      g.fillStyle = col(TH.box, 0.82 * fa);
      g.beginPath();
      g.roundRect ? g.roundRect(B.x0, B.y0 + lift, bw, bh, 3) : g.rect(B.x0, B.y0 + lift, bw, bh);
      g.fill();
      g.textAlign = "left";
      g.textBaseline = "middle";
      g.fillStyle = col(dk(L.color), 0.96 * fa);
      g.fillText(L.text, B.x0 + 6, B.y0 + bh / 2 + 0.5 + lift);
    }
  }
  fog(a) {
    const g = this.g,
      cz = this.cam.z.v,
      sx = CX + (this.sp.x.v - this.cam.x.v) * cz,
      sy = CY + (this.sp.y.v - this.cam.y.v) * cz;
    const rx = Math.max(20, this.sp.rx.v * cz),
      ry = Math.max(20, this.sp.ry.v * cz),
      x0 = sx - rx,
      x1 = sx + rx,
      y0 = sy - ry,
      y1 = sy + ry;

    const fl = !TH.white && (TH.floK || 0) > 0.5;
    if (TH.white || fl) g.globalCompositeOperation = "destination-out";
    g.globalAlpha = a * (fl ? 0.85 : TH.fogK);
    g.drawImage(SPR.hole, x0, y0, rx * 2, ry * 2);
    g.fillStyle = col(TH.haze, 1);
    if (y0 > 0) g.fillRect(0, 0, W, y0 + 0.5);
    if (y1 < H) g.fillRect(0, y1 - 0.5, W, H - y1 + 0.5);
    if (x0 > 0) g.fillRect(0, y0, x0 + 0.5, ry * 2);
    if (x1 < W) g.fillRect(x1 - 0.5, y0, W - x1 + 0.5, ry * 2);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
  }
}

function setOpt(k, v) {
  if (OPT[k] === v) return;
  OPT[k] = v;
  for (const c of cards) {
    c.markOpt();
    if (k === "light" && v === "prism") c.pzKick(CX, CY * 0.8, 0.5);
    if (k === "thread" && c.vis) c.showLinks();
    if (!c.vis) c.frame(0);
  }
}

const drift = (t, a, s = 0) =>
  a *
  (Math.sin(t * 0.11 + s) * 0.6 + Math.sin(t * 0.067 + 2.1 + s) * 0.3 + Math.sin(t * 0.173 + 0.7 + s) * 0.2);

let last = 0,
  tickN = 0,
  slow = 33,
  slowT = 0;
function loop(ts) {
  requestAnimationFrame(loop);
  if (ts - last < 31) return;
  const gap = ts - last,
    dt = Math.min(0.1, gap / 1000);
  last = ts;
  tickN++;

  if (gap < 400 && !window.__noAdapt) {
    slow = slow * 0.9 + gap * 0.1;
    if (slow > 46) {
      slowT += dt;
      if (slowT > 1.5 && Q > 0.62) {
        Q = Math.max(0.6, Q - 0.15);
        slowT = 0;
        slow = 33;
        cards.forEach((c) => c.size());
      }
    } else slowT = 0;
  }
  const vis = cards.filter((c) => c.vis);

  for (const c of vis) {
    if (c.parked) {
      c.pend = 0;
      continue;
    }
    c.pend += dt;
    if (vis.length > 2 && c !== hot && (tickN + c.i) % 2) continue;
    c.frame(Math.min(c.parked ? 0.2 : 0.1, c.pend));
    c.pend = 0;
  }
}
function boot(defs, host) {
  defs.forEach((d, i) => {
    const c = new Card(d, i);
    cards.push(c);
    host.appendChild(c.el);
    c.cv.__card = c;
  });
  const io = new IntersectionObserver(
    (es) =>
      es.forEach((e) => {
        e.target.__card.vis = e.isIntersecting;
      }),
    { rootMargin: "60px" },
  );
  const ro = new ResizeObserver((es) =>
    es.forEach((e) => {
      const c = e.target.__card;
      c.size();
      if (!c.vis) c.frame(0);
    }),
  );
  for (const c of cards) {
    io.observe(c.cv);
    ro.observe(c.cv);
    c.size();
    c.frame(0);
  }
  requestAnimationFrame(loop);
  const txt = [
    SAY,
    REPLY,
    GLY,
    M3.join(""),
    M3S.join(""),
    M2.map((m) => m[0]).join(""),
    M1.map((m) => m[0]).join(""),
    SEDN.flat().join(""),
    PEOPLE.map((p) => p[1]).join(""),
    SAYN.join(""),
    NIGHTN.join(""),
    N_REPL_NEW,
    N_DREAM,
    N_ADD,
    N_PROMO_T,
    "核心事实流水原话沉淀人物表",
  ].join("");
  if (document.fonts && document.fonts.load)
    document.fonts
      .load('12px "Noto Serif SC"', txt)
      .then(() =>
        cards.forEach((c) => {
          if (!c.vis) c.frame(0);
        }),
      )
      .catch(() => {});
}
