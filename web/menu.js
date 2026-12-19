// Semua menu RouterOS: pohon menu, tabel, formulir, dan perintah. Strukturnya dibaca dari router.
import { el, api, modal, busy, toast, setText } from "./ui.js";
import { confirmChange } from "./configure.js";

const yes = v => v === "true" || v === "yes" || v === true;
const FLAGS = ["disabled", "dynamic", "invalid", "running", "active", "inactive"];
const ORDER = ["name", "list", "chain", "action", "numbers", "time", "topics", "message", "interface", "bridge", "address", "mac-address", "network", "dst-address", "src-address", "gateway",
  "src-address-list", "dst-address-list", "protocol", "src-port", "dst-port", "in-interface", "out-interface", "to-addresses", "to-ports", "connection-state", "target", "max-limit", "type", "vlan-id", "port"];
const BUILTIN = new Set(["print", "get", "find", "add", "set", "remove", "edit", "export", "enable", "disable", "unset", "move", "comment", "listen", "getall"]);
const FLAG_ARGS = new Set(["once", "as-value", "detail", "show-sensitive", "without-paging", "no-defaults", "skip-backup", "keep-users"]);
const LONG = new Set(["source", "on-event", "script", "note", "lease-script", "up-script", "down-script", "on-up", "on-down", "on-login", "on-logout", "regexp", "body", "public-key"]);
const SECRET = /password|passphrase|secret|private-key|pre-shared-key|preshared-key|authentication-key|md5-key|auth-key|encryption-key|^pin$|token|^key$/i;
const COMMON = ["/interface", "/interface/bridge", "/interface/bridge/port", "/interface/vlan", "/interface/wireguard", "/interface/wireguard/peers", "/interface/wifi", "/interface/wireless", "/interface/pppoe-client", "/ip/address", "/ip/arp", "/ip/dhcp-client", "/ip/dhcp-server",
  "/ip/dhcp-server/lease", "/ip/dhcp-server/network", "/ip/dns", "/ip/dns/static", "/ip/firewall/address-list", "/ip/firewall/connection", "/ip/firewall/filter", "/ip/firewall/mangle", "/ip/firewall/nat", "/ip/firewall/raw", "/ip/hotspot", "/ip/hotspot/user", "/ip/ipsec/peer", "/ip/pool", "/ip/route", "/ip/service",
  "/ipv6/address", "/ipv6/firewall/filter", "/ppp/active", "/ppp/profile", "/ppp/secret", "/queue/simple", "/queue/tree", "/queue/type", "/radius", "/routing/ospf/instance", "/routing/bgp/connection", "/snmp", "/system/clock", "/system/identity", "/system/logging", "/system/ntp/client", "/system/package",
  "/system/package/update", "/system/routerboard", "/system/scheduler", "/system/script", "/tool/netwatch", "/user", "/user/group", "/certificate"];

const q = o => "?" + new URLSearchParams(o);
export const pretty = path => "/" + path.slice(1).replaceAll("/", " ");
export const normalize = text => "/" + text.trim().toLowerCase().split(/[\s/]+/).filter(Boolean).join("/");

// Alat seperti torch dan traceroute mengirim beberapa potret; hanya potret terakhir yang ditampilkan.
export function lastSection(rows) {
  const last = Math.max(...rows.map(r => +r[".section"] || 0));
  return rows.some(r => ".section" in r) ? rows.filter(r => (+r[".section"] || 0) === last) : rows;
}

function cell(key, v) {
  if (SECRET.test(key) && v) return el("span", { class: "muted", title: "Buka barisnya untuk melihat" }, "••••••");
  return v.length > 90 ? el("span", { title: v.slice(0, 2000) }, v.slice(0, 88) + "…") : v;
}

export function columns(rows) {
  const keys = [...new Set(rows.flatMap(r => Object.keys(r).filter(k => r[k] !== "")))].filter(k => !k.startsWith(".") && !FLAGS.includes(k) && k !== "comment");
  const rank = k => { const i = ORDER.indexOf(k); return i < 0 ? 99 : i; };
  keys.sort((a, b) => rank(a) - rank(b));
  return rows.some(r => r.comment) ? [...keys, "comment"] : keys;
}

