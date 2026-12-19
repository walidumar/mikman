"""Sepuluh router tiruan untuk demo dan pengujian: delapan v7 (REST), dua v6 (API biner).

Meniru bentuk jawaban REST API: semua nilai string, PUT=tambah, PATCH=ubah,
DELETE=hapus, dan format error {"error","message","detail"}.
"""
import base64
import ipaddress
import json
import math
import random
import socketserver
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qsl, unquote, urlsplit

from . import catalog, rosapi, simmenus

USER, PASSWORD = "nms", "demo-nms"              # akun API di router tiruan
DEMO_LOGIN = ("demo", "demo-router")             # akun dashboard untuk mode demo
VERSION, VERSION6 = "7.20.6 (stable)", "6.49.18 (long-term)"
V6 = {"LAB-TKJ", "CABANG-SELATAN"}                  # router tiruan yang hanya punya API biner
M = 1_000_000

# nama: (board, lokasi, jumlah ether, port sfp, jumlah wifi, host, beban puncak bps, tipe WAN)
MODELS = {
    "CORE-PUSAT": ("RB5009UG+S+", "Ruang Server", 8, ["sfp-sfpplus1"], 0, 6, 20 * M, "dhcp"),
    "DIST-GEDUNG-A": ("CRS326-24G-2S+", "Gedung A", 24, ["sfp-sfpplus1", "sfp-sfpplus2"], 0, 31, 60 * M, None),
    "SERVER-FARM": ("CCR2004-16G-2S+", "Ruang Server", 16, ["sfp-sfpplus1", "sfp-sfpplus2"], 0, 14, 90 * M, None),
    "LAB-TKJ": ("RB750Gr3", "Gedung A", 5, [], 0, 36, 85 * M, None),
    "PERPUSTAKAAN": ("hAP ax2", "Gedung A", 5, [], 2, 27, 40 * M, None),
    "TATA-USAHA": ("RB4011iGS+", "Gedung B", 10, ["sfp-sfpplus1"], 0, 18, 30 * M, None),
    "ASRAMA": ("RB760iGS", "Asrama", 5, ["sfp1"], 0, 64, 110 * M, None),
    "AULA": ("cAP ax", "Gedung B", 2, [], 2, 42, 55 * M, None),
    "CABANG-UTARA": ("RB4011iGS+", "Cabang Utara", 10, ["sfp-sfpplus1"], 0, 22, 45 * M, "static"),
    "CABANG-SELATAN": ("hAP ac2", "Cabang Selatan", 5, [], 2, 15, 25 * M, "pppoe"),
}
# (hulu, port hulu, hilir, port hilir)
LINKS = [
    ("CORE-PUSAT", "sfp-sfpplus1", "DIST-GEDUNG-A", "sfp-sfpplus1"),
    ("CORE-PUSAT", "ether2", "SERVER-FARM", "ether1"),
    ("CORE-PUSAT", "ether3", "ASRAMA", "ether1"),
    ("DIST-GEDUNG-A", "ether1", "LAB-TKJ", "ether1"),
    ("DIST-GEDUNG-A", "ether2", "PERPUSTAKAAN", "ether1"),
    ("DIST-GEDUNG-A", "ether3", "TATA-USAHA", "ether1"),
    ("TATA-USAHA", "ether8", "AULA", "ether1"),
]
NAMES = list(MODELS)


def s(v):
    return ("true" if v else "false") if isinstance(v, bool) else str(v)


