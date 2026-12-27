// 花窗与花瓣
"use strict";
const FL = { R: 2.5 };

const FC = {
  pet: "255,255,255",
  petS: "230,232,239",
  petD: "204,207,218",
  edge: "150,154,170",
  bedge: "118,122,140",
  leaf: "228,231,234",
  leafS: "200,205,211",
  vein: "150,156,166",
  twig: "138,142,158",
  vine: "174,178,190",
};
const rgba = (c, a) => `rgba(${c},${a})`;
let FSEED = 11;
const frnd = () => (FSEED = (FSEED * 16807) % 2147483647) / 2147483647;
const fr = (a, b) => a + (b - a) * frnd();

function fLeaf(q, x, y, len, ang, wd = 0.38, a = 1) {
  q.save();
  q.translate(x, y);
  q.rotate(ang);
  const w = len * wd;
  q.beginPath();
  q.moveTo(0, 0);
  q.quadraticCurveTo(len * 0.45, -w, len, 0);
  q.quadraticCurveTo(len * 0.45, w * 0.9, 0, 0);
  q.closePath();
  const gr = q.createLinearGradient(0, -w, 0, w);
  gr.addColorStop(0, rgba(FC.leaf, a));
  gr.addColorStop(0.55, rgba(FC.leaf, a * 0.95));
  gr.addColorStop(1, rgba(FC.leafS, a));
  q.fillStyle = gr;
  q.fill();
  q.lineWidth = 0.5;
  q.strokeStyle = rgba(FC.edge, 0.4 * a);
  q.stroke();
  q.beginPath();
  q.moveTo(len * 0.05, 0);
  q.quadraticCurveTo(len * 0.5, -w * 0.08, len * 0.92, 0);
  q.strokeStyle = rgba(FC.vein, 0.35 * a);
  q.lineWidth = 0.45;
  q.stroke();
  for (let i = 1; i < 4; i++) {
    const u = i / 4.5;
    q.beginPath();
    q.moveTo(len * u, -w * 0.03);
    q.lineTo(len * (u + 0.12), -w * 0.42 * (1 - u * 0.5));
    q.moveTo(len * u, w * 0.02);
    q.lineTo(len * (u + 0.12), w * 0.38 * (1 - u * 0.5));
    q.strokeStyle = rgba(FC.vein, 0.16 * a);
    q.lineWidth = 0.35;
    q.stroke();
  }
  q.restore();
}

function fBloom(q, x, y, r, rot, a = 1, tilt = 1) {
  q.save();
  q.translate(x, y);
  q.rotate(rot);
  q.scale(1, tilt);
  for (let i = 0; i < 5; i++) {
    q.save();
    q.rotate((i * Math.PI * 2) / 5 + Math.sin(i * 3.1) * 0.08);
    const L = r * (0.95 + Math.sin(i * 2.3) * 0.06),
      w = r * 0.58;
    q.beginPath();
    q.moveTo(0, 0);
    q.bezierCurveTo(w * 0.9, -L * 0.25, w * 1.05, -L * 0.85, w * 0.2, -L);
    q.lineTo(0, -L * 0.9);
    q.lineTo(-w * 0.2, -L);
    q.bezierCurveTo(-w * 1.05, -L * 0.85, -w * 0.9, -L * 0.25, 0, 0);
    q.closePath();
    const gr = q.createLinearGradient(0, 0, 0, -L);
    gr.addColorStop(0, rgba(FC.petS, a));
    gr.addColorStop(0.35, rgba(FC.pet, a));
    gr.addColorStop(1, rgba(FC.pet, a));
    q.fillStyle = gr;
    q.shadowColor = rgba("130,134,152", 0.14 * a);
    q.shadowBlur = r * 0.5 * FL.R;
    q.shadowOffsetY = r * 0.1 * FL.R;
    q.fill();
    q.shadowColor = "transparent";
    q.shadowBlur = 0;
    q.shadowOffsetY = 0;
    q.lineWidth = 0.45;
    q.strokeStyle = rgba(FC.edge, 0.24 * a);
    q.stroke();
    q.restore();
  }
  q.beginPath();
  q.arc(0, 0, r * 0.14, 0, 7);
  q.fillStyle = rgba("206,206,196", a);
  q.fill();
  for (let i = 0; i < 9; i++) {
    const t = (i / 9) * 6.28 + 0.3,
      rr = r * (0.26 + (i % 3) * 0.05);
    q.beginPath();
    q.moveTo(Math.cos(t) * r * 0.12, Math.sin(t) * r * 0.12);
    q.lineTo(Math.cos(t) * rr, Math.sin(t) * rr);
    q.strokeStyle = rgba(FC.twig, 0.4 * a);
    q.lineWidth = 0.35;
    q.stroke();
    q.beginPath();
    q.arc(Math.cos(t) * rr, Math.sin(t) * rr, r * 0.035 + 0.3, 0, 7);
    q.fillStyle = rgba(FC.twig, 0.55 * a);
    q.fill();
  }
  q.restore();
}

function fRose(q, x, y, r, rot, a = 1, tilt = 0.86) {
  q.save();
  q.translate(x, y);
  q.rotate(rot);
  q.scale(1, tilt);
  const wedge = (R0, t0, t1, ox, oy, sh) => {
    q.beginPath();
    q.moveTo(ox, oy);
    const n = 10;
    for (let i = 0; i <= n; i++) {
      const t = lerp(t0, t1, i / n),
        rr = R0 * (1 + 0.06 * Math.sin(i * 1.9 + t0 * 3));
      q.lineTo(ox + Math.cos(t) * rr, oy + Math.sin(t) * rr);
    }
    q.closePath();
    const gr = q.createRadialGradient(ox, oy, 0, ox, oy, R0);
    if (FL.real) {
      gr.addColorStop(0, rgba(FC.pet, a));
      gr.addColorStop(0.75, rgba(FC.pet, a));
      gr.addColorStop(1, rgba(FC.petS, a));
    } else {
      gr.addColorStop(0, rgba(FC.petS, a));
      gr.addColorStop(0.3, rgba(FC.petS, a));
      gr.addColorStop(0.7, rgba(FC.pet, a));
      gr.addColorStop(1, rgba(FC.pet, a));
    }
    if (sh) {
      q.shadowColor = rgba("130,134,152", 0.15 * a);
      q.shadowBlur = r * 0.45 * FL.R;
      q.shadowOffsetY = r * 0.08 * FL.R;
    }
    q.fillStyle = gr;
    q.fill();
    q.shadowColor = "transparent";
    q.shadowBlur = 0;
    q.shadowOffsetY = 0;
    q.beginPath();
    for (let i = 0; i <= n; i++) {
      const t = lerp(t0, t1, i / n),
        rr = R0 * (1 + 0.06 * Math.sin(i * 1.9 + t0 * 3));
      i
        ? q.lineTo(ox + Math.cos(t) * rr, oy + Math.sin(t) * rr)
        : q.moveTo(ox + Math.cos(t) * rr, oy + Math.sin(t) * rr);
    }
    q.strokeStyle = rgba(FC.edge, 0.2 * a);
    q.lineWidth = 0.45;
    q.stroke();
  };
  const o0 = frnd() * 6.28;
  for (let i = 0; i < 6; i++) {
    const t = o0 + i * 1.05 + fr(-0.15, 0.15);
    wedge(r * fr(0.92, 1.05), t - 0.72, t + 0.72, 0, 0, i < 3);
  }
  const o1 = o0 + 0.5;
  for (let i = 0; i < 5; i++) {
    const t = o1 + i * 1.26 + fr(-0.15, 0.15);
    wedge(r * fr(0.62, 0.72), t - 0.75, t + 0.75, Math.cos(t) * r * 0.04, Math.sin(t) * r * 0.04, false);
  }
  const o2 = o0 + 1.3;
  for (let i = 0; i < 3; i++) {
    const t = o2 + i * 2.1,
      cx = Math.cos(t) * r * 0.07,
      cy = Math.sin(t) * r * 0.07;
    q.beginPath();
    q.arc(cx, cy, r * 0.36, t - 1.3, t + 1.3);
    q.arc(cx - Math.cos(t) * r * 0.08, cy - Math.sin(t) * r * 0.08, r * 0.26, t + 1.2, t - 1.2, true);
    q.closePath();
    q.fillStyle = rgba(FC.pet, a);
    q.fill();
    q.strokeStyle = rgba(FC.edge, 0.3 * a);
    q.lineWidth = 0.45;
    q.stroke();
  }
  q.beginPath();
  for (let i = 0; i <= 30; i++) {
    const t = o0 + (i / 30) * 8,
      rr = r * 0.16 * (1 - i / 36);
    i ? q.lineTo(Math.cos(t) * rr, Math.sin(t) * rr) : q.moveTo(Math.cos(t) * rr, Math.sin(t) * rr);
  }
  q.strokeStyle = rgba(FC.edge, 0.36 * a);
  q.lineWidth = 0.45;
  q.stroke();
  q.restore();
}

function fBreath(q, x, y, r, ang, a = 1) {
  if (FL.real) a = 0;
  const n = 9 + Math.floor(frnd() * 7);
  for (let i = 0; i < n; i++) {
    const t = ang + fr(-0.9, 0.9),
      L = r * fr(0.45, 1),
      ex = x + Math.cos(t) * L,
      ey = y + Math.sin(t) * L,
      mx = x + Math.cos(t + fr(-0.3, 0.3)) * L * 0.5,
      my = y + Math.sin(t + fr(-0.3, 0.3)) * L * 0.5;
    q.beginPath();
    q.moveTo(x, y);
    q.quadraticCurveTo(mx, my, ex, ey);
    q.strokeStyle = rgba(FC.twig, 0.3 * a);
    q.lineWidth = 0.35;
    q.stroke();
    const rr = fr(0.9, 1.7);
    q.beginPath();
    q.arc(ex, ey, rr, 0, 7);
    q.fillStyle = rgba(FC.pet, a);
    q.fill();
    q.lineWidth = 0.3;
    q.strokeStyle = rgba(FC.edge, 0.35 * a);
    q.stroke();
  }
}

function fTwig(q, x, y, len, ang, depth = 3, a = 1) {
  if (len < 3 || depth < 0) return;
  const ex = x + Math.cos(ang) * len,
    ey = y + Math.sin(ang) * len,
    bend = fr(-0.25, 0.25);
  q.beginPath();
  q.moveTo(x, y);
  q.quadraticCurveTo(x + Math.cos(ang + bend) * len * 0.5, y + Math.sin(ang + bend) * len * 0.5, ex, ey);
  q.strokeStyle = rgba(FC.twig, (0.35 + depth * 0.1) * a);
  q.lineWidth = 0.3 + depth * 0.22;
  q.stroke();
  if (depth === 0 || frnd() < 0.3) {
    q.beginPath();
    q.ellipse(ex, ey, 1.1, 0.75, ang, 0, 7);
    q.fillStyle = rgba(FC.twig, 0.5 * a);
    q.fill();
  }
  const nb = depth > 1 ? 2 : 1 + (frnd() < 0.5 ? 1 : 0);
  for (let i = 0; i < nb; i++) {
    const u = fr(0.45, 0.95),
      bx = lerp(x, ex, u),
      by = lerp(y, ey, u);
    fTwig(q, bx, by, len * fr(0.4, 0.65), ang + (i % 2 ? 1 : -1) * fr(0.35, 0.8), depth - 1, a);
  }
}