export function resultTable(rows) {
  if (!rows.length) return el("p", { class: "empty" }, "Perintah selesai tanpa keluaran.");
  const list = lastSection(rows), cols = columns(list);
  return el("div", { class: "scroll" }, el("table", { class: "grid" }, el("thead", {}, el("tr", {}, cols.map(c => el("th", {}, c)))),
    el("tbody", {}, list.map(r => el("tr", {}, cols.map(c => el("td", {}, cell(c, String(r[c] ?? "")))))))));
}

function flagCell(r) {
  const [s, t] = yes(r.disabled) ? ["disabled", "Nonaktif"] : yes(r.invalid) ? ["nolink", "Tidak sah"] : r.running !== undefined ? (yes(r.running) ? ["link", "Berjalan"] : ["nolink", "Tidak berjalan"])
    : r.active !== undefined ? (yes(r.active) ? ["link", "Aktif"] : ["nolink", "Tidak aktif"]) : ["link", "Aktif"];
  return el("td", {}, el("i", { class: "pl", "data-state": s }), t + (yes(r.dynamic) ? " · otomatis" : ""));
}

let listSeq = 0;
// Satu isian untuk satu parameter RouterOS.
function argInput(rid, path, command, arg, value) {
  const name = arg.name, old = value ?? "";
  if (FLAG_ARGS.has(name)) {
    const c = el("input", { type: "checkbox" });
    return { node: el("label", { class: "check arg" }, c, name, arg.help && el("small", {}, arg.help)), name, old, get: () => c.checked ? "" : null, flag: true };
  }
  let input;
  const bool = ["true", "false", "yes", "no"].includes(old) || name === "disabled";
  if (bool) {
    input = el("select", {}, (old ? [] : [["", "Bawaan"]]).concat([["yes", "Ya (yes)"], ["no", "Tidak (no)"]]).map(([v, t]) => el("option", { value: v }, t)));
    input.value = old ? (yes(old) ? "yes" : "no") : "";
  } else if (LONG.has(name) || old.includes("\n")) input = el("textarea", { rows: Math.min(14, Math.max(3, old.split("\n").length + 1)), class: "mono", spellcheck: "false", value: old });
  else {
    const id = `dl${++listSeq}`, list = el("datalist", { id });
    input = el("input", { value: old, list: id, spellcheck: "false", autocomplete: "off", type: SECRET.test(name) ? "password" : "text" });
    input.addEventListener("focus", () => {
      if (SECRET.test(name)) return;
      api("GET", `/routers/${rid}/menu/values` + q({ path, command, arg: name })).then(v => list.replaceChildren(...v.map(x => el("option", { value: x })))).catch(() => {});
    }, { once: true });
    input = Object.assign(input, { extra: list });
  }
  const box = el("label", { class: "field arg" }, el("span", {}, name, SECRET.test(name) && el("button", { class: "link", type: "button", onclick: e => { e.preventDefault(); input.type = input.type === "password" ? "text" : "password"; } }, "lihat")), input, input.extra, arg.help && el("small", {}, arg.help));
  const same = bool && old ? (yes(old) ? "yes" : "no") : old;
  return { node: box, name, old: same, get: () => input.value };
}

