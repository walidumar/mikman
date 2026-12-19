// Formulir router: data koneksi, skrip persiapan RouterOS, tes koneksi, simpan.
import { el, api, field, busy, toast } from "./ui.js";

const isIp = h => /^\d{1,3}(\.\d{1,3}){3}$/.test(h);

// Kunci pilihan: protokol dan TLS sekaligus.
const LINKS = {
  "rest-tls": { label: "REST lewat HTTPS (v7)", service: "www-ssl", port: 443 },
  "api-tls": { label: "API lewat TLS (v6 atau v7)", service: "api-ssl", port: 8729 },
  "rest": { label: "REST lewat HTTP (v7), tidak terenkripsi", service: "www", port: 80 },
  "api": { label: "API biasa (v6 atau v7), tidak terenkripsi", service: "api", port: 8728 },
};

// Policy per tingkat akses. Login interaktif (winbox, ssh, telnet, local, web) sengaja tidak diberikan.
const LEVELS = {
  read: "read,api",
  write: "read,write,test,api",
  full: "read,write,policy,test,reboot,ftp,sensitive,password,sniff,api",
};
const policyOf = (level, link) => LEVELS[level] + (link.startsWith("rest") ? ",rest-api" : "");

function setupScript({ host, user, password, level, link, port, source }) {
  const tls = link.endsWith("-tls"), service = LINKS[link].service;
  const lines = [
    `/user group add name=${user} policy=${policyOf(level, link)}`,
    `/user add name=${user} group=${user} password="${password}"${source ? ` address=${source}/32` : ""}`,
  ];
  if (tls) lines.push(
    "/certificate add name=nms-ca common-name=nms-ca days-valid=3650 key-usage=key-cert-sign,crl-sign",
    "/certificate sign nms-ca", ":delay 3s",
    `/certificate add name=nms-web common-name=${host} subject-alt-name=${isIp(host) ? "IP" : "DNS"}:${host} days-valid=3650 key-usage=digital-signature,key-encipherment,tls-server`,
    "/certificate sign nms-web ca=nms-ca", ":delay 3s",
    `/ip service set ${service} certificate=nms-web port=${port} disabled=no`);
  else lines.push(`/ip service set ${service} port=${port} disabled=no`);
  return lines.join("\n");
}

function randomPassword() {
  const abc = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
  return Array.from(crypto.getRandomValues(new Uint32Array(24)), n => abc[n % abc.length]).join("");
}

