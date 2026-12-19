// Konfigurasi IP address dan routing. Setiap perubahan dipratinjau sebagai perintah RouterOS dulu.
import { el, api, modal, field, busy, toast, setText } from "./ui.js";

const yes = v => v === "true" || v === true;

// Pratinjau → konfirmasi → kirim.
// `prev` diisi bila pratinjaunya sudah didapat pemanggil.
export function confirmChange(btn, rid, menu, change, title, done, box = null, prev = null) {
  return busy(btn, box, async () => {
    const path = `/routers/${rid}/${menu}`;
    prev ??= await api("POST", path, change);
    if (prev.ok) return done?.(prev);
    const del = ["delete", "remove"].includes(change.action), command = change.action === "command";
    modal(title, close => {
      const err = el("div"), risky = prev.warnings.length > 0;
      const go = el("button", { class: risky || del ? "danger" : "primary", type: "button", disabled: risky,
        onclick: () => busy(go, err, async () => {
          const res = await api("POST", path, { ...change, confirm: true });
          close();
          toast(command ? "Perintah selesai" : "Perubahan diterapkan di router");
          done?.(res);
        }) }, del ? "Hapus di router" : command ? "Jalankan di router" : "Terapkan di router");
      return [
        prev.warnings.map(w => el("p", { class: "note warn" }, el("b", {}, "Berisiko. "), w)),
        el("p", {}, "Perintah yang setara di terminal RouterOS:"), el("pre", {}, prev.cli),
        risky && el("label", { class: "check" }, el("input", { type: "checkbox", onchange: e => { go.disabled = !e.target.checked; } }), "Saya paham risikonya dan punya jalur lain ke router"),
        err, el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), go)];
    }, { wide: true });
  });
}

function editor(rid, menu, title, item, build, done) {
  modal(title, close => {
    const box = el("div"), go = el("button", { class: "primary" }, "Tinjau perubahan"), f = build(item || {});
    return el("form", { onsubmit: e => {
      e.preventDefault();
      const now = f.read(), fields = {};
      // Saat mengubah, hanya kirim yang memang berbeda.
      for (const [k, v] of Object.entries(now)) if (item ? String(v) !== String(f.was[k] ?? "") : v !== "") fields[k] = v;
      if (item && !Object.keys(fields).length) return close();
      confirmChange(go, rid, menu, { action: item ? "set" : "add", id: item?.[".id"], fields }, title, () => { close(); done(); }, box);
    } }, f.body, box, el("div", { class: "row end" }, el("button", { type: "button", onclick: close }, "Batal"), go));
  });
}

function itemTab(rid, getRouter, o) {
  const tbody = el("tbody"), info = el("p", { class: "muted" }, "Memuat…"), err = el("div");
  let rows = [], q = "", filter = "all";
  const load = async () => {
    try {
      const d = await api("GET", `/routers/${rid}/${o.menu}`);
      rows = d.rows;
      err.replaceChildren(...(d.note ? [el("p", { class: "note" }, d.note)] : []));
      draw();
    } catch (e) {
      setText(info, "Daftar tidak bisa dibaca");
      err.replaceChildren(el("p", { class: "note bad" }, e.message, " ", el("button", { class: "link", type: "button", onclick: load }, "Coba lagi")));
    }
  };
  const draw = () => {
    const list = rows.filter(r => (filter === "all" || !yes(r.dynamic)) && JSON.stringify(Object.values(r)).toLowerCase().includes(q));
    setText(info, `${list.length} dari ${rows.length} ${o.noun}`);
    tbody.replaceChildren(...list.slice(0, 2000).map(r => {
      const dyn = yes(r.dynamic), off = yes(r.disabled), act = (c, t) => el("button", { class: "link", type: "button", onclick: e => c(e.currentTarget) }, t);
      return el("tr", { class: off ? "off" : "" }, o.cells(r), el("td", { class: "acts" }, dyn ? el("span", { class: "muted" }, "Otomatis") : [
        act(() => editor(rid, o.menu, `Ubah ${o.noun}`, r, i => o.form(i, getRouter()), load), "Ubah"),
        act(b => confirmChange(b, rid, o.menu, { action: "set", id: r[".id"], fields: { disabled: !off } }, `${off ? "Aktifkan" : "Nonaktifkan"} ${o.name(r)}?`, load), off ? "Aktifkan" : "Nonaktifkan"),
        act(b => confirmChange(b, rid, o.menu, { action: "delete", id: r[".id"] }, `Hapus ${o.name(r)}?`, load), "Hapus")]));
    }));
    if (!list.length) tbody.append(el("tr", {}, el("td", { class: "empty", colspan: o.heads.length + 1 }, "Tidak ada yang cocok.")));
  };
  load();
  return { root: el("section", { class: "panel" },
    el("div", { class: "panel-head" }, info, el("div", { class: "row" },
      el("input", { type: "search", placeholder: "Cari", "aria-label": `Cari ${o.noun}`, oninput: e => { q = e.target.value.toLowerCase(); draw(); } }),
      el("label", { class: "check" }, el("input", { type: "checkbox", onchange: e => { filter = e.target.checked ? "own" : "all"; draw(); } }), "Sembunyikan yang otomatis"),
      el("button", { type: "button", onclick: e => busy(e.currentTarget, null, load) }, "Muat ulang"),
      el("button", { class: "primary", type: "button", onclick: () => editor(rid, o.menu, `Tambah ${o.noun}`, null, i => o.form(i, getRouter()), load) }, `Tambah ${o.noun}`))),
    err, el("div", { class: "scroll" }, el("table", { class: "grid" }, el("thead", {}, el("tr", {}, o.heads.map(h => el("th", {}, h)), el("th", {}, el("span", { class: "sr" }, "Tindakan")))), tbody))) };
}