// Formulir parameter: yang terisi di atas, sisanya bisa dicari.
function argForm(rid, path, command, args, row = {}) {
  const skip = new Set(["numbers", ".id", "copy-from", "value-name"]);
  const inputs = args.filter(a => !skip.has(a.name)).map(a => argInput(rid, path, command, a, row[a.name]));
  const main = new Set(["name", "comment", "disabled", "interface", "address", "chain", "action", "list", "bridge", "once", "duration", "count", "password", "servers"]);
  const top = inputs.filter(i => i.old !== "" || main.has(i.name)), rest = inputs.filter(i => !top.includes(i));
  top.sort((a, b) => (a.name === "comment") - (b.name === "comment"));
  const custom = el("div"), customs = [];
  const addCustom = () => {
    const k = el("input", { placeholder: "nama-field", class: "mono", "aria-label": "Nama field", spellcheck: "false" }), v = el("input", { placeholder: "nilai", class: "mono", "aria-label": "Nilai", spellcheck: "false" });
    customs.push([k, v]);
    custom.append(el("div", { class: "cols", style: "margin-bottom:8px" }, k, v));
    k.focus();
  };
  const restBox = el("div", { class: "args" }, rest.map(i => i.node));
  const find = el("input", { type: "search", placeholder: "Cari field", "aria-label": "Cari field", oninput: () => rest.forEach(i => { i.node.hidden = !i.name.includes(find.value.trim().toLowerCase()); }) });
  const open = top.length + rest.length <= 10;
  const known = new Set(args.map(a => a.name));
  const ro = Object.entries(row).filter(([k]) => !known.has(k) && !k.startsWith("."));
  return {
    body: [el("div", { class: "args" }, (open ? inputs : top).map(i => i.node)),
      !open && rest.length > 0 && el("details", { class: "box" }, el("summary", {}, `Field lain (${rest.length})`), el("p", {}, find), restBox),
      el("div", {}, custom, el("button", { class: "link", type: "button", onclick: addCustom }, "Isi field yang tidak ada di daftar")),
      ro.length > 0 && el("details", { class: "box", style: "margin-top:14px" }, el("summary", {}, `Hanya baca (${ro.length})`), el("dl", { class: "facts" }, ro.flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, cell(k, String(v)))])))],
    read() {
      const fields = {}, unset = [];
      for (const i of inputs) {
        const v = i.get();
        if (i.flag) { if (v !== null) fields[i.name] = ""; } else if (v !== i.old) { if (v === "") unset.push(i.name); else fields[i.name] = v; }
      }
      for (const [k, v] of customs) if (k.value.trim()) fields[k.value.trim().toLowerCase()] = v.value;
      return { fields, unset };
    },
  };
}

const getArgs = (rid, path, command) => api("GET", `/routers/${rid}/menu/args` + q({ path, command }));

export function runCommand(btn, rid, path, command, ids, done, preset = null) {
  return busy(btn, null, async () => {
    const args = preset ? [] : await getArgs(rid, path, command);
    const label = `${pretty(path || "/").trim()} ${command}`.replace("/ ", "/");
    const go = async (b, box, fields, close) => {
      const body = { path, action: "command", command, ids, fields };
      const show = res => { close(); done?.(); if (res.result?.length) modal(label, () => resultTable(res.result), { wide: true }); else toast("Perintah selesai"); };
      const first = await api("POST", `/routers/${rid}/menu`, body);
      if (first.ok) show(first); else await confirmChange(b, rid, "menu", body, `Jalankan ${label}?`, show, box, first);
    };
    if (!args.filter(a => a.name !== "numbers").length) return go(btn, null, preset || {}, () => {});
    modal(label, close => {
      const f = argForm(rid, path, command, args), box = el("div"), b = el("button", { class: "primary" }, "Jalankan");
      const once = args.some(a => a.name === "once");
      if (once) f.body[0].querySelectorAll("label.check").forEach(l => { if (l.textContent.startsWith("once")) l.querySelector("input").checked = true; });
      return el("form", { onsubmit: e => { e.preventDefault(); busy(b, box, () => go(b, box, f.read().fields, close)); } }, f.body, box, el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), b));
    }, { wide: true });
  });
}

function editor(btn, rid, path, command, row, done) {
  return busy(btn, null, async () => {
    const args = await getArgs(rid, path, command);
    modal(command === "add" ? `Tambah di ${pretty(path)}` : `Ubah ${row.name || row.comment || pretty(path)}`, close => {
      const f = argForm(rid, path, command, args, row || {}), box = el("div"), go = el("button", { class: "primary" }, "Tinjau perubahan");
      return el("form", { onsubmit: e => {
        e.preventDefault();
        const { fields, unset } = f.read();
        if (command === "set" && !Object.keys(fields).length && !unset.length) return close();
        const change = { path, action: command, ids: command === "set" && row?.[".id"] ? [row[".id"]] : [], fields, unset: command === "set" ? unset : [] };
        confirmChange(go, rid, "menu", change, command === "add" ? "Tambahkan ini?" : "Terapkan perubahan ini?", () => { close(); done(); }, box);
      } }, f.body, box, el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), go));
    }, { wide: true });
  });
}

