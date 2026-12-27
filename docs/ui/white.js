// 日光与暗光材质切换
"use strict";
const WHITE = { on: !(typeof location !== "undefined" && /[?&]dark/.test(location.search)) };

const THEMES = {
  dark: {
    white: false,
    box: TH.box,
    haze: TH.haze,
    fog: TH.fog,
    fogK: 1,
    hole: SPR.hole,
    bg: null,
    over: null,
    veil: null,
  },
};

THEMES.orig = Object.assign({}, THEMES.dark);
THEMES.white = {
  white: true,
  box: "247,247,250",
  haze: "236,236,242",
  fog: "240,240,245",
  fogK: 0.55,
  hole: radial(
    "236,236,242",
    [
      [0, 0],
      [0.42, 0.03],
      [0.72, 0.4],
      [0.93, 0.92],
      [1, 1],
    ],
    160,
  ),
  bg: null,
  over: null,
  veil: null,
};

const newImg = (url) => {
  const im = new Image();
  im.src = url;
  return im;
};
const HAS_A = typeof ATLAS !== "undefined" && typeof IMG !== "undefined";

const COOL = !(typeof location !== "undefined" && /[?&]warm/.test(location.search));

const BW = HAS_A ? (!COOL && ATLAS.beadsWP) || ATLAS.beadsWX || ATLAS.beadsW || ATLAS.beads : null,
  BW_RAW = HAS_A && BW === ATLAS.beadsWX;
const ATL = HAS_A
  ? { dark: { beads: ATLAS.beads, gems: ATLAS.gems }, white: { beads: BW, gems: ATLAS.gemsW || ATLAS.gems } }
  : null;

function paleImg(im, satLo, satHi, lift) {
  const w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height,
    cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(im, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data;
  for (let i = 0; i < d.length; i += 4) {
    if (!d[i + 3]) continue;
    const r = d[i],
      g2 = d[i + 1],
      b = d[i + 2],
      mx = Math.max(r, g2, b),
      mn = Math.min(r, g2, b),
      l = r * 0.3 + g2 * 0.59 + b * 0.11,
      v = mx / 255,
      sat = mx ? (mx - mn) / mx : 0;
    const k = satLo + (satHi - satLo) * clamp((v - 0.8) / 0.16, 0, 1) * clamp((sat - 0.25) / 0.3, 0, 1);
    d[i] = 255 - (255 - (l + (r - l) * k)) * lift;
    d[i + 1] = 255 - (255 - (l + (g2 - l) * k)) * lift;
    d[i + 2] = 255 - (255 - (l + (b - l) * k)) * lift;
  }
  q.putImageData(D, 0, 0);
  return cv;
}
const PALE_WAIT = canvas(0);

function fireKeep(im, tile, k, lift) {
  const w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height,
    cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(im, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data;
  for (let r0 = 0; r0 < h; r0 += tile) {
    let br = 0,
      bg = 0,
      bb = 0,
      n = 0;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const o = (y * w + x) * 4;
        if (d[o + 3] < 128) continue;
        const l = d[o] * 0.3 + d[o + 1] * 0.59 + d[o + 2] * 0.11;
        br += d[o] - l;
        bg += d[o + 1] - l;
        bb += d[o + 2] - l;
        n++;
      }
    const bl = Math.hypot(br, bg, bb) || 1,
      ux = br / bl,
      uy = bg / bl,
      uz = bb / bl,
      strong = n ? Math.min(1, bl / n / 18) : 0;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const o = (y * w + x) * 4;
        if (!d[o + 3]) continue;
        const l = d[o] * 0.3 + d[o + 1] * 0.59 + d[o + 2] * 0.11;
        let cr = d[o] - l,
          cg = d[o + 1] - l,
          cb = d[o + 2] - l;
        const p = Math.max(0, cr * ux + cg * uy + cb * uz) * k * strong;
        cr -= p * ux;
        cg -= p * uy;
        cb -= p * uz;
        const L2 = 255 - (255 - l) * lift;
        d[o] = L2 + cr * 1.1;
        d[o + 1] = L2 + cg * 1.1;
        d[o + 2] = L2 + cb * 1.1;
      }
  }
  q.putImageData(D, 0, 0);
  return cv;
}
const IMGS = HAS_A
  ? {
      dark: { beads: IMG.beads, gems: IMG.gems },
      white: {
        beads: BW === ATLAS.beads ? IMG.beads : BW_RAW ? newImg(BW.url) : PALE_WAIT,
        gems: ATLAS.gemsW ? newImg(ATLAS.gemsW.url) : IMG.gems,
      },
    }
  : null;
const SEDIMG_D = HAS_A ? IMG.sed : null;
let SEDIMG_W = null;

let CUR_TH = null,
  CUR_GEM = null;
const SOFT = {};

function clearKeep(im, tile) {
  const w = im.naturalWidth || im.width,
    h = im.naturalHeight || im.height,
    cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(im, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data;
  for (let r0 = 0; r0 < h; r0 += tile) {
    let br = 0,
      bg = 0,
      bb = 0,
      n = 0;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const o = (y * w + x) * 4;
        if (d[o + 3] < 128) continue;
        const l = d[o] * 0.3 + d[o + 1] * 0.59 + d[o + 2] * 0.11;
        br += d[o] - l;
        bg += d[o + 1] - l;
        bb += d[o + 2] - l;
        n++;
      }
    const bl = Math.hypot(br, bg, bb) || 1,
      ux = br / bl,
      uy = bg / bl,
      uz = bb / bl,
      strong = n ? Math.min(1, bl / n / 18) : 0;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const o = (y * w + x) * 4;
        if (!d[o + 3]) continue;
        const l = d[o] * 0.3 + d[o + 1] * 0.59 + d[o + 2] * 0.11;
        let cr = d[o] - l,
          cg = d[o + 1] - l,
          cb = d[o + 2] - l;
        const p = Math.max(0, cr * ux + cg * uy + cb * uz) * 0.88 * strong;
        cr -= p * ux;
        cg -= p * uy;
        cb -= p * uz;
        const cm = Math.hypot(cr, cg, cb),
          ck = cm > 26 ? 26 / cm : 1;
        const L2 = 255 * (1 - Math.pow(1 - l / 255, 2.7)) * 0.96 + 8;
        d[o] = L2 + cr * 0.85 * ck;
        d[o + 1] = L2 + cg * 0.85 * ck;
        d[o + 2] = L2 + cb * 0.85 * ck;
        d[o + 3] = d[o + 3] * 0.9;
      }
  }
  q.putImageData(D, 0, 0);
  return cv;
}
const GEM_RAW = HAS_A && ATLAS.gemsW ? newImg(ATLAS.gemsW.url) : null,
  GEM_CLR = { cv: null };
if (GEM_RAW) {
  const mk = () => {
    if (!(GEM_RAW.naturalWidth > 0)) return;
    GEM_CLR.cv = clearKeep(GEM_RAW, ATLAS.gemsW.extra ? ATLAS.gemsW.extra.tile : 144);
    CUR_GEM = null;
    cards.forEach((c) => {
      if (!c.vis) c.frame(0);
    });
  };
  if (GEM_RAW.complete && GEM_RAW.naturalWidth) mk();
  else GEM_RAW.addEventListener("load", mk);
}

