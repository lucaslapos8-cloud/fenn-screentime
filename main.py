# -*- coding: utf-8 -*-
"""Screen Time - Fenn plugin.

Tracks how long you actively use this PC, per app, and shows iOS-style graphs.
STDOUT is Fenn's protocol channel: never print() in this file.
"""
import datetime
import os
import re
import sys
import threading
import time
import traceback

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import fenn
import draw as d
import audio
import events
import icons
import lock
import memtrim
import popup
import sites
import store
import winapi

for _stream in (sys.stdout, sys.stdin):  # Fenn talks UTF-8; app names can be in any language
    try:
        _stream.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass

app = fenn.Plugin()
db = store.Store(app)
ICONS = icons.Icons(app.data_dir)
HELPER = sites.Helper(on_change=lambda hwnd: app._inbox.put({"type": "site_changed", "hwnd": hwnd}))
AUDIO = audio.Audio()
MEDIA = audio.Media()
POPUP = popup.Popup(lambda kind, answer, info: app._inbox.put(
    {"type": "limit_answer", "kind": kind, "answer": answer, "info": info}))
SICONS = sites.SiteIcons(app.data_dir)
# the native shield is compiled in the background (once per version); until
# then, or if it can't be built, popups use PowerShell
threading.Thread(target=lambda: POPUP.attach_shield(popup.build_shield(app.data_dir)), daemon=True).start()
EVENTS = events.Events(lambda kind, hwnd: app._inbox.put({"type": "win_event", "kind": kind, "hwnd": hwnd}))
FIRST_RUN = db.load()
S = db.settings  # mutated in place, never reassigned

SIDE_W = 150
GAP = 12
RANGES = ["day", "week", "month"]
IDLE_CHOICES = [1, 2, 5, 10, 15, 30]
GOAL_CHOICES = [0, 60, 120, 180, 240, 360, 480]
POPUP_STYLES = ["glass", "solid", "acrylic"]   # acrylic: a test, Windows 11 22H2+ draws the blur (else glass)
LIMIT_CHOICES = [0, 15, 30, 60, 120, 180, 240]
LIMIT_LABELS = ["Off", "15 m", "30 m", "1 h", "2 h", "3 h", "4 h"]
RETENTION_CHOICES = [90, 365, 0]
NICE = [15, 30, 60, 120, 180, 240, 360, 480, 600, 720, 960, 1440]
GRID_STEP = {15: 5, 30: 15, 60: 30, 120: 60, 180: 60, 240: 120, 360: 120,
             480: 240, 600: 300, 720: 360, 960: 480, 1440: 720}
COLORS = [("fenn", None), ("grey", "#80828E"), ("blue", "#0A84FF"), ("purple", "#BF5AF2"), ("pink", "#FF375F"),
          ("orange", "#FF9F0A"), ("green", "#30D158"), ("teal", "#64D2FF"), ("yellow", "#FFD60A")]
SHOWN = 60
VIEWS = ("overview", "apps", "limits", "settings")
NAV_ITEMS = [("overview", "Overview", "house"),
             ("apps", "Apps", "squares-four"),
             ("limits", "Limits", "hourglass-medium")]
NAV_BOTTOM = ("settings", "Settings", "gear-six")
SKIP_PARENTS = ("python.exe", "pythonw.exe", "cmd.exe", "powershell.exe", "unknown")


class Runtime(object):
    pass


R = Runtime()
R.page_w = 608  # what Fenn reports for page_size [640, 480]
R.page_h = 360
R.tile_w = 104
R.tile_h = 36
R.tile_size = "wide"
R.view = "overview"
R.rng = "day"
R.anchor = store.today()
R.app_key = None
R.notice = ""
R.notice_until = 0.0
R.armed_until = 0.0
R.hex_gen = 0
R.page_sent = False
R.last_draw = 0.0
R.last_tile = 0.0
R.last_flush = time.monotonic()
R.state = "idle"
R.cur_key = None
R.last_mono = time.monotonic()
R.last_key = None
R.grace = 0.0
R.run = 0.0
R.gap = 0.0
R.cur_ds = store.today_str()
R.alerts = []
R.glyph_until = 0.0
R.badge = "?"  # unknown: the first update always sends the badge state (clears an old one)
R.err_seen = {}
R.stamp = {}
R.last_site = None
R.last_site_hwnd = None
R.cur_site = None
R.watching = []      # names of apps being watched in another window right now
R.expanded = set()   # browsers whose websites are open in the lists
R.cooldown = {}      # (app key, window) -> monotonic time before which no new popup opens there
R.kills = {}         # app key -> (monotonic time, pids) to force-close if still running
R.reask = []         # (monotonic time, hwnd, browser kind): read the address bar again then
R.held = {}          # (web key, browser hwnd) -> 0 while its held popup waits for the tab to close, then when it closed
R.tabclose = {}      # ("web:<site>", browser hwnd) -> give-up time: close that tab when it is in front
R.forget_armed = 0.0
R.strict_pending = False
R.unlocked_until = 0.0  # monotonic time the passcode's unlock ends (0: locked)
R.lock_gen = 0          # part of lockable controls' ids: a new one undoes a refused change on screen
R.pad = None            # the passcode keypad while it's open: {"mode", "digits", "first", "msg", "err"}

canvases = {}


# ------------------------------------------------------------------ helpers

def log_err(where):
    """Log the last line of the current traceback, at most once a minute per distinct error."""
    try:
        msg = traceback.format_exc().strip().splitlines()[-1]
    except Exception:
        msg = "error"
    key = where + msg
    now = time.monotonic()
    if now - R.err_seen.get(key, -999.0) < 60.0:
        return
    R.err_seen[key] = now
    try:
        app.log("%s: %s" % (where, msg), "error")
    except Exception:
        try:
            sys.stderr.write("%s: %s\n" % (where, msg))
        except Exception:
            pass


def cw():
    return max(300, R.page_w - SIDE_W - GAP - 12)


def hex6(s):
    if not isinstance(s, str):
        return None
    t = s.strip().lstrip("#")
    if len(t) == 3:
        t = "".join(ch * 2 for ch in t)
    if re.match(r"^[0-9a-fA-F]{6}$", t):
        return "#" + t.upper()
    return None


def accent():
    c = S.get("color", "fenn")
    if c == "fenn":
        return app.accent
    for name, hx in COLORS:
        if name == c and hx:
            return hx
    return hex6(c) or app.accent


def nearest_index(choices, value):
    best = 0
    for i, c in enumerate(choices):
        if abs(c - value) < abs(choices[best] - value):
            best = i
    return best


def nice_max(minutes):
    for v in NICE:
        if minutes <= v:
            return v
    return NICE[-1]


def T(text, size="body", color=None, bold=False):
    kw = {"size": size}
    if color:
        kw["color"] = color
    if bold:
        kw["bold"] = True
    return fenn.text(text, **kw)


def label_text(text):
    return T(text, "small", "dim")


def section_title(text):
    return T(text, "body", None, True)


def text_block(text, w, color="dim"):
    lines = d.wrap(text, 12, w - 24)
    return fenn.column([T(line, "small", color) for line in lines], gap=2, align="start")


# ------------------------------------------------------------- passcode lock

def locked():
    """A passcode is set and not unlocked right now: limits can only get stricter."""
    return bool(S.get("lock")) and time.monotonic() >= R.unlocked_until


def L(cid):
    """The id of a control the lock can refuse: a refusal gives it a new id, so Fenn
    shows the stored value again instead of what was clicked."""
    return "%s#%d" % (cid, R.lock_gen)


SPAN_RANK = {"today": 0, "7": 1, "30": 2, "always": 3}


def loosens(eid, idx, value):
    """Would this change make the limits easier to get around?"""
    if eid == "toggle_pause":
        return not S["paused"]
    if eid == "pause":
        return bool(value)
    if eid == "limit" and R.app_key and isinstance(idx, int) and 0 <= idx < len(LIMIT_CHOICES):
        cur = S["limits"].get(R.app_key)
        new = LIMIT_CHOICES[idx]
        return bool(cur) and (not new or new > cur["min"])
    if eid == "limit_for" and R.app_key and isinstance(idx, int) and 0 <= idx < len(store.LIMIT_SPANS):
        cur = S["limits"].get(R.app_key)
        return bool(cur) and SPAN_RANK.get(store.LIMIT_SPANS[idx], 0) < SPAN_RANK.get(cur.get("span", "always"), 3)
    if eid == "lmode" and isinstance(idx, int) and 0 <= idx <= 2:
        return idx < ["notify", "ask", "strict"].index(S["limit_mode"])
    if eid in ("strict_save", "ignore_app"):
        return bool(value)
    if eid in ("sites", "fullscreen", "watching"):
        return not value
    if eid == "idle" and isinstance(idx, int) and 0 <= idx < len(IDLE_CHOICES):
        return IDLE_CHOICES[idx] < S["idle_min"]
    return eid in ("forget", "wipe")


def refuse():
    R.lock_gen += 1
    set_notice("Locked: limits can only get stricter. Unlock them in Limits (once a day).")
    R.notice_top = True   # right where the click was, not under a long page


def pad_open(mode, msg=""):
    R.pad = {"mode": mode, "digits": "", "first": "", "msg": msg, "err": False}


def pad_press(k):
    p = R.pad
    if p is None:
        return
    if k == "cancel":
        R.pad = None
        return
    if k == "back":
        p["digits"] = p["digits"][:-1]
        return
    if len(k) != 1 or not k.isdigit() or len(p["digits"]) >= lock.LENGTH:
        return
    lk = S.get("lock")
    if p["mode"] == "unlock":
        left = lock.wait_left(lk)
        if left:
            p["msg"], p["err"] = "Too many tries. Try again in %s." % lock.fmt_wait(left), True
            return
    p["digits"] += k
    p["msg"], p["err"] = "", False
    if len(p["digits"]) < lock.LENGTH:
        return
    code, p["digits"] = p["digits"], ""
    if p["mode"] == "set1":
        p["mode"], p["first"] = "set2", code
    elif p["mode"] == "set2":
        if code != p["first"]:
            p["mode"], p["first"], p["msg"], p["err"] = "set1", "", "They didn't match. Try again.", True
            return
        S["lock"] = lock.make(code)
        R.unlocked_until = 0.0
        R.pad = None
        R.lock_gen += 1
        db.save_settings()
        set_notice("Passcode set. Limits are locked now; you can unlock them once a day.")
    elif p["mode"] == "unlock" and lk:
        if lock.matches(lk, code):
            lk["fails"], lk["wait"], lk["last"] = 0, 0.0, R.cur_ds
            R.unlocked_until = time.monotonic() + lock.UNLOCK_MINUTES * 60
            R.pad = None
            R.lock_gen += 1
            db.save_settings()
        else:
            lock.wrong(lk)
            db.save_settings()
            left = lock.wait_left(lk)
            p["msg"] = ("Wrong passcode. Try again in %s." % lock.fmt_wait(left)) if left else "Wrong passcode."
            p["err"] = True


def lock_action(act):
    lk = S.get("lock")
    if act == "lock_set" and not lk:
        pad_open("set1")
    elif act == "lock_unlock" and lk and locked() and lk.get("last") != R.cur_ds:
        pad_open("unlock")
    elif act == "lock_now":
        R.unlocked_until = 0.0
        R.lock_gen += 1
    elif act == "lock_change" and lk and not locked():
        pad_open("set1")
    elif act == "lock_off" and lk and not locked():
        S["lock"] = None
        R.unlocked_until = 0.0
        db.save_settings()
        set_notice("The passcode is off. Limits can be changed freely.")