// `preset` mengisi alamat, nama, dan protokol dari hasil Cari router.
export function routerForm(old, done, preset = {}) {
  const inp = (v, o = {}) => el("input", { value: v ?? "", spellcheck: "false", autocomplete: "off", ...o });
  const f = {
    name: inp(old?.name ?? preset.name, { required: true, maxlength: 60, placeholder: "CORE-PUSAT" }), site: inp(old?.site, { maxlength: 60, placeholder: "Ruang server" }),
    host: inp(old?.host ?? preset.host, { required: true, class: "mono", placeholder: "192.168.88.1" }), port: inp(old?.port ?? LINKS[preset.link || "rest-tls"].port, { type: "number", min: 1, max: 65535, required: true }),
    link: el("select", {}, Object.entries(LINKS).map(([k, l]) => el("option", { value: k }, l.label))),
    username: inp(old?.username ?? "nms", { required: true, pattern: "[A-Za-z0-9_.\\-]+", title: "Huruf, angka, titik, garis bawah, atau strip" }),
    password: inp("", { type: "password", autocomplete: "new-password", required: !old, placeholder: old ? "Tidak diubah" : "" }),
    wan: inp(old?.wan_setting, { placeholder: "Otomatis dari default route" }),
    in_total: el("select", {}, [["auto", "Otomatis (hanya yang langsung ke internet)"], ["yes", "Selalu dihitung"], ["no", "Tidak dihitung"]].map(([v, t]) => el("option", { value: v }, t))),
  };
  f.link.value = old ? old.proto + (old.tls ? "-tls" : "") : preset.link || "rest-tls";
  f.in_total.value = old?.in_total ?? "auto";
  let fingerprint = old?.fingerprint ?? "";
  const result = el("div"), err = el("div"), script = el("div");
  const test = el("button", { type: "button" }, "Tes koneksi"), save = el("button", { class: "primary" }, old ? "Simpan" : "Tambah router");

  f.link.addEventListener("change", () => { if (Object.values(LINKS).some(l => l.port === +f.port.value)) f.port.value = LINKS[f.link.value].port; });
  // Alamat berubah berarti router lain: sertifikatnya harus dikenali ulang.
  for (const k of ["host", "port", "link"]) f[k].addEventListener("change", () => { fingerprint = ""; result.replaceChildren(); });

  const values = () => ({ name: f.name.value, site: f.site.value, host: f.host.value.trim(), port: +f.port.value, proto: f.link.value.split("-")[0], tls: f.link.value.endsWith("-tls"), username: f.username.value.trim(),
    password: f.password.value, wan: f.wan.value.split(",").map(s => s.trim()).filter(Boolean).join(","), in_total: f.in_total.value, fingerprint });

  async function runTest() {
    const r = await api("POST", "/routers/test", { ...values(), name: f.name.value || "tes", ...(old ? { id: old.id } : {}) });
    fingerprint = r.fingerprint || "";
    if (!f.name.value) f.name.value = r.identity;
    const missing = values().wan.split(",").filter(w => w && !r.interfaces.includes(w));
    result.replaceChildren(el("div", { class: "note good" }, el("b", {}, `Terhubung ke ${r.identity}. `), `${r.board}, RouterOS ${r.version}. `,
      r.policies.length > 0 && `Hak akses: ${r.policies.join(", ")}. `,
      r.can_write === false && "User ini hanya bisa membaca, jadi konfigurasi tidak bisa diubah dari aplikasi. ",
      r.fingerprint && el("details", {}, el("summary", {}, "Sidik jari sertifikat"), el("code", {}, r.fingerprint.match(/../g).join(":")))),
    ...(r.changed ? [el("p", { class: "note warn" }, el("b", {}, "Sertifikat berbeda dari yang tersimpan. "), "Simpan hanya bila Anda memang mengganti sertifikat atau perangkatnya.")] : []),
    ...(missing.length ? [el("p", { class: "note warn" }, `Interface ${missing.join(", ")} tidak ada di router ini.`)] : []));
    return r;
  }
  test.onclick = () => form.reportValidityFor(["host", "port", "username", "password"]) && busy(test, err, runTest);

  async function makeScript(level) {
    if (old) {
      const text = `/user group set [/user get [find name=${f.username.value}] group] policy=${policyOf(level, f.link.value)}${level === "full" ? "" : ",!policy,!sensitive,!reboot,!ftp,!password,!sniff" + (level === "read" ? ",!write,!test" : "")}`;
      script.replaceChildren(el("pre", {}, text), el("small", {}, "Tempel di Terminal WinBox. Hak akses baru berlaku paling lama 10 menit kemudian. Bila user ini memakai grup bawaan (full, write, read), buat grup khusus dulu."));
      return;
    }
    if (!form.reportValidityFor(["host", "port", "username"])) return;
    if (!f.password.value) f.password.value = randomPassword();
    const v = values(), { ip } = await api("GET", "/source-ip?host=" + encodeURIComponent(v.host));
    if (/["\\$]/.test(v.password)) throw new Error("Password tidak boleh memuat tanda kutip, garis miring terbalik, atau $ agar aman ditempel di terminal.");
    const text = setupScript({ host: v.host, user: v.username, password: v.password, level, link: f.link.value, port: v.port, source: ip });
    script.replaceChildren(el("pre", {}, text), el("div", { class: "row" }, el("button", { type: "button", onclick: async () => {
      try { await navigator.clipboard.writeText(text); toast("Skrip disalin"); } catch { toast("Tidak bisa menyalin otomatis. Pilih teksnya lalu salin.", true); }
    } }, "Salin skrip")),
    el("small", {}, ip ? `User ini hanya bisa masuk dari ${ip}, alamat komputer ini. ` : "", "Skrip memuat password, jadi jangan dibagikan. Bila firewall input router ketat, izinkan juga port tadi dari alamat komputer ini."));
  }

  const form = el("form", { class: "router-form", onsubmit: e => {
    e.preventDefault();
    busy(save, err, async () => {
      const v = values();
      if (v.tls && !fingerprint) { await runTest(); v.fingerprint = fingerprint; }
      const r = old ? await api("PATCH", `/routers/${old.id}`, v) : await api("POST", "/routers", v);
      f.password.value = "";
      await done(r.id);
    });
  } },
  el("div", { class: "cols" }, field("Nama", f.name), field("Lokasi", f.site)),
  el("div", { class: "cols three" }, field("Alamat router", f.host), field("Protokol", f.link), field("Port", f.port)),
  el("small", { class: "hint" }, "RouterOS v6 hanya bisa memakai API. Untuk v7, pilih REST."),
  el("div", { class: "cols" }, field("Username di router", f.username), field("Password di router", f.password)),
  el("details", { class: "box", open: !old }, el("summary", {}, old ? "Ubah hak akses user di router" : "Router belum punya user khusus? Buat skripnya"),
    el("p", {}, old ? "Pilih tingkat akses, lalu tempel perintahnya di Terminal WinBox." : "Tempel skrip ini di Terminal WinBox. Isinya membuat grup, user dengan akses API, sertifikat, dan menyalakan layanannya."),
    el("div", { class: "row" }, el("button", { type: "button", onclick: e => busy(e.currentTarget, err, () => makeScript("read")) }, "Hanya pantau"),
      el("button", { type: "button", onclick: e => busy(e.currentTarget, err, () => makeScript("write")) }, "Pantau dan kelola"),
      el("button", { type: "button", onclick: e => busy(e.currentTarget, err, () => makeScript("full")) }, "Akses penuh")),
    el("small", { style: "display:block;margin-top:8px" }, "Akses penuh diperlukan untuk mengelola user, melihat password, backup, file, reboot, dan torch. Siapa pun yang menguasai dashboard ini lalu menguasai router."), script),
  el("details", { class: "box" }, el("summary", {}, "Cara menghitung trafik"), field("Interface WAN", f.wan, "Kosongkan untuk otomatis. Pisahkan dengan koma bila lebih dari satu."), field("Masuk hitungan total", f.in_total)),
  result, err, el("div", { class: "row end" }, test, save));
  form.reportValidityFor = keys => keys.every(k => f[k].reportValidity());
  return form;
}