function fVine(q, pts, o = {}) {
  const { w = 1.6, leaf = 9, every = 13, flowers = 0.25, rose = 0.08, breath = 0.1, a = 1 } = o,
    P = [];
  for (let i = 0; i < pts.length - 1; i++) {
    const p0 = pts[Math.max(0, i - 1)],
      p1 = pts[i],
      p2 = pts[i + 1],
      p3 = pts[Math.min(pts.length - 1, i + 2)];
    for (let k = 0; k < 12; k++) {
      const t = k / 12,
        t2 = t * t,
        t3 = t2 * t,
        f = (A, B, C, D) =>
          0.5 * (2 * B + (-A + C) * t + (2 * A - 5 * B + 4 * C - D) * t2 + (-A + 3 * B - 3 * C + D) * t3);
      P.push([f(p0[0], p1[0], p2[0], p3[0]), f(p0[1], p1[1], p2[1], p3[1])]);
    }
  }
  P.push(pts[pts.length - 1]);
  let L = 0;
  const acc = [0];
  for (let i = 1; i < P.length; i++) {
    L += Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]);
    acc.push(L);
  }
  for (let i = 1; i < P.length; i++) {
    const u = acc[i] / L;
    q.beginPath();
    q.moveTo(P[i - 1][0], P[i - 1][1]);
    q.lineTo(P[i][0], P[i][1]);
    q.strokeStyle = rgba(FC.vine, 0.55 * a);
    q.lineWidth = Math.max(0.35, w * (1 - u * 0.8));
    q.lineCap = "round";
    q.stroke();
  }
  let side = 1;
  const at = (s) => {
    let j = 1;
    while (j < acc.length - 1 && acc[j] < s) j++;
    const p = P[j],
      pp = P[j - 1];
    return [p[0], p[1], Math.atan2(p[1] - pp[1], p[0] - pp[0])];
  };
  for (let s = every * fr(0.3, 0.9); s < L - 3; s += every * fr(0.7, 1.3)) {
    const [x, y, t] = at(s),
      u = s / L;
    side = -side;
    fLeaf(q, x, y, leaf * (1 - u * 0.4) * fr(0.75, 1.15), t + side * fr(0.6, 1.1), 0.38, a);
    const r0 = frnd(),
      sz = 1 - u * 0.35,
      ox = Math.cos(t - side * 1.4),
      oy = Math.sin(t - side * 1.4);
    if (r0 < rose) fSpray(q, x + ox * 5, y + oy * 5, fr(9, 13) * sz, t - side * 1.2, a, "rose");
    else if (r0 < rose + flowers)
      fSpray(q, x + ox * 3, y + oy * 3, fr(5, 7.5) * sz, t - side * 1.2, a, frnd() < 0.35 ? "bud" : "bloom");
    else if (r0 < rose + flowers + breath) fBreath(q, x, y, fr(9, 14), t - side * 1.3, a);
    else if (r0 > 0.93) {
      q.beginPath();
      let cx = x,
        cy = y,
        tt = t - side * 1.2,
        rr = 3.5;
      q.moveTo(cx, cy);
      for (let k = 0; k < 18; k++) {
        tt += side * 0.45;
        rr *= 0.9;
        cx += Math.cos(tt) * rr * 0.5;
        cy += Math.sin(tt) * rr * 0.5;
        q.lineTo(cx, cy);
      }
      q.strokeStyle = rgba(FC.vine, 0.6 * a);
      q.lineWidth = 0.4;
      q.stroke();
    }
  }
  return P;
}

function fBud(q, x, y, r, ang, a = 1) {
  q.save();
  q.translate(x, y);
  q.rotate(ang + Math.PI / 2);
  q.beginPath();
  q.moveTo(0, r * 0.9);
  q.lineTo(0, r * 2.2);
  q.strokeStyle = rgba(FC.vine, 0.6 * a);
  q.lineWidth = 0.5;
  q.stroke();
  for (const s2 of [-1, 1, 0]) {
    q.beginPath();
    q.moveTo(0, r * 0.8);
    q.quadraticCurveTo(s2 * r * 0.9, r * 0.5, s2 * r * 0.55 + (s2 ? 0 : 0.01), -r * 0.1);
    q.quadraticCurveTo(s2 * r * 0.2, r * 0.3, 0, r * 0.8);
    q.fillStyle = rgba(FC.leafS, 0.9 * a);
    q.fill();
  }
  q.beginPath();
  q.moveTo(0, r * 0.75);
  q.bezierCurveTo(r * 0.75, r * 0.5, r * 0.55, -r * 0.6, 0, -r);
  q.bezierCurveTo(-r * 0.55, -r * 0.6, -r * 0.75, r * 0.5, 0, r * 0.75);
  q.closePath();
  const gr = q.createLinearGradient(-r * 0.6, 0, r * 0.6, 0);
  gr.addColorStop(0, rgba(FC.petS, a));
  gr.addColorStop(0.45, rgba(FC.pet, a));
  gr.addColorStop(1, rgba(FC.petS, a));
  q.fillStyle = gr;
  q.shadowColor = rgba("130,134,152", 0.13 * a);
  q.shadowBlur = r * 0.5 * FL.R;
  q.shadowOffsetY = r * 0.1 * FL.R;
  q.fill();
  q.shadowColor = "transparent";
  q.shadowBlur = 0;
  q.shadowOffsetY = 0;
  q.strokeStyle = rgba(FC.edge, 0.26 * a);
  q.lineWidth = 0.4;
  q.stroke();
  q.beginPath();
  q.moveTo(0, r * 0.7);
  q.quadraticCurveTo(r * 0.25, -r * 0.1, 0, -r * 0.95);
  q.strokeStyle = rgba(FC.edge, 0.2 * a);
  q.stroke();
  q.restore();
}

function fPuff(q, x, y, r, a = 1) {
  const n = Math.round(14 + r * 1.6);
  {
    const cg = q.createRadialGradient(x, y + r * 0.25, 0, x, y + r * 0.25, r * 1.15);
    cg.addColorStop(0, rgba("150,154,170", 0.22 * a));
    cg.addColorStop(1, rgba("150,154,170", 0));
    q.fillStyle = cg;
    q.fillRect(x - r * 1.2, y - r, r * 2.4, r * 2.4);
  }
  const P = [];
  for (let i = 0; i < n; i++) {
    const t = fr(0, 6.28),
      d = Math.sqrt(frnd()) * r;
    P.push([x + Math.cos(t) * d, y + Math.sin(t) * d * 0.85, d / r]);
  }
  P.sort((A, B) => B[2] - A[2]);
  for (const [px, py, d] of P) {
    const rr = r * fr(0.17, 0.24) * (1 - d * 0.25),
      sh = 0.55 + 0.45 * (1 - d) * (py < y ? 1 : 0.8);
    q.save();
    q.translate(px, py);
    q.rotate(fr(0, 1.6));
    for (let k = 0; k < 4; k++) {
      q.rotate(Math.PI / 2);
      q.beginPath();
      q.ellipse(0, -rr * 0.55, rr * 0.5, rr * 0.55, 0, 0, 7);
      const c = Math.round(lerp(214, 255, sh));
      q.fillStyle = rgba(`${c},${c},${Math.min(255, c + 6)}`, a);
      q.fill();
      q.strokeStyle = rgba(FC.edge, 0.18 * a);
      q.lineWidth = 0.3;
      q.stroke();
    }
    q.beginPath();
    q.arc(0, 0, rr * 0.12, 0, 7);
    q.fillStyle = rgba("190,192,200", a);
    q.fill();
    q.restore();
  }
}

function fSpray(q, x, y, r, ang, a = 1, kind = "bloom") {
  const n = kind === "bud" ? 0 : 2 + Math.floor(frnd() * 2);
  for (let i = 0; i < n; i++) {
    const t = ang + fr(-1.1, 1.1),
      d = r * fr(0.9, 1.5);
    fBloom(q, x + Math.cos(t) * d, y + Math.sin(t) * d, r * fr(0.3, 0.5), fr(0, 6), a, fr(0.6, 1));
  }
  if (kind === "rose") fRose(q, x, y, r, fr(0, 6.28), a, fr(0.7, 0.95));
  else if (kind === "bloom") fBloom(q, x, y, r * 0.8, fr(0, 6), a, fr(0.75, 1));
  if (kind === "bud" || frnd() < 0.55) {
    const t = ang + fr(-0.6, 0.6),
      d = r * (kind === "bud" ? 0 : fr(1.2, 1.7));
    fBud(q, x + Math.cos(t) * d, y + Math.sin(t) * d, r * (kind === "bud" ? 0.55 : 0.32), t, a);
  }
}

