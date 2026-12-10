# -*- coding: utf-8 -*-
"""Screen Time - Windows helpers (ctypes only).

STDOUT is Fenn's protocol channel, so nothing here prints except the
__main__ debug block at the bottom (never run under Fenn).

foreground() returns None (no window / transient) or an Fg object. The
desktop and taskbar come back as an Fg whose key is SHELL_KEY ("~shell"),
which the plugin treats as "ignored".
"""
import ctypes
import ntpath
import os
import struct
import time
from ctypes import wintypes

k32 = ctypes.WinDLL("kernel32", use_last_error=True)
dwm = ctypes.WinDLL("dwmapi", use_last_error=True)
u32 = ctypes.WinDLL("user32", use_last_error=True)
ver = ctypes.WinDLL("version", use_last_error=True)

PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
DESKTOP_SWITCHDESKTOP = 0x0100
MONITOR_DEFAULTTONEAREST = 2

SHELL_KEY = "~shell"
HIDDEN_KEY = "~hidden"  # overlays, tool windows, invisible or cloaked windows: nobody is "using" them
GWL_EXSTYLE = -20
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_APPWINDOW = 0x00040000
WS_EX_NOACTIVATE = 0x08000000
WS_EX_TRANSPARENT = 0x00000020
DWMWA_CLOAKED = 14
GA_ROOTOWNER = 3
GW_OWNER = 4
SHELL_CLASSES = ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd")

WNDENUMPROC = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", wintypes.UINT), ("dwTime", wintypes.DWORD)]


def _sig(fn, argtypes, restype):
    fn.argtypes = argtypes
    fn.restype = restype


