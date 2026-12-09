# -*- coding: utf-8 -*-
"""Screen Time - drawing helpers: text measuring, colours, Canvas, panels, sidebar.

No print(): STDOUT is Fenn's protocol channel.
Canvas wraps fenn.rect / circle / line / polygon / arc / label / glyph. Optional
arguments that are None are not passed on, so only the keywords actually used reach fenn.
"""
import fenn

ORANGE = "#FF9F0A"
GREEN = "#30D158"
RED = "#FF453A"
YELLOW = "#FFD60A"
GREY = "#8E8E93"
STUB = "#8E8E9340"

ACCENT = "#0A84FF"
ACCENT_HI = "#5AA9FF"
INK = "#FFFFFF"


# ------------------------------------------------------------------- colours

def _rgb(c):
    try:
        t = str(c).lstrip("#")
        if len(t) == 3:
            t = "".join(ch * 2 for ch in t)
        return int(t[0:2], 16), int(t[2:4], 16), int(t[4:6], 16)
    except Exception:
        return 128, 128, 128


def mix(a, b, t):
    """Blend colour a towards b by t (0..1). Hex only; returns #RRGGBB."""
    ra, ga, ba = _rgb(a)
    rb, gb, bb = _rgb(b)
    t = max(0.0, min(1.0, t))
    return "#%02X%02X%02X" % (int(round(ra + (rb - ra) * t)),
                              int(round(ga + (gb - ga) * t)),
                              int(round(ba + (bb - ba) * t)))


def alpha(c, a):
    """#RRGGBB + opacity 0..1 -> #RRGGBBAA"""
    r, g, b = _rgb(c)
    return "#%02X%02X%02X%02X" % (r, g, b, int(round(max(0.0, min(1.0, a)) * 255)))


def set_accent(color):
    """Set ACCENT, ACCENT_HI and INK (text colour that reads on top of the accent)."""
    global ACCENT, ACCENT_HI, INK
    r, g, b = _rgb(color)
    ACCENT = "#%02X%02X%02X" % (r, g, b)
    ACCENT_HI = mix(ACCENT, "#FFFFFF", 0.28)
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    INK = "#0B0B0F" if lum > 150 else "#FFFFFF"


def glass(dark):
    """-> (panel fill, rim colour)"""
    if dark:
        return "#FFFFFF14", "#FFFFFF24"
    return "#0000000B", "#0000001C"


# --------------------------------------------------------------- text sizing

def tw(text, size=12, bold=False):
    """Estimated rendered width of text in points (proportional UI font)."""
    total = 0.0
    for ch in str(text):
        o = ord(ch)
        if ch == " ":
            f = 0.28
        elif ch in "il.,:;'|!\u00b7":
            f = 0.27
        elif ch in "jtfIr()[]/\\-":
            f = 0.36
        elif ch in "mw":
            f = 0.82
        elif ch in "MW@%":
            f = 0.94
        elif ch.isdigit():
            f = 0.56
        elif ch.isupper():
            f = 0.66
        elif o >= 0x2E80:
            f = 1.0
        else:
            f = 0.52
        total += f
    total *= size
    if bold:
        total *= 1.07
    return total


def fit(text, size, room, bold=False):
    """Shorten text with an ellipsis so it fits into room (keeps ~8% slack)."""
    text = str(text)
    room = room * 0.92
    if tw(text, size, bold) <= room:
        return text
    n = len(text)
    while n > 1 and tw(text[:n] + "\u2026", size, bold) > room:
        n -= 1
    return text[:n].rstrip() + "\u2026"


def wrap(text, size, room, bold=False):
    """Greedy word wrap -> list of lines that fit into room (keeps ~8% slack)."""
    room = max(10.0, room * 0.92)
    lines = []
    cur = ""
    for word in str(text).split():
        while tw(word, size, bold) > room and len(word) > 1:
            n = len(word)
            while n > 1 and tw(word[:n], size, bold) > room:
                n -= 1
            if cur:
                lines.append(cur)
                cur = ""
            lines.append(word[:n])
            word = word[n:]
        trial = word if not cur else cur + " " + word
        if tw(trial, size, bold) <= room:
            cur = trial
        else:
            if cur:
                lines.append(cur)
            cur = word
    if cur:
        lines.append(cur)
    return lines


def letter(name):
    for ch in str(name):
        if ch.isalnum():
            return ch.upper()
    return "?"


# -------------------------------------------------------------------- canvas

def _kw(**kw):
    return dict((k, v) for k, v in kw.items() if v is not None)


