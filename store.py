# -*- coding: utf-8 -*-
"""Screen Time - settings, per-day data files, aggregation, CSV export.

No print(): STDOUT is Fenn's protocol channel. Everything read from disk is
validated, so old or damaged files never crash the plugin.
"""
import csv
import datetime
import os
import re
import time

CATEGORIES = [
    ("Creative", "#BF5AF2"),
    ("Productivity", "#0A84FF"),
    ("Browsing", "#64D2FF"),
    ("Communication", "#30D158"),
    ("Social", "#FFD60A"),
    ("Entertainment", "#FF375F"),
    ("Games", "#FF9F0A"),
    ("Development", "#5E5CE6"),
    ("Other", "#8E8E93"),
]
CAT_NAMES = [c[0] for c in CATEGORIES]
CAT_COLOR = dict(CATEGORIES)

# System parts, overlays and helpers: never counted, never listed. (The
# user's own ignore list is settings["ignored"]; these are always added.)
DEFAULT_IGNORED = {
    "lockapp.exe", "logonui.exe", "searchhost.exe", "searchapp.exe", "searchui.exe",
    "startmenuexperiencehost.exe", "shellexperiencehost.exe", "textinputhost.exe",
    "dwm.exe", "fenn.exe", "python.exe", "pythonw.exe", "applicationframehost.exe",
    "consent.exe", "credentialuihost.exe", "openwith.exe", "pickerhost.exe", "rundll32.exe",
    "sihost.exe", "taskhostw.exe", "ctfmon.exe",
    "screenclippinghost.exe", "snippingtool.exe",
    "nvidia overlay.exe", "nvidia share.exe", "nvcontainer.exe", "nvsphelper64.exe",
    "gamebar.exe", "gamebarftserver.exe", "gamebarpresencewriter.exe", "xboxgamebarwidgets.exe",
    "powertoys.quickaccess.exe", "powertoys.peek.ui.exe", "powertoys.powerlauncher.exe",
    "overwolf.exe", "msedgewebview2.exe",
}

# Websites that are apps in their own right: in the lists they get their own
# row ("web:youtube.com"), taken out of the browser's time so nothing counts
# twice. Subdomains count too (studio.youtube.com is YouTube).
WEB_APPS = {
    "youtube.com": ("YouTube", "Entertainment"), "youtu.be": ("YouTube", "Entertainment"),
    "netflix.com": ("Netflix", "Entertainment"), "twitch.tv": ("Twitch", "Entertainment"),
    "kick.com": ("Kick", "Entertainment"), "primevideo.com": ("Prime Video", "Entertainment"),
    "disneyplus.com": ("Disney+", "Entertainment"), "max.com": ("Max", "Entertainment"),
    "hbomax.com": ("Max", "Entertainment"), "open.spotify.com": ("Spotify", "Entertainment"),
    "soundcloud.com": ("SoundCloud", "Entertainment"), "9gag.com": ("9GAG", "Entertainment"),
    "instagram.com": ("Instagram", "Social"), "facebook.com": ("Facebook", "Social"),
    "x.com": ("X", "Social"), "twitter.com": ("X", "Social"), "tiktok.com": ("TikTok", "Social"),
    "reddit.com": ("Reddit", "Social"), "linkedin.com": ("LinkedIn", "Social"),
    "pinterest.com": ("Pinterest", "Social"), "snapchat.com": ("Snapchat", "Social"),
    "threads.net": ("Threads", "Social"), "threads.com": ("Threads", "Social"),
    "bsky.app": ("Bluesky", "Social"), "tumblr.com": ("Tumblr", "Social"),
    "web.whatsapp.com": ("WhatsApp", "Communication"), "messenger.com": ("Messenger", "Communication"),
    "discord.com": ("Discord", "Communication"), "web.telegram.org": ("Telegram", "Communication"),
    "mail.google.com": ("Gmail", "Communication"), "outlook.live.com": ("Outlook", "Communication"),
    "outlook.office.com": ("Outlook", "Communication"), "teams.microsoft.com": ("Teams", "Communication"),
    "chatgpt.com": ("ChatGPT", "Productivity"), "claude.ai": ("Claude", "Productivity"),
    "gemini.google.com": ("Gemini", "Productivity"), "docs.google.com": ("Google Docs", "Productivity"),
    "notion.so": ("Notion", "Productivity"), "figma.com": ("Figma", "Creative"),
    "canva.com": ("Canva", "Creative"), "github.com": ("GitHub", "Development"),
}