# user32
_sig(u32.GetForegroundWindow, [], wintypes.HWND)
_sig(u32.GetWindowThreadProcessId, [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD)
_sig(u32.GetClassNameW, [wintypes.HWND, wintypes.LPWSTR, ctypes.c_int], ctypes.c_int)
_sig(u32.GetWindowRect, [wintypes.HWND, ctypes.POINTER(wintypes.RECT)], wintypes.BOOL)
_sig(u32.MonitorFromWindow, [wintypes.HWND, wintypes.DWORD], wintypes.HANDLE)
_sig(u32.GetMonitorInfoW, [wintypes.HANDLE, ctypes.POINTER(MONITORINFO)], wintypes.BOOL)
_sig(u32.GetLastInputInfo, [ctypes.POINTER(LASTINPUTINFO)], wintypes.BOOL)
_sig(u32.OpenInputDesktop, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE)
_sig(u32.CloseDesktop, [wintypes.HANDLE], wintypes.BOOL)
_sig(u32.EnumChildWindows, [wintypes.HWND, WNDENUMPROC, wintypes.LPARAM], wintypes.BOOL)
_sig(u32.IsWindowVisible, [wintypes.HWND], wintypes.BOOL)
_sig(u32.GetWindowLongPtrW, [wintypes.HWND, ctypes.c_int], ctypes.c_ssize_t)
_sig(u32.GetAncestor, [wintypes.HWND, wintypes.UINT], wintypes.HWND)
_sig(u32.GetWindow, [wintypes.HWND, wintypes.UINT], wintypes.HWND)
_sig(u32.GetWindowTextLengthW, [wintypes.HWND], ctypes.c_int)
_sig(dwm.DwmGetWindowAttribute, [wintypes.HWND, wintypes.DWORD, ctypes.c_void_p, wintypes.DWORD], ctypes.c_long)

# kernel32
_sig(k32.OpenProcess, [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD], wintypes.HANDLE)
_sig(k32.QueryFullProcessImageNameW,
     [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL)
_sig(k32.CloseHandle, [wintypes.HANDLE], wintypes.BOOL)
_sig(k32.GetTickCount, [], wintypes.DWORD)

# version
_sig(ver.GetFileVersionInfoSizeW, [wintypes.LPCWSTR, ctypes.POINTER(wintypes.DWORD)], wintypes.DWORD)
_sig(ver.GetFileVersionInfoW, [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.c_void_p], wintypes.BOOL)
_sig(ver.VerQueryValueW,
     [ctypes.c_void_p, wintypes.LPCWSTR, ctypes.POINTER(ctypes.c_void_p), ctypes.POINTER(wintypes.UINT)],
     wintypes.BOOL)


OVERRIDES = {
    "chrome.exe": "Google Chrome",
    "msedge.exe": "Microsoft Edge",
    "firefox.exe": "Firefox",
    "brave.exe": "Brave",
    "code.exe": "VS Code",
    "explorer.exe": "File Explorer",
    "windowsterminal.exe": "Terminal",
    "afterfx.exe": "After Effects",
    "adobe premiere pro.exe": "Premiere Pro",
    "photoshop.exe": "Photoshop",
    "illustrator.exe": "Illustrator",
    "resolve.exe": "DaVinci Resolve",
    "blender.exe": "Blender",
    "discord.exe": "Discord",
    "spotify.exe": "Spotify",
    "steam.exe": "Steam",
    "telegram.exe": "Telegram",
    "whatsapp.exe": "WhatsApp",
    "slack.exe": "Slack",
    "obs64.exe": "OBS Studio",
    "vlc.exe": "VLC",
    "notepad.exe": "Notepad",
    "winword.exe": "Word",
    "excel.exe": "Excel",
    "powerpnt.exe": "PowerPoint",
}


# ------------------------------------------------------------ app ids (AUMID)

ole32 = ctypes.OleDLL("ole32")
shell32 = ctypes.WinDLL("shell32")
try:
    ole32.CoInitializeEx(None, 0x2)
except OSError:
    pass


class GUID(ctypes.Structure):
    _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]


class PROPERTYKEY(ctypes.Structure):
    _fields_ = [("fmtid", GUID), ("pid", wintypes.DWORD)]


class PROPVARIANT(ctypes.Structure):
    _fields_ = [("vt", ctypes.c_ushort), ("r1", ctypes.c_ushort), ("r2", ctypes.c_ushort), ("r3", ctypes.c_ushort),
                ("ptr", ctypes.c_void_p), ("extra", ctypes.c_void_p)]


def _guid(text):
    g = GUID()
    ole32.CLSIDFromString(ctypes.c_wchar_p(text), ctypes.byref(g))
    return g


def _vcall(ptr, index, argtypes, restype=ctypes.HRESULT):
    vtbl = ctypes.cast(ptr, ctypes.POINTER(ctypes.POINTER(ctypes.c_void_p))).contents
    return ctypes.WINFUNCTYPE(restype, ctypes.c_void_p, *argtypes)(vtbl[index])


_IID_IPropertyStore = _guid("{886D8EEB-8CF2-4446-8D02-CDBA1DBDCF99}")
_PKEY_AUMID = PROPERTYKEY(_guid("{9F4C2855-9F79-4B39-A8D0-E1D42DE1D5F3}"), 5)
_sig(shell32.SHGetPropertyStoreForWindow, [wintypes.HWND, ctypes.POINTER(GUID), ctypes.POINTER(ctypes.c_void_p)],
     ctypes.HRESULT)
_aumid_cache = {}


def window_aumid(hwnd):
    """The window's AppUserModelID, or None. Installed web apps (PWAs) have
    their own even though a browser runs them."""
    if hwnd in _aumid_cache:
        return _aumid_cache[hwnd]
    out = None
    ps = ctypes.c_void_p()
    try:
        shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(_IID_IPropertyStore), ctypes.byref(ps))
        pv = PROPVARIANT()
        try:
            _vcall(ps, 5, [ctypes.POINTER(PROPERTYKEY), ctypes.POINTER(PROPVARIANT)])(
                ps, ctypes.byref(_PKEY_AUMID), ctypes.byref(pv))
            if pv.vt == 31 and pv.ptr:  # VT_LPWSTR
                out = ctypes.wstring_at(pv.ptr)
        finally:
            ole32.PropVariantClear(ctypes.byref(pv))
            _vcall(ps, 2, [], ctypes.c_ulong)(ps)
    except (OSError, ValueError):
        out = None
    if len(_aumid_cache) > 256:
        _aumid_cache.clear()
    _aumid_cache[hwnd] = out
    return out


def web_app_id(aumid):
    """For a browser window: the id of the installed web app it shows (a
    Store web app like Instagram, or one installed from the browser), else None."""
    if not aumid:
        return None
    if "_crx_" in aumid or "!" in aumid:
        return aumid
    return None


_IID_IShellItem = _guid("{43826D1E-E718-42EE-BC55-A1E261C37BFE}")
_sig(shell32.SHCreateItemFromParsingName, [wintypes.LPCWSTR, ctypes.c_void_p, ctypes.POINTER(GUID),
                                           ctypes.POINTER(ctypes.c_void_p)], ctypes.HRESULT)
_sig(ole32.CoTaskMemFree, [ctypes.c_void_p], None)
_app_names = {}


