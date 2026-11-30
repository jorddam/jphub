"""A read-only copy of the data that a device opens with a passphrase instead of a token.

Every file is encrypted before it leaves the private data repo, so the copy can sit on a public
page. The hub's lib/view.js reads it. The format is written here and there, and the two must agree.

  keys   master = PBKDF2-HMAC-SHA256(passphrase, salt, iterations), 32 bytes
         enc, mac, name = HMAC-SHA256(master, "jphub-view enc" | "jphub-view mac" | "jphub-view name")
  file   "JV1" | flags (bit 0: gzip) | nonce (12 bytes) | AES-256-CTR(enc, body) | tag (32 bytes)
         nonce = HMAC(mac, "nonce\\0" path "\\0" flags body)[:12]
                 so a file that hasn't changed encrypts to the same bytes and git sees no change
         tag   = HMAC(mac, "file\\0" path "\\0" header ciphertext)
  name   hex(HMAC(name, path))[:32] + ".bin"
  index  the list of what is published, { "v": 1, "files": { path: nonce as hex } }, at the path "@index"
  meta.json  not secret: the salt and the iteration count, which a device needs before it can make the keys

AES comes from the openssl program: Python has none of its own, and the jobs take no dependencies.
"""
import base64
import hashlib
import hmac
import json
import os
import shutil
import struct
import subprocess
import unicodedata
import zlib

ITERATIONS = 600000
MIN_LENGTH = 12
INDEX = "@index"
# The folders of the data repo that the hub reads. Requests waiting in the outbox and the
# repo's own settings stay behind.
PUBLISH = ("snapshots", "static", "covers", "state", "notebook")
GYOKAN_PATH = "_gyokan-sync/gyokan.json"
# What the hub shows from Gyokan's sync file. The rest (reading positions, settings, logs) stays behind.
GYOKAN_FIELDS = {
    "quotes": ("id", "text", "book", "added"),
    "notes": ("id", "book", "hand", "comment", "added"),
    "vocab": ("id", "word", "read", "gloss", "sent", "book", "added"),
}
README = "Encrypted data for a private app. There is nothing to read here without its passphrase.\n"


def find_openssl():
    for path in (os.environ.get("OPENSSL"), shutil.which("openssl"), r"C:\Program Files\Git\usr\bin\openssl.exe"):
        if path and os.path.isfile(path):
            return path
    raise SystemExit("openssl was not found (set OPENSSL to its path)")


def normal(passphrase):
    return unicodedata.normalize("NFKC", (passphrase or "").strip())


def derive(passphrase, salt, iterations=ITERATIONS):
    return hashlib.pbkdf2_hmac("sha256", normal(passphrase).encode("utf-8"), salt, iterations, 32)


def _mac(key, *parts):
    return hmac.new(key, b"".join(parts), hashlib.sha256).digest()


class Keys:
    def __init__(self, master):
        self.enc, self.mac, self.name = (_mac(master, b"jphub-view " + label) for label in (b"enc", b"mac", b"name"))


def name_of(keys, path):
    return _mac(keys.name, path.encode("utf-8")).hex()[:32] + ".bin"


def gzip_bytes(data):
    """gzip with a fixed header, so the same input gives the same bytes on any Python."""
    c = zlib.compressobj(9, zlib.DEFLATED, -15)
    return (b"\x1f\x8b\x08\x00\x00\x00\x00\x00\x02\xff" + c.compress(data) + c.flush()
            + struct.pack("<II", zlib.crc32(data) & 0xFFFFFFFF, len(data) & 0xFFFFFFFF))


def aes_ctr(key, nonce, data, openssl):
    """Encrypts or decrypts (in CTR mode they are the same operation)."""
    if not data:
        return b""
    proc = subprocess.run([openssl, "enc", "-aes-256-ctr", "-K", key.hex(), "-iv", (nonce + b"\0\0\0\0").hex()],
                          input=data, capture_output=True)
    if proc.returncode or len(proc.stdout) != len(data):
        raise RuntimeError("openssl failed: " + proc.stderr.decode("utf-8", "replace")[-300:])
    return proc.stdout


def header(keys, path, data):
    """The first 16 bytes of the file, and the bytes that get encrypted."""
    flags = 1 if path == INDEX or path.endswith(".json") else 0
    body = gzip_bytes(data) if flags else data
    nonce = _mac(keys.mac, b"nonce\0", path.encode("utf-8"), b"\0", bytes([flags]), body)[:12]
    return b"JV1" + bytes([flags]) + nonce, body


def _tag(keys, path, sealed):
    return _mac(keys.mac, b"file\0", path.encode("utf-8"), b"\0", sealed)


def seal(keys, path, data, openssl):
    head, body = header(keys, path, data)
    sealed = head + aes_ctr(keys.enc, head[4:], body, openssl)
    return sealed + _tag(keys, path, sealed)