def known_web_app(site):
    """The WEB_APPS site this host belongs to ("studio.youtube.com" -> "youtube.com"), or None."""
    if not site or site.startswith("~"):
        return None
    if site in WEB_APPS:
        return site
    parts = site.split(".")
    for i in range(1, len(parts) - 1):
        cand = ".".join(parts[i:])
        if cand in WEB_APPS:
            return cand
    return None


DEFAULT_CATS = {}
for _cat, _keys in (
    ("Browsing", ["chrome.exe", "msedge.exe", "firefox.exe", "brave.exe", "opera.exe", "vivaldi.exe"]),
    ("Creative", ["afterfx.exe", "adobe premiere pro.exe", "photoshop.exe", "illustrator.exe",
                  "resolve.exe", "blender.exe", "obs64.exe"]),
    ("Development", ["code.exe", "devenv.exe", "pycharm64.exe", "idea64.exe",
                     "windowsterminal.exe", "cmd.exe", "powershell.exe"]),
    ("Communication", ["discord.exe", "telegram.exe", "whatsapp.exe", "slack.exe", "teams.exe",
                       "ms-teams.exe", "signal.exe", "zoom.exe"]),
    ("Entertainment", ["spotify.exe", "vlc.exe", "netflix.exe"]),
    ("Games", ["steam.exe", "epicgameslauncher.exe"]),
    ("Productivity", ["winword.exe", "excel.exe", "powerpnt.exe", "notepad.exe", "explorer.exe",
                      "onenote.exe", "outlook.exe"]),
):
    for _k in _keys:
        DEFAULT_CATS[_k] = _cat

WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]
MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_FULL = ["January", "February", "March", "April", "May", "June", "July", "August",
               "September", "October", "November", "December"]

LIMIT_SPANS = ("always", "today", "7", "30")


def limit_until(span):
    """Last day (inclusive) a new limit with this span applies, or None for always."""
    if span == "always":
        return None
    days = {"today": 0, "7": 6, "30": 29}[span]
    return to_str(today() + datetime.timedelta(days=days))


DAY_RE = re.compile(r"^day-(\d{4}-\d{2}-\d{2})\.json$")
GOAL_FLAG = "__goal__"


# ------------------------------------------------------------------ formats

