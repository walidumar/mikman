// Cari router: daftar MikroTik yang terlihat dari komputer ini dan dari router yang sudah terdaftar.
import { el, api, modal, busy, toast } from "./ui.js";
import { routerForm } from "./routerform.js";

// Protokol terenkripsi yang cocok dengan versinya; pilihan tanpa enkripsi tidak pernah dipilihkan.
const linkFor = r => r.v6 || (!r.services.includes("www-ssl") && r.services.includes("api-ssl")) ? "api-tls" : "rest-tls";

export function discoverRouters({ routers, refresh, open, manual }) {
  let added = 0;
  const d = modal("Cari router", close => {
    const out = el("div"), again = el("button", { type: "button" }, "Cari lagi");
    const add = r => modal(`Tambah ${r.identity || r.ip}`, shut => [
      !r.services.some(s => s === "www-ssl" || s === "api-ssl") && el("p", { class: "note warn" }, r.services.length ? "Router terjangkau, tetapi layanan terenkripsinya belum aktif. " : "Layanan API atau REST belum terjangkau dari komputer ini. ", "Buat skrip di bawah lalu jalankan di router. Bila tetap gagal, periksa firewall router."),
      routerForm(null, async () => { shut(); added++; r.added = true; await refresh(); toast("Router ditambahkan"); draw(); }, { host: r.ip, name: r.identity.slice(0, 60), link: linkFor(r) }),
    ], { wide: true });
    let data = null;
    const action = r => r.router ? el("button", { class: "link", type: "button", onclick: () => { close(); open(r.router); } }, "Sudah terdaftar")
      : r.added ? el("span", { class: "muted" }, "Baru ditambahkan")
      : r.ip ? el("button", { class: "primary", type: "button", onclick: () => add(r) }, "Tambahkan")
      : el("span", { class: "muted" }, "Belum punya IP");
    const via = r => r.via.map(v => v || "Komputer ini").join(", ");
    function draw() {
      const list = data.found, fresh = list.filter(r => !r.router && !r.added).length;
      const help = el("details", { class: "box", open: !list.length }, el("summary", {}, "Router yang dicari tidak muncul?"), el("ul", {},
        el("li", {}, "Pencarian dari komputer hanya menjangkau jaringan yang sama. Router di jaringan lain muncul setelah router di jalurnya didaftarkan."),
        el("li", {}, "Windows Firewall mungkin memblokir jawabannya. Izinkan Python atau Ruang Router untuk jaringan ini."),
        el("li", {}, "Di router, neighbor discovery harus aktif pada port yang menghadap ke sini: /ip neighbor discovery-settings."),
        el("li", {}, "Router bertanda \"Belum punya IP\" perlu diberi alamat dulu lewat WinBox."),
        el("li", {}, "Alamatnya selalu bisa diisi sendiri. ", el("button", { class: "link", type: "button", onclick: () => { close(); manual(); } }, "Tambah router manual"))));
      out.replaceChildren(el("p", { class: "muted", role: "status" }, !list.length ? "Tidak ada MikroTik yang menjawab." : `${list.length} MikroTik ditemukan, ${fresh} belum terdaftar.`, data.networks ? "" : " Pencarian dari komputer ini gagal karena port UDP 5678 tidak bisa dipakai atau tidak ada jaringan."),
        ...(list.length ? [el("div", { class: "scroll" }, el("table", { class: "grid found" }, el("thead", {}, el("tr", {}, ["Nama", "Alamat IP", "Model", "RouterOS", "MAC address", "Terlihat dari", ""].map(t => el("th", {}, t)))),
          el("tbody", {}, list.map(r => el("tr", {}, el("td", { class: "strong" }, r.identity || "–"), el("td", { class: "mono" }, r.ip || "–"), el("td", {}, r.board || "–"), el("td", {}, r.version || "–"), el("td", { class: "mono" }, r.mac || "–"), el("td", {}, via(r)), el("td", {}, action(r)))))))] : []), help);
    }
    const scan = () => busy(again, out, async () => {
      out.replaceChildren(el("p", { class: "empty", role: "status" }, "Mencari MikroTik, sekitar 5 detik…"));
      data = await api("POST", "/discover", {});
      draw();
    });
    again.onclick = scan;
    setTimeout(scan);
    return [el("div", { class: "panel-head" }, el("p", {}, "Mencari di jaringan komputer ini", routers.length > 0 && " dan di tabel neighbor router yang sudah terdaftar", "."), again), out];
  }, { wide: true });
  d.classList.add("xwide");
  d.addEventListener("close", () => { if (added) refresh(); });
}
