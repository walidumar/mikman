"""Pemantau dan pengelola banyak MikroTik (RouterOS v6 dan v7) dari satu dashboard.

    python app.py            menjalankan aplikasi
    python app.py --demo     memakai 10 router simulasi, tanpa perangkat asli
"""
import argparse
import ipaddress
import json
import mimetypes
import os
import re
import secrets
import socket
import ssl
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlsplit

from nms import config, discover, explore
from nms.poller import Manager
from nms.ros import RosError, yes
from nms.rosapi import make_client
from nms.store import Store

BASE = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(BASE, "web")
SESSION_AGE = 12 * 3600
RANGES = {"1h": (3600, 60), "24h": (86400, 600), "7d": (7 * 86400, 3600), "30d": (30 * 86400, 4 * 3600)}
DEFAULT_PORTS = {("rest", 1): 443, ("rest", 0): 80, ("api", 1): 8729, ("api", 0): 8728}
CSP = ("default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


class ApiError(Exception):
    def __init__(self, status, message, **extra):
        super().__init__(message)
        self.status, self.body = status, {"error": message, **extra}


class App:
    def __init__(self, data_dir, interval, secure=False):
        self.store = Store(data_dir)
        self.manager = Manager(self.store, interval)
        self.secure = secure
        self.mndp = discover.listen          # diganti data contoh pada mode demo
        self.sessions, self.failures = {}, {}
        self.lock = threading.Lock()

    # -- sesi ------------------------------------------------------------------
    def new_session(self, user):
        token = secrets.token_urlsafe(32)
        with self.lock:
            now = time.time()
            self.sessions = {k: v for k, v in self.sessions.items() if v[1] > now}
            self.sessions[token] = (user, now + SESSION_AGE)
        return token

    def user_of(self, token):
        s = self.sessions.get(token or "")
        return s[0] if s and s[1] > time.time() else None

    def login(self, ip, user, password):
        with self.lock:
            count, until = self.failures.get(ip, (0, 0))
            if until > time.time():
                raise ApiError(429, f"Terlalu banyak percobaan. Coba lagi {int(until - time.time()) + 1} detik lagi.")
        if self.store.check_admin(user, password):
            with self.lock:
                self.failures.pop(ip, None)
            return self.new_session(user)
        with self.lock:
            count += 1
            self.failures[ip] = (count, time.time() + (30 if count >= 5 else 0))
        raise ApiError(401, "Nama pengguna atau password salah.")


# -- API -------------------------------------------------------------------------
ROUTES = []


def route(method, pattern, public=False):
    def deco(fn):
        ROUTES.append((method, re.compile(pattern + r"\Z"), fn, public))
        return fn
    return deco


def text(body, key, default=None, limit=200):
    v = body.get(key, default)
    if not isinstance(v, str) or len(v) > limit or any(ord(c) < 32 for c in v):
        raise ApiError(400, f"Isian {key} tidak sah.")
    return v.strip() if key != "password" else v


@route("GET", "/api/session", public=True)
def session(h, app):
    return {"setup": app.store.get("admin") is None, "user": h.user, "local": h.is_local()}


@route("POST", "/api/setup", public=True)
def setup(h, app):
    b = h.body()
    if not h.is_local():
        raise ApiError(403, "Akun pertama hanya bisa dibuat dari komputer tempat aplikasi berjalan.")
    user, password = text(b, "user"), text(b, "password")
    if not user or len(password) < 10:
        raise ApiError(400, "Isi nama pengguna dan password minimal 10 karakter.")
    with app.lock:
        if app.store.get("admin") is not None:
            raise ApiError(409, "Akun sudah dibuat. Silakan masuk.")
        app.store.set_admin(user, password)
    h.set_session(app.new_session(user))
    return {"user": user}


@route("POST", "/api/login", public=True)
def login(h, app):
    b = h.body()
    user = text(b, "user")
    h.set_session(app.login(h.client_address[0], user, text(b, "password")))
    return {"user": user}


@route("POST", "/api/logout")
def logout(h, app):
    app.sessions.pop(h.token, None)
    h.set_session("", 0)
    return {}


@route("POST", "/api/password")
def change_password(h, app):
    b = h.body()
    new = text(b, "password")
    if not app.store.check_admin(h.user, text(b, "current")):
        raise ApiError(400, "Password sekarang salah.")
    if len(new) < 10:
        raise ApiError(400, "Password baru minimal 10 karakter.")
    app.store.set_admin(h.user, new)
    with app.lock:
        app.sessions = {k: v for k, v in app.sessions.items() if k == h.token}
    return {}


@route("GET", "/api/state")
def state(h, app):
    return app.manager.state()


@route("GET", "/api/series")
def series(h, app):
    rng = h.query.get("range", "1h")
    if rng not in RANGES:
        raise ApiError(400, "Rentang waktu tidak dikenal.")
    rid = h.query.get("router", "all")
    seconds, bucket = RANGES[rng]
    return {"bucket": bucket, "seconds": seconds, "now": time.time(),
            "points": app.store.series(None if rid == "all" else int(rid), seconds, bucket)}


@route("GET", "/api/events")
def events(h, app):
    args, where = [], "1"
    if h.query.get("router", "").isdigit():
        where, args = "router_id=?", [int(h.query["router"])]
    if h.query.get("before", "").isdigit():
        where, args = where + " AND id<?", args + [int(h.query["before"])]
    limit = min(int(h.query.get("limit", "50")), 200)
    return app.store.q(f"SELECT * FROM events WHERE {where} ORDER BY id DESC LIMIT ?", args + [limit])


@route("GET", "/api/topology")
def topo(h, app):
    return {**app.manager.topology(), "positions": app.store.get("positions", {})}


@route("PUT", "/api/topology/positions")
def positions(h, app):
    b = h.body()
    try:
        pos = {str(k)[:120]: [round(float(v[0])), round(float(v[1]))] for k, v in list(b.items())[:2000]}
    except (TypeError, ValueError, IndexError, KeyError, OverflowError):
        raise ApiError(400, "Posisi tidak sah.")
    app.store.set("positions", pos)
    return {}


# -- router ------------------------------------------------------------------------
def router_fields(app, b, old):
    d = {k: text(b, k, old[k] if old else "") for k in ("name", "site", "host", "username", "wan")}
    if not (d["name"] and d["host"] and d["username"]):
        raise ApiError(400, "Nama, alamat, dan username wajib diisi.")
    try:
        ipaddress.ip_address(d["host"])
    except ValueError:
        if not re.fullmatch(r"[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?", d["host"]):
            raise ApiError(400, "Alamat router harus IP atau nama host, tanpa http:// atau port.")
    d["tls"] = int(bool(b.get("tls", old["tls"] if old else True)))
    d["proto"] = b.get("proto", old["proto"] if old else "rest")
    if d["proto"] not in ("rest", "api"):
        raise ApiError(400, "Protokol tidak dikenal.")
    try:
        d["port"] = int(b.get("port") or DEFAULT_PORTS[d["proto"], d["tls"]])
    except (TypeError, ValueError):
        d["port"] = 0
    if not 1 <= d["port"] <= 65535:
        raise ApiError(400, "Port harus 1 sampai 65535.")
    d["in_total"] = b.get("in_total", old["in_total"] if old else "auto")
    if d["in_total"] not in ("auto", "yes", "no"):
        raise ApiError(400, "Pilihan hitung total tidak sah.")
    password = text(b, "password", "")
    if password:
        d["secret"] = app.store.box.seal(password)
    else:
        moved = old and any(d[k] != old[k] for k in ("host", "port", "tls", "proto", "username"))
        if not old or moved:
            # Password tersimpan tidak boleh terkirim ke alamat lain tanpa diketik ulang.
            raise ApiError(400, "Isi password router. Saat alamat atau username berubah, password perlu diketik ulang.")
        d["secret"] = old["secret"]
        password = app.store.box.open(old["secret"])
    d["fingerprint"] = text(b, "fingerprint", "") or None if d["tls"] else None
    return d, password


def need_router(app, rid):
    r = app.store.router(int(rid))
    if not r:
        raise ApiError(404, "Router tidak ditemukan.")
    return r


@route("POST", "/api/routers/test")
def test_router(h, app):
    b = h.body()
    old = need_router(app, b["id"]) if b.get("id") else None
    d, password = router_fields(app, b, old)
    c = make_client(d, password)
    try:
        res = c.get("/system/resource")
        res = res[0] if isinstance(res, list) else res
        ident = c.get("/system/identity")
        ident = ident[0] if isinstance(ident, list) else ident
        can_write, policies, group = None, [], ""
        try:
            users = c.get_list("/user", "group", name=d["username"])
            groups = c.get_list("/user/group", "policy", name=users[0]["group"]) if users else []
            if groups:
                group = users[0]["group"]
                policies = [p for p in groups[0].get("policy", "").split(",") if p and not p.startswith("!")]
                can_write = "write" in policies
        except RosError:
            pass
        names = [i["name"] for i in c.get_list("/interface", "name")]
    finally:
        c.close()
    return {"identity": ident.get("name", ""), "version": res.get("version", ""), "board": res.get("board-name", ""),
            "fingerprint": c.seen_fingerprint, "changed": bool(old and old["fingerprint"] and d["tls"]
                                                             and old["fingerprint"] != c.seen_fingerprint),
            "can_write": can_write, "policies": policies, "group": group, "interfaces": names, "local_ip": c.local_ip}


@route("GET", "/api/source-ip")
def source_ip(h, app):
    """Alamat komputer ini dilihat dari arah router (tanpa mengirim paket apa pun)."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect((h.query.get("host", ""), 9))
        return {"ip": s.getsockname()[0]}
    except (OSError, UnicodeError):
        return {"ip": ""}
    finally:
        s.close()


@route("POST", "/api/discover")
def discover_routers(h, app):
    return discover.search(app.manager.all(), app.mndp)


@route("POST", "/api/routers")
def add_router(h, app):
    d, _ = router_fields(app, h.body(), None)
    if d["tls"] and not d["fingerprint"]:
        raise ApiError(400, "Tes koneksi dulu agar sertifikat router dikenali.")
    if any(r["host"] == d["host"] and r["port"] == d["port"] for r in app.store.routers()):
        raise ApiError(409, "Router dengan alamat dan port ini sudah terdaftar.")
    rid = app.store.save_router(None, d)
    row = app.store.router(rid)
    app.store.event("info", "app", f"Router ditambahkan oleh {h.user}", row)
    app.manager.start(row)
    return {"id": rid}


@route("PATCH", r"/api/routers/(\d+)")
def edit_router(h, app, rid):
    old = need_router(app, rid)
    d, _ = router_fields(app, h.body(), old)
    if d["tls"] and not d["fingerprint"]:
        raise ApiError(400, "Tes koneksi dulu agar sertifikat router dikenali.")
    app.store.save_router(old["id"], d)
    row = app.store.router(old["id"])
    app.store.event("info", "app", f"Pengaturan router diubah oleh {h.user}", row)
    app.manager.start(row)
    return {"id": old["id"]}


@route("DELETE", r"/api/routers/(\d+)")
def del_router(h, app, rid):
    r = need_router(app, rid)
    app.manager.remove(r["id"])
    app.store.delete_router(r["id"])
    app.store.event("info", "app", f"Router dihapus dari aplikasi oleh {h.user}", r)
    return {}


def need_watch(app, rid):
    w = app.manager.get(int(rid))
    if not w:
        raise ApiError(404, "Router tidak ditemukan.")
    return w


@route("GET", r"/api/routers/(\d+)/hosts")
def hosts(h, app, rid):
    w = need_watch(app, rid)
    return w.clients()


@route("GET", r"/api/routers/(\d+)/history")
def history(h, app, rid):
    w = need_watch(app, rid)
    with w.lock:
        return list(w.history.get(h.query.get("iface", ""), []))


# -- konfigurasi ---------------------------------------------------------------------
@route("GET", r"/api/routers/(\d+)/(address|route)")
def list_items(h, app, rid, menu):
    w = need_watch(app, rid)
    c = w.new_client()
    try:
        rows, note = config.listing(c, menu)
    finally:
        c.close()
    return {"rows": rows, "note": note}


@route("POST", r"/api/routers/(\d+)/(address|route|interface)")
def change_item(h, app, rid, menu):
    """Badan: {action, id?, fields?, confirm}. Tanpa confirm hanya mengembalikan pratinjau."""
    w, b = need_watch(app, rid), h.body()
    action, item_id, fields = b.get("action"), b.get("id"), b.get("fields") or {}
    if action not in ("add", "set", "delete") or (action != "set" and not config.MENUS[menu]["add"]):
        raise ApiError(400, "Perintah tidak dikenal.")
    if action != "add" and not re.fullmatch(r"\*[0-9A-Fa-f]{1,16}", str(item_id)):
        raise ApiError(400, "ID item tidak sah.")
    c = w.new_client()
    try:
        item = None
        if action != "add":
            path = config.MENUS[menu]["path"]
            item = c.get(f"{path}/{item_id}")
            item = item[0] if isinstance(item, list) and item else item
            if not item:
                raise ApiError(404, "Item sudah tidak ada di router. Muat ulang daftar.")
            if menu != "interface" and yes(item.get("dynamic")):
                raise ApiError(400, "Item dinamis dibuat otomatis oleh router dan tidak bisa diubah di sini.")
        if action != "delete":
            names = {i["name"] for i in c.get_list("/interface", "name")}
            fields = config.clean(menu, fields, action == "add", names)
        else:
            fields = {}
        cli = config.to_cli(menu, action, item, fields, str(w.info.get("version", "")).startswith("6."))
        warn = config.warnings(c, w.row["host"], menu, action, item, fields)
        if b.get("confirm") is not True:
            return {"cli": cli, "warnings": warn}
        try:
            config.apply(c, menu, action, item_id, fields)
        except RosError as e:
            if e.kind == "net":
                app.store.event("warning", "config", f"{h.user}: {cli} (jawaban router tidak diterima)", w.row)
                raise ApiError(504, "Perintah sudah dikirim, tetapi router tidak menjawab. Perubahan mungkin sudah "
                                    "berlaku, jadi muat ulang daftar sebelum mencoba lagi.")
            raise
    finally:
        c.close()
    app.store.event("info", "config", f"{h.user}: {cli}", w.row)
    w.refresh()
    return {"ok": True}


# -- semua menu (setara WebFig) ---------------------------------------------------------
class open_router:
    """Koneksi sementara ke router untuk satu permintaan pengguna."""

    def __init__(self, app, rid, seconds=None):
        self.w = need_watch(app, rid)
        self.v6 = explore.is_v6(self.w.info.get("version"))
        if not self.w.info.get("version"):
            raise ApiError(409, "Router belum terpantau, jadi versinya belum diketahui. Coba lagi setelah terhubung.")
        self.c = self.w.new_client(seconds)

    def __enter__(self):
        return self.w, self.c, self.v6

    def __exit__(self, *a):
        self.c.close()


@route("GET", r"/api/routers/(\d+)/menu")
def menu_node(h, app, rid):
    path = explore.check_path(h.query.get("path", ""))
    with open_router(app, rid) as (w, c, v6):
        return explore.node(c, path, v6)


@route("GET", r"/api/routers/(\d+)/menu/rows")
def menu_rows(h, app, rid):
    path = explore.check_path(h.query.get("path", ""))
    key, value = h.query.get("key"), h.query.get("value", "")
    with open_router(app, rid, 30) as (w, c, v6):
        return explore.read(c, path, (key, value) if key else None)


@route("GET", r"/api/routers/(\d+)/menu/args")
def menu_args(h, app, rid):
    path = explore.check_path(h.query.get("path", ""))
    with open_router(app, rid) as (w, c, v6):
        return explore.arguments(c, path, h.query.get("command", ""), v6)


@route("GET", r"/api/routers/(\d+)/menu/values")
def menu_values(h, app, rid):
    path = explore.check_path(h.query.get("path", ""))
    with open_router(app, rid) as (w, c, v6):
        return explore.suggestions(c, path, h.query.get("command", ""), h.query.get("arg", ""), v6)


@route("POST", r"/api/routers/(\d+)/menu")
def menu_change(h, app, rid):
    """Badan: {path, action, ids, fields, unset, destination, command, confirm}."""
    b = h.body()
    path, action, command = explore.check_path(b.get("path", "")), b.get("action"), b.get("command")
    ids, unset, dest = b.get("ids") or [], b.get("unset") or [], b.get("destination")
    if action not in ("add", "set", "remove", "move", "command") or (action != "command" and not path):
        raise ApiError(400, "Perintah tidak dikenal.")
    if not isinstance(ids, list) or len(ids) > 500 or not all(isinstance(i, str) and explore.ITEM.match(i) for i in ids):
        raise ApiError(400, "ID item tidak sah.")
    if dest is not None and not explore.ITEM.match(str(dest)):
        raise ApiError(400, "Tujuan pemindahan tidak sah.")
    if not isinstance(unset, list) or not all(isinstance(u, str) and explore.WORD.match(u) for u in unset):
        raise ApiError(400, "Nama field tidak sah.")
    if action in ("remove", "move") and not ids:
        raise ApiError(400, "Pilih item dulu.")
    if action == "command":
        if not isinstance(command, str) or not explore.WORD.match(command) or command in explore.BUILTIN - {"export"}:
            raise ApiError(400, "Perintah tidak sah.")
    else:
        command = None
    fields = explore.clean_fields(b.get("fields") or {})
    if action == "set" and not fields and not unset:
        raise ApiError(400, "Tidak ada yang diubah.")
    cli = explore.to_cli(path, action, ids, fields, unset, dest, command)
    safe = action == "command" and f"{path}/{command}" in explore.SAFE
    with open_router(app, rid, 65 if command else 20) as (w, c, v6):
        if not safe and b.get("confirm") is not True:
            try:
                chosen = explore.items(c, path, ids) if ids and len(ids) <= 20 else []
            except explore.NotFound:
                raise ApiError(404, "Item sudah tidak ada di router. Muat ulang daftar.")
            return {"cli": cli, "warnings": explore.warnings(c, w.row["host"], path, action, chosen,
                                                             {**fields, **dict.fromkeys(unset, "")}, command, len(ids))}
        try:
            result = explore.apply(c, path, action, ids, fields, unset, dest, command, v6)
        except RosError as e:
            if safe:
                raise
            if e.kind == "net":
                app.store.event("warning", "config", f"{h.user}: {cli} (jawaban router tidak diterima)", w.row)
                if command in ("reboot", "shutdown", "reset-configuration", "load", "install", "downgrade"):
                    return {"ok": True, "result": []}        # koneksi memang putus karena router menyala ulang
                raise ApiError(504, "Perintah sudah dikirim, tetapi router tidak menjawab. Perubahan mungkin sudah "
                                    "berlaku, jadi muat ulang daftar sebelum mencoba lagi.")
            app.store.event("warning", "config", f"{h.user}: {cli} (ditolak: {e.message})", w.row)
            raise
    if not safe:
        app.store.event("info", "config", f"{h.user}: {cli}", w.row)
        w.refresh()
    return {"ok": True, "result": result if isinstance(result, list) else [result] if result else []}


@route("POST", r"/api/routers/(\d+)/terminal")
def terminal(h, app, rid):
    b = h.body()
    script = b.get("script")
    if not isinstance(script, str) or not script.strip() or len(script) > 16000 or "\0" in script:
        raise ApiError(400, "Perintah kosong atau terlalu panjang.")
    flat = "/" + re.sub(r"[\s/]+", "/", script.strip().lower()).lstrip("/")
    risky = [t for p, t in explore.DANGER[:6] if re.search(p.lstrip("^"), flat)]
    if risky and b.get("confirm") is not True:
        return {"warnings": risky}
    with open_router(app, rid, 65) as (w, c, v6):
        app.store.event("info", "config", f"{h.user} (terminal): {explore.hide_script(script.strip())}", w.row)
        out = explore.execute(c, script, v6)
        w.refresh()
    return {"output": out}


@route("GET", r"/api/routers/(\d+)/file")
def file_download(h, app, rid):
    name = h.query.get("name", "")
    with open_router(app, rid, 30) as (w, c, v6):
        try:
            data = explore.download(c, name, v6)
        except explore.NotFound:
            raise ApiError(404, "File tidak ditemukan di router.")
    app.store.event("info", "config", f"{h.user}: mengunduh file {name}", w.row)
    return data


@route("POST", r"/api/routers/(\d+)/file")
def file_upload(h, app, rid):
    name = h.query.get("name", "")
    if not re.fullmatch(r"[\w .()+-]{1,100}(/[\w .()+-]{1,100}){0,4}", name) or ".." in name:
        raise ApiError(400, "Nama file hanya boleh memuat huruf, angka, spasi, titik, strip, dan garis miring.")
    if not h.raw:
        raise ApiError(400, "File kosong.")
    with open_router(app, rid, 65) as (w, c, v6):
        c.get("/system/identity")               # membuka koneksi agar alamat komputer ini diketahui
        try:
            allowed = {w.row["host"], socket.gethostbyname(w.row["host"])} | {
                a["address"].split("/")[0] for a in w.addresses}
        except OSError:
            allowed = {w.row["host"]}
        explore.upload(c, name, h.raw, allowed)
    app.store.event("info", "config", f"{h.user}: mengunggah file {name} ({len(h.raw)} byte)", w.row)
    return {"ok": True}


# -- server HTTP -----------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version, sys_version = "nms", ""
    timeout = 60
    app = None

    def log_message(self, *a):
        pass

    def is_local(self):
        return ipaddress.ip_address(self.client_address[0]).is_loopback

    def set_session(self, token, age=SESSION_AGE):
        secure = "; Secure" if self.app.secure else ""
        self.cookies_out = f"nms={token}; Path=/; HttpOnly; SameSite=Strict; Max-Age={age}{secure}"

    def body(self):
        try:
            data = json.loads(self.raw or b"{}")
        except ValueError:
            data = None
        if not isinstance(data, dict):
            raise ApiError(400, "Data tidak sah.")
        return data

    def reply(self, status, data, ctype="application/json; charset=utf-8", cache="no-store"):
        raw = data if isinstance(data, bytes) else json.dumps(data).encode()
        self.send_response(status)
        for k, v in (("Content-Type", ctype), ("Content-Length", str(len(raw))), ("Cache-Control", cache),
                     ("X-Content-Type-Options", "nosniff"), ("Referrer-Policy", "no-referrer"),
                     ("Content-Security-Policy", CSP)):
            self.send_header(k, v)
        if getattr(self, "cookies_out", None):
            self.send_header("Set-Cookie", self.cookies_out)
        self.end_headers()
        self.wfile.write(raw)

    def cookie_token(self):
        m = re.search(r"(?:^|;\s*)nms=([\w-]+)", self.headers.get("Cookie", ""))
        return m.group(1) if m else ""

    def handle_any(self):
        self.cookies_out = None
        length = int(self.headers.get("Content-Length") or 0)
        upload = re.fullmatch(r"/api/routers/\d+/file", urlsplit(self.path).path) and self.command == "POST"
        # Badan besar hanya dibaca untuk unggahan dari sesi yang sah.
        big = upload and self.app.user_of(self.cookie_token())
        if length > (explore.MAX_FILE if big else 1_000_000) or length < 0:
            self.close_connection = True
            return self.reply(413, {"error": "Data terlalu besar."})
        self.raw = self.rfile.read(length)
        url = urlsplit(self.path)
        if not url.path.startswith("/api/"):
            return self.static(url.path)
        self.query = {k: v[0] for k, v in parse_qs(url.query).items()}
        self.token = self.cookie_token()
        self.user = self.app.user_of(self.token)
        try:
            if self.command != "GET":
                origin = self.headers.get("Origin")
                if origin and urlsplit(origin).netloc != self.headers.get("Host"):
                    raise ApiError(403, "Permintaan dari situs lain ditolak.")
                # Kedua tipe ini tidak bisa dikirim form dari situs lain tanpa izin CORS.
                if not self.headers.get("Content-Type", "").startswith("application/octet-stream" if upload else "application/json"):
                    raise ApiError(415, "Tipe data permintaan tidak sesuai.")
            for method, pattern, fn, public in ROUTES:
                match = pattern.match(url.path)
                if match and method == self.command:
                    if not public and not self.user:
                        raise ApiError(401, "Sesi berakhir. Silakan masuk lagi.")
                    data = fn(self, self.app, *match.groups())
                    if isinstance(data, bytes):
                        return self.reply(200, data, "application/octet-stream")
                    return self.reply(200, data)
            raise ApiError(404, "Alamat API tidak ditemukan.")
        except ApiError as e:
            self.reply(e.status, e.body)
        except config.Invalid as e:
            self.reply(400, {"error": str(e)})
        except RosError as e:
            self.reply(502, {"error": e.message, "kind": e.kind})
        except (ConnectionError, TimeoutError):
            self.close_connection = True
        except Exception as e:
            print(f"Kesalahan pada {self.command} {url.path}: {e!r}", file=sys.stderr)
            self.reply(500, {"error": "Terjadi kesalahan di aplikasi. Rinciannya ada di jendela server atau "
                                           "file aplikasi.log."})

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = handle_any

    def static(self, path):
        name = "index.html" if path == "/" else path.lstrip("/")
        files = set(os.listdir(WEB))
        if self.command != "GET" or name not in files:
            return self.reply(404, {"error": "Tidak ditemukan."})
        with open(os.path.join(WEB, name), "rb") as f:
            data = f.read()
        ctype = "text/javascript" if name.endswith(".js") else mimetypes.guess_type(name)[0] or "application/octet-stream"
        self.reply(200, data, ctype + "; charset=utf-8", "no-cache")


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Di Windows opsi ini membuat dua aplikasi bisa memakai port yang sama tanpa pesan kesalahan.
    allow_reuse_address = os.name != "nt"

    def handle_error(self, request, client_address):
        if not isinstance(sys.exc_info()[1], (ConnectionError, TimeoutError, ssl.SSLError)):
            super().handle_error(request, client_address)


def main():
    p = argparse.ArgumentParser(description="Pemantau dan pengelola banyak MikroTik")
    p.add_argument("--host", default="127.0.0.1", help="alamat untuk mendengarkan (0.0.0.0 agar bisa dibuka dari LAN)")
    p.add_argument("--port", type=int, default=8600)
    p.add_argument("--interval", type=int, default=5, help="jeda pemantauan dalam detik")
    p.add_argument("--data", help="folder data (bawaan: data, atau data-demo untuk --demo)")
    p.add_argument("--cert", help="sertifikat TLS (PEM) agar dashboard dibuka lewat HTTPS")
    p.add_argument("--key", help="kunci privat untuk --cert")
    p.add_argument("--demo", action="store_true", help="jalankan dengan 10 router simulasi")
    a = p.parse_args()

    app = App(a.data or os.path.join(BASE, "data-demo" if a.demo else "data"), max(2, a.interval), bool(a.cert))
    if a.demo:
        from nms import simulator
        simulator.seed(app, simulator.start(), login=True)
        print("Masuk dengan {} / {}".format(*simulator.DEMO_LOGIN))
    Handler.app = app
    srv = Server((a.host, a.port), Handler)
    if a.cert:
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        ctx.load_cert_chain(a.cert, a.key)
        srv.socket = ctx.wrap_socket(srv.socket, server_side=True, do_handshake_on_connect=False)
    print(f"Dashboard: {'https' if a.cert else 'http'}://{'localhost' if a.host in ('127.0.0.1', '0.0.0.0') else a.host}:{a.port}"
          + ("  (mode demo)" if a.demo else ""), flush=True)
    if a.host not in ("127.0.0.1", "localhost") and not a.cert:
        print("Peringatan: dashboard terbuka di jaringan tanpa HTTPS. Pakai --cert dan --key.", flush=True)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
