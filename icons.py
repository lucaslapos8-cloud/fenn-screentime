# -*- coding: utf-8 -*-
"""Screen Time - app icons as PNG files (ctypes only, no print()).

The shell's own image for an exe (IShellItemImageFactory) is saved once per
app to <data>/icons/<key>.png on a background thread, so tracking never waits
for it. Apps whose icon can't be read keep their letter tile."""

import ctypes
import os
import queue
import re
import struct
import threading
import zlib
from ctypes import wintypes as wt

ole32 = ctypes.OleDLL("ole32")
shell32 = ctypes.OleDLL("shell32")
user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32")

IID_IShellItemImageFactory = "{BCC18B79-BA16-442F-80C4-8A59C30C463B}"
PX = 64


class GUID(ctypes.Structure):
    _fields_ = [("Data1", wt.DWORD), ("Data2", wt.WORD), ("Data3", wt.WORD), ("Data4", ctypes.c_ubyte * 8)]


class SIZE(ctypes.Structure):
    _fields_ = [("cx", wt.LONG), ("cy", wt.LONG)]


class BITMAP(ctypes.Structure):
    _fields_ = [("bmType", wt.LONG), ("bmWidth", wt.LONG), ("bmHeight", wt.LONG),
                ("bmWidthBytes", wt.LONG), ("bmPlanes", wt.WORD), ("bmBitsPixel", wt.WORD),
                ("bmBits", ctypes.c_void_p)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", wt.DWORD), ("biWidth", wt.LONG), ("biHeight", wt.LONG),
                ("biPlanes", wt.WORD), ("biBitCount", wt.WORD), ("biCompression", wt.DWORD),
                ("biSizeImage", wt.DWORD), ("biXPelsPerMeter", wt.LONG), ("biYPelsPerMeter", wt.LONG),
                ("biClrUsed", wt.DWORD), ("biClrImportant", wt.DWORD)]


ole32.CLSIDFromString.argtypes = [wt.LPCWSTR, ctypes.POINTER(GUID)]
ole32.CoInitializeEx.argtypes = [ctypes.c_void_p, wt.DWORD]
shell32.SHCreateItemFromParsingName.argtypes = [wt.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(GUID),
                                                ctypes.POINTER(ctypes.c_void_p)]
gdi32.GetObjectW.argtypes = [wt.HANDLE, ctypes.c_int, ctypes.c_void_p]
gdi32.GetObjectW.restype = ctypes.c_int
gdi32.GetDIBits.argtypes = [wt.HDC, wt.HANDLE, wt.UINT, wt.UINT, ctypes.c_void_p, ctypes.c_void_p, wt.UINT]
gdi32.GetDIBits.restype = ctypes.c_int
gdi32.DeleteObject.argtypes = [wt.HANDLE]
gdi32.DeleteObject.restype = wt.BOOL
user32.GetDC.argtypes = [wt.HWND]
user32.GetDC.restype = wt.HDC
user32.ReleaseDC.argtypes = [wt.HWND, wt.HDC]
user32.ReleaseDC.restype = ctypes.c_int


def _guid(s):
    g = GUID()
    ole32.CLSIDFromString(s, ctypes.byref(g))
    return g


def _method(ptr, index, argtypes, restype=ctypes.HRESULT):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


def _release(ptr):
    if ptr:
        _method(ptr, 2, [], ctypes.c_ulong)(ptr)


