"""Gives idle memory back to Windows.

The plugin and its helper programs (PowerShell helpers, the shield) sit idle most
of the time but keep the memory they touched once. Every 10 s this looks at the
plugin's own process and every program it started: one that has been quiet for
30 s (under 5% of a core) and has grown since it was last trimmed gets its
working set emptied (EmptyWorkingSet). Nothing is freed or lost: Windows keeps
the pages and hands them straight back the moment the program touches them
again (a popup opened just as fast in tests), but meanwhile Task Manager counts
it as free and other programs can use it.

Standard library only (ctypes); does nothing outside Windows. Identical in
Screen Time and Notifications.
"""
import ctypes
import os
import sys
import threading
import time

EVERY = 10.0        # seconds between looks
QUIET_FOR = 30.0    # a program must have been quiet this long
QUIET_CPU = 0.05    # "quiet": under 5% of one core since the last look
REGROWN = 8 << 20   # trimmed again only after growing this much (bytes)

if sys.platform == "win32":
    from ctypes import wintypes as _w

    _k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    _psapi = ctypes.WinDLL("psapi", use_last_error=True)

    class _PE32(ctypes.Structure):
        _fields_ = [("dwSize", _w.DWORD), ("cntUsage", _w.DWORD), ("th32ProcessID", _w.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", _w.DWORD),
                    ("cntThreads", _w.DWORD), ("th32ParentProcessID", _w.DWORD),
                    ("pcPriClassBase", ctypes.c_long), ("dwFlags", _w.DWORD), ("szExeFile", _w.WCHAR * 260)]

    class _PMC(ctypes.Structure):
        _fields_ = [("cb", _w.DWORD), ("PageFaultCount", _w.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    _k32.CreateToolhelp32Snapshot.restype = _w.HANDLE
    _k32.CreateToolhelp32Snapshot.argtypes = [_w.DWORD, _w.DWORD]
    _k32.Process32FirstW.argtypes = [_w.HANDLE, ctypes.POINTER(_PE32)]
    _k32.Process32NextW.argtypes = [_w.HANDLE, ctypes.POINTER(_PE32)]
    _k32.OpenProcess.restype = _w.HANDLE
    _k32.OpenProcess.argtypes = [_w.DWORD, _w.BOOL, _w.DWORD]
    _k32.CloseHandle.argtypes = [_w.HANDLE]
    _k32.GetProcessTimes.argtypes = [_w.HANDLE] + [ctypes.POINTER(_w.FILETIME)] * 4
    _psapi.GetProcessMemoryInfo.argtypes = [_w.HANDLE, ctypes.POINTER(_PMC), _w.DWORD]
    _psapi.EmptyWorkingSet.argtypes = [_w.HANDLE]

    _ACCESS = 0x0400 | 0x0100   # QUERY_INFORMATION | SET_QUOTA (what EmptyWorkingSet needs)


def _children(root):
    """The plugin's own process and everything it started (any depth)."""
    snap = _k32.CreateToolhelp32Snapshot(0x2, 0)   # TH32CS_SNAPPROCESS
    if not snap or snap == _w.HANDLE(-1).value:
        return [root]
    parent = {}
    try:
        e = _PE32()
        e.dwSize = ctypes.sizeof(_PE32)
        ok = _k32.Process32FirstW(snap, ctypes.byref(e))
        while ok:
            parent[e.th32ProcessID] = e.th32ParentProcessID
            ok = _k32.Process32NextW(snap, ctypes.byref(e))
    finally:
        _k32.CloseHandle(snap)
    found, todo = [root], [root]
    while todo:
        p = todo.pop()
        for pid, pp in parent.items():
            if pp == p and pid != p and pid not in found:
                found.append(pid)
                todo.append(pid)
    return found


def _ft(f):
    return ((f.dwHighDateTime << 32) | f.dwLowDateTime) / 1e7


class Trimmer(object):
    def __init__(self):
        self.seen = {}   # pid -> [cpu seconds, quiet since (monotonic) or None, working set after the last trim]

    def look(self, skip=()):
        now = time.monotonic()
        alive = set()
        for pid in _children(os.getpid()):
            if pid in skip:   # busy showing something: not now (and quiet counts from scratch after)
                self.seen.pop(pid, None)
                continue
            h = _k32.OpenProcess(_ACCESS, False, pid)
            if not h:
                continue
            alive.add(pid)
            try:
                c, x, k, u = _w.FILETIME(), _w.FILETIME(), _w.FILETIME(), _w.FILETIME()
                if not _k32.GetProcessTimes(h, ctypes.byref(c), ctypes.byref(x), ctypes.byref(k), ctypes.byref(u)):
                    continue
                cpu = _ft(k) + _ft(u)
                m = _PMC()
                m.cb = ctypes.sizeof(_PMC)
                ws = m.WorkingSetSize if _psapi.GetProcessMemoryInfo(h, ctypes.byref(m), m.cb) else 0
                st = self.seen.get(pid)
                if st is None:
                    self.seen[pid] = [cpu, None, 0]
                    continue
                busy = cpu - st[0] > QUIET_CPU * EVERY
                st[0] = cpu
                if busy:
                    st[1] = None
                    continue
                if st[1] is None:
                    st[1] = now
                if now - st[1] >= QUIET_FOR and ws > st[2] + REGROWN:
                    _psapi.EmptyWorkingSet(h)
                    m2 = _PMC()
                    m2.cb = ctypes.sizeof(_PMC)
                    st[2] = m2.WorkingSetSize if _psapi.GetProcessMemoryInfo(h, ctypes.byref(m2), m2.cb) else 0
            finally:
                _k32.CloseHandle(h)
        for pid in list(self.seen):
            if pid not in alive:
                del self.seen[pid]


def start(skip=None):
    """Looks every 10 s on a background thread, for as long as the plugin runs.
    skip: optional function returning pids to leave alone right now."""
    if sys.platform != "win32":
        return

    def loop():
        t = Trimmer()
        while True:
            time.sleep(EVERY)
            try:
                t.look(set(skip()) if skip else ())
            except Exception:   # never let this disturb the plugin
                pass

    threading.Thread(target=loop, name="memtrim", daemon=True).start()
