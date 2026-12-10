# -*- coding: utf-8 -*-
"""Screen Time - websites: which browser is in front, which site it shows
(through browser.ps1) and each site's icon from the browser's own icon
cache on this PC. No print(): STDOUT is Fenn's protocol channel.

Only host names ("youtube.com") ever reach this file; browser.ps1 keeps the
rest of the address to itself. Nothing here uses the network."""

import glob
import hashlib
import ntpath
import os
import queue
import shutil
import sqlite3
import subprocess
import threading
import time

import winapi

HERE = os.path.dirname(os.path.abspath(__file__))
PRIVATE = "~private"   # the site key for private windows
OTHER = "~other"       # browser time on no website (new tab, settings) - only shown, never stored

# Known browsers by engine. Any other program whose window has a Chromium or
# Firefox address bar is found too (Helper.kind): these only save that first look.
CHROMIUM = {"chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe", "chromium.exe",
            "thorium.exe", "arc.exe", "yandex.exe", "iridium.exe", "supermium.exe", "cent.exe",
            "comet.exe", "dia.exe", "whale.exe", "sidekick.exe", "maxthon.exe", "slimjet.exe", "epic.exe",
            "avastbrowser.exe", "avgbrowser.exe", "ccleanerbrowser.exe", "nortonbrowser.exe", "torch.exe",
            "360chrome.exe", "360se.exe", "qqbrowser.exe", "sogouexplorer.exe", "catsxp.exe", "ungoogled-chromium.exe"}
FIREFOX = {"firefox.exe", "librewolf.exe", "waterfox.exe", "floorp.exe", "zen.exe", "mercury.exe",
           "mullvadbrowser.exe", "icecat.exe", "ghostery.exe", "palemoon.exe", "basilisk.exe", "seamonkey.exe"}
# Built on a browser engine, but not browsers: never asked.
NOT_BROWSERS = {"thunderbird.exe", "betterbird.exe", "msedgewebview2.exe", "explorer.exe"}
ENGINE_CLASSES = ("MozillaWindowClass", "Chrome_WidgetWin_1")
MAX_LOOKS, MAX_LOOKS_GECKO = 3, 8   # looks (2 s apart, while in front) before a program counts as no browser


def browser_kind(path):
    """'chromium', 'firefox' or None for an exe path (the known browsers only; see Helper.kind)."""
    exe = ntpath.basename(path or "").lower()
    if exe in CHROMIUM:
        return "chromium"
    if exe in FIREFOX:
        return "firefox"
    return _found.get(exe) or None


_found = {}   # exe -> "chromium" | "firefox" | "" (looked, no address bar): this session


def _class_of(hwnd):
    buf = winapi.ctypes.create_unicode_buffer(64)
    winapi.u32.GetClassNameW(hwnd, buf, 64)
    return buf.value


def firefox_private(hwnd):
    """Firefox (and forks) give private windows their own taskbar id, whatever the language."""
    aumid = winapi.window_aumid(hwnd, fresh=True) or ""
    return aumid.endswith("PrivateBrowsingAUMID")


def label(site):
    if site == PRIVATE:
        return "Private browsing"
    if site == OTHER:
        return "Other pages"
    return site


