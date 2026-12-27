"""Thin ctypes layer over the Windows APIs WorkLens needs."""
import base64
import ctypes
import io
import os
import re
import sys
import time
import winreg
from ctypes import wintypes as w

user32 = ctypes.WinDLL("user32", use_last_error=True)
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
version = ctypes.WinDLL("version")
gdi32 = ctypes.WinDLL("gdi32")
dwmapi = ctypes.WinDLL("dwmapi")

ENUMPROC = ctypes.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)


def _sig(fn, res, *args):
    fn.restype, fn.argtypes = res, args


class LASTINPUTINFO(ctypes.Structure):
    _fields_ = [("cbSize", w.UINT), ("dwTime", w.DWORD)]


class BITMAPINFOHEADER(ctypes.Structure):
    _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG),
                ("biPlanes", w.WORD), ("biBitCount", w.WORD), ("biCompression", w.DWORD),
                ("biSizeImage", w.DWORD), ("biXPelsPerMeter", w.LONG),
                ("biYPelsPerMeter", w.LONG), ("biClrUsed", w.DWORD), ("biClrImportant", w.DWORD)]


_sig(user32.GetForegroundWindow, w.HWND)
_sig(user32.GetWindowTextW, ctypes.c_int, w.HWND, w.LPWSTR, ctypes.c_int)
_sig(user32.GetWindowThreadProcessId, w.DWORD, w.HWND, ctypes.POINTER(w.DWORD))
_sig(user32.EnumChildWindows, w.BOOL, w.HWND, ENUMPROC, w.LPARAM)
_sig(user32.GetLastInputInfo, w.BOOL, ctypes.POINTER(LASTINPUTINFO))
_sig(user32.PrivateExtractIconsW, w.UINT, w.LPCWSTR, ctypes.c_int, ctypes.c_int, ctypes.c_int,
     ctypes.POINTER(w.HICON), ctypes.POINTER(w.UINT), w.UINT, w.UINT)
_sig(user32.DestroyIcon, w.BOOL, w.HICON)
_sig(user32.DrawIconEx, w.BOOL, w.HDC, ctypes.c_int, ctypes.c_int, w.HICON, ctypes.c_int,
     ctypes.c_int, w.UINT, w.HBRUSH, w.UINT)
_sig(user32.GetDC, w.HDC, w.HWND)
_sig(user32.ReleaseDC, ctypes.c_int, w.HWND, w.HDC)
_sig(kernel32.GetTickCount, w.DWORD)
_sig(kernel32.OpenProcess, w.HANDLE, w.DWORD, w.BOOL, w.DWORD)
_sig(kernel32.CloseHandle, w.BOOL, w.HANDLE)
_sig(kernel32.QueryFullProcessImageNameW, w.BOOL, w.HANDLE, w.DWORD, w.LPWSTR, ctypes.POINTER(w.DWORD))
_sig(kernel32.CreateMutexW, w.HANDLE, ctypes.c_void_p, w.BOOL, w.LPCWSTR)
_sig(kernel32.CreateEventW, w.HANDLE, ctypes.c_void_p, w.BOOL, w.BOOL, w.LPCWSTR)
_sig(kernel32.SetEvent, w.BOOL, w.HANDLE)
_sig(kernel32.WaitForSingleObject, w.DWORD, w.HANDLE, w.DWORD)
_sig(version.GetFileVersionInfoSizeW, w.DWORD, w.LPCWSTR, ctypes.POINTER(w.DWORD))
_sig(version.GetFileVersionInfoW, w.BOOL, w.LPCWSTR, w.DWORD, w.DWORD, ctypes.c_void_p)
_sig(version.VerQueryValueW, w.BOOL, ctypes.c_void_p, w.LPCWSTR, ctypes.POINTER(ctypes.c_void_p),
     ctypes.POINTER(w.UINT))
_sig(gdi32.CreateCompatibleDC, w.HDC, w.HDC)
_sig(gdi32.CreateDIBSection, w.HBITMAP, w.HDC, ctypes.POINTER(BITMAPINFOHEADER), w.UINT,
     ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD)
_sig(gdi32.SelectObject, w.HGDIOBJ, w.HDC, w.HGDIOBJ)
_sig(gdi32.DeleteObject, w.BOOL, w.HGDIOBJ)
_sig(gdi32.DeleteDC, w.BOOL, w.HDC)
_sig(dwmapi.DwmSetWindowAttribute, ctypes.c_long, w.HWND, w.DWORD, ctypes.c_void_p, w.DWORD)


# ---------- foreground window ----------