class Canvas(object):
    """A list of fenn shapes plus click regions. Regions use the same point coordinates as the shapes."""

    def __init__(self, w, h):
        self.w = w
        self.h = h
        self.shapes = []
        self.regions = []

    def rect(self, x, y, w, h, fill=None, radius=None, stroke=None, width=None):
        self.shapes.append(fenn.rect(x, y, w, h, **_kw(fill=fill, radius=radius, stroke=stroke, width=width)))

    def circle(self, x, y, r, fill=None, stroke=None, width=None):
        self.shapes.append(fenn.circle(x, y, r, **_kw(fill=fill, stroke=stroke, width=width)))

    def line(self, points, color=None, width=None, closed=False):
        self.shapes.append(fenn.line(points, **_kw(color=color, width=width, closed=True if closed else None)))

    def polygon(self, points, fill=None):
        self.shapes.append(fenn.polygon(points, **_kw(fill=fill)))

    def arc(self, x, y, r, start, end, color=None, width=None):
        self.shapes.append(fenn.arc(x, y, r, start, end, **_kw(color=color, width=width)))

    def label(self, x, y, text, size=12, color="text", anchor="start", bold=False):
        self.shapes.append(fenn.label(x, y, text, **_kw(size=size, color=color, anchor=anchor,
                                                        bold=True if bold else None)))

    def glyph(self, x, y, icon, size=16, color="text", fill=None):
        self.shapes.append(fenn.glyph(x, y, icon, **_kw(size=size, color=color,
                                                        fill=True if fill else None)))

    def region(self, left, top, right, bottom, action):
        self.regions.append((left, top, right, bottom, action))

    def hit(self, x, y):
        """Action of the topmost region containing the point, else None."""
        try:
            x = float(x)
            y = float(y)
        except Exception:
            return None
        for (l, t, r, b, action) in reversed(self.regions):
            if l <= x <= r and t <= y <= b:
                return action
        return None

    def node(self, id=None, tooltip=None):
        return fenn.canvas(self.h, self.shapes, **_kw(width=self.w, id=id, tooltip=tooltip))


def dashed(cv, x0, x1, y, color, width=1, on=5, off=4):
    """Horizontal dashed line built from short segments."""
    x = x0
    while x < x1:
        cv.line([(x, y), (min(x + on, x1), y)], color=color, width=width)
        x += on + off


def panel(cv, x, y, w, h, dark, radius=14):
    fill, rim = glass(dark)
    cv.rect(x, y, w, h, fill=fill, radius=radius, stroke=rim, width=1)


# ------------------------------------------------------------------- widgets

def sidebar(w, h, items, active, bottom, dark):
    """Glass side panel. items / bottom: (view, label, icon). Regions are "nav:<view>"."""
    cv = Canvas(w, h)
    panel(cv, 0, 0, w, h, dark, radius=18)
    rows = [(it, 14 + i * 38) for i, it in enumerate(items)]
    if bottom is not None:
        rows.append((bottom, h - 14 - 34))
    for (view, label, icon), y in rows:
        on = (view == active)
        if on:
            cv.rect(8, y, w - 16, 34, fill=ACCENT, radius=10)
        col = INK if on else "text"
        cv.glyph(26, y + 17, icon, size=18, color=col, fill=on)
        cv.label(46, y + 17, label, size=13, color=col, bold=on)
        cv.region(8, y, w - 8, y + 34, "nav:" + view)
    return cv


def heading(w, title, link=None, action=None):
    """Section heading with an optional accent link on the right (e.g. "See all")."""
    cv = Canvas(w, 26)
    cv.label(4, 13, title, size=14, color="text", bold=True)
    if link:
        cv.label(w - 4, 13, link, size=12, color=ACCENT, anchor="end", bold=True)
        if action:
            cv.region(w - 20 - tw(link, 12, True), 0, w, 26, action)
    return cv


def empty(w, icon, title, text, dark, h=170):
    """Friendly empty state: icon, title and a wrapped explanation, no button."""
    cv = Canvas(w, h)
    panel(cv, 0, 0, w, h, dark)
    cv.glyph(w / 2.0, 42, icon, size=32, color="faint")
    cv.label(w / 2.0, 80, title, size=15, color="text", anchor="center", bold=True)
    y = 104
    for line in wrap(text, 12, w - 48):
        cv.label(w / 2.0, y, line, size=12, color="dim", anchor="center")
        y += 17
    return cv


def pill_button(w, label, icon, color, action, dark, h=34):
    """Coloured pill with an icon and a label; one region with the given action."""
    cv = Canvas(w, h)
    cv.rect(0, 0, w, h, fill=alpha(color, 0.16), radius=h / 2.0, stroke=alpha(color, 0.55), width=1)
    text = fit(label, 12, w - 52, True)
    total = 18 + 8 + tw(text, 12, True)
    x = (w - total) / 2.0
    cv.glyph(x + 9, h / 2.0, icon, size=16, color=color)
    cv.label(x + 26, h / 2.0, text, size=12, color=color, bold=True)
    cv.region(0, 0, w, h, action)
    return cv


def swatches(w, colors, selected, accent, dark):
    """Row of colour circles. colors: [(name, hex or None)]; None = Fenn's own accent. Regions "color:<name>".
    The selection ring sits fully inside the canvas (ring radius + stroke < first centre)."""
    cv = Canvas(w, 40)
    x = 18
    for name, hx in colors:
        if x > w - 18:
            break
        col = hx or accent
        if name == selected:
            cv.circle(x, 20, 14.5, stroke="text", width=2)
        cv.circle(x, 20, 11, fill=col)
        cv.region(x - 16, 0, x + 16, 40, "color:" + name)
        x += 34
    return cv


def grid(cols, children):
    """fenn.grid when the helper has it, otherwise rows of equal cards."""
    if hasattr(fenn, "grid"):
        return fenn.grid(cols, children)
    rows = []
    for i in range(0, len(children), cols):
        rows.append(fenn.row(children[i:i + cols], gap=10, align="start"))
    return fenn.column(rows, gap=10, align="start")
