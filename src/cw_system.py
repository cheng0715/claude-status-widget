# -*- coding: utf-8 -*-
"""Windows 系統功能：系統通知、全螢幕偵測、全域快捷鍵、開資料夾 / VS Code / Claude。"""
import ctypes
import ctypes.wintypes as wt
import os
import shutil
import subprocess
import threading

IS_WIN = os.name == "nt"
NO_WINDOW = 0x08000000

# ---------------------------------------------------------------- 系統通知
_TOAST_PS = r"""
$ErrorActionPreference = 'Stop'
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] | Out-Null
[Windows.Data.Xml.Dom.XmlDocument, Windows.Data.Xml.Dom.XmlDocument, ContentType = WindowsRuntime] | Out-Null
$t = [Security.SecurityElement]::Escape($env:CW_TITLE)
$b = [Security.SecurityElement]::Escape($env:CW_BODY)
$xml = New-Object Windows.Data.Xml.Dom.XmlDocument
$xml.LoadXml("<toast><visual><binding template='ToastGeneric'><text>$t</text><text>$b</text></binding></visual></toast>")
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($xml))
"""


def toast(title, body):
    if not IS_WIN:
        return
    env = dict(os.environ, CW_TITLE=str(title)[:120], CW_BODY=str(body)[:300])
    try:
        subprocess.Popen(["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", _TOAST_PS],
                         env=env, creationflags=NO_WINDOW,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass


# ---------------------------------------------------------------- 全螢幕偵測
if IS_WIN:
    _u32 = ctypes.windll.user32
    _u32.GetForegroundWindow.restype = wt.HWND
    _u32.MonitorFromWindow.restype = wt.HANDLE


class _MI(ctypes.Structure):
    _fields_ = [("cbSize", wt.DWORD), ("rcMonitor", wt.RECT), ("rcWork", wt.RECT), ("dwFlags", wt.DWORD)]


# 這些程式的大視窗不算「全螢幕遊戲／影片」：Claude app 本身、檔案總管
NEVER_FULLSCREEN = {"claude.exe", "explorer.exe", "python.exe", "pythonw.exe"}
_name_cache = {}


def _proc_name(pid):
    if pid in _name_cache:
        return _name_cache[pid]
    name = ""
    try:
        k = ctypes.windll.kernel32
        h = k.OpenProcess(0x1000, False, pid)
        if h:
            buf = ctypes.create_unicode_buffer(520)
            n = wt.DWORD(520)
            if k.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(n)):
                name = os.path.basename(buf.value).lower()
            k.CloseHandle(h)
    except Exception:
        pass
    if len(_name_cache) > 500:
        _name_cache.clear()
    _name_cache[pid] = name
    return name


class _PT(ctypes.Structure):
    _fields_ = [("x", ctypes.c_long), ("y", ctypes.c_long)]


def foreground_is_own():
    """前景視窗是不是這個程式自己的（例如正在開的選單）。"""
    if not IS_WIN:
        return False
    try:
        h = _u32.GetForegroundWindow()
        if not h:
            return False
        pid = wt.DWORD()
        _u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        return pid.value == os.getpid()
    except Exception:
        return False


def foreground_is_fullscreen(x=None, y=None):
    """前景視窗是否為真正的全螢幕（不是最大化），且和 (x, y) 在同一個螢幕上。"""
    if not IS_WIN:
        return False
    try:
        h = _u32.GetForegroundWindow()
        if not h or _u32.IsZoomed(h):
            return False
        cls = ctypes.create_unicode_buffer(64)
        _u32.GetClassNameW(h, cls, 64)
        if cls.value in ("Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd"):
            return False
        pid = wt.DWORD()
        _u32.GetWindowThreadProcessId(h, ctypes.byref(pid))
        if pid.value == os.getpid():
            return False
        if _proc_name(pid.value) in NEVER_FULLSCREEN:
            return False
        r = wt.RECT()
        if not _u32.GetWindowRect(h, ctypes.byref(r)):
            return False
        mon = _u32.MonitorFromWindow(h, 2)
        if x is not None:
            _u32.MonitorFromPoint.restype = wt.HANDLE
            if _u32.MonitorFromPoint(_PT(int(x), int(y)), 2) != mon:
                return False
        mi = _MI()
        mi.cbSize = ctypes.sizeof(_MI)
        if not _u32.GetMonitorInfoW(mon, ctypes.byref(mi)):
            return False
        m = mi.rcMonitor
        return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
    except Exception:
        return False


# ---------------------------------------------------------------- 全域快捷鍵
MOD_ALT, MOD_CONTROL, MOD_NOREPEAT = 0x1, 0x2, 0x4000
WM_HOTKEY = 0x0312


def start_hotkey(callback, vk=ord("C"), mods=MOD_CONTROL | MOD_ALT):
    """在背景執行緒註冊快捷鍵。回傳 threading.Event，.ok 屬性表示是否註冊成功。"""
    ready = threading.Event()
    ready.ok = False
    if not IS_WIN:
        ready.set()
        return ready

    def loop():
        ok = bool(_u32.RegisterHotKey(None, 1, mods | MOD_NOREPEAT, vk))
        ready.ok = ok
        ready.set()
        if not ok:
            return
        msg = wt.MSG()
        while _u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == WM_HOTKEY:
                try:
                    callback()
                except Exception:
                    pass

    threading.Thread(target=loop, daemon=True).start()
    ready.wait(2)
    return ready


# ---------------------------------------------------------------- 快速開啟
def open_folder(path):
    if path and os.path.isdir(path):
        os.startfile(path)


_code = None


def vscode_path():
    global _code
    if _code is None:
        _code = shutil.which("code") or ""
    return _code


def open_vscode(path):
    c = vscode_path()
    if c and path and os.path.isdir(path):
        subprocess.Popen(["cmd", "/c", c, path], creationflags=NO_WINDOW)


def open_claude():
    try:
        os.startfile("claude://")
    except Exception:
        pass
