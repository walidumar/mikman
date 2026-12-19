"""Klien API biner RouterOS (service api / api-ssl), untuk RouterOS v6.

Antarmukanya sama dengan RosClient (REST): get, get_list, post, request. Perintah
diterjemahkan ke kalimat API, dan perbedaan bentuk data v6 disamakan dengan v7.
"""
import hashlib
import re
import socket
import time

from .ros import NO_PERMISSION, RosClient, RosError, yes

MAX_WORD = 16 * 1024 * 1024


def encode_length(n):
    if n < 0x80:
        return bytes([n])
    if n < 0x4000:
        return (n | 0x8000).to_bytes(2, "big")
    if n < 0x200000:
        return (n | 0xC00000).to_bytes(3, "big")
    if n < 0x10000000:
        return (n | 0xE0000000).to_bytes(4, "big")
    return b"\xf0" + n.to_bytes(4, "big")


def read_length(read):
    b = read(1)[0]
    if b < 0x80:
        return b
    for mask, flag, extra in ((0xC0, 0x80, 1), (0xE0, 0xC0, 2), (0xF0, 0xE0, 3)):
        if b & mask == flag:
            return int.from_bytes(bytes([b & ~mask & 0xFF]) + read(extra), "big")
    if b == 0xF0:
        return int.from_bytes(read(4), "big")
    raise ConnectionError("jawaban API tidak dikenal")


def write_sentence(sock, words):
    data = [w.encode() for w in words]
    sock.sendall(b"".join(encode_length(len(w)) + w for w in data) + b"\0")


def read_sentence(read):
    words = []
    while True:
        n = read_length(read)
        if not n:
            return words
        if n > MAX_WORD:
            raise ConnectionError("jawaban API terlalu besar")
        raw = read(n)
        try:
            words.append(raw.decode())
        except UnicodeDecodeError:          # komentar lama di v6 sering memakai codepage Windows
            words.append(raw.decode("cp1252", "replace"))


class _Conn:
    def __init__(self, sock):
        self.sock = sock
        self.file = sock.makefile("rb")

    def read(self, n):
        data = self.file.read(n)
        if len(data) < n:
            raise ConnectionResetError("koneksi ditutup router")
        return data

    def talk(self, words, seconds=None):
        """Mengembalikan (baris !re, atribut !done, atribut !trap atau None).

        Dengan `seconds`, perintah tanpa akhir (monitor, torch) dihentikan dan hasil sejauh itu dikembalikan.
        """
        end = time.monotonic() + seconds if seconds else None
        write_sentence(self.sock, words)
        rows, trap = [], None
        while True:
            if end:
                left = end - time.monotonic()
                if left <= 0:
                    return rows, {"stopped": "1"}, trap
                self.sock.settimeout(left)
            try:
                sentence = read_sentence(self.read)
            except TimeoutError:
                if end and rows:
                    return rows, {"stopped": "1"}, trap
                raise
            if not sentence:
                continue
            kind, attrs = sentence[0], {}
            for w in sentence[1:]:
                if w.startswith("="):
                    k, _, v = w[1:].partition("=")
                    attrs[k] = v
            if kind == "!re":
                rows.append(attrs)
            elif kind == "!trap":
                trap = trap or attrs
            elif kind == "!fatal":
                raise ConnectionResetError(" ".join(sentence[1:]) or "router menutup sesi")
            elif kind == "!done":
                return rows, attrs, trap

    def close(self):
        for c in (self.file, self.sock):
            try:
                c.close()
            except OSError:
                pass