def lock_card(w):
    lk = S.get("lock")
    is_locked = locked()
    inner = [fenn.row([fenn.icon("lock" if lk and is_locked else "lock-open", size=18,
                                 color="accent" if lk else "dim", fill=True),
                       section_title("Passcode")], gap=8)]
    if R.pad is not None:
        p = R.pad
        title = {"set1": "Enter a new passcode", "set2": "Enter it again",
                 "unlock": "Enter your passcode"}.get(p["mode"], "")
        cv = lock.keypad(w - 28, title, p["digits"], p["msg"], app.dark, p["err"])
        canvases["pad"] = cv
        inner.append(fenn.canvas(cv.h, cv.shapes, width=cv.w, id="pad", keys=True))
        inner.append(T("You can also type it with the number keys.", "small", "faint"))
    elif not lk:
        inner.append(text_block("Lock your limits with a %d-digit passcode. While they're locked, limits can only "
                                "get stricter and the Time Limit window has no Ignore Limit button. The passcode "
                                "unlocks them for %d minutes, once a day." % (lock.LENGTH, lock.UNLOCK_MINUTES),
                                w - 28))
        inner.append(fenn.button("lock_set", label="Set passcode", icon="lock"))
    elif is_locked:
        if lk.get("last") == R.cur_ds:
            inner.append(text_block("Limits are locked. Today's unlock is used; you can unlock them again "
                                    "tomorrow.", w - 28))
        else:
            left = lock.wait_left(lk)
            inner.append(text_block("Limits are locked: they can only get stricter. You can unlock them once a "
                                    "day, for %d minutes." % lock.UNLOCK_MINUTES, w - 28))
            if left:
                inner.append(T("Too many wrong tries. Try again in %s." % lock.fmt_wait(left), "small", "orange"))
            inner.append(fenn.button("lock_unlock", label="Unlock", icon="lock-open"))
    else:
        until = time.time() + max(0.0, R.unlocked_until - time.monotonic())
        inner.append(text_block("Unlocked until %s: limits can be changed. This was today's unlock."
                                % store.fmt_clock(until, S["clock24"]), w - 28))
        inner.append(fenn.row([fenn.button("lock_now", label="Lock now", icon="lock", primary=True),
                               fenn.button("lock_change", label="Change passcode"),
                               fenn.button("lock_off", label="Turn off")], gap=8))
    return fenn.card(inner, padding=14, gap=10)


def reg(cv, cid):
    """Register a clickable canvas under its id and return its node."""
    canvases[cid] = cv
    return cv.node(id=cid)


def set_notice(text, seconds=8.0):
    R.notice_top = False
    R.notice = text
    R.notice_until = time.monotonic() + seconds


def viewing_today(dates):
    return store.today_str() in dates


# ----------------------------------------------------------------- tracking

def roll_date(now):
    ds = store.ds_of(now)
    if ds == R.cur_ds:
        return
    old = R.cur_ds
    db.flush()
    R.cur_ds = ds
    R.alerts = []
    drop_expired_limits()
    db.prune()
    db.day(ds)
    if store.to_str(R.anchor) == old:
        R.anchor = store.today()


def site_limits():
    return any(k.startswith("web:") for k in S["limits"])


def current_site(fg):
    """The website in the foreground browser window, "~private", or None."""
    if not S["sites"] or fg is None or not fg.path or fg.aumid:
        return None  # installed web apps count as themselves, never as browser time
    kind = HELPER.kind(fg.path, fg.hwnd)
    if not kind:
        return None
    HELPER.ask(fg.hwnd, kind, every=0.5 if site_limits() else 2.0)
    got = HELPER.latest(fg.hwnd)
    if got is None:
        return R.last_site if R.last_site_hwnd == fg.hwnd else None
    site, private = got
    site = sites.PRIVATE if private else (site or None)
    R.last_site, R.last_site_hwnd = site, fg.hwnd
    return site


def ensure_app(key, fg, now):
    """Knows the app (name, path, category) and asks for its icon. An app
    first seen as a browser window, then recognised as an installed web app
    (Instagram), gets its own icon and category once."""
    info = db.apps.get(key)
    if info is None:
        db.add_app(key, fg.name, fg.path, now)
        info = db.apps[key]
        if fg.aumid:
            info["aumid"] = fg.aumid
            db.save_apps()
    elif fg.path and info.get("path") != fg.path:
        info["path"] = fg.path
    if fg.aumid and info.get("aumid") != fg.aumid:
        info["aumid"] = fg.aumid
        if info.get("cat") in (None, "Other"):
            by_name = dict((n.lower(), c) for n, c in store.WEB_APPS.values())
            info["cat"] = by_name.get((info.get("name") or "").lower(), "Other")
        ICONS.forget(key)
        db.save_apps()
    if fg.aumid:
        ICONS.request_app(key, fg.aumid)
    elif fg.path:
        ICONS.request(key, fg.path)


def credit(now, dt, stall, key, fg, site=None):
    day = db.day(R.cur_ds)
    if site:
        per = day["sites"].setdefault(key, {})
        if site not in per and fg is not None:
            SICONS.request(site, fg.path)
        per[site] = per.get(site, 0.0) + dt
        if site != sites.PRIVATE:
            hk = key + "|" + site
            hs = day["hsites"][time.localtime(now).tm_hour]
            hs[hk] = hs.get(hk, 0.0) + dt
    if fg is not None:
        ensure_app(key, fg, now)
    day["total"] += dt
    day["apps"][key] = day["apps"].get(key, 0.0) + dt
    hour = time.localtime(now).tm_hour
    day["hours"][hour] += dt
    day["happs"][hour][key] = day["happs"][hour].get(key, 0.0) + dt
    if R.last_key is not None and key != R.last_key:
        day["switches"] += 1
    R.last_key = key
    if day["first"] is None:
        day["first"] = now
    day["last"] = now
    # longest continuous run: inactive time (or an uncredited stall) of 2 min ends it
    if stall > 0:
        R.gap += stall
    if R.gap >= 120.0:
        R.run = 0.0
    R.gap = 0.0
    R.run += dt
    if R.run > day["longest"]:
        day["longest"] = R.run
    db.mark(R.cur_ds)
    check_alerts(day, key, fg)
    if site and site != sites.PRIVATE:
        check_limit(day, "web:" + (db.web_app_of(site) or site), fg, site)


def no_credit(dt, stall):
    R.gap += dt + stall
    if R.gap >= 120.0:
        R.run = 0.0


def sample():
    now = time.time()
    mono = time.monotonic()
    raw = mono - R.last_mono
    R.last_mono = mono
    if raw < 0:
        raw = 0.0
    dt = min(raw, 2.5)  # sleep, hibernation, stalls and clock jumps are never credited
    stall = raw - dt
    roll_date(now)
    if S["paused"]:
        R.state = "paused"
        R.cur_key = None
        return
    fg = winapi.foreground()
    locked = winapi.is_locked(fg)
    idle = winapi.idle_seconds()
    ignored = set(S["ignored"]) | store.DEFAULT_IGNORED
    active = False
    key = None
    if locked:
        R.state = "locked"
        R.grace = 0.0
    elif fg is None:
        # transient gap (Alt+Tab): keep crediting the previous app for up to 3 s
        if idle < 10.0 and R.last_key is not None and R.grace < 3.0:
            R.grace += dt
            active = True
            key = R.last_key
            R.state = "active"
        else:
            R.state = "idle"
    else:
        R.grace = 0.0
        key = fg.key
        if key.startswith("~") or key in ignored:
            R.state = "ignored"
        elif idle < S["idle_min"] * 60 or (S["fullscreen_active"] and fg.fullscreen):
            active = True
            R.state = "active"
        else:
            R.state = "idle"
    if active:
        R.cur_key = key
        site = None
        if fg is not None:
            try:
                site = current_site(fg)
            except Exception:
                log_err("site")
        R.cur_site = site
        credit(now, dt, stall, key, fg, site)
    else:
        R.cur_key = None
        R.cur_site = None
        no_credit(dt, stall)
    if not locked:
        try:
            watch_tick(now, dt, fg, key if active else None, ignored)
        except Exception:
            log_err("watch")


WATCH_VISIBLE = 0.4  # a window counts as watched when at least this much of it is uncovered


def watch_tick(now, dt, fg, front_key, ignored):
    """Apps making sound in a visible window other than the one in front:
    YouTube in a second window while you chat. Recorded apart from normal
    time; the "watching" switch decides whether lists and totals include it.
    A minimized or covered player (Spotify in the tray) never counts."""
    R.watching = []
    sound = AUDIO.playing()       # exe paths making sound
    media = MEDIA.playing()       # app ids Windows' media controls call playing (muted too)
    if not sound and not media:
        return
    found = []
    for hwnd, path in winapi.app_windows():
        if fg is not None and hwnd == fg.hwnd:
            continue
        if path not in sound and not (media and winapi.window_aumid(hwnd) in media):
            continue
        if winapi.visible_fraction(hwnd) < WATCH_VISIBLE:
            continue
        info = winapi.window_info(hwnd)
        if info is None or info.key.startswith("~") or info.key in ignored or info.key == front_key:
            continue
        if any(f[0].key == info.key for f in found):
            continue
        site = current_site(info)
        found.append((info, site))
    if not found:
        return
    day = db.day(R.cur_ds)
    w = day["watch"]
    hour = time.localtime(now).tm_hour
    for info, site in found:
        k = info.key
        ensure_app(k, info, now)
        w["apps"][k] = w["apps"].get(k, 0.0) + dt
        if site:
            per = w["sites"].setdefault(k, {})
            per[site] = per.get(site, 0.0) + dt
            SICONS.request(site, info.path)
        if front_key is None:  # nothing in front counted: this is screen time of its own
            share = dt / len(found)
            w["hextra"][hour][k] = w["hextra"][hour].get(k, 0.0) + share
        R.watching.append(db.name_of(k))
    if front_key is None:
        w["extra"] += dt
    db.mark(R.cur_ds)


# ------------------------------------------------------------ alerts / badge

def clear_flag(flag):
    day = db.day(R.cur_ds)
    if flag in day["alerted"]:
        day["alerted"].remove(flag)
        db.mark(R.cur_ds)


# ------------------------------------------------------------------ limits

WINDIR = os.environ.get("WINDIR", "C:\\Windows").lower()
PROTECTED = store.DEFAULT_IGNORED | set(["explorer.exe", "fenn.exe", "python.exe", "pythonw.exe", "py.exe",
                                         "powershell.exe", "pwsh.exe", "cmd.exe", "conhost.exe", "taskmgr.exe",
                                         "windowsterminal.exe", "openconsole.exe", "systemsettings.exe"])
LIMIT_SECONDS = {"strict": 15, "again": 10, "save": 30, "ask": 0, "locked": 0}


def protected(key):
    """System apps, Fenn and the shells can only notify: closing them could lock you out of Windows."""
    path = (db.apps.get(key, {}).get("path") or "").lower()
    return key in PROTECTED or key.startswith("~") or path.startswith(WINDIR)


def limit_text(minutes):
    return "%d s" % round(minutes * 60) if minutes < 1 else store.fmt_dur(minutes * 60)


def limit_of(key):
    """Today's limit in minutes for an app, 0 when none (or it expired)."""
    lim = S["limits"].get(key)
    if not lim:
        return 0
    until = lim.get("until")
    if until and until < R.cur_ds:
        return 0
    return float(lim.get("min") or 0)


def drop_expired_limits():
    gone = [k for k, v in S["limits"].items() if v.get("until") and v["until"] < R.cur_ds]
    for k in gone:
        S["limits"].pop(k, None)
    if gone:
        db.save_settings()


def lstate(day, key):
    return day["lstate"].setdefault(key, {"extra": 0.0, "base": 0.0, "ignored": False, "warned": False,
                                          "closed": False})


def limit_used(day, key):
    """Time that counts toward today's limit: only from when it was set (on the day it was set)."""
    st = day["lstate"].get(key) or {}
    return max(0.0, db.day_app_seconds(day, key) - st.get("base", 0.0))


def show_popup(kind, key, hwnd=0, seconds=None, preview=False):
    name = db.name_of(key) if key else "Example app"
    if key and kind != "toast":
        R.kills.pop(key, None)  # the popup decides now; nothing closes behind its back
    try:
        theme = ("dark" if app.dark else "light") + {"solid": "-solid", "acrylic": "-acrylic"}.get(S["popup_style"], "")
        POPUP.show(kind, name, accent(), theme, hwnd, LIMIT_SECONDS.get(kind, 15) if seconds is None else seconds,
                   {"key": key, "preview": preview, "hwnd": int(hwnd or 0)},
                   page=bool(key and key.startswith("web:")))
    except Exception:
        log_err("popup")


