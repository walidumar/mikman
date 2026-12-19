// Panel depan router: setiap port digambar sebagai soket dengan lampu link,
// lampu aktivitas, dan isi soket setinggi pemakaian port.
import { el, setAttr, setText, bps, bytes, linkSpeed, withTip, tipRows } from "./ui.js";

const JACK = "M2 30V10h5V5h14v5h5v20z";   // siluet RJ45
const CAGE = "M2 30V9h24v21z";            // sangkar SFP

export function portState(p, up) {
  if (!up) return ["unknown", "Tidak terpantau"];
  if (p.disabled) return ["disabled", "Dinonaktifkan"];
  return p.running ? ["link", "Tersambung"] : ["nolink", "Tidak ada link"];
}

// 0..1, skala log dari 10 kbps sampai kecepatan link, agar trafik kecil tetap terlihat.
export function portLevel(p) {
  const v = Math.max(p.rx || 0, p.tx || 0), top = linkSpeed(p.rate) || 1e9;
  return v < 1e4 ? 0 : Math.min(1, Math.log10(v / 1e4) / Math.log10(top / 1e4));
}
export function portSpeedClass(p) {
  const v = (p.rx || 0) + (p.tx || 0);
  return v < 2e4 ? "idle" : v < 2e6 ? "slow" : v < 3e7 ? "mid" : "fast";
}
const shortName = n => /^ether(\d+)$/.exec(n)?.[1] || /sfp.*?(\d+)$/.exec(n)?.[1] && "S" + /(\d+)$/.exec(n)[1] || /^(?:wifi|wlan)(\d+)$/.exec(n)?.[1] && "W" + /(\d+)$/.exec(n)[1] || n.slice(0, 6);

export const portTip = (p, up) => tipRows(p.name, [
  ["Status", portState(p, up)[1]], ["Link", p.rate], ["RX", up && p.running ? bps(p.rx) : "", "rx"],
  ["TX", up && p.running ? bps(p.tx) : "", "tx"], ["Peran", p.wan ? "WAN" : ""], ["Catatan", p.comment]]);

function socket(getRouter, name, kind, onPort) {
  const find = () => getRouter().ports.find(p => p.name === name);
  const fill = el("rect", { class: "fill", x: 2, width: 24, y: 30, height: 0 });
  const num = el("span", { class: "num" });
  const b = el("button", { class: "jack " + kind, type: "button", onclick: () => onPort(getRouter().id, name) },
    el("span", { class: "leds" }, el("i", { class: "led link" }), el("i", { class: "led act" })),
    kind === "wifi"
      ? el("svg", { viewBox: "0 0 28 32", "aria-hidden": "true" }, el("path", { class: "wave", d: "M3 15a16 16 0 0 1 22 0" }), el("path", { class: "wave", d: "M7 20a10 10 0 0 1 14 0" }), el("circle", { class: "wdot", cx: 14, cy: 26, r: 2.5 }))
      : el("svg", { viewBox: "0 0 28 32", "aria-hidden": "true" }, el("path", { class: "hole", d: kind === "sfp" ? CAGE : JACK }), fill, el("path", { class: "rim", d: kind === "sfp" ? CAGE : JACK })),
    num);
  withTip(b, () => portTip(find(), getRouter().status === "up"));
  const update = () => {
    const r = getRouter(), p = find(), up = r.status === "up";
    const [state, text] = portState(p, up);
    setAttr(b, "data-state", state);
    setAttr(b, "data-speed", state === "link" ? portSpeedClass(p) : "idle");
    setAttr(b, "data-wan", p.wan || null);
    setAttr(b, "aria-label", `${name}, ${text}${state === "link" ? `, RX ${bps(p.rx)}, TX ${bps(p.tx)}` : ""}`);
    const h = state === "link" ? Math.round(portLevel(p) * 20) : 0;
    setAttr(fill, "y", 30 - h);
    setAttr(fill, "height", h);
    setText(num, shortName(name));
  };
  return { node: b, update };
}

export function faceplate(getRouter, onPort, { title = true } = {}) {
  const body = el("div", { class: "sockets" });
  const name = el("a", { class: "tape" }), board = el("span", { class: "board" }), stat = el("span", { class: "stat" });
  const root = el("section", { class: "plate" },
    el("div", { class: "plate-id" }, title && name, board, stat), body);
  let sig = "", parts = [];
  const update = () => {
    const r = getRouter();
    if (!r) return;
    const phys = r.ports.filter(p => p.kind !== "logical");
    const next = phys.map(p => p.name + p.kind).join();
    if (next !== sig) {
      sig = next;
      const group = kind => {
        const list = phys.filter(p => p.kind === kind).map(p => socket(getRouter, p.name, kind, onPort));
        parts.push(...list);
        return list.length && el("div", { class: `bank ${kind} ${list.length > 10 ? "two" : ""}`, style: `--n:${Math.ceil(list.length / (list.length > 10 ? 2 : 1))}` }, list.map(s => s.node));
      };
      parts = [];
      body.replaceChildren(...["rj45", "sfp", "wifi"].map(group).filter(Boolean));
    }
    setText(name, r.name);
    setAttr(name, "href", `#/router/${r.id}`);
    setText(board, r.board || r.host);
    const on = phys.filter(p => p.running).length;
    setText(stat, r.status === "up" ? `${on}/${phys.length} port aktif` : r.status === "pending" ? "Menghubungi…" : "Tidak terpantau");
    setAttr(root, "data-status", r.status);
    if (!phys.length) body.replaceChildren(el("p", { class: "noports" }, r.status === "down" ? r.error : "Menunggu data port…"));
    parts.forEach(p => p.update());
  };
  return { root, update };
}

// Baris lampu kecil untuk tabel ringkasan dan topologi.
export function strip(r) {
  return el("span", { class: "strip", "aria-hidden": "true" }, r.ports.filter(p => p.kind !== "logical").map(p =>
    el("i", { "data-state": portState(p, r.status === "up")[0], "data-speed": portSpeedClass(p) })));
}

export const portRows = p => [["Tipe", p.type], ["MAC", p.mac], ["MTU", p.mtu], ["Kecepatan link", p.rate || "–"],
  ["Total RX", bytes(p.rx_bytes)], ["Total TX", bytes(p.tx_bytes)], ["Catatan", p.comment || "–"]];