function boxA(A, w, h, r) {
  const T = new Float32Array(w * h),
    O = new Float32Array(w * h),
    n = r * 2 + 1;
  for (let y = 0; y < h; y++) {
    let s = 0;
    for (let x = -r; x <= r; x++) s += A[y * w + Math.min(w - 1, Math.max(0, x))];
    for (let x = 0; x < w; x++) {
      T[y * w + x] = s / n;
      s += A[y * w + Math.min(w - 1, x + r + 1)] - A[y * w + Math.max(0, x - r)];
    }
  }
  for (let x = 0; x < w; x++) {
    let s = 0;
    for (let y = -r; y <= r; y++) s += T[Math.min(h - 1, Math.max(0, y)) * w + x];
    for (let y = 0; y < h; y++) {
      O[y * w + x] = s / n;
      s += T[Math.min(h - 1, y + r + 1) * w + x] - T[Math.max(0, y - r) * w + x];
    }
  }
  return O;
}
function nightClear(src, tile, mild, solid, colW, rimK = 1) {
  const w = src.naturalWidth || src.width,
    h = src.naturalHeight || src.height,
    cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(src, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data,
    A = new Float32Array(w * h);
  for (let i = 0; i < w * h; i++) A[i] = d[i * 4 + 3] / 255;
  const B = boxA(boxA(A, w, h, 1), w, h, 1),
    sm = (a, b, x) => {
      const u = Math.min(1, Math.max(0, (x - a) / (b - a)));
      return u * u * (3 - 2 * u);
    };
  for (let r0 = 0; r0 < h; r0 += tile) {
    let sl = 0,
      n = 0;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const o = (y * w + x) * 4;
        if (d[o + 3] < 160) continue;
        sl += (d[o] * 0.3 + d[o + 1] * 0.59 + d[o + 2] * 0.11) / 255;
        n++;
      }
    const sd = solid && solid.has(Math.round(r0 / tile)),
      lift = n && !sd ? Math.min(1, Math.max(0, (0.4 - sl / n) / 0.25)) : 0,
      gm = mild ? 0.92 - 0.08 * lift : 0.8 - 0.14 * lift,
      cs = mild ? 0.88 : 0.84,
      kc = mild ? 0.1 : 0.2,
      rk = (mild ? 0.1 : 0.24) * rimK;
    for (let y = r0; y < Math.min(h, r0 + tile); y++)
      for (let x = 0; x < w; x++) {
        const i = y * w + x,
          o = i * 4;
        if (!d[o + 3]) continue;
        const r = d[o] / 255,
          g = d[o + 1] / 255,
          b = d[o + 2] / 255,
          l = r * 0.3 + g * 0.59 + b * 0.11,
          L0 = Math.pow(l, gm),
          L2 = L0 > 0.86 ? 0.86 + (L0 - 0.86) * 0.55 : L0,
          sc = l > 0.004 ? Math.min(2.4, L2 / l) : 1;
        let cr = (r - l) * sc * cs,
          cg = (g - l) * sc * cs,
          cb = (b - l) * sc * cs;
        const cm = Math.hypot(cr, cg, cb),
          ck = cm > 0.3 ? 0.3 / cm : 1;
        cr *= ck;
        cg *= ck;
        cb *= ck;

        const k = kc * (1 - L2) * (1 - L2);
        let R = L2 + cr,
          G = L2 + cg,
          Bl = L2 + cb;
        R += (0.5 - R) * k;
        G += (0.56 - G) * k;
        Bl += (0.7 - Bl) * k;

        const gy = (y + 1 < h ? B[i + w] : B[i]) - (y > 0 ? B[i - w] : B[i]),
          gx = (x + 1 < w ? B[i + 1] : B[i]) - (x > 0 ? B[i - 1] : B[i]),
          gl = Math.hypot(gx, gy),
          up = gl > 1e-4 ? Math.max(0, gy / gl) : 0;
        const rim = Math.min(1, Math.max(0, (A[i] - B[i]) * 3.2)) * A[i] * (0.15 + 0.85 * up);
        R += (0.82 - R) * rim * rk;
        G += (0.87 - G) * rim * rk;
        Bl += (0.96 - Bl) * rim * rk;

        const ci = colW ? Math.min(2, Math.floor(x / colW)) : 0,
          cq = sd ? 1 : 1 - (mild ? 0.1 : 0.2) * ci * (1 - sm(0.2, 0.7, L2));
        const tr =
          cq *
          (sd
            ? 0.9 + 0.1 * sm(0.1, 0.62, L2)
            : mild
              ? 0.58 + 0.42 * sm(0.1, 0.62, L2)
              : 0.47 - 0.1 * lift + (0.53 + 0.1 * lift) * sm(0.1, 0.62, L2));
        d[o] = R * 255;
        d[o + 1] = G * 255;
        d[o + 2] = Bl * 255;
        d[o + 3] = A[i] * 255 * Math.max(tr, rim * (mild ? 0.3 : 0.45) * rimK);
      }
  }
  q.putImageData(D, 0, 0);
  return cv;
}

const NCL = { gems: { src: null, f: null, m: null }, beads: { src: null, f: null, m: null } };
const nightAtlas = (at) => {
  const s = IMGS.dark[at],
    N = NCL[at];
  if (OPT.gem === "pale" || !(s && (s.naturalWidth || s.width) > 0) || s.complete === false) return null;

  if (N.src !== s) {
    N.src = s;
    N.f = N.m = null;
    N.c = {};
  }
  const k = OPT.light === "flora" ? "f" : "m",
    A = ATL.dark[at],
    rk = at === "beads" && OPT.brim !== "old" ? 0.3 : 1;
  const tile = at === "beads" ? BT : A && A.extra ? A.extra.tile : 144,
    solid =
      at === "beads" && A && A.meta
        ? new Set(["pearl", "seed", "gold"].map((n) => A.meta[n]).filter((v) => v != null))
        : null;
  N.c = N.c || {};
  const ck = k + rk;
  return (N[k] = N.c[ck] || (N.c[ck] = nightClear(s, tile, k === "m", solid, at === "beads" ? BT : 0, rk)));
};
const nightGems = () => nightAtlas("gems"),
  NGEM = NCL.gems;
const whiteGems = () =>
  OPT.gem === "pale" || !GEM_CLR.cv ? [ATL.white.gems, IMGS.white.gems] : [ATL.white.gems, GEM_CLR.cv];

const PT = {
  dark: Object.assign({}, PTINT),
  white: Object.assign(
    {},
    PTINT,
    COOL
      ? {}
      : {
          mom: "244,172,196",
          zhou: "244,220,174",
          dou: "158,224,238",
          lin: "180,242,212",
          qing: "194,176,244",
        },
  ),
};
function useTheme(name) {
  const OR = name === "orig",
    ng = name === "white" || OR ? null : nightGems(),
    nb = name === "white" || OR ? null : nightAtlas("beads"),
    tg = (N) => (N.src && N.src.tagName ? "i" : "c"),
    gk =
      name === "white"
        ? OPT.gem + (GEM_CLR.cv ? "+" : "")
        : (ng ? (ng === NGEM.f ? "nf" : "nm") + tg(NGEM) : "") +
          (nb ? (nb === NCL.beads.f ? "bf" : "bm") + tg(NCL.beads) + OPT.brim : "");
  if (CUR_TH === name && CUR_GEM === gk) return;
  if (CUR_TH) SOFT[CUR_TH + (CUR_GEM || "")] = GEM_SOFT;
  CUR_TH = name;
  CUR_GEM = gk;
  const T = THEMES[name];
  Object.assign(PTINT, PT[OR ? "dark" : name]);
  if (OR) TH.floK = 0;
  TH.white = T.white;
  TH.box = T.box;
  TH.haze = T.haze;
  TH.fog = T.fog;
  TH.fogK = T.fogK;
  TH.bg = T.bg;
  TH.over = T.over;
  TH.veil = T.veil;
  SPR.hole = T.hole;
  if (HAS_A) {
    const an = OR ? "dark" : name;
    ATLAS.beads = ATL[an].beads;
    ATLAS.gems = ATL[an].gems;
    IMG.beads = IMGS[an].beads;
    IMG.gems = IMGS[an].gems;
    if (name === "white") {
      const [A2, I2] = whiteGems();
      ATLAS.gems = A2;
      IMG.gems = I2;
    } else {
      if (ng) IMG.gems = ng;
      if (nb) IMG.beads = nb;
    }
    if (SEDIMG_D) IMG.sed = name === "white" ? SEDIMG_W || SEDIMG_D : SEDIMG_D;
  }
  GEM_SOFT = SOFT[name + gk] || null;
}

if (IMGS && BW !== ATLAS.beads && !BW_RAW) {
  const raw = newImg(BW.url),
    done = () => {
      if (!(raw.naturalWidth > 0)) return;
      const cv = paleImg(raw, 0.46, 0.75, 0.58);
      IMGS.white.beads = cv;
      if (CUR_TH === "white") IMG.beads = cv;
      VISV++;
      cards.forEach((c) => {
        if (!c.vis) c.frame(0);
      });
    };
  if (raw.complete && raw.naturalWidth) done();
  else raw.addEventListener("load", done);
}

function glassRim(im) {
  const W = im.naturalWidth || im.width,
    H = im.naturalHeight || im.height,
    T = W / 3,
    cv = canvas(W, H),
    q = cv.getContext("2d");
  q.drawImage(im, 0, 0);
  const id = q.getImageData(0, 0, W, H),
    D = id.data,
    A = new Float32Array(W * H),
    B = new Float32Array(W * H),
    R = Math.max(2, Math.round(T * 0.05));
  for (let i = 0; i < W * H; i++) A[i] = D[i * 4 + 3] / 255;

  const box = (src, dst, horiz) => {
    for (let l = 0; l < (horiz ? H : W); l++) {
      let s = 0;
      const n = horiz ? W : H,
        at = (j) => (horiz ? l * W + j : j * W + l);
      for (let j = -R; j <= R; j++) s += src[at(clamp(j, 0, n - 1))];
      for (let j = 0; j < n; j++) {
        dst[at(j)] = s / (2 * R + 1);
        s += src[at(Math.min(n - 1, j + R + 1))] - src[at(Math.max(0, j - R))];
      }
    }
  };
  box(A, B, true);
  box(B, A, false);
  box(A, B, true);
  box(B, A, false);
  for (let i = 0; i < W * H; i++) {
    const col = Math.floor((i % W) / T),
      k = col === 0 ? 1 : col === 1 ? 0.45 : 0;
    if (!k) continue;
    const o = i * 4,
      a = D[o + 3] / 255;
    if (a < 0.02) continue;
    const e = a * clamp((1 - A[i]) * 2.6, 0, 1) * k;
    D[o] *= 1 - 0.34 * e;
    D[o + 1] *= 1 - 0.32 * e;
    D[o + 2] *= 1 - 0.25 * e;
  }
  q.putImageData(id, 0, 0);
  return cv;
}
if (IMGS && BW_RAW) {
  const raw = IMGS.white.beads,
    done = () => {
      if (!(raw.naturalWidth > 0) || IMGS.white.beads !== raw) return;
      const cv = glassRim(raw);
      IMGS.white.beads = cv;
      if (CUR_TH === "white") IMG.beads = cv;
      VISV++;
      cards.forEach((c) => {
        if (!c.vis) c.frame(0);
      });
    };
  if (raw.complete && raw.naturalWidth) done();
  else raw.addEventListener("load", done);
}

