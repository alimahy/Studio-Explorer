#!/usr/bin/env python3
"""
Studio Explorer — local backend
================================
Zero-dependency Python server (standard library only) that powers
studio-app.html. Run it, and it opens the explorer in your browser.

    python server.py

What the backend unlocks over the single-file version:
  * Launch files/folders in their native app (Photoshop, VS Code, …)
  * Reveal a file in Windows Explorer
  * Read .db / .sqlite files as real tables (built-in sqlite3)
  * Stream video/audio with HTTP Range support (instant seeking)
  * Browse the whole machine with no browser permission prompts

Binds to 127.0.0.1 only — nothing is exposed to your network.
"""
import os, sys, io, json, time, html, mimetypes, sqlite3, subprocess, threading, webbrowser, urllib.parse, urllib.request, zipfile, tarfile, socket, secrets, hashlib, shutil, glob, re, atexit
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOST = "127.0.0.1"
PORT = 8765
HERE = os.path.dirname(os.path.abspath(__file__))
FRONTEND = os.path.join(HERE, "studio-app.html")
TEXT_LIMIT = 2_000_000          # bytes returned for text preview
ROW_LIMIT = 5000                # sqlite rows per request

# LAN sharing / device tracking (set up in main())
TOKEN = None                    # access key required for non-loopback clients
SHARING = False
DEVICES = {}
DEV_LOCK = threading.Lock()

def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except Exception:
        return "127.0.0.1"
    finally:
        s.close()

mimetypes.add_type("font/woff2", ".woff2")
mimetypes.add_type("font/woff", ".woff")
mimetypes.add_type("font/ttf", ".ttf")
mimetypes.add_type("font/otf", ".otf")
mimetypes.add_type("image/svg+xml", ".svg")
mimetypes.add_type("text/markdown", ".md")

# vendored front-end libraries (downloaded once, then served offline)
VENDOR_DIR = os.path.join(HERE, "vendor")
VENDOR_MAP = {
    "three/": "https://unpkg.com/three@0.161.0/",
    "agpsd/": "https://unpkg.com/ag-psd@30.2.0/",
    "lottie/": "https://unpkg.com/lottie-web@5.12.2/build/player/",
}

def vendor_fetch(rest):
    """Serve a vendored lib file from local cache, downloading it on first use."""
    local = os.path.join(VENDOR_DIR, rest.replace("/", os.sep))
    if os.path.isfile(local):
        with open(local, "rb") as f:
            return f.read()
    upstream = None
    for pref, base in VENDOR_MAP.items():
        if rest.startswith(pref):
            upstream = base + rest[len(pref):]
            break
    if not upstream:
        raise FileNotFoundError("not an allowed vendor path")
    req = urllib.request.Request(upstream, headers={"User-Agent": "studio-explorer"})
    with urllib.request.urlopen(req, timeout=25) as r:
        data = r.read()
    os.makedirs(os.path.dirname(local), exist_ok=True)
    with open(local, "wb") as f:
        f.write(data)
    return data


def start_dir():
    for p in (r"D:\Workspace", os.path.join(os.path.expanduser("~"), "Desktop", "WorkSpace"), HERE):
        if os.path.isdir(p):
            return os.path.abspath(p)
    return os.path.abspath(os.path.expanduser("~"))

START = start_dir()

# ----------------------------------------------------------------------
# helpers
# ----------------------------------------------------------------------
def safe_dir(p):
    """Resolve a directory path, defaulting to START."""
    if not p:
        return START
    p = os.path.abspath(p)
    return p

def is_probably_text(sample: bytes) -> bool:
    if b"\x00" in sample:
        return False
    # if mostly printable / common control chars -> text
    if not sample:
        return True
    text_chars = bytes(range(32, 127)) + b"\n\r\t\f\b"
    nontext = sum(1 for b in sample if b not in text_chars)
    return nontext / len(sample) < 0.30

def open_native(path, app=None):
    """Open a file/folder in its native app (best effort, cross platform)."""
    try:
        if app:
            cmd = None
            a = app.lower()
            if a in ("vscode", "code", "vs code"):
                cmd = ["code", path]
            else:
                cmd = [app, path]
            try:
                subprocess.Popen(cmd, shell=(os.name == "nt"))
                return True, f"Launched {app}"
            except Exception as e:
                # fall through to default
                pass
        if os.name == "nt":
            os.startfile(path)                      # type: ignore[attr-defined]
        elif sys.platform == "darwin":
            subprocess.Popen(["open", path])
        else:
            subprocess.Popen(["xdg-open", path])
        return True, "Opened in default app"
    except Exception as e:
        return False, str(e)

