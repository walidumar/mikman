import { el, api, setText, setAttr, bps, bpsParts, byteParts, bytes, int, uptime, stamp, toast, modal, field, busy, whenExpired, hideTip } from "./ui.js";
import { trafficChart } from "./charts.js";
import { faceplate, strip, portState, portRows } from "./rack.js";
import { topologyView } from "./topo.js";
import { addressTab, routeTab, confirmChange } from "./configure.js";
import { routerForm } from "./routerform.js";
import { discoverRouters } from "./discover.js";
import { menuTab } from "./menu.js";
import { toolsTab, logTab, fileTab, terminalTab } from "./tools.js";

const root = document.getElementById("app");
const PERIOD = 3000;
let state = null, view = null, timer = 0, main = null, shell = null, user = "";

const router = id => state.routers.find(r => r.id === id);
const RANGES = [["1h", "1 jam"], ["24h", "24 jam"], ["7d", "7 hari"], ["30d", "30 hari"]];
let range = "1h";

// -- potongan bersama -------------------------------------------------------------
const STATUS = { up: ["●", "Terpantau"], down: ["✕", "Tidak terpantau"], pending: ["…", "Menghubungi"] };
const badge = s => el("span", { class: "badge", "data-status": s }, el("i", { "aria-hidden": "true" }, STATUS[s][0]), STATUS[s][1]);
const openRouter = id => { location.hash = `#/router/${id}`; };

function meter(value, label) {
  const n = el("span", { class: "meter" }, el("span", { class: "bar" }, el("i")), el("b"));
  const set = v => {
    const none = v === null || v === undefined;
    n.querySelector("i").style.width = (none ? 0 : v) + "%";
    setText(n.lastChild, none ? "–" : v + "%");
    setAttr(n, "data-level", v >= 90 ? "critical" : v >= 75 ? "warning" : "ok");
    setAttr(n, "aria-label", `${label} ${none ? "tidak diketahui" : v + "%"}`);
  };
  set(value);
  n.set = set;
  return n;
}

function seriesPanel(title, routerId, note) {
  const chart = trafficChart({ label: title });
  let seq = 0, last = 0;
  const load = async () => {
    const mine = ++seq;
    last = Date.now();
    try {
      const s = await api("GET", `/series?range=${range}&router=${routerId ?? "all"}`);
      if (mine === seq) chart.set({ points: s.points, from: s.now - s.seconds, to: s.now, gap: s.bucket });
    } catch (e) { if (e.status !== 401 && e.status) toast(e.message, true); }
  };
  const tabs = el("div", { class: "seg", role: "group", "aria-label": "Rentang waktu" }, RANGES.map(([k, t]) =>
    el("button", { type: "button", "aria-pressed": String(range === k), onclick: e => {
      range = k;
      for (const b of tabs.children) b.setAttribute("aria-pressed", String(b === e.currentTarget));
      load();
    } }, t)));
  load();
  return {
    root: el("section", { class: "panel" }, el("div", { class: "panel-head" }, el("div", {}, el("h2", {}, title), note && el("p", {}, note)), tabs), chart.root),
    tick() { if (Date.now() - last > 30000) load(); },
  };
}

const EVENT_ICON = { good: "●", warning: "▲", critical: "✕", info: "–" };
const eventRow = (e, withRouter = true) => el("li", { "data-level": e.level },
  el("i", { "aria-hidden": "true" }, EVENT_ICON[e.level]),
  el("div", {}, withRouter && e.router && el("b", {}, e.router), el("span", { class: e.kind === "config" ? "mono" : "" }, e.text)),
  el("time", {}, stamp(e.ts)));

