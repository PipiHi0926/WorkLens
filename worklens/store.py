"""SQLite storage, settings, classification rules and statistics."""
import copy
import fnmatch
import json
import os
import sqlite3
import threading
import time
from collections import defaultdict
from datetime import date, datetime, timedelta

OTHER = "other"
KINDS = ("core", "support", "waste", "none")

# (id, name, colour slot 1-8 / 0 = grey, kind, count time without input)
DEFAULT_CATEGORIES = [
    ("docs", "文件與簡報", 1, "core", 0),
    ("mail", "郵件與溝通", 2, "support", 0),
    ("know", "知識管理", 3, "core", 0),
    ("meet", "會議", 4, "support", 1),
    ("dev", "開發與技術", 5, "core", 0),
    ("sys", "公司系統", 6, "core", 0),
    ("ai", "AI 工具", 7, "core", 0),
    ("leisure", "非工作", 8, "waste", 0),
    (OTHER, "未分類", 0, "none", 0),
]
DEFAULT_RULES = {
    "docs": {"app": ["POWERPNT.EXE", "EXCEL.EXE", "WINWORD.EXE", "Acrobat.exe", "AcroRd32.exe", "notepad.exe"],
             "site": ["docs.google.com", "office.com", "canva.com", "figma.com"]},
    "mail": {"app": ["OUTLOOK.EXE", "olk.exe", "Slack.exe", "LINE.exe"],
             "site": ["mail.google.com", "outlook.office.com", "outlook.live.com", "outlook.cloud.microsoft",
                      "slack.com"]},
    "know": {"app": ["ONENOTE.EXE", "Obsidian.exe", "Notion.exe"],
             "site": ["notion.so", "notion.com", "sharepoint.com", "atlassian.net", "wikipedia.org"]},
    "meet": {"app": ["Zoom.exe", "ms-teams.exe", "Teams.exe", "CiscoCollabHost.exe"],
             "site": ["meet.google.com", "teams.microsoft.com", "zoom.us"]},
    "dev": {"app": ["Code.exe", "devenv.exe", "WindowsTerminal.exe", "powershell.exe", "cmd.exe"],
            "site": ["github.com", "gitlab.com", "stackoverflow.com"]},
    "ai": {"app": ["claude.exe", "ChatGPT.exe", "Copilot.exe"],
           "site": ["claude.ai", "chatgpt.com", "gemini.google.com", "copilot.microsoft.com", "perplexity.ai"]},
    "leisure": {"app": ["steam.exe", "Spotify.exe"],
                "site": ["youtube.com", "facebook.com", "instagram.com", "netflix.com", "ptt.cc", "dcard.tw",
                         "shopee.tw", "momoshop.com.tw"]},
}
DEFAULT_SETTINGS = {
    "general": {"theme": "system", "idle_minutes": 5, "display_name": ""},
    "privacy": {"titles": True, "url": "domain", "exclude": [], "worktime_only": False,
                "work_start": "08:30", "work_end": "17:30", "work_days": [0, 1, 2, 3, 4],
                "retention_days": 365},
    "perms": {"overview": True, "timeline": True, "items": True, "rules": True, "pause": True,
              "quit": False},
    "mail": {"recipients": "", "enabled": False, "freq": "daily", "weekday": 4,
             "time": "17:30", "period": "today", "attach_csv": True},
    "share": {"enabled": False, "folder": "", "follow_rules": False},
}

SCHEMA = """
CREATE TABLE IF NOT EXISTS sessions(
  id INTEGER PRIMARY KEY, start REAL NOT NULL, end REAL NOT NULL, kind TEXT NOT NULL,
  app TEXT NOT NULL DEFAULT '', domain TEXT NOT NULL DEFAULT '', url TEXT NOT NULL DEFAULT '',
  title TEXT NOT NULL DEFAULT '');
CREATE INDEX IF NOT EXISTS ix_sessions_end ON sessions(end);
CREATE TABLE IF NOT EXISTS apps(app TEXT PRIMARY KEY, name TEXT, icon TEXT);
CREATE TABLE IF NOT EXISTS categories(id TEXT PRIMARY KEY, name TEXT, color INTEGER, kind TEXT,
  keep INTEGER, pos INTEGER);
CREATE TABLE IF NOT EXISTS rules(id INTEGER PRIMARY KEY, match TEXT, pattern TEXT, category TEXT,
  UNIQUE(match, pattern));
CREATE TABLE IF NOT EXISTS kv(k TEXT PRIMARY KEY, v TEXT);
CREATE TABLE IF NOT EXISTS mail_log(id INTEGER PRIMARY KEY, at REAL, ok INTEGER, detail TEXT);
"""