def app_name(aumid):
    """The name Windows shows for an app id (Start menu), or None."""
    if aumid in _app_names:
        return _app_names[aumid]
    name = None
    item = ctypes.c_void_p()
    try:
        shell32.SHCreateItemFromParsingName("shell:AppsFolder\\" + aumid, None, ctypes.byref(_IID_IShellItem),
                                            ctypes.byref(item))
        buf = ctypes.c_void_p()
        try:
            _vcall(item, 5, [ctypes.c_int, ctypes.POINTER(ctypes.c_void_p)])(item, 0, ctypes.byref(buf))
            if buf.value:
                name = ctypes.wstring_at(buf.value).strip() or None
                ole32.CoTaskMemFree(buf)
        finally:
            _vcall(item, 2, [], ctypes.c_ulong)(item)
    except (OSError, ValueError):
        name = None
    _app_names[aumid] = name
    return name


class Fg(object):
    """The foreground app: hwnd, pid, key (lowercase exe name), exe path, friendly name, fullscreen flag."""

    def __init__(self, hwnd, pid, key, path, name, fullscreen, aumid=None):
        self.aumid = aumid  # set for installed web apps: their own app id
        self.hwnd = hwnd
        self.pid = pid
        self.key = key
        self.path = path or ""
        self.name = name
        self.fullscreen = fullscreen


# ---------------------------------------------------------------- processes

_pid_cache = {}


def exe_path(pid):
    """Full exe path of a process id, or None. Cached 60 s (5 s for failures) because pids get reused."""
    now = time.time()
    hit = _pid_cache.get(pid)
    if hit is not None:
        ttl = 60.0 if hit[0] else 5.0
        if now - hit[1] < ttl:
            return hit[0]
    path = None
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if h:
        try:
            size = wintypes.DWORD(1024)
            buf = ctypes.create_unicode_buffer(1024)
            if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                path = buf.value
        finally:
            k32.CloseHandle(h)
    if len(_pid_cache) > 256:
        _pid_cache.clear()
    _pid_cache[pid] = (path, now)
    return path


def exe_key(path):
    if not path:
        return "unknown"
    base = ntpath.basename(path).lower()
    return base or "unknown"


def _class_name(hwnd):
    buf = ctypes.create_unicode_buffer(256)
    n = u32.GetClassNameW(hwnd, buf, 256)
    return buf.value if n else ""


def active_tab(hwnd):
    """A Chromium browser window's tab in front: its page window (each tab has
    its own, kept while the tab lives), or 0 (Firefox, other apps)."""
    best = [0, 0]

    def cb(child, lparam):
        if u32.IsWindowVisible(child) and _class_name(child) == "Chrome_RenderWidgetHostHWND":
            r = wintypes.RECT()
            u32.GetWindowRect(child, ctypes.byref(r))
            area = (r.right - r.left) * (r.bottom - r.top)
            if area > best[1]:
                best[0], best[1] = child, area
        return True

    proc = WNDENUMPROC(cb)
    u32.EnumChildWindows(hwnd, proc, 0)
    return int(best[0] or 0)


def _uwp_real_path(hwnd, host_pid):
    """ApplicationFrameHost hosts UWP windows: the real app is a child window owned by another process."""
    found = []

    def cb(child, lparam):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(child, ctypes.byref(pid))
        if pid.value and pid.value != host_pid:
            found.append(pid.value)
            return False
        return True

    proc = WNDENUMPROC(cb)  # keep a reference alive for the duration of the call
    u32.EnumChildWindows(hwnd, proc, 0)
    for pid in found:
        p = exe_path(pid)
        if p:
            return p
    return None


# ------------------------------------------------------------ friendly names

_name_cache = {}


def _stem_name(key):
    if not key or key == "unknown":
        return "Unknown app"
    stem = key[:-4] if key.endswith(".exe") else key
    if not stem:
        return "Unknown app"
    return stem[:1].upper() + stem[1:]