function fLily(q, x, y, len, ang, a = 1) {
  const ex = x + Math.cos(ang) * len,
    ey = y + Math.sin(ang) * len,
    cx = x + Math.cos(ang) * len * 0.55 - Math.sin(ang) * len * 0.18,
    cy = y + Math.sin(ang) * len * 0.55 - len * 0.32;
  fLeaf(q, x, y, len * fr(0.8, 1.05), ang + fr(-0.5, -0.25), 0.22, a * 0.8);
  q.beginPath();
  q.moveTo(x, y);
  q.quadraticCurveTo(cx, cy, ex, ey + len * 0.18);
  q.strokeStyle = rgba(FC.twig, 0.55 * a);
  q.lineWidth = 0.55;
  q.stroke();
  const n = 6 + Math.floor(frnd() * 4);
  for (let i = 1; i <= n; i++) {
    const u = 0.22 + (0.74 * i) / n,
      m = 1 - u,
      px = m * m * x + 2 * m * u * cx + u * u * ex,
      py = m * m * y + 2 * m * u * cy + u * u * (ey + len * 0.18),
      br = len * 0.055 * (1.15 - 0.55 * u) * fr(0.85, 1.1),
      hy = py + br * 1.6;
    q.beginPath();
    q.moveTo(px, py);
    q.quadraticCurveTo(px + br * 0.4, py + br * 0.6, px + br * 0.2, hy - br * 0.9);
    q.strokeStyle = rgba(FC.twig, 0.4 * a);
    q.lineWidth = 0.35;
    q.stroke();
    q.save();
    q.translate(px + br * 0.2, hy);
    q.rotate(fr(-0.2, 0.2));
    q.beginPath();
    q.moveTo(-br * 0.85, br * 0.55);
    q.bezierCurveTo(-br * 1.05, -br * 0.7, br * 1.05, -br * 0.7, br * 0.85, br * 0.55);
    for (let k = 0; k < 5; k++) {
      const x0 = br * (0.85 - k * 0.34),
        x1 = br * (0.85 - (k + 1) * 0.34);
      q.quadraticCurveTo((x0 + x1) / 2, br * (k % 2 ? 0.62 : 0.95), x1, br * 0.55);
    }
    q.closePath();
    const gr = q.createLinearGradient(0, -br, 0, br);
    gr.addColorStop(0, rgba(FC.pet, a));
    gr.addColorStop(0.7, rgba(FC.pet, a));
    gr.addColorStop(1, rgba(FC.petS, a));
    q.fillStyle = gr;
    q.shadowColor = rgba("120,124,144", 0.18 * a);
    q.shadowBlur = br * 0.8 * FL.R;
    q.shadowOffsetY = br * 0.25 * FL.R;
    q.fill();
    q.shadowColor = "transparent";
    q.shadowBlur = 0;
    q.shadowOffsetY = 0;
    q.lineWidth = 0.4;
    q.strokeStyle = rgba(FC.edge, 0.4 * a);
    q.stroke();
    q.restore();
  }
}
function fCluster(q, x, y, r, o = {}) {
  let { roses = 3, blooms = 8, leaves = 10, breath = 3, a = 1, up = -Math.PI / 2, puff = 1 } = o;

  if (FL.real) {
    roses = Math.min(roses, r > 20 ? 1 : 0);
    blooms = Math.round(blooms * 0.35);
    leaves = Math.round(leaves * 0.7);
    breath += 1;
    puff = 0;
    const nl = r > 16 ? 2 : 1;
    for (let i = 0; i < nl; i++)
      fLily(
        q,
        x + fr(-r, r) * 0.4,
        y + fr(-r, r) * 0.3,
        r * fr(0.8, 1.2),
        (frnd() < 0.5 ? -0.35 : Math.PI + 0.35) + fr(-0.3, 0.3),
        a,
      );
  }
  {
    const cg = q.createRadialGradient(x, y + r * 0.15, 0, x, y + r * 0.15, r * 1.2);
    cg.addColorStop(0, rgba("150,154,170", 0.12 * a));
    cg.addColorStop(0.6, rgba("150,154,170", 0.05 * a));
    cg.addColorStop(1, rgba("140,144,162", 0));
    q.fillStyle = cg;
    q.fillRect(x - r * 1.3, y - r * 1.1, r * 2.6, r * 2.6);
  }
  for (let i = 0; i < leaves; i++) {
    const t = fr(0, 6.28),
      d = r * fr(0.45, 1);
    fLeaf(
      q,
      x + Math.cos(t) * d * 0.7,
      y + Math.sin(t) * d * 0.55,
      r * fr(0.32, 0.55),
      t + fr(-0.35, 0.35),
      0.4,
      a * 0.95,
    );
  }
  for (let i = 0; i < Math.ceil(blooms * 0.5); i++) {
    const t = fr(0, 6.28),
      d = r * fr(0.55, 0.95);
    fBloom(
      q,
      x + Math.cos(t) * d,
      y + Math.sin(t) * d * 0.7,
      r * fr(0.08, 0.13),
      fr(0, 6.28),
      a * 0.8,
      fr(0.6, 1),
    );
  }
  for (let i = 0; i < breath; i++)
    fBreath(q, x + fr(-r, r) * 0.6, y + fr(-r, r) * 0.5, r * fr(0.55, 0.9), up + fr(-1.2, 1.2), a);
  for (let i = 0; i < puff; i++) {
    const t = fr(0, 6.28),
      d = r * fr(0.35, 0.6);
    fPuff(q, x + Math.cos(t) * d, y + Math.sin(t) * d * 0.7, r * fr(0.3, 0.4), a);
  }
  const R = [];
  for (let i = 0; i < roses; i++) {
    const big = i === 0,
      t = fr(0, 6.28),
      d = big ? r * fr(0, 0.15) : r * fr(0.3, 0.6);
    R.push([
      x + Math.cos(t) * d,
      y + Math.sin(t) * d * 0.7,
      r * (big ? fr(0.42, 0.5) : i === 1 ? fr(0.3, 0.36) : fr(0.2, 0.27)),
      big ? fr(0.82, 0.95) : fr(0.5, 0.8),
    ]);
  }
  R.sort((A, B) => A[2] - B[2]);
  for (const [rx, ry, rr, tl] of R) fRose(q, rx, ry, rr, fr(0, 6.28), a, tl);
  for (let i = 0; i < blooms; i++) {
    const t = fr(0, 6.28),
      d = r * fr(0.5, 0.95),
      sz = Math.pow(frnd(), 1.8);
    fBloom(
      q,
      x + Math.cos(t) * d,
      y + Math.sin(t) * d * 0.7,
      r * lerp(0.09, 0.22, sz),
      fr(0, 6.28),
      a,
      fr(0.55, 1),
    );
  }
  for (let i = 0; i < Math.ceil(blooms * 0.4); i++) {
    const t = fr(0, 6.28),
      d = r * fr(0.85, 1.15);
    fBud(q, x + Math.cos(t) * d, y + Math.sin(t) * d * 0.7, r * fr(0.06, 0.1), t, a);
  }
  for (let i = 0; i < Math.ceil(leaves * 0.25); i++) {
    const t = fr(0.3, 2.8),
      d = r * fr(0.6, 0.95);
    fLeaf(
      q,
      x + Math.cos(t) * d * 0.7,
      y + Math.sin(t) * d * 0.55,
      r * fr(0.25, 0.4),
      t + fr(-0.3, 0.3),
      0.42,
      a,
    );
  }
}

function fSoft(cv, px) {
  if (px <= 0) return cv;
  const b = canvas(cv.width, cv.height),
    q = b.getContext("2d");
  if ("filter" in q) {
    q.filter = `blur(${px}px)`;
    q.drawImage(cv, 0, 0);
    q.filter = "none";
  } else {
    const k = 1 / (1 + px * 0.35),
      sm = canvas(Math.max(2, Math.round(cv.width * k)), Math.max(2, Math.round(cv.height * k)));
    sm.getContext("2d").drawImage(cv, 0, 0, sm.width, sm.height);
    q.drawImage(sm, 0, 0, cv.width, cv.height);
  }
  return b;
}

function fLayer(x, y, w, h, R = FL.R) {
  const cv = canvas(Math.ceil(w * R), Math.ceil(h * R)),
    q = cv.getContext("2d");
  q.setTransform(R, 0, 0, R, -x * R, -y * R);
  return { cv, q, x, y, w, h, R };
}

const D2 = 1 / 2.16;
function fPointed(q, x0, x1, ys, ya, yb) {
  const cx = (x0 + x1) / 2,
    k = ((ys - ya) ** 2 + ((x1 - x0) / 2) ** 2) / (x1 - x0),
    cL = x0 + k,
    cR = x1 - k;
  q.beginPath();
  q.moveTo(x0, yb);
  q.lineTo(x0, ys);
  q.arc(cL, ys, k, Math.PI, Math.atan2(ya - ys, cx - cL), false);
  q.arc(cR, ys, k, Math.atan2(ya - ys, cx - cR), 0, false);
  q.lineTo(x1, yb);
}
const FWIN = [
  [244, 404, 238, 110, 588],
  [150, 214, 300, 215, 588],
  [434, 498, 300, 215, 588],
];

const LOWWIN = [
    [150, 214],
    [244, 404],
    [434, 498],
  ],
  LOW_Y0 = 606,
  LOW_Y1 = 874;
function floraLowWin() {
  const L = fLayer(50, 270, 200, 146, 3),
    q = L.q;
  FSEED = 41;
  const g2 = fLayer(50, 270, 200, 146, 3),
    q2 = g2.q;
  for (const [a, b] of LOWWIN) {
    const x0 = a * D2,
      x1 = b * D2,
      y0 = LOW_Y0 * D2,
      y1 = LOW_Y1 * D2;

    const gr = q2.createLinearGradient(0, y0, 0, y1);
    gr.addColorStop(0, "#fbfbfd");
    gr.addColorStop(0.55, "#f3f4f6");
    gr.addColorStop(1, "#e9ebee");
    q2.fillStyle = gr;
    q2.fillRect(x0, y0, x1 - x0, y1 - y0);

    q2.fillStyle = rgba("206,212,208", 0.55);
    for (let x = x0 - 4; x < x1 + 4; x += 5) {
      q2.beginPath();
      q2.ellipse(x, y0 + (y1 - y0) * 0.5 + fr(-3, 3), fr(5, 8), fr(4, 7), 0, 0, 7);
      q2.fill();
    }
    q2.fillStyle = rgba("192,200,194", 0.6);
    for (let x = x0 - 6; x < x1 + 6; x += 7) {
      q2.beginPath();
      q2.ellipse(x + fr(-2, 2), y1 - fr(10, 22), fr(7, 12), fr(8, 14), 0, 0, 7);
      q2.fill();
    }
    for (let k = 0; k < (x1 - x0) / 5; k++) {
      q2.fillStyle = rgba("255,255,255", fr(0.6, 0.9));
      q2.beginPath();
      q2.arc(fr(x0, x1), fr(y0 + (y1 - y0) * 0.55, y1 - 4), fr(0.8, 1.6), 0, 7);
      q2.fill();
    }
  }
  q.setTransform(1, 0, 0, 1, 0, 0);
  q.drawImage(fSoft(g2.cv, 6), 0, 0);
  q.setTransform(L.R, 0, 0, L.R, -L.x * L.R, -L.y * L.R);

  for (const [a, b] of LOWWIN) {
    const x0 = a * D2,
      x1 = b * D2,
      y0 = LOW_Y0 * D2,
      y1 = LOW_Y1 * D2;
    q.fillStyle = rgba("250,250,252", 0.38);
    q.fillRect(x0, y0, x1 - x0, y1 - y0);

    q.fillStyle = "#dedde6";
    q.fillRect(x0 - 8 * D2, y0 - 2, 8 * D2, y1 - y0 + 2);
    q.fillRect(x1, y0 - 2, 8 * D2, y1 - y0 + 2);
    const sg = q.createLinearGradient(x0, 0, x0 + 4, 0);
    sg.addColorStop(0, rgba("150,152,170", 0.22));
    sg.addColorStop(1, rgba("150,152,170", 0));
    q.fillStyle = sg;
    q.fillRect(x0, y0, 4, y1 - y0);
    q.strokeStyle = rgba("150,152,170", 0.34);
    q.lineWidth = 2.2 * D2;
    q.beginPath();
    const cx = (x0 + x1) / 2;
    q.moveTo(cx, y0);
    q.lineTo(cx, y1);
    for (const f of [0.36, 0.7]) {
      q.moveTo(x0, y0 + (y1 - y0) * f);
      q.lineTo(x1, y0 + (y1 - y0) * f);
    }
    q.stroke();
    q.fillStyle = "#ecebf1";
    q.fillRect(x0 - 8 * D2, y1 - 1, x1 - x0 + 16 * D2, 2.6);
    q.fillStyle = rgba("150,152,170", 0.25);
    q.fillRect(x0 - 8 * D2, y1 + 1.6, x1 - x0 + 16 * D2, 0.8);
  }

  return { cv: fSoft(L.cv, 4), x: L.x, y: L.y, w: L.w, h: L.h };
}

