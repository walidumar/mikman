"""Menu tambahan router tiruan: tabel umum, inspect, terminal, file, dan alat diagnosa."""
import urllib.request

from . import catalog

NOW = "2026-12-19 10:00:00"


def seed(r):
    """Isi awal menu {path: [baris]} untuk satu router tiruan; baris tanpa .id adalah pengaturan tunggal."""
    wan = r.uplink
    data = {
        "/ip/firewall/filter": [
            {"chain": "input", "action": "accept", "connection-state": "established,related", "comment": "koneksi yang sudah ada"},
            {"chain": "input", "action": "accept", "protocol": "icmp"},
            {"chain": "input", "action": "drop", "in-interface": wan, "comment": "tutup dari WAN"},
            {"chain": "forward", "action": "fasttrack-connection", "connection-state": "established,related"},
            {"chain": "forward", "action": "accept", "connection-state": "established,related"},
            {"chain": "forward", "action": "drop", "connection-state": "invalid"}],
        "/ip/firewall/nat": [{"chain": "srcnat", "action": "masquerade", "out-interface": wan}],
        "/ip/firewall/address-list": [{"list": "admin", "address": f"10.{r.index}.0.10", "comment": "PC admin"}],
        "/ip/dns/static": [{"name": "router.lan", "address": f"10.{r.index}.0.1", "ttl": "1d"}],
        "/ip/pool": [{"name": "dhcp", "ranges": f"10.{r.index}.0.10-10.{r.index}.0.250"}],
        "/ip/dhcp-server": [{"name": "server1", "interface": "bridge-lan", "address-pool": "dhcp", "lease-time": "30m"}],
        "/ip/dhcp-server/network": [{"address": f"10.{r.index}.0.0/24", "gateway": f"10.{r.index}.0.1", "dns-server": f"10.{r.index}.0.1"}],
        "/ip/service": [{"name": n, "port": p, "disabled": d, "address": ""} for n, p, d in (
            ("telnet", 23, True), ("ftp", 21, True), ("www", 80, False), ("ssh", 22, False), ("www-ssl", 443, False),
            ("api", 8728, False), ("winbox", 8291, False), ("api-ssl", 8729, False))],
        "/queue/simple": [{"name": "tamu", "target": f"10.{r.index}.0.128/25", "max-limit": "10M/50M", "priority": "8/8"}],
        "/ppp/profile": [{"name": "default"}, {"name": "default-encryption"}],
        "/ppp/secret": [{"name": "teknisi", "password": "rahasia-vpn", "service": "l2tp", "profile": "default-encryption"}],
        "/interface/bridge": [{"name": "bridge-lan", "protocol-mode": "rstp", "running": True}],
        "/interface/ethernet": [{"name": n, "mac-address": p["mac-address"], "running": p["running"], "disabled": p["disabled"], "mtu": "1500"}
                                for n, p in r.ports.items() if p["type"] == "ether"],
        "/interface/list": [{"name": "WAN"}, {"name": "LAN"}],
        "/system/script": [{"name": "cek-ping", "source": ":put \"ok\"\n/ping 8.8.8.8 count=2", "owner": "admin"}],
        "/system/scheduler": [{"name": "backup-harian", "interval": "1d", "on-event": "/system backup save name=harian"}],
        "/system/logging": [{"topics": t, "action": "memory"} for t in ("info", "error", "warning")],
        "/user/group": [{"name": "nms", "policy": "read,write,test,reboot,ftp,sensitive,api,rest-api,!policy"},
                        {"name": "full", "policy": "read,write,policy,test,reboot,ftp,sensitive,api,rest-api"}],
        "/user": [{"name": "nms", "group": "nms"}, {"name": "admin", "group": "full"}],
        "/system/package": [{"name": "routeros", "version": "7.20.6"}],
        "/file": [{"name": "skins", "type": "directory", "creation-time": NOW},
                  {"name": "awal.rsc", "type": "script", "size": "0", "creation-time": NOW, "contents": "# konfigurasi awal\n/ip dns set servers=8.8.8.8\n"}],
        "/log": [{"time": f"10:{m:02d}:12", "topics": t, "message": x} for m, t, x in (
            (1, "system,info", "router rebooted"), (2, "interface,info", f"{wan} link up (speed 1G, full duplex)"),
            (5, "dhcp,info", f"server1 assigned 10.{r.index}.0.21 to D8:3A:DD:00:00:11"),
            (9, "system,error,critical", "login failure for user admin from 203.0.113.50 via ssh"),
            (11, "system,info,account", "user nms logged in via api"))],
    }
    tables = {}
    for path, rows in data.items():
        tables[path] = {}
        for row in rows:
            r.add(tables[path], row)
    for f in tables["/file"].values():
        if "contents" in f:
            f["contents"] = f["contents"].encode()
            f["size"] = str(len(f["contents"]))
    settings = {
        "/ip/dns": {"servers": "8.8.8.8,1.1.1.1", "dynamic-servers": "", "allow-remote-requests": True, "cache-size": "2048KiB"},
        "/system/clock": {"time": "10:00:00", "date": "2026-12-19", "time-zone-name": "Asia/Makassar"},
        "/snmp": {"enabled": False, "contact": "", "location": r.site},
        "/ip/settings": {"ip-forward": True, "rp-filter": "no", "tcp-syncookies": False},
        "/system/note": {"note": "", "show-at-login": True},
    }
    return tables, settings