def check_limit(day, key, fg, site=None):
    """Called every counted second: the 5-minute warning, then what the
    limit mode says (a badge, the Ask window, or Strict closing the app)."""
    lim = limit_of(key)
    if not lim:
        return
    st = lstate(day, key)
    if st["ignored"]:
        return
    used = limit_used(day, key)
    eff = lim * 60 + st["extra"]
    mode = "notify" if protected(key) else S["limit_mode"]
    if not st["warned"] and lim >= 10 and eff - 300 <= used < eff:
        st["warned"] = True
        db.mark(R.cur_ds)
        if S["alerts"]:
            show_popup("toast", key, fg.hwnd if fg else 0, seconds=max(1, int(round((eff - used) / 60.0))))
    if used < eff:
        return
    if mode == "notify":
        if key not in day["alerted"]:
            day["alerted"].append(key)
            db.mark(R.cur_ds)
            fire_alert("%s reached its limit of %s" % (db.name_of(key), limit_text(lim)))
        return
    hwnd = int(fg.hwnd) if fg else 0
    # one popup per window: the same limit in another window or browser gets its own
    if POPUP.busy(hwnd) or time.monotonic() < R.cooldown.get((key, hwnd), 0.0):
        return
    show_popup(popup_kind(mode, st), key, fg.hwnd if fg else 0)


def popup_kind(mode, st):
    if mode == "ask":
        return "locked" if locked() else "ask"   # locked: OK only, no "Ignore Limit"
    if st["closed"]:
        return "again"
    return "save" if S["strict_save"] else "strict"


def rearm_kind(key):
    """The popup a website's limit still asks for (after its tab closed), or None."""
    day = db.day(R.cur_ds)
    lim = limit_of(key)
    st = lstate(day, key)
    if not lim or st["ignored"] or limit_used(day, key) < lim * 60 + st["extra"] or S["limit_mode"] == "notify":
        return None
    return popup_kind(S["limit_mode"], st)


def watch_site_popup():
    """A website's popup covers only the page, so the tabs stay usable: once
    its browser window shows another site, the popup goes away. Back on the
    limited site, it shows again."""
    for proc, info in POPUP.popups():
        key = info.get("key") or ""
        hwnd = info.get("hwnd")
        if not key.startswith("web:") or not hwnd or info.get("preview"):
            continue
        got = HELPER.latest(hwnd, max_age=3.0)
        if not got:
            continue
        site, private = got
        if not private and site and "web:" + (db.web_app_of(site) or site) == key:
            continue
        info["switched"] = True
        R.held.pop((key, hwnd), None)
        POPUP.close(proc)


def fast_tick():
    """While a website has a limit: the front browser's address bar is read
    every half second, and its limit checked as soon as the site changes, so
    the popup shows (or goes away on another tab) within about a second."""
    if S["paused"] or not S["sites"] or not site_limits():
        return
    try:
        watch_site_popup()
        fg = winapi.foreground()
        if fg is None or not fg.path or fg.aumid or winapi.is_locked(fg):
            return
        kind = HELPER.kind(fg.path, fg.hwnd)
        if not kind or fg.key.startswith("~") or fg.key in S["ignored"] or fg.key in store.DEFAULT_IGNORED:
            return
        HELPER.ask(fg.hwnd, kind, every=0.5)
        got = HELPER.latest(fg.hwnd, max_age=1.5)
        if not got or got[1] or not got[0]:
            return
        key = "web:" + (db.web_app_of(got[0]) or got[0])
        if limit_of(key) and not POPUP.busy(fg.hwnd):
            check_limit(db.day(R.cur_ds), key, fg, got[0])
    except Exception:
        log_err("fast")


def instant_check():
    """Windows told us something changed (another window in front, a browser
    tab switched or loaded): check the limits now instead of at the next tick."""
    if S["paused"] or not S["limits"]:
        return
    fg = winapi.foreground()
    if fg is None or winapi.is_locked(fg):
        return
    if fg.key.startswith("~") or fg.key in S["ignored"] or fg.key in store.DEFAULT_IGNORED:
        return
    day = db.day(R.cur_ds)
    if limit_of(fg.key) and not POPUP.busy(fg.hwnd):
        check_limit(day, fg.key, fg)
    kind = HELPER.kind(fg.path, fg.hwnd) if (fg.path and not fg.aumid and S["sites"]) else None
    if kind and site_limits():
        EVENTS.watch_pid(fg.pid)                 # its tab switches are reported from now on
        HELPER.ask(fg.hwnd, kind, every=0.05)    # the answer comes back as site_changed
        got = HELPER.latest(fg.hwnd, max_age=1.5)
        if got and not got[1] and got[0]:
            key = "web:" + (db.web_app_of(got[0]) or got[0])
            if limit_of(key) and not POPUP.busy(fg.hwnd):
                check_limit(day, key, fg, got[0])


@app.on_message("win_event")
def on_win_event(msg):
    try:
        if msg.get("kind") == "title":
            hwnd = msg.get("hwnd")
            fg = winapi.foreground()
            # only the front window, or one with a website popup on it, matters
            if not (fg is not None and fg.hwnd == hwnd) and not any(
                    i.get("hwnd") == hwnd for _, i in POPUP.popups()):
                return
            info = fg if fg is not None and fg.hwnd == hwnd else winapi.window_info(hwnd)
            path = info.path if info is not None else ""
            kind = HELPER.kind(path, hwnd) if path else None
            if kind and S["sites"] and site_limits():
                # the title changes a moment before the address bar does: read it now and a few times more
                HELPER.ask(hwnd, kind, every=0.05)
                now = time.monotonic()
                R.reask = [r for r in R.reask if r[1] != hwnd] + [(now + d, hwnd, kind) for d in (0.08, 0.2, 0.45)]
            return
        instant_check()
    except Exception:
        log_err("event")


@app.on_message("site_changed")
def on_site_changed(msg):
    try:
        watch_site_popup()
        instant_check()
    except Exception:
        log_err("site event")


def popup_on(key, hwnd):
    for proc, info in POPUP.popups():
        if info.get("key") == key and info.get("hwnd") == hwnd:
            return proc, info
    return None, None


def end_popup(key, hwnd):
    proc, info = popup_on(key, hwnd)
    if proc is not None:
        info["switched"] = True   # no pause: a new popup may come when the site is back
        POPUP.close(proc)


def held_tick():
    """A website's popup that stayed up through OK: once its tab has closed and
    the browser shows the next tab, the same site keeps it (ready again, no
    animation); anything else closes it at once."""
    now = time.monotonic()
    for (key, hwnd), closed_at in list(R.held.items()):
        if not closed_at:
            continue   # the tab isn't closed yet
        a = HELPER.answers.get(hwnd)
        fresh = a is not None and a[2] > closed_at + 0.04
        if not fresh and now - closed_at < 2.0:
            continue
        R.held.pop((key, hwnd), None)
        site = a[0] if a and not a[1] else ""
        proc, info = popup_on(key, hwnd)
        if proc is None:
            continue
        kind = rearm_kind(key) if site and "web:" + (db.web_app_of(site) or site) == key else None
        if kind:
            POPUP.rearm(proc, kind, LIMIT_SECONDS.get(kind, 15))
        else:
            end_popup(key, hwnd)


def reask_tick():
    if R.tabclose:
        finish_tab_closes()   # the tab closes as soon as the browser is back in front
    if R.held:
        held_tick()
    if not R.reask:
        return
    now = time.monotonic()
    due = [r for r in R.reask if r[0] <= now]
    R.reask = [r for r in R.reask if r[0] > now]
    for _, hwnd, kind in due:
        HELPER.ask(hwnd, kind, every=0.0)


def close_tab_later(key, hwnd):
    """A website's limit: once its browser window is in front again showing
    that site, close the tab (Ctrl+W). Gives up after 6 seconds."""
    if hwnd:
        R.tabclose[(key, int(hwnd))] = time.monotonic() + 6.0


def finish_tab_closes():
    if not R.tabclose:
        return
    fg = winapi.foreground()
    now = time.monotonic()
    for (key, hwnd), until in list(R.tabclose.items()):
        if now > until:
            R.tabclose.pop((key, hwnd), None)
            if R.held.pop((key, hwnd), None) is not None:   # the tab never closed: let the popup go
                end_popup(key, hwnd)
            continue
        if fg is None or fg.hwnd != hwnd or winapi.u32.GetForegroundWindow() != hwnd:
            continue   # the browser itself must have the keyboard (not the popup still fading out)
        got = HELPER.latest(hwnd, max_age=3.0)
        site = got[0] if got and not got[1] else None
        if site and "web:" + (db.web_app_of(site) or site) == key:
            winapi.send_ctrl_w()
            R.tabclose.pop((key, hwnd), None)
            if (key, hwnd) in R.held:   # its popup stays: the next tab decides (see held_tick)
                R.held[(key, hwnd)] = now
                kind = HELPER.kind(fg.path, fg.hwnd) if fg.path else None
                if kind:
                    R.reask = [r for r in R.reask if r[1] != hwnd] + [(now + d, hwnd, kind) for d in (0.05, 0.15, 0.3, 0.6)]
                continue
            # the browser shows another tab now: if it's the same site, ask again
            # right away (only a moment for its address bar to catch up)
            R.cooldown[(key, hwnd)] = now + 0.4


def close_app(key, force):
    """Closes every window of the app like clicking X; with force, whatever
    still runs 5 seconds later is ended (Strict)."""
    path = db.apps.get(key, {}).get("path")
    if not path or protected(key):
        return
    pids = winapi.pids_of(path)
    if not pids:
        return
    winapi.close_windows(pids)
    if force:
        R.kills[key] = (time.monotonic() + 5.0, pids)


def finish_kills():
    """Strict's force-close, 5 s after the normal close. Never silently: if
    the app is in front again by then (a tray app like Discord reopened from
    the tray is the same process), the kill is dropped and the "reached
    today's limit" popup shows first; it closes the app again afterwards."""
    now = time.monotonic()
    for key, (when, pids) in list(R.kills.items()):
        if now < when:
            continue
        R.kills.pop(key, None)
        left = winapi.alive(pids)
        fg = winapi.foreground()
        if left and fg is not None and fg.pid in left:
            for ck in [ck for ck in R.cooldown if ck[0] == key]:
                R.cooldown.pop(ck, None)  # let check_limit show the popup at once
            continue
        if left:
            killed, refused = winapi.kill(left)
            if refused:
                app.log("%s could not be closed (it may run as administrator)" % db.name_of(key), "warn")


@app.on_message("limit_answer")
def on_limit_answer(msg):
    try:
        info = msg.get("info") or {}
        kind, answer, key = msg.get("kind"), msg.get("answer"), info.get("key")
        if kind == "toast" or info.get("preview") or not key:
            return
        day = db.day(R.cur_ds)
        st = lstate(day, key)
        used = limit_used(day, key)
        base = limit_of(key) * 60
        now = time.monotonic()
        web = key.startswith("web:")
        here = (key, int(info.get("hwnd") or 0))  # cooldowns are per window
        if info.get("held"):   # a website's popup stays up: close the tab, the next tab decides
            if answer == "close":
                st["closed"] = True
            R.held[here] = 0
            close_tab_later(key, info.get("hwnd"))
            db.mark(R.cur_ds)
            return
        if answer == "exit":
            R.held.pop(here, None)
        if answer == "ok":
            if web:
                close_tab_later(key, info.get("hwnd"))
                R.cooldown[here] = now + 6.5   # until the tab is closed (then 0.4 s, see finish_tab_closes)
            else:
                close_app(key, False)
                R.cooldown[here] = now + 20
        elif answer.startswith("ignore:"):
            if answer == "ignore:more1":
                st["extra"] = max(st["extra"], used + 60 - base)
            elif answer == "ignore:remind15":
                st["extra"] = max(st["extra"], used + 900 - base)
            else:
                st["ignored"] = True
            POPUP.close(key=key)  # the same limit's popups in other windows are answered too
        elif answer == "close":
            st["closed"] = True
            if web:
                close_tab_later(key, info.get("hwnd"))
                R.cooldown[here] = now + 6.5
            else:
                close_app(key, True)
                R.cooldown[here] = now + 3
        elif info.get("switched"):  # another tab: ask again as soon as the site is back
            R.cooldown.pop(here, None)
        else:  # closed without an answer (its window closed)
            R.cooldown[here] = now + 30
        db.mark(R.cur_ds)
    except Exception:
        log_err("limit")
    draw(True)


def check_alerts(day, key, fg=None):
    goal = S["goal_min"]
    if goal and day["total"] >= goal * 60 and store.GOAL_FLAG not in day["alerted"]:
        day["alerted"].append(store.GOAL_FLAG)
        fire_alert("Daily goal of %s reached" % store.fmt_dur(goal * 60))
    check_limit(day, key, fg)


