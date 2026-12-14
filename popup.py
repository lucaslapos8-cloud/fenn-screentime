# -*- coding: utf-8 -*-
"""Screen Time - the "Time Limit" popups. One popup per window: YouTube in
Helium and in Chrome each get their own. show() returns at once; the answer
arrives later through on_answer (called on a reader thread; main.py hands it
to its own loop). No print().

Two ways to show them:
  - the native shield (shield.cs): compiled on this PC with the C# compiler
    that ships with Windows, kept running while limits are set; a popup is a
    window it opens in a blink and follows within a few milliseconds;
  - limit.ps1 (PowerShell + WPF), one process per popup: the fallback while
    the shield is being built, or if it can't be."""

import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_AGE = 300.0  # a stuck window never blocks limits for good
NO_WINDOW = 0x08000000
SHIELD_REFS = ["PresentationFramework.dll", "PresentationCore.dll", "WindowsBase.dll", "System.Xaml.dll",
               "System.Drawing.dll", "System.Windows.Forms.dll", "UIAutomationClient.dll", "UIAutomationTypes.dll",
               # the live picture (Windows.Graphics.Capture): .NET's WinRT bridge + Windows' own metadata
               "System.Runtime.dll", "System.Runtime.WindowsRuntime.dll", "System.Runtime.InteropServices.WindowsRuntime.dll"]
SHIELD_WINMD = ["Windows.Foundation.winmd", "Windows.Graphics.winmd"]


def build_shield(data_dir):
    """Compiles shield.cs into <data>/bin/shield-<hash>.exe (once per version
    of the source) and returns its path, or None when it can't be built."""
    try:
        with open(os.path.join(HERE, "shield.cs"), "rb") as f:
            code = f.read()
        tag = hashlib.sha1(code + b"|".join(r.encode() for r in SHIELD_REFS + SHIELD_WINMD)).hexdigest()[:10]
        bindir = os.path.join(data_dir, "bin")
        os.makedirs(bindir, exist_ok=True)
        exe = os.path.join(bindir, "shield-%s.exe" % tag)
        if os.path.exists(exe):
            return exe
        windir = os.environ.get("WINDIR", r"C:\Windows")
        base = None
        for fw in ("Framework64", "Framework"):
            cand = os.path.join(windir, "Microsoft.NET", fw, "v4.0.30319")
            if os.path.exists(os.path.join(cand, "csc.exe")):
                base = cand
                break
        if base is None:
            sys.stderr.write("shield: no C# compiler (.NET Framework 4) found, using PowerShell popups\n")
            return None
        tmp = os.path.join(bindir, "shield-%s.new.exe" % tag)
        args = [os.path.join(base, "csc.exe"), "-nologo", "-target:winexe", "-optimize+", "-out:" + tmp,
                "-lib:" + os.path.join(base, "WPF")] + ["-r:" + r for r in SHIELD_REFS] + \
               ["-r:" + os.path.join(windir, "System32", "WinMetadata", m) for m in SHIELD_WINMD] + [os.path.join(HERE, "shield.cs")]
        r = subprocess.run(args, capture_output=True, text=True, timeout=180, creationflags=NO_WINDOW, cwd=bindir)
        if r.returncode != 0 or not os.path.exists(tmp):
            sys.stderr.write("shield: compile failed, using PowerShell popups\n%s\n" % (r.stdout or "")[-1500:])
            return None
        os.replace(tmp, exe)
        for name in os.listdir(bindir):   # older builds (one still running stays until it ends)
            if name.startswith("shield-") and name.endswith(".exe") and name != os.path.basename(exe):
                try:
                    os.remove(os.path.join(bindir, name))
                except OSError:
                    pass
        return exe
    except Exception as e:  # never let the shield stop the plugin: PowerShell still works
        sys.stderr.write("shield: %s\n" % e)
        return None