// Salinan: formulir tambah yang sudah terisi nilai baris asal.
function duplicate(btn, rid, path, row, done) {
  return busy(btn, null, async () => {
    const args = await getArgs(rid, path, "add"), ok = new Set(args.map(a => a.name));
    const fields = Object.fromEntries(Object.entries(row).filter(([k, v]) => ok.has(k) && v !== ""));
    modal(`Salin di ${pretty(path)}`, close => {
      const f = argForm(rid, path, "add", args, fields), box = el("div"), go = el("button", { class: "primary" }, "Tinjau perubahan");
      return el("form", { onsubmit: e => {
        e.preventDefault();
        const d = f.read(), all = { ...fields, ...d.fields };
        for (const u of d.unset) delete all[u];
        confirmChange(go, rid, "menu", { path, action: "add", fields: all }, "Tambahkan salinan ini?", () => { close(); done(); }, box);
      } }, f.body, box, el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), go));
    }, { wide: true });
  });
}

export function menuTab(rid, start) {
  const nodes = new Map(), opened = new Set();
  let path = "", rows = [], kind = "", text = "", selected = new Set(), seq = 0, auto = false, timer = 0, info = {};
  const tree = el("ul", { class: "tree" }), main = el("div", { class: "menu-main" });
  const put = (...nodes) => main.replaceChildren(...nodes.filter(Boolean));
  const load = p => nodes.has(p) ? Promise.resolve(nodes.get(p)) : api("GET", `/routers/${rid}/menu` + q({ path: p })).then(n => { nodes.set(p, n); return n; });

  const drawTree = () => {
    const branch = p => (nodes.get(p)?.dirs || []).map(d => {
      const full = `${p}/${d}`, open = opened.has(full);
      return el("li", {}, el("a", { href: `#/router/${rid}/menu${full}`, "aria-current": full === path ? "page" : null, "aria-expanded": nodes.get(full)?.dirs.length ? String(open) : null,
        onclick: e => { if (full === path) { e.preventDefault(); if (open) opened.delete(full); else opened.add(full); drawTree(); } } }, d),
      open && nodes.get(full)?.dirs.length > 0 && el("ul", {}, branch(full)));
    });
    tree.replaceChildren(...branch(""));
  };

  const jump = el("input", { type: "search", list: "menus", class: "mono", placeholder: "/ip firewall filter", "aria-label": "Buka menu", spellcheck: "false",
    onchange: () => { if (jump.value.trim()) { location.hash = `#/router/${rid}/menu${normalize(jump.value)}`; jump.value = ""; } } });

  async function refresh(quiet = false) {
    const mine = ++seq, p = path;
    try {
      const d = await api("GET", `/routers/${rid}/menu/rows` + q(info.key ? { path: p, key: info.key, value: info.value } : { path: p }));
      if (mine !== seq) return;
      ({ rows, kind } = d);
      info = { ...info, total: d.total, truncated: d.truncated };
      selected = new Set([...selected].filter(id => rows.some(r => r[".id"] === id)));
      draw();
    } catch (e) {
      if (mine === seq && !quiet) put(head(), el("p", { class: "note bad" }, e.message));
    }
  }

  const head = () => el("div", { class: "panel-head" }, el("div", {}, el("h2", { class: "mono" }, path ? pretty(path) : "Semua menu"), nodes.get(path)?.source === "katalog" && el("p", {}, "Daftar field dari katalog bawaan karena RouterOS v6 tidak bisa menyebutkannya sendiri.")));

  function draw() {
    const n = nodes.get(path), has = c => n.cmds.includes(c), more = n.cmds.filter(c => !BUILTIN.has(c));
    const act = (label, fn, o = {}) => el("button", { type: "button", onclick: e => fn(e.currentTarget), ...o }, label);
    const commandMenu = more.length > 0 && el("select", { "aria-label": "Perintah lain", class: "auto", onchange: e => { const c = e.target.value; e.target.value = ""; if (c) runCommand(e.target, rid, path, c, [...selected], refresh); } },
      el("option", { value: "" }, "Perintah lain"), more.map(c => el("option", { value: c }, c)));
    if (kind === "settings") {
      const r = rows[0] || {};
      put(head(), el("div", { class: "row", style: "margin-bottom:14px" }, has("set") && act("Ubah", b => editor(b, rid, path, "set", r, refresh), { class: "primary" }), act("Muat ulang", b => busy(b, null, () => refresh())), commandMenu),
        el("dl", { class: "facts left" }, Object.entries(r).filter(([k]) => !k.startsWith(".")).flatMap(([k, v]) => [el("dt", {}, k), el("dd", {}, cell(k, String(v)) || "–")])));
      return;
    }
    const change = (b, action, extra, title) => confirmChange(b, rid, "menu", { path, action, ids: [...selected], ...extra }, title, refresh);
    const count = el("p", { class: "muted" }), tbody = el("tbody"), bar = el("div", { class: "row" });
    const cols = columns(rows), flags = rows.some(r => FLAGS.some(f => f in r)), ids = rows.some(r => r[".id"]) && (has("set") || has("remove") || more.length > 0);
    const drawBar = () => {
      const s = selected.size, one = s === 1 ? rows.find(r => selected.has(r[".id"])) : null, off = { disabled: !s };
      const move = (b, d) => {
        const order = rows.map(r => r[".id"]), i = order.indexOf(one[".id"]), dest = d < 0 ? order[i - 1] : order[i + 2];
        if ((d < 0 && i === 0) || (d > 0 && i === order.length - 1)) return;
        change(b, "move", dest ? { destination: dest } : {}, d < 0 ? "Naikkan satu baris?" : "Turunkan satu baris?");
      };
      bar.replaceChildren(...[has("add") && act("Tambah", b => editor(b, rid, path, "add", null, refresh), { class: "primary" }),
        ids && has("set") && act("Ubah", b => editor(b, rid, path, "set", one, refresh), { disabled: !one }),
        has("add") && act("Salin", b => duplicate(b, rid, path, one, refresh), { disabled: !one }),
        (has("enable") || rows.some(r => "disabled" in r)) && [act("Aktifkan", b => change(b, "set", { fields: { disabled: false } }, `Aktifkan ${s} item?`), off), act("Nonaktifkan", b => change(b, "set", { fields: { disabled: true } }, `Nonaktifkan ${s} item?`), off)],
        has("move") && [act("↑", b => move(b, -1), { disabled: !one, "aria-label": "Naikkan" }), act("↓", b => move(b, 1), { disabled: !one, "aria-label": "Turunkan" })],
        has("remove") && act("Hapus", b => change(b, "remove", {}, `Hapus ${s} item?`), off), commandMenu].flat().filter(Boolean));
    };
    const drawRows = () => {
      const list = rows.filter(r => !text || Object.values(r).join("\n").toLowerCase().includes(text));
      setText(count, info.truncated ? `${info.total.toLocaleString("id-ID")} item, terlalu banyak untuk ditampilkan sekaligus. Saring dulu di bawah.` : `${list.length} dari ${rows.length} item${info.key ? `, disaring ${info.key}=${info.value}` : ""}`);
      tbody.replaceChildren(...list.map((r, i) => {
        const id = r[".id"], dyn = yes(r.dynamic);
        const box = ids && el("input", { type: "checkbox", checked: selected.has(id), "aria-label": `Pilih ${r.name || r.address || "baris " + (i + 1)}`, onchange: e => { if (e.target.checked) selected.add(id); else selected.delete(id); drawBar(); } });
        return el("tr", { class: yes(r.disabled) ? "off" : "", ondblclick: e => { if (has("set") && id && !dyn && e.target.tagName !== "INPUT") editor(e.currentTarget, rid, path, "set", r, refresh); } },
          ids && el("td", {}, box), el("td", { class: "muted" }, rows.indexOf(r) + 1), flags && flagCell(r), cols.map(c => el("td", {}, cell(c, String(r[c] ?? "")))));
      }));
      if (!list.length) tbody.append(el("tr", {}, el("td", { class: "empty", colspan: cols.length + 3 }, rows.length || info.truncated ? "Tidak ada yang cocok." : "Belum ada item di menu ini.")));
    };
    const key = el("input", { placeholder: "field, misalnya list", class: "mono auto", "aria-label": "Field saringan", value: info.key || "" }), val = el("input", { placeholder: "nilai persis", class: "mono auto", "aria-label": "Nilai saringan", value: info.value || "" });
    put(head(), bar, el("div", { class: "row filterbar" }, count,
      el("input", { type: "search", placeholder: "Cari di daftar ini", "aria-label": "Cari di daftar ini", value: text, oninput: e => { text = e.target.value.toLowerCase(); drawRows(); } }),
      el("button", { type: "button", onclick: e => busy(e.currentTarget, null, () => refresh()) }, "Muat ulang"),
      el("label", { class: "check" }, el("input", { type: "checkbox", checked: auto, onchange: e => { auto = e.target.checked; } }), "Otomatis")),
      (info.truncated || info.key) && el("form", { class: "row filterbar", onsubmit: e => { e.preventDefault(); info = { key: key.value.trim(), value: val.value }; refresh(); } }, key, "=", val, el("button", {}, "Saring")),
      el("div", { class: "scroll tall" }, el("table", { class: "grid dense" }, el("thead", {}, el("tr", {}, ids && el("th", {}, el("input", { type: "checkbox", "aria-label": "Pilih semua", onchange: e => { selected = new Set(e.target.checked ? rows.filter(r => !yes(r.dynamic) && (!text || Object.values(r).join("\n").toLowerCase().includes(text))).map(r => r[".id"]) : []); drawBar(); drawRows(); } })), el("th", {}, "#"), flags && el("th", {}, "Status"), cols.map(c => el("th", {}, c)))), tbody)));
    drawBar();
    drawRows();
  }

  async function go(next) {
    path = next;
    rows = [];
    text = "";
    selected = new Set();
    info = {};
    const mine = ++seq;
    put(el("p", { class: "empty" }, "Memuat…"));
    try {
      const parts = path.split("/").slice(1);
      for (let i = 0; i <= parts.length; i++) {
        const p = parts.slice(0, i).map(x => "/" + x).join("");
        await load(p);
        if (i) opened.add(p);
      }
      if (mine !== seq) return;
      drawTree();
      const n = nodes.get(path);
      if (path && (n.cmds.includes("print") || n.cmds.includes("get"))) return refresh();
      const extra = n.cmds.filter(c => !BUILTIN.has(c));
      put(head(), el("p", {}, path ? "Pilih submenu di samping." : "Pilih menu di samping, atau ketik alamatnya. Baris bisa diklik dua kali untuk diubah."),
        extra.length > 0 && el("div", { class: "row", style: "margin-top:16px" }, extra.map(c => el("button", { type: "button", onclick: e => runCommand(e.currentTarget, rid, path, c, []) }, c))));
    } catch (e) {
      if (mine === seq) put(head(), el("p", { class: "note bad" }, e.message), el("button", { type: "button", onclick: () => go(path) }, "Coba lagi"));
    }
  }
  go(start);
  return {
    root: el("section", { class: "panel menu" }, el("div", { class: "menu-side" }, jump, el("datalist", { id: "menus" }, COMMON.map(c => el("option", { value: pretty(c) }))), tree), main),
    navigate: go,
    update() { if (auto && path && kind === "table" && !document.querySelector("dialog[open]") && Date.now() - timer > 4000) { timer = Date.now(); refresh(true); } },
  };
}