def reveal(path):
    try:
        if os.name == "nt":
            subprocess.Popen(["explorer", "/select,", os.path.normpath(path)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", path])
        else:
            subprocess.Popen(["xdg-open", os.path.dirname(path)])
        return True, "Revealed"
    except Exception as e:
        return False, str(e)

def open_terminal(path, run=None):
    """Open a terminal at `path`; if `run` is given, run that command (e.g. 'claude')."""
    if not os.path.isdir(path):
        path = os.path.dirname(path) or path
    try:
        if os.name == "nt":
            wt = shutil.which("wt")
            if wt:
                args = [wt, "-d", path]
                if run:
                    args += ["cmd", "/k", run]
                subprocess.Popen(args)
            else:
                cmdstr = 'cd /d "%s"' % path + ((" && " + run) if run else "")
                subprocess.Popen(["cmd", "/k", cmdstr],
                                 creationflags=getattr(subprocess, "CREATE_NEW_CONSOLE", 0))
        elif sys.platform == "darwin":
            if run:
                subprocess.Popen(["osascript", "-e",
                                  'tell application "Terminal" to do script "cd \\"%s\\" && %s"' % (path, run)])
            else:
                subprocess.Popen(["open", "-a", "Terminal", path])
        else:
            term = (shutil.which("gnome-terminal") or shutil.which("x-terminal-emulator")
                    or shutil.which("konsole") or shutil.which("xterm"))
            if not term:
                return False, "No terminal emulator found"
            if run:
                subprocess.Popen([term, "--working-directory", path, "--", "bash", "-lc", run + "; exec bash"])
            else:
                subprocess.Popen([term, "--working-directory", path])
        return True, ("Opened terminal" + (" · " + run if run else ""))
    except Exception as e:
        return False, str(e)

def list_dir(path, ignore):
    items = []
    with os.scandir(path) as it:
        for e in it:
            try:
                name = e.name
                if e.is_dir():
                    if name in ignore:
                        continue
                    items.append({"name": name, "kind": "dir"})
                else:
                    st = e.stat()
                    ext = os.path.splitext(name)[1].lstrip(".").lower()
                    items.append({"name": name, "kind": "file",
                                  "size": st.st_size, "mtime": int(st.st_mtime * 1000),
                                  "ext": ext})
            except (PermissionError, OSError):
                continue
    items.sort(key=lambda x: (x["kind"] != "dir", x["name"].lower()))
    return items

PEEK_EXTS = set("txt md markdown log ini env cfg conf toml yaml yml json csv tsv sql xml "
                "html htm css scss less js mjs cjs ts tsx jsx php py rb go rs java c cpp h "
                "hpp cs sh bash ps1 bat vue svelte graphql".split())

def peek_text(path, lines=3, width=140):
    """First few non-empty lines of a text file, compacted into a short paragraph."""
    try:
        with open(path, "rb") as f:
            raw = f.read(8192)
    except OSError:
        return None
    if not is_probably_text(raw[:2048]):
        return None
    out = []
    for ln in raw.decode("utf-8", "replace").splitlines():
        s = ln.strip()
        if s:
            out.append(s[:width])
        if len(out) >= lines:
            break
    return (" ".join(out))[:320] if out else None

def list_subdirs(path, ignore):
    out = []
    try:
        with os.scandir(path) as it:
            for e in it:
                try:
                    if e.is_dir() and e.name not in ignore:
                        out.append({"name": e.name, "path": os.path.join(path, e.name)})
                except OSError:
                    continue
    except (PermissionError, FileNotFoundError, OSError) as ex:
        raise
    out.sort(key=lambda x: x["name"].lower())
    return out

def drives():
    out = []
    if os.name == "nt":
        import string
        for c in string.ascii_uppercase:
            d = f"{c}:\\"
            if os.path.exists(d):
                out.append({"name": d, "path": d})
    else:
        out.append({"name": "/", "path": "/"})
    out.append({"name": "Home", "path": os.path.expanduser("~")})
    return out

def downloads_dir():
    p = os.path.join(os.path.expanduser("~"), "Downloads")
    return p if os.path.isdir(p) else ""

# ----------------------------------------------------------------------
# archives browsed as folders.  Virtual path = "<archive>!/<inner/path>"
# ----------------------------------------------------------------------
def archive_kind(path):
    n = path.lower()
    if n.endswith(".zip") or n.endswith(".jar"):
        return "zip"
    if n.endswith(".tar") or n.endswith(".tgz") or n.endswith(".tar.gz") or n.endswith(".tar.bz2"):
        return "tar"
    return None

def split_v(p):
    """Split a virtual path into (archive_on_disk, inner_path)."""
    arch, _, inner = p.partition("!/")
    return arch, inner

def archive_list(archpath, inner):
    k = archive_kind(archpath)
    inner = inner.strip("/")
    prefix = (inner + "/") if inner else ""
    seen = {}
    def add(rest, size):
        if not rest:
            return
        parts = rest.split("/", 1)
        first = parts[0]
        isdir = len(parts) > 1
        if isdir:
            if seen.get(first, {}).get("kind") != "dir":
                seen[first] = {"name": first, "kind": "dir"}
        elif first not in seen:
            ext = os.path.splitext(first)[1].lstrip(".").lower()
            seen[first] = {"name": first, "kind": "file", "size": size, "ext": ext}
    if k == "zip":
        with zipfile.ZipFile(archpath) as zf:
            for zi in zf.infolist():
                name = zi.filename
                if not name.startswith(prefix):
                    continue
                rest = name[len(prefix):]
                add(rest, zi.file_size)
    elif k == "tar":
        with tarfile.open(archpath) as tf:
            for m in tf.getmembers():
                name = m.name.lstrip("./")
                if not name.startswith(prefix):
                    continue
                rest = name[len(prefix):] + ("/" if m.isdir() else "")
                add(rest, m.size if m.isfile() else 0)
    else:
        raise ValueError("Unsupported archive type")
    items = list(seen.values())
    items.sort(key=lambda x: (x["kind"] != "dir", x["name"].lower()))
    return items

def archive_read(archpath, inner):
    k = archive_kind(archpath)
    inner = inner.strip("/")
    if k == "zip":
        with zipfile.ZipFile(archpath) as zf:
            return zf.read(inner)
    if k == "tar":
        with tarfile.open(archpath) as tf:
            f = tf.extractfile(inner)
            if f is None:
                raise FileNotFoundError(inner)
            return f.read()
    raise ValueError("Unsupported archive type")


# ----------------------------------------------------------------------
# Dev runtimes: portable PHP + MariaDB (open-source, downloaded on demand)
# ----------------------------------------------------------------------
RUNTIMES = os.path.join(HERE, "runtimes")
PHP_DIR  = os.path.join(RUNTIMES, "php")
MDB_DIR  = os.path.join(RUNTIMES, "mariadb")
MDB_DATA = os.path.join(RUNTIMES, "mariadb-data")
PHP_URL  = "https://windows.php.net/downloads/releases/latest/php-8.3-Win32-vs16-x64-latest.zip"
MDB_API  = "https://downloads.mariadb.org/rest-api/mariadb/"
MDB_PORT = 3306

JOBS = {}              # name -> {status, pct, message}
JOB_LOCK = threading.Lock()
PHP_SERVERS = {}       # id -> {proc, port, root}
MDB_PROC = {"proc": None, "started_by_us": False, "started_at": None}
MDB_STARTS = 0
_php_seq = 0
_phpver = None

def _job(name, status, pct=0, message=""):
    with JOB_LOCK:
        JOBS[name] = {"status": status, "pct": pct, "message": message}

def _download(url, dest, name):
    url = url.replace("http://", "https://", 1)
    req = urllib.request.Request(url, headers={"User-Agent": "studio-explorer"})
    with urllib.request.urlopen(req, timeout=60) as r:
        total = int(r.headers.get("Content-Length", 0))
        got = 0
        with open(dest, "wb") as f:
            while True:
                chunk = r.read(262144)
                if not chunk:
                    break
                f.write(chunk); got += len(chunk)
                _job(name, "downloading", int(got*100/total) if total else 0, f"{got//(1024*1024)} MB")
    return dest

def _php_exe():
    p = os.path.join(PHP_DIR, "php.exe")
    return p if os.path.isfile(p) else None

def _write_php_ini():
    with open(os.path.join(PHP_DIR, "php.ini"), "w", encoding="utf-8") as f:
        f.write('extension_dir="ext"\n'
                'extension=mysqli\nextension=pdo_mysql\nextension=pdo_sqlite\nextension=mbstring\n'
                'extension=openssl\nextension=curl\nextension=fileinfo\nextension=gd\n'
                'extension=zip\nextension=exif\nextension=intl\n'
                'error_reporting=E_ALL & ~E_DEPRECATED & ~E_NOTICE\n'
                'display_errors=On\ndate.timezone=UTC\nshort_open_tag=On\n')

def install_php():
    global _phpver
    try:
        os.makedirs(RUNTIMES, exist_ok=True)
        _job("php", "downloading", 0, "starting")
        tmp = os.path.join(RUNTIMES, "_php.zip")
        _download(PHP_URL, tmp, "php")
        _job("php", "extracting", 100, "")
        shutil.rmtree(PHP_DIR, ignore_errors=True)
        os.makedirs(PHP_DIR, exist_ok=True)
        with zipfile.ZipFile(tmp) as z:
            z.extractall(PHP_DIR)
        os.remove(tmp)
        _write_php_ini()
        _phpver = None
        _job("php", "done", 100, "PHP ready")
    except Exception as e:
        _job("php", "error", 0, str(e))

def php_version():
    global _phpver
    exe = _php_exe()
    if not exe:
        return None
    if _phpver:
        return _phpver
    try:
        out = subprocess.run([exe, "-v"], capture_output=True, text=True, timeout=10)
        _phpver = (out.stdout.splitlines() or ["PHP"])[0]
    except Exception:
        _phpver = "PHP (installed)"
    return _phpver

def resolve_mariadb():
    req = urllib.request.Request(MDB_API, headers={"User-Agent": "studio-explorer"})
    with urllib.request.urlopen(req, timeout=30) as r:
        data = json.load(r)
    vk = lambda s: [int(x) for x in re.findall(r"\d+", s)]
    stable = [m for m in data.get("major_releases", []) if m.get("release_status") == "Stable"]
    stable.sort(key=lambda m: vk(m.get("release_id", "0")))
    rid = stable[-1]["release_id"]
    with urllib.request.urlopen(urllib.request.Request(MDB_API + rid + "/", headers={"User-Agent": "studio-explorer"}), timeout=30) as r:
        d2 = json.load(r)
    releases = d2.get("releases", {})
    for v in sorted(releases.keys(), key=vk, reverse=True):
        for f in releases[v].get("files", []):
            if f.get("os") == "Windows" and f.get("cpu") == "x86_64" and "ZIP" in (f.get("package_type") or "").upper():
                return (f["file_download_url"].replace("http://", "https://", 1),
                        f.get("checksum_url"), f.get("file_name"), v)
    raise RuntimeError("No Windows x86_64 ZIP package found")

def install_mariadb():
    try:
        os.makedirs(RUNTIMES, exist_ok=True)
        _job("mariadb", "resolving", 0, "finding latest stable")
        url, checksum_url, fname, ver = resolve_mariadb()
        tmp = os.path.join(RUNTIMES, "_mariadb.zip")
        _download(url, tmp, "mariadb")
        _job("mariadb", "verifying", 100, "checksum")
        want = None
        try:
            if checksum_url:
                with urllib.request.urlopen(checksum_url.replace("http://", "https://", 1), timeout=30) as r:
                    m = re.search(r"[A-Fa-f0-9]{64}", r.read().decode("utf-8", "replace"))
                    want = m.group(0).lower() if m else None
        except Exception:
            want = None
        if want:
            h = hashlib.sha256()
            with open(tmp, "rb") as f:
                for b in iter(lambda: f.read(1 << 20), b""):
                    h.update(b)
            if h.hexdigest().lower() != want:
                os.remove(tmp)
                raise RuntimeError("checksum mismatch — download was corrupt, aborted")
        _job("mariadb", "extracting", 100, "")
        shutil.rmtree(MDB_DIR, ignore_errors=True)
        os.makedirs(MDB_DIR, exist_ok=True)
        with zipfile.ZipFile(tmp) as z:
            z.extractall(MDB_DIR)
        os.remove(tmp)
        _job("mariadb", "done", 100, f"MariaDB {ver} ready (initialise on first start)")
    except Exception as e:
        _job("mariadb", "error", 0, str(e))

def _mdb_bin(name):
    hits = glob.glob(os.path.join(MDB_DIR, "*", "bin", name)) + glob.glob(os.path.join(MDB_DIR, "bin", name))
    return hits[0] if hits else None

def mariadb_installed():
    return bool(_mdb_bin("mysqld.exe") or _mdb_bin("mariadbd.exe"))

def mariadb_initialized():
    return os.path.isdir(os.path.join(MDB_DATA, "mysql"))

def port_open(p):
    s = socket.socket(); s.settimeout(0.4)
    try:
        return s.connect_ex(("127.0.0.1", p)) == 0
    finally:
        s.close()

def mariadb_running():
    return port_open(MDB_PORT)

def init_mariadb():
    exe = _mdb_bin("mariadb-install-db.exe") or _mdb_bin("mysql_install_db.exe")
    if not exe:
        raise RuntimeError("MariaDB install-db tool not found")
    os.makedirs(MDB_DATA, exist_ok=True)
    out = subprocess.run([exe, "--datadir=" + MDB_DATA, "--auth-root-authentication-method=normal"],
                         capture_output=True, text=True, timeout=240)
    if not mariadb_initialized():
        raise RuntimeError("MariaDB init failed: " + ((out.stderr or out.stdout) or "")[-400:])

def start_mariadb():
    if mariadb_running():
        return {"ok": True, "message": "MariaDB already running on 3306"}
    if not mariadb_installed():
        return {"ok": False, "message": "MariaDB not installed — download it first"}
    if not mariadb_initialized():
        try:
            init_mariadb()
        except Exception as e:
            return {"ok": False, "message": str(e)}
    exe = _mdb_bin("mysqld.exe") or _mdb_bin("mariadbd.exe")
    proc = subprocess.Popen([exe, "--datadir=" + MDB_DATA, "--port=" + str(MDB_PORT)],
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    global MDB_STARTS
    MDB_PROC["proc"] = proc; MDB_PROC["started_by_us"] = True; MDB_PROC["started_at"] = time.time(); MDB_STARTS += 1
    for _ in range(48):
        if mariadb_running():
            break
        time.sleep(0.25)
    return {"ok": mariadb_running(), "message": "MariaDB started" if mariadb_running() else "start timed out — check runtimes/mariadb-data"}

def stop_mariadb():
    if not mariadb_running():
        return {"ok": True, "message": "not running"}
    admin = _mdb_bin("mariadb-admin.exe") or _mdb_bin("mysqladmin.exe")
    if admin:
        try:
            subprocess.run([admin, "-u", "root", "--protocol=tcp", "--port=" + str(MDB_PORT), "shutdown"],
                           capture_output=True, text=True, timeout=30)
        except Exception:
            pass
    for _ in range(48):
        if not mariadb_running():
            break
        time.sleep(0.25)
    ok = not mariadb_running()
    if ok:
        MDB_PROC["proc"] = None; MDB_PROC["started_by_us"] = False; MDB_PROC["started_at"] = None
    return {"ok": ok, "message": "MariaDB stopped" if ok else "graceful shutdown failed — left running (never force-kill a DB)"}

def _free_port(start):
    p = start
    while p < start + 60:
        if not port_open(p):
            return p
        p += 1
    return start

def php_start(root, port=None):
    global _php_seq
    exe = _php_exe()
    if not exe:
        return {"ok": False, "message": "PHP not installed — download it first"}
    if not os.path.isdir(root):
        return {"ok": False, "message": "folder not found"}
    port = int(port) if port else _free_port(8000)
    proc = subprocess.Popen([exe, "-S", "127.0.0.1:" + str(port), "-t", root], cwd=root,
                            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    _php_seq += 1; sid = "php" + str(_php_seq)
    PHP_SERVERS[sid] = {"proc": proc, "port": port, "root": root, "started_at": time.time()}
    return {"ok": True, "id": sid, "port": port, "url": f"http://127.0.0.1:{port}/"}

def php_ensure(root):
    """Reuse a running PHP server for this folder, else start one."""
    nc = os.path.normcase(os.path.abspath(root))
    for sid, s in PHP_SERVERS.items():
        if s["proc"].poll() is None and os.path.normcase(os.path.abspath(s["root"])) == nc:
            return {"ok": True, "id": sid, "port": s["port"], "url": f"http://127.0.0.1:{s['port']}/"}
    return php_start(root)

def php_stop(sid):
    s = PHP_SERVERS.pop(sid, None)
    if s:
        try:
            s["proc"].terminate()
        except Exception:
            pass
    return {"ok": True}

def php_servers_list():
    out, dead = [], []
    for sid, s in PHP_SERVERS.items():
        if s["proc"].poll() is not None:
            dead.append(sid); continue
        out.append({"id": sid, "port": s["port"], "root": s["root"], "url": f"http://127.0.0.1:{s['port']}/",
                    "uptime": int(time.time() - s.get("started_at", time.time()))})
    for d in dead:
        PHP_SERVERS.pop(d, None)
    return out

def cleanup_dev():
    for sid in list(PHP_SERVERS.keys()):
        try:
            PHP_SERVERS[sid]["proc"].terminate()
        except Exception:
            pass
    if MDB_PROC.get("started_by_us") and mariadb_running():
        try:
            stop_mariadb()
        except Exception:
            pass
atexit.register(cleanup_dev)

def dev_status():
    return {
        "php": {"installed": _php_exe() is not None, "version": php_version()},
        "mariadb": {"installed": mariadb_installed(), "initialized": mariadb_initialized(),
                    "running": mariadb_running(), "port": MDB_PORT, "starts": MDB_STARTS,
                    "uptime": int(time.time() - MDB_PROC["started_at"]) if (mariadb_running() and MDB_PROC.get("started_at")) else None},
        "php_servers": php_servers_list(),
        "jobs": JOBS,
        "config": load_dev_config(),
    }

# DevOps settings — persisted so gui.py can honour autostart choices at launch
DEV_CONFIG_FILE = os.path.join(HERE, "dev-config.json")
DEFAULT_DEV_CONFIG = {"autostart_mariadb": False, "autostart_php": False}

def load_dev_config():
    cfg = dict(DEFAULT_DEV_CONFIG)
    try:
        with open(DEV_CONFIG_FILE, "r", encoding="utf-8") as f:
            cfg.update(json.load(f))
    except Exception:
        pass
    return {k: cfg.get(k, DEFAULT_DEV_CONFIG[k]) for k in DEFAULT_DEV_CONFIG}

def save_dev_config(d):
    cfg = load_dev_config()
    for k in DEFAULT_DEV_CONFIG:
        if k in d:
            cfg[k] = bool(d[k])
    try:
        with open(DEV_CONFIG_FILE, "w", encoding="utf-8") as f:
            json.dump(cfg, f, indent=2)
    except Exception:
        pass
    return cfg

def raw_fs_path(rest):
    parts = rest.split("/")
    if os.name == "nt" and parts and re.fullmatch(r"[A-Za-z]", parts[0]):
        return parts[0] + ":\\" + "\\".join(parts[1:])
    return "/" + "/".join(parts)


# ----------------------------------------------------------------------
# design-file thumbnails  (real previews where the format allows it)
# ----------------------------------------------------------------------
THUMB_HEAD = 10 * 1024 * 1024   # bytes scanned for an embedded preview

def _zip_thumb(path, names):
    try:
        with zipfile.ZipFile(path) as zf:
            members = zf.namelist()
            low = {m.lower(): m for m in members}
            for n in names:
                if n.lower() in low:
                    real = low[n.lower()]
                    return zf.read(real), mimetypes.guess_type(real)[0] or "image/png"
    except Exception:
        return None
    return None

def _find_embedded_jpeg(data):
    """Return the largest complete embedded JPEG (design files embed previews)."""
    best = None
    i = 0
    while True:
        s = data.find(b"\xff\xd8\xff", i)
        if s < 0:
            break
        e = data.find(b"\xff\xd9", s + 3)
        if e < 0:
            break
        seg = data[s:e + 2]
        if len(seg) > 2048 and (best is None or len(seg) > len(best)):
            best = seg
        i = e + 2
    return best

# DWG (AutoCAD) files embed a preview thumbnail (PNG on modern, BMP on older).
DWG_SENTINEL = bytes([0x1F,0x25,0x6D,0x07,0xD4,0x36,0x28,0x28,0x9D,0x57,0xCA,0x3F,0x9D,0x44,0x10,0x5D])

def _wrap_bmp(dib):
    """Wrap a raw BITMAPINFOHEADER DIB into a valid .bmp file."""
    import struct
    try:
        if len(dib) < 40:
            return None
        bisize = struct.unpack_from("<I", dib, 0)[0]
        if bisize < 40 or bisize > 200:
            return None
        bitcount = struct.unpack_from("<H", dib, 14)[0]
        clrused = struct.unpack_from("<I", dib, 32)[0]
        palette = ((clrused or (1 << bitcount)) * 4) if bitcount <= 8 else 0
        offset = 14 + bisize + palette
        return b"BM" + struct.pack("<IHHI", 14 + len(dib), 0, 0, offset) + dib
    except Exception:
        return None

def dwg_preview(path):
    """Extract the embedded preview image from a DWG file (PNG or BMP), or None."""
    import struct
    try:
        with open(path, "rb") as f:
            data = f.read(16 * 1024 * 1024)
    except Exception:
        return None
    s = data.find(b"\x89PNG\r\n\x1a\n")          # modern AutoCAD embeds a PNG
    if s >= 0:
        e = data.find(b"IEND", s)
        if e >= 0:
            return data[s:e + 8], "image/png"
    si = data.find(DWG_SENTINEL)                  # image-data section (BMP/PNG)
    if si >= 0:
        for base in (0, si):
            try:
                p = si + 16 + 4
                count = data[p]; p += 1
                if count > 8:
                    continue
                for _ in range(count):
                    code = data[p]; p += 1
                    start, size = struct.unpack_from("<II", data, p); p += 8
                    img = data[base + start: base + start + size]
                    if img.startswith(b"\x89PNG"):
                        return img, "image/png"
                    if code == 2:
                        b = _wrap_bmp(img)
                        if b:
                            return b, "image/bmp"
                break
            except Exception:
                continue
    return None

# cached raster thumbnails for the folder gallery (Pillow, graceful fallback)
CACHE_DIR = os.path.join(HERE, ".cache", "thumbs")
RASTER_EXTS = {"png", "jpg", "jpeg", "webp", "gif", "bmp", "tif", "tiff", "ico"}
_PIL = None

def _pil():
    global _PIL
    if _PIL is None:
        try:
            from PIL import Image
            _PIL = Image
        except Exception:
            _PIL = False
    return _PIL

def gen_thumb(path, w):
    Image = _pil()
    if not Image:
        return None
    st = os.stat(path)
    key = hashlib.sha1(f"{os.path.abspath(path)}|{st.st_mtime_ns}|{st.st_size}|{w}".encode()).hexdigest()
    os.makedirs(CACHE_DIR, exist_ok=True)
    out = os.path.join(CACHE_DIR, key + ".jpg")
    if os.path.isfile(out):
        return out
    try:
        im = Image.open(path)
        try:
            im.draft("RGB", (w, w))      # fast JPEG downscale
        except Exception:
            pass
        im.thumbnail((w, w))
        if im.mode in ("RGBA", "LA", "P"):
            bg = Image.new("RGB", im.size, (28, 31, 38))
            im = im.convert("RGBA")
            bg.paste(im, mask=im.split()[-1])
            im = bg
        else:
            im = im.convert("RGB")
        im.save(out, "JPEG", quality=82)
        return out
    except Exception:
        return None

def image_palette(path, n=6):
    Image = _pil()
    if not Image:
        return None
    try:
        im = Image.open(path)
        im.thumbnail((160, 160))
        im = im.convert("RGB")
        q = im.quantize(colors=max(2, min(12, n)))
        pal = q.getpalette()
        counts = sorted(q.getcolors() or [], reverse=True)
        total = sum(c for c, _ in counts) or 1
        out = []
        for cnt, idx in counts[:n]:
            r, g, b = pal[idx*3], pal[idx*3+1], pal[idx*3+2]
            out.append({"hex": "#%02x%02x%02x" % (r, g, b), "pct": round(cnt*100/total)})
        return out
    except Exception:
        return None

def file_info(path):
    st = os.stat(path)
    ext = os.path.splitext(path)[1].lstrip(".").lower()
    info = {"name": os.path.basename(path), "abspath": os.path.abspath(path),
            "size": st.st_size, "modified": int(st.st_mtime*1000),
            "created": int(st.st_ctime*1000), "ext": ext}
    Image = _pil()
    if Image and ext in (RASTER_EXTS | {"gif", "webp"}):
        try:
            im = Image.open(path)
            info["width"], info["height"] = im.size
            info["mode"] = im.mode
            info["format"] = im.format
            getexif = getattr(im, "_getexif", None)
            ex = getexif() if getexif else None
            if ex:
                from PIL.ExifTags import TAGS
                want = {"Make", "Model", "DateTimeOriginal", "ExposureTime", "FNumber",
                        "ISOSpeedRatings", "FocalLength", "LensModel", "Software", "Orientation"}
                exif = {}
                for k, v in ex.items():
                    name = TAGS.get(k, k)
                    if name in want:
                        exif[name] = str(v)[:80]
                if exif:
                    info["exif"] = exif
        except Exception:
            pass
    return info

def board_export(items, bg=(20, 22, 28)):
    Image = _pil()
    if not Image or not items:
        return None
    from PIL import ImageDraw
    minx = min(i["x"] for i in items); miny = min(i["y"] for i in items)
    maxx = max(i["x"] + i["w"] for i in items); maxy = max(i["y"] + i["h"] for i in items)
    pad = 40
    W = max(1, min(8000, int(maxx - minx) + pad*2)); H = max(1, min(8000, int(maxy - miny) + pad*2))
    canvas = Image.new("RGB", (W, H), bg)
    dr = ImageDraw.Draw(canvas)
    for it in items:
        x = int(it["x"] - minx) + pad; y = int(it["y"] - miny) + pad
        w = max(1, int(it["w"])); h = max(1, int(it["h"]))
        p = it.get("path", "")
        ext = os.path.splitext(p)[1].lstrip(".").lower()
        if ext in (RASTER_EXTS | {"gif", "webp"}) and os.path.isfile(p):
            try:
                im = Image.open(p).convert("RGB"); im.thumbnail((w, h))
                canvas.paste(im, (x + (w - im.width)//2, y + (h - im.height)//2))
                continue
            except Exception:
                pass
        dr.rectangle([x, y, x + w, y + h], fill=(40, 44, 54), outline=(90, 96, 110))
        dr.text((x + 8, y + 8), os.path.basename(p)[:34], fill=(200, 205, 215))
    out = io.BytesIO(); canvas.save(out, "PNG"); return out.getvalue()

def extract_thumb(path):
    """(bytes, content_type) best raster preview for a design file, or None."""
    n = path.lower()
    if n.endswith(".fig"):                         # Figma files are ZIPs
        r = _zip_thumb(path, ["thumbnail.png"])
        if r: return r
    if n.endswith(".sketch"):
        r = _zip_thumb(path, ["previews/preview.png", "preview.png"])
        if r: return r
    if n.endswith(".xd"):
        r = _zip_thumb(path, ["thumbnail.png", "resources/thumbnail.png", "preview.png"])
        if r: return r
    if n.endswith((".pptx", ".docx", ".xlsx")):     # OOXML cover thumbnail
        r = _zip_thumb(path, ["docProps/thumbnail.jpeg", "docProps/thumbnail.jpg", "docProps/thumbnail.png"])
        if r: return r
    if n.endswith(".dwg"):                           # AutoCAD embedded preview
        r = dwg_preview(path)
        if r: return r
    try:
        with open(path, "rb") as f:
            head = f.read(THUMB_HEAD)
    except Exception:
        return None
    jpg = _find_embedded_jpeg(head)
    if jpg:
        return jpg, "image/jpeg"
    return None


# ----------------------------------------------------------------------
# Office (OOXML) content preview — stdlib only (docx text / xlsx / pptx)
# ----------------------------------------------------------------------
W_NS  = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
A_NS  = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
X_NS  = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"
PR_NS = "{http://schemas.openxmlformats.org/package/2006/relationships}"
OR_NS = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"

def office_kind(path):
    n = path.lower()
    if n.endswith(".docx"): return "docx"
    if n.endswith(".xlsx"): return "xlsx"
    if n.endswith(".pptx"): return "pptx"
    return None

def read_docx(path):
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        root = ET.fromstring(z.read("word/document.xml"))
    paras = ["".join(t.text or "" for t in p.iter(W_NS + "t")) for p in root.iter(W_NS + "p")]
    text = "\n".join(paras)
    return {"text": text[:300000], "truncated": len(text) > 300000}

def _col_idx(ref):
    s = "".join(ch for ch in (ref or "") if ch.isalpha())
    n = 0
    for ch in s:
        n = n * 26 + (ord(ch.upper()) - 64)
    return max(0, n - 1)

def read_xlsx(path, sheet_idx=0):
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        names = z.namelist()
        shared = []
        if "xl/sharedStrings.xml" in names:
            sr = ET.fromstring(z.read("xl/sharedStrings.xml"))
            for si in sr.findall(X_NS + "si"):
                shared.append("".join(t.text or "" for t in si.iter(X_NS + "t")))
        wb = ET.fromstring(z.read("xl/workbook.xml"))
        rels = {}
        if "xl/_rels/workbook.xml.rels" in names:
            rr = ET.fromstring(z.read("xl/_rels/workbook.xml.rels"))
            rels = {r.get("Id"): r.get("Target") for r in rr.iter(PR_NS + "Relationship")}
        sheets = []
        for s in wb.iter(X_NS + "sheet"):
            tgt = rels.get(s.get(OR_NS + "id"), "")
            if tgt:
                tgt = tgt.lstrip("/")
                if not tgt.startswith("xl/"):
                    tgt = "xl/" + tgt
            sheets.append({"name": s.get("name"), "file": tgt})
        if not sheets:
            wsf = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            sheets = [{"name": "Sheet" + str(i + 1), "file": f} for i, f in enumerate(wsf)]
        idx = max(0, min(sheet_idx, len(sheets) - 1))
        sf = sheets[idx]["file"]
        if sf not in names:
            wsf = sorted(n for n in names if n.startswith("xl/worksheets/sheet") and n.endswith(".xml"))
            sf = wsf[idx] if idx < len(wsf) else (wsf[0] if wsf else None)
        grid, maxcol = [], 0
        if sf and sf in names:
            ws = ET.fromstring(z.read(sf))
            for row in ws.iter(X_NS + "row"):
                cells = {}
                for c in row.findall(X_NS + "c"):
                    col = _col_idx(c.get("r"))
                    t = c.get("t")
                    v = c.find(X_NS + "v")
                    isv = c.find(X_NS + "is")
                    val = ""
                    if t == "s" and v is not None and v.text:
                        i = int(v.text); val = shared[i] if 0 <= i < len(shared) else ""
                    elif t == "inlineStr" and isv is not None:
                        val = "".join(x.text or "" for x in isv.iter(X_NS + "t"))
                    elif v is not None:
                        val = v.text or ""
                    cells[col] = val; maxcol = max(maxcol, col)
                grid.append(cells)
                if len(grid) >= 2000:
                    break
        rows = [[cells.get(i, "") for i in range(maxcol + 1)] for cells in grid]
        return {"sheets": [s["name"] for s in sheets], "sheet": idx, "rows": rows, "cols": maxcol + 1}

def read_pptx(path):
    import xml.etree.ElementTree as ET
    with zipfile.ZipFile(path) as z:
        files = [n for n in z.namelist() if re.match(r"ppt/slides/slide\d+\.xml$", n)]
        files.sort(key=lambda n: int(re.search(r"(\d+)", n).group(1)))
        slides = []
        for f in files:
            root = ET.fromstring(z.read(f))
            slides.append("\n".join(t.text for t in root.iter(A_NS + "t") if t.text))
        return {"slides": slides, "count": len(files)}

# ----------------------------------------------------------------------
# "unpreviewed" log — files opened that we couldn't render, for later
# ----------------------------------------------------------------------
UNPREVIEWED_FILE = os.path.join(HERE, "unpreviewed-files.json")
UNPREVIEWED = {}
LOG_LOCK = threading.Lock()

def load_log():
    global UNPREVIEWED
    try:
        with open(UNPREVIEWED_FILE, "r", encoding="utf-8") as f:
            UNPREVIEWED = json.load(f)
    except Exception:
        UNPREVIEWED = {}

def save_log():
    try:
        with open(UNPREVIEWED_FILE, "w", encoding="utf-8") as f:
            json.dump(UNPREVIEWED, f, indent=2)
    except Exception:
        pass

def log_unpreviewed(path, ext, category):
    now = int(time.time() * 1000)
    with LOG_LOCK:
        e = UNPREVIEWED.get(path)
        if e:
            e["count"] += 1; e["last"] = now; e["ext"] = ext; e["category"] = category
        else:
            UNPREVIEWED[path] = {"path": path, "ext": ext, "category": category,
                                 "count": 1, "first": now, "last": now}
        save_log()
    return len(UNPREVIEWED)

def clear_log(path=None):
    with LOG_LOCK:
        if path:
            UNPREVIEWED.pop(path, None)
        else:
            UNPREVIEWED.clear()
        save_log()
    return len(UNPREVIEWED)


def sqlite_info(path, table, limit):
    con = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
    con.row_factory = None
    cur = con.cursor()
    try:
        if not table:
            cur.execute("SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name")
            tables = [{"name": r[0], "type": r[1]} for r in cur.fetchall()]
            return {"tables": tables}
        # guard table name
        cur.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name=?", (table,))
        if not cur.fetchone():
            return {"error": "No such table"}
        cur.execute(f'SELECT COUNT(*) FROM "{table}"')
        total = cur.fetchone()[0]
        cur.execute(f'SELECT * FROM "{table}" LIMIT {int(limit)}')
        cols = [d[0] for d in cur.description]
        rows = [[("" if v is None else v) for v in row] for row in cur.fetchall()]
        return {"columns": cols, "rows": rows, "total": total, "limit": int(limit)}
    finally:
        con.close()

# ----------------------------------------------------------------------
# HTTP handler
# ----------------------------------------------------------------------
class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):  # quiet
        pass

    # ---- response helpers ----
    def _json(self, obj, status=200):
        data = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _err(self, msg, status=400):
        self._json({"error": msg}, status)

    def _bytes(self, data: bytes, ctype="text/plain; charset=utf-8", status=200, extra=None):
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(data)))
        if extra:
            for k, v in extra.items():
                self.send_header(k, v)
        self.end_headers()
        self.wfile.write(data)

    def q(self):
        u = urllib.parse.urlparse(self.path)
        return u.path, urllib.parse.parse_qs(u.query)

    # ---- LAN: track devices + gate sensitive endpoints behind a key ----
    def _ip(self):
        return self.client_address[0]

    def _loopback(self):
        ip = self._ip()
        return ip.startswith("127.") or ip in ("::1", "localhost")

    def _track(self):
        now = int(time.time() * 1000)
        ip = self._ip()
        ua = self.headers.get("User-Agent", "")[:200]
        with DEV_LOCK:
            d = DEVICES.get(ip)
            if d:
                d["count"] += 1; d["last"] = now; d["agent"] = ua
            else:
                DEVICES[ip] = {"ip": ip, "first": now, "last": now, "count": 1, "agent": ua}

    def _authed(self, qs):
        if TOKEN is None or self._loopback():
            return True
        key = self.get1(qs, "key") or self.headers.get("X-Access-Key", "")
        return key == TOKEN

    def get1(self, qs, key, default=""):
        v = qs.get(key, [default])
        return v[0] if v else default

    # ---- routing ----
    def do_GET(self):
        path, qs = self.q()
        self._track()
        try:
            if (path.startswith("/api/") or path.startswith("/raw/")) and not self._authed(qs):
                return self._err("Unauthorized — open the share link that includes the access key.", 403)
            if path == "/" or path == "/index.html":
                return self.serve_frontend()
            if path.startswith("/raw/"):                      # live HTML render (relative assets resolve)
                rest = urllib.parse.unquote(path[len("/raw/"):])
                if ".." in rest:
                    return self._err("bad path", 400)
                return self.serve_file(raw_fs_path(rest))
            if path == "/api/dev/status":
                return self._json(dev_status())
            if path == "/api/dev/config":
                return self._json(load_dev_config())
            if path == "/api/devices":
                return self._json({
                    "lan_ip": lan_ip(), "port": PORT, "sharing": SHARING,
                    "token_required": TOKEN is not None, "you": self._ip(),
                    "devices": sorted(DEVICES.values(), key=lambda x: x.get("last", 0), reverse=True)})
            if path.startswith("/vendor/"):
                rest = urllib.parse.unquote(path[len("/vendor/"):])
                if ".." in rest:
                    return self._err("bad path", 400)
                try:
                    data = vendor_fetch(rest)
                except Exception as e:
                    return self._err("vendor fetch failed (offline on first use?): " + str(e), 502)
                ctype = mimetypes.guess_type(rest)[0] or "application/octet-stream"
                if rest.endswith((".js", ".mjs")):
                    ctype = "text/javascript; charset=utf-8"
                elif rest.endswith(".wasm"):
                    ctype = "application/wasm"
                return self._bytes(data, ctype)
            if path == "/api/roots":
                return self._json({"start": START, "drives": drives(), "downloads": downloads_dir()})
            if path == "/api/tree":
                d = safe_dir(self.get1(qs, "path"))
                ign = set(filter(None, self.get1(qs, "ignore").split(",")))
                return self._json({"path": d, "dirs": list_subdirs(d, ign)})
            if path == "/api/list":
                raw = self.get1(qs, "path")
                ign = set(filter(None, self.get1(qs, "ignore").split(",")))
                # archive-as-folder?
                if "!/" in raw or (raw and archive_kind(raw) and os.path.isfile(raw)):
                    arch, inner = split_v(raw) if "!/" in raw else (raw, "")
                    if not archive_kind(arch):
                        return self._err("Unsupported archive", 415)
                    items = archive_list(arch, inner)
                    return self._json({"path": arch + "!/" + inner.strip("/"),
                                       "items": items, "archive": True})
                d = safe_dir(raw)
                if not os.path.isdir(d):
                    return self._err("Not a folder", 404)
                return self._json({"path": d, "items": list_dir(d, ign)})
            if path == "/api/gallery":
                d = safe_dir(self.get1(qs, "path"))
                ign = set(filter(None, self.get1(qs, "ignore").split(",")))
                if not os.path.isdir(d):
                    return self._err("Not a folder", 404)
                items = list_dir(d, ign)
                cap = 800
                capped = len(items) > cap
                items = items[:cap]
                for it in items:
                    if it["kind"] == "file" and it.get("ext") in PEEK_EXTS and it.get("size", 0) < 5_000_000:
                        pk = peek_text(os.path.join(d, it["name"]))
                        if pk:
                            it["peek"] = pk
                return self._json({"path": d, "items": items, "capped": capped})
            if path == "/api/text":
                return self.serve_text(self.get1(qs, "path"))
            if path == "/api/file":
                return self.serve_file(self.get1(qs, "path"))
            if path == "/api/thumb":
                pth = self.get1(qs, "path")
                if not os.path.isfile(pth):
                    return self._err("Not found", 404)
                r = extract_thumb(pth)
                if not r:
                    return self._err("No embedded preview", 404)
                data, ct = r
                return self._bytes(data, ct)
            if path == "/api/office":
                p = self.get1(qs, "path")
                if not os.path.isfile(p):
                    return self._err("Not found", 404)
                k = office_kind(p)
                if not k:
                    return self._err("Not an OOXML office file", 415)
                try:
                    if k == "docx":
                        return self._json({"type": "docx", **read_docx(p)})
                    if k == "xlsx":
                        return self._json({"type": "xlsx", **read_xlsx(p, int(self.get1(qs, "sheet", "0") or 0))})
                    if k == "pptx":
                        return self._json({"type": "pptx", **read_pptx(p)})
                except Exception as e:
                    return self._err(f"Office parse failed: {e}", 500)
            if path == "/api/palette":
                pth = self.get1(qs, "path")
                if not os.path.isfile(pth):
                    return self._err("Not found", 404)
                cols = image_palette(pth, int(self.get1(qs, "n", "6") or 6))
                if cols is None:
                    return self._err("no palette (needs Pillow / raster image)", 415)
                return self._json({"colors": cols})
            if path == "/api/info":
                pth = self.get1(qs, "path")
                if not os.path.exists(pth):
                    return self._err("Not found", 404)
                return self._json(file_info(pth))
            if path == "/api/gthumb":
                pth = self.get1(qs, "path")
                if not os.path.isfile(pth):
                    return self._err("Not found", 404)
                if os.path.splitext(pth)[1].lstrip(".").lower() not in RASTER_EXTS:
                    return self._err("not a raster image", 415)
                try:
                    w = max(64, min(512, int(self.get1(qs, "w", "320"))))
                except ValueError:
                    w = 320
                out = gen_thumb(pth, w)
                if not out:
                    return self._err("no thumbnailer (pip install pillow)", 415)
                with open(out, "rb") as f:
                    return self._bytes(f.read(), "image/jpeg")
            if path == "/api/unpreviewed":
                entries = sorted(UNPREVIEWED.values(), key=lambda x: x.get("last", 0), reverse=True)
                return self._json({"file": UNPREVIEWED_FILE, "entries": entries})
            if path == "/api/sqlite":
                p = self.get1(qs, "path")
                if not os.path.isfile(p):
                    return self._err("Not found", 404)
                return self._json(sqlite_info(p, self.get1(qs, "table"), self.get1(qs, "limit", ROW_LIMIT)))
            if path == "/api/search":
                return self.serve_search(qs)
            if path == "/api/stat":
                p = self.get1(qs, "path")
                if not os.path.exists(p):
                    return self._err("Not found", 404)
                st = os.stat(p)
                return self._json({"size": st.st_size, "mtime": int(st.st_mtime * 1000),
                                   "abspath": os.path.abspath(p)})
            return self._err("Unknown endpoint", 404)
        except FileNotFoundError:
            self._err("Not found", 404)
        except PermissionError:
            self._err("Permission denied", 403)
        except Exception as e:
            self._err(f"{type(e).__name__}: {e}", 500)

    def do_POST(self):
        path, qs = self.q()
        self._track()
        if path.startswith("/api/") and not self._authed(qs):
            return self._err("Unauthorized — open the share link that includes the access key.", 403)
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else b"{}"
        try:
            data = json.loads(body or b"{}")
        except Exception:
            data = {}
        try:
            if path == "/api/open":
                ok, msg = open_native(data.get("path", ""), data.get("app"))
                return self._json({"ok": ok, "message": msg})
            if path == "/api/reveal":
                ok, msg = reveal(data.get("path", ""))
                return self._json({"ok": ok, "message": msg})
            if path == "/api/terminal":
                ok, msg = open_terminal(data.get("path", ""), data.get("run") or None)
                return self._json({"ok": ok, "message": msg})
            if path == "/api/board-export":
                png = board_export(data.get("items", []))
                if not png:
                    return self._err("export failed (needs Pillow + items)", 415)
                return self._bytes(png, "image/png")
            if path == "/api/log-unpreviewed":
                n = log_unpreviewed(data.get("path", ""), data.get("ext", ""), data.get("category", "other"))
                return self._json({"ok": True, "count": n})
            if path == "/api/unpreviewed-clear":
                n = clear_log(data.get("path"))     # path omitted = clear all
                return self._json({"ok": True, "count": n})
            if path == "/api/dev/install":
                what = data.get("what")
                fn = {"php": install_php, "mariadb": install_mariadb}.get(what)
                if not fn:
                    return self._err("unknown runtime", 400)
                threading.Thread(target=fn, daemon=True).start()
                return self._json({"ok": True, "message": "download started"})
            if path == "/api/dev/php-start":
                return self._json(php_start(data.get("root", ""), data.get("port")))
            if path == "/api/dev/php-ensure":
                return self._json(php_ensure(data.get("root", "")))
            if path == "/api/dev/php-stop":
                return self._json(php_stop(data.get("id", "")))
            if path == "/api/dev/mariadb-start":
                return self._json(start_mariadb())
            if path == "/api/dev/mariadb-stop":
                return self._json(stop_mariadb())
            if path == "/api/dev/config":
                return self._json(save_dev_config(data))
            return self._err("Unknown endpoint", 404)
        except Exception as e:
            self._err(f"{type(e).__name__}: {e}", 500)

    # ---- handlers ----
    def serve_frontend(self):
        try:
            with open(FRONTEND, "rb") as f:
                data = f.read()
            self._bytes(data, "text/html; charset=utf-8")
        except FileNotFoundError:
            self._bytes(b"<h1>studio-app.html not found next to server.py</h1>",
                        "text/html; charset=utf-8", 500)

    def serve_text(self, p):
        if "!/" in p:
            arch, inner = split_v(p)
            try:
                full = archive_read(arch, inner)
            except Exception as e:
                return self._err(str(e), 404)
            size = len(full)
            raw = full[:TEXT_LIMIT]
        else:
            if not os.path.isfile(p):
                return self._err("Not found", 404)
            size = os.path.getsize(p)
            with open(p, "rb") as f:
                raw = f.read(TEXT_LIMIT)
        if not is_probably_text(raw[:4096]):
            return self._err("Binary file", 415)
        text = raw.decode("utf-8", errors="replace")
        self._bytes(text.encode("utf-8"), "text/plain; charset=utf-8",
                    extra={"X-Truncated": "1" if size > TEXT_LIMIT else "0",
                           "X-Size": str(size)})

    def serve_data_range(self, data, ctype):
        """Serve an in-memory bytes object with Range support."""
        size = len(data)
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            s, _, e = rng[6:].partition("-")
            start = int(s) if s else 0
            end = int(e) if e else size - 1
            end = min(end, size - 1); start = max(0, start)
            if start > end:
                start = 0
            chunk = data[start:end + 1]
            self.send_response(206)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.send_header("Content-Length", str(len(chunk)))
            self.end_headers()
            self.wfile.write(chunk)
            return
        self._bytes(data, ctype)

    def serve_file(self, p):
        """Serve a file with HTTP Range support (smooth media seeking)."""
        if "!/" in p:
            arch, inner = split_v(p)
            try:
                data = archive_read(arch, inner)
            except Exception as e:
                return self._err(str(e), 404)
            ctype = mimetypes.guess_type(inner)[0] or "application/octet-stream"
            return self.serve_data_range(data, ctype)
        if not os.path.isfile(p):
            return self._err("Not found", 404)
        size = os.path.getsize(p)
        ctype = mimetypes.guess_type(p)[0] or "application/octet-stream"
        # most .ai/.eps are PDF-compatible — let the browser render them inline.
        if p.lower().endswith((".ai", ".eps")):
            try:
                with open(p, "rb") as f:
                    if f.read(5).startswith(b"%PDF"):
                        ctype = "application/pdf"
            except Exception:
                pass
        rng = self.headers.get("Range")
        if rng and rng.startswith("bytes="):
            try:
                s, _, e = rng[6:].partition("-")
                start = int(s) if s else 0
                end = int(e) if e else size - 1
                end = min(end, size - 1)
                start = max(0, start)
                if start > end:
                    start = 0
                length = end - start + 1
                self.send_response(206)
                self.send_header("Content-Type", ctype)
                self.send_header("Accept-Ranges", "bytes")
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
                self.send_header("Content-Length", str(length))
                self.end_headers()
                with open(p, "rb") as f:
                    f.seek(start)
                    remaining = length
                    while remaining > 0:
                        chunk = f.read(min(65536, remaining))
                        if not chunk:
                            break
                        self.wfile.write(chunk)
                        remaining -= len(chunk)
                return
            except (BrokenPipeError, ConnectionResetError):
                return
            except Exception:
                pass  # fall through to full send
        # full file
        try:
            self.send_response(200)
            self.send_header("Content-Type", ctype)
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(size))
            self.end_headers()
            with open(p, "rb") as f:
                while True:
                    chunk = f.read(65536)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
        except (BrokenPipeError, ConnectionResetError):
            pass

    def serve_search(self, qs):
        root = safe_dir(self.get1(qs, "path"))
        term = self.get1(qs, "q").lower()
        ign = set(filter(None, self.get1(qs, "ignore").split(",")))
        if not term:
            return self._json({"results": []})
        results = []
        cap = 400
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in ign]
            for fn in filenames:
                if term in fn.lower():
                    full = os.path.join(dirpath, fn)
                    results.append({"name": fn, "path": full,
                                    "dir": dirpath,
                                    "ext": os.path.splitext(fn)[1].lstrip(".").lower()})
                    if len(results) >= cap:
                        return self._json({"results": results, "capped": True})
        return self._json({"results": results, "capped": False})


def parse_args(argv):
    global HOST, PORT, TOKEN, SHARING
    a = argv[1:]
    if "--share" in a:
        SHARING = True
        HOST = "0.0.0.0"
    if "--host" in a:
        HOST = a[a.index("--host") + 1]
    if "--port" in a:
        PORT = int(a[a.index("--port") + 1])
    if "--key" in a:
        TOKEN = a[a.index("--key") + 1]
    if SHARING and TOKEN is None:
        TOKEN = secrets.token_urlsafe(9)

def main():
    parse_args(sys.argv)
    load_log()
    if not os.path.isfile(FRONTEND):
        print(f"!! studio-app.html not found next to server.py ({FRONTEND})")
    srv = ThreadingHTTPServer((HOST, PORT), Handler)
    local = f"http://127.0.0.1:{PORT}/"
    print("=" * 60)
    print("  Studio Explorer backend")
    print(f"  This PC   : {local}")
    print(f"  Start dir : {START}")
    if SHARING:
        share = f"http://{lan_ip()}:{PORT}/?key={TOKEN}"
        print("  " + "-" * 56)
        print("  SHARING ON - other devices on your network can connect at:")
        print(f"  >>  {share}")
        print(f"  access key : {TOKEN}")
        print("  !! Anyone with this link can browse your files & open apps.")
        print("  !! Only share it with people you trust on this network.")
    else:
        print("  Sharing   : OFF (this computer only). Use --share to enable.")
    print("  Stop      : Ctrl+C")
    print("=" * 60)
    threading.Timer(0.6, lambda: webbrowser.open(local)).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")
        srv.shutdown()


if __name__ == "__main__":
    main()
