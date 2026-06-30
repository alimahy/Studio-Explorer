# 🗂️ Studio Explorer

A custom, single-purpose **workspace folder explorer + universal smart-preview system**, built for a designer/developer who lives in `D:\Workspace`. It started as one HTML file and grew into a small, fully offline-capable desktop app with a Python engine, rich previews for ~every file type, a mini dev-server stack, an interactive canvas, and a native window.

> **Philosophy:** the HTML *is* the product; Python is the engine; the desktop window is just a frame around it. Portable, open-source, and offline-first wherever possible.

---

## 🚀 Quick start

| How | Command / action |
|---|---|
| **Desktop app** (recommended) | Double-click **`Studio Explorer`** on the Desktop, or `Start Studio Explorer.bat` → option **[1]** |
| **Browser** | `python server.py` → opens `http://127.0.0.1:8765/` |
| **Share on LAN** | `python server.py --share` (prints a URL with an access key) |
| **Make/refresh desktop icon** | `Create Desktop Shortcut.bat` |

Requires **Python 3** on PATH. No `pip install` needed for the core (standard library only). Optional extras: `pywebview` (native window — already installed here), `Pillow` (faster gallery thumbnails — already installed here).

---

## 🧱 Architecture

Three layers, one product:

```
┌─────────────────────────────────────────────┐
│  gui.py        native window (pywebview)      │  ← thin shell (~150 lines)
│                frameless, drag-drop, dialogs  │
├─────────────────────────────────────────────┤
│  studio-app.html   the entire UI + previews   │  ← the product (~1300 lines JS)
├─────────────────────────────────────────────┤
│  server.py     Python stdlib engine           │  ← filesystem, streaming,
│                127.0.0.1:8765                  │     processes, downloads
└─────────────────────────────────────────────┘
```

**Why this shape and not a native (Tkinter) rewrite:** every rich preview — 3D models, PSD, PDF, video, fonts — is rendered by web tech that has no good native-Python equivalent. The browser/WebView is the best universal renderer. So we keep the web app and wrap it in a real window. The GUI-vs-browser choice is **not** a performance lever (same Chromium/WebView2 engine either way) — real performance wins live in the backend.

### Files

| File | Purpose |
|---|---|
| `server.py` | Backend: file APIs, media streaming, previews data, dev-server manager, vendor proxy, LAN sharing |
| `studio-app.html` | The app — UI, all preview renderers, canvas, context menus (talks to `server.py` via `fetch`) |
| `gui.py` | pywebview desktop window; auto-starts services; native dialogs + window controls |
| `Start Studio Explorer.bat` | Launcher menu (start / share / stop / status) |
| `Create Desktop Shortcut.bat` | Creates the desktop `.lnk` |
| `studio-explorer.html` | The *original* standalone single-file version (File System Access API) — superseded |
| `runtimes/`, `vendor/`, `.cache/` | Auto-created: portable PHP/MariaDB, offline JS libs, thumbnail cache (git-ignored) |

---

## ✨ Features

### Browsing
- **3-pane layout:** folder tree │ files │ smart preview, with drag-to-resize dividers.
- **Workspace root = navigation ceiling.** Set it with **📂 Workspace**; the breadcrumb starts there and **up** can't go above it.
- **⬇ Downloads** shortcut button (jumps to your Downloads folder).
- **Lazy folder tree** (reads a folder only when expanded) + toggleable **ignore list** (`node_modules`, `.git`, `vendor`, …) so dev folders never freeze it.
- **Gallery ⇄ List** view toggle for the Files pane. Gallery shows folders + text files as a list (with 3-line text peeks) and images/PDFs as thumbnails.
- **Filter chips** (Images / 3D / Code / Data / Docs / Fonts / Media / Design) + **search** (filter current folder; **Enter** = recursive search of subfolders).
- **Right-click context menus** everywhere (files, folders, tree, gallery): Open, Reveal, Copy path/name, Download, Add to canvas, Run as PHP, **Open in Terminal**, **Open Claude CLI here**.
- **Drag & drop** files/folders onto the window.

