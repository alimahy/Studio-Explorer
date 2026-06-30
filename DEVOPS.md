# 🛠️ Studio Explorer — DevOps & Embedded Developer Tools

Complete reference for the **DevOps Controls** page and the embedded dev runtimes
(portable **PHP** + portable **MariaDB**) inside Studio Explorer.

> **TL;DR** — Studio Explorer can download and run portable PHP and MariaDB
> entirely from the app, with no system install. A dedicated **🛠 DevOps**
> page (a separate layout, *not* the 3-pane explorer) lets you start/stop
> services, choose what auto-starts at launch, and watch a live **Monitor**
> log of state, uptime, and stability.

---

## 1. Where it lives (file map)

| File | DevOps role |
|---|---|
| `server.py` | The engine: downloads, installs, starts/stops PHP & MariaDB; tracks uptime/restart counts; persists config; exposes `/api/dev/*`. |
| `studio-app.html` | The UI: the `#devopsPage` layout, cards, Monitor log, and all the JS that drives it. |
| `gui.py` | Desktop shell: at launch reads the saved config and **opt-in** auto-starts only the services you enabled. |
| `dev-config.json` | Auto-created. Persists autostart choices so `gui.py` can honour them before the UI loads. |
| `runtimes/php/` | Portable PHP 8.3 (downloaded on demand). |
| `runtimes/mariadb/` | Portable MariaDB binaries (downloaded on demand). |
| `runtimes/mariadb-data/` | MariaDB data directory (created on first init). |

`runtimes/` is git-ignored — nothing heavy is committed.

---

## 2. The DevOps page — what the user sees

The page is reached from the topbar button next to **📂 Workspace** / **⬇ Downloads**:

```html
<button class="btn" id="devopsBtn" title="DevOps Controls — PHP / MariaDB / settings">🛠 DevOps</button>
```

Clicking it toggles a **body mode class** (`devmode`) that hides the explorer
chrome and reveals a full-page DevOps layout. It is **not** an explorer — it
replaces the 3-column container with its own layout.

### Layout

```
┌──────────────────────────────────────────────────────────┐
│  🛠 DevOps Controls            ⟳ Refresh      ← Back        │  .dv-head
├──────────────────────────────────────────────────────────┤
│  ┌──────────┐  ┌──────────┐  ┌──────────┐                 │
│  │ 🐘 PHP    │  │ 🗄️ MariaDB│  │ ⚙️ Auto-  │                 │  .dv-cards
│  │  ● Ready  │  │  ● Running│  │  start    │                 │  (3-col grid)
│  │  ▶ Run    │  │  ■ Stop   │  │  ☐ Maria  │                 │
│  │  ⟳ Update │  │  up 0:03:11│ │  ☐ PHP    │                 │
│  └──────────┘  └──────────┘  └──────────┘                 │
│  ┌──────────────────────────────────────────────────────┐ │
│  │ 📊 Monitor — states · uptime · stability        🧹    │ │  .dv-logcard
│  │ 14:02:11  MariaDB ▲ started · port 3306               │ │
│  │ 14:05:48  PHP servers running: 1                      │ │
│  └──────────────────────────────────────────────────────┘ │
└──────────────────────────────────────────────────────────┘
```

### The three cards

- **🐘 PHP** — status dot (green when servers run), version string, **▶ Run
  current folder** (`php -S` on the current explorer folder), **⟳ Update**
  (re-download), and a list of running servers each with a live `up h:mm:ss`,
  **Open**, and **Stop**. If not installed: **⬇ Download PHP** (~30 MB).
- **🗄️ MariaDB** — status dot, **▶ Start / ■ Stop**, **⟳ Update**, live uptime,
  and "Started N× this session" (restart stability counter). Shows
  *Not initialised* / *Stopped* / *Running · port 3306* accordingly. If not
  installed: **⬇ Download MariaDB** (~100 MB).
- **⚙️ Auto-start on launch** — two checkboxes (`Start MariaDB on app open`,
  `Start PHP (workspace) on app open`). Saved instantly to `dev-config.json`.
  **Default: both OFF** — clean launches; start things only when you need them.