// -- panel port ---------------------------------------------------------------------
function openPort(rid, name) {
  let t = 0;
  const d = modal(name, () => {
    const chart = trafficChart({ height: 170, label: `Trafik ${name}` });
    const now = el("div", { class: "kpis two" }), facts = el("dl", { class: "facts" }), actions = el("div", { class: "row" });
    const draw = async () => {
      const r = router(rid), p = r?.ports.find(x => x.name === name);
      if (!p) return d.close();
      const up = r.status === "up";
      now.replaceChildren(kpi("RX (masuk)", up ? bpsParts(p.rx || 0) : ["–", ""], "rx"), kpi("TX (keluar)", up ? bpsParts(p.tx || 0) : ["–", ""], "tx"));
      facts.replaceChildren(...[["Router", r.name], ["Status", portState(p, up)[1] + (p.wan ? " · WAN" : "")], ...portRows(p)].flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
      const label = p.disabled ? "Aktifkan interface" : "Nonaktifkan interface";
      if (actions.textContent !== label) actions.replaceChildren(el("button", { type: "button", class: p.disabled ? "primary" : "danger", disabled: !up, onclick: e =>
        confirmChange(e.currentTarget, rid, "interface", { action: "set", id: p.id, fields: { disabled: !p.disabled } },
          `${p.disabled ? "Aktifkan" : "Nonaktifkan"} ${name} di ${r.name}?`, () => { poll(); }) }, label));
      else actions.firstChild.disabled = !up;
      const h = await api("GET", `/routers/${rid}/history?iface=${encodeURIComponent(name)}`).catch(() => []);
      const to = state.now;
      chart.set({ points: h.map(([t, rx, tx]) => ({ t, rx, tx })), from: to - 600, to, gap: Math.max(15, state.interval * 2) });
    };
    setTimeout(draw);
    t = setInterval(draw, PERIOD);
    return [now, el("h3", {}, "10 menit terakhir"), chart.root, el("h3", {}, "Rincian"), facts, actions];
  }, { side: true });
  d.addEventListener("close", () => clearInterval(t));
}

const kpi = (label, [v, unit], key, sub) => el("div", { class: "kpi" }, el("span", {}, key && el("i", { class: "key " + key }), label), el("strong", {}, v, unit && el("small", {}, unit)), sub && el("em", {}, sub));

// -- halaman: ringkasan -----------------------------------------------------------------
function dashboard() {
  if (!state.routers.length) return { root: el("div", { class: "welcome" },
    el("h1", {}, "Belum ada router"),
    el("p", {}, "Cari MikroTik di jaringan ini, atau isi alamatnya sendiri. Aplikasi akan membuatkan skrip untuk menyiapkan user khusus dengan akses API di router, lalu menguji koneksinya."),
    addButtons()), update() {}, key: "empty" };
  const kpis = el("section", { class: "kpis", "aria-label": "Akumulasi semua router" });
  const series = seriesPanel("Trafik internet, semua router", null, "Dijumlah dari port WAN router yang langsung ke internet, sehingga trafik router bertingkat tidak terhitung dua kali.");
  const log = el("ul", { class: "events" }), tbody = el("tbody");
  const rows = new Map();
  const makeRow = id => {
    const c = {
      status: el("td"), name: el("td"), rx: el("td", { class: "n" }), tx: el("td", { class: "n" }), today: el("td", { class: "n" }),
      hosts: el("td", { class: "n" }), cpu: meter(null, "CPU"), mem: meter(null, "Memori"), ports: el("td"),
    };
    const tr = el("tr", { onclick: e => { if (!e.target.closest("a, .acts")) openRouter(id); } }, c.status, c.name, c.ports, c.rx, c.tx, c.today, c.hosts, el("td", {}, c.cpu), el("td", {}, c.mem), el("td", { class: "acts" },
      el("button", { class: "link", type: "button", onclick: () => editRouter(id) }, "Ubah"), el("button", { class: "link", type: "button", onclick: () => removeRouter(id) }, "Hapus")));
    return { tr, c };
  };
  let eventsAt = 0;
  return {
    key: "dash",
    root: el("div", { class: "stack" }, kpis,
      el("div", { class: "split" }, series.root, el("section", { class: "panel" }, el("div", { class: "panel-head" }, el("h2", {}, "Kejadian terbaru"), el("a", { href: "#/catatan" }, "Semua catatan")), log)),
      el("section", { class: "panel" }, el("div", { class: "panel-head" }, el("h2", {}, "Router"), addButtons()),
        el("div", { class: "scroll" }, el("table", { class: "grid routers" }, el("thead", {}, el("tr", {}, ["Status", "Router", "Port"].map(t => el("th", {}, t)), ["RX WAN", "TX WAN", "Hari ini", "Host"].map(t => el("th", { class: "n" }, t)), el("th", {}, "CPU"), el("th", {}, "Memori"), el("th", {}, el("span", { class: "sr" }, "Tindakan")))), tbody)))),
    update() {
      series.tick();
      const t = state.total, up = state.routers.filter(r => r.status === "up");
      const phys = up.flatMap(r => r.ports.filter(p => p.kind !== "logical"));
      kpis.replaceChildren(
        kpi("Unduh sekarang", bpsParts(t.rx), "rx"), kpi("Unggah sekarang", bpsParts(t.tx), "tx"),
        kpi("Total hari ini", byteParts(t.today_rx + t.today_tx), null, `↓ ${bytes(t.today_rx)}  ↑ ${bytes(t.today_tx)}`),
        kpi("Total 30 hari", byteParts(t.month_rx + t.month_tx), null, `↓ ${bytes(t.month_rx)}  ↑ ${bytes(t.month_tx)}`),
        kpi("Host terhubung", [int(t.hosts)], null, "unik berdasarkan MAC"),
        kpi("Router terpantau", [`${up.length}/${state.routers.length}`], null, `${phys.filter(p => p.running).length} dari ${phys.length} port aktif`));
      for (const r of state.routers) {
        if (!rows.has(r.id)) { const x = makeRow(r.id); rows.set(r.id, x); tbody.append(x.tr); }
        const { c } = rows.get(r.id);
        if (c.status.dataset.s !== r.status) { c.status.dataset.s = r.status; c.status.replaceChildren(badge(r.status)); }
        const sub = [r.site, r.board].filter(Boolean).join(" · ");
        if (c.name.dataset.s !== r.name + sub) { c.name.dataset.s = r.name + sub; c.name.replaceChildren(el("a", { href: `#/router/${r.id}` }, r.name), el("small", {}, sub || r.host)); }
        c.status.title = r.error;
        c.ports.replaceChildren(strip(r));
        setText(c.rx, bps(r.rx));
        setText(c.tx, bps(r.tx));
        setText(c.today, bytes(r.today[0] + r.today[1]));
        setText(c.hosts, int(r.hosts));
        const on = r.status === "up";
        c.cpu.set(on ? r.cpu : null);
        c.mem.set(on ? r.mem : null);
      }
      if (Date.now() - eventsAt > 8000) {
        eventsAt = Date.now();
        api("GET", "/events?limit=9").then(ev => log.replaceChildren(...(ev.length ? ev.map(e => eventRow(e)) : [el("li", { class: "empty" }, "Belum ada kejadian.")]))).catch(() => {});
      }
    },
  };
}

// -- halaman: semua port ------------------------------------------------------------------
function portsPage() {
  let q = "", only = false;
  const plates = new Map(), rack = el("div", { class: "rack" });
  const none = el("p", { class: "empty", hidden: true }, "Tidak ada router yang cocok.");
  const self = {
    key: "ports",
    root: el("div", { class: "stack" },
      el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "Semua port"), el("p", {}, "Isi soket naik mengikuti pemakaian, dan lampu kanan berkedip makin cepat saat trafik makin besar.")),
        el("div", { class: "row" }, el("input", { type: "search", placeholder: "Cari router atau lokasi", "aria-label": "Cari router atau lokasi", oninput: e => { q = e.target.value.toLowerCase(); self.update(); } }),
          el("label", { class: "check" }, el("input", { type: "checkbox", onchange: e => { only = e.target.checked; self.update(); } }), "Hanya yang bermasalah"))),
      portLegend(), rack, none),
    update() {
      for (const r of state.routers) if (!plates.has(r.id)) {
        const p = faceplate(() => router(r.id), openPort);
        plates.set(r.id, p);
        rack.append(p.root);
      }
      let shown = 0;
      for (const [id, p] of plates) {
        const r = router(id);
        if (!r) { p.root.remove(); plates.delete(id); continue; }
        p.update();
        const hit = `${r.name} ${r.site} ${r.board}`.toLowerCase().includes(q) && (!only || r.status !== "up");
        p.root.hidden = !hit;
        shown += hit;
      }
      none.hidden = shown > 0;
    },
  };
  return self;
}
const portLegend = () => el("div", { class: "legend ports-legend" }, [["link", "Tersambung"], ["nolink", "Tidak ada link"], ["disabled", "Dinonaktifkan"], ["unknown", "Tidak terpantau"]]
  .map(([s, t]) => el("span", {}, el("i", { class: "pl", "data-state": s }), t)), el("span", {}, el("i", { class: "pl wan" }), "WAN"));