const state = (r, on, offText) => {
  const [s, t] = yes(r.disabled) ? ["disabled", "Dinonaktifkan"] : on ? ["link", "Aktif"] : ["nolink", offText];
  return el("td", {}, el("i", { class: "pl", "data-state": s }), t);
};

export const addressTab = (rid, getRouter) => itemTab(rid, getRouter, {
  menu: "address", noun: "IP address", name: r => r.address, heads: ["Alamat", "Network", "Interface", "Status", "Catatan"],
  cells: r => [el("td", { class: "mono strong" }, r.address), el("td", { class: "mono" }, r.network), el("td", {}, r.interface), state(r, !yes(r.invalid), "Tidak sah"), el("td", {}, r.comment || "")],
  form(i, r) {
    const a = el("input", { value: i.address || "", required: true, placeholder: "192.168.10.1/24", class: "mono", spellcheck: "false" });
    const f = el("select", { required: true }, el("option", { value: "" }, "Pilih interface"), r.ports.map(p => el("option", { value: p.name }, p.name + (p.comment ? ` (${p.comment})` : ""))));
    f.value = i.interface || "";
    const c = el("input", { value: i.comment || "", maxlength: 200 });
    const hint = el("small");
    const explain = () => setText(hint, describe(a.value));
    a.addEventListener("input", explain);
    explain();
    const box = field("Alamat IP dan prefix", a);
    box.append(hint);
    return { body: [box, field("Interface", f), field("Catatan", c, "Opsional.")], was: { address: i.address, interface: i.interface, comment: i.comment }, read: () => ({ address: a.value.trim(), interface: f.value, comment: c.value.trim() }) };
  },
});

// Membantu menangkap salah ketik prefix sebelum dikirim.
function describe(text) {
  const m = /^(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})\/(\d{1,2})$/.exec(text.trim());
  if (!m || m.slice(1, 5).some(x => +x > 255) || +m[5] > 32) return "Format: alamat/prefix, misalnya 192.168.10.1/24.";
  const ip = m.slice(1, 5).reduce((a, b) => a * 256 + +b, 0), size = 2 ** (32 - m[5]), net = Math.floor(ip / size) * size;
  const s = n => [24, 16, 8, 0].map(b => Math.floor(n / 2 ** b) % 256).join(".");
  return size < 4 ? `Network ${s(net)}/${m[5]}.` : `Network ${s(net)}/${m[5]}, host ${s(net + 1)} sampai ${s(net + size - 2)} (${(size - 2).toLocaleString("id-ID")} alamat).`;
}

const origin = r => ["connect", "dhcp", "ospf", "bgp"].find(k => yes(r[k])) || (yes(r.dynamic) ? "dinamis" : "statis");

export const routeTab = (rid, getRouter) => itemTab(rid, getRouter, {
  menu: "route", noun: "route", name: r => `route ${r["dst-address"]}`, heads: ["Tujuan", "Gateway", "Lewat", "Distance", "Asal", "Status", "Catatan"],
  cells: r => [el("td", { class: "mono strong" }, r["dst-address"] === "0.0.0.0/0" ? "0.0.0.0/0 (default)" : r["dst-address"]), el("td", { class: "mono" }, r.gateway || "–"),
    el("td", {}, (r["immediate-gw"] || "").split("%").pop() || "–"), el("td", {}, r.distance || "–"), el("td", {}, origin(r)), state(r, yes(r.active), "Tidak dipakai"), el("td", {}, r.comment || "")],
  form(i, r) {
    const inp = (v, o = {}) => el("input", { value: v || "", spellcheck: "false", ...o });
    const d = inp(i["dst-address"], { required: true, class: "mono", placeholder: "10.20.0.0/24" }), g = inp(i.gateway, { required: true, class: "mono", placeholder: "192.168.10.2", list: "gw" });
    const n = inp(i.distance, { type: "number", min: 1, max: 255, placeholder: "1" }), c = inp(i.comment, { maxlength: 200 });
    const k = el("select", {}, [["none", "Tidak dicek"], ["ping", "Ping"], ["arp", "ARP"]].map(([v, t]) => el("option", { value: v }, t)));
    k.value = i["check-gateway"] || "none";
    return {
      body: [field("Jaringan tujuan", d, "Isi 0.0.0.0/0 untuk default route."), field("Gateway", g, "Alamat IP router berikutnya, atau nama interface untuk PPPoE dan tunnel."),
        el("datalist", { id: "gw" }, r.ports.filter(p => p.kind === "logical").map(p => el("option", { value: p.name }))),
        el("div", { class: "cols" }, field("Distance", n, "Angka kecil diutamakan."), field("Cek gateway", k, "Route dimatikan bila gateway tidak menjawab.")), field("Catatan", c, "Opsional.")],
      was: { "dst-address": i["dst-address"], gateway: i.gateway, distance: i.distance, "check-gateway": i["check-gateway"] || "none", comment: i.comment },
      read: () => ({ "dst-address": d.value.trim(), gateway: g.value.trim(), distance: n.value, "check-gateway": k.value, comment: c.value.trim() }),
    };
  },
});
