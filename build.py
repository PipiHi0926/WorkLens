"""Sets WorkLens up with nothing but Python and pip.

    python build.py --check          see whether every package can be obtained; installs nothing
    python build.py --shortcut       no exe: desktop shortcut that runs the source with this Python
    python build.py                  test and build dist/WorkLens.exe
    python build.py --folder         build a folder instead of one file

Package source (can be combined with any of the above):
    --wheels DIR     a folder of .whl files, no network
    --index URL      this package index
    --current-env    the packages already installed for this Python
    --work DIR       where to keep the environment (default .build)
"""
import argparse
import os
import struct
import subprocess
import sys
import venv

ROOT = os.path.dirname(os.path.abspath(__file__))
MODULES = ["webview", "clr", "pystray", "PIL", "comtypes", "win32com.client", "pythoncom"]
LOAD = """
import importlib, sys
bad = []
for name in sys.argv[1:]:
    try:
        importlib.import_module(name)
    except Exception as e:
        bad.append(f"{name}: {e}")
print("\\n".join(bad) or "OK")
sys.exit(bool(bad))
"""
# comtypes creates its "gen" folder and imports it at once, which fails on network drives that
# report folder changes late. Creating it first and dropping Python's folder cache avoids that.
BINDINGS = """
import importlib, os, comtypes
gen = os.path.join(comtypes.__path__[0], "gen")
try:
    os.makedirs(gen, exist_ok=True)
    open(os.path.join(gen, "__init__.py"), "a").close()
except OSError:
    pass  # read-only install: comtypes falls back to a folder in the user profile
importlib.invalidate_caches()
import comtypes.client
comtypes.client.GetModule("UIAutomationCore.dll")
"""
SHORTCUT = """
import os, sys
from win32com.client import dynamic
shell = dynamic.Dispatch("WScript.Shell")
root, folder = sys.argv[1], sys.argv[2] or shell.SpecialFolders("Desktop")
path = os.path.join(folder, "WorkLens.lnk")
link = shell.CreateShortcut(path)
link.TargetPath = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
link.Arguments = '"' + os.path.join(root, "main.py") + '"'
link.WorkingDirectory = root
link.IconLocation = os.path.join(root, "worklens", "ui", "icon.ico")
link.Save()
print(path)
"""


def fail(text):
    sys.exit(f"\n[失敗] {text}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--check", action="store_true")
    ap.add_argument("--shortcut", nargs="?", const="", metavar="DIR", help="folder for the shortcut (default desktop)")
    ap.add_argument("--folder", action="store_true")
    ap.add_argument("--wheels", metavar="DIR")
    ap.add_argument("--index", metavar="URL")
    ap.add_argument("--current-env", action="store_true")
    ap.add_argument("--work", metavar="DIR", default=os.path.join(ROOT, ".build"))
    a = ap.parse_args()
    exe, work = a.shortcut is None, os.path.abspath(a.work)

    if sys.platform != "win32":
        fail("只能在 Windows 上執行")
    if sys.version_info < (3, 10):
        fail(f"需要 Python 3.10 以上，目前是 {sys.version.split()[0]}")
    if struct.calcsize("P") != 8:
        fail("需要 64 位元的 Python")
    if len(work) > 120 and not a.current_env:  # installed files add up to 136 characters; Windows stops at 260
        fail(f"資料夾路徑太長（{work}），請把專案移到較短的位置，例如 C:\\WorkLens")
    print(f"Python {sys.version.split()[0]}  {sys.executable}")

    env = {**os.environ, "PIP_DISABLE_PIP_VERSION_CHECK": "1", "PYTHONUTF8": "1"}
    site_config = os.path.join(sys.base_prefix, "pip.ini")
    if os.path.exists(site_config) and "PIP_CONFIG_FILE" not in env:
        env["PIP_CONFIG_FILE"] = site_config  # a virtual environment does not inherit this one

    def run(step, cmd, hint):
        print(f"\n== {step}", flush=True)
        if subprocess.run(cmd, cwd=ROOT, env=env).returncode:
            fail(hint)

    py = sys.executable
    if not a.current_env:
        home = os.path.join(work, "venv")
        py = os.path.join(home, "Scripts", "python.exe")
        if not os.path.exists(os.path.join(home, "Lib", "site-packages", "pip")):
            print("\n== 建立獨立環境", flush=True)
            try:
                venv.create(home, with_pip=True, clear=os.path.exists(home))
            except (OSError, subprocess.CalledProcessError) as e:
                fail(f"無法建立獨立環境：{e}")
        pip = [py, "-m", "pip", "install", "-r", "requirements-exe.txt" if exe else "requirements.txt"]
        if a.wheels:
            pip += ["--no-index", "--find-links", os.path.abspath(a.wheels)]
        if a.index:
            pip += ["--index-url", a.index]
        if a.check:
            run("檢查套件來源", pip + ["--dry-run", "--ignore-installed"],
                "上方訊息列出了取不到的套件，請向 IT 申請加入內部套件庫")
            print("\n[完成] 所有套件都能取得，拿掉 --check 就會開始建置")
            return
        run("安裝套件", pip, "套件安裝失敗，請加上 --check 確認缺少哪些")

    run("確認套件可載入", [py, "-c", LOAD, *MODULES, *["PyInstaller"] * exe], "上方列出的套件無法載入")
    if a.check:
        print("\n[完成] 目前環境的套件齊全，拿掉 --check 就會開始建置")
        return
    run("執行測試", [py, os.path.join("tests", "test_core.py")], "測試未通過")
    # comtypes writes its Windows bindings on first use; do it now so they are packaged.
    run("產生系統介面", [py, "-c", BINDINGS],
        "無法產生 UI Automation 介面")

    if not exe:
        run("建立捷徑", [py, "-c", SHORTCUT, ROOT, a.shortcut and os.path.abspath(a.shortcut)], "無法建立捷徑")
        print("\n[完成] 請用捷徑開啟 WorkLens。之後不要移動或刪除這個資料夾")
        return

    ui = os.path.join(ROOT, "worklens", "ui")
    unused = ("tkinter", "numpy", "PyQt5", "PyQt6", "PySide2", "PySide6", "pandas", "matplotlib")
    run("打包", [py, "-m", "PyInstaller", "--noconfirm", "--clean", "--log-level", "WARN",
                 "--onedir" if a.folder else "--onefile", "--windowed", "--name", "WorkLens",
                 "--icon", os.path.join(ui, "icon.ico"), "--add-data", f"{ui}{os.pathsep}worklens/ui",
                 "--hidden-import", "comtypes.gen.UIAutomationClient", "--hidden-import", "win32timezone",
                 *[x for m in unused for x in ("--exclude-module", m)],
                 "--distpath", os.path.join(ROOT, "dist"), "--workpath", os.path.join(work, "work"),
                 "--specpath", work, "main.py"],
        "打包失敗。若上方出現「病毒」或錯誤 225，是防毒軟體攔截，請洽 IT，或改用 python build.py --shortcut。\n"
        "若是檔案使用中，請先結束正在執行的 WorkLens")
    out = os.path.join(ROOT, "dist", *["WorkLens"] * a.folder, "WorkLens.exe")
    if not os.path.exists(out):
        fail("打包完成但找不到執行檔，可能被防毒軟體隔離，請洽 IT，或改用 python build.py --shortcut")
    print(f"\n[完成] {out}")


if __name__ == "__main__":
    main()