// -- halaman: topologi --------------------------------------------------------------------
function topologyPage() {
  const v = topologyView(() => state, openRouter, openPort);
  return { key: "topo", root: el("div", { class: "stack full" }, el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "Topologi"), el("p", {}, "Digambar otomatis dari neighbor discovery, tabel ARP, dan default route."))), v.root), update: v.update };
}

// -- halaman: satu router --------------------------------------------------------------------
const TABS = [["", "Ringkasan"], ["interface", "Interface"], ["alamat", "IP address"], ["route", "Routing"], ["host", "Host"], ["menu", "Semua menu"], ["alat", "Alat"], ["log", "Log"], ["file", "File"], ["terminal", "Terminal"], ["pengaturan", "Pengaturan"]];
function routerPage(id, tab, rest) {
  const r0 = router(id);
  if (!r0) return { key: "missing", root: el("div", { class: "welcome" }, el("h1", {}, "Router tidak ditemukan"), el("a", { href: "#/" }, "Kembali ke ringkasan")), update() {} };
  const plate = faceplate(() => router(id), openPort, { title: false });
  const title = el("h1"), sub = el("p"), status = el("span"), alert = el("p", { class: "note bad", hidden: true });
  const content = { "": overviewTab, interface: interfaceTab, alamat: () => addressTab(id, () => router(id)), route: () => routeTab(id, () => router(id)), host: hostTab,
    menu: () => menuTab(id, rest), alat: () => toolsTab(id, () => router(id)), log: () => logTab(id), file: () => fileTab(id, () => router(id)), terminal: () => terminalTab(id, () => router(id)), pengaturan: settingsTab }[tab](id);
  return {
    key: `router${id}${tab}`,
    navigate: content.navigate,
    root: el("div", { class: "stack" },
      el("div", { class: "page-head" }, el("div", {}, el("div", { class: "row" }, title, status), sub)),
      alert, plate.root,
      el("nav", { class: "tabs", "aria-label": "Bagian router" }, TABS.map(([k, t]) => el("a", { href: `#/router/${id}${k && "/" + k}`, "aria-current": k === tab ? "page" : null }, t))),
      content.root),
    update() {
      const r = router(id);
      if (!r) { location.hash = "#/"; return; }
      setText(title, r.name);
      setText(sub, [r.site, r.board, r.version && "RouterOS " + r.version, r.host].filter(Boolean).join(" · "));
      if (status.dataset.s !== r.status) { status.dataset.s = r.status; status.replaceChildren(badge(r.status)); }
      alert.hidden = !r.error;
      setText(alert, r.error + (r.status === "down" && r.last_ok ? ` Terakhir terpantau ${stamp(r.last_ok)}.` : ""));
      plate.update();
      content.update?.(r);
    },
  };
}