function altarBack() {
  const L = fLayer(56, 258, 188, 170, 3),
    q = L.q;
  FSEED = 131;
  const X0 = 74,
    X1 = 226,
    TY = 350,
    FY = 419;

  {
    const gr = q.createLinearGradient(0, TY, 0, FY);
    gr.addColorStop(0, rgba("140,138,156", 0.2));
    gr.addColorStop(1, rgba("140,138,156", 0.04));
    q.fillStyle = gr;
    q.fillRect(X0 + 4, TY + 6, X1 - X0 - 8, FY - TY - 6);
  }
  const stone = (x, y, w, h, top = "#dddce4", bot = "#c9c8d2") => {
    const gr = q.createLinearGradient(0, y, 0, y + h);
    gr.addColorStop(0, top);
    gr.addColorStop(1, bot);
    q.fillStyle = gr;
    q.fillRect(x, y, w, h);
  };

  for (const x of [X0 + 6, X0 + 40, X1 - 44, X1 - 10]) {
    q.beginPath();
    q.moveTo(x, TY + 12);
    q.lineTo(x + 4, TY + 12);
    q.lineTo(x + 3.2, FY - 3);
    q.lineTo(x + 0.8, FY - 3);
    q.closePath();
    const gr = q.createLinearGradient(x, 0, x + 4, 0);
    gr.addColorStop(0, "#c4c3ce");
    gr.addColorStop(0.45, "#dddce4");
    gr.addColorStop(1, "#bcbbc6");
    q.fillStyle = gr;
    q.fill();
    q.fillStyle = "#d4d3db";
    q.fillRect(x - 0.6, FY - 4, 5.2, 3);
  }
  stone(X0 + 8, FY - 22, X1 - X0 - 16, 2.4, "#d8d7df", "#c6c5cf");

  stone(X0, TY, X1 - X0, 4.2, "#e4e3ea", "#cfced7");
  q.fillStyle = rgba("150,148,166", 0.35);
  q.fillRect(X0, TY + 4.2, X1 - X0, 0.8);
  stone(X0 + 3, TY + 5, X1 - X0 - 6, 7.5, "#d9d8e0", "#c7c6d0");
  q.fillStyle = rgba("200,186,156", 0.45);
  q.fillRect(X0 + 3, TY + 10.6, X1 - X0 - 6, 0.55);

  const vase = (x, y, h, w) => {
    q.beginPath();
    q.moveTo(x - w * 0.32, y);
    q.bezierCurveTo(x - w * 0.62, y - h * 0.3, x - w * 0.5, y - h * 0.62, x - w * 0.2, y - h * 0.86);
    q.lineTo(x - w * 0.26, y - h);
    q.lineTo(x + w * 0.26, y - h);
    q.lineTo(x + w * 0.2, y - h * 0.86);
    q.bezierCurveTo(x + w * 0.5, y - h * 0.62, x + w * 0.62, y - h * 0.3, x + w * 0.32, y);
    q.closePath();
    const gr = q.createLinearGradient(x - w * 0.6, 0, x + w * 0.6, 0);
    gr.addColorStop(0, "#c2c1cc");
    gr.addColorStop(0.38, "#e6e5ec");
    gr.addColorStop(0.7, "#d8d7e0");
    gr.addColorStop(1, "#b8b7c3");
    q.fillStyle = gr;
    q.fill();
    q.strokeStyle = rgba(FC.edge, 0.25);
    q.lineWidth = 0.4;
    q.stroke();
  };
  vase(98, TY, 30, 15);
  for (let i = 0; i < 5; i++) {
    const t = -Math.PI / 2 + fr(-0.9, 0.7),
      L2 = fr(18, 34);
    fTwig(q, 98, TY - 28, L2, t, 2, 0.5);
  }
  fCluster(q, 97, TY - 44, 22, { roses: 3, blooms: 8, leaves: 12, breath: 3 });
  fCluster(q, 84, TY - 32, 11, { roses: 1, blooms: 4, leaves: 6, breath: 1, puff: 0 });
  fCluster(q, 112, TY - 58, 10, { roses: 1, blooms: 3, leaves: 5, breath: 2, puff: 0 });
  fVine(
    q,
    [
      [106, TY - 30],
      [116, TY - 20],
      [121, TY - 6],
      [119, TY + 8],
    ],
    { w: 0.8, leaf: 8, every: 8, flowers: 0.5, rose: 0.1, breath: 0.1 },
  );

  fVine(
    q,
    [
      [118, TY - 1],
      [140, TY - 3],
      [160, TY - 1],
      [182, TY - 3],
      [196, TY - 1],
    ],
    { w: 0.9, leaf: 8, every: 7, flowers: 0.55, rose: 0.12, breath: 0.2 },
  );
  fVine(
    q,
    [
      [150, TY],
      [153, TY + 8],
      [151, TY + 17],
    ],
    { w: 0.6, leaf: 6, every: 6, flowers: 0.4, rose: 0, breath: 0.1 },
  );

  vase(206, TY, 18, 11);
  fCluster(q, 206, TY - 25, 13, { roses: 2, blooms: 5, leaves: 8, breath: 2, puff: 0 });
  fSpray(q, 196, TY - 20, 5, -Math.PI / 2 - 0.6, 1, "bloom");
  vase(222, TY, 13, 8);
  fCluster(q, 223, TY - 17, 9, { roses: 1, blooms: 4, leaves: 6, breath: 2, puff: 0 });
  fSpray(q, 230, TY - 10, 4, -Math.PI / 2 + 0.6, 1, "bud");
  return { cv: fSoft(L.cv, 4.5), x: L.x, y: L.y, w: L.w, h: L.h };
}

function floraShade() {
  const L = fLayer(50, 30, 200, 390, 2),
    q = L.q;
  FSEED = 57;
  const src = fLayer(50, 30, 200, 390, 2),
    s2 = src.q;
  s2.lineCap = "round";

  for (let k = 0; k < 13; k++) {
    const side = k % 3,
      x00 = side === 0 ? fr(60, 240) : side === 1 ? fr(40, 70) : fr(230, 260),
      y00 = side === 0 ? fr(20, 60) : fr(60, 300);
    let x = x00,
      y = y00,
      a = side === 0 ? Math.PI / 2 + fr(-0.7, 0.7) : side === 1 ? fr(-0.2, 0.5) : Math.PI - fr(-0.2, 0.5);
    const len = fr(55, 120);
    for (let j = 0; j < 18; j++) {
      const nx = x + (Math.cos(a) * len) / 18,
        ny = y + (Math.sin(a) * len) / 18;
      s2.strokeStyle = rgba("120,122,142", 0.5);
      s2.lineWidth = 0.7 * (1 - j / 22);
      s2.beginPath();
      s2.moveTo(x, y);
      s2.lineTo(nx, ny);
      s2.stroke();
      if (j > 1)
        for (const sd of [-1, 1]) {
          if (frnd() < 0.25) continue;
          const la = a + sd * fr(0.5, 1.1),
            ll = fr(3.2, 5.6);
          s2.fillStyle = rgba("120,122,142", fr(0.3, 0.5));
          s2.save();
          s2.translate(nx, ny);
          s2.rotate(la);
          s2.beginPath();
          s2.moveTo(0, 0);
          s2.quadraticCurveTo(ll * 0.5, -ll * 0.32, ll, 0);
          s2.quadraticCurveTo(ll * 0.5, ll * 0.32, 0, 0);
          s2.fill();
          s2.restore();
        }
      x = nx;
      y = ny;
      a += fr(-0.14, 0.14) + 0.02 * (Math.PI / 2 - a);
    }
  }
  q.setTransform(1, 0, 0, 1, 0, 0);
  q.drawImage(fSoft(src.cv, 2.6), 0, 0);

  const M = fLayer(50, 30, 200, 390, 2),
    mq = M.q;
  mq.fillStyle = "#000";
  for (const [x0, x1, ys, ya, yb] of FWIN) {
    mq.save();
    mq.scale(D2, D2);
    fPointed(mq, x0, x1, ys, ya, yb);
    mq.closePath();
    mq.fill();
    mq.restore();
  }
  for (const [a, b] of LOWWIN) mq.fillRect(a * D2, LOW_Y0 * D2, (b - a) * D2, (LOW_Y1 - LOW_Y0) * D2);
  q.globalCompositeOperation = "destination-in";
  q.drawImage(M.cv, 0, 0);
  q.globalCompositeOperation = "source-over";
  return { cv: L.cv, x: L.x, y: L.y, w: L.w, h: L.h };
}

function floraBack(mode = "old") {
  const L = fLayer(18, 0, 264, 430),
    q = L.q;
  FSEED = 11;
  q.save();
  q.scale(D2, D2);
  for (const [x0, x1, ys, ya, yb] of FWIN) {
    q.save();
    fPointed(q, x0, x1, ys, ya, yb);
    q.closePath();
    q.clip();
    let gr = q.createLinearGradient(0, ya, 0, yb);
    gr.addColorStop(0, "#e2e9f4");
    gr.addColorStop(0.5, "#f1f4f9");
    gr.addColorStop(1, "#fbfbfd");
    q.fillStyle = gr;
    q.fillRect(x0, ya, x1 - x0, yb - ya);
    for (let i = 0; i < 6; i++) {
      const cx = fr(x0 - 20, x1 + 20),
        cy = fr(ya + 20, yb - 60),
        rx = fr(40, 90),
        ry = rx * fr(0.35, 0.55),
        cg = q.createRadialGradient(0, 0, 0, 0, 0, 1);
      cg.addColorStop(0, "rgba(255,255,255,.95)");
      cg.addColorStop(0.6, "rgba(255,255,255,.55)");
      cg.addColorStop(1, "rgba(255,255,255,0)");
      q.save();
      q.translate(cx, cy);
      q.scale(rx, ry);
      q.fillStyle = cg;
      q.fillRect(-1, -1, 2, 2);
      q.restore();
    }

    q.globalAlpha = 0;
    for (let i = 0; i < 3; i++)
      fTwig(q, fr(x0 - 10, x1 + 10), yb - fr(0, 120), fr(60, 110), -Math.PI / 2 + fr(-0.6, 0.6), 4, 1);
    q.globalAlpha = 1;
    q.restore();
  }

  const bar = (xa, ya, xb, yb, w) => {
    q.lineCap = "round";
    q.beginPath();
    q.moveTo(xa, ya);
    q.lineTo(xb, yb);
    q.strokeStyle = "rgba(176,180,196,.55)";
    q.lineWidth = w + 2.4;
    q.stroke();
    q.strokeStyle = "#f7f7fa";
    q.lineWidth = w;
    q.stroke();
  };
  bar(324, 150, 324, 588, 6);
  bar(244, 330, 404, 330, 5);
  bar(244, 460, 404, 460, 5);
  bar(150, 400, 214, 400, 4);
  bar(434, 400, 498, 400, 4);
  q.beginPath();
  q.arc(324, 178, 30, 0, 7);
  q.strokeStyle = "rgba(176,180,196,.55)";
  q.lineWidth = 8.4;
  q.stroke();
  q.strokeStyle = "#f7f7fa";
  q.lineWidth = 6;
  q.stroke();
  for (const [x0, x1, ys, ya, yb] of FWIN) {
    fPointed(q, x0, x1, ys, ya, yb);
    q.strokeStyle = "rgba(176,180,196,.6)";
    q.lineWidth = 10;
    q.stroke();
    q.strokeStyle = "#f5f5f8";
    q.lineWidth = 7;
    q.stroke();
  }
  q.restore();

  {
    const cg = q.createRadialGradient(0, 0, 0, 0, 0, 1);
    cg.addColorStop(0, "rgba(255,255,255,.62)");
    cg.addColorStop(0.55, "rgba(255,255,255,.4)");
    cg.addColorStop(1, "rgba(255,255,255,0)");
    q.save();
    q.translate(150, 318);
    q.scale(112, 104);
    q.fillStyle = cg;
    q.fillRect(-1, -1, 2, 2);
    q.restore();
  }

  const arch = (side) => {
    const s = side ? -1 : 1,
      X = (x) => (side ? 300 - x : x);
    return [
      [X(56), 420],
      [X(54), 330],
      [X(56), 250],
      [X(64), 175],
      [X(82), 105],
      [X(106), 52],
      [X(132), 22],
      [X(150) + s * 6, 12],
    ];
  };

  const NW = mode !== "old",
    VF = (side) => (FL.real ? (side ? 0.08 : 0.14) : NW ? (side ? 0.26 : 0.46) : 0.4);
  for (const side of [0, 1]) {
    fVine(q, arch(side), { w: 2, leaf: 13, every: 8, flowers: VF(side), rose: 0.14, breath: 0.12 });
    fVine(
      q,
      arch(side).map(([x, y], i) => [x + (side ? -1 : 1) * (6 + Math.sin(i * 1.3) * 4), y + 8]),
      { w: 1.1, leaf: 10, every: 10, flowers: VF(side) * 0.9, rose: 0.04, breath: 0.2 },
    );
  }
  if (FL.real)
    for (const side of [0, 1]) {
      const A2 = arch(side);
      for (const [k, ln] of [
        [4, 30],
        [5, 24],
        [6, 19],
      ]) {
        const [x, y] = A2[k];
        fLily(
          q,
          x + (side ? -3 : 3),
          y + 5,
          ln,
          Math.PI / 2 + (side ? 0.35 : -0.35) * (k === 6 ? 0.5 : 1),
          0.95,
        );
      }
    }
  for (const side of [0, 1]) {
    const X = (x) => (side ? 300 - x : x);
    if (NW && side) continue;
    fVine(
      q,
      [
        [X(110), 280],
        [X(108), 230],
        [X(110), 175],
        [X(116), 120],
        [X(126), 80],
        [X(140), 56],
      ],
      { w: 1.2, leaf: 10, every: 9, flowers: 0.42, rose: 0.08, breath: 0.1 },
    );
  }
  const CL = (x, y, r) =>
    fCluster(q, x, y, r, {
      roses: Math.max(1, Math.round(r / 9)),
      blooms: Math.round(r / 3.1),
      leaves: Math.round(r / 2.1),
      breath: Math.max(1, Math.round(r / 9)),
    });

  if (!NW)
    for (const side of [0, 1]) {
      const X = (x) => (side ? 300 - x : x);
      fCluster(q, X(60), 398, 34, { roses: 4, blooms: 11, leaves: 16, breath: 4 });
      fCluster(q, X(112), 270, 17, { roses: 2, blooms: 6, leaves: 8, breath: 2 });
    }
  else {
    CL(58, 400, 38);
    fSpray(q, 112, 268, 7, -Math.PI / 2 + 0.4, 1, "rose");
    CL(244, 372, 22);
    CL(258, 418, 13);
    CL(190, 244, 19);
    fSpray(q, 236, 168, 6, -Math.PI / 2 - 0.5, 1, "bud");
  }

  {
    const cx = 150,
      cy = 165,
      cg = q.createRadialGradient(cx, cy, 0, cx, cy, 120);
    cg.addColorStop(0, "rgba(255,255,255,.62)");
    cg.addColorStop(0.35, "rgba(255,255,255,.4)");
    cg.addColorStop(0.7, "rgba(255,255,255,.12)");
    cg.addColorStop(1, "rgba(255,255,255,0)");
    q.save();
    q.translate(cx, cy);
    q.scale(1, 1.45);
    q.translate(-cx, -cy);
    q.fillStyle = cg;
    q.fillRect(cx - 120, cy - 120, 240, 240);
    q.restore();
  }

  q.setTransform(1, 0, 0, 1, 0, 0);
  q.globalCompositeOperation = "source-atop";
  q.fillStyle = "rgba(255,255,255,.32)";
  q.fillRect(0, 0, L.cv.width, L.cv.height);
  q.globalCompositeOperation = "source-over";
  return { cv: fSoft(L.cv, 2.6), x: L.x, y: L.y, w: L.w, h: L.h };
}

