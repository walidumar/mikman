"""Membangun dist/RuangRouter-Setup-<versi>.exe dari Python di komputer ini dan csc.exe bawaan Windows.

    python installer/build.py
"""
import glob
import io
import os
import py_compile
import shutil
import struct
import subprocess
import sys
import tempfile
import zipfile
import zlib

VERSION = "1.2.1"
HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
PY = sys.base_prefix
TAG = f"python{sys.version_info.major}{sys.version_info.minor}"
DLLS = ["_socket.pyd", "select.pyd", "_ssl.pyd", "_hashlib.pyd", "_sqlite3.pyd", "unicodedata.pyd", "_queue.pyd", "_bz2.pyd",
        "_lzma.pyd", "_decimal.pyd", "_wmi.pyd", "pyexpat.pyd", "sqlite3.dll", "libssl-3.dll", "libcrypto-3.dll"]
SKIP = {"test", "tests", "idlelib", "tkinter", "turtledemo", "ensurepip", "site-packages", "__pycache__", "lib2to3", "venv",
        "pydoc_data", "turtle.py", "antigravity.py", "this.py"}

MANIFEST = """<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<assembly xmlns="urn:schemas-microsoft-com:asm.v1" manifestVersion="1.0">
  <trustInfo xmlns="urn:schemas-microsoft-com:asm.v3"><security><requestedPrivileges>
    <requestedExecutionLevel level="asInvoker" uiAccess="false"/></requestedPrivileges></security></trustInfo>
  <compatibility xmlns="urn:schemas-microsoft-com:compatibility.v1"><application>
    <supportedOS Id="{8e0f7a12-bfb3-4fe8-b9a5-48fd50a15a9a}"/></application></compatibility>
  <application xmlns="urn:schemas-microsoft-com:asm.v3"><windowsSettings>
    <dpiAware xmlns="http://schemas.microsoft.com/SMI/2005/WindowsSettings">true</dpiAware></windowsSettings></application>
  <dependency><dependentAssembly><assemblyIdentity type="win32" name="Microsoft.Windows.Common-Controls" version="6.0.0.0"
    processorArchitecture="*" publicKeyToken="6595b64144ccf1df" language="*"/></dependentAssembly></dependency>
</assembly>"""

# Bentuk yang sama dengan web/icon.svg, di kanvas 32x32: x, y, lebar, tinggi, warna.
SHAPES = [(0, 5, 32, 22, 0x23282B)]
for x, level in ((6, 4), (18, 2)):
    SHAPES += [(x, 13, 8, 8, 0x0B0D0E), (x + 2, 11, 4, 2, 0x0B0D0E), (x, 21 - level, 8, level, 0x338CED), (x, 8, 3, 1.6, 0x0AAC23)]