class SimRouter:
    def __init__(self, index, name):
        self.name, self.index = name, index
        self.board, self.site, n_eth, sfp, n_wifi, self.n_hosts, self.peak, self.wan_type = MODELS[name]
        self.rng = random.Random(index * 77)
        self.lock = threading.RLock()
        self.next_id, self.down, self.boot = 1, False, time.time() - self.rng.randint(90000, 9000000)
        self.ifaces, self.addresses, self.routes, self.neighbors = {}, {}, {}, {}
        self.rate = {}
        kinds = [(f"ether{i + 1}", "ether") for i in range(n_eth)] + [(x, "ether") for x in sfp]
        kinds += [(f"wifi{i + 1}", "wifi") for i in range(n_wifi)] + [("bridge-lan", "bridge")]
        if self.wan_type == "pppoe":
            kinds.append(("pppoe-out1", "pppoe-out"))
        self.ports = {}
        for i, (n, t) in enumerate(kinds):
            self.ports[n] = self.add(self.ifaces, {
                "name": n, "default-name": n, "type": t, "running": False, "disabled": False,
                "mac-address": f"48:A9:8A:{index:02X}:{i // 256:02X}:{i % 256:02X}", "actual-mtu": "1500",
                "rx-byte": self.rng.randint(10 ** 9, 10 ** 12), "tx-byte": self.rng.randint(10 ** 9, 10 ** 12)})
            if t != "ether":
                del self.ports[n]["default-name"]
        self.uplink = None
        self.lan = []

    def add(self, table, rec):
        rec = {".id": f"*{self.next_id:X}", **rec}
        self.next_id += 1
        table[rec[".id"]] = rec
        return rec

    def add_address(self, address, iface, **extra):
        i = ipaddress.ip_interface(address)
        rec = self.add(self.addresses, {"address": address, "network": str(i.network.network_address),
                                        "interface": iface, "actual-interface": iface, "disabled": False,
                                        "dynamic": False, "invalid": False, **extra})
        self.recompute()
        return rec

    def add_route(self, dst, gw, **extra):
        rec = self.add(self.routes, {"dst-address": dst, "gateway": gw, "distance": "1", "routing-table": "main",
                                     "disabled": False, "dynamic": False, "static": True, **extra})
        self.recompute()
        return rec

    def recompute(self):
        """Route connected mengikuti address; route statis aktif bila gateway terjangkau."""
        for k in [k for k, r in self.routes.items() if r.get("connect")]:
            del self.routes[k]
        nets = []
        for a in self.addresses.values():
            if not a["disabled"] and self.ports[a["interface"]]["running"]:
                net = ipaddress.ip_interface(a["address"]).network
                nets.append((net, a["interface"]))
                self.add(self.routes, {"dst-address": str(net), "gateway": a["interface"], "distance": "0",
                                       "immediate-gw": a["interface"], "routing-table": "main", "disabled": False,
                                       "dynamic": True, "connect": True, "active": True})
        best = {}
        for r in self.routes.values():
            if r.get("connect"):
                continue
            via = None
            if r["gateway"] in self.ports:
                via = r["gateway"] if self.ports[r["gateway"]]["running"] else None
            else:
                ip = ipaddress.ip_address(r["gateway"].split("%")[0])
                via = next((f"{ip}%{i}" for n, i in nets if ip in n), None)
            r["active"] = False
            r["immediate-gw"] = via or ""
            if via and not r["disabled"]:
                b = best.get(r["dst-address"])
                if not b or int(r["distance"]) < int(b["distance"]):
                    best[r["dst-address"]] = r
        for r in best.values():
            r["active"] = True

    def demand(self, t):
        """Trafik klien lokal (unduh, unggah) yang berayun pelan ditambah riak acak."""
        i = self.index
        wave = 0.55 + 0.25 * math.sin(t / 97 + i) + 0.15 * math.sin(t / 23 + 2 * i) + self.rng.uniform(-0.05, 0.12)
        down = self.peak * max(0.03, wave)
        return down, down * (0.14 + 0.05 * math.sin(t / 61 + i))