class Helper(object):
    """browser.ps1 as a long-running child. ask() never blocks: answers arrive
    on a reader thread and latest() returns the newest one for a window."""

    def __init__(self, log=None, on_change=None):
        self.on_change = on_change   # called (reader thread) with the hwnd when its site changes
        self.proc = None
        self.lock = threading.Lock()
        self.answers = {}      # hwnd -> (site, private, monotonic time)
        self.asked = {}        # hwnd -> monotonic time of the last question
        self.fails = 0
        self.log = log
        self.probes = {}       # exe -> (tries, monotonic time of the last)
        self.probing = {}      # hwnd -> exe being looked at

    def _start(self):
        self.proc = subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", os.path.join(HERE, "browser.ps1")],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=0x08000000,  # CREATE_NO_WINDOW
            cwd=HERE, text=True, encoding="utf-8", errors="replace", bufsize=1)
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        try:
            for line in proc.stdout:
                parts = line.rstrip("\r\n").split("|")
                if len(parts) >= 3 and parts[0] == "k":
                    self._engine(parts[1], parts[2])
                    continue
                if len(parts) >= 4 and parts[0] == "r":
                    try:
                        hwnd = int(parts[1])
                    except ValueError:
                        continue
                    old = self.answers.get(hwnd)
                    self.answers[hwnd] = (parts[2], parts[3] == "1", time.monotonic())
                    if self.on_change and (old is None or old[:2] != (parts[2], parts[3] == "1")):
                        try:
                            self.on_change(hwnd)
                        except Exception:
                            pass
        except (OSError, ValueError):
            pass

    def kind(self, path, hwnd=0):
        """'chromium', 'firefox' or None. A program not on the lists is looked at
        once (in the background) when its window looks like a browser engine's:
        a browser if it has an address bar. Until then None."""
        k = browser_kind(path)
        if k or not hwnd or not path:
            return k
        exe = ntpath.basename(path).lower()
        if exe in _found or exe in NOT_BROWSERS:
            return None
        tries, last = self.probes.get(exe, (0, -99.0))
        now = time.monotonic()
        if now - last < 2.0:
            return None
        try:
            cls = _class_of(hwnd)
        except Exception:
            return None
        if cls not in ENGINE_CLASSES:
            return None
        # a Firefox-engine window shows its address bar to screen readers only some
        # seconds after the first look (a new profile: ~8 s): look longer there
        if tries >= (MAX_LOOKS_GECKO if cls == "MozillaWindowClass" else MAX_LOOKS):
            _found[exe] = ""   # never an address bar: an app (Discord, VS Code, Zotero...)
            return None
        self.probes[exe] = (tries + 1, now)
        self.probing[hwnd] = exe
        self._send("d|%d\n" % hwnd)
        return None

    def _engine(self, hwnd_text, kind):
        try:
            hwnd = int(hwnd_text)
        except ValueError:
            return
        exe = self.probing.pop(hwnd, None)
        if not exe:
            return
        if kind in ("chromium", "firefox"):
            _found[exe] = kind
            if self.on_change:
                try:
                    self.on_change(hwnd)   # look at it again now: it's a browser
                except Exception:
                    pass

    def _send(self, line):
        with self.lock:
            try:
                if self.proc is None or self.proc.poll() is not None:
                    if self.fails > 5:
                        return
                    if self.proc is not None:
                        self.fails += 1
                    self._start()
                self.proc.stdin.write(line)
                self.proc.stdin.flush()
            except (OSError, ValueError):
                self.proc = None

    def ask(self, hwnd, kind, every=2.0):
        now = time.monotonic()
        if now - self.asked.get(hwnd, -99.0) < every:
            return
        self.asked[hwnd] = now
        if len(self.asked) > 128:
            self.asked.clear()
        if kind == "firefox":
            try:
                private = firefox_private(hwnd)
            except Exception:
                private = False
            if private:   # no need to read the address bar at all
                old = self.answers.get(hwnd)
                self.answers[hwnd] = ("", True, now)
                if self.on_change and (old is None or old[:2] != ("", True)):
                    try:
                        self.on_change(hwnd)
                    except Exception:
                        pass
                return
        self._send("q|%d|%s\n" % (hwnd, kind))

    def latest(self, hwnd, max_age=6.0):
        """(site, private) for the window, or None when there's no fresh answer."""
        a = self.answers.get(hwnd)
        if a is None or time.monotonic() - a[2] > max_age:
            return None
        return a[0], a[1]

    def stop(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.stdin.write("quit\n")
                    self.proc.stdin.flush()
                except (OSError, ValueError):
                    pass


# ---------------------------------------------------------------- site icons

def _profile_dbs(browser_paths):
    """Icon databases of every browser profile on this PC: Chromium "Favicons"
    and Firefox "favicons.sqlite"."""
    la = os.environ.get("LOCALAPPDATA", "")
    ra = os.environ.get("APPDATA", "")
    roots = [os.path.join(la, *p) for p in (
        ("Google", "Chrome", "User Data"), ("Microsoft", "Edge", "User Data"),
        ("BraveSoftware", "Brave-Browser", "User Data"), ("Vivaldi", "User Data"),
        ("Chromium", "User Data"), ("Thorium", "User Data"), ("Yandex", "YandexBrowser", "User Data"))]
    roots += [os.path.join(ra, "Opera Software", "Opera Stable"), os.path.join(ra, "Opera Software", "Opera GX Stable")]
    for p in browser_paths:  # portable and per-user installs keep "User Data" next to "Application"
        if p:
            roots.append(os.path.join(os.path.dirname(os.path.dirname(p)), "User Data"))
    out = []
    for r in roots:
        for f in [os.path.join(r, "Favicons")] + glob.glob(os.path.join(r, "*", "Favicons")):
            if os.path.isfile(f) and f not in out:
                out.append(f)
    for base in ("Mozilla\\Firefox", "librewolf", "Waterfox", "Floorp", "zen"):
        out += [f for f in glob.glob(os.path.join(ra, base, "Profiles", "*", "favicons.sqlite")) if f not in out]
    return out


def _query(db, site):
    """Largest PNG icon (<= 64 px) the database has for a page on this site."""
    pats = []
    for scheme in ("https://", "http://"):
        for pre in ("", "www.", "m."):
            pats.append(scheme + pre + site + "/%")
    con = sqlite3.connect("file:%s?mode=ro" % db.replace("\\", "/"), uri=True, timeout=1)
    try:
        tables = set(r[0] for r in con.execute("select name from sqlite_master where type='table'"))
        rows = []
        if "favicon_bitmaps" in tables:  # Chromium
            q = ("select b.width, b.image_data from icon_mapping m join favicon_bitmaps b on b.icon_id = m.icon_id "
                 "where m.page_url like ? order by b.width desc limit 8")
            for p in pats:
                rows += con.execute(q, (p,)).fetchall()
                if rows:
                    break
        elif "moz_icons" in tables:  # Firefox
            q = ("select i.width, i.data from moz_pages_w_icons p join moz_icons_to_pages t on t.page_id = p.id "
                 "join moz_icons i on i.id = t.icon_id where p.page_url like ? order by i.width desc limit 8")
            for p in pats:
                rows += con.execute(q, (p,)).fetchall()
                if rows:
                    break
    finally:
        con.close()
    pngs = [(w or 0, bytes(d)) for w, d in rows if d and bytes(d[:8]) == b"\x89PNG\r\n\x1a\n"]  # Fenn: no ICO/SVG
    small = [p for p in pngs if p[0] <= 64]
    if small:
        return max(small, key=lambda p: p[0])[1]
    return pngs[-1][1] if pngs else None


class SiteIcons(object):
    """icon(site) -> PNG path or None; request(site) looks it up in the background."""

    def __init__(self, data_dir):
        self.dir = os.path.join(data_dir, "icons")
        self.tmp = os.path.join(data_dir, "tmp")
        for d in (self.dir, self.tmp):
            try:
                os.makedirs(d, exist_ok=True)
            except OSError:
                pass
        self.browser_paths = set()
        self.missing = {}      # site -> monotonic time it wasn't found (retry after 15 min)
        self.pending = set()
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        self.copies = {}       # db -> (copy path, monotonic time)
        threading.Thread(target=self._work, daemon=True).start()

    def file(self, site):
        safe = "".join(ch if ch.isalnum() or ch in ".-" else "_" for ch in site)[:60]
        return os.path.join(self.dir, "site-%s.png" % safe)

    def icon(self, site):
        if not site or site.startswith("~"):
            return None
        path = self.file(site)
        return path if os.path.isfile(path) else None

    def request(self, site, browser_path=None):
        if browser_path:
            self.browser_paths.add(browser_path)
        if not site or site.startswith("~"):
            return
        with self.lock:
            if site in self.pending or os.path.isfile(self.file(site)):
                return
            if time.monotonic() - self.missing.get(site, -9999.0) < 900:
                return
            self.pending.add(site)
        self.jobs.put(site)

    def _copy(self, db):
        """Browsers keep their icon database open, so read a fresh copy (reused for 10 minutes)."""
        now = time.monotonic()
        hit = self.copies.get(db)
        if hit and now - hit[1] < 600 and os.path.isfile(hit[0]):
            return hit[0]
        dst = os.path.join(self.tmp, "fav-%s.db" % hashlib.sha1(db.encode("utf-8")).hexdigest()[:10])
        shutil.copyfile(db, dst)
        self.copies[db] = (dst, now)
        return dst

    def _work(self):
        while True:
            site = self.jobs.get()
            data = None
            try:
                for db in _profile_dbs(sorted(self.browser_paths)):
                    try:
                        data = _query(self._copy(db), site)
                    except (OSError, sqlite3.Error):
                        data = None
                    if data:
                        break
            except Exception:
                data = None
            if data:
                dst = self.file(site)
                try:
                    with open(dst + ".tmp", "wb") as f:
                        f.write(data)
                    os.replace(dst + ".tmp", dst)
                except OSError:
                    pass
            else:
                self.missing[site] = time.monotonic()
            with self.lock:
                self.pending.discard(site)
