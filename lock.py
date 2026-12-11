# -*- coding: utf-8 -*-
"""Screen Time - the passcode lock: limits can be loosened only after
unlocking, and that is possible once a day. No print(): STDOUT is Fenn's
protocol channel.

The passcode (4 digits) is never stored: only a salted PBKDF2 hash of it,
in the plugin's settings. Fenn has no hidden text field, so the passcode is
typed on a keypad drawn on a canvas (or with the keyboard's number keys) and
shown as dots, like on an iPhone."""

import hashlib
import hmac
import os
import time

import draw as d

LENGTH = 4
UNLOCK_MINUTES = 15
ROUNDS = 200000
# after this many wrong tries in a row, wait this long (seconds) before the next
WAITS = {5: 60, 6: 300, 7: 900}
WAIT_MAX = 3600   # 8 and more


def make(code):
    salt = os.urandom(16)
    return {"salt": salt.hex(), "hash": _hash(code, salt), "last": "", "fails": 0, "wait": 0.0}


def _hash(code, salt):
    return hashlib.pbkdf2_hmac("sha256", code.encode("utf-8"), salt, ROUNDS).hex()


def matches(lk, code):
    try:
        return hmac.compare_digest(_hash(code, bytes.fromhex(lk["salt"])), lk["hash"])
    except (KeyError, ValueError, TypeError):
        return False


def clean(raw):
    """The stored lock from settings.json, or None (no lock / damaged)."""
    if not isinstance(raw, dict):
        return None
    h, s = raw.get("hash"), raw.get("salt")
    if not (isinstance(h, str) and isinstance(s, str) and len(h) == 64 and len(s) == 32):
        return None
    try:
        bytes.fromhex(h), bytes.fromhex(s)
    except ValueError:
        return None
    fails = raw.get("fails")
    wait = raw.get("wait")
    return {"hash": h, "salt": s,
            "last": raw.get("last") if isinstance(raw.get("last"), str) else "",
            "fails": fails if isinstance(fails, int) and not isinstance(fails, bool) and fails >= 0 else 0,
            "wait": float(wait) if isinstance(wait, (int, float)) and not isinstance(wait, bool) else 0.0}


def wrong(lk):
    """Count a wrong passcode; from the 5th in a row on, the next try has to wait."""
    lk["fails"] = lk.get("fails", 0) + 1
    secs = WAITS.get(lk["fails"], WAIT_MAX if lk["fails"] > max(WAITS) else 0)
    lk["wait"] = time.time() + secs if secs else 0.0


def wait_left(lk):
    """Seconds before the passcode can be tried again (0: now)."""
    if not lk:
        return 0
    return max(0, int(round(lk.get("wait", 0.0) - time.time())))


def fmt_wait(secs):
    if secs >= 60:
        m = (secs + 59) // 60
        return "%d minute%s" % (m, "" if m == 1 else "s")
    return "%d second%s" % (secs, "" if secs == 1 else "s")


# ------------------------------------------------------------------ keypad

KEYS = ["1", "2", "3", "4", "5", "6", "7", "8", "9", "cancel", "0", "back"]


def keypad(w, title, digits, message, dark, error=False):
    """The passcode keypad: a title, LENGTH dots, a message line and 12 keys.
    Regions: "pad:<digit>", "pad:back", "pad:cancel"."""
    kw = min(w, 300)
    x0 = (w - kw) / 2.0
    key_h, gap = 52, 10
    top = 104
    h = top + 4 * key_h + 3 * gap + 6
    cv = d.Canvas(w, h)
    cv.label(w / 2.0, 18, title, size=15, color="text", anchor="center", bold=True)
    # dots
    for i in range(LENGTH):
        cx = w / 2.0 + (i - (LENGTH - 1) / 2.0) * 26
        if i < len(digits):
            cv.circle(cx, 50, 7, fill="text")
        else:
            cv.circle(cx, 50, 7, stroke="dim", width=1.5)
    if message:
        cv.label(w / 2.0, 80, message, size=12, color=d.RED if error else "dim", anchor="center")
    fill, rim = d.glass(dark)
    cw = (kw - 2 * gap) / 3.0
    for i, k in enumerate(KEYS):
        r, c = divmod(i, 3)
        x = x0 + c * (cw + gap)
        y = top + r * (key_h + gap)
        if k in ("cancel", "back"):
            label = "Cancel" if k == "cancel" else None
            if label:
                cv.label(x + cw / 2.0, y + key_h / 2.0, label, size=13, color="dim", anchor="center")
            else:
                cv.glyph(x + cw / 2.0, y + key_h / 2.0, "backspace", size=20, color="dim")
        else:
            cv.rect(x, y, cw, key_h, fill=fill, radius=key_h / 2.0, stroke=rim, width=1)
            cv.label(x + cw / 2.0, y + key_h / 2.0, k, size=20, color="text", anchor="center")
        cv.region(x, y, x + cw, y + key_h, "pad:" + k)
    return cv