class World:
    def __init__(self):
        self.r = {n: SimRouter(i + 1, n) for i, n in enumerate(NAMES)}
        self.parent = {c: (p, pp, cp) for p, pp, c, cp in LINKS}
        for k, (p, pp, c, cp) in enumerate(LINKS):
            a, b = self.r[p], self.r[c]
            net = f"10.255.0.{k * 4}"
            base = ipaddress.ip_address(net)
            for x in (a.ports[pp], b.ports[cp]):
                x["running"] = True
            a.ports[pp]["comment"], b.ports[cp]["comment"] = f"ke {c}", f"uplink {p}"
            b.uplink = cp
            a.add_address(f"{base + 1}/30", pp)
            b.add_address(f"{base + 2}/30", cp)
            b.add_route("0.0.0.0/0", str(base + 1), comment="default lewat " + p)
        for r in self.r.values():
            self._lan(r)
        for p, pp, c, cp in LINKS:
            a, b = self.r[p], self.r[c]
            via = next(x["address"].split("/")[0] for x in b.addresses.values() if x["interface"] == cp)
            a.add_route(f"10.{b.index}.0.0/24", via, comment=f"LAN {c}")
            for x, xp, y, yp in ((a, pp, b, cp), (b, cp, a, pp)):
                x.add(x.neighbors, {"interface": xp, "mac-address": y.ports[yp]["mac-address"], "identity": y.name,
                                    "address": next(z["address"].split("/")[0] for z in y.addresses.values()
                                                    if z["interface"] == yp),
                                    "platform": "MikroTik", "board": y.board, "version": VERSION6 if y.name in V6 else VERSION,
                                    "interface-name": yp})
        d = self.r["DIST-GEDUNG-A"]
        d.add(d.neighbors, {"interface": "ether20,bridge-lan", "mac-address": "00:1B:54:AA:10:02",
                            "identity": "SW-LANTAI-2", "address": "10.2.0.250", "platform": "Cisco",
                            "board": "WS-C2960", "interface-name": "GigabitEthernet0/1"})
        d.ports["ether20"]["running"] = True
        for r in self.r.values():
            r.recompute()
            r.menus, r.settings = simmenus.seed(r)
        self.last = time.time()
        threading.Thread(target=self._clock, daemon=True).start()

    def _lan(self, r):
        wan = None
        if r.wan_type == "dhcp":
            wan = r.uplink = "ether1"
            r.ports[wan].update(running=True, comment="ISP utama 1 Gbps")
            r.add_address("103.28.14.10/29", wan)
            r.add_route("0.0.0.0/0", "103.28.14.9", comment="ISP utama")
        elif r.wan_type == "static":
            wan = r.uplink = "ether1"
            r.ports[wan].update(running=True, comment="ISP cabang")
            r.add_address("36.94.120.66/30", wan)
            r.add_route("0.0.0.0/0", "36.94.120.65")
        elif r.wan_type == "pppoe":
            r.uplink = "pppoe-out1"
            r.ports["ether1"].update(running=True, comment="ONT")
            r.ports["pppoe-out1"].update(running=True)
            r.ports["pppoe-out1"]["actual-mtu"] = "1480"
            r.add_address("100.72.3.19/32", "pppoe-out1", dynamic=True)
            r.add_route("0.0.0.0/0", "pppoe-out1", dynamic=True, static=False)
        r.ports["bridge-lan"]["running"] = True
        r.add_address(f"10.{r.index}.0.1/24", "bridge-lan", comment="LAN")
        used = {"ether1", r.uplink} | {pp for p, pp, *_ in LINKS if p == r.name}
        free = [n for n, p in r.ports.items() if p["type"] in ("ether", "wifi") and n not in used]
        for n in free:
            if r.ports[n]["type"] == "wifi" or r.rng.random() < 0.62:
                r.ports[n]["running"] = True
                r.lan.append(n)
        if not r.lan and free:
            r.ports[free[0]]["running"] = True
            r.lan.append(free[0])
        off = [n for n in free if not r.ports[n]["running"]]
        if len(off) > 2:
            r.ports[off[-1]].update(disabled=True, comment="cadangan")
        r.recompute()

    def _clock(self):
        while True:
            time.sleep(1)
            self.tick()

    def alive(self, name):
        r = self.r[name]
        return not r.down

    def tick(self):
        now = time.time()
        dt, self.last = now - self.last, now
        through = {n: [0.0, 0.0] for n in self.r}     # trafik lewat uplink tiap router
        flows = {n: {} for n in self.r}               # iface -> (rx, tx) bps
        for name in reversed(self._order()):
            r = self.r[name]
            if r.down:
                continue
            down, up = r.demand(now)
            lan = [p for p in r.lan if r.ports[p]["running"] and not r.ports[p]["disabled"]]
            if not lan:
                down = up = 0
            weights = [1 + (hash((name, p)) % 7) for p in lan]
            for p, w in zip(lan, weights):
                flows[name][p] = (up * w / sum(weights), down * w / sum(weights))
            flows[name]["bridge-lan"] = (up, down)
            through[name][0] += down
            through[name][1] += up
            upl = r.ports.get(r.uplink)
            if upl is None or upl["disabled"] or not upl["running"]:
                through[name] = [0, 0]
            rx, tx = through[name]
            flows[name][r.uplink] = (rx, tx)
            if r.uplink == "pppoe-out1":
                flows[name]["ether1"] = (rx * 1.02, tx * 1.02)
            if name in self.parent:
                p, pp, _ = self.parent[name]
                port = self.r[p].ports[pp]
                if self.r[p].down or port["disabled"]:
                    flows[name][r.uplink] = (0, 0)
                else:
                    flows[p][pp] = (tx, rx)
                    through[p][0] += rx
                    through[p][1] += tx
        for name, r in self.r.items():
            with r.lock:
                self._carrier(r)
                for p, rec in r.ports.items():
                    rx, tx = flows[name].get(p, (0, 0))
                    if rec["running"]:
                        rec["rx-byte"] += int(rx * dt / 8) + r.rng.randint(0, 400)
                        rec["tx-byte"] += int(tx * dt / 8) + r.rng.randint(0, 400)

    def _order(self):
        depth = lambda n: 0 if n not in self.parent else 1 + depth(self.parent[n][0])
        return sorted(self.r, key=depth)

    def _carrier(self, r):
        """Port mati di satu ujung membuat ujung lain kehilangan link."""
        changed = False
        for p, pp, c, cp in LINKS:
            for (me, mine), (other, theirs) in (((p, pp), (c, cp)), ((c, cp), (p, pp))):
                if me != r.name:
                    continue
                o = self.r[other]
                up = not o.down and not o.ports[theirs]["disabled"] and not r.ports[mine]["disabled"]
                if r.ports[mine]["running"] != up:
                    r.ports[mine]["running"], changed = up, True
        if changed:
            r.recompute()

    def neighbors(self, r):
        return [n for n in r.neighbors.values() if r.ports[n["interface"].split(",")[0]]["running"]]

    def arp(self, r):
        out = []
        for i in range(r.n_hosts):
            out.append({".id": f"*A{i:X}", "address": f"10.{r.index}.0.{i + 10}", "interface": "bridge-lan",
                        "mac-address": f"D8:3A:DD:{r.index:02X}:00:{i:02X}", "complete": True, "dynamic": True})
        for n in self.neighbors(r):
            if n["identity"] in self.r:
                out.append({".id": "*B" + n[".id"][1:], "address": n["address"], "interface": n["interface"],
                            "mac-address": n["mac-address"], "complete": True, "dynamic": True})
        return out

    def leases(self, r):
        kinds = ["Laptop", "Android", "iPhone", "PC-Siswa", "Printer", "CCTV", "SmartTV", "Desktop"]
        return [{".id": f"*C{i:X}", "address": f"10.{r.index}.0.{i + 10}", "status": "bound", "dynamic": True,
                 "mac-address": f"D8:3A:DD:{r.index:02X}:00:{i:02X}",
                 "host-name": f"{kinds[(i * 5 + r.index) % 8]}-{i + 1:02d}"}
                for i in range(int(r.n_hosts * 0.8))]


