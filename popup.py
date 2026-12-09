# -*- coding: utf-8 -*-
"""Screen Time - the "Time Limit" popup (limit.ps1, a WPF window) as a child
process. show() returns at once; the answer arrives later through on_answer
(called on a reader thread; main.py hands it to its own loop). No print()."""

import os
import subprocess
import threading
import time

HERE = os.path.dirname(os.path.abspath(__file__))


class Popup(object):
    def __init__(self, on_answer):
        self.on_answer = on_answer
        self.proc = None
        self.info = None      # what the open popup is about
        self.started = 0.0

    def busy(self):
        if self.proc is None:
            return False
        if self.proc.poll() is not None and time.monotonic() - self.started > 3:
            return False
        if time.monotonic() - self.started > 300:  # a stuck window never blocks limits for good
            self.close()
            return False
        return True

    def show(self, kind, app_name, accent, dark, hwnd=0, seconds=15, info=None, page=False):
        """kind: ask | strict | save | again | toast. Toasts don't occupy the popup slot.
        page: a website's limit, so only the page is covered (tabs stay usable)."""
        args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-STA",
                "-File", os.path.join(HERE, "limit.ps1"),
                "-Kind", kind, "-App", app_name.replace('"', "'"), "-Accent", accent,
                "-Theme", "dark" if dark else "light", "-Hwnd", str(int(hwnd or 0)), "-Seconds", str(int(seconds))]
        if page:
            args.append("-Page")
        proc = subprocess.Popen(args, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                creationflags=0x08000000, cwd=HERE, text=True, encoding="utf-8", errors="replace")
        if kind != "toast":
            self.proc, self.info, self.started = proc, info, time.monotonic()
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
        if kind != "toast" and proc is self.proc:
            self.proc = None
        self.on_answer(kind, answer, info)

    def close(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.kill()
            except OSError:
                pass
        self.proc = None