if (IMGS && IMGS.white.gems !== IMGS.dark.gems) {
  const im = IMGS.white.gems,
    lift = () => {
      if (!(im.naturalWidth > 0)) return;
      const cv = canvas(im.naturalWidth, im.naturalHeight),
        q = cv.getContext("2d");
      q.drawImage(im, 0, 0);
      q.globalCompositeOperation = "screen";
      q.fillStyle = "rgb(72,72,84)";
      q.fillRect(0, 0, cv.width, cv.height);
      q.globalCompositeOperation = "destination-in";
      q.drawImage(im, 0, 0);

      const pc = fireKeep(cv, ATLAS.gemsW && ATLAS.gemsW.extra ? ATLAS.gemsW.extra.tile : 144, 0.85, 0.55);
      IMGS.white.gems = pc;
      if (CUR_TH === "white" && OPT.gem === "pale") {
        IMG.gems = pc;
        GEM_SOFT = null;
      }
      for (const k in SOFT) if (k.startsWith("white")) SOFT[k] = null;
      CUR_GEM = null;
    };
  if (im.complete && im.naturalWidth) lift();
  else im.addEventListener("load", lift);
}

if (SEDIMG_D) {
  const lite = () => {
    if (SEDIMG_W || !(SEDIMG_D.naturalWidth > 0)) return;
    const cv = canvas(SEDIMG_D.naturalWidth, SEDIMG_D.naturalHeight),
      q = cv.getContext("2d");
    q.drawImage(SEDIMG_D, 0, 0);

    q.globalCompositeOperation = "screen";
    q.fillStyle = "rgb(136,134,142)";
    q.fillRect(0, 0, cv.width, cv.height);
    const X = ATLAS.sed && ATLAS.sed.extra,
      tw = X && X.tw;
    if (tw && typeof GEM_RGB !== "undefined") {
      q.globalCompositeOperation = "multiply";
      for (let i = 0; i < 5; i++) {
        const c3 = GEM_RGB[i].split(",").map((v) => Math.round(+v * 0.22 + 255 * 0.78));
        q.fillStyle = `rgb(${c3})`;
        q.fillRect(i * tw, 0, tw, cv.height);
      }
    }
    q.globalCompositeOperation = "destination-in";
    q.drawImage(SEDIMG_D, 0, 0);
    SEDIMG_W = cv;
    if (CUR_TH === "white") IMG.sed = cv;
  };
  if (SEDIMG_D.complete && SEDIMG_D.naturalWidth) lite();
  else {
    const old = SEDIMG_D.onload;
    SEDIMG_D.onload = () => {
      lite();
      if (old) old();
    };
  }
}

const DROPS_NEW = new WeakSet();
let DROPS0 = null,
  DROPS_N = null,
  DROPS_K = "";
function dropsNew(base) {
  if (DROPS_N && DROPS_N.base === base) return DROPS_N.cv;
  const w = base.naturalWidth || base.width,
    h = base.naturalHeight || base.height;
  if (!w) return base;
  const cv = canvas(w, h),
    q = cv.getContext("2d");
  q.drawImage(base, 0, 0);
  q.clearRect(0, 0, BT * 3, BT);
  const one = canvas(BT, BT),
    o = one.getContext("2d"),
    R = ATLAS.R_PX * 0.98;
  o.translate(BT / 2, BT / 2);

  o.beginPath();
  o.arc(0, 0, R, 0, 7);
  const body = o.createRadialGradient(-R * 0.2, -R * 0.25, R * 0.1, 0, 0, R);
  body.addColorStop(0, "rgba(206,220,238,.22)");
  body.addColorStop(0.75, "rgba(176,194,218,.3)");
  body.addColorStop(1, "rgba(132,150,178,.55)");
  o.fillStyle = body;
  o.fill();
  {
    const rim = o.createLinearGradient(0, -R, 0, R);
    rim.addColorStop(0, "rgba(236,244,252,.7)");
    rim.addColorStop(0.5, "rgba(220,232,246,.25)");
    rim.addColorStop(1, "rgba(236,244,252,.5)");
    o.strokeStyle = rim;
    o.lineWidth = 2;
    o.beginPath();
    o.arc(0, 0, R - 1, 0, 7);
    o.stroke();
  }
  {
    o.save();
    o.beginPath();
    o.arc(0, 0, R - 1, 0, 7);
    o.clip();
    o.translate(0, R * 0.58);
    o.scale(1, 0.36);
    const cg = o.createRadialGradient(0, 0, 0, 0, 0, R * 0.62);
    cg.addColorStop(0, "rgba(232,242,252,.75)");
    cg.addColorStop(1, "rgba(232,242,252,0)");
    o.fillStyle = cg;
    o.fillRect(-R, -R, R * 2, R * 2);
    o.restore();
  }
  {
    o.save();
    o.translate(R * 0.2, -R * 0.16);
    o.beginPath();
    o.moveTo(-R * 0.09, R * 0.16);
    o.lineTo(-R * 0.09, -R * 0.04);
    o.quadraticCurveTo(0, -R * 0.18, R * 0.09, -R * 0.04);
    o.lineTo(R * 0.09, R * 0.16);
    o.closePath();
    o.fillStyle = "rgba(236,242,252,.5)";
    o.fill();
    o.restore();
  }
  o.lineCap = "round";
  o.strokeStyle = "rgba(255,255,255,.95)";
  o.lineWidth = 3.2;
  o.beginPath();
  o.arc(0, 0, R * 0.7, Math.PI * 1.08, Math.PI * 1.42);
  o.stroke();
  o.fillStyle = "rgba(255,255,255,.85)";
  o.beginPath();
  o.arc(Math.cos(Math.PI * 1.62) * R * 0.62, Math.sin(Math.PI * 1.62) * R * 0.62, 1.8, 0, 7);
  o.fill();

  BLV.forEach((bl, col) => {
    if (!bl) {
      q.drawImage(one, 0, 0);
      return;
    }
    {
      const cx = col * BT + BT / 2,
        gr = q.createRadialGradient(cx, BT / 2, 0, cx, BT / 2, R * (1 + bl * 0.12));
      gr.addColorStop(0, "rgba(214,226,244,.5)");
      gr.addColorStop(0.6, "rgba(196,212,236,.32)");
      gr.addColorStop(1, "rgba(196,212,236,0)");
      q.fillStyle = gr;
      q.fillRect(col * BT, 0, BT, BT);
    }
    if ("filter" in q) {
      q.save();
      q.filter = `blur(${bl * 0.6}px)`;
      q.drawImage(one, col * BT, 0);
      q.restore();
    } else q.drawImage(one, col * BT, 0);
  });
  DROPS_NEW.add(cv);
  DROPS_N = { base, cv };
  return cv;
}
function dropSwap(card) {
  if (!IMG.drops) return;
  if (!DROPS_NEW.has(IMG.drops)) DROPS0 = IMG.drops;
  if (!DROPS0) return;
  const want = card.def.id === "web" && OPT.webn === "new",
    k = OPT.webn;
  IMG.drops = want ? dropsNew(DROPS0) : DROPS0;
  if (card.def.id === "web" && k !== DROPS_K) {
    if (DROPS_K) VISV++;
    DROPS_K = k;
  }
}
for (const m of ["frame", "renderSed", "renderSedX", "openSheet"]) {
  const F = Card.prototype[m];
  if (F)
    Card.prototype[m] = function (...a) {
      useTheme(this.def.theme || "orig");
      dropSwap(this);
      return F.apply(this, a);
    };
}
DEF_CURTAIN.theme = "dark";
DEF_CURTAIN.make = () => {
  useTheme("dark");
  return sceneCurtain();
};

for (const D of [typeof DEF_WEB !== "undefined" ? DEF_WEB : null])
  if (D) {
    const mk = D.make;
    D.make = (...a) => {
      useTheme("orig");
      return mk(...a);
    };
  }

OPT.light = "flora";
OPT_DEF.light = "flora";
const DEF_CURTAIN_W = Object.assign({}, DEF_CURTAIN, {
  id: "curtainW",
  theme: "white",
  sub: "白版",
  make: () => {
    useTheme("white");
    return sceneCurtain();
  },
});
DEF_CURTAIN.sub = "暗版（对照）";

