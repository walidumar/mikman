"""Perubahan konfigurasi: validasi, peringatan terkunci, pratinjau CLI, lalu kirim."""
import ipaddress
import re
import socket

from .ros import RosError, yes

ROUTE_LIMIT = 2000
MENUS = {
    "address": {"path": "/ip/address", "cli": "/ip address", "label": "IP address",
                "fields": ("address", "interface", "comment", "disabled"), "add": True},
    "route": {"path": "/ip/route", "cli": "/ip route", "label": "route",
              "fields": ("dst-address", "gateway", "distance", "check-gateway", "routing-table", "comment", "disabled"),
              "add": True},
    "interface": {"path": "/interface", "cli": "/interface", "label": "interface",
                  "fields": ("comment", "disabled"), "add": False},
}


class Invalid(Exception):
    pass


def listing(client, menu):
    note = ""
    if menu == "route":
        props = ".id,dst-address,gateway,immediate-gw,distance,check-gateway,routing-table,comment,disabled,active," \
                "dynamic,static,connect,dhcp,ospf,bgp,inactive"
        reply = client.post("/ip/route/print", {"count-only": ""})
        if isinstance(reply, list):
            reply = reply[0] if reply else {}
        count = int(reply.get("ret", 0))
        if count > ROUTE_LIMIT:
            rows = client.get_list("/ip/route", props, static="true")
            note = f"Router ini punya {count} route. Hanya route statis yang ditampilkan."
        else:
            rows = client.get_list("/ip/route", props)
    else:
        rows = client.get_list(MENUS[menu]["path"])
    return rows, note


def clean(menu, body, adding, interfaces):
    """Hanya field yang dikenal, dengan nilai yang sah."""
    if not isinstance(body, dict):
        raise Invalid("Data tidak sah.")
    unknown = set(body) - set(MENUS[menu]["fields"])
    if unknown:
        raise Invalid("Field tidak dikenal: " + ", ".join(sorted(unknown)))
    out = {}
    for k, v in body.items():
        if k == "disabled":
            out[k] = "true" if yes(v) else "false"
            continue
        v = str(v).strip()
        if len(v) > 255 or any(ord(c) < 32 for c in v):
            raise Invalid(f"Nilai {k} tidak sah.")
        out[k] = v
    if menu == "address":
        if adding and not (out.get("address") and out.get("interface")):
            raise Invalid("Alamat IP dan interface wajib diisi.")
        if "address" in out:
            out["address"] = _host_cidr(out["address"])
        if "interface" in out and out["interface"] not in interfaces:
            raise Invalid(f"Interface {out['interface']} tidak ada di router.")
    if menu == "route":
        if adding and not (out.get("dst-address") and out.get("gateway")):
            raise Invalid("Tujuan dan gateway wajib diisi.")
        if "dst-address" in out:
            try:
                out["dst-address"] = str(ipaddress.IPv4Network(out["dst-address"]))
            except ValueError:
                raise Invalid("Tujuan harus alamat jaringan IPv4, misalnya 10.10.0.0/24 atau 0.0.0.0/0.")
        if "gateway" in out:
            for g in out["gateway"].split(","):
                ip, _, iface = g.partition("%")
                if g in interfaces or (_is_ip(ip) and (not iface or iface in interfaces)):
                    continue
                raise Invalid(f"Gateway {g} bukan alamat IPv4 atau nama interface di router ini.")
        if out.get("distance", None) == "":
            del out["distance"]
        if "distance" in out and not (out["distance"].isdigit() and 1 <= int(out["distance"]) <= 255):
            raise Invalid("Distance harus 1 sampai 255.")
        if out.get("routing-table") == "":
            del out["routing-table"]
        if out.get("check-gateway", "none") not in ("none", "ping", "arp", "bfd"):
            raise Invalid("Check gateway tidak sah.")
        if adding and out.get("check-gateway") == "none":
            del out["check-gateway"]
    if adding and out.get("comment") == "":
        del out["comment"]
    if not out:
        raise Invalid("Tidak ada yang diubah.")
    return out


def _is_ip(s):
    try:
        ipaddress.IPv4Address(s)
        return True
    except ValueError:
        return False


def _host_cidr(text):
    if "/" not in text:
        raise Invalid("Sertakan prefix, misalnya 192.168.10.1/24.")
    try:
        i = ipaddress.IPv4Interface(text)
    except ValueError:
        raise Invalid(f"{text} bukan alamat IPv4 yang sah.")
    n = i.network
    if n.prefixlen < 31 and i.ip in (n.network_address, n.broadcast_address):
        what = "alamat network" if i.ip == n.network_address else "alamat broadcast"
        raise Invalid(f"{i.ip} adalah {what} dari {n}. Pakai alamat host di dalamnya.")
    return str(i)


# -- pratinjau ---------------------------------------------------------------
def quote(v):
    if re.fullmatch(r"[A-Za-z0-9_.:/,*%-]+", v):
        return v
    return '"' + v.replace("\\", "\\\\").replace('"', '\\"').replace("$", "\\$") \
        .replace("\r", "\\r").replace("\n", "\\n").replace("\t", "\\t") + '"'


