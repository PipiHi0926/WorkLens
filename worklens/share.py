"""Unit-wide view: each PC writes a daily summary to a shared folder, a manager's PC reads them."""
import json
import os
import re
import time
from datetime import date, timedelta

from .report import owner

RULES = "worklens-rules.json"
DAYS = 31


def _folder(store):
    folder = store.settings["share"]["folder"]
    if not folder:
        raise ValueError("請先選擇共用資料夾")
    if not os.path.isdir(folder):
        raise ValueError("找不到共用資料夾，請確認路徑與存取權限")
    return folder


def _write(path, data):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def sync(store):
    folder = _folder(store)
    names = {c["id"]: c for c in store.categories}
    machine, user = os.environ.get("COMPUTERNAME", "PC"), os.environ.get("USERNAME", "user")
    days = {}
    for i in range(DAYS):
        d = date.today() - timedelta(days=i)
        s = store.summary(d, d)
        if s["active"] or s["idle"]:
            days[d.isoformat()] = {
                "active": s["active"], "idle": s["idle"], "paused": s["paused"],
                "cats": [{"name": names[c["id"]]["name"], "color": names[c["id"]]["color"],
                          "kind": names[c["id"]]["kind"], "sec": c["sec"]} for c in s["cats"]],
                "apps": [{"name": a["name"], "sec": a["sec"]} for a in s["apps"][:10]]}
    safe = re.sub(r"[^\w.-]", "_", f"{machine}_{user}")
    _write(os.path.join(folder, f"{safe}.worklens.json"),
           {"format": "worklens-share", "machine": machine, "name": owner(store), "updated": time.time(), "days": days})
    if store.settings["share"]["follow_rules"]:
        path = os.path.join(folder, RULES)
        if os.path.exists(path) and os.path.getmtime(path) != store.get("rules_mtime"):
            with open(path, encoding="utf-8") as f:
                store.import_config(json.load(f))
            store.put("rules_mtime", os.path.getmtime(path))
    store.put("last_sync", time.time())


def publish_rules(store):
    _write(os.path.join(_folder(store), RULES), store.export_config())


def team(store, first, last):
    """Everyone's totals for the range, most active first. Damaged files are listed, not hidden."""
    folder = _folder(store)
    people, broken = [], []
    for name in sorted(os.listdir(folder)):
        if not name.endswith(".worklens.json"):
            continue
        try:
            with open(os.path.join(folder, name), encoding="utf-8") as f:
                data = json.load(f)
            cats, apps, active, idle = {}, {}, 0, 0
            for day, v in data["days"].items():
                if not first.isoformat() <= day <= last.isoformat():
                    continue
                active += int(v["active"])
                idle += int(v["idle"])
                for c in v["cats"]:
                    e = cats.setdefault(str(c["name"]), {"name": str(c["name"]), "kind": str(c["kind"]), "sec": 0,
                                                         "color": min(8, max(0, int(c["color"])))})
                    e["sec"] += int(c["sec"])
                for a in v["apps"]:
                    apps[str(a["name"])] = apps.get(str(a["name"]), 0) + int(a["sec"])
            people.append({"name": str(data["name"]), "machine": str(data["machine"]),
                           "updated": float(data["updated"]), "active": active, "idle": idle,
                           "cats": list(cats.values()),
                           "apps": [k for k, _ in sorted(apps.items(), key=lambda kv: -kv[1])[:3]]})
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            broken.append(name)
    return {"people": sorted(people, key=lambda p: -p["active"]), "broken": broken}
