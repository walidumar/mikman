"""Uji ujung-ke-ujung terhadap router tiruan:  python -m unittest discover tests"""
import glob
import hashlib
import http.client
import io
import json
import os
import socket
import sqlite3
import ssl
import sys
import tempfile
import threading
import time
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import app as nmsapp  # noqa: E402
from nms import config, discover, simulator  # noqa: E402
from nms import rosapi  # noqa: E402
from nms.ros import RosClient, RosError  # noqa: E402


def wait_for(fn, seconds=20):
    end = time.time() + seconds
    while time.time() < end:
        v = fn()
        if v:
            return v
        time.sleep(0.2)
    raise AssertionError("waktu tunggu habis")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        cls.app = nmsapp.App(cls.tmp.name, 1)
        started = simulator.start()
        cls.world, cls.ports = started
        simulator.seed(cls.app, started)
        nmsapp.Handler.app = cls.app
        cls.srv = nmsapp.Server(("127.0.0.1", 0), nmsapp.Handler)
        threading.Thread(target=cls.srv.serve_forever, daemon=True).start()
        cls.cookie = ""
        cls.call("POST", "/api/setup", {"user": "admin", "password": "rahasia-uji-123"})
        wait_for(lambda: all(r["status"] == "up" and r["rx"] is not None and r["ports"][0]["rx"] is not None
                             for r in cls.call("GET", "/api/state")[1]["routers"]))
        cls.ids = {r["name"]: r["id"] for r in cls.call("GET", "/api/state")[1]["routers"]}

    @classmethod
    def tearDownClass(cls):
        cls.srv.shutdown()
        for w in cls.app.manager.all():
            w.halt()

    @classmethod
    def call(cls, method, path, body=None, headers=None, cookie=True):
        c = http.client.HTTPConnection(*cls.srv.server_address, timeout=20)
        h = {"Content-Type": "application/json", **(headers or {})}
        if cookie and cls.cookie:
            h["Cookie"] = cls.cookie
        c.request(method, path, json.dumps(body) if body is not None else None, h)
        r = c.getresponse()
        data = json.loads(r.read())
        if r.getheader("Set-Cookie") and cookie:
            cls.cookie = r.getheader("Set-Cookie").split(";")[0]
        c.close()
        return r.status, data

    def router(self, name):
        return next(r for r in self.call("GET", "/api/state")[1]["routers"] if r["name"] == name)


class Monitoring(Base):
    def test_total_counts_only_internet_edges(self):
        st = self.call("GET", "/api/state")[1]
        self.assertEqual({r["name"] for r in st["routers"] if r["counted"]},
                         {"CORE-PUSAT", "CABANG-UTARA", "CABANG-SELATAN"})
        self.assertEqual(st["total"]["rx"], sum(r["rx"] for r in st["routers"] if r["counted"]))
        self.assertEqual(st["total"]["hosts"], sum(m[5] for m in simulator.MODELS.values()))
        self.assertGreater(st["total"]["month_rx"], st["total"]["today_rx"])

    def test_wan_detection(self):
        self.assertEqual(self.router("CABANG-SELATAN")["wan"], ["pppoe-out1"])
        self.assertEqual(self.router("CORE-PUSAT")["wan"], ["ether1"])

    def test_topology(self):
        t = self.call("GET", "/api/topology")[1]
        managed = [l for l in t["links"] if isinstance(l["b"], int)]
        got = {frozenset([(l["a"], l["a_if"]), (l["b"], l["b_if"])]) for l in managed}
        want = {frozenset([(self.ids[p], pp), (self.ids[c], cp)]) for p, pp, c, cp in simulator.LINKS}
        self.assertEqual(got, want)
        self.assertEqual(len([l for l in t["links"] if l["b"] == "internet"]), 3)
        self.assertEqual([n["name"] for n in t["nodes"] if n["kind"] == "other"], ["SW-LANTAI-2"])

    def test_password_never_leaves(self):
        raw = json.dumps(self.call("GET", "/api/state")[1])
        self.assertNotIn(simulator.PASSWORD, raw)
        self.assertNotIn("secret", raw)
        with open(os.path.join(self.tmp.name, "nms.db"), "rb") as f:
            self.assertNotIn(simulator.PASSWORD.encode(), f.read())


