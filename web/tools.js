// Alat diagnosa, log, file, dan terminal.
import { el, api, modal, busy, toast, field, bytes, bps, setText } from "./ui.js";
import { confirmChange } from "./configure.js";
import { resultTable, runCommand, lastSection } from "./menu.js";

const menu = (rid, body) => api("POST", `/routers/${rid}/menu`, body);
const rowsOf = (rid, path) => api("GET", `/routers/${rid}/menu/rows?path=${path}`).then(d => d.rows);

// [nama, path, command, penjelasan, isian: [nama, label, bawaan, wajib|"iface"]]
const TOOLS = [
  ["Ping", "", "ping", "Menguji apakah alamat terjangkau dari router ini.", [["address", "Alamat tujuan", "8.8.8.8", true], ["count", "Jumlah", "5", true], ["size", "Ukuran paket", ""], ["src-address", "Alamat asal", ""], ["interface", "Interface", "", "iface"]]],
  ["Traceroute", "/tool", "traceroute", "Menampilkan jalur dari router ini ke tujuan.", [["address", "Alamat tujuan", "8.8.8.8", true], ["duration", "Durasi", "10s", true]]],
  ["Torch", "/tool", "torch", "Melihat trafik yang sedang lewat di satu interface, per alamat dan port.", [["interface", "Interface", "", "iface!"], ["duration", "Durasi", "5s", true], ["src-address", "Alamat asal", "0.0.0.0/0"], ["dst-address", "Alamat tujuan", "0.0.0.0/0"], ["port", "Port", "any"]]],
  ["Profil CPU", "/tool", "profile", "Melihat proses yang memakai CPU router.", [["duration", "Durasi", "5s", true]]],
  ["IP scan", "/tool", "ip-scan", "Mencari perangkat di jaringan.", [["address-range", "Rentang alamat", ""], ["interface", "Interface", "", "iface"], ["duration", "Durasi", "15s", true]]],
  ["Wake on LAN", "/tool", "wol", "Menyalakan komputer lewat jaringan.", [["mac", "MAC address", "", true], ["interface", "Interface", "", "iface!"]]],
  ["Uji bandwidth", "/tool", "bandwidth-test", "Mengukur kecepatan ke MikroTik lain yang bandwidth server-nya aktif.", [["address", "Alamat MikroTik tujuan", "", true], ["user", "User di tujuan", "admin"], ["password", "Password di tujuan", ""], ["direction", "Arah (receive, transmit, both)", "both"], ["duration", "Durasi", "10s", true]]],
];

export function toolsTab(rid, getRouter) {
  let current = TOOLS[0];
  const list = el("div", { class: "tool-list", role: "group", "aria-label": "Alat" }), body = el("div");
  const open = t => {
    current = t;
    for (const b of list.children) b.setAttribute("aria-pressed", String(b.textContent === t[0]));
    const [name, path, command, help, defs] = t, inputs = {}, out = el("div"), err = el("div"), go = el("button", { class: "primary" }, "Jalankan");
    const fields = defs.map(([k, label, def, need]) => {
      const iface = String(need).startsWith("iface");
      inputs[k] = iface ? el("select", { required: need === "iface!" }, el("option", { value: "" }, need === "iface!" ? "Pilih interface" : "Otomatis"), getRouter().ports.map(p => el("option", { value: p.name }, p.name)))
        : el("input", { value: def, required: need === true, type: k === "password" ? "password" : "text", spellcheck: "false", autocomplete: "off" });
      return field(label, inputs[k]);
    });
    body.replaceChildren(el("h2", {}, name), el("p", { class: "muted", style: "margin:4px 0 16px" }, help), el("form", { onsubmit: e => {
      e.preventDefault();
      const f = Object.fromEntries(Object.entries(inputs).map(([k, i]) => [k, i.value.trim()]).filter(([, v]) => v));
      const req = { path, action: "command", command, fields: f };
      const show = r => {
        let rows = r.result || [];
        if (command === "torch") rows = lastSection(rows).map(x => ({ ...x, ...(x.tx && { tx: bps(+x.tx) }), ...(x.rx && { rx: bps(+x.rx) }) }));
        out.replaceChildren(resultTable(rows));
      };
      out.replaceChildren(el("p", { class: "empty" }, "Menunggu hasil dari router…"));
      busy(go, err, async () => {
        try {
          const first = await menu(rid, req);
          if (first.ok) return show(first);
          out.replaceChildren();
          await confirmChange(go, rid, "menu", req, `Jalankan ${name}?`, show, err, first);
        } catch (x) { out.replaceChildren(); throw x; }
      });
    } }, el("div", { class: "args" }, fields), err, el("div", { class: "row" }, go)), out);
  };
  list.append(...TOOLS.map(t => el("button", { type: "button", onclick: () => open(t) }, t[0])));
  open(current);
  const power = (label, command, path = "/system") => el("button", { type: "button", onclick: e => runCommand(e.currentTarget, rid, path, command, [], null, {}) }, label);
  return { root: el("div", { class: "stack" }, el("section", { class: "panel" }, list, body),
    el("section", { class: "panel" }, el("h2", {}, "Sistem"), el("div", { class: "row", style: "margin-top:12px" }, power("Cek versi RouterOS terbaru", "check-for-updates", "/system/package/update"), power("Nyalakan ulang", "reboot"), power("Matikan", "shutdown")))) };
}