def data_dir():
    path = os.environ.get("WORKLENS_DATA") or os.path.join(os.environ["LOCALAPPDATA"], "WorkLens")
    os.makedirs(path, exist_ok=True)
    return path


def parse_hm(text):
    h, m = str(text).split(":")
    h, m = int(h), int(m)
    if not (0 <= h < 24 and 0 <= m < 60):
        raise ValueError("時間格式不正確")
    return h * 60 + m


def day_start(d):
    return datetime(d.year, d.month, d.day).timestamp()


def rule_matches(match, pattern, app, name, domain, url, title):
    p = pattern.lower().strip()
    if not p:
        return False
    if match == "site":
        for prefix in ("https://", "http://"):
            p = p.removeprefix(prefix)
        p = p.removeprefix("www.").rstrip("/")
        if not domain or not p:
            return False
        if "/" in p:
            addr = (url or domain).lower()
            return fnmatch.fnmatchcase(addr, p) if "*" in p else addr == p or addr.startswith(p + "/")
        if "*" in p:
            return fnmatch.fnmatchcase(domain, p)
        return domain == p or domain.endswith("." + p)
    if match == "title":
        t = title.lower()
        return fnmatch.fnmatchcase(t, p) if "*" in p else p in t
    exe, name = app.lower(), name.lower()
    if "*" in p:
        return fnmatch.fnmatchcase(exe, p) or fnmatch.fnmatchcase(name, p)
    return exe == p or exe == p + ".exe" or (len(p) > 1 and p in name)


