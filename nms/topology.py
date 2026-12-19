"""Menyusun topologi dari neighbor discovery, ARP, dan subnet point-to-point."""
import ipaddress

from .ros import yes


def build(watches, known):
    """`known` menyimpan link yang pernah terlihat, agar kabel putus tetap tampil sebagai link mati."""
    mac_owner, ip_owner, identity_owner = {}, {}, {}
    views = []
    for w in watches:
        with w.lock:
            views.append((w, dict(w.ifaces), list(w.addresses), list(w.arp), list(w.neighbors), list(w.wan)))
    for w, ifaces, addresses, *_ in views:
        for p in ifaces.values():
            if p["mac"] and (p["mac"] not in mac_owner or p["kind"] != "logical"):
                mac_owner[p["mac"]] = (w.id, p["name"])
        for a in addresses:
            if not yes(a.get("disabled")):
                ip_owner.setdefault(a["address"].split("/")[0], set()).add(w.id)
        if w.info.get("identity"):
            identity_owner.setdefault(w.info["identity"], set()).add(w.id)

    links, ghosts = {}, {}

    def add(a, a_if, b, b_if, via):
        """Gabungkan laporan dari kedua sisi menjadi satu link."""
        for key, l in links.items():
            for x, y, xi, yi in ((a, b, a_if, b_if), (b, a, b_if, a_if)):
                if (l["a"], l["b"]) == (x, y) and (
                        (l["a_if"] == xi and (not yi or not l["b_if"] or l["b_if"] == yi))
                        or (l["b_if"] == yi and yi and (not xi or not l["a_if"]))):
                    l["a_if"], l["b_if"] = l["a_if"] or xi, l["b_if"] or yi
                    return
        links[(a, a_if, b, b_if)] = {"a": a, "a_if": a_if, "b": b, "b_if": b_if, "via": via}

    def linked(a, b):
        return any({l["a"], l["b"]} == {a, b} for l in links.values())

    # 1. Neighbor discovery (MNDP/LLDP/CDP); entri yang lengkap lebih dulu.
    for w, ifaces, _, _, neighbors, _ in views:
        for n in sorted(neighbors, key=lambda n: not n.get("interface-name")):
            local = n.get("interface", "").split(",")[0]
            mac, ip, ident = n.get("mac-address", "").upper(), n.get("address", ""), n.get("identity", "")
            remote = n.get("interface-name", "")
            if n.get("platform") == "MikroTik":          # "bridge/ether2" -> "ether2"
                remote = remote.split("/")[-1]
            owners = ip_owner.get(ip, set())
            names = identity_owner.get(ident, set())
            if mac in mac_owner:
                peer = mac_owner[mac][0]
            elif len(owners) == 1 and owners == names:
                peer = next(iter(owners))
            else:
                peer = None
            if peer == w.id or not local:
                continue
            if peer:
                add(w.id, local, peer, remote, "neighbor")
            else:
                gid = "x:" + (mac or ident or ip)
                g = ghosts.setdefault(gid, {"id": gid, "kind": "other", "name": ident or ip or mac, "ip": ip,
                                            "mac": mac, "board": n.get("board") or n.get("platform", "")})
                g["ip"] = g["ip"] or ip
                add(w.id, local, gid, remote, "neighbor")

    # 2. ARP: MAC milik router lain yang dikelola berarti bertetangga langsung.
    for w, _, _, arp, _, _ in views:
        for a in arp:
            owner = mac_owner.get(a.get("mac-address", "").upper())
            if owner and owner[0] != w.id and not linked(w.id, owner[0]):
                add(w.id, a.get("interface", ""), owner[0], owner[1], "arp")

    # 3. Subnet kecil yang sama (/29 ke atas), misalnya tunnel dengan discovery dimatikan.
    nets = {}
    for w, _, addresses, *_ in views:
        for a in addresses:
            if yes(a.get("disabled")):
                continue
            try:
                i = ipaddress.ip_interface(a["address"])
            except ValueError:
                continue
            if 29 <= i.network.prefixlen < 32:
                nets.setdefault(i.network, []).append((w.id, a.get("interface", ""), i.ip))
    for members in nets.values():
        for i, (a, a_if, a_ip) in enumerate(members):
            for b, b_if, b_ip in members[i + 1:]:
                if a != b and a_ip != b_ip and not linked(a, b):
                    add(a, a_if, b, b_if, "subnet")

    by_id = {w.id: (w, ifaces, wan) for w, ifaces, _, _, _, wan in views}

    def port_up(rid, name):
        w, ifaces, _ = by_id[rid]
        p = ifaces.get(name)
        return w.status == "up" and (p is None or p["running"])

    # Link yang hilang tetap ditampilkan mati selama port atau router ujungnya memang mati.
    for key, l in links.items():
        known[key] = dict(l)
    for key, l in list(known.items()):
        if key in links:
            continue
        if any(r not in by_id for r in (l["a"], l["b"])):
            if l["a"] in by_id and str(l["b"]).startswith("x:") and not port_up(l["a"], l["a_if"]):
                ghosts.setdefault(l["b"], {"id": l["b"], "kind": "other", "name": l["b"][2:], "ip": "", "mac": "",
                                           "board": ""})
                links[key] = dict(l)
            else:
                del known[key]
        elif not (port_up(l["a"], l["a_if"]) and port_up(l["b"], l["b_if"])) and not linked(l["a"], l["b"]):
            links[key] = dict(l)
        else:
            del known[key]

    # Sisi WAN yang tidak menuju router terkelola berarti menuju internet.
    edge = set()
    for rid, (w, ifaces, wan) in by_id.items():
        for name in wan:
            managed = any(isinstance(l["b"], int) and ((l["a"], l["a_if"]) == (rid, name) or (l["b"], l["b_if"]) == (rid, name))
                          for l in links.values())
            if not managed:
                edge.add(rid)
                links[(rid, name, "internet", "")] = {"a": rid, "a_if": name, "b": "internet", "b_if": "", "via": "route"}

    out = []
    for l in links.values():
        (w, ifaces, _) = by_id[l["a"]]
        p = ifaces.get(l["a_if"])
        up = port_up(l["a"], l["a_if"]) and (l["b"] not in by_id or port_up(l["b"], l["b_if"]))
        # Arah dilihat dari `a`: tx = a ke b, rx = b ke a.
        out.append({**l, "up": up, "rate": p["rate"] if p else "",
                    "tx": (p or {}).get("tx") if up else None, "rx": (p or {}).get("rx") if up else None})
    nodes = [{"id": w.id, "kind": "router", "name": w.row["name"]} for w, *_ in views] + list(ghosts.values())
    if edge:
        nodes.append({"id": "internet", "kind": "internet", "name": "Internet"})
    return {"nodes": nodes, "links": out, "edge_routers": sorted(edge)}