def fire_alert(text):
    if not S["alerts"]:
        return
    R.alerts.append(text)
    del R.alerts[:-5]
    update_badge()
    try:
        app.show()
    except Exception:
        log_err("show")


def desired_badge():
    goal = S["goal_min"]
    if S["island"] and goal > 0 and R.state == "active":
        p = min(1.0, db.day_total(R.cur_ds) / (goal * 60.0))
        return ("ring", int(round(p * 50)))
    return None


def update_badge():
    want = desired_badge()
    if want == R.badge:
        return
    R.badge = want
    try:
        if want is None:
            app.clear_badge()
        elif want[0] == "glyph":
            app.badge_glyph(want[1])
        else:
            app.badge_ring(want[1] / 50.0)
    except Exception:
        log_err("badge")


# -------------------------------------------------------------------- views

def status_chip():
    st = R.state
    if st == "paused":
        return "Paused", d.ORANGE
    if st == "locked":
        return "Locked", d.GREY
    if st == "ignored":
        return "Not counted", d.GREY
    if st == "active":
        name = db.name_of(R.cur_key) if R.cur_key else ""
        if R.watching and S["watching"]:
            name = (name + " + " if name else "") + R.watching[0]
        return ("Tracking \u00b7 " + name if name else "Tracking"), d.GREEN
    if R.watching and S["watching"]:
        return "Watching \u00b7 " + R.watching[0], d.GREEN
    return "Idle", d.YELLOW


def controls(label):
    return fenn.row([
        fenn.chips("range", ["Day", "Week", "Month"], RANGES.index(R.rng)),
        fenn.button("prev", icon="caret-left", tooltip="Previous"),
        fenn.button("next", icon="caret-right", tooltip="Next"),
        T(label, "body", None, True),
    ], gap=8)


def build_hero(w, dates, agg):
    """iOS-style headline: Day shows the total, Week and Month the daily average."""
    h = 104
    cv = d.Canvas(w, h)
    d.panel(cv, 0, 0, w, h, app.dark)
    if R.rng == "day":
        caption = "Screen time"
        big = agg["total"]
    else:
        caption = "Daily average"
        big = agg["total"] / agg["days_with_data"] if agg["days_with_data"] else 0.0
    big_txt = store.fmt_dur(big)
    cv.label(16, 20, caption, size=11, color="dim")
    cv.label(16, 48, big_txt, size=30, color="text", bold=True)
    right = w - 16
    if R.rng != "day" and agg["total"] > 0:
        tot = store.fmt_dur(agg["total"])
        cv.label(right, 44, "Total", size=10.5, color="faint", anchor="end")
        cv.label(right, 60, tot, size=13, color="text", anchor="end", bold=True)
    text, direction = db.compare(R.rng, R.anchor, dates, agg, S["week_start"])
    used_x = 16
    if text:
        text = d.fit(text, 11.5, w - 60)
        if direction:
            col = d.ORANGE if direction == "up" else d.GREEN
            pw = 28 + d.tw(text, 11.5) + 12
            cv.rect(16, 72, pw, 22, fill=d.alpha(col, 0.16), radius=11)
            cv.glyph(29, 83, "arrow-up" if direction == "up" else "arrow-down", size=12, color=col)
            cv.label(42, 83, text, size=11.5, color="text")
            used_x = 16 + pw
        else:
            cv.label(16, 83, text, size=11.5, color="dim")
            used_x = 16 + d.tw(text, 11.5)
    if agg.get("watched", 0) >= 60:
        amount = store.fmt_dur(agg["watched"])
        room = right - used_x - 12
        for note in ("incl. %s watched in other windows" % amount, "incl. %s watched" % amount, "+%s watched" % amount):
            if d.tw(note, 10) <= room:
                cv.label(right, 83, note, size=10, color="faint", anchor="end")
                break
    if viewing_today(dates):
        label, col = status_chip()
        room = max(60.0, w - 32 - d.tw(big_txt, 30, True) - 24 - 26)
        label = d.fit(label, 11, room)
        pw = 26 + d.tw(label, 11) + 10
        x = right - pw
        cv.rect(x, 9, pw, 22, fill=d.alpha(col, 0.16), radius=11)
        cv.circle(x + 12, 20, 4, fill=col)
        cv.label(x + 22, 20, label, size=11, color="text")
    return cv