class Shield(object):
    """The resident shield.exe: show|..., close|id, end|id, rearm|id|kind|seconds in;
    ready, a|<id>|<answer> and h|<id>|<answer> (answered but still up: a held website popup) out."""

    def __init__(self, exe, on_answer):
        self.exe = exe
        self.on_answer = on_answer   # (id, kind, answer, info, held)
        self.proc = None
        self.ready = False
        self.stopping = False
        self.fails = 0
        self.lock = threading.Lock()
        self.pending = {}            # id -> (kind, info)
        self.next_id = 1

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def usable(self):
        return self.ready and self.alive()

    def warm(self, want):
        if want and not self.alive() and self.fails < 5:
            self.start()
        elif not want and self.alive() and not self.pending:
            self.stop()

    def start(self):
        self.ready = False
        self.stopping = False
        try:
            proc = subprocess.Popen([self.exe, "--parent", str(os.getpid()), "--xaml", os.path.join(HERE, "shield.xaml")],
                                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                    creationflags=NO_WINDOW, cwd=HERE, text=True, encoding="utf-8", errors="replace")
        except OSError:
            self.fails += 1
            self.proc = None
            return
        self.proc = proc
        threading.Thread(target=self._read, args=(proc,), daemon=True).start()

    def stop(self):
        proc, self.proc = self.proc, None
        self.ready = False
        self.stopping = True
        if proc is None:
            return
        try:
            proc.stdin.write("quit\n")
            proc.stdin.flush()
            proc.stdin.close()
        except (OSError, ValueError):
            pass
        threading.Timer(2.0, lambda: proc.poll() is None and proc.kill()).start()

    def _read(self, proc):
        try:
            for line in proc.stdout:
                line = line.strip()
                if line == "ready":
                    if proc is self.proc:
                        self.ready = True
                        self.fails = 0
                elif line.startswith(("a|", "h|")):
                    parts = line.split("|", 2)
                    try:
                        sid = int(parts[1])
                    except (ValueError, IndexError):
                        continue
                    held = line.startswith("h|")
                    with self.lock:
                        item = self.pending.get(sid) if held else self.pending.pop(sid, None)
                    if item is not None:
                        self.on_answer(sid, item[0], parts[2] if len(parts) > 2 else "exit", item[1], held)
        except (OSError, ValueError):
            pass
        if proc is self.proc:   # it ended on its own: popups that were up went away unanswered
            self.ready = False
            if not self.stopping:
                self.fails += 1
            with self.lock:
                left, self.pending = self.pending, {}
            for sid, (kind, info) in left.items():
                self.on_answer(sid, kind, "exit", info, False)

    def show(self, kind, app_name, accent, theme, hwnd, seconds, info, page):
        """The popup's id, or None when the shield can't take it now.
        theme: dark | light, plus "-solid" for a filled card instead of glass, or "-acrylic"
        (test) for Windows' own live acrylic behind the card (the PowerShell fallback shows glass)."""
        if not self.usable():
            return None
        with self.lock:
            sid = self.next_id
            self.next_id += 1
            self.pending[sid] = (kind, info)
        line = "show|%d|%s|%s|%s|%d|%d|%d|%s\n" % (
            sid, kind, accent, theme, int(hwnd or 0), int(seconds), 1 if page else 0,
            base64.b64encode(app_name.encode("utf-8")).decode("ascii"))
        try:
            self.proc.stdin.write(line)
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            with self.lock:
                self.pending.pop(sid, None)
            return None
        return sid

    def _send(self, line):
        try:
            self.proc.stdin.write(line + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError, AttributeError):
            pass

    def close(self, sid):
        self._send("close|%d" % sid)

    def end(self, sid):
        self._send("end|%d" % sid)

    def rearm(self, sid, kind, seconds):
        with self.lock:
            if sid in self.pending:
                self.pending[sid] = (kind, self.pending[sid][1])
        self._send("rearm|%d|%s|%d" % (sid, kind, int(seconds)))