class Store:
    def __init__(self, path=None):
        self.lock = threading.RLock()
        self.db = sqlite3.connect(path or os.path.join(data_dir(), "worklens.db"), check_same_thread=False)
        self.db.row_factory = sqlite3.Row
        with self.lock, self.db:
            self.db.execute("PRAGMA journal_mode=WAL")
            self.db.executescript(SCHEMA)
            if not self.db.execute("SELECT 1 FROM categories").fetchone():
                self._seed()
        self.reload()

    def _seed(self):
        self.db.executemany("INSERT INTO categories VALUES(?,?,?,?,?,?)",
                            [(*c, i) for i, c in enumerate(DEFAULT_CATEGORIES)])
        self.db.executemany("INSERT OR IGNORE INTO rules(match,pattern,category) VALUES(?,?,?)",
                            [(m, p, cat) for cat, groups in DEFAULT_RULES.items()
                             for m, items in groups.items() for p in items])

    def rows(self, sql, *args):
        with self.lock:
            return [dict(r) for r in self.db.execute(sql, args)]

    def run(self, sql, *args):
        with self.lock, self.db:
            return self.db.execute(sql, args).lastrowid

    # ---------- settings ----------

    def get(self, key, default=None):
        r = self.rows("SELECT v FROM kv WHERE k=?", key)
        return json.loads(r[0]["v"]) if r else default

    def put(self, key, value):
        self.run("INSERT INTO kv VALUES(?,?) ON CONFLICT(k) DO UPDATE SET v=excluded.v", key,
                 json.dumps(value, ensure_ascii=False))

    def reload(self):
        with self.lock:
            saved = self.get("settings", {})
            merged = copy.deepcopy(DEFAULT_SETTINGS)
            for section, values in merged.items():
                values.update({k: v for k, v in saved.get(section, {}).items() if k in values})
            self.settings = merged
            self.categories = self.rows("SELECT * FROM categories ORDER BY id='other', pos")
            self.rules = self.rows("SELECT * FROM rules ORDER BY id DESC")
            self.names = {r["app"]: r["name"] for r in self.rows("SELECT app,name FROM apps")}
            known = {c["id"] for c in self.categories}
            order = {"site": 0, "title": 1, "app": 2}
            # Most specific wins: website, then title keyword, then app; longer patterns first.
            self._ranked = sorted((r for r in self.rules if r["category"] in known),
                                  key=lambda r: (order[r["match"]], -len(r["pattern"])))
            self._cache = {}

    def save_settings(self, section, values):
        clean = validate_settings(section, values)
        with self.lock:
            merged = copy.deepcopy(self.settings)
            merged[section].update(clean)
            self.put("settings", merged)
            self.reload()

    # ---------- categories and rules ----------

    def classify(self, app, domain="", url="", title=""):
        key = (app, domain, url, title)
        cached = self._cache.get(key)
        if cached is None:
            name = self.names.get(app, "")
            cached = next((r["category"] for r in self._ranked
                           if rule_matches(r["match"], r["pattern"], app, name, domain, url, title)), OTHER)
            if len(self._cache) > 50000:
                self._cache = {}
            self._cache[key] = cached
        return cached

    def keeps_active(self, cat_id):
        return any(c["id"] == cat_id and c["keep"] for c in self.categories)

    def save_category(self, cat):
        name = str(cat.get("name", "")).strip()[:30]
        kind, color = cat.get("kind"), int(cat.get("color", 0))
        if not name:
            raise ValueError("請輸入類別名稱")
        if kind not in KINDS or not 0 <= color <= 8:
            raise ValueError("類別設定不正確")
        cid = cat.get("id")
        if any(c["name"] == name and c["id"] != cid for c in self.categories):
            raise ValueError("已有同名的類別")
        keep = int(bool(cat.get("keep")))
        if cid:
            self.run("UPDATE categories SET name=?,color=?,kind=?,keep=? WHERE id=?", name, color, kind, keep, cid)
        else:
            cid = f"c{int(time.time() * 1000)}"
            self.run("INSERT INTO categories VALUES(?,?,?,?,?,?)", cid, name, color, kind, keep,
                     len(self.categories))
        self.reload()
        return cid

    def delete_category(self, cid):
        if cid == OTHER:
            raise ValueError("「未分類」無法刪除")
        with self.lock, self.db:
            self.db.execute("DELETE FROM rules WHERE category=?", (cid,))
            self.db.execute("DELETE FROM categories WHERE id=?", (cid,))
        self.reload()

    def save_rule(self, match, pattern, category, rule_id=None):
        pattern = str(pattern).strip()[:200]
        if match not in ("app", "site", "title"):
            raise ValueError("比對方式不正確")
        if match == "site":
            pattern = pattern.lower().removeprefix("https://").removeprefix("http://")
            pattern = pattern.removeprefix("www.").split("?")[0].split("#")[0].rstrip("/")
        if not pattern:
            raise ValueError("請輸入要比對的內容")
        if category not in {c["id"] for c in self.categories}:
            raise ValueError("請選擇類別")
        with self.lock, self.db:
            if rule_id:
                self.db.execute("DELETE FROM rules WHERE id=?", (rule_id,))
            self.db.execute("DELETE FROM rules WHERE match=? AND lower(pattern)=lower(?)", (match, pattern))
            self.db.execute("INSERT INTO rules(match,pattern,category) VALUES(?,?,?)", (match, pattern, category))
        self.reload()

    def delete_rule(self, rule_id):
        self.run("DELETE FROM rules WHERE id=?", rule_id)
        self.reload()

    def export_config(self):
        names = {c["id"]: c["name"] for c in self.categories}
        return {"format": "worklens-config", "version": 1,
                "categories": [{"name": c["name"], "color": c["color"], "kind": c["kind"], "keep": bool(c["keep"])}
                               for c in self.categories],
                "rules": [{"match": r["match"], "pattern": r["pattern"], "category": names[r["category"]]}
                          for r in reversed(self.rules) if r["category"] in names]}

    def import_config(self, cfg):
        """Replace categories and rules. Everything is checked before anything is written."""
        if not isinstance(cfg, dict) or cfg.get("format") != "worklens-config":
            raise ValueError("這不是 WorkLens 的設定檔")
        try:
            cats, ids = [], {}
            old = {c["name"]: c["id"] for c in self.categories}
            other = next(c["name"] for c in self.categories if c["id"] == OTHER)
            for i, c in enumerate(cfg["categories"]):
                name = str(c["name"]).strip()[:30]
                if not name or name in ids or c["kind"] not in KINDS or not 0 <= int(c["color"]) <= 8:
                    raise ValueError(f"第 {i + 1} 個類別的內容不正確或重複")
                is_other = name == "未分類" or name == other
                if is_other and OTHER in ids.values():
                    raise ValueError("「未分類」重複")
                ids[name] = OTHER if is_other else old.get(name) or f"c{int(time.time() * 1000)}{i}"
                cats.append((ids[name], name, int(c["color"]), c["kind"], int(bool(c.get("keep"))), i))
            if OTHER not in ids.values():
                cats.append((*DEFAULT_CATEGORIES[-1], len(cats)))
            rules = []
            for i, r in enumerate(cfg["rules"]):
                if r["match"] not in ("app", "site", "title") or r["category"] not in ids \
                        or not str(r["pattern"]).strip():
                    raise ValueError(f"第 {i + 1} 條規則的內容不正確")
                rules.append((r["match"], str(r["pattern"]).strip()[:200], ids[r["category"]]))
        except (KeyError, TypeError) as e:
            raise ValueError(f"設定檔缺少必要欄位：{e}") from e
        with self.lock, self.db:
            self.db.execute("DELETE FROM categories")
            self.db.execute("DELETE FROM rules")
            self.db.executemany("INSERT INTO categories VALUES(?,?,?,?,?,?)", cats)
            self.db.executemany("INSERT OR IGNORE INTO rules(match,pattern,category) VALUES(?,?,?)", rules)
        self.reload()
        return len(cats), len(rules)

    # ---------- recording ----------

    def remember_app(self, app, name, icon):
        self.run("INSERT INTO apps VALUES(?,?,?) ON CONFLICT(app) DO UPDATE SET name=excluded.name, "
                 "icon=excluded.icon", app, name, icon)
        self.names[app] = name
        self._cache = {}

    def purge(self):
        days = self.settings["privacy"]["retention_days"]
        if days:
            self.run("DELETE FROM sessions WHERE end<?", day_start(date.today() - timedelta(days=days)))

    # ---------- statistics ----------

    def sessions(self, start, end):
        out = self.rows("SELECT * FROM sessions WHERE end>? AND start<? ORDER BY start", start, end)
        for r in out:
            r["start"], r["end"] = max(r["start"], start), min(r["end"], end)
            r["cat"] = self.classify(r["app"], r["domain"], r["url"], r["title"]) if r["kind"] == "active" else ""
        return out

    def app_name(self, app):
        return self.names.get(app) or app

    def summary(self, first, last):
        """Everything the overview, items page and reports need for first..last (dates, inclusive)."""
        rows = self.sessions(day_start(first), day_start(last + timedelta(days=1)))
        core = {c["id"] for c in self.categories if c["kind"] == "core"}
        waste = {c["id"] for c in self.categories if c["kind"] == "waste"}
        cats, hours, days = defaultdict(float), defaultdict(lambda: defaultdict(float)), \
            defaultdict(lambda: defaultdict(float))
        apps, sites = {}, {}
        totals = {"active": 0.0, "idle": 0.0, "paused": 0.0}
        switches, prev = 0, None
        focus = best = 0.0
        best_at = focus_start = last_end = None
        for r in rows:
            sec = r["end"] - r["start"]
            totals[r["kind"]] += sec
            if r["kind"] != "active":
                prev = None
                continue
            cat = r["cat"]
            cats[cat] += sec
            item = (r["app"], r["domain"])
            if prev is not None and item != prev:
                switches += 1
            prev = item
            for table, key in ((apps, r["app"]), (sites, r["domain"])):
                if key:
                    e = table.setdefault(key, {"sec": 0.0, "cats": defaultdict(float)})
                    e["sec"] += sec
                    e["cats"][cat] += sec
            if cat in core:  # detours of up to a minute do not break a focus streak
                if focus_start is None or r["start"] - last_end > 60:
                    focus, focus_start = 0.0, r["start"]
                focus += sec
                last_end = r["end"]
                if focus > best:
                    best, best_at = focus, focus_start
            t = r["start"]
            while t < r["end"]:
                dt = datetime.fromtimestamp(t)
                stop = min(r["end"], t + 3600 - dt.minute * 60 - dt.second - dt.microsecond / 1e6)
                if stop <= t:
                    break
                hours[dt.hour][cat] += stop - t
                days[dt.date().isoformat()][cat] += stop - t
                t = stop
        active = totals["active"]
        peak = max(hours, key=lambda h: sum(hours[h].values()), default=None)
        wasted = {h: sum(v for c, v in cs.items() if c in waste) for h, cs in hours.items()}
        waste_peak = max(wasted, key=wasted.get, default=None)
        if waste_peak is not None and wasted[waste_peak] < 60:
            waste_peak = None

        def listing(table, named):
            out = []
            for key, e in sorted(table.items(), key=lambda kv: -kv[1]["sec"]):
                top = max(e["cats"], key=e["cats"].get)
                out.append({"key": key, "name": self.app_name(key) if named else key, "sec": round(e["sec"]),
                            "share": e["sec"] / active if active else 0, "cat": top,
                            "mixed": e["cats"][top] < e["sec"] * .95})
            return out
        span = [(first + timedelta(days=i)).isoformat() for i in range((last - first).days + 1)]
        return {
            "first": first.isoformat(), "last": last.isoformat(),
            "active": round(active), "idle": round(totals["idle"]), "paused": round(totals["paused"]),
            "core": round(sum(v for c, v in cats.items() if c in core)),
            "waste": round(sum(v for c, v in cats.items() if c in waste)),
            "switches": switches, "focus": round(best), "focus_at": best_at,
            "peak": None if peak is None else {
                "hour": peak, "sec": round(sum(hours[peak].values())), "cat": max(hours[peak], key=hours[peak].get)},
            "waste_peak": None if waste_peak is None else {"hour": waste_peak, "sec": round(wasted[waste_peak])},
            "cats": [{"id": c["id"], "sec": round(cats[c["id"]]), "share": cats[c["id"]] / active if active else 0}
                     for c in self.categories if cats.get(c["id"], 0) >= 1],
            "hours": [{"key": h, "cats": {k: round(v) for k, v in hours[h].items()}} for h in range(24)],
            "days": [{"key": d, "cats": {k: round(v) for k, v in days[d].items()} if d in days else {}}
                     for d in span],
            "apps": listing(apps, True), "sites": listing(sites, False),
        }

    def ribbon(self, day):
        """One day as merged blocks for the timeline."""
        base = day_start(day)
        out = []
        for r in self.sessions(base, day_start(day + timedelta(days=1))):
            tag = r["cat"] or r["kind"]
            label = r["domain"] or self.app_name(r["app"]) if r["cat"] else ""
            if out and out[-1]["tag"] == tag and r["start"] - out[-1]["e"] < 45:
                block = out[-1]
                block["e"] = r["end"]
            else:
                block = {"s": r["start"], "e": r["end"], "tag": tag, "_n": defaultdict(float)}
                out.append(block)
            if label:
                block["_n"][label] += r["end"] - r["start"]
        for b in out:
            names = b.pop("_n")
            b["top"] = [k for k, _ in sorted(names.items(), key=lambda kv: -kv[1])[:3]]
            b["s"], b["e"] = round(b["s"] - base), round(b["e"] - base)
        return [b for b in out if b["e"] > b["s"]]

    def activity(self, day, limit=400):
        """The day's log: consecutive use of the same app or site, newest first."""
        out = []
        for r in self.sessions(day_start(day), day_start(day + timedelta(days=1))):
            key = (r["kind"], r["app"], r["domain"], r["cat"])
            if out and out[-1]["key"] == key and r["start"] - out[-1]["end"] < 45:
                out[-1]["end"] = r["end"]
                if r["end"] - r["start"] > out[-1]["_len"]:
                    out[-1]["title"], out[-1]["_len"] = r["title"], r["end"] - r["start"]
            else:
                out.append({"key": key, "start": r["start"], "end": r["end"], "kind": r["kind"], "app": r["app"],
                            "name": r["domain"] or self.app_name(r["app"]), "domain": r["domain"], "cat": r["cat"],
                            "title": r["title"], "_len": r["end"] - r["start"]})
        kept = [{k: v for k, v in b.items() if k not in ("key", "_len")} for b in out if b["end"] - b["start"] >= 5]
        return kept[::-1][:limit]