class ApiClient(RosClient):
    def __init__(self, host, port, tls, username, password, fingerprint=None, timeout=8):
        super().__init__(host, port, tls, username, password, fingerprint, timeout)
        self._login = (username, password)
        self._major = None
        self.service = "api-ssl" if self.tls else "api"

    def _connect(self):
        sock = socket.create_connection((self.host, self.port), self.timeout)
        conn = None
        try:
            if self.tls:
                ctx = self._tls_context()
                # v6 lama hanya punya cipher RSA/AES-CBC. Cipher anonim tetap ditolak.
                ctx.set_ciphers("HIGH:!aNULL:!eNULL:@SECLEVEL=1")
                sock = ctx.wrap_socket(sock)
            self.local_ip = sock.getsockname()[0]
            if self.tls:
                self._check_certificate(sock)
            conn = _Conn(sock)
            self._sign_in(conn)
            return conn
        except BaseException:
            (conn or sock).close()
            raise

    def _sign_in(self, conn):
        user, password = self._login
        _, done, trap = conn.talk(["/login", f"=name={user}", f"=password={password}"])
        if not trap and "ret" in done:       # sebelum 6.43: tantangan MD5
            digest = hashlib.md5(b"\0" + password.encode() + bytes.fromhex(done["ret"])).hexdigest()
            _, _, trap = conn.talk(["/login", f"=name={user}", f"=response=00{digest}"])
        if trap:
            raise RosError("Login ditolak router. Periksa username, password, policy api pada grup, "
                           "dan batasan alamat user.", "auth")

    # -- terjemahan perintah ----------------------------------------------------
    def get(self, path, proplist=None, **match):
        return self.request("GET", path, {"props": proplist, "match": {k.replace("_", "-"): v for k, v in match.items()}})

    def query(self, path, words, proplist=None):
        return self.request("QUERY", path, {"words": words, "props": proplist})

    def command(self, path, body):
        return self.request("COMMAND", path, body)

    def _send(self, method, path, body):
        talk = self._conn.talk
        if method == "COMMAND":
            reply = talk([path] + [f"={k}={v}" for k, v in body.items()], seconds=55)
            if "stopped" in reply[1]:
                self._drop()                 # sisa keluaran di koneksi ini tidak dipakai lagi
            return 200, reply + (None,)
        if method == "QUERY":
            props = ["=.proplist=.id," + body["props"]] if body["props"] else []
            return 200, talk([path + "/print"] + props + ["?" + w for w in body["words"]]) + (path,)
        base, _, last = path.rpartition("/")
        item = last if last.startswith("*") else None
        menu = base if item else path
        body = dict(body or {})
        if method == "GET":
            words = [menu + "/print"]
            if body.get("props"):
                # API hanya menyertakan .id bila diminta.
                props = [".id"] + [p for p in body["props"].split(",") if p != ".id"]
                if menu == "/ip/route":
                    props.append("gateway-status")
                words.append("=.proplist=" + ",".join(props))
            match = {".id": item} if item else body["match"]
            return 200, talk(words + [f"?{k}={v}" for k, v in match.items()]) + (menu,)
        if method == "DELETE":
            return 200, talk([menu + "/remove", "=.id=" + item]) + (menu,)
        if method == "POST":
            return 200, talk([path] + [f"={k}={v}" for k, v in body.items()]) + (None,)
        if "disabled" in body:
            body["disabled"] = "yes" if yes(body["disabled"]) else "no"
        # Di v6 "tanpa pengecekan gateway" berarti propertinya tidak ada, bukan bernilai none.
        unset = body.get("check-gateway") == "none" and self._is_v6()
        if unset:
            del body["check-gateway"]
        reply = ([], {}, None)
        if method == "PUT":
            reply = talk([menu + "/add"] + [f"={k}={v}" for k, v in body.items()])
        elif body:
            reply = talk([menu + "/set", "=.id=" + item] + [f"={k}={v}" for k, v in body.items()])
        if unset and item and not reply[2]:
            reply = talk([menu + "/unset", "=.id=" + item, "=value-name=check-gateway"])
        return 200, reply + (menu,)

    def _is_v6(self):
        if self._major is None:
            rows, _, _ = self._conn.talk(["/system/resource/print", "=.proplist=version"])
            self._major = rows[0].get("version", "").split(".")[0] if rows else ""
        return self._major == "6"

    @staticmethod
    def _decode(status, reply):
        rows, done, trap, menu = reply
        if trap:
            text = trap.get("message", "")
            if "not enough permissions" in text or "not allowed" in text:
                raise RosError(NO_PERMISSION, "denied")
            raise RosError(f"Router menolak: {text or 'tanpa keterangan'}", "request")
        if menu == "/ip/route":
            for r in rows:
                if "gateway-status" in r:
                    r.setdefault("immediate-gw", immediate_gateway(r.pop("gateway-status")))
        return {"ret": done["ret"]} if "ret" in done and not rows else rows


def immediate_gateway(status):
    """'10.0.0.1 reachable via  ether1' (v6) -> '10.0.0.1%ether1' (v7)."""
    out = []
    for part in status.split(","):
        m = re.fullmatch(r"\s*(.+?)\s+(?:recursive via\s+(\S+)\s+(.+?)|reachable via\s+(.+?)|reachable)\s*", part)
        if m:
            gw, hop, hop_iface, iface = m.groups()
            out.append(f"{hop}%{hop_iface}" if hop else f"{gw.split('%')[0]}%{iface}" if iface else gw)
    return ",".join(out)


def make_client(row, password, **kw):
    cls = ApiClient if row["proto"] == "api" else RosClient
    return cls(row["host"], row["port"], row["tls"], row["username"], password, **kw)