def _file_description(path):
    size = ver.GetFileVersionInfoSizeW(path, None)
    if not size:
        return None
    buf = ctypes.create_string_buffer(size)
    if not ver.GetFileVersionInfoW(path, 0, size, buf):
        return None
    lp = ctypes.c_void_p()
    n = wintypes.UINT(0)
    if not ver.VerQueryValueW(buf, "\\VarFileInfo\\Translation", ctypes.byref(lp), ctypes.byref(n)):
        return None
    if not lp.value or n.value < 4:
        return None
    lang, cp = struct.unpack("<HH", ctypes.string_at(lp.value, 4))
    sub = "\\StringFileInfo\\%04x%04x\\FileDescription" % (lang, cp)
    lp = ctypes.c_void_p()
    n = wintypes.UINT(0)
    if not ver.VerQueryValueW(buf, sub, ctypes.byref(lp), ctypes.byref(n)):
        return None
    if not lp.value or not n.value:
        return None
    text = ctypes.wstring_at(lp.value, n.value).split("\0")[0].strip()
    return text or None


# Exe names that many different apps ship under (Chromium browsers are all
# chrome.exe, Electron apps can be electron.exe, ...). For these the app is
# told apart by its own FileDescription: Helium's chrome.exe becomes
# "helium.exe" / "Helium" instead of being counted as Google Chrome.
SHARED = {"chrome.exe": "google chrome", "electron.exe": None, "java.exe": None, "javaw.exe": None,
          "app.exe": None, "launcher.exe": None, "client.exe": None, "game.exe": None,
          "main.exe": None, "start.exe": None, "update.exe": None}


def _slug(text):
    s = "".join(ch for ch in text.lower() if ch.isalnum() or ch in " -_.").strip()
    return s.replace(" ", "-")[:40]


def _description(path):
    if not path:
        return None
    try:
        return _file_description(path)
    except Exception:
        return None


_ident_cache = {}


def identify(path, key):
    """-> (key, friendly name) for an exe path. Cached by path."""
    hit = _ident_cache.get(path or key)
    if hit is not None:
        return hit
    desc = _description(path)
    if key in SHARED and desc:
        expected = SHARED[key]
        if expected is None or expected not in desc.lower():
            slug = _slug(desc)
            if slug:
                key = slug + ".exe"
    name = OVERRIDES.get(key)
    if not name and desc:
        name = desc
    if not name:
        name = _stem_name(key)
    name = name.strip()[:40] or _stem_name(key)
    if len(_ident_cache) > 512:
        _ident_cache.clear()
    _ident_cache[path or key] = (key, name)
    return key, name


def friendly_name(path, key):
    return identify(path, key)[1]


# ------------------------------------------------------------------- state

def root_window(hwnd):
    """The top-level window that owns hwnd (a dialog or menu belongs to its app's window)."""
    try:
        root = u32.GetAncestor(hwnd, GA_ROOTOWNER)
        return root or hwnd
    except Exception:
        return hwnd


def is_app_window(hwnd):
    """True only for windows Windows itself would put on the taskbar and in
    Alt+Tab: visible, not cloaked, not a click-through overlay (NVIDIA, Game
    Bar, Discord), not a tool window, takes focus, has a title (only its
    length is checked, never the text) and isn't tiny. Works for any app,
    with no list of names."""
    try:
        if not u32.IsWindowVisible(hwnd):
            return False
        cloaked = wintypes.DWORD(0)
        if dwm.DwmGetWindowAttribute(hwnd, DWMWA_CLOAKED, ctypes.byref(cloaked), ctypes.sizeof(cloaked)) == 0                 and cloaked.value:
            return False
        ex = u32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE)
        if ex & (WS_EX_NOACTIVATE | WS_EX_TRANSPARENT):
            return False
        if not ex & WS_EX_APPWINDOW:
            if ex & WS_EX_TOOLWINDOW:
                return False
            if u32.GetWindow(hwnd, GW_OWNER):
                return False
        if u32.GetWindowTextLengthW(hwnd) <= 0:
            return False
        r = wintypes.RECT()
        if u32.GetWindowRect(hwnd, ctypes.byref(r)) and (r.right - r.left < 120 or r.bottom - r.top < 80):
            return False
    except Exception:
        return True
    return True


def foreground():
    """Foreground window as an Fg, or None when there is none (transient)."""
    hwnd = u32.GetForegroundWindow()
    if not hwnd:
        return None
    return window_info(root_window(hwnd))