function floraFloor() {
  const L = fLayer(30, 404, 240, 100, 3),
    q = L.q;
  const src = canvas(400, 500),
    s = src.getContext("2d");
  s.setTransform(400 / 368, 0, 0, 500 / 490, (-140 * 400) / 368, (-98 * 500) / 490);
  for (const [x0, x1, ys, ya, yb] of FWIN) {
    fPointed(s, x0, x1, ys, ya, yb);
    s.closePath();
    s.fillStyle = "#fff";
    s.fill();
  }
  s.globalCompositeOperation = "destination-out";
  s.lineCap = "round";
  s.strokeStyle = "rgba(0,0,0,.7)";
  for (const [xa, ya, xb, yb, w] of [
    [324, 150, 324, 588, 7],
    [244, 330, 404, 330, 6],
    [244, 460, 404, 460, 6],
    [150, 400, 214, 400, 5],
    [434, 400, 498, 400, 5],
  ]) {
    s.lineWidth = w;
    s.beginPath();
    s.moveTo(xa, ya);
    s.lineTo(xb, yb);
    s.stroke();
  }
  s.beginPath();
  s.arc(324, 178, 30, 0, 7);
  s.lineWidth = 7;
  s.stroke();

  {
    const cg = q.createRadialGradient(0, 0, 0, 0, 0, 1);
    cg.addColorStop(0, rgba("150,152,170", 0));
    cg.addColorStop(0.55, rgba("150,152,170", 0.1));
    cg.addColorStop(1, rgba("150,152,170", 0));
    q.save();
    q.translate(150, 440);
    q.scale(118, 34);
    q.fillStyle = cg;
    q.fillRect(-1, -1, 2, 2);
    q.restore();
  }

  const yW = 417,
    len = 50,
    wW = 88,
    wN = 150,
    pat = canvas(L.cv.width, L.cv.height),
    pq = pat.getContext("2d");
  pq.setTransform(3, 0, 0, 3, -30 * 3, -404 * 3);
  for (let j = 0; j < 200; j++) {
    const v = j / 199,
      y = yW + v * len,
      wd = lerp(wW, wN, v),
      sy = (1 - v) * 499;
    pq.globalAlpha = 0.95 * (1 - 0.55 * v);
    pq.drawImage(src, 0, sy, 400, 1, 150 - wd / 2, y, wd, len / 199 + 0.4);
  }
  pq.setTransform(1, 0, 0, 1, 0, 0);
  pq.globalAlpha = 1;
  pq.globalCompositeOperation = "source-in";
  pq.fillStyle = "rgb(255,253,247)";
  pq.fillRect(0, 0, pat.width, pat.height);
  const sharp = fSoft(pat, 2),
    soft = fSoft(pat, 9),
    m = canvas(pat.width, pat.height),
    mq = m.getContext("2d");
  mq.drawImage(soft, 0, 0);
  mq.globalCompositeOperation = "destination-out";
  const gy = (y) => (y - 404) * 3,
    gr = mq.createLinearGradient(0, gy(yW), 0, gy(yW + len * 0.7));
  gr.addColorStop(0, "rgba(0,0,0,1)");
  gr.addColorStop(1, "rgba(0,0,0,0)");
  mq.fillStyle = gr;
  mq.fillRect(0, 0, m.width, m.height);
  const k2 = canvas(pat.width, pat.height),
    kq = k2.getContext("2d");
  kq.drawImage(sharp, 0, 0);
  kq.globalCompositeOperation = "destination-in";
  const gr2 = kq.createLinearGradient(0, gy(yW), 0, gy(yW + len * 0.7));
  gr2.addColorStop(0, "rgba(0,0,0,1)");
  gr2.addColorStop(1, "rgba(0,0,0,0)");
  kq.fillStyle = gr2;
  kq.fillRect(0, 0, k2.width, k2.height);
  q.setTransform(1, 0, 0, 1, 0, 0);
  q.drawImage(m, 0, 0);
  q.drawImage(k2, 0, 0);
  return { cv: fSoft(L.cv, 0.8), x: L.x, y: L.y, w: L.w, h: L.h };
}

function floraSide(side) {
  const L = fLayer(side ? 206 : -6, -10, 100, 545),
    q = L.q,
    X = (x) => (side ? 300 - x : x);
  FSEED = side ? 71 : 37;
  for (let i = 0; i < 3; i++) {
    const x0 = 6 + i * 16,
      n = 7 + i * 2,
      pts = [];
    for (let k = 0; k < n; k++)
      pts.push([X(x0 + Math.sin(k * 0.9 + i) * 6 + k * (i === 2 ? 2.4 : 0.6)), -6 + k * (26 + i * 6)]);
    fVine(q, pts, {
      w: 1.4 - i * 0.3,
      leaf: 13 - i * 1.5,
      every: 9,
      flowers: 0.38,
      rose: 0.08,
      breath: 0.14,
    });
  }
  fCluster(q, X(26), 20, 38, { roses: 4, blooms: 11, leaves: 16, breath: 4 });
  fCluster(q, X(70), 4, 24, { roses: 2, blooms: 7, leaves: 10, breath: 2 });
  fCluster(q, X(30), 300, 26, { roses: 3, blooms: 8, leaves: 12, breath: 3 });
  fCluster(q, X(22), 486, 46, { roses: 5, blooms: 14, leaves: 20, breath: 5 });
  fCluster(q, X(70), 512, 30, { roses: 3, blooms: 8, leaves: 12, breath: 3 });
  for (let i = 0; i < 4; i++)
    fTwig(
      q,
      X(20 + i * 10),
      470,
      fr(26, 46),
      side ? -Math.PI / 2 - fr(0.1, 0.7) : -Math.PI / 2 + fr(0.1, 0.7),
      3,
      0.8,
    );
  q.setTransform(1, 0, 0, 1, 0, 0);
  q.globalCompositeOperation = "source-atop";
  q.fillStyle = "rgba(255,255,255,.26)";
  q.fillRect(0, 0, L.cv.width, L.cv.height);
  q.globalCompositeOperation = "source-over";
  return { cv: fSoft(L.cv, 1.8), x: L.x, y: L.y, w: L.w, h: L.h };
}

function floraSide2(side) {
  const L = fLayer(side ? 206 : -6, -10, 100, 545),
    q = L.q,
    X = (x) => (side ? 300 - x : x);
  FSEED = side ? 83 : 43;
  const cl = (x, y, r) =>
    fCluster(q, X(x), y, r, {
      roses: Math.max(1, Math.round(r / 9)),
      blooms: Math.round(r / 3.2),
      leaves: Math.round(r / 2.4),
      breath: Math.max(1, Math.round(r / 10)),
      puff: r > 24 ? 1 : 0,
    });
  const sp = (x, y, r, kind) =>
    fSpray(q, X(x), y, r, side ? -Math.PI / 2 - 0.5 : -Math.PI / 2 + 0.5, 1, kind);
  {
    const pts = [];
    for (let k = 0; k < 13; k++) pts.push([X(6 + Math.sin(k * 0.8 + side) * 5 + k * 0.5), -6 + k * 42]);
    fVine(q, pts, { w: 1.3, leaf: 12, every: 10, flowers: 0.22, rose: 0.05, breath: 0.1 });
  }
  {
    const n = side ? 7 : 9,
      pts = [];
    for (let k = 0; k < n; k++)
      pts.push([X(22 + Math.sin(k * 1.1 + 2 + side) * 7 + k * 1.6), (side ? 120 : -6) + k * 34]);
    fVine(q, pts, { w: 0.9, leaf: 10, every: 9, flowers: 0.34, rose: 0.06, breath: 0.16 });
  }
  if (!side) {
    cl(22, 18, 36);
    cl(64, 54, 13);
    sp(14, 150, 7, "bloom");
    cl(34, 262, 20);
    sp(12, 384, 9, "rose");
    sp(40, 420, 5, "bud");
    cl(26, 492, 42);
    cl(74, 522, 21);
  } else {
    cl(30, 4, 26);
    cl(70, 32, 15);
    sp(52, 98, 7, "bud");
    cl(20, 216, 31);
    sp(44, 300, 6, "bloom");
    sp(16, 368, 8, "rose");
    cl(78, 472, 12);
    cl(30, 502, 34);
  }
  for (let i = 0; i < 3; i++)
    fTwig(
      q,
      X(18 + i * 13),
      474,
      fr(24, 44),
      side ? -Math.PI / 2 - fr(0.1, 0.7) : -Math.PI / 2 + fr(0.1, 0.7),
      3,
      0.75,
    );
  q.setTransform(1, 0, 0, 1, 0, 0);
  q.globalCompositeOperation = "source-atop";
  q.fillStyle = "rgba(255,255,255,.26)";
  q.fillRect(0, 0, L.cv.width, L.cv.height);
  q.globalCompositeOperation = "source-over";
  return { cv: fSoft(L.cv, 1.8), x: L.x, y: L.y, w: L.w, h: L.h };
}
const realOn = (f) => {
  FL.real = true;
  try {
    return f();
  } finally {
    FL.real = false;
  }
};
const FLORA_ALT = {},
  FLORA_B = {
    s0: (m) => (m === "old" ? floraSide(0) : m === "real" ? realOn(() => floraSide2(0)) : floraSide2(0)),
    s1: (m) => (m === "old" ? floraSide(1) : m === "real" ? realOn(() => floraSide2(1)) : floraSide2(1)),
    back: (m) => (m === "real" ? realOn(() => floraBack("new")) : floraBack(m)),
  };