class SimError(Exception):
    def __init__(self, status, message, detail=None):
        self.status, self.payload = status, {"error": status, "message": message}
        if detail:
            self.payload["detail"] = detail


def bad(detail):
    return SimError(400, "Bad Request", detail)


class Core:
    """Menu router tiruan, dipakai bersama oleh server REST (v7) dan API biner (v6)."""

    def __init__(self, world, r):
        self.world, self.r, self.v6 = world, r, r.name in V6

    @staticmethod
    def show(rec, props=None):
        rec = {k: s(v) for k, v in rec.items()}
        return {k: v for k, v in rec.items() if not props or k in props or k == ".id"}

    def serve(self, method, path, query, body):
        r, world = self.r, self.world
        path = path.removeprefix("/rest")
        props = [p for p in str(query.pop(".proplist", body.pop(".proplist", ""))).split(",") if p]
        tables = {"/interface": r.ifaces, "/ip/address": r.addresses, "/ip/route": r.routes}
        base, _, last = path.rpartition("/")
        if method == "POST" and last == "print":
            if "count-only" in body:
                data = self.serve("GET", path[:-6], {}, {})[1]
                return 200, {"ret": str(len(data) if isinstance(data, list) else 1)}
            match = dict(w.partition("=")[::2] for w in body.get(".query", []))
            return self.serve("GET", path[:-6], {**match, ".proplist": ",".join(props)}, {})
        if method == "POST" and base in tables and last in ("add", "set", "remove", "unset"):
            if last == "add":
                return 200, [{"ret": self.put(base, body)[".id"]}]
            ids = str(body.pop(".id", body.pop("numbers", ""))).split(",")
            for i in ids:
                if i not in tables[base]:
                    raise bad("no such item")
                if last == "unset":
                    tables[base][i].pop(body["value-name"], None)
                else:
                    self.serve("DELETE" if last == "remove" else "PATCH", f"{base}/{i}", {}, dict(body))
            return 200, []
        if method == "POST":
            if path == "/interface/ethernet/monitor":
                out = []
                for n in body["numbers"].split(","):
                    up = r.ports[n]["running"]
                    speed = "10Gbps" if "sfpplus" in n else "1Gbps"
                    if r.ports[n]["type"] == "ether" and int(r.ports[n][".id"][1:], 16) % 7 == 0 and "sfp" not in n:
                        speed = "100Mbps"
                    out.append({"name": n, "status": "link-ok" if up else "no-link", **({"rate": speed} if up else {})})
                return 200, out
            data = simmenus.run(self, path, body, bad)
            if data is None:
                raise bad(f"no such command ({last})")
            return 200, data
        if method == "GET":
            single = {
                "/system/identity": {"name": r.name, **r.settings.get("/system/identity", {})},
                **{k: v for k, v in r.settings.items() if k != "/system/identity"},
                "/system/resource": self.resource(),
            }.get(path)
            if single:
                return 200, self.show(single, props)
            rows = {
                "/ip/arp": lambda: world.arp(r), "/ip/dhcp-server/lease": lambda: world.leases(r),
                "/ip/neighbor": lambda: world.neighbors(r),
                "/interface/bridge/port": lambda: [{".id": f"*{i:X}", "interface": p, "bridge": "bridge-lan"}
                                                   for i, p in enumerate(r.lan)],
            }.get(path)
            if path in tables:
                rows = lambda: list(tables[path].values())
            elif path == "/file":
                rows = lambda: [simmenus.show_file(f, self.v6) for f in r.menus[path].values()]
            elif path in r.menus or (not rows and path in catalog.MENUS):
                rows = lambda: list(r.menus.get(path, {}).values())
            elif base in r.menus and last in r.menus[base]:
                return 200, self.show(r.menus[base][last], props)
            if rows:
                data = [x for x in rows() if all(s(x.get(k, "")) == v for k, v in query.items())]
                return 200, [self.show(x, props) for x in data]
            if base in tables:
                if last not in tables[base]:
                    raise SimError(404, "Not Found")
                return 200, self.show(tables[base][last], props)
            raise bad(f"no such command or directory ({last})")
        if method == "PUT" and path in ("/ip/address", "/ip/route"):
            return 201, self.show(self.put(path, body))
        if base in tables and last in tables[base]:
            rec = tables[base][last]
            if base != "/interface" and rec.get("dynamic"):
                raise bad("failure: can not change dynamic item")
            if method == "DELETE":
                if base == "/interface":
                    raise bad("missing or invalid resource identifier")
                del tables[base][last]
                r.recompute()
                return 204, None
            self.patch(base, rec, body)
            return 200, self.show(rec)
        raise SimError(404, "Not Found") if base in tables else bad("no such command or directory")

    def put(self, path, b):
        r = self.r
        extra = {"comment": b["comment"]} if b.get("comment") else {}
        extra["disabled"] = b.get("disabled") in ("true", "yes", True)
        if path == "/ip/address":
            if b.get("interface") not in r.ports:
                raise bad("input does not match any value of interface")
            if any(a["address"] == b["address"] and a["interface"] == b["interface"] for a in r.addresses.values()):
                raise bad("failure: already have such address")
            return r.add_address(b["address"], b["interface"], **extra)
        for k in ("distance", "check-gateway", "routing-table"):
            if k in b:
                extra[k] = b[k]
        return r.add_route(b["dst-address"], b["gateway"], **extra)

    def patch(self, base, rec, b):
        r = self.r
        for k, v in b.items():
            rec[k] = v in ("true", "yes", True) if k == "disabled" else v
        if base == "/ip/address" and "address" in b:
            rec["network"] = str(ipaddress.ip_interface(b["address"]).network.network_address)
        if base == "/ip/address":
            rec["actual-interface"] = rec["interface"]
        if base == "/interface" and "disabled" in b:
            wired = {p for a, x, c, y in LINKS for n, p in ((a, x), (c, y)) if n == r.name}
            live = rec["name"] in r.lan or rec["name"] in (r.uplink, "bridge-lan", "ether1") or rec["name"] in wired
            rec["running"] = live and not rec["disabled"]
        r.recompute()

    def resource(self):
        r = self.r
        up = int(time.time() - r.boot)
        total = 1024 * M
        return {"uptime": f"{up // 604800}w{up // 86400 % 7}d{up // 3600 % 24}h{up // 60 % 60}m{up % 60}s",
                "version": VERSION6 if r.name in V6 else VERSION, "board-name": r.board, "platform": "MikroTik",
                "cpu-load": max(1, int(18 + r.index * 3 + 12 * math.sin(time.time() / 31 + r.index) + r.rng.randint(-3, 3))),
                "total-memory": total,
                "free-memory": int(total * (0.62 - 0.03 * r.index + 0.02 * math.sin(time.time() / 50)))}


