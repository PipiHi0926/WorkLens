"""Report e-mail: HTML body, CSV attachment, delivery and schedule."""
import csv
import io
import logging
import os
import tempfile
import threading
import time
from datetime import date, datetime, timedelta
from html import escape

from .store import parse_hm

log = logging.getLogger("worklens")
HEX = ["#8b8f94", "#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
KIND = {"core": "核心工作", "support": "支援工作", "waste": "非工作", "none": "未分類"}


def human(sec):
    m = round(sec / 60)
    if m < 1:
        return "不到 1 分"
    return f"{m // 60} 小時 {m % 60} 分" if m >= 60 else f"{m} 分"


def pct(x):
    return "<1%" if 0 < x < .005 else f"{x * 100:.0f}%"


def period_dates(period, today=None):
    today = today or date.today()
    if period == "yesterday":
        return today - timedelta(days=1), today - timedelta(days=1)
    if period == "week":
        return today - timedelta(days=6), today
    return today, today


def recipients(text):
    out = [a.strip() for a in text.replace(";", ",").replace("\n", ",").split(",") if a.strip()]
    bad = [a for a in out if a.count("@") != 1 or any(ch.isspace() for ch in a)
           or not all(a.split("@")) or "<" in a]
    if bad:
        raise ValueError(f"收件人格式不正確：{bad[0]}")
    return out


def owner(store):
    return store.settings["general"]["display_name"] or os.environ.get("USERNAME", "使用者")


def subject(store, first, last):
    span = first.isoformat() if first == last else f"{first.isoformat()} 至 {last.isoformat()}"
    return f"電腦使用報表｜{owner(store)}｜{span}"


def build_html(store, first, last):
    """Table layout with inline styles: Outlook renders nothing else reliably."""
    s = store.summary(first, last)
    cats = {c["id"]: c for c in store.categories}
    ink, soft, line = "#191919", "#666666", "#e7e7e7"
    td = f'style="padding:8px 0;border-bottom:1px solid {line};font-size:14px;color:{ink}"'
    num = f'align="right" style="padding:8px 0 8px 16px;border-bottom:1px solid {line};font-size:14px;' \
          f'color:{ink};white-space:nowrap"'

    def bar(share, color):
        width = max(1, round(share * 100))
        rest = f'<td style="font-size:0;line-height:8px">&nbsp;</td>' if width < 100 else ""
        return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>' \
               f'<td width="{width}%" bgcolor="{color}" style="font-size:0;line-height:8px">&nbsp;</td>{rest}</tr></table>'

    def heading(text):
        return f'<tr><td style="padding:32px 0 8px;font-size:16px;font-weight:600;color:{ink}">{text}</td></tr>'

    def table(rows):
        return f'<tr><td><table role="presentation" width="100%" cellpadding="0" cellspacing="0">{"".join(rows)}</table></td></tr>'

    body = []
    if not s["active"]:
        body.append(f'<tr><td style="padding:24px 0;font-size:14px;color:{soft}">這段期間沒有使用紀錄。</td></tr>')
    else:
        notes = [f'核心工作 {pct(s["core"] / s["active"])}']
        if s["peak"]:
            h = s["peak"]["hour"]
            notes.append(f'使用最多的時段 {h:02d}:00–{h + 1:02d}:00，以{escape(cats[s["peak"]["cat"]]["name"])}為主')
        if s["waste_peak"]:
            h = s["waste_peak"]["hour"]
            notes.append(f'非工作最多的時段 {h:02d}:00–{h + 1:02d}:00（{human(s["waste_peak"]["sec"])}）')
        body.append(f'<tr><td style="padding:24px 0 4px;font-size:36px;font-weight:600;color:{ink}">{human(s["active"])}</td></tr>'
                    f'<tr><td style="font-size:14px;line-height:22px;color:{soft}">實際使用時間，另有閒置 {human(s["idle"])}<br>'
                    + "<br>".join(notes) + "</td></tr>")
        body.append(heading("工作類別"))
        body.append(table([
            f'<tr><td {td}>{escape(cats[c["id"]]["name"])}</td>'
            f'<td width="40%" {td}>{bar(c["share"], HEX[cats[c["id"]]["color"]])}</td>'
            f'<td {num}>{human(c["sec"])}</td><td {num}>{pct(c["share"])}</td></tr>'
            for c in sorted(s["cats"], key=lambda c: -c["sec"])]))
        for title, items in (("應用程式", s["apps"]), ("網站", s["sites"])):
            if items:
                body.append(heading(title))
                body.append(table([
                    f'<tr><td {td}>{escape(i["name"])}</td><td {td}><span style="color:{soft}">'
                    f'{"多個類別" if i["mixed"] else escape(cats[i["cat"]]["name"])}</span></td>'
                    f'<td {num}>{human(i["sec"])}</td><td {num}>{pct(i["share"])}</td></tr>' for i in items[:10]]))
    span = first.isoformat() if first == last else f"{first.isoformat()} 至 {last.isoformat()}"
    return (f'<!DOCTYPE html><html lang="zh-Hant"><head><meta charset="utf-8"></head>'
            f'<body style="margin:0;background:#ffffff"><table role="presentation" width="100%" cellpadding="0" cellspacing="0">'
            f'<tr><td align="center" style="padding:32px 16px"><table role="presentation" width="600" cellpadding="0" cellspacing="0" '
            f'style="width:100%;max-width:600px;font-family:\'Segoe UI\',\'Microsoft JhengHei\',sans-serif;text-align:left">'
            f'<tr><td style="font-size:20px;font-weight:600;color:{ink}">{escape(owner(store))}的電腦使用報表</td></tr>'
            f'<tr><td style="padding-top:4px;font-size:14px;color:{soft}">{span}</td></tr>{"".join(body)}'
            f'<tr><td style="padding-top:32px;font-size:12px;line-height:18px;color:{soft}">由 WorkLens 自動產生。'
            f'時間以前景視窗計算，僅代表電腦使用情形，不含離開電腦的工作。</td></tr>'
            f'</table></td></tr></table></body></html>')


def _cell(value):
    """Stop spreadsheet apps from running a recorded title as a formula."""
    text = str(value)
    return "'" + text if text[:1] in ("=", "+", "-", "@", "\t", "\r") else text


def build_csv(store, first, last):
    names = {c["id"]: c["name"] for c in store.categories}
    kinds = {c["id"]: KIND[c["kind"]] for c in store.categories}
    totals = {}
    for i in range((last - first).days + 1):
        d = first + timedelta(days=i)
        start = datetime(d.year, d.month, d.day).timestamp()
        nxt = d + timedelta(days=1)
        for r in store.sessions(start, datetime(nxt.year, nxt.month, nxt.day).timestamp()):
            if r["kind"] == "active":
                key = (d.isoformat(), store.app_name(r["app"]), r["domain"], names[r["cat"]], kinds[r["cat"]])
            else:
                key = (d.isoformat(), "閒置" if r["kind"] == "idle" else "暫停記錄", "", "", "")
            totals[key] = totals.get(key, 0) + r["end"] - r["start"]
    out = io.StringIO()
    wr = csv.writer(out)
    wr.writerow(["使用者", "日期", "應用程式", "網站", "類別", "工作性質", "分鐘"])
    for key, sec in sorted(totals.items(), key=lambda kv: (kv[0][0], -kv[1])):
        wr.writerow([_cell(owner(store)), *map(_cell, key), round(sec / 60, 1)])
    return out.getvalue().encode("utf-8-sig")


# ---------- delivery ----------

def _outlook_app():
    from win32com.client import dynamic
    return dynamic.Dispatch("Outlook.Application")


def _deliver(to, title, html, attachment):
    """Hand one message to the signed-in classic Outlook."""
    import pythoncom
    pythoncom.CoInitialize()  # not undone: a failed call still holds Outlook objects in its traceback
    app = _outlook_app()
    mail = app.CreateItem(0)
    mail.To, mail.Subject, mail.HTMLBody = "; ".join(to), title, html
    if not mail.Recipients.ResolveAll():
        mail.Close(1)  # discard
        raise ValueError("Outlook 無法辨識收件人，請確認地址")
    with tempfile.TemporaryDirectory() as tmp:
        if attachment:
            path = os.path.join(tmp, attachment[0])
            with open(path, "wb") as f:
                f.write(attachment[1])
            mail.Attachments.Add(path)
        mail.Send()
    try:
        app.Session.SendAndReceive(False)  # empties the outbox when Outlook was not open
    except pythoncom.com_error:
        log.warning("Outlook accepted the message but could not start send/receive")


def explain(e):
    if isinstance(e, ValueError):
        return str(e)
    if isinstance(e, ImportError):
        return "缺少 pywin32 套件，無法使用 Outlook"
    code = getattr(e, "hresult", None)
    if code in (-2147221005, -2147221164):  # not registered on this PC
        return "找不到傳統版 Outlook。新版 Outlook 不支援由程式寄信，請切換回傳統版"
    if code in (-2146959355, -2147024891):  # server execution failed, access denied
        return "無法連接 Outlook。請確認 Outlook 已開啟，且與 WorkLens 都不是以系統管理員身分執行"
    if code == -2147467260:  # aborted by the user or by policy
        return "Outlook 拒絕了這次寄送，可能是安全性提示被取消，或公司政策不允許程式寄信"
    info = getattr(e, "excepinfo", None)
    return f"Outlook 寄送失敗：{info[2] if info and info[2] else e}"


def send(store, first, last):
    """Send now. Returns the recipients; raises ValueError with a readable reason."""
    cfg = store.settings["mail"]
    try:
        to = recipients(cfg["recipients"])
        if not to:
            raise ValueError("請先填寫收件人")
        title, html = subject(store, first, last), build_html(store, first, last)
        attachment = (f"worklens-{first.isoformat()}-{last.isoformat()}.csv",
                      build_csv(store, first, last)) if cfg["attach_csv"] else None
        _deliver(to, title, html, attachment)
    except Exception as e:
        log.exception("mail")
        store.run("INSERT INTO mail_log(at,ok,detail) VALUES(?,0,?)", time.time(), explain(e))
        raise ValueError(explain(e)) from e
    store.run("INSERT INTO mail_log(at,ok,detail) VALUES(?,1,?)", time.time(), f"已交由 Outlook 寄給 {', '.join(to)}")
    return to


def due(cfg, now, last_sent):
    """True when a scheduled report should go out at `now`. A missed time is caught up the same day."""
    if not cfg["enabled"] or last_sent == now.date().isoformat():
        return False
    if cfg["freq"] == "weekly" and now.weekday() != cfg["weekday"]:
        return False
    return now.hour * 60 + now.minute >= parse_hm(cfg["time"])


class Scheduler(threading.Thread):
    """Sends due reports and syncs the shared folder."""

    def __init__(self, store):
        super().__init__(daemon=True, name="scheduler")
        self.store, self.stop_event = store, threading.Event()
        self.retry_at = self.sync_at = 0

    def run(self):
        from . import share
        while not self.stop_event.wait(20):
            try:
                now = datetime.now()
                if time.time() >= self.retry_at and due(self.store.settings["mail"], now, self.store.get("last_sent")):
                    try:
                        send(self.store, *period_dates(self.store.settings["mail"]["period"]))
                        self.store.put("last_sent", now.date().isoformat())
                    except ValueError:
                        self.retry_at = time.time() + 900
                if time.time() >= self.sync_at and self.store.settings["share"]["enabled"]:
                    self.sync_at = time.time() + 600
                    share.sync(self.store)
            except Exception:
                log.exception("scheduler")


__all__ = ["Scheduler", "build_csv", "build_html", "due", "period_dates", "recipients", "send", "subject"]
