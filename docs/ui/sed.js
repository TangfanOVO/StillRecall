// 沉淀层与展开动画
"use strict";
const STONE = [
  ["218,236,252", "150,192,232", "64,98,148", "240,248,255"],
  ["206,200,192", "138,130,122", "64,58,54", "232,226,218"],
  ["246,150,140", "176,46,52", "84,16,26", "255,214,206"],
  ["246,216,150", "200,146,66", "104,64,26", "255,236,196"],
  ["218,194,248", "148,108,212", "70,46,118", "238,226,255"],
];
const STONE_GLOW = ["168,202,236", "200,190,176", "222,98,72", "236,200,122", "186,160,236"];

function crystal(g, x, y, w, h, ang, P, a = 1) {
  g.save();
  g.translate(x, y);
  g.rotate(ang);
  g.globalAlpha *= a;
  const hw = w / 2,
    q = w / 4,
    c1 = -h * 0.72,
    c2 = -h * 0.77,
    t = -h;
  const face = (pts, fill) => {
    g.beginPath();
    g.moveTo(pts[0][0], pts[0][1]);
    for (let i = 1; i < pts.length; i++) g.lineTo(pts[i][0], pts[i][1]);
    g.closePath();
    g.fillStyle = fill;
    g.fill();
  };
  face(
    [
      [-hw, 0],
      [-q, 1],
      [-q, c2],
      [-hw, c1],
    ],
    col(P[0], 0.9),
  );
  face(
    [
      [-q, 1],
      [q, 1],
      [q, c2],
      [-q, c2],
    ],
    col(P[1], 0.88),
  );
  face(
    [
      [q, 1],
      [hw, 0],
      [hw, c1],
      [q, c2],
    ],
    col(P[2], 0.94),
  );
  face(
    [
      [-hw, c1],
      [-q, c2],
      [0, t],
    ],
    col(P[3], 0.95),
  );
  face(
    [
      [-q, c2],
      [q, c2],
      [0, t],
    ],
    col(P[0], 0.96),
  );
  face(
    [
      [q, c2],
      [hw, c1],
      [0, t],
    ],
    col(P[1], 0.95),
  );
  g.fillStyle = "rgba(255,255,255,.2)";
  g.beginPath();
  g.moveTo(-q * 0.5, -h * 0.08);
  g.lineTo(-q * 0.1, -h * 0.08);
  g.lineTo(-q * 0.1, c2 * 0.96);
  g.lineTo(-q * 0.5, c2 * 0.92);
  g.closePath();
  g.fill();
  g.strokeStyle = col(P[3], 0.75);
  g.lineWidth = 0.3;
  g.beginPath();
  g.moveTo(-q, 0);
  g.lineTo(-q, c2);
  g.lineTo(0, t);
  g.lineTo(q, c2);
  g.stroke();
  g.restore();
}

function cluster(g, x, y, s, P, seed, n = 5, wide = 1, tilt = 0, a = 1) {
  const rr = rng(seed),
    cs = [];
  for (let i = 0; i < n; i++) {
    const u = n === 1 ? 0 : i / (n - 1) - 0.5;
    cs.push({
      x: x + u * 10 * s * wide + (rr() - 0.5) * 2 * s,
      ang: tilt + u * 1.1 + (rr() - 0.5) * 0.3,
      h: (7 + rr() * 5) * s * (1 - Math.abs(u) * 0.7),
      w: (2.4 + rr() * 1.3) * s,
    });
  }
  g.fillStyle = `rgba(20,16,14,${0.95 * a})`;
  g.beginPath();
  g.ellipse(x, y + 0.6, 6.5 * s * wide, 2.2 * s, 0, 0, 7);
  g.fill();
  cs.sort((p, q) => q.h - p.h).forEach((c) => crystal(g, c.x, y + 0.6, c.w, c.h, c.ang, P, a));
}

const SED_SC = 3;
function sedSprite(w, h, draw) {
  const cv = canvas(Math.ceil(w * SED_SC), Math.ceil(h * SED_SC)),
    g = cv.getContext("2d"),
    pad = 4;
  g.setTransform(SED_SC, 0, 0, SED_SC, (w / 2) * SED_SC, (h - pad) * SED_SC);
  g.lineJoin = "round";
  g.lineCap = "round";
  draw(g);
  return { cv, w, h, ox: w / 2, oy: h - pad };
}
const putSed = (g, S, x, y, z = 1, a = 1) => {
  if (!S || a <= 0.01) return;
  g.globalAlpha = a;
  if (S.img) g.drawImage(S.img, S.sx, S.sy, S.sw, S.sh, x - S.ox * z, y - S.oy * z, S.w * z, S.h * z);
  else g.drawImage(S.cv, x - S.ox * z, y - S.oy * z, S.w * z, S.h * z);
  g.globalAlpha = 1;
};

const SED_W = 62,
  SED_K = SED_W / 3.3;
const COC_H = [1.05, 1.85, 1.4, 0.82, 1.6],
  COC_Y0 = 0.14;

function drawTie(g, x, y, vb, a, side) {
  if (!ready("sed") || a <= 0.01) return;
  const X = ATLAS.sed.extra,
    h = (SED_W * X.th) / X.tw,
    ox = X.tax * SED_W,
    oy = X.tay * h,
    mix = clamp(vb / 1.1, 0, 1);
  g.save();
  g.translate(x, y);
  if (side) g.scale(-1, 1);
  for (const [lv, w] of [
    [0, 1 - mix],
    [1, mix],
  ]) {
    if (w < 0.01) continue;
    g.globalAlpha = a * w;
    g.drawImage(IMG.sed, lv * X.tw, 2 * X.th, X.tw, X.th, -ox, -oy, SED_W, h);
  }
  g.globalAlpha = 1;
  g.restore();
}