def make_handler(world, r):
    core = Core(world, r)

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def go(self):
            raw = self.rfile.read(int(self.headers.get("Content-Length") or 0))
            if r.down:
                self.close_connection = True
                self.connection.close()
                return
            try:
                want = "Basic " + base64.b64encode(f"{USER}:{PASSWORD}".encode()).decode()
                if self.headers.get("Authorization") != want:
                    raise SimError(401, "Unauthorized")
                if raw and self.headers.get("Content-Type") != "application/json":
                    raise SimError(415, "Unsupported Media Type")
                url = urlsplit(self.path)
                with r.lock:
                    status, data = core.serve(self.command, unquote(url.path), dict(parse_qsl(url.query)),
                                              json.loads(raw) if raw else {})
            except SimError as e:
                status, data = e.status, e.payload
            out = b"" if status == 204 else json.dumps(data).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(out)))
            self.end_headers()
            self.wfile.write(out)

        do_GET = do_PUT = do_PATCH = do_DELETE = do_POST = go

    return H


def make_api_handler(world, r):
    """Server API biner seperti RouterOS v6."""
    core = Core(world, r)

    class H(socketserver.BaseRequestHandler):
        def handle(self):
            conn = rosapi._Conn(self.request)
            signed = False
            try:
                while not r.down:
                    words = rosapi.read_sentence(conn.read)
                    if r.down or not words:
                        return
                    attrs = dict(w[1:].partition("=")[::2] for w in words[1:] if w.startswith("="))
                    query = dict(w[1:].partition("=")[::2] for w in words[1:] if w.startswith("?"))
                    try:
                        if words[0] == "/login":
                            signed = (attrs.get("name"), attrs.get("password")) == (USER, PASSWORD)
                            if not signed:
                                raise bad("invalid user name or password (6)")
                            rows, ret = [], None
                        elif not signed:
                            return
                        else:
                            with r.lock:
                                rows, ret = self.run(words[0], attrs, query)
                    except SimError as e:
                        self.send("!trap", {"message": e.payload.get("detail", e.payload["message"])})
                        self.send("!done", {})
                        continue
                    for row in rows:
                        self.send("!re", row)
                    self.send("!done", {"ret": ret} if ret else {})
            except (ConnectionError, OSError):
                pass
            finally:
                conn.close()

        def send(self, kind, attrs):
            rosapi.write_sentence(self.request, [kind] + [f"={k}={v}" for k, v in attrs.items()])

        def run(self, command, attrs, query):
            menu, _, verb = command.rpartition("/")
            if verb == "print" and "count-only" in attrs:
                return [], core.serve("POST", command, {}, attrs)[1]["ret"]
            if verb == "print":
                props = attrs.get(".proplist", "").split(",") if attrs.get(".proplist") else []
                _, data = core.serve("GET", menu, query, {})
                out = []
                for rec in data if isinstance(data, list) else [data]:
                    rec = dict(rec)
                    if menu == "/ip/route":          # bentuk v6: gateway-status, tanpa immediate-gw
                        via = rec.pop("immediate-gw", "")
                        rec.pop("routing-table", None)
                        gw, _, iface = via.partition("%")
                        rec["gateway-status"] = (f"{gw} reachable via  {iface}" if iface else f"{gw} reachable") if via \
                            else f"{rec['gateway']} unreachable"
                    out.append({k: v for k, v in rec.items() if not props or k in props})
                return out, None
            if verb == "set" and attrs.get("check-gateway") == "none":
                raise bad("input does not match any value of check-gateway")
            _, data = core.serve("POST", command, {}, attrs)
            if verb == "add":
                return [], data[0]["ret"]
            return (data, None) if isinstance(data, list) else ([], data["ret"])

    return H


class SimServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class SimApiServer(socketserver.ThreadingTCPServer):
    daemon_threads = allow_reuse_address = True

    def handle_error(self, request, client_address):
        pass


def start(first_port=0):
    """Menyalakan semua router tiruan di localhost. Mengembalikan (world, {nama: port})."""
    world = World()
    ports = {}
    for i, name in enumerate(NAMES):
        addr = ("127.0.0.1", first_port + i if first_port else 0)
        srv = SimApiServer(addr, make_api_handler(world, world.r[name])) if name in V6 \
            else SimServer(addr, make_handler(world, world.r[name]))
        ports[name] = srv.server_address[1]
        threading.Thread(target=srv.serve_forever, daemon=True).start()
    return world, ports


def seed(app, started, login=False):
    """Mendaftarkan router tiruan dan mengisi riwayat contoh selama 30 hari."""
    world, ports = started
    store = app.store
    existing = {r["name"]: r for r in store.routers()}
    first = not existing
    if login:
        app.mndp = _fake_mndp
        if store.get("admin") is None:
            store.set_admin(*DEMO_LOGIN)
    for name, port in ports.items():
        if first:
            store.save_router(None, {"name": name, "site": MODELS[name][1], "host": "127.0.0.1", "port": port, "tls": 0,
                                     "username": USER, "secret": store.box.seal(PASSWORD), "fingerprint": None,
                                     "wan": "", "in_total": "auto", "proto": "api" if name in V6 else "rest"})
        elif name in existing:
            store.save_router(existing[name]["id"], {"port": port, "proto": "api" if name in V6 else "rest"})
    if first:
        _fake_history(store)
    for row in store.routers():
        app.manager.start(row)