def window_info(hwnd):
    """An Fg for any top-level window (the one in front, or one being watched)."""
    if _class_name(hwnd) in SHELL_CLASSES:
        return Fg(hwnd, 0, SHELL_KEY, "", "Desktop", False)
    if not is_app_window(hwnd):
        return Fg(hwnd, 0, HIDDEN_KEY, "", "Background window", False)
    pid = wintypes.DWORD(0)
    u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if not pid.value:
        return None
    path = exe_path(pid.value)
    key = exe_key(path)
    if key == "applicationframehost.exe":
        try:
            real = _uwp_real_path(hwnd, pid.value)
        except Exception:
            real = None
        if real:
            path = real
            key = exe_key(real)
    key, name = identify(path, key)
    aumid = None
    if browser_exe(path):
        aumid = web_app_id(window_aumid(hwnd))
        if aumid:  # an installed web app (Instagram from the Store, a PWA): its own app, not the browser
            key = "pwa:" + "".join(ch for ch in aumid.lower() if ch.isalnum() or ch in "._-")[:80]
            name = app_name(aumid) or name
    full = False
    if key != "explorer.exe":
        try:
            full = is_fullscreen(hwnd)
        except Exception:
            full = False
    return Fg(hwnd, pid.value, key, path, name, full, aumid)


def idle_seconds():
    li = LASTINPUTINFO()
    li.cbSize = ctypes.sizeof(LASTINPUTINFO)
    if not u32.GetLastInputInfo(ctypes.byref(li)):
        return 0.0
    ms = (k32.GetTickCount() - li.dwTime) & 0xFFFFFFFF
    return ms / 1000.0


def is_locked(fg=None):
    """True while the secure desktop is up (lock screen, UAC, Ctrl+Alt+Del)."""
    h = u32.OpenInputDesktop(0, False, DESKTOP_SWITCHDESKTOP)
    if not h:
        return True
    u32.CloseDesktop(h)
    return bool(fg is not None and fg.key in ("logonui.exe", "lockapp.exe"))


BROWSER_EXES = set(["chrome.exe", "msedge.exe", "brave.exe", "opera.exe", "vivaldi.exe", "chromium.exe",
                    "thorium.exe", "arc.exe", "yandex.exe", "firefox.exe"])


def browser_exe(path):
    return ntpath.basename(path or "").lower() in BROWSER_EXES


def is_fullscreen(hwnd):
    r = wintypes.RECT()
    if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return False
    hmon = u32.MonitorFromWindow(hwnd, MONITOR_DEFAULTTONEAREST)
    if not hmon:
        return False
    mi = MONITORINFO()
    mi.cbSize = ctypes.sizeof(MONITORINFO)
    if not u32.GetMonitorInfoW(hmon, ctypes.byref(mi)):
        return False
    m = mi.rcMonitor
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom


def parent_exe_key():
    """Exe key of the parent process (Fenn itself, normally). Best effort, None on failure."""
    try:
        path = exe_path(os.getppid())
    except Exception:
        return None
    if not path:
        return None
    return exe_key(path)


# ------------------------------------------------------- closing an app

PROCESS_TERMINATE = 0x0001
WM_CLOSE = 0x0010
_sig(k32.K32EnumProcesses, [ctypes.POINTER(wintypes.DWORD), wintypes.DWORD, ctypes.POINTER(wintypes.DWORD)],
     wintypes.BOOL)
_sig(k32.TerminateProcess, [wintypes.HANDLE, wintypes.UINT], wintypes.BOOL)
_sig(k32.GetExitCodeProcess, [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)], wintypes.BOOL)
_sig(u32.EnumWindows, [WNDENUMPROC, wintypes.LPARAM], wintypes.BOOL)
_sig(u32.PostMessageW, [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM], wintypes.BOOL)