let APSE = null;
function apsePaint() {
  if (APSE) return APSE;
  const R = 3,
    k = R / 2.16,
    full = canvas(300 * R, 533 * R),
    g = full.getContext("2d");
  g.setTransform(k, 0, 0, k, 0, 0);
  (function () {
    const W = 648,
      H = 1154;
    let seed = 7;
    const rnd = () => (seed = (seed * 16807) % 2147483647) / 2147483647;
    const HI = "#f3f2f7",
      MID = "#dedde6",
      SH = "#a9aab8";

    let gr = g.createLinearGradient(0, 0, 0, H);
    gr.addColorStop(0, "#c4c5cf");
    gr.addColorStop(0.55, "#d3d3dc");
    gr.addColorStop(1, "#d8d8e0");
    g.fillStyle = gr;
    g.fillRect(0, 0, W, H);

    function pointed(x0, x1, ys, ya, yb) {
      const cx = (x0 + x1) / 2,
        r = x1 - x0;
      g.beginPath();
      g.moveTo(x0, yb);
      g.lineTo(x0, ys);

      const k = ((ys - ya) ** 2 + ((x1 - x0) / 2) ** 2) / (x1 - x0),
        cL = x0 + k,
        cR = x1 - k;
      const aL0 = Math.PI,
        aL1 = Math.atan2(ya - ys, cx - cL);
      g.arc(cL, ys, k, aL0, aL1, false);
      const aR0 = Math.atan2(ya - ys, cx - cR),
        aR1 = 0;
      g.arc(cR, ys, k, aR0, aR1, false);
      g.lineTo(x1, yb);
    }

    const AX0 = 110,
      AX1 = 538,
      AYS = 360,
      AYA = 30,
      AYB = 905;
    pointed(AX0, AX1, AYS, AYA, AYB);
    g.closePath();
    gr = g.createLinearGradient(0, AYA, 0, AYB);
    gr.addColorStop(0, "#b9bac7");
    gr.addColorStop(0.45, "#cacad5");
    gr.addColorStop(1, "#dddbe4");
    g.fillStyle = gr;
    g.fill();

    g.lineCap = "round";
    for (const [x, w] of [
      [226, 9],
      [416, 9],
      [324, 6],
    ]) {
      g.strokeStyle = "rgba(240,240,246,.9)";
      g.lineWidth = w;
      g.beginPath();
      g.moveTo(324, AYA + 14);
      g.quadraticCurveTo((324 + x) / 2 + (x - 324) * 0.25, 150, x, x === 324 ? 112 : 300);
      g.stroke();
      g.strokeStyle = "rgba(150,152,166,.35)";
      g.lineWidth = 2;
      g.stroke();
    }

    function lancet(x0, x1, ya, ys, yb, fill) {
      pointed(x0, x1, ys, ya, yb);
      g.closePath();
      g.fillStyle = fill;
      g.fill();
    }

    function glassPattern(x0, x1, ya, ys, yb) {
      g.save();
      pointed(x0, x1, ys, ya, yb);
      g.closePath();
      g.clip();
      gr = g.createLinearGradient(0, ya, 0, yb);
      gr.addColorStop(0, "#fbfbfd");
      gr.addColorStop(0.6, "#f1f2f6");
      gr.addColorStop(1, "#e6e7ee");
      g.fillStyle = gr;
      g.fillRect(x0, ya, x1 - x0, yb - ya);
      const cx = (x0 + x1) / 2;
      g.strokeStyle = "rgba(150,152,170,.32)";
      g.lineWidth = 2.2;
      g.beginPath();
      g.moveTo(cx, ya);
      g.lineTo(cx, yb);
      g.moveTo(x0, (ys + yb) / 2);
      g.lineTo(x1, (ys + yb) / 2);
      g.stroke();
      g.restore();
    }
    for (const [x0, x1, ya, ys] of [
      [150, 214, 215, 300],
      [434, 498, 215, 300],
    ]) {
      lancet(x0 - 8, x1 + 8, ya - 12, ys, 600, MID);
      glassPattern(x0, x1, ya, ys, 588);
    }
    lancet(234, 414, 98, 230, 600, MID);
    glassPattern(244, 404, 110, 238, 588);

    for (const [o, c, w] of [
      [-14, HI, 14],
      [-4, SH, 3],
      [4, HI, 6],
      [10, "#c9c9d4", 2],
    ]) {
      pointed(AX0 + o, AX1 - o, AYS, AYA + o * 1.2, AYB);
      g.strokeStyle = c;
      g.lineWidth = w;
      g.stroke();
    }

    function column(x, w, y0, y1) {
      gr = g.createLinearGradient(x, 0, x + w, 0);
      gr.addColorStop(0, "#aeafbc");
      gr.addColorStop(0.35, "#f4f3f8");
      gr.addColorStop(0.6, "#e6e5ee");
      gr.addColorStop(1, "#a3a4b2");
      g.fillStyle = gr;
      g.fillRect(x, y0, w, y1 - y0);
    }
    for (const side of [0, 1]) {
      const X = side ? W - 100 : 0;
      for (const [dx, w] of [
        [6, 30],
        [34, 40],
        [72, 26],
      ]) {
        const x = side ? X + (100 - dx - w) : X + dx;
        column(x, w, 0, 905);
      }
      for (const yy of [AYS - 30, AYS - 18]) {
        g.fillStyle = yy === AYS - 30 ? "#f1f0f6" : "#b9bac6";
        g.fillRect(X, yy, 100, yy === AYS - 30 ? 12 : 4);
      }
      for (const yy of [880]) {
        g.fillStyle = "#e9e8ef";
        g.fillRect(X, yy, 100, 25);
      }
    }

    g.fillStyle = "#e6e5ee";
    g.fillRect(AX0 + 8, 600, AX1 - AX0 - 16, 8);
    g.fillStyle = "rgba(159,160,174,.35)";
    g.fillRect(AX0 + 8, 608, AX1 - AX0 - 16, 1.5);

    {
      const x0 = AX0 + 8,
        x1 = AX1 - 8;
      gr = g.createLinearGradient(0, 610, 0, 880);
      gr.addColorStop(0, "#f1eef1");
      gr.addColorStop(0.6, "#e8e5ec");
      gr.addColorStop(1, "#dedbe6");
      g.fillStyle = gr;
      g.fillRect(x0, 610, x1 - x0, 270);
      for (const [xa, xb] of [
        [x0, x0 + 50],
        [x1, x1 - 50],
      ]) {
        const eg = g.createLinearGradient(xa, 0, xb, 0);
        eg.addColorStop(0, "rgba(208,206,218,.85)");
        eg.addColorStop(1, "rgba(208,206,218,0)");
        g.fillStyle = eg;
        g.fillRect(Math.min(xa, xb), 610, 50, 270);
      }
    }
    g.fillStyle = "#f0eef3";
    g.fillRect(AX0 - 14, 878, AX1 - AX0 + 28, 14);
    g.fillStyle = "rgba(214,214,222,.3)";
    g.fillRect(AX0 - 14, 892, AX1 - AX0 + 28, 5);

    gr = g.createLinearGradient(0, 898, 0, H);
    gr.addColorStop(0, "#efeef2");
    gr.addColorStop(1, "#f5f4f6");
    g.fillStyle = gr;
    g.fillRect(0, 898, W, H - 898);
    for (const [x, w, a] of [
      [324, 160, 0.5],
      [182, 64, 0.3],
      [466, 64, 0.3],
    ]) {
      gr = g.createLinearGradient(0, 898, 0, 1080);
      gr.addColorStop(0, `rgba(255,255,255,${a})`);
      gr.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = gr;
      g.fillRect(x - w / 2, 898, w, 182);
    }
    gr = g.createLinearGradient(0, 860, 0, 1010);
    gr.addColorStop(0, "rgba(255,255,255,0)");
    gr.addColorStop(0.5, "rgba(255,255,255,.6)");
    gr.addColorStop(1, "rgba(255,255,255,0)");
    g.fillStyle = gr;
    g.fillRect(0, 860, W, 150);

    for (let i = 0; i < 9; i++) {
      const cx = 30 + i * 74 + (rnd() - 0.5) * 40,
        cy = 930 + rnd() * 40,
        rx = 70 + rnd() * 50,
        ry = 18 + rnd() * 14,
        cg = g.createRadialGradient(0, 0, 0, 0, 0, 1);
      cg.addColorStop(0, "rgba(255,255,255,.55)");
      cg.addColorStop(1, "rgba(255,255,255,0)");
      g.save();
      g.translate(cx, cy);
      g.scale(rx, ry);
      g.fillStyle = cg;
      g.fillRect(-1, -1, 2, 2);
      g.restore();
    }

    g.globalCompositeOperation = "lighter";
    for (const [x, y, r, a] of [
      [324, 340, 200, 0.22],
      [182, 400, 90, 0.14],
      [466, 400, 90, 0.14],
    ]) {
      gr = g.createRadialGradient(x, y, 0, x, y, r);
      gr.addColorStop(0, `rgba(255,255,255,${a})`);
      gr.addColorStop(1, "rgba(255,255,255,0)");
      g.fillStyle = gr;
      g.fillRect(x - r, y - r, r * 2, r * 2);
    }
    g.globalCompositeOperation = "source-over";
  })();

  {
    g.setTransform(k, 0, 0, k, 0, 0);
    g.globalCompositeOperation = "multiply";
    const rg = g.createRadialGradient(324, 360, 60, 324, 470, 520);
    rg.addColorStop(0, "rgb(255,255,255)");
    rg.addColorStop(0.4, "rgb(250,250,251)");
    rg.addColorStop(1, "rgb(228,228,232)");
    g.fillStyle = rg;
    g.fillRect(0, 0, 648, 1154);
    const fg2 = g.createLinearGradient(0, 0, 648, 0);
    fg2.addColorStop(0, "rgb(230,230,234)");
    fg2.addColorStop(0.3, "rgb(250,250,251)");
    fg2.addColorStop(0.7, "rgb(250,250,251)");
    fg2.addColorStop(1, "rgb(230,230,234)");
    g.fillStyle = fg2;
    g.fillRect(0, 896, 648, 258);

    const bg3 = g.createLinearGradient(0, 600, 0, 880);
    bg3.addColorStop(0, "rgb(246,246,248)");
    bg3.addColorStop(1, "rgb(234,234,238)");
    g.fillStyle = bg3;
    g.fillRect(118, 600, 412, 280);
    g.globalCompositeOperation = "source-over";
    g.setTransform(1, 0, 0, 1, 0, 0);
  }
  const R0 = R,
    cut = (x, y, w, h) => {
      const cv = canvas(Math.round(w * R0), Math.round(h * R0));
      cv.getContext("2d").drawImage(
        full,
        Math.round(x * R0),
        Math.round(y * R0),
        cv.width,
        cv.height,
        0,
        0,
        cv.width,
        cv.height,
      );
      return { cv, x, y, w, h };
    };

  const wall = canvas(300 * R, 533 * R),
    wg = wall.getContext("2d");
  wg.drawImage(full, 0, 0);
  wg.setTransform(k, 0, 0, k, 0, 0);
  const gr = wg.createLinearGradient(0, 0, 0, 1154);
  gr.addColorStop(0, "#c4c5cf");
  gr.addColorStop(0.55, "#d3d3dc");
  gr.addColorStop(1, "#d8d8e0");
  wg.fillStyle = gr;
  wg.fillRect(0, 0, 100, 905);
  wg.fillRect(548, 0, 100, 905);

  const wallB = canvas(wall.width, wall.height),
    wq = wallB.getContext("2d");
  if ("filter" in wq) {
    wq.filter = "blur(4px)";
    wq.drawImage(wall, 0, 0);
    wq.filter = "none";
  } else {
    const sm = canvas(Math.round(wall.width * 0.4), Math.round(wall.height * 0.4));
    sm.getContext("2d").drawImage(wall, 0, 0, sm.width, sm.height);
    wq.drawImage(sm, 0, 0, wall.width, wall.height);
  }

  const fy = Math.ceil(900 / 2.16),
    cy = Math.ceil(905 / 2.16),
    cw = Math.ceil(100 / 2.16);
  return (APSE = {
    wall: { cv: wallB, x: 0, y: 0, w: 300, h: 533 },
    floor: cut(0, fy, 300, 533 - fy),
    colL: cut(0, 0, cw, cy),
    colR: cut(300 - cw, 0, cw, cy),
    R,
  });
}