export function logTab(rid) {
  let rows = [], q = "", auto = true, at = 0;
  const list = el("ul", { class: "events mono-log" }), info = el("p", { class: "muted" }, "Memuat…");
  const draw = () => {
    const hit = rows.filter(r => `${r.topics} ${r.message}`.toLowerCase().includes(q));
    setText(info, `${hit.length} dari ${rows.length} catatan, terbaru di atas`);
    list.replaceChildren(...hit.slice(-1000).reverse().map(r => {
      const level = /critical|error/.test(r.topics) ? "critical" : /warning/.test(r.topics) ? "warning" : "info";
      return el("li", { "data-level": level }, el("i", { "aria-hidden": "true" }, { critical: "✕", warning: "▲", info: "–" }[level]), el("div", {}, el("span", {}, r.message), el("small", {}, " " + r.topics)), el("time", {}, r.time));
    }));
  };
  const load = async quiet => {
    at = Date.now();
    try { rows = await rowsOf(rid, "/log"); draw(); } catch (e) { if (!quiet) setText(info, e.message); }
  };
  load();
  return { root: el("section", { class: "panel" }, el("div", { class: "panel-head" }, info, el("div", { class: "row" },
    el("input", { type: "search", placeholder: "Cari pesan atau topik", "aria-label": "Cari log", oninput: e => { q = e.target.value.toLowerCase(); draw(); } }),
    el("label", { class: "check" }, el("input", { type: "checkbox", checked: true, onchange: e => { auto = e.target.checked; } }), "Perbarui otomatis"))), list),
  update() { if (auto && Date.now() - at > 5000) load(true); } };
}

export function fileTab(rid, getRouter) {
  const tbody = el("tbody"), err = el("div");
  const stamp = () => new Date().toISOString().slice(0, 16).replace(/[-:T]/g, "");
  const load = async () => {
    const rows = await rowsOf(rid, "/file");
    tbody.replaceChildren(...rows.map(f => {
      const dir = /directory|disk|store/.test(f.type);
      return el("tr", {}, el("td", { class: "strong" }, f.name), el("td", {}, f.type), el("td", { class: "n" }, dir || !f.size ? "–" : /^\d+$/.test(f.size) ? bytes(+f.size) : f.size), el("td", {}, f["creation-time"] || f["last-modified"] || "–"),
        el("td", { class: "acts" }, !dir && el("button", { class: "link", type: "button", onclick: e => busy(e.currentTarget, err, () => save(f.name)) }, "Unduh"),
          /\.rsc$/.test(f.name) && el("button", { class: "link", type: "button", onclick: e => runCommand(e.currentTarget, rid, "", "import", [], null, { "file-name": f.name }) }, "Jalankan"),
          /\.backup$/.test(f.name) && el("button", { class: "link", type: "button", onclick: () => ask("Pulihkan backup", "Password backup", "Kosongkan bila tidak dienkripsi.", "", "password", (b, p, close) => confirmChange(b, rid, "menu", { path: "/system/backup", action: "command", command: "load", fields: { name: f.name, password: p } }, `Pulihkan ${f.name}?`, close)) }, "Pulihkan"),
          el("button", { class: "link", type: "button", onclick: e => confirmChange(e.currentTarget, rid, "menu", { path: "/file", action: "remove", ids: [f[".id"]] }, `Hapus ${f.name}?`, load) }, "Hapus")));
    }));
  };
  async function save(name) {
    const res = await fetch(`/api/routers/${rid}/file?name=${encodeURIComponent(name)}`);
    if (!res.ok) throw new Error((await res.json()).error);
    const url = URL.createObjectURL(await res.blob());
    el("a", { href: url, download: name.split("/").pop() }).click();
    setTimeout(() => URL.revokeObjectURL(url), 10000);
  }
  const ask = (title, label, hint, value, type, go) => modal(title, close => {
    const i = el("input", { value, type, autocomplete: "new-password", spellcheck: "false" }), b = el("button", { class: "primary" }, "Lanjut");
    return el("form", { onsubmit: e => { e.preventDefault(); go(b, i.value, close); } }, field(label, i, hint), el("div", { class: "row end" }, b));
  });
  const pick = el("input", { type: "file", hidden: true, onchange: () => {
    const f = pick.files[0];
    pick.value = "";
    if (f) modal(`Unggah ${f.name}?`, close => {
      const name = el("input", { value: f.name, required: true, spellcheck: "false" }), box = el("div"), go = el("button", { class: "primary" }, "Unggah ke router");
      return el("form", { onsubmit: e => { e.preventDefault(); busy(go, box, async () => {
        const res = await fetch(`/api/routers/${rid}/file?name=${encodeURIComponent(name.value.trim())}`, { method: "POST", headers: { "Content-Type": "application/octet-stream" }, body: f });
        if (!res.ok) throw new Error((await res.json()).error);
        close();
        toast("File sudah ada di router");
        await load();
      }); } }, field("Nama di router", name, `${bytes(f.size)}. File dengan nama yang sama akan tertimpa.`),
      el("p", { class: "note" }, "Router akan mengambil file ini dari komputer Anda lewat port sementara tanpa enkripsi. Windows mungkin meminta izin firewall untuk Python."), box, el("div", { class: "row end" }, go));
    });
  } });
  const backup = () => modal("Buat backup", close => {
    const n = el("input", { value: `${getRouter().name}-${stamp()}`.replace(/[^\w.-]/g, "-"), required: true }), p = el("input", { type: "password", autocomplete: "new-password" }), b = el("button", { class: "primary" }, "Lanjut");
    return el("form", { onsubmit: e => { e.preventDefault(); confirmChange(b, rid, "menu", { path: "/system/backup", action: "command", command: "save", fields: { name: n.value, ...(p.value && { password: p.value }) } }, "Buat backup di router?", () => { close(); load(); }); } },
      field("Nama file", n), field("Password backup", p, "Disarankan. Backup memuat seluruh konfigurasi, termasuk password."), el("div", { class: "row end" }, b));
  });
  busy(el("button"), err, load);
  return { root: el("section", { class: "panel" }, el("div", { class: "row", style: "margin-bottom:14px" }, el("button", { class: "primary", type: "button", onclick: () => pick.click() }, "Unggah file"), el("button", { type: "button", onclick: backup }, "Buat backup"),
    el("button", { type: "button", onclick: () => ask("Ekspor konfigurasi", "Nama file", "Hasilnya file .rsc berisi perintah, tanpa password.", `${getRouter().name}-${stamp()}`.replace(/[^\w.-]/g, "-"), "text", (b, n, close) => confirmChange(b, rid, "menu", { path: "", action: "command", command: "export", fields: { file: n } }, "Ekspor konfigurasi?", () => { close(); load(); })) }, "Ekspor konfigurasi"),
    el("button", { type: "button", onclick: e => busy(e.currentTarget, err, load) }, "Muat ulang"), pick), err,
  el("div", { class: "scroll" }, el("table", { class: "grid" }, el("thead", {}, el("tr", {}, el("th", {}, "Nama"), el("th", {}, "Tipe"), el("th", { class: "n" }, "Ukuran"), el("th", {}, "Dibuat"), el("th"))), tbody))) };
}

