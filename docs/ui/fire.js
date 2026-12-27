// 切面与色散
"use strict";
const FX = (() => {
  const TAU = Math.PI * 2,
    ST = new WeakMap();
  const isW = () => typeof TH !== "undefined" && TH.white;
  const on = () => typeof OPT === "undefined" || OPT.fire !== "old";

  const hh = (s) => {
    let h = 2166136261;
    for (let i = 0; i < s.length; i++) {
      h ^= s.charCodeAt(i);
      h = Math.imul(h, 16777619);
    }
    return ((h >>> 0) % 100000) / 100000;
  };
  const st = (card) => {
    let s = ST.get(card);
    if (!s) {
      s = { rest: new Map(), fl: new Map(), batch: [], tok: 1, act: 0, t: -1, dt: 0.016, mx: 0, n: 0 };
      ST.set(card, s);
    }
    return s;
  };

  const hsl = (h, s, l) => {
    h = ((h % 360) + 360) % 360;
    const f = (n) => {
      const k = (n + h / 30) % 12,
        a = s * Math.min(l, 1 - l);
      return l - a * Math.max(-1, Math.min(k - 3, 9 - k, 1));
    };
    return [f(0), f(8), f(4)].map((v) => Math.round(v * 255)).join(",");
  };
  const C = new Map(),
    spr = (key, make) => {
      let v = C.get(key);
      if (!v) {
        v = make();
        C.set(key, v);
      }
      return v;
    };

  const brightHue = (h) => {
    h = ((h % 360) + 360) % 360;
    if (h > 230 && h < 330) return h < 280 ? 200 : 20;
    if (h < 15 || h > 330) return 22;
    return h;
  };

  const DARKR = () =>
    spr("dr", () =>
      radial(
        "112,114,138",
        [
          [0, 0.5],
          [0.35, 0.3],
          [1, 0],
        ],
        48,
      ),
    );

  const spark = (hue, w) => {
    const b = Math.round((((hue % 360) + 360) % 360) / 15) % 24;
    return spr("s" + b + (w ? "w" : "d"), () => {
      const n = 72,
        cv = canvas(n),
        q = cv.getContext("2d"),
        im = q.createImageData(n, n),
        D = im.data,
        c0 = n / 2,
        col = (w ? hsl(brightHue(b * 15), 1, 0.54) : hsl(b * 15, 1, 0.62)).split(",").map(Number);
      for (let y = 0; y < n; y++)
        for (let x = 0; x < n; x++) {
          const dx = x + 0.5 - c0,
            dy = y + 0.5 - c0,
            d = Math.hypot(dx, dy),
            ax = Math.abs(dx),
            ay = Math.abs(dy);
          const core = Math.exp(-Math.pow(d / 3.4, 2)),
            halo = 0.45 * Math.exp(-Math.pow(d / 8.5, 2)),
            fade = (v) => Math.max(0, 1 - v / c0);
          const ray = Math.max(
            Math.exp(-Math.pow(dy / (1 + ax * 0.012), 2)) * Math.exp(-ax / 13) * fade(ax),
            Math.exp(-Math.pow(dx / (1 + ay * 0.012), 2)) * Math.exp(-ay / 13) * fade(ay),
          );
          const a = Math.min(1, core + halo + 0.85 * ray),
            wc = Math.min(1, (core * 1.3) / Math.max(a, 0.001)),
            o = (y * n + x) * 4;
          D[o] = col[0] + (255 - col[0]) * wc;
          D[o + 1] = col[1] + (255 - col[1]) * wc;
          D[o + 2] = col[2] + (255 - col[2]) * wc;
          D[o + 3] = 255 * a;
        }
      q.putImageData(im, 0, 0);
      return cv;
    });
  };
  const env = (u, rise) =>
    u < 0 || u > 1
      ? 0
      : u < rise
        ? (u / rise) * (u / rise) * (3 - (2 * u) / rise)
        : Math.pow(1 - (u - rise) / (1 - rise), 1.6);
  return {
    get on() {
      return on();
    },
    force(card, kind, n, u) {
      const s = st(card);
      s.force = { kind, n };
      s.dbgU = u;
    },

    stat(card) {
      const s = st(card);
      return {
        mean: s.lastMean,
        max: s.lastMax,
        n: s.fl.size,
        tok: +s.tok.toFixed(2),
        act: +s.act.toFixed(2),
        kinds: [...s.fl.values()].map((f) => f.kind),
        at: [...s.fl.values()].map((f) => [
          f.kind,
          +(f.nx || 0).toFixed(3),
          +(f.ny || 0).toFixed(3),
          +(f.u || 0).toFixed(2),
          +(f.a || 0).toFixed(2),
          +(f.r || 0).toFixed(2),
          +(f.b || 0).toFixed(2),
        ]),
      };
    },

    begin(card, t) {
      const s = st(card);

      if (!C.warm) {
        C.warm = 1;
        let h = 0;
        const idle = window.requestIdleCallback || ((f) => setTimeout(f, 80)),
          step = () => {
            for (let k = 0; k < 4 && h < 48; k++, h++) spark((h % 24) * 15, h < 24);
            if (h < 48) idle(step);
          };
        idle(step);
      }
      s.dt = s.t < 0 ? 0.016 : Math.min(0.1, Math.max(0, t - s.t));
      s.t = t;
      s.n++;
      s.lastMean = s.vn ? +(s.vs / s.vn).toFixed(2) : 0;
      s.lastMax = +s.mx.toFixed(2);
      s.act = Math.max(s.act * Math.exp(-s.dt / 0.8), clamp(((s.vn ? s.vs / s.vn : 0) - 0.5) / 1, 0, 1));
      s.mx = 0;
      s.vs = 0;
      s.vn = 0;
      const w = isW(),
        base = w ? 0.8 : 1,
        cap = (w ? 3 : 4) + 8 * s.act;
      s.tok = Math.min(cap, s.tok + s.dt * (base + 10 * s.act));
      for (const [id, f] of s.fl) if (t - f.t0 > f.D || s.n - f.seen > 20) s.fl.delete(id);
    },

    cand(card, id, x, y, r, b, wx, lightFn, kind = "bead", front = false, a = 1, lit = 0) {
      if (!on()) return;
      const s = st(card),
        t = s.t;
      let R = s.rest.get(id);
      if (!R) {
        R = { ax: wx, sw: 0, v: 0, ph: null, h: hh(id), h2: hh(id + "#") };
        s.rest.set(id, R);
      }
      const kz = 1 - Math.exp(-s.dt / 1.6);
      R.ax += (wx - R.ax) * kz;
      const sw = wx - R.ax,
        v = (sw - R.sw) / Math.max(0.008, s.dt);
      R.v += (v - R.v) * 0.4;
      R.sw = sw;
      s.mx = Math.max(s.mx, Math.abs(R.v));
      s.vs = (s.vs || 0) + Math.abs(R.v);
      s.vn = (s.vn || 0) + 1;

      const om = (0.1 + 0.26 * R.h2) * (1 + 6 * lit);
      R.dr = (R.dr || 0) + om * s.dt;
      const ph = TAU * R.h + 1.5 * sw + 2.4 * ((typeof TILT !== "undefined" && TILT.a) || 0) + R.dr;

      if (
        b < 1.6 &&
        R.ph != null &&
        Math.floor(R.ph / TAU) !== Math.floor(ph / TAU) &&
        !s.fl.has(id) &&
        t - (R.last || -9) > (lit > 0.3 ? 0.7 : 1.2)
      ) {
        const n = Math.max(Math.floor(R.ph / TAU), Math.floor(ph / TAU)),
          u = hh(id + ":" + n),
          swipe = Math.abs(R.v) > 1.2;
        let p =
          kind === "gem" ? (swipe ? 0.85 : 0.5) : kind === "far" ? (swipe ? 0.14 : 0.03) : swipe ? 0.35 : 0.1;
        p = Math.max(p, 0.8 * lit);
        if (u < p && s.tok >= 1) {
          const L = Math.max(lightFn ? lightFn() : 1, 0.6 * lit);
          if (u < p * Math.min(1, L * 1.5)) {
            s.tok -= 1;
            R.last = t;
            const D = kind === "gem" ? 0.3 : kind === "far" ? 0.18 : 0.2 + 0.1 * R.h2;
            s.fl.set(id, {
              t0: t,
              D,
              kind,
              hue: 360 * hh(id + "~" + n),
              dir: (R.v || u - 0.5) > 0 ? 1 : -1,
              ang: TAU * hh(id + "^" + n),
              ox: hh(id + "x" + n) - 0.5,
              oy: hh(id + "y" + n) - 0.5,
              seen: s.n,
            });
          }
        }
      }

      if (
        s.force &&
        s.force.n > 0 &&
        s.force.kind === kind &&
        b < 1.6 &&
        !s.fl.has(id) &&
        hh(id + "f") < 0.08
      ) {
        s.force.n--;
        s.fl.set(id, {
          t0: t,
          D: 99,
          kind,
          hue: 360 * hh(id + "fh"),
          dir: 1,
          ang: TAU * hh(id + "fa"),
          ox: hh(id + "fx") - 0.5,
          oy: hh(id + "fy") - 0.5,
          seen: s.n,
        });
      }
      R.ph = ph;
      const f = s.fl.get(id);
      if (f) {
        f.x = x;
        f.y = y;
        f.r = r;
        f.b = b;
        f.a = a;
        f.seen = s.n;
        s.batch.push(id);
      }
    },

    flush(card, g) {
      const s = st(card);
      if (!s.batch.length) return;
      const w = isW(),
        tf = g.getTransform(),
        k = Math.hypot(tf.a, tf.b) || 1,
        o = g.globalCompositeOperation,
        ga = g.globalAlpha;
      for (const id of s.batch) {
        const f = s.fl.get(id);
        if (!f) continue;
        const u = s.dbgU != null && f.D === 99 ? s.dbgU : (s.t - f.t0) / f.D;
        f.nx = (tf.a * f.x + tf.c * f.y + tf.e) / g.canvas.width;
        f.ny = (tf.b * f.x + tf.d * f.y + tf.f) / g.canvas.height;
        f.u = u;
        this.draw(g, f, u, k, w);
      }
      s.batch.length = 0;
      g.globalCompositeOperation = o;
      g.globalAlpha = ga;
    },

    draw(g, f, u, k, w) {
      const e = env(u, 0.14) * f.a;
      if (e < 0.01) return;
      const gem = f.kind === "gem",
        hue = f.hue + f.dir * 150 * u;
      const r = f.r,
        R =
          (gem
            ? Math.max(r * 2.4, 14 / k)
            : f.kind === "far"
              ? Math.max(r * 1.9, 9 / k)
              : Math.max(r * 2.3, 12 / k)) *
          (0.7 + 0.3 * e),
        off = gem ? 0.55 : 0.4,
        cx = f.x + f.ox * r * off * 2,
        cy = f.y + f.oy * r * off * 2 - r * 0.15;
      g.save();
      g.translate(cx, cy);
      g.rotate(0.2 + (f.ang - Math.PI) * 0.03);
      if (w) {
        g.globalCompositeOperation = "source-over";
        g.globalAlpha = Math.min(1, (gem ? 0.26 : 0.16) * e);
        const RD = R * 0.45;
        g.drawImage(DARKR(), -RD, -RD, RD * 2, RD * 2);
        g.globalAlpha = Math.min(1, 0.95 * e);
      } else {
        g.globalCompositeOperation = "lighter";
        g.globalAlpha = Math.min(1, e);
      }
      g.drawImage(spark(hue, w), -R, -R, R * 2, R * 2);
      g.restore();
    },

    gem(g, S, x, y, rad, e, t, a = 1) {
      if (!on() || !S) return;
      const w = isW(),
        o = g.globalCompositeOperation,
        ga = g.globalAlpha;
      if (e > 0.96 && S.mf == null) S.mf = t;
      if (e < 0.5) S.mf = null;
      const k = Math.hypot(g.getTransform().a, g.getTransform().b) || 1,
        i = S.i || 0;
      if (S.mf != null) {
        const dt = t - S.mf;

        if (dt < 0.75)
          for (let j = 0; j < 3; j++) {
            const u = (dt - j * 0.16) / 0.3;
            if (u > 0 && u < 1)
              this.draw(
                g,
                {
                  kind: "gem",
                  hue: 40 + j * 95 + i * 23,
                  dir: 1,
                  ang: Math.PI,
                  ox: [-0.32, 0.3, 0.05][j],
                  oy: [-0.25, -0.05, 0.3][j],
                  x,
                  y,
                  r: rad * (j ? 0.7 : 0.85),
                  a,
                },
                u,
                k,
                w,
              );
          }
        else {
          const ph = t * 1.7 + i * 2.1,
            n = Math.floor(ph / TAU),
            u = (ph / TAU - n) / 0.07;
          if (u >= 0 && u <= 1 && hh("sg" + i + ":" + n) < 0.8) {
            const q = hh("sq" + n);
            this.draw(
              g,
              {
                kind: "gem",
                hue: 360 * q,
                dir: q > 0.5 ? 1 : -1,
                ang: TAU * hh("sa" + n),
                ox: (hh("sx" + n) - 0.5) * 0.8,
                oy: (hh("sy" + n) - 0.5) * 0.8,
                x,
                y,
                r: rad * 0.7,
                a: a * 0.9,
              },
              u,
              k,
              w,
            );
          }
        }
      }
      g.globalCompositeOperation = o;
      g.globalAlpha = ga;
    },

    dapple(x, y, t, tilt = 0) {
      const n =
        Math.sin(x * 0.034 + t * 0.05 + tilt * 1.6) * Math.sin(y * 0.029 - t * 0.037 + 1.2) +
        0.7 * Math.sin((x + y) * 0.021 + t * 0.07 + tilt * 1.1 + 2.3) +
        0.4 * Math.sin((x - y * 0.6) * 0.047 - t * 0.09);
      const v = clamp((n + 0.2) / 0.9, 0, 1);
      return v * v * (3 - 2 * v);
    },
  };
})();