class Outage(Base):
    def test_down_and_back(self):
        sim = self.world.r["AULA"]
        sim.down = True
        wait_for(lambda: self.router("AULA")["status"] == "down")
        time.sleep(4)
        t = self.call("GET", "/api/topology")[1]
        link = [l for l in t["links"] if self.ids["AULA"] in (l["a"], l["b"])]
        self.assertEqual([l["up"] for l in link], [False])   # tetap tampil, sebagai link mati
        sim.down = False
        wait_for(lambda: self.router("AULA")["status"] == "up", 30)
        texts = [e["text"] for e in self.call("GET", f"/api/events?router={self.ids['AULA']}")[1]]
        self.assertTrue(any("tidak terpantau" in x for x in texts))
        self.assertTrue(any("kembali terhubung" in x for x in texts))

    def test_counter_reset_gives_no_spike(self):
        p = self.world.r["LAB-TKJ"].ports["ether1"]
        with self.world.r["LAB-TKJ"].lock:
            p["rx-byte"] = p["tx-byte"] = 0
        end = time.time() + 4
        while time.time() < end:
            for q in self.router("LAB-TKJ")["ports"]:
                self.assertLess(q["rx"] or 0, 10 ** 10)
                self.assertGreaterEqual(q["rx"] or 0, 0)
            time.sleep(0.3)


class Configuration(Base):
    def change(self, name, menu, **body):
        return self.call("POST", f"/api/routers/{self.ids[name]}/{menu}", body)

    def rows(self, name, menu):
        return self.call("GET", f"/api/routers/{self.ids[name]}/{menu}")[1]["rows"]

    def test_address_lifecycle(self):
        f = {"address": "192.168.77.1/24", "interface": "bridge-lan", "comment": 'tamu "lt 2"'}
        n = len(self.rows("LAB-TKJ", "address"))
        status, prev = self.change("LAB-TKJ", "address", action="add", fields=f)
        self.assertEqual(status, 200)
        self.assertIn('comment="tamu \\"lt 2\\""', prev["cli"])
        self.assertEqual(len(self.rows("LAB-TKJ", "address")), n)      # pratinjau tidak mengubah apa pun
        self.assertEqual(self.change("LAB-TKJ", "address", action="add", fields=f, confirm=True)[0], 200)
        row = next(r for r in self.rows("LAB-TKJ", "address") if r["address"] == f["address"])
        self.change("LAB-TKJ", "address", action="set", id=row[".id"], fields={"disabled": True}, confirm=True)
        row = next(r for r in self.rows("LAB-TKJ", "address") if r["address"] == f["address"])
        self.assertEqual(row["disabled"], "true")
        self.change("LAB-TKJ", "address", action="delete", id=row[".id"], confirm=True)
        self.assertEqual(len(self.rows("LAB-TKJ", "address")), n)
        log = self.call("GET", f"/api/events?router={self.ids['LAB-TKJ']}")[1]
        self.assertTrue(any(e["text"].startswith("admin: /ip address remove") for e in log))

    def test_route_lifecycle(self):
        f = {"dst-address": "172.20.0.0/16", "gateway": "10.4.0.2", "distance": "5", "check-gateway": "ping"}
        self.assertEqual(self.change("LAB-TKJ", "route", action="add", fields=f, confirm=True)[0], 200)
        row = next(r for r in self.rows("LAB-TKJ", "route") if r["dst-address"] == f["dst-address"])
        self.assertEqual((row["active"], row["distance"]), ("true", "5"))
        self.change("LAB-TKJ", "route", action="set", id=row[".id"], fields={"distance": "9"}, confirm=True)
        row = next(r for r in self.rows("LAB-TKJ", "route") if r["dst-address"] == f["dst-address"])
        self.assertEqual(row["distance"], "9")
        self.assertEqual(self.change("LAB-TKJ", "route", action="delete", id=row[".id"], confirm=True)[0], 200)

    def test_rejects_bad_input(self):
        bad = [("address", {"address": "192.168.77.0/24", "interface": "ether2"}),
               ("address", {"address": "192.168.77.1", "interface": "ether2"}),
               ("address", {"address": "192.168.77.1/24", "interface": "ether99"}),
               ("route", {"dst-address": "10.0.0.1/8", "gateway": "10.4.0.2"}),
               ("route", {"dst-address": "10.0.0.0/8", "gateway": "bukan-ip"}),
               ("route", {"dst-address": "10.0.0.0/8", "gateway": "10.4.0.2", "distance": "0"}),
               ("route", {"dst-address": "10.0.0.0/8", "gateway": "10.4.0.2", "scope": "10"})]
        for menu, fields in bad:
            self.assertEqual(self.change("LAB-TKJ", menu, action="add", fields=fields, confirm=True)[0], 400, fields)
        self.assertEqual(self.change("LAB-TKJ", "address", action="delete", id="../user/*1", confirm=True)[0], 400)
        dyn = next(r for r in self.rows("LAB-TKJ", "route") if r.get("connect") == "true")
        self.assertEqual(self.change("LAB-TKJ", "route", action="delete", id=dyn[".id"], confirm=True)[0], 400)

    def test_default_route_warning(self):
        row = next(r for r in self.rows("LAB-TKJ", "route") if r["dst-address"] == "0.0.0.0/0")
        w = self.change("LAB-TKJ", "route", action="delete", id=row[".id"])[1]["warnings"]
        self.assertTrue(any("default route" in x for x in w))

    def test_interface_toggle(self):
        port = next(p for p in self.router("TATA-USAHA")["ports"] if p["name"] == "ether8")
        self.change("TATA-USAHA", "interface", action="set", id=port["id"], fields={"disabled": True}, confirm=True)
        wait_for(lambda: next(p for p in self.router("TATA-USAHA")["ports"] if p["name"] == "ether8")["disabled"])
        self.change("TATA-USAHA", "interface", action="set", id=port["id"], fields={"disabled": False}, confirm=True)
        wait_for(lambda: next(p for p in self.router("TATA-USAHA")["ports"] if p["name"] == "ether8")["running"])