def _pid(hwnd):
    pid = w.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def _image_path(pid):
    handle = kernel32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return ""
    try:
        size = w.DWORD(1024)
        buf = ctypes.create_unicode_buffer(size.value)
        ok = kernel32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size))
        return buf.value if ok else ""
    finally:
        kernel32.CloseHandle(handle)


def foreground():
    """(hwnd, exe path, title) of the window in use, or None when there is none."""
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    pid = _pid(hwnd)
    path = _image_path(pid)
    if os.path.basename(path).lower() == "applicationframehost.exe":
        # Store apps are hosted in a frame; the real process owns a child window.
        found = []

        def visit(child, _):
            cpid = _pid(child)
            if cpid and cpid != pid:
                found.append(cpid)
                return False
            return True
        user32.EnumChildWindows(hwnd, ENUMPROC(visit), 0)
        if found:
            path = _image_path(found[0]) or path
    buf = ctypes.create_unicode_buffer(512)
    user32.GetWindowTextW(hwnd, buf, 512)
    return hwnd, path, buf.value


def idle_seconds():
    info = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    if not user32.GetLastInputInfo(ctypes.byref(info)):
        return 0
    return ((kernel32.GetTickCount() - info.dwTime) & 0xFFFFFFFF) / 1000


def file_description(path):
    """Friendly product name stored in the exe ("Microsoft Excel")."""
    try:
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return ""
        data = ctypes.create_string_buffer(size)
        version.GetFileVersionInfoW(path, 0, size, data)
        ptr, length = ctypes.c_void_p(), w.UINT()
        langs = ["040904b0", "040404b0", "000004b0"]
        if version.VerQueryValueW(data, "\\VarFileInfo\\Translation", ctypes.byref(ptr),
                                  ctypes.byref(length)) and length.value >= 4:
            pair = ctypes.cast(ptr, ctypes.POINTER(w.WORD))
            langs.insert(0, f"{pair[0]:04x}{pair[1]:04x}")
        for lang in langs:
            if version.VerQueryValueW(data, f"\\StringFileInfo\\{lang}\\FileDescription",
                                      ctypes.byref(ptr), ctypes.byref(length)) and length.value:
                name = ctypes.wstring_at(ptr.value, length.value).split("\0")[0].strip()
                if name:
                    return name[:60]
    except OSError:
        pass
    return ""