const floraV = (key) => {
  const m = OPT.flowers === "old" ? "old" : OPT.flowers === "real" ? "real" : "new",
    k = m + key;
  return FLORA_ALT[k] || (FLORA_ALT[k] = FLORA_B[key](m));
};

function floraFront() {
  const out = [];
  {
    const L = fLayer(-70, 400, 190, 200, 1.6),
      q = L.q;
    FSEED = 5;
    fCluster(q, -4, 524, 72, { roses: 6, blooms: 10, leaves: 18, breath: 3 });
    fVine(
      q,
      [
        [-30, 560],
        [10, 500],
        [40, 470],
        [70, 452],
        [96, 448],
      ],
      { w: 3, leaf: 18, every: 14, flowers: 0.3, rose: 0.1, breath: 0 },
    );
    out.push({ cv: fSoft(L.cv, 7), x: L.x, y: L.y, w: L.w, h: L.h, d: 1.5 });
  }
  {
    const L = fLayer(200, -70, 170, 170, 1.6),
      q = L.q;
    FSEED = 9;
    fCluster(q, 314, -8, 64, { roses: 5, blooms: 9, leaves: 16, breath: 2 });
    fVine(
      q,
      [
        [340, 10],
        [300, 40],
        [270, 70],
        [248, 92],
      ],
      { w: 2.6, leaf: 16, every: 13, flowers: 0.3, rose: 0.1, breath: 0 },
    );
    out.push({ cv: fSoft(L.cv, 6.5), x: L.x, y: L.y, w: L.w, h: L.h, d: 1.45 });
  }
  {
    const L = fLayer(-40, -30, 380, 90, 2),
      q = L.q;
    FSEED = 21;
    fVine(
      q,
      [
        [-30, 14],
        [30, 26],
        [90, 18],
        [150, 30],
        [210, 18],
        [270, 27],
        [330, 14],
      ],
      { w: 1.8, leaf: 14, every: 7, flowers: 0.42, rose: 0.16, breath: 0.14 },
    );
    for (const [x, n] of [
      [40, 5],
      [118, 4],
      [190, 6],
      [262, 4],
    ]) {
      const pts = [];
      for (let k = 0; k < n; k++) pts.push([x + Math.sin(k * 1.4 + x) * 5, 22 + k * 10]);
      fVine(q, pts, { w: 0.9, leaf: 9, every: 8, flowers: 0.5, rose: 0, breath: 0.1 });
    }
    out.push({ cv: fSoft(L.cv, 3.2), x: L.x, y: L.y, w: L.w, h: L.h, d: 1.08, sway: 1 });
  }
  return out;
}

let PETAL_C = null;
const petalSpr = () =>
  PETAL_C ||
  (PETAL_C = (() => {
    const cv = canvas(40, 40),
      q = cv.getContext("2d");
    q.translate(20, 20);

    const shape = () => {
      q.beginPath();
      q.moveTo(0.5, 14);
      q.bezierCurveTo(5, 10, 11.5, 2, 11, -6);
      q.bezierCurveTo(10.5, -13, 5, -15.5, 0, -15.5);
      q.bezierCurveTo(-5.5, -15.5, -11, -12.5, -11, -5.5);
      q.bezierCurveTo(-11, 2, -4.5, 10, 0.5, 14);
      q.closePath();
    };
    shape();
    const gr = q.createLinearGradient(0, 14, 0, -15.5);
    gr.addColorStop(0, "rgb(212,213,224)");
    gr.addColorStop(0.35, "rgb(246,246,250)");
    gr.addColorStop(1, "#fff");
    q.fillStyle = gr;
    q.shadowColor = "rgba(100,104,124,.3)";
    q.shadowBlur = 4;
    q.shadowOffsetY = 1.5;
    q.fill();
    q.shadowColor = "transparent";

    q.save();
    shape();
    q.clip();
    q.strokeStyle = "rgba(170,172,190,.22)";
    q.lineWidth = 0.6;
    q.beginPath();
    q.moveTo(0.5, 13);
    q.quadraticCurveTo(0, 0, -0.5, -9);
    q.stroke();
    q.strokeStyle = "rgba(170,172,190,.12)";
    q.lineWidth = 0.45;
    for (const s2 of [-1, 1]) {
      q.beginPath();
      q.moveTo(0.5, 12);
      q.quadraticCurveTo(s2 * 5, -1, s2 * 6.5, -11);
      q.stroke();
    }
    q.restore();
    shape();
    q.lineWidth = 0.7;
    q.strokeStyle = "rgba(176,180,196,.26)";
    q.stroke();
    return cv;
  })());
let FEATHER_C = null;
const featherSpr = () =>
  FEATHER_C ||
  (FEATHER_C = (() => {
    const cv = canvas(48, 140),
      q = cv.getContext("2d");
    q.translate(24, 132);
    for (let i = 0; i < 70; i++) {
      const u = i / 70,
        y = -8 - u * 118,
        wd = Math.sin(Math.PI * Math.min(1, u * 1.15)) * 15 * (1 - u * 0.3);
      for (const s of [-1, 1]) {
        q.beginPath();
        q.moveTo(s * 0.6, y);
        q.quadraticCurveTo(s * wd * 0.6, y - 4, s * wd, y - 10 - u * 4);
        q.strokeStyle = `rgba(250,250,253,${0.75 - u * 0.2})`;
        q.lineWidth = 1.4;
        q.stroke();
        q.strokeStyle = "rgba(140,144,160,.07)";
        q.lineWidth = 0.5;
        q.stroke();
      }
    }
    q.beginPath();
    q.moveTo(0, 0);
    q.quadraticCurveTo(-1.5, -60, 1, -126);
    q.strokeStyle = "rgba(170,172,186,.75)";
    q.lineWidth = 1.1;
    q.stroke();
    return cv;
  })());
const FALL = Array.from({ length: 11 }, (_, i) => ({
  x: (i * 97) % 300,
  ph: i * 1.7,
  sp: 9 + ((i * 13) % 9),
  sz: 5.5 + (i % 4) * 1.3,
  d: [0.75, 1, 1.2][i % 3],
  fe: i === 4,
}));

const PETAL_V = new Map(),
  petalFor = (E) => {
    if (!E) return TH.white ? petalSpr() : nightOf(petalSpr());
    const key = Math.round(E[0] * 24) + ":" + E[1].map((v) => Math.round(v * 40)).join(",");
    let s = PETAL_V.get(key);
    if (!s) {
      s = canvas(40, 40);
      const q = s.getContext("2d");
      q.drawImage(petalSpr(), 0, 0);
      q.globalCompositeOperation = "multiply";
      q.fillStyle = `rgb(${E[1].map((v) => Math.round(v * E[0] * 255)).join(",")})`;
      q.fillRect(0, 0, 40, 40);
      q.globalCompositeOperation = "destination-in";
      q.drawImage(petalSpr(), 0, 0);
      if (PETAL_V.size > 80) PETAL_V.clear();
      PETAL_V.set(key, s);
    }
    return s;
  };
function floraFall(c, k, t, E) {
  if (k < 0.01) return;
  const g = c.g,
    PS = petalFor(E);

  const FS = c.fall || (c.fall = { t: t, ph: FALL.map((P) => P.ph) }),
    dtf = clamp(t - FS.t, 0, 0.1);
  FS.t = t;
  for (let i = 0; i < FALL.length; i++) {
    const P = FALL[i],
      v = c.W(P.d);
    const bz = BREEZE(t, 0.3 + P.d * 0.4);
    FS.ph[i] += dtf * (1.1 + 1.6 * bz);
    if (v < 0.01) continue;
    const yy = ((t * P.sp + P.ph * 60) % 620) - 50,
      x = P.x + Math.sin(t * 0.45 + P.ph) * 18 + yy * 0.05 + bz * 34 * P.d,
      rot = Math.sin(t * 0.8 + P.ph) * 1.2 + bz * 1.8 * Math.sin(t * 2.6 + P.ph),
      fl = Math.cos(FS.ph[i]);
    const a = k * v * Math.min(1, (yy + 50) / 60) * Math.min(1, (560 - yy) / 60);
    if (a <= 0.01) continue;
    g.save();
    g.translate(x, yy);
    g.rotate(rot);
    g.globalAlpha = Math.min(1, (P.fe ? 0.85 : 0.95) * a);
    if (P.fe) {
      const s = 24;
      g.scale(fl * 0.4 + 0.6, 1);
      g.drawImage(featherSpr(), -s * 0.17, -s * 0.5, s * 0.34, s);
    } else {
      const fw = Math.sign(fl || 1) * (0.34 + 0.66 * Math.abs(fl)),
        dk = TH.white ? 1 : 0.62;
      g.scale(fw, 1);
      g.globalAlpha = Math.min(1, (fl < 0 ? 0.82 : 0.95) * a * dk);
      g.drawImage(PS, -P.sz / 2, -P.sz / 2, P.sz, P.sz);
    }
    g.restore();
  }
  g.globalAlpha = 1;
}

