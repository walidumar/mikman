"""Akses ke semua menu RouterOS, setara Terminal/WebFig.

v7: struktur menu dan parameter dibaca dari router lewat /console/inspect.
v6: memakai katalog bawaan (catalog.py).
"""
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from . import catalog, config
from .ros import RosError, yes

PATH = re.compile(r"(/[a-z0-9][a-z0-9-]*)*\Z")
WORD = re.compile(r"[a-z0-9][a-z0-9.-]*\Z")
ITEM = re.compile(r"\*[0-9A-Fa-f]{1,16}\Z")
MAX_ROWS = 3000
MAX_VALUE = 64 * 1024
MAX_FILE = 64 * 1024 * 1024
SECRET = re.compile(r"(password|passphrase|secret|private-key|pre-shared-key|preshared-key|authentication-key|"
                    r"md5-key|auth-key|encryption-key|^pin$|token|^key$)", re.I)
# Perintah yang hanya membaca atau menguji: dijalankan tanpa dialog konfirmasi.
SAFE = {"/ping", "/tool/ping", "/tool/traceroute", "/tool/torch", "/tool/profile", "/tool/ip-scan", "/tool/ping-speed",
        "/interface/monitor-traffic", "/interface/ethernet/monitor", "/system/resource/monitor",
        "/system/package/update/check-for-updates", "/interface/wireless/monitor", "/interface/wifi/monitor"}
BUILTIN = {"print", "get", "find", "add", "set", "remove", "edit", "export", "enable", "disable", "unset", "move",
           "comment", "listen", "getall"}
DANGER = [
    (r"^/system/reset-configuration", "Seluruh konfigurasi router akan dihapus dan router menyala ulang."),
    (r"^/system/shutdown", "Router akan mati dan hanya bisa dinyalakan lagi di lokasi."),
    (r"^/system/reboot", "Router akan menyala ulang. Semua koneksi lewat router ini terputus sementara."),
    (r"^/system/backup/load", "Konfigurasi saat ini diganti isi backup dan router menyala ulang."),
    (r"^/import", "File akan dijalankan sebagai perintah konfigurasi."),
    (r"^/system/package", "Perubahan paket baru berlaku setelah router menyala ulang, dan install bisa langsung me-reboot."),
    (r"^/system/routerboard/(upgrade|settings)", "Firmware atau pengaturan boot berubah pada reboot berikutnya."),
    (r"^/tool/bandwidth-test", "Uji bandwidth memenuhi link dan bisa mengganggu pengguna."),
    (r"^/disk/format|^/system/(format|check-disk)", "Data di disk router bisa hilang."),
    (r"^/(ip|ipv6)/service", "Aplikasi terhubung lewat service di menu ini. Salah ubah bisa memutus koneksinya."),
    (r"^/user", "Perubahan user, grup, atau policy bisa membuat aplikasi atau Anda tidak bisa masuk."),
    (r"^/certificate", "Bila sertifikat service aplikasi berubah, koneksi berhenti sampai sidik jarinya disetujui lagi."),
    (r"^/interface/(bridge|vlan|bonding|list|ethernet/switch)", "Perubahan di lapisan 2 bisa memutus jalur aplikasi ke router."),
    (r"^/ip/(settings|dhcp-client)|^/routing|^/ip/vrf|^/ip/ipsec/policy", "Perubahan ini bisa mengubah jalur router ke aplikasi."),
]


class NotFound(Exception):
    pass


def check_path(path):
    if not isinstance(path, str) or len(path) > 200 or not PATH.match(path):
        raise config.Invalid("Alamat menu tidak sah.")
    return path


def is_v6(version):
    return str(version or "").startswith("6.")


def _inspect(c, request, path="", **extra):
    body = {"request": request, **extra}
    if path:
        body["path"] = path.strip("/").replace("/", ",")
    rows = c.post("/console/inspect", body)
    return rows if isinstance(rows, list) else []


