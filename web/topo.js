// Peta topologi: tata letak bertingkat dari internet, bisa digeser dan diperbesar.
import { el, api, bps, setText, setAttr, withTip, tipRows, toast } from "./ui.js";
import { portState } from "./rack.js";

const NW = 168, NH = 82, GX = 30, GY = 92;

function layout(nodes, links) {
  const adj = new Map(nodes.map(n => [n.id, []]));
  for (const l of links) if (adj.has(l.a) && adj.has(l.b)) { adj.get(l.a).push(l.b); adj.get(l.b).push(l.a); }
  const seen = new Set(), pos = {};
  let cursor = 0;
  const place = roots => {
    const kids = new Map();
    let level = roots.filter(r => !seen.has(r));
    level.forEach(r => seen.add(r));
    const tops = [...level];
    while (level.length) {                 // BFS: setiap node menempel ke induk terdekat
      const next = [];
      for (const id of level) {
        const mine = adj.get(id).filter(k => !seen.has(k) && seen.add(k));
        kids.set(id, mine);
        next.push(...mine);
      }
      level = next;
    }
    const walk = (id, depth) => {
      const xs = kids.get(id).map(k => walk(k, depth + 1));
      const x = xs.length ? (xs[0] + xs.at(-1)) / 2 : (cursor += NW + GX) - NW - GX;
      pos[id] = [x, depth * (NH + GY)];
      return x;
    };
    tops.forEach(t => walk(t, 0));
  };
  if (adj.has("internet")) place(["internet"]);
  for (const n of [...nodes].sort((a, b) => adj.get(b.id).length - adj.get(a.id).length)) place([n.id]);
  return pos;
}