class FakeClient:
    """Router yang dikelola lewat 192.168.88.1 di bridge, dari aplikasi di 10.9.0.5."""
    local_ip = "10.9.0.5"
    tables = {
        "/ip/address": [{"address": "192.168.88.1/24", "interface": "bridge", "actual-interface": "bridge"}],
        "/interface/bridge/port": [{"interface": "ether2", "bridge": "bridge"}],
        "/ip/route": [{".id": "*1", "dst-address": "0.0.0.0/0", "active": "true"},
                      {".id": "*2", "dst-address": "10.9.0.0/24", "active": "true"}],
    }

    def get_list(self, path, props=None, **match):
        return self.tables[path]


class LockoutGuard(unittest.TestCase):
    def warn(self, menu, action, item, fields):
        return config.warnings(FakeClient(), "192.168.88.1", menu, action, item, fields)

    def test_guard(self):
        addr = {"address": "192.168.88.1/24", "interface": "bridge", "disabled": "false"}
        self.assertTrue(self.warn("address", "delete", addr, {}))
        self.assertTrue(self.warn("address", "set", addr, {"address": "192.168.89.1/24"}))
        self.assertFalse(self.warn("address", "set", addr, {"comment": "x"}))
        self.assertFalse(self.warn("address", "delete", {"address": "10.1.1.1/24"}, {}))
        self.assertIn("memegang alamat", self.warn("interface", "set", {"name": "bridge"}, {"disabled": "true"})[0])
        self.assertIn("anggota bridge", self.warn("interface", "set", {"name": "ether2"}, {"disabled": "true"})[0])
        back = {".id": "*2", "dst-address": "10.9.0.0/24", "gateway": "192.168.88.254", "active": "true"}
        self.assertIn("menjawab aplikasi", self.warn("route", "delete", back, {})[0])
        self.assertTrue(self.warn("route", "add", None, {"dst-address": "10.9.0.0/25", "gateway": "1.1.1.1"}))
        self.assertFalse(self.warn("route", "add", None, {"dst-address": "10.0.0.0/8", "gateway": "1.1.1.1"}))


