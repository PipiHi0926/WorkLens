import json
import os
import sys
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("WORKLENS_DATA", tempfile.mkdtemp())
from worklens import report, share, winapi  # noqa: E402
from worklens.api import Api  # noqa: E402
from worklens.store import Store  # noqa: E402
from worklens.tracker import Tracker  # noqa: E402

DAY = date(2026, 3, 4)


def at(h, m=0, s=0, d=DAY):
    return datetime(d.year, d.month, d.day, h, m, s).timestamp()


class Base(unittest.TestCase):
    def setUp(self):
        self.st = Store(":memory:")

    def tearDown(self):
        self.st.db.close()

    def add(self, a, b, app="EXCEL.EXE", domain="", kind="active", title="", url=""):
        self.st.run("INSERT INTO sessions(start,end,kind,app,domain,url,title) VALUES(?,?,?,?,?,?,?)",
                    a, b, kind, app, domain, url, title)


class Address(unittest.TestCase):
    def test_parse(self):
        for text, want in {
            "https://www.a.com/x?q=secret#z": ("a.com", "a.com/x"), "mail.google.com/mail/u/0": ("mail.google.com", "mail.google.com/mail/u/0"),
            "how to cook": ("", ""), "weather": ("", ""), "http://erp/": ("erp", "erp"), "erp:8080": ("erp:8080", "erp:8080"),
            "https://user:pw@a.com/": ("a.com", "a.com"), "chrome://settings": ("", ""), "": ("", ""), "localhost:3000/a": ("localhost:3000", "localhost:3000/a"),
        }.items():
            self.assertEqual(winapi.parse_address(text), want, text)


class Rules(Base):
    def test_priority_and_match(self):
        c = self.st.classify
        self.assertEqual(c("msedge.exe", "m.youtube.com"), "leisure")
        self.assertEqual(c("msedge.exe", "notyoutube.com"), "other")
        self.assertEqual(c("excel.exe"), "docs")
        self.st.save_rule("title", "週報", "know")
        self.assertEqual(c("EXCEL.EXE", title="本週週報.xlsx"), "know")
        self.assertEqual(c("msedge.exe", "youtube.com", title="週報"), "leisure")
        self.st.save_rule("site", "https://www.youtube.com/training?x=1", "know")
        self.assertEqual(c("msedge.exe", "youtube.com", "youtube.com/training/1"), "know")
        self.assertEqual(c("msedge.exe", "youtube.com", "youtube.com/trainingx"), "leisure")
        self.st.save_rule("site", "*.corp.local", "sys")
        self.assertEqual(c("msedge.exe", "hr.corp.local"), "sys")
        self.st.save_rule("site", "YouTube.com", "ai")
        self.assertEqual(sum(r["pattern"].lower() == "youtube.com" for r in self.st.rules), 1)

    def test_config_roundtrip_and_reject(self):
        self.st.save_category({"name": "SAP 操作", "color": 3, "kind": "core"})
        cid = next(c["id"] for c in self.st.categories if c["name"] == "SAP 操作")
        self.st.save_rule("app", "SAP*", cid)
        cfg = json.loads(json.dumps(self.st.export_config()))
        other = Store(":memory:")
        other.import_config(cfg)
        self.assertEqual(other.export_config(), cfg)
        self.assertEqual(other.classify("SAPgui.exe"), next(c["id"] for c in other.categories if c["name"] == "SAP 操作"))
        for bad in ({}, {**cfg, "rules": [{"match": "app", "pattern": "x", "category": "無"}]}, {**cfg, "categories": 5}):
            with self.assertRaises(ValueError):
                other.import_config(bad)
        self.assertEqual(other.export_config(), cfg)
        other.db.close()

    def test_delete_category_falls_back(self):
        self.st.delete_category("docs")
        self.assertEqual(self.st.classify("EXCEL.EXE"), "other")
        with self.assertRaises(ValueError):
            self.st.delete_category("other")


class Stats(Base):
    def test_summary(self):
        self.add(at(9, 30), at(10, 30))
        self.add(at(10, 30), at(10, 45), "msedge.exe", "youtube.com")
        self.add(at(10, 45), at(11), kind="idle", app="")
        self.add(at(23, 30), at(23, 30) + 3600, "OUTLOOK.EXE")
        s = self.st.summary(DAY, DAY)
        self.assertEqual((s["active"], s["idle"], s["core"], s["waste"]), (6300, 900, 3600, 900))
        self.assertEqual(s["hours"][9]["cats"], {"docs": 1800})
        self.assertEqual(s["hours"][10]["cats"], {"docs": 1800, "leisure": 900})
        self.assertEqual((s["peak"]["hour"], s["waste_peak"]["hour"], s["focus"], s["switches"]), (10, 10, 3600, 1))
        self.assertAlmostEqual(sum(c["share"] for c in s["cats"]), 1)
        two = self.st.summary(DAY, DAY + timedelta(days=1))
        self.assertEqual(two["days"][1]["cats"], {"mail": 1800})

    def test_empty(self):
        s = self.st.summary(DAY, DAY)
        self.assertEqual((s["active"], s["peak"], s["cats"]), (0, None, []))
        self.assertIn("沒有使用紀錄", report.build_html(self.st, DAY, DAY))