function layerXf(c, d) {
  const ez = c.s(d),
    ex = CX + (c.cx - CX) * d - c.ox * (d - c.od),
    ey = CY + (c.cy - CY) * d - c.oy * (d - c.od);
  return [ez, CX - ex * ez, CY - ey * ez];
}

function gauzeBack(g, t) {
  for (const side of [-1, 1])
    for (let i = 0; i < 10; i++) {
      const u = i / 9,
        x0 = 150 + side * (4 + u * 70),
        sway = Math.sin(t * 0.32 + i * 0.7 + side) * 2.2 * (0.4 + u),
        w = 6 + 6 * Math.sin(i * 1.7 + side * 2) ** 2,
        a = 0.3 + 0.16 * Math.sin(i * 2.3 + 1) ** 2;
      const gr = g.createLinearGradient(0, 38, 0, 300);
      gr.addColorStop(0, `rgba(250,250,253,${a})`);
      gr.addColorStop(0.7, `rgba(250,250,253,${a * 0.8})`);
      gr.addColorStop(1, "rgba(250,250,253,0)");
      g.fillStyle = gr;
      g.beginPath();
      g.moveTo(x0 - w / 2, 38);
      g.lineTo(x0 + w / 2, 38);
      g.quadraticCurveTo(x0 + w / 2 + sway, 170, x0 + w / 2 + sway * 1.8 + side * u * 6, 300);
      g.lineTo(x0 - w / 2 + sway * 1.8 + side * u * 6, 300);
      g.quadraticCurveTo(x0 - w / 2 + sway, 170, x0 - w / 2, 38);
      g.closePath();
      g.fill();
    }
}

let GZB = null;
function gauzeBackImg() {
  if (GZB) return GZB;
  const R = 2,
    x0 = 60,
    y0 = 28,
    w = 180,
    h = 284,
    cv = canvas(w * R, h * R),
    q = cv.getContext("2d");
  q.setTransform(R, 0, 0, R, -x0 * R, -y0 * R);
  gauzeBack(q, 0);
  return (GZB = { cv, x: x0, y: y0, w, h });
}
const WALL_D = 0.5,
  FLOOR_D = 0.9,
  DRAPE_D = 0.72;

