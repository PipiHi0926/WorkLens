"""Development only: serves the interface in a browser with generated sample data.

python tools/devserver.py <empty data folder>
Never packaged: it exposes the API without a window, on 127.0.0.1 only.
"""
import json
import os
import random
import sys
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)
os.environ["WORKLENS_DATA"] = os.path.abspath(sys.argv[1])

from worklens.api import Api  # noqa: E402
from worklens.store import Store, day_start  # noqa: E402
from worklens.tracker import Tracker  # noqa: E402

PORT = 8765
UI = os.path.join(ROOT, "worklens", "ui")
SHIM = """<script>window.pywebview={api:new Proxy({},{get:(_,n)=>(...a)=>fetch('/api/'+n,{method:'POST',
headers:{'Content-Type':'application/json'},body:JSON.stringify(a)}).then(r=>r.json())})}</script>"""
WORK = [("EXCEL.EXE", "", "產線日報.xlsx - Excel", 16), ("POWERPNT.EXE", "", "週會簡報.pptx - PowerPoint", 14),
        ("OUTLOOK.EXE", "", "收件匣 - Outlook", 13), ("ms-teams.exe", "", "每日站會 | Microsoft Teams", 9),
        ("msedge.exe", "mes.factory.example", "MES 報工", 14), ("msedge.exe", "sharepoint.com", "SOP 文件庫", 8),
        ("msedge.exe", "chatgpt.com", "ChatGPT", 5), ("claude.exe", "", "Claude", 5), ("Code.exe", "", "macro.py", 5),
        ("msedge.exe", "youtube.com", "YouTube", 5), ("msedge.exe", "news.example.com", "新聞", 3),
        ("explorer.exe", "", "下載", 3)]
NAMES = {"EXCEL.EXE": "Microsoft Excel", "POWERPNT.EXE": "Microsoft PowerPoint", "OUTLOOK.EXE": "Microsoft Outlook",
         "ms-teams.exe": "Microsoft Teams", "msedge.exe": "Microsoft Edge", "claude.exe": "Claude",
         "Code.exe": "Visual Studio Code", "explorer.exe": "Windows 檔案總管"}


def sample(store):
    rng = random.Random(7)
    for app, name in NAMES.items():
        store.remember_app(app, name, "")
    store.save_rule("site", "mes.factory.example", "sys")
    rows = []
    for back in range(30):
        d = date.today() - timedelta(days=back)
        if back and d.weekday() > 4:
            continue
        t, end = day_start(d) + 8.4 * 3600, day_start(d) + (17.6 + rng.random()) * 3600
        if not back:
            end = max(min(end, datetime.now().timestamp()), day_start(d) + 11 * 3600)
        while t < end:
            hour = (t - day_start(d)) / 3600
            if 12 <= hour < 12.9:
                kind, app, dom, title, n = "idle", "", "", "", 50 * 60
            else:
                app, dom, title, _ = rng.choices(WORK, [w[3] * (4 if w[1] == "youtube.com" and 13 < hour < 14 else 1)
                                                        for w in WORK])[0]
                kind, n = "active", rng.expovariate(1 / 420) + 20
                if rng.random() < .05:
                    kind, app, dom, title = "idle", "", "", ""
            stop = min(end, t + n)
            rows.append((t, stop, kind, app, dom, dom, title))
            t = stop
    with store.lock, store.db:
        store.db.executemany("INSERT INTO sessions(start,end,kind,app,domain,url,title) VALUES(?,?,?,?,?,?,?)", rows)


class Handler(BaseHTTPRequestHandler):
    api = None

    def reply(self, body, kind):
        self.send_response(200)
        self.send_header("Content-Type", kind + "; charset=utf-8")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        name = {"/": "index.html", "/style.css": "style.css", "/app.js": "app.js"}.get(self.path)
        if not name:
            return self.send_error(404)
        with open(os.path.join(UI, name), encoding="utf-8") as f:
            text = f.read()
        if name == "index.html":
            text = text.replace('<script src', SHIM + '<script src')
        self.reply(text.encode(), {"html": "text/html", "css": "text/css"}.get(name.split(".")[-1], "text/javascript"))

    def do_POST(self):
        name = self.path.removeprefix("/api/")
        args = json.loads(self.rfile.read(int(self.headers["Content-Length"])) or "[]")
        if name.startswith("_") or self.headers.get("Origin") != f"http://localhost:{PORT}":
            return self.send_error(403)
        self.reply(json.dumps(getattr(self.api, name)(*args), ensure_ascii=False).encode(), "application/json")

    def log_message(self, *_):
        pass


if __name__ == "__main__":
    db = Store()
    if not db.rows("SELECT 1 FROM sessions LIMIT 1"):
        sample(db)
    Handler.api = Api(db, Tracker(db), dialog=lambda kind, arg: os.path.join(sys.argv[1], arg) if kind == "save" else None)
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