function overviewTab(id) {
  const kpis = el("section", { class: "kpis" }), series = seriesPanel("Trafik WAN", id);
  const cpu = meter(null, "CPU"), mem = meter(null, "Memori"), facts = el("dl", { class: "facts" }), log = el("ul", { class: "events" });
  let at = 0;
  return { root: el("div", { class: "stack" }, kpis, el("div", { class: "split" }, series.root, el("section", { class: "panel" }, el("h2", {}, "Perangkat"),
    el("dl", { class: "facts" }, el("dt", {}, "CPU"), el("dd", {}, cpu), el("dt", {}, "Memori"), el("dd", {}, mem)), facts)),
    el("section", { class: "panel" }, el("h2", {}, "Kejadian di router ini"), log)),
    update(r) {
      series.tick();
      const on = r.status === "up", none = ["–", ""];
      kpis.replaceChildren(kpi("RX WAN", on ? bpsParts(r.rx) : none, "rx", r.wan.length ? r.wan.join(", ") : "WAN belum terdeteksi"), kpi("TX WAN", on ? bpsParts(r.tx) : none, "tx"),
        kpi("Total hari ini", byteParts(r.today[0] + r.today[1])), kpi("Total 30 hari", byteParts(r.month[0] + r.month[1])), kpi("Host terhubung", [int(r.hosts)]));
      cpu.set(on ? r.cpu : null);
      mem.set(on ? r.mem : null);
      facts.replaceChildren(...[["Menyala selama", on ? uptime(r.uptime) : "–"], ["Identity", r.identity || "–"], ["Waktu jawab", on ? `${r.latency} ms` : "–"], ["Koneksi", (r.proto === "api" ? "API" : "REST") + (r.tls ? ", terenkripsi" : ", tidak terenkripsi")], ["Masuk hitungan total", r.counted ? "Ya" : "Tidak"]].flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, v)]));
      if (Date.now() - at > 8000) {
        at = Date.now();
        api("GET", `/events?limit=12&router=${id}`).then(ev => log.replaceChildren(...(ev.length ? ev.map(e => eventRow(e, false)) : [el("li", { class: "empty" }, "Belum ada kejadian.")]))).catch(() => {});
      }
    } };
}

