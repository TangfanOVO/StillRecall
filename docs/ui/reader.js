// 记忆详情、关联跳转和查找
"use strict";
{
  const rail = document.createElement("aside");
  rail.id = "reader";
  rail.setAttribute("aria-label", "记忆详情");
  rail.innerHTML =
    '<div class="lookup"><svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" aria-hidden="true"><circle cx="10" cy="10" r="6.7"/><path d="m15 15 6 6"/></svg><input type="search" placeholder="找人或事情，比如「豆子」" aria-label="搜索虚构记忆" maxlength="80" autocomplete="off"></div><div class="caption"><span id="kind"></span><button type="button" id="return" hidden>返回</button></div><h2 id="subject" tabindex="-1" aria-live="polite"></h2><p id="hint"></p><div class="relation"><span id="related"></span><span id="num"></span></div><div id="matches"></div><div class="paging"><button type="button" id="prior">上一页</button><button type="button" id="next">下一页</button></div>';
  document.querySelector(".duorow").append(rail);
  const $ = (q) => rail.querySelector(q),
    box = $("input"),
    list = $("#matches"),
    prev = $("#prior"),
    next = $("#next"),
    back = $("#return");
  if (!DEMO) {
    document.documentElement.classList.add("personal");
    rail.setAttribute("aria-label", "本次记忆");
    box.placeholder = "找人或事情";
    box.setAttribute("aria-label", "搜索本次记忆");
  }
  const layers = { L1: "流水", L2: "事实", L3: "核心" };
  const rel = {
    evidence: "原话关联",
    then: "前后经过",
    who: "同一人物",
    core: "相关记忆",
    from: "相关记录",
    thing: "同一话题",
    orig: "相关片段",
  };
  const help = {
    L3: "一直记着的人和事。",
    L2: "从许多次聊天里，慢慢认识一个人。",
    L1: "日常的片段，会随着时间慢慢淡去。",
  };
  const show = (m) => m.full || m.text,
    person = (m) => nameIn(m.pid);
  const living = Object.values(MEM.all),
    index = new Map();
  for (const [a, b, k] of MEM.links) {
    if (!MEM.all[a] || !MEM.all[b]) continue;
    for (const [src, dst] of [
      [a, b],
      [b, a],
    ]) {
      if (!index.has(src)) index.set(src, new Map());
      index.get(src).set(dst, rel[k] || "相关记忆");
    }
  }
  const head = () => ({ id: DEMO ? "L3:3" : living[0]?.id, offset: 0 }),
    size = 5;
  let state = head(),
    history = [],
    moving = false;
  const visible = (m) => m && !hidden(m.pid);
  const card = () => cards.find((c) => !c.parked && c.el.closest(".duo") && !c.el.classList.contains("off"));
  const jump = () => {
    const c = card();
    if (!c) return;
    moving = true;
    try {
      c.closeSheet();
      if (c.sel) c.setSel(null);
      if (state.id && visible(MEM.all[state.id])) c.sc.locate(state.id, c);
      else if (state.filter) c.setSel(state.filter);
      else {
        c.user = null;
        c.pop = null;
      }
    } finally {
      moving = false;
    }
  };
  function choose(s, navigate = true, push = true) {
    if (push) history = history.concat(state).slice(-30);
    state = { offset: 0, ...s };
    box.value = state.query || "";
    paint();
    if (navigate) jump();
  }
  function paint() {
    const m = MEM.all[state.id],
      f = state.filter || {},
      q = state.query;
    let tag = "",
      title = "",
      hint = "",
      sub = "",
      rows = [];
    const item = (a, label) => ({ txt: show(a), meta: label || layers[a.L], target: { id: a.id } });
    const pool = living.filter(visible);
    if (visible(m)) {
      tag = layers[m.L] + (m.date ? "　·　" + m.date.replaceAll("-", " / ") : "");
      title = DEMO ? show(m).replace(/^\d+\/\d+\s+/, "") : show(m);
      hint = {
        curtainW: "点一颗珠子，看它和哪几件事连在一起。",
        curtain: "点一颗珠子，顺着亮起的细线往回看。",
        web: "点一滴露水，顺着蛛丝看看它牵动了什么。",
      }[card()?.def.id];
      sub = "牵出的记忆";
      if (!DEMO) hint = m.L === "L1" ? "说话人 · " + person(m) : "相关人物 · " + person(m);
      const linked = index.get(m.id) || new Map();
      for (const [id, k] of linked) if (visible(MEM.all[id])) rows.push(item(MEM.all[id], k));
      if (DEMO && !rows.length) {
        sub = "同一人物的其他记录";
        rows = pool.filter((x) => x.id !== m.id && x.pid === m.pid).map((a) => item(a));
      }
    } else if (q) {
      tag = DEMO ? "查找　/　虚构样本" : "查找";
      title = q;
      sub = "匹配的记忆";
      rows = pool
        .filter((x) =>
          [x.text, x.full, person(x), x.date, ...(x.t || []), ...(MEM.alias[x.pid] || [])].some(
            (t) => t && t.toLowerCase().includes(q.toLowerCase()),
          ),
        )
        .map((a) => item(a));
      hint = rows.length
        ? "点一条记录，看看它和哪些事有关。"
        : DEMO
          ? "试试「柿子」「柜门」或「妈妈」。"
          : "换个关键词试试。";
    } else if (f.k === "S") {
      const labels = Object.fromEntries(SEDBOX);
      tag = "沉淀";
      title = labels[f.box] || "收起来的片段";
      hint = "梦、旧说法和撤回的记录，各有各的位置。";
      sub = f.box ? "收录的片段" : "分开存放";
      rows = f.box
        ? MEM.S[f.box].map((t) => ({ txt: t, meta: labels[f.box] }))
        : SEDBOX.map(([key, t]) => ({
            txt: t,
            meta: MEM.S[key].length + " 条",
            target: { filter: { k: "S", box: key } },
          }));
    } else if (f.k === "P" && !hidden(f.pid) && PBY[f.pid]) {
      tag = "人物";
      title = nameIn(f.pid);
      hint = "沿着这个人，翻一翻一起度过的日子。";
      sub = "相关记忆";
      rows = pool.filter((x) => x.pid === f.pid).map((a) => item(a));
    } else if (layers[f.k]) {
      tag = "记忆层次";
      title = layers[f.k];
      hint = help[f.k];
      sub = "这个层次里的记忆";
      rows = pool.filter((x) => x.L === f.k).map((a) => item(a));
    } else {
      tag = "记忆图景";
      title = living.length ? "从一件小事想起" : "本次没有可展示的记忆";
      hint = living.length ? "点画面里的记忆，或选一个人。" : "请在应用里选择想看的记忆。";
      sub = "人物";
      rows = PPL.filter((p) => !hidden(p.pid)).map((p) => ({
        txt: nameIn(p.pid),
        meta: "人物",
        target: { filter: { k: "P", pid: p.pid } },
      }));
    }
    $("#kind").textContent = tag;
    $("#subject").textContent = title;
    $("#hint").textContent = hint;
    $("#related").textContent = sub;
    back.hidden = history.length === 0;
    if (state.offset >= rows.length) state.offset = 0;
    const start = state.offset,
      end = Math.min(start + size, rows.length);
    $("#num").textContent =
      rows.length > size ? start + 1 + "–" + end + " / " + rows.length : rows.length + " 条";
    list.replaceChildren();
    for (const r of rows.slice(start, end)) {
      const node = document.createElement(r.target ? "button" : "div");
      if (r.target) {
        node.type = "button";
        node.addEventListener("click", () => {
          choose(r.target);
          readTop();
        });
      }
      node.className = "entry";
      for (const t of [r.meta, r.txt]) {
        const a = document.createElement("span");
        a.textContent = t;
        node.appendChild(a);
      }
      list.appendChild(node);
    }
    prev.disabled = start === 0;
    next.disabled = end === rows.length;
    $(".paging").hidden = rows.length <= size;
  }
  function readTop() {
    $("#subject").focus({ preventScroll: true });
    if (rail.getBoundingClientRect().top < 96) rail.scrollIntoView({ block: "start" });
  }
  prev.onclick = () => {
    state.offset -= size;
    paint();
  };
  next.onclick = () => {
    state.offset += size;
    paint();
  };
  back.onclick = () => {
    choose(history.pop() || head(), true, false);
    readTop();
  };
  box.oninput = () => {
    const q = box.value.trim();
    if (q) {
      if (!state.query) history = history.concat(state).slice(-30);
      state = { query: q, offset: 0 };
      paint();
    } else if (state.query) {
      choose(history.pop() || head(), true, false);
    }
  };
  box.onkeydown = (e) => {
    if (e.key === "Enter" && !e.isComposing && state.query) list.querySelector("button")?.click();
  };
  document.addEventListener("focus-memory", (e) => {
    const d = e.detail;
    if (moving || card() !== d.card) return;
    if (visible(MEM.all[d.id])) choose({ id: d.id }, false);
    else if (d.sel) choose({ filter: { k: d.sel.k, pid: d.sel.pid, box: d.sel.box } }, false);
    else choose({}, false);
  });
  document.addEventListener("change-scene", () => {
    requestAnimationFrame(() => {
      const c = card();
      if (c) {
        c.size();
        c.frame(0);
        if (history.length || state.filter || state.query) jump();
        else {
          moving = true;
          try {
            c.setSel(null);
            c.pop = null;
          } finally {
            moving = false;
          }
        }
        paint();
      }
    });
  });
  document.addEventListener("vis-changed", () => {
    history = [];
    paint();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && document.querySelector(".duorow.tune"))
      document.querySelector(".tune.seg button").click();
  });
  paint();
}