def _fake_mndp():
    """Contoh hasil pencarian untuk demo; alamatnya dari blok dokumentasi sehingga tidak menuju perangkat siapa pun."""
    time.sleep(1.5)
    rows = (("CONTOH-LAB-2", "192.0.2.21", "hAP ax2", VERSION, "0A"), ("CONTOH-GUDANG", "192.0.2.34", "RB941-2nD", VERSION6, "0B"),
            ("MikroTik", "", "hEX S", VERSION, "0C"))
    return [{"identity": n, "ip": ip, "board": b, "version": v, "mac": f"02:00:5E:00:53:{m}", "platform": "MikroTik",
             "iface": "ether1"} for n, ip, b, v, m in rows], 1


def _fake_history(store):
    total = {}
    for c in NAMES:                           # beban uplink = beban sendiri + seluruh router di bawahnya
        n, load = c, MODELS[c][6]
        parents = {x[2]: x[0] for x in LINKS}
        total[n] = total.get(n, 0) + load
        while n in parents:
            n = parents[n]
            total[n] = total.get(n, 0) + load
    rng, now = random.Random(5), int(time.time()) // 60 * 60
    rows = []
    for r in store.routers():
        edge = int(MODELS[r["name"]][7] is not None)
        for step, start, end in ((600, 30 * 86400, 86400), (60, 86400, 60)):
            for ts in range(now - start, now - end, step):
                hour = time.localtime(ts).tm_hour + time.localtime(ts).tm_min / 60
                day = 0.18 + 0.5 * max(0, math.sin((hour - 6) / 15 * math.pi)) if 6 <= hour <= 21 else 0.12
                down = total[r["name"]] * day * rng.uniform(0.8, 1.15)
                up = down * rng.uniform(0.12, 0.2)
                rows.append((r["id"], ts, edge, down, up, int(down * step / 8), int(up * step / 8),
                             rng.randint(10, 45), rng.randint(40, 65), int(MODELS[r["name"]][5] * (0.4 + day))))
    with store.lock, store.db:
        store.db.executemany("INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)", rows)
