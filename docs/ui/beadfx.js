// 玻璃珠光学效果
"use strict";
const BFX = (() => {
  const done = new Map(),
    owner = new Map();

  const tint = (th) =>
    th === "white"
      ? { p: [234, 160, 204], b: [150, 182, 236], k: 0.7, cap: 0.28 }
      : { p: [250, 182, 222], b: [164, 198, 252], k: 0.7, cap: 0.3 };

  function dispTile(D, Wd, x0, y0, T, C) {
    const Y = new Float32Array(T * T),
      E = 0.05,
      cx = T / 2 - 0.5,
      cy = T / 2 - 0.5;
    for (let y = 0; y < T; y++)
      for (let x = 0; x < T; x++) {
        const o = ((y0 + y) * Wd + x0 + x) * 4;
        Y[y * T + x] = (((D[o] * 0.3 + D[o + 1] * 0.59 + D[o + 2] * 0.11) / 255) * D[o + 3]) / 255;
      }
    const smp = (x, y) => {
      if (x < 0 || y < 0 || x > T - 1 || y > T - 1) return 0;
      const i0 = Math.floor(x),
        j0 = Math.floor(y),
        i1 = Math.min(T - 1, i0 + 1),
        j1 = Math.min(T - 1, j0 + 1),
        u = x - i0,
        v = y - j0;
      return (
        (Y[j0 * T + i0] * (1 - u) + Y[j0 * T + i1] * u) * (1 - v) +
        (Y[j1 * T + i0] * (1 - u) + Y[j1 * T + i1] * u) * v
      );
    };
    for (let y = 0; y < T; y++)
      for (let x = 0; x < T; x++) {
        const dx = x - cx,
          dy = y - cy,
          yo = Y[y * T + x],
          ya = smp(cx + dx / (1 + E), cy + dy / (1 + E)),
          yc = smp(cx + dx / (1 - E), cy + dy / (1 - E));
        const P = Math.min(C.cap, C.k * Math.max(0, ya - yo)),
          B = Math.min(C.cap, C.k * Math.max(0, yo - yc)),
          f = Math.min(C.cap, P + B);
        if (f < 0.004) continue;

        const o = ((y0 + y) * Wd + x0 + x) * 4,
          oa = D[o + 3] / 255,
          na = f + oa * (1 - f),
          w = P + B;
        for (let c = 0; c < 3; c++) {
          const fc = (P * C.p[c] + B * C.b[c]) / w;
          D[o + c] = (fc * f + D[o + c] * oa * (1 - f)) / na;
        }
        D[o + 3] = na * 255;
      }
  }

  function bake(src, mode, th, T, cb) {
    const Wd = src.naturalWidth || src.width,
      Hd = src.naturalHeight || src.height,
      cv = canvas(Wd, Hd),
      q = cv.getContext("2d");
    q.drawImage(src, 0, 0);
    const id = q.getImageData(0, 0, Wd, Hd),
      D = id.data,
      C = tint(th),
      tiles = [];
    for (let y0 = 0; y0 + T <= Hd; y0 += T) for (let x0 = 0; x0 + T <= Wd; x0 += T) tiles.push([x0, y0]);
    let n = 0;
    const step = () => {
      const t0 = performance.now();
      while (n < tiles.length && performance.now() - t0 < 12) {
        const [x0, y0] = tiles[n++];
        dispTile(D, Wd, x0, y0, T, C);
      }
      if (n < tiles.length) setTimeout(step, 16);
      else {
        q.putImageData(id, 0, 0);
        cb(cv);
      }
    };
    setTimeout(step, 30);
  }

  function pick(src, mode, th, T) {
    if (mode === "off" || !src || !((src.naturalWidth || src.width) > 1)) return src;
    const key = mode + th,
      m = done.get(src) || {};
    if (m[key]) return m[key];
    if (!m["_" + key]) {
      m["_" + key] = 1;
      done.set(src, m);
      try {
        bake(src, mode, th, T, (cv) => {
          m[key] = cv;
          owner.set(cv, src);
          VISV++;
          cards.forEach((c) => {
            if (!c.vis) c.frame(0);
          });
        });
      } catch (e) {
        m[key] = src;
      }
    }
    return src;
  }
  return { pick, base: (im) => owner.get(im) || im, isV: (im) => owner.has(im) };
})();

{
  const UT0 = useTheme,
    SOFTV = new WeakMap(),
    VSOFT = new WeakSet();
  let OSOFT = null;
  useTheme = function (name) {
    if (GEM_SOFT && !VSOFT.has(GEM_SOFT) && GEM_SOFT !== OSOFT && BFX.isV(IMG.gems)) {
      SOFTV.set(IMG.gems, GEM_SOFT);
      VSOFT.add(GEM_SOFT);
    }
    if (VSOFT.has(GEM_SOFT) || (GEM_SOFT === null && BFX.isV(IMG.gems))) GEM_SOFT = OSOFT;
    UT0(name);
    OSOFT = GEM_SOFT;
    if (name !== "white" && name !== "dark") return;
    if (IMG.beads) {
      const src = BFX.base(IMG.beads),
        v = BFX.pick(src, OPT.bfx, name, BT);
      if (IMG.beads !== v) IMG.beads = v;
    }
    if (IMG.gems && ATLAS.gems && ATLAS.gems.extra) {
      const src = BFX.base(IMG.gems),
        v = BFX.pick(src, OPT.bfx, name, ATLAS.gems.extra.tile);
      if (IMG.gems !== v) IMG.gems = v;
      if (v !== src) GEM_SOFT = SOFTV.get(v) || null;
    }
  };
}

{
  let last = null;
  const F = Card.prototype.frame;
  Card.prototype.frame = function (dt) {
    const cur = OPT.bfx + OPT.brim;
    if (last !== null && last !== cur) VISV++;
    last = cur;
    const r = F.call(this, dt);
    if (this.def.id === "curtainW" || this.def.id === "curtain") fogTick(this);
    return r;
  };
}

function fogTick(card) {
  let el = card.wfog;
  const on = OPT.efog !== "off";
  if (!el) {
    if (!on) return;
    el = card.wfog = document.createElement("div");
    el.className = "wfog";
    const st = card.cv.parentNode;
    (st.querySelector(".wvig") || card.cv).after(el);
    const wh = card.def.theme === "white";
    el.style.setProperty("--fogc", wh ? "222,222,227" : "128,132,140");
    el.style.setProperty("--foga", wh ? ".32" : ".16");
  }
  const d = on ? "" : "none";
  if (el.style.display !== d) el.style.display = d;
}