def icon_data_uri(path, size=48):
    """The exe's own icon as a PNG data URI ('' when it has none)."""
    from PIL import Image
    icon = w.HICON()
    if not path or user32.PrivateExtractIconsW(path, 0, size, size, ctypes.byref(icon), None, 1, 0) != 1 \
            or not icon.value:
        return ""
    screen = user32.GetDC(None)
    dc = gdi32.CreateCompatibleDC(screen)
    head = BITMAPINFOHEADER(ctypes.sizeof(BITMAPINFOHEADER), size, -size, 1, 32)
    bits = ctypes.c_void_p()
    bmp = gdi32.CreateDIBSection(dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
    try:
        if not bmp:
            return ""
        old = gdi32.SelectObject(dc, bmp)
        user32.DrawIconEx(dc, 0, 0, icon, size, size, 0, None, 3)
        gdi32.GdiFlush()
        raw = ctypes.string_at(bits, size * size * 4)
        gdi32.SelectObject(dc, old)
        img = Image.frombuffer("RGBA", (size, size), raw, "raw", "BGRA", 0, 1)
        if not img.getchannel("A").getbbox():  # legacy icons carry no alpha
            img.putalpha(255)
        out = io.BytesIO()
        img.save(out, "PNG")
        return "data:image/png;base64," + base64.b64encode(out.getvalue()).decode()
    finally:
        if bmp:
            gdi32.DeleteObject(bmp)
        gdi32.DeleteDC(dc)
        user32.ReleaseDC(None, screen)
        user32.DestroyIcon(icon)


# ---------- browser address bar (UI Automation) ----------

BROWSERS = {"chrome.exe", "msedge.exe", "brave.exe", "vivaldi.exe", "opera.exe", "firefox.exe",
            "chromium.exe", "arc.exe", "whale.exe"}
_HOST = re.compile(r"^(?:[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?\.)*[a-z0-9_](?:[a-z0-9_-]*[a-z0-9_])?(?::\d+)?$")


def parse_address(text):
    """'https://www.a.com/x?q=1' -> ('a.com', 'a.com/x'). Query and fragment are never kept."""
    text = (text or "").strip()
    m = re.match(r"^([a-z][a-z0-9+.-]*)://(.*)$", text, re.I)
    scheme, rest = (m.group(1).lower(), m.group(2)) if m else ("", text)
    if scheme and scheme not in ("http", "https"):
        return "", ""
    rest = re.split(r"[?#]", rest, maxsplit=1)[0]
    host, _, path = rest.partition("/")
    host = host.rsplit("@", 1)[-1].lower()
    if host.startswith("www."):
        host = host[4:]
    # A lone word is a search being typed, unless a scheme, port or path marks it as an intranet host.
    if not _HOST.match(host) or ("." not in host and ":" not in host and not scheme and not path
                                 and host != "localhost"):
        return "", ""
    return host, (host + "/" + path).rstrip("/")


class AddressReader:
    """Reads the address bar. Create and use on one thread."""

    def __init__(self):
        import comtypes
        import comtypes.client
        comtypes.CoInitialize()
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as uia
        self.uia = uia
        try:
            self.auto = comtypes.client.CreateObject(uia.CUIAutomation8, interface=uia.IUIAutomation2)
            self.auto.ConnectionTimeout = 1500
            self.auto.TransactionTimeout = 1500
        except Exception:
            self.auto = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)
        self.bars = {}    # hwnd -> address bar element
        self.misses = {}  # hwnd -> when the lookup last failed
        self.last = {}    # hwnd -> (title, address)

    def _find(self, hwnd):
        root = self.auto.ElementFromHandle(hwnd)
        make = self.auto.CreatePropertyCondition
        for prop, value in ((self.uia.UIA_ClassNamePropertyId, "OmniboxViewViews"),
                            (self.uia.UIA_AutomationIdPropertyId, "urlbar-input"),
                            (self.uia.UIA_AcceleratorKeyPropertyId, "Ctrl+L")):
            el = root.FindFirst(self.uia.TreeScope_Descendants, make(prop, value))
            if el:
                return el
        return None

    def read(self, hwnd, title):
        """(domain, address) for the active tab."""
        old_title, old = self.last.get(hwnd, ("", ("", "")))
        try:
            bar = self.bars.get(hwnd)
            if bar is None:
                if time.monotonic() - self.misses.get(hwnd, -99) < 15:
                    return "", ""
                bar = self._find(hwnd)
                if bar is None:
                    self.misses[hwnd] = time.monotonic()
                    return "", ""
                if len(self.bars) > 40:
                    self.bars.clear()
                    self.last.clear()
                    self.misses.clear()
                self.bars[hwnd] = bar
            if bar.CurrentHasKeyboardFocus and old[0] and old_title == title:
                return old  # the user is typing; the page has not changed yet
            value = bar.GetCurrentPropertyValue(self.uia.UIA_ValueValuePropertyId)
            found = parse_address(value)
            self.last[hwnd] = (title, found)
            return found
        except Exception:
            self.bars.pop(hwnd, None)
            return old if old_title == title else ("", "")


# ---------- startup, window chrome ----------

_RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"


def startup_command():
    if getattr(sys, "frozen", False):
        return f'"{sys.executable}" --background'
    pyw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
    main = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "main.py")
    return f'"{pyw}" "{main}" --background'


def autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
            return winreg.QueryValueEx(key, "WorkLens")[0] == startup_command()
    except OSError:
        return False


def set_autostart(on):
    with winreg.CreateKey(winreg.HKEY_CURRENT_USER, _RUN) as key:
        if on:
            winreg.SetValueEx(key, "WorkLens", 0, winreg.REG_SZ, startup_command())
        else:
            try:
                winreg.DeleteValue(key, "WorkLens")
            except FileNotFoundError:
                pass


def system_dark():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER,
                            r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return False


def tint_titlebar(hwnd, dark, background, text):
    """Paint the native title bar in the app's own colour, keeping snap and resize."""
    def put(attr, value):
        v = ctypes.c_int(value)
        dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(v), 4)

    def bgr(hexa):
        r, g, b = (int(hexa[i:i + 2], 16) for i in (1, 3, 5))
        return b << 16 | g << 8 | r
    put(20, int(dark))
    put(35, bgr(background))
    put(36, bgr(text))


class SingleInstance:
    """The first copy waits for a signal; later copies send it and exit."""

    def __init__(self, name):
        self.event = kernel32.CreateEventW(None, False, False, f"Local\\{name}.show")
        self.mutex = kernel32.CreateMutexW(None, False, f"Local\\{name}")
        self.first = ctypes.get_last_error() != 183

    def signal(self):
        kernel32.SetEvent(self.event)

    def wait(self):
        return kernel32.WaitForSingleObject(self.event, 1000) == 0