def pids_of(exe):
    """Process ids running this exact program (full path, any case)."""
    want = (exe or "").lower()
    if not want:
        return []
    arr = (wintypes.DWORD * 4096)()
    got = wintypes.DWORD(0)
    if not k32.K32EnumProcesses(arr, ctypes.sizeof(arr), ctypes.byref(got)):
        return []
    out = []
    for i in range(got.value // ctypes.sizeof(wintypes.DWORD)):
        pid = arr[i]
        if pid and pid != os.getpid():
            _pid_cache.pop(pid, None)  # fresh look: pids get reused
            path = exe_path(pid)
            if path and path.lower() == want:
                out.append(pid)
    return out


def close_windows(pids):
    """Asks every visible top-level window of these processes to close, like
    clicking its X (the app can still ask to save). Returns how many."""
    pids = set(pids)
    hwnds = []

    def cb(hwnd, lparam):
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        if pid.value in pids and u32.IsWindowVisible(hwnd):
            hwnds.append(hwnd)
        return True

    proc = WNDENUMPROC(cb)
    u32.EnumWindows(proc, 0)
    for h in hwnds:
        u32.PostMessageW(h, WM_CLOSE, 0, 0)
    return len(hwnds)


def alive(pids):
    out = []
    for pid in pids:
        h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not h:
            continue
        try:
            code = wintypes.DWORD(0)
            if k32.GetExitCodeProcess(h, ctypes.byref(code)) and code.value == 259:  # STILL_ACTIVE
                out.append(pid)
        finally:
            k32.CloseHandle(h)
    return out


def kill(pids):
    """Force-closes the processes. Returns (killed, refused) - apps running as
    administrator refuse."""
    killed = refused = 0
    for pid in pids:
        h = k32.OpenProcess(PROCESS_TERMINATE, False, pid)
        if not h:
            refused += 1
            continue
        try:
            if k32.TerminateProcess(h, 1):
                killed += 1
            else:
                refused += 1
        finally:
            k32.CloseHandle(h)
    return killed, refused


_sig(u32.keybd_event, [ctypes.c_ubyte, ctypes.c_ubyte, wintypes.DWORD, ctypes.c_void_p], None)


def send_ctrl_w():
    """Ctrl+W to the window in front: closes the browser tab it shows."""
    up = 0x0002  # KEYEVENTF_KEYUP
    for vk in (0x10, 0x12):  # let go of Shift and Alt if they're held
        u32.keybd_event(vk, 0, up, None)
    u32.keybd_event(0x11, 0, 0, None)
    u32.keybd_event(0x57, 0, 0, None)
    u32.keybd_event(0x57, 0, up, None)
    u32.keybd_event(0x11, 0, up, None)


# ------------------------------------------------- windows being watched

_sig(u32.WindowFromPoint, [wintypes.POINT], wintypes.HWND)
_sig(u32.IsIconic, [wintypes.HWND], wintypes.BOOL)
_sig(u32.GetSystemMetrics, [ctypes.c_int], ctypes.c_int)


def app_windows():
    """[(hwnd, lowercase exe path)] for every taskbar-kind window that isn't minimized."""
    out = []

    def cb(hwnd, lparam):
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = exe_path(pid.value)
        if path and is_app_window(hwnd):
            out.append((hwnd, path.lower()))
        return True

    proc = WNDENUMPROC(cb)
    u32.EnumWindows(proc, 0)
    return out


def windows_of(paths):
    """Top-level app windows (taskbar kind, not minimized) of programs with these exe paths (lowercase)."""
    paths = set(paths)
    out = []

    def cb(hwnd, lparam):
        if not u32.IsWindowVisible(hwnd) or u32.IsIconic(hwnd):
            return True
        pid = wintypes.DWORD()
        u32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        path = exe_path(pid.value)
        if path and path.lower() in paths and is_app_window(hwnd):
            out.append(hwnd)
        return True

    proc = WNDENUMPROC(cb)
    u32.EnumWindows(proc, 0)
    return out


def visible_fraction(hwnd, cols=6, rows=4):
    """How much of the window can be seen (0..1): at points spread over it,
    is this window the one on top? Off-screen parts count as hidden."""
    r = wintypes.RECT()
    if not u32.GetWindowRect(hwnd, ctypes.byref(r)):
        return 0.0
    vx, vy = u32.GetSystemMetrics(76), u32.GetSystemMetrics(77)  # virtual screen
    vw, vh = u32.GetSystemMetrics(78), u32.GetSystemMetrics(79)
    w, h = r.right - r.left, r.bottom - r.top
    if w <= 0 or h <= 0:
        return 0.0
    seen = total = 0
    for i in range(cols):
        for j in range(rows):
            x = r.left + int(w * (i + 0.5) / cols)
            y = r.top + int(h * (j + 0.5) / rows)
            total += 1
            if not (vx <= x < vx + vw and vy <= y < vy + vh):
                continue
            top = u32.WindowFromPoint(wintypes.POINT(x, y))
            if top and root_window(top) == hwnd:
                seen += 1
    return seen / float(total) if total else 0.0


if __name__ == "__main__":
    # Quick detection check: run `python winapi.py`, switch windows, stop with Ctrl+C.
    try:
        while True:
            f = foreground()
            if f is None:
                shown = "-"
                full = False
            else:
                shown = "%s / %s" % (f.key, f.name)
                full = f.fullscreen
            if f is not None and f.key.startswith("~"):
                shown += " (not counted)"
            print("fg=%s idle=%.1fs locked=%s fullscreen=%s" % (shown, idle_seconds(), is_locked(f), full))
            time.sleep(1)
    except KeyboardInterrupt:
        pass
