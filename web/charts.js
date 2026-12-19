// Grafik garis waktu (RX/TX) dengan crosshair, tooltip, dan tampilan tabel.
import { el, bps, showTip, hideTip, tipRows, stamp } from "./ui.js";

function niceMax(v) {
  if (v <= 0) return 1000;
  const p = 10 ** Math.floor(Math.log10(v));
  return [1, 2, 2.5, 4, 5, 8, 10].map(m => m * p).find(m => m >= v);
}

const STEPS = [60, 120, 300, 600, 900, 1800, 3600, 7200, 10800, 14400, 21600, 43200, 86400, 172800, 432000];

/* points: [{t, rx, tx}] terurut; gap: jarak antartitik (detik) yang dianggap data hilang */
export function trafficChart({ height = 220, label }) {
  const plot = el("div", { class: "plot", style: `height:${height}px` });
  const table = el("div", { class: "chart-table", hidden: true });
  const toggle = el("button", { class: "link", type: "button", "aria-pressed": "false", onclick: () => {
    table.hidden = !table.hidden;
    plot.hidden = !table.hidden;
    toggle.textContent = table.hidden ? "Lihat tabel" : "Lihat grafik";
    toggle.setAttribute("aria-pressed", String(!table.hidden));
    draw();
  } }, "Lihat tabel");
  const root = el("div", { class: "chart" },
    el("div", { class: "legend" },
      el("span", {}, el("i", { class: "key rx" }), "RX (masuk)"),
      el("span", {}, el("i", { class: "key tx" }), "TX (keluar)"), toggle),
    plot, table);
  let data = { points: [], from: 0, to: 1, gap: 60 }, index = -1;

  const summary = () => {
    const peak = k => Math.max(0, ...data.points.map(p => p[k] || 0));
    return data.points.length ? `${label}. Puncak RX ${bps(peak("rx"))}, puncak TX ${bps(peak("tx"))}.` : `${label}. Belum ada data.`;
  };

  function draw() {
    const { points, from, to, gap } = data;
    if (!table.hidden) {
      table.replaceChildren(el("table", {}, el("thead", {}, el("tr", {}, el("th", {}, "Waktu"), el("th", { class: "n" }, "RX"), el("th", { class: "n" }, "TX"))),
        el("tbody", {}, [...points].reverse().map(p => el("tr", {}, el("td", {}, stamp(p.t)), el("td", { class: "n" }, bps(p.rx)), el("td", { class: "n" }, bps(p.tx)))))));
      return;
    }
    const W = plot.clientWidth, H = height;
    if (!W) return;
    if (!points.length) {
      plot.replaceChildren(el("p", { class: "empty" }, "Belum ada data. Titik pertama muncul setelah sekitar satu menit pemantauan."));
      return;
    }
    const L = 66, R = 8, T = 10, B = 24;
    const max = niceMax(Math.max(...points.map(p => Math.max(p.rx || 0, p.tx || 0))));
    const x = t => L + (W - L - R) * (t - from) / (to - from), y = v => T + (H - T - B) * (1 - v / max);
    const svg = el("svg", { width: W, height: H, role: "img", "aria-label": summary(), tabindex: 0 });
    for (const f of [0, .25, .5, .75, 1]) {
      svg.append(el("line", { class: f ? "grid" : "axis", x1: L, x2: W - R, y1: y(max * f), y2: y(max * f) }),
        el("text", { class: "tick", x: L - 8, y: y(max * f) + 4, "text-anchor": "end" }, f ? bps(max * f) : "0"));
    }
    const step = STEPS.find(s => (to - from) / s <= Math.max(3, W / 110)) || STEPS.at(-1);
    const off = new Date().getTimezoneOffset() * 60;
    for (let t = Math.ceil((from - off) / step) * step + off; t <= to; t += step) {
      const d = new Date(t * 1000);
      const txt = step >= 86400 ? d.toLocaleDateString("id-ID", { day: "numeric", month: "short" })
        : to - from > 86400 * 1.5 ? d.toLocaleString("id-ID", { weekday: "short", hour: "2-digit", minute: "2-digit" })
        : d.toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
      if (x(t) > L + 20 && x(t) < W - 24) svg.append(el("text", { class: "tick", x: x(t), y: H - 6, "text-anchor": "middle" }, txt));
    }
    const runs = [];
    points.forEach((p, i) => {
      if (!i || p.t - points[i - 1].t > gap * 1.8) runs.push([]);
      runs.at(-1).push(p);
    });
    for (const k of ["rx", "tx"]) for (const run of runs) {
      const line = run.map((p, i) => `${i ? "L" : "M"}${x(p.t).toFixed(1)} ${y(p[k] || 0).toFixed(1)}`).join("");
      if (run.length === 1) { svg.append(el("circle", { class: "dot " + k, cx: x(run[0].t), cy: y(run[0][k] || 0), r: 2.5 })); continue; }
      svg.append(el("path", { class: "area " + k, d: `${line}L${x(run.at(-1).t)} ${y(0)}L${x(run[0].t)} ${y(0)}Z` }),
        el("path", { class: "line " + k, d: line }));
    }
    const cross = el("g", { class: "cross", visibility: "hidden" }, el("line", { y1: T, y2: H - B }),
      el("circle", { class: "dot rx", r: 4.5 }), el("circle", { class: "dot tx", r: 4.5 }));
    svg.append(cross);
    const point = (i, cx, cy) => {
      index = Math.max(0, Math.min(points.length - 1, i));
      const p = points[index], px = x(p.t);
      cross.setAttribute("visibility", "visible");
      cross.children[0].setAttribute("x1", px);
      cross.children[0].setAttribute("x2", px);
      ["rx", "tx"].forEach((k, j) => { cross.children[j + 1].setAttribute("cx", px); cross.children[j + 1].setAttribute("cy", y(p[k] || 0)); });
      const box = svg.getBoundingClientRect();
      showTip(cx ?? box.left + px, cy ?? box.top + 40, tipRows(stamp(p.t), [["RX", bps(p.rx), "rx"], ["TX", bps(p.tx), "tx"]]));
    };
    const leave = () => { cross.setAttribute("visibility", "hidden"); hideTip(); };
    svg.addEventListener("pointermove", e => {
      const t = from + (to - from) * (e.clientX - svg.getBoundingClientRect().left - L) / (W - L - R);
      let best = 0;
      points.forEach((p, i) => { if (Math.abs(p.t - t) < Math.abs(points[best].t - t)) best = i; });
      point(best, e.clientX, e.clientY);
    });
    svg.addEventListener("pointerleave", leave);
    svg.addEventListener("blur", leave);
    svg.addEventListener("keydown", e => {
      const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
      if (d) { e.preventDefault(); point(index < 0 ? points.length - 1 : index + d); }
    });
    const focused = plot.contains(document.activeElement);
    plot.replaceChildren(svg);
    if (focused) svg.focus();
  }
  new ResizeObserver(draw).observe(plot);
  return { root, set(d) { data = d; draw(); } };
}
