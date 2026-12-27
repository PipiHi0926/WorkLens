"""Methods the interface may call. Permissions are enforced here, not only hidden in the UI."""
import functools
import hashlib
import hmac
import json
import logging
import os
import time
from datetime import date, timedelta

from . import report, share, winapi
from .store import OTHER, rule_matches

log = logging.getLogger("worklens")
RELOCK = 600


def call(perm=None):
    """perm: None = anyone, "manager", or the name of a permission an employee may hold."""
    def wrap(fn):
        @functools.wraps(fn)
        def inner(self, *args):
            try:
                if perm and not self._allowed(perm):
                    return {"ok": False, "locked": True, "error": "這項操作需要主管解鎖"}
                return {"ok": True, "data": fn(self, *args)}
            except ValueError as e:
                return {"ok": False, "error": str(e)}
            except Exception:
                log.exception(fn.__name__)
                return {"ok": False, "error": "發生未預期的錯誤，詳情已寫入記錄檔"}
        return inner
    return wrap


def _range(first, last):
    a, b = date.fromisoformat(first), date.fromisoformat(last)
    if a > b:
        a, b = b, a
    if (b - a).days > 366:
        raise ValueError("一次最多查詢一年")
    return a, b


class Api:
    def __init__(self, store, tracker, on_theme=None, on_quit=None, dialog=None):
        self._store, self._tracker = store, tracker
        self._on_theme, self._on_quit, self._dialog = on_theme, on_quit, dialog
        self._unlocked_at = None
        self._fails, self._blocked = 0, 0

    # ---------- access ----------

    def _manager(self):
        if not self._store.get("pin"):
            return True
        if self._unlocked_at and time.monotonic() - self._unlocked_at < RELOCK:
            return True
        self._unlocked_at = None
        return False

    def _allowed(self, perm):
        if self._manager():
            if perm == "manager" and self._unlocked_at:
                self._unlocked_at = time.monotonic()
            return True
        return perm != "manager" and self._store.settings["perms"].get(perm, False)

    def _relock(self):
        self._unlocked_at = None

    @staticmethod
    def _hash(pin, salt):
        return hashlib.pbkdf2_hmac("sha256", pin.encode(), bytes.fromhex(salt), 300_000).hex()

    @call()
    def unlock(self, pin):
        saved = self._store.get("pin")
        if not saved:
            return True
        if time.monotonic() < self._blocked:
            raise ValueError(f"嘗試次數過多，請在 {int(self._blocked - time.monotonic()) + 1} 秒後再試")
        if not hmac.compare_digest(self._hash(str(pin), saved["salt"]), saved["hash"]):
            self._fails += 1
            if self._fails >= 5:
                self._fails, self._blocked = 0, time.monotonic() + 60
            raise ValueError("密碼不正確")
        self._fails, self._unlocked_at = 0, time.monotonic()
        return True

    @call()
    def lock(self):
        self._relock()

    @call("manager")
    def set_pin(self, pin):
        pin = str(pin)
        if not pin:
            self._store.put("pin", None)
            self._relock()
            return
        if len(pin) < 6:
            raise ValueError("主管密碼至少需要 6 個字元")
        salt = os.urandom(16).hex()
        self._store.put("pin", {"salt": salt, "hash": self._hash(pin, salt)})
        self._unlocked_at = time.monotonic()

    # ---------- state ----------

    @call()
    def state(self):
        st, tr, s = self._store, self._tracker, self._store.settings
        manager = self._manager()
        out = {
            "manager": manager, "has_pin": bool(st.get("pin")), "perms": s["perms"],
            "categories": st.categories, "paused": tr.paused(), "pause_until": tr.pause_until,
            "recording": tr.state, "now": tr.now_label if manager or s["perms"]["overview"] else "",
            "theme": s["general"]["theme"], "dark": winapi.system_dark(),
            "privacy": s["privacy"], "idle_minutes": s["general"]["idle_minutes"],
            "acknowledged": st.get("acknowledged"),
            "discloses": {"mail": s["mail"]["enabled"], "recipients": s["mail"]["recipients"],
                          "share": s["share"]["enabled"], "folder": s["share"]["folder"]},
        }
        if manager:
            out["settings"] = s
            out["autostart"] = winapi.autostart_enabled()
            out["last_sync"] = st.get("last_sync")
        return out

    @call()
    def acknowledge(self):
        self._store.put("acknowledged", time.time())

    @call("pause")
    def pause(self, minutes):
        self._tracker.pause(max(0, min(int(minutes), 480)))

    @call()
    def resume(self):
        self._tracker.resume()

    @call("quit")
    def quit(self):
        if self._on_quit:
            self._on_quit()

    # ---------- data ----------

    @call("overview")
    def overview(self, first, last):
        a, b = _range(first, last)
        return self._store.summary(a, b)

    @call("items")
    def items(self, first, last):
        a, b = _range(first, last)
        s = self._store.summary(a, b)
        return {k: s[k] for k in ("active", "apps", "sites")}

    @call()
    def icons(self, apps):
        marks = {str(a) for a in apps}
        return {r["app"]: r["icon"] for r in self._store.rows("SELECT app,icon FROM apps") if r["app"] in marks}

    @call("timeline")
    def timeline(self, first, last):
        a, b = _range(first, last)
        a = max(a, b - timedelta(days=30))
        return [{"day": (b - timedelta(days=i)).isoformat(), "blocks": self._store.ribbon(b - timedelta(days=i))}
                for i in range((b - a).days + 1)]

    @call("timeline")
    def activity(self, day):
        return self._store.activity(date.fromisoformat(day))

    @call("manager")
    def team(self, first, last):
        return share.team(self._store, *_range(first, last))

    # ---------- rules ----------

    @call("rules")
    def rules(self):
        return self._store.rules

    @call("manager")
    def suggestions(self):
        """Recorded names for the rule form, most used first."""
        s = self._store.summary(date.today() - timedelta(days=29), date.today())
        return {"app": [{"value": a["key"], "label": a["name"]} for a in s["apps"][:80]],
                "site": [{"value": a["key"], "label": ""} for a in s["sites"][:80]]}

    @call("manager")
    def test_rule(self, match, pattern):
        """How much of the last 30 days a rule would match, before it is saved."""
        st, sec, names = self._store, 0, {}
        pattern = str(pattern).strip()
        if pattern:
            for r in st.sessions(time.time() - 30 * 86400, time.time()):
                name = st.app_name(r["app"])
                if r["kind"] == "active" and rule_matches(match, pattern, r["app"], name, r["domain"], r["url"],
                                                          r["title"]):
                    sec += r["end"] - r["start"]
                    label = r["domain"] or name
                    names[label] = names.get(label, 0) + r["end"] - r["start"]
        return {"sec": round(sec), "names": sorted(names, key=names.get, reverse=True)[:3]}

    @call("manager")
    def save_rule(self, match, pattern, category, rule_id=None):
        self._store.save_rule(match, pattern, category, rule_id)

    @call("manager")
    def assign(self, match, key, category):
        """Categorise one app or site from a list. 'Uncategorised' removes its own rule."""
        if category == OTHER:
            with self._store.lock:
                self._store.run("DELETE FROM rules WHERE match=? AND lower(pattern)=lower(?)", match, key)
                self._store.reload()
                broader = self._store.classify(key) if match == "app" else self._store.classify("", key, key)
            if broader == OTHER:
                return
        self._store.save_rule(match, key, category)

    @call("manager")
    def delete_rule(self, rule_id):
        self._store.delete_rule(int(rule_id))

    @call("manager")
    def save_category(self, cat):
        return self._store.save_category(cat)

    @call("manager")
    def delete_category(self, cid):
        self._store.delete_category(cid)

    @call("manager")
    def export_config(self):
        return self._save("worklens-rules.json",
                          json.dumps(self._store.export_config(), ensure_ascii=False, indent=2).encode())

    @call("manager")
    def import_config(self):
        path = self._dialog("open", "JSON (*.json)") if self._dialog else None
        if not path:
            return None
        try:
            with open(path, encoding="utf-8-sig") as f:
                cfg = json.load(f)
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as e:
            raise ValueError("無法讀取這個檔案，請確認是 JSON 格式") from e
        cats, rules = self._store.import_config(cfg)
        return {"categories": cats, "rules": rules}

    # ---------- settings ----------

    @call("manager")
    def save_settings(self, section, values):
        if section == "mail" and "recipients" in values:
            report.recipients(values["recipients"])
        if section == "mail" and {**self._store.settings["mail"], **values}["enabled"] is True \
                and not {**self._store.settings["mail"], **values}["recipients"].strip():
            raise ValueError("自動寄送需要收件人，請先填寫收件人")
        self._store.save_settings(section, values)
        if section == "general" and "theme" in values and self._on_theme:
            self._on_theme()

    @call("manager")
    def set_autostart(self, on):
        winapi.set_autostart(bool(on))

    @call("manager")
    def pick_folder(self):
        return self._dialog("folder", "") if self._dialog else None

    @call("manager")
    def sync_now(self):
        share.sync(self._store)

    @call("manager")
    def publish_rules(self):
        share.publish_rules(self._store)

    # ---------- reports ----------

    @call("manager")
    def preview_report(self):
        return report.build_html(self._store, *report.period_dates(self._store.settings["mail"]["period"]))

    @call("manager")
    def send_report(self):
        return report.send(self._store, *report.period_dates(self._store.settings["mail"]["period"]))

    @call("manager")
    def mail_log(self):
        return self._store.rows("SELECT at,ok,detail FROM mail_log ORDER BY id DESC LIMIT 8")

    @call("items")
    def export_csv(self, first, last):
        a, b = _range(first, last)
        return self._save(f"worklens-{a}-{b}.csv", report.build_csv(self._store, a, b))

    def _save(self, name, data):
        path = self._dialog("save", name) if self._dialog else None
        if not path:
            return None
        try:
            with open(path, "wb") as f:
                f.write(data)
        except OSError as e:
            raise ValueError("無法寫入這個位置，檔案可能正在使用中") from e
        return path