class Security(Base):
    def test_auth_required(self):
        for m, p in (("GET", "/api/state"), ("GET", "/api/events"), ("POST", "/api/routers"), ("DELETE", "/api/routers/1")):
            self.assertEqual(self.call(m, p, {}, cookie=False)[0], 401)

    def test_second_setup_refused(self):
        self.assertEqual(self.call("POST", "/api/setup", {"user": "x", "password": "y" * 12}, cookie=False)[0], 409)

    def test_cross_site_refused(self):
        self.assertEqual(self.call("DELETE", "/api/routers/1", {}, {"Origin": "http://jahat.example"})[0], 403)
        self.assertEqual(self.call("DELETE", "/api/routers/1", {}, {"Content-Type": "text/plain"})[0], 415)

    def test_login_throttled(self):
        codes = [self.call("POST", "/api/login", {"user": "admin", "password": "salah"}, cookie=False)[0] for _ in range(6)]
        self.assertEqual(codes, [401] * 5 + [429])
        self.app.failures.clear()

    def test_static_traversal(self):
        self.assertEqual(self.call("GET", "/../app.py")[0], 404)

    def test_stored_password_not_sent_elsewhere(self):
        r = self.router("AULA")
        status, d = self.call("PATCH", f"/api/routers/{r['id']}", {"host": "127.0.0.2"})
        self.assertEqual(status, 400)

    def test_wrong_router_password(self):
        status, d = self.call("POST", "/api/routers/test", {
            "name": "x", "host": "127.0.0.1", "port": self.ports["AULA"], "tls": False, "username": "nms", "password": "salah"})
        self.assertEqual((status, d["kind"]), (502, "auth"))


class Version6(Base):
    """LAB-TKJ dan CABANG-SELATAN adalah v6 lewat API biner; uji konfigurasi lain juga memakai LAB-TKJ."""

    def test_reported_as_v6(self):
        r = self.router("CABANG-SELATAN")
        self.assertEqual((r["proto"], r["version"][:2], r["wan"], r["counted"]), ("api", "6.", ["pppoe-out1"], True))
        self.assertEqual(len(self.call("GET", f"/api/routers/{r['id']}/hosts")[1]), 15)

    def test_route_shape_matches_v7(self):
        rows = self.call("GET", f"/api/routers/{self.ids['LAB-TKJ']}/route")[1]["rows"]
        d = next(r for r in rows if r["dst-address"] == "0.0.0.0/0")
        self.assertEqual(d["immediate-gw"], d["gateway"] + "%ether1")
        self.assertNotIn("gateway-status", d)

    def test_remove_gateway_check(self):
        url = f"/api/routers/{self.ids['LAB-TKJ']}/route"
        f = {"dst-address": "172.30.0.0/16", "gateway": "10.4.0.9", "check-gateway": "ping"}
        self.assertEqual(self.call("POST", url, {"action": "add", "fields": f, "confirm": True})[0], 200)
        find = lambda: next(r for r in self.call("GET", url)[1]["rows"] if r["dst-address"] == f["dst-address"])
        change = {"action": "set", "id": find()[".id"], "fields": {"check-gateway": "none", "distance": "7"}}
        self.assertIn("/ip route unset [find", self.call("POST", url, change)[1]["cli"])
        self.assertEqual(self.call("POST", url, {**change, "confirm": True})[0], 200)
        row = find()
        self.assertEqual((row.get("check-gateway"), row["distance"]), (None, "7"))
        self.call("POST", url, {"action": "delete", "id": row[".id"], "confirm": True})

    def test_connection_test_and_wrong_password(self):
        b = {"name": "x", "host": "127.0.0.1", "port": self.ports["LAB-TKJ"], "tls": False, "proto": "api",
             "username": simulator.USER, "password": simulator.PASSWORD}
        status, d = self.call("POST", "/api/routers/test", b)
        self.assertEqual((status, d["identity"], d["can_write"]), (200, "LAB-TKJ", True))
        status, d = self.call("POST", "/api/routers/test", {**b, "password": "salah"})
        self.assertEqual((status, d["kind"]), (502, "auth"))

    def test_gateway_status(self):
        for text, want in (("10.0.0.1 reachable via  ether1", "10.0.0.1%ether1"), ("pppoe-out1 reachable", "pppoe-out1"),
                           ("8.8.8.8 recursive via 10.0.0.1 ether1", "10.0.0.1%ether1"), ("10.0.0.1 unreachable", ""),
                           ("1.1.1.1 reachable via  wan a,2.2.2.2 unreachable", "1.1.1.1%wan a")):
            self.assertEqual(rosapi.immediate_gateway(text), want)

    def test_word_lengths(self):
        for n in (0, 0x7F, 0x80, 0x3FFF, 0x4000, 0x1FFFFF, 0x200000, 0xFFFFFFF, 0x10000000):
            buf = io.BytesIO(rosapi.encode_length(n))
            self.assertEqual(rosapi.read_length(buf.read), n)
            self.assertEqual(buf.read(), b"")