def validate_settings(section, values):
    """Keep known keys of the right type; raise ValueError with a readable message otherwise."""
    if section not in DEFAULT_SETTINGS or not isinstance(values, dict):
        raise ValueError("未知的設定")
    base, clean = DEFAULT_SETTINGS[section], {}
    for k, v in values.items():
        if k not in base:
            continue
        want = type(base[k])
        if want is int and isinstance(v, (str, float)):
            try:
                v = int(v)
            except ValueError:
                raise ValueError("請輸入數字") from None
        if type(v) is not want:
            raise ValueError("設定值的格式不正確")
        clean[k] = v.strip() if want is str else v
    for k in ("work_start", "work_end", "time"):
        if k in clean:
            parse_hm(clean[k])
    limits = {"idle_minutes": (1, 120), "retention_days": (0, 3650), "weekday": (0, 6)}
    for k, (lo, hi) in limits.items():
        if k in clean and not lo <= clean[k] <= hi:
            raise ValueError(f"請輸入 {lo} 到 {hi} 之間的數字")
    choices = {"theme": ("system", "light", "dark"), "url": ("domain", "path"),
               "freq": ("daily", "weekly"),
               "period": ("today", "yesterday", "week")}
    for k, allowed in choices.items():
        if k in clean and clean[k] not in allowed:
            raise ValueError("設定值不正確")
    return clean