def _no_inspect(e):
    return e.kind == "request" and ("no such command" in e.message or "unknown parameter" in e.message)


def node(c, path, v6):
    """{dirs, cmds, source}: isi satu menu."""
    if not v6:
        try:
            rows = [r for r in _inspect(c, "child", path) if r.get("type", "child") == "child"]
            return {"dirs": [r["name"] for r in rows if r.get("node-type") in ("dir", "path")],
                    "cmds": [r["name"] for r in rows if r.get("node-type") == "cmd"], "source": "router"}
        except RosError as e:
            if not _no_inspect(e):
                raise
    dirs, cmds = catalog.node(path)
    return {"dirs": dirs, "cmds": cmds, "source": "katalog"}


def arguments(c, path, command, v6):
    if not WORD.match(command):
        raise config.Invalid("Perintah tidak sah.")
    if not v6:
        try:
            full = f"{path}/{command}"
            names = [r["name"] for r in _inspect(c, "child", full)
                     if r.get("node-type") == "arg" and r.get("type", "child") == "child"]
            try:
                text = {r.get("symbol"): r.get("text", "") for r in _inspect(c, "syntax", full) if r.get("symbol")}
            except RosError as e:
                if e.kind != "request":
                    raise
                text = {}
            return [{"name": n, "help": text.get(n, "")} for n in names]
        except RosError as e:
            if not _no_inspect(e):
                raise
    return [{"name": n, "help": ""} for n in catalog.arguments(path, command)]


def suggestions(c, path, command, arg, v6):
    """Nilai yang ditawarkan konsol untuk satu parameter, misalnya nama interface atau action."""
    if v6 or not WORD.match(command) or not WORD.match(arg):
        return []
    line = f"{path}/{command} {arg}="
    out = []
    for r in _inspect(c, "completion", input=line):
        v = r.get("completion", "")
        if yes(r.get("show")) and r.get("style") != "syntax-meta" and v.strip() and int(r.get("offset") or 0) >= len(line):
            out.append(v)
    return out[:500]


def read(c, path, match=None):
    """{kind: table|settings, rows, total, truncated}."""
    total = None
    if not match:
        try:
            reply = c.post(path + "/print", {"count-only": ""})
            reply = reply[0] if isinstance(reply, list) and reply else reply
            total = int((reply or {}).get("ret", 0))
        except (RosError, ValueError, AttributeError, TypeError) as e:
            if isinstance(e, RosError) and e.kind != "request":
                raise
    if total and total > MAX_ROWS:
        return {"kind": "table", "rows": [], "total": total, "truncated": True}
    # Isi file bisa besar dan tidak dibutuhkan di daftar.
    props = "name,type,size,creation-time,last-modified" if path == "/file" else None
    if match:
        if not WORD.match(match[0]) or len(match[1]) > 255:
            raise config.Invalid("Filter tidak sah.")
        data = c.query(path, [f"{match[0]}={match[1]}"], props)
    else:
        data = c.get(path, props)
    if isinstance(data, dict):
        return {"kind": "settings", "rows": [data]}
    data = data or []
    if len(data) == 1 and ".id" not in data[0] and path not in ("/log", "/file"):
        return {"kind": "settings", "rows": data}
    return {"kind": "table", "rows": data[:MAX_ROWS], "total": total if total is not None else len(data),
            "truncated": len(data) > MAX_ROWS}


# -- perubahan ---------------------------------------------------------------------
def clean_fields(fields):
    if not isinstance(fields, dict) or len(fields) > 200:
        raise config.Invalid("Data tidak sah.")
    out = {}
    for k, v in fields.items():
        if not isinstance(k, str) or not WORD.match(k) or k.startswith("."):
            raise config.Invalid(f"Nama field tidak sah: {k}")
        v = {True: "yes", False: "no"}.get(v, v) if isinstance(v, bool) else str(v)
        if len(v) > MAX_VALUE or "\0" in v:
            raise config.Invalid(f"Nilai {k} terlalu panjang atau tidak sah.")
        out[k] = v
    return out