class AllMenus(Base):
    """Menu umum diuji pada router v7 (inspect) dan v6 (katalog)."""
    both = ("ASRAMA", "LAB-TKJ")

    def url(self, name, tail=""):
        return f"/api/routers/{self.ids[name]}/menu{tail}"

    def rows(self, name, path):
        return self.call("GET", self.url(name, "/rows?path=" + path))[1]["rows"]

    def change(self, name, path, confirm=True, **b):
        return self.call("POST", self.url(name), {"path": path, "confirm": confirm, **b})

    def test_tree(self):
        for name, source in zip(self.both, ("router", "katalog")):
            d = self.call("GET", self.url(name, "?path=/ip/firewall"))[1]
            self.assertEqual(d["source"], source)
            self.assertIn("filter", d["dirs"])
            self.assertNotIn("firewall", d["dirs"])
            self.assertIn("move", self.call("GET", self.url(name, "?path=/ip/firewall/filter"))[1]["cmds"])
            args = [a["name"] for a in self.call("GET", self.url(name, "/args?path=/ip/firewall/filter&command=add"))[1]]
            self.assertTrue({"chain", "action", "connection-state"} <= set(args))

    def test_every_menu_opens(self):
        from nms import catalog
        for name in self.both:
            for path in catalog.MENUS:
                status, d = self.call("GET", self.url(name, "/rows?path=" + path))
                self.assertEqual(status, 200, (name, path, d))

    def test_firewall_lifecycle(self):
        p = "/ip/firewall/filter"
        for name in self.both:
            n = len(self.rows(name, p))
            f = {"chain": "forward", "action": "drop", "src-address": "10.9.9.9", "comment": "uji"}
            prev = self.change(name, p, confirm=False, action="add", fields=f)[1]
            self.assertIn("/ip firewall filter add chain=forward", prev["cli"])
            self.assertEqual(len(self.rows(name, p)), n)
            self.assertEqual(self.change(name, p, action="add", fields=f)[0], 200)
            rows = self.rows(name, p)
            rid = rows[-1][".id"]
            self.change(name, p, action="move", ids=[rid], destination=rows[0][".id"])
            self.assertEqual(self.rows(name, p)[0][".id"], rid)
            self.change(name, p, action="set", ids=[rid], fields={"disabled": True}, unset=["src-address"])
            row = self.rows(name, p)[0]
            self.assertEqual((row["disabled"], "src-address" in row), ("true", False))
            self.change(name, p, action="remove", ids=[rid])
            self.assertEqual(len(self.rows(name, p)), n)

    def test_settings_and_rejection(self):
        for name in self.both:
            self.assertEqual(self.call("GET", self.url(name, "/rows?path=/ip/dns"))[1]["kind"], "settings")
            self.change(name, "/ip/dns", action="set", fields={"servers": "9.9.9.9"})
            self.assertEqual(self.rows(name, "/ip/dns")[0]["servers"], "9.9.9.9")
            status, d = self.change(name, "/ip/firewall/filter", action="add", fields={"action": "drop"})
            self.assertEqual(status, 502)
            self.assertIn("chain", d["error"])

    def test_warnings(self):
        w = lambda path, **b: self.change("ASRAMA", path, confirm=False, **b)[1]["warnings"]
        self.assertTrue(w("/ip/firewall/filter", action="add", fields={"chain": "input", "action": "drop"}))
        self.assertFalse(w("/ip/firewall/filter", action="add", fields={"chain": "forward", "action": "drop"}))
        self.assertTrue(w("/system", action="command", command="reset-configuration"))
        self.assertTrue(w("/ip/service", action="set", fields={"port": "1"}))
        self.assertFalse(w("/ip/dns/static", action="add", fields={"name": "a", "address": "1.1.1.1"}))

    def test_secrets_not_logged(self):
        f = {"name": "budi", "password": "jangan-bocor"}
        prev = self.change("ASRAMA", "/ppp/secret", confirm=False, action="add", fields=f)[1]
        self.assertNotIn("jangan-bocor", prev["cli"])
        self.change("ASRAMA", "/ppp/secret", action="add", fields=f)
        self.assertEqual(self.rows("ASRAMA", "/ppp/secret")[-1]["password"], "jangan-bocor")
        self.call("POST", f"/api/routers/{self.ids['ASRAMA']}/terminal", {"script": '/ppp secret add name=x password="jangan bocor" service=any'})
        log = json.dumps(self.call("GET", "/api/events?limit=200")[1])
        self.assertNotIn("jangan-bocor", log)
        self.assertNotIn("jangan bocor", log)
        self.assertIn("service=any", log)

    def test_tools_run_without_confirmation(self):
        for name in self.both:
            status, d = self.change(name, "", confirm=False, action="command", command="ping", fields={"address": "8.8.8.8", "count": "3"})
            self.assertEqual((status, len(d["result"])), (200, 3))

    def test_terminal(self):
        for name in self.both:
            url = f"/api/routers/{self.ids[name]}/terminal"
            self.assertIn(":put ok", self.call("POST", url, {"script": ":put ok"})[1]["output"])
            self.assertTrue(self.call("POST", url, {"script": "/system reset-configuration"})[1]["warnings"])
            self.assertTrue(self.call("POST", url, {"script": "/system/reboot"})[1]["warnings"])
        self.assertFalse([f for f in self.rows("LAB-TKJ", "/file") if "terminal" in f["name"]])     # file sementara dibersihkan

    def test_files(self):
        c = http.client.HTTPConnection(*self.srv.server_address, timeout=30)
        for name in self.both:
            data = bytes(range(256)) * 300 if name == "ASRAMA" else b"# teks kecil\n"
            base = f"/api/routers/{self.ids[name]}/file?name=uji.bin"
            c.request("POST", base, data, {"Cookie": self.cookie, "Content-Type": "application/octet-stream"})
            r = c.getresponse()
            self.assertEqual((r.status, r.read()), (200, b'{"ok": true}'))
            c.request("GET", base, headers={"Cookie": self.cookie})
            r = c.getresponse()
            self.assertEqual((r.status, r.read()), (200, data))
        c.request("POST", base, b"x", {"Content-Type": "application/octet-stream"})
        r = c.getresponse()
        self.assertEqual((r.status, bool(r.read())), (401, True))
        c.close()
        self.assertNotIn("contents", json.dumps(self.rows("ASRAMA", "/file")))

    def test_bad_requests(self):
        for b in ({"path": "/ip/../user", "action": "set", "fields": {"a": "b"}}, {"path": "/ip dns", "action": "set", "fields": {"a": "b"}},
                  {"path": "/ip/dns", "action": "set", "fields": {"a b": "c"}}, {"path": "/ip/dns", "action": "set", "fields": {".proplist": "c"}},
                  {"path": "/ip/pool", "action": "remove", "ids": ["1"]}, {"path": "/ip/pool", "action": "remove", "ids": []},
                  {"path": "/ip/pool", "action": "command", "command": "remove"}):
            self.assertEqual(self.call("POST", self.url("ASRAMA"), {**b, "confirm": True})[0], 400, b)
        self.assertEqual(config.quote('a"b\nc'), '"a\\"b\\nc"')