const BK = [
  {
    rings: [
      [8, 1, 0.34, "pt", 0.1, 0.92, 0, 0.25],
      [8, 0.9, 0.3, "pt", 0.06, 0.7, 0.39, 0.2],
      [6, 0.7, 0.28, "pt", 0.04, 0.45, 0.2, 0.1],
    ],
    ctr: "pod",
  },
  {
    rings: [
      [5, 0.82, 0.58, "rd", 0.18, 1.05, 0, 0.35],
      [5, 0.74, 0.52, "rd", 0.12, 0.84, 0.63, 0.3],
      [5, 0.62, 0.48, "rd", 0.08, 0.66, 0.25, 0.2],
      [4, 0.48, 0.44, "rd", 0.04, 0.38, 0.9, 0.1],
    ],
    ctr: "swirl",
  },
  {
    rings: [
      [3, 1, 0.66, "tu", 0.08, 0.62, 0, 0.05],
      [3, 0.96, 0.62, "tu", 0.05, 0.5, 1.047, 0.05],
    ],
    ctr: "stamen",
  },
  {
    rings: [
      [3, 1.18, 0.3, "pt", 0.08, 1.25, 0, 1.3],
      [3, 1.12, 0.28, "pt", 0.06, 1.15, 1.047, 1.2],
    ],
    ctr: "lily",
  },
  {
    rings: [
      [7, 0.86, 0.5, "ru", 0.15, 1.25, 0, 0.4],
      [7, 0.78, 0.46, "ru", 0.1, 1, 0.45, 0.3],
      [7, 0.66, 0.44, "ru", 0.07, 0.75, 0.9, 0.25],
      [6, 0.52, 0.4, "ru", 0.04, 0.48, 0.2, 0.15],
      [5, 0.38, 0.36, "ru", 0.02, 0.25, 0.7, 0.05],
    ],
    ctr: "none",
  },
];
const BLOOM_N = 12,
  BLOOM_PX = 168,
  BLOOM_L = 58,
  BLOOM_EL = 0.5;
const BLOOM_C = [];

const petW = (sh, u) =>
  sh === "pt"
    ? Math.pow(Math.sin(Math.PI * Math.min(1, u * 1.05)), 0.8) * (1 - 0.35 * u * u)
    : sh === "tu"
      ? Math.pow(Math.sin(Math.PI * Math.min(1, u * 0.82 + 0.02)), 0.7)
      : sh === "ru"
        ? Math.pow(Math.sin(Math.PI * Math.min(1, u * 0.9 + 0.03)), 0.6) * (1 + 0.06 * Math.sin(u * 30))
        : Math.pow(Math.sin(Math.PI * Math.min(1, u * 0.88 + 0.04)), 0.62);
function bloomDraw(q, kind, s, tint, seed) {
  const K = BK[kind],
    ca = Math.cos(BLOOM_EL),
    sa = Math.sin(BLOOM_EL),
    L = BLOOM_L;
  FSEED = seed;
  const proj = (P) => [P[0] * L, (-P[1] * ca + P[2] * sa) * L],
    dep = (P) => P[2] * ca + P[1] * sa,
    T = tint.split(",").map(Number),
    mix = (k, w) => T.map((v) => Math.round(lerp(255, v, k) * w + 0 * (1 - w)));
  const items = [];

  K.rings.forEach(([n, Lr, Wr, sh, th0, th1, off, curl], r) => {
    const sr = smooth(clamp(s * (1 + 0.35 * r) - 0.35 * r, 0, 1));
    for (let j = 0; j < n; j++) {
      const ph = off + (j / n) * 6.283 + fr(-0.08, 0.08),
        th = lerp(th0, th1, sr) + fr(-0.05, 0.05),
        cl = lerp(-0.55 - 0.1 * r, curl, sr),
        rb = 0.03 + 0.02 * r * (1 - sr),
        Lp = Lr * fr(0.94, 1.06) * (0.92 + 0.08 * sr);
      const D = (t2) => [Math.sin(t2) * Math.cos(ph), Math.cos(t2), Math.sin(t2) * Math.sin(ph)],
        E = [-Math.sin(ph), 0, Math.cos(ph)],
        M = 14,
        spine = [];
      let P = [Math.cos(ph) * rb, 0.02, Math.sin(ph) * rb];
      for (let k = 0; k <= M; k++) {
        const u = k / M;
        spine.push([P.slice(), u, th + cl * u * u]);
        const d = D(th + cl * u * u);
        P = [P[0] + (d[0] * Lp) / M, P[1] + (d[1] * Lp) / M, P[2] + (d[2] * Lp) / M];
      }
      const left = [],
        right = [];
      for (const [Q, u] of spine) {
        const w = Wr * Lp * 0.5 * petW(sh, u) * (0.85 + 0.15 * sr);
        left.push(proj([Q[0] + E[0] * w, Q[1], Q[2] + E[2] * w]));
        right.push(proj([Q[0] - E[0] * w, Q[1], Q[2] - E[2] * w]));
      }
      const mid = spine[Math.round(M * 0.55)][0],
        dd = dep(mid),
        nrm = (() => {
          const d = D(th + cl * 0.3);
          return [d[1] * E[2] - d[2] * E[1], d[2] * E[0] - d[0] * E[2], d[0] * E[1] - d[1] * E[0]];
        })(),
        face = nrm[1] * sa + nrm[2] * ca;
      items.push({
        d: dd,
        draw: () => {
          q.beginPath();
          q.moveTo(left[0][0], left[0][1]);
          for (let k = 1; k < left.length; k++) q.lineTo(left[k][0], left[k][1]);
          for (let k = right.length - 1; k >= 0; k--) q.lineTo(right[k][0], right[k][1]);
          q.closePath();
          const b0 = proj(spine[0][0]),
            b1 = proj(spine[M][0]),
            gr = q.createLinearGradient(b0[0], b0[1], b1[0], b1[1]),
            sh2 = 0.86 + 0.14 * Math.abs(face) - (dd < 0 ? 0.07 : 0),
            base = mix(0.22 + 0.07 * (1 - sr), sh2),
            tip = mix(0.03, Math.min(1, sh2 + 0.04));
          gr.addColorStop(0, `rgb(${base})`);
          gr.addColorStop(0.55, `rgb(${mix(0.06, sh2)})`);
          gr.addColorStop(1, `rgb(${tip})`);
          q.fillStyle = gr;
          q.fill();
          q.lineJoin = "round";
          q.strokeStyle = rgba(FC.bedge, 0.32);
          q.lineWidth = 0.85;
          q.stroke();
          q.beginPath();
          q.moveTo(b0[0], b0[1]);
          const m2 = proj(spine[Math.round(M * 0.7)][0]);
          q.lineTo(m2[0], m2[1]);
          q.strokeStyle = rgba(FC.bedge, 0.12);
          q.lineWidth = 0.7;
          q.stroke();
        },
      });
    }
  });

  for (let j = 0; j < 5; j++) {
    const ph = (j / 5) * 6.283 + 0.3,
      th = lerp(0.75, 1.75, smooth(s)),
      d = [Math.sin(th) * Math.cos(ph), Math.cos(th), Math.sin(th) * Math.sin(ph)],
      tipP = proj([d[0] * 0.32, d[1] * 0.32 + 0.02, d[2] * 0.32]),
      E2 = [-Math.sin(ph) * 0.07, 0, Math.cos(ph) * 0.07],
      a2 = proj(E2),
      b2 = proj([-E2[0], 0, -E2[2]]);
    items.push({
      d: dep(d) * 0.2 - 0.05,
      draw: () => {
        q.beginPath();
        q.moveTo(a2[0], a2[1]);
        q.quadraticCurveTo((a2[0] + tipP[0]) / 2, (a2[1] + tipP[1]) / 2 - 2, tipP[0], tipP[1]);
        q.quadraticCurveTo((b2[0] + tipP[0]) / 2, (b2[1] + tipP[1]) / 2 - 2, b2[0], b2[1]);
        q.closePath();
        q.fillStyle = rgba(FC.leafS, 1);
        q.fill();
        q.strokeStyle = rgba(FC.vein, 0.3);
        q.lineWidth = 0.6;
        q.stroke();
      },
    });
  }

  if (s > 0.35) {
    const k = smooth((s - 0.35) / 0.65),
      c0 = proj([0, 0.1, 0]);
    items.push({
      d: 0,
      draw: () => {
        q.globalAlpha = k;
        if (K.ctr === "pod") {
          q.beginPath();
          q.ellipse(c0[0], c0[1], 7, 7 * ca * 0.55, 0, 0, 7);
          q.fillStyle = `rgb(${mix(0.35, 0.95)})`;
          q.fill();
          for (let i = 0; i < 7; i++) {
            const t2 = (i / 7) * 6.28;
            q.beginPath();
            q.arc(c0[0] + Math.cos(t2) * 4, c0[1] + Math.sin(t2) * 2, 0.9, 0, 7);
            q.fillStyle = rgba(FC.vein, 0.4);
            q.fill();
          }
          for (let i = 0; i < 26; i++) {
            const t2 = (i / 26) * 6.28;
            q.beginPath();
            q.moveTo(c0[0] + Math.cos(t2) * 7, c0[1] + Math.sin(t2) * 3);
            q.lineTo(c0[0] + Math.cos(t2) * 10, c0[1] + Math.sin(t2) * 4 - 4);
            q.strokeStyle = rgba("210,200,150", 0.7);
            q.lineWidth = 0.6;
            q.stroke();
          }
        } else if (K.ctr === "swirl") {
          q.beginPath();
          for (let i = 0; i <= 30; i++) {
            const t2 = (i / 30) * 9,
              rr = 6 * (1 - i / 34);
            q.lineTo(c0[0] + Math.cos(t2) * rr, c0[1] - 3 + Math.sin(t2) * rr * 0.5);
          }
          q.strokeStyle = rgba(FC.edge, 0.35);
          q.lineWidth = 0.8;
          q.stroke();
        } else if (K.ctr === "stamen" || K.ctr === "lily") {
          const n = K.ctr === "lily" ? 6 : 6,
            h = K.ctr === "lily" ? 26 : 12;
          for (let i = 0; i < n; i++) {
            const t2 = (i / n) * 6.28,
              ex = c0[0] + Math.cos(t2) * h * 0.45,
              ey = c0[1] - h * 0.8 + Math.sin(t2) * h * 0.2;
            q.beginPath();
            q.moveTo(c0[0], c0[1]);
            q.quadraticCurveTo(c0[0] + Math.cos(t2) * h * 0.2, c0[1] - h * 0.5, ex, ey);
            q.strokeStyle = rgba("200,204,190", 0.9);
            q.lineWidth = 0.8;
            q.stroke();
            q.beginPath();
            q.ellipse(ex, ey, 2, 1.1, t2, 0, 7);
            q.fillStyle = rgba("214,196,150", 0.9);
            q.fill();
          }
        }
        q.globalAlpha = 1;
      },
    });
  }
  {
    const sw = 14 + 26 * s,
      cg = q.createRadialGradient(0, 2, 0, 0, 2, sw);
    cg.addColorStop(0, rgba("120,124,144", 0.28));
    cg.addColorStop(1, rgba("120,124,144", 0));
    q.save();
    q.scale(1, 0.32);
    q.fillStyle = cg;
    q.fillRect(-sw, -sw + 6, sw * 2, sw * 2);
    q.restore();
  }
  items.sort((A, B) => A.d - B.d);
  for (const it of items) it.draw();
}

function bloomSheet(i) {
  if (BLOOM_C[i]) return BLOOM_C[i];
  const N = BLOOM_N,
    P = BLOOM_PX,
    cv = canvas(P * N, P),
    q = cv.getContext("2d"),
    tint = typeof GEM_RGB !== "undefined" ? GEM_RGB[i] : "200,200,220";
  for (let k = 0; k < N; k++) {
    q.setTransform(1, 0, 0, 1, k * P + P / 2, P * 0.74);
    bloomDraw(q, i, k / (N - 1), tint, 401 + i * 17);
  }
  return (BLOOM_C[i] = cv);
}