function interfaceTab(id) {
  const tbody = el("tbody"), rows = new Map();
  return { root: el("section", { class: "panel" }, portLegend(), el("div", { class: "scroll" }, el("table", { class: "grid" },
    el("thead", {}, el("tr", {}, ["Nama", "Status", "Tipe", "Link"].map(t => el("th", {}, t)), ["RX", "TX", "Total RX", "Total TX"].map(t => el("th", { class: "n" }, t)), el("th", {}, "Catatan"))), tbody))),
    update(r) {
      const up = r.status === "up";
      for (const [n, x] of rows) if (!r.ports.some(p => p.name === n)) { x.tr.remove(); rows.delete(n); }
      for (const p of r.ports) {
        if (!rows.has(p.name)) {
          const c = Array.from({ length: 8 }, (_, i) => el("td", { class: i > 2 && i < 7 ? "n" : "" })), dot = el("i", { class: "pl" }), st = el("span");
          c[0].append(dot, st);
          const tr = el("tr", { onclick: e => { if (e.target.tagName !== "BUTTON") openPort(id, p.name); } }, el("td", {}, el("button", { class: "link strong", type: "button", onclick: () => openPort(id, p.name) }, p.name)), c);
          rows.set(p.name, { tr, c, dot, st });
          tbody.append(tr);
        }
        const { c, dot, st } = rows.get(p.name), [s, text] = portState(p, up);
        setAttr(dot, "data-state", s);
        setText(st, text + (p.wan ? " · WAN" : ""));
        [p.type, p.rate || "–", up ? bps(p.rx) : "–", up ? bps(p.tx) : "–", bytes(p.rx_bytes), bytes(p.tx_bytes), p.comment].forEach((v, i) => setText(c[i + 1], v));
      }
    } };
}

function hostTab(id) {
  let hosts = null, q = "", at = 0;
  const tbody = el("tbody"), count = el("p", { class: "muted" });
  const draw = () => {
    const list = (hosts || []).filter(h => `${h.name} ${h.ip} ${h.mac} ${h.iface}`.toLowerCase().includes(q));
    setText(count, hosts ? `${int(list.length)} dari ${int(hosts.length)} host` : "Memuat…");
    const key = ip => ip.split(".").reduce((a, b) => a * 256 + +b, 0);
    list.sort((a, b) => key(a.ip) - key(b.ip));
    tbody.replaceChildren(...list.slice(0, 1000).map(h => el("tr", {}, el("td", {}, h.name || "–"), el("td", { class: "mono" }, h.ip), el("td", { class: "mono" }, h.mac), el("td", {}, h.iface || "–"), el("td", {}, h.dhcp ? "DHCP" : "ARP"))));
  };
  return { root: el("section", { class: "panel" }, el("div", { class: "panel-head" }, count, el("input", { type: "search", placeholder: "Cari nama, IP, atau MAC", "aria-label": "Cari host", oninput: e => { q = e.target.value.toLowerCase(); draw(); } })),
    el("div", { class: "scroll" }, el("table", { class: "grid" }, el("thead", {}, el("tr", {}, ["Nama", "IP", "MAC", "Interface", "Sumber"].map(t => el("th", {}, t)))), tbody))),
    update() {
      if (Date.now() - at < 15000) return;
      at = Date.now();
      api("GET", `/routers/${id}/hosts`).then(h => { hosts = h; draw(); }).catch(() => {});
    } };
}

