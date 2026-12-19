// Alat bantu: elemen DOM, API, format angka, tooltip, dialog.
// Semua teks dari router masuk lewat textContent, tidak pernah lewat innerHTML.

const SVG = new Set(["svg", "g", "path", "rect", "circle", "line", "text", "title", "tspan"]);

export function el(tag, props = {}, ...kids) {
  const e = SVG.has(tag) ? document.createElementNS("http://www.w3.org/2000/svg", tag) : document.createElement(tag);
  for (const [k, v] of Object.entries(props || {})) {
    if (v === null || v === undefined || v === false) continue;
    if (k.startsWith("on")) e.addEventListener(k.slice(2), v);
    else if (k === "value" || k === "checked") e[k] = v;
    else if (k === "style") e.style.cssText = v;
    else e.setAttribute(k, v === true ? "" : v);
  }
  e.append(...kids.flat(Infinity).filter(k => k !== null && k !== undefined && k !== false));
  return e;
}

// Hanya menyentuh DOM bila nilainya berubah, supaya animasi dan fokus tidak terganggu.
export const setText = (e, t) => { t = String(t); if (e.textContent !== t) e.textContent = t; };
export const setAttr = (e, k, v) => {
  if (v === null || v === false) { if (e.hasAttribute(k)) e.removeAttribute(k); }
  else if (e.getAttribute(k) !== String(v)) e.setAttribute(k, v);
};

export class ApiError extends Error {
  constructor(status, body) { super(body.error || "Permintaan gagal."); this.status = status; this.body = body; }
}

let onExpired = () => {};
export const whenExpired = fn => { onExpired = fn; };

export async function api(method, path, body) {
  let res;
  try {
    res = await fetch("/api" + path, {
      method, headers: { "Content-Type": "application/json" },
      body: body === undefined ? undefined : JSON.stringify(body),
    });
  } catch {
    throw new ApiError(0, { error: "Aplikasi tidak menjawab. Pastikan servernya masih berjalan." });
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) {
    if (res.status === 401 && path !== "/login") onExpired();
    throw new ApiError(res.status, data);
  }
  return data;
}

// -- format --------------------------------------------------------------------
const nf = (v, d) => v.toLocaleString("id-ID", { minimumFractionDigits: 0, maximumFractionDigits: d });
function scaled(v, units) {
  let i = 0;
  while (v >= 1000 && i < units.length - 1) { v /= 1000; i++; }
  return [nf(v, v < 10 && i ? 2 : v < 100 && i ? 1 : 0), units[i]];
}
export const bpsParts = v => scaled(v, ["bps", "kbps", "Mbps", "Gbps", "Tbps"]);
export const byteParts = v => scaled(v, ["B", "kB", "MB", "GB", "TB", "PB"]);
export const bps = v => v === null || v === undefined ? "–" : bpsParts(v).join(" ");
export const bytes = v => v === null || v === undefined ? "–" : byteParts(v).join(" ");
export const int = v => nf(v, 0);

export function uptime(s) {
  const m = /(?:(\d+)w)?(?:(\d+)d)?(?:(\d+)h)?(?:(\d+)m)?(?:(\d+)s)?/.exec((s || "").replace(/(\d+):(\d+):(\d+)$/, "$1h$2m$3s"));
  if (!s || !m) return "–";
  const d = (+m[1] || 0) * 7 + (+m[2] || 0);
  return d ? `${d} hari ${+m[3] || 0} jam` : +m[3] ? `${+m[3]} jam ${+m[4] || 0} mnt` : `${+m[4] || 0} mnt ${+m[5] || 0} dtk`;
}
export const clock = ts => new Date(ts * 1000).toLocaleTimeString("id-ID", { hour: "2-digit", minute: "2-digit" });
export function stamp(ts) {
  const d = new Date(ts * 1000), today = new Date().toDateString() === d.toDateString();
  return today ? d.toLocaleTimeString("id-ID") : d.toLocaleString("id-ID", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" });
}

// "1Gbps" → 1e9
export function linkSpeed(rate) {
  const m = /([\d.]+)\s*([GM])/i.exec(rate || "");
  return m ? +m[1] * (m[2].toUpperCase() === "G" ? 1e9 : 1e6) : 0;
}

// -- tooltip -------------------------------------------------------------------
const tip = document.getElementById("tip");
export function showTip(x, y, ...content) {
  tip.replaceChildren(...content.flat());
  tip.hidden = false;
  const w = tip.offsetWidth, h = tip.offsetHeight;
  tip.style.left = Math.max(8, Math.min(x + 14, innerWidth - w - 8)) + "px";
  tip.style.top = (y + 18 + h > innerHeight ? Math.max(8, y - h - 12) : y + 18) + "px";
}
export const hideTip = () => { tip.hidden = true; };
export const tipRows = (title, rows) => [
  el("strong", {}, title),
  ...rows.filter(r => r[1] !== "" && r[1] !== null && r[1] !== undefined)
    .map(([k, v, key]) => el("div", { class: "tip-row" }, el("span", {}, key && el("i", { class: "key " + key }), k), el("b", {}, v))),
];
// Tooltip untuk penunjuk dan fokus keyboard sekaligus.
export function withTip(node, content) {
  node.addEventListener("pointermove", e => showTip(e.clientX, e.clientY, content()));
  node.addEventListener("pointerleave", hideTip);
  node.addEventListener("focus", () => {
    if (!node.matches(":focus-visible")) return;
    const r = node.getBoundingClientRect();
    showTip(r.left, r.bottom - 10, content());
  });
  node.addEventListener("blur", hideTip);
  return node;
}

// -- pesan & dialog -------------------------------------------------------------
export function toast(text, bad = false) {
  const t = el("div", { class: "toast" + (bad ? " bad" : "") }, text);
  document.getElementById("toasts").append(t);
  setTimeout(() => t.remove(), bad ? 8000 : 4000);
}

export function modal(title, build, { wide = false, side = false } = {}) {
  const d = el("dialog", { class: (wide ? "wide " : "") + (side ? "side" : ""), "aria-label": title });
  const close = () => d.close();
  d.append(
    el("header", {}, el("h2", {}, title), el("button", { class: "icon", type: "button", "aria-label": "Tutup", onclick: close }, "✕")),
    el("div", { class: "modal-body" }, build(close, d)));
  // Menutup lewat latar hanya bila tekanan juga dimulai di latar, agar seleksi teks tidak menutup dialog.
  let downOnBackdrop = false;
  d.addEventListener("pointerdown", e => { downOnBackdrop = e.target === d; });
  d.addEventListener("click", e => { if (side && e.target === d && downOnBackdrop) close(); });
  d.addEventListener("close", () => { hideTip(); d.remove(); });
  document.body.append(d);
  d.showModal();
  return d;
}

export function field(label, input, hint) {
  return el("label", { class: "field" }, el("span", {}, label), input, hint && el("small", {}, hint));
}

// Menjalankan aksi tombol: mengunci tombol selama proses dan menampilkan error di `box`.
export async function busy(btn, box, fn) {
  btn.disabled = true;
  btn.setAttribute("aria-busy", "true");
  box?.replaceChildren();
  try { return await fn(); } catch (e) {
    if (!(e instanceof ApiError)) console.error(e);
    if (box) box.replaceChildren(el("p", { class: "note bad", role: "alert" }, e.message)); else toast(e.message, true);
  } finally { btn.disabled = false; btn.removeAttribute("aria-busy"); }
}