VALUES = {"action": ["accept", "drop", "reject", "fasttrack-connection", "log", "jump", "return", "passthrough"],
          "chain": ["input", "forward", "output"], "protocol": ["tcp", "udp", "icmp", "gre", "ipsec-esp", "ospf"],
          "connection-state": ["established", "related", "new", "invalid", "untracked"], "disabled": ["yes", "no"]}


def inspect(r, body, error):
    path = "/" + body["path"].replace(",", "/") if body.get("path") else ""
    kind = body.get("request")
    if kind == "child":
        dirs, cmds = catalog.node(path)
        if not path:
            cmds = ["ping", "export", "import", "undo", "redo"]
        if cmds or dirs:
            extra = ["find", "get", "unset"] if "add" in cmds else []
            return [{"type": "self", "name": path.rsplit("/", 1)[-1], "node-type": "dir"}] + \
                   [{"type": "child", "name": d, "node-type": "dir" if path else "path"} for d in dirs] + \
                   [{"type": "child", "name": c, "node-type": "cmd"} for c in cmds + extra]
        menu, _, cmd = path.rpartition("/")
        args = catalog.arguments(menu, cmd) + (["numbers"] if cmd == "set" else [])
        return [{"type": "self", "name": cmd, "node-type": "cmd"}] + [{"type": "child", "name": a, "node-type": "arg"} for a in args]
    if kind == "syntax":
        return [{"type": "syntax", "symbol": "", "nested": "0", "text": ""},
                {"type": "syntax", "symbol": "comment", "text": "Short description of the item", "nested": "1"},
                {"type": "syntax", "symbol": "chain", "text": "Name of the chain", "nested": "1"}]
    if kind == "completion":
        line = body["input"]
        arg = line.rsplit(" ", 1)[-1].rstrip("=")
        vals = list(r.ports) if "interface" in arg and "list" not in arg else VALUES.get(arg, [])
        return [{"type": "completion", "completion": v, "show": "true", "style": "none", "offset": str(len(line)), "preference": "96"} for v in vals] + \
               [{"type": "completion", "completion": "(", "show": "false", "style": "syntax-meta", "offset": str(len(line)), "preference": "40"}]
    raise error("no such command")


def ensure(core, path, settings=False):
    r = core.r
    return r.settings.setdefault(path, {}) if settings else r.menus.setdefault(path, {})


