"""Mencari MikroTik di jaringan: MNDP dari komputer ini dan tabel neighbor router yang sudah terdaftar.

MNDP adalah protokol yang dipakai tab Neighbors di WinBox. Permintaannya empat byte nol ke broadcast UDP 5678, dan
setiap MikroTik yang discovery-nya aktif menjawab dengan paket TLV. Isinya tidak terautentikasi, jadi dianggap data
asing: dibersihkan, dibatasi panjangnya, dan tidak pernah dipakai untuk mengirim password secara otomatis.
"""
import ipaddress
import select
import socket
import struct
import threading
import time
from concurrent.futures import ThreadPoolExecutor

PORT = 5678
SECONDS = 5
MAX_FOUND = 500
SERVICES = {443: "www-ssl", 8729: "api-ssl", 80: "www", 8728: "api"}
_FIELDS = {5: "identity", 7: "version", 8: "platform", 12: "board", 16: "iface"}
_scan = threading.Lock()


def _clean(v, limit=100):
    return "".join(c for c in v if c.isprintable())[:limit].strip()


def usable_ip(v):
    """Alamat IPv4 yang bisa dipakai untuk mendaftarkan router, atau ''."""
    try:
        ip = ipaddress.IPv4Address(v)
    except ValueError:
        return ""
    return "" if ip.is_unspecified or ip.is_multicast or ip.is_loopback or ip == ipaddress.IPv4Address("255.255.255.255") else str(ip)


def parse(data, source=""):
    """Satu paket MNDP menjadi dict, atau None bila bukan jawaban router."""
    out, pos = {"ip": "", "mac": "", **dict.fromkeys(_FIELDS.values(), "")}, 4
    while pos + 4 <= len(data):
        kind, size = struct.unpack_from(">HH", data, pos)
        value = data[pos + 4:pos + 4 + size]
        pos += 4 + size
        if len(value) < size:
            break
        if kind == 1 and size == 6:
            out["mac"] = ":".join(f"{b:02X}" for b in value)
        elif kind == 17 and size == 4:
            out["ip"] = usable_ip(socket.inet_ntoa(value))
        elif kind in _FIELDS:
            out[_FIELDS[kind]] = _clean(value.decode("utf-8", "replace"))
    if not out["mac"]:
        return None
    out["ip"] = out["ip"] or usable_ip(source)
    return out


def local_ips():
    try:
        found = {i[4][0] for i in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        found = set()
    return sorted(ip for ip in found if usable_ip(ip))


def listen(seconds=SECONDS, port=PORT, ips=None, target="255.255.255.255"):
    """Mengembalikan (daftar jawaban, jumlah jaringan yang berhasil dicari)."""
    socks = []
    # Satu socket per alamat, karena broadcast Windows hanya keluar dari satu kartu jaringan.
    for ip in local_ips() if ips is None else ips:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)      # WinBox mungkin memakai port yang sama
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, port))
            s.setblocking(False)
            s.sendto(bytes(4), (target, port))
            socks.append(s)
        except OSError:
            s.close()
    found, networks, start, again = {}, len(socks), time.monotonic(), True
    try:
        while socks and (left := start + seconds - time.monotonic()) > 0 and len(found) < MAX_FOUND:
            if again and left < seconds * 0.6:
                again = False
                for s in socks:
                    try:
                        s.sendto(bytes(4), (target, port))
                    except OSError:
                        pass
            for s in select.select(socks, [], [], min(left, 0.3))[0]:
                try:
                    data, addr = s.recvfrom(4096)
                except OSError:
                    continue
                r = parse(data, addr[0])
                if r:
                    old = found.get(r["mac"], {})
                    found[r["mac"]] = {k: v or old.get(k, "") for k, v in r.items()}
    finally:
        for s in socks:
            s.close()
    return list(found.values()), networks


def from_neighbors(watches):
    out = []
    for w in watches:
        with w.lock:
            rows = list(w.neighbors) if w.status == "up" else []
        for n in rows:
            if n.get("platform") == "MikroTik":
                out.append({"ip": usable_ip(n.get("address", "")), "mac": n.get("mac-address", "").upper(),
                            "iface": _clean(n.get("interface-name", "")), "via": w.row["name"],
                            **{k: _clean(n.get(k, "")) for k in ("identity", "version", "platform", "board")}})
    return out


def _open_services(ip):
    out = []
    for port, name in SERVICES.items():
        try:
            socket.create_connection((ip, port), timeout=0.8).close()
            out.append(name)
        except OSError:
            pass
    return out


def search(watches, mndp=listen, probe=_open_services):
    with _scan:         # dua pencarian bersamaan akan berebut jawaban
        direct, networks = mndp()
    merged = {}
    for r in [{**r, "via": ""} for r in direct] + from_neighbors(watches):
        # Router yang sama bisa terlihat lewat beberapa port, dengan MAC berbeda.
        key = next((k for k, m in merged.items() if (r["mac"] and r["mac"] == m["mac"])
                    or (r["ip"] and (r["ip"], r["identity"]) == (m["ip"], m["identity"]))), None)
        if key is None:
            merged[len(merged)] = {**r, "via": [r["via"]], "macs": {r["mac"]}}
            continue
        m = merged[key]
        m["macs"].add(r["mac"])
        if r["via"] not in m["via"]:
            m["via"].append(r["via"])
        for k in ("ip", "identity", "version", "board"):
            m[k] = m[k] or r[k]

    macs, hosts, addresses = {}, {}, {}
    for w in watches:
        hosts[w.row["host"]] = w.id
        with w.lock:
            for p in w.ifaces.values():
                if p["mac"]:
                    macs[p["mac"]] = w.id
            for a in w.addresses:
                addresses[a.get("address", "").split("/")[0]] = w.id
    rows = list(merged.values())[:MAX_FOUND]
    for r in rows:
        seen = r.pop("macs") - {""}
        # IP yang sama bisa dipakai di lokasi berbeda, jadi daftar alamat hanya dipercaya bila MAC tidak diketahui.
        r["router"] = next((macs[m] for m in seen if m in macs), None) or hosts.get(r["ip"] or None) \
            or (None if seen else addresses.get(r["ip"] or None))
        r["v6"] = r["version"].startswith("6.")
        r["services"] = []
    # Router terdaftar cukup tampil sekali walau terlihat dari banyak port.
    once, names = {}, {w.id: w.row["name"] for w in watches}
    for r in rows:
        first = once.setdefault(r["router"] or id(r), r)
        if first is not r:
            first["via"] += [v for v in r["via"] if v not in first["via"]]
            first["ip"] = first["ip"] or r["ip"]
        r["identity"] = names.get(r["router"], r["identity"])
    rows = list(once.values())
    fresh = [r for r in rows if r["ip"] and not r["router"]]
    if fresh:
        with ThreadPoolExecutor(32) as pool:
            for r, services in zip(fresh, pool.map(lambda r: probe(r["ip"]), fresh)):
                r["services"] = services
    rows.sort(key=lambda r: (bool(r["router"]), not r["ip"], r["identity"].lower(), r["mac"]))
    return {"found": rows, "networks": networks}