def open_file(keys, path, blob, openssl):
    if len(blob) < 48 or blob[:3] != b"JV1" or not hmac.compare_digest(blob[-32:], _tag(keys, path, blob[:-32])):
        raise ValueError("not a file made with this passphrase for this path")
    body = aes_ctr(keys.enc, blob[4:16], blob[16:-32], openssl)
    return zlib.decompress(body, 31) if blob[3] & 1 else body


def trim_gyokan(raw):
    try:
        g = json.loads(raw.decode("utf-8-sig"))
    except ValueError:
        return None
    if not isinstance(g, dict) or g.get("app") != "gyokan":
        return None
    out = {"app": "gyokan", "summaries": g.get("summaries") or [], "points": g.get("points") or []}
    for store, keep in GYOKAN_FIELDS.items():
        rows = g.get(store) if isinstance(g.get(store), list) else []
        out[store] = [{k: r[k] for k in keep if k in r} for r in rows if isinstance(r, dict)]
    return json.dumps(out, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")


def collect(data_dir, gyokan=None):
    """{ path: bytes } for everything that gets published."""
    files = {}
    for top in PUBLISH:
        for folder, folders, names in os.walk(os.path.join(data_dir, top)):
            folders[:] = [f for f in folders if not f.startswith((".", "_"))]
            for name in names:
                if name.startswith("."):
                    continue
                full = os.path.join(folder, name)
                with open(full, "rb") as f:
                    files[os.path.relpath(full, data_dir).replace(os.sep, "/")] = f.read()
    if gyokan and os.path.isfile(gyokan):
        with open(gyokan, "rb") as f:
            trimmed = trim_gyokan(f.read())
        if trimmed:
            files[GYOKAN_PATH] = trimmed
    return files


def _meta(out_dir, iterations):
    """The salt stays the same from run to run, so a device that has the passphrase keeps working."""
    try:
        with open(os.path.join(out_dir, "meta.json"), encoding="utf-8") as f:
            meta = json.load(f)
        salt = base64.b64decode(meta["salt"])
        if meta.get("v") == 1 and len(salt) >= 16 and isinstance(meta.get("iter"), int) and meta["iter"] >= 1:
            return meta, salt
    except (OSError, ValueError, KeyError, TypeError):
        pass
    salt = os.urandom(16)
    return {"v": 1, "kdf": "PBKDF2-HMAC-SHA256", "iter": iterations or ITERATIONS,
            "salt": base64.b64encode(salt).decode("ascii")}, salt


def _write(path, data):
    try:
        with open(path, "rb") as f:
            if f.read() == data:
                return False
    except OSError:
        pass
    with open(path, "wb") as f:
        f.write(data)
    return True


def run(data_dir, out_dir, passphrase, gyokan=None, openssl=None, iterations=None):
    if len(normal(passphrase)) < MIN_LENGTH:
        raise SystemExit("VIEW_PASSPHRASE must be at least %d characters" % MIN_LENGTH)
    openssl = openssl or find_openssl()
    os.makedirs(out_dir, exist_ok=True)
    meta, salt = _meta(out_dir, iterations)
    keys = Keys(derive(passphrase, salt, meta["iter"]))
    wanted, written = set(), 0

    def put(path, data):
        nonlocal written
        head, body = header(keys, path, data)
        name = name_of(keys, path)
        wanted.add(name)
        target = os.path.join(out_dir, name)
        try:                                    # already published and unchanged: leave the file alone
            with open(target, "rb") as f:
                old = f.read()
        except OSError:
            old = b""
        if not (old[:16] == head and len(old) == 48 + len(body) and hmac.compare_digest(old[-32:], _tag(keys, path, old[:-32]))):
            sealed = head + aes_ctr(keys.enc, head[4:], body, openssl)
            with open(target, "wb") as f:
                f.write(sealed + _tag(keys, path, sealed))
            written += 1
        return head[4:].hex()

    files = collect(data_dir, gyokan)
    index = {path: put(path, files[path]) for path in sorted(files)}
    put(INDEX, json.dumps({"v": 1, "files": index}, sort_keys=True, separators=(",", ":")).encode("utf-8"))

    removed = 0
    for name in os.listdir(out_dir):
        if name.endswith(".bin") and name not in wanted:
            os.remove(os.path.join(out_dir, name))
            removed += 1
    _write(os.path.join(out_dir, "meta.json"), (json.dumps(meta, sort_keys=True, indent=1) + "\n").encode("utf-8"))
    _write(os.path.join(out_dir, ".nojekyll"), b"")
    _write(os.path.join(out_dir, "README.md"), README.encode("utf-8"))
    return {"files": len(files), "written": written, "removed": removed}