def pixels(size, sub=4):
    """Baris-baris RGBA, dengan penghalusan tepi."""
    def at(x, y):
        hit = None
        for i, (sx, sy, w, h, c) in enumerate(SHAPES):
            if sx <= x < sx + w and sy <= y < sy + h:
                if i == 0:      # sudut membulat
                    dx, dy = max(4 - x, x - 28, 0), max(9 - y, y - 23, 0)
                    if dx * dx + dy * dy > 16:
                        continue
                hit = c
        return hit
    rows = []
    for py in range(size):
        row = bytearray()
        for px in range(size):
            s = [at((px + (i + .5) / sub) * 32 / size, (py + (j + .5) / sub) * 32 / size) for i in range(sub) for j in range(sub)]
            on = [c for c in s if c is not None]
            n = len(on) or 1
            row += bytes([sum(c >> sh & 255 for c in on) // n for sh in (16, 8, 0)] + [len(on) * 255 // len(s)])
        rows.append(bytes(row))
    return rows


def ico():
    images = []
    for size in (16, 20, 24, 32, 48, 256):
        rows = pixels(size)
        if size == 256:
            chunk = lambda t, d: struct.pack(">I", len(d)) + t + d + struct.pack(">I", zlib.crc32(t + d))
            data = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", size, size, 8, 6, 0, 0, 0))
                    + chunk(b"IDAT", zlib.compress(b"".join(b"\0" + r for r in rows), 9)) + chunk(b"IEND", b""))
        else:
            bgra = b"".join(bytes(v for i in range(0, len(r), 4) for v in (r[i + 2], r[i + 1], r[i], r[i + 3])) for r in reversed(rows))
            mask = bytes((size + 31) // 32 * 4 * size)
            data = struct.pack("<IiiHHIIiiII", 40, size, size * 2, 1, 32, 0, len(bgra) + len(mask), 0, 0, 0, 0) + bgra + mask
        images.append((size, data))
    out, offset = struct.pack("<HHH", 0, 1, len(images)), 6 + 16 * len(images)
    for size, data in images:
        out += struct.pack("<BBBBHHII", size % 256, size % 256, 0, 0, 1, 32, len(data), offset)
        offset += len(data)
    return out + b"".join(d for _, d in images)


def stdlib():
    """Pustaka standar sebagai zip berisi .pyc, seperti paket embeddable resmi."""
    buf, lib = io.BytesIO(), os.path.join(PY, "Lib")
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z, tempfile.TemporaryDirectory() as tmp:
        for base, dirs, files in os.walk(lib):
            dirs[:] = sorted(d for d in dirs if d not in SKIP)
            for f in sorted(files):
                if f.endswith(".py") and f not in SKIP:
                    src, rel = os.path.join(base, f), os.path.relpath(os.path.join(base, f), lib)
                    pyc = py_compile.compile(src, os.path.join(tmp, "x.pyc"), rel, doraise=True,
                                             invalidation_mode=py_compile.PycInvalidationMode.UNCHECKED_HASH)
                    z.write(pyc, rel + "c")
    return buf.getvalue()


def csc(out, sources, work, *extra):
    compiler = os.path.join(os.environ["WINDIR"], r"Microsoft.NET\Framework64\v4.0.30319\csc.exe")
    r = subprocess.run([compiler, "/nologo", "/target:winexe", "/platform:anycpu", "/optimize+", "/codepage:65001", "/warnaserror+",
                        "/nowarn:1701", f"/out:{out}", f"/win32icon:{work}\\app.ico", f"/win32manifest:{work}\\app.manifest",
                        "/r:System.Windows.Forms.dll", "/r:System.Drawing.dll", "/r:Microsoft.CSharp.dll", "/r:System.Core.dll",
                        "/r:System.IO.Compression.dll", "/r:System.IO.Compression.FileSystem.dll", *extra,
                        *(os.path.join(HERE, s) for s in sources), f"{work}\\Info.cs"], capture_output=True, text=True, errors="replace")
    if r.returncode:
        sys.exit(r.stdout + r.stderr)


def main():
    if sys.platform != "win32" or struct.calcsize("P") != 8 or "ARM" in sys.version:
        sys.exit("Jalankan dengan Python Windows 64-bit (x64).")
    work = tempfile.mkdtemp(prefix="ruangrouter-")
    try:
        with open(f"{work}\\app.ico", "wb") as f:
            f.write(ico())
        with open(f"{work}\\app.manifest", "w", encoding="utf-8") as f:
            f.write(MANIFEST)
        with open(f"{work}\\Info.cs", "w", encoding="utf-8") as f:
            f.write("using System.Reflection;\n" + "".join(f'[assembly: {k}("{v}")]\n' for k, v in (
                ("AssemblyTitle", "Ruang Router"), ("AssemblyProduct", "Ruang Router"),
                ("AssemblyVersion", VERSION + ".0"), ("AssemblyFileVersion", VERSION + ".0"))))
        csc(f"{work}\\Ruang Router.exe", ["Launcher.cs", "Common.cs"], work)

        with zipfile.ZipFile(f"{work}\\isi.zip", "w", zipfile.ZIP_DEFLATED, compresslevel=9) as z:
            z.write(f"{work}\\Ruang Router.exe", "Ruang Router.exe")
            z.write(os.path.join(PY, "LICENSE.txt"), "LISENSI-PYTHON.txt")
            for f in ("python.exe", TAG + ".dll", "vcruntime140.dll", "vcruntime140_1.dll"):
                z.write(os.path.join(PY, f), "python/" + f)
            for f in DLLS:
                z.write(os.path.join(PY, "DLLs", f), "python/DLLs/" + f)
            z.writestr(f"python/{TAG}.zip", stdlib())
            # File ini membuat Python terisolasi: tidak membaca pemasangan Python lain atau variabel lingkungan.
            z.writestr(f"python/{TAG}._pth", f"{TAG}.zip\nDLLs\n..\\app\n")
            # Hanya file program; folder data tidak pernah ikut.
            for pattern in ("app.py", "README.md", "nms/*.py", "web/*"):
                for p in sorted(glob.glob(os.path.join(ROOT, pattern))):
                    z.write(p, "app/" + os.path.relpath(p, ROOT).replace("\\", "/"))

        os.makedirs(os.path.join(ROOT, "dist"), exist_ok=True)
        out = os.path.join(ROOT, "dist", f"RuangRouter-Setup-{VERSION}.exe")
        csc(out, ["Setup.cs", "Common.cs"], work, f"/resource:{work}\\isi.zip,isi.zip")
        print(f"{out} ({os.path.getsize(out) / 1e6:.1f} MB)")
    finally:
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main()