let SEDW_PALE = null;
function sedwPale() {
  if (SEDW_PALE) return SEDW_PALE;
  const im = IMG.sedW,
    w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height;
  if (!w) return null;
  const cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(im, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data,
    sm = (a, b, x) => {
      const u = Math.min(1, Math.max(0, (x - a) / (b - a)));
      return u * u * (3 - 2 * u);
    };
  for (let i = 0; i < d.length; i += 4) {
    if (!d[i + 3]) continue;
    const r = d[i] / 255,
      g2 = d[i + 1] / 255,
      b = d[i + 2] / 255,
      l = r * 0.3 + g2 * 0.59 + b * 0.11,
      mx = Math.max(r, g2, b),
      mn = Math.min(r, g2, b),
      ch = mx - mn;
    const k = Math.max(sm(0.12, 0.3, ch), sm(0.5, 0.28, l));
    if (k < 0.01) continue;
    const L2 = 0.66 + 0.3 * Math.pow(l, 0.7),
      c = 0.3;
    let R = L2 + (r - l) * c,
      G = L2 + (g2 - l) * c,
      B = L2 + (b - l) * c + 0.015;
    d[i] = (r + (R - r) * k) * 255;
    d[i + 1] = (g2 + (G - g2) * k) * 255;
    d[i + 2] = (b + (B - b) * k) * 255;
  }
  q.putImageData(D, 0, 0);
  return (SEDW_PALE = cv);
}

const TILE_C = new WeakMap();
function tileSmall(im, sx, sy, sw, sh) {
  let M = TILE_C.get(im);
  if (!M) TILE_C.set(im, (M = new Map()));
  const k = sx + "," + sy;
  let cv = M.get(k);
  if (cv) return cv;
  const w = Math.round(sw / 2),
    h = Math.round(sh / 2);
  cv = canvas(w, h);
  const q = cv.getContext("2d");
  q.imageSmoothingQuality = "high";
  q.drawImage(im, sx, sy, sw, sh, 0, 0, w, h);
  M.set(k, cv);
  return cv;
}

function sedTileD(row, i) {
  if (!ready("sedD")) return null;
  const X = ATLAS.sedD.extra,
    h = (SED_W * X.th) / X.tw;
  return {
    cv: tileSmall(IMG.sedD, i * X.tw, row * X.th, X.tw, X.th),
    w: SED_W,
    h,
    ox: X.ax * SED_W,
    oy: X.ay * h,
    at: "sedD",
    img: null,
  };
}
function daisDrawD(g, cx, cy, K, a) {
  if (!ready("sedD") || a <= 0.01 || OPT.stand === "none") return;
  const D = ATLAS.sedD.extra.dais,
    w = D.pw * K,
    h = D.ph * K,
    x0 = cx - D.ax * w,
    y0 = cy - D.ay * h,
    row = OPT.stand === "cloth" ? D.rows.cloth : D.rows.plain;
  g.globalAlpha = a;
  g.drawImage(tileSmall(IMG.sedD, 0, D.y0 + D.h * row, D.w, D.h), x0, y0, w, h);
  g.globalAlpha = 1;
}
function sedTileW(row, i) {
  if (!ready("sedW")) return null;
  const X = ATLAS.sedW.extra,
    h = (SED_W * X.th) / X.tw,
    im = OPT.gem !== "pale" ? sedwPale() || IMG.sedW : IMG.sedW;
  return {
    cv: tileSmall(im, i * X.tw, row * X.th, X.tw, X.th),
    w: SED_W,
    h,
    ox: X.ax * SED_W,
    oy: X.ay * h,
    at: "sedW",
    img: null,
  };
}

function daisDraw(g, cx, cy, K, a) {
  if (!ready("sedW") || a <= 0.01 || OPT.stand === "none") return;
  const D = ATLAS.sedW.extra.dais,
    w = D.pw * K,
    h = D.ph * K,
    x0 = cx - D.ax * w,
    y0 = cy - D.ay * h,
    row = OPT.stand === "cloth" ? D.rows.cloth : D.rows.plain;

  g.globalAlpha = a;
  g.drawImage(tileSmall(IMG.sedW, 0, D.y0 + D.h * row, D.w, D.h), x0, y0, w, h);
  g.globalAlpha = 1;
}
function sedTile(row, i) {
  if (!ready("sed")) return null;
  const X = ATLAS.sed.extra,
    h = (SED_W * X.th) / X.tw;
  return {
    img: IMG.sed,
    sx: i * X.tw,
    sy: row * X.th,
    sw: X.tw,
    sh: X.th,
    w: SED_W,
    h,
    ox: X.ax * SED_W,
    oy: X.ay * h,
  };
}
const shadowE = (g, rx, ry = 2.4, a = 0.55) => {
  g.fillStyle = `rgba(2,3,3,${a})`;
  g.beginPath();
  g.ellipse(0, 0.8, rx, ry, 0, 0, 7);
  g.fill();
};
const RIM = "232,214,184";

const ob = (x, y, z) => [x + z * 0.34, -y - z * 0.42];
const poly4 = (g, pts, fill, stroke, lw = 0.4) => {
  g.beginPath();
  g.moveTo(pts[0][0], pts[0][1]);
  for (let i = 1; i < pts.length; i++) g.lineTo(pts[i][0], pts[i][1]);
  g.closePath();
  if (fill) {
    g.fillStyle = fill;
    g.fill();
  }
  if (stroke) {
    g.strokeStyle = stroke;
    g.lineWidth = lw;
    g.stroke();
  }
};

const JEWEL = [
  () =>
    sedSprite(46, 36, (g) => {
      shadowE(g, 17);
      const rx = 12,
        ry = 4.2,
        H = 9,
        X = -4;
      g.save();
      g.translate(X, 0);
      g.beginPath();
      g.ellipse(0, -H, rx, ry, 0, 0, 7);
      g.fillStyle = "#05070b";
      g.fill();
      cluster(g, 0, -H + 1.4, 0.9, STONE[0], 11, 5, 0.9);
      const body = g.createLinearGradient(-rx, 0, rx, 0);
      body.addColorStop(0, "#1d2638");
      body.addColorStop(0.55, "#111827");
      body.addColorStop(1, "#090c14");
      g.beginPath();
      g.moveTo(rx, -H);
      g.ellipse(0, -H, rx, ry, 0, 0, Math.PI);
      g.lineTo(-rx, 0);
      g.ellipse(0, 0, rx, ry, 0, Math.PI, 0, true);
      g.closePath();
      g.fillStyle = body;
      g.fill();
      g.strokeStyle = col(GOLD, 0.55);
      g.lineWidth = 0.5;
      g.beginPath();
      g.ellipse(0, -H * 0.35, rx, ry, 0, 0.05, Math.PI - 0.05);
      g.stroke();
      g.strokeStyle = col(RIM, 0.7);
      g.lineWidth = 0.45;
      g.beginPath();
      g.ellipse(0, -H, rx, ry, 0, 0, Math.PI);
      g.stroke();
      g.strokeStyle = col(GOLD, 0.35);
      g.beginPath();
      g.ellipse(0, -H, rx, ry, 0, Math.PI, Math.PI * 2);
      g.stroke();
      g.restore();
      g.save();
      g.translate(13, -6);
      g.rotate(0.22);
      g.beginPath();
      g.ellipse(0, 0, 4.2, 10.5, 0, 0, 7);
      g.fillStyle = "#141c2c";
      g.fill();
      g.strokeStyle = col(GOLD, 0.55);
      g.lineWidth = 0.5;
      g.stroke();
      g.strokeStyle = col(RIM, 0.3);
      g.beginPath();
      g.ellipse(0, 0, 2.4, 7, 0, 0, 7);
      g.stroke();
      g.restore();
    }),

  () =>
    sedSprite(46, 40, (g) => {
      shadowE(g, 18);
      const W = 26,
        H = 9,
        D = 11,
        X = -W / 2 - 2;
      g.save();
      g.translate(X, 0);
      {
        const L = [ob(0, H, D), ob(W, H, D), ob(W + 2, H + 9, D + 6), ob(2, H + 9, D + 6)],
          lg = g.createLinearGradient(0, L[0][1], 0, L[3][1]);
        lg.addColorStop(0, "#1a0a0e");
        lg.addColorStop(0.5, "#3c1620");
        lg.addColorStop(1, "#22100f");
        poly4(g, L, "#2a1d14", col(RIM, 0.5));
        poly4(
          g,
          [
            ob(1.4, H + 0.8, D + 0.5),
            ob(W - 0.6, H + 0.8, D + 0.5),
            ob(W + 1.2, H + 8, D + 5.3),
            ob(3.2, H + 8, D + 5.3),
          ],
          lg,
        );
        g.fillStyle = "rgba(255,190,190,.07)";
        poly4(
          g,
          [ob(4, H + 3, D + 2), ob(W - 4, H + 3, D + 2), ob(W - 3, H + 4.4, D + 3), ob(5, H + 4.4, D + 3)],
          "rgba(255,200,200,.08)",
        );
      }
      const op = g.createLinearGradient(0, ob(0, H, D)[1], 0, ob(0, H, 0)[1]);
      op.addColorStop(0, "#2a1f17");
      op.addColorStop(1, "#060504");
      poly4(g, [ob(0, H, 0), ob(W, H, 0), ob(W, H, D), ob(0, H, D)], op);
      cluster(g, ob(W * 0.32, 0, D * 0.5)[0], ob(0, H - 2, D * 0.5)[1], 0.8, STONE[1], 23, 3, 1, -1.15);
      cluster(g, ob(W * 0.7, 0, D * 0.55)[0], ob(0, H - 2.5, D * 0.55)[1], 0.75, STONE[1], 29, 3, 0.9, 1.1);
      const fr = g.createLinearGradient(0, -H, 0, 0);
      fr.addColorStop(0, "#3a2b1f");
      fr.addColorStop(1, "#22180f");
      poly4(g, [ob(0, 0, 0), ob(W, 0, 0), ob(W, H, 0), ob(0, H, 0)], fr);
      poly4(g, [ob(W, 0, 0), ob(W, 0, D), ob(W, H, D), ob(W, H, 0)], "#160f0a");
      g.strokeStyle = "rgba(120,92,64,.35)";
      g.lineWidth = 0.3;
      for (const yy of [2.2, 4.6, 6.8]) {
        g.beginPath();
        g.moveTo(...ob(0.5, yy, 0));
        g.quadraticCurveTo(...ob(W * 0.5, yy + 0.7, 0), ...ob(W - 0.5, yy - 0.2, 0));
        g.stroke();
      }
      g.strokeStyle = col(RIM, 0.62);
      g.lineWidth = 0.45;
      g.beginPath();
      g.moveTo(...ob(0, H, 0));
      g.lineTo(...ob(W, H, 0));
      g.lineTo(...ob(W, H, D));
      g.stroke();
      g.fillStyle = col(GOLD, 0.6);
      for (const xx of [0, W - 2.2]) {
        const p = ob(xx, 0, 0);
        g.fillRect(p[0], p[1] - 2.2, 2.2, 2.2);
        const p2 = ob(xx, H - 2.2, 0);
        g.fillRect(p2[0], p2[1], 2.2, 2.2);
      }
      {
        const k2 = ob(W / 2, H - 1, 0);
        g.fillStyle = col(GOLD, 0.55);
        g.fillRect(k2[0] - 1.6, k2[1], 3.2, 3.4);
        g.fillStyle = "#120c08";
        g.fillRect(k2[0] - 0.3, k2[1] + 1, 0.6, 1.6);
      }
      g.restore();
    }),

  () =>
    sedSprite(44, 40, (g) => {
      shadowE(g, 16);
      const W = 22,
        H = 9,
        D = 10,
        X = -W / 2 - 1.5,
        dome = 6;
      g.save();
      g.translate(X, 0);
      const arch = (z) => {
        const pts = [];
        for (let i = 0; i <= 12; i++) {
          const u = i / 12;
          pts.push(ob(u * W, H + Math.sin(u * Math.PI) * dome, z));
        }
        return pts;
      };
      const af = arch(0),
        ab = arch(D);
      {
        const tg = g.createLinearGradient(0, ab[6][1], 0, af[6][1]);
        tg.addColorStop(0, "#4a2423");
        tg.addColorStop(1, "#2a1313");
        g.beginPath();
        g.moveTo(af[0][0], af[0][1]);
        for (const p of af) g.lineTo(p[0], p[1]);
        for (let i = ab.length - 1; i >= 0; i--) g.lineTo(ab[i][0], ab[i][1]);
        g.closePath();
        g.fillStyle = tg;
        g.fill();
        g.strokeStyle = col(RIM, 0.28);
        g.lineWidth = 0.4;
        g.beginPath();
        g.moveTo(ab[0][0], ab[0][1]);
        for (const p of ab) g.lineTo(p[0], p[1]);
        g.stroke();
      }
      poly4(g, [ob(0, 0, 0), ob(W, 0, 0), ob(W, H, 0), ob(0, H, 0)], "#22100f");
      {
        const fg = g.createLinearGradient(0, af[6][1], 0, ob(0, H, 0)[1]);
        fg.addColorStop(0, "#3e1d1d");
        fg.addColorStop(1, "#2b1414");
        g.beginPath();
        g.moveTo(...ob(0, H, 0));
        for (const p of af) g.lineTo(p[0], p[1]);
        g.closePath();
        g.fillStyle = fg;
        g.fill();
      }
      poly4(g, [ob(W, 0, 0), ob(W, 0, D), ob(W, H, D), ob(W, H, 0)], "#140809");
      g.strokeStyle = col(RIM, 0.6);
      g.lineWidth = 0.45;
      g.beginPath();
      g.moveTo(af[0][0], af[0][1]);
      for (const p of af) g.lineTo(p[0], p[1]);
      g.stroke();
      g.strokeStyle = col(GOLD, 0.55);
      g.lineWidth = 1.1;
      for (const xx of [4, W - 4]) {
        g.beginPath();
        g.moveTo(...ob(xx, 0, 0));
        g.lineTo(...ob(xx, H, 0));
        for (let i = 0; i <= 6; i++) {
          const u = i / 6;
          g.lineTo(...ob(xx, H + Math.sin((xx / W) * Math.PI) * dome, u * D));
        }
        g.stroke();
      }
      g.strokeStyle = col(RED, 0.75);
      g.lineWidth = 0.5;
      g.beginPath();
      g.moveTo(...ob(0.6, H, 0));
      g.lineTo(...ob(W - 0.6, H, 0));
      g.stroke();
      const lk = ob(W / 2, H - 1.5, 0);
      g.fillStyle = col(GOLD, 0.75);
      g.fillRect(lk[0] - 2.4, lk[1] - 1, 4.8, 5.2);
      g.fillStyle = "#1a0606";
      g.beginPath();
      g.arc(lk[0], lk[1] + 1.2, 0.8, 0, 7);
      g.fill();
      g.fillRect(lk[0] - 0.35, lk[1] + 1.4, 0.7, 2);
      g.globalCompositeOperation = "lighter";
      const rg = g.createRadialGradient(lk[0], lk[1] + 1.4, 0, lk[0], lk[1] + 1.4, 5);
      rg.addColorStop(0, col(RED, 0.55));
      rg.addColorStop(1, col(RED, 0));
      g.fillStyle = rg;
      g.fillRect(lk[0] - 5, lk[1] - 4, 10, 10);
      g.globalCompositeOperation = "source-over";
      g.restore();
      crystal(g, 14.5, 0.2, 2.8, 6.5, 1.25, STONE[2]);
      crystal(g, 17.5, 0.4, 2.2, 4.6, -1.0, STONE[2]);
    }),

  () =>
    sedSprite(50, 32, (g) => {
      shadowE(g, 20, 2.6);
      const W = 32,
        H = 3.6,
        D = 13,
        X = -W / 2 - 2;
      g.save();
      g.translate(X, 0);
      const op = g.createLinearGradient(0, ob(0, H, D)[1], 0, ob(0, H, 0)[1]);
      op.addColorStop(0, "#2b241b");
      op.addColorStop(1, "#0d0b08");
      poly4(g, [ob(0, H, 0), ob(W, H, 0), ob(W, H, D), ob(0, H, D)], op);
      cluster(g, ob(W * 0.3, 0, D * 0.55)[0], ob(0, H - 1, D * 0.55)[1], 0.7, STONE[3], 31, 3, 1, -1.25, 0.9);
      cluster(g, ob(W * 0.62, 0, D * 0.4)[0], ob(0, H - 1, D * 0.4)[1], 0.8, STONE[3], 37, 4, 1.1, 1.2, 0.9);
      crystal(g, ...ob(W * 0.82, H - 0.6, D * 0.7), 2.4, 6, 1.45, STONE[3], 0.85);
      g.fillStyle = "rgba(150,146,136,.18)";
      g.beginPath();
      g.ellipse(...ob(W * 0.5, H, D * 0.5), W * 0.42, 3.8, 0, 0, 7);
      g.fill();
      poly4(g, [ob(0, 0, 0), ob(W, 0, 0), ob(W, H, 0), ob(0, H, 0)], "#2a2119");
      poly4(g, [ob(W, 0, 0), ob(W, 0, D), ob(W, H, D), ob(W, H, 0)], "#15110c");
      g.strokeStyle = col(RIM, 0.55);
      g.lineWidth = 0.45;
      g.beginPath();
      g.moveTo(...ob(0, H, 0));
      g.lineTo(...ob(W, H, 0));
      g.lineTo(...ob(W, H, D));
      g.stroke();
      {
        const tp = ob(W * 0.2, H, 0);
        g.save();
        g.translate(tp[0] - 1, tp[1] + 1.2);
        g.rotate(-0.22);
        g.fillStyle = "rgba(214,202,176,.78)";
        g.beginPath();
        g.moveTo(-3.6, -2);
        g.lineTo(2.6, -2);
        g.lineTo(3.8, 0);
        g.lineTo(2.6, 2);
        g.lineTo(-3.6, 2);
        g.closePath();
        g.fill();
        g.fillStyle = "#1a140e";
        g.beginPath();
        g.arc(2.2, 0, 0.5, 0, 7);
        g.fill();
        g.strokeStyle = "rgba(60,48,36,.6)";
        g.lineWidth = 0.3;
        g.beginPath();
        g.moveTo(-2.6, -0.6);
        g.lineTo(1, -0.6);
        g.moveTo(-2.6, 0.7);
        g.lineTo(0.2, 0.7);
        g.stroke();
        g.strokeStyle = col(RIM, 0.45);
        g.lineWidth = 0.3;
        g.beginPath();
        g.moveTo(2.2, 0);
        g.quadraticCurveTo(5, -3, 8, -1.5);
        g.stroke();
        g.restore();
      }
      g.restore();
    }),

  () =>
    sedSprite(42, 44, (g) => {
      shadowE(g, 15);
      cluster(g, 9, -0.2, 0.8, STONE[4], 41, 3, 0.7, 0.35);
      const hem = [];
      for (let i = 0; i <= 16; i++) {
        const u = i / 16,
          x = -13 + u * 26;
        hem.push([x, -Math.abs(Math.sin(u * Math.PI * 4)) * 1.3 - (x > 5 ? (x - 5) * 0.55 : 0)]);
      }
      const top = [
        [-11.5, -17.5],
        [-5, -20.5],
        [6, -20],
        [12.5, -17],
      ];
      g.beginPath();
      g.moveTo(hem[0][0], hem[0][1]);
      g.quadraticCurveTo(-13.5, -9, top[0][0], top[0][1]);
      g.bezierCurveTo(top[1][0], top[1][1], top[2][0], top[2][1], top[3][0], top[3][1]);
      g.quadraticCurveTo(14.5, -9, hem[16][0], hem[16][1]);
      for (let i = 15; i >= 0; i--) g.lineTo(hem[i][0], hem[i][1]);
      g.closePath();
      const base = g.createLinearGradient(-13, 0, 14, 0);
      base.addColorStop(0, "#3b2b55");
      base.addColorStop(0.45, "#251a38");
      base.addColorStop(1, "#130d1e");
      g.fillStyle = base;
      g.fill();
      g.save();
      g.clip();
      for (let j = 0; j < 6; j++) {
        const x0 = -10 + j * 4.2,
          lg = g.createLinearGradient(x0 - 1.6, 0, x0 + 1.6, 0);
        lg.addColorStop(0, "rgba(10,6,16,0)");
        lg.addColorStop(0.5, j % 2 ? "rgba(10,6,16,.45)" : "rgba(120,96,160,.22)");
        lg.addColorStop(1, "rgba(10,6,16,0)");
        g.fillStyle = lg;
        g.beginPath();
        g.moveTo(x0 - 1, -18);
        g.lineTo(x0 + 1, -18);
        g.lineTo(x0 + 2.2, 1);
        g.lineTo(x0 - 2.2, 1);
        g.closePath();
        g.fill();
      }
      const tg = g.createLinearGradient(0, -21, 0, -14);
      tg.addColorStop(0, "rgba(190,170,230,.22)");
      tg.addColorStop(1, "rgba(190,170,230,0)");
      g.fillStyle = tg;
      g.fillRect(-14, -22, 28, 9);
      g.restore();
      g.strokeStyle = col(RIM, 0.5);
      g.lineWidth = 0.45;
      g.beginPath();
      g.moveTo(top[0][0], top[0][1]);
      g.bezierCurveTo(top[1][0], top[1][1], top[2][0], top[2][1], top[3][0], top[3][1]);
      g.stroke();
      g.strokeStyle = col(GOLD, 0.5);
      g.lineWidth = 0.55;
      g.beginPath();
      g.moveTo(hem[0][0], hem[0][1] - 0.6);
      for (const h2 of hem) g.lineTo(h2[0], h2[1] - 0.6);
      g.stroke();
    }),
];

const COCOON = [
  { w: 6.5, h: 16, silk: "228,224,210", sa: 0.38, wraps: 13, ga: 0.95, dust: 0 },
  { w: 6, h: 20, silk: "196,192,182", sa: 0.42, wraps: 15, ga: 0.78, dust: 0.22, fray: 1 },
  { w: 7, h: 15, silk: "220,208,200", sa: 0.48, wraps: 18, ga: 0.9, dust: 0, cross: 1 },
  { w: 7.5, h: 13, silk: "176,172,162", sa: 0.46, wraps: 12, ga: 0.72, dust: 0.4 },
  { w: 7, h: 18, silk: "224,218,232", sa: 0.74, wraps: 26, ga: 0.32, dust: 0, cross: 1 },
];
function cocoonSprite(i) {
  const C = COCOON[i],
    rr = rng(91 + i * 7),
    H = C.h,
    w = C.w,
    top = 46;
  return sedSprite(w * 2 + 18, H + top + 8, (g) => {
    shadowE(g, w + 1.5, 1.6, 0.45);
    const path = () => {
      g.beginPath();
      g.moveTo(0, -H - 3);
      g.bezierCurveTo(w * 1.15, -H * 0.8, w * 1.05, -H * 0.2, 0, 0);
      g.bezierCurveTo(-w * 1.05, -H * 0.2, -w * 1.15, -H * 0.8, 0, -H - 3);
      g.closePath();
    };
    const yOff = -3.5;
    g.save();
    g.translate(0, yOff);
    g.strokeStyle = col(C.silk, 0.5);
    g.lineWidth = 0.35;
    g.beginPath();
    g.moveTo(0, -H - 3);
    g.lineTo(0.6, -H - top + 4);
    g.stroke();
    g.save();
    path();
    g.clip();
    cluster(g, 0, -H * 0.18, Math.min(w / 6, H / 17), STONE[i], 61 + i, 4, 0.7, 0, C.ga);
    const sk = g.createLinearGradient(-w, 0, w, 0);
    sk.addColorStop(0, col(C.silk, C.sa * 1.15));
    sk.addColorStop(0.6, col(C.silk, C.sa * 0.8));
    sk.addColorStop(1, col(C.silk, C.sa * 0.45));
    g.fillStyle = sk;
    g.fillRect(-w * 1.2, -H - 4, w * 2.4, H + 5);
    for (let j = 0; j < C.wraps; j++) {
      const y = -H + ((j + 0.5 + (rr() - 0.5) * 0.5) / C.wraps) * H,
        tl = (C.cross && j % 2 ? -1 : 1) * (1.2 + rr() * 2.2);
      g.strokeStyle = col(C.silk, 0.5 + rr() * 0.35);
      g.lineWidth = 0.22 + rr() * 0.3;
      g.beginPath();
      g.moveTo(-w * 1.2, y + tl);
      g.quadraticCurveTo(0, y + 1.3, w * 1.2, y - tl);
      g.stroke();
    }
    for (let j = 0; j < 3; j++) {
      const x = (rr() - 0.5) * w;
      g.strokeStyle = col(C.silk, 0.3);
      g.lineWidth = 0.25;
      g.beginPath();
      g.moveTo(x * 0.3, -H);
      g.quadraticCurveTo(x, -H * 0.5, x * 0.2, 0);
      g.stroke();
    }
    if (C.dust) {
      g.fillStyle = `rgba(118,116,108,${C.dust})`;
      g.fillRect(-w * 1.2, -H - 4, w * 2.4, H + 5);
    }
    const sh = g.createLinearGradient(-w, 0, w, 0);
    sh.addColorStop(0, "rgba(0,0,0,0)");
    sh.addColorStop(1, "rgba(4,6,5,.5)");
    g.fillStyle = sh;
    g.fillRect(-w * 1.2, -H - 4, w * 2.4, H + 5);
    g.restore();
    g.strokeStyle = col(RIM, 0.5);
    g.lineWidth = 0.4;
    g.beginPath();
    g.moveTo(0, -H - 3);
    g.bezierCurveTo(-w * 1.15, -H * 0.8, -w * 1.05, -H * 0.2, 0, 0);
    g.stroke();
    if (C.fray) {
      g.strokeStyle = col(C.silk, 0.35);
      g.lineWidth = 0.25;
      for (let j = 0; j < 4; j++) {
        const y = -H * (0.2 + rr() * 0.6);
        g.beginPath();
        g.moveTo(w * 0.8, y);
        g.quadraticCurveTo(w + 2, y + 2, w + 2 + rr() * 3, y + 4 + rr() * 3);
        g.stroke();
      }
    }
    g.strokeStyle = col(C.silk, 0.4);
    g.lineWidth = 0.3;
    g.beginPath();
    g.moveTo(0, 0);
    g.quadraticCurveTo(1, 1.5, 0.4, 3.2);
    g.stroke();
    g.restore();
  });
}

const sedOn = (card, i, x) => {
  const s = card.sel;
  if (!s || s.k !== "S") return 0;
  const u = card.t - s.t0 - (s.ox != null && x != null ? Math.abs(x - s.ox) / 260 : 0);
  return (
    seg(u, 0.2, 0.9) *
    (s.box
      ? SEDBOX[i][0] === s.box
        ? 1
        : 0.3
      : 1 + (s.ox != null ? 0.55 * Math.exp(-Math.pow((u - 0.8) * 3, 2)) : 0))
  );
};
const sedOpen = (card) => {
  const s = card.sel;
  return s && s.k === "S" && s.box ? SEDBOX.findIndex((r) => r[0] === s.box) : -1;
};

const SED_GLOW = STONE_GLOW.map((c) => radial(c, GLOW));

const SED_Y = 236,
  SED_Z = 2.4;

let SED_VIEW = { dy: 0, zk: 1 };
function sedAim(d, x, y, s = SED_Z, f, ty = SED_Y) {
  s *= SED_VIEW.zk;
  ty += SED_VIEW.dy;
  const D = (1 - 1 / s) / d,
    z = 1 / (1 - D),
    ey = y - (ty - CY) / s;

  return {
    x: CX + (x - CX) / d,
    y: CY + (ey - CY) / d,
    z,
    rx: (TH.white ? 320 : 170) / z,
    ry: (TH.white ? 440 : 300) / z,
    f,
    sed: 1,
  };
}
const e3 = (v) => 1 - Math.pow(1 - v, 3);

function sedLift(card, i, slow = false) {
  let m = 0;
  for (const S of card.sedFx || []) {
    if (S.i !== i) continue;
    const up = slow
        ? ease(lin(card.t - S.t0, 0.14, 1.25))
        : TH.white
          ? e3(lin(card.t - S.t0, 0.06, 0.7))
          : e3(lin(card.t - S.t0, 0.25, 1.05)),
      dn = S.tc != null ? ease(lin(card.t - S.tc, 0, 0.5)) : 0;
    m = Math.max(m, up * (1 - dn));
  }
  return m;
}
const GEM_RGB = ["176,212,246", "214,196,170", "240,96,100", "250,196,104", "190,150,250"];

const FIRE_C = ["255,176,128", "255,226,128", "160,255,176", "128,214,255", "196,160,255"];

const FIRE_W = ["255,118,92", "255,196,64", "84,216,128", "72,168,255", "164,108,255"];

const STAR_C = new Map();
function starSpr(rgb, px) {
  const key = rgb + "|" + px;
  let cv = STAR_C.get(key);
  if (cv) return cv;
  cv = canvas(px);
  const g = cv.getContext("2d"),
    r = px / 2;
  g.fillStyle = "rgb(" + rgb + ")";
  g.beginPath();
  g.moveTo(0, r);
  g.lineTo(r, r - r * 0.07);
  g.lineTo(px, r);
  g.lineTo(r, r + r * 0.07);
  g.closePath();
  g.fill();
  g.beginPath();
  g.moveTo(r, r - r * 0.8);
  g.lineTo(r + r * 0.07, r);
  g.lineTo(r, r + r * 0.8);
  g.lineTo(r - r * 0.07, r);
  g.closePath();
  g.fill();
  STAR_C.set(key, cv);
  return cv;
}
function star(g, x, y, r, a, rgb = "255,250,240") {
  if (a <= 0.01 || r <= 0) return;
  const o = g.globalCompositeOperation,
    ga = g.globalAlpha,
    px = r < 5 ? 12 : r < 10 ? 24 : r < 20 ? 48 : 96;

  if (TH.white && rgb === "255,250,240") {
    g.globalCompositeOperation = "source-over";
    g.globalAlpha = Math.min(1, a * 0.4) * ga;
    g.drawImage(starSpr("120,124,142", px), x - r * 1.12, y - r * 1.12, r * 2.24, r * 2.24);
    g.globalAlpha = Math.min(1, a) * ga;
    g.drawImage(starSpr("255,255,255", px), x - r, y - r, r * 2, r * 2);
    g.globalAlpha = ga;
    g.globalCompositeOperation = o;
    return;
  }
  if (TH.white) {
    g.globalCompositeOperation = "multiply";
    g.globalAlpha = Math.min(1, a * 1.3) * ga;
    g.drawImage(starSpr(rgb, px), x - r, y - r, r * 2, r * 2);
    g.globalAlpha = Math.min(1, a * 0.9) * ga;
    const s2 = tintSpr(rgb);
    g.drawImage(s2, x - r * 0.7, y - r * 0.7, r * 1.4, r * 1.4);
    g.globalAlpha = ga;
    g.globalCompositeOperation = o;
    return;
  }
  g.globalCompositeOperation = "lighter";
  g.globalAlpha = Math.min(1, a) * ga;
  g.drawImage(starSpr(rgb, px), x - r, y - r, r * 2, r * 2);
  g.globalAlpha = ga;

  g.globalCompositeOperation = o;
  if (rgb === "255,250,240") glow(g, x, y, r * 0.55, a * 0.5);
  else glow(g, x, y, r * 0.7, a * 0.7, tintSpr(rgb));
}
const TINT_SPR = new Map(),
  tintSpr = (rgb) => {
    let s = TINT_SPR.get(rgb);
    if (!s) {
      s = radial(rgb, GLOW);
      TINT_SPR.set(rgb, s);
    }
    return s;
  };

const GEM_CUT = new WeakMap();
function gemCutMake(im, i, X) {
  const T = X.tile,
    F = X.frames,
    C = Math.min(8, F),
    R = Math.ceil(F / C),
    cv = canvas(C * T, R * T),
    q = cv.getContext("2d");
  for (let f = 0; f < F; f++) q.drawImage(im, f * T, i * T, T, T, (f % C) * T, Math.floor(f / C) * T, T, T);
  return { cv, C, T };
}
function gemCut(i) {
  const im = IMG.gems;
  let M = GEM_CUT.get(im);
  if (!M) {
    M = new Map();
    M.X = ATLAS.gems.extra;
    GEM_CUT.set(im, M);
    const n = Math.round((im.naturalHeight || im.height) / M.X.tile),
      tmp = canvas(2),
      q = tmp.getContext("2d");
    let j = 0;
    const step = () => {
      while (j < n && M.has(j)) j++;
      if (j >= n) return;
      const K = gemCutMake(im, j, M.X);
      M.set(j, K);
      q.drawImage(K.cv, 0, 0, 2, 2);
      j++;
      (window.requestIdleCallback || ((f) => setTimeout(f, 60)))(step);
    };
    (window.requestIdleCallback || ((f) => setTimeout(f, 60)))(step);
  }
  let K = M.get(i);
  if (!K) {
    K = gemCutMake(im, i, M.X);
    M.set(i, K);
  }
  return K;
}

const FIRE_CUT = new WeakMap();
function fireCut(K) {
  let F = FIRE_CUT.get(K.cv);
  if (F) return F;
  const W2 = K.cv.width,
    H2 = K.cv.height,
    T = K.T,
    C = K.C,
    q0 = K.cv.getContext("2d"),
    src = q0.getImageData(0, 0, W2, H2).data,
    cv = canvas(W2, H2),
    q = cv.getContext("2d"),
    im = q.createImageData(W2, H2),
    D = im.data,
    cell = Math.max(4, Math.round(T / 9));
  const hsl = (h) => {
    const f = (n) => {
      const k = (n + h / 30) % 12;
      return 0.62 - 0.38 * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    };
    return [f(0), f(8), f(4)];
  };

  const hist = new Uint32Array(64);
  let tot = 0;
  for (let o = 0; o < src.length; o += 4) {
    if (src[o + 3] < 13) continue;
    hist[Math.min(63, Math.floor((0.3 * src[o] + 0.59 * src[o + 1] + 0.11 * src[o + 2]) / 4))]++;
    tot++;
  }
  let acc = 0,
    t0 = 0.5;
  for (let b = 63; b >= 0; b--) {
    acc += hist[b];
    if (acc > tot * 0.13) {
      t0 = b / 64;
      break;
    }
  }
  t0 = Math.max(0.25, t0);
  for (let y = 0; y < H2; y++)
    for (let x = 0; x < W2; x++) {
      const o = (y * W2 + x) * 4,
        al = src[o + 3] / 255;
      if (al < 0.05) continue;
      const L = (0.3 * src[o] + 0.59 * src[o + 1] + 0.11 * src[o + 2]) / 255,
        m = clamp((L - t0) / Math.max(0.08, (1 - t0) * 0.55), 0, 1);
      if (m < 0.02) continue;
      const tx0 = x % T,
        ty0 = y % T,
        fr = Math.floor(x / T) + C * Math.floor(y / T),
        h =
          ((((Math.sin(Math.floor(tx0 / cell) * 12.9898 + Math.floor(ty0 / cell) * 78.233) * 43758.5453) %
            1) +
            1) %
            1) *
            360 +
          fr * 23,
        c3 = hsl(h);
      const a2 = Math.min(1, m * al * 1.1);
      D[o] = c3[0] * 255;
      D[o + 1] = c3[1] * 255;
      D[o + 2] = c3[2] * 255;
      D[o + 3] = a2 * 255;
    }
  q.putImageData(im, 0, 0);
  FIRE_CUT.set(K.cv, cv);
  return cv;
}
let GEM_FIRE = 0;

function gemSpr(g, i, x, y, size, t, a, rot = 0, ph = 0, stars = 1) {
  if (!ready("gems") || a <= 0.01) return;
  const X = ATLAS.gems.extra,
    T = X.tile,
    F = X.frames,
    ft = ((((t * 4.2 * F) / 16 + (ph * F) / 16) % F) + F) % F,
    f0 = Math.floor(ft),
    f1 = (f0 + 1) % F,
    w = ft - f0,
    S = size / 0.76;
  g.save();
  g.translate(x, y);
  if (rot) g.rotate(rot);

  const K = gemCut(i),
    C = K.C;
  xfd(
    g,
    K.cv,
    (f0 % C) * T,
    Math.floor(f0 / C) * T,
    (f1 % C) * T,
    Math.floor(f1 / C) * T,
    T,
    T,
    -S / 2,
    -S / 2,
    S,
    S,
    a,
    w,
  );

  if (GEM_FIRE > 0.01) {
    const FC = fireCut(K),
      o = g.globalCompositeOperation,
      k = GEM_FIRE * a * (0.75 + 0.25 * Math.sin(t * 1.7 + i * 2.3));
    g.globalCompositeOperation = "lighter";
    if (1 - w > 0.02) {
      g.globalAlpha = Math.min(1, k * (1 - w));
      g.drawImage(FC, (f0 % C) * T, Math.floor(f0 / C) * T, T, T, -S / 2, -S / 2, S, S);
    }
    if (w > 0.02) {
      g.globalAlpha = Math.min(1, k * w);
      g.drawImage(FC, (f1 % C) * T, Math.floor(f1 / C) * T, T, T, -S / 2, -S / 2, S, S);
    }
    g.globalCompositeOperation = o;
  }
  g.globalAlpha = 1;

  if (stars > 0 && X.glint)
    for (const [f, k] of [
      [f0, 1 - w],
      [f1, w],
    ])
      (X.glint[i][f] || []).forEach(([gx, gy, L, c], j) => {
        const v = ((L - 0.8) / 0.2) * k,
          hh = (i * 7 + f * 13 + j * 5 + Math.round(ph)) % 10;
        if (v > 0.05)
          star(
            g,
            (gx - 0.5) * S,
            (gy - 0.5) * S,
            size * 0.26 * (0.6 + 0.4 * v),
            v * 0.8 * a * stars,
            TH.white ? "255,250,240" : hh < 5 ? FIRE_C[hh] : c,
          );
      });
  g.restore();
}

let GEM_SOFT = null;
function gemSoftAtlas() {
  if (GEM_SOFT) return GEM_SOFT;
  if (!ready("gems")) return null;
  const X = ATLAS.gems.extra,
    T = X.tile / 4,
    im = IMG.gems,
    W = Math.round((im.naturalWidth || im.width) / 4),
    H = Math.round((im.naturalHeight || im.height) / 4),
    cv = canvas(W, H),
    g = cv.getContext("2d");
  g.drawImage(im, 0, 0, W, H);
  const id = g.getImageData(0, 0, W, H),
    D = id.data,
    P = new Float32Array(T * T * 4);
  for (let ty = 0; ty + T <= H; ty += T)
    for (let tx = 0; tx + T <= W; tx += T) {
      for (let y = 0; y < T; y++)
        for (let x = 0; x < T; x++) {
          const o = ((ty + y) * W + tx + x) * 4,
            q = (y * T + x) * 4,
            al = D[o + 3] / 255;
          P[q] = D[o] * al;
          P[q + 1] = D[o + 1] * al;
          P[q + 2] = D[o + 2] * al;
          P[q + 3] = al;
        }
      const B = blurRGBA(P, T, T, 2);
      for (let y = 0; y < T; y++)
        for (let x = 0; x < T; x++) {
          const o = ((ty + y) * W + tx + x) * 4,
            q = (y * T + x) * 4,
            al = B[q + 3];
          D[o + 3] = Math.min(255, al * 255);
          if (al > 0.002) {
            D[o] = Math.min(255, B[q] / al);
            D[o + 1] = Math.min(255, B[q + 1] / al);
            D[o + 2] = Math.min(255, B[q + 2] / al);
          }
        }
    }
  g.putImageData(id, 0, 0);
  return (GEM_SOFT = { cv, T });
}
function gemSoft(g, i, x, y, size, t, a, ph = 0) {
  const A = gemSoftAtlas();
  if (!A || a <= 0.01) return;
  const F = ATLAS.gems.extra.frames,
    ft = ((((t * 4.2 * F) / 16 + (ph * F) / 16) % F) + F) % F,
    f0 = Math.floor(ft),
    f1 = (f0 + 1) % F,
    w = ft - f0,
    S = size / 0.76,
    T = A.T;
  xfd(g, A.cv, f0 * T, i * T, f1 * T, i * T, T, T, x - S / 2, y - S / 2, S, S, a, w);
  g.globalAlpha = 1;
}

function boxTwinkle(g, i, x, y, z, t, a, at = "sed") {
  if (!ready(at) || a <= 0.01) return;
  const X = ATLAS[at].extra,
    G = X.glint && X.glint[i];
  if (!G) return;
  const w = SED_W * z,
    h = (w * X.th) / X.tw,
    x0 = x - X.ax * w,
    y0 = y - X.ay * h;
  G.slice(0, 2).forEach(([gx, gy, L], k) => {
    const v = Math.pow(Math.max(0, Math.sin(t * (0.32 + k * 0.07) + k * 2.1 + i * 1.3)), 24);
    if (v > 0.03) {
      const R = 3.4 * z * (0.7 + 0.3 * L);
      if (TH.white) {
        const o = g.globalCompositeOperation;
        g.globalCompositeOperation = "multiply";
        g.globalAlpha = Math.min(1, v * a * 0.6);
        g.drawImage(tintSpr(GEM_RGB[i]), x0 + gx * w - R, y0 + gy * h - R, R * 2, R * 2);
        g.globalAlpha = 1;
        g.globalCompositeOperation = o;
      } else glow(g, x0 + gx * w, y0 + gy * h, R, v * a * 0.45, tintSpr(GEM_RGB[i]));
    }
  });
}

const COOL_G = new WeakMap();
function coolGems(im) {
  let c = COOL_G.get(im);
  if (c) return c;
  const w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height;
  if (!w) return im;
  c = canvas(w, h);
  const q = c.getContext("2d");
  q.drawImage(im, 0, 0);
  const d = q.getImageData(0, 0, w, h),
    D = d.data;
  for (let k = 0; k < D.length; k += 4) {
    if (D[k + 3] < 2) continue;
    const r = D[k],
      gg = D[k + 1],
      b = D[k + 2],
      L = Math.pow((0.3 * r + 0.59 * gg + 0.11 * b) / 255, 0.85) * 255;
    D[k] = Math.min(255, L * 0.9 * 0.82 + r * 0.18 + 6);
    D[k + 1] = Math.min(255, L * 0.97 * 0.82 + gg * 0.18 + 8);
    D[k + 2] = Math.min(255, L * 1.08 * 0.82 + b * 0.18 + 14);
  }
  q.putImageData(d, 0, 0);
  COOL_G.set(im, c);
  return c;
}

const PALE_G = new WeakMap();
function paleGems(im) {
  let c = PALE_G.get(im);
  if (c) return c;
  const w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height;
  if (!w) return im;
  c = canvas(w, h);
  const q = c.getContext("2d");
  q.drawImage(im, 0, 0);
  const d = q.getImageData(0, 0, w, h),
    D = d.data;
  for (let k = 0; k < D.length; k += 4) {
    if (D[k + 3] < 2) continue;
    const r = D[k],
      gg = D[k + 1],
      b = D[k + 2],
      L = 0.3 * r + 0.59 * gg + 0.11 * b;
    D[k] = Math.min(255, L * 0.9 + r * 0.1);
    D[k + 1] = Math.min(255, L * 0.9 + gg * 0.1 + 1);
    D[k + 2] = Math.min(255, L * 0.9 + b * 0.1 + 4);
  }
  q.putImageData(d, 0, 0);
  PALE_G.set(im, c);
  return c;
}

function gemsUp(g, i, ax, ay, e, t0, S) {
  if (OPT.sgem === "cool" && IMG.gems) {
    const o = IMG.gems,
      base = !TH.white && typeof nightGems === "function" ? nightGems() || o : o;
    IMG.gems = TH.white ? paleGems(o) : coolGems(base);
    GEM_FIRE = TH.white ? 0 : 0.9;
    try {
      return gemsUp0(g, i, ax, ay, e, t0, S);
    } finally {
      IMG.gems = o;
      GEM_FIRE = 0;
    }
  }
  return gemsUp0(g, i, ax, ay, e, t0, S);
}
function gemsUp0(g, i, ax, ay, e, t0, S) {
  const t = t0 + TILT.a * 1.7 + TILT.e * 0.9;
  const hx = ax,
    hy = ay - 16 - 66 * e + Math.sin(t * 1.3) * 2 * e,
    size = 24 + 30 * e,
    a = Math.min(1, e * 1.5);

  glow(g, hx, hy, 52, (FX.on ? 0.05 : 0.13) * e, SED_GLOW[i]);
  glow(g, ax, ay + 4, 26, 0.1 * e, SED_GLOW[i]);
  const sat = [0, 1].map((k) => {
    const th = t * 0.45 + k * Math.PI + i,
      ek = e3(clamp((e - 0.15 * (k + 1)) / (1 - 0.15 * (k + 1)), 0, 1));
    return {
      k,
      th,
      x: hx + Math.cos(th) * (TH.white ? 48 : 36) * ek,
      y: lerp(ay - 6, hy + Math.sin(th) * 8 + 5, ek),
      z: Math.sin(th),
      ek,
    };
  });

  for (const S of sat)
    if (S.z < 0)
      gemSpr(
        g,
        i,
        S.x,
        S.y,
        (16 + 4 * S.z) * (0.5 + 0.5 * S.ek),
        t,
        S.ek * (0.75 + 0.25 * S.z),
        S.th * 0.3,
        5 + S.k * 7,
        0,
      );
  gemSpr(g, i, hx, hy, size, t, a, Math.sin(t * 0.5) * 0.1, 0, 0);

  for (const S of sat)
    if (S.z >= 0)
      gemSpr(g, i, S.x, S.y, (16 + 4 * S.z) * (0.5 + 0.5 * S.ek), t, S.ek, S.th * 0.3, 5 + S.k * 7, 0);
}

function sedFloat(c, card, at, kind) {
  const L = card.sedFx;
  if (!L || !L.length) return;
  const g = c.g;
  for (const S of L) {
    const e = sedLift(card, S.i, false);
    if (e <= 0.005) continue;
    const [ax, ay] = at(S.i);
    gemsUp(g, S.i, ax, ay, e, card.t, S);
  }
}
const SED_DESC = {
  dream: "梦里说过的，不当真，也不扔",
  old: "被新说法换下来的旧版本",
  veto: "你说过“不对”的，记着，不再用",
  arch: "很久没再提起的流水",
  fold: "你说先别提的那些日子",
};