def run(core, path, b, error):
    """Perintah POST. Mengembalikan daftar/objek, atau None bila perintah tidak dikenal."""
    r = core.r
    base, _, cmd = path.rpartition("/")
    ids = [i for i in str(b.get(".id", b.get("numbers", ""))).split(",") if i]
    if path == "/console/inspect" and not core.v6:
        return inspect(r, b, error)
    if path == "/execute":
        text = f"# {r.name}\n{b['script']}\n"
        if core.v6:
            put_file(r, b["file"] + ".txt", text.encode())
            return {"ret": "*1F"}
        return {"ret": text}
    if path in ("/ping", "/tool/ping"):
        n = int(b.get("count", 4))
        return [{"seq": str(i), "host": b["address"], "size": "56", "ttl": "57", "time": f"{8 + i % 3}ms{120 * i}us", "sent": str(i + 1),
                 "received": str(i + 1), "packet-loss": "0"} for i in range(n)]
    if path == "/tool/traceroute":
        return [{".section": str(s), "address": a, "loss": "0", "sent": str(s + 1), "last": f"{4 + 5 * i}ms"}
                for s in range(2) for i, a in enumerate(("103.28.14.9", "180.240.190.1", b["address"]))]
    if path == "/tool/torch":
        return [{".section": str(s), "src-address": f"10.{r.index}.0.{10 + i}", "dst-address": "142.250.4.101", "ip-protocol": "tcp",
                 "dst-port": "443", "tx": str(9_000_000 // (i + 1)), "rx": str(800_000 // (i + 1))} for s in range(3) for i in range(5)]
    if path == "/tool/profile":
        return [{"name": n, "cpu": "total", "usage": u} for n, u in (("networking", "9.5"), ("firewall", "4"), ("management", "1.5"), ("idle", "85"))]
    if path == "/system/backup/save":
        put_file(r, b.get("name", r.name) + ".backup", bytes(range(256)) * 200)
        return []
    if path == "/export":
        put_file(r, b["file"] + ".rsc", f"# {NOW} by RouterOS\n/system identity set name={r.name}\n".encode())
        return []
    if path == "/file/read":
        f = find_file(r, b["file"])
        o, n = int(b["offset"]), int(b["chunk-size"])
        if not f or o >= int(f["size"]):
            raise error("failure: chunk out of file bounds")
        return [{"data": f["contents"][o:o + n].decode("utf-8", "surrogateescape")}]
    if path == "/tool/fetch":
        with urllib.request.urlopen(b["url"], timeout=10) as f:
            put_file(r, b["dst-path"], f.read())
        return [{"status": "finished"}]
    if path in ("/system/reboot", "/ip/dns/cache/flush"):
        return []
    if cmd in ("monitor-traffic", "monitor") and base.startswith("/interface"):
        names = [x["name"] for x in r.ifaces.values() if x[".id"] in ids] or ["ether1"]
        return [{"name": n, "rx-bits-per-second": "1200000", "tx-bits-per-second": "340000"} for n in names]
    table = ensure(core, base)
    if cmd == "add":
        rec = {k: v for k, v in b.items() if k != "place-before"}
        if base == "/ip/firewall/filter" and not rec.get("chain"):
            raise error("missing =chain=")
        rec.setdefault("disabled", "false")
        rec["disabled"] = rec["disabled"] in ("yes", "true")
        return [{"ret": r.add(table, rec)[".id"]}]
    if cmd == "set" and not ids:
        ensure(core, base, True).update(b)
        return []
    if any(i not in table for i in ids):
        raise error("no such item")
    if cmd == "set":
        for i in ids:
            table[i].update({k: (v in ("yes", "true") if k == "disabled" else v) for k, v in b.items() if k not in (".id", "numbers")})
        return []
    if cmd == "unset":
        for i in ids:
            table[i].pop(b["value-name"], None)
        return []
    if cmd == "remove":
        for i in ids:
            del table[i]
        return []
    if cmd == "move":
        keys = [k for k in table if k not in ids]
        at = keys.index(b["destination"]) if b.get("destination") else len(keys)
        order = {k: table[k] for k in keys[:at] + ids + keys[at:]}
        table.clear()
        table.update(order)
        return []
    if cmd.startswith("reset-counters"):
        return []
    return None


def find_file(r, name):
    return next((f for f in r.menus["/file"].values() if f["name"] == name), None)


def put_file(r, name, data):
    f = find_file(r, name) or r.add(r.menus["/file"], {"name": name, "type": name.rpartition(".")[2] + " file", "creation-time": NOW})
    f.update(contents=data, size=str(len(data)))


def show_file(rec, v6):
    """API hanya menampilkan isi file teks kecil."""
    rec = dict(rec)
    data = rec.pop("contents", None)
    if data is not None and len(data) <= 4096:
        rec["contents"] = data.decode("utf-8", "replace")
    return rec