class Tracking(Base):
    def setUp(self):
        super().setUp()
        self.t = at(9)
        self.tr = Tracker(self.st, clock=lambda: self.t)
        self.tr.known |= {"EXCEL.EXE", "chrome.exe", "Zoom.exe"}

    def feed(self, sec, exe="EXCEL.EXE", title="a", idle=0):
        for i in range(sec):
            self.t += 1
            self.tr.sample(self.t, (1, exe, title) if exe else None, idle + i if idle else 0)

    def total(self, kind="active"):
        self.tr.close(self.tr.last_sample)
        return sum(r["end"] - r["start"] for r in self.st.rows("SELECT * FROM sessions WHERE kind=?", kind))

    def test_counts_and_sleep_gap(self):
        self.feed(60)
        self.t += 3600
        self.feed(60)
        self.assertAlmostEqual(self.total(), 118, delta=2)

    def test_idle_is_backdated(self):
        self.feed(100)
        self.feed(400, idle=1)
        self.assertAlmostEqual(self.total(), 100, delta=2)
        self.assertAlmostEqual(self.total("idle"), 400, delta=3)

    def test_meeting_stays_active(self):
        self.feed(400, "Zoom.exe", idle=200)
        self.assertAlmostEqual(self.total(), 399, delta=2)

    def test_lock_screen_is_idle(self):
        self.feed(30, "LockApp.exe")
        self.assertEqual(self.total(), 0)

    def test_pause_expires_and_survives_restart(self):
        self.tr.pause(1)
        self.assertTrue(Tracker(self.st, clock=lambda: self.t).paused())
        self.feed(90)
        self.assertAlmostEqual(self.total(), 30, delta=2)

    def test_exclusion_and_titles_off(self):
        self.st.save_settings("privacy", {"exclude": ["excel.exe"], "titles": False})
        self.feed(10, title="薪資")
        self.feed(10, "Zoom.exe", title="面談")
        self.tr.close(self.t)
        rows = self.st.rows("SELECT app,title FROM sessions")
        self.assertEqual({r["app"] for r in rows}, {"（已排除）", "Zoom.exe"})
        self.assertEqual({r["title"] for r in rows}, {""})

    def test_ticking_title_does_not_flood(self):
        for i in range(60):
            self.feed(1, title=f"timer {i}")
        self.assertAlmostEqual(self.total(), 59, delta=2)
        self.assertLess(len(self.st.rows("SELECT 1 FROM sessions")), 15)

    def test_midnight_and_worktime(self):
        self.t = at(23, 59, 30)
        self.feed(60)
        self.tr.close(self.t)
        self.assertGreater(self.st.summary(DAY + timedelta(days=1), DAY + timedelta(days=1))["active"], 25)
        self.st.save_settings("privacy", {"worktime_only": True, "work_start": "22:00", "work_end": "06:00"})
        self.assertFalse(self.tr.off_hours(at(23)))
        self.assertTrue(self.tr.off_hours(at(12)))
        sat = DAY + timedelta(days=3)
        self.assertFalse(self.tr.off_hours(at(5, d=sat)))   # Friday's night shift
        self.assertTrue(self.tr.off_hours(at(23, d=sat)))


class Access(Base):
    def setUp(self):
        super().setUp()
        self.api = Api(self.st, Tracker(self.st))

    def test_employee_is_limited(self):
        a = self.api
        self.assertFalse(a.set_pin("123")["ok"])
        self.assertTrue(a.set_pin("s3cret-pin")["ok"])
        a.lock()
        self.st.save_settings("perms", {"timeline": False})
        self.assertNotIn("settings", a.state()["data"])
        for r in (a.save_settings("general", {}), a.set_pin(""), a.send_report(), a.timeline("2026-03-04", "2026-03-04"),
                  a.save_rule("app", "x", "docs"), a.quit(), a.team("2026-03-04", "2026-03-04"), a.export_config()):
            self.assertTrue(r.get("locked"), r)
        self.assertTrue(a.overview("2026-03-04", "2026-03-04")["ok"])
        for _ in range(5):
            self.assertFalse(a.unlock("nope")["ok"])
        self.assertIn("次數過多", a.unlock("s3cret-pin")["error"])
        a._blocked = 0
        self.assertTrue(a.unlock("s3cret-pin")["ok"])
        self.assertTrue(a.save_settings("general", {"idle_minutes": 3})["ok"])

    def test_settings_validation(self):
        a = self.api
        for sec, v in (("general", {"idle_minutes": 0}), ("mail", {"time": "25:00"}), ("mail", {"recipients": "abc"}),
                       ("nope", {}), ("mail", {"enabled": "yes"}), ("mail", {"enabled": True})):
            self.assertFalse(a.save_settings(sec, v)["ok"], v)

    def test_assign_uncategorised(self):
        self.api.assign("site", "youtube.com", "other")
        self.assertEqual(self.st.classify("msedge.exe", "youtube.com"), "other")
        self.api.assign("site", "docs.google.com", "other")
        self.assertEqual(self.st.classify("msedge.exe", "docs.google.com"), "other")


