"""Satu thread pemantau per router, plus status terkini di memori."""
import threading
import time
from collections import deque

from . import topology
from .ros import RosError, num, yes
from .rosapi import make_client

IFACE_PROPS = ".id,name,default-name,type,running,disabled,comment,mac-address,actual-mtu,rx-byte,tx-byte"
SLOW_EVERY = 30      # detik, untuk data yang jarang berubah
HISTORY = 120        # titik riwayat per port (10 menit pada interval 5 detik)


def port_kind(iface):
    name = (iface.get("default-name") or iface.get("name") or "").lower()
    kind = iface.get("type", "")
    if kind == "ether":
        return "sfp" if "sfp" in name else "rj45"
    if kind in ("wlan", "wifi", "wifiwave2", "wifi-qcom"):
        return "wifi"
    return "logical"


class RouterWatch:
    def __init__(self, manager, row):
        self.m = manager
        self.row = row
        self.id = row["id"]
        self.lock = threading.Lock()
        self.stop = threading.Event()
        self.wake = threading.Event()
        self.status, self.error, self.error_kind = "pending", "", ""
        self.last_ok, self.latency, self.fails = None, None, 0
        self.info, self.resource = {}, {}
        self.ifaces = {}            # nama -> data port
        self.history = {}           # nama -> deque[(ts, rx_bps, tx_bps)]
        self.links = {}             # nama -> kecepatan link
        self.addresses, self.arp, self.leases, self.neighbors = [], [], [], []
        self.wan, self.hosts = [], []
        self.slow_at, self.prev_at = 0, None
        self.acc = self._new_acc()
        self.client = self.new_client()
        self.thread = threading.Thread(target=self._run, daemon=True, name=f"router-{self.id}")

    def new_client(self, seconds=None):
        r = self.row
        return make_client(r, self.m.store.box.open(r["secret"]), fingerprint=r["fingerprint"],
                           timeout=seconds or 8)

    def halt(self):
        self.stop.set()
        self.wake.set()

    def refresh(self):
        """Minta pembacaan penuh secepatnya, misalnya sesudah konfigurasi diubah."""
        self.slow_at = 0
        self.wake.set()

    # -- siklus --------------------------------------------------------------
    def _run(self):
        while not self.stop.is_set():
            t0 = time.time()
            try:
                self._poll()
                self._ok()
            except RosError as e:
                self._fail(e)
            except Exception as e:  # data tak terduga tidak boleh mematikan pemantauan
                self._fail(RosError(f"Data router tidak terbaca: {e!r}", "request"))
            self._flush()
            wait = self.m.interval if self.status != "down" else max(self.m.interval, 10)
            self.wake.wait(max(0.5, wait - (time.time() - t0)))
            self.wake.clear()
        self.client.close()

    def _ok(self):
        before, self.status = self.status, "up"
        self.error, self.error_kind, self.fails = "", "", 0
        self.last_ok = time.time()
        if before == "down":
            self.m.store.event("good", "router", "Router kembali terhubung", self.row)

    def _fail(self, e):
        self.fails += 1
        self.error, self.error_kind = e.message, e.kind
        # Satu paket hilang bukan gangguan; login/sertifikat salah langsung dianggap gangguan.
        if self.status != "down" and (self.fails >= 2 or e.kind != "net"):
            self.status = "down"
            self.m.store.event("critical", "router", f"Router tidak terpantau: {e.message}", self.row)

    def _poll(self):
        t0 = time.time()
        rows = self.client.get_list("/interface", IFACE_PROPS)
        now = time.time()
        self.latency = round((now - t0) * 1000)
        res = self.client.get("/system/resource")
        res = res[0] if isinstance(res, list) else res or {}
        total = num(res.get("total-memory"))
        self.resource = {
            "cpu": num(res.get("cpu-load")), "uptime": res.get("uptime", ""),
            "mem": round(100 * (1 - num(res.get("free-memory")) / total)) if total else None,
        }
        self.info.update(version=res.get("version", ""), board=res.get("board-name", ""))
        if now - self.slow_at >= SLOW_EVERY:
            self.slow_at = now
            try:
                self._poll_slow(rows)
            except RosError:
                self.slow_at = 0
                raise
        self._traffic(rows, now)

    def _optional(self, fn):
        """Menu yang mungkin tidak ada di perangkat tertentu."""
        try:
            return fn()
        except RosError as e:
            if e.kind in ("net", "auth", "cert"):
                raise
            return None

    def _poll_slow(self, rows):
        c = self.client
        ident = c.get("/system/identity") or {}
        self.info["identity"] = (ident[0] if isinstance(ident, list) else ident).get("name", "")
        addresses = c.get_list("/ip/address", ".id,address,network,interface,actual-interface,disabled,dynamic,invalid")
        defaults = c.get_list("/ip/route", "gateway,immediate-gw,active,distance", dst_address="0.0.0.0/0")
        arp = c.get_list("/ip/arp", "address,mac-address,interface,complete")
        leases = self._optional(lambda: c.get_list(
            "/ip/dhcp-server/lease", "address,mac-address,active-mac-address,active-address,host-name,status,comment",
            status="bound")) or []
        neighbors = self._optional(lambda: c.get_list(
            "/ip/neighbor", "interface,address,mac-address,identity,platform,board,version,interface-name")) or []
        ethers = [r["name"] for r in rows if r.get("type") == "ether" and not yes(r.get("disabled"))]
        links = {}
        if ethers:
            mon = self._optional(lambda: c.post(
                "/interface/ethernet/monitor",
                {"numbers": ",".join(ethers), "once": "", ".proplist": "name,status,rate"})) or []
            links = {m.get("name"): m.get("rate", "") for m in mon if m.get("status") == "link-ok"}
        names = {r["name"] for r in rows}
        if self.row["wan"]:
            wan = [w for w in self.row["wan"].split(",") if w in names]
        else:
            wan = _wan_from_routes(defaults, names)
        with self.lock:
            self.addresses, self.arp, self.leases, self.neighbors = addresses, arp, leases, neighbors
            self.links, self.wan = links, wan
            self.hosts = _hosts(arp, leases, wan)

    def _traffic(self, rows, now):
        dt = now - self.prev_at if self.prev_at else None
        ifaces = {}
        wan_rates, wan_bytes = [0, 0], [0, 0]
        for r in rows:
            name, rx, tx = r["name"], num(r.get("rx-byte")), num(r.get("tx-byte"))
            old = self.ifaces.get(name)
            rx_bps = tx_bps = None
            if old and dt:
                # Penghitung mengecil berarti router reboot atau counter direset.
                reset = rx < old["rx_total"] or tx < old["tx_total"]
                drx, dtx = (rx, tx) if reset else (rx - old["rx_total"], tx - old["tx_total"])
                rx_bps, tx_bps = (0, 0) if reset else (round(drx * 8 / dt), round(dtx * 8 / dt))
                if name in self.wan:
                    wan_bytes[0] += drx
                    wan_bytes[1] += dtx
            running, disabled = yes(r.get("running")), yes(r.get("disabled"))
            ifaces[name] = {
                "id": r.get(".id"), "name": name, "kind": port_kind(r), "type": r.get("type", ""),
                "running": running, "disabled": disabled, "comment": r.get("comment", ""),
                "mac": r.get("mac-address", "").upper(), "mtu": r.get("actual-mtu", ""),
                "rx_total": rx, "tx_total": tx, "rx": rx_bps, "tx": tx_bps,
                "rate": self.links.get(name, "") if running else "", "wan": name in self.wan,
            }
            if rx_bps is not None:
                self.history.setdefault(name, deque(maxlen=HISTORY)).append((round(now), rx_bps, tx_bps))
                if name in self.wan:
                    wan_rates[0] += rx_bps
                    wan_rates[1] += tx_bps
            if old and old["running"] != running and ifaces[name]["kind"] != "logical":
                why = " (dinonaktifkan)" if disabled else ""
                self.m.store.event("good" if running else "warning", "port",
                                   f"{name} {'tersambung' if running else 'terputus' + why}", self.row)
                self.slow_at = 0
        with self.lock:
            for gone in set(self.history) - set(ifaces):
                del self.history[gone]
            self.ifaces, self.prev_at = ifaces, now
        if dt:
            a = self.acc
            a["rx"].append(wan_rates[0])
            a["tx"].append(wan_rates[1])
            a["rx_bytes"] += wan_bytes[0]
            a["tx_bytes"] += wan_bytes[1]

    # -- rekaman per menit -----------------------------------------------------
    @staticmethod
    def _new_acc():
        return {"minute": int(time.time()) // 60, "rx": [], "tx": [], "rx_bytes": 0, "tx_bytes": 0}

    def _flush(self):
        a, minute = self.acc, int(time.time()) // 60
        if a["minute"] == minute:
            return
        self.acc = self._new_acc()
        if a["rx"] and not self.stop.is_set():
            n = len(a["rx"])
            self.m.store.add_sample(
                self.id, a["minute"] * 60, int(self.m.counted(self.id)), sum(a["rx"]) / n, sum(a["tx"]) / n,
                a["rx_bytes"], a["tx_bytes"], self.resource.get("cpu"), self.resource.get("mem"), len(self.clients()))

    def clients(self):
        """Host tanpa router lain yang dikelola aplikasi ini."""
        own = self.m.own_macs()
        return [h for h in self.hosts if h["mac"] not in own]

    # -- untuk tampilan ----------------------------------------------------------
    def snapshot(self):
        with self.lock:
            r = self.row
            up = self.status == "up"
            ports = []
            for p in self.ifaces.values():
                q = {k: v for k, v in p.items() if k not in ("rx_total", "tx_total")}
                q["rx_bytes"], q["tx_bytes"] = p["rx_total"], p["tx_total"]
                if not up:
                    q["rx"] = q["tx"] = None
                ports.append(q)
            wan = [p for p in ports if p["wan"]]
            return {
                "id": self.id, "name": r["name"], "site": r["site"], "host": r["host"], "port": r["port"],
                "tls": bool(r["tls"]), "proto": r["proto"], "username": r["username"], "fingerprint": r["fingerprint"],
                "wan_setting": r["wan"], "in_total": r["in_total"],
                "status": self.status, "error": self.error, "error_kind": self.error_kind,
                "last_ok": self.last_ok, "latency": self.latency, **self.info, **self.resource,
                "hosts": len(self.clients()), "wan": self.wan, "ports": ports,
                "rx": sum(p["rx"] or 0 for p in wan) if up else None,
                "tx": sum(p["tx"] or 0 for p in wan) if up else None,
            }


def _wan_from_routes(defaults, names):
    """Interface WAN = interface yang dipakai default route aktif."""
    wan = []
    for r in defaults:
        if not yes(r.get("active", "true")):
            continue
        for field in (r.get("immediate-gw", ""), r.get("gateway", "")):
            found = [g.split("%")[-1].split("@")[0].strip() for g in field.split(",") if g]
            found = [f for f in found if f in names]
            if found:
                wan += [f for f in found if f not in wan]
                break
    return wan


def _hosts(arp, leases, wan):
    """Host unik per MAC dari tabel ARP (di luar sisi WAN) dan lease DHCP aktif."""
    hosts = {}
    for a in arp:
        mac = a.get("mac-address", "").upper()
        if mac and mac != "00:00:00:00:00:00" and a.get("interface") not in wan and yes(a.get("complete", "true")):
            hosts.setdefault(mac, {"mac": mac, "ip": a.get("address", ""), "iface": a.get("interface", ""),
                                   "name": "", "dhcp": False})
    for l in leases:
        mac = (l.get("active-mac-address") or l.get("mac-address", "")).upper()
        if not mac:
            continue
        h = hosts.setdefault(mac, {"mac": mac, "ip": l.get("active-address") or l.get("address", ""),
                                   "iface": "", "name": "", "dhcp": True})
        h["dhcp"] = True
        h["name"] = l.get("host-name") or l.get("comment") or ""
    return list(hosts.values())


class Manager:
    def __init__(self, store, interval=5):
        self.store, self.interval = store, interval
        self.watches = {}
        self.lock = threading.Lock()
        self._topo, self._topo_at, self._known = None, 0, {}
        self._topo_lock = threading.Lock()
        for row in store.routers():
            self.start(row)
        threading.Thread(target=self._housekeeping, daemon=True).start()

    def _housekeeping(self):
        while True:
            self.store.prune()
            time.sleep(3600)

    def start(self, row):
        w = RouterWatch(self, row)
        with self.lock:
            old = self.watches.get(row["id"])
            self.watches[row["id"]] = w
            self._topo = None
        if old:
            old.halt()
        w.thread.start()
        return w

    def remove(self, rid):
        with self.lock:
            w = self.watches.pop(rid, None)
            self._topo = None
        if w:
            w.halt()

    def all(self):
        with self.lock:
            return [self.watches[k] for k in sorted(self.watches)]

    def get(self, rid):
        with self.lock:
            return self.watches.get(rid)

    def own_macs(self):
        return {p["mac"] for w in self.all() for p in w.ifaces.values()}

    def topology(self):
        with self._topo_lock:
            if not self._topo or time.time() - self._topo_at > 3:
                self._topo = topology.build(self.all(), self._known)
                self._topo_at = time.time()
            return self._topo

    def counted(self, rid):
        """Ikut total? Otomatis: hanya router yang WAN-nya langsung ke internet,
        supaya trafik router bertingkat tidak terhitung dua kali."""
        w = self.get(rid)
        if not w:
            return False
        mode = w.row["in_total"]
        return mode == "yes" if mode != "auto" else rid in self.topology()["edge_routers"]

    def state(self):
        day = time.localtime()
        midnight = time.mktime((day.tm_year, day.tm_mon, day.tm_mday, 0, 0, 0, 0, 0, -1))
        today, month = self.store.volumes(midnight), self.store.volumes(time.time() - 30 * 86400)
        routers, macs = [], set()
        zero = {"rx": 0, "tx": 0, "crx": 0, "ctx": 0}
        total = {"rx": 0, "tx": 0, "today_rx": 0, "today_tx": 0, "month_rx": 0, "month_tx": 0}
        for w in self.all():
            s = w.snapshot()
            s["counted"] = self.counted(w.id)
            t, m = today.get(w.id, zero), month.get(w.id, zero)
            s["today"], s["month"] = [t["rx"], t["tx"]], [m["rx"], m["tx"]]
            total["today_rx"] += t["crx"]
            total["today_tx"] += t["ctx"]
            total["month_rx"] += m["crx"]
            total["month_tx"] += m["ctx"]
            if s["counted"] and s["rx"] is not None:
                total["rx"] += s["rx"]
                total["tx"] += s["tx"]
            if w.status == "up":
                macs |= {h["mac"] for h in w.clients()}
            routers.append(s)
        total["hosts"] = len(macs)
        return {"now": time.time(), "interval": self.interval, "total": total, "routers": routers}