function bloomPut(g, i, x, y, h, s, t, a) {
  if (a <= 0.01) return;

  if (OPT.bloom !== "old" && ready("bloomW")) {
    const X = ATLAS.bloomW.extra,
      N = X.frames,
      T = X.tile,
      f = clamp(s, 0, 1) * (N - 1),
      f0 = Math.floor(f),
      f1 = Math.min(N - 1, f0 + 1),
      w = f - f0,
      k = h / X.L;
    g.save();
    g.translate(x, y);
    g.rotate(Math.sin(t * 0.7 + i * 1.9) * 0.025 * (1 - 0.6 * s));
    const dx = (-T / 2) * k,
      dy = -T * X.ay * k,
      sz = T * k;
    const BI = TH.white ? IMG.bloomW : nightOf(IMG.bloomW, 0, true);
    xfd(g, BI, f0 * T, i * T, f1 * T, i * T, T, T, dx, dy, sz, sz, a, w);
    g.restore();
    g.globalAlpha = 1;
    return;
  }
  if (s > 0.015 && s < 0.985) {
    const k = h / BLOOM_L;
    g.save();
    g.translate(x, y);
    g.rotate(Math.sin(t * 0.7 + i * 1.9) * 0.025 * (1 - 0.6 * s));
    g.scale(k, k);
    g.globalAlpha = a;
    bloomDraw(g, i, s, typeof GEM_RGB !== "undefined" ? GEM_RGB[i] : "200,200,220", 401 + i * 17);
    g.restore();
    g.globalAlpha = 1;
    return;
  }
  const S = bloomSheet(i),
    N = BLOOM_N,
    P = BLOOM_PX,
    f = clamp(s, 0, 1) * (N - 1),
    f0 = Math.floor(f),
    f1 = Math.min(N - 1, f0 + 1),
    w = f - f0,
    k = h / BLOOM_L;
  g.save();
  g.translate(x, y);
  g.rotate(Math.sin(t * 0.7 + i * 1.9) * 0.025 * (1 - 0.6 * s));
  const dx = (-P / 2) * k,
    dy = -P * 0.74 * k,
    sz = P * k;
  xfd(g, S, f0 * P, 0, f1 * P, 0, P, P, dx, dy, sz, sz, a, w);
  g.restore();
  g.globalAlpha = 1;
}

function bloomOpen(card, i) {
  let m = 0;
  for (const S of card.sedFx || []) {
    if (S.i !== i) continue;
    const up = smooth(clamp((card.t - S.t0) / 0.75, 0, 1)),
      dn = S.tc != null ? smooth(clamp((card.t - S.tc) / 0.55, 0, 1)) : 0;
    m = Math.max(m, up * (1 - dn));
  }
  return m;
}

const SED_X = [58, 104, 151, 198, 244];
let FLOOR_NEST = null;

let FLOOR_BUSH = null;
const FLOOR_BUSHES = {};

function floraBush(xs, y0) {
  const bm = OPT.flowers === "real" ? "real" : "x";
  if (FLOOR_BUSHES[bm]) return (FLOOR_BUSH = FLOOR_BUSHES[bm]);
  if (bm === "real") {
    FL.real = true;
    try {
      return (FLOOR_BUSHES[bm] = floraBush0(xs, y0, true));
    } finally {
      FL.real = false;
    }
  }
  return (FLOOR_BUSHES[bm] = floraBush0(xs, y0, false));
}
function floraBush0(xs, y0, real) {
  const B = fLayer(-20, y0 - 74, 340, 100, 3),
    F = fLayer(-20, y0 - 34, 340, 74, 3),
    q = B.q,
    qf = F.q;
  FSEED = 919;

  {
    q.save();
    q.translate(150, y0 + 4);
    q.scale(190, 16);
    const gr = q.createRadialGradient(0, 0, 0, 0, 0, 1);
    gr.addColorStop(0, rgba("130,134,152", 0.16));
    gr.addColorStop(1, rgba("130,134,152", 0));
    q.fillStyle = gr;
    q.fillRect(-1, -1, 2, 2);
    q.restore();
  }

  for (let i = 0; i < 70; i++) {
    const x = fr(-14, 314),
      t = -Math.PI / 2 + fr(-1.3, 1.3);
    fLeaf(q, x, y0 + fr(-2, 6), fr(8, 15), t, 0.42, 0.85);
  }
  const gaps = [10, 34, 81, 128, 174, 221, 266, 292],
    sizes = [13, 19, 15, 22, 14, 20, 17, 12];
  gaps.forEach((x, k) => {
    const r = sizes[k] * fr(0.85, 1.15),
      y = y0 - r * 0.35 + fr(-3, 3);
    for (let j = 0; j < 3; j++)
      fTwig(q, x + fr(-6, 6), y + r * 0.3, fr(r * 1.2, r * 2.2), -Math.PI / 2 + fr(-0.7, 0.7), 2, 0.55);
    if (k % 3 !== 1) fBreath(q, x + fr(-5, 5), y - r * 0.2, r * fr(1.1, 1.7), -Math.PI / 2, 0.9);
    fCluster(q, x, y, r, {
      roses: Math.max(1, Math.round(r / 9)),
      blooms: Math.round(r / 2.8),
      leaves: Math.round(r / 1.8),
      breath: Math.max(1, Math.round(r / 8)),
      puff: r > 16 ? 1 : 0,
      up: -Math.PI / 2,
    });
  });
  for (const x of [58, 151, 244])
    fSpray(
      q,
      x + fr(-28, 28),
      y0 - fr(30, 46),
      fr(4, 6),
      -Math.PI / 2 + fr(-0.4, 0.4),
      0.9,
      frnd() < 0.5 ? "bud" : "bloom",
    );

  for (const x of xs)
    for (let k = 0; k < 6; k++) {
      const t = Math.PI + (k / 5) * Math.PI + fr(-0.2, 0.2);
      fLeaf(q, x + Math.cos(t) * 3, y0 + 1, fr(9, 13), t, 0.42);
    }

  for (let i = 0; i < 40; i++) {
    const x = fr(-16, 316),
      t = -Math.PI / 2 + fr(-1.4, 1.4);
    fLeaf(qf, x, y0 + fr(10, 22), fr(12, 20), t, 0.42);
  }
  [
    [-6, 16, 22],
    [36, 12, 15],
    [82, 18, 24],
    [127, 12, 14],
    [176, 17, 23],
    [220, 13, 16],
    [268, 15, 24],
    [306, 18, 20],
  ].forEach(([x, dy, r]) =>
    fCluster(qf, x, y0 + dy, r * fr(0.9, 1.1), {
      roses: Math.max(1, Math.round(r / 8)),
      blooms: Math.round(r / 2.6),
      leaves: Math.round(r / 1.6),
      breath: Math.max(1, Math.round(r / 9)),
      puff: r > 18 ? 1 : 0,
      up: -Math.PI / 2,
    }),
  );

  return (FLOOR_BUSH = {
    cv: fSoft(B.cv, 1.6),
    x: B.x,
    y: B.y,
    w: B.w,
    h: B.h,
    front: { cv: fSoft(F.cv, real ? 2.2 : 3.4), x: F.x, y: F.y, w: F.w, h: F.h },
  });
}
const floorFlora = (xs, y0) => (OPT.floor === "ring" ? floraNest(xs, y0) : floraBush(xs, y0));
function floraNest(xs, y0) {
  if (FLOOR_NEST) return FLOOR_NEST;
  const B = fLayer(-20, y0 - 40, 340, 64, 3),
    F = fLayer(-20, y0 - 20, 340, 52, 3),
    q = B.q,
    qf = F.q;
  FSEED = 77;
  const cx = (xs[0] + xs[xs.length - 1]) / 2,
    rx = (xs[xs.length - 1] - xs[0]) / 2 + 42;

  {
    q.save();
    q.translate(cx, y0 + 3);
    q.scale(rx, 15);
    const gr = q.createRadialGradient(0, 0, 0.55, 0, 0, 1.05);
    gr.addColorStop(0, rgba("130,134,152", 0));
    gr.addColorStop(0.7, rgba("130,134,152", 0.1));
    gr.addColorStop(1, rgba("130,134,152", 0));
    q.fillStyle = gr;
    q.fillRect(-1.1, -1.1, 2.2, 2.2);
    q.restore();
  }
  for (const x of xs) {
    const cg = q.createRadialGradient(0, 0, 0, 0, 0, 1);
    cg.addColorStop(0, rgba("130,134,152", 0.22));
    cg.addColorStop(1, rgba("130,134,152", 0));
    q.save();
    q.translate(x, y0 + 2);
    q.scale(26, 7);
    q.fillStyle = cg;
    q.fillRect(-1, -1, 2, 2);
    q.restore();
  }

  for (let v = 0; v < 7; v++) {
    const ry = fr(10, 15),
      ph = fr(0, 6.28),
      wob = fr(1.5, 3.5),
      w = fr(1.3, 2.3),
      back = [],
      front = [],
      N = 26;
    for (let k = 0; k <= N; k++) {
      const th = Math.PI + (k / N) * Math.PI,
        x = cx + Math.cos(th) * rx * fr(0.97, 1.02),
        y = y0 + Math.sin(th) * ry + Math.sin(th * 3 + ph) * wob * 0.5;
      back.push([x, y]);
    }
    for (let k = 0; k <= N; k++) {
      const th = (k / N) * Math.PI,
        x = cx + Math.cos(th) * rx * fr(0.97, 1.02),
        y = y0 + 2 + Math.sin(th) * ry + Math.sin(th * 3 + ph) * wob;
      front.push([x, y]);
    }
    if (v % 2) {
      back.reverse();
      front.reverse();
    }
    fVine(q, back, {
      w: w * 0.75,
      leaf: fr(6, 8),
      every: 11,
      flowers: v < 3 ? 0.14 : 0.06,
      rose: 0,
      breath: 0,
      a: 0.78,
    });
    fVine(qf, front, {
      w: w * 1.15,
      leaf: fr(9, 12),
      every: 9,
      flowers: v < 3 ? 0.24 : 0.1,
      rose: 0,
      breath: v < 2 ? 0.08 : 0,
      a: v < 4 ? 0.9 : 1,
    });
  }

  for (const x of xs) {
    for (let k = 0; k < 2; k++) {
      const s2 = frnd() < 0.5 ? -1 : 1,
        pts = [
          [x + s2 * fr(22, 30), y0 + fr(6, 10)],
          [x + s2 * fr(10, 14), y0 + fr(2, 5)],
          [x + s2 * 2, y0 + 1],
        ];
      fVine(q, pts, { w: fr(0.9, 1.3), leaf: fr(6, 8), every: 8, flowers: 0.15, rose: 0, breath: 0, a: 0.9 });
    }
    for (let k = 0; k < 7; k++) {
      const t = Math.PI + (k / 6) * Math.PI + fr(-0.2, 0.2);
      fLeaf(q, x + Math.cos(t) * 3, y0 + 1, fr(9, 13), t, 0.42);
    }
    for (let k = 0; k < 3; k++)
      fBloom(q, x + fr(-18, 18), y0 + fr(-2, 6), fr(2.6, 4), fr(0, 6), 1, fr(0.5, 0.8));
    fBud(q, x + fr(10, 16) * (frnd() < 0.5 ? -1 : 1), y0 - 3, fr(2.2, 3), -Math.PI / 2 + fr(-0.5, 0.5));
  }
  return (FLOOR_NEST = {
    cv: B.cv,
    x: B.x,
    y: B.y,
    w: B.w,
    h: B.h,
    front: { cv: F.cv, x: F.x, y: F.y, w: F.w, h: F.h },
  });
}