def hide(fields):
    return {k: "********" if SECRET.search(k) and v else v for k, v in fields.items()}


def hide_script(text):
    """Menyamarkan nilai rahasia dalam perintah terminal sebelum dicatat."""
    return re.sub(r'([\w-]*(?:password|passphrase|secret|-key|token)[\w-]*=)("(?:[^"\\]|\\.)*"|[^\s\]}]+)', r"\1********", text, flags=re.I)


def to_cli(path, action, ids, fields, unset=(), destination=None, command=None):
    menu = "/" + path.strip("/").replace("/", " ")
    args = " ".join(f"{k}={config.quote(v)}" if v != "" or action != "command" else k for k, v in hide(fields).items())
    target = ",".join(ids)
    if action == "add":
        return f"{menu} add {args}".rstrip()
    if action == "remove":
        return f"{menu} remove {target}"
    if action == "move":
        return f"{menu} move {target} destination={destination or 'akhir'}"
    if action == "command":
        return " ".join(x for x in (f"{menu} {command}" if path else f"/{command}", target, args) if x)
    lines = [" ".join(x for x in (f"{menu} set", target, args) if x)] if fields else []
    lines += [f"{menu} unset {target} value-name={u}" if target else f'{menu} set {u}=""' for u in unset]
    return "\n".join(lines)


def warnings(c, host, path, action, items, fields, command=None, count=0):
    full = f"{path}/{command}" if command else path
    cosmetic = action == "set" and set(fields) == {"comment"}
    if cosmetic or full in SAFE:
        return []
    out = [text for pattern, text in DANGER if re.search(pattern, full)]
    if path in ("/ip/firewall/filter", "/ip/firewall/raw", "/ip/firewall/nat", "/ipv6/firewall/filter"):
        chains = {fields.get("chain")} | {i.get("chain") for i in items}
        if chains & {"input", "output", "prerouting", "dstnat"}:
            out.append("Aturan di chain ini juga dilewati koneksi aplikasi ke router. Aturan yang salah bisa menguncinya.")
    norm = {k: {"yes": "true", "no": "false"}.get(v, v) if k == "disabled" else v for k, v in fields.items()}
    if action in ("add", "set", "remove"):
        act = "delete" if action == "remove" else action
        menu = {"/ip/address": "address", "/ip/route": "route"}.get(path)
        if menu:
            for item in items or [None]:
                out += config.warnings(c, host, menu, act, item, norm)
        elif path.startswith("/interface"):
            off = {"disabled": "true"} if action == "remove" else norm
            for item in items:
                if item.get("name"):
                    out += config.warnings(c, host, "interface", "set", item, off)
    if action == "remove" and count > 1:
        out.append(f"{count} item akan dihapus sekaligus.")
    return list(dict.fromkeys(out))


def items(c, path, ids):
    out = []
    for i in ids:
        row = c.get(f"{path}/{i}")
        row = row[0] if isinstance(row, list) and row else row
        if not row:
            raise NotFound
        out.append(row)
    return out


def apply(c, path, action, ids, fields, unset, destination, command, v6):
    if action == "add":
        return c.post(path + "/add", fields)
    if action == "remove":
        return c.post(path + "/remove", {".id": ",".join(ids)})
    if action == "move":
        body = {"destination": destination} if destination else {}
        return c.post(path + "/move", {"numbers" if v6 else ".id": ",".join(ids), **body})
    if action == "command":
        return c.command(f"{path}/{command}", {**({"numbers": ",".join(ids)} if ids else {}), **fields})
    target = {".id": ",".join(ids)} if ids else {}
    if fields:
        c.post(path + "/set", {**target, **fields})
    for name in unset:
        try:
            if not ids:
                raise RosError("no such command", "request")
            for i in ids:
                c.post(path + "/unset", {".id": i, "value-name": name})
        except RosError as e:
            if not _no_inspect(e):
                raise
            c.post(path + "/set", {**target, name: ""})     # menu tanpa perintah unset
    return None