function settingsTab(id) {
  const form = routerForm(router(id), async () => { await poll(); toast("Pengaturan disimpan"); });
  return { root: el("div", { class: "stack" }, el("section", { class: "panel narrow" }, el("h2", {}, "Koneksi dan pemantauan"), form),
    el("section", { class: "panel narrow" }, el("h2", {}, "Hapus dari aplikasi"), el("p", {}, "Router berhenti dipantau dan riwayat trafiknya dihapus. Konfigurasi di router tidak berubah."),
      el("button", { class: "danger", type: "button", onclick: () => removeRouter(id) }, "Hapus router"))) };
}

function editRouter(id) {
  modal(`Ubah ${router(id).name}`, close => routerForm(router(id), async () => { close(); await poll(); toast("Pengaturan disimpan"); }), { wide: true });
}

function removeRouter(id) {
  const { name, host } = router(id);
  modal(`Hapus ${name}?`, close => {
    const box = el("div");
    return [el("p", {}, `${name} (${host}) berhenti dipantau. Riwayat trafiknya akan hilang dan tidak bisa dikembalikan. Konfigurasi di router tidak berubah.`), box,
      el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), el("button", { class: "danger", type: "button", onclick: e => busy(e.currentTarget, box, async () => {
        await api("DELETE", `/routers/${id}`, {});
        close();
        if (location.hash.startsWith("#/router/")) location.hash = "#/";
        await poll();
        toast(`${name} dihapus dari aplikasi`);
      }) }, "Hapus router"))];
  });
}

const addButtons = () => el("div", { class: "row" }, el("button", { type: "button", onclick: findRouters }, "Cari router"), el("button", { class: "primary", type: "button", onclick: addRouter }, "Tambah router"));

function findRouters() {
  discoverRouters({ routers: state.routers, refresh: poll, open: openRouter, manual: addRouter });
}

function addRouter() {
  modal("Tambah router", close => routerForm(null, async id => { close(); await poll(); openRouter(id); toast("Router ditambahkan"); }), { wide: true });
}

// -- halaman: catatan ------------------------------------------------------------------------
function logPage() {
  const list = el("ul", { class: "events" }), more = el("button", { type: "button", hidden: true }, "Muat yang lebih lama");
  let last = null;
  const load = async () => {
    const ev = await api("GET", "/events?limit=100" + (last ? `&before=${last}` : ""));
    list.append(...ev.map(e => eventRow(e)));
    last = ev.at(-1)?.id;
    more.hidden = ev.length < 100;
    if (!list.children.length) list.append(el("li", { class: "empty" }, "Belum ada kejadian."));
  };
  more.onclick = () => busy(more, null, load);
  load().catch(e => toast(e.message, true));
  return { key: "log", root: el("div", { class: "stack" }, el("div", { class: "page-head" }, el("div", {}, el("h1", {}, "Catatan"), el("p", {}, "Gangguan router, perubahan port, dan setiap perintah konfigurasi yang dikirim dari aplikasi ini."))), el("section", { class: "panel" }, list, more)), update() {} };
}

