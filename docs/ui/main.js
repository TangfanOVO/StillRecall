// 场景切换与工具栏
"use strict";
{
  const n = 160,
    cv = canvas(n),
    g = cv.getContext("2d"),
    im = g.createImageData(n, n);
  let a = 7;
  for (let i = 0; i < n * n; i++) {
    a = (a * 16807) % 2147483647;
    const v = (a / 2147483647) * 255,
      o = i * 4;
    im.data[o] = im.data[o + 1] = im.data[o + 2] = v;
    im.data[o + 3] = 255;
  }
  g.putImageData(im, 0, 0);
  document.documentElement.style.setProperty("--grain", `url(${cv.toDataURL()})`);
}

const DEFS = [DEF_CURTAIN_W, DEF_CURTAIN, DEF_WEB];
boot(DEFS, document.getElementById("grid"));
for (const c of cards) if (c.def.theme === "white") c.el.classList.add("wt");

{
  const W = cards.find((c) => c.def.id === "curtainW"),
    D = cards.find((c) => c.def.id === "curtain"),
    pair = [W, D].filter(Boolean),
    grid = document.getElementById("grid");
  const WEB = cards.find((c) => c.def.id === "web"),
    ALL = [W, D, WEB].filter(Boolean);
  const keep = () => null;
  if (ALL.length && grid) {
    const duo = document.createElement("div");
    duo.className = "duo";
    grid.classList.add("g1");
    grid.prepend(duo);
    ALL.forEach((c) => duo.appendChild(c.el));

    const park = document.createElement("div");
    park.className = "park";
    document.body.appendChild(park);

    const row = document.createElement("div");
    row.className = "duorow";
    duo.before(row);
    row.appendChild(duo);
    const dock = document.createElement("div");
    dock.className = "dock";
    row.appendChild(dock);
    const seg = (cls, items, on) => {
      const el = document.createElement("div");
      el.className = "seg " + cls;
      el.setAttribute("role", "group");
      const th = document.createElement("i");
      th.className = "thumb";
      el.appendChild(th);
      const bs = items.map(([v, t]) => {
        const b = document.createElement("button");
        b.type = "button";
        b.dataset.v = v;
        b.textContent = t;
        b.addEventListener("click", () => on(v));
        el.appendChild(b);
        return b;
      });
      el.set = (v) => {
        let at = null;
        bs.forEach((b) => {
          const p = b.dataset.v === v;
          b.setAttribute("aria-pressed", p);
          if (p) at = b;
        });
        if (at && at.offsetWidth) {
          if (!th._x) th.style.transition = "none";
          th.style.width = at.offsetWidth + "px";
          th.style.transform = `translateX(${at.offsetLeft}px)`;
          if (!th._x) {
            void th.offsetWidth;
            th.style.transition = "";
          }
          th._x = 1;
        }
        el._v = v;
      };
      el.bs = bs;
      return el;
    };
    const tbar = document.createElement("div");
    tbar.className = "tbar";
    grid.prepend(tbar);
    tbar.after(grid.querySelector(".instruction"));

    const NM = { curtainW: "珠帘·白", curtain: "珠帘·暗", web: "蛛网" };

    let sel = new Set(["curtainW"]);
    const pick = seg(
      "pick",
      ALL.map((c) => [c.def.id, NM[c.def.id]]),
      (id) => {
        if (sel.has(id)) return;
        setSel(new Set([id]), false);
        document.dispatchEvent(new CustomEvent("change-scene"));
      },
    );
    if (ALL.length > 1) tbar.appendChild(pick);

    let tuneOn = false;
    const useg = seg("tune", [["on", "调节"]], () => setTune(!tuneOn));
    tbar.appendChild(useg);

    const mseg = seg("modes2", MODES, (m) => {
      ALL.forEach((c) => {
        if (c.parked) {
          c.setMode(m);
          c.replay = false;
        } else c.goMode(m, false);
      });
      mseg.set(m);
    });
    if (DEMO) tbar.appendChild(mseg);

    const sseg = seg("snd", [["on", "声音"]], () => {
      AU.on = !AU.on;
      sseg.set(AU.on ? "on" : null);
      sseg.classList.toggle("on", AU.on);
      if (AU.on) ding(660, 0.8, 0.05);
    });
    sseg.title = "声音";
    tbar.appendChild(sseg);

    const host = W || pair[0] || ALL[0],
      op = host.el.querySelector(".opts");
    if (op) {
      dock.appendChild(op);
      op.classList.add("shared");
    }
    {
      const n = document.createElement("p");
      n.className = "dnote";
      n.textContent = "这里只放选着的几张用得上的；换到花窗、彩窗时，那种光才有的几样才出来。";
      dock.appendChild(n);
    }

    const nt = document.createElement("div");
    nt.className = "notes";
    row.after(nt);
    const NOTE = new Map();
    for (const [key, c, title] of [
      ["curtain", host, "珠帘"],
      ["web", WEB, "蛛网"],
    ]) {
      if (!c) continue;
      const sec = document.createElement("section");
      sec.className = "nsec";
      sec.innerHTML = `<h4>${title}</h4>`;
      for (const s of [".cap", ".map", ".how"]) {
        const e = c.el.querySelector(s);
        if (e) sec.appendChild(e);
      }
      nt.appendChild(sec);
      NOTE.set(key, sec);
    }
    ALL.forEach((c) => c.el.classList.add("in-duo"));
    const vis = () => ALL.filter((c) => sel.has(c.def.id));

    const flipAt = () => {
      const els = ALL.map((c) => c.el).filter((e) => e.offsetParent && e.parentElement === duo),
        R = new Map(els.map((e) => [e, e.getBoundingClientRect()]));
      return () => {
        for (const [e, a] of R) {
          if (!e.offsetParent || e.parentElement !== duo) continue;
          const b = e.getBoundingClientRect();
          if (!b.width) continue;
          const dx = a.left - b.left,
            dy = a.top - b.top,
            k = a.width / b.width;
          if (Math.abs(dx) < 1 && Math.abs(dy) < 1 && Math.abs(k - 1) < 0.01) continue;
          e.animate(
            [
              { transformOrigin: "0 0", transform: `translate(${dx}px,${dy}px) scale(${k})` },
              { transformOrigin: "0 0", transform: "none" },
            ],
            { duration: 460, easing: "cubic-bezier(.22,.9,.24,1)" },
          );
        }
      };
    };
    const apply = (anim = true) => {
      const V = vis(),
        n = V.length,
        fl = anim ? flipAt() : null;
      duo.classList.toggle("pair", n > 1);
      row.classList.toggle("pair", n > 1);
      duo.dataset.n = n;
      for (const c of ALL) {
        const show = sel.has(c.def.id);
        if (show) {
          clearTimeout(c._pk);
          if (c.el.parentElement !== duo) {
            const nx = ALL.slice(ALL.indexOf(c) + 1)
              .map((x) => x.el)
              .find((e) => e.parentElement === duo);
            duo.insertBefore(c.el, nx || null);
          }
          c.el.classList.remove("gone");
          if (c.parked) {
            const o = pair.includes(c) && pair.find((x) => x !== c && !x.parked);
            if (o) syncFrom(c, o);
            c.parked = false;
            c.pend = 0;
          }
          if (c.el.classList.contains("off")) {
            c.el.classList.remove("off");
            if (anim) c.el.animate([{ opacity: 0 }, { opacity: 1 }], { duration: 520, easing: "ease-out" });
          }
        } else if (c.el.parentElement === duo && !c.el.classList.contains("off")) {
          c.el.classList.add("off");

          const go = () => {
            if (sel.has(c.def.id)) return;
            c.parked = true;
            c.el.classList.add("gone");
            park.appendChild(c.el);
          };
          if (anim && n === 1 && V[0] && pair.includes(V[0]) && pair.includes(c))
            c._pk = setTimeout(() => {
              const f2 = flipAt();
              go();
              f2();
            }, 620);
          else go();
        }
      }
      if (fl) fl();
      for (const [k, sec] of NOTE)
        sec.hidden = !V.some((c) => (k === "curtain" ? pair.includes(c) : c.def.id === k));
      const cv = V.filter((c) => pair.includes(c));
      host.panelTh = cv.length === 1 ? (cv[0].def.theme === "white" ? "white" : "dark") : "both";
      host.visIds = new Set(V.map((c) => c.def.id));
      host.markOpt();
      pick.bs.forEach((b) => b.setAttribute("aria-pressed", sel.has(b.dataset.v)));
      pageCls();
    };

    const pageCls = () => {
      const H = document.documentElement,
        V = vis(),
        onlyW = V.length === 1 && V[0] === W;
      H.classList.toggle("pg-w", onlyW);
      H.classList.toggle("pg-c", !onlyW && !V.includes(W) && OPT.dui === "cool");
    };
    {
      const mo = host.markOpt.bind(host);
      host.markOpt = () => {
        mo();
        pageCls();
      };
    }

    const syncFrom = (c, o) => {
      c.t = o.t;
      c.mt = o.mt;
      const cp = (A, B) => {
        if (!A || !B) return;
        for (const k in B) {
          const x = B[k],
            y = A[k];
          if (x && typeof x === "object" && "v" in x && "s" in x && y) {
            y.v = x.v;
            y.t = x.t;
            y.s = x.s;
          } else if (typeof x === "number" && typeof y === "number") A[k] = x;
        }
      };
      cp(c.cam, o.cam);
      cp(c.camPre, o.camPre);
      cp(c.sp, o.sp);
      cp(c.orb, o.orb);
      cp(c.pz, o.pz);
      if (!c.vis) c.frame(0);
    };
    const dockMode = () => {
      const Wd = grid.clientWidth;
      row.classList.toggle("float", Wd < 700);
      const tb = tbar.getBoundingClientRect();
      row.style.setProperty("--dtop", Math.max(8, tb.bottom + 10) + "px");
      row.style.setProperty("--dstk", tbar.offsetHeight + 18 + "px");
    };
    const setTune = (v, anim = true) => {
      tuneOn = v;
      keep("tune", v ? "1" : "0");
      useg.set(v ? "on" : null);
      useg.classList.toggle("on", v);
      dockMode();
      const fl = anim ? flipAt() : null;
      if (v) {
        row.classList.add("tune");
        if (anim)
          dock.animate(
            [
              {
                opacity: 0,
                transform: row.classList.contains("float") ? "translateY(-8px)" : "translateX(14px)",
              },
              { opacity: 1, transform: "none" },
            ],
            { duration: 380, easing: "cubic-bezier(.2,.8,.2,1)" },
          );
        if (fl) fl();
        host.markOpt();
      } else if (anim) {
        const an = dock.animate(
          [
            { opacity: 1, transform: "none" },
            {
              opacity: 0,
              transform: row.classList.contains("float") ? "translateY(-8px)" : "translateX(14px)",
            },
          ],
          { duration: 200, easing: "ease-in" },
        );
        an.onfinish = () => {
          if (tuneOn) return;
          const f2 = flipAt();
          row.classList.remove("tune");
          f2();
        };
      } else row.classList.remove("tune");
    };
    window.addEventListener(
      "scroll",
      () => {
        if (tuneOn && row.classList.contains("float")) dockMode();
      },
      { passive: true },
    );
    const setSel = (s2, anim = true) => {
      sel = s2;
      keep("sel4", [...sel].join(","));
      apply(anim);
    };

    setInterval(() => {
      const c = vis()[0] || ALL[0],
        m = c.dipTo || c.mode;
      if (m !== mseg._v) mseg.set(m);
    }, 200);

    apply(false);
    setTune(tuneOn, false);
    requestAnimationFrame(() => {
      mseg.set((vis()[0] || ALL[0]).mode);
      useg.set(tuneOn ? "on" : null);
      host.markOpt();
    });
    window.addEventListener("resize", () => {
      dockMode();
      mseg.set(mseg._v);
      useg.set(tuneOn ? "on" : null);
      sseg.set(AU.on ? "on" : null);
      host.markOpt();
    });
  }
}