def to_cli(menu, action, item, fields, v6=False):
    cli = MENUS[menu]["cli"]
    if v6 and action == "set" and fields.get("check-gateway") == "none":
        rest = {k: v for k, v in fields.items() if k != "check-gateway"}
        first = to_cli(menu, action, item, rest) + "\n" if rest else ""
        where = to_cli(menu, "delete", item, {}).split(" remove ", 1)[1]
        return f"{first}{cli} unset {where} check-gateway"
    args = " ".join(f"{k}={quote({'true': 'yes', 'false': 'no'}.get(v, v) if k == 'disabled' else v)}"
                    for k, v in fields.items())
    if action == "add":
        return f"{cli} add {args}"
    if menu == "interface":
        where = f"[find name={quote(item['name'])}]"
    elif menu == "address":
        where = f"[find address={quote(item.get('address', ''))} interface={quote(item.get('interface', ''))}]"
    else:
        where = f"[find dst-address={quote(item.get('dst-address', ''))} gateway={quote(item.get('gateway', ''))}]"
    return f"{cli} remove {where}" if action == "delete" else f"{cli} set {where} {args}"


# -- penjaga agar aplikasi tidak memutus jalannya sendiri ------------------------
def warnings(client, host, menu, action, item, fields):
    """Peringatan bila perubahan bisa memutus koneksi aplikasi ke router."""
    out, item = [], item or {}
    touches = action == "delete" or any(k != "comment" and v != _norm(item.get(k), k) for k, v in fields.items())
    if not touches:
        return out
    if menu in ("address", "interface"):
        if action == "add" or (menu == "interface" and fields.get("disabled") != "true"):
            return out
        try:
            mgmt_ip = socket.gethostbyname(host)
        except OSError:
            mgmt_ip = host
        mgmt = [a for a in client.get_list("/ip/address", "address,interface,actual-interface")
                if a["address"].split("/")[0] == mgmt_ip]
        if menu == "address":
            if item.get("address", "").split("/")[0] == mgmt_ip:
                out.append(f"{mgmt_ip} adalah alamat yang dipakai aplikasi ini untuk mengelola router. "
                           "Setelah perubahan ini, koneksi ke router bisa putus.")
            return out
        mgmt_ifaces = {a.get(k) for a in mgmt for k in ("interface", "actual-interface") if a.get(k)}
        name = item["name"]
        if name in mgmt_ifaces:
            out.append(f"{name} memegang alamat {mgmt_ip} yang dipakai aplikasi ini. Mematikannya akan memutus "
                       "koneksi ke router, dan hanya bisa dinyalakan lagi dari jalur lain.")
        else:
            try:
                ports = client.get_list("/interface/bridge/port", "interface,bridge")
            except RosError:
                ports = []
            if any(p.get("interface") == name and p.get("bridge") in mgmt_ifaces for p in ports):
                out.append(f"{name} anggota bridge yang dipakai aplikasi ini. Bila kabel ke aplikasi lewat port "
                           "ini, koneksi akan putus.")
            elif not mgmt:
                out.append("Aplikasi tidak bisa memastikan port mana yang membawa koneksinya sendiri. Pastikan "
                           f"{name} bukan jalur ke router ini.")
            else:
                out.append(f"Semua perangkat di balik {name} akan kehilangan koneksi.")
        return out

    # Route: apakah jalur balik ke aplikasi terpengaruh?
    me = client.local_ip
    if not me or ":" in me:
        return out
    me = ipaddress.ip_address(me)
    table = client.get_list("/ip/route", ".id,dst-address,active,distance")
    active = [(ipaddress.ip_network(r["dst-address"], False), r) for r in table
              if yes(r.get("active")) and "dst-address" in r and ":" not in r["dst-address"]]
    best = max((n for n, _ in active if me in n), key=lambda n: n.prefixlen, default=None)
    if item and any(n == best and r[".id"] == item.get(".id") for n, r in active):
        out.append(f"Route ini sedang dipakai router untuk menjawab aplikasi ({me}). Koneksi ke router bisa putus.")
    dst = fields.get("dst-address")
    if dst and fields.get("disabled") != "true" and (not item or dst != item.get("dst-address")):
        net = ipaddress.ip_network(dst)
        if me in net and (best is None or net.prefixlen >= best.prefixlen):
            out.append(f"Route baru ini mencakup alamat aplikasi ({me}), jadi jawaban router bisa berpindah jalur "
                       "dan koneksi putus.")
    if item and item.get("dst-address") == "0.0.0.0/0" and yes(item.get("active")):
        out.append("Ini default route yang aktif. Akses internet lewat router ini bisa terhenti.")
    return out


def _norm(v, key):
    if key == "disabled":
        return "true" if yes(v) else "false"
    return "" if v is None else str(v)


def apply(client, menu, action, item_id, fields):
    path = MENUS[menu]["path"]
    if action == "add":
        return client.request("PUT", path, fields)
    if action == "delete":
        return client.request("DELETE", f"{path}/{item_id}")
    return client.request("PATCH", f"{path}/{item_id}", fields)
