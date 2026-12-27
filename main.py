"""WorkLens entry point: window, tray icon and background threads."""
import ctypes
import logging
import logging.handlers
import os
import sys
import threading

from worklens import winapi
from worklens.store import Store, data_dir

HERE = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
UI = os.path.join(HERE, "worklens", "ui")


def page():
    """One self-contained document, so no local web server is needed."""
    def read(name):
        with open(os.path.join(UI, name), encoding="utf-8") as f:
            return f.read()
    return read("index.html").replace('<link rel="stylesheet" href="style.css">', f"<style>{read('style.css')}</style>") \
        .replace('<script src="app.js"></script>', f"<script>{read('app.js')}</script>")


def main():
    single = winapi.SingleInstance("WorkLens")
    if not single.first:
        single.signal()
        return
    logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(name)s %(message)s", handlers=[
        logging.handlers.RotatingFileHandler(os.path.join(data_dir(), "worklens.log"), maxBytes=500_000,
                                             backupCount=1, encoding="utf-8")])
    ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("WorkLens.Desktop")

    import pystray
    import webview
    from PIL import Image

    from worklens.api import Api
    from worklens.report import Scheduler
    from worklens.tracker import Tracker

    store = Store()
    tracker, scheduler = Tracker(store), Scheduler(store)
    quitting = threading.Event()
    box = {}

    def dark():
        theme = store.settings["general"]["theme"]
        return winapi.system_dark() if theme == "system" else theme == "dark"

    def tint():
        try:
            hwnd = box["window"].native.Handle.ToInt64()
            winapi.tint_titlebar(hwnd, dark(), "#121314" if dark() else "#f3f4f5", "#efefef" if dark() else "#191919")
        except Exception:
            logging.getLogger("worklens").exception("title bar")

    def dialog(kind, arg):
        win = box["window"]
        if kind == "save":
            got = win.create_file_dialog(webview.FileDialog.SAVE, save_filename=arg)
        elif kind == "folder":
            got = win.create_file_dialog(webview.FileDialog.FOLDER)
        else:
            got = win.create_file_dialog(webview.FileDialog.OPEN, file_types=(arg,))
        return got if isinstance(got, str) else got[0] if got else None

    def quit_app():
        quitting.set()
        # Let the interface's call return before its window goes away.
        threading.Timer(.2, box["window"].destroy).start()

    api = Api(store, tracker, on_theme=tint, on_quit=quit_app, dialog=dialog)

    def show(*_):
        win = box["window"]
        win.show()
        win.restore()
        tint()

    def ask_quit(*_):
        if api._allowed("quit"):
            quit_app()
        else:
            show()
            box["window"].evaluate_js("App.requestQuit()")

    def closing():
        if quitting.is_set():
            return True
        api._relock()
        threading.Thread(target=box["window"].hide, daemon=True).start()
        return False

    window = webview.create_window("WorkLens", html=page(), js_api=api, width=1240, height=820, min_size=(900, 600),
                                   hidden="--background" in sys.argv, background_color="#121314" if dark() else "#f3f4f5")
    box["window"] = window
    window.events.closing += closing
    window.events.shown += tint

    icon_path = os.path.join(UI, "icon.ico")
    toggle = pystray.MenuItem(
        lambda _: "繼續記錄" if tracker.paused() else "暫停記錄 30 分鐘",
        lambda *_: tracker.resume() if tracker.paused() else api.pause(30),
        enabled=lambda _: tracker.paused() or api._allowed("pause"))
    tray = pystray.Icon("WorkLens", Image.open(icon_path), "WorkLens 正在記錄電腦使用時間", pystray.Menu(
        pystray.MenuItem("開啟 WorkLens", show, default=True), toggle, pystray.Menu.SEPARATOR,
        pystray.MenuItem("結束", ask_quit)))

    def listen():
        while not quitting.is_set():
            if single.wait():
                show()

    tray.run_detached()
    tracker.start()
    scheduler.start()
    threading.Thread(target=listen, daemon=True).start()
    try:
        webview.start(icon=icon_path)
    finally:
        quitting.set()
        scheduler.stop_event.set()
        tracker.shutdown()
        tray.stop()


if __name__ == "__main__":
    main()