def mndp(mac=b"\x48\xa9\x8a\x01\x02\x03", ip="192.168.88.1", identity=b"UJI", version=b"6.49.10 (stable)"):
    tlv = lambda t, v: t.to_bytes(2, "big") + len(v).to_bytes(2, "big") + v
    return bytes(4) + tlv(1, mac) + tlv(5, identity) + tlv(7, version) + tlv(8, b"MikroTik") + tlv(10, bytes(4)) \
        + tlv(12, b"RB750Gr3") + tlv(16, b"ether1") + (tlv(17, socket.inet_aton(ip)) if ip else b"")


class Discover(Base):
    def search(self, found):
        return discover.search(self.app.manager.all(), lambda: (found, 1), lambda ip: ["www-ssl"])["found"]

    def test_packet(self):
        r = discover.parse(mndp())
        self.assertEqual((r["mac"], r["ip"], r["identity"], r["board"]), ("48:A9:8A:01:02:03", "192.168.88.1", "UJI", "RB750Gr3"))
        self.assertIsNone(discover.parse(bytes(4)))                             # permintaan, bukan jawaban
        self.assertEqual(discover.parse(mndp(ip=None), "10.0.0.5")["ip"], "10.0.0.5")
        self.assertEqual(discover.parse(mndp(ip=None), "0.0.0.0")["ip"], "")
        self.assertEqual(discover.parse(mndp(ip="127.0.0.1"))["ip"], "")
        self.assertEqual(discover.parse(mndp(identity=b"a\x00\x1b\xffb" + b"x" * 500))["identity"][:1], "a")
        self.assertLessEqual(len(discover.parse(mndp(identity=b"x" * 500))["identity"]), 100)
        for cut in range(len(mndp())):                                          # paket terpotong tidak boleh merusak
            discover.parse(mndp()[:cut])

    def test_listen(self):
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
        s.close()

        def answer():
            time.sleep(0.4)
            with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as out:
                for p in (mndp(), b"sampah", mndp(), mndp(mac=b"\x02" * 6, ip=None)):
                    out.sendto(p, ("127.0.0.1", port))
        threading.Thread(target=answer).start()
        found, networks = discover.listen(1.5, port, ["127.0.0.1"], "127.0.0.1")
        self.assertEqual((len(found), networks), (2, 1))

    def test_neighbors_of_managed(self):
        """Router yang dihapus dari daftar tetap ditemukan lewat router tetangganya."""
        rid = self.ids["AULA"]
        wait_for(lambda: any(r["identity"] == "AULA" and r["router"] == rid for r in self.search([])))
        self.assertTrue(all(r["router"] for r in self.search([])))              # switch Cisco tidak ikut
        self.call("DELETE", f"/api/routers/{rid}", {})
        r = next(r for r in self.search([]) if r["identity"] == "AULA")
        self.assertEqual((r["router"], r["services"]), (None, ["www-ssl"]))
        self.assertTrue(r["ip"] and r["via"][0])

    def test_merge_and_match(self):
        known = next(p["mac"] for p in self.router("CORE-PUSAT")["ports"] if p["name"] == "ether1")
        core_ip = next(iter(self.world.r["CORE-PUSAT"].addresses.values()))["address"].split("/")[0]
        new = discover.parse(mndp(ip=core_ip))
        rows = self.search([new, {**new, "mac": "48:A9:8A:01:02:04"}, {**new, "mac": known, "ip": "", "identity": "X"}])
        mine = [r for r in rows if r["identity"] == "UJI"]
        self.assertEqual(len(mine), 1)                                          # dua port dari router yang sama
        self.assertIsNone(mine[0]["router"])                                    # IP kembar, MAC berbeda: router lain
        self.assertTrue(mine[0]["v6"])
        core = [r for r in rows if r["router"] == self.ids["CORE-PUSAT"]]
        self.assertEqual([r["identity"] for r in core], ["CORE-PUSAT"])        # sekali saja

    def test_endpoint(self):
        self.app.mndp = lambda: ([discover.parse(mndp(ip=None))], 1)
        status, d = self.call("POST", "/api/discover", {})
        self.assertEqual((status, d["found"][0]["identity"], d["networks"]), (200, "UJI", 1))
        self.assertEqual(self.call("POST", "/api/discover", {}, cookie=False)[0], 401)