class Reports(Base):
    def setUp(self):
        super().setUp()
        self.add(at(9), at(10), title="=cmd()")
        self.add(at(10), at(10, 30), "=evil.exe", "a.com")

    def test_schedule(self):
        cfg = {"enabled": True, "freq": "daily", "weekday": 4, "time": "17:30"}
        now = datetime(2026, 3, 4, 17, 30)
        self.assertTrue(report.due(cfg, now, None))
        self.assertFalse(report.due(cfg, now, "2026-03-04"))
        self.assertFalse(report.due(cfg, now.replace(hour=9), None))
        self.assertFalse(report.due({**cfg, "freq": "weekly"}, now, None))
        self.assertFalse(report.due({**cfg, "enabled": False}, now, None))

    def test_escaping(self):
        self.st.save_settings("general", {"display_name": "<script>x"})
        self.assertNotIn("<script>", report.build_html(self.st, DAY, DAY))
        text = report.build_csv(self.st, DAY, DAY).decode("utf-8-sig")
        self.assertIn("'=evil.exe", text)

    def outlook(self, resolves=True):
        """A stand-in Outlook behind a real COM interface, so property and method calls are marshalled."""
        from win32com.client import dynamic
        from win32com.server.util import wrap
        got = {}

        class Files:
            _public_methods_ = ["Add"]

            def Add(self, path):
                with open(path, "rb") as f:
                    got["file"] = (os.path.basename(path), f.read())

        class People:
            _public_methods_ = ["ResolveAll"]

            def ResolveAll(self):
                return resolves

        class Mail:
            _public_methods_ = ["Send", "Close"]
            _public_attrs_ = ["To", "Subject", "HTMLBody", "Recipients", "Attachments"]
            To = Subject = HTMLBody = ""

            def __init__(self):
                self.Recipients, self.Attachments = wrap(People()), wrap(Files())

            def Send(self):
                got.update(to=self.To, subject=self.Subject, html=self.HTMLBody)

            def Close(self, mode):
                got["closed"] = mode

        class Session:
            _public_methods_ = ["SendAndReceive"]

            def SendAndReceive(self, show):
                got["flushed"] = True

        class App:
            _public_methods_ = ["CreateItem"]
            _public_attrs_ = ["Session"]

            def __init__(self):
                self.Session = wrap(Session())

            def CreateItem(self, kind):
                return wrap(Mail())
        return got, mock.patch.object(report, "_outlook_app", lambda: dynamic.Dispatch(wrap(App())))

    def test_outlook_delivery(self):
        got, patch = self.outlook()
        self.st.save_settings("mail", {"recipients": "b@x.test, c@x.test"})
        with patch:
            self.assertEqual(report.send(self.st, DAY, DAY), ["b@x.test", "c@x.test"])
        self.assertEqual(got["to"], "b@x.test; c@x.test")
        self.assertIn("電腦使用報表", got["subject"])
        self.assertIn("1 小時 30 分", got["html"])
        self.assertEqual(got["file"][0], "worklens-2026-03-04-2026-03-04.csv")
        self.assertIn("a.com", got["file"][1].decode("utf-8-sig"))
        self.assertTrue(got["flushed"])
        self.assertEqual(self.st.rows("SELECT ok FROM mail_log"), [{"ok": 1}])

    def test_failures_are_explained(self):
        import pythoncom
        self.st.save_settings("mail", {"recipients": "a@x.test"})
        got, patch = self.outlook(resolves=False)
        with patch, self.assertRaisesRegex(ValueError, "無法辨識收件人"):
            report.send(self.st, DAY, DAY)
        self.assertNotIn("to", got)
        missing = pythoncom.com_error(-2147221005, "Invalid class string", None, None)
        with mock.patch.object(report, "_outlook_app", side_effect=missing), \
                self.assertRaisesRegex(ValueError, "找不到傳統版 Outlook"):
            report.send(self.st, DAY, DAY)
        self.assertEqual(self.st.rows("SELECT ok FROM mail_log"), [{"ok": 0}, {"ok": 0}])


class Share(Base):
    def test_sync_team_and_rules(self):
        now = datetime.now().timestamp()
        self.add(now - 60, now)
        with tempfile.TemporaryDirectory() as d:
            self.st.save_settings("share", {"folder": d, "enabled": True})
            share.sync(self.st)
            with open(os.path.join(d, "x.worklens.json"), "w") as f:
                f.write("{broken")
            t = share.team(self.st, date.today() - timedelta(days=1), date.today())
            self.assertEqual((len(t["people"]), t["broken"]), (1, ["x.worklens.json"]))
            self.assertAlmostEqual(t["people"][0]["active"], 60, delta=2)
            self.st.save_rule("app", "MES*", "sys")
            share.publish_rules(self.st)
            other = Store(":memory:")
            other.save_settings("share", {"folder": d, "follow_rules": True})
            with mock.patch.dict(os.environ, {"USERNAME": "another"}):
                share.sync(other)
            self.assertEqual(other.classify("MESclient.exe"), "sys")
            other.db.close()


if __name__ == "__main__":
    unittest.main()
