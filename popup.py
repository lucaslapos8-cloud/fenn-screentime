# -*- coding: utf-8 -*-
"""Screen Time - the "Time Limit" popups (limit.ps1, a WPF window each) as
child processes. One popup per window: YouTube in Helium and in Chrome each
get their own. show() returns at once; the answer arrives later through
on_answer (called on a reader thread; main.py hands it to its own loop).
No print()."""

import os
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))
MAX_AGE = 300.0  # a stuck window never blocks limits for good


class Popup(object):
    def __init__(self, on_answer):
        self.on_answer = on_answer
        self.lock = threading.Lock()
        self.open = {}  # proc -> (info, started); toasts aren't kept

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
            if proc.poll() is not None and now - started > 3:
                with self.lock:
                    self.open.pop(proc, None)
                continue
            out.append((proc, info))
        return out

    def busy(self, hwnd=None):
        """A popup is up (on that window, when one is given)."""
        return any(hwnd is None or (info or {}).get("hwnd") == int(hwnd or 0) for _, info in self.popups())

    def show(self, kind, app_name, accent, dark, hwnd=0, seconds=15, info=None, page=False):
        """kind: ask | strict | save | again | toast. Toasts don't count as popups.
        page: a website's limit, so only the page is covered (tabs stay usable)."""
        args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-STA",
                "-File", os.path.join(HERE, "limit.ps1"),
                "-Kind", kind, "-App", app_name.replace('"', "'"), "-Accent", accent,
                "-Theme", "dark" if dark else "light", "-Hwnd", str(int(hwnd or 0)), "-Seconds", str(int(seconds)),
                "-Parent", str(os.getpid())]  # it closes itself once this plugin process is gone
        if page:
            args.append("-Page")
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000, cwd=HERE, text=True, encoding="utf-8", errors="replace")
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
        """Closes one popup, every popup about a key, or all of them."""
        with self.lock:
            procs = list(self.open)
        for p in procs:
            info = self.open.get(p, ({}, 0))[0]
            if (proc is None or p is proc) and (key is None or info.get("key") == key):
                self._kill(p)

    def _kill(self, proc):
        if proc.poll() is None:
            try:
                proc.kill()
            except OSError:
                pass
        with self.lock:
            self.open.pop(proc, None)
