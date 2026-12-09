# -*- coding: utf-8 -*-
"""Screen Time - which programs are making sound right now (Windows Core
Audio through ctypes, no print()). A background thread looks once a second
at every audio session on every active output device and remembers the
programs whose sound level is above silence; playing() returns those heard
in the last few seconds, as lowercase exe paths. Browsers play sound from a
helper process, so programs are matched by exe path, not process id."""

import ctypes
import threading
import time
from ctypes import wintypes as wt

ole32 = ctypes.OleDLL("ole32")
k32 = ctypes.WinDLL("kernel32", use_last_error=True)


class GUID(ctypes.Structure):
    _fields_ = [("a", wt.DWORD), ("b", wt.WORD), ("c", wt.WORD), ("d", ctypes.c_ubyte * 8)]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


CLSID_MMDeviceEnumerator = _guid("{BCDE0395-E52F-467C-8E3D-C4579291692E}")
IID_IMMDeviceEnumerator = _guid("{A95664D2-9614-4F35-A746-DE8DB63617E6}")
IID_IAudioSessionManager2 = _guid("{77AA99A0-1BD6-484F-8BC7-2C654C9A9B6F}")
IID_IAudioSessionControl2 = _guid("{BFB7FF88-7239-4FC9-8FA2-07C950BE9C6D}")
IID_IAudioMeterInformation = _guid("{C02216F6-8C67-4B5B-9D00-D008E73E0064}")
ole32.CoCreateInstance.argtypes = [ctypes.POINTER(GUID), ctypes.c_void_p, wt.DWORD, ctypes.POINTER(GUID),
                                   ctypes.POINTER(ctypes.c_void_p)]
k32.OpenProcess.argtypes = [wt.DWORD, wt.BOOL, wt.DWORD]
k32.OpenProcess.restype = wt.HANDLE
k32.QueryFullProcessImageNameW.argtypes = [wt.HANDLE, wt.DWORD, wt.LPWSTR, ctypes.POINTER(wt.DWORD)]
k32.QueryFullProcessImageNameW.restype = wt.BOOL
k32.CloseHandle.argtypes = [wt.HANDLE]
k32.CloseHandle.restype = wt.BOOL

SILENCE = 0.002  # peak level below this is silence
HOLD = 4.0       # seconds a program counts as playing after it was last heard (quiet moments in a video)


def _call(ptr, index, argtypes, *args):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(ctypes.HRESULT, ctypes.c_void_p, *argtypes)(vtbl[index])(ptr, *args)


def _release(ptr):
    if ptr:
        vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
        ctypes.WINFUNCTYPE(ctypes.c_ulong, ctypes.c_void_p)(vtbl[2])(ptr)