### Smart previews
| Type | Preview |
|---|---|
| Images / SVG | Fit-to-view + zoom/pan, **Fit / 100% / +/−**, dimensions |
| PDF | Inline viewer with **Fit page / Fit width / 100%** |
| Markdown | Rendered ↔ source |
| Fonts (ttf/otf/woff) | Live type specimen (editable text, size ladder, glyphs) |
| Video / Audio | Inline player with **HTTP Range streaming** (instant seeking) |
| Code | Syntax highlighting + line numbers (offline highlighter) |
| CSV / JSON | Sortable tables (JSON arrays → table) |
| **SQL** | Source / schema list / **ER-diagram canvas** (see below) |
| **SQLite `.db`** | Browse tables & rows (built-in `sqlite3`) |
| **3D** (glb/gltf/obj/stl/ply/fbx) | three.js viewer — orbit/zoom, auto-rotate, wireframe, stats; **GLTF/OBJ resolve their `.bin`/`.mtl`/textures** |
| **PSD** | Rendered composite via `ag-psd` |
| **AI / EPS** | Rendered as PDF (when PDF-compatible) + embedded preview |
| **FIG / Sketch / XD** | Extracted cover thumbnail |
| **Office** (docx/xlsx/pptx) | Word → text · Excel → tables with sheet tabs · PowerPoint → slide outline (stdlib OOXML parsing) |
| **HTML** | Live render in an **in-app browser** (relative assets resolve) |
| **PHP** | Rendered live by PHP in the **in-app browser** (address bar, back/fwd/reload, open-in-default-browser) |
| Anything else | Embedded-thumbnail scan, else logged to the **Unpreviewed list** |

- **Focus mode (⛶):** collapse the side panels so the preview fills the width (Esc to exit).
- **Empty state:** a playful generated **Lottie** character with a thought-bubble quote — click it to shuffle.

### Canvas / multi-file
- **SQL ER-diagram canvas:** parses `CREATE TABLE` (PK, FK, composite keys, `ENGINE=` clauses) and draws **draggable table boxes with foreign-key links**; pan/zoom/fit. **Multi-select several `.sql` files** to merge schemas onto one canvas (cross-file FKs linked by name).
- **Multi-file board:** **Ctrl/Cmd-click** files (or right-click → Add to canvas) to drop them on a **canvas of full-resolution cards** — images, scrollable PDFs, text, etc. Cards are **draggable and resizable**; the board **auto-opens and live-updates** as you add/remove.
- **Server-side thumbnail cache** (Pillow) for the folder gallery — a folder of 20 MB photos loads as ~15 KB thumbnails instead of ~1 GB.

### Dev servers (portable, open-source)
- **🧪 Dev panel** downloads **portable PHP** (`windows.php.net`, auto-`php.ini` with mysqli/pdo_mysql/…) and **portable MariaDB** (official release API, checksum-verified) into `runtimes/`.
- **Run any folder as a PHP app** (`php -S`), reused per folder; view it in the in-app browser.
- **Start/Stop MariaDB** safely: graceful shutdown only, refuses double-start, `atexit` cleanup — to avoid the data corruption a hard-kill would cause.
- Desktop app **auto-starts** PHP + MariaDB on launch.

### Sharing & system
- **LAN sharing** (`--share`): other devices open a printed URL **with an access key**; loopback (your own machine) never needs the key. **🖧 Devices** panel lists who's connected + the share link.
- **Native actions:** Open in default app, Reveal in Explorer, Open in Terminal, launch Claude CLI — all run on the host.
- **Offline vendoring:** three.js, ag-psd, and lottie-web are fetched once through a caching proxy into `vendor/`, then served locally forever.

### Desktop GUI (pywebview)
- **Frameless window** with a custom in-app title bar (drag to move, minimize / maximize / close, double-click to maximize).
- **Custom resize grips** (8 edges/corners) and **rounded corners** (Windows 11 DWM).
- Native **Open Folder** dialog and **OS drag-drop with real paths**.

---

## 🛤️ How we built it — the journey

Built iteratively, one request at a time. Each step: implement → validate syntax (`py_compile` + Node `vm`) → functionally test the cheap logic → record in memory.

