#!/usr/bin/env python3
"""
Studio Explorer — desktop window
================================
Runs the same app inside a native OS window instead of a browser tab.

    python gui.py

Why a window instead of a full native (Tkinter) rewrite: every rich preview
(3D models, PSD, PDF, video, fonts, SVG) is rendered by web technology that has
no good native-Python equivalent. So we keep the web app and wrap it in a real
window — gaining native drag-and-drop of folders (with real paths), a native
"Open Folder" dialog, and an app-like feel, while losing none of the previews.

Needs one optional package:   pip install pywebview
If it's missing, this script just opens the app in your default browser.
"""
import sys, time, threading
import server  # reuse the exact same backend


def run_server():
    from http.server import ThreadingHTTPServer
    server.parse_args(sys.argv)          # honours --share / --port / --key too
    server.load_log()
    httpd = ThreadingHTTPServer((server.HOST, server.PORT), server.Handler)
    httpd.serve_forever()


class Api:
    """Exposed to the web app as window.pywebview.api.* — dialogs + window controls."""
    _max = False

    def _w(self):
        import webview
        return webview.windows[0]

    # window controls (custom frameless title bar)
    def win_min(self):
        try: self._w().minimize()
        except Exception: pass

    def win_max(self):
        try:
            if self._max:
                self._w().restore()
            else:
                self._w().maximize()
            self._max = not self._max
        except Exception:
            pass
        return self._max

    def win_close(self):
        try: self._w().destroy()
        except Exception: pass

    def win_bounds(self, x, y, w, h):
        """Move + resize (used by the in-app resize grips)."""
        try:
            win = self._w()
            win.resize(max(600, int(w)), max(400, int(h)))
            win.move(int(x), int(y))
        except Exception:
            pass

    def open_external(self, url):
        import webbrowser
        try:
            webbrowser.open(url); return True
        except Exception:
            return False

    # native dialogs
    def pick_folder(self):
        import webview
        try:
            res = self._w().create_file_dialog(webview.FOLDER_DIALOG)
            return res[0] if res else None
        except Exception:
            return None

    def pick_files(self):
        import webview
        try:
            res = self._w().create_file_dialog(webview.OPEN_DIALOG, allow_multiple=True)
            return list(res) if res else []
        except Exception:
            return []


def autostart_services():
    """On launch: only start what the user enabled in DevOps Controls (default: nothing)."""
    try:
        cfg = server.load_dev_config()
        if cfg.get("autostart_mariadb"):
            if not server.mariadb_installed():
                server.install_mariadb()
            if server.mariadb_installed() and not server.mariadb_running():
                server.start_mariadb()           # graceful stop handled by atexit
        if cfg.get("autostart_php"):
            if not server._php_exe():
                server.install_php()
            if server._php_exe():
                server.php_ensure(server.START)
    except Exception as e:
        print("autostart:", e)

def main():
    t = threading.Thread(target=run_server, daemon=True)
    t.start()
    threading.Thread(target=autostart_services, daemon=True).start()
    time.sleep(0.6)
    url = f"http://127.0.0.1:{server.PORT}/"

    try:
        import webview
    except ImportError:
        print("pywebview isn't installed — opening in your browser instead.")
        print("For the desktop window, run:  pip install pywebview")
        import webbrowser
        webbrowser.open(url)
        print(f"Serving {url}  (Ctrl+C to stop)")
        try:
            while True:
                time.sleep(1)
        except KeyboardInterrupt:
            pass
        return

    print(f"Studio Explorer desktop window  ->  {url}")
    webview.create_window(
        "Studio Explorer", url,
        width=1440, height=920, min_size=(900, 600),
        js_api=Api(), text_select=True,
        frameless=True, easy_drag=False,   # custom in-app title bar handles move/controls
    )
    def polish():
        # round the window corners on Windows 11 (no-op elsewhere)
        import time, ctypes
        time.sleep(0.5)
        try:
            hwnd = int(webview.windows[0].native.Handle.ToInt32())
            pref = ctypes.c_int(2)  # DWMWCP_ROUND
            ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 33, ctypes.byref(pref), ctypes.sizeof(pref))
        except Exception:
            pass

    # drag-drop of OS files/folders into the window + corner polish
    try:
        webview.start(polish, drag_drop=True)
    except TypeError:
        webview.start(polish)   # older pywebview without the drag_drop kwarg


if __name__ == "__main__":
    main()