def fmt_dur(sec):
    """2 h 05 m / 45 m / <1 m / 0 m"""
    if sec is None or sec <= 0:
        return "0 m"
    s = int(sec)
    if s >= 3600:
        return "%d h %02d m" % (s // 3600, (s % 3600) // 60)
    if s >= 60:
        return "%d m" % (s // 60)
    return "<1 m"


def fmt_short(sec):
    """Chart labels: 2h, 45m, 1.5h"""
    if sec is None or sec <= 0:
        return "0"
    s = int(round(sec))
    if s >= 3600:
        if s % 3600 == 0:
            return "%dh" % (s // 3600)
        return "%.1fh" % (s / 3600.0)
    return "%dm" % max(1, int(round(s / 60.0)))


def fmt_compact(sec):
    """Tiles: 2h 05m / 45m / <1m"""
    if sec is None or sec <= 0:
        return "0m"
    s = int(sec)
    if s >= 3600:
        return "%dh %02dm" % (s // 3600, (s % 3600) // 60)
    if s >= 60:
        return "%dm" % (s // 60)
    return "<1m"


def fmt_clock(epoch, clock24=True):
    lt = time.localtime(epoch)
    if clock24:
        return "%02d:%02d" % (lt.tm_hour, lt.tm_min)
    h = lt.tm_hour % 12
    if h == 0:
        h = 12
    return "%d:%02d %s" % (h, lt.tm_min, "AM" if lt.tm_hour < 12 else "PM")


# -------------------------------------------------------------------- dates

def to_str(dt):
    return "%04d-%02d-%02d" % (dt.year, dt.month, dt.day)


def to_date(s):
    try:
        y, m, dd = str(s).split("-")
        return datetime.date(int(y), int(m), int(dd))
    except Exception:
        return None


def today():
    lt = time.localtime()
    return datetime.date(lt.tm_year, lt.tm_mon, lt.tm_mday)


def today_str():
    return to_str(today())


def ds_of(ts):
    lt = time.localtime(ts)
    return "%04d-%02d-%02d" % (lt.tm_year, lt.tm_mon, lt.tm_mday)


def short_date(ds):
    dt = to_date(ds)
    if dt is None:
        return str(ds)
    return "%s %d %s" % (WEEKDAYS[dt.weekday()], dt.day, MONTHS[dt.month - 1])


def month_days(y, m):
    if m == 12:
        nxt = datetime.date(y + 1, 1, 1)
    else:
        nxt = datetime.date(y, m + 1, 1)
    return (nxt - datetime.date(y, m, 1)).days


def period(rng, anchor, week_start=0):
    """-> (list of date strings in the period, label). rng: day | week | month."""
    t = today()
    one = datetime.timedelta(days=1)
    if rng == "day":
        dates = [anchor]
        if anchor == t:
            label = "Today"
        elif anchor == t - one:
            label = "Yesterday"
        else:
            label = "%s %d %s" % (WEEKDAYS[anchor.weekday()], anchor.day, MONTHS[anchor.month - 1])
    elif rng == "week":
        start = anchor - datetime.timedelta(days=(anchor.weekday() - week_start) % 7)
        dates = [start + datetime.timedelta(days=i) for i in range(7)]
        a, b = dates[0], dates[-1]
        if a.month == b.month:
            label = "%d \u2013 %d %s" % (a.day, b.day, MONTHS[b.month - 1])
        else:
            label = "%d %s \u2013 %d %s" % (a.day, MONTHS[a.month - 1], b.day, MONTHS[b.month - 1])
    else:
        first = anchor.replace(day=1)
        n = month_days(first.year, first.month)
        dates = [first + datetime.timedelta(days=i) for i in range(n)]
        label = "%s %d" % (MONTHS_FULL[first.month - 1], first.year)
    return [to_str(x) for x in dates], label


def shift(rng, anchor, step, week_start=0):
    """Move the anchor by one day / week / month; never beyond the period that contains today."""
    if rng == "day":
        new = anchor + datetime.timedelta(days=step)
    elif rng == "week":
        new = anchor + datetime.timedelta(days=7 * step)
    else:
        m = anchor.month - 1 + step
        new = datetime.date(anchor.year + m // 12, m % 12 + 1, 1)
    t = today()
    first = to_date(period(rng, new, week_start)[0][0])
    if first is not None and first > t:
        new = t
    return new


# ----------------------------------------------------------------- cleaning

def _num(x, default=0.0):
    try:
        v = float(x)
    except Exception:
        return default
    if v != v or v in (float("inf"), float("-inf")):
        return default
    return v


def new_day(ds):
    return {"date": ds, "total": 0.0, "apps": {}, "hours": [0.0] * 24, "switches": 0,
            "first": None, "last": None, "longest": 0.0, "alerted": [],
            "happs": [{} for _ in range(24)],
            "sites": {},  # browser key -> {site: seconds}; sites are host names or "~private"
            "lstate": {},  # app key -> {"extra": s, "ignored", "warned", "closed"} for today's limit
            "hsites": [{} for _ in range(24)],  # per hour: {"browser key|site": seconds}
            # Apps watched or listened to in another visible window: "apps"/"sites" like
            # above (overlapping the app in front); "extra" is clock time with no app in
            # front counted (watching without touching the PC), per hour and app in "hextra".
            "watch": {"apps": {}, "sites": {}, "extra": 0.0, "hextra": [{} for _ in range(24)]}}


def clean_day(raw, ds):
    day = new_day(ds)
    if not isinstance(raw, dict):
        return day
    day["total"] = max(0.0, _num(raw.get("total")))
    apps = raw.get("apps")
    if isinstance(apps, dict):
        for k, v in apps.items():
            v = _num(v)
            if v > 0:
                day["apps"][str(k)] = v
    hours = raw.get("hours")
    if isinstance(hours, list):
        for i in range(min(24, len(hours))):
            day["hours"][i] = max(0.0, _num(hours[i]))
    day["switches"] = max(0, int(_num(raw.get("switches"))))
    for f in ("first", "last"):
        v = raw.get(f)
        day[f] = _num(v) if v else None
    day["longest"] = max(0.0, _num(raw.get("longest")))
    happs = raw.get("happs")
    if isinstance(happs, list):
        for i in range(min(24, len(happs))):
            if isinstance(happs[i], dict):
                for k, v in happs[i].items():
                    v = _num(v)
                    if v > 0:
                        day["happs"][i][str(k)] = v
    sites = raw.get("sites")
    if isinstance(sites, dict):
        for b, per in sites.items():
            if isinstance(per, dict):
                clean = dict((str(k), _num(v)) for k, v in per.items() if _num(v) > 0)
                if clean:
                    day["sites"][str(b)] = clean
    wt = raw.get("watch")
    if isinstance(wt, dict):
        w = day["watch"]
        if isinstance(wt.get("apps"), dict):
            w["apps"] = dict((str(k), _num(v)) for k, v in wt["apps"].items() if _num(v) > 0)
        if isinstance(wt.get("sites"), dict):
            for b, per in wt["sites"].items():
                if isinstance(per, dict):
                    w["sites"][str(b)] = dict((str(k), _num(v)) for k, v in per.items() if _num(v) > 0)
        w["extra"] = max(0.0, _num(wt.get("extra")))
        if isinstance(wt.get("hextra"), list):
            for i in range(min(24, len(wt["hextra"]))):
                if isinstance(wt["hextra"][i], dict):
                    w["hextra"][i] = dict((str(k), _num(v)) for k, v in wt["hextra"][i].items() if _num(v) > 0)
    hs = raw.get("hsites")
    if isinstance(hs, list):
        for i in range(min(24, len(hs))):
            if isinstance(hs[i], dict):
                for k, v in hs[i].items():
                    if _num(v) > 0 and "|" in str(k):
                        day["hsites"][i][str(k)] = _num(v)
    ls = raw.get("lstate")
    if isinstance(ls, dict):
        for k, v in ls.items():
            if isinstance(v, dict):
                day["lstate"][str(k)] = {"extra": max(0.0, _num(v.get("extra"))), "base": max(0.0, _num(v.get("base"))),
                                         "ignored": bool(v.get("ignored")), "warned": bool(v.get("warned")),
                                         "closed": bool(v.get("closed"))}
    al = raw.get("alerted")
    if isinstance(al, list):
        day["alerted"] = [str(x) for x in al]
    return day


def default_settings():
    return {
        "idle_min": 5,
        "fullscreen_active": True,
        "paused": False,
        "goal_min": 0,
        "week_start": 0,
        "clock24": True,
        "color": "fenn",
        "island": False,
        "alerts": True,
        "retention_days": 365,
        "limits": {},
        "ignored": [],  # the user's own; DEFAULT_IGNORED is always added
        "hidden": [],   # counted in totals, left out of app lists
        "hidden_sites": [],  # left out of browsers' website lists (their web-app row stays)
        "web_apps": {},      # site -> True/False: shown as its own app or not (else WEB_APPS decides)
        "sites": True,  # websites in browsers (host names only)
        "limit_base": False,     # limits count from when they were set (migration done)
        "watching": True,        # include apps watched or listened to in another visible window
        "limit_mode": "notify",  # notify | ask | strict: what happens when an app reaches its limit
        "strict_save": True,     # Strict: 30 s to save first, then once 15 s more
        "strict_ok": False,      # the user confirmed Strict's warning once
        "show_private": True,  # private windows as their own row (else folded into "Other pages")
        "popup_style": "glass",  # glass | solid | acrylic (test: Windows draws the blur): the limit window
        "lock": None,            # the passcode lock (lock.py): {"salt", "hash", "last", "fails", "wait"} or None
        "ignored_user_edited": False,
    }


def merge_settings(raw):
    s = default_settings()
    if not isinstance(raw, dict):
        return s
    for k in ("fullscreen_active", "paused", "clock24", "island", "alerts", "ignored_user_edited",
              "sites", "show_private", "strict_save", "strict_ok", "limit_base", "watching"):
        if isinstance(raw.get(k), bool):
            s[k] = raw[k]
    if raw.get("idle_min") in (1, 2, 5, 10, 15, 30):
        s["idle_min"] = raw["idle_min"]
    gm = raw.get("goal_min")
    if isinstance(gm, int) and not isinstance(gm, bool) and 0 <= gm <= 1440:
        s["goal_min"] = gm
    if raw.get("week_start") in (0, 6):
        s["week_start"] = raw["week_start"]
    if raw.get("popup_style") in ("glass", "solid", "acrylic"):
        s["popup_style"] = raw["popup_style"]
    import lock
    s["lock"] = lock.clean(raw.get("lock"))
    rd = raw.get("retention_days")
    if isinstance(rd, int) and not isinstance(rd, bool) and rd >= 0:
        s["retention_days"] = rd
    if isinstance(raw.get("color"), str) and raw["color"]:
        s["color"] = raw["color"]
    lim = raw.get("limits")
    if isinstance(lim, dict):
        for k, v in lim.items():
            if isinstance(v, dict):  # {"min": 60, "span": "always|today|7|30", "until": "YYYY-MM-DD" or None}
                m = _num(v.get("min"))  # minutes (a float: test builds offer a 3-second limit)
                until = v.get("until") if isinstance(v.get("until"), str) and to_date(v.get("until")) else None
                span = v.get("span") if v.get("span") in LIMIT_SPANS else ("always" if until is None else "today")
            else:  # 1.0 builds stored plain minutes
                m, until, span = int(_num(v)), None, "always"
            if m >= 1:  # a 3-second test limit (0.05) is dropped: the release can't show or change it
                s["limits"][str(k)] = {"min": m, "span": span, "until": until}
    if raw.get("limit_mode") in ("notify", "ask", "strict"):
        s["limit_mode"] = raw["limit_mode"]
    hs = raw.get("hidden_sites")
    if isinstance(hs, list):
        s["hidden_sites"] = sorted(set(str(x) for x in hs))
    wa = raw.get("web_apps")
    if isinstance(wa, dict):
        s["web_apps"] = dict((str(k), bool(v)) for k, v in wa.items() if isinstance(v, bool))
    hid = raw.get("hidden")
    if isinstance(hid, list):
        s["hidden"] = sorted(set(str(x) for x in hid))
    ign = raw.get("ignored")
    if isinstance(ign, list):
        s["ignored"] = sorted(set(str(x).lower() for x in ign) - DEFAULT_IGNORED)
    return s


# -------------------------------------------------------------------- store

class Store(object):
    def __init__(self, app):
        self.app = app
        self.settings = default_settings()
        self.apps = {}
        self.days = {}
        self.dirty = set()

    # ---- loading / saving
    def load(self):
        """Load everything. Returns True when no settings file existed yet (first run)."""
        raw = self.app.load("settings", None)
        first_run = not isinstance(raw, dict)
        merged = merge_settings(raw)
        self.settings.clear()
        self.settings.update(merged)
        self.apps = {}
        a = self.app.load("apps", {})
        if isinstance(a, dict):
            for k, v in a.items():
                if not isinstance(v, dict):
                    continue
                cat = v.get("cat")
                self.apps[str(k)] = {
                    "name": str(v.get("name") or "").split("\x00")[0].strip(),
                    "path": str(v.get("path") or ""),
                    "cat": cat if cat in CAT_COLOR else DEFAULT_CATS.get(str(k), "Other"),
                    "first": _num(v.get("first"), 0.0),
                }
        self.days = {}
        try:
            names = os.listdir(self.app.data_dir)
        except OSError:
            names = []
        for name in names:
            m = DAY_RE.match(name)
            if not m:
                continue
            ds = m.group(1)
            if to_date(ds) is None:
                continue
            try:
                raw_day = self.app.load("day-" + ds, None)
            except Exception:
                raw_day = None
            if isinstance(raw_day, dict):
                self.days[ds] = clean_day(raw_day, ds)
        self.prune()
        return first_run

    def save_settings(self):
        self.app.save("settings", self.settings)

    def save_apps(self):
        self.app.save("apps", self.apps)

    def save_day(self, ds):
        day = self.days.get(ds)
        if day is None:
            return
        out = {
            "date": ds,
            "total": round(day["total"], 2),
            "apps": dict((k, round(v, 2)) for k, v in day["apps"].items()),
            "hours": [round(h, 2) for h in day["hours"]],
            "switches": int(day["switches"]),
            "first": day["first"],
            "last": day["last"],
            "longest": round(day["longest"], 2),
            "alerted": list(day["alerted"]),
            "happs": [dict((k, round(v, 1)) for k, v in h.items() if v >= 0.05) for h in day["happs"]],
            "sites": dict((b, dict((k, round(v, 1)) for k, v in per.items() if v >= 0.05))
                          for b, per in day["sites"].items()),
            "lstate": day["lstate"],
            "hsites": [dict((k, round(v, 1)) for k, v in h.items() if v >= 0.05) for h in day["hsites"]],
            "watch": {"apps": dict((k, round(v, 1)) for k, v in day["watch"]["apps"].items()),
                      "sites": dict((b, dict((k, round(v, 1)) for k, v in per.items()))
                                    for b, per in day["watch"]["sites"].items()),
                      "extra": round(day["watch"]["extra"], 1),
                      "hextra": [dict((k, round(v, 1)) for k, v in h.items()) for h in day["watch"]["hextra"]]},
        }
        self.app.save("day-" + ds, out)

    def flush(self):
        """Write every changed day file."""
        for ds in sorted(self.dirty):
            self.save_day(ds)
        self.dirty.clear()

    def day(self, ds):
        day = self.days.get(ds)
        if day is None:
            day = new_day(ds)
            self.days[ds] = day
        return day

    def mark(self, ds):
        self.dirty.add(ds)

    def watching(self):
        return bool(self.settings.get("watching"))

    def day_total(self, ds):
        day = self.days.get(ds)
        if not day:
            return 0.0
        return day["total"] + (day["watch"]["extra"] if self.watching() else 0.0)

    def purge(self, keys):
        """Removes these apps from every stored day and from apps.json (used
        for system apps that older versions counted). Returns True if any."""
        found = False
        for ds, day in self.days.items():
            for k in [k for k in day["apps"] if k in keys]:
                sec = day["apps"].pop(k)
                day["sites"].pop(k, None)
                day["watch"]["apps"].pop(k, None)
                day["watch"]["sites"].pop(k, None)
                day["total"] = max(0.0, day["total"] - sec)
                left = sec
                for i in range(24):
                    v = day["happs"][i].pop(k, 0.0)
                    if v:
                        day["hours"][i] = max(0.0, day["hours"][i] - v)
                        left -= v
                while left > 0.5 and max(day["hours"]) > 0:  # old days without per-hour apps
                    i = day["hours"].index(max(day["hours"]))
                    cut = min(left, day["hours"][i])
                    day["hours"][i] -= cut
                    left -= cut
                self.dirty.add(ds)
                found = True
        for k in [k for k in self.apps if k in keys]:
            self.apps.pop(k)
            found = True
        if found:
            self.save_apps()
            self.flush()
        return found

    def prune(self):
        """Delete day files older than the retention setting (0 = keep forever)."""
        keep = self.settings.get("retention_days", 365)
        if not keep:
            return
        cutoff = today() - datetime.timedelta(days=keep)
        for ds in list(self.days.keys()):
            dt = to_date(ds)
            if dt is not None and dt < cutoff:
                self._remove_day_file(ds)
                self.days.pop(ds, None)
                self.dirty.discard(ds)

    def _remove_day_file(self, ds):
        try:
            os.remove(os.path.join(self.app.data_dir, "day-%s.json" % ds))
        except OSError:
            pass

    def wipe(self):
        """Delete all day files and apps.json. Settings stay."""
        try:
            names = os.listdir(self.app.data_dir)
        except OSError:
            names = []
        for name in names:
            if DAY_RE.match(name) or name == "apps.json":
                try:
                    os.remove(os.path.join(self.app.data_dir, name))
                except OSError:
                    pass
        self.days.clear()
        self.apps.clear()
        self.dirty.clear()

    # ---- apps
    def name_of(self, key):
        info = self.apps.get(key)
        if info and info.get("name"):
            return info["name"]
        if key.startswith("web:"):
            site = key[4:]
            return WEB_APPS[site][0] if site in WEB_APPS else site
        if not key or key == "unknown":
            return "Unknown app"
        stem = key[:-4] if key.endswith(".exe") else key
        return stem[:1].upper() + stem[1:] if stem else "Unknown app"

    def cat_of(self, key):
        info = self.apps.get(key)
        if info and info.get("cat") in CAT_COLOR:
            return info["cat"]
        if key.startswith("web:"):
            site = key[4:]
            return WEB_APPS[site][1] if site in WEB_APPS else "Browsing"
        return DEFAULT_CATS.get(key, "Other")

    def add_app(self, key, name, path, now):
        cat = DEFAULT_CATS.get(key, "Other")
        if key.startswith("pwa:"):  # installed web apps: Instagram is Social wherever it runs
            by_name = dict((n.lower(), c) for n, c in WEB_APPS.values())
            cat = by_name.get((name or "").lower(), "Other")
        self.apps[key] = {"name": name, "path": path or "", "cat": cat, "first": now}
        self.save_apps()

    def set_category(self, key, cat):
        if cat not in CAT_COLOR:
            return
        info = self.apps.get(key)
        if info is None:
            info = {"name": self.name_of(key), "path": "", "cat": cat, "first": time.time()}
            self.apps[key] = info
        info["cat"] = cat
        self.save_apps()

    # ---- queries
    def earliest(self):
        best = None
        for ds, day in self.days.items():
            if day["total"] > 0 and (best is None or ds < best):
                best = ds
        return best

    def move(self, rng, anchor, step, week_start=0):
        """Shift the anchor; going back stops at the period holding the oldest data."""
        new = shift(rng, anchor, step, week_start)
        if step < 0:
            first = self.earliest()
            if first is None:
                return anchor
            if period(rng, new, week_start)[0][-1] < first:
                return anchor
        return new

    def top_app(self, ds):
        day = self.days.get(ds)
        if not day or not day["apps"]:
            return None
        key = max(day["apps"].items(), key=lambda kv: kv[1])[0]
        return key

    def app_seconds(self, key, dates):
        tot = 0.0
        for ds in dates:
            day = self.days.get(ds)
            if day:
                tot += self.day_app_seconds(day, key)
        return tot

    def app_series(self, key, dates):
        out = []
        for ds in dates:
            day = self.days.get(ds)
            out.append(self.day_app_seconds(day, key) if day else 0.0)
        return out

    def web_app_of(self, site):
        """The site a website counts as an app under ("web:" + it), or None."""
        if not site or site.startswith("~"):
            return None
        base = known_web_app(site)
        cand = base or site
        ov = self.settings.get("web_apps", {}).get(cand)
        if ov is True:
            return cand
        if ov is False:
            return None
        return base

    def day_apps(self, day, part=None):
        """The day's time per app, with web apps as their own apps and their
        time taken out of the browsers they ran in. part: the day (default)
        or day["watch"]."""
        part = part or day
        out = dict(part["apps"])
        for b, per in part["sites"].items():
            for site, v in per.items():
                w = self.web_app_of(site)
                if w:
                    out["web:" + w] = out.get("web:" + w, 0.0) + v
                    out[b] = out.get(b, 0.0) - v
        return dict((k, v) for k, v in out.items() if v >= 0.5)

    def day_app_seconds(self, day, key):
        """Seconds for an app on a day, as the lists show it. "web:<site>" works
        for any site: a web app, or a plain website (its page and limit)."""
        if not key.startswith("web:"):
            return self.day_apps(day).get(key, 0.0)
        w = key[4:]
        return sum(v for per in day["sites"].values() for site, v in per.items()
                   if (self.web_app_of(site) or site) == w)

    def aggregate(self, dates):
        total = 0.0
        apps = {}
        cats = {}
        hours = [0.0] * 24
        hour_cats = [{} for _ in range(24)]
        sites = {}
        raw_apps = {}  # browsers with their web apps' time still in
        watched = 0.0  # seconds of apps watched in another window (switch on)
        watch_on = self.watching()
        per_day = []
        days_with = 0
        switches = 0
        longest = 0.0
        first_epoch = None
        first_min = None
        busiest = None
        for ds in dates:
            day = self.days.get(ds)
            extra = day["watch"]["extra"] if (day is not None and watch_on) else 0.0
            if day is None or day["total"] + extra <= 0:
                per_day.append((ds, 0.0, {}))
                continue
            days_with += 1
            t = day["total"] + extra
            total += t
            dcats = {}
            for b, per in day["sites"].items():
                into = sites.setdefault(b, {})
                for k, v in per.items():
                    into[k] = into.get(k, 0.0) + v
            for k, v in day["apps"].items():
                raw_apps[k] = raw_apps.get(k, 0.0) + v
            for k, v in self.day_apps(day).items():
                apps[k] = apps.get(k, 0.0) + v
                c = self.cat_of(k)
                dcats[c] = dcats.get(c, 0.0) + v
                cats[c] = cats.get(c, 0.0) + v
            if watch_on:
                wpart = day["watch"]
                for b, per in wpart["sites"].items():
                    into = sites.setdefault(b, {})
                    for k, v in per.items():
                        into[k] = into.get(k, 0.0) + v
                for k, v in wpart["apps"].items():
                    raw_apps[k] = raw_apps.get(k, 0.0) + v
                for k, v in self.day_apps(day, wpart).items():
                    apps[k] = apps.get(k, 0.0) + v
                    watched += v
                    c = self.cat_of(k)
                    dcats[c] = dcats.get(c, 0.0) + v
                    cats[c] = cats.get(c, 0.0) + v
                for i in range(24):
                    for k, v in wpart["hextra"][i].items():
                        hours[i] += v
                        c = self.cat_of(k)
                        hour_cats[i][c] = hour_cats[i].get(c, 0.0) + v
            for i in range(24):
                hours[i] += day["hours"][i]
                known = 0.0
                for k, v in day["happs"][i].items():
                    c = self.cat_of(k)
                    hour_cats[i][c] = hour_cats[i].get(c, 0.0) + v
                    known += v
                if day["hours"][i] - known > 1.0:  # days saved before per-hour apps existed
                    hour_cats[i]["Other"] = hour_cats[i].get("Other", 0.0) + day["hours"][i] - known
                for bk, v in day["hsites"][i].items():  # web-app minutes move to the web app's category
                    b, _, site = bk.partition("|")
                    w = self.web_app_of(site)
                    if w:
                        cb, cw = self.cat_of(b), self.cat_of("web:" + w)
                        if cb != cw:
                            hour_cats[i][cb] = max(0.0, hour_cats[i].get(cb, 0.0) - v)
                            hour_cats[i][cw] = hour_cats[i].get(cw, 0.0) + v
            per_day.append((ds, t, dcats))
            switches += day["switches"]
            if day["longest"] > longest:
                longest = day["longest"]
            fe = day["first"]
            if fe:
                lt = time.localtime(fe)
                mins = lt.tm_hour * 60 + lt.tm_min
                if first_min is None or mins < first_min:
                    first_min = mins
                if first_epoch is None or fe < first_epoch:
                    first_epoch = fe
            if busiest is None or t > busiest[1]:
                busiest = (ds, t)
        return {
            "total": total,
            "apps": apps,
            "cats": cats,
            "hours": hours,
            "hour_cats": hour_cats,
            "sites": sites,
            "raw_apps": raw_apps,
            "watched": watched,
            "per_day": per_day,
            "days_with_data": days_with,
            "switches": switches,
            "longest": longest,
            "first_min_time_of_day": first_min,
            "first_epoch": first_epoch,
            "busiest_day": busiest,
        }

    def compare(self, rng, anchor, dates, agg, week_start=0):
        """-> (text, direction) with direction "up" | "down" | None. Empty text hides the line."""
        if rng == "day":
            base = []
            d0 = to_date(dates[0])
            for i in range(1, 8):
                day = self.days.get(to_str(d0 - datetime.timedelta(days=i)))
                if day and day["total"] > 0:
                    base.append(day["total"])
            if not base or agg["total"] <= 0:
                return "", None
            avg = sum(base) / len(base)
            diff = (agg["total"] - avg) / avg
            if abs(diff) < 0.03:
                return "", None
            pct = int(round(abs(diff) * 100))
            if diff > 0:
                return "%d%% more than usual" % pct, "up"
            return "%d%% less than usual" % pct, "down"
        if agg["days_with_data"] <= 0:
            return "", None
        cur = agg["total"] / agg["days_with_data"]
        prev_anchor = shift(rng, anchor, -1, week_start)
        if prev_anchor == anchor:
            return "", None
        pagg = self.aggregate(period(rng, prev_anchor, week_start)[0])
        if pagg["days_with_data"] <= 0:
            return "", None
        pavg = pagg["total"] / pagg["days_with_data"]
        if pavg <= 0:
            return "", None
        diff = (cur - pavg) / pavg
        if abs(diff) < 0.03:
            return "About the same as last %s" % ("week" if rng == "week" else "month"), None
        pct = int(round(abs(diff) * 100))
        unit = "week" if rng == "week" else "month"
        if diff > 0:
            return "%d%% more than last %s" % (pct, unit), "up"
        return "%d%% less than last %s" % (pct, unit), "down"

    # ---- export
    def export_csv(self):
        """Write all stored days to <Downloads>/ScreenTime-export-YYYYMMDD.csv. Returns (path, folder)."""
        folder = os.path.join(os.path.expanduser("~"), "Downloads")
        os.makedirs(folder, exist_ok=True)
        t = today()
        path = os.path.join(folder, "ScreenTime-export-%04d%02d%02d.csv" % (t.year, t.month, t.day))
        with open(path, "w", newline="", encoding="utf-8-sig") as f:
            w = csv.writer(f)
            w.writerow(["date", "app", "exe", "category", "website", "seconds"])
            for ds in sorted(self.days.keys()):
                day = self.days[ds]
                for k, v in sorted(day["apps"].items(), key=lambda kv: -kv[1]):
                    if v < 0.5:
                        continue
                    w.writerow([ds, self.name_of(k), k, self.cat_of(k), "", int(round(v))])
                    for site, sv in sorted(day["sites"].get(k, {}).items(), key=lambda kv: -kv[1]):
                        if sv >= 0.5:
                            w.writerow([ds, self.name_of(k), k, self.cat_of(k),
                                        "Private browsing" if site == "~private" else site, int(round(sv))])
        return path, folder