# -- terminal & file -----------------------------------------------------------------
def execute(c, script, v6):
    if not v6:
        reply = c.command("/execute", {"script": script, "as-string": ""})
        reply = reply[0] if isinstance(reply, list) and reply else reply or {}
        return reply.get("ret", "")
    # v6 tidak mengembalikan keluaran, jadi ditampung di file sementara (terbaca sampai 4 KB).
    name = f"nms-terminal-{int(time.time())}"
    c.post("/execute", {"script": script, "file": name})
    text, found = "", None
    for wait in (0.4, 0.6, 1, 2, 3):
        time.sleep(wait)
        rows = c.query("/file", [f"name={name}.txt"], "name,size,contents")
        if rows and rows[0].get("contents", "") == text and text:
            break
        if rows:
            found, text = rows[0], rows[0].get("contents", "")
    if found:
        c.post("/file/remove", {".id": found[".id"]})
        if not text and int(found.get("size") or 0) > 4096:
            text = "(Keluaran lebih dari 4 KB, batas baca file di RouterOS v6. Persempit perintahnya.)"
    return text


def download(c, name, v6):
    rows = c.query("/file", [f"name={name}"], "name,size,type")
    if not rows:
        raise NotFound
    if v6:
        rows = c.query("/file", [f"name={name}"], "name,size,contents")
        if not rows[0].get("contents") and rows[0].get("size") not in ("0", ""):
            raise config.Invalid("RouterOS v6 hanya bisa mengirim file teks sampai 4 KB lewat API. Ambil file ini lewat "
                                 "WinBox atau FTP.")
        return rows[0].get("contents", "").encode()
    try:
        size = int(rows[0].get("size", ""))
    except ValueError:
        raise config.Invalid("Item ini bukan file yang bisa diunduh.")
    if size > MAX_FILE:
        raise config.Invalid("File lebih dari 64 MB. Ambil lewat WinBox atau FTP.")
    parts = []
    for offset in range(0, size, 32768):
        reply = c.post("/file/read", {"file": name, "chunk-size": "32768", "offset": str(offset)})
        parts.append((reply[0] if isinstance(reply, list) and reply else reply or {}).get("data", ""))
    text = "".join(parts)
    for codec, errors in (("utf-8", "surrogateescape"), ("latin-1", "strict")):
        try:
            raw = text.encode(codec, errors)
        except UnicodeEncodeError:
            continue
        if len(raw) == size:
            return raw
    # Lebih baik gagal daripada menyerahkan backup yang rusak.
    raise config.Invalid("Isi file tidak terbaca utuh lewat API, jadi unduhan dibatalkan. Ambil file ini lewat WinBox.")


def upload(c, name, data, allowed):
    """Router mengambil file dari komputer ini lewat /tool/fetch; API tidak punya cara mengunggah file biner."""
    served = threading.Event()
    token = secrets.token_urlsafe(24)

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_GET(self):
            if self.client_address[0] not in allowed or not secrets.compare_digest(self.path, "/" + token):
                return self.send_error(404)
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            served.set()

    srv = ThreadingHTTPServer((c.local_ip, 0), H)
    srv.daemon_threads = True
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    try:
        c.command("/tool/fetch", {"url": f"http://{c.local_ip}:{srv.server_address[1]}/{token}", "mode": "http",
                                  "dst-path": name})
    except RosError as e:
        if not served.is_set() and e.kind == "request":
            raise RosError("Router tidak bisa mengambil file dari komputer ini. Izinkan Python di Windows Firewall, dan "
                           f"pastikan user punya policy test dan ftp. ({e.message})", "request") from e
        raise
    finally:
        srv.shutdown()
        srv.server_close()
    if not served.is_set():
        raise RosError("Router tidak pernah mengambil filenya. Periksa Windows Firewall di komputer ini.", "request")
