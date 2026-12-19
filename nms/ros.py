"""Klien REST API RouterOS v7 (https://<router>/rest)."""
import base64
import hashlib
import http.client
import json
import socket
import ssl
import threading
from urllib.parse import quote


NO_PERMISSION = ("User router tidak punya izin untuk perintah ini. Tambahkan policy yang diperlukan lewat Pengaturan, "
                 "bagian skrip hak akses.")


class RosError(Exception):
    """Kesalahan saat bicara dengan router. `kind`: net | cert | auth | denied | request."""

    def __init__(self, message, kind="request", status=None):
        super().__init__(message)
        self.message, self.kind, self.status = message, kind, status


class RosClient:
    """Satu koneksi keep-alive ke satu router.

    RouterOS menjalankan request dari user yang sama satu per satu, jadi
    semua panggilan diserialkan dengan lock.
    """

    def __init__(self, host, port, tls, username, password, fingerprint=None, timeout=8):
        self.host, self.port, self.tls = host, int(port), bool(tls)
        self.fingerprint = fingerprint or None
        self.seen_fingerprint = None
        self.local_ip = None
        self.timeout = timeout
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self._auth = "Basic " + token
        self._conn = None
        self._lock = threading.Lock()
        self.service = "www-ssl" if self.tls else "www"

    # -- koneksi ---------------------------------------------------------
    @staticmethod
    def _tls_context():
        # Sertifikat router umumnya self-signed, jadi identitas router
        # dijaga dengan sidik jari (pinning), bukan rantai CA.
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        return ctx

    def _check_certificate(self, sock):
        """Dipanggil SEBELUM username/password dikirim."""
        der = sock.getpeercert(True)
        self.seen_fingerprint = hashlib.sha256(der).hexdigest() if der else None
        if self.fingerprint and self.seen_fingerprint != self.fingerprint:
            raise RosError(
                "Sertifikat router berubah dari yang tersimpan. Bila Anda memang mengganti "
                "sertifikatnya, buka Pengaturan router, tes koneksi, lalu simpan.", "cert")

    def _connect(self):
        if self.tls:
            conn = http.client.HTTPSConnection(self.host, self.port, timeout=self.timeout, context=self._tls_context())
        else:
            conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        conn.connect()
        self.local_ip = conn.sock.getsockname()[0]
        if self.tls:
            try:
                self._check_certificate(conn.sock)
            except RosError:
                conn.close()
                raise
        return conn

    def close(self):
        with self._lock:
            self._drop()

    def _drop(self):
        if self._conn:
            self._conn.close()
            self._conn = None

    # -- request ---------------------------------------------------------
    def request(self, method, path, body=None):
        with self._lock:
            reused = self._conn is not None
            # Perubahan konfigurasi selalu memakai koneksi baru dan tidak pernah
            # diulang otomatis, supaya tidak terkirim dua kali.
            if method in ("PUT", "PATCH", "DELETE") and reused:
                self._drop()
                reused = False
            for attempt in (0, 1):
                try:
                    if self._conn is None:
                        self._conn = self._connect()
                    status, raw = self._send(method, path, body)
                    break
                except RosError:
                    self._drop()
                    raise
                except (OSError, http.client.HTTPException) as e:
                    self._drop()
                    if method == "GET" and reused and attempt == 0 and not isinstance(e, TimeoutError):
                        reused = False
                        continue
                    raise RosError(_net_message(e, self), "net") from e
        return self._decode(status, raw)

    def _send(self, method, path, body):
        headers = {"Authorization": self._auth, "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        self._conn.request(method, "/rest" + path, body=data, headers=headers)
        resp = self._conn.getresponse()
        raw = resp.read()
        if resp.will_close:
            self._drop()
        return resp.status, raw

    @staticmethod
    def _decode(status, raw):
        data = None
        if raw:
            try:
                data = json.loads(raw.decode("utf-8", "surrogateescape"))
            except ValueError:
                if status < 400:
                    raise RosError("Jawaban bukan JSON. Pastikan ini router RouterOS v7.1 ke atas. "
                                   "Untuk v6, pilih protokol API.", "request", status)
        if status < 400:
            return data
        detail = data.get("detail", "") if isinstance(data, dict) else ""
        low = detail.lower()
        if status == 401:
            raise RosError("Login ditolak router. Periksa username, password, policy rest-api pada grup, "
                           "dan batasan alamat user.", "auth", status)
        if status == 403:
            raise RosError("REST API dimatikan untuk protokol ini di router.", "denied", status)
        if "not allowed" in low:
            raise RosError("Grup user di router belum punya policy api.", "denied", status)
        if "not enough permissions" in low:
            raise RosError(NO_PERMISSION, "denied", status)
        if "session closed" in low:
            raise RosError("Perintah melewati batas 60 detik milik REST API. Perkecil durasi atau jumlahnya.",
                           "request", status)
        if "missing or invalid resource identifier" in low:
            raise RosError("Router menolak: item tidak ditemukan, nilainya tidak sah, atau user tidak punya "
                           "policy write.", "request", status)
        if status == 404 and not detail:
            raise RosError("Item atau REST API tidak ditemukan di router. REST memerlukan RouterOS v7.1 "
                           "ke atas. Untuk v6, pilih protokol API.", "request", status)
        raise RosError(f"Router menolak: {detail or 'HTTP ' + str(status)}", "request", status)

    # -- pintasan --------------------------------------------------------
    def get(self, path, proplist=None, **match):
        params = [f"{quote(k.replace('_', '-'))}={quote(str(v), safe='')}" for k, v in match.items()]
        if proplist:
            params.append(".proplist=" + quote(proplist, safe=",.-"))
        return self.request("GET", path + ("?" + "&".join(params) if params else ""))

    def get_list(self, path, proplist=None, **match):
        data = self.get(path, proplist, **match)
        return data if isinstance(data, list) else [data] if data else []

    def post(self, path, body):
        return self.request("POST", path, body)

    def query(self, path, words, proplist=None):
        """print dengan syarat, misalnya ["name=ether1"]."""
        body = {".query": words}
        if proplist:
            body[".proplist"] = proplist
        data = self.post(path + "/print", body)
        return data if isinstance(data, list) else [data] if data else []

    def command(self, path, body):
        """Perintah yang bisa berjalan lama, seperti ping atau torch."""
        return self.post(path, body)


def _net_message(e, c):
    where = f"{c.host}:{c.port}"
    if isinstance(e, (TimeoutError, socket.timeout)):
        return f"{where} tidak menjawab. Periksa alamat, firewall input, dan service {c.service}."
    if isinstance(e, ConnectionRefusedError):
        return f"{where} menolak koneksi. Service {c.service} mungkin belum aktif."
    if isinstance(e, socket.gaierror):
        return f"Nama host {c.host} tidak dapat ditemukan."
    if isinstance(e, ssl.SSLError):
        return f"TLS gagal ke {where}. Pastikan {c.service} di router sudah punya sertifikat."
    if isinstance(e, (ConnectionResetError, http.client.RemoteDisconnected)):
        return f"{where} memutus koneksi. Periksa batasan alamat pada service {c.service}."
    return f"Tidak dapat terhubung ke {where}: {e}"


def num(v, default=0):
    try:
        return int(v)
    except (TypeError, ValueError):
        return default


def yes(v):
    return v is True or v in ("true", "yes")