// -- kerangka & perpindahan halaman ------------------------------------------------------------
function show() {
  if (!state || !main) return;
  const [page = "", id, tab = "", ...more] = decodeURI(location.hash).replace(/^#\/?/, "").split("/");
  const rest = more.filter(Boolean).map(x => "/" + x).join("");
  const tabOk = TABS.some(t => t[0] === tab) ? tab : "";
  const next = { port: portsPage, topologi: topologyPage, catatan: logPage, router: () => routerPage(+id, tabOk, rest) }[page] || dashboard;
  // Berpindah antar-menu router tidak perlu menggambar ulang seluruh halaman.
  if (page === "router" && view?.navigate && view.key === `router${+id}${tabOk}`) return view.navigate(rest);
  hideTip();
  document.querySelectorAll("dialog").forEach(d => d.close());
  view = next();
  main.replaceChildren(view.root);
  view.update();
  for (const a of shell.querySelectorAll(".nav a")) setAttr(a, "aria-current", a.getAttribute("href") === "#/" + (page === "router" ? "" : page) ? "page" : null);
  scrollTo(0, 0);
}

async function poll() {
  clearTimeout(timer);
  try {
    const had = state?.routers.length;
    state = await api("GET", "/state");
    document.getElementById("offline")?.setAttribute("hidden", "");
    if (!view || (view.key === "empty" && state.routers.length) || (view.key === "dash" && state.routers.length < had)) show(); else view.update();
    const down = state.routers.filter(r => r.status === "down").length;
    document.title = (down ? `(${down}) ` : "") + "Ruang Router";
  } catch (e) {
    if (e.status === 401) return;
    if (!e.status) document.getElementById("offline")?.removeAttribute("hidden");
    else console.error(e);
  }
  clearTimeout(timer);
  timer = setTimeout(poll, PERIOD);
}

function toggleTheme() {
  const dark = document.documentElement.dataset.theme ? document.documentElement.dataset.theme === "dark" : matchMedia("(prefers-color-scheme: dark)").matches;
  const t = document.documentElement.dataset.theme = dark ? "light" : "dark";
  try { localStorage.setItem("tema", t); } catch { /* tidak wajib */ }
}

function passwordDialog() {
  modal("Ganti password", close => {
    const a = el("input", { type: "password", autocomplete: "current-password", required: true }), b = el("input", { type: "password", autocomplete: "new-password", minlength: 10, required: true }), box = el("div");
    const go = el("button", { class: "primary" }, "Ganti password");
    return el("form", { onsubmit: e => { e.preventDefault(); busy(go, box, async () => { await api("POST", "/password", { current: a.value, password: b.value }); close(); toast("Password diganti"); }); } },
      field("Password sekarang", a), field("Password baru", b, "Minimal 10 karakter."), box, el("div", { class: "row end" }, go));
  });
}

function start() {
  main = el("main", { id: "isi" });
  shell = el("div", { class: "shell" },
    el("header", { class: "top" },
      el("a", { class: "brand", href: "#/" }, el("img", { src: "icon.svg", alt: "", width: 26, height: 26 }), "Ruang Router"),
      el("nav", { class: "nav", "aria-label": "Utama" }, [["", "Ringkasan"], ["port", "Port"], ["topologi", "Topologi"], ["catatan", "Catatan"]].map(([h, t]) => el("a", { href: "#/" + h }, t))),
      el("div", { class: "account" }, el("button", { class: "link", type: "button", onclick: toggleTheme }, "Tema"),
        el("button", { class: "link", type: "button", onclick: passwordDialog }, user),
        el("button", { class: "link", type: "button", onclick: async () => { await api("POST", "/logout", {}).catch(() => {}); location.reload(); } }, "Keluar"))),
    el("p", { id: "offline", class: "note bad", role: "alert", hidden: true }, "Aplikasi tidak menjawab, angka di layar mungkin sudah usang. Mencoba lagi…"),
    main);
  root.replaceChildren(shell);
  main.append(el("p", { class: "empty" }, "Memuat data router…"));
  poll();
}

function gate(s) {
  clearTimeout(timer);
  view = null;
  state = null;
  const name = el("input", { autocomplete: "username", required: true, value: s.setup ? "admin" : "" });
  const pass = el("input", { type: "password", autocomplete: s.setup ? "new-password" : "current-password", required: true, minlength: s.setup ? 10 : null });
  const box = el("div"), go = el("button", { class: "primary" }, s.setup ? "Buat akun" : "Masuk");
  const blocked = s.setup && !s.local;
  root.replaceChildren(el("div", { class: "gate" }, el("form", { onsubmit: e => {
    e.preventDefault();
    busy(go, box, async () => { user = (await api("POST", s.setup ? "/setup" : "/login", { user: name.value, password: pass.value })).user; start(); });
  } }, el("div", { class: "brand" }, el("img", { src: "icon.svg", alt: "", width: 32, height: 32 }), "Ruang Router"),
    blocked ? el("p", { class: "note" }, "Akun pertama harus dibuat dari komputer tempat aplikasi ini berjalan.") : [
      s.setup && el("p", {}, "Buat akun untuk membuka dashboard. Akun ini terpisah dari user di router."),
      field("Nama pengguna", name), field("Password", pass, s.setup && "Minimal 10 karakter."), box, go])));
  (s.setup ? pass : name).focus();
}

whenExpired(() => { if (shell) { document.querySelectorAll("dialog").forEach(d => d.close()); shell = null; gate({ setup: false }); } });
addEventListener("hashchange", show);
api("GET", "/session").then(s => { user = s.user; s.user ? start() : gate(s); })
  .catch(e => root.replaceChildren(el("div", { class: "gate" }, el("p", { class: "note bad" }, e.message))));
