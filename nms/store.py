"""Penyimpanan SQLite, enkripsi password router, dan password admin aplikasi."""
import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time

SCHEMA = """
CREATE TABLE IF NOT EXISTS settings (key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS routers (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  name TEXT NOT NULL, site TEXT NOT NULL DEFAULT '',
  host TEXT NOT NULL, port INTEGER NOT NULL, tls INTEGER NOT NULL DEFAULT 1,
  username TEXT NOT NULL, secret BLOB NOT NULL, fingerprint TEXT,
  wan TEXT NOT NULL DEFAULT '', in_total TEXT NOT NULL DEFAULT 'auto',
  proto TEXT NOT NULL DEFAULT 'rest');
CREATE TABLE IF NOT EXISTS samples (
  router_id INTEGER NOT NULL, ts INTEGER NOT NULL, counted INTEGER NOT NULL,
  rx_bps REAL, tx_bps REAL, rx_bytes INTEGER NOT NULL, tx_bytes INTEGER NOT NULL,
  cpu INTEGER, mem INTEGER, hosts INTEGER,
  PRIMARY KEY (router_id, ts)) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS samples_ts ON samples(ts);
CREATE TABLE IF NOT EXISTS events (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts INTEGER NOT NULL, router_id INTEGER,
  router TEXT NOT NULL DEFAULT '', level TEXT NOT NULL, kind TEXT NOT NULL, text TEXT NOT NULL);
"""
KEEP_SAMPLES = 31 * 86400
KEEP_EVENTS = 180 * 86400