function softCopy(cv, px) {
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

function drapePaint(side) {
  const R = 2,
    w = 80,
    h = 570,
    cv = canvas(w * R, h * R),
    q = cv.getContext("2d");
  q.setTransform(R, 0, 0, R, 0, 10 * R);

  let sd = 29;
  const rnd = () => (sd = (sd * 16807) % 2147483647) / 2147483647,
    N = 7,
    XS = [6, 15, 27, 36, 48, 57, 68];
  for (let i = 0; i < N; i++) {
    const u = i / (N - 1),
      xc = XS[i] + (rnd() - 0.5) * 3,
      wb = 16 + rnd() * 16,
      a = 0.62 - 0.32 * u + rnd() * 0.06,
      ph = rnd() * 6.28;
    const xs = (y) =>
        xc + Math.sin(y * 0.013 + ph) * 1.6 + Math.pow(Math.max(0, y) / 540, 3) * 14 * (u - 0.25),
      hw = (y) => (wb / 2) * (0.8 + 0.35 * Math.pow(Math.max(0, y) / 540, 2)),
      st = 30;
    q.beginPath();
    for (let k = 0; k <= st; k++) {
      const y = -10 + (560 * k) / st;
      k ? q.lineTo(xs(y) - hw(y), y) : q.moveTo(xs(y) - hw(y), y);
    }
    for (let k = st; k >= 0; k--) {
      const y = -10 + (560 * k) / st;
      q.lineTo(xs(y) + hw(y), y);
    }
    q.closePath();
    const gr = q.createLinearGradient(xc - wb / 2, 0, xc + wb / 2, 0);
    gr.addColorStop(0, `rgba(176,178,196,${a * 0.35})`);
    gr.addColorStop(0.4, `rgba(255,255,255,${a})`);
    gr.addColorStop(0.62, `rgba(252,252,255,${a * 0.92})`);
    gr.addColorStop(1, `rgba(176,178,196,${a * 0.32})`);
    q.fillStyle = gr;
    q.fill();
  }
  {
    const gr = q.createLinearGradient(0, -10, 0, 30);
    gr.addColorStop(0, "rgba(250,250,253,.6)");
    gr.addColorStop(1, "rgba(250,250,253,0)");
    q.fillStyle = gr;
    q.fillRect(0, -10, w, 40);
  }
  let out = softCopy(cv, 1.2);
  if (side) {
    const m = canvas(out.width, out.height),
      mq = m.getContext("2d");
    mq.translate(out.width, 0);
    mq.scale(-1, 1);
    mq.drawImage(out, 0, 0);
    out = m;
  }
  return { cv: out, x: side ? W - w + 6 : -6, y: -10, w, h };
}

function swagPaint(o) {
  const { x0, x1, yT, yH, yD, n, A, blur } = o,
    tone = o.tone || { wt: "253,252,252", sh: "160,160,180" },
    R = 2,
    pad = 8,
    w = x1 - x0,
    depth = yD - yH,
    h = yD - yT + depth * 0.5 + pad * 2;
  const cv = canvas(Math.ceil(w * R), Math.ceil(h * R)),
    q = cv.getContext("2d");
  q.setTransform(R, 0, 0, R, -x0 * R, -(yT - pad) * R);
  const WT = (a) => `rgba(${tone.wt},${Math.min(1, a * A * 1.3)})`,
    SH = (a) => `rgba(${tone.sh},${Math.min(1, a * A * 2.2)})`;
  {
    const gr = q.createLinearGradient(0, yT, 0, yH + 4);
    gr.addColorStop(0, WT(0.48));
    gr.addColorStop(1, WT(0.34));
    q.fillStyle = gr;
    q.fillRect(x0, yT, w, yH - yT + 4);
    for (let x = x0; x < x1; x += 4.5) {
      q.fillStyle = SH(0.035);
      q.fillRect(x, yT, 1.3, yH - yT + 3);
      q.fillStyle = WT(0.16);
      q.fillRect(x + 2, yT, 1.1, yH - yT + 3);
    }
  }
  const sw = w / n,
    yb = (a, u) => yH + depth * Math.pow(Math.sin(Math.PI * u), 0.85);
  for (let i = 0; i < n; i++) {
    const a = x0 + i * sw;

    q.save();
    q.translate(0, 2);
    q.beginPath();
    for (let m = 0; m <= 40; m++) {
      const u = m / 40;
      m ? q.lineTo(a + sw * u, yb(a, u)) : q.moveTo(a + sw * u, yb(a, u));
    }
    q.strokeStyle = SH(0.035);
    q.lineWidth = 3;
    q.stroke();
    q.restore();
    q.beginPath();
    q.moveTo(a, yH - 2);
    q.lineTo(a + sw, yH - 2);
    for (let k = 40; k >= 0; k--) {
      const u = k / 40;
      q.lineTo(a + sw * u, yb(a, u));
    }
    q.closePath();
    const gr = q.createLinearGradient(0, yH, 0, yD);
    gr.addColorStop(0, WT(0.34));
    gr.addColorStop(0.75, WT(0.48));
    gr.addColorStop(1, WT(0.6));
    q.fillStyle = gr;
    q.fill();
    for (let k = 1; k <= 5; k++) {
      const f = k / 6;
      q.beginPath();
      for (let m = 0; m <= 30; m++) {
        const u = 0.05 + (0.9 * m) / 30,
          y = yH + depth * f * Math.pow(Math.sin(Math.PI * u), 0.85) + 1;
        m ? q.lineTo(a + sw * u, y) : q.moveTo(a + sw * u, y);
      }
      q.strokeStyle = WT(0.4);
      q.lineWidth = 2.4;
      q.stroke();
      q.save();
      q.translate(0, 1.6);
      q.strokeStyle = SH(0.05);
      q.lineWidth = 1;
      q.stroke();
      q.restore();
    }
    q.beginPath();
    for (let m = 0; m <= 40; m++) {
      const u = m / 40;
      m ? q.lineTo(a + sw * u, yb(a, u)) : q.moveTo(a + sw * u, yb(a, u));
    }
    q.strokeStyle = WT(0.55);
    q.lineWidth = 1.3;
    q.stroke();
  }
  for (let i = 0; i <= n; i++) {
    const xp = x0 + i * sw,
      L = depth * 1.2,
      tw = Math.min(15, sw * 0.15);
    for (const s2 of [-1, 1]) {
      const xa = xp + s2,
        xb = xp + s2 * tw;
      q.beginPath();
      q.moveTo(xa, yH - 4);
      q.lineTo(xb, yH - 4);
      q.lineTo(xb + s2 * 2, yH + L * (s2 > 0 ? 1 : 0.8));
      q.lineTo(xa, yH + L * 0.5);
      q.closePath();
      const gr = q.createLinearGradient(xa, 0, xb, 0);
      gr.addColorStop(0, WT(0.48));
      gr.addColorStop(0.5, WT(0.34));
      gr.addColorStop(1, SH(0.05));
      q.fillStyle = gr;
      q.fill();
    }
    const rg = q.createRadialGradient(xp, yH, 0, xp, yH, 8);
    rg.addColorStop(0, WT(0.75));
    rg.addColorStop(0.6, WT(0.42));
    rg.addColorStop(1, WT(0));
    q.fillStyle = rg;
    q.fillRect(xp - 8, yH - 8, 16, 16);
  }
  return { cv: blur ? softCopy(cv, blur * R) : cv, x: x0, y: yT - pad, w, h };
}

const VEIL_D = { B: 0.62, M: 0.9, F: 1.25 };

const NIGHT = new WeakMap();

function nightOf(src, bl = 0, soft = false) {
  if (!src) return src;
  let M = NIGHT.get(src);
  if (!M) NIGHT.set(src, (M = {}));
  const mk = soft ? bl + "s" : bl;
  if (M[mk]) return M[mk];
  const w = src.naturalWidth || src.width,
    h = src.naturalHeight || src.height;
  if (!w || !h) return src;
  let o;
  o = canvas(w, h);
  const q = o.getContext("2d");
  q.drawImage(src, 0, 0);
  const D = q.getImageData(0, 0, w, h),
    d = D.data;
  for (let i = 0; i < d.length; i += 4) {
    if (!d[i + 3]) continue;
    const r = d[i],
      g2 = d[i + 1],
      b = d[i + 2],
      l = (r * 0.3 + g2 * 0.59 + b * 0.11) / 255;

    let v = soft ? Math.pow(l, 2.3) * 0.6 : Math.pow(l, 5) * 0.58;
    if (l > 0.965) v += Math.pow((l - 0.965) / 0.035, 1.5) * 0.07;
    const cr = (r / 255 - l) * 0.35,
      cg = (g2 / 255 - l) * 0.35,
      cb = (b / 255 - l) * 0.35;
    d[i] = Math.max(0, Math.min(255, (v * 0.8 + 0.012 + cr) * 255));
    d[i + 1] = Math.max(0, Math.min(255, (v * 0.9 + 0.016 + cg) * 255));
    d[i + 2] = Math.max(0, Math.min(255, (v * 1.06 + 0.024 + cb) * 255));
  }
  q.putImageData(D, 0, 0);
  if (bl > 0 && "filter" in q) {
    const t2 = canvas(w, h),
      tq = t2.getContext("2d");
    tq.filter = `blur(${bl}px)`;
    tq.drawImage(o, 0, 0);
    o = t2;
  }
  M[mk] = o;
  return o;
}
const nightIf = (src, night, bl = 0) => (night ? nightOf(src, bl) : src);

const TINT_C = { flora: [251, 245, 234], prism: [246, 236, 246], moon: [232, 236, 246] };
function envK(card) {
  const dim = Math.max(clamp(card._dim || 0, 0, 1), 0.3 * (card.cloud || 0)),
    dp = clamp(card._deep || 0, 0, 1),
    o1 = 0.45 + 0.55 * dim,
    cc = 0.776 * (1 - dp) + 0.59 * dp,
    r0 = Math.min(1, (1 - o1 * (1 - cc)) / 0.899),
    r = 1 - (0.6 + 0.32 * dp) * (1 - r0);
  const tg =
      OPT.tint === "light"
        ? TINT_C[OPT.light === "flora" ? "flora" : OPT.light === "prism" ? "prism" : "moon"].map(
            (v) => v / 255,
          )
        : [1, 1, 1],
    T = card._envT || (card._envT = tg.slice());
  for (let i = 0; i < 3; i++) {
    T[i] += (tg[i] - T[i]) * 0.05;
    if (Math.abs(T[i] - tg[i]) < 0.002) T[i] = tg[i];
  }
  return [r, T];
}

function envOverlay(c, y0, r, T) {
  const mn = Math.min(T[0], T[1], T[2]),
    ta = (1 - mn) * r;
  if (r > 0.995 && ta < 0.004) return;
  const g = c.g,
    f = 14;
  c.scr();
  g.save();
  g.globalCompositeOperation = "source-atop";
  const band = (rgb, a) => {
    const gr = g.createLinearGradient(0, y0 - f, 0, y0 + f);
    gr.addColorStop(0, `rgba(${rgb},0)`);
    gr.addColorStop(1, `rgba(${rgb},${a})`);
    g.fillStyle = gr;
    g.fillRect(-20, y0 - f, W + 40, H + 40 - y0 + f);
  };
  if (r < 0.995) band("0,0,0", 1 - r);
  if (ta > 0.004) band(T.map((v) => Math.round(clamp((v - mn) / (1 - mn), 0, 1) * 255)).join(","), ta);
  g.restore();
}
const VEIL_TONE = {
  flora: { wt: "250,250,249", sh: "150,152,166" },
  prism: { wt: "232,224,236", sh: "140,128,158" },
  moon: { wt: "230,231,238", sh: "138,140,158" },
  dim: { wt: "214,213,219", sh: "120,120,134" },
  deep: { wt: "178,177,186", sh: "92,92,106" },
  night: { wt: "70,76,92", sh: "8,9,14" },
};
const VEILS = {};
const tintKey = () =>
  OPT.tint === "light" ? (OPT.light === "flora" ? "flora" : OPT.light === "prism" ? "prism" : "moon") : "";
const toneT = (T, tk) => {
  if (!tk) return T;
  const M = TINT_C[tk],
    f = (s) =>
      s
        .split(",")
        .map((v, i) => Math.round((+v * M[i]) / 255))
        .join(",");
  return { wt: f(T.wt), sh: f(T.sh) };
};
const veils = (key, tk = "") =>
  VEILS[key + "|" + tk] ||
  (VEILS[key + "|" + tk] = ((T) => ({
    B: swagPaint({ x0: -70, x1: 370, yT: -90, yH: 26, yD: 58, n: 4, A: 0.85, blur: 0.5, tone: T }),
    M: swagPaint({ x0: -80, x1: 380, yT: -90, yH: 0, yD: 32, n: 3, A: 0.72, blur: 1, tone: T }),
    F: swagPaint({ x0: -90, x1: 390, yT: -100, yH: -30, yD: 4, n: 3, A: 0.42, blur: 2.6, tone: T }),
  }))(toneT(VEIL_TONE[key] || VEIL_TONE.flora, tk)));

function whiteLayers(card) {
  if (card.wl) return card.wl;
  const night = card.def.theme !== "white",
    N = (c0, bl = 0) => (night ? nightOf(c0, bl) : c0),
    A = apsePaint(),
    cv = card.cv,
    box = document.createElement("div");
  box.className = "wbg";
  if (night) card.el.classList.add("wn");
  const size = (e, L) => {
    e.style.width = (L.w / W) * 100 + "%";
    e.style.height = (L.h / H) * 100 + "%";
  };
  const items = [],
    add = (el, L, d) => {
      el.classList.add("wl");
      size(el, L);
      box.appendChild(el);
      items.push({ el, d, x: L.x, y: L.y, w: L.w, h: L.h, s: "" });
    };

  const slot = () => {
      const d = document.createElement("div");
      d.className = "flslot";
      box.appendChild(d);
      return d;
    },
    slots = {};
  add(night ? N(A.wall.cv, 4) : A.wall.cv, A.wall, WALL_D);

  let alt = null;
  {
    const AB = altarBack(),
      wrap = document.createElement("div");
    wrap.appendChild(AB.cv);
    add(wrap, AB, WALL_D);
    alt = items[items.length - 1];
  }
  {
    const G = gauzeBackImg(),
      wrap = document.createElement("div"),
      gc = N(G.cv, 3);
    gc.className = "gzs";
    wrap.appendChild(gc);
    add(wrap, G, WALL_D);
  }
  slots.back = slot();

  if (night) {
    const hz = document.createElement("div");
    hz.className = "nhaze";
    add(hz, { x: -150, y: -260, w: 600, h: 1053 }, WALL_D);
  }
  add(night ? N(A.floor.cv, 2) : A.floor.cv, A.floor, FLOOR_D);
  slots.floor = slot();

  for (const side of [0, 1]) {
    const D = drapePaint(side),
      wrap = document.createElement("div"),
      dc = N(D.cv, 2);
    dc.className = "gzs dps";
    wrap.appendChild(dc);
    add(wrap, D, DRAPE_D);
  }
  slots.side = slot();

  {
    const wb = document.createElement("div");
    wb.className = "wbase";
    box.appendChild(wb);
  }

  {
    const tn = document.createElement("div");
    tn.className = "wtint";
    box.appendChild(tn);
  }

  {
    const dm = document.createElement("div");
    dm.className = "wdim";
    add(dm, { x: -150, y: -260, w: 600, h: 1053 }, WALL_D);
  }

  if (!night) {
    for (const cl of ["wdeep", "wglow"]) {
      const d = document.createElement("div");
      d.className = cl;
      box.appendChild(d);
    }
  }
  cv.before(box);
  const vig = document.createElement("div");
  vig.className = "wvig";
  cv.after(vig);

  slots.front = document.createElement("div");
  slots.front.className = "wfg";
  vig.before(slots.front);
  return (card.wl = { box, items, slots, fl: [], flN: 0, alt, night });
}

const FLORA_IMG = [];
let FLORA_ALL = null;

const CLOUD = (() => {
  const S = [],
    A = [],
    h = (n) => {
      const x = Math.sin(n * 91.7 + 47.3) * 43758.5453;
      return x - Math.floor(x);
    };
  return (t) => {
    while (!S.length || S[S.length - 1] < t + 10) {
      const k = S.length;
      S.push((k ? S[k - 1] : 14) + 32 + 20 * h(k));
      A.push(0.55 + 0.45 * h(k + 0.5));
    }
    let v = 0;
    for (let k = S.length - 1; k >= 0 && S[k] > t - 9; k--) {
      const u = t - S[k];
      if (u > 0)
        v = Math.max(v, A[k] * (u < 2 ? ease(u / 2) : u < 5 ? 1 : 1 - ease(Math.min(1, (u - 5) / 2.5))));
    }
    return v;
  };
})();
const floraJobs = () =>
  FLORA_ALL ||
  (FLORA_ALL = [
    () => [
      { wash: true, slot: "back" },
      { L: floraLowWin(), d: WALL_D, slot: "back" },
      { L: floraV("back"), d: WALL_D, slot: "back", alt: "back" },
    ],
    () => [
      { wash: "fl2", slot: "floor" },
      { L: floraFloor(), d: FLOOR_D, slot: "floor", patch: true },
    ],
    () => [{ L: floraV("s0"), d: 0.76, slot: "side", k: 0.9, alt: "s0" }],
    () => [{ L: floraV("s1"), d: 0.76, slot: "side", k: 0.9, alt: "s1" }],
    () => floraFront().map((L) => ({ L, d: L.d, slot: "front", sway: L.sway, front: true })),
    () => {
      for (let i = 0; i < 5; i++) bloomSheet(i);
      return [];
    },
    () => {
      floraNest(SED_X, 444);
      return [];
    },
  ]);
function floraStep(card, L) {
  const jobs = floraJobs();
  if (L.flN >= jobs.length) return;
  if (FLORA_IMG.length <= L.flN) FLORA_IMG.push(jobs[FLORA_IMG.length]());
  for (const P of FLORA_IMG[L.flN]) {
    if (P.wash) {
      const el = document.createElement("div");
      el.className = "flwash" + (P.wash === "fl2" ? " fl2" : "");
      el.style.opacity = 0;
      L.slots[P.slot].appendChild(el);
      L.fl.push({ el, wash: true, o: -1 });
      continue;
    }
    const el = document.createElement("div"),
      cv = L.night
        ? (() => {
            const c2 = canvas(P.L.cv.width, P.L.cv.height);
            c2.getContext("2d").drawImage(nightOf(P.L.cv, P.d === WALL_D ? 4 : P.front ? 0 : 2), 0, 0);
            return c2;
          })()
        : P.L.cv.isConnected
          ? (() => {
              const c2 = canvas(P.L.cv.width, P.L.cv.height);
              c2.getContext("2d").drawImage(P.L.cv, 0, 0);
              return c2;
            })()
          : P.L.cv;
    if (P.sway) {
      cv.className = "fsw";
    }
    el.appendChild(cv);
    el.classList.add("wl");
    el.style.width = (P.L.w / W) * 100 + "%";
    el.style.height = (P.L.h / H) * 100 + "%";
    el.style.opacity = 0;
    L.slots[P.slot].appendChild(el);
    if (P.shade) el.classList.add("fshade");
    L.fl.push({
      el,
      d: P.d,
      x: P.L.x,
      y: P.L.y,
      w: P.L.w,
      h: P.L.h,
      s: "",
      o: -1,
      front: !!P.front,
      k: P.k || 1,
      patch: !!P.patch,
      shade: !!P.shade,
      alt: P.alt,
      fm: OPT.flowers,
    });
  }
  L.flN++;
}
{
  const floraBg = (card, g) => {
    const L = whiteLayers(card),
      c = card.c;

    {
      const now = performance.now(),
        dt = Math.min(0.1, (now - (card._flT || now)) / 1000),
        tg = OPT.light === "flora" ? 1 : 0;
      card._flT = now;
      if (card.flo == null) card.flo = tg;
      card.flo += (tg - card.flo) * (1 - Math.exp(-dt / 0.55));
      if (Math.abs(card.flo - tg) < 0.002) card.flo = tg;
      if (card.flo > 0 || tg) floraStep(card, L);
      card.cv.parentNode.classList.toggle("flo", tg === 1);
      card.cv.parentNode.classList.toggle("wd0", OPT.wdeep === "old");
      {
        const tc =
          OPT.tint === "light"
            ? "tint-" + (OPT.light === "flora" ? "flora" : OPT.light === "prism" ? "prism" : "moon")
            : "";
        if (tc !== L.tc) {
          const st = card.cv.parentNode;
          if (L.tc) st.classList.remove(L.tc);
          if (tc) st.classList.add(tc);
          L.tc = tc;
        }
      }
      {
        const o = OPT.altar === "table" ? Math.round((1 - card.flo) * 100) / 100 : 0;
        if (L.alt && o !== L.altO) {
          L.altO = o;
          L.alt.el.style.opacity = o;
          L.alt.el.style.visibility = o > 0 ? "" : "hidden";
        }
      }

      const cl = (card.cloud = CLOUD(card.t)),
        bz = BREEZE(card.t, 0.9),
        bzO = BREEZE(card.t, -0.4),
        tt = card.t;

      const q8 = (v) => (Math.round(v * 8) / 8).toFixed(3);

      for (const it of L.fl)
        if (it.alt && it.fm !== OPT.flowers) {
          it.fm = OPT.flowers;
          const S = floraV(it.alt),
            cv2 = L.night
              ? (() => {
                  const c2 = canvas(S.cv.width, S.cv.height);
                  c2.getContext("2d").drawImage(nightOf(S.cv, it.d === WALL_D ? 4 : 2), 0, 0);
                  return c2;
                })()
              : S.cv.isConnected
                ? (() => {
                    const c2 = canvas(S.cv.width, S.cv.height);
                    c2.getContext("2d").drawImage(S.cv, 0, 0);
                    return c2;
                  })()
                : S.cv;
          it.el.replaceChild(cv2, it.el.firstChild);
        }
      for (const it of L.fl) {
        const o =
          Math.round(
            card.flo *
              (it.k || 1) *
              (it.front ? c.vis(it.d) * (OPT.flowers === "real" ? (it.d < 1.2 ? 0 : 0.3) : 1) : 1) *
              (it.shade ? 1 - 0.85 * cl : 1) *
              100,
          ) / 100;
        if (o !== it.o) {
          it.o = o;
          it.el.style.opacity = o;
          it.el.style.visibility = o > 0 ? "" : "hidden";
        }
        if (o <= 0 || it.wash) continue;
        const [ez, tx, ty] = layerXf(c, it.d),
          X = ((ez * it.x + tx) / it.w) * 100,
          Y = ((ez * it.y + ty) / it.h) * 100,
          pz = card.pz || {},
          ex2 = it.patch
            ? ` skewX(${(-(pz.az || 0) * 22).toFixed(2)}deg) scaleY(${(1 - 0.22 * (pz.el || 0)).toFixed(3)})`
            : it.shade
              ? ` translate(${q8(Math.sin(tt * 0.35) * 0.6 + Math.sin(tt * 0.9 + 1) * 0.25 + bzO * (1.2 + 1.6 * Math.sin(tt * 3.1)))}%,${q8(bzO * 0.4 * Math.sin(tt * 2.3))}%) rotate(${(Math.round((Math.sin(tt * 0.27) * 0.3 + bzO * 0.5 * Math.sin(tt * 2.7)) * 40) / 40).toFixed(3)}deg)`
              : it.front
                ? ` skewX(${(-bz * 2.2).toFixed(2)}deg)`
                : it.alt && it.alt[0] === "s"
                  ? ` skewX(${(-bz * 0.9).toFixed(2)}deg)`
                  : "",
          s2 = `translate(${X.toFixed(3)}%,${Y.toFixed(3)}%) scale(${ez.toFixed(5)})` + ex2;
        if (s2 !== it.s) {
          it.s = s2;
          it.el.style.transform = s2;
        }
        if (it.patch) {
          const o2 = Math.round(o * (0.72 + 0.28 * slowN(card.t * 0.21)) * (1 - 0.5 * cl) * 100) / 100;
          if (o2 !== it.o2) {
            it.o2 = o2;
            it.el.style.opacity = o2;
          }
        }
      }
    }

    {
      const dp = OPT.sky === "deep" ? 1 : 0;
      card._deep = card._deep == null ? dp : card._deep + (dp - card._deep) * 0.08;
      if (Math.abs(card._deep - dp) < 0.004) card._deep = dp;
      const pv = Math.round(card._deep * 100) / 100;
      if (pv !== card._deepV) {
        card._deepV = pv;
        L.box.style.setProperty("--skydeep", pv);
        card.cv.parentNode.style.setProperty("--skydeep", pv);
      }
    }
    {
      const dim = OPT.sky === "dim" || OPT.sky === "deep" ? 1 : 0;
      card._dim = card._dim == null ? dim : card._dim;
      card._dim += (dim - card._dim) * 0.08;
      if (Math.abs(card._dim - dim) < 0.004) card._dim = dim;
      const dv = Math.round(Math.max(card._dim, 0.3 * (card.cloud || 0)) * 100) / 100;
      if (dv !== card._dimV) {
        card._dimV = dv;
        L.box.style.setProperty("--skydim", dv);
        card.cv.parentNode.style.setProperty("--skydim", dv);
      }
    }
    for (const it of L.items) {
      const [ez, tx, ty] = layerXf(c, it.d),
        X = ((ez * it.x + tx) / it.w) * 100,
        Y = ((ez * it.y + ty) / it.h) * 100,
        s = `translate(${X.toFixed(3)}%,${Y.toFixed(3)}%) scale(${ez.toFixed(5)})`;
      if (s !== it.s) {
        it.s = s;
        it.el.style.transform = s;
      }
    }
    g.setTransform(1, 0, 0, 1, 0, 0);
    g.globalAlpha = 1;
    g.globalCompositeOperation = "source-over";
    g.clearRect(0, 0, card.cv.width, card.cv.height);

    if (L.night) {
      const o = Math.round(card.flo * 100) / 100;
      if (o !== L.bxO) {
        L.bxO = o;
        L.box.style.opacity = o;
        L.box.style.visibility = o > 0 ? "" : "hidden";
      }
      if (card.flo < 0.999) nightFill(card, g, 1 - card.flo);
    }
  };

  const nightFill = (card, g, a = 1) => {
    const cv = card.cv;
    g.setTransform(1, 0, 0, 1, 0, 0);
    if (OPT.moonc !== "cool") {
      g.fillStyle = a >= 1 ? "#070a08" : `rgba(7,10,8,${a})`;
      g.fillRect(0, 0, cv.width, cv.height);
      return;
    }
    const w = cv.width,
      h = cv.height,
      gr = g.createRadialGradient(w * 0.5, h * 0.3, 0, w * 0.5, h * 0.34, h * 0.78);
    gr.addColorStop(0, `rgba(37,45,60,${a})`);
    gr.addColorStop(0.35, `rgba(27,33,46,${a})`);
    gr.addColorStop(0.75, `rgba(18,22,31,${a})`);
    gr.addColorStop(1, `rgba(13,16,23,${a})`);
    g.fillStyle = gr;
    g.fillRect(0, 0, w, h);
  };
  THEMES.white.bg = (card, g) => {
    TH.floK = 0;
    floraBg(card, g);
  };

  THEMES.dark.bg = (card, g) => {
    TH.floK = card.flo || 0;
    TH.fog = OPT.moonc === "cool" ? "14,18,26" : THEMES.dark.fog;
    TH.box = OPT.dui === "cool" ? "13,17,25" : THEMES.dark.box;
    if (OPT.light === "flora" || (card.flo || 0) > 0.001 || card.wl) {
      floraBg(card, g);
      TH.floK = card.flo || 0;
      return;
    }
    nightFill(card, g);
  };

  setTimeout(() => {
    for (const k of ["flora", "dim", "prism", "deep"]) veils(k);
  }, 2600);

  THEMES.dark.veil = (c, L) => {
    const k = c.card.flo || 0;
    if (k < 0.01) return;
    const v = c.W(VEIL_D[L]);
    if (v < 0.01) return;
    const g = c.g,
      V = veils("night")[L],
      lag = { B: 0, M: 0.35, F: 0.7 }[L],
      bz = BREEZE(c.card.t, lag),
      dx = bz * { B: 2.4, M: 3.2, F: 4 }[L];

    const sk = 1 - 0.22 * clamp(c.card._dim || 0, 0, 1) - 0.2 * clamp(c.card._deep || 0, 0, 1);
    g.globalAlpha = Math.min(1, v) * k * sk;
    g.drawImage(V.cv, V.x + dx, V.y, V.w, V.h * (1 - 0.035 * bz));
    g.globalAlpha = 1;
  };
  THEMES.white.veil = (c, L) => {
    const v = c.W(VEIL_D[L]);
    if (v < 0.01) return;
    const g = c.g,
      dm = clamp(c.card._dim || 0, 0, 1),
      dp = clamp(c.card._deep || 0, 0, 1),
      tk = tintKey(),
      V0 = veils(OPT.light, tk)[L],
      VD0 = veils("dim", tk)[L],
      VP0 = veils("deep", tk)[L];

    const lag = { B: 0, M: 0.35, F: 0.7 }[L],
      bz = BREEZE(c.card.t, lag),
      dx = bz * { B: 2.4, M: 3.2, F: 4 }[L] * (1 + 0.25 * Math.sin(c.card.t * 2.2 + lag * 3)),
      sy = 1 - 0.035 * bz,
      mv = (V) => ({ cv: V.cv, x: V.x + dx, y: V.y, w: V.w, h: V.h * sy }),
      V = mv(V0),
      VD = mv(VD0),
      VP = mv(VP0);

    if (dm < 0.99) {
      g.globalAlpha = Math.min(1, v) * (1 - dm);
      g.drawImage(V.cv, V.x, V.y, V.w, V.h);
    }
    if (dm > 0.01 && dp < 0.99) {
      g.globalAlpha = Math.min(1, v) * dm * (1 - dp);
      g.drawImage(VD.cv, VD.x, VD.y, VD.w, VD.h);
    }

    if (dp > 0.01) {
      g.globalAlpha = Math.min(1, v) * dp;
      g.drawImage(VP.cv, VP.x, VP.y, VP.w, VP.h);
    }
    g.globalAlpha = 1;
  };
}
