# -*- coding: utf-8 -*-
"""Screen Time - being told instead of checking.

Windows calls us back (SetWinEventHook, out of context, on a thread of our
own that pumps messages) the moment:
  - another window comes to the front (EVENT_SYSTEM_FOREGROUND), and
  - a watched browser window's title changes (EVENT_OBJECT_NAMECHANGE on the
    window itself): a tab switch or a page loading;
  - a watched Chromium browser shows a tab's page window (EVENT_OBJECT_SHOW):
    a tab switch or a new page, even when the titles are the same.
Title events are only asked for browser processes main.py names (watch_pid),
so the rest of the system's chatter never reaches Python.

on_event(kind, hwnd) runs on the hook thread: main.py hands it to its own
loop. No print()."""

import ctypes
import threading
from ctypes import wintypes as w

u32 = ctypes.windll.user32

EVENT_SYSTEM_FOREGROUND = 0x0003
EVENT_OBJECT_NAMECHANGE = 0x800C
EVENT_OBJECT_SHOW = 0x8002
GA_ROOT = 2
WINEVENT_OUTOFCONTEXT = 0x0000
WINEVENT_SKIPOWNPROCESS = 0x0002
OBJID_WINDOW = 0
WM_APP = 0x8000
WM_QUIT = 0x0012

WinEventProc = ctypes.WINFUNCTYPE(None, w.HANDLE, w.DWORD, w.HWND, w.LONG, w.LONG, w.DWORD, w.DWORD)
u32.SetWinEventHook.restype = w.HANDLE
u32.SetWinEventHook.argtypes = [w.DWORD, w.DWORD, w.HMODULE, WinEventProc, w.DWORD, w.DWORD, w.DWORD]
u32.UnhookWinEvent.argtypes = [w.HANDLE]
u32.PostThreadMessageW.argtypes = [w.DWORD, w.UINT, w.WPARAM, w.LPARAM]
u32.GetMessageW.argtypes = [ctypes.POINTER(w.MSG), w.HWND, w.UINT, w.UINT]
u32.GetAncestor.restype = w.HWND
u32.GetAncestor.argtypes = [w.HWND, w.UINT]
u32.GetClassNameW.argtypes = [w.HWND, w.LPWSTR, ctypes.c_int]


class Events(object):
    def __init__(self, on_event):
        self.on_event = on_event
        self.tid = 0
        self.pids = {}            # browser pid -> its hooks (title, page shown)
        self.want = set()         # pids main.py asked for (applied on the hook thread)
        self.lock = threading.Lock()
        self.ready = threading.Event()
        self._proc = WinEventProc(self._cb)   # kept alive as long as the hooks
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()

    def watch_pid(self, pid):
        """Title changes of this browser process's windows are reported (at most 8 kept)."""
        if not pid or pid in self.pids:
            return
        with self.lock:
            self.want.add(int(pid))
        if self.tid:
            u32.PostThreadMessageW(self.tid, WM_APP, 0, 0)

    def stop(self):
        if self.tid:
            u32.PostThreadMessageW(self.tid, WM_QUIT, 0, 0)

    def _cb(self, hook, event, hwnd, id_object, id_child, thread, ms):
        try:
            if event == EVENT_SYSTEM_FOREGROUND:
                self.on_event("fg", hwnd or 0)
            elif event == EVENT_OBJECT_NAMECHANGE and id_object == OBJID_WINDOW and id_child == 0 and hwnd:
                self.on_event("title", hwnd)
            elif event == EVENT_OBJECT_SHOW and id_object == OBJID_WINDOW and id_child == 0 and hwnd:
                buf = ctypes.create_unicode_buffer(40)
                if u32.GetClassNameW(hwnd, buf, 40) and buf.value == "Chrome_RenderWidgetHostHWND":
                    root = u32.GetAncestor(hwnd, GA_ROOT)
                    if root:
                        self.on_event("tab", root)   # a tab's page came to the front
        except Exception:
            pass

    def _apply(self):
        with self.lock:
            want, self.want = self.want, set()
        for pid in want:
            if pid in self.pids:
                continue
            if len(self.pids) >= 8:   # a browser restarted many times: drop the oldest hooks
                old = next(iter(self.pids))
                for h in self.pids.pop(old):
                    u32.UnhookWinEvent(h)
            hooks = [u32.SetWinEventHook(ev, ev, None, self._proc, pid, 0, WINEVENT_OUTOFCONTEXT)
                     for ev in (EVENT_OBJECT_NAMECHANGE, EVENT_OBJECT_SHOW)]
            hooks = [h for h in hooks if h]
            if hooks:
                self.pids[pid] = hooks

    def _run(self):
        self.tid = ctypes.windll.kernel32.GetCurrentThreadId()
        fg = u32.SetWinEventHook(EVENT_SYSTEM_FOREGROUND, EVENT_SYSTEM_FOREGROUND, None, self._proc,
                                 0, 0, WINEVENT_OUTOFCONTEXT | WINEVENT_SKIPOWNPROCESS)
        self.ready.set()
        self._apply()
        msg = w.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_APP:
                self._apply()
            else:
                u32.TranslateMessage(ctypes.byref(msg))
                u32.DispatchMessageW(ctypes.byref(msg))
        for h in [x for hs in self.pids.values() for x in hs] + [fg]:
            if h:
                u32.UnhookWinEvent(h)