class Popup(object):
    def __init__(self, on_answer):
        self.on_answer = on_answer
        self.lock = threading.Lock()
        self.open = {}  # proc -> (info, started); toasts aren't kept
        self.spare = None  # a limit.ps1 -Standby, loaded and waiting: popups show at once
        self.spare_after = 0.0  # no new spare until then: its start-up would slow the popup that's opening
        self.shield = None      # the native shield, once it's built

    def attach_shield(self, exe):
        if exe:
            self.shield = Shield(exe, self._shield_answer)

    def showing_pids(self):
        """Programs with a Time Limit window up right now (memtrim leaves them alone)."""
        with self.lock:
            keys = list(self.open)
        pids = set()
        for k in keys:
            if isinstance(k, tuple):
                sh = self.shield
                if sh is not None and sh.proc is not None:
                    pids.add(sh.proc.pid)
            elif getattr(k, "pid", None):
                pids.add(k.pid)
        return pids

    def _shield_answer(self, sid, kind, answer, info, held=False):
        if held:   # a website's popup stays up while its tab closes
            info = dict(info or {}, held=True)
        else:
            with self.lock:
                self.open.pop(("shield", sid), None)
        self.on_answer(kind, answer, info)

    def end(self, proc):
        """Fades a popup out (PowerShell popups just close)."""
        if isinstance(proc, tuple) and self.shield is not None:
            self.shield.end(proc[1])
            with self.lock:
                self.open.pop(proc, None)
        else:
            self._kill(proc)

    def rearm(self, proc, kind, seconds):
        """A held website popup: ready again for the next tab of the same site."""
        if isinstance(proc, tuple) and self.shield is not None:
            self.shield.rearm(proc[1], kind, seconds)

    def _spawn(self, extra):
        return subprocess.Popen(
            ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-STA",
             "-File", os.path.join(HERE, "limit.ps1"), "-Parent", str(os.getpid())] + extra,  # closes when we're gone
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            creationflags=0x08000000, cwd=HERE, text=True, encoding="utf-8", errors="replace")

    def warm(self, want):
        """Keeps one popup ready while limits are set (want), none otherwise."""
        if self.shield is not None:
            self.shield.warm(want)
            if self.shield.usable():   # the shield is the ready popup: no PowerShell spare needed
                want = False
        spare = self.spare
        if want and (spare is None or spare.poll() is not None) and time.monotonic() >= self.spare_after:
            try:
                self.spare = self._spawn(["-Standby"])
            except OSError:
                self.spare = None
        elif not want and spare is not None:
            self.spare = None
            self._end(spare)

    def _end(self, proc):
        try:
            proc.stdin.close()  # a standby exits when its input ends
        except (OSError, ValueError):
            pass
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass

    def popups(self):
        """[(proc, info)] of the popups still up."""
        now = time.monotonic()
        with self.lock:
            items = list(self.open.items())
        out = []
        for proc, (info, started) in items:
            if now - started > MAX_AGE:
                self._kill(proc)
                continue
            if isinstance(proc, tuple):   # a shield popup: its answer removes it
                out.append((proc, info))
                continue
            if proc.poll() is not None and now - started > 3:
                with self.lock:
                    self.open.pop(proc, None)
                continue
            out.append((proc, info))
        return out

    def busy(self, hwnd=None):
        """A popup is up (on that window, when one is given)."""
        return any(hwnd is None or (info or {}).get("hwnd") == int(hwnd or 0) for _, info in self.popups())

    @staticmethod
    def _order(proc, order):
        proc.stdin.write(order + "\n")
        proc.stdin.flush()
        proc.stdin.close()

    def show(self, kind, app_name, accent, theme, hwnd=0, seconds=15, info=None, page=False):
        """kind: ask | locked (ask without ignoring) | strict | save | again | toast. Toasts don't count as popups.
        page: a website's limit, so only the page is covered (tabs stay usable)."""
        if self.shield is not None:
            sid = self.shield.show(kind, app_name, accent, theme, hwnd, seconds, info, page)
            if sid is not None:
                if kind != "toast":
                    with self.lock:
                        self.open[("shield", sid)] = (info or {}, time.monotonic())
                return
        order = base64.b64encode(json.dumps({
            "kind": kind, "app": app_name, "accent": accent, "theme": theme,
            "hwnd": int(hwnd or 0), "seconds": int(seconds), "page": bool(page)}).encode("utf-8")).decode("ascii")
        proc, self.spare = self.spare, None
        self.spare_after = time.monotonic() + 1.5
        if proc is None or proc.poll() is not None:
            proc = self._spawn(["-Standby"])  # none ready: the same thing, just slower
        try:
            self._order(proc, order)
        except (OSError, ValueError):  # the spare died just now: a fresh one
            proc = self._spawn(["-Standby"])
            self._order(proc, order)
        if kind != "toast":
            with self.lock:
                self.open[proc] = (info or {}, time.monotonic())
        threading.Thread(target=self._read, args=(proc, kind, info), daemon=True).start()

    def _read(self, proc, kind, info):
        answer = "exit"
        try:
            for line in proc.stdout:
                line = line.strip()
                if line:
                    answer = line
                    break
        except (OSError, ValueError):
            pass
        with self.lock:
            self.open.pop(proc, None)
        self.on_answer(kind, answer, info)

    def close(self, proc=None, key=None):
        """Closes one popup, every popup about a key, or all of them (and the spare)."""
        if proc is None and key is None:
            self.warm(False)
        with self.lock:
            procs = list(self.open)
        for p in procs:
            info = self.open.get(p, ({}, 0))[0]
            if (proc is None or p is proc) and (key is None or info.get("key") == key):
                self._kill(p)
        if proc is None and key is None and self.shield is not None:
            self.shield.stop()   # everything closes: the plugin stops or restarts

    def _kill(self, proc):
        if isinstance(proc, tuple):
            if self.shield is not None:
                self.shield.close(proc[1])
            with self.lock:
                self.open.pop(proc, None)
            return
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        with self.lock:
            self.open.pop(proc, None)
