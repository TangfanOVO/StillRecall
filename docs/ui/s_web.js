// 蛛网布局、振动与露珠
"use strict";
function spider(g, x, y, ang, sc, gait, tuck, a, kind = 0) {
  if (a <= 0.01) return;
  if (ready("spider")) {
    const X = ATLAS.spider.extra,
      T = X.tile,
      row = X.spans ? Math.min(kind, X.spans.length - 1) : 0,
      sp = (X.spans ? X.spans[row] : X.span) * 0.86,
      f =
        tuck > 0.17
          ? 12 + clamp(Math.round(tuck / 0.35) - 1, 0, 2)
          : ((Math.floor(((gait * 1.9) / 6.2832) * 12) % 12) + 12) % 12;
    g.save();
    g.translate(x, y);
    g.rotate(ang);
    g.scale(sc, sc);
    g.globalAlpha = Math.min(1, a);
    g.drawImage(IMG.spider, f * T, row * T, T, T, -sp / 2, -sp / 2, sp, sp);
    g.globalAlpha = 1;
    g.restore();
    return;
  }
  g.save();
  g.translate(x, y);
  g.rotate(ang);
  g.scale(sc, sc);
  g.lineCap = "round";
  g.lineJoin = "round";
  const TH = [0.62, 1.2, 1.85, 2.45],
    L1 = [4.4, 3.8, 3.6, 4.6],
    L2 = [5.2, 4.2, 4, 5.6],
    BEND = [-0.55, -0.3, 0.35, 0.6];
  for (let pass = 0; pass < 2; pass++) {
    g.strokeStyle = pass ? col(INK, 0.5 * a) : col("8,12,10", 0.95 * a);
    g.lineWidth = pass ? 0.4 : 1.1;
    g.beginPath();
    for (let s = -1; s <= 1; s += 2)
      for (let i = 0; i < 4; i++) {
        const ph = Math.sin(gait * 1.9 + i * 1.7 + (s > 0 ? Math.PI : 0)) * 0.22 * (1 - tuck),
          th = lerp(TH[i], i < 2 ? 0.9 : 2.2, tuck * 0.5) + ph;
        const kx = Math.cos(th) * L1[i] * (1 - 0.25 * tuck),
          ky = s * Math.sin(th) * L1[i] * (1 - 0.25 * tuck);
        const t2 = th + BEND[i] - tuck * 0.6 * Math.sign(BEND[i]),
          fx = kx + Math.cos(t2) * L2[i] * (1 - 0.35 * tuck),
          fy = ky + s * Math.sin(t2) * L2[i] * (1 - 0.35 * tuck);
        g.moveTo(0.8, s * 0.4);
        g.lineTo(kx * 0.9 + 0.4, ky * 0.9);
        g.lineTo(fx, fy);
      }
    g.stroke();
  }
  g.fillStyle = col("8,12,10", 0.97 * a);
  g.strokeStyle = col(INK, 0.72 * a);
  g.lineWidth = 0.5;
  g.beginPath();
  g.ellipse(-3.4, 0, 3.6, 2.8, 0, 0, Math.PI * 2);
  g.fill();
  g.stroke();
  g.beginPath();
  g.ellipse(1.1, 0, 2, 1.6, 0, 0, Math.PI * 2);
  g.fill();
  g.stroke();
  g.fillStyle = col(WARM, 0.5 * a);
  g.beginPath();
  g.ellipse(-3.9, -1, 1.2, 0.55, -0.3, 0, Math.PI * 2);
  g.fill();
  g.restore();
}
function sceneWeb() {
  const ZF = 0.1,
    ZN = 0.24,
    ZM = 0.44,
    ZB = 0.72,
    BL = 14;
  const DFR = 2.3,
    DF = 1.28,
    DN = 1.0,
    DM = 0.72,
    DB = 0.52,
    DW = 0.36,
    DS = 0.8;
  const r = rng(41),
    items = {},
    list = [],
    webs = [],
    hangs = [];

  const MOONS = { warm: "232,222,200", cool: "206,216,224" },
    LTS = {};
  let MOON = MOONS.cool,
    SPR_LT = null,
    IRI_ON = true;
  const moonSet = () => {
    const k = OPT.moonc === "warm" ? "warm" : "cool";
    MOON = MOONS[k];
    SPR_LT = LTS[k] || (LTS[k] = radial(MOON, GLOW));
  };
  moonSet();

  const soften = (cv, px) => {
    if (px < 0.6) return;
    const t2 = canvas(cv.width, cv.height),
      tq = t2.getContext("2d"),
      q = cv.getContext("2d");
    if ("filter" in tq) {
      tq.filter = `blur(${px.toFixed(1)}px)`;
      tq.drawImage(cv, 0, 0);
      tq.filter = "none";
    } else {
      const k = 1 / (1 + px * 0.45),
        sm = canvas(Math.max(2, Math.round(cv.width * k)), Math.max(2, Math.round(cv.height * k)));
      sm.getContext("2d").drawImage(cv, 0, 0, sm.width, sm.height);
      tq.imageSmoothingQuality = "high";
      tq.drawImage(sm, 0, 0, cv.width, cv.height);
    }
    q.setTransform(1, 0, 0, 1, 0, 0);
    q.clearRect(0, 0, cv.width, cv.height);
    q.drawImage(t2, 0, 0);
  };
  const iriOf = (w, lw) => {
    const R = w.R,
      ox = TILT.a * R * 0.55,
      oy = -TILT.e * R * 0.35 + R * 0.18,
      key = Math.round((ox / R) * 24) + "," + Math.round((oy / R) * 24) + "," + Math.round(lw * 8),
      C = w.iri;
    if (C && C.key === key) return C;
    const pad = R * 1.35,
      cs = 2,
      sz = Math.ceil(pad * 2 * cs),
      cv = C ? C.cv : canvas(sz, sz),
      cg = cv.getContext("2d");
    cg.setTransform(1, 0, 0, 1, 0, 0);
    cg.clearRect(0, 0, cv.width, cv.height);
    cg.setTransform(cs, 0, 0, cs, pad * cs, pad * cs);
    const gr = cg.createRadialGradient(ox, oy, R * 0.05, ox, oy, R * 1.25);
    IRIS.forEach(([cl, s0]) => gr.addColorStop(s0, cl));
    cg.strokeStyle = gr;
    cg.lineWidth = lw;
    cg.stroke(w.p);
    return (w.iri = { key, cv, pad });
  };
  const IRIS = (() => {
    const H = [
        "255,170,165",
        "255,215,160",
        "240,250,175",
        "175,250,200",
        "170,225,255",
        "185,180,255",
        "235,175,255",
      ],
      out = [["rgba(255,255,255,0)", 0]];
    for (let k = 0; k < 2; k++)
      H.forEach((h, j) =>
        out.push(["rgba(" + h + "," + (k ? 0.7 : 1) + ")", 0.12 + ((k * 7 + j) / 14) * 0.86]),
      );
    out.push(["rgba(230,130,255,0)", 1]);
    return out;
  })();

  const GL = {
    kind: "lancet",
    d: DW,
    rect: [116, 66, 68, 254],
    res: 1.3,
    floor: { d: DS, x: 150, y0: 428, y1: 472, wF: 50, wN: 150, sk: 0, ax: 52, ask: 40 },
    rayA: 0.13,
    volA: 0.065,
    glintN: 14,
    glintR: 1,
    winBlur: 1,
    reflY: 424,
    props: () => SED.map((o) => [o.x, SY + 10, 15 * o.z, 34]),
  };
  const patch = (x, y) => Math.sin(x * 0.19 + y * 0.07) * Math.sin(y * 0.17 - x * 0.11 + 1.3);

  function orbPath(p, ox, oy, R, rot, ry, segs = null) {
    const n = 11 + Math.floor(r() * 6),
      A = [],
      Ln = [],
      cs = Math.cos(rot),
      sn = Math.sin(rot);
    const T = (x, y) => [ox + x * cs - y * sn, oy + (x * sn + y * cs) * ry];
    for (let i = 0; i < n; i++) {
      A.push(((i + r() * 0.45) / n) * 6.283);
      Ln.push(R * (1.1 + r() * 0.7));
    }
    for (let i = 0; i < n; i++) {
      if (r() < 0.07) continue;
      const a = A[i],
        q0 = T(Math.cos(a) * R * 0.05, Math.sin(a) * R * 0.05),
        q1 = T(Math.cos(a) * Ln[i], Math.sin(a) * Ln[i]);
      p.moveTo(q0[0], q0[1]);
      p.lineTo(q1[0], q1[1]);
      if (segs)
        for (let j = 0; j < 4; j++) {
          const u0 = j / 4,
            u1 = (j + 1) / 4,
            a0 = mixP(q0, q1, u0),
            a1 = mixP(q0, q1, u1);
          segs.push({ k: "r", x1: a0[0], y1: a0[1], x2: a1[0], y2: a1[1], j: r() * 18 });
        }
    }
    for (let m = 0.14; m < 0.96; m += 0.045 + r() * 0.03) {
      for (let i = 0; i < n; i++) {
        if (r() < 0.14 + (m > 0.8 ? 0.2 : 0)) continue;
        const a1 = A[i],
          a2 = i === n - 1 ? A[0] + 6.283 : A[i + 1],
          r1 = R * m * (1 + (r() - 0.5) * 0.05),
          r2 = R * m * (1 + (r() - 0.5) * 0.05),
          am = (a1 + a2) / 2;
        const q1 = T(Math.cos(a1) * r1, Math.sin(a1) * r1),
          qc = T(Math.cos(am) * R * m * 0.92, Math.sin(am) * R * m * 0.92 + 1.5),
          q2 = T(Math.cos(a2) * r2, Math.sin(a2) * r2);
        p.moveTo(q1[0], q1[1]);
        p.quadraticCurveTo(qc[0], qc[1], q2[0], q2[1]);
        if (segs)
          segs.push({
            k: "s",
            x1: q1[0],
            y1: q1[1],
            cx: qc[0],
            cy: qc[1],
            x2: q2[0],
            y2: q2[1],
            j: r() * 18,
          });
      }
    }
    return T;
  }
  function messyPath(p, x0, y0, x1, y1, n) {
    const P = () => [lerp(x0, x1, r()), lerp(y0, y1, r() * r())];
    for (let i = 0; i < n; i++) {
      const a = r() < 0.5 ? [lerp(x0, x1, r()), y0] : [r() < 0.5 ? x0 : x1, lerp(y0, y1, r())],
        b = P(),
        sag = 5 + r() * 18;
      p.moveTo(a[0], a[1]);
      p.quadraticCurveTo((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + sag, b[0], b[1]);
    }
  }
  function orb(cx, cy, R, L, d, z, pid, rot = (r() - 0.5) * 0.9, ry = 0.66 + r() * 0.3) {
    const p = new Path2D(),
      segs = L === "W" ? null : [],
      T = orbPath(p, 0, 0, R, rot, ry, segs);
    for (const sg of segs || []) {
      const mx = sg.k === "r" ? (sg.x1 + sg.x2) / 2 : sg.cx,
        my = sg.k === "r" ? (sg.y1 + sg.y2) / 2 : sg.cy;
      sg.mx = mx;
      sg.my = my;
      sg.pn = patch(mx + cx * 0.3, my + cy * 0.3);
    }
    const w = {
      kind: "orb",
      cx,
      cy,
      R,
      L,
      d,
      z,
      pid,
      p,
      T,
      segs,
      ev: [],
      wob: new Wob(7 + r() * 3, 0.08),
      items: [],
      hl: 0,
    };
    webs.push(w);
    return w;
  }
  function messy(x0, y0, x1, y1, n, L, d, z) {
    const p = new Path2D();
    messyPath(p, x0, y0, x1, y1, n);
    const w = { kind: "messy", cx: 0, cy: 0, L, d, z, p, wob: new Wob(5, 0.1), items: [], hl: 0 };
    webs.push(w);
    return w;
  }

  function decor(L, d, z, orbs, mess, threads, box) {
    const p = new Path2D(),
      [x0, y0, x1, y1] = box;
    const DK = ["orb", "drunk", "sector", "tri", "sheet", "torn", "dome", "funnel", "zigV"];
    for (let i = 0; i < orbs; i++) {
      const G = genOf(DK[Math.floor(r() * DK.length)], 7 + r() * 18, 0.08 + r() * 0.2);
      p.addPath(G.p, new DOMMatrix([1, 0, 0, 1, lerp(x0, x1, r()), lerp(y0, y1, r())]));
    }
    for (const m of mess) messyPath(p, ...m);
    for (let i = 0; i < threads; i++) {
      const a = [lerp(x0, x1, r()), lerp(y0, y1 * 0.5, r())],
        b = [lerp(x0, x1, r()), lerp(y0, y1, r())];
      p.moveTo(a[0], a[1]);
      p.quadraticCurveTo((a[0] + b[0]) / 2, (a[1] + b[1]) / 2 + 10 + r() * 30, b[0], b[1]);
    }
    const w = {
      kind: "messy",
      cx: 0,
      cy: 0,
      L,
      d,
      z,
      p,
      wob: new Wob(4, 0.1),
      items: [],
      hl: 0,
      decor: 1,
      box: [x0 - 50, y0 - 40, x1 + 50, y1 + 70],
      cache: null,
    };
    webs.push(w);
    return w;
  }

  const qAt = (sg, t) => {
    if (sg.k === "r") return [lerp(sg.x1, sg.x2, t), lerp(sg.y1, sg.y2, t)];
    const w2 = 1 - t;
    return [
      w2 * w2 * sg.x1 + 2 * w2 * t * sg.cx + t * t * sg.x2,
      w2 * w2 * sg.y1 + 2 * w2 * t * sg.cy + t * t * sg.y2,
    ];
  };
  const addR = (p, segs, a, b2, sub = 1) => {
    p.moveTo(a[0], a[1]);
    p.lineTo(b2[0], b2[1]);
    for (let j = 0; j < sub; j++) {
      const u0 = j / sub,
        u1 = (j + 1) / sub,
        A = mixP(a, b2, u0),
        B2 = mixP(a, b2, u1);
      segs.push({ k: "r", x1: A[0], y1: A[1], x2: B2[0], y2: B2[1], j: r() * 18 });
    }
  };
  const addS = (p, segs, q1, qc, q2) => {
    p.moveTo(q1[0], q1[1]);
    p.quadraticCurveTo(qc[0], qc[1], q2[0], q2[1]);
    segs.push({ k: "s", x1: q1[0], y1: q1[1], cx: qc[0], cy: qc[1], x2: q2[0], y2: q2[1], j: r() * 18 });
  };

  const mkW = (R, amp, persp = null) => {
    const a1 = r() * 6.28,
      a2 = r() * 6.28,
      f1 = (1.1 + r() * 1.6) / R,
      f2 = (1.1 + r() * 1.6) / R,
      sh = (r() - 0.5) * amp * 2.2,
      sx = 1 + (r() - 0.5) * amp * 1.8;
    const A0 = (x, y) =>
      amp
        ? [
            x * sx + sh * y + amp * R * 0.55 * Math.sin(y * f1 + a1),
            y / sx + amp * R * 0.55 * Math.sin(x * f2 + a2),
          ]
        : [x, y];
    if (!persp) return A0;
    const [kx, ky] = persp;
    return (x, y) => {
      const q = A0(x, y),
        w2 = 1 + kx * q[0] + ky * q[1];
      return [q[0] / w2, q[1] / w2];
    };
  };

  function orbGen(R, o = {}) {
    const p = new Path2D(),
      segs = [],
      n = o.n || 12 + Math.floor(r() * 10),
      rot = o.rot != null ? o.rot : (r() - 0.5) * 1.4,
      ry = o.ry || 0.55 + r() * 0.42,
      cs = Math.cos(rot),
      sn = Math.sin(rot),
      W = o.W || ((x, y) => [x, y]);
    const T = (x, y) => W(x * cs - y * sn, (x * sn + y * cs) * ry),
      E = (a) => 1 + (o.ecc || 0) * Math.sin(a),
      A = [],
      Ln = [];
    for (let i = 0; i < n; i++) A.push(((i + (r() - 0.5) * (o.jit || 0.5)) / n) * 6.283);
    A.sort((a2, b2) => a2 - b2);

    const nv = o.nv || 5 + Math.floor(r() * 2),
      fa0 = r() * 6.283,
      fj = o.fj != null ? o.fj : 0.5,
      FP = [];
    for (let i = 0; i < nv; i++) {
      const a = fa0 + ((i + (r() - 0.5) * fj) / nv) * 6.283,
        d = R * E(a) * (1.1 + r() * 0.28 * fj);
      FP.push([Math.cos(a) * d, Math.sin(a) * d]);
    }
    const cr = (a2, b2) => a2[0] * b2[1] - a2[1] * b2[0],
      hitF = (a) => {
        const dv = [Math.cos(a), Math.sin(a)];
        let best = R * 1.15;
        for (let i = 0; i < nv; i++) {
          const P0 = FP[i],
            P1 = FP[(i + 1) % nv],
            e = [P1[0] - P0[0], P1[1] - P0[1]],
            den = cr(dv, e);
          if (Math.abs(den) < 1e-6) continue;
          const t2 = cr(P0, e) / den,
            s2 = cr(P0, dv) / den;
          if (t2 > 0 && s2 >= 0 && s2 <= 1) best = t2;
        }
        return best;
      };
    for (let i = 0; i < n; i++) Ln.push(hitF(A[i]));

    const pf = new Path2D(),
      pfF = new Path2D(),
      pf2 = new Path2D(),
      PF0 = new Path2D();
    for (let i = 0; i < nv; i++)
      if (!(o.sector && r() < 0.3)) {
        const a = T(...FP[i]),
          b2 = T(...FP[(i + 1) % nv]),
          L0 = Math.hypot(b2[0] - a[0], b2[1] - a[1]),
          qc = [(a[0] + b2[0]) / 2, (a[1] + b2[1]) / 2 + L0 * (0.025 + r() * 0.02)];
        addS(PF0, segs, a, qc, b2);
        pf.moveTo(a[0], a[1]);
        pf.quadraticCurveTo(qc[0], qc[1], b2[0], b2[1]);
        pfF.moveTo(a[0], a[1]);
        pfF.quadraticCurveTo(qc[0], qc[1], b2[0], b2[1]);
        const hs = Math.abs(Math.sin((i + 1) * 12.9898 + R * 0.37) * 43758.5453) % 1,
          q2 = [qc[0], (a[1] + b2[1]) / 2 + L0 * (0.05 + 0.025 * hs)],
          Q = (u) => {
            const m = 1 - u;
            return [
              m * m * a[0] + 2 * m * u * q2[0] + u * u * b2[0],
              m * m * a[1] + 2 * m * u * q2[1] + u * u * b2[1],
            ];
          };
        if (hs > 0.74 && L0 > 30) {
          const u0 = 0.38 + 0.2 * hs,
            u1 = u0 + 0.12;
          pf2.moveTo(a[0], a[1]);
          for (let k = 1; k <= 10; k++) {
            const P = Q((u0 * k) / 10);
            pf2.lineTo(P[0], P[1]);
          }
          {
            const E = Q(u0);
            pf2.quadraticCurveTo(E[0] + 2, E[1] + 6, E[0] + 1, E[1] + 11);
          }
          {
            const S = Q(u1);
            pf2.moveTo(S[0] - 1, S[1] + 9);
            pf2.quadraticCurveTo(S[0] - 2, S[1] + 4, S[0], S[1]);
            for (let k = 1; k <= 10; k++) {
              const P = Q(u1 + ((1 - u1) * k) / 10);
              pf2.lineTo(P[0], P[1]);
            }
          }
        } else {
          pf2.moveTo(a[0], a[1]);
          pf2.quadraticCurveTo(q2[0], q2[1], b2[0], b2[1]);
        }
      }
    const rag = r() * 6.28,
      inSec = (a, m = 0.5) =>
        o.sector &&
        (((a - o.sector[0] + Math.sin(m * 17 + rag) * 0.25 * Math.min(1, o.sector[1])) % 6.283) + 6.283) %
          6.283 <
          o.sector[1];
    const inHole = (x, y) => o.hole && Math.hypot(x - o.hole[0] * R, y - o.hole[1] * R) < o.hole[2] * R;
    for (let i = 0; i < n; i++) {
      const a = A[i];
      if (inSec(a) && i % 3) continue;
      const q0 = [Math.cos(a) * R * 0.04, Math.sin(a) * R * 0.04],
        q1 = [Math.cos(a) * Ln[i], Math.sin(a) * Ln[i]];
      for (let j = 0; j < 4; j++) {
        const u0 = j / 4,
          u1 = (j + 1) / 4,
          a0 = mixP(q0, q1, u0),
          a1 = mixP(q0, q1, u1);
        if (inHole((a0[0] + a1[0]) / 2, (a0[1] + a1[1]) / 2)) continue;
        addR(p, segs, T(...a0), T(...a1));
      }
    }
    const step = o.step || 0.042 + r() * 0.02,
      nz = o.irr ? 0.22 : 0.05;
    for (
      let m = 0.05;
      m < 0.96;
      m += m < 0.13 ? 0.018 : step * (o.irr ? 0.45 + r() * 1.4 : 0.85 + r() * 0.3)
    ) {
      for (let i = 0; i < n; i++) {
        const a1 = A[i],
          a2 = i === n - 1 ? A[0] + 6.283 : A[i + 1],
          am = (a1 + a2) / 2;
        if (inSec(am)) continue;
        if (inSec(am, m)) continue;
        if (r() < (o.dmg || 0.05) + (m > 0.82 ? 0.18 : 0)) continue;
        const L2i = i === n - 1 ? Ln[0] : Ln[i + 1],
          k1 = lerp(R * E(a1), Ln[i] * 0.9, m),
          k2 = lerp(R * E(a2), L2i * 0.9, m),
          r1 = k1 * m * (1 + (r() - 0.5) * nz),
          r2 = k2 * m * (1 + (r() - 0.5) * nz),
          rm = (k1 + k2) * 0.5 * m * 0.93;
        const q1 = [Math.cos(a1) * r1, Math.sin(a1) * r1],
          q2 = [Math.cos(a2) * r2, Math.sin(a2) * r2],
          qc = [Math.cos(am) * rm, Math.sin(am) * rm + 1.2];
        if (inHole(qc[0], qc[1])) continue;
        addS(p, segs, T(...q1), T(...qc), T(...q2));
      }
    }
    if (o.sector) {
      const ac = o.sector[0] + o.sector[1] / 2;
      addR(p, segs, T(0, 0), T(Math.cos(ac) * hitF(ac), Math.sin(ac) * hitF(ac)), 3);
    }
    if (o.hole)
      for (let i = 0; i < 3; i++) {
        const a = r() * 6.283,
          h0 = [o.hole[0] * R + Math.cos(a) * o.hole[2] * R, o.hole[1] * R + Math.sin(a) * o.hole[2] * R],
          dl = 8 + r() * 16;
        addS(
          p,
          segs,
          T(...h0),
          T(h0[0] + (r() - 0.5) * 8, h0[1] + dl * 0.6),
          T(h0[0] + (r() - 0.5) * 6, h0[1] + dl),
        );
      }
    if (o.zig === "v") {
      const pts = [];
      for (let y = -R * 0.7, s2 = 1; y < R * 0.72; y += R * 0.055, s2 = -s2)
        if (Math.abs(y) > R * 0.1) pts.push([s2 * R * 0.07, y]);
      for (let i = 1; i < pts.length; i++)
        if (pts[i][1] - pts[i - 1][1] < R * 0.1) addR(p, segs, T(...pts[i - 1]), T(...pts[i]));
    }
    if (o.zig === "x")
      for (const a of [0.75, 2.39, 3.89, 5.53]) {
        const ux = Math.cos(a),
          uy = Math.sin(a);
        let prev = null;
        for (let k = 0, d = R * 0.12; d < R * 0.62; k++, d += R * 0.05) {
          const s2 = k % 2 ? 1 : -1,
            q = [ux * d - uy * s2 * R * 0.05, uy * d + ux * s2 * R * 0.05];
          if (prev) addR(p, segs, T(...prev), T(...q));
          prev = q;
        }
      }
    if (o.droop)
      for (let k = 0; k < o.droop; k++) {
        const a = o.sector ? o.sector[0] + r() * o.sector[1] : r() * 6.283,
          rr = R * (0.45 + r() * 0.5),
          q0 = T(Math.cos(a) * rr, Math.sin(a) * rr),
          dl = R * (0.35 + r() * 0.8);
        addS(
          p,
          segs,
          q0,
          [q0[0] + (r() - 0.5) * 10, q0[1] + dl * 0.6],
          [q0[0] + (r() - 0.5) * 8, q0[1] + dl],
        );
      }
    return { p, segs, T, fv: FP.map((q) => T(...q)), pf, pfF, pf2 };
  }
  function triGen(R, W) {
    const p = new Path2D(),
      segs = [],
      rot = (r() - 0.5) * 1.2,
      cs = Math.cos(rot),
      sn = Math.sin(rot),
      T = (x, y) => W(x * cs - y * sn, x * sn + y * cs);
    const ap = [-R, 0],
      ang = [-0.34, -0.11, 0.12, 0.35],
      tip = ang.map((a) => [-R + Math.cos(a) * 2 * R, Math.sin(a) * 2 * R]);
    for (const q of tip) addR(p, segs, T(...ap), T(...q), 4);
    addR(p, segs, T(...ap), T(-R * 1.6, -R * 0.1), 2);
    for (let m = 0.22; m < 1; m += 0.07 + r() * 0.03)
      for (let i = 0; i < 3; i++) {
        if (r() < 0.06) continue;
        addR(p, segs, T(...mixP(ap, tip[i], m)), T(...mixP(ap, tip[i + 1], m)));
      }
    return { p, segs, T };
  }
  function sheetGen(R, W) {
    const p = new Path2D(),
      segs = [],
      P = [],
      rot = (r() - 0.5) * 0.5,
      cs = Math.cos(rot),
      sn = Math.sin(rot),
      T = (x, y) => W(x * cs - y * sn, x * sn + y * cs);
    for (let i = 0, N2 = clamp(Math.round(R * 2.2), 24, 110); i < N2; i++) {
      const a = r() * 6.283,
        d2 = Math.sqrt(r());
      P.push([Math.cos(a) * R * d2, Math.sin(a) * R * 0.45 * d2]);
    }
    for (const a of P) {
      const nb = P.map((b2) => [Math.hypot(b2[0] - a[0], b2[1] - a[1]), b2])
        .sort((x, y) => x[0] - y[0])
        .slice(1, 4);
      for (const [, b2] of nb)
        if (r() < 0.75) addS(p, segs, T(...a), T((a[0] + b2[0]) / 2, (a[1] + b2[1]) / 2 + 1.2), T(...b2));
    }
    for (let i = 0; i < 9; i++) {
      const a = P[Math.floor(r() * P.length)];
      addR(p, segs, T(...a), T(a[0] + (r() - 0.5) * R * 0.8, a[1] - R * (0.7 + r() * 0.6)), 2);
    }
    return { p, segs, T };
  }
  function tangleGen(R, W) {
    const p = new Path2D(),
      segs = [],
      P = [],
      T = W;
    for (let i = 0, N2 = clamp(Math.round(R * 1.2), 14, 40); i < N2; i++)
      P.push([(r() - 0.5) * 2 * R, (r() - 0.5) * 1.6 * R]);
    for (const a of P)
      for (let k = 0; k < 3; k++) {
        const b2 = P[Math.floor(r() * P.length)];
        const L0 = Math.hypot(b2[0] - a[0], b2[1] - a[1]);
        if (b2 !== a && L0 < R * 0.8)
          addS(p, segs, T(...a), T((a[0] + b2[0]) / 2, (a[1] + b2[1]) / 2 + L0 * 0.08), T(...b2));
      }
    for (let i = 0; i < 8; i++) {
      const a = P[Math.floor(r() * P.length)],
        dl = 10 + r() * 20;
      addS(
        p,
        segs,
        T(...a),
        T(a[0] + (r() - 0.5) * 10, a[1] + dl * 0.6),
        T(a[0] + (r() - 0.5) * 8, a[1] + dl),
      );
    }
    return { p, segs, T };
  }

  function funnelGen(R, W) {
    const p = new Path2D(),
      segs = [],
      P = [],
      side = r() < 0.5 ? -1 : 1,
      T = W,
      F = [side * R * 0.78, R * 0.12];
    for (let i = 0, N2 = clamp(Math.round(R * 2), 22, 90); i < N2; i++) {
      const a = r() * 6.283,
        d2 = Math.sqrt(r());
      P.push([Math.cos(a) * R * d2, Math.sin(a) * R * 0.42 * d2]);
    }
    for (const a of P) {
      const nb = P.map((b2) => [Math.hypot(b2[0] - a[0], b2[1] - a[1]), b2])
        .sort((x, y) => x[0] - y[0])
        .slice(1, 4);
      for (const [, b2] of nb)
        if (r() < 0.75) addS(p, segs, T(...a), T((a[0] + b2[0]) / 2, (a[1] + b2[1]) / 2 + 1.2), T(...b2));
    }
    for (let i = 0, N3 = clamp(Math.round(R * 0.6), 8, 26); i < N3; i++) {
      const a = P[Math.floor(r() * P.length)];
      addS(p, segs, T(...a), T((a[0] + F[0]) / 2, (a[1] + F[1]) / 2 + 3), T(...F));
    }
    for (let j = -1; j <= 1; j++) {
      const e = [F[0] + side * R * 0.55, F[1] + R * 0.32 + j * 2];
      addS(p, segs, T(F[0], F[1] + j * R * 0.09), T((F[0] + e[0]) / 2, (F[1] + e[1]) / 2 + j * 3), T(...e));
    }
    for (let i = 0; i < 6; i++) {
      const a = P[Math.floor(r() * P.length)];
      addR(p, segs, T(...a), T(a[0] + (r() - 0.5) * R * 0.6, a[1] - R * (0.6 + r() * 0.6)), 2);
    }
    return { p, segs, T };
  }

  function domeGen(R, W) {
    const p = new Path2D(),
      segs = [],
      T = W,
      P = [],
      U = [];
    for (let i = 0, N2 = clamp(Math.round(R * 2), 24, 100); i < N2; i++) {
      const a = r() * 6.283,
        d2 = Math.sqrt(r()),
        x = Math.cos(a) * R * d2,
        y = Math.sin(a) * R * 0.3 * d2 + R * 0.2 * (1 - d2 * d2);
      P.push([x, y]);
    }
    for (const a of P) {
      const nb = P.map((b2) => [Math.hypot(b2[0] - a[0], b2[1] - a[1]), b2])
        .sort((x, y) => x[0] - y[0])
        .slice(1, 4);
      for (const [, b2] of nb) if (r() < 0.75) addR(p, segs, T(...a), T(...b2));
    }
    for (let i = 0; i < 22; i++) U.push([(r() - 0.5) * 1.8 * R, -R * (0.25 + r() * 0.75)]);
    for (const a of U) {
      const b2 = r() < 0.5 ? U[Math.floor(r() * U.length)] : P[Math.floor(r() * P.length)];
      if (b2 !== a) addR(p, segs, T(...a), T(...b2), 2);
    }
    return { p, segs, T };
  }
  function genOf(type, R, amp = 0, o2 = {}) {
    const W = mkW(R, amp, o2.persp),
      D = o2.dense ? { n: 30 + Math.floor(r() * 8), step: 0.022 + r() * 0.006 } : {};
    switch (type) {
      case "tri":
        return triGen(R, W);
      case "sheet":
        return sheetGen(R, W);
      case "tangle":
        return tangleGen(R, W);
      case "funnel":
        return funnelGen(R, W);
      case "dome":
        return domeGen(R, W);
      case "sector":
        return orbGen(R, { ...D, W, sector: [r() * 6.28, 0.5 + r() * 0.3], ecc: r() * 0.3 });
      case "hole":
        return orbGen(R, {
          ...D,
          W,
          hole: [(r() - 0.5) * 0.8, (r() - 0.5) * 0.8, 0.28 + r() * 0.1],
          dmg: 0.1,
          ecc: r() * 0.3,
        });
      case "torn":
        return orbGen(R, {
          ...D,
          W,
          sector: [r() * 6.28, 2.2 + r() * 0.8],
          dmg: 0.28,
          droop: 4 + Math.floor(r() * 3),
          ecc: 0.2,
        });
      case "drunk":
        return orbGen(R, { ...D, W, jit: 1.7, irr: true, dmg: 0.12, ecc: (r() - 0.5) * 0.6 });
      case "ladder":
        return orbGen(R * 0.55, {
          W,
          ry: 2.1 + r() * 0.5,
          rot: (r() - 0.5) * 0.3,
          ecc: 0.5,
          step: 0.045,
          n: 10,
        });
      case "zigV":
        return orbGen(R, { ...D, W, zig: "v", ecc: 0.3, rot: (r() - 0.5) * 0.3 });
      case "zigX":
        return orbGen(R, { ...D, W, zig: "x", ecc: 0.15 });
      case "orbE":
        return orbGen(R, { ...D, W, ecc: 0.35 + r() * 0.2 });
      case "core":
        return orbGen(R, {
          W,
          n: 26,
          rot: -0.06,
          ry: 0.93,
          step: 0.034,
          dmg: 0.025,
          ecc: 0.12,
          nv: 6,
          fj: 0.4,
        });
      default:
        return orbGen(R, { ...D, W, ecc: r() * 0.25 });
    }
  }
  function webOf(type, cx, cy, R, L, d, z, pid, amp = 0, o2 = {}) {
    const G = genOf(type, R, amp, o2);
    for (const sg of G.segs) {
      const mx = sg.k === "r" ? (sg.x1 + sg.x2) / 2 : sg.cx,
        my = sg.k === "r" ? (sg.y1 + sg.y2) / 2 : sg.cy;
      sg.mx = mx;
      sg.my = my;
      sg.pn = patch(mx + cx * 0.3, my + cy * 0.3);
    }
    const w = {
      kind: "orb",
      type,
      cx,
      cy,
      R,
      L,
      d,
      z,
      pid,
      p: G.p,
      pf: G.pf || null,
      pfF: G.pfF || null,
      pf2: G.pf2 || null,
      T: G.T,
      segs: G.segs,
      fv: G.fv,
      aMul: { sheet: 0.6, funnel: 0.6, dome: 0.65, tangle: 0.6 }[type] || 1,
      ev: [],
      wob: new Wob(7 + r() * 3, 0.08),
      items: [],
      hl: 0,
      nb: [],
    };
    webs.push(w);
    return w;
  }

  const anchor = (w, pts) => {
    let ext = w.ext || 0;
    for (const [ax, ay] of pts) {
      const tx2 = ax - w.cx,
        ty2 = ay - w.cy,
        L0 = Math.hypot(tx2, ty2) || 1,
        ux = tx2 / L0,
        uy = ty2 / L0;
      let st = [ux * w.R * 0.9, uy * w.R * 0.9];
      if (w.fv)
        st = w.fv.reduce((b2, q) => (q[0] * ux + q[1] * uy > b2[0] * ux + b2[1] * uy ? q : b2), w.fv[0]);
      if (Math.hypot(tx2 - st[0], ty2 - st[1]) < 6) continue;
      addS(w.p, w.segs, st, [(st[0] + tx2) / 2, (st[1] + ty2) / 2 + L0 * 0.03], [tx2, ty2]);
      if (w.pf) {
        w.pf.moveTo(st[0], st[1]);
        w.pf.quadraticCurveTo((st[0] + tx2) / 2, (st[1] + ty2) / 2 + L0 * 0.03, tx2, ty2);
      }
      const sg = w.segs[w.segs.length - 1];
      sg.mx = sg.cx;
      sg.my = sg.cy;
      sg.pn = patch(sg.mx + w.cx * 0.3, sg.my + w.cy * 0.3);
      sg.anc = true;
      ext = Math.max(ext, L0);
    }
    w.ext = ext;
  };

  const ORBISH = new Set([
    "orb",
    "orbE",
    "hole",
    "sector",
    "core",
    "torn",
    "drunk",
    "ladder",
    "zigV",
    "zigX",
  ]);
  const onSeg = (w, n) => {
    const orbish = ORBISH.has(w.type);
    let pool = w.segs.filter(
      (sg) => !sg.anc && (!orbish || (sg.k === "s" && Math.hypot(sg.cx, sg.cy) > w.R * 0.2)),
    );
    if (!pool.length) pool = w.segs;
    const wt = pool.map((sg) => Math.hypot(sg.x2 - sg.x1, sg.y2 - sg.y1)),
      tot = wt.reduce((a2, b2) => a2 + b2, 0),
      out = [];

    for (let i = 0; i < n; i++) {
      let x = r() * tot,
        k = 0;
      while (k < pool.length - 1 && x > wt[k]) {
        x -= wt[k];
        k++;
      }
      out.push(qAt(pool[k], 0.2 + r() * 0.6));
    }
    return out;
  };

  decor(
    "W",
    DW,
    0.92,
    7,
    [
      [-110, 0, 20, 70, 12],
      [280, 0, 420, 70, 12],
      [-100, 380, 40, 446, 8],
      [260, 380, 400, 446, 8],
    ],
    10,
    [-120, 10, 420, 430],
  );

  const core = webOf("core", 150, 194, 60, "B", DB, ZB, "you");
  anchor(core, [
    [150, 70],
    [108, 150],
    [192, 150],
    [112, 300],
    [190, 296],
  ]);

  const FRAGS = [
    [-34, -20, 120, 0.15, 1.5],
    [326, -16, 128, 1.65, 3.0],
    [-40, 470, 96, -1.45, -0.25],
    [338, 486, 104, 3.3, 4.45],
  ].map(([x, y, R, a0, a1]) => {
    const lines = [],
      n = 4 + Math.floor(r() * 3),
      A = [];
    for (let i = 0; i < n; i++) A.push(lerp(a0, a1, (i + r() * 0.4) / (n - 1)));
    const L = (pts) => lines.push(pts),
      qpts = (p0, pc, p1, m) =>
        Array.from({ length: m + 1 }, (_, i) => {
          const u = i / m,
            w = 1 - u;
          return [0, 1].map((j) => w * w * p0[j] + 2 * w * u * pc[j] + u * u * p1[j]);
        });
    for (const a of A) {
      if (r() < 0.12) continue;
      const l = R * (0.7 + r() * 0.55),
        s0 = r() * 0.25,
        m = Math.ceil(l / 4);
      L(
        Array.from({ length: m + 1 }, (_, i) => {
          const rr = lerp(R * s0, l, i / m);
          return [x + Math.cos(a) * rr, y + Math.sin(a) * rr];
        }),
      );
    }
    for (let m = 0.22; m < 1.05; m += 0.085 + r() * 0.07)
      for (let i = 0; i < n - 1; i++) {
        if (r() < 0.3) continue;
        const r1 = R * m * (1 + (r() - 0.5) * 0.06),
          am = (A[i] + A[i + 1]) / 2;
        L(
          qpts(
            [x + Math.cos(A[i]) * r1, y + Math.sin(A[i]) * r1],
            [x + Math.cos(am) * r1 * 0.9, y + Math.sin(am) * r1 * 0.9 + 3],
            [x + Math.cos(A[i + 1]) * r1, y + Math.sin(A[i + 1]) * r1],
            10,
          ),
        );
      }
    for (let i = 0; i < 3; i++) {
      const a = lerp(a0, a1, r()),
        l = R * (0.6 + r() * 0.8);
      L(
        qpts(
          [x, y],
          [x + Math.cos(a) * l * 0.5, y + Math.sin(a) * l * 0.5 + 16],
          [x + Math.cos(a) * l, y + Math.sin(a) * l],
          16,
        ),
      );
    }
    for (let i = 0; i < 2; i++) {
      const a = lerp(a0, a1, r()),
        rr = R * (0.4 + r() * 0.5),
        p0 = [x + Math.cos(a) * rr, y + Math.sin(a) * rr],
        dl = 18 + r() * 40;
      L(qpts(p0, [p0[0] + (r() - 0.5) * 20, p0[1] + dl * 0.6], [p0[0] + (r() - 0.5) * 14, p0[1] + dl], 12));
    }
    const B = [new Path2D(), new Path2D(), new Path2D()],
      LX = 150,
      LY = 90;
    let x0 = 1e9,
      y0 = 1e9,
      x1 = -1e9,
      y1 = -1e9;
    for (const pts of lines) {
      let on = r() < 0.8,
        left = on ? 6 + r() * 26 : 2 + r() * 12;
      for (let i = 1; i < pts.length; i++) {
        const [ax, ay] = pts[i - 1],
          [bx, by] = pts[i],
          sl = Math.hypot(bx - ax, by - ay);
        left -= sl;
        if (left <= 0) {
          on = !on;
          left = on ? 6 + r() * 30 : 2 + r() * 14;
          continue;
        }
        if (!on) continue;
        const th = Math.atan2(by - ay, bx - ax),
          ph = Math.atan2(LY - ay, LX - ax),
          br = Math.pow(Math.abs(Math.sin(th - ph)), 3) * (0.6 + r() * 0.4),
          k = br > 0.62 ? 2 : br > 0.3 ? 1 : 0;
        B[k].moveTo(ax, ay);
        B[k].lineTo(bx, by);
        x0 = Math.min(x0, ax, bx);
        y0 = Math.min(y0, ay, by);
        x1 = Math.max(x1, ax, bx);
        y1 = Math.max(y1, ay, by);
      }
    }
    const pad = 14,
      soft = softBmp(
        x0 - pad,
        y0 - pad,
        x1 - x0 + pad * 2,
        y1 - y0 + pad * 2,
        0.6,
        (g) => {
          g.lineCap = "round";
          B.forEach((P, k) => {
            g.strokeStyle = col(MOON, [0.3, 0.55, 1][k]);
            g.lineWidth = [1.6, 2, 2.4][k];
            g.stroke(P);
          });
        },
        2,
        MOON,
        2,
      );
    return { B, soft, ph: r() * 6.28, wob: new Wob(3 + r() * 2, 0.12) };
  });

  [8, 70, 262].forEach((x, i) =>
    hangs.push({ x, y0: 20, y1: 150 + r() * 110, wob: new Wob(4 + r() * 2, 0.1), ph: r() * 6.28, cur: [] }),
  );
  const put = (m, host, loc, rad) => {
    const o = {
      id: m.id,
      m,
      host,
      loc,
      rad,
      text: m.text,
      pid: m.pid,
      age: m.age || 0,
      z: host.z,
      d: host.d,
      sx: 0,
      sy: 0,
      hide: 0,
      L: m.L,
      cat: r() < 0.14,
    };
    items[m.id] = o;
    list.push(o);
    host.items.push(o);
    return o;
  };

  onSeg(core, MEM.L3.length).forEach((q, i) => put(MEM.L3[i], core, q, i < 5 ? 1.75 : 1.35 + r() * 0.3));

  const PRI = { self: 0, close: 1, normal: 2, avoid: 3 },
    MW = {},
    BRIDGE = [],
    THREAD = [];
  const zOfD = (d) =>
    d <= DB
      ? ZB
      : d <= DM
        ? lerp(ZB, ZM, (d - DB) / (DM - DB))
        : lerp(ZM, ZN, clamp((d - DM) / (DN - DM), 0, 1.4));
  {
    const byP = {};
    for (const m of MEM.L2) (byP[m.pid] = byP[m.pid] || []).push(m);
    const ppl = PPL.filter((p) => byP[p.pid]).sort(
        (a2, b2) => PRI[a2.rel] - PRI[b2.rel] || byP[b2.pid].length - byP[a2.pid].length,
      ),
      mx = Math.max(...ppl.map((p) => byP[p.pid].length));
    const CLOSE = ["hole", "zigX", "drunk", "torn", "ladder"],
      NORM = [
        "funnel",
        "dome",
        "tri",
        "sheet",
        "drunk",
        "torn",
        "ladder",
        "funnel",
        "zigV",
        "sector",
        "tri",
        "hole",
      ];
    for (let i = NORM.length - 1; i > 0; i--) {
      const j2 = Math.floor(r() * (i + 1));
      [NORM[i], NORM[j2]] = [NORM[j2], NORM[i]];
    }
    const placed = [];
    const ok = (x, y, R, d) => {
      if (d > 0.6) {
        const ex = (x - 150) / (52 + R * 0.3),
          ey = (y - 196) / (70 + R * 0.3);
        if (ex * ex + ey * ey < 1) return false;
      }
      return placed.every((q) => Math.abs(q.d - d) > 0.1 || Math.hypot(q.x - x, q.y - y) > (q.R + R) * 0.55);
    };
    let ni = 0,
      ci = 0;
    ppl.forEach((p, i) => {
      const ms = byP[p.pid],
        giant = p.rel === "self";
      const type = giant
        ? "orbE"
        : p.rel === "close"
          ? CLOSE[ci++ % CLOSE.length]
          : p.rel === "avoid"
            ? "tangle"
            : NORM[ni++ % NORM.length];

      const R = giant ? 118 : (12 + 62 * Math.sqrt(ms.length / mx)) * (0.7 + r() * 0.6);

      const d = giant ? 0.6 : p.rel === "avoid" ? 0.62 + r() * 0.1 : 0.56 + r() * 0.52;
      let x, y;
      if (giant) {
        x = 150 + (r() - 0.5) * 20;
        y = 6 + r() * 14;
      } else {
        let best = null;
        for (let tries = 0; tries < 400 && !best; tries++) {
          const x2 = p.rel === "avoid" ? (r() < 0.5 ? -6 + r() * 50 : 256 + r() * 50) : -14 + r() * 328,
            y2 = p.rel === "avoid" ? 330 + r() * 100 : 20 + r() * 410;
          if (ok(x2, y2, R * (tries > 250 ? 0.7 : 1), d)) best = [x2, y2];
        }
        [x, y] = best || [r() * 300, 40 + r() * 380];
      }

      const persp =
        !giant && type !== "tangle" && r() < 0.5
          ? [((r() - 0.5) * 1.1) / R, ((r() - 0.5) * 0.9) / R]
          : giant
            ? [0, -0.35 / R]
            : null;
      const amp = type === "tangle" ? 0 : giant ? 0.05 : r() < 0.8 ? 0.12 + r() * 0.14 : 0.04;
      const w = webOf(type, x, y, R, "M", d, zOfD(d), p.pid, amp, { persp, dense: giant || R > 58 });
      MW[p.pid] = w;
      placed.push({ x, y, R, d });
      onSeg(w, ms.length).forEach((q, j) => put(ms[j], w, q, j < 6 ? 1.15 : 0.6 + r() * 0.3));
    });

    const DKs = [
      "orb",
      "drunk",
      "sector",
      "tri",
      "sheet",
      "torn",
      "dome",
      "funnel",
      "tangle",
      "zigV",
      "hole",
      "ladder",
      "sheet",
      "funnel",
    ];
    for (let i = 0; i < 26; i++) {
      const R = r() < 0.15 ? 60 + r() * 40 : 10 + r() * 34,
        d = 0.48 + r() * 0.7;
      let x = -20 + r() * 340,
        y = -20 + r() * 460;
      if (d > 0.6) {
        for (let k2 = 0; k2 < 20; k2++) {
          const ex = (x - 150) / (52 + R * 0.3),
            ey = (y - 196) / (70 + R * 0.3);
          if (ex * ex + ey * ey >= 1) break;
          x = -20 + r() * 340;
          y = -20 + r() * 460;
        }
      }
      const type = DKs[Math.floor(r() * DKs.length)],
        w = webOf(type, x, y, R, "X", d, zOfD(d), null, type === "tangle" ? 0 : 0.1 + r() * 0.18, {
          persp: r() < 0.5 ? [((r() - 0.5) * 1.1) / R, ((r() - 0.5) * 0.9) / R] : null,
          dense: R > 60,
        });
    }

    const MWs = Object.values(MW).concat(
      [core],
      webs.filter((w) => w.L === "X"),
    );
    const rim = (w, tx, ty) => {
      const dx = tx - w.cx,
        dy = ty - w.cy,
        L0 = Math.hypot(dx, dy) || 1;
      if (w.fv) {
        const ux = dx / L0,
          uy = dy / L0;
        return w.fv.reduce((b2, q) => (q[0] * ux + q[1] * uy > b2[0] * ux + b2[1] * uy ? q : b2), w.fv[0]);
      }
      return [(dx / L0) * w.R * 0.9, (dy / L0) * w.R * 0.9];
    };
    for (const a of MWs) {
      const near = MWs.filter((b2) => b2 !== a)
        .map((b2) => [Math.hypot(b2.cx - a.cx, b2.cy - a.cy) - b2.R - a.R + Math.abs(b2.d - a.d) * 120, b2])
        .sort((p1, p2) => p1[0] - p2[0])
        .slice(0, a === core ? 4 : 2 + (r() < 0.4 ? 1 : 0));
      for (const [, b2] of near) {
        if (BRIDGE.some((B) => (B.a === a && B.b === b2) || (B.a === b2 && B.b === a))) continue;
        const la = rim(a, b2.cx, b2.cy),
          lb = rim(b2, a.cx, a.cy),
          dist = Math.hypot(b2.cx - a.cx, b2.cy - a.cy);
        BRIDGE.push({ a, b: b2, la, lb, sag: 4 + r() * 10 + dist * 0.04 });
        a.nb.push({ w: b2, lx: la, dist });
        b2.nb.push({ w: a, lx: lb, dist });
      }
    }

    for (const w of Object.values(MW).concat(webs.filter((w2) => w2.L === "X"))) {
      const tgt = [
        [22, w.cy + (r() - 0.5) * w.R, DM],
        [278, w.cy + (r() - 0.5) * w.R, DM],
        [w.cx + (r() - 0.5) * 80, -30, 0.8 + r() * 0.3],
        [w.cx + (r() - 0.5) * 60, 440, DS],
      ]
        .sort((p1, p2) => Math.hypot(p1[0] - w.cx, p1[1] - w.cy) - Math.hypot(p2[0] - w.cx, p2[1] - w.cy))
        .slice(0, 1 + (r() < 0.5 ? 1 : 0));
      for (const P of tgt) THREAD.push({ a: w, la: rim(w, P[0], P[1]), P, sag: 3 + r() * 8 });
    }

    const AP = () => {
      const k2 = Math.floor(r() * 5);
      return k2 === 0
        ? [22, 40 + r() * 380, DM]
        : k2 === 1
          ? [278, 40 + r() * 380, DM]
          : k2 === 2
            ? [-20 + r() * 340, -40, 0.55 + r() * 0.75]
            : k2 === 3
              ? [-20 + r() * 340, 445, 0.8 + r() * 0.5]
              : [116 + (r() < 0.5 ? 0 : 68), 90 + r() * 220, DW];
    };
    for (let i = 0; i < 30; i++) {
      let P1 = AP(),
        P2 = AP();
      if (Math.hypot(P1[0] - P2[0], P1[1] - P2[1]) < 90) P2 = AP();
      THREAD.push({ P0: P1, P: P2, sag: 6 + r() * 30 });
    }
  }

  {
    const C0 = [core.cx, core.cy],
      CR = core.R + 28,
      segD = (a, b) => {
        const dx = b[0] - a[0],
          dy = b[1] - a[1],
          L2 = dx * dx + dy * dy || 1,
          u = clamp(((C0[0] - a[0]) * dx + (C0[1] - a[1]) * dy) / L2, 0, 1);
        return Math.hypot(a[0] + dx * u - C0[0], a[1] + dy * u - C0[1]);
      };
    let xi = 0;
    for (const w of webs)
      if (w.L === "X") {
        w.less = Math.hypot(w.cx - C0[0], w.cy - C0[1]) < w.R + CR || xi % 5 >= 3;
        xi++;
      }
    let ti = 0;
    for (const T of THREAD) {
      if (T.a) {
        T.less = !!T.a.less;
        continue;
      }
      T.less = segD(T.P0, T.P) < CR || ti % 3 !== 0;
      ti++;
    }
    const len = (B) => Math.hypot(B.b.cx + B.lb[0] - B.a.cx - B.la[0], B.b.cy + B.lb[1] - B.a.cy - B.la[1]);
    BRIDGE.filter((B) => B.a === core || B.b === core)
      .sort((p1, p2) => len(p1) - len(p2))
      .slice(2)
      .forEach((B) => {
        B.less = true;
      });
    for (const B of BRIDGE) if (B.a.less || B.b.less) B.less = true;
  }
  const LESS = () => OPT.webl !== "old";

  function shroud(A, B, sag, rows, d) {
    const p = new Path2D(),
      bot = [];
    let x0 = 1e9,
      y0 = 1e9,
      x1 = -1e9,
      y1 = -1e9,
      prev = null;
    const ext = (x, y) => {
      x0 = Math.min(x0, x);
      y0 = Math.min(y0, y);
      x1 = Math.max(x1, x);
      y1 = Math.max(y1, y);
    };
    for (let k = 0; k < rows; k++) {
      const sk = sag * (0.2 + (0.8 * k) / (rows - 1)) * (0.85 + r() * 0.3),
        pts = [];
      for (let i = 0; i <= 18; i++) {
        const u = i / 18,
          x = lerp(A[0], B[0], u) + (r() - 0.5) * 2,
          y = lerp(A[1], B[1], u) + sk * 4 * u * (1 - u) + (r() - 0.5) * 2;
        pts.push([x, y]);
        ext(x, y);
      }
      for (let i = 1; i < pts.length; i++) {
        if (r() < 0.1 + k * 0.012) continue;
        p.moveTo(...pts[i - 1]);
        p.lineTo(...pts[i]);
      }
      if (prev)
        for (let m = 0; m < 9; m++) {
          const i = 1 + Math.floor(r() * 16),
            q = prev[i],
            q2 = pts[Math.min(18, Math.max(0, i + Math.floor((r() - 0.5) * 3)))];
          p.moveTo(...q);
          p.lineTo(...q2);
        }
      prev = pts;
      if (k === rows - 1) bot.push(...pts);
    }
    for (let m = 0; m < 14; m++) {
      const q = bot[1 + Math.floor(r() * 16)],
        dl = 6 + r() * 34;
      p.moveTo(...q);
      p.quadraticCurveTo(q[0] + (r() - 0.5) * 8, q[1] + dl * 0.6, q[0] + (r() - 0.5) * 6, q[1] + dl);
      ext(q[0], q[1] + dl);
    }
    const w = {
      kind: "messy",
      cx: 0,
      cy: 0,
      L: "SH",
      d,
      z: zOfD(d),
      p,
      wob: new Wob(4, 0.1),
      items: [],
      hl: 0,
      decor: 1,
      aMul: 1.5,
      box: [x0 - 10, y0 - 10, x1 + 10, y1 + 10],
      cache: null,
    };
    webs.push(w);
    return w;
  }
  shroud([4, 38], [120, -26], 92, 18, 0.74);
  shroud([182, -26], [296, 38], 80, 16, 0.7);
  shroud([186, -40], [340, 70], 62, 12, 1.12);
  shroud([-40, 120], [24, 30], 70, 10, 1.05);
  shroud([-30, 210], [40, 150], 64, 11, 0.9);
  shroud([262, 160], [334, 214], 60, 10, 0.86);
  shroud([-20, 330], [60, 300], 40, 8, 0.66);
  shroud([244, 300], [320, 330], 44, 8, 0.64);

  const LINES = [];

  {
    const mkL = (p0, p1, sag) => {
      const len = Math.hypot(p1[0] - p0[0], p1[1] - p0[1]),
        mid = [(p0[0] + p1[0]) / 2, (p0[1] + p1[1]) / 2 + sag];
      const dd = p0[1] > 300 ? 0.64 + r() * 0.22 : 0.6 + r() * 0.2;
      LINES.push({
        p0,
        p1,
        c: mid,
        len,
        L: "N",
        d: dd,
        z: zOfD(dd),
        items: [],
        t0: -9,
        amp: 0,
        kind: "line",
        i: LINES.length,
        cx: mid[0],
        cy: mid[1] - sag / 2,
        R: len / 2,
      });
    };

    [
      [22, 324, 150, 346, 26],
      [120, 336, 278, 318, 30],
      [22, 356, 176, 372, 22],
      [150, 376, 278, 350, 26],
      [22, 384, 116, 402, 18],
      [96, 392, 236, 410, 32],
      [206, 404, 278, 380, 16],
      [22, 418, 166, 428, 24],
      [144, 424, 278, 414, 28],
      [60, 436, 240, 438, 14],
    ].forEach(([x0, y0, x1, y1, sg]) => {
      const ym = (y0 + y1) / 2;
      mkL(
        [x0 + r() * 4, lerp(ym, y0, 0.3) + r() * 3],
        [x1 - r() * 4, lerp(ym, y1, 0.3) + r() * 3],
        sg * 0.45 + r() * 4,
      );
    });

    for (let side = 0; side < 2; side++)
      for (let i = 0; i < 6; i++) {
        const X = (x) => (side ? 300 - x : x),
          y0 = 70 + i * 40 + r() * 22;
        mkL([X(22), y0], [X(88 + r() * 26), y0 + (r() - 0.3) * 60], 6 + r() * 14);
      }
    LINES.sort((a2, b2) => Math.hypot(a2.cx - 150, a2.cy - 446) - Math.hypot(b2.cx - 150, b2.cy - 446));
    LINES.forEach((L, i) => (L.i = i));
    const tot = LINES.reduce((s2, L) => s2 + L.len, 0);
    let mi = 0,
      acc = 0;
    LINES.forEach((L) => {
      acc += L.len;
      const until = Math.round((acc / tot) * MEM.L1.length),
        n = until - mi;
      for (let j = 0; j < n; j++, mi++) {
        const u = 1 - (j + 0.5 + (r() - 0.5) * 0.6) / n,
          m = MEM.L1[mi];
        put(
          m,
          L,
          [clamp(u, 0.02, 0.98), (r() - 0.5) * 0.8],
          (0.7 + r() * 0.5) * (1.15 - 0.55 * (m.age || 0)),
        );
      }
    });
  }
  const lineAt = (L, u, now = NOW) => {
    const w2 = 1 - u,
      x = w2 * w2 * L.p0[0] + 2 * w2 * u * L.c[0] + u * u * L.p1[0],
      y = w2 * w2 * L.p0[1] + 2 * w2 * u * L.c[1] + u * u * L.p1[1];
    const age = now - L.t0,
      pl = age < 3 ? L.amp * 0.6 * Math.exp(-age * 3.6) * Math.sin(age * 13) * Math.sin(Math.PI * u) : 0;
    return [x, y + pl];
  };
  const pluck = (L, amp) => {
    L.t0 = NOW;
    L.amp = amp;
  };
  const lineU = (L, sx, sy, c) => {
    let bu = 0.5,
      bd = 1e9;
    for (let u = 0; u <= 1.0001; u += 0.02) {
      const q0 = lineAt(L, u),
        q = c.P(L.d, q0[0], q0[1]),
        d = Math.hypot(q[0] - sx, q[1] - sy);
      if (d < bd) {
        bd = d;
        bu = u;
      }
    }
    return bu;
  };
  for (const id of ["L2:" + FOUND2, "L2:" + N_REPL, "L2:" + N_VETO]) if (items[id]) items[id].live = true;

  let SHAFT = null;

  let DSP = null;
  const darkSpider = (im) => {
    if (DSP && DSP.src === im) return DSP.cv;
    const w = im.naturalWidth || im.width,
      h = im.naturalHeight || im.height;
    if (!w) return im;
    const cv = canvas(w, h),
      q = cv.getContext("2d");
    if ("filter" in q) q.filter = "brightness(.42) saturate(.35)";
    q.drawImage(im, 0, 0);
    DSP = { src: im, cv };
    return cv;
  };
  const SED = [
    { x: 58, y: 446, z: 1.26 },
    { x: 104, y: 441, z: 1.3 },
    { x: 151, y: 431, z: 1.22 },
    { x: 198, y: 445, z: 1.3 },
    { x: 244, y: 447, z: 1.24 },
  ];
  const SX = SED.map((o) => o.x),
    SY = 438,
    SYI = (i) => SED[i].y,
    PY = SY + 6,
    ZL = zOfD(0.76);
  const SPOS = [null, null, null, null, null],
    CRAWL = [0, 0, 0, 0, 0];
  let CS = null;
  const coc = (i) => sedTile(1, i) || (CS || (CS = [0, 1, 2, 3, 4].map(cocoonSprite)))[i];
  const cocTop = (i, o) => {
      const T = coc(i);
      return T.img ? o.y - T.oy * o.z + 2 : o.y - (COCOON[i].h + 46) * o.z + 6 * o.z;
    },
    cocBody = (i, o) => (coc(i).img ? (COC_Y0 + COC_H[i]) * SED_K * o.z : (COCOON[i].h + 6) * o.z);
  items["S:0"] = {
    id: "S:0",
    L: "S",
    pid: "you",
    sx: 0,
    sy: 0,
    text: DEMO ? "梦：院子里的柿子树（不浮上来）" : "",
    wx: SX[0],
    wy: SY - 4,
    d: DS,
  };
  const spread = new Spread(MEM.links),
    focus = new Sp(ZB, 2.6, 0.62);
  let NOW = 0;

  const shake = (w, lx, ly, amp, la = Math.min(1, amp), gen = 0) => {
    if (!w) return;
    if (w.kind === "line") {
      pluck(w, Math.min(5, amp * 2.2));
      w.lit = Math.max(w.lit || 0, la);
      w.lt = NOW;
      w.litU = lx >= 0 && lx <= 1 ? lx : null;
      return;
    }
    if (gen < 2 && amp > 0.3 && w.nb)
      for (const nb of w.nb)
        sched.push({
          w: nb.w,
          at: NOW + 0.16 + nb.dist / 520,
          x: 0,
          y: 0,
          amp: amp * 0.42,
          la: la * 0.5,
          gen: gen + 1,
        });
  };
  spread.on = (id, amt, from) => {
    const it = items[id];
    if (!it || !it.host) return;
    if (!CALMING) shake(it.host, it.loc[0], it.loc[1], amt * 2.2, amt);
    if (from) dingFor(id, it.sx, it.age || 0, 0.03 * amt);
  };
  spread.dist = (a, b) => {
    const A = items[a],
      B = items[b];
    return A && B ? Math.hypot(A.sx - B.sx, A.sy - B.sy) : 120;
  };
  spread.carry = (id) => {
    const it = items[id];
    return it && it.L === "L1" ? 1 - 0.5 * (it.age || 0) : 1;
  };
  const VR = 150,
    VS = 58;
  const evAt = (w, x, y, kind, pn = 0) => {
    let d = 0,
      lit = 0;
    if (!w.ev) return [0, 0];
    for (const e of w.ev) {
      const age = NOW - e.t0;
      if (age > 3.6) continue;
      const v = kind === "s" ? VS : VR,
        dist = Math.hypot(x - e.x, y - e.y),
        s = v * age - dist;
      if (s > -4) {
        const since = Math.max(0, s) / v;
        d += e.amp * 0.5 * Math.exp(-since * 4.2) * Math.sin(since * 16);
        const band = Math.exp(-(s / 14) * (s / 14)) * (1 - seg(age, 0.5, 1.6)) * 0.75,
          res =
            Math.exp(-dist / (w.R ? w.R * 0.42 : 30)) *
            seg(s - 16 * (pn + 1), 0, 30) *
            (1 - seg(age, 1.4, 3.5));
        lit = Math.max(lit, e.la * Math.max(band, res));
      }
    }
    return [d, lit];
  };
  const nearestWeb = (sx, sy, c) => {
    let best = null,
      bd = 1e9;
    for (const w of webs) {
      if (!w.ev || w.L === "W" || (w.less && LESS())) continue;
      const q = c.P(w.d, w.cx, w.cy),
        d = Math.hypot(q[0] - sx, q[1] - sy) / (w.R * c.s(w.d));
      if (d < 1.1 && d < bd) {
        bd = d;
        best = w;
      }
    }
    for (const L of LINES) {
      if (c.vis(L.d) < 0.3) continue;
      for (let u = 0; u <= 1; u += 0.1) {
        const q0 = lineAt(L, u),
          q = c.P(L.d, q0[0], q0[1]),
          d = Math.hypot(q[0] - sx, q[1] - sy) / 12;
        if (d < 1 && d < bd) {
          bd = d;
          best = L;
        }
      }
    }
    return best;
  };

  const DUSTS = makeDust(200, 4141, DB - 0.06, DF + 0.3);
  let prevK = 0,
    ripples = [],
    extra = { old: 0, veto: 0, dream: 0, arch: 0 };
  const at = (pts, u) => {
    const f = clamp(u, 0, 1) * (pts.length - 1),
      i = Math.min(pts.length - 2, Math.floor(f));
    return mixP(pts[i], pts[i + 1], f - i);
  };
  const blur = (z) => BL * Math.abs(z - focus.v);
  const wpos = (it, t) => {
    const h = it.host;
    if (h.kind === "line") {
      const q = lineAt(h, it.loc[0]);
      return [q[0], q[1] + it.loc[1]];
    }
    const [d] = evAt(h, it.loc[0], it.loc[1], "r");
    return [h.cx + it.loc[0], h.cy + it.loc[1] + d + Math.sin(t * 0.8 + h.cx) * 0.6];
  };
  const nearest = (sx, sy, R = 22) => {
    let best = null,
      bd = R;
    for (const it of list) {
      if (it.hide > 0.5 || it.vf < 0.3) continue;
      const d = Math.hypot(it.sx - sx, it.sy - sy) - (it.L === "L3" ? 7 : 0);
      if (d < bd) {
        bd = d;
        best = it;
      }
    }
    return best;
  };
  const lab = (it) => (VIS[it.pid] === "name" && it.pid !== "you" ? PBY[it.pid].name + " · " : "") + it.text;

  let NC = null;
  function nearCache(b, light, skip) {
    const key = Math.round(b * 2) + "|" + Math.round(light * 10) + "|" + VISV + "|" + skip;
    if (NC && NC.key === key) return NC;
    const x0 = -40,
      y0 = 20,
      x1 = 340,
      y1 = 470,
      cs = b < 1.5 ? 2 : b < 5 ? 1.2 : 0.8,
      cv = NC && NC.cs === cs ? NC.cv : canvas(Math.ceil((x1 - x0) * cs), Math.ceil((y1 - y0) * cs)),
      g = cv.getContext("2d");
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    g.setTransform(cs, 0, 0, cs, -x0 * cs, -y0 * cs);
    const sv = { ex: CUR.ex, ey: CUR.ey, ez: CUR.ez };
    Object.assign(CUR, { ex: CX, ey: CY, ez: 1 });
    for (const L of LINES) {
      if (skip.includes("|" + L.i + "|")) continue;
      drawLine(g, L, b, 1, 0, true);
    }
    Object.assign(CUR, sv);
    return (NC = { key, cv, cs, x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
  }

  function lineCache(L, b, light) {
    const key = Math.round(b * 2) + "|" + Math.round(light * 10) + "|" + VISV;
    if (L.mc && L.mc.key === key) return L.mc;
    const xs = [L.p0[0], L.p1[0], L.c[0]],
      ys = [L.p0[1], L.p1[1], L.c[1]],
      x0 = Math.min(...xs) - 10,
      y0 = Math.min(...ys) - 10,
      x1 = Math.max(...xs) + 10,
      y1 = Math.max(...ys) + 10,
      cs = b < 1.5 ? 2 : b < 5 ? 1.3 : 0.9;
    const cv =
        L.mc && L.mc.cs === cs ? L.mc.cv : canvas(Math.ceil((x1 - x0) * cs), Math.ceil((y1 - y0) * cs)),
      g = cv.getContext("2d");
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.clearRect(0, 0, cv.width, cv.height);
    g.setTransform(cs, 0, 0, cs, -x0 * cs, -y0 * cs);
    const sv = { ex: CUR.ex, ey: CUR.ey, ez: CUR.ez };
    Object.assign(CUR, { ex: CX, ey: CY, ez: 1 });
    drawLine(g, L, b, 1, 0, true);
    Object.assign(CUR, sv);
    return (L.mc = { key, cv, cs, x: x0, y: y0, w: x1 - x0, h: y1 - y0 });
  }

  const segPath = (g, L, u0, u1, cacheMode) => {
    g.beginPath();
    for (let u = u0, f = 1; u <= u1 + 1e-6; u += 0.025, f = 0) {
      const q = cacheMode ? lineAt(L, u, -99) : lineAt(L, u);
      f ? g.moveTo(q[0], q[1]) : g.lineTo(q[0], q[1]);
    }
  };
  function lineGlow(g, L, b, A, hi, hu) {
    g.globalCompositeOperation = "lighter";
    g.lineWidth = 0.6 + b * 0.08;
    if (hu == null) {
      segPath(g, L, 0, 1, false);
      g.strokeStyle = col(WARM, 0.3 * hi * A);
      g.stroke();
    } else
      for (const [w, a] of [
        [0.16, 0.14],
        [0.08, 0.3],
      ]) {
        segPath(g, L, Math.max(0, hu - w), Math.min(1, hu + w), false);
        g.strokeStyle = col(WARM, a * hi * A);
        g.stroke();
      }
    g.globalCompositeOperation = "source-over";
  }
  function drawLine(g, L, b, A, hi, cacheMode, hu = null) {
    const la = clamp(1.4 / (1 + b * 0.3), 0.1, 1);
    segPath(g, L, 0, 1, cacheMode);

    const lite = 1 - 0.4 * clamp(1 - hi * 2, 0, 1),
      gap = hi > 0.3 ? 0 : 3.6 / L.len,
      rs = hi > 0.3 ? 1 : 0.78;
    let lastU = -9;
    g.strokeStyle = col(INK, 0.18 * la * (b > 2 ? 0.8 : 1) * A);
    g.lineWidth = 0.4 + b * 0.045;
    g.stroke();
    if (hi > 0.01) lineGlow(g, L, b, A, hi, hu);
    for (const it of L.items) {
      if (b > 2 && !it.cat) continue;
      if (!it.cat && gap && Math.abs(it.loc[0] - lastU) < gap) continue;
      lastU = it.loc[0];
      const q = cacheMode ? lineAt(L, it.loc[0], -99) : lineAt(L, it.loc[0]),
        hid = hidden(it.pid),
        a =
          (0.56 - 0.24 * it.age) *
          (it.cat ? 1.3 : 1) *
          (hid ? 0.35 : 1) *
          (b > 2 ? 0.15 : 1) *
          A *
          (it.cat ? 1 : lite),
        wu = hu == null ? 1 : Math.exp(-Math.pow((it.loc[0] - hu) / 0.07, 2));
      gem(
        g,
        "drop",
        q[0],
        q[1] + it.loc[1],
        it.rad * (1 - 0.22 * clamp(b / 3, 0, 1)) * (it.cat ? 1 : rs),
        b,
        a + hi * 0.25 * wu,
        "drops",
      );
    }
  }
  let lastBrush = 0,
    sched = [];
  return {
    bg: "#060908",
    frame: { d: DM, x0: -30, x1: 330, y0: -20, y1: 480, y1S: 700 },
    dbg: () => ({ spread, items, webs, FRAGS, LINES, list, SPOS, CRAWL, dust: DUSTS }),
    reset() {
      spread.clear();
      ripples = [];
      prevK = 0;
      sched = [];
    },
    view(m, k, t) {
      if (m === "say") {
        const p = hold(k, 0.6, 1.6, 8.4, 9.3);
        return {
          x: lerp(CX, 128, p),
          y: lerp(262, 246, p),
          z: 1 + 0.06 * p,
          sx: lerp(CX, 128, p),
          sy: 220,
          rx: 150,
          ry: 220,
          fog: 0.6,
        };
      }
      if (m === "night") {
        const p = hold(k, 5.2, 6.2, 8.2, 9.2);
        return {
          x: CX + Math.sin(t * 0.09) * 8 - 18 * p,
          y: 260,
          z: 1.02,
          sx: CX,
          sy: 236,
          rx: 150,
          ry: 222,
          fog: 0.64,
        };
      }
      return {
        x: CX + drift(t, 16),
        y: 260 + drift(t, 4, 2),
        z: 1.02,
        sx: CX,
        sy: 206,
        rx: 124,
        ry: 176,
        fog: 0.64,
      };
    },

    sedOrd: [0, 1, 2, 3, 4],
    sedPt: (i) => [DS, SED[i].x, SED[i].y],
    sedMid: 150,
    prismFloor: [DS, SY + 4],
    glass: GL,

    poke(sx, sy, card) {
      let bi = -1,
        bd = 1e9;
      SPOS.forEach((q, i) => {
        if (!q) return;
        const d = Math.hypot(q[0] - sx, q[1] - sy);
        if (d < q[2] && d < bd) {
          bd = d;
          bi = i;
        }
      });
      if (bi < 0) return false;
      if (bd > SPOS[bi][2] * 0.35 && card.sc.sedHit(sx, sy, card) >= 0) return false;
      if (!CRAWL[bi]) CRAWL[bi] = NOW;
      if (AU.on) ding(880 + bi * 40, 0.5, 0.025, ((sx - CX) / CX) * 0.6, 3000);
      return true;
    },
    locate(id, card) {
      const it = items[id];
      if (!it || !Number.isFinite(it.wx) || !Number.isFinite(it.wy)) return;
      const z = zOf(0.32),
        [x, y] = aim(it.d || DM, it.wx, it.wy);
      spread.fire(id, 1, card.t);
      card.user = card.clampU({ x, y, z, rx: 145 / z, ry: 208 / z, f: it.z });
      card.popIt(it);
    },
    focusFor(sel, card) {
      const at2 = (D, d, x, y, f) => {
        const z = zOf(D),
          [cx, cy] = aim(d, x, y);
        return { x: cx, y: cy, z, rx: 165 / z, ry: 250 / z, f };
      };
      if (sel.k === "L3") {
        shake(core, 0, 0, 0.5, 1);
        return at2(0.74, DB, 150, 196, ZB);
      }
      if (sel.k === "L2") {
        for (const w of Object.values(MW))
          sched.push({
            w,
            at: NOW + 0.15 + Math.hypot(w.cx - 150, w.cy - 230) / 300,
            x: 0,
            y: 0,
            amp: 0.5,
            la: 0.85,
            gen: 2,
          });
        return at2(0.36, DM, 150, 230, ZM);
      }
      if (sel.k === "L1") return at2(0.2, 0.76, 150, 372, ZL);

      if (sel.k === "S") {
        const i = sel.box ? SEDBOX.findIndex((r2) => r2[0] === sel.box) : -1;
        return i >= 0
          ? sedAim(DS, SED[i].x, SED[i].y, SED_Z)
          : OPT.sedcam === "sink"
            ? sedAim(DS, 150, 444, 1.34, ZM, 418)
            : null;
      }
      if (sel.k === "P") {
        const w = MW[sel.pid];
        if (w) {
          sched.push({ w, at: NOW + 0.2, x: 0, y: 0, amp: 0.7, la: 1, gen: 2 });
          return at2(0.5, w.d, w.cx, w.cy, w.z);
        }
        return at2(0.18, DN, 150, 330, ZN);
      }
      return null;
    },

    down(sx, sy, card) {
      return nearest(sx, sy, 24);
    },
    move(sx, sy, dx, dy, card, pressed) {
      if (NOW - lastBrush < 0.1) return;
      const c = card.c;
      for (const f of FRAGS) f.wob.kick(clamp(dx, -10, 10) * (pressed ? 0.5 : 0.2));
      for (const h of hangs) {
        const q = c.P(DF, h.x, (h.y0 + h.y1) / 2);
        if (Math.abs(q[0] - sx) < 26) h.wob.kick(clamp(dx, -10, 10) * (pressed ? 0.45 : 0.2));
      }
      const w = nearestWeb(sx, sy, c);
      if (w && pressed) {
        const q = c.P(w.d, w.cx, w.cy),
          z = c.s(w.d);
        if (w.kind === "line") shake(w, lineU(w, sx, sy, c), 0, 0.6, 0.2);
        else shake(w, (sx - q[0]) / z, (sy - q[1]) / z, 0.6, 0.2);
      }
      lastBrush = NOW;
    },
    hold(press, n, card) {
      const it = card.pressIt;
      if (!it) return;
      spread.fire(it.id, 0.9 + 0.25 * n, card.t, null, 0.12);
      card.popIt(it);
      dingFor(it.id, it.sx, it.age || 0, 0.05);
    },
    sedThumb(i, g, w, h) {
      const S = coc(i);
      g.clearRect(0, 0, w, h);
      glow(g, w / 2, h * 0.55, w * 0.4, 0.16, SED_GLOW[i]);
      putSed(g, S, w / 2, h * 0.97, S.img ? 2.45 : 1.6);
    },

    sedHit(sx, sy, card) {
      const c = card.c;
      if (c.vis(DS) < (card.sel && card.sel.k === "S" ? 0.03 : 0.3)) return -1;
      const k = c.s(DS);
      let bi = -1,
        bd = 1e9;
      SED.forEach((o, i) => {
        const hb = cocBody(i, o),
          p = c.P(DS, o.x, o.y),
          top = c.P(DS, o.x, o.y - hb)[1],
          dx = Math.abs(p[0] - sx);
        if (dx < 23 * k && sy > top - 10 * k && sy < p[1] + 18 * k && dx < bd) {
          bd = dx;
          bi = i;
        }
      });
      return bi;
    },

    probe(sx, sy, card) {
      const it = nearest(sx, sy, card.user ? 16 : 22);
      if (it) return { k: "item", id: it.id, L: it.L };
      const w = nearestWeb(sx, sy, card.c);
      return w ? { k: "web", id: w.kind + ":" + (w.L || "") } : null;
    },
    tap(wx, wy, sx, sy, card) {
      const best = nearest(sx, sy, card.user ? 16 : 22),
        c = card.c;
      if (best) {
        spread.fire(best.id, 1, card.t);
        card.popIt(best);
        dingFor(best.id, best.sx, best.age || 0);
        const z = zOf(0.3),
          [cx, cy] = aim(best.d, best.wx, best.wy);
        return { x: cx, y: cy, z, rx: 140 / z, ry: 190 / z, f: best.z };
      }
      const w = nearestWeb(sx, sy, c);
      if (w) {
        const q = c.P(w.d, w.cx, w.cy),
          z = c.s(w.d);
        if (w.kind === "line") shake(w, lineU(w, sx, sy, c), 0, 1.4);
        else shake(w, (sx - q[0]) / z, (sy - q[1]) / z, 1.4);
        ding(420, 1.1, 0.04, ((sx - CX) / CX) * 0.6);
      }
      return undefined;
    },
    draw(c) {
      const { g, k, t, dt, mode } = c,
        say = mode === "say",
        night = mode === "night",
        now = c.card.t,
        card = c.card;
      moonSet();
      const cross = (T) => prevK < T && k >= T;
      if (k < prevK) {
        prevK = -1;
        extra = { old: 0, veto: 0, dream: 0, arch: 0 };
      }
      const nt = night ? hold(k, 0, 1.2, 13.8, 15) : 0,
        u = card.user;
      focus.t =
        u && u.f != null
          ? u.f
          : say
            ? k < 2.4
              ? ZB
              : k < 3.8
                ? ZM
                : k < 5.9
                  ? ZL
                  : ZB
            : night
              ? k < 5.6
                ? ZB
                : k < 8.6
                  ? ZM
                  : k < 10.6
                    ? ZL
                    : k < 12.8
                      ? ZM
                      : ZB
              : ZB;
      NOW = now;
      FX.begin(card, now);
      focus.step(dt);
      spread.step(dt, now);
      c.breath = (ZB - focus.v) * 0.02;
      if (say) {
        if (cross(1)) ripples.push(now);
        if (cross(0.8) && MW.mom) {
          shake(MW.mom, 0, 0, 1.4);
          MW.mom.hl = 1;
        }
        if (cross(1.4))
          sched = sched.concat(
            webs
              .filter((w) => w.ev)
              .map((w) => ({
                w,
                at: now + Math.hypot(w.cx - 150, w.cy - 452) / 420 + r() * 0.08,
                x: (r() - 0.5) * w.R,
                y: w.R * 0.6,
                amp: 0.9,
                la: 0.3,
              })),
          );
        if (cross(3.3))
          for (let i = 0; i < 5; i++) {
            spread.tgt["L3:" + i] = 0.9;
            const it = items["L3:" + i];
            sched.push({ w: core, at: now + i * 0.14, x: it.loc[0], y: it.loc[1], amp: 0.35, la: 0.5 });
          }
        if (cross(3.6)) spread.fire("L2:" + FOUND2, 1, now);
        if (cross(4)) spread.fire("L1:" + FOUND1, 1, now);
        if (cross(7.1)) ripples.push(now);
      }
      if (night) {
        if (cross(NT.merge[1])) spread.fire("L1:" + N_MERGE, 1, now);
        if (cross(NT.repl[1])) spread.fire("L2:" + N_REPL, 1, now);
        if (cross(NT.veto[1])) shake(items["L2:" + N_VETO].host, 0, 0, 1.8);
        if (cross(NT.replFall[1])) extra.old = 1;
        if (cross(NT.vetoFall[1])) extra.veto = 1;
        if (cross(NT.dream[1])) extra.dream = 1;
        if (cross(NT.arch[1])) extra.arch = 1;
      }
      prevK = k;
      sched = sched.filter((sc) => {
        if (now >= sc.at) {
          shake(sc.w, sc.x, sc.y, sc.amp, sc.la, sc.gen || 0);
          return false;
        }
        return true;
      });
      for (const w of webs) {
        w.wob.step(dt);
        w.hl *= Math.exp(-dt * 0.6);
        if (w.ev) w.ev = w.ev.filter((e) => now - e.t0 < 3.6);
      }
      for (const f of FRAGS) f.wob.step(dt);
      for (const h of hangs) {
        h.wob.step(dt);
        const sw = Math.sin(t * 0.8 + h.ph) * 1.4 + h.wob.x * 9;
        h.cur.length = 0;
        for (let j = 0; j <= 10; j++) {
          const v = j / 10;
          h.cur.push([h.x + sw * v * v, lerp(h.y0, h.y1, v)]);
        }
      }
      if (night) {
        items["L2:" + N_VETO].hide = k > NT.veto[1] ? 1 : 0;
        items["L1:" + N_ARCH].hide = k > NT.arch[0] ? 1 : 0;
        items["L1:" + N_PROMO].hide = k > NT.promo[0] ? 1 : 0;
      } else if (DEMO) {
        items["L2:" + N_VETO].hide = items["L1:" + N_ARCH].hide = items["L1:" + N_PROMO].hide = 0;
      }
      for (const it of list) {
        const p = wpos(it, t);
        it.wx = p[0];
        it.wy = p[1];
        const q = c.P(it.host.d, p[0], p[1]);
        it.sx = q[0];
        it.sy = q[1];
        it.vf = c.vis(it.host.d);
      }
      {
        const S0 = items["S:0"],
          q = c.P(DS, S0.wx, S0.wy);
        S0.sx = q[0];
        S0.sy = q[1];
      }
      const light = 0.55 + 0.45 * nt,
        dim = card.selDim(),
        sel = card.sel;
      const layerA = (Lk) => 1 - (sel && sel.k !== "P" && sel.k !== Lk ? dim : 0);

      const momOn = say ? hold(k, 0.8, 1.2, 2.4, 3.2) : 0,
        isP = !!(sel && sel.k === "P"),
        pS = isP ? sel.pid : momOn > 0.01 ? "mom" : null,
        pHi = isP ? seg(now - sel.t0, 0.2, 1) : momOn,
        att = attention(card, k, mode);
      if (pS && MW[pS]) MW[pS].hl = Math.max(MW[pS].hl, pHi * 0.85);

      c.W(DW);
      g.strokeStyle = col(INK, 0.03);
      g.lineWidth = 0.7;
      g.beginPath();
      for (let y = 0, row = 0; y < 446; y += 22, row++) {
        g.moveTo(-140, y);
        g.lineTo(440, y);
        for (let x = -140 + (row % 2) * 21; x < 440; x += 42) {
          if (x > 112 && x < 188 && y > 60 && y < 320) continue;
          g.moveTo(x, y);
          g.lineTo(x, y + 22);
        }
      }
      g.stroke();
      const win = () => {
        g.beginPath();
        g.moveTo(116, 320);
        g.lineTo(116, 132);
        g.quadraticCurveTo(116, 86, 150, 66);
        g.quadraticCurveTo(184, 86, 184, 132);
        g.lineTo(184, 320);
        g.closePath();
      };

      const GK = glassK(c);
      win();
      const wg = g.createLinearGradient(0, 66, 0, 320);
      wg.addColorStop(0, col(MOON, (0.22 * light + 0.02) * (1 - 0.85 * GK)));
      wg.addColorStop(1, col(MOON, 0.08 * light * (1 - 0.85 * GK)));
      g.fillStyle = wg;
      g.fill();
      glassWin(c, GL);
      c.W(DW);
      g.lineWidth = 1.1;
      g.strokeStyle = "rgba(6,9,8,.5)";
      g.beginPath();
      g.moveTo(150, 70);
      g.lineTo(150, 320);
      g.moveTo(116, 206);
      g.lineTo(184, 206);
      g.moveTo(116, 140);
      g.lineTo(184, 140);
      g.moveTo(124, 230);
      g.lineTo(140, 252);
      g.lineTo(136, 270);
      g.moveTo(170, 92);
      g.lineTo(160, 120);
      g.stroke();
      for (const x of [36, 262]) {
        g.beginPath();
        g.moveTo(x - 22, 304);
        g.lineTo(x - 22, 196);
        g.quadraticCurveTo(x - 22, 168, x, 158);
        g.quadraticCurveTo(x + 22, 168, x + 22, 196);
        g.lineTo(x + 22, 304);
        g.closePath();
        g.fillStyle = "rgba(3,5,4,.55)";
        g.fill();
      }

      g.fillStyle = "#0b100d";
      g.fillRect(104, 318, 92, 6);
      g.strokeStyle = col(MOON, 0.12);
      g.lineWidth = 0.6;
      g.beginPath();
      g.moveTo(104, 318);
      g.lineTo(196, 318);
      g.stroke();

      c.scr();
      {
        const q = c.P(DW, 150, 190);
        glow(g, q[0], q[1], 150 * c.s(DW), 0.13 * light * (1 - 0.6 * GK), SPR_LT);
      }

      const MZ = card.pz ? card.pz.az * 50 : 0;

      c.W(0.6);
      {
        g.beginPath();
        g.moveTo(118, 130);
        g.lineTo(182, 130);
        g.lineTo(211 + MZ, 470);
        g.lineTo(89 + MZ, 470);
        g.closePath();

        const bg2 = g.createLinearGradient(0, 130, 0, 470),
          al = (0.75 + 0.5 * att.lv) * (1 - GK);
        bg2.addColorStop(0, col(MOON, 0.07 * light * al));
        bg2.addColorStop(1, col(MOON, 0.015 * al));
        g.globalCompositeOperation = "lighter";
        g.fillStyle = bg2;
        g.fill();
        g.globalCompositeOperation = "source-over";
      }

      const webLight = (() => {
        const mo = light * (0.75 + 0.5 * att.lv) * (1 - GK) * 1.3,
          Q = GK > 0.01 ? glassQuads(c, GL) : null;
        return (sx, sy) => {
          let li = 0,
            rgb = null;
          const [lx, ly] = c.L(0.6, sx, sy),
            u = (ly - 130) / 340;
          if (u > 0 && u < 1) {
            const xl = lerp(118, 89 + MZ, u),
              xr = lerp(182, 211 + MZ, u),
              v = (lx - xl) / (xr - xl || 1);
            if (v > 0 && v < 1)
              li =
                Math.pow(Math.sin(Math.PI * v), 0.7) * Math.sin(Math.PI * Math.pow(u, 0.7)) * Math.min(1, mo);
          }
          if (Q) {
            const G2 = glassDust(c, GL, sx, sy, Q);
            if (G2[0] > li) {
              li = G2[0];
              rgb = G2[1];
            }
          }
          return [li, rgb];
        };
      })();

      const fxLight = (sx, sy) => () => clamp(webLight(sx, sy)[0] * 1.3, 0, 1);

      const deep = (w) =>
        w.L === "M" && sel && (sel.k === "L2" || (sel.k === "P" && w.pid === sel.pid)) ? 0.25 : 1;

      const rec = (w) =>
        (w.L === "M" || w.L === "X") && !(sel && (sel.k === "L2" || sel.k === "P")) ? 0.62 : 1;

      const moonShaft = () =>
        SHAFT ||
        (SHAFT = (() => {
          const cv0 = canvas(340, 520),
            q = cv0.getContext("2d");
          q.translate(20, -40);
          {
            const bg2 = q.createRadialGradient(150, 175, 10, 150, 175, 110);
            bg2.addColorStop(0, col("200,212,232", 0.07));
            bg2.addColorStop(1, col("200,212,232", 0));
            q.fillStyle = bg2;
            q.fillRect(40, 60, 220, 240);
          }
          for (const [w0, w1, a2] of [
            [1, 1, 0.16],
            [1.35, 1.5, 0.09],
            [1.8, 2.1, 0.05],
          ]) {
            const gr = q.createLinearGradient(0, 130, 0, 540);
            gr.addColorStop(0, col("190,204,228", 0));
            gr.addColorStop(0.08, col("190,204,228", a2));
            gr.addColorStop(0.62, col("190,204,228", a2 * 0.6));
            gr.addColorStop(0.9, col("190,204,228", a2 * 0.35));
            gr.addColorStop(1, col("190,204,228", 0));
            q.fillStyle = gr;
            q.beginPath();
            q.moveTo(158 - 26 * w0, 120);
            q.lineTo(158 + 22 * w0, 140);
            q.lineTo(62 + 60 * w1, 545);
            q.lineTo(62 - 58 * w1, 545);
            q.closePath();
            q.fill();
          }
          q.save();
          q.translate(66, 528);
          q.scale(1, 0.2);
          const pg = q.createRadialGradient(0, 0, 0, 0, 0, 80);
          pg.addColorStop(0, col("190,204,228", 0.14));
          pg.addColorStop(1, col("190,204,228", 0));
          q.fillStyle = pg;
          q.fillRect(-80, -80, 160, 160);
          q.restore();
          const cv = canvas(340, 520),
            q2 = cv.getContext("2d");
          if ("filter" in q2) {
            q2.filter = "blur(7px)";
            q2.drawImage(cv0, 0, 0);
          } else q2.drawImage(cv0, 0, 0);
          return cv;
        })());

      const frameStroke = (gg, w, b, la, base, pfK, warm = 0) => {
        if (!w.pf) return;
        if (OPT.webn === "new" && w.pf2) {
          const R3 = (w.R || 60) * 1.4,
            fg = gg.createLinearGradient(0, -R3, 0, R3);
          fg.addColorStop(0, col(INK, base * la * 1.1 + warm));
          fg.addColorStop(0.55, col(INK, base * la * 0.5 + warm));
          fg.addColorStop(1, col(INK, base * la * 0.28 + warm));
          gg.strokeStyle = fg;
          gg.lineWidth = 0.42 + b * 0.06;
          gg.stroke(w.pf2);
          return;
        }
        if (w.pfF) {
          gg.strokeStyle = col(INK, base * la * (b > 2 ? 0.6 : 1) + warm);
          gg.lineWidth = 0.45 + b * 0.07;
          gg.stroke(w.pfF);
        }
        if (pfK > 0.02) {
          gg.strokeStyle = col(INK, base * la * 0.5 * pfK);
          gg.lineWidth = 0.85 + b * 0.08;
          gg.stroke(w.pf);
        }
      };

      const sideInk = (gg, w, a0) => {
        if (OPT.webn !== "new" || w.L !== "B" || !w.R) return col(INK, a0);
        const R = w.R * 1.1,
          gr = gg.createLinearGradient(-R * 0.6, -R * 0.8, R * 0.6, R * 0.8);
        gr.addColorStop(0, col(INK, Math.min(1, a0 * 1.1)));
        gr.addColorStop(0.5, col(INK, a0));
        gr.addColorStop(1, col(INK, a0 * 0.76));
        return gr;
      };
      const drawWeb = (w, A = 1) => {
        const b = blur(w.z) * deep(w),
          la = clamp(1.4 / (1 + b * 0.3), 0.1, 1),
          hid = w.pid && hidden(w.pid),
          base =
            (w.L === "W"
              ? 0.16
              : w.L === "B"
                ? 0.5 * (0.75 + 0.35 * light)
                : w.L === "M"
                  ? 0.34
                  : w.L === "X"
                    ? 0.26
                    : 0.34) *
            (w.decor ? 0.6 : 1) *
            (hid ? 0.45 : 1) *
            (w.aMul || 1) *
            A *
            rec(w);
        const hl = Math.max(w.hl, ...w.items.slice(0, 40).map((it) => spread.a(it.id) * 0.7));
        w.cached = false;

        const pfK = (w.L === "B" ? 0.75 : 0.5) * clamp(1 - (b - 0.5) / 1.3, 0, 1);
        g.save();

        if (w === core) {
          const hp = new Path2D();
          hp.rect(-600, -600, 1500, 1800);
          for (const it of w.items) {
            if (it.hide > 0.5) continue;
            const rr = it.rad * card.scaleOf(it) * 1.2 * (OPT.webn === "new" ? 1.3 : 1) * 0.9;
            hp.moveTo(it.wx + rr, it.wy);
            hp.arc(it.wx, it.wy, rr, 0, Math.PI * 2);
          }
          g.clip(hp, "evenodd");
        }
        g.translate(w.cx, w.cy);
        if (w.kind !== "orb") g.translate(Math.sin(t * 0.6 + w.L.length) * 0.8 + w.wob.x * 3, 0);
        const cheap = w.ev && w.ev.length && (w.L === "M" || w.L === "X") && b > 3 && w.mc;
        if (w.ev && w.ev.length && !cheap) {
          const P0 = new Path2D(),
            PL = [new Path2D(), new Path2D(), new Path2D()];
          for (const sg of w.segs) {
            const [d1] = evAt(w, sg.x1, sg.y1, "r"),
              [d2] = evAt(w, sg.x2, sg.y2, "r"),
              [dm, lit] = evAt(w, sg.mx, sg.my, sg.k, sg.pn),
              L2 = clamp(lit * 1.25 - 0.12 - 0.22 * sg.pn - sg.j / 80, 0, 1);
            const add = (P) => {
              P.moveTo(sg.x1, sg.y1 + d1);
              if (sg.k === "s") P.quadraticCurveTo(sg.cx, sg.cy + dm, sg.x2, sg.y2 + d2);
              else P.lineTo(sg.x2, sg.y2 + d2);
            };
            add(P0);
            if (L2 > 0.06) add(PL[L2 > 0.62 ? 2 : L2 > 0.3 ? 1 : 0]);
          }
          g.strokeStyle = sideInk(g, w, base * la * (b > 2 ? 0.6 : 1));
          g.lineWidth = 0.45 + b * 0.07;
          g.stroke(P0);
          g.globalCompositeOperation = "lighter";
          PL.forEach((P, i) => {
            g.strokeStyle = col(WARM, ((0.07 + i * 0.11) * la + 0.02) * A);
            g.lineWidth = 0.5 + b * 0.07;
            g.stroke(P);
          });
          g.globalCompositeOperation = "source-over";
        } else if (w.decor) {
          const bq = b < 3 ? Math.round(b * 2) / 2 : Math.round(b),
            key = bq + "|" + Math.round(base * la * 40) + OPT.webn,
            C = w.cache,
            cs = bq > 2 ? 0.8 : 2;
          if (!C || C.key !== key) {
            const [x0, y0, x1, y1] = w.box,
              cv = C && C.cs === cs ? C.cv : canvas(Math.ceil((x1 - x0) * cs), Math.ceil((y1 - y0) * cs)),
              cg = cv.getContext("2d");
            cg.setTransform(1, 0, 0, 1, 0, 0);
            cg.clearRect(0, 0, cv.width, cv.height);
            cg.setTransform(cs, 0, 0, cs, -x0 * cs, -y0 * cs);
            cg.strokeStyle = col(INK, base * la);
            cg.lineWidth = 0.45 + b * 0.09;
            cg.stroke(w.p);
            frameStroke(cg, w, b, la, base, 0);
            if (bq > 1.6) soften(cv, Math.min(4, (bq - 1.4) * 0.5) * cs);
            w.cache = { key, cv, cs, x: x0, y: y0, w: x1 - x0, h: y1 - y0 };
          }
          const K = w.cache;
          g.drawImage(K.cv, K.x, K.y, K.w, K.h);
        } else if (cheap) {
          let dy = 0,
            li = 0;
          for (const e of w.ev) {
            const age = NOW - e.t0;
            dy += e.amp * Math.exp(-age * 4.2) * Math.sin(age * 16) * 0.3;
            li = Math.max(li, e.la * bump(age, 0, 3.2));
          }
          const pad = w.mc.pad;
          g.globalAlpha = A;
          g.drawImage(w.mc.cv, -pad, -pad + dy, pad * 2, pad * 2);
          if (li + hl > 0.03) {
            g.globalCompositeOperation = "lighter";
            g.globalAlpha = A * Math.min(1, li + hl) * 0.35;
            g.drawImage(w.mc.cv, -pad, -pad + dy, pad * 2, pad * 2);
            g.globalCompositeOperation = "source-over";
          }
          g.globalAlpha = 1;
        } else if ((w.L === "M" || w.L === "X") && hl < 0.02) {
          const bq = b < 3 ? Math.round(b * 2) / 2 : Math.round(b),
            key = bq + "|" + VISV + "|" + Math.round(light * 10) + "|" + rec(w),
            C = w.mc,
            pad = Math.max(w.R * 2 + 12, (w.ext || 0) + 8);
          if (!C || C.key !== key) {
            const cs = b < 1.5 ? (rec(w) < 1 ? 1.2 : 2.2) : b < 3 ? 1.1 : 0.6,
              cv = canvas(Math.ceil(pad * 2 * cs), Math.ceil(pad * 2 * cs)),
              cg = cv.getContext("2d"),
              b0 = base / (A || 1);
            cg.setTransform(cs, 0, 0, cs, pad * cs, pad * cs);
            cg.strokeStyle = col(INK, b0 * la * (b > 2 ? 0.8 : 1));
            cg.lineWidth = 0.45 + b * 0.07;
            cg.stroke(w.p);
            frameStroke(cg, w, b, la, b0 * (b > 2 ? 0.8 : 1), pfK * 1.1);
            if (bq > 1.6) soften(cv, Math.min(4, (bq - 1.4) * 0.5) * cs);
            const sv = { ex: CUR.ex, ey: CUR.ey, ez: CUR.ez };
            Object.assign(CUR, { ex: CX, ey: CY, ez: 1 });
            for (const it of w.items) {
              if (it.live) continue;
              const hid2 = hidden(it.pid);
              if (b > 2 && !it.cat) continue;
              gem(
                cg,
                "drop",
                it.loc[0],
                it.loc[1],
                it.rad * 1.2,
                b,
                0.8 * (hid2 ? 0.4 : 1) * (b > 2 ? 0.15 : 1),
                "drops",
              );
            }
            Object.assign(CUR, sv);
            w.mc = { key, cv, pad };
          }
          g.globalAlpha = A;
          g.drawImage(w.mc.cv, -pad, -pad, pad * 2, pad * 2);
          g.globalAlpha = 1;
          w.cached = true;
        } else {
          g.strokeStyle =
            hl < 0.02
              ? sideInk(g, w, base * la * (b > 2 ? 0.6 : 1))
              : colMix(INK, WARM, hl * 2, base * la * (b > 2 ? 0.6 : 1) + hl * 0.2);
          g.lineWidth = 0.45 + b * 0.07;
          g.stroke(w.p);

          frameStroke(g, w, b, la, base, pfK, hl * 0.2);
        }

        if (IRI_ON && w.kind === "orb" && w.R && b < 3.2) {
          const q = c.P(w.d, w.cx, w.cy),
            li = webLight(q[0], q[1])[0] * A;
          if (li > 0.04) {
            const I = iriOf(w, 0.55 + b * 0.07);
            g.globalCompositeOperation = "lighter";
            g.globalAlpha = Math.min(1, li * 0.26 * (1 - b / 3.6) * (OPT.light === "prism" ? 1 : 0.4));
            g.drawImage(I.cv, -I.pad, -I.pad, I.pad * 2, I.pad * 2);
            g.globalAlpha = 1;
            g.globalCompositeOperation = "source-over";
          }
        }
        g.restore();
      };
      const drawItemsOf = (w, A = 1) => drawItems(w.L, A, w.items);
      const drawItems = (L, A = 1, from = list) => {
        for (const it of from) {
          const h = it.host;
          if (h.L !== L || it.hide > 0.5) continue;
          const b = blur(it.z) * deep(h),
            ac = spread.a(it.id),
            hid = hidden(it.pid),
            my = card.selOf(it),
            hi = my === 1 ? card.selHi(it, it.sx, it.sy) : 0;

          if (FX.on && !hid)
            FX.cand(
              card,
              it.id,
              it.wx,
              it.wy,
              it.rad * (L === "B" ? 1.3 : 1.1),
              b,
              it.wx,
              fxLight(it.sx, it.sy),
              L === "B" ? "gem" : L === "L" ? "far" : "bead",
              L === "L",
              Math.min(1, A * (my === 0 ? 1 - dim : 1)),
              clamp(ac * 1.4 + (card.user && card.pop && card.pop.it === it ? 1 : 0), 0, 1),
            );
          if (h.cached && !it.live && ac < 0.02 && hi < 0.02 && card.scaleOf(it) === 1) continue;
          const base = (L === "M" ? 0.85 : 1) * (hid ? 0.4 : 1) * (my === 0 ? 1 - dim : 1) * A;
          const tint = night && it.id === "L2:" + N_VETO && k > NT.veto[1] - 0.3 ? "red" : "warm";
          const rr =
              it.rad *
              (night && it.id === "L1:" + N_MERGE ? 1 + 0.25 * seg(k, NT.merge[1], NT.merge[1] + 0.5) : 1),
            aa = (base * (L === "B" ? 0.75 + 0.4 * light : 1) + ac * 0.4 + hi * 0.3) * (b > 2 ? 0.4 : 1);
          const sc = card.scaleOf(it),
            R2 = rr * sc * 1.2 * (L === "B" && OPT.webn === "new" ? 1.3 : 1);
          if (L === "B")
            glow(g, it.wx, it.wy + R2 * 0.15, R2 * 2.2, (0.12 + 0.08 * light) * Math.min(1, aa), SPR.warm);
          gem(
            g,
            "drop",
            it.wx,
            it.wy,
            R2,
            b,
            aa * (b > 2 && L === "M" && !hi && !ac ? (it.cat ? 0.25 : 0.05) : 1),
            "drops",
          );
          if (tint === "red") glow(g, it.wx, it.wy, rr * 3, 0.7, SPR.red);
          if (b < 1.2 && !FX.on) glint(g, it.wx, it.wy, R2, t, it.wx * 0.13 + it.wy * 0.07);

          if (ac > 0.02 && b <= 2 && !FX.on) glow(g, it.wx, it.wy, it.rad * 2.4, ac * 0.22);
        }
        FX.flush(card, g);
      };
      {
        const A = c.W(DW);
        webs.filter((w) => w.L === "W").forEach((w) => drawWeb(w, A));
      }
      {
        const A = c.W(DB) * layerA("L3");
        webs.filter((w) => w.L === "B").forEach((w) => drawWeb(w, A));
        drawItems("B", A);
      }

      const DLs = [],
        A2 = layerA("L2");
      DLs.push({
        d: DM - 0.002,
        f: () => {
          {
            const A = c.W(DM);
            g.globalAlpha = A;
            for (const x of [-4, 278]) {
              g.fillStyle = "#0d1310";
              g.fillRect(x, 0, 26, 446);
              g.strokeStyle = col(INK, 0.07);
              g.lineWidth = 0.8;
              g.strokeRect(x, -2, 26, 448);
              g.fillRect(x - 5, 30, 36, 12);
              g.strokeRect(x - 5, 30, 36, 12);
              g.strokeRect(x - 5, 428, 36, 14);
              const ix = x < 150 ? x + 26 : x;
              g.strokeStyle = col(MOON, 0.15);
              g.beginPath();
              g.moveTo(ix, 44);
              g.lineTo(ix, 428);
              g.stroke();
            }
            g.globalAlpha = 1;
          }
        },
      });
      DLs.push({
        d: DM - 0.001,
        f: () => {
          const A = c.W(DM);
          g.globalAlpha = A;

          for (const sd of [-1, 1]) {
            const x0 = 150 + sd * 141;
            g.beginPath();
            g.moveTo(x0, 40);
            g.quadraticCurveTo(150 + sd * 120, -40, 150, -90);
            g.lineTo(150, -76);
            g.quadraticCurveTo(150 + sd * 104, -26, x0 - sd * 12, 42);
            g.closePath();
            g.fillStyle = "#0a0f0c";
            g.fill();
            g.strokeStyle = col(MOON, 0.07);
            g.lineWidth = 0.8;
            g.beginPath();
            g.moveTo(x0 - sd * 12, 42);
            g.quadraticCurveTo(150 + sd * 104, -26, 150, -76);
            g.stroke();
          }
          g.globalAlpha = 1;
        },
      });
      DLs.push({
        d: DS,
        f: () => {
          {
            const A = c.W(DS),
              sOn = sel && sel.k === "S" ? seg(now - sel.t0, 0.2, 0.9) : 0;
            g.globalAlpha = A;
            g.strokeStyle = col(INK, 0.12);
            g.lineWidth = 0.7;
            g.beginPath();
            g.moveTo(-80, SY - 16);
            g.lineTo(380, SY - 16);
            for (let i = -4; i <= 4; i++) {
              g.moveTo(150 + i * 30, SY - 16);
              g.lineTo(150 + i * 80, SY + 104);
            }
            g.stroke();
            g.globalAlpha = 1;
            glassFloor(c, GL, A);
            c.W(DS);
            g.globalAlpha = A;

            puddle(g, 150, PY, 31, 4.8, 0.6 * A);
            g.save();
            g.translate(150, PY);
            g.scale(1, 0.17);
            glow(g, 0, 0, 40, 0.2 * A * light * (0.8 + 0.4 * att.lv), SPR_LT);
            g.restore();
            {
              const ph = (t % 2.4) / 2.4;
              if (ph < 0.45) {
                const y = lerp(0, PY, Math.pow(ph / 0.45, 2));
                g.strokeStyle = col(rainCol(), 0.4 * rainA());
                g.lineWidth = 0.8;
                g.beginPath();
                g.moveTo(150, y - 8);
                g.lineTo(150, y);
                g.stroke();
              } else {
                const v = (ph - 0.45) / 0.55;
                g.strokeStyle = col(rainCol(), 0.3 * (1 - v) * rainA());
                g.beginPath();
                g.ellipse(150, PY, 6 + 24 * v, 1 + 4 * v, 0, 0, 7);
                g.stroke();
              }
            }
            for (const t0 of ripples) {
              const v = (now - t0) / 1.6;
              if (v > 1) continue;
              g.strokeStyle = col(WARM, 0.5 * (1 - v));
              g.lineWidth = 0.8;
              g.beginPath();
              g.ellipse(150, PY, 8 + 26 * v, 1 + 4.5 * v, 0, 0, 7);
              g.stroke();
            }
            ripples = ripples.filter((t0) => now - t0 < 1.6);

            {
              const tops = SED.map((o, i) => [o.x, cocTop(i, o)]).sort((p, q) => p[0] - q[0]);
              g.strokeStyle = col(INK, 0.3);
              g.lineWidth = 0.4;
              g.beginPath();
              g.moveTo(-4, tops[0][1] - 26);
              for (const p of tops) g.lineTo(p[0], p[1]);
              g.lineTo(290, tops[tops.length - 1][1] - 22);
              g.stroke();
            }
            for (const i of [2, 1, 3, 0, 4]) {
              const o = SED[i],
                on = sedOn(card, i, o.x),
                sw = Math.sin(t * 0.7 + i * 1.7) * 0.8;
              if (on > 0.01) glow(g, o.x, o.y - 12, 30, 0.32 * on, SPR_LT);
              putSed(g, coc(i), o.x + sw, o.y, o.z, 0.92 + 0.08 * on);
              glow(g, o.x + sw, o.y - 8 * o.z, 9 * o.z, (0.08 + 0.2 * on) * (i === 4 ? 0.5 : 1), SED_GLOW[i]);
              if (i === 0 && (extra.dream || spread.a("S:0") > 0.02))
                glow(g, o.x, o.y - 10, 12, 0.45 * Math.max(extra.dream ? 1 : 0, spread.a("S:0")), SPR.blue);
              if (i === 2 && extra.veto) glow(g, o.x, o.y - 8, 9, 0.5 * bump(now % 2, 0, 2), SPR.red);
            }

            if (OPT.sedcam === "sink" && card.sel && card.sel.k === "S" && !card.sel.box) {
              const na = seg(now - card.sel.t0, 0.45, 1.1);
              if (na > 0.01) {
                c.scr();
                for (let i = 0; i < SED.length; i++) {
                  const q = c.P(DS, SED[i].x, SED[i].y + 10),
                    n = MEM.S[SEDBOX[i][0]],
                    qx = clamp(q[0], 26, W - 26);
                  tx(g, SEDBOX[i][1], qx, q[1], 9.5, INK, na * 0.8);
                  if (n) tx(g, n.length + " 条", qx, q[1] + 11, 7.5, INK, na * 0.45);
                }
                c.W(DS);
              }
            }

            for (let i = 0; i < 5; i++) {
              if (night && i === 1) {
                SPOS[i] = null;
                continue;
              }
              const o = SED[i],
                hb = cocBody(i, o),
                top = o.y - hb,
                lf = sedLift(card, i),
                sw = Math.sin(t * 0.7 + i * 1.7) * 0.8,
                wC = [9, 5.5, 8, 7.4, 8.4][i] * o.z * 0.85;
              const KIND = [1, 0, 2, 3, 4][i],
                SCK = [0.95, 0.74, 0.62, 0.62, 0.7][i];
              let x,
                y,
                ang,
                sc = SCK,
                gait = lf * 5,
                tuck;
              if (i === 0) {
                x = o.x + sw + 9 * lf;
                y = top - 1 + 12 * lf;
                ang = -Math.PI / 2 + 0.2 - 0.3 * lf;
                tuck = 0.3 * (1 - lf);
              } else if (i === 1) {
                x = o.x + sw + wC + 1 + 4 * lf;
                y = top + hb * 0.3 + 8 * lf;
                ang = -Math.PI / 2 - 0.12;
                tuck = 0.3;
              } else if (i === 2) {
                x = o.x + sw - wC - 1 - 4 * lf;
                y = top + hb * 0.52;
                ang = -Math.PI / 2 + 0.35;
                tuck = 0.35;
              } else if (i === 3) {
                const d = 12 + Math.sin(t * 0.8) * 1.5 + 6 * lf;
                x = o.x + sw + Math.sin(t * 0.6) * 1.2;
                y = o.y + d;
                ang = Math.PI / 2 + Math.sin(t * 0.6) * 0.1;
                tuck = 0.7;
              } else {
                const u = Math.sin(t * 0.23 + 1);
                x = o.x + sw + u * 3.5 + 10 * lf;
                y = top - 0.5 + 6 * lf;
                ang = -Math.PI / 2 + 0.15 + Math.cos(t * 0.23 + 1) * 0.5;
                gait = t * 0.9 * Math.abs(Math.cos(t * 0.23 + 1)) + lf * 5;
                tuck = 0;
              }
              const cr = CRAWL[i] ? (now - CRAWL[i]) / 2.6 : 2;
              if (cr >= 1) CRAWL[i] = 0;
              if (cr < 1) {
                const e = cr < 0.5 ? 2 * cr * cr : 1 - Math.pow(-2 * cr + 2, 2) / 2;
                if (i === 3) {
                  const up = Math.sin(Math.PI * e) * 13;
                  y -= up;
                  tuck = 0.35;
                  gait = e * 40;
                  ang = Math.PI / 2;
                } else {
                  const Rr = 7,
                    a2 = e * Math.PI * 2,
                    dx = Math.sin(a2) * Rr,
                    dy = -(1 - Math.cos(a2)) * Rr * 0.6;
                  x += dx;
                  y += dy;
                  ang = Math.atan2(Math.sin(a2) * 0.6, Math.cos(a2)) - (i === 2 ? Math.PI : 0);
                  gait = e * 60;
                  tuck = 0;
                }
              }
              if (i === 3) {
                g.strokeStyle = col(INK, 0.3);
                g.lineWidth = 0.3;
                g.beginPath();
                g.moveTo(o.x + sw, o.y);
                g.lineTo(x, y - 3);
                g.stroke();
              }
              spider(
                g,
                x,
                y,
                ang,
                sc,
                gait,
                tuck,
                (i === 1 || i === 3 ? 0.88 : 0.92) * (night ? 0.7 : 1),
                KIND,
              );
              const ps = c.P(DS, x, y);
              SPOS[i] = [ps[0], ps[1], 9 * sc * c.s(DS) + 4];
            }
            g.globalAlpha = 1;
            glassSpill(c, GL, A);
            c.W(DS);
          }
        },
      });
      for (const w of webs) {
        if (w.L !== "M" && w.L !== "SH" && w.L !== "X") continue;
        if (w.less && LESS()) continue;
        DLs.push({
          d: w.d,
          f: () => {
            const A = c.W(w.d),
              Ab =
                A *
                (w.L === "M"
                  ? A2 * (sel && sel.k === "P" && w.pid !== sel.pid ? 1 - dim : 1)
                  : isP
                    ? 1 - dim
                    : 1);
            if (A < 0.01) return;
            drawWeb(w, Ab);
            if (w.L === "M") drawItemsOf(w, A * A2);
          },
        });
      }

      const thr = (p0, d0, p1, d1, sag, lit) => {
        const q0 = c.P(d0, p0[0], p0[1]),
          q1 = c.P(d1, p1[0], p1[1]),
          dm = (d0 + d1) / 2,
          b = blur(zOfD(dm)),
          vf = Math.min(c.vis(d0), c.vis(d1));
        if (vf < 0.02) return;
        const mx = (q0[0] + q1[0]) / 2,
          my = (q0[1] + q1[1]) / 2 + sag * c.s(dm);
        g.beginPath();
        g.moveTo(q0[0], q0[1]);
        g.quadraticCurveTo(mx, my, q1[0], q1[1]);
        g.strokeStyle =
          lit > 0.02
            ? colMix(INK, WARM, lit * 2, (0.12 + lit * 0.3) * vf)
            : col(INK, clamp(0.2 / (1 + b * 0.35), 0.05, 0.2) * vf);
        g.lineWidth = (0.45 + b * 0.12) * Math.min(2.5, c.s(dm));
        g.stroke();
      };
      for (const B of BRIDGE) {
        if (B.less && LESS()) continue;
        const dm = (B.a.d + B.b.d) / 2;
        DLs.push({
          d: dm + 0.0005,
          f: () => {
            c.scr();
            const lit = Math.max(
              B.a.hl,
              B.b.hl,
              B.a.ev && B.a.ev.length
                ? 0.3 * B.a.ev.reduce((m2, e) => Math.max(m2, e.la * (1 - seg(NOW - e.t0, 0.2, 2))), 0)
                : 0,
            );
            thr(
              [B.a.cx + B.la[0], B.a.cy + B.la[1]],
              B.a.d,
              [B.b.cx + B.lb[0], B.b.cy + B.lb[1]],
              B.b.d,
              B.sag,
              lit,
            );
          },
        });
      }
      for (const T of THREAD) {
        if (T.less && LESS()) continue;
        const d0 = T.a ? T.a.d : T.P0[2],
          dm = (d0 + T.P[2]) / 2;
        DLs.push({
          d: dm + 0.0004,
          f: () => {
            c.scr();
            thr(T.a ? [T.a.cx + T.la[0], T.a.cy + T.la[1]] : T.P0, d0, T.P, T.P[2], T.sag, 0);
          },
        });
      }

      {
        const A0 = layerA("L1") * (isP ? 1 - 0.7 * dim : 1),
          selL1 = sel && sel.k === "L1";
        for (const L of LINES)
          DLs.push({
            d: L.d + 0.0003,
            f: () => {
              const A = c.W(L.d) * A0;
              if (A < 0.01) return;
              const b = blur(L.z) * (selL1 ? 0.25 : 1);
              const hi = selL1
                  ? card.selHi({ id: "ln" + L.i, L: "L1", pid: "mix" }, ...c.P(L.d, L.cx, L.cy))
                  : 0,
                lit = (L.lit || 0) * (1 - seg(now - (L.lt || -9), 0.6, 2.6)),
                on = now - L.t0 < 3;
              const hu = hi > lit ? null : L.litU;
              if (on) drawLine(g, L, b, A, Math.max(hi, lit), false, hu);
              else {
                const M2 = lineCache(L, b, light);
                g.globalAlpha = A;
                g.drawImage(M2.cv, M2.x, M2.y, M2.w, M2.h);
                g.globalAlpha = 1;
                if (hi > 0.01 || lit > 0.01) lineGlow(g, L, b, A, Math.max(hi, lit), hu);
              }
              for (const it of L.items) {
                if (it.hide > 0.5) continue;
                const ac = spread.a(it.id),
                  sc = card.scaleOf(it),
                  hi2 = pS && it.pid === pS ? (isP ? card.selHi(it, it.sx, it.sy) : momOn * 0.45) : 0;
                if (FX.on && !hidden(it.pid))
                  FX.cand(
                    card,
                    it.id,
                    it.wx,
                    it.wy,
                    it.rad * 1.3,
                    b,
                    it.wx,
                    fxLight(it.sx, it.sy),
                    "far",
                    true,
                    A,
                    clamp(ac * 1.4, 0, 1),
                  );
                if (ac < 0.02 && sc === 1 && hi2 < 0.02) continue;
                gem(
                  g,
                  "drop",
                  it.wx,
                  it.wy,
                  it.rad * 1.4 * sc,
                  Math.min(b, 2),
                  A * (0.7 + ac * 0.3 + hi2 * 0.3),
                  "drops",
                );
                if ((ac > 0.02 && !FX.on) || hi2 > 0.02)
                  glow(g, it.wx, it.wy, 4 + 2 * hi2, Math.max(FX.on ? 0 : ac * 0.3, hi2 * 0.35) * A);
              }
              FX.flush(card, g);
            },
          });
      }
      DLs.push({ d: DS + 0.002, f: () => glassBeams(c, GL) });

      if (OPT.webn === "new")
        DLs.push({
          d: DW + 0.01,
          f: () => {
            const A = c.W(DW);
            if (A < 0.01) return;
            const k2 = (0.55 + 0.45 * light) * (1 - 0.45 * nt) * A * 0.8,
              o = g.globalCompositeOperation;
            g.globalCompositeOperation = "lighter";
            g.globalAlpha = Math.min(1, k2);
            g.drawImage(moonShaft(), -20, 40, 340, 520);
            g.globalAlpha = 1;
            g.globalCompositeOperation = o;
          },
        });

      if (OPT.webn === "new" && !night)
        DLs.push({
          d: core.d + 0.001,
          f: () => {
            const A = c.W(core.d);
            if (A < 0.01) return;
            const st2 = Math.sin(t * 0.37) > 0.92 ? t * 2.2 : 0;
            const S0 = IMG.spider;
            IMG.spider = darkSpider(S0);
            spider(
              g,
              core.cx + 24,
              core.cy - 17,
              -Math.PI / 2 + 0.55 + Math.sin(t * 0.13) * 0.08,
              2.3,
              st2,
              st2 ? 0 : 0.04,
              0.95 * A,
              1,
            );
            IMG.spider = S0;
          },
        });
      DLs.sort((p1, p2) => p1.d - p2.d).forEach((e) => e.f());
      if (!FX.on) glassGlints(c, GL, list);

      {
        const A = c.W(DFR),
          b = blur(ZF) + 2;
        if (A > 0.01) {
          const cw = clamp(1 - (b - 0.8) / 2.6, 0, 1);
          for (const f of FRAGS) {
            g.save();
            g.translate(Math.sin(t * 0.45 + f.ph) * 2 + f.wob.x * 5, Math.cos(t * 0.37 + f.ph) * 1.2);
            if (cw < 1) drawBmp(g, f.soft, (0.5 + 0.25 * light) * (1 - cw) * A, true);
            if (cw > 0) {
              g.lineCap = "round";
              f.B.forEach((P, i) => {
                g.strokeStyle = col(MOON, [0.1, 0.2, 0.4][i] * cw * A);
                g.lineWidth = 0.5;
                g.stroke(P);
              });
              g.lineCap = "butt";
            }
            g.restore();
          }
        }
      }

      {
        const A = c.W(1.5);
        if (A > 0.01) {
          const a = 0.58 * A,
            gr = g.createLinearGradient(254, 0, 302, 0);
          gr.addColorStop(0, col("18,26,22", 0));
          gr.addColorStop(0.4, col("18,26,22", a * 0.75));
          gr.addColorStop(1, col("14,20,17", a));
          g.fillStyle = gr;
          g.fillRect(254, -300, 48, 1100);
          g.fillStyle = col("14,20,17", a);
          g.fillRect(302, -300, 100, 1100);
          const rim = g.createLinearGradient(262, 0, 282, 0);
          rim.addColorStop(0, col(MOON, 0));
          rim.addColorStop(0.5, col(MOON, 0.08 * A * (0.6 + 0.4 * light)));
          rim.addColorStop(1, col(MOON, 0));
          g.globalCompositeOperation = "lighter";
          g.fillStyle = rim;
          g.fillRect(262, -300, 20, 1100);
          g.globalCompositeOperation = "source-over";
        }
      }
      {
        const A = c.W(DF),
          b = blur(ZF);
        if (A > 0.01) {
          g.globalCompositeOperation = "lighter";
          for (const h of hangs) {
            poly(g, h.cur, MOON, 0.028 * A, 2 + b * 0.45);
            poly(g, h.cur, INK, 0.04 * A, 1 + b * 0.14);
          }
          g.globalCompositeOperation = "source-over";
        }
      }

      c.scr();

      drawDust(c, DUSTS, webLight);
      {
        const CF = c.P(DW, 150, 190);
        if (att.say > 0.01)
          [
            ["L2:" + FOUND2, 3.6],
            ["L1:" + FOUND1, 4],
          ].forEach(([id, t0]) => {
            const it = items[id];
            beam(g, CF[0], CF[1], it.sx, it.sy, 4, 10, 0.08 * att.say * (k > t0 ? 1 : 0.35), MOON);
          });
        if (att.tap > 0.01 && card.pop.it.sx != null)
          beam(g, CF[0], CF[1], card.pop.it.sx, card.pop.it.sy, 4, 10, 0.09 * att.tap, MOON);
      }
      drawLinks(
        c,
        spread,
        items,
        MEM.links.filter(([a2, b2]) => spread.act[a2] || spread.act[b2]),
        0.045,
        20,
      );
      for (const it of list) {
        const ac = spread.a(it.id);
        if (it.hide > 0.5 || it.vf < 0.5 || (night && it.id === "L2:" + N_REPL && k > NT.repl[1] && k < 9))
          continue;

        if (ac > (c.lblOn(it.id) ? 0.1 : 0.25)) c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 5 + ac, WARM);
        else if (
          sel &&
          card.selOf(it) === 1 &&
          card.selHi(it, it.sx, it.sy) > 0.5 &&
          it.sx > 30 &&
          it.sx < W - 30 &&
          it.sy > 40 &&
          it.sy < 440
        ) {
          const R2 = sel.k === "L2" ? 150 : 70,
            dd = Math.hypot(it.sx - CX, it.sy - CY * 0.9);
          if (dd < R2) c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 2 - dd / R2, INK);
        } else if (!sel && it.host === core && Math.abs(it.z - focus.v) < 0.08 && c.cz > 1.15)
          c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 1, INK);
      }
      if (spread.a("S:0") > 0.2)
        c.label("S:0", items["S:0"].text, items["S:0"].sx, items["S:0"].sy - 4, 4, MOON);
      {
        let sw = 0,
          bx = 0,
          by = 0;
        for (const it of list) {
          const a2 = spread.a(it.id);
          if (a2 > 0.05) {
            sw += a2;
            bx += it.wx * a2;
            by += it.wy * a2;
          }
        }
        card.bias = sw > 0.3 ? [bx / sw, by / sw] : null;
      }

      if (say) {
        const pd = c.P(DS, 150, PY),
          u1 = lin(k, 0.1, 1);
        if (u1 > 0 && u1 < 1) {
          const y = lerp(10, pd[1], u1 * u1);
          g.strokeStyle = col(WARM, 0.85);
          g.lineWidth = 1.1;
          g.beginPath();
          g.moveTo(pd[0], y - 14);
          g.lineTo(pd[0], y);
          g.stroke();
          glow(g, pd[0], y, 8, 0.8);
        }
        const u2 = lin(k, 6.4, 7.1);
        if (u2 > 0 && u2 < 1) {
          const y = lerp(10, pd[1], u2 * u2);
          g.strokeStyle = col(INK, 0.6);
          g.lineWidth = 1;
          g.beginPath();
          g.moveTo(pd[0], y - 12);
          g.lineTo(pd[0], y);
          g.stroke();
        }
        [
          ["L2:" + FOUND2, 112],
          ["L1:" + FOUND1, 188],
        ].forEach(([id, tx2], j) => {
          const it = items[id],
            v = seg(k, 4.6 + j * 0.2, 5.8 + j * 0.2),
            a = v > 0 ? hold(k, 4.6, 4.8, 8.3, 9.2) : 0;
          if (a <= 0.01) return;
          const p = qb([it.sx, it.sy], [tx2, 400], v, -30);
          gem(g, "drop", p[0], p[1], lerp(it.rad * 1.3, 6.5, v), 0, a, "drops");
          glint(g, p[0], p[1], 6, t, j * 2.7, a);
          glow(g, p[0], p[1], 22, 0.45 * a);
          if (v > 0.95) c.label("found" + j, it.text, tx2, 408, 6, WARM, a);
        });
      }
      if (night) {
        const top = c.P(DB, 150, 150),
          pd = c.P(DS, 150, PY);
        for (let i = 0; i < 14; i++) {
          const v = lin(k, 0.2 + i * 0.1, 1.3 + i * 0.1);
          if (v <= 0 || v >= 1) continue;
          const p = qb([pd[0] - 40 + i * 6, pd[1]], top, ease(v), 20);
          tx(g, GLY[i * 3], p[0], p[1], 7, MOON, bump(v, 0, 1) * 0.85);
        }
        glow(g, top[0], top[1], 34, 0.5 * hold(k, 0.8, 2, 2.6, 3.4), SPR_LT);

        const tA = c.P(DB, 96, 147),
          tC = c.P(DB, 150, 156),
          tB = c.P(DB, 204, 147),
          SC = 1.3;
        const qp = (u) => {
          const v = 1 - u;
          return [
            v * v * tA[0] + 2 * v * u * tC[0] + u * u * tB[0],
            v * v * tA[1] + 2 * v * u * tC[1] + u * u * tB[1],
          ];
        };
        const qa = (u) =>
          Math.atan2(
            (1 - u) * (tC[1] - tA[1]) + u * (tB[1] - tC[1]),
            (1 - u) * (tC[0] - tA[0]) + u * (tB[0] - tC[0]),
          );
        const UI = (i) => (16 + 19 * i) / 108,
          slip = (i) => {
            const q = qp(UI(i));
            return [q[0], q[1] + 2.4];
          };
        const raw = lin(k, 2.3, 3.9),
          su = raw - (Math.sin(raw * Math.PI * 10) / (Math.PI * 10)) * 0.85;
        const ta = 0.3 * hold(k, 2.3, 2.45, 9.2, 9.8);
        if (ta > 0.005) {
          const s = k < 3.9 ? su : 1,
            m = mixP(tA, tC, s),
            e = qp(s);
          g.strokeStyle = col(INK, ta);
          g.lineWidth = 0.6;
          g.beginPath();
          g.moveTo(tA[0], tA[1]);
          g.quadraticCurveTo(m[0], m[1], e[0], e[1]);
          g.stroke();
        }
        const dl = 0.22 * hold(k, 0.9, 1.1, 9.2, 9.8);
        if (dl > 0.005) {
          g.strokeStyle = col(INK, dl);
          g.lineWidth = 0.45;
          g.beginPath();
          g.moveTo(tA[0], -14);
          g.lineTo(tA[0], k < 2.3 ? lerp(-14, tA[1], seg(k, 0.9, 2.2)) : tA[1]);
          g.stroke();
        }
        const tgt = [items["L1:" + N_MERGE], items["L2:" + N_REPL], items["L2:" + N_VETO]],
          qi = items["L1:2"];
        for (let i = 0; i < 5; i++) {
          const gw = k >= 3.9 ? 1 : k < 2.3 ? 0 : clamp((su - UI(i)) / 0.09, 0, 1);
          if (gw <= 0) continue;
          let p = slip(i),
            a = 1,
            tint = i === 3 ? "blue" : "warm";
          const fl = [NT.merge, NT.repl, NT.veto, NT.dream, NT.add][i],
            fu = seg(k, fl[0], fl[1]);
          const dest =
            i < 3 ? [tgt[i].sx, tgt[i].sy] : i === 3 ? c.P(DS, SX[0], SY - 2) : [qi.sx + 6, qi.sy - 4];
          if (fu > 0) p = qb(slip(i), dest, fu, -26);
          if (fu >= 1) a = 0;
          if (i === 2 && k > 4.9 && k < 5.1) tint = "red";
          gem(g, "drop", p[0], p[1], lerp(0.8, 3, ease(gw)), 0, a, "drops");
          glow(
            g,
            p[0],
            p[1],
            10,
            0.4 * a * gw,
            tint === "blue" ? SPR.blue : tint === "red" ? SPR.red : SPR_LT,
          );
        }
        checks(g, slip, k);
        {
          const sa = hold(k, 0.9, 1.15, 13.6, 14),
            u4 = UI(4),
            anc = qp(u4),
            dest = [qi.sx + 6, qi.sy - 4];
          let x,
            y,
            ang,
            gait,
            tuck = 0,
            silk = null;
          if (k < 2.3) {
            const dv = seg(k, 0.9, 2.2);
            x = tA[0] + Math.sin(k * 3) * 1.5 * (1 - dv);
            y = lerp(-14, tA[1], dv) - 4;
            ang = -Math.PI / 2;
            gait = k * 2;
            tuck = 0.7 * (1 - seg(k, 2, 2.3));
          } else if (k < 3.9) {
            const q = qp(su);
            x = q[0];
            y = q[1] - 1.5;
            ang = qa(su);
            gait = su * 34;
          } else if (k < 8.3) {
            const q = qp(1);
            x = q[0];
            y = q[1] - 1.5;
            ang = qa(1);
            gait = 34 + Math.sin(t * 1.3) * 0.25;
          } else if (k < 9) {
            const v = seg(k, 8.3, 9),
              u = lerp(1, u4, v),
              q = qp(u);
            x = q[0];
            y = q[1] - 1.5;
            ang = qa(u) + Math.PI * seg(k, 8.3, 8.5);
            gait = 34 + v * 6;
          } else if (k < 12.4) {
            const fu = seg(k, NT.add[0], NT.add[1]),
              p = qb(slip(4), dest, fu, -26);
            x = p[0];
            y = p[1] - 4.6;
            ang = -Math.PI / 2;
            gait = 40 + fu * 3;
            tuck = 0.55 * bump(k, 9, 9.8);
            silk = anc;
          } else {
            const v = seg(k, 12.4, 14);
            x = lerp(dest[0], anc[0], v);
            y = lerp(dest[1] - 4.6, anc[1], v);
            ang = Math.atan2(anc[1] - dest[1], anc[0] - dest[0]);
            gait = 43 + v * 20;
            silk = anc;
          }
          if (silk) {
            g.strokeStyle = col(INK, 0.26 * sa);
            g.lineWidth = 0.45;
            g.beginPath();
            g.moveTo(silk[0], silk[1]);
            g.lineTo(x, y);
            g.stroke();
          }
          glow(g, x, y, 14, 0.16 * sa);
          spider(g, x, y, ang, SC, gait, tuck, sa);
        }
        const fall = (it, T, dest, tint) => {
          const v = seg(k, T[0], T[1]);
          if (v <= 0 || v >= 1) return;
          const p = qb([it.sx, it.sy], dest, v, -14);
          gem(g, "drop", p[0], p[1], it.rad * 1.3, 0, 1, "drops");
          glow(g, p[0], p[1], 10, 0.4, tint === "red" ? SPR.red : SPR.warm);
        };
        fall(items["L2:" + N_REPL], NT.replFall, c.P(DS, SX[1], SY - 4), "warm");
        fall(items["L2:" + N_VETO], NT.vetoFall, c.P(DS, SX[2], SY - 2), "red");
        fall(items["L1:" + N_ARCH], NT.arch, c.P(DS, SX[3], SY), "warm");
        if (k > NT.repl[1] && k < 8.6)
          c.label(
            "repl",
            "只喝美式 → " + N_REPL_NEW,
            items["L2:" + N_REPL].sx,
            items["L2:" + N_REPL].sy,
            8,
            WARM,
          );
        if (k > NT.add[1]) {
          glow(g, qi.sx + 6, qi.sy - 4, 7, 0.5);
          if (k < 10.8) c.label("add", N_ADD, qi.sx + 6, qi.sy - 4, 8, WARM);
        }
        const pu = seg(k, NT.promo[0], NT.promo[1]),
          zw = MW.zhou,
          dst = c.P(DM, zw.cx + zw.R * 0.3, zw.cy + zw.R * 0.5);
        if (pu > 0) {
          const A2 = items["L1:" + N_PROMO],
            p = qb([A2.sx, A2.sy], dst, pu, -20);
          gem(g, "drop", p[0], p[1], lerp(3.2, 4.2, pu), lerp(blur(ZN), blur(ZM), pu), 1, "drops");
          glow(g, p[0], p[1], 12, 0.5);
          if (pu >= 1 && k < 14.6) c.label("promo", N_PROMO_T, p[0], p[1], 8, WARM);
        }
      }
    },
    over(c) {
      const { g, k, mode } = c;
      sedFloat(
        c,
        c.card,
        (i) => {
          const o = SED[i];
          return c.P(DS, o.x + Math.sin(c.card.t * 0.7 + i * 1.7) * 0.8, o.y - cocBody(i, o) * 0.5);
        },
        "gem",
      );
      if (mode === "say") {
        steps(g, SAYN, sayStep(k));
        dialog(g, k, [
          [188, 400],
          [112, 400],
        ]);
        c.cap = [
          "先认人：妈妈那张网颤了一下（网上不写名字）",
          "过门：这句话像一滴水从天花板落进水洼；一阵颤动从近处的网传到远处的网",
          "上秤：焦点移到柱子间那一层，掂一掂妈妈网上的露水",
          "带：窗前那张网上的几颗每句都在；再带一颗事实、一颗流水。“柿子”顺着丝碰了一下地上的“柿子树”梦，没把它带上来",
          "我回话：被带出来的那两颗露水化成光点飞进回话，“她寄的那箱”下面亮一道线；回的话也滴进水洼",
        ][sayStep(k)];
      } else if (mode === "night") {
        steps(g, NIGHTN, nightStep(k));
        c.cap = [
          "夜里窗光更亮，水洼里的原话顺着窗光蒸上去，在窗前聚成一团",
          "一只小蜘蛛顺着丝垂下来，边走边拉一根新丝，把拆好的五颗新露水一颗颗挂上去",
          "程序核对：和原话逐字对得上才收；第三颗对不上，重写",
          "跟旧的比：加班那颗变大（合并）；咖啡那颗换新，旧的掉到地上那摞旧画框里（取代）；“有个弟弟”撤回，锁进箱子；梦进梦的本子",
          "蜘蛛带着新的那颗荡到墙根阿青那张小网上挂好；最老的那颗掉进灰里，归档",
          "加班隔天又提起，这颗顺着丝爬到老周那张网上，升格成事实。地上的都还在",
        ][nightStep(k)];
      } else
        c.cap = c.card.sel
          ? {
              L3: "核心：镜头穿过前面的破网和墙根，推到窗前那张网，一小块一小块亮起来",
              L2: "事实：柱子间一人一张网，一张张颤着亮起来",
              L1: "流水：墙根和两边密密麻麻的小网，一千五百颗细露水",
              S: "沉淀：墙根一根低低的横丝上吊着五只丝茧，各裹着一种宝石，一只小蜘蛛守着。点一只，镜头推过去，宝石从丝茧里出来浮在前面，下面一行行展开它里面的东西；点别处就回去",
              P: "这个人那张网颤着亮起来；他在流水里的那几颗也亮了",
            }[c.card.sel.k]
          : c.card.user
            ? "点一颗露水，颤动从那里荡开，网一小块一小块亮起来，再顺着丝传给别的网；长按（按住不放，手指周围一圈画满）传得更远；点左上角那一行或空处退回来"
            : "窗光照着窗前那张网，上面是核心；柱子间一人一张网，是事实（不写名字）；墙根一道道横丝上的露水是流水，左旧右新，越旧越小；地上是沉淀。窗里斜下来的那道月光照向哪里，就是我在想哪件事。底下的索引能把镜头推进去。";
    },
  };
}
const DEF_WEB = {
  id: "web",
  name: "蛛网",
  sub: "废弃古堡",
  make: sceneWeb,
  index: true,
  unit: "网",
  tag: "一座废弃古堡里，从拱顶到墙根全是网：前前后后几十张网互相叠着、用丝连着，拱顶垂下灰纱一样的网，长丝在空间里前后交叉。窗光里那张是核心；一个人一张网是事实（大小差得很开，自己那张盖住整个拱顶）；墙根挂露水的丝是流水。碰一张，连着的几张会跟着颤。",
  map: [
    ["核心", "窗前那张大网上，暖光里的露水"],
    ["事实", "柱子间一人一张网，份量越大网越大、离窗越近"],
    ["流水", "墙根和两边的小网，按时间排"],
    ["人物表", "一个人一张网；不写名字，名字在“人”里"],
    ["原话", "天花板一直在滴水"],
    ["沉淀", "墙根吊着的五只丝茧，各裹着一种原石；点一只就打开"],
    ["关联", "网和网本来就连着，碰一颗颤一片"],
    ["升格", "露水顺着丝爬到后面的网上"],
    ["索引", "底下一排：点一层，镜头推进去，那一层一小块一小块亮起来"],
  ],
  how: "<b>推近</b>：点一颗露水，镜头推过去，看颤动传给谁；镜头平时就在慢慢横移，近的掠得快、远的几乎不动。<b>你说一句</b>：一滴水落下，一阵颤动从近处的网传到远处，焦点一层层往前找。<b>夜里</b>：水洼顺着窗光蒸上去，一只小蜘蛛垂下来拉一根新丝，把新的露水一颗颗挂上去，再分到各自的网上，或者掉到地上。<b>长按</b>：按住一颗不放，手指周围一圈细环画满，就是“想得更远”——光顺着丝多传几层，连着的那几颗也亮起来、出字。<b>退回</b>：点左上角那一行小字（或点空处），一次退一层。",
};
