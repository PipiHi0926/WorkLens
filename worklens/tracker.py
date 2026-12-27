"""Background sampler: which window is in use, once a second.

It reads the foreground window, its title and (for browsers) the site. It never records
keystrokes, screenshots, the clipboard or file contents.
"""
import logging
import os
import threading
import time
from datetime import datetime

from . import winapi
from .store import parse_hm, rule_matches

log = logging.getLogger("worklens")
AWAY = {"lockapp.exe", "logonui.exe"}
EXCLUDED = "（已排除）"
FLUSH = 5      # seconds between writes of the running session
MAX_GAP = 5    # a longer silence between samples means the PC slept


class Tracker(threading.Thread):
    def __init__(self, store, clock=time.time):
        super().__init__(daemon=True, name="tracker")
        self.store, self.clock = store, clock
        self.stop_event = threading.Event()
        self.lock = threading.RLock()
        self.cur = None            # {"id", "key", "start", "end"}
        self.last_sample = 0
        self.flushed = 0
        self.known = set()
        self.reader = None
        self.now_label = ""
        self.state = "active"
        saved = store.get("pause") or {}
        self.pause_until = saved.get("until")   # None = running, 0 = until resumed

    # ---------- pause ----------

    def pause(self, minutes):
        with self.lock:
            self.pause_until = self.clock() + minutes * 60 if minutes else 0
            self.store.put("pause", {"until": self.pause_until})

    def resume(self):
        with self.lock:
            self.pause_until = None
            self.store.put("pause", {"until": None})

    def paused(self):
        if self.pause_until and self.clock() >= self.pause_until:
            self.resume()
        return self.pause_until is not None

    # ---------- sampling ----------

    def off_hours(self, now):
        p = self.store.settings["privacy"]
        if not p["worktime_only"]:
            return False
        dt = datetime.fromtimestamp(now)
        minute, start, end = dt.hour * 60 + dt.minute, parse_hm(p["work_start"]), parse_hm(p["work_end"])
        if start <= end:
            return dt.weekday() not in p["work_days"] or not start <= minute < end
        # A night shift belongs to the day it started on.
        if minute >= start:
            return dt.weekday() not in p["work_days"]
        return minute >= end or (dt.weekday() - 1) % 7 not in p["work_days"]

    def describe(self, fg):
        """(app, domain, url, title) after the privacy settings are applied."""
        hwnd, path, title = fg
        app = os.path.basename(path) or "未知程式"
        domain = url = ""
        if app.lower() in winapi.BROWSERS and self.reader:
            domain, url = self.reader.read(hwnd, title)
        if app not in self.known:
            self.known.add(app)
            name = winapi.file_description(path) or os.path.splitext(app)[0]
            try:
                icon = winapi.icon_data_uri(path)
            except Exception:
                log.exception("icon")
                icon = ""
            self.store.remember_app(app, name, icon)
        p = self.store.settings["privacy"]
        name = self.store.app_name(app)
        for pattern in p["exclude"]:
            if any(rule_matches(m, pattern, app, name, domain, url, "") for m in ("app", "site")):
                return EXCLUDED, "", "", ""
        return app, domain, url if p["url"] == "path" else "", title if p["titles"] else ""

    def sample(self, now, fg, idle):
        """Record one observation. Separate from run() so it can be tested."""
        with self.lock:
            if self.cur and now - self.last_sample > MAX_GAP:
                self.close(self.last_sample)
            self.last_sample = now
            if self.paused():
                return self.advance(now, ("paused", "", "", "", ""))
            if self.off_hours(now):
                self.state, self.now_label = "off", ""
                return self.close(now)
            if fg is None or os.path.basename(fg[1]).lower() in AWAY:
                return self.advance(now, ("idle", "", "", "", ""))
            what = self.describe(fg)
            limit = self.store.settings["general"]["idle_minutes"] * 60
            if idle >= limit and not self.store.keeps_active(self.store.classify(*what)):
                self.advance(now, ("idle", "", "", "", ""), since=now - idle)
            else:
                self.advance(now, ("active", *what))

    def advance(self, now, key, since=None):
        self.state = key[0]
        self.now_label = key[2] or self.store.app_name(key[1])
        cur = self.cur
        crossed = cur and datetime.fromtimestamp(cur["start"]).date() != datetime.fromtimestamp(now).date()
        if cur and cur["key"] == key and not crossed:
            cur["end"] = now
            if now - self.flushed >= FLUSH:
                self.flush(now)
            return
        if cur and not crossed and key[0] == "active" and cur["key"][:4] == key[:4] \
                and now - cur["start"] < 5 \
                and self.store.classify(*cur["key"][1:]) == self.store.classify(*key[1:]):
            # Titles that tick every second (timers, progress) stay in one row.
            self.store.run("UPDATE sessions SET title=?,end=? WHERE id=?", key[4], now, cur["id"])
            cur.update(key=key, end=now)
            return
        begin = now
        if cur:
            # Idleness starts at the last input, not when the threshold is reached.
            begin = max(cur["start"], since) if since else now
            self.close(begin)
        kind, app, domain, url, title = key
        row = self.store.run("INSERT INTO sessions(start,end,kind,app,domain,url,title) VALUES(?,?,?,?,?,?,?)",
                             begin, now, kind, app, domain, url, title)
        self.cur = {"id": row, "key": key, "start": begin, "end": now}
        self.flushed = now

    def flush(self, now):
        self.store.run("UPDATE sessions SET end=? WHERE id=?", self.cur["end"], self.cur["id"])
        self.flushed = now

    def close(self, at):
        if not self.cur:
            return
        self.cur["end"] = max(self.cur["start"], at)
        if self.cur["end"] - self.cur["start"] < .5:
            self.store.run("DELETE FROM sessions WHERE id=?", self.cur["id"])
        else:
            self.flush(at)
        self.cur = None

    def run(self):
        try:
            self.reader = winapi.AddressReader()
        except Exception:
            log.exception("UI Automation unavailable; websites will not be recognised")
        purged = 0
        while not self.stop_event.wait(1):
            try:
                self.sample(self.clock(), winapi.foreground(), winapi.idle_seconds())
                if time.monotonic() - purged > 21600 or not purged:
                    purged = time.monotonic()
                    self.store.purge()
            except Exception:
                log.exception("sample")

    def shutdown(self):
        self.stop_event.set()
        if self.is_alive():
            self.join(4)
        with self.lock:
            self.close(self.last_sample or self.clock())