def _png(w, h, rgba):
    def chunk(tag, data):
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", zlib.crc32(tag + data) & 0xFFFFFFFF)
    stride = w * 4
    raw = b"".join(b"\x00" + rgba[y * stride:(y + 1) * stride] for y in range(h))
    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def _hbitmap_png(hbm):
    bm = BITMAP()
    gdi32.GetObjectW(hbm, ctypes.sizeof(bm), ctypes.byref(bm))
    w, h = bm.bmWidth, bm.bmHeight
    if w <= 0 or h <= 0:
        return None
    bih = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
    buf = (ctypes.c_ubyte * (w * h * 4))()
    hdc = user32.GetDC(None)
    try:
        if not gdi32.GetDIBits(hdc, hbm, 0, h, buf, ctypes.byref(bih), 0):
            return None
    finally:
        user32.ReleaseDC(None, hdc)
    px = bytearray(buf)
    has_alpha = any(px[i] for i in range(3, len(px), 4))
    for i in range(0, len(px), 4):
        b, g, r, a = px[i], px[i + 1], px[i + 2], px[i + 3]
        if not has_alpha:
            a = 255
        elif 0 < a < 255:  # un-premultiply
            r, g, b = min(255, r * 255 // a), min(255, g * 255 // a), min(255, b * 255 // a)
        px[i], px[i + 1], px[i + 2], px[i + 3] = r, g, b, a
    return _png(w, h, bytes(px))


def exe_png(path, px=PX):
    """PNG bytes of the shell icon of a file, or None."""
    factory = ctypes.c_void_p()
    try:
        shell32.SHCreateItemFromParsingName(path, None, ctypes.byref(_guid(IID_IShellItemImageFactory)),
                                            ctypes.byref(factory))
    except OSError:
        return None
    hbm = wt.HANDLE()
    try:
        # GetImage(SIZE, SIIGBF_BIGGERSIZEOK | SIIGBF_ICONONLY, HBITMAP*)
        _method(factory, 3, [SIZE, ctypes.c_int, ctypes.POINTER(wt.HANDLE)])(
            factory, SIZE(px, px), 0x1 | 0x4, ctypes.byref(hbm))
        return _hbitmap_png(hbm)
    except OSError:
        return None
    finally:
        if hbm:
            gdi32.DeleteObject(hbm)
        _release(factory)


class Icons(object):
    """icon(key) -> PNG path or None; request(key, exe_path) extracts it in the background."""

    def __init__(self, data_dir):
        self.dir = os.path.join(data_dir, "icons")
        try:
            os.makedirs(self.dir, exist_ok=True)
        except OSError:
            pass
        self.failed = set()
        self.pending = set()
        self.jobs = queue.Queue()
        self.lock = threading.Lock()
        threading.Thread(target=self._work, daemon=True).start()

    def file(self, key):
        return os.path.join(self.dir, re.sub(r"[^a-z0-9._-]", "_", key.lower()) + ".png")

    def icon(self, key):
        path = self.file(key)
        return path if os.path.isfile(path) else None

    def request(self, key, exe_path):
        if not key or not exe_path or key in self.failed:
            return
        with self.lock:
            if key in self.pending:
                return
            if os.path.isfile(self.file(key)):
                return
            self.pending.add(key)
        self.jobs.put((key, exe_path))

    def forget(self, key):
        """Drops a saved icon so the next request makes it again."""
        self.failed.discard(key)
        try:
            os.remove(self.file(key))
        except OSError:
            pass

    def request_app(self, key, aumid):
        """An app id (an installed web app): its Start menu icon."""
        self.request(key, "shell:AppsFolder\\" + aumid)

    def _work(self):
        try:
            ole32.CoInitializeEx(None, 0x2)
        except OSError:
            pass
        while True:
            key, path = self.jobs.get()
            data = None
            try:
                if path.startswith("shell:") or os.path.isfile(path):
                    data = exe_png(path)
            except Exception:
                data = None
            if data:
                dst = self.file(key)
                try:
                    with open(dst + ".tmp", "wb") as f:
                        f.write(data)
                    os.replace(dst + ".tmp", dst)
                except OSError:
                    self.failed.add(key)
            else:
                self.failed.add(key)
            with self.lock:
                self.pending.discard(key)


if __name__ == "__main__":
    import sys
    ole32.CoInitializeEx(None, 0x2)
    data = exe_png(sys.argv[1])
    out = sys.argv[2]
    open(out, "wb").write(data or b"")
    print(len(data or b""))