class OldLogin(unittest.TestCase):
    def test_md5_challenge(self):
        """Sebelum 6.43 router menjawab login dengan tantangan."""
        a, b = socket.socketpair()
        seen = []

        def router():
            c = rosapi._Conn(b)
            rosapi.read_sentence(c.read)
            rosapi.write_sentence(b, ["!done", "=ret=93b438ec9b80057c06dd9fe67d56aa9a"])
            seen.extend(rosapi.read_sentence(c.read))
            rosapi.write_sentence(b, ["!done"])
            c.close()
        t = threading.Thread(target=router)
        t.start()
        conn = rosapi._Conn(a)
        rosapi.ApiClient("x", 1, False, "admin", "")._sign_in(conn)
        t.join()
        conn.close()
        want = hashlib.md5(b"\0" + bytes.fromhex("93b438ec9b80057c06dd9fe67d56aa9a")).hexdigest()
        self.assertEqual(seen, ["/login", "=name=admin", "=response=00" + want])


class Migration(unittest.TestCase):
    def test_old_database(self):
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as d:
            db = sqlite3.connect(os.path.join(d, "nms.db"))
            db.execute("CREATE TABLE routers (id INTEGER PRIMARY KEY, name TEXT, site TEXT, host TEXT, port INTEGER, "
                       "tls INTEGER, username TEXT, secret BLOB, fingerprint TEXT, wan TEXT, in_total TEXT)")
            db.execute("INSERT INTO routers (id, name) VALUES (1, 'lama')")
            db.commit()
            db.close()
            s = nmsapp.Store(d)
            self.assertEqual(s.router(1)["proto"], "rest")
            s.db.close()