def _qi(ptr, iid):
    out = ctypes.c_void_p()
    _call(ptr, 0, [ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(iid), ctypes.byref(out))
    return out


def _path(pid, cache):
    if pid in cache:
        return cache[pid]
    path = None
    h = k32.OpenProcess(0x1000, False, pid)
    if h:
        try:
            buf = ctypes.create_unicode_buffer(1024)
            n = wt.DWORD(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                path = buf.value.lower()
        finally:
            k32.CloseHandle(h)
    cache[pid] = path
    return path


def audible_now(cache):
    """Lowercase exe paths making sound at this moment, on any output device."""
    out = set()
    en = ctypes.c_void_p()
    ole32.CoCreateInstance(ctypes.byref(CLSID_MMDeviceEnumerator), None, 0x17, ctypes.byref(IID_IMMDeviceEnumerator),
                           ctypes.byref(en))
    try:
        coll = ctypes.c_void_p()
        _call(en, 3, [ctypes.c_int, wt.DWORD, ctypes.POINTER(ctypes.c_void_p)], 0, 1, ctypes.byref(coll))  # eRender, ACTIVE
        try:
            n = ctypes.c_uint(0)
            _call(coll, 3, [ctypes.POINTER(ctypes.c_uint)], ctypes.byref(n))
            for i in range(n.value):
                dev = ctypes.c_void_p()
                _call(coll, 4, [ctypes.c_uint, ctypes.POINTER(ctypes.c_void_p)], i, ctypes.byref(dev))
                try:
                    _device_sessions(dev, cache, out)
                except OSError:
                    pass
                finally:
                    _release(dev)
        finally:
            _release(coll)
    finally:
        _release(en)
    return out


def _device_sessions(dev, cache, out):
    mgr = ctypes.c_void_p()
    _call(dev, 3, [ctypes.POINTER(GUID), wt.DWORD, ctypes.c_void_p, ctypes.POINTER(ctypes.c_void_p)],
          ctypes.byref(IID_IAudioSessionManager2), 0x17, None, ctypes.byref(mgr))
    try:
        sessions = ctypes.c_void_p()
        _call(mgr, 5, [ctypes.POINTER(ctypes.c_void_p)], ctypes.byref(sessions))
        try:
            count = ctypes.c_int(0)
            _call(sessions, 3, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(count))
            for j in range(count.value):
                ctl = ctypes.c_void_p()
                _call(sessions, 4, [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)], j, ctypes.byref(ctl))
                try:
                    state = ctypes.c_int(0)
                    _call(ctl, 3, [ctypes.POINTER(ctypes.c_int)], ctypes.byref(state))
                    if state.value != 1:  # AudioSessionStateActive
                        continue
                    meter = _qi(ctl, IID_IAudioMeterInformation)
                    try:
                        peak = ctypes.c_float(0.0)
                        _call(meter, 3, [ctypes.POINTER(ctypes.c_float)], ctypes.byref(peak))
                    finally:
                        _release(meter)
                    if peak.value < SILENCE:
                        continue
                    ctl2 = _qi(ctl, IID_IAudioSessionControl2)
                    try:
                        pid = wt.DWORD(0)
                        _call(ctl2, 14, [ctypes.POINTER(wt.DWORD)], ctypes.byref(pid))
                    finally:
                        _release(ctl2)
                    path = _path(pid.value, cache) if pid.value else None
                    if path:
                        out.add(path)
                except OSError:
                    pass
                finally:
                    _release(ctl)
        finally:
            _release(sessions)
    finally:
        _release(mgr)


class Audio(object):
    def __init__(self):
        self.heard = {}  # exe path -> monotonic time last heard
        self.lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()

    def playing(self):
        now = time.monotonic()
        with self.lock:
            return set(p for p, t in self.heard.items() if now - t <= HOLD)

    def _work(self):
        try:
            ole32.CoInitializeEx(None, 0x0)  # multithreaded
        except OSError:
            pass
        cache = {}
        while True:
            try:
                now_set = audible_now(cache)
                now = time.monotonic()
                with self.lock:
                    for p in now_set:
                        self.heard[p] = now
                    for p in [p for p, t in self.heard.items() if now - t > 60]:
                        self.heard.pop(p, None)
            except Exception:
                pass
            if len(cache) > 256 or int(time.monotonic()) % 60 == 0:
                cache.clear()  # process ids get reused
            time.sleep(1.0)


class Media(object):
    """media.ps1 as a child: app ids Windows' media controls report as
    playing (muted videos included). playing() never blocks."""

    def __init__(self):
        import os
        import subprocess
        here = os.path.dirname(os.path.abspath(__file__))
        self.ids = set()
        self.seen = 0.0
        self.proc = None
        self.fails = 0
        self._args = ["powershell", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                      "-File", os.path.join(here, "media.ps1"), "-Parent", str(os.getpid())]
        self._subprocess = subprocess
        self._start()

    def _start(self):
        try:
            self.proc = self._subprocess.Popen(self._args, stdin=self._subprocess.DEVNULL,
                                               stdout=self._subprocess.PIPE, stderr=self._subprocess.DEVNULL,
                                               creationflags=0x08000000, text=True, encoding="utf-8",
                                               errors="replace")
        except OSError:
            self.proc = None
            return
        threading.Thread(target=self._read, args=(self.proc,), daemon=True).start()

    def _read(self, proc):
        try:
            for line in proc.stdout:
                parts = line.strip().split("|")
                if parts and parts[0] == "m":
                    self.ids = set(p for p in parts[1:] if p)
                    self.seen = time.monotonic()
        except (OSError, ValueError):
            pass

    def playing(self):
        """App ids playing now (empty when the helper hasn't spoken for a while)."""
        if self.proc is not None and self.proc.poll() is not None and self.fails < 5:
            self.fails += 1
            self._start()
        if time.monotonic() - self.seen > 15:
            return set()
        return set(self.ids)

    def stop(self):
        if self.proc is not None and self.proc.poll() is None:
            try:
                self.proc.kill()
            except OSError:
                pass


if __name__ == "__main__":
    ole32.CoInitializeEx(None, 0x0)
    print(sorted(audible_now({})))