1. **The single file.** Started as `studio-explorer.html` — a 3-pane explorer using the browser's File System Access API. Lazy tree + ignore list (so `node_modules` wouldn't freeze it), smart previews for images/PDF/fonts/code/CSV/JSON/SQL, dark "studio" UI.
2. **Python backend.** Rebuilt as `server.py` (stdlib) + `studio-app.html`. Unlocked native app launch, Reveal-in-Explorer, real `.db` tables, **HTTP Range streaming**, and no permission prompts.
3. **3D + archives + design files.** Added three.js 3D previews, browsing **archives as folders** (`.zip`/`.tar` via stdlib) with red-tinted contents, design-format previews (PSD via ag-psd, AI→PDF, FIG/Sketch thumbnails), and an **Unpreviewed log** to track formats to add later.
4. **Offline + the desktop app.** A caching **vendor proxy** made the CDN libs work offline; built `gui.py` (pywebview) for a native window; later made it **frameless** with custom controls, resize grips, and rounded corners; added a **launcher** and **desktop shortcut**.
5. **Run smoother.** Established that GUI-vs-browser doesn't affect speed; the win was a **server-side thumbnail cache** for the gallery.
6. **Dev stack.** Downloadable **portable PHP + MariaDB**, run folders as PHP apps, an in-app browser for HTML/PHP with address bar + controls, and **auto-start** on GUI launch.
7. **Office + SQL canvas.** Real Office previews (docx/xlsx/pptx) via stdlib OOXML parsing; an **interactive ER-diagram canvas** for SQL with foreign-key links and **multi-file merge**.
8. **Canvas board.** Multi-select → a **movable, resizable canvas** of full-resolution files (scrollable PDFs included) that **auto-opens and live-updates**.
9. **Polish.** Right-click context menus; Open-in-Terminal / Claude CLI; Downloads shortcut; compact toolbar with the workspace ceiling; a more **dynamic preview pane** (focus mode + richer header); a funny **Lottie** empty state.

### Working principles we settled on
- **Validate every change** before claiming done (syntax always; logic via unit-style tests where possible). The interactive bits (canvas drag, 3D render, Lottie) need a real browser, and that's called out honestly.
- **Offline / portable first** — vendor libs locally, prefer stdlib, no surprise dependencies.
- **Be honest about limits** — e.g., sandbox can't launch apps (so we added the backend); Office previews are *content*, not pixel-perfect layout; MariaDB must be shut down gracefully.
- **Watch the footguns** — `node_modules` freezing the tree, orphaned `mysqld` corrupting data, stale servers holding port 8765 (`kill %1` doesn't work in non-interactive shells — kill by PID).

---

## ⚠️ Known limitations
- **First run of 3D / PSD / Lottie / dev runtimes needs internet** (to cache the libs/downloads); fully offline afterward.
- **Office previews show content, not exact layout** — true rendering would need LibreOffice headless.
- **Legacy `.doc/.xls/.ppt`** (binary) aren't parsed — re-save as the modern format.
- **`.rar` / `.7z`** aren't browsable (no stdlib reader); `.zip`/`.tar` are.
- **LAN sharing** exposes file browsing + app-launch to the network — only share the keyed link with people you trust; the in-app browser's address bar can't track in-page link clicks across origins.
- **MariaDB:** always Stop it before closing; never hard-kill it mid-write.

---

## 🔌 Backend API (reference)
`GET` `/api/roots` · `/api/list` · `/api/tree` · `/api/gallery` · `/api/text` · `/api/file` (Range) · `/api/thumb` · `/api/gthumb` · `/api/office` · `/api/sqlite` · `/api/search` · `/api/stat` · `/api/devices` · `/api/dev/status` · `/raw/<path>` · `/vendor/<lib>/…`
`POST` `/api/open` · `/api/reveal` · `/api/terminal` · `/api/log-unpreviewed` · `/api/unpreviewed-clear` · `/api/dev/install|php-start|php-ensure|php-stop|mariadb-start|mariadb-stop`

Binds to `127.0.0.1` only (LAN binding is opt-in via `--share`, then key-gated for remote clients).

---

*Built collaboratively, one feature at a time. 🛠️*