export function topologyView(getState, onRouter, onPort) {
  const svg = el("svg", { class: "topo", role: "group", "aria-label": "Peta topologi jaringan" });
  const world = el("g"), gLinks = el("g"), gNodes = el("g");
  world.append(gLinks, gNodes);
  svg.append(world);
  let topo = null, pos = {}, saved = {}, view = { x: 0, y: 0, k: 1 }, others = true, sig = "", fitted = false, dragging = null;
  const nodeEls = new Map(), linkEls = new Map();
  const router = id => getState().routers.find(r => r.id === id);

  const apply = () => world.setAttribute("transform", `translate(${view.x} ${view.y}) scale(${view.k})`);
  const fit = () => {
    const ps = Object.values(pos), W = svg.clientWidth, H = svg.clientHeight;
    if (!ps.length || !W) return;
    const x0 = Math.min(...ps.map(p => p[0])) - 24, x1 = Math.max(...ps.map(p => p[0])) + NW + 24;
    const y0 = Math.min(...ps.map(p => p[1])) - 24, y1 = Math.max(...ps.map(p => p[1])) + NH + 24;
    const k = Math.min(1.25, W / (x1 - x0), H / (y1 - y0));
    view = { k, x: (W - (x0 + x1) * k) / 2, y: (H - (y0 + y1) * k) / 2 };
    apply();
    fitted = true;
  };
  const zoom = (f, cx = svg.clientWidth / 2, cy = svg.clientHeight / 2) => {
    const k = Math.max(.25, Math.min(2.5, view.k * f));
    view = { k, x: cx - (cx - view.x) * k / view.k, y: cy - (cy - view.y) * k / view.k };
    apply();
  };
  const save = () => api("PUT", "/topology/positions", saved).catch(e => toast(e.message, true));

  const visible = () => {
    const nodes = topo.nodes.filter(n => others || n.kind !== "other"), ids = new Set(nodes.map(n => n.id));
    return [nodes, topo.links.filter(l => ids.has(l.a) && ids.has(l.b))];
  };
  const keyOf = l => `${l.a}/${l.a_if}-${l.b}/${l.b_if}`;

  function build() {
    const [nodes, links] = visible();
    const auto = layout(nodes, links);
    pos = Object.fromEntries(nodes.map(n => [n.id, saved[n.id] ? [...saved[n.id]] : auto[n.id]]));
    nodeEls.clear();
    linkEls.clear();
    gLinks.replaceChildren(...links.map(l => {
      const parts = {
        hit: el("path", { class: "hit" }), base: el("path", { class: "base" }),
        down: el("path", { class: "flow rx" }), up: el("path", { class: "flow tx" }),
        la: el("text", { class: "ifname" }), lb: el("text", { class: "ifname" }), cut: el("text", { class: "cut", "text-anchor": "middle" }, "✕ putus"),
      };
      const g = el("g", { class: "link", tabindex: 0, role: "button", onclick: () => onPort(l.a, l.a_if),
        onkeydown: e => { if (e.key === "Enter") onPort(l.a, l.a_if); } }, Object.values(parts));
      withTip(g, () => {
        const now = topo.links.find(x => keyOf(x) === keyOf(l)) || l;
        const nm = id => topo.nodes.find(n => n.id === id)?.name || id;
        return tipRows(`${nm(l.a)} ↔ ${nm(l.b)}`, [
          ["Port", [l.a_if, l.b_if].filter(Boolean).join(" ↔ ")], ["Status", now.up ? "Tersambung" : "Putus"], ["Link", now.rate],
          [`Ke ${nm(l.b)}`, now.up ? bps(now.tx) : ""], [`Ke ${nm(l.a)}`, now.up ? bps(now.rx) : ""],
          ["Terdeteksi dari", { neighbor: "neighbor discovery", arp: "tabel ARP", subnet: "subnet yang sama", route: "default route" }[l.via]]]);
      });
      linkEls.set(keyOf(l), { g, ...parts });
      return g;
    }));
    gNodes.replaceChildren(...nodes.map(n => {
      const refs = { leds: el("g", { class: "nleds" }), sub: el("text", { x: 12, y: 37, class: "nsub" }), rate: el("text", { x: 12, y: 56, class: "nrate" }) };
      const g = el("g", { class: "node " + n.kind, tabindex: 0, role: n.kind === "router" ? "link" : "img", "aria-label": n.name },
        el("rect", { width: NW, height: NH, rx: n.kind === "internet" ? NH / 2 : 5 }),
        n.kind === "internet" ? el("text", { x: NW / 2, y: NH / 2 + 6, "text-anchor": "middle", class: "nname" }, "Internet")
          : [el("text", { x: 12, y: 21, class: "nname" }, n.name.length > 19 ? n.name.slice(0, 18) + "…" : n.name), refs.sub, refs.rate, refs.leds]);
      if (n.kind === "other") setText(refs.sub, [n.board, n.ip].filter(Boolean).join(" · ").slice(0, 26)), setText(refs.rate, "Perangkat lain");
      g.addEventListener("pointerdown", e => {
        if (e.button) return;
        e.stopPropagation();
        g.setPointerCapture(e.pointerId);
        dragging = { id: n.id, x: e.clientX, y: e.clientY, from: [...pos[n.id]], moved: false };
      });
      g.addEventListener("pointermove", e => {
        if (dragging?.id !== n.id) return;
        const dx = e.clientX - dragging.x, dy = e.clientY - dragging.y;
        if (!dragging.moved && Math.hypot(dx, dy) < 5) return;
        dragging.moved = true;
        pos[n.id] = [dragging.from[0] + dx / view.k, dragging.from[1] + dy / view.k];
        placeAll();
      });
      const drop = e => {
        if (dragging?.id !== n.id) return;
        const { moved } = dragging;
        dragging = null;
        if (moved) { saved[n.id] = pos[n.id].map(Math.round); save(); }
        else if (e.type === "pointerup" && n.kind === "router") onRouter(n.id);
      };
      g.addEventListener("pointerup", drop);
      g.addEventListener("pointercancel", drop);
      g.addEventListener("keydown", e => { if (e.key === "Enter" && n.kind === "router") onRouter(n.id); });
      nodeEls.set(n.id, { g, n, ...refs });
      return g;
    }));
    placeAll();
  }

  function placeAll() {
    for (const [id, { g }] of nodeEls) g.setAttribute("transform", `translate(${pos[id][0]} ${pos[id][1]})`);
    // Titik keluar link dari simpul atas dibagi rata menurut urutan kiri-kanan tujuannya.
    const fan = new Map();
    for (const l of visible()[1]) {
      const [t, b] = pos[l.a][1] > pos[l.b][1] ? [l.b, l.a] : [l.a, l.b];
      fan.set(t, [...(fan.get(t) || []), b].sort((p, q) => pos[p][0] - pos[q][0]));
    }
    for (const l of visible()[1]) {
      const e = linkEls.get(keyOf(l));
      if (!e) continue;
      // Selalu digambar dari simpul atas ke bawah, jadi biru = arah turun.
      const flip = pos[l.a][1] > pos[l.b][1], [t, b] = flip ? [l.b, l.a] : [l.a, l.b];
      const level = Math.abs(pos[t][1] - pos[b][1]) < NH;
      const right = pos[b][0] > pos[t][0];
      const i = fan.get(t).indexOf(b), n = fan.get(t).length;
      const spread = n > 1 ? (i / (n - 1) - .5) * (NW - 36) : 0;
      const p1 = level ? [pos[t][0] + (right ? NW : 0), pos[t][1] + NH / 2] : [pos[t][0] + NW / 2 + spread, pos[t][1] + NH];
      const p2 = level ? [pos[b][0] + (right ? 0 : NW), pos[b][1] + NH / 2] : [pos[b][0] + NW / 2, pos[b][1]];
      const len = Math.hypot(p2[0] - p1[0], p2[1] - p1[1]) || 1, nx = -(p2[1] - p1[1]) / len * 3, ny = (p2[0] - p1[0]) / len * 3;
      const path = s => `M${p1[0] + nx * s} ${p1[1] + ny * s}L${p2[0] + nx * s} ${p2[1] + ny * s}`;
      for (const k of ["hit", "base"]) e[k].setAttribute("d", path(0));
      e.down.setAttribute("d", path(1));
      e.up.setAttribute("d", path(-1));
      const at = (f, o) => ({ x: p1[0] + (p2[0] - p1[0]) * f + o, y: p1[1] + (p2[1] - p1[1]) * f + 4 });
      const put = (n, c) => { n.setAttribute("x", c.x); n.setAttribute("y", c.y); };
      const left = p2[0] < p1[0] - 20;
      for (const [n, f, name] of [[e.la, 18 / len + .04, flip ? l.b_if : l.a_if], [e.lb, 1 - 16 / len - .04, flip ? l.a_if : l.b_if]]) {
        n.setAttribute("text-anchor", left ? "end" : "start");
        put(n, at(f, left ? -10 : 10));
        setText(n, name);
      }
      put(e.cut, at(.5, 0));
      e.flip = flip;
    }
  }

  function paint() {
    for (const l of visible()[1]) {
      const e = linkEls.get(keyOf(l));
      if (!e) continue;
      const a = router(l.a), port = a?.ports.find(p => p.name === l.a_if);
      const tx = l.up ? port?.tx ?? l.tx : null, rx = l.up ? port?.rx ?? l.rx : null;
      setAttr(e.g, "data-up", l.up);
      for (const [n, v] of [[e.down, e.flip ? rx : tx], [e.up, e.flip ? tx : rx]]) {
        const f = v > 1e4 ? Math.min(1, Math.log10(v / 1e4) / 5) : 0;
        n.style.strokeWidth = f ? (1.4 + f * 3.2).toFixed(1) : 0;
        setAttr(n, "data-speed", v > 3e7 ? "fast" : v > 2e6 ? "mid" : "slow");
      }
      setAttr(e.g, "aria-label", `${a?.name} ${l.a_if}, ${l.up ? `RX ${bps(rx)}, TX ${bps(tx)}` : "putus"}`);
    }
    for (const { g, n, leds, sub, rate } of nodeEls.values()) {
      if (n.kind !== "router") continue;
      const r = router(n.id);
      if (!r) continue;
      setAttr(g, "data-status", r.status);
      setText(sub, r.board || r.host);
      setText(rate, r.status === "up" ? `${r.hosts} host · CPU ${r.cpu}%` : r.status === "down" ? "✕ Tidak terpantau" : "Menghubungi…");
      const ports = r.ports.filter(p => p.kind !== "logical").slice(0, 28);
      if (leds.childElementCount !== ports.length) {
        leds.replaceChildren(...ports.map((_, i) => el("rect", { x: 12 + i * 5.2, y: 67, width: 3.8, height: 5 })));
      }
      ports.forEach((p, i) => setAttr(leds.children[i], "data-state", portState(p, r.status === "up")[0]));
    }
  }

  svg.addEventListener("wheel", e => {
    e.preventDefault();
    const b = svg.getBoundingClientRect();
    zoom(Math.exp(-e.deltaY * .0012), e.clientX - b.left, e.clientY - b.top);
  }, { passive: false });
  let pan = null;
  svg.addEventListener("pointerdown", e => { if (!e.target.closest(".node,.link")) { pan = [e.clientX - view.x, e.clientY - view.y]; svg.setPointerCapture(e.pointerId); } });
  svg.addEventListener("pointermove", e => { if (pan) { view.x = e.clientX - pan[0]; view.y = e.clientY - pan[1]; apply(); } });
  for (const t of ["pointerup", "pointercancel"]) svg.addEventListener(t, () => { pan = null; });
  new ResizeObserver(() => { if (!fitted) fit(); }).observe(svg);

  const empty = el("p", { class: "empty", hidden: true }, "Belum ada router untuk digambar. Tambahkan router dari halaman Ringkasan.");
  const root = el("div", { class: "topo-wrap" },
    el("div", { class: "topo-bar" },
      el("label", { class: "check" }, el("input", { type: "checkbox", checked: true, onchange: e => { others = e.target.checked; sig = ""; refresh(); } }), "Perangkat lain"),
      el("button", { type: "button", onclick: () => { saved = {}; save(); build(); paint(); fit(); } }, "Rapikan otomatis"),
      el("span", { class: "zoom" },
        el("button", { type: "button", "aria-label": "Perkecil", onclick: () => zoom(.8) }, "−"),
        el("button", { type: "button", onclick: fit }, "Pas layar"),
        el("button", { type: "button", "aria-label": "Perbesar", onclick: () => zoom(1.25) }, "+"))),
    svg, empty,
    el("div", { class: "legend" },
      el("span", {}, el("i", { class: "key rx" }), "Arah turun"), el("span", {}, el("i", { class: "key tx" }), "Arah naik"),
      el("span", {}, "Garis makin tebal, trafik makin besar. Geser perangkat untuk menata; klik untuk membuka.")));

  async function refresh() {
    let t;
    try { t = await api("GET", "/topology"); } catch { return; }
    if (dragging) return;
    topo = t;
    empty.hidden = topo.nodes.length > 0;
    if (!sig) saved = t.positions;
    const [nodes, links] = visible();
    const next = JSON.stringify([nodes.map(n => [n.id, n.name]), links.map(keyOf).sort()]);
    if (next !== sig) {
      const first = !sig;
      sig = next;
      build();
      if (first) fit();
    }
    paint();
  }
  return { root, update: refresh };
}