### The Monitor log

A persistent activity log (`localStorage` key `devlog`, capped at 200 entries),
colour-coded (`ok` = green, `err` = red). It records transitions detected by a
**1-second poll** (`devTick`):

- `MariaDB ▲ started · port 3306`
- `MariaDB ▼ stopped · ran 0:14:22`
- `PHP servers running: N`
- settings changes, downloads, and start/stop failures.

🧹 clears the log.

---

## 3. How autostart works (opt-in by design)

The user reacted to MariaDB always starting in the background, so autostart is
now **opt-in and default-off**. The flow:

1. The DevOps **Settings** card writes choices to `dev-config.json` via
   `POST /api/dev/config`.
2. On desktop launch, `gui.py → autostart_services()` reads that config and
   starts **only** what's enabled:

```python
def autostart_services():
    cfg = server.load_dev_config()
    if cfg.get("autostart_mariadb"):
        if not server.mariadb_installed(): server.install_mariadb()
        if server.mariadb_installed() and not server.mariadb_running(): server.start_mariadb()
    if cfg.get("autostart_php"):
        if not server._php_exe(): server.install_php()
        if server._php_exe(): server.php_ensure(server.START)
```

So **out of the box, nothing runs in the background at app start.** Enable it
in DevOps → Auto-start if you want it.

---

## 4. Backend engine (`server.py`)

### Portable PHP

- `PHP_URL` → `windows.php.net` "latest 8.3 x64" zip.
- `install_php()` downloads, extracts to `runtimes/php/`, writes a `php.ini`
  enabling `mysqli`, `pdo_mysql`, etc.
- `php_start(root, port)` runs `php -S 127.0.0.1:<port> -t <root>`.
- `php_ensure(root)` reuses a running server for a folder, else starts one.
- `php_stop(sid)` terminates a specific server.
- Each server tracks `started_at` so the UI can show live uptime.

### Portable MariaDB (handled with care — never hard-killed)

- `resolve_mariadb()` queries the official MariaDB REST API for the latest
  stable release; the download is **checksum-verified**.
- `install_mariadb()` → `init_mariadb()` (first-start `mariadb-install-db`) →
  `start_mariadb()` (launches `mysqld`/`mariadbd`).
- `stop_mariadb()` uses `mariadb-admin shutdown` — **graceful only**. If the
  graceful shutdown fails it **leaves the server running** rather than
  force-killing it: *"never force-kill a DB"* (a hard kill mid-write can
  corrupt data).
- `cleanup_dev()` (registered via `atexit`) stops PHP servers and gracefully
  shuts MariaDB **only if we started it**.

### Stability tracking (uptime + restart count)

```python
MDB_PROC  = {"proc": None, "started_by_us": False, "started_at": None}
MDB_STARTS = 0   # incremented on each start_mariadb()
```

`dev_status()` returns this for the UI to render the dots, uptimes, and the
"Started N×" counter:

```jsonc
{
  "php": { "installed": true, "version": "PHP 8.3.x" },
  "mariadb": {
    "installed": true, "initialized": true, "running": true,
    "port": 3306, "starts": 2, "uptime": 191
  },
  "php_servers": [ { "id": "php1", "url": "http://127.0.0.1:8001", "root": "...", "uptime": 42 } ],
  "jobs": { /* live download progress */ },
  "config": { "autostart_mariadb": false, "autostart_php": false }
}
```

### Config persistence

```python
DEV_CONFIG_FILE   = os.path.join(HERE, "dev-config.json")
DEFAULT_DEV_CONFIG = {"autostart_mariadb": False, "autostart_php": False}
```

`load_dev_config()` / `save_dev_config(d)` — `save` only persists the known
boolean keys (ignores anything else the client sends).

---

## 5. DevOps API reference

