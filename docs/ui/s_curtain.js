// 珠帘布局、物理与拾取
"use strict";
function sceneCurtain() {
  const LINE = TH.white ? "78,80,96" : INK,
    LW = TH.white ? 2.7 : 1,
    lc = (a) => col(LINE, Math.min(1, a * LW));

  const GW = TH.white ? 0.12 : 1;
  const BL = 12,
    ZF = 0.1,
    ZM = 0.46,
    ZB = 0.8;
  const DF = 1.25,
    DM = 0.9,
    DB = 0.62,
    DS = 0.9,
    DR = 0.78;
  const r = rng(23),
    S = [],
    items = {},
    list = [];

  const LAYER = {
    F: { d: DF, z: ZF, mem: MEM.L1, n: 22, K: 22, rB: 3.2 },
    M: { d: DM, z: ZM, mem: MEM.L2, n: 22, K: 22, rB: 2.8 },
    B: { d: DB, z: ZB, mem: MEM.L3, n: 12, K: 12, rB: 3.4 },
  };
  const PRI = { self: 0, close: 1, normal: 2, avoid: 3 };
  const mk = (L, x0, y0, y1, open, pid, tie = null) => {
    const Ly = LAYER[L],
      s = {
        L,
        d: Ly.d,
        z: Ly.z,
        i: S.length,
        pid,
        x0,
        side: x0 < 150 ? 0 : 1,
        y0,
        y1,
        open,
        tie,
        ph: r() * 6.28,
        beads: [],
        hl: 0,
        speed: 0,
        n: Ly.n,
        K: Ly.K,
        top: L === "B" ? -70 : L === "M" ? -60 : y0,
      };
    S.push(s);
    return s;
  };

  const fill = (s, ms) => {
    const ph = r() - 0.5;
    ms.forEach((m, j) =>
      s.beads.push({
        m,
        u: clamp((j + 1 + ph * 0.9 + (r() - 0.5) * 0.45) / (ms.length + 1), 0.02, 0.985),
        rad: LAYER[s.L].rB * (s.L === "F" ? 0.88 + r() * 0.24 : 1),
        cat: r() < 0.16,
      }),
    );
  };

  {
    const NB = DEMO
        ? [3, 5, 2, 6, 4, 4]
        : Array.from({ length: 6 }, (_, i) => Math.floor((MEM.L3.length + 5 - i) / 6)),
      Y1 = [300, 372, 262, 388, 336, 318];
    let m0 = 0;
    [103, 119, 138, 156, 171, 195].forEach((x, i) => {
      const s = mk("B", x, 70, Y1[i] + r() * 16, 0, "you"),
        ms = MEM.L3.slice(m0, m0 + NB[i]);
      m0 += NB[i];
      ms.forEach((m, j) =>
        s.beads.push({
          m,
          u: clamp(((j + 0.3 + r() * 0.55) / ms.length) * 0.9 + 0.06, 0.08, 0.97),
          rad: LAYER.B.rB,
          cat: r() < 0.16,
        }),
      );
    });

    S.filter((s) => s.L === "B")
      .flatMap((s) => s.beads.map((bd) => [bd, Math.hypot(s.x0 - 150, s.y0 + bd.u * (s.y1 - s.y0) - 200)]))
      .sort((a2, b2) => a2[1] - b2[1])
      .forEach(([bd], i) => {
        bd.rad = i < 3 ? 4.0 : i < 11 ? 3.4 : 3.0;
      });
  }

  const TIE_Y = 321;
  {
    const MX = Array.from({ length: 11 }, (_, i) => 18 + i * 12.2),
      xs = [...MX, ...MX.map((x) => 300 - x)].sort(
        (a2, b2) => Math.abs(a2 - 150) - Math.abs(b2 - 150) || a2 - b2,
      );
    const ms = MEM.L2.slice().sort(
        (a2, b2) => PRI[PBY[a2.pid].rel] - PRI[PBY[b2.pid].rel] || PBY[a2.pid].i - PBY[b2.pid].i,
      ),
      per = Math.ceil(ms.length / xs.length);
    xs.forEach((x0, q) => {
      const side = x0 < 150 ? 0 : 1,
        k = side ? Math.round((300 - x0 - 18) / 12.2) : Math.round((x0 - 18) / 12.2),
        tie = {
          x: side ? 252 : 48,
          y: TIE_Y,
          fan: (k - 5) * 1.6 * (side ? -1 : 1),
          xi: (side ? -1 : 1) * (k - 5) * 1.15,
          ze: (k & 1 ? -1 : 1) * 2.4 * (1 - Math.abs(k - 5) / 6),
        };
      fill(mk("M", x0, 40, 400 + r() * 24, 0, "mix", tie), ms.slice(q * per, (q + 1) * per));
    });
  }

  {
    const FX = Array.from({ length: 12 }, (_, i) => 96 - i * 11.6),
      order = [];
    FX.forEach((x) => {
      order.push(x, 300 - x);
    });
    const per = Math.ceil(MEM.L1.length / order.length);
    order.forEach((x0, q) => {
      const side = x0 < 150 ? 0 : 1,
        k = Math.floor(q / 2),
        tie = {
          x: (side ? 314 : -14) + (side ? 1 : -1) * (k - 5.5) * 1.3,
          y: 286 + Math.abs(k - 5.5) * 1.2,
          fan: (5.5 - k) * 2.2 * (side ? -1 : 1),
        };

      const jx = (((q * 7919) % 97) / 97 - 0.5) * 5.6,
        jy = ((q * 4271) % 89) / 89,
        s = mk("F", x0 + jx, -20, 424 + r() * 22 + jy * 44, 0, "mix", tie);
      s.xc = 150 + (side ? 1 : -1) * (5.8 + k * 11.6);
      fill(s, MEM.L1.slice(q * per, (q + 1) * per));
    });
  }
  for (const s of S) s.pids = new Set(s.beads.map((bd) => bd.m && bd.m.pid));
  for (const s of S)
    for (const b of s.beads) {
      const m = b.m,
        o = {
          id: m.id,
          m,
          L: m.L,
          pid: m.pid,
          s,
          u: b.u,
          rad: b.rad,
          age: m.age || 0,
          text: m.text,
          d: s.d,
          z: s.z,
          sx: 0,
          sy: 0,
          wx: 0,
          wy: 0,
          hide: 0,
        };
      b.it = o;
      items[m.id] = o;
      list.push(o);
    }
  const rows = {};
  for (const s of S) {
    if (s.L === "B") continue;
    const key = s.L + s.side;
    (rows[key] = rows[key] || []).push(s);
  }
  for (const k in rows) rows[k].sort((a, b) => a.x0 - b.x0);

  const SED = [58, 104, 151, 198, 244].map((x) => ({ x, y: 444, z: 1.16 })),
    PUD = { x: 151, y: 459 };
  const SX = SED.map((o) => o.x),
    SY = 440,
    SYI = (i) => SED[i].y;

  const GLC = {
    kind: "cathedral",
    d: 0.5,
    rect: [113, 52, 74, 220],
    res: 1.4,
    floor: { d: DS, x: 150, y0: 420, y1: 478, wF: 62, wN: 280, sk: 0, ax: 64, ask: 50 },
    rayA: 0.14,
    volA: 0.05,
    glintN: 10,
    winA: 1.2,
    winBlur: 1,
    reflY: 420,
    props: () => SED.map((o) => [o.x, o.y, 22 * o.z, 16 * o.z]),
  };

  const NEWD = () => !TH.white && OPT.dbox === "new" && ready("sedD"),
    tileN = (r, i) => (TH.white ? sedTileW(r, i) : NEWD() ? sedTileD(r, i) : null);
  const NLID = () =>
    (TH.white ? ATLAS.sedW && ATLAS.sedW.extra.lids : ATLAS.sedD && ATLAS.sedD.extra.lids) || 1;
  let JS = null;
  const jewel = (i, f = 1) =>
      tileN(Math.round(f * (NLID() - 1)), i) || sedTile(0, i) || (JS || (JS = JEWEL.map((f2) => f2())))[i],
    jewelE = (i) => tileN(NLID(), i) || sedTile(2, i);
  const MOUTH = [10, 9, 9, 4.5, 6],
    JZ = 0.85;
  const FMOUTH = 6;
  items["S:0"] = {
    id: "S:0",
    L: "S",
    pid: "you",
    sx: 0,
    sy: 0,
    text: DEMO ? "梦：院子里的柿子树（不浮上来）" : "",
    d: DS,
    wx: SX[0],
    wy: SY - 4,
  };
  const spread = new Spread(MEM.links),
    focus = new Sp(ZB, 2.6, 0.62);

  const DUSTS = makeDust(220, 4040, DB - 0.05, DF + 0.3);
  let prevK = 0,
    ripples = [],
    extra = { old: 0, veto: 0, dream: 0, arch: 0 },
    light = null,
    NOW = 0,
    POSTER = 0;

  const restPt = (s, v0) => {
    const y = s.top + v0 * (s.y1 - s.top);
    if (y < s.y0) return [s.x0, y];
    const v = (y - s.y0) / (s.y1 - s.y0);
    if (!s.tie) return [s.x0 + (s.side ? 1 : -1) * s.open * Math.pow(v, 1.6), y];
    const vT = (s.tie.y - s.y0) / (s.y1 - s.y0),
      xi = s.tie.xi || 0,
      tx = s.tie.x + xi;

    if (v <= vT) {
      const w = v / vT,
        dx = tx - s.x0;
      return xi
        ? [s.x0 + dx * Math.pow(w, 1 + 1.2 * Math.min(1, Math.abs(dx) / 100)), y]
        : [s.x0 + (tx - s.x0) * Math.pow(w, 1.5) + Math.sin(w * Math.PI) * (s.side ? -3 : 3), y];
    }

    return [
      s.tie.x +
        xi * (1 + 0.9 * (1 - Math.exp(-(y - s.tie.y) / 16))) +
        s.tie.fan * Math.pow((v - vT) / (1 - vT), 1.2),
      y,
    ];
  };
  for (const s of S) {
    const P = [],
      N = 240;
    for (let i = 0; i <= N; i++) P.push(restPt(s, i / N));
    const A = [0];
    for (let i = 1; i <= N; i++) A.push(A[i - 1] + Math.hypot(P[i][0] - P[i - 1][0], P[i][1] - P[i - 1][1]));
    s.len = A[N];
    s.seg = s.len / s.n;
    s.p = [];
    s.rx = [];
    let i = 0;

    let La = 0;
    if (s.tie && s.L === "M") {
      for (let q = 1; q <= N; q++)
        if (P[q][1] >= s.tie.y) {
          La = A[q - 1] + ((A[q] - A[q - 1]) * (s.tie.y - P[q - 1][1])) / (P[q][1] - P[q - 1][1] || 1);
          break;
        }
      s.jT = Math.round((s.n * La) / s.len);
      s.segA = La / s.jT;
      s.segB = (s.len - La) / (s.n - s.jT);
    }
    for (let j = 0; j <= s.n; j++) {
      const L2 = s.segA ? (j <= s.jT ? j * s.segA : La + (j - s.jT) * s.segB) : j * s.seg;
      while (i < N - 1 && A[i + 1] < L2) i++;
      const f = clamp((L2 - A[i]) / (A[i + 1] - A[i] || 1), 0, 1),
        x = lerp(P[i][0], P[i + 1][0], f),
        y = lerp(P[i][1], P[i + 1][1], f);
      s.rx.push(x);
      s.p.push({ x, y, z: 0, vx: 0, vy: 0, vz: 0, ox: x, oy: y, oz: 0, cx: 0, cy: 0, cz: 0 });
    }
    if (s.tie && !s.segA) {
      let bj = 1,
        bd = 1e9;
      s.p.forEach((q, j) => {
        const d = Math.abs(q.y - s.tie.y);
        if (j && d < bd) {
          bd = d;
          bj = j;
        }
      });
      s.jT = bj;
    }
    if (s.tie) {
      s.tx = s.p[s.jT].x;
      s.ty = s.p[s.jT].y;
    }

    const u0 = (s.y0 - s.top) / s.len;
    if (u0 > 0)
      for (const b of s.beads) {
        b.u = u0 + b.u * (1 - u0);
        if (b.it) b.it.u = b.u;
      }

    if (false && s.tie && s.L === "M") {
      const uT = s.jT / s.n,
        gp = 16 / s.len,
        lo = uT - gp,
        base = u0 > 0 ? u0 : 0,
        sc2 = (lo - base + (1 - uT - gp)) / (1 - base);
      for (const b of s.beads) {
        let u = base + (b.u - base) * sc2;
        if (u > lo) u += 2 * gp;
        b.u = Math.min(0.985, u);
        if (b.it) b.it.u = b.u;
      }
    }

    const PAST = ["tinyP", "tinyM", "tinyL", "tinyS", "tinyA"];
    // Empty strings have no first bead to decorate.
    if (u0 > 0 && s.beads.length) {
      const DK =
          s.L === "B" ? ["seed", "tiny", "seed"] : ["tiny", "bugle", "tiny", "smoke", "tiny", "amberS"],
        sp = s.L === "B" ? 13 : 9,
        first = Math.min(...s.beads.map((b2) => b2.u)) * s.len;
      for (let L2 = first - sp * 1.2, k = 0; L2 > 4; L2 -= sp * (1 + (k++ % 3) * 0.25 + r() * 0.3))
        s.beads.push({
          m: null,
          deco: 1,
          k: TH.white && DK[k % DK.length] === "tiny" ? PAST[s.i % PAST.length] : DK[k % DK.length],
          u: L2 / s.len,
          rad: s.L === "B" ? 1.5 : 1.25 + r() * 0.4,
          cat: r() < 0.08,
        });
    }
  }

  const TIE = [0, 1].map((sd) => {
    const ss = S.filter((s2) => s2.L === "M" && s2.side === sd && s2.segA),
      x0 = sd ? 252 : 48,
      hx = sd ? 312 : -12,
      hy = TIE_Y - 12;
    for (const s2 of ss) s2.T = null;
    const b = { sd, ss, x0, y0: TIE_Y, x: x0, z: 0, vx: 0, vz: 0, hx, hy, L0: 0, ax: 0, ay: 1 };
    b.L0 = Math.hypot(x0 + (sd ? 7 : -7) - hx, TIE_Y - hy) + 3;
    for (const s2 of ss) s2.T = b;
    return b;
  });

  const windX = (x, y, t, gust) => {
    const A = 0.55 + 0.45 * Math.sin(t * 0.23) * Math.sin(t * 0.137 + 1);
    return (
      (Math.sin(x * 0.018 - t * 1.1) * 0.7 + Math.sin(x * 0.05 + y * 0.008 - t * 1.7 + 1.3) * 0.3) * 15 * A +
      gust * Math.sin(x * 0.02 - t * 2.6) * 110
    );
  };
  const windZ = (x, y, t, gust) =>
    (Math.sin(x * 0.023 - t * 0.9 + 2) * 0.7 + Math.sin(x * 0.061 - t * 1.4) * 0.3) * 12 +
    gust * Math.sin(x * 0.017 - t * 2.1 + 1) * 50;

  let tieF = 1;

  let CALM = 0;
  function stepRopes(h, t, gust0) {
    const GR = 900,
      SD = 0.9,
      DMP = 1 - (1.1 + 6 * CALM) * h,
      gust = gust0 * (1 - 0.8 * CALM),
      WK = 1 - 0.85 * CALM;

    for (const b of TIE) {
      let tug = 0;
      for (const s of b.ss) {
        const p = s.p,
          j = s.jT;
        tug += p[j + 2].x - p[j].x - (s.rx[j + 2] - s.rx[j]);
      }
      tug /= b.ss.length || 1;
      const ax = (b.x0 - b.x) * 40 + tug * 24 + windX(b.x0, b.y0, t, gust) * 0.12,
        az = -b.z * 30 + windZ(b.x0, b.y0, t, gust) * 0.1;
      b.vx = (b.vx + ax * h) * (1 - 2.4 * h);
      b.vz = (b.vz + az * h) * (1 - 2.4 * h);
      b.x = clamp(b.x + b.vx * h, b.x0 - 14, b.x0 + 14);
      b.z = clamp(b.z + b.vz * h, -9, 9);
    }
    for (const s of S) {
      const p = s.p,
        wk = s.L === "F" ? 1 : s.L === "M" ? 0.72 : 0.45,
        KS = s.L === "B" ? 3 : 2.2,
        tk = s.L === "F" ? tieF : 1,
        xTop = s.xc != null ? lerp(s.xc, s.x0, tk) : s.x0;
      p[0].x = xTop;
      s.tk = s.tie ? tk : 0;
      const Tb = s.T,
        off = Tb ? Tb.x - Tb.x0 : 0,
        oz = Tb ? Tb.z : 0;
      for (let j = 1; j <= s.n; j++) {
        const q = p[j],
          u = j / s.n,
          gj = Tb ? (j < s.jT ? Math.pow(j / s.jT, 1.5) : 1) : 0,
          rxj = (tk < 1 ? lerp(xTop, s.rx[j], tk) : s.rx[j]) + off * gj;
        const ax = windX(q.x, q.y, t, gust) * wk * WK * u + (rxj - q.x) * KS * (0.3 + u),
          az = windZ(q.x, q.y, t, gust) * wk * WK * u - (q.z - oz * gj) * KS * (0.3 + u);
        q.vx = (q.vx + ax * h) * DMP;
        q.vy = (q.vy + GR * h) * DMP;
        q.vz = (q.vz + az * h) * DMP;
        q.ox = q.x;
        q.oy = q.y;
        q.oz = q.z;
        q.x += q.vx * h;
        q.y += q.vy * h;
        q.z += q.vz * h;
      }
      if (s.tk > 0.02 && !Tb) {
        const q = p[s.jT];
        q.x = lerp(q.x, s.tx, s.tk);
        q.y = lerp(q.y, s.ty, s.tk);
        q.z *= 1 - s.tk;
      }
    }

    for (const k in rows) {
      const R = rows[k];
      for (let i = 0; i < R.length - 1; i++) {
        const A = R[i],
          B = R[i + 1],
          gm = Math.min(LAYER[A.L].rB * 1.7, 1e9);
        for (let j = 1; j <= Math.min(A.n, B.n); j++) {
          if (A.T ? j === A.jT : A.tk > 0.02 && Math.abs(j - A.jT) <= 2) continue;
          if (B.T ? j === B.jT : B.tk > 0.02 && Math.abs(j - B.jT) <= 2) continue;
          const a = A.p[j],
            b = B.p[j],
            rest = B.rx[j] - A.rx[j],
            g0 = Math.min(gm, rest * 0.8),
            gap = b.x - a.x;

          if (gap < g0 && Math.abs(a.z - b.z) < 6) {
            const push = (g0 - gap) * 0.5;
            a.x -= push;
            b.x += push;
            a.ox -= push * 0.85;
            b.ox += push * 0.85;
          }
        }
      }
    }

    for (const s of S) {
      const p = s.p;
      let sp = 0;
      if (!(s.tk > 0.02)) {
        for (let j = 1; j <= s.n; j++) {
          const a = p[j - 1],
            q = p[j],
            dx = q.x - a.x,
            dy = q.y - a.y,
            dz = q.z - a.z,
            d = Math.hypot(dx, dy, dz) || 1,
            k = s.seg / d;
          const nx = a.x + dx * k,
            ny = a.y + dy * k,
            nz = a.z + dz * k;
          q.cx = nx - q.x;
          q.cy = ny - q.y;
          q.cz = nz - q.z;
          q.x = nx;
          q.y = ny;
          q.z = nz;
        }
        for (let j = 1; j <= s.n; j++) {
          const q = p[j],
            nq = p[j + 1];
          q.vx = (q.x - q.ox) / h - (nq ? (SD * nq.cx) / h : 0);
          q.vy = (q.y - q.oy) / h - (nq ? (SD * nq.cy) / h : 0);
          q.vz = (q.z - q.oz) / h - (nq ? (SD * nq.cz) / h : 0);
          sp += Math.abs(q.vx);
        }
      } else if (s.T) {
        for (let it = 0; it < 4; it++)
          for (let j = 1; j <= s.jT; j++) {
            const a = p[j - 1],
              q = p[j],
              wa = j === 1 ? 0 : 1,
              W2 = wa + 1,
              dx = q.x - a.x,
              dy = q.y - a.y,
              dz = q.z - a.z,
              d = Math.hypot(dx, dy, dz) || 1,
              c2 = (d - s.segA) / d / W2;
            a.x += dx * c2 * wa;
            a.y += dy * c2 * wa;
            a.z += dz * c2 * wa;
            q.x -= dx * c2;
            q.y -= dy * c2;
            q.z -= dz * c2;
          }
      } else {
        const jT = s.jT,
          wT = 1 - s.tk;
        for (let it = 0; it < 4; it++)
          for (let j = 1; j <= jT; j++) {
            const a = p[j - 1],
              q = p[j],
              wa = j === 1 ? 0 : 1,
              wq = j === jT ? wT : 1,
              W2 = wa + wq;
            if (W2 <= 0) continue;
            const dx = q.x - a.x,
              dy = q.y - a.y,
              dz = q.z - a.z,
              d = Math.hypot(dx, dy, dz) || 1,
              c2 = (d - s.seg) / d / W2;
            a.x += dx * c2 * wa;
            a.y += dy * c2 * wa;
            a.z += dz * c2 * wa;
            q.x -= dx * c2 * wq;
            q.y -= dy * c2 * wq;
            q.z -= dz * c2 * wq;
          }

        for (let j = 1; j <= s.n; j++) {
          const q = p[j];
          q.cx = q.cy = q.cz = 0;
        }
        for (let j = jT + 1; j <= s.n; j++) {
          const a = p[j - 1],
            q = p[j],
            dx = q.x - a.x,
            dy = q.y - a.y,
            dz = q.z - a.z,
            d = Math.hypot(dx, dy, dz) || 1,
            k = s.seg / d,
            nx = a.x + dx * k,
            ny = a.y + dy * k,
            nz = a.z + dz * k;
          q.cx = nx - q.x;
          q.cy = ny - q.y;
          q.cz = nz - q.z;
          q.x = nx;
          q.y = ny;
          q.z = nz;
        }
        for (let j = 1; j <= s.n; j++) {
          const q = p[j],
            nq = j > jT ? p[j + 1] : null,
            dm = Math.abs(j - jT) < 4 ? 0.86 : j > jT ? 0.95 : 0.97;
          q.vx = ((q.x - q.ox) / h - (nq ? (SD * nq.cx) / h : 0)) * dm;
          q.vy = ((q.y - q.oy) / h - (nq ? (SD * nq.cy) / h : 0)) * dm;
          q.vz = ((q.z - q.oz) / h - (nq ? (SD * nq.cz) / h : 0)) * dm;
          sp += Math.abs(q.vx);
        }
      }
      s.speed = (s.speed || 0) * 0.9 + (sp / s.n) * 0.002;
    }

    for (const b of TIE) {
      let ex = 0,
        ez = 0;
      for (const s of b.ss) {
        const q = s.p[s.jT];
        ex += q.x - (b.x + s.tie.xi);
        ez += q.z - (b.z + s.tie.ze);
      }
      const N = b.ss.length + 8,
        dx = ex / N,
        dz = ez / N;
      b.x = clamp(b.x + dx, b.x0 - 14, b.x0 + 14);
      b.z = clamp(b.z + dz, -9, 9);
      b.vx += (dx / h) * 0.5;
      b.vz += (dz / h) * 0.5;
      for (const s of b.ss) {
        const p = s.p,
          jT = s.jT,
          q = p[jT];
        q.x = b.x + s.tie.xi;
        q.y = b.y0 + s.tie.ze * 0.25;
        q.z = b.z + s.tie.ze;

        for (let it = 0; it < 6; it++)
          for (let jj = 1; jj <= jT; jj++) {
            const j = it & 1 ? jT + 1 - jj : jj,
              a = p[j - 1],
              q2 = p[j],
              wa = j === 1 ? 0 : 1,
              wq = j === jT ? 0 : 1,
              W2 = wa + wq;
            if (W2 <= 0) continue;
            const dx2 = q2.x - a.x,
              dy2 = q2.y - a.y,
              dz2 = q2.z - a.z,
              d = Math.hypot(dx2, dy2, dz2) || 1,
              c2 = (d - s.segA) / d / W2;
            a.x += dx2 * c2 * wa;
            a.y += dy2 * c2 * wa;
            a.z += dz2 * c2 * wa;
            q2.x -= dx2 * c2 * wq;
            q2.y -= dy2 * c2 * wq;
            q2.z -= dz2 * c2 * wq;
          }
        for (let j = 1; j <= s.n; j++) {
          const q2 = p[j];
          q2.cx = q2.cy = q2.cz = 0;
        }
        for (let j = jT + 1; j <= s.n; j++) {
          const a = p[j - 1],
            q2 = p[j],
            dx2 = q2.x - a.x,
            dy2 = q2.y - a.y,
            dz2 = q2.z - a.z,
            d = Math.hypot(dx2, dy2, dz2) || 1,
            k = s.segB / d,
            nx = a.x + dx2 * k,
            ny = a.y + dy2 * k,
            nz = a.z + dz2 * k;
          q2.cx = nx - q2.x;
          q2.cy = ny - q2.y;
          q2.cz = nz - q2.z;
          q2.x = nx;
          q2.y = ny;
          q2.z = nz;
        }

        let sp = 0;
        for (let j = 1; j <= s.n; j++) {
          const q2 = p[j],
            nq = j > jT ? p[j + 1] : null,
            dm = Math.abs(j - jT) < 2 ? 0.93 : j > jT ? 0.95 : 0.97;
          q2.vx = ((q2.x - q2.ox) / h - (nq ? (SD * nq.cx) / h : 0)) * dm;
          q2.vy = ((q2.y - q2.oy) / h - (nq ? (SD * nq.cy) / h : 0)) * dm;
          q2.vz = ((q2.z - q2.oz) / h - (nq ? (SD * nq.cz) / h : 0)) * dm;
          sp += Math.abs(q2.vx);
        }
        s.speed = (s.speed || 0) * 0.9 + (sp / s.n) * 0.002;
      }
    }
  }
  const at = (s, u) => {
    const f = clamp(u, 0, 1) * s.n,
      i = Math.min(s.n - 1, Math.floor(f)),
      a = s.p[i],
      b = s.p[i + 1],
      v = f - i;
    return [lerp(a.x, b.x, v), lerp(a.y, b.y, v), lerp(a.z, b.z, v)];
  };
  const kickAt = (s, u, vx, vz = 0) => {
    const j = clamp(Math.round(u * s.n), 1, s.n);
    for (const [k2, w] of [
      [j - 2, 0.3],
      [j - 1, 0.65],
      [j, 1],
      [j + 1, 0.65],
      [j + 2, 0.3],
    ]) {
      const q = s.p[k2];
      if (!q || k2 === 0) continue;
      q.vx += vx * w;
      q.vz += vz * w;
    }
  };
  const blur = (z) => BL * Math.abs(z - focus.v);

  const LV = [0, 0.7, 1.4],
    LVS = [2, 1.3, 1],
    LVA = [1, 0.86, 0.72];

  const LVL = { F: [1, 0.82, 0.7], M: [1, 0.9, 0.8], B: [1, 1, 1] };

  const PAGE = 1024,
    PAGES = [[], [], []],
    CACHE = {};
  let cacheV = -1;
  function slot(lv, w, h) {
    const L = PAGES[lv];
    let P = L[L.length - 1];
    if (P && P.x + w > PAGE) {
      P.x = 0;
      P.y += P.rowH + 2;
      P.rowH = 0;
    }
    if (!P || P.y + h > PAGE) {
      P = { cv: canvas(PAGE), x: 0, y: 0, rowH: 0 };
      P.g = P.cv.getContext("2d");
      L.push(P);
    }
    const r = { P, x: P.x, y: P.y };
    P.x += w + 2;
    P.rowH = Math.max(P.rowH, h);
    return r;
  }
  function pieces(s, lv) {
    if (cacheV !== VISV) {
      for (const k in CACHE) delete CACHE[k];
      for (const L of PAGES) {
        for (const P of L) {
          P.cv.width = 1;
          P.cv.height = 1;
        }
        L.length = 0;
      }
      cacheV = VISV;
    }

    if (!ready("beads")) return [];
    const key = s.i + "|" + lv;
    if (CACHE[key]) return CACHE[key];
    const len = s.len,
      out = [],
      b = LV[lv],
      sc = LVS[lv],
      la = LVL[s.L] ? LVL[s.L][lv] : 1;
    for (let k = 0; k < s.K; k++) {
      const u0 = k / s.K,
        u1 = (k + 1) / s.K,
        bs = s.beads.filter((bd) => bd.u >= u0 && bd.u < u1);
      if (!bs.length) {
        out.push(null);
        continue;
      }

      const mr = Math.max(...bs.map((bd) => bd.rad)),
        pad = TH.white ? Math.max(mr * 1.9, (mr + b) * 1.15) + 3 : mr + b + 3,
        w = pad * 2,
        top = Math.min(...bs.map((bd) => bd.u)) * len - pad - u0 * len,
        bot = Math.max(...bs.map((bd) => bd.u)) * len + pad - u0 * len,
        h2 = bot - top;
      const sw = Math.max(2, Math.ceil(w * sc)),
        sh = Math.max(2, Math.ceil(h2 * sc)),
        R = slot(lv, sw, sh),
        g = R.P.g;
      g.save();
      g.beginPath();
      g.rect(R.x, R.y, sw, sh);
      g.clip();
      g.setTransform(sc, 0, 0, sc, R.x + pad * sc, R.y - top * sc);
      const sv = { ex: CUR.ex, ey: CUR.ey, ez: CUR.ez };
      CUR.ex = CX;
      CUR.ey = CY;
      CUR.ez = 1;
      PIECE = true;
      for (const bd of bs)
        beadDraw(g, bd, 0, (bd.u - u0) * len, b, (bd.cat ? Math.max(0.95, LVA[lv]) : LVA[lv]) * la);
      PIECE = false;
      Object.assign(CUR, sv);
      g.restore();
      out.push({ cv: R.P.cv, sx: R.x, sy: R.y, sw, sh, x: -pad, y: top, w, h: h2, u0, u1 });
    }
    return (CACHE[key] = out);
  }

  let warmQ = null;
  function prewarm(budget) {
    if (warmQ === null) {
      warmQ = [];
      for (const lv of [1, 2, 0]) for (const s of S) if (s.L !== "B" || lv === 0) warmQ.push([s, lv]);
    }
    const t0 = performance.now();
    while (warmQ.length && performance.now() - t0 < budget) {
      const [s, lv] = warmQ.pop();
      pieces(s, lv);
    }
  }

  let PIECE = false,
    FPT = null;
  const CORE_TINT = [
    "176,212,246",
    "226,206,176",
    "240,96,100",
    "250,196,104",
    "190,150,250",
    "250,170,200",
    "150,232,196",
    "150,200,255",
  ];

  const FIRE = TH.white ? ["255,250,240"] : [...FIRE_C, "255,250,240"];

  const ZQ = new Map();
  let GZ = 0,
    CFLAT = 0;
  function initZQ() {
    const B = S.filter((s) => s.L === "B" && s.beads.some((bd) => bd.m)).sort((p, q) => p.x0 - q.x0);
    B.forEach((s, k) => {
      s.zq = (k * 0.618034) % 1;
      for (const bd of s.beads) if (bd.m) ZQ.set(bd.m.id, s.zq);
    });
  }

  let SPECK = null;
  const speckSpr = () => {
    if (SPECK) return SPECK;
    const cv = canvas(48, 12),
      g = cv.getContext("2d"),
      gr = g.createLinearGradient(5, 0, 43, 0);
    [
      ["255,70,70", 0],
      ["255,160,60", 0.17],
      ["255,236,96", 0.34],
      ["110,255,140", 0.52],
      ["80,206,255", 0.69],
      ["128,120,255", 0.85],
      ["206,96,255", 1],
    ].forEach(([c2, s]) => gr.addColorStop(s, "rgb(" + c2 + ")"));
    g.fillStyle = gr;
    g.fillRect(0, 0, 48, 12);
    g.globalCompositeOperation = "destination-in";
    g.setTransform(1, 0, 0, 0.25, 0, 0);
    const m = g.createRadialGradient(24, 24, 0, 24, 24, 24);
    m.addColorStop(0, "rgba(0,0,0,1)");
    m.addColorStop(0.5, "rgba(0,0,0,.75)");
    m.addColorStop(1, "rgba(0,0,0,0)");
    g.fillStyle = m;
    g.fillRect(0, 0, 48, 48);
    return (SPECK = cv);
  };

  let SUNC = null,
    SUNC_T = -1,
    SUNC_IDLE = null;

  const sunSpr = () =>
    SUNC ||
    (SUNC = (() => {
      const W2 = 128,
        H2 = 40,
        cv = canvas(W2, H2),
        q = cv.getContext("2d"),
        im = q.createImageData(W2, H2),
        D = im.data;

      const hsl = (hh, ss, ll) => {
        const f = (n) => {
          const k = (n + hh / 30) % 12,
            a = ss * Math.min(ll, 1 - ll);
          return ll - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
        };
        return [f(0), f(8), f(4)];
      };
      for (let j = 0; j < H2; j++) {
        const v = (j + 0.5) / H2 - 0.5;
        for (let i = 0; i < W2; i++) {
          const u = (i + 0.5) / W2,
            t = clamp((u - 0.12) / 0.76, 0, 1),
            along = Math.exp(-Math.pow(u - 0.5, 2) / (2 * 0.2 * 0.2)),
            wdt = 0.17 + 0.05 * Math.sin(Math.PI * t),
            cross = Math.exp(-(v * v) / (2 * wdt * wdt));
          const c3 = hsl(t * 275, 0.95, 0.56),
            wht = 0.28 * Math.exp(-Math.pow(t - 0.45, 2) / 0.03),
            o = (j * W2 + i) * 4;
          D[o] = 255 * lerp(c3[0], 1, wht);
          D[o + 1] = 255 * lerp(c3[1], 1, wht);
          D[o + 2] = 255 * lerp(c3[2], 1, wht);
          D[o + 3] = 255 * along * cross;
        }
      }
      q.putImageData(im, 0, 0);
      return cv;
    })());

  const SUNV = new Map();

  function sunList(c, K) {
    if (SUNC_T === NOW) return SUNC_L;
    const dt = SUNC_T < 0 ? 0.016 : clamp(NOW - SUNC_T, 0, 0.1);
    SUNC_T = NOW;
    const out = [];
    if (!SUNC_IDLE)
      SUNC_IDLE = list.filter((it) => hashS(it.id) % 1000 < (it.L === "L3" ? 260 : it.L === "L2" ? 70 : 12));
    const Lw = c.P(0.5, 150, 168),
      fy0 = c.P(DS, 150, 421)[1],
      fy1 = c.P(DS, 150, 468)[1],
      sL = c.P(0.76, 46, 200)[0],
      sR = c.P(0.76, 254, 200)[0],
      kS = c.s(DS),
      kD = c.s(0.76),
      kz = 1 - Math.exp(-dt / 1.6);
    const put = (it, a0, h, key) => {
      const dx = it.sx - Lw[0],
        dy = it.sy - Lw[1];
      if (dy < 8) return;

      let V = SUNV.get(key);
      if (!V) {
        V = { ax: it.sx, ay: it.sy };
        SUNV.set(key, V);
      }
      V.ax += (it.sx - V.ax) * kz;
      V.ay += (it.sy - V.ay) * kz;
      V.t = NOW;
      const sc = it.L === "L1" ? c.s(DF) : it.L === "L2" ? c.s(DM) : c.s(DB),
        sw = clamp((it.sx - V.ax) / sc, -4, 4);
      const h2 = (h * 7.77) % 1,
        h3 = (h * 13.13) % 1,
        h4 = (h * 5.31) % 1;

      const ph = h * 6.283 + sw * 0.3 + NOW * (0.05 + 0.05 * h2) + (TILT.a || 0) * (1.5 + h3),
        on = Math.pow(Math.max(0, Math.cos(ph)), 2.5);
      if (on < 0.02 && !(V.ra > 0.02)) return;
      const fr = it.L === "L1" ? 0.55 + 0.4 * h : it.L === "L2" ? 0.3 + 0.35 * h : 0.08 + 0.25 * h,
        fy = lerp(fy0, fy1, fr);
      if (fy <= it.sy + 4) return;

      let k = (fy - it.sy) / dy,
        x = it.sx + dx * k * 0.5 + sw * 1.6 * kS,
        y = fy,
        where = "floor",
        len = (14 + 12 * h) * kS * (0.75 + 0.35 * Math.sin(ph + 1.1)),
        flat = 0.42,
        ang = Math.atan2(dy, dx * 1.6) + (h3 - 0.5) * 1.2 + sw * 0.04;

      const xd = V.ax + (V.ax - Lw[0]) * k * 0.5;
      if ((xd < sL || xd > sR) && h > 0.42) {
        const xb = (xd < sL ? sL - h2 * 46 : sR + h2 * 46) + sw * 1.2 * kD;
        k = (xb - it.sx) / (dx || 1);
        x = xb;
        y = it.sy + dy * k + (h3 - 0.5) * 60;
        where = "side";
        len = (12 + 10 * h) * kD * (0.75 + 0.35 * Math.sin(ph + 1.1));
        flat = 1;
        ang = Math.atan2(dy, dx) + Math.PI / 2 + (h2 - 0.5) * 2 + sw * 0.04;
        if (y > fy0 + 6 || y < 30) return;
      }
      if (x < -20 || x > W + 20) return;

      const ka = 1 - Math.exp(-dt / 0.15),
        ta = a0 * Math.pow(on, 0.7) * K;
      if (V.rx == null || V.rw !== where) {
        V.rx = x;
        V.ry = y;
        V.ra = V.rw === where ? V.ra : 0;
        V.rw = where;
      }
      V.rx += (x - V.rx) * ka;
      V.ry += (y - V.ry) * ka;
      V.ra += (ta - V.ra) * ka;
      if (V.ra < 0.015) return;
      out.push([V.rx, V.ry, len * 1.25, len * (0.32 + 0.16 * h4), ang, flat, V.ra, where, key, sw, h]);
    };
    const seen = new Set(),
      lit = [];
    for (const id in spread.act) {
      const a = spread.act[id];
      if (a > 0.08 && items[id] && !(items[id].hide > 0.5) && items[id].sx) lit.push([a, items[id]]);
    }
    lit.sort((p, q) => q[0] - p[0]);
    for (const [a, it] of lit.slice(0, 26)) {
      const h = (hashS(it.id) % 997) / 997;
      seen.add(it.id);
      put(it, Math.min(1, a * 1.5) * 0.7, h, it.id + "a");
      put(it, Math.min(1, a * 1.5) * 0.55, (h * 7.31) % 1, it.id + "b");
    }
    for (const it of SUNC_IDLE) {
      if (seen.has(it.id) || it.hide > 0.5 || !it.sx) continue;
      const h = (hashS(it.id) % 997) / 997;
      put(it, 0.62 * (it.vf == null ? 1 : Math.min(1, it.vf * 1.4)), h, it.id);
    }
    if (SUNV.size > 800) for (const [k2, v] of SUNV) if (NOW - v.t > 3) SUNV.delete(k2);
    return (SUNC_L = out);
  }
  let SUNC_L = [];

  let CAU = null;
  const CAU_C = new Map();
  const cauImg = () => {
    if (typeof ATLAS === "undefined" || !ATLAS.caust) return null;
    if (!CAU) {
      CAU = new Image();
      CAU.src = ATLAS.caust.url;
      CAU.onload = cauWarm;
    }
    return CAU.complete && CAU.naturalWidth > 0 ? CAU : null;
  };

  const cauWarm = () => {
    const X = ATLAS.caust.extra,
      rows = (ATLAS.caust.meta && ATLAS.caust.meta.rows) || 1,
      N = rows * X.frames,
      idle = window.requestIdleCallback || ((f) => setTimeout(f, 80));
    let k = 0;
    const step = () => {
      for (let j = 0; j < 10 && k < N; j++, k++) cauWin(CAU, Math.floor(k / X.frames), k % X.frames);
      if (k < N) idle(step);
    };
    idle(step);
  };

  const cauWin = (im, row, f) => {
    const key = row * 1000 + f;
    let cv = CAU_C.get(key);
    if (cv) return cv;
    const n = ATLAS.caust.extra.tile;
    cv = canvas(n);
    const q = cv.getContext("2d");
    q.drawImage(im, f * n, row * n, n, n, 0, 0, n, n);
    q.globalCompositeOperation = "source-atop";
    q.fillStyle = "rgba(255,253,250,.3)";
    q.fillRect(0, 0, n, n);
    q.globalCompositeOperation = "destination-in";
    const gr = q.createRadialGradient(n / 2, n / 2, 0, n / 2, n / 2, n / 2);
    gr.addColorStop(0, "rgba(0,0,0,1)");
    gr.addColorStop(0.5, "rgba(0,0,0,.9)");
    gr.addColorStop(1, "rgba(0,0,0,0)");
    q.fillStyle = gr;
    q.fillRect(0, 0, n, n);
    CAU_C.set(key, cv);
    return cv;
  };
  function sunDraw(c, where, K) {
    if (!TH.white || K < 0.02) return;
    const L = sunList(c, K);
    if (!L.length) return;
    const g = c.g,
      S = c.S,
      o = g.globalCompositeOperation,
      ci = cauImg(),
      im = ci ? null : sunSpr();
    g.globalCompositeOperation = "source-over";
    const X = ci ? ATLAS.caust.extra : null,
      CF = X ? X.frames : 0,
      NW = X ? X.wins || 1 : 0,
      NS = X ? X.shapes || 1 : 0;
    for (const [x, y, len, wid, ang, flat, a, w2, key, sw, h] of L) {
      if (w2 !== where || a < 0.015) continue;
      g.setTransform(S, 0, 0, S, S * x, S * y);
      g.scale(1, flat);
      g.rotate(ang);
      if (!ci) {
        g.globalAlpha = Math.min(0.68, a * 1.15);
        g.drawImage(im, -len / 2, -wid / 2, len, wid);
        continue;
      }

      const h2 = (h * 7.77) % 1,
        h3 = (h * 13.13) % 1,
        h4 = (h * 5.31) % 1,
        row = (NS > 1 && h3 > 0.55 ? 1 : 0) * NW + (Math.floor(h4 * NW) % NW);
      const fp = h * 6.283 + sw * 0.45 + NOW * (0.05 + 0.05 * h2) + (TILT.a || 0) * (1.2 + h3),
        ft = (CF - 1) * (0.5 + 0.5 * Math.sin(fp)),
        f0 = Math.floor(ft),
        f1 = Math.min(CF - 1, f0 + 1),
        fw = ft - f0,
        D = Math.min(len * 2, 56);
      const A = Math.min(0.34, a * 0.7);
      g.globalAlpha = A * (1 - fw);
      g.drawImage(cauWin(ci, row, f0), -D / 2, -D / 2, D, D);
      if (fw > 0.02) {
        g.globalAlpha = A * fw;
        g.drawImage(cauWin(ci, row, f1), -D / 2, -D / 2, D, D);
      }
    }
    g.globalAlpha = 1;
    g.globalCompositeOperation = o;
    c.scr();
  }

  let IDLE_SPK = null,
    LAST_SPK = [];

  function speckList(c, lightIn) {
    const out = [],
      now = NOW;
    if (!IDLE_SPK)
      IDLE_SPK = list.filter((it) => (it.L === "L1" || it.L === "L2") && hashS(it.id) % 1000 < 60);
    const lit = [];
    for (const id in spread.act) {
      const a = spread.act[id];
      if (a > 0.08 && items[id] && !(items[id].hide > 0.5) && items[id].sx) lit.push([a, items[id]]);
    }
    lit.sort((p, q) => q[0] - p[0]);
    const seen = new Set();

    for (const [a, it] of lit.slice(0, 30)) {
      const L = lightIn(it.sx, it.sy)[0],
        h = (hashS(it.id) % 997) / 997,
        v = Math.min(1, a * 1.6) * (0.45 + 0.55 * Math.min(1, L * 1.4));
      seen.add(it.id);
      out.push([it.sx, it.sy, v, h, it.L], [it.sx, it.sy, v * 0.7, (h * 7.31) % 1, it.L]);
    }
    for (const it of IDLE_SPK) {
      if (seen.has(it.id) || it.hide > 0.5 || !it.sx) continue;
      const h = (hashS(it.id) % 997) / 997,
        fl = Math.pow(Math.max(0, Math.sin(now * (0.35 + h * 0.5) + h * 40)), 8);
      if (fl < 0.04) continue;
      const L = lightIn(it.sx, it.sy)[0];
      if (L < 0.1) continue;
      out.push([it.sx, it.sy, fl * Math.min(1, L * 1.3) * 0.7, h, it.L]);
    }
    return out;
  }

  function speckDraw(c, SPK, L0, where, A = 1) {
    if (!SPK.length || A < 0.02) return;
    const g = c.g,
      im = speckSpr(),
      o = g.globalCompositeOperation,
      S = c.S;
    g.globalCompositeOperation = TH.white ? "multiply" : "lighter";
    const fy0 = c.P(DS, 150, 422)[1],
      fy1 = c.P(DS, 150, 466)[1],
      kS = c.s(DS),
      kB = c.s(DB);
    for (const [bx, by, a0, h, L] of SPK) {
      const dx = bx - L0[0],
        dy = Math.max(20, by - L0[1]);
      let x, y, w, ang, fl;
      if (where === "wall") {
        if (L === "L1" && h > 0.5) continue;
        const k2 = 0.07 + 0.09 * h;
        x = bx + dx * k2 + (h - 0.5) * 14;
        y = by + dy * k2 * 0.5 + 5 + h * 6;
        w = (7 + 5 * h) * kB;
        ang = Math.atan2(dy, dx) + Math.PI / 2 + (h - 0.5) * 0.8;
        fl = 1;
      } else {
        const fr = L === "L1" ? 0.62 + 0.3 * h : L === "L2" ? 0.35 + 0.3 * h : 0.12 + 0.2 * h,
          fy = lerp(fy0, fy1, fr);
        if (fy <= by) continue;
        const k2 = (fy - by) / dy;
        x = bx + dx * k2 + (h - 0.5) * 10;
        y = fy;
        w = (10 + 7 * h) * kS;
        ang = (h - 0.5) * 0.5;
        fl = 0.45;
      }
      if (x < -10 || x > W + 10) continue;
      const a = a0 * A * (where === "wall" ? 0.75 : 0.9);
      if (a < 0.01) continue;
      const ca = Math.cos(ang),
        sa = Math.sin(ang),
        hw = w / 2,
        hh = w / 8;
      g.globalAlpha = Math.min(1, a);
      g.setTransform(S * ca, S * sa * fl, -S * sa, S * ca * fl, S * x, S * y);
      g.drawImage(im, -hw, -hh, w, w / 4);
    }
    g.globalAlpha = 1;
    g.globalCompositeOperation = o;
    c.scr();
  }
  let SHD_WC = null;
  const SHD_W = () =>
    SHD_WC ||
    (SHD_WC = radial(
      "146,146,162",
      [
        [0, 1],
        [0.45, 0.75],
        [0.8, 0.25],
        [1, 0],
      ],
      48,
    ));
  let HALO_WC = null;
  const HALO_W = () =>
    HALO_WC ||
    (HALO_WC = radial(
      "255,255,255",
      [
        [0, 1],
        [0.42, 0.95],
        [0.62, 0.45],
        [1, 0],
      ],
      64,
    ));
  function coreGem(g, bd, x, y, b, a) {
    const m = bd.m,
      h = m ? (hashS(m.id) % 997) / 997 : bd.u,
      kind = TH.white
        ? h < 0.2
          ? 0
          : h < 0.32
            ? 5
            : h < 0.44
              ? 6
              : h < 0.56
                ? 7
                : h < 0.7
                  ? 3
                  : h < 0.82
                    ? 4
                    : 2
        : h < 0.6
          ? 0
          : h < 0.8
            ? 3
            : h < 0.92
              ? 4
              : 1,
      zq = m ? (ZQ.get(m.id) || 0) * (1 - CFLAT) : 0,
      dz = Math.abs(zq - GZ * (1 - CFLAT));

    const r = bd.rad * (bd.big || 1) * (1 - 0.14 * zq) * (1 + 0.24 * POSTER),
      aa = a * (1 - 0.22 * zq),
      bb = b + dz * 0.4,
      sh = clamp(1 - (bb - 0.8) / 2.6, 0, 1),
      so = clamp((bb - 0.12) / 1.1, 0, 1);

    if (sh > 0.01) {
      const ft = NOW * 0.55 + h * 9 + (TILT.a * 1.9 + TILT.e * 1.1) * (0.55 + 0.9 * h),
        o = g.globalCompositeOperation,
        A = aa * sh;

      if (TH.white && so < 0.98) {
        const hw = r * (FX.on ? 1.35 : 2.3);
        g.globalAlpha = Math.min(1, (FX.on ? 0.55 : 0.7) * A * (1 - so));
        g.drawImage(HALO_W(), x - hw, y - hw, hw * 2, hw * 2);
        g.globalAlpha = 1;
      }

      const grot = TH.white ? (h - 0.5) * 0.5 : (h - 0.5) * 0.35;
      if (so < 0.98) {
        gemSpr(g, kind, x, y, r * 3.1, ft, A * (1 - so), grot, h * 16, FX.on ? 0 : 1.8 * (1 - so));
        if (!TH.white) {
          g.globalCompositeOperation = "lighter";
          gemSpr(
            g,
            kind,
            x,
            y,
            r * 3.1,
            ft,
            A * (FX.on ? 0.4 : 0.6) * (1 - so) * (1 - 0.45 * zq),
            0,
            h * 16,
            0,
          );
          g.globalCompositeOperation = o;
        }
      }

      if (so < 0.7) bail(g, x, y, r * 1.3, grot, A * (1 - so / 0.7));

      if (so > 0.02 && TH.white) bokeh(g, x, y, r * 1.5, A * so * 0.9, CORE_TINT[kind]);
      if (so > 0.02) {
        gemSoft(g, kind, x, y, r * 3.1 * (1 + 0.06 * so), ft, A * so * (TH.white ? 0.22 : 0.5), h * 16);
        if (!TH.white) {
          g.globalCompositeOperation = "lighter";
          gemSoft(g, kind, x, y, r * 3.1 * (1 + 0.06 * so), ft, A * so * 0.75 * (1 - 0.3 * zq), h * 16);
          g.globalCompositeOperation = o;
        }
      }

      if (!FX.on) glow(g, x, y, r * 2.8, 0.16 * A, SPR.warm);
      const ph = NOW * 0.9 + h * 40 + TILT.a * (3 + 4 * h),
        k = Math.pow(Math.sin(ph) * 0.5 + 0.5, 16 - 9 * TILT.v);
      if (!FX.on && TH.white) {
        if (so < 0.6)
          fireFacets(
            g,
            x,
            y,
            r * 1.35,
            A * 0.8 * (1 - so * 1.6) * (0.25 + 0.75 * Math.pow(Math.sin(ph * 0.7) * 0.5 + 0.5, 3)),
            h,
            ph,
          );
      } else if (!FX.on && k > 0.03 && so < 0.5)
        star(
          g,
          x - r * 0.4,
          y - r * 0.5,
          r * 1.7,
          k * A * 0.9 * (1 - so * 2),
          FIRE[(Math.floor(ph / 6.2832 + 0.25) + Math.floor(h * 97)) % FIRE.length],
        );
    }
    if (sh < 1) bokeh(g, x, y, r + bb, aa * (1 - sh) * 0.95, CORE_TINT[kind]);
  }

  function sparkleBead(g, x, y, r, b, t, seed, a) {
    const k = Math.pow(
      Math.sin(t * 0.8 + seed * 12.9898 + x * 0.05 + CUR.ex * 0.08 + TILT.a * (2 + (seed % 1) * 3)) * 0.5 +
        0.5,
      (TH.white ? 9 : 26) - (TH.white ? 4 : 10) * TILT.v,
    );
    if (k < 0.05) return;

    if (TH.white) {
      if (b < 2.2)
        fireFacets(
          g,
          x,
          y,
          r * 1.3,
          Math.min(1, k * a * 1.9 * (1.2 - b / 2.4)),
          seed % 1,
          t * 0.8 + seed * 12.9898 + TILT.a * 3,
        );
      return;
    }
    if (b < 1.6) glow(g, x - r * 0.3, y - r * 0.35, r * 2, k * a * (1.15 - b / 2), SPR.glint);
    else glow(g, x, y, r + b * 0.9, k * a * 0.32 * Math.min(1, (b - 0.6) / 2), SPR.moon);
  }
  function beadDraw(g, bd, x, y, b, a) {
    const m = bd.m;
    if (!m) {
      gem(g, bd.k, x, y, bd.rad, b, a * 0.75);
      return;
    }
    const hid = hidden(m.pid),
      aa = a * (hid ? 0.45 : 1);
    if (m.L === "L3") {
      if (PIECE) return;
      coreGem(g, bd, x, y, b, aa);
      return;
    }
    const lit = bd.lit || 0,
      k = beadOf(m.pid),
      old = (m.L === "L1" ? clamp((m.age - 0.25) / 0.5, 0, 1) : 0) * (1 - lit),
      base = m.L === "L1" ? lerp(0.9 - 0.35 * m.age, 1, lit) : 1;
    if (hid || old >= 0.99) gem(g, hid ? k : k + "_f", x, y, bd.rad, b, aa * base);
    else {
      gem(g, k, x, y, bd.rad, b, aa * base * (1 - old));
      if (old > 0.01) gem(g, k + "_f", x, y, bd.rad, b, aa * base * old);
    }
  }

  const VAL = {};
  function valance(lv) {
    if (VAL[lv]) return VAL[lv];
    if (!ready("beads")) return null;
    const x0 = -60,
      y0 = -24,
      w = 420,
      h = 74,
      sc = LVS[lv],
      b = LV[lv],
      cv = canvas(Math.ceil(w * sc), Math.ceil(h * sc)),
      g = cv.getContext("2d"),
      rr = rng(7);
    g.setTransform(sc, 0, 0, sc, -x0 * sc, -y0 * sc);
    const sv = { ex: CUR.ex, ey: CUR.ey, ez: CUR.ez };
    CUR.ex = CX;
    CUR.ey = CY;
    CUR.ez = 1;
    for (const [hy, off, sag, ks, pk] of [
      [-8, 26, 26, ["smoke", "tiny"], "amberS"],
      [3, 0, 18, ["tiny", "bugle", "tiny", "seed"], "crys"],
    ]) {
      for (let hx = -52 + off; hx < 352; hx += 52) {
        const n = 10,
          ax = hx,
          bx = hx + 52;
        g.strokeStyle = lc(0.18);
        g.lineWidth = 0.4;
        g.beginPath();
        for (let i = 0; i <= 16; i++) {
          const u = i / 16,
            x = lerp(ax, bx, u),
            y = hy + sag * 4 * u * (1 - u);
          i ? g.lineTo(x, y) : g.moveTo(x, y);
        }
        g.stroke();
        for (let i = 1; i < n; i++) {
          const u = i / n,
            x = lerp(ax, bx, u),
            y = hy + sag * 4 * u * (1 - u);
          gem(g, ks[i % ks.length], x, y, ks[i % ks.length] === "bugle" ? 1.7 : 1.6 + rr() * 0.4, b, LVA[lv]);
        }
        g.beginPath();
        g.moveTo(ax, hy);
        g.lineTo(ax, hy + 8);
        g.stroke();
        gem(g, pk, ax, hy + 12, pk === "crys" ? 3.3 : 2.3, b, LVA[lv]);
      }
    }
    Object.assign(CUR, sv);
    return (VAL[lv] = { cv, x: x0, y: y0, w, h });
  }

  const LIGHT = [150, -70];

  let ARCH_M = null;
  const archMoon = () => {
    if (ARCH_M) return ARCH_M;
    const w = 108,
      h = 268,
      S2 = 2,
      cv = canvas(w * S2, h * S2),
      q = cv.getContext("2d");
    q.scale(S2, S2);
    const arch = (x0, x1, y0, y1) => {
      const cx = (x0 + x1) / 2,
        r = x1 - x0;
      q.beginPath();
      q.moveTo(x0, y1);
      q.lineTo(x0, y0 + r * 0.55);
      q.quadraticCurveTo(x0, y0 + r * 0.08, cx, y0);
      q.quadraticCurveTo(x1, y0 + r * 0.08, x1, y0 + r * 0.55);
      q.lineTo(x1, y1);
      q.closePath();
    };
    const gr = q.createLinearGradient(0, 20, 0, h);
    gr.addColorStop(0, "rgba(206,218,236,.9)");
    gr.addColorStop(0.5, "rgba(176,190,214,.6)");
    gr.addColorStop(1, "rgba(120,134,160,.12)");
    q.fillStyle = gr;
    arch(18, 90, 20, 258);
    q.fill();
    q.globalCompositeOperation = "destination-out";
    q.fillStyle = "rgba(0,0,0,.7)";
    q.fillRect(41, 70, 3, 190);
    q.fillRect(64, 70, 3, 190);
    q.fillRect(18, 150, 72, 3);
    arch(30, 78, 34, 70);
    q.lineWidth = 2;
    q.stroke();
    const b = canvas(cv.width, cv.height),
      bq = b.getContext("2d");
    if ("filter" in bq) {
      bq.filter = "blur(9px)";
      bq.drawImage(cv, 0, 0);
    } else {
      const sm = canvas(cv.width >> 3, cv.height >> 3);
      sm.getContext("2d").drawImage(cv, 0, 0, sm.width, sm.height);
      bq.drawImage(sm, 0, 0, cv.width, cv.height);
    }
    return (ARCH_M = b);
  };

  function shaft(g, lv, t, az = 0, rgb = WARM, soft = false) {
    const o = g.globalCompositeOperation;
    g.globalCompositeOperation = "lighter";
    for (const [w0, w1, a] of soft
      ? [
          [40, 150, 0.028],
          [22, 92, 0.04],
          [10, 46, 0.05],
        ]
      : [
          [22, 92, 0.05],
          [10, 46, 0.07],
        ]) {
      const gr = g.createLinearGradient(0, LIGHT[1], 0, 360);
      gr.addColorStop(0, col(rgb, a * lv * 1.4 * (TH.white ? 2 : 1)));
      gr.addColorStop(0.55, col(rgb, a * lv * 0.6 * (TH.white ? 2 : 1)));
      gr.addColorStop(1, col(rgb, 0));
      g.fillStyle = gr;
      const sw = Math.sin(t * 0.23) * 3 + az * 40;
      g.beginPath();
      g.moveTo(LIGHT[0] - w0 * 0.5, LIGHT[1]);
      g.lineTo(LIGHT[0] + w0 * 0.5, LIGHT[1]);
      g.lineTo(LIGHT[0] + w1 + sw, 360);
      g.lineTo(LIGHT[0] - w1 + sw, 360);
      g.closePath();
      g.fill();
    }
    g.globalCompositeOperation = o;
  }

  function tieBand(g, side, a, sharp) {
    const ss = S.filter((s2) => s2.L === "M" && s2.side === side && s2.jT);
    if (!ss.length) return;
    const pts = ss.map((s2) => s2.p[s2.jT]).sort((p, q) => p.x - q.x),
      x0 = pts[0].x - 4,
      x1 = pts[pts.length - 1].x + 4,
      y0 = pts[0].y,
      y1 = pts[pts.length - 1].y,
      my = (y0 + y1) / 2;
    g.lineCap = "round";
    g.strokeStyle = `rgba(34,44,40,${0.92 * a})`;
    g.lineWidth = 5.2;
    g.beginPath();
    g.moveTo(x0, y0 - 1);
    g.quadraticCurveTo((x0 + x1) / 2, my + 3.5, x1, y1 - 1);
    g.stroke();
    g.strokeStyle = col(RIM, (0.14 + 0.26 * sharp) * a);
    g.lineWidth = 0.5;
    g.beginPath();
    g.moveTo(x0, y0 - 3.4);
    g.quadraticCurveTo((x0 + x1) / 2, my + 1.1, x1, y1 - 3.4);
    g.stroke();
    const kx = side ? x0 + 3 : x1 - 3,
      ky = side ? y0 : y1;
    g.fillStyle = `rgba(34,44,40,${0.92 * a})`;
    g.beginPath();
    g.ellipse(kx, ky, 3, 2.4, 0, 0, 7);
    g.fill();
    g.strokeStyle = col(RIM, 0.3 * a * sharp);
    g.stroke();
    g.strokeStyle = `rgba(34,44,40,${0.9 * a})`;
    g.lineWidth = 1.6;
    g.beginPath();
    g.moveTo(kx, ky + 1);
    g.quadraticCurveTo(kx + (side ? -2 : 2), ky + 6, kx + (side ? -1 : 1), ky + 11);
    g.moveTo(kx + (side ? 1 : -1), ky + 1);
    g.quadraticCurveTo(kx + (side ? 2 : -2), ky + 5, kx + (side ? 3 : -3), ky + 9);
    g.stroke();
  }

  function tieWrap(g, b, A, front) {
    if (A <= 0.01 || !b.ss.length) return;
    const nx = b.ay,
      ny = -b.ax;
    let cx = 0,
      cy = 0,
      lo = 1e9,
      hi = -1e9,
      zm = 0;
    for (const s2 of b.ss) {
      const q = s2.p[s2.jT],
        d = q.x * nx + q.y * ny;
      cx += q.x;
      cy += q.y;
      lo = Math.min(lo, d);
      hi = Math.max(hi, d);
      zm = Math.max(zm, Math.abs(q.z));
    }
    cx /= b.ss.length;
    cy /= b.ss.length;
    const hw = (hi - lo) / 2 + 1.4,
      rot = Math.atan2(ny, nx),
      ry = 0.9 + zm * 0.08;
    for (let k = -1; k <= 1; k++) {
      const ox = cx + b.ax * k * 1.7,
        oy = cy + b.ay * k * 1.7;

      if (front) {
        g.strokeStyle = TH.white ? col("150,154,172", 0.45 * A) : col("16,22,19", 0.6 * A);
        g.lineWidth = TH.white ? 1.6 : 1.1;
        g.beginPath();
        g.ellipse(ox, oy, hw, ry, rot, 0, Math.PI);
        g.stroke();
        if (TH.white) {
          g.strokeStyle = col("253,253,255", 0.95 * A);
          g.lineWidth = 1.05;
          g.stroke();
        }
        g.strokeStyle = lc(0.26 * A);
        g.lineWidth = 0.34;
        g.beginPath();
        g.ellipse(ox, oy, hw, ry, rot, 0, Math.PI);
        g.stroke();
      } else {
        g.strokeStyle = lc(0.09 * A);
        g.lineWidth = 0.3;
        g.beginPath();
        g.ellipse(ox, oy, hw, ry, rot, Math.PI, Math.PI * 2);
        g.stroke();
      }
    }
    if (!front) return;
    const sg = b.sd ? 1 : -1,
      ex = cx + nx * hw * sg,
      ey = cy + ny * hw * sg,
      d = Math.hypot(b.hx - ex, b.hy - ey),
      sag = Math.min(14, Math.sqrt(Math.max(0, b.L0 - d) * b.L0 * 0.375) + 1.2);
    g.strokeStyle = lc(0.14 * A);
    g.lineWidth = 0.34;
    g.beginPath();
    g.moveTo(ex, ey);
    g.quadraticCurveTo((ex + b.hx) / 2, (ey + b.hy) / 2 + sag * 2, b.hx, b.hy);
    g.stroke();
  }

  function beadAt(s, bd, lv) {
    const P = pieces(s, lv),
      k = Math.min(s.K - 1, Math.floor(bd.u * s.K)),
      pc = P && P[k];
    if (!pc) return [bd.it.wx, bd.it.wy];
    const A = at(s, pc.u0),
      B2 = at(s, pc.u1),
      dx = B2[0] - A[0],
      dy = B2[1] - A[1],
      zs = 1 + (A[2] + B2[2]) * 0.002,
      ly = (bd.u - pc.u0) * s.len;
    if (Math.abs(dx) < 2.5 && Math.abs(zs - 1) < 0.02)
      return [A[0] + dx / 2, A[1] + (pc.y * dy) / ((pc.u1 - pc.u0) * s.len || 1) + (ly - pc.y)];
    const an = -Math.atan2(dx, dy),
      ca = Math.cos(an),
      sa = Math.sin(an);
    return [A[0] - sa * ly * zs, A[1] + ca * ly * zs];
  }
  function drawPieces(g, s, lv, a, add) {
    const P = pieces(s, lv);
    if (add) g.globalCompositeOperation = "lighter";
    for (const pc of P) {
      if (!pc) continue;
      const A = at(s, pc.u0),
        B2 = at(s, pc.u1),
        dx = B2[0] - A[0],
        dy = B2[1] - A[1],
        zs = 1 + (A[2] + B2[2]) * 0.002;
      g.globalAlpha = Math.min(1, a);

      if (Math.abs(dx) < 2.5 && Math.abs(zs - 1) < 0.02)
        g.drawImage(
          pc.cv,
          pc.sx,
          pc.sy,
          pc.sw,
          pc.sh,
          A[0] + dx / 2 + pc.x,
          A[1] + (pc.y * dy) / ((pc.u1 - pc.u0) * s.len || 1),
          pc.w,
          pc.h,
        );
      else {
        g.save();
        g.translate(A[0], A[1]);
        g.rotate(-Math.atan2(dx, dy));
        g.scale(zs, zs);
        g.drawImage(pc.cv, pc.sx, pc.sy, pc.sw, pc.sh, pc.x, pc.y, pc.w, pc.h);
        g.restore();
      }
    }
    g.globalAlpha = 1;
    if (add) g.globalCompositeOperation = "source-over";
  }

  spread.on = (id, amt, from) => {
    const it = items[id];
    if (!it || !it.s) return;
    const F2 = from && items[from],
      dir = F2 && F2.sx != null ? Math.sign(it.sx - F2.sx) || 1 : r() > 0.5 ? 1 : -1;
    if (!CALMING) kickAt(it.s, it.u, dir * amt * (it.L === "L3" ? 26 : it.L === "L2" ? 40 : 55), amt * 20);
    it.s.hl = Math.max(it.s.hl, amt * 0.6);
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
  const nearest = (sx, sy, R = 22) => {
    let best = null,
      bd = R;
    for (const it of list) {
      if (it.hide > 0.5 || it.vf < 0.3) continue;
      const d = Math.hypot(it.sx - sx, it.sy - sy) - (it.L === "L3" ? 4 : 0);
      if (d < bd) {
        bd = d;
        best = it;
      }
    }
    return best;
  };
  const lab = (it) => (VIS[it.pid] === "name" && it.pid !== "you" ? PBY[it.pid].name + " · " : "") + it.text;

  return {
    dbg: () => ({
      spread,
      items,
      S,
      list,
      pages: PAGES.map((L) => L.length),
      warm: warmQ ? warmQ.length : -1,
      pieces: Object.keys(CACHE).length,
      dust: DUSTS,
      spk: () => LAST_SPK,
      sun: () => SUNC_L,
    }),
    reset() {
      spread.clear();
      ripples = [];
      prevK = 0;
      focus.t = ZB;
      light = null;
    },
    view(m, k, t) {
      if (m === "say") {
        const p = hold(k, 3.2, 4.2, 8.4, 9.3);
        return {
          x: CX + drift(t, 3),
          y: 262 + 14 * p,
          z: 1 + 0.08 * p,
          sx: CX,
          sy: 236 + 40 * p,
          rx: 150,
          ry: 215 + 25 * p,
          fog: 0.6,
        };
      }
      if (m === "night")
        return { x: CX + drift(t, 3), y: 258, z: 1.03, sx: CX, sy: 232, rx: 150, ry: 222, fog: 0.66 };

      if (OPT.pose === "near")
        return {
          x: CX + drift(t, 5),
          y: 254 + drift(t, 2, 3),
          z: 1.17 + drift(t, 0.01, 5),
          sx: CX,
          sy: 222,
          rx: 122,
          ry: 172,
          fog: 0.64,
        };
      return {
        x: CX + drift(t, 6),
        y: 262 + drift(t, 2, 3),
        z: 1 + drift(t, 0.015, 5),
        sx: CX,
        sy: 226,
        rx: 124,
        ry: 180,
        fog: 0.66,
      };
    },

    frame: { d: DM, x0: 0, x1: 300, y0: -40, y1: 480, y1S: 700 },

    sedOrd: [0, 1, 2, 3, 4],
    sedPt: (i) => [DS, SED[i].x, SED[i].y, ZM],
    sedMid: 152,
    prismFloor: [DS, SY + 2],
    glass: GLC,
    locate(id, card) {
      const it = items[id];
      if (!it || !Number.isFinite(it.wx) || !Number.isFinite(it.wy)) return;
      const z = zOf(0.32),
        [x, y] = aim(it.d || DM, it.wx, it.wy);
      spread.fire(id, 1, card.t);
      card.user = card.clampU({ x, y, z, rx: 145 / z, ry: 208 / z, f: it.z });
      card.popIt(it);
    },
    focusFor(sel) {
      const at2 = (D, d, x, y, f) => {
        const z = zOf(D),
          [cx, cy] = aim(d, x, y);
        return { x: cx, y: cy, z, rx: 165 / z, ry: 250 / z, f };
      };
      if (sel.k === "L1") return at2(0.12, DF, 150, 250, ZF);
      if (sel.k === "L2") return at2(0.5, DM, 150, 225, ZM);
      if (sel.k === "L3") return at2(0.8, DB, 150, 190, ZB);

      if (sel.k === "S") {
        const i = sel.box ? SEDBOX.findIndex((r2) => r2[0] === sel.box) : -1;
        return i >= 0
          ? sedAim(DS, SED[i].x, SED[i].y + (TH.white && OPT.light === "flora" ? 13 : 0), SED_Z, ZM)
          : OPT.sedcam === "sink"
            ? sedAim(DS, 151, SED[0].y - (OPT.light === "flora" ? 8 : 0), 1.34, ZM, 418)
            : null;
      }
      if (sel.k === "P") {
        const its = list.filter((it) => it.pid === sel.pid && it.L === "L2");
        if (!its.length) return at2(0.12, DF, 150, 250, ZF);
        return at2(
          0.4,
          DM,
          its.reduce((a, it) => a + it.wx, 0) / its.length,
          its.reduce((a, it) => a + it.wy, 0) / its.length,
          ZM,
        );
      }
      return null;
    },

    down(sx, sy, card) {
      return nearest(sx, sy);
    },
    move(sx, sy, dx, dy, card, pressed) {
      const c = card.c,
        k = pressed ? 1 : 0.4;
      for (const s of S) {
        const w = (s.L === "F" ? 1 : s.L === "M" ? 0.6 : 0.35) * k * c.vis(s.d);
        if (w < 0.02) continue;
        const [lx, ly] = c.L(s.d, sx, sy);
        if (Math.abs(lx - s.p[s.n].x) > 60 && Math.abs(lx - s.x0) > 60) continue;
        for (let j = 1; j <= s.n; j++) {
          const q = s.p[j],
            d = Math.hypot(q.x - lx, q.y - ly);
          if (d < 26) {
            const f = Math.pow(1 - d / 26, 1.5) * w;
            q.vx += clamp(dx, -18, 18) * f * 34;
            q.vz += Math.abs(dx) * f * 8;
          }
        }
      }
    },

    hold(press, n, card) {
      const it = card.pressIt;
      if (!it) return;
      spread.fire(it.id, 0.9 + 0.25 * n, card.t, null, 0.12);
      card.popIt(it);
      dingFor(it.id, it.sx, it.age || 0, 0.05);
    },

    sedThumb(i, g, w, h) {
      const S = jewel(i);
      g.clearRect(0, 0, w, h);
      glow(g, w / 2, h * 0.6, w * 0.45, 0.18, SED_GLOW[i]);
      putSed(g, S, w / 2, h * 0.8, S.img || S.at ? 2.9 : 2.2);
    },

    sedHit(sx, sy, card, loose = 1) {
      const c = card.c;
      if (c.vis(DS) < (card.sel && card.sel.k === "S" ? 0.03 : 0.3)) return -1;
      let bi = -1,
        bd = 1e9;
      SED.forEach((o, i) => {
        const p = c.P(DS, o.x, o.y - 7 * o.z),
          d = Math.hypot(p[0] - sx, (p[1] - sy) * 1.2);
        if (d < ((15 + 6 * (card.flo || 0)) * o.z * c.s(DS) + 5) * loose && d < bd) {
          bd = d;
          bi = i;
        }
      });
      return bi;
    },

    probe(sx, sy, card) {
      const it = nearest(sx, sy, card.user ? 16 : 22);
      return it ? { k: "item", id: it.id, L: it.L } : null;
    },
    tap(wx, wy, sx, sy, card) {
      const best = nearest(sx, sy, card.user ? 16 : 22);
      if (best) {
        spread.fire(best.id, 1, card.t);
        best.s.hl = 1;
        card.popIt(best);
        light = { it: best, t0: card.t };
        kickAt(best.s, best.u, Math.sign(best.sx - sx || 1) * 60, 30);
        dingFor(best.id, best.sx, best.age || 0);
        const z = zOf(0.3),
          [cx, cy] = aim(best.d, best.wx, best.wy);
        return { x: cx, y: cy, z, rx: (110 / z) * 1.3, ry: (150 / z) * 1.3, f: best.z };
      }
      return undefined;
    },
    draw(c) {
      const { g, k, t, dt, mode } = c,
        say = mode === "say",
        night = mode === "night",
        now = c.card.t,
        card = c.card;
      if (now > 1.2 && !(warmQ && !warmQ.length)) prewarm(2);
      {
        const tg =
          OPT.pose === "near" && card.mode === "day" && !card.sel && !card.user && !card.press ? 1 : 0;
        POSTER += (tg - POSTER) * (1 - Math.exp(-Math.min(0.1, c.dt || 0.033) / 0.7));
      }
      NOW = now;
      FX.begin(card, now);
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
                  ? ZF
                  : ZB
            : night
              ? k < 5.6
                ? ZB
                : k < 8.6
                  ? ZM
                  : k < 10.6
                    ? ZF
                    : k < 12.8
                      ? ZM
                      : ZB
              : ZB;

      if (TH.white && OPT.focus === "breath" && !u && !say && !night && !card.sel)
        focus.t = ZB + (ZM - ZB) * 0.42 * (0.5 - 0.5 * Math.cos((card.t * Math.PI * 2) / 24));
      focus.step(dt);
      spread.step(dt, now);
      c.breath = (ZB - focus.v) * 0.018;

      let gust = Math.max(say ? bump(k, 1.4, 2.6) : 0, BREEZE(t) * (TH.white ? 0.5 : 0.3));
      if (say) {
        if (cross(1)) ripples.push(now);
        if (cross(0.8))
          S.forEach((s) => {
            const bm = s.beads.filter((b2) => b2.m && b2.m.pid === "mom");
            if (bm.length) {
              if (s.L === "M") s.hl = 0.8;
              kickAt(s, bm[0].u, s.L === "M" ? 40 : 24);
            }
          });
        if (cross(3.3)) for (let i = 0; i < 5; i++) spread.tgt["L3:" + i] = 0.9;
        if (cross(3.6)) spread.fire("L2:" + FOUND2, 1, now);
        if (cross(4)) spread.fire("L1:" + FOUND1, 1, now);
        if (cross(7.1)) ripples.push(now);
      }
      if (night) {
        if (cross(NT.merge[1])) spread.fire("L1:" + N_MERGE, 1, now);
        if (cross(NT.repl[1])) spread.fire("L2:" + N_REPL, 1, now);
        if (cross(NT.add[1])) {
          const s = items["L1:2"].s;
          kickAt(s, 0.1, 50);
        }
        if (cross(NT.replFall[1])) extra.old = 1;
        if (cross(NT.vetoFall[1])) extra.veto = 1;
        if (cross(NT.dream[1])) extra.dream = 1;
        if (cross(NT.arch[1])) extra.arch = 1;
      }
      prevK = k;
      tieF += ((card.sel && card.sel.k === "L1" ? 0 : 1) - tieF) * (1 - Math.exp(-dt * 1.3));
      if (Math.abs(tieF - Math.round(tieF)) < 0.002) tieF = Math.round(tieF);
      {
        const pr = card.press,
          on = pr && !pr.moved && !pr.car && card.t - pr.t0 > 0.2 ? 1 : 0;
        CALM += (on - CALM) * (1 - Math.exp(-dt / (on ? 0.25 : 0.9)));
      }
      const h = Math.min(dt, 0.05) / 2;
      if (h > 0) for (let j = 0; j < 2; j++) stepRopes(h, t + j * h, gust);
      for (const s of S) s.hl *= Math.exp(-dt * 0.5);
      if (night) {
        items["L1:" + N_ARCH].hide = k > NT.arch[0] ? 1 : 0;
        items["L2:" + N_VETO].hide = k > NT.veto[1] ? 1 : 0;
        items["L1:" + N_PROMO].hide = k > NT.promo[0] ? 1 : 0;
      } else if (DEMO) {
        items["L1:" + N_ARCH].hide = items["L2:" + N_VETO].hide = items["L1:" + N_PROMO].hide = 0;
      }
      const VF = { F: c.vis(DF), M: c.vis(DM), B: c.vis(DB) };
      for (const it of list) {
        const p = at(it.s, it.u);
        it.wx = p[0];
        it.wy = p[1];
        const q = c.P(it.s.d, p[0], p[1]);
        it.sx = q[0];
        it.sy = q[1];
        it.vf = VF[it.s.L];
      }
      {
        const S0 = items["S:0"],
          q = c.P(DS, S0.wx, S0.wy);
        S0.sx = q[0];
        S0.sy = q[1];
      }
      {
        let sw = 0,
          bx = 0,
          by = 0;
        for (const it of list) {
          const a = spread.a(it.id);
          if (a > 0.05) {
            sw += a;
            bx += it.wx * a;
            by += it.wy * a;
          }
        }
        card.bias = sw > 0.3 ? [bx / sw, by / sw] : null;
      }
      const LA = light ? 1 - seg(now - light.t0, 0.5, 2.6) : 0;
      if (LA <= 0) light = null;
      const dim = card.selDim();

      const momOn = say ? hold(k, 0.8, 1.2, 2.4, 3.2) : 0,
        isP = card.sel && card.sel.k === "P",
        pS = isP ? card.sel.pid : momOn > 0.01 ? "mom" : null,
        pHi = isP ? seg(now - card.sel.t0, 0.2, 1) : momOn;
      const att = attention(card, k, mode);

      const GK = glassK(c);
      glassWin(c, GLC);

      const FK = card.flo || 0;

      const CS = !TH.white && OPT.moonc === "cool",
        SILV = "196,208,226";
      c.scr();
      {
        const q = c.P(DB, 150, 200);
        glow(
          g,
          q[0],
          q[1],
          200 * c.s(DB),
          (CS ? 0.12 : 0.17) *
            (1 - 0.45 * nt) *
            (0.55 + 0.45 * att.lv) *
            (1 - 0.55 * GK) *
            (TH.white ? 0.3 : 1) *
            (1 - 0.9 * FK),
          CS ? SPR.moon : SPR.warm,
        );
        if (nt) glow(g, q[0], q[1] - 40, 160 * c.s(DB), 0.08 * nt, SPR.moon);
      }
      if (CS && FK < 0.99 && GK < 0.99) {
        c.W(GLC.d);
        const A = archMoon(),
          o = g.globalCompositeOperation;
        if (A) {
          g.globalCompositeOperation = "lighter";
          g.globalAlpha =
            0.2 * (1 - FK) * (1 - GK) * (1 - 0.4 * nt) * (1 - 0.45 * clamp((c.s(GLC.d) - 1) / 1.5, 0, 1));
          g.drawImage(A, 96, 30, 108, 268);
          g.globalAlpha = 1;
          g.globalCompositeOperation = o;
        }
      }
      if (c.W(DB) > 0.01)
        shaft(
          g,
          att.lv * (1 - 0.5 * nt) * (1 - GK) * (1 - 0.85 * FK) * (CS ? 0.85 : 1),
          t,
          card.pz.az,
          CS ? SILV : WARM,
          CS,
        );
      const lampY = c.P(DB, 150, 200)[1];

      const lightIn = (() => {
        const az = card.pz.az || 0,
          sw = Math.sin(t * 0.23) * 3 + az * 40,
          mo = (att.lv * (1 - 0.5 * nt) * (1 - GK) + 0.5 * nt * (1 - GK)) * 1.4,
          Q = GK > 0.01 ? glassQuads(c, GLC) : null;
        return (sx, sy) => {
          let li = 0,
            rgb = null;
          const [lx, ly] = c.L(DB, sx, sy),
            u = (ly - LIGHT[1]) / (360 - LIGHT[1]);
          if (u > 0 && u < 1) {
            const hw = lerp(11, 92, u) * (night ? lerp(1, 0.5, nt) : 1),
              e = 1 - Math.abs(lx - (LIGHT[0] + sw * u)) / hw;
            if (e > 0) li = Math.pow(e, 0.8) * (1 - 0.45 * u) * Math.min(1, mo);
          }
          if (Q) {
            const G2 = glassDust(c, GLC, sx, sy, Q);
            if (G2[0] > li) {
              li = G2[0];
              rgb = G2[1];
            }
          }
          return [li, rgb];
        };
      })();

      const fxLit = (it) =>
        clamp(
          spread.a(it.id) * 1.4 +
            ((light && light.it === it) || (card.user && card.pop && card.pop.it === it) ? 1 : 0),
          0,
          1,
        );
      const FXW = c.P(0.5, 150, 168),
        fxLight = (sx, sy) => () => {
          let L = lightIn(sx, sy)[0] * 1.3;
          if (FK > 0.01) {
            const d = Math.hypot((sx - FXW[0]) / 190, (sy - FXW[1]) / 300);
            L = Math.max(L, FK * clamp(1.3 - d, 0.2, 1) * FX.dapple(sx, sy, t, card.pz.az || 0));
          }
          return clamp(L, 0, 1);
        };

      const SPK = (LAST_SPK = speckList(c, lightIn)),
        L0s = c.P(DB, LIGHT[0], LIGHT[1]);

      c.scr();

      const SUNK = TH.white
        ? (0.1 + 0.9 * Math.max(FK, GK * 0.8)) *
          (1 - 0.7 * nt) *
          (1 - 0.75 * (card.cloud || 0)) *
          (1 - 0.5 * (card._deep || 0))
        : 0;
      c.scr();
      sunDraw(c, "side", SUNK);
      const drawLayer = (L) => {
        const Ly = LAYER[L],
          vf = c.W(Ly.d);
        if (vf < 0.01) return;
        const b = blur(Ly.z),
          la = clamp(1.5 / (1 + b * 0.22), 0.1, 1),
          vb = clamp(b * 0.2, 0, 1.4),
          f = vb / 0.7,
          lo = Math.min(1, Math.floor(f)),
          mix = clamp(f - lo, 0, 1);
        const sharp = 1 - clamp(vb / 0.5, 0, 1),
          fa = 1 - (L === "F" ? 0.38 : L === "M" ? 0.2 : 0.08) * clamp(vb / 1.4, 0, 1),
          crisp = sharp > 0.5;
        for (const s of S) {
          if (s.L !== L) continue;
          const mm = { id: "s" + s.i, L: L === "F" ? "L1" : L === "M" ? "L2" : "L3", pid: s.pid },
            pSel = card.sel && card.sel.k === "P" && s.pid === "mix",
            my = pSel ? 0 : card.selOf(mm),
            hi = my === 1 ? card.selHi(mm, ...c.P(s.d, s.x0, (s.y0 + s.y1) / 2)) : 0,
            mineS = pS && s.pids.has(pS);
          const a =
              vf *
              (1 - (my === 0 ? dim * (mineS ? 0.4 : 1) * (TH.white ? 0.55 : 1) : 0)) *
              (hidden(s.pid) ? 0.7 : 1),
            hl = Math.max(s.hl, hi * 0.8, mineS ? pHi * 0.5 : 0),
            p = s.p,
            nd = 1 - 0.3 * nt;
          g.beginPath();
          g.moveTo(p[0].x, p[0].y);

          for (let j = 1; j < s.n; j++) {
            if (s.T && j === s.jT) {
              const T2 = s.T,
                q = p[j];
              g.lineTo(q.x - T2.ax * 2.4, q.y - T2.ay * 2.4);
              g.lineTo(q.x + T2.ax * 2.4, q.y + T2.ay * 2.4);
              continue;
            }
            g.quadraticCurveTo(p[j].x, p[j].y, (p[j].x + p[j + 1].x) / 2, (p[j].y + p[j + 1].y) / 2);
          }
          g.lineTo(p[s.n].x, p[s.n].y);
          if (TH.white) {
            const A0 = Math.min(1, (lerp((L === "M" ? 0.13 : 0.08) * la, 0.16, sharp) * nd + hl * 0.2) * a);
            g.strokeStyle = col("140,140,158", Math.min(0.32, A0 * 1.1));
            g.lineWidth = 0.9 + b * 0.06;
            g.stroke();
            g.strokeStyle = colMix("250,249,252", "246,236,214", hl * 1.5, Math.min(0.62, A0 * 3.6));
            g.lineWidth = 0.45 + b * 0.05;
            g.stroke();
          } else {
            g.strokeStyle = colMix(
              LINE,
              WARM,
              hl * 1.5,
              (lerp((L === "M" ? 0.13 : 0.08) * la, 0.16, sharp) * nd + hl * 0.25) * a,
            );
            g.lineWidth = 0.5 + b * 0.05;
            g.stroke();
          }
          if (sharp > 0.02 && !TH.white) {
            const y0s = c.P(s.d, 0, p[0].y)[1],
              y1s = c.P(s.d, 0, p[s.n].y)[1],
              ly = clamp((lampY - y0s) / (y1s - y0s || 1), 0, 1),
              sg = g.createLinearGradient(0, p[0].y, 0, p[s.n].y),
              A2 = a * sharp;
            const TW = TH.white ? "214,218,234" : WARM;
            sg.addColorStop(0, col(TW, 0));
            sg.addColorStop(clamp(ly - 0.25, 0, 1), col(TW, 0.02 * A2));
            sg.addColorStop(ly, col(TW, (0.3 * (1 - 0.4 * nt) + s.speed * 0.1) * A2));
            sg.addColorStop(clamp(ly + 0.25, 0, 1), col(TW, 0.03 * A2));
            sg.addColorStop(1, col(TW, 0));
            g.save();
            g.translate(0.3, 0);
            g.strokeStyle = sg;
            g.lineWidth = 0.28;
            g.stroke();
            g.restore();
          }

          drawPieces(g, s, lo, fa * a * (1 - mix) * nd, false);
          if (mix > 0.01) drawPieces(g, s, lo + 1, fa * a * mix * nd, false);

          if (L === "B")
            for (const bd of s.beads) {
              if (bd.deco || !bd.m || bd.it.hide > 0.5) continue;
              const ga2 = fa * a * nd * (my === 0 ? 1 - dim : 1);
              coreGem(g, bd, bd.it.wx, bd.it.wy, b, ga2);
              if (FX.on)
                FX.cand(
                  card,
                  bd.m.id,
                  bd.it.wx,
                  bd.it.wy,
                  bd.rad * (bd.big || 1),
                  b,
                  bd.it.wx,
                  fxLight(bd.it.sx, bd.it.sy),
                  "gem",
                  false,
                  ga2,
                  fxLit(bd.it),
                );
            }
          else {
            const amp =
              (L === "M" ? 1 : 0.7) *
              (0.85 + clamp(s.speed * 3, 0, 1)) *
              (my === 0 ? Math.max(0, 1 - dim * 1.4) : 1) *
              nd *
              a;
            if (amp > 0.02)
              for (const bd of s.beads) {
                if (bd.deco || bd.it.hide > 0.5) continue;
                if (bd.spk === undefined) bd.spk = Math.random();
                if (L === "F" && bd.spk > 0.4) continue;
                if (FPT && Math.abs(bd.it.sx - FPT[0]) < 60 && Math.abs(bd.it.sy - FPT[1]) < 60) continue;
                if (FX.on) {
                  if (bd.m) {
                    const lt = fxLit(bd.it),
                      q = lt > 0.05 ? [bd.it.wx, bd.it.wy] : beadAt(s, bd, mix < 0.5 ? lo : lo + 1);
                    FX.cand(
                      card,
                      bd.m.id,
                      q[0],
                      q[1],
                      bd.rad,
                      b,
                      bd.it.wx,
                      fxLight(bd.it.sx, bd.it.sy),
                      L === "F" ? "far" : "bead",
                      L === "F",
                      Math.min(1, amp * 1.2),
                      lt,
                    );
                  }
                } else
                  sparkleBead(
                    g,
                    bd.it.wx,
                    bd.it.wy,
                    bd.rad,
                    b,
                    t,
                    bd.u * 7 + s.x0 + (L === "F" ? 3.3 : 0),
                    amp,
                  );
              }
          }

          if (hi > 0.01)
            drawPieces(g, s, mix < 0.5 ? lo : lo + 1, hi * (TH.white ? 0.45 : 0.55) * a, !TH.white);
          if (s.L === "M") {
            const e = p[s.n];
            gem(g, "crys", e.x, e.y + 4, 3, vb, (0.3 + 0.55 * sharp) * a * nd);
          }
        }

        for (const it of list) {
          if (it.s.L !== L || it.hide > 0.5) continue;
          const ac = spread.a(it.id),
            sc = card.scaleOf(it),
            lit = (light && light.it === it) || (card.user && card.pop && card.pop.it === it);
          if (pS && it.pid === pS) {
            const hi = isP ? card.selHi(it, it.sx, it.sy) : momOn;
            if (hi > 0.01) {
              beadDraw(g, { m: it.m, rad: it.rad * 1.15 }, it.wx, it.wy, vb * 0.4, vf * hi);
              glow(
                g,
                it.wx,
                it.wy,
                it.rad * (OPT.brim === "old" ? 4.2 : 3),
                (OPT.brim === "old" ? 0.32 : 0.12) * hi * vf * GW,
              );
            }
          }
          if (ac < 0.02 && sc === 1 && !lit) continue;
          const lk = Math.min(1, ac * 1.4 + (lit ? 1 : 0) + (sc - 1) * 4);
          beadDraw(
            g,
            { m: it.m, rad: it.rad * sc * 1.08, lit: lk },
            it.wx,
            it.wy,
            vb * (1 - 0.75 * lk),
            vf * (0.75 + ac * 0.25),
          );

          if (ac > 0.02 && !FX.on)
            glow(g, it.wx, it.wy, it.rad * 2.6, ac * (OPT.brim === "old" ? 0.4 : 0.22) * vf * GW);
          if (lk > 0.05 && !FX.on) {
            const tw = 0.65 + 0.35 * Math.sin(now * 4.2 + it.wx * 0.7),
              rgb = it.L === "L1" ? "236,244,255" : "255,250,238";
            star(
              g,
              it.wx - it.rad * 0.3,
              it.wy - it.rad * 0.35,
              it.rad * (1.2 + 0.5 * lk) * sc,
              lk * 0.95 * tw * vf * (TH.white ? 0.45 : 1),
              rgb,
            );

            if (lit) {
              glow(g, it.wx, it.wy, it.rad * 2.2 * sc, 0.16 * vf * GW, SPR.moon);
              const tw2 = Math.pow(Math.sin(now * 1.7 + 1.3) * 0.5 + 0.5, 3);
              star(g, it.wx + it.rad * 0.45, it.wy + it.rad * 0.3, it.rad * 1.05 * sc, 0.75 * tw2 * vf, rgb);
            }
          }
        }
        if (LA > 0 && light.it.s.L === L && !FX.on) glow(g, light.it.wx, light.it.wy, 50, 0.2 * LA * vf * GW);

        c.W(Ly.d);
        FX.flush(card, g);
      };
      c.W(DB);

      {
        if (!ZQ.size) initZQ();
        let fi =
          card.user && card.pop && card.pop.it && card.pop.it.s.L === "B"
            ? card.pop.it
            : light && light.it && light.it.s.L === "B"
              ? light.it
              : null;
        if (!fi && card.sel && card.sel.k === "L3") {
          let bd2 = 1e9;
          for (const it of list)
            if (it.s.L === "B" && !(it.hide > 0.5) && it.sx != null) {
              const d = Math.hypot(it.sx - 150, it.sy - 266);
              if (d < bd2) {
                bd2 = d;
                fi = it;
              }
            }
        }
        const tz = fi ? fi.s.zq || 0 : 0;
        GZ += (tz - GZ) * (1 - Math.exp(-(dt || 0.016) / 0.45));
        CFLAT += ((card.sel && card.sel.k === "L3" ? 1 : 0) - CFLAT) * (1 - Math.exp(-(dt || 0.016) / 0.35));
        if (CFLAT < 0.002) CFLAT = 0;
      }

      FPT =
        card.user && card.pop && card.pop.it && card.pop.it.sx != null
          ? [card.pop.it.sx, card.pop.it.sy]
          : null;
      drawLayer("B");

      if (TH.veil) TH.veil(c, "B");

      {
        const vf = c.W(DS),
          sel = card.sel,
          sOn = sel && sel.k === "S" ? seg(now - sel.t0, 0.2, 0.9) : 0,
          PY = PUD.y;
        g.strokeStyle = lc(0.1 * vf * (1 - 0.6 * FK) * (TH.white ? 0.35 : 1));
        g.lineWidth = 0.7;
        g.beginPath();
        g.moveTo(-60, SY - 20);
        g.lineTo(360, SY - 20);
        g.stroke();
        glassFloor(c, GLC, vf);
        c.W(DS);

        c.scr();
        if (!(TH.white && cauImg())) speckDraw(c, SPK, L0s, "floor", vf);
        c.W(DS);

        if (!TH.white) puddle(g, PUD.x, PY, 27, 4.6, 0.62 * vf * (1 - FK));
        g.save();
        g.translate(PUD.x, PY);
        g.scale(1, 0.16);
        glow(g, 0, 0, 36, 0.3 * vf * (0.45 + 0.55 * att.lv) * (1 - FK));
        g.restore();
        for (const t0 of ripples) {
          const v = (now - t0) / 1.8;
          if (v > 1) continue;
          const e = 1 - Math.pow(1 - v, 3);
          g.strokeStyle = col(WARM, 0.5 * (1 - v) * (1 - v) * vf);
          g.beginPath();
          g.ellipse(PUD.x, PY, 6 + 24 * e, 1 + 4 * e, 0, 0, 7);
          g.stroke();
        }
        ripples = ripples.filter((t0) => now - t0 < 1.8);
        const sA = spread.a("S:0"),
          ord = [2, 1, 3, 0, 4];

        const vfF = Math.min(1, vf * 2.5);
        if (FK > 0.01) {
          const N = floorFlora(SX, SED[0].y);
          g.globalAlpha = vfF * FK;
          g.drawImage(TH.white ? N.cv : nightOf(N.cv), N.x, N.y, N.w, N.h);
          g.globalAlpha = 1;
        }

        if (TH.white)
          daisDraw(g, SED[2].x, SED[0].y, (SED_W * JZ * SED[0].z) / 3.3, vfF * (1 - FK) * (1 - 0.15 * nt));
        else if (NEWD())
          daisDrawD(g, SED[2].x, SED[0].y, (SED_W * JZ * SED[0].z) / 3.3, vf * (1 - FK) * (1 - 0.2 * nt));
        for (const i of ord) {
          const o = SED[i],
            on = sedOn(card, i, o.x),
            x = o.x,
            y = o.y;
          if (on > 0.01) glow(g, x, y - 8, 30 * o.z, 0.32 * on, SPR.moon);

          const shut = (TH.white || NEWD()) && OPT.box === "shut",
            pf = shut ? clamp(sedLift(card, i) * 3, 0, 1) : 1,
            J = jewel(i, pf),
            JE = jewelE(i),
            zz = o.z * (J.img || J.at ? JZ : 1),
            A0 = TH.white ? vfF * (1 - 0.25 * nt) : vf * (0.86 + 0.14 * on) * (1 - 0.25 * nt),
            A = A0 * (1 - FK),
            lf = sedLift(card, i);

          if (TH.white) {
            const sw = FK * 12 * o.z + (1 - FK) * 21 * zz;
            g.globalCompositeOperation = "multiply";
            g.save();
            g.translate(x, y + 1.5);
            g.scale(1, 0.24);
            g.globalAlpha = Math.min(1, 0.6 * vfF * (FK + (1 - FK) * A0));
            g.drawImage(SHD_W(), -sw, -sw, sw * 2, sw * 2);
            g.restore();
            g.globalAlpha = 1;
            g.globalCompositeOperation = "source-over";
          }

          if (FK > 0.01)
            bloomPut(g, i, x, y + 1, 27 * o.z, Math.max(bloomOpen(card, i), on * 0.12), t, vfF * FK);
          if (shut && pf > 0.001 && pf < 0.999) {
            const fa = pf * (NLID() - 1),
              f0 = Math.floor(fa),
              w = fa - f0,
              J0 = tileN(f0, i),
              J1 = tileN(Math.min(NLID() - 1, f0 + 1), i);
            putSed(g, J0, x, y, zz, A * (1 - lf));
            if (w > 0.02) putSed(g, J1, x, y, zz, A * (1 - lf) * w);
            if (JE) putSed(g, JE, x, y, zz, A * lf);
          } else if (JE && lf > 0.01) {
            putSed(g, JE, x, y, zz, A);
            putSed(g, J, x, y, zz, A * (1 - lf));
          } else putSed(g, J, x, y, zz, A);
          if (J.img || J.at) boxTwinkle(g, i, x, y, zz, t, A * (1 - lf) * (1 - 0.5 * nt) * pf, J.at || "sed");
          if (i === 0 && (extra.dream || sA > 0.02))
            glow(g, x - 4, y - 12, 12, 0.45 * Math.max(extra.dream ? 1 : 0, sA), SPR.blue);
          if (i === 1 && extra.old) glow(g, x - 2, y - 9, 10, 0.25);
          if (i === 2 && extra.veto) glow(g, x - 1, y - 8, 8, 0.5 * bump(now % 2, 0, 2), SPR.red);
          if (i === 3 && extra.arch) glow(g, x, y - 4, 10, 0.2);
        }

        if (FK > 0.01) {
          const N = floorFlora(SX, SED[0].y).front;
          g.globalAlpha = vfF * FK;
          g.drawImage(TH.white ? N.cv : nightOf(N.cv), N.x, N.y, N.w, N.h);
          g.globalAlpha = 1;
        }
        glassSpill(c, GLC, vf);
        c.scr();
        sunDraw(c, "floor", SUNK * Math.min(1, vf * 2.5) * (1 - 0.9 * sOn));
        c.W(DS);

        if (OPT.sedcam === "sink" && card.sel && card.sel.k === "S" && !card.sel.box) {
          const na = seg(now - card.sel.t0, 0.45, 1.1);
          if (na > 0.01) {
            c.scr();
            for (let i = 0; i < SED.length; i++) {
              const q = c.P(DS, SED[i].x, SED[i].y + (FK > 0.5 ? 12 : 9)),
                n = MEM.S[SEDBOX[i][0]],
                qx = clamp(q[0], 26, W - 26);
              tx(g, SEDBOX[i][1], qx, q[1], 9.5, INK, na * 0.8);
              if (n) tx(g, n.length + " 条", qx, q[1] + 11, 7.5, INK, na * 0.45);
            }
            c.W(DS);
          }
        }
      }

      const ENV = TH.white ? envK(card) : null,
        eY = c.P(DS, 150, SY - (OPT.floor === "ring" ? 44 : 78))[1];
      if (ENV) envOverlay(c, eY, ENV[0], ENV[1]);
      else if (FK > 0.01) {
        const dm = Math.max(clamp(card._dim || 0, 0, 1), 0.3 * (card.cloud || 0)),
          dp = clamp(card._deep || 0, 0, 1),
          r = 1 - FK * (0.12 * dm + 0.14 * dp);
        if (r < 0.995) envOverlay(c, eY, r, [1, 1, 1]);
      }

      if (TH.white) {
        const sOn2 = card.sel && card.sel.k === "S" ? seg(card.t - card.sel.t0, 0.1, 1.2) : 0;
        const mr = ENV ? ENV[0] * ENV[0] : 1,
          dp = clamp(card._deep || 0, 0, 1),
          mc = ENV ? ENV[1].map((v) => Math.round(v * (255 - 70 * dp))).join(",") : "255,255,255";
        mistDraw(c, DB + 0.06, 372, 110, 2, 0.3 * (1 - 0.4 * nt) * mr * (1 - 0.5 * dp), mc);
        mistDraw(c, DS + 0.02, 404, 90, -3.2, 0.22 * (1 - 0.85 * sOn2) * mr * (1 - 0.5 * dp), mc);
      } else {
        const sOn2 = card.sel && card.sel.k === "S" ? seg(card.t - card.sel.t0, 0.1, 1.2) : 0,
          dm = FK * clamp(card._dim || 0, 0, 1),
          dp = FK * clamp(card._deep || 0, 0, 1),
          mk = 1 - 0.3 * dm - 0.25 * dp,
          mc = [lerp(112, 178, FK), lerp(120, 190, FK), lerp(136, 214, FK)]
            .map((v) => Math.round(v * mk))
            .join(",");

        if (FK > 0.5)
          mistDraw(c, DB + 0.06, 372, 110, 2, (0.22 + 0.16 * FK) * (1 - 0.4 * nt) * (1 - 0.3 * dp), mc);
        mistDraw(
          c,
          DS + 0.02,
          404,
          90,
          -3.2,
          (FK > 0.5 ? 0.16 + 0.12 * FK : 0.3) * (1 - 0.85 * sOn2) * (1 - 0.3 * dp),
          mc,
          FK < 0.5,
        );
      }

      for (const b of TIE) {
        let ax = 0,
          ay = 0;
        for (const s2 of b.ss) {
          const a2 = s2.p[s2.jT - 1],
            c2 = s2.p[s2.jT + 1];
          ax += c2.x - a2.x;
          ay += c2.y - a2.y;
        }
        const L = Math.hypot(ax, ay) || 1;
        b.ax = ax / L;
        b.ay = ay / L;
      }
      {
        const vf = c.W(DM);
        if (vf > 0.01) for (const b of TIE) tieWrap(g, b, vf * (1 - 0.3 * nt), false);
      }
      drawLayer("M");
      if (TH.veil) TH.veil(c, "M");
      if (FK > 0.01) floraFall(c, FK, t, ENV);
      {
        const vf = c.W(DM);
        if (vf > 0.01) {
          const b = blur(ZM),
            vb = clamp(b * 0.2, 0, 1.4),
            f = vb / 0.7,
            lo = Math.min(1, Math.floor(f)),
            mix = clamp(f - lo, 0, 1),
            sw = Math.sin(t * 0.5) * 1.2 + gust * Math.sin(t * 2.3) * 4,
            A =
              vf *
              (1 - 0.2 * clamp(vb / 1.4, 0, 1)) *
              (1 - 0.3 * nt) *
              (1 - (card.sel && card.sel.k !== "L2" && card.sel.k !== "P" ? card.selDim() : 0));
          const put2 = (V, a) => {
            if (V && a > 0.01) {
              g.globalAlpha = a;
              g.drawImage(V.cv, V.x + sw, V.y, V.w, V.h);
              g.globalAlpha = 1;
            }
          };
          put2(valance(lo), A * (1 - mix));
          if (mix > 0.01) put2(valance(lo + 1), A * mix);

          for (const b of TIE) tieWrap(g, b, A, true);
        }
      }

      glassBeams(c, GLC);
      if (!FX.on) glassGlints(c, GLC, list, 1, ["L2", "L3"]);

      drawLayer("F");
      if (TH.veil) TH.veil(c, "F");
      c.scr();
      const L0 = c.P(DB, LIGHT[0], LIGHT[1]);
      if (nt > 0) {
        g.fillStyle = TH.white ? col("176,190,228", 0.16 * nt) : col("4,7,12", 0.3 * nt);
        g.fillRect(0, 0, W, H);
        c.W(DB);
        shaft(g, 0.5 * nt * (1 - GK), t, card.pz.az);
        c.scr();
      }

      drawDust(c, DUSTS, lightIn, 1 - 0.35 * nt);

      if (att.say > 0.01)
        [
          ["L2:" + FOUND2, 3.6],
          ["L1:" + FOUND1, 4],
        ].forEach(([id, t0]) => {
          const it = items[id];
          beam(g, L0[0], L0[1], it.sx, it.sy, 3, 8, 0.06 * att.say * (k > t0 ? 1 : 0.35));
        });
      if (att.tap > 0.01 && card.pop.it.sx != null)
        beam(g, L0[0], L0[1], card.pop.it.sx, card.pop.it.sy, 3, 9, 0.07 * att.tap);

      drawLinks(
        c,
        spread,
        items,
        MEM.links.filter(([a, b]) => spread.act[a] || spread.act[b]),
        0.05,
        24,
      );

      const sel = card.sel;

      const pLab =
        sel && sel.k === "P"
          ? new Set(
              list
                .filter(
                  (it) =>
                    it.pid === sel.pid &&
                    it.L === "L2" &&
                    !(it.hide > 0.5) &&
                    it.vf >= 0.5 &&
                    it.sx > 24 &&
                    it.sx < W - 24 &&
                    it.sy > 50 &&
                    it.sy < IDX_TOP - 40,
                )
                .sort((a, b) => Math.hypot(a.sx - CX, a.sy - CY) - Math.hypot(b.sx - CX, b.sy - CY))
                .slice(0, 3)
                .map((it) => it.id),
            )
          : null;
      for (const it of list) {
        const ac = spread.a(it.id);
        if (it.hide > 0.5 || it.vf < 0.5 || (night && it.id === "L2:" + N_REPL && k > NT.repl[1] && k < 8.6))
          continue;

        if (ac > (c.lblOn(it.id) ? 0.1 : 0.25)) c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 5 + ac, WARM);
        else if (pLab) {
          if (pLab.has(it.id)) c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 2, INK);
        } else if (sel && card.selOf(it) === 1 && card.selHi(it, it.sx, it.sy) > 0.5) {
          const dd = Math.hypot(it.sx - CX, it.sy - CY * 0.9);
          if (dd < 70) c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 2 - dd / 70, INK);
        } else if (
          !sel &&
          it.L === "L3" &&
          Math.abs(it.z - focus.v) < 0.08 &&
          c.cz > (card.mode === "day" && !card.user && OPT.pose === "near" ? 1.4 : 1.15)
        )
          c.label(it.id, lab(it), it.sx + 2, it.sy - 2, 1, INK);
      }
      if (spread.a("S:0") > 0.2)
        c.label("S:0", items["S:0"].text, items["S:0"].sx, items["S:0"].sy - 4, 4, MOON);

      if (say) {
        const pd = c.P(DS, PUD.x, PUD.y),
          u1 = lin(k, 0.1, 1);
        if (u1 > 0 && u1 < 1) {
          const y = lerp(40, pd[1], u1 * u1);
          g.strokeStyle = col(WARM, 0.8);
          g.lineWidth = 1.1;
          g.beginPath();
          g.moveTo(150, y - 16);
          g.lineTo(150, y);
          g.stroke();
          glow(g, 150, y, 8, 0.8);
        }
        const u2 = lin(k, 6.4, 7.1);
        if (u2 > 0 && u2 < 1) {
          const y = lerp(40, pd[1], u2 * u2);
          g.strokeStyle = lc(0.6);
          g.lineWidth = 1;
          g.beginPath();
          g.moveTo(150, y - 14);
          g.lineTo(150, y);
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
          const p = qb([it.sx, it.sy], [tx2, 404], v, -40);
          gem(g, beadOf(it.pid), p[0], p[1], lerp(it.rad * 1.18, 6.5, v), 0, a);
          glint(g, p[0], p[1], 6, t, j * 3.1, a);
          glow(g, p[0], p[1], 22, 0.4 * a);
          if (v > 0.95) c.label("found" + j, it.text, tx2, 412, 6, WARM, a);
        });
      }
      if (night) {
        const top = c.P(DM, 150, 128),
          pd = c.P(DS, PUD.x, PUD.y);
        for (let i = 0; i < 14; i++) {
          const v = lin(k, 0.2 + i * 0.1, 1.3 + i * 0.1);
          if (v <= 0 || v >= 1) continue;
          const p = qb([pd[0] - 50 + i * 7.5, pd[1]], top, ease(v), 30);
          tx(g, GLY[i * 3], p[0], p[1], 7, WARM, bump(v, 0, 1) * 0.8);
        }
        glow(g, top[0], top[1], 36, 0.5 * hold(k, 0.8, 2, 2.6, 3.4));

        {
          const big = 7.5 * seg(k, 0.8, 2.4) * (1 - seg(k, 2.6, 3.7));
          if (big > 0.4) {
            g.strokeStyle = lc(0.22 * Math.min(1, big / 4));
            g.lineWidth = 0.5;
            g.beginPath();
            g.moveTo(top[0], top[1] - 70);
            g.lineTo(top[0], top[1] - big);
            g.stroke();
            gem(g, "drop", top[0], top[1], big, 0, 1, "drops");
            glint(g, top[0], top[1], big, t, 1.7, 1);
          }
        }
        const slip = (i) => c.P(DM, 110 + i * 20, 128),
          tgt = [items["L1:" + N_MERGE], items["L2:" + N_REPL], items["L2:" + N_VETO]],
          qs = items["L1:2"].s;
        for (let i = 0; i < 5; i++) {
          const s0 = splitAt(i),
            v = seg(k, s0, s0 + 0.5);
          if (v <= 0) continue;
          let p = mixP(top, slip(i), v),
            a = 1;
          const fl = [NT.merge, NT.repl, NT.veto, NT.dream, NT.add][i],
            fu = seg(k, fl[0], fl[1]);
          const dest =
            i < 3
              ? [tgt[i].sx, tgt[i].sy]
              : i === 3
                ? c.P(DS, SX[0] + 9, SY)
                : (() => {
                    const q = at(qs, 0.05);
                    return c.P(DF, q[0], q[1]);
                  })();
          if (fu > 0) p = qb(slip(i), dest, fu, -30);
          if (fu >= 1) a = 0;
          gem(g, ["zhou", "you", "you", "qing", "qing"][i], p[0], p[1], 3.25, 0, a);
          const tn = i === 3 ? SPR.blue : i === 2 && k > 4.9 && k < 5.1 ? SPR.red : SPR.warm;
          glow(g, p[0], p[1], 10, (tn === SPR.warm ? 0.3 : 0.6) * a, tn);
        }
        checks(g, slip, k);
        const fall = (it, T, dest, red) => {
          const v = seg(k, T[0], T[1]);
          if (v <= 0 || v >= 1) return;
          const p = qb([it.sx, it.sy], dest, v, -20);
          gem(g, beadOf(it.pid), p[0], p[1], it.rad * 1.18, 0, 1);
          glow(g, p[0], p[1], 11, 0.45, red ? SPR.red : SPR.warm);
        };
        fall(items["L2:" + N_REPL], NT.replFall, c.P(DS, SX[1] + 8, SY));
        fall(items["L2:" + N_VETO], NT.vetoFall, c.P(DS, SX[2], SY - 2), true);
        fall(items["L1:" + N_ARCH], NT.arch, c.P(DS, SX[3], SY));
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
          const q = at(qs, 0.05),
            p = c.P(DF, q[0], q[1]);
          gem(g, "qing", p[0], p[1], 3.6, blur(ZF), c.vis(DF));
          if (k < 10.8) c.label("add", N_ADD, p[0], p[1], 8, WARM);
        }
        const pu = seg(k, NT.promo[0], NT.promo[1]),
          zz = items["L2:4"],
          zs = zz.s,
          q2 = at(zs, zz.u),
          dst = c.P(DM, q2[0], q2[1]);
        if (pu > 0) {
          const A = items["L1:" + N_PROMO],
            p = qb([A.sx, A.sy], dst, pu, -24);
          gem(g, "zhou", p[0], p[1], lerp(3, 3.6, pu), lerp(blur(ZF), blur(ZM), pu), 1);
          glow(g, p[0], p[1], 12, 0.45);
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
          return c.P(DS, o.x, o.y - lerp(MOUTH[i] * o.z * JZ, FMOUTH * o.z, c.card.flo || 0));
        },
        "gem",
      );
      if (mode === "say") {
        steps(g, SAYN, sayStep(k));
        dialog(g, k, [
          [188, 404],
          [112, 404],
        ]);
        c.cap = [
          "先认人：妈妈那几串轻轻荡了一下（画面里不写名字，认的是她那种珠子）",
          "过门：一阵风从帘子里穿过去，这句话像一滴雨落进地上的水洼（原话）",
          "上秤：焦点往前移，掂一掂她那几颗",
          "带：核心那几颗每句都在；再带一颗事实、一颗流水。“柿子”顺着细丝碰了一下沉淀里的“柿子树”梦，但不会把它带上来",
          "我回话：被带出来的那两颗化成光点飞进回话，“她寄的那箱”下面亮一道线；回的话也落成一滴雨",
        ][sayStep(k)];
      } else if (mode === "night") {
        steps(g, NIGHTN, nightStep(k));
        c.cap = [
          "夜里整张暗下来，只留一束很细的光，灰尘在那道光里慢慢浮着；水洼里的原话蒸上去，在帘子中间凝成一颗大水珠（今天的日记）",
          "大水珠裂成五颗新珠：挂人 · 出处 · 真假 · 事/状态 · 日期",
          "程序核对：和原话逐字对得上才收；第三颗对不上，重写",
          "跟旧的比：加班那颗变大（合并）；咖啡那颗换新，旧的落到地上（取代）；“有个弟弟”撤回，落进否决的盒子；梦进梦的本子",
          "新的一颗穿在阿青那串最上面；最底下那颗滑落，归档",
          "加班隔天又提起，这颗退到中帘，升格成事实。地上的都还在，什么都不删",
        ][nightStep(k)];
      } else
        c.cap = c.card.sel
          ? {
              L3: "核心：镜头穿过前帘和中帘，推到最里面那几颗宝石；一串一个前后，焦点落在正中那一串",
              L2: "事实：镜头穿过前帘，中帘一串串亮起来",
              L1: "流水：前帘解开绑带、合拢过来，一千五百颗按时间铺满；越旧越磨砂",
              S: "沉淀：地上五只丝绒首饰盒，各放一种切好的宝石——梦是天青色的圆钻、旧版本是方阶梯切的烟晶、否决的是梨形石榴石、归档是垫形黄水晶、“先不提的”那只盖子合着，里面是椭圆紫水晶。点一只，镜头推过去，那盒宝石浮起来，下面一行行展开它里面的东西；点别处就落回去",
              P: "这个人的那几串亮起来；别的暗下去",
            }[c.card.sel.k]
          : c.card.user
            ? "点一颗珠子，看光顺着细丝传给谁；长按（按住不放，手指周围一圈画满）想得更远；点左上角那一行或空处退回来"
            : "三层珠帘、两千颗：最前面磨砂的是流水，中间是事实，最里面二十四颗切好的宝石是核心；上面落下来一束光，它照向哪里，就是我在想哪件事；地上的五只丝绒首饰盒是沉淀，点一只，那盒宝石就浮起来；一个人一种珠子，不写名字。手指横着划过去能拨动；底下的索引能把镜头推到某一层。";
    },
  };
}
const DEF_CURTAIN = {
  id: "curtain",
  name: "珠帘",
  sub: "两千颗",
  make: sceneCurtain,
  index: true,
  unit: "珠子",
  tag: "三层珠帘前后排开，一共两千颗：前帘一千五百颗流水，中帘三百六十颗事实，最里面二十四颗切好的宝石是核心。风一道道横着扫过去，帘子左右前后地荡；手指划过去会被拨开、互相碰，然后荡回原位。",
  map: [
    ["核心", "后帘的切面宝石"],
    ["事实", "中帘"],
    ["流水", "前帘，越旧越磨砂"],
    ["人物表", "一个人占几串、只用一种珠子；画面里不写名字，名字在“人”里"],
    ["原话", "雨，落进地上的水洼"],
    ["沉淀", "地上五只丝绒首饰盒，各放一种切好的宝石；点一只，宝石浮起来、下面展开条目"],
    ["关联", "珠子之间的细丝，碰一颗传一串"],
    ["索引", "底下一排：点一层，镜头推进去（近的层从镜头旁边过去），那一层一串串亮起来"],
  ],
  how: "<b>拨</b>：手指横着划过去，帘子被拨开、互相碰，慢慢荡回来，不会缠。<b>索引</b>：底下点“核心 / 事实 / 流水”，镜头推到那一层；点“人”挑一个人，他那几串亮起来。<b>点</b>：一颗珠子胀一下、弹一下，光顺着丝传过去。<b>长按</b>：按住一颗不放，手指周围一圈细环画满，就是“想得更远”——光顺着丝多传几层，连着的那几颗也亮起来、出字。<b>退回</b>：点左上角那一行小字（或点空处），一次退一层。",
};