def draw_grid(cv, w, x0, x1, top, bot, ymax):
    """Baseline, 2-3 grid lines and right-hand axis labels. Returns the plot height."""
    rim = d.glass(app.dark)[1]
    ph = float(bot - top)
    step = GRID_STEP.get(ymax, max(1, ymax // 2))
    cv.line([(x0, bot), (x1, bot)], color=rim, width=1)
    v = step
    while v <= ymax:
        y = bot - ph * v / float(ymax)
        cv.line([(x0, y), (x1, y)], color=rim, width=1)
        cv.label(w - 10, y, store.fmt_short(v * 60), size=10, color="faint", anchor="end")
        v += step
    cv.label(w - 10, bot, "0", size=10, color="faint", anchor="end")
    return ph


def stacked_bar(cv, bx, barw, bot, parts, radius=4):
    """parts: [(colour, pixel height)] bottom-up. Only the top of the bar is rounded."""
    total_h = sum(p[1] for p in parts)
    top_c, top_h = parts[-1]
    lower_h = total_h - top_h
    rr = max(0.0, min(radius, barw / 2.0, top_h))
    ext = min(rr, lower_h)
    cv.rect(bx, bot - total_h, barw, top_h + ext, fill=top_c, radius=rr)
    y = bot
    for c, hh in parts[:-1]:
        y -= hh
        cv.rect(bx, y, barw, hh, fill=c, radius=0)


def cat_parts(cats, tot, full):
    """[(colour, pixel height)] bottom-up in category order for a bar of `full` px."""
    parts = []
    for c in store.CAT_NAMES:
        sec = cats.get(c, 0.0)
        if sec > 0 and tot > 0:
            parts.append((store.CAT_COLOR[c], max(1.0, full * sec / tot)))
    return parts


def chart_legend(cv, w, y, cats):
    """Top categories under the chart, like iOS: colour name over the time."""
    items = sorted([(c, v) for c, v in cats.items() if v >= 30], key=lambda kv: -kv[1])[:3]
    if not items:
        return
    col_w = (w - 28) / 3.0
    for i, (c, v) in enumerate(items):
        x = 14 + i * col_w
        cv.label(x, y, d.fit(c, 11.5, col_w - 8, True), size=11.5, color=store.CAT_COLOR.get(c, d.GREY), bold=True)
        cv.label(x, y + 16, store.fmt_dur(v), size=11.5, color="text")


def build_chart(w, dates, agg):
    legend = 40 if agg["cats"] else 0
    h = 158 + legend
    cv = d.Canvas(w, h)
    d.panel(cv, 0, 0, w, h, app.dark)
    x0 = 14
    x1 = w - 42
    top = 14
    bot = 158 - 26
    lab_y = 158 - 11
    t_str = store.today_str()
    goal = S["goal_min"]
    if legend:
        chart_legend(cv, w, 158 + 4, agg["cats"])
    if R.rng == "day":
        peak = max(agg["hours"]) / 60.0 if agg["hours"] else 0.0
        ymax = 60 if peak <= 60 else nice_max(peak)
        ph = draw_grid(cv, w, x0, x1, top, bot, ymax)
        bw = (x1 - x0) / 24.0
        barw = max(3.0, bw * 0.62)
        cur_hour = time.localtime().tm_hour if viewing_today(dates) else -1
        for hr in range(24):
            sec = agg["hours"][hr]
            cx = x0 + bw * (hr + 0.5)
            bx = cx - barw / 2.0
            if sec >= 1.0:
                full = max(2.0, ph * min(1.0, sec / 60.0 / ymax))
                parts = cat_parts(agg["hour_cats"][hr], sum(agg["hour_cats"][hr].values()) or sec, full)
                if not parts:
                    parts = [(d.ACCENT, full)]
                stacked_bar(cv, bx, barw, bot, parts, radius=3)
            else:
                cv.rect(bx, bot - 2, barw, 2, fill=d.STUB, radius=1)
            if hr == cur_hour:
                cv.circle(cx, bot + 5, 1.8, fill="text")
            cv.region(x0 + bw * hr, top, x0 + bw * (hr + 1), bot + 8, "noop")
        names = ["00", "06", "12", "18"] if S["clock24"] else ["12a", "6a", "12p", "6p"]
        for hr, nm in zip((0, 6, 12, 18), names):
            cv.label(x0 + bw * hr, lab_y, nm, size=10, color="faint", anchor="start")
        return cv
    per_day = agg["per_day"]
    n = len(per_day)
    vals = [pd[1] / 60.0 for pd in per_day]
    peak = max(vals) if vals else 0.0
    ymax = nice_max(max(peak, float(goal), 15.0))
    ph = draw_grid(cv, w, x0, x1, top, bot, ymax)
    bw = (x1 - x0) / float(n)
    if R.rng == "week":
        barw = min(bw * 0.55, 34.0)
    else:
        barw = bw * 0.7
    for i, (ds, tot, cats) in enumerate(per_day):
        cx = x0 + bw * (i + 0.5)
        bx = cx - barw / 2.0
        future = ds > t_str
        if not future:
            if tot > 0:
                full = max(2.0, ph * min(1.0, tot / 60.0 / ymax))
                if barw < 4.0:
                    cv.rect(bx, bot - full, barw, full, fill=d.ACCENT, radius=min(1.5, barw / 2.0))
                else:
                    stacked_bar(cv, bx, barw, bot, cat_parts(cats, tot, full) or [(d.ACCENT, full)])
            else:
                cv.rect(bx, bot - 2, barw, 2, fill=d.STUB, radius=1)
            cv.region(x0 + bw * i, 0, x0 + bw * (i + 1), 158, "day:" + ds)
        is_today = (ds == t_str)
        if R.rng == "week":
            dt = store.to_date(ds)
            nm = store.WEEKDAYS[dt.weekday()][0] if dt else ""
            cv.label(cx, lab_y, nm, size=10, color="text" if is_today else "faint",
                     anchor="center", bold=is_today)
        elif (i + 1) in (1, 8, 15, 22, 29):
            cv.label(cx, lab_y, str(i + 1), size=10, color="text" if is_today else "faint", anchor="center")
    # average line (needs 2+ days with data) and goal line
    yg = None
    if goal > 0:
        yg = bot - ph * min(1.0, goal / float(ymax))
        gcol = d.ORANGE if peak > goal else d.GREEN
        d.dashed(cv, x0, x1, yg, gcol, 1)
        cv.label(x1 + 4, yg, "goal", size=9, color=gcol)
    if agg["days_with_data"] >= 2:
        avg_min = agg["total"] / agg["days_with_data"] / 60.0
        ya = bot - ph * min(1.0, avg_min / ymax)
        d.dashed(cv, x0, x1, ya, d.GREEN if goal <= 0 else "#8E8E93", 1)
        if yg is None or abs(ya - yg) >= 12:
            cv.label(x1 + 4, ya, "avg", size=9, color=d.GREEN if goal <= 0 else "dim")
    return cv


def build_donut(w, agg):
    h = 156
    cv = d.Canvas(w, h)
    d.panel(cv, 0, 0, w, h, app.dark)
    cv.label(16, 20, "By category", size=13, color="text", bold=True)
    cx, cy, r, ring = 74, 90, 46, 12
    total = sum(agg["cats"].values())
    items = sorted([(c, v) for c, v in agg["cats"].items() if v > 0], key=lambda kv: -kv[1])
    if len(items) > 6:
        top5 = items[:5]
        rest = sum(v for _, v in items[5:])
        merged = []
        found = False
        for c, v in top5:
            if c == "Other":
                merged.append((c, v + rest))
                found = True
            else:
                merged.append((c, v))
        if not found:
            merged.append(("Other", rest))
        items = sorted(merged, key=lambda kv: -kv[1])
    if total <= 0 or not items:
        cv.arc(cx, cy, r, 0, 359.9, color="#8E8E9333", width=4)
        cv.label(cx, cy, "0 m", size=12, color="dim", anchor="center", bold=True)
        return cv
    start = 0.0
    for c, v in items:
        frac = v / total
        sweep = 360.0 * frac
        col = store.CAT_COLOR.get(c, "#8E8E93")
        if frac >= 0.9995:
            cv.arc(cx, cy, r, 0, 359.9, color=col, width=ring)
        else:
            s = start + 0.75
            e = start + sweep - 0.75
            if e - s > 0.3:
                cv.arc(cx, cy, r, s, e, color=col, width=ring)
        start += sweep
    cv.label(cx, cy - 6, store.fmt_dur(total), size=12, color="text", anchor="center", bold=True)
    cv.label(cx, cy + 9, "total", size=10, color="faint", anchor="center")
    lx = 150
    right = w - 16
    y = 46
    for c, v in items:
        col = store.CAT_COLOR.get(c, "#8E8E93")
        pct = 100.0 * v / total
        ptxt = "<1%" if pct < 1 else "%d%%" % int(round(pct))
        ttxt = store.fmt_dur(v)
        cv.circle(lx + 4, y, 4, fill=col)
        room = right - 38 - d.tw(ttxt, 12) - 14 - (lx + 16)
        cv.label(lx + 16, y, d.fit(c, 12, max(40.0, room)), size=12, color="text")
        cv.label(right - 38, y, ttxt, size=12, color="dim", anchor="end")
        cv.label(right, y, ptxt, size=12, color="text", anchor="end", bold=True)
        y += 17
    return cv


def top_app_text(agg, room):
    shown = [(k, v) for k, v in agg["apps"].items() if k not in set(S["hidden"])]
    if not shown:
        return "\u2013"
    key = max(shown, key=lambda kv: kv[1])[0]
    return d.fit("%s \u00b7 %s" % (db.name_of(key), store.fmt_dur(agg["apps"][key])), 14, room, True)


def build_stats(w, dates, agg):
    half = (w - 10) / 2.0
    room = half - 36
    if R.rng == "day":
        first = "\u2013"
        if agg["first_epoch"]:
            first = store.fmt_clock(agg["first_epoch"], S["clock24"])
        cards = [("First activity", first),
                 ("Longest session", store.fmt_dur(agg["longest"])),
                 ("App switches", str(agg["switches"])),
                 ("Most used", top_app_text(agg, room))]
    else:
        busiest = "\u2013"
        if agg["busiest_day"]:
            busiest = d.fit("%s \u00b7 %s" % (store.short_date(agg["busiest_day"][0]),
                                              store.fmt_dur(agg["busiest_day"][1])), 14, room, True)
        t_str = store.today_str()
        elapsed = max(1, len([x for x in dates if x <= t_str]))
        avg = agg["total"] / agg["days_with_data"] if agg["days_with_data"] else 0.0
        cards = [("Busiest day", busiest),
                 ("Active days", "%d of %d" % (agg["days_with_data"], elapsed)),
                 ("Avg per day", store.fmt_dur(avg)),
                 ("Most used", top_app_text(agg, room))]
    nodes = []
    for title, value in cards:
        nodes.append(fenn.card([label_text(title), T(value, "body", None, True)], padding=12, gap=2))
    return d.grid(2, nodes)


def app_icon(key, name, size):
    """The app's own icon (PNG from its exe), or a letter tile in its category colour.
    Web apps and websites use the site's icon."""
    if key.startswith("web:"):
        return site_icon(key[4:], size)
    path = ICONS.icon(key)
    if path:
        return fenn.image(path=path, width=size, height=size)
    col = store.CAT_COLOR.get(db.cat_of(key), d.GREY)
    cv = d.Canvas(size, size)
    cv.rect(0, 0, size, size, fill=col, radius=size * 0.28)
    cv.label(size / 2.0, size / 2.0, d.letter(name), size=size * 0.5, color="#FFFFFF", anchor="center", bold=True)
    return cv.node()


SITE_COLORS = ["#0A84FF", "#30D158", "#FF9F0A", "#BF5AF2", "#FF375F", "#64D2FF", "#5E5CE6", "#FFD60A"]


def site_icon(site, size):
    """The site's icon from the browser's cache, or a coloured letter."""
    if site == sites.PRIVATE:
        return fenn.icon("eye-slash", size=size, color="dim")
    if site == sites.OTHER:
        return fenn.icon("browser", size=size, color="dim")
    path = SICONS.icon(site)
    if path:
        return fenn.image(path=path, width=size, height=size)
    col = SITE_COLORS[sum(ord(ch) for ch in site) % len(SITE_COLORS)]
    cv = d.Canvas(size, size)
    cv.circle(size / 2.0, size / 2.0, size / 2.0, fill=col)
    cv.label(size / 2.0, size / 2.0, d.letter(site), size=size * 0.55, color="#FFFFFF", anchor="center", bold=True)
    return cv.node()


ROW_PAD = 8
ICON = 30
SITES_SHOWN = 8


def row_width(w):
    return w - 2 * ROW_PAD - ICON - 10 - 4


def site_items(total, per):
    """[(site, seconds)] newest-biggest first, private folded into "Other pages"
    when hidden, and the browser's time on no site as "Other pages"."""
    per = dict(per or {})
    if not S["show_private"] and sites.PRIVATE in per:
        per[sites.OTHER] = per.get(sites.OTHER, 0.0) + per.pop(sites.PRIVATE)
    for site in [k for k in per if k in set(S["hidden_sites"])]:
        per[sites.OTHER] = per.get(sites.OTHER, 0.0) + per.pop(site)
    rest = total - sum(v for k, v in per.items() if k != sites.OTHER)
    if rest >= 60:
        per[sites.OTHER] = rest
    else:
        per.pop(sites.OTHER, None)
    items = [(k, v) for k, v in per.items() if v >= 1]
    items.sort(key=lambda kv: (kv[0] == sites.OTHER, -kv[1]))
    return items


def site_rows(w, key, total, per, prefix, limit=SITES_SHOWN):
    """Thin rows under a browser: icon, site, time and a slim bar. A click opens
    the site's page; the eye button hides it from this list."""
    out = []
    items = site_items(total, per)
    col = store.CAT_COLOR.get(db.cat_of(key), d.GREY)
    cw_ = row_width(w)
    for site, sec in items[:limit]:
        cv = d.Canvas(cw_, 22)
        ttxt = store.fmt_dur(sec)
        right = cw_
        if site != sites.OTHER:
            cv.glyph(right - 8, 8, "eye-slash", size=13, color="faint")
            cv.region(right - 20, 0, right + 2, 22, "hidepriv" if site == sites.PRIVATE else "hidesite:" + site)
            right -= 24
        cv.label(right, 8, ttxt, size=11.5, color="dim", anchor="end")
        name = sites.label(site)
        room = right - d.tw(ttxt, 11.5) - 12
        nm = d.fit(name, 12, room)
        cv.label(0, 8, nm, size=12, color="dim" if site.startswith("~") else "text")
        w_app = db.web_app_of(site)
        if w_app and room - d.tw(nm, 12) - 8 > d.tw("app", 10):
            cv.label(d.tw(nm, 12) + 8, 9, "app", size=10, color="faint")
        frac = sec / total if total > 0 else 0.0
        cv.rect(0, 17, right, 3, fill=d.STUB, radius=1.5)
        cv.rect(0, 17, max(3.0, right * min(1.0, frac)), 3, fill=d.alpha(col, 0.75), radius=1.5)
        if not site.startswith("~"):
            cv.regions.insert(0, (0, 0, right, 22, "app:web:" + (w_app or site)))
        cid = "%s%s|%s" % (prefix, key, site)
        canvases[cid] = cv
        out.append(fenn.row([fenn.spacer(14), site_icon(site, 16), cv.node(id=cid)], gap=5))
    if len(items) > limit:
        more = items[limit:]
        out.append(fenn.row([fenn.spacer(40), T("%d more sites \u00b7 %s" % (len(more), store.fmt_dur(sum(v for _, v in more))),
                                                "small", "faint")], gap=0))
    return out


def app_row(w, key, sec, maxv, per=None, prefix="row-", raw=None):
    """One app: icon, name, time and a bar; the whole text part opens the app.
    Browsers with websites get an arrow that opens their sites underneath."""
    cid = prefix + key
    cw_ = row_width(w)
    h = 34
    cv = d.Canvas(cw_, h)
    cat = db.cat_of(key)
    col = store.CAT_COLOR.get(cat, d.GREY)
    name = db.name_of(key)
    ttxt = store.fmt_dur(sec)
    right = cw_
    has_sites = bool(per)
    open_ = has_sites and key in R.expanded
    if has_sites:
        right -= 24
    cv.label(right, 10, ttxt, size=12.5, color="dim", anchor="end")
    room = right - d.tw(ttxt, 12.5) - 12
    nm = d.fit(name, 13, room, True)
    cv.label(0, 10, nm, size=13, color="text", bold=True)
    cat_room = room - d.tw(nm, 13, True) - 10
    if key.startswith("web:"):
        cat += " · web"
    if cat_room >= d.tw(cat, 10) + 4:
        cv.label(d.tw(nm, 13, True) + 10, 11, cat, size=10, color="faint")
    frac = (sec / maxv) if maxv > 0 else 0.0
    bw = right - 2
    cv.rect(0, 24, bw, 5, fill=d.STUB, radius=2.5)
    cv.rect(0, 24, max(5.0, bw * min(1.0, frac)), 5, fill=col, radius=2.5)
    cv.region(0, 0, cw_, h, "app:" + key)
    if has_sites:
        cx = cw_ - 10
        cv.circle(cx, 17, 11, fill=d.alpha(col, 0.22) if open_ else d.STUB)
        cv.glyph(cx, 17, "caret-up" if open_ else "caret-down", size=13, color="text")
        cv.region(cw_ - 28, 0, cw_, h, "expand:" + key)
    canvases[cid] = cv
    kids = [fenn.row([app_icon(key, name, ICON), cv.node(id=cid)], gap=10, align="center")]
    if open_:
        kids += site_rows(w, key, raw if raw else sec, per, prefix + "s-")
    return fenn.card(kids, padding=ROW_PAD, gap=6)


def sorted_apps(agg):
    return sorted(agg["apps"].items(), key=lambda kv: -kv[1])


def visible_apps(agg):
    """(apps shown in lists, hidden apps) - hidden ones still count in totals."""
    hidden = set(S["hidden"])
    apps = sorted_apps(agg)
    return [a for a in apps if a[0] not in hidden], [a for a in apps if a[0] in hidden]


def hidden_note(hidden):
    if not hidden:
        return None
    n = len(hidden)
    return T("%d hidden app%s \u00b7 %s" % (n, "" if n == 1 else "s", store.fmt_dur(sum(v for _, v in hidden))),
             "small", "faint")


def app_rows(w, apps, agg, limit):
    maxv = apps[0][1] if apps else 0.0
    return fenn.column([app_row(w, key, sec, maxv, agg["sites"].get(key), raw=agg["raw_apps"].get(key))
                        for key, sec in apps[:limit]], gap=6)


def view_overview(w):
    dates, label = store.period(R.rng, R.anchor, S["week_start"])
    agg = db.aggregate(dates)
    kids = [controls(label), build_hero(w, dates, agg).node()]
    if agg["total"] <= 0:
        kids.append(d.empty(w, "chart-bar", "No data yet",
                            "Screen Time counts the time you actively use apps while Fenn is running.",
                            app.dark).node())
        return kids
    kids.append(reg(build_chart(w, dates, agg), "chart"))
    kids.append(build_donut(w, agg).node())
    kids.append(build_stats(w, dates, agg))
    kids.append(reg(d.heading(w, "Most used apps", "See all", "nav:apps"), "h-apps"))
    apps, hidden = visible_apps(agg)
    kids.append(app_rows(w, apps, agg, 5))
    return kids


def view_apps(w):
    dates, label = store.period(R.rng, R.anchor, S["week_start"])
    agg = db.aggregate(dates)
    kids = [controls(label)]
    apps, hidden = visible_apps(agg)
    if not apps and not hidden:
        kids.append(d.empty(w, "chart-bar", "No data yet",
                            "Screen Time counts the time you actively use apps while Fenn is running.",
                            app.dark).node())
        return kids
    kids.append(app_rows(w, apps, agg, SHOWN))
    if len(apps) > SHOWN:
        kids.append(label_text("and %d more" % (len(apps) - SHOWN)))
    note = hidden_note(hidden)
    if note:
        kids.append(note)
    return kids


def view_app(w):
    key = R.app_key
    if not key:
        R.view = "apps"
        return view_apps(w)
    info = db.apps.get(key, {})
    name = db.name_of(key)
    cat = db.cat_of(key)
    col = store.CAT_COLOR.get(cat, "#8E8E93")
    kids = [fenn.button("back", label="Apps", icon="caret-left")]
    tw_ = w - 2 * 12 - 44 - 12 - 4
    hc = d.Canvas(tw_, 44)
    hc.label(0, 12, d.fit(name, 16, tw_, True), size=16, color="text", bold=True)
    web = key.startswith("web:")
    where = ("Website \u00b7 " + key[4:]) if web else (info.get("path") or key)
    hc.label(0, 33, d.fit("%s \u00b7 %s" % (cat, where), 11, tw_), size=11, color="dim")
    kids.append(fenn.card([fenn.row([app_icon(key, name, 44), hc.node()], gap=12, align="center")], padding=12))
    # last 14 days
    t = store.today()
    days = [store.to_str(t - datetime.timedelta(days=13 - i)) for i in range(14)]
    series = db.app_series(key, days)
    mins = [s / 60.0 for s in series]
    ymax = nice_max(max(max(mins), 15.0))
    h = 128
    cv = d.Canvas(w, h)
    d.panel(cv, 0, 0, w, h, app.dark)
    x0, x1, top, bot = 14, w - 42, 12, h - 24
    ph = draw_grid(cv, w, x0, x1, top, bot, ymax)
    bw = (x1 - x0) / 14.0
    barw = min(bw * 0.6, 22.0)
    for i, ds in enumerate(days):
        cx = x0 + bw * (i + 0.5)
        bx = cx - barw / 2.0
        v = min(mins[i], float(ymax))
        if v > 0:
            bh = max(2.0, ph * v / ymax)
            cv.rect(bx, bot - bh, barw, bh, fill=col, radius=min(3.0, barw / 2.0))
        else:
            cv.rect(bx, bot - 2, barw, 2, fill=d.STUB, radius=1)
        dt = store.to_date(ds)
        is_today = (i == 13)
        cv.label(cx, h - 10, str(dt.day) if dt else "", size=9,
                 color="text" if is_today else "faint", anchor="center", bold=is_today)
    kids.append(cv.node())
    # stats
    week_dates = store.period("week", t, S["week_start"])[0]
    all_days = sorted(db.days.keys())
    secs = [db.day_app_seconds(db.days[ds], key) for ds in all_days]
    with_data = [v for v in secs if v > 0]
    avg = (sum(with_data) / len(with_data)) if with_data else 0.0
    cards = [("Today", store.fmt_dur(db.app_seconds(key, [store.to_str(t)]))),
             ("This week", store.fmt_dur(db.app_seconds(key, week_dates))),
             ("Daily average", store.fmt_dur(avg))]
    nodes = [fenn.card([label_text(a), T(b, "body", None, True)], padding=12, gap=2) for a, b in cards]
    kids.append(d.grid(3, nodes))
    # controls
    kids.append(label_text("Category"))
    kids.append(reg(cat_pills(w, cat), "cats"))
    kids.append(label_text("Daily limit  (locked: it can only get stricter)" if locked() and not protected(key)
                           else "Daily limit"))
    if protected(key):
        kids.append(T("System apps, shells and Fenn can't get a limit: closing them could lock you out of "
                      "Windows.", "small", "dim"))
    else:
        cur = S["limits"].get(key)
        kids.append(fenn.chips(L("limit"), LIMIT_LABELS,
                               nearest_index(LIMIT_CHOICES, cur["min"] if cur else 0)))
        if cur:
            kids.append(label_text("Keep this limit"))
            kids.append(fenn.chips(L("limit_for"), ["Until I turn it off", "Today", "7 days", "30 days"],
                                   store.LIMIT_SPANS.index(cur.get("span", "always"))))
    if web:
        site = key[4:]
        kids.append(T("At the limit, Ask and Strict close the site's tab (Ctrl+W in the browser).",
                      "small", "faint"))
        kids.append(fenn.toggle("web_app", db.web_app_of(site) == site, "Show as its own app in the lists"))
        kids.append(fenn.toggle("hide_app", key in set(S["hidden"]), "Hide from lists (still counts in totals)"))
        kids.append(fenn.toggle("hide_site", site in set(S["hidden_sites"]), "Hide from the browser's website list"))
        return kids
    kids.append(fenn.toggle("hide_app", key in set(S["hidden"]), "Hide from lists (still counts in totals)"))
    kids.append(fenn.toggle(L("ignore_app"), key in set(S["ignored"]), "Don't count this app"))
    if info.get("path") and sites.browser_kind(info["path"]):
        dates, plabel = store.period(R.rng, R.anchor, S["week_start"])
        agg = db.aggregate(dates)
        per = agg["sites"].get(key)
        kids.append(section_title("Websites \u00b7 " + plabel))
        if per:
            kids.append(fenn.card(site_rows(w, key, agg["raw_apps"].get(key, 0.0), per, "d-", limit=30),
                                  padding=ROW_PAD, gap=6))
        elif not S["sites"]:
            kids.append(T("Website tracking is off (Settings).", "small", "dim"))
        else:
            kids.append(T("No websites recorded in this period yet.", "small", "dim"))
    if not protected(key):
        armed = R.forget_armed and time.monotonic() <= R.forget_armed
        kids.append(fenn.button("forget", label="Click again to delete its history" if armed
                                else "Delete this app's history", icon="warning" if armed else "trash"))
    return kids


def cat_pills(w, current):
    """The eight categories as coloured pills that wrap onto a second line."""
    pills, x, y, h = [], 0.0, 0.0, 28.0
    for c in store.CAT_NAMES:
        pw = d.tw(c, 12, True) + 34
        if x > 0 and x + pw > w:
            x, y = 0.0, y + h + 6
        pills.append((c, x, y, pw))
        x += pw + 6
    cv = d.Canvas(w, y + h)
    rim = d.glass(app.dark)[1]
    for c, px, py, pw in pills:
        col = store.CAT_COLOR[c]
        on = c == current
        cv.rect(px, py, pw, h, fill=d.alpha(col, 0.9 if on else 0.14), radius=h / 2.0,
                stroke=None if on else rim, width=None if on else 1)
        cv.circle(px + 13, py + h / 2.0, 4, fill="#FFFFFF" if on else col)
        cv.label(px + 23, py + h / 2.0, c, size=12, color="#FFFFFF" if on else "text", bold=on)
        cv.region(px, py, px + pw, py + h, "cat:" + c)
    return cv


def progress_color(p):
    if p < 0.8:
        return "green"
    if p < 1.0:
        return "orange"
    return "red"


def limit_span_text(lim):
    if not lim.get("until"):
        return "every day"
    if lim["until"] == R.cur_ds:
        return "today only"
    dt = store.to_date(lim["until"])
    return "until %d %s" % (dt.day, store.MONTHS[dt.month - 1]) if dt else ""


def limit_row(w, key, used, lim):
    limit_min = float(lim.get("min") or 0)
    h = 52
    cv = d.Canvas(w, h)
    d.panel(cv, 0, 0, w, h, app.dark, radius=12)
    st = db.day(R.cur_ds)["lstate"].get(key, {})
    eff = limit_min * 60 + st.get("extra", 0.0)
    p = used / eff if eff > 0 else 0.0
    col = {"green": d.GREEN, "orange": d.ORANGE, "red": d.RED}[progress_color(p)]
    right = w - 14
    ttxt = "%s / %s" % (store.fmt_dur(used) if limit_min >= 1 else "%d s" % used, limit_text(limit_min))
    if st.get("ignored"):
        ttxt += " \u00b7 ignored today"
    elif st.get("extra"):
        ttxt += " +%s" % store.fmt_dur(st["extra"])
    cv.label(right, 17, ttxt, size=12, color="dim", anchor="end")
    name = db.name_of(key)
    room = right - 14 - d.tw(ttxt, 12) - 12
    nm = d.fit(name, 13, room, True)
    cv.label(14, 17, nm, size=13, color="text", bold=True)
    span = limit_span_text(lim)
    if room - d.tw(nm, 13, True) - 8 > d.tw(span, 10.5):
        cv.label(14 + d.tw(nm, 13, True) + 8, 18, span, size=10.5, color="faint")
    bw = w - 28
    cv.rect(14, 33, bw, 6, fill="#8E8E9330", radius=3)
    cv.rect(14, 33, max(4.0, bw * min(1.0, p)), 6, fill=col, radius=3)
    cv.region(0, 0, w, h, "app:" + key)
    return cv


def view_limits(w):
    kids = []
    if R.alerts:
        lines = []
        for text in R.alerts[-3:]:
            lines.append(fenn.row([fenn.icon("warning", size=16, color="orange"),
                                   T(d.fit(text, 12, w - 80), "small")], gap=8))
        kids.append(fenn.card(lines, padding=12, gap=6))
    goal = S["goal_min"]
    total = db.day_total(R.cur_ds)
    inner = [section_title("Daily goal"),
             fenn.chips("goal", ["Off", "1 h", "2 h", "3 h", "4 h", "6 h", "8 h"],
                        nearest_index(GOAL_CHOICES, goal))]
    if goal > 0:
        p = total / (goal * 60.0)
        inner.append(fenn.progress(min(1.0, p), color=progress_color(p), width=int(w - 60)))
        inner.append(T("%s of %s today" % (store.fmt_dur(total), store.fmt_dur(goal * 60)), "small", "dim"))
    else:
        inner.append(T("Set a daily goal to see your progress here.", "small", "dim"))
    kids.append(fenn.card(inner, padding=14, gap=10))
    kids.append(mode_card(w))
    kids.append(lock_card(w))
    kids.append(section_title("App limits"))
    limits = S["limits"]
    if limits:
        today_apps = db.day(R.cur_ds)["apps"]
        keys = sorted(limits.keys(), key=lambda k: -today_apps.get(k, 0.0))
        today = db.day(R.cur_ds)
        rows = [reg(limit_row(w, k, limit_used(today, k), limits[k]), "lim-" + k) for k in keys
                if limit_of(k)]
        kids.append(fenn.column(rows, gap=6))
    else:
        kids.append(T("Open an app in Apps and set a daily limit.", "small", "dim"))
    return kids


MODE_TEXT = {
    "notify": "Screen Time opens in Fenn's notch to tell you. Nothing is closed.",
    "ask": "A Time Limit window: OK closes the app the normal way (it can still ask to save), or ignore the "
           "limit for one minute, 15 minutes or the rest of the day.",
    "strict": "The app closes and stays closed until midnight; opening it again closes it again. Anything "
              "still running 5 seconds after the normal close is force-closed.",
}
DISCLAIMER = ("Ask and Strict close apps, and Strict can force-close them: unsaved work or data can be lost. "
              "You use them at your own risk; the plugin comes with no warranty and its author isn't liable "
              "for any loss (see the README and LICENSE).")
STRICT_ACCEPT = "By turning on Strict you accept this."


def mode_card(w):
    mode = S["limit_mode"]
    inner = [section_title("When an app reaches its limit"),
             fenn.chips(L("lmode"), ["Notify", "Ask", "Strict"], ["notify", "ask", "strict"].index(mode)),
             text_block(MODE_TEXT[mode] if not (mode == "ask" and locked()) else
                        "A Time Limit window: OK closes the app the normal way (it can still ask to save). While "
                        "limits are locked there's no Ignore Limit.", w - 28)]
    if mode == "strict":
        inner.append(fenn.toggle(L("strict_save"), S["strict_save"],
                                 "Give me time to save first (30 s, then 15 s more once)"))
    if R.strict_pending:
        inner += [fenn.divider(),
                  fenn.row([fenn.icon("warning", size=18, color="orange", fill=True),
                            T("Turn on Strict?", "body", None, True)], gap=8),
                  text_block(MODE_TEXT["strict"] + " " + DISCLAIMER + " " + STRICT_ACCEPT, w - 28, "text"),
                  fenn.row([fenn.button("strict_yes", label="Turn on Strict", icon="warning", primary=True),
                            fenn.button("strict_no", label="Cancel")], gap=8)]
    elif mode != "notify":
        inner.append(text_block(DISCLAIMER, w - 28, "faint"))
    inner.append(fenn.button("limit_preview", label="Preview the window", icon="eye"))
    return fenn.card(inner, padding=14, gap=10)


def view_settings(w):
    kids = [section_title("Tracking"),
            label_text("Stop counting after no keyboard or mouse input for"),
            fenn.chips(L("idle"), ["1 min", "2 min", "5 min", "10 min", "15 min", "30 min"],
                       IDLE_CHOICES.index(S["idle_min"])),
            fenn.toggle(L("fullscreen"), S["fullscreen_active"], "Keep counting during fullscreen video or games"),
            fenn.toggle(L("pause"), S["paused"], "Pause tracking"),
            fenn.toggle(L("watching"), S["watching"], "Include apps you watch or listen to in another window"),
            text_block("On: a video or song playing in a window you can see (YouTube in a second window while "
                       "you chat) counts for that app too, and watching without touching the PC counts as "
                       "screen time. Players that are minimized or covered (Spotify in the tray) never count. "
                       "Off: only the window in front counts.", w),
            text_block("Tracks only while Fenn is running. Nothing leaves this PC; "
                       "window titles and keystrokes are never recorded.", w),
            fenn.divider(),
            section_title("Display"),
            label_text("Week starts on"),
            fenn.chips("week_start", ["Mon", "Sun"], 0 if S["week_start"] == 0 else 1),
            fenn.toggle("clock24", S["clock24"], "24-hour clock"),
            label_text("Time Limit window"),
            fenn.chips("popup_style", ["Glass", "Solid", "Acrylic (test)"], POPUP_STYLES.index(S["popup_style"])),
            label_text("Accent colour")]
    kids.append(reg(d.swatches(w, COLORS, S["color"], app.accent, app.dark), "swatches"))
    kids.append(fenn.text_input("hex%d" % R.hex_gen, accent().upper(), hint="#RRGGBB", width=120))
    kids += [fenn.divider(),
             section_title("Alerts"),
             fenn.toggle("alerts", S["alerts"], "Alert me when a limit or the daily goal is reached"),
             fenn.toggle("island", S["island"], "Show goal progress ring on Fenn's island"),
             fenn.divider(),
             section_title("Websites"),
             fenn.toggle(L("sites"), S["sites"], "Track websites in browsers"),
             fenn.toggle("show_private", S["show_private"], "Show private browsing in lists"),
             text_block("Only the site's name is kept (youtube.com), never the full address or the page. "
                        "Private and incognito windows count as \"Private browsing\" with no sites. "
                        "Site icons come from your browser's own cache on this PC.", w),
             label_text("Hidden websites")]
    hs = sorted(S["hidden_sites"])
    if hs:
        for site in hs:
            kids.append(fenn.row([fenn.button("unhidesite:" + site, icon="eye", tooltip="Show in website lists again"),
                                  T(d.fit(site, 12, w - 70), "small")], gap=8))
    else:
        kids.append(T("None. Use the eye button on a website in a browser's list.", "small", "dim"))
    kids += [fenn.divider(),
             section_title("Hidden apps")]
    hidden = sorted(S["hidden"])
    if hidden:
        for key in hidden:
            kids.append(fenn.row([fenn.button("unhide:" + key, icon="eye", tooltip="Show in lists again"),
                                  T(d.fit(db.name_of(key), 12, w - 70), "small")], gap=8))
    else:
        kids.append(T("No hidden apps. Hide one from its page in Apps; it still counts in your totals.",
                      "small", "dim"))
    kids += [fenn.divider(),
             section_title("Ignored apps")]
    ignored = sorted(k for k in S["ignored"] if k not in store.DEFAULT_IGNORED)
    if ignored:
        for key in ignored:
            shown = key
            if key in db.apps:
                shown = "%s (%s)" % (db.name_of(key), key)
            kids.append(fenn.row([fenn.button("unignore:" + key, icon="x", tooltip="Count this app again"),
                                  T(d.fit(shown, 12, w - 70), "small")], gap=8))
    else:
        kids.append(T("No apps are ignored.", "small", "dim"))
    kids.append(text_block("Ignore an app from its page in Apps. The lock screen, Start, search and "
                           "Fenn itself are never counted.", w))
    kids += [fenn.divider(),
             section_title("Data"),
             label_text("Keep history for"),
             fenn.chips("retention", ["90 days", "1 year", "Forever"],
                        RETENTION_CHOICES.index(S["retention_days"])
                        if S["retention_days"] in RETENTION_CHOICES else 1),
             fenn.button("export", label="Export CSV", icon="download-simple")]
    armed = R.armed_until and time.monotonic() <= R.armed_until
    if armed:
        pill = d.pill_button(260, "Click again to delete everything", "warning", d.RED, "wipe", app.dark)
    else:
        pill = d.pill_button(200, "Delete all data", "trash", d.RED, "wipe", app.dark)
    kids.append(reg(pill, "wipe-pill"))
    kids.append(T("%d days of data stored" % len(db.days), "small", "dim"))
    return kids


def build_content(w):
    if R.view == "apps":
        kids = view_apps(w)
    elif R.view == "app":
        kids = view_app(w)
    elif R.view == "limits":
        kids = view_limits(w)
    elif R.view == "settings":
        kids = view_settings(w)
    else:
        kids = view_overview(w)
    if R.notice and getattr(R, "notice_top", False):
        kids.insert(0, fenn.row([fenn.icon("lock", size=14, color="orange", fill=True),
                                 T(R.notice, "small", "orange")], gap=6))
    elif R.notice:
        kids.append(T(R.notice, "small", "dim"))
    return kids


def page_view():
    canvases.clear()
    w = cw()
    side = d.sidebar(SIDE_W, R.page_h, NAV_ITEMS, "apps" if R.view == "app" else R.view,
                     NAV_BOTTOM, app.dark)
    side_node = reg(side, "sidebar")
    kids = build_content(w)
    col = fenn.column(kids, gap=10, scroll=True, id=R.view)
    return fenn.row([side_node, col], gap=GAP, align="start")


def page_actions():
    paused = S["paused"]
    return [{"id": "toggle_pause",
             "icon": "play" if paused else "pause",
             "tooltip": "Resume tracking" if paused else "Pause tracking"}]


def tile_lead(total, size):
    goal = S["goal_min"]
    if goal > 0:
        p = min(1.0, total / (goal * 60.0))
        return fenn.ring(p, "", size=size, color="orange" if total >= goal * 60 else "accent")
    return fenn.icon("hourglass-medium", size=int(size * 0.66), color=d.ACCENT_HI, fill=True)


def tile_view():
    """Fits Fenn's tile sizes: small 44x44, wide 104x36, large 104x104 (sent in layout)."""
    total = db.day_total(R.cur_ds)
    size = R.tile_size
    tw_ = float(R.tile_w or 104)
    if S["paused"]:
        if size == "small":
            return fenn.column([fenn.icon("pause-circle", size=22, color="dim")], align="center", justify="center")
        return fenn.row([fenn.icon("pause-circle", size=22, color="dim"),
                         fenn.column([T("Paused", "body", None, True), T("Screen Time", "small", "dim")], gap=0)],
                        gap=6, align="center")
    big = store.fmt_compact(total)
    today_apps = [(k, v) for k, v in db.aggregate([R.cur_ds])["apps"].items() if k not in set(S["hidden"])]
    key = max(today_apps, key=lambda kv: kv[1])[0] if today_apps else None
    if size == "small":
        return fenn.column([tile_lead(total, 22), T(big, "small", None, True)], gap=2, align="center",
                           justify="center")
    if size == "large":
        day = db.day(R.cur_ds)
        cv = d.Canvas(tw_, 34)
        peak = max(max(day["hours"]), 60.0)
        bw = tw_ / 24.0
        cur = time.localtime().tm_hour
        for hr in range(24):
            v = day["hours"][hr]
            hh = max(1.5, 32.0 * v / peak) if v >= 1 else 1.5
            cv.rect(hr * bw + bw * 0.18, 34 - hh, bw * 0.64, hh,
                    fill=d.ACCENT if hr == cur else (d.alpha(d.ACCENT, 0.6) if v >= 1 else d.STUB), radius=1)
        sub = db.name_of(key) if key else "No activity yet"
        return fenn.column([fenn.row([tile_lead(total, 24), T(big, "title", None, True)], gap=6, align="center"),
                            cv.node(),
                            T(d.fit(sub, 11, tw_), "small", "dim")], gap=6, align="start", justify="center")
    lead_size = 26
    room = max(30.0, tw_ - lead_size - 6)
    sub = d.fit(db.name_of(key), 11, room) if key else "Today"
    return fenn.row([tile_lead(total, lead_size),
                     fenn.column([T(big, "body", None, True), T(sub, "small", "dim")], gap=0)],
                    gap=6, align="center")


def draw(force=False):
    now = time.monotonic()
    R.last_draw = now
    try:
        d.set_accent(accent())
    except Exception:
        log_err("accent")
    if force or now - R.last_tile >= 10.0:
        try:
            app.tile(tile_view())
            R.last_tile = now
        except Exception:
            log_err("tile")
    if app.page_open or not R.page_sent:
        try:
            app.page(page_view(), page_actions())
            R.page_sent = True
        except Exception:
            log_err("page")


# ------------------------------------------------------------------- events

def set_paused(value):
    S["paused"] = bool(value)
    db.save_settings()
    if S["paused"]:
        R.state = "paused"
        R.cur_key = None
        db.flush()


def do_export():
    try:
        db.flush()
        path, folder = db.export_csv()
        set_notice("Exported to Downloads.")
        try:
            app.open(folder)
        except Exception:
            log_err("open")
    except Exception:
        log_err("export")
        set_notice("Export failed.")


def wipe_click():
    now = time.monotonic()
    if R.armed_until and now <= R.armed_until:
        R.armed_until = 0.0
        db.wipe()
        db.day(R.cur_ds)
        R.last_key = None
        R.run = 0.0
        R.alerts = []
        set_notice("All data deleted.")
    else:
        R.armed_until = now + 5.0


def do_action(act):
    if act == "noop":
        return
    if act.startswith("nav:"):
        view = act[4:]
        R.view = view if view in VIEWS else "overview"
        R.notice = ""
    elif act.startswith("day:"):
        dt = store.to_date(act[4:])
        if dt is not None:
            R.rng = "day"
            R.anchor = min(dt, store.today())
            R.view = "overview"
    elif act.startswith("app:"):
        R.app_key = act[4:]
        R.view = "app"
        R.notice = ""
    elif act.startswith("color:"):
        name = act[6:]
        if name in [c[0] for c in COLORS]:
            S["color"] = name
            db.save_settings()
    elif act.startswith("expand:"):
        k = act[7:]
        if k in R.expanded:
            R.expanded.discard(k)
        else:
            R.expanded.add(k)
    elif act.startswith("hidesite:"):
        S["hidden_sites"] = sorted(set(S["hidden_sites"]) | set([act[9:]]))
        db.save_settings()
        set_notice("%s is hidden from browser lists. Show it again in Settings." % act[9:])
    elif act == "hidepriv":
        S["show_private"] = False
        db.save_settings()
        set_notice("Private browsing is now part of \"Other pages\". Turn it back on in Settings.")
    elif act.startswith("cat:") and R.app_key:
        if act[4:] in store.CAT_COLOR:
            db.set_category(R.app_key, act[4:])
    elif act.startswith("pad:"):
        pad_press(act[4:])
    elif act == "wipe":
        if locked():
            refuse()
        else:
            wipe_click()


def handle(eid, kind, value):
    if not eid:
        return
    if eid in canvases and isinstance(value, dict) and "x" in value and "y" in value:
        act = canvases[eid].hit(value["x"], value["y"])
        if act:
            do_action(act)
        return
    if "#" in eid:   # a lockable control: "<id>#<generation>"
        eid = eid.split("#", 1)[0]
    if eid == "pad" and isinstance(value, dict) and "key" in value:
        key = str(value.get("key"))
        pad_press({"Backspace": "back", "Delete": "back", "Escape": "cancel"}.get(key, key))
        return
    idx = value.get("index") if isinstance(value, dict) else None
    if locked() and loosens(eid, idx, value):
        refuse()
        return
    if eid.startswith("lock_"):
        lock_action(eid)
    elif eid == "toggle_pause":
        set_paused(not S["paused"])
    elif eid == "pause":
        set_paused(bool(value))
    elif eid == "range" and idx in (0, 1, 2):
        R.rng = RANGES[idx]
        R.anchor = store.today()
    elif eid == "prev":
        R.anchor = db.move(R.rng, R.anchor, -1, S["week_start"])
    elif eid == "next":
        R.anchor = db.move(R.rng, R.anchor, 1, S["week_start"])
    elif eid == "back":
        R.view = "apps"
    elif eid == "cat" and isinstance(idx, int) and 0 <= idx < len(store.CAT_NAMES) and R.app_key:
        db.set_category(R.app_key, store.CAT_NAMES[idx])
    elif eid == "limit" and isinstance(idx, int) and 0 <= idx < len(LIMIT_CHOICES) and R.app_key:
        minutes = LIMIT_CHOICES[idx]
        day = db.day(R.cur_ds)
        had = S["limits"].get(R.app_key)
        if minutes and not protected(R.app_key):
            old = had or {"span": "always", "until": None}
            S["limits"][R.app_key] = {"min": minutes, "span": old.get("span", "always"),
                                      "until": old.get("until")}
            if had is None:  # a new limit counts from now, not from what was already used today
                day["lstate"].pop(R.app_key, None)
                lstate(day, R.app_key)["base"] = db.day_app_seconds(day, R.app_key)
            else:
                st = lstate(day, R.app_key)
                st["warned"] = st["closed"] = False
        else:
            S["limits"].pop(R.app_key, None)
            day["lstate"].pop(R.app_key, None)
        clear_flag(R.app_key)
        db.mark(R.cur_ds)
        db.save_settings()
    elif eid == "limit_for" and isinstance(idx, int) and 0 <= idx < len(store.LIMIT_SPANS) and R.app_key:
        cur = S["limits"].get(R.app_key)
        if cur:
            span = store.LIMIT_SPANS[idx]
            cur["span"], cur["until"] = span, store.limit_until(span)
            db.save_settings()
    elif eid == "lmode" and isinstance(idx, int) and 0 <= idx <= 2:
        want = ["notify", "ask", "strict"][idx]
        if want == "strict" and not S["strict_ok"]:
            R.strict_pending = True
        else:
            S["limit_mode"] = want
            R.strict_pending = False
            db.save_settings()
    elif eid == "strict_yes":
        S["limit_mode"], S["strict_ok"] = "strict", True
        R.strict_pending = False
        db.save_settings()
    elif eid == "strict_no":
        R.strict_pending = False
    elif eid == "strict_save":
        S["strict_save"] = bool(value)
        db.save_settings()
    elif eid == "limit_preview":
        mode = S["limit_mode"]
        kind = "ask" if mode in ("notify", "ask") else ("save" if S["strict_save"] else "strict")
        show_popup(kind, None, 0, preview=True)
    elif eid == "hide_app" and R.app_key:
        cur = set(S["hidden"])
        if value:
            cur.add(R.app_key)
        else:
            cur.discard(R.app_key)
        S["hidden"] = sorted(cur)
        db.save_settings()
    elif eid == "web_app" and R.app_key and R.app_key.startswith("web:"):
        S["web_apps"][R.app_key[4:]] = bool(value)
        db.save_settings()
    elif eid == "hide_site" and R.app_key and R.app_key.startswith("web:"):
        cur = set(S["hidden_sites"])
        if value:
            cur.add(R.app_key[4:])
        else:
            cur.discard(R.app_key[4:])
        S["hidden_sites"] = sorted(cur)
        db.save_settings()
    elif eid.startswith("unhidesite:"):
        S["hidden_sites"] = sorted(set(S["hidden_sites"]) - set([eid[11:]]))
        db.save_settings()
    elif eid == "forget" and R.app_key and not R.app_key.startswith("web:"):
        if R.forget_armed and time.monotonic() <= R.forget_armed:
            k = R.app_key
            R.forget_armed = 0.0
            db.purge(set([k]))
            S["limits"].pop(k, None)
            S["hidden"] = [x for x in S["hidden"] if x != k]
            db.save_settings()
            R.view, R.app_key = "apps", None
            set_notice("Its history is deleted.")
        else:
            R.forget_armed = time.monotonic() + 5.0
    elif eid in ("sites", "show_private", "watching"):
        S[eid] = bool(value)
        db.save_settings()
    elif eid.startswith("unhide:"):
        cur = set(S["hidden"])
        cur.discard(eid[7:])
        S["hidden"] = sorted(cur)
        db.save_settings()
    elif eid == "ignore_app" and R.app_key:
        cur = set(S["ignored"])
        if value:
            cur.add(R.app_key)
        else:
            cur.discard(R.app_key)
        S["ignored"] = sorted(cur)
        S["ignored_user_edited"] = True
        db.save_settings()
    elif eid == "goal" and isinstance(idx, int) and 0 <= idx < len(GOAL_CHOICES):
        S["goal_min"] = GOAL_CHOICES[idx]
        clear_flag(store.GOAL_FLAG)
        db.save_settings()
    elif eid == "idle" and isinstance(idx, int) and 0 <= idx < len(IDLE_CHOICES):
        S["idle_min"] = IDLE_CHOICES[idx]
        db.save_settings()
    elif eid == "fullscreen":
        S["fullscreen_active"] = bool(value)
        db.save_settings()
    elif eid == "week_start" and idx in (0, 1):
        S["week_start"] = 0 if idx == 0 else 6
        db.save_settings()
    elif eid == "popup_style" and idx in (0, 1, 2):
        S["popup_style"] = POPUP_STYLES[idx]
        db.save_settings()
    elif eid == "clock24":
        S["clock24"] = bool(value)
        db.save_settings()
    elif eid == "alerts":
        S["alerts"] = bool(value)
        db.save_settings()
    elif eid == "island":
        S["island"] = bool(value)
        db.save_settings()
    elif eid == "retention" and isinstance(idx, int) and 0 <= idx < len(RETENTION_CHOICES):
        S["retention_days"] = RETENTION_CHOICES[idx]
        db.save_settings()
        db.prune()
    elif eid == "export":
        do_export()
    elif eid == "wipe":
        wipe_click()
    elif re.match(r"^hex\d*$", eid):
        if kind == "submit":
            col = hex6(value)
            if col:
                S["color"] = col
                db.save_settings()
                R.hex_gen += 1
    else:
        m = re.match(r"^unignore:(.+)$", eid)
        if m:
            cur = set(S["ignored"])
            cur.discard(m.group(1))
            S["ignored"] = sorted(cur)
            S["ignored_user_edited"] = True
            db.save_settings()
    update_badge()


@app.on_message("event")
def on_event(msg):
    try:
        handle(msg.get("id"), msg.get("kind"), msg.get("value"))
    except Exception:
        log_err("event")
    draw(True)


@app.on_message("hello")
def on_hello(msg):
    draw(True)


@app.on_message("theme")
def on_theme(msg):
    draw(True)


@app.on_message("layout")
def on_layout(msg):
    try:
        w = msg.get("width")
        h = msg.get("height")
        ok_w = isinstance(w, (int, float)) and not isinstance(w, bool) and w > 0
        ok_h = isinstance(h, (int, float)) and not isinstance(h, bool) and h > 0
        if msg.get("target") == "page":
            if ok_w and ok_h and (int(w), int(h)) != (R.page_w, R.page_h):
                app.log("page layout %dx%d" % (int(w), int(h)), "info")
            if ok_w:
                R.page_w = int(w)
            if ok_h:
                R.page_h = int(h)
        elif msg.get("target") == "tile":
            if msg.get("size") in ("small", "wide", "large"):
                R.tile_size = msg["size"]
            if ok_w:
                R.tile_w = int(w)
            if ok_h:
                R.tile_h = int(h)
    except Exception:
        log_err("layout")
    draw(True)


@app.on_message("page_open")
def on_page_open(msg):
    try:
        db.flush()
        R.glyph_until = 0.0
        update_badge()
    except Exception:
        log_err("page_open")
    draw(True)


@app.on_message("page_close")
def on_page_close(msg):
    R.armed_until = 0.0


@app.on_message("shutdown")
def on_shutdown(msg):
    HELPER.stop()
    POPUP.close()
    EVENTS.stop()
    MEDIA.stop()
    try:
        db.flush()
        db.save_settings()
        db.save_apps()
    except Exception:
        log_err("shutdown")


# ------------------------------------------------------------------- timers

def tick():
    try:
        sample()
    except Exception:
        log_err("sample")
    now = time.monotonic()
    try:
        if R.armed_until and now > R.armed_until:
            R.armed_until = 0.0
        if R.notice and now > R.notice_until:
            R.notice = ""
        if R.unlocked_until and now >= R.unlocked_until:   # the unlock ran out
            R.unlocked_until = 0.0
            R.lock_gen += 1
            draw(True)
        finish_kills()
        finish_tab_closes()
        watch_site_popup()
        POPUP.warm(bool(S["limits"]) and not S["paused"])  # a popup ready to show at once
        if now - R.last_flush >= 30.0:
            db.flush()
            R.last_flush = now
        update_badge()
    except Exception:
        log_err("tick")
    try:
        if now - R.last_draw >= (2.0 if app.page_open else 15.0):
            draw()
    except Exception:
        log_err("draw")


def scan_stamp():
    out = {}
    try:
        for name in os.listdir(HERE):
            if name.endswith((".py", ".ps1", ".cs", ".xaml")):
                try:
                    out[name] = os.path.getmtime(os.path.join(HERE, name))
                except OSError:
                    pass
    except OSError:
        pass
    return out


def reload_check():
    """Hot reload: when a .py file changed, ask Fenn to restart the plugin (at most every 25 s)."""
    try:
        cur = scan_stamp()
        if cur == R.stamp:
            return
        marker = os.path.join(app.data_dir, "reloaded")
        if os.path.exists(marker) and time.time() - os.path.getmtime(marker) < 25.0:
            return
        open(marker, "w").close()
        db.flush()
        db.save_settings()
        db.save_apps()
        POPUP.close()  # the new copy shows its own popups
        app.stop()
    except Exception:
        log_err("reload")


if FIRST_RUN:
    try:
        pk = winapi.parent_exe_key()
        if pk and pk not in SKIP_PARENTS and pk not in S["ignored"]:
            S["ignored"] = sorted(set(S["ignored"]) | set([pk]))
    except Exception:
        pass
    try:
        db.save_settings()
    except Exception:
        pass

def rekey_shared():
    """Apps stored under a shared exe name (chrome.exe for every Chromium
    browser) move to the key winapi.identify() now gives them, e.g. helium.exe."""
    moves = {}
    for key, info in list(db.apps.items()):
        if key in winapi.SHARED and info.get("path"):
            new, name = winapi.identify(info["path"], key)
            if new != key and new not in db.apps:
                moves[key] = (new, name)
    for old, (new, name) in moves.items():
        info = db.apps.pop(old)
        info["name"] = name
        db.apps[new] = info
        for ds, day in db.days.items():
            if old in day["apps"]:
                day["apps"][new] = day["apps"].pop(old)
                for h in day["happs"]:
                    if old in h:
                        h[new] = h.pop(old)
                db.mark(ds)
        if old in S["limits"]:
            S["limits"][new] = S["limits"].pop(old)
    if moves:
        db.save_apps()
        db.save_settings()
        db.flush()


try:
    rekey_shared()
    db.purge(store.DEFAULT_IGNORED | set([winapi.HIDDEN_KEY, winapi.SHELL_KEY]))
except Exception:
    log_err("rekey")
drop_expired_limits()
if S["limits"] and not S.get("limit_base"):
    # Limits from before limits counted from when they were set: count from now.
    _day = db.day(R.cur_ds)
    for _k in S["limits"]:
        _st = lstate(_day, _k)
        _st["base"] = db.day_app_seconds(_day, _k)
        _st["warned"] = _st["closed"] = False
    db.mark(R.cur_ds)
S["limit_base"] = True
db.save_settings()
db.day(R.cur_ds)
for _k, _info in list(db.apps.items()):
    if _info.get("aumid"):
        ICONS.request_app(_k, _info["aumid"])
    elif _info.get("path") and not _k.startswith("pwa:"):
        ICONS.request(_k, _info["path"])
R.stamp = scan_stamp()
app.every(1, tick)
app.every(0.25, fast_tick)
app.every(0.04, reask_tick)
app.every(2, reload_check)
memtrim.start(POPUP.showing_pids)  # idle helpers (shield, browser.ps1, media.ps1) give their memory back

if __name__ == "__main__":
    app.run()