| Method | Endpoint | Purpose |
|---|---|---|
| GET | `/api/dev/status` | Full status (PHP, MariaDB, servers, jobs, config). |
| GET | `/api/dev/config` | Current autostart config. |
| POST | `/api/dev/config` | Save autostart config (`{autostart_mariadb, autostart_php}`). |
| POST | `/api/dev/install` | Download a runtime (`{what: "php" \| "mariadb"}`). |
| POST | `/api/dev/php-start` | Start PHP on a folder (`{root, port?}`). |
| POST | `/api/dev/php-ensure` | Reuse-or-start PHP for a folder (`{root}`). |
| POST | `/api/dev/php-stop` | Stop a PHP server (`{id}`). |
| POST | `/api/dev/mariadb-start` | Start MariaDB. |
| POST | `/api/dev/mariadb-stop` | Stop MariaDB (graceful). |

All bind to `127.0.0.1` only. LAN exposure is opt-in (`--share`) and key-gated
for remote clients.

---

## 6. UI internals (`studio-app.html`)

### Mode toggle (CSS)

```css
.devops{display:none;flex:1 1 auto;min-height:0;flex-direction:column;background:var(--bg);overflow:hidden}
body.devmode .workspace,body.devmode .chipbar,body.devmode .crumbs{display:none}
body.devmode #devopsPage{display:flex}
```

### Key JS

```js
let _devTick=null,_devSig="",_devPrev={mdb:null,php:null,mdbUp:null};
function openDevOps(){ body.add("devmode"); show Loading…; renderDevLog(); renderDevOps();
                       if(!_devTick)_devTick=setInterval(devTick,1000); }
function closeDevOps(){ body.remove("devmode"); clearInterval(_devTick); }
async function devTick(){ /* poll /api/dev/status; detect transitions → devLog;
                            full re-render only on shape change (_devSig), else just uptimes */ }
async function renderDevOps(st){ /* build PHP / MariaDB / Settings cards from status */ }
function devLog(msg,kind){ /* append to localStorage 'devlog', cap 200 */ }
```

`go()` (navigation) calls `closeDevOps()` so any explorer navigation returns
you to the 3-pane view.

---

## 7. ⚠️ The white-screen bug — root cause & lesson (do not repeat)

**Symptom:** clicking 🛠 DevOps showed a fully **white** page.

**Cause:** a **CSS class-name collision**. The page container had
`class="devops"` *and* `openDevOps()` added the **same class** `devops` to
`<body>` as the mode flag. The container's default-hide rule
`.devops{display:none}` therefore also matched `<body class="devops">` —
hiding the entire body, so only the browser's default white `<html>` showed.
(`getComputedStyle(document.body).display === "none"` confirmed it; the DOM
itself was correct.)

**Fix:** renamed the **body** mode flag to **`devmode`** (the container keeps
`devops`). Updated CSS selectors and every JS `classList` add/remove/contains/
toggle. Verified live in Chrome (body went `none → flex`; dashboard rendered).

**Lesson:** **never reuse a class that has a `display:none` default rule as a
body/state flag.** State flags get their own dedicated, namespaced class
(`devmode`, not `devops`).

---

## 8. Known limitations & gotchas

- **First download needs internet** (PHP ~30 MB, MariaDB ~100 MB); fully
  offline afterward.
- **MariaDB must be Stopped before closing** — never hard-kill it mid-write.
  The app only ever shuts it down gracefully.
- **Stale server on port 8765**: a leftover background `server.py` can hold the
  port and make the desktop app load mismatched state. Clear it with PowerShell:
  ```powershell
  Get-NetTCPConnection -LocalPort 8765 | Select-Object -Expand OwningProcess | ForEach-Object { Stop-Process -Id $_ -Force }
  ```
  (`kill %1` does **not** work in the non-interactive Bash tool — kill by PID.)
- **Cold-load race**: on first open, cards may flash empty for ~1s while the
  first status fetch lands; a "Loading…" placeholder covers it and `devTick`
  self-heals within one second.

---

## 9. Possible next step (not yet done)

Harden `gui.py` to **pick a free port automatically when 8765 is busy**, so a
stale background server can never hijack the desktop window again. Currently
the desktop shell always uses 8765.

---

*Part of the Studio Explorer project — see `STUDIO-EXPLORER.md` for the full app.*