class SecretBox:
    """Encrypt-then-MAC dengan HMAC-SHA256 sebagai keystream (pustaka standar saja).

    Kunci ada di file terpisah dari database, jadi database yang tersalin
    sendirian tidak membocorkan password router.
    """

    def __init__(self, key_path):
        if os.path.exists(key_path):
            with open(key_path, "rb") as f:
                key = f.read()
        else:
            key = secrets.token_bytes(32)
            fd = os.open(key_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(key)
        if len(key) != 32:
            raise SystemExit(f"File kunci rusak: {key_path}")
        self._enc = hmac.digest(key, b"enc", "sha256")
        self._mac = hmac.digest(key, b"mac", "sha256")

    def _stream(self, nonce, data):
        out = bytearray()
        for i in range(0, len(data), 32):
            block = hmac.digest(self._enc, nonce + (i // 32).to_bytes(8, "big"), "sha256")
            out += bytes(a ^ b for a, b in zip(data[i:i + 32], block))
        return bytes(out)

    def seal(self, text):
        nonce = secrets.token_bytes(16)
        ct = self._stream(nonce, text.encode())
        return nonce + ct + hmac.digest(self._mac, nonce + ct, "sha256")

    def open(self, blob):
        nonce, ct, tag = blob[:16], blob[16:-32], blob[-32:]
        if not hmac.compare_digest(tag, hmac.digest(self._mac, nonce + ct, "sha256")):
            raise ValueError("password tersimpan tidak cocok dengan data/secret.key")
        return self._stream(nonce, ct).decode()


class Store:
    ROUTER_FIELDS = ("name", "site", "host", "port", "tls", "username", "secret", "fingerprint", "wan", "in_total",
                     "proto")

    def __init__(self, data_dir):
        os.makedirs(data_dir, exist_ok=True)
        self.box = SecretBox(os.path.join(data_dir, "secret.key"))
        self.db = sqlite3.connect(os.path.join(data_dir, "nms.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        self.lock = threading.RLock()
        with self.lock, self.db:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            if "proto" not in [c["name"] for c in self.db.execute("PRAGMA table_info(routers)")]:
                self.db.execute("ALTER TABLE routers ADD COLUMN proto TEXT NOT NULL DEFAULT 'rest'")

    def q(self, sql, args=()):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args).fetchall()]

    def x(self, sql, args=()):
        with self.lock, self.db:
            return self.db.execute(sql, args)

    # -- pengaturan & admin ------------------------------------------------
    def get(self, key, default=None):
        r = self.q("SELECT value FROM settings WHERE key=?", (key,))
        return json.loads(r[0]["value"]) if r else default

    def set(self, key, value):
        self.x("INSERT INTO settings VALUES (?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
               (key, json.dumps(value)))

    def set_admin(self, user, password):
        salt = secrets.token_bytes(16)
        self.set("admin", {"user": user, "salt": salt.hex(), "hash": _scrypt(password, salt).hex()})

    def check_admin(self, user, password):
        a = self.get("admin")
        if not a:
            return False
        ok = hmac.compare_digest(_scrypt(password, bytes.fromhex(a["salt"])).hex(), a["hash"])
        return hmac.compare_digest(user.encode(), a["user"].encode()) and ok

    # -- router --------------------------------------------------------------
    def routers(self):
        return self.q("SELECT * FROM routers ORDER BY id")

    def router(self, rid):
        r = self.q("SELECT * FROM routers WHERE id=?", (rid,))
        return r[0] if r else None

    def save_router(self, rid, data):
        cols = [c for c in self.ROUTER_FIELDS if c in data]
        vals = [data[c] for c in cols]
        if rid is None:
            cur = self.x(f"INSERT INTO routers ({','.join(cols)}) VALUES ({','.join('?' * len(cols))})", vals)
            return cur.lastrowid
        self.x(f"UPDATE routers SET {','.join(c + '=?' for c in cols)} WHERE id=?", vals + [rid])
        return rid

    def delete_router(self, rid):
        with self.lock, self.db:
            self.db.execute("DELETE FROM samples WHERE router_id=?", (rid,))
            self.db.execute("DELETE FROM routers WHERE id=?", (rid,))

    # -- sampel & catatan ------------------------------------------------------
    def add_sample(self, *row):
        self.x("INSERT OR REPLACE INTO samples VALUES (?,?,?,?,?,?,?,?,?,?)", row)

    def prune(self):
        now = int(time.time())
        self.x("DELETE FROM samples WHERE ts<?", (now - KEEP_SAMPLES,))
        self.x("DELETE FROM events WHERE ts<?", (now - KEEP_EVENTS,))

    def event(self, level, kind, text, router=None):
        text = text[:4000].encode("utf-8", "replace").decode()      # nama dari router bisa memuat byte tak sah
        self.x("INSERT INTO events (ts,router_id,router,level,kind,text) VALUES (?,?,?,?,?,?)",
               (int(time.time()), router["id"] if router else None, router["name"] if router else "",
                level, kind, text))

    def series(self, rid, seconds, bucket):
        since = int(time.time()) - seconds
        where, args = ("counted=1", []) if rid is None else ("router_id=?", [rid])
        return self.q(
            f"""SELECT t, SUM(rx) rx, SUM(tx) tx, SUM(hosts) hosts, AVG(cpu) cpu, AVG(mem) mem FROM (
                  SELECT router_id, ts/?*? t, AVG(rx_bps) rx, AVG(tx_bps) tx, AVG(hosts) hosts,
                         AVG(cpu) cpu, AVG(mem) mem
                  FROM samples WHERE ts>=? AND {where} GROUP BY router_id, t)
                GROUP BY t ORDER BY t""", [bucket, bucket, since] + args)

    def volumes(self, since):
        """Total byte WAN per router sejak `since`, hanya menit yang ikut dihitung di `counted`."""
        rows = self.q("""SELECT router_id, SUM(rx_bytes) rx, SUM(tx_bytes) tx,
                         SUM(rx_bytes*counted) crx, SUM(tx_bytes*counted) ctx
                         FROM samples WHERE ts>=? GROUP BY router_id""", (int(since),))
        return {r["router_id"]: r for r in rows}


def _scrypt(password, salt):
    return hashlib.scrypt(password.encode(), salt=salt, n=2 ** 14, r=8, p=1, dklen=32)
