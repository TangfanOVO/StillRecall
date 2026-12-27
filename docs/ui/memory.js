// 层级、人物与线索索引
"use strict";
// Demo and host data are mutually exclusive. Never fall back to a fictional row in a host view.
const snapshot = document.getElementById("stillrecall-data");
const DEMO = snapshot === null;
const WORLD = DEMO ? SAMPLE : JSON.parse(snapshot.textContent);
if (!DEMO) document.documentElement.classList.add("personal");

function safeLabel(text) {
  return text.replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;");
}
const PPL = WORLD.ppl.map(([pid, name, rel, bead, w], i) => ({ pid, name, rel, bead, w, i }));
const PBY = Object.fromEntries(PPL.map((p) => [p.pid, p]));

const VIS = Object.fromEntries(PPL.map((p) => [p.pid, p.rel === "avoid" ? "hide" : "mark"]));
const hidden = (pid) => VIS[pid] === "hide";
const beadOf = (pid) => (PBY[pid]?.bead || "you") + (hidden(pid) ? "_f" : "");
const nameIn = (pid) => {
  const p = PBY[pid];
  return !p ? "" : p.rel === "avoid" ? "那个人" : p.pid === "you" ? "你" : p.name;
};
const MEM = (() => {
  const { L3, L2, L1, S, links } = WORLD,
    all = {};
  for (const m of [...L3, ...L2, ...L1]) all[m.id] = m;
  return {
    L3,
    L2,
    L1,
    S,
    links,
    all,
    Sx: WORLD.Sx,
    alias: WORLD.alias,
    night: WORLD.night,
    trials: WORLD.trials,
    count: {
      L3: L3.length,
      L2: L2.length,
      L1: L1.length,
      S: Object.values(S).reduce((s, a) => s + a.length, 0),
      P: PPL.length,
    },
  };
})();
const SEDBOX = [
  ["dream", "梦的本子"],
  ["old", "旧版本"],
  ["veto", "否决日志"],
  ["arch", "归档"],
  ["fold", "先不提的"],
];