const histories = new Map();
export function terminalTab(rid, getRouter) {
  const past = histories.get(rid) || histories.set(rid, []).get(rid);
  let at = past.length;
  const out = el("div", { class: "term-out", role: "log", tabindex: 0 }), input = el("textarea", { rows: 1, class: "term-in", "aria-label": "Perintah RouterOS", spellcheck: "false", autocapitalize: "off", placeholder: "/ip address print" });
  const go = el("button", {}, "Jalankan");
  const line = (t, cls = "") => { out.append(el("div", { class: cls }, t)); out.scrollTop = out.scrollHeight; };
  line("Setiap perintah dijalankan terpisah, jadi tulis alamat menunya lengkap. Batasnya 60 detik; perintah interaktif dan Tab tidak tersedia.", "dim");
  const run = async confirm => {
    const script = input.value.trim();
    if (!script) return;
    await busy(go, null, async () => {
      input.disabled = true;
      try {
        const r = await api("POST", `/routers/${rid}/terminal`, { script, ...(confirm === true && { confirm: true }) });
        if (r.warnings) return modal("Jalankan perintah ini?", close => [r.warnings.map(w => el("p", { class: "note warn" }, el("b", {}, "Berisiko. "), w)), el("pre", {}, script), el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), el("button", { type: "button", class: "danger", onclick: () => { close(); run(true); } }, "Jalankan"))]);
        line(`[${getRouter().username}@${getRouter().identity || getRouter().name}] > ${script}`, "cmd");
        line(r.output || "(tanpa keluaran)", r.output ? "" : "dim");
        past.push(script);
        at = past.length;
        input.value = "";
      } catch (e) { line(`> ${script}`, "cmd"); line(e.message, "err"); }
    });
    input.disabled = false;
    input.focus();
  };
  input.addEventListener("keydown", e => {
    if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); if (!go.disabled) run(); }
    const d = { ArrowUp: -1, ArrowDown: 1 }[e.key];
    if (d && !input.value.includes("\n")) { e.preventDefault(); at = Math.max(0, Math.min(past.length, at + d)); input.value = past[at] || ""; }
  });
  input.addEventListener("input", () => { input.rows = Math.min(10, input.value.split("\n").length); });
  go.onclick = () => run();
  setTimeout(() => input.focus());
  return { root: el("section", { class: "term" }, out, el("div", { class: "term-row" }, input, go)) };
}