CERTS = glob.glob(os.path.join(sys.base_prefix, "**", "certdata", "keycert.pem"), recursive=True)


@unittest.skipUnless(CERTS, "sertifikat uji Python tidak ada")
class Tls(unittest.TestCase):
    def test_pinning(self):
        world = simulator.World()
        seen = []
        handler = simulator.make_handler(world, world.r["AULA"])
        go = handler.go
        handler.do_GET = lambda self: (seen.append(self.headers.get("Authorization")), go(self))
        srv = simulator.SimServer(("127.0.0.1", 0), handler)
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERTS[0])
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        port = srv.server_address[1]
        a = RosClient("127.0.0.1", port, True, simulator.USER, simulator.PASSWORD)
        self.assertEqual(a.get("/system/identity")["name"], "AULA")
        good = RosClient("127.0.0.1", port, True, simulator.USER, simulator.PASSWORD, a.seen_fingerprint)
        self.assertEqual(good.get("/system/identity")["name"], "AULA")
        seen.clear()
        bad = RosClient("127.0.0.1", port, True, simulator.USER, simulator.PASSWORD, hashlib.sha256(b"x").hexdigest())
        with self.assertRaises(RosError) as e:
            bad.get("/system/identity")
        self.assertEqual(e.exception.kind, "cert")
        self.assertEqual(seen, [])        # password tidak pernah terkirim
        for c in (a, good):
            c.close()
        srv.shutdown()

    def test_pinning_api_ssl(self):
        world = simulator.World()
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(CERTS[0])
        srv = simulator.SimApiServer(("127.0.0.1", 0), simulator.make_api_handler(world, world.r["LAB-TKJ"]))
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        make = lambda fp=None: rosapi.ApiClient("127.0.0.1", srv.server_address[1], True, simulator.USER,
                                                simulator.PASSWORD, fp)
        a = make()
        self.assertEqual(a.get("/system/identity")[0]["name"], "LAB-TKJ")
        a.close()
        with self.assertRaises(RosError) as e:
            make("00" * 32).get("/system/identity")
        self.assertEqual(e.exception.kind, "cert")
        srv.shutdown()


if __name__ == "__main__":
    unittest.main()
