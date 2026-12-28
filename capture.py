import ctypes
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import urllib.request
import wave
import winreg
from ctypes import wintypes
from datetime import datetime
from tkinter import filedialog

import numpy as np
import pystray
import soundcard as sc
from PIL import Image, ImageDraw, ImageGrab, ImageTk
from pystray import _win32 as tray_backend

import tray_menu
from tray_menu import SEPARATOR, Row

APP_NAME = "ScreenCapture"
APP_VERSION = "1.4.4"
GITHUB_REPO = "sovereignbrains-usa/ScreenCapture"
FRAMERATE = "50"
ENCODE_ARGS = ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]

CONFIG_DIR = os.path.join(os.environ.get("APPDATA", os.path.expanduser("~")), APP_NAME)
CONFIG_PATH = os.path.join(CONFIG_DIR, "config.json")
LOG_PATH = os.path.join(CONFIG_DIR, "app.log")
FFMPEG_LOG = os.path.join(CONFIG_DIR, "ffmpeg.log")

DEFAULTS = {
    "screenshot_hotkey": "print screen",
    "record_hotkey": "ctrl+print screen",
    "screenshot_dir": os.path.join(os.path.expanduser("~"), "Desktop", "Capture", "Screenshots"),
    "video_dir": os.path.join(os.path.expanduser("~"), "Desktop", "Capture", "Recordings"),
    "notifications": True,
}

HOTKEY_LABELS = {"print screen": "PrtScn", "ctrl": "Ctrl", "alt": "Alt", "shift": "Shift", "win": "Win"}

user32 = ctypes.WinDLL("user32", use_last_error=True)

FLASHW_STOP = 0
FLASHW_TRAY = 2
FLASHW_TIMER = 4


class MONITORINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


class FLASHWINFO(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.UINT),
        ("hwnd", wintypes.HWND),
        ("dwFlags", wintypes.DWORD),
        ("uCount", wintypes.UINT),
        ("dwTimeout", wintypes.DWORD),
    ]
kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)

kernel32.GlobalAlloc.restype = ctypes.c_void_p
kernel32.GlobalAlloc.argtypes = [ctypes.c_uint, ctypes.c_size_t]
kernel32.GlobalLock.restype = ctypes.c_void_p
kernel32.GlobalLock.argtypes = [ctypes.c_void_p]
kernel32.GlobalUnlock.argtypes = [ctypes.c_void_p]
kernel32.CreateMutexW.restype = ctypes.c_void_p
kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_bool, ctypes.c_wchar_p]
user32.SetClipboardData.restype = ctypes.c_void_p
user32.SetClipboardData.argtypes = [ctypes.c_uint, ctypes.c_void_p]
user32.RegisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int, wintypes.UINT, wintypes.UINT]
user32.RegisterHotKey.restype = wintypes.BOOL
user32.UnregisterHotKey.argtypes = [wintypes.HWND, ctypes.c_int]
user32.UnregisterHotKey.restype = wintypes.BOOL
user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
user32.GetMessageW.restype = ctypes.c_int
user32.PeekMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT, wintypes.UINT]
user32.PeekMessageW.restype = wintypes.BOOL
user32.PostThreadMessageW.argtypes = [wintypes.DWORD, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
user32.PostThreadMessageW.restype = wintypes.BOOL
user32.AllowSetForegroundWindow.argtypes = [wintypes.DWORD]
user32.AllowSetForegroundWindow.restype = wintypes.BOOL
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.SetForegroundWindow.restype = wintypes.BOOL
user32.SetWindowPos.argtypes = [
    wintypes.HWND, wintypes.HWND, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, wintypes.UINT,
]
user32.SetWindowPos.restype = wintypes.BOOL
user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_ulonglong, wintypes.UINT, ctypes.c_void_p]
user32.SetTimer.restype = ctypes.c_ulonglong
user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_ulonglong]
user32.KillTimer.restype = wintypes.BOOL
user32.FlashWindowEx.argtypes = [ctypes.POINTER(FLASHWINFO)]
user32.FlashWindowEx.restype = wintypes.BOOL
user32.GetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int]
user32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
user32.SetWindowLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_ssize_t]
user32.SetWindowLongPtrW.restype = ctypes.c_ssize_t
WindowProc = ctypes.WINFUNCTYPE(
    ctypes.c_ssize_t, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
)
user32.CallWindowProcW.argtypes = [
    ctypes.c_void_p, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM
]
user32.CallWindowProcW.restype = ctypes.c_ssize_t
user32.GetForegroundWindow.restype = wintypes.HWND
user32.IsIconic.argtypes = [wintypes.HWND]
user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]
user32.MonitorFromWindow.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.c_void_p]
user32.GetParent.argtypes = [wintypes.HWND]
user32.GetParent.restype = wintypes.HWND
kernel32.GetCurrentThreadId.restype = wintypes.DWORD

ASFW_ANY = 0xFFFFFFFF
HWND_TOPMOST = wintypes.HWND(-1)
HOTKEY_TIMER_ID = 1
HOTKEY_TIMER_MS = 3000
HOTKEY_FORCE_EVERY = 60.0
WM_TIMER = 0x0113
GWL_EXSTYLE = -20
GWLP_WNDPROC = -4
WM_MOUSEACTIVATE = 0x0021
MA_NOACTIVATE = 3
GWLP_HWNDPARENT = -8
WS_EX_APPWINDOW = 0x00040000
WS_EX_TOOLWINDOW = 0x00000080
WS_EX_NOACTIVATE = 0x08000000
VK_ESCAPE = 0x1B
SWP_NOSIZE = 0x0001
SWP_NOMOVE = 0x0002
SWP_NOZORDER = 0x0004
SWP_NOACTIVATE = 0x0010
SWP_FRAMECHANGED = 0x0020
SWP_SHOWWINDOW = 0x0040
SW_HIDE = 0
SW_SHOWMINNOACTIVE = 7


def app_dir():
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


FFMPEG = os.path.join(app_dir(), "ffmpeg.exe")

cfg = dict(DEFAULTS)
state = {
    "proc": None,
    "backend": None,
    "err_files": [],
    "audio": None,
    "paths": None,
    "update": None,
    "update_note": "",
    "autostart": None,
    "record_started": 0.0,
}
toggle_lock = threading.Lock()
select_lock = threading.Lock()
icon = None


def log(msg):
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass


def notify(message, important=False):
    """important — отказ или ответ на прямую просьбу: виден и при выключенных уведомлениях,
    иначе нажатие выглядит так, будто ничего не произошло."""
    if not important and not cfg.get("notifications", True):
        return
    if not important and fullscreen_game():
        return
    try:
        if icon is not None:
            icon.notify(message, APP_NAME)
    except Exception:
        pass


def load_config():
    global cfg
    cfg = dict(DEFAULTS)
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            saved = json.load(f)
        for key in DEFAULTS:
            value = saved.get(key)
            if isinstance(DEFAULTS[key], bool):
                if isinstance(value, bool):
                    cfg[key] = value
            elif isinstance(value, str) and value.strip():
                cfg[key] = value
    except FileNotFoundError:
        pass
    except Exception as e:
        log(f"config read failed: {e}")
    repaired = False
    for key in ("screenshot_hotkey", "record_hotkey"):
        if parse_hotkey(cfg[key]) is None:
            log(f"config hotkey '{cfg[key]}' is broken, back to default")
            cfg[key] = DEFAULTS[key]
            repaired = True
    if repaired:
        save_config()
    for key in ("screenshot_dir", "video_dir"):
        try:
            os.makedirs(cfg[key], exist_ok=True)
        except Exception as e:
            log(f"mkdir {cfg[key]} failed: {e}")


def save_config():
    try:
        os.makedirs(CONFIG_DIR, exist_ok=True)
        with open(CONFIG_PATH, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
    except Exception as e:
        log(f"config write failed: {e}")


def enable_dark_native_ui():
    """Включает тёмную тему для нативных win32-меню и заголовков окон (тот же механизм, что у Проводника)."""
    try:
        uxtheme = ctypes.WinDLL("uxtheme", use_last_error=True)
        set_preferred_app_mode = uxtheme[135]
        set_preferred_app_mode.argtypes = [ctypes.c_int]
        set_preferred_app_mode.restype = ctypes.c_int
        set_preferred_app_mode(2)  # ForceDark
        flush_menu_themes = uxtheme[136]
        flush_menu_themes.argtypes = []
        flush_menu_themes()
    except Exception as e:
        log(f"dark ui setup failed: {e}")


def set_dark_titlebar(hwnd):
    try:
        value = ctypes.c_int(1)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(value), ctypes.sizeof(value))
    except Exception:
        pass


def make_icon_image(recording=False):
    """Рисуется сразу в размере трея: кадр 64 px, сжатый Windows до 16, терял кольцо."""
    size = max(16, user32.GetSystemMetrics(49))  # SM_CXSMICON
    k = 8
    full = size * k
    ring = max(1.25, size / 14) * k
    img = Image.new("RGBA", (full, full), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse((0, 0, full - 1, full - 1), fill=(235, 235, 235, 255))
    draw.ellipse((ring, ring, full - 1 - ring, full - 1 - ring), fill=(30, 30, 34, 255))
    r = full * (0.25 if recording else 0.2)
    dot = (255, 70, 62, 255) if recording else (225, 225, 230, 255)
    c = (full - 1) / 2
    draw.ellipse((c - r, c - r, c + r, c + r), fill=dot)
    return img.resize((size, size), Image.LANCZOS)


class TrayIcon(pystray.Icon):
    """pystray с нашим меню вместо системного и значком без лишнего пересчёта размера."""

    _menu_handle = None

    def _on_notify(self, wparam, lparam):
        win32 = tray_backend.win32
        if lparam == win32.WM_LBUTTONUP:
            take_screenshot()
        elif lparam == win32.WM_RBUTTONUP:
            # Право выйти вперёд Windows даёт процессу за этот клик. Без него меню не закроется по клику мимо.
            win32.SetForegroundWindow(self._hwnd)
            open_menu()

    def _assert_icon_handle(self):
        if self._icon_handle:
            return
        win32 = tray_backend.win32
        with tray_backend.serialized_image(self.icon, "ICO") as icon_path:
            self._icon_handle = win32.LoadImage(
                None, icon_path, win32.IMAGE_ICON, self.icon.width, self.icon.height, win32.LR_LOADFROMFILE
            )


MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x0001, 0x0002, 0x0004, 0x0008, 0x4000
WM_HOTKEY = 0x0312
WM_APP_RELOAD = 0x8001
WM_APP_STOP = 0x8002
ERROR_HOTKEY_ALREADY_REGISTERED = 1409

MOD_NAMES = {"ctrl": MOD_CONTROL, "control": MOD_CONTROL, "alt": MOD_ALT, "shift": MOD_SHIFT,
             "win": MOD_WIN, "windows": MOD_WIN}

VK_NAMES = {
    "print screen": 0x2C, "printscreen": 0x2C, "prtscn": 0x2C, "prtsc": 0x2C,
    "insert": 0x2D, "delete": 0x2E, "home": 0x24, "end": 0x23,
    "page up": 0x21, "page down": 0x22, "space": 0x20, "tab": 0x09,
    "enter": 0x0D, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
    "pause": 0x13, "scroll lock": 0x91, "caps lock": 0x14,
    "up": 0x26, "down": 0x28, "left": 0x25, "right": 0x27,
}
for _i in range(1, 25):
    VK_NAMES[f"f{_i}"] = 0x6F + _i

VK_TO_NAME = {
    0x2C: "print screen", 0x2D: "insert", 0x2E: "delete", 0x24: "home", 0x23: "end",
    0x21: "page up", 0x22: "page down", 0x20: "space", 0x09: "tab", 0x0D: "enter",
    0x1B: "esc", 0x08: "backspace", 0x13: "pause", 0x91: "scroll lock", 0x14: "caps lock",
    0x26: "up", 0x28: "down", 0x25: "left", 0x27: "right",
}
for _i in range(1, 25):
    VK_TO_NAME[0x6F + _i] = f"f{_i}"

MODIFIER_VKS = {0x10: "shift", 0x11: "ctrl", 0x12: "alt", 0x5B: "win", 0x5C: "win",
                0xA0: "shift", 0xA1: "shift", 0xA2: "ctrl", 0xA3: "ctrl", 0xA4: "alt", 0xA5: "alt"}


def parse_hotkey(text):
    """'ctrl+print screen' -> (модификаторы, virtual key). None, если строку не разобрать."""
    mods = 0
    vk = None
    for part in str(text).split("+"):
        name = part.strip().lower()
        if not name:
            continue
        if name in MOD_NAMES:
            mods |= MOD_NAMES[name]
        elif name in VK_NAMES:
            vk = VK_NAMES[name]
        elif len(name) == 1 and (name.isdigit() or "a" <= name <= "z"):
            vk = ord(name.upper())
        else:
            return None
    return (mods, vk) if vk is not None else None


def vk_to_name(vk):
    if vk in VK_TO_NAME:
        return VK_TO_NAME[vk]
    if 0x30 <= vk <= 0x39 or 0x41 <= vk <= 0x5A:
        return chr(vk).lower()
    return None


def fmt_hotkey(hotkey):
    parts = []
    for part in str(hotkey).split("+"):
        clean = part.strip().lower()
        parts.append(HOTKEY_LABELS.get(clean, clean.upper()))
    return "+".join(parts)


import queue


def ensure_printscreen_free():
    """Windows 11 отдаёт голый PrtScn Ножницам, пока этот ключ не 0.
    Ключ иногда возвращается сам, поэтому проверяем его и с таймера хоткея."""
    try:
        with winreg.CreateKeyEx(
            winreg.HKEY_CURRENT_USER,
            r"Control Panel\Keyboard",
            0,
            winreg.KEY_QUERY_VALUE | winreg.KEY_SET_VALUE,
        ) as key:
            current = None
            try:
                current, _ = winreg.QueryValueEx(key, "PrintScreenKeyForSnippingEnabled")
            except FileNotFoundError:
                pass
            if current != 0:
                winreg.SetValueEx(key, "PrintScreenKeyForSnippingEnabled", 0, winreg.REG_DWORD, 0)
                log(f"PrintScreen returned to us (snipping key was {current})")
    except Exception as e:
        log(f"snipping key fix failed: {e}")


class HotkeyManager:
    """Системные хоткеи через RegisterHotKey.

    Регистрация живёт на одном потоке с циклом сообщений. Windows молча снимает её
    после сна, разблокировки или перезапуска explorer — пока процесс не зарегистрирует
    сочетание снова, нажатия не приходят. Таймер этого потока проверяет регистрацию и
    поднимает её обратно. Исключение в обработчике и GetMessage -1 цикл не убивают.
    """

    def __init__(self):
        self.thread_id = 0
        self.ready = threading.Event()
        self.bindings = []
        self.actions = {}
        self.paused = False
        self._shutdown = False
        self._inbox = queue.Queue()
        self._worker = None
        self._supervisor = None
        self._timer_id = 0
        self._last_force = time.time()
        self._signature = None
        self._lost_logged = False
        self._restore_logged = False
        self._starts = 0

    def start(self, bindings):
        self.bindings = list(bindings)
        self._shutdown = False
        self.ready.clear()
        self._supervisor = threading.Thread(target=self._supervise, name="hotkey-supervisor", daemon=True)
        self._supervisor.start()
        self.ready.wait(timeout=5)

    def configure(self, bindings):
        self._enqueue("bind", list(bindings), wait=False)

    def pause(self):
        # Ждём, пока поток хоткея реально снимет регистрацию: иначе диалог перебинда
        # открывается, пока PrtScn ещё наш, и после закрытия сочетание остаётся снятым.
        if not self._enqueue("pause", None, wait=True):
            log("hotkey pause timed out")

    def resume(self):
        self._enqueue("resume", None, wait=False)

    def stop(self):
        self._shutdown = True
        self._post(WM_APP_STOP)
        worker = self._worker
        if worker is not None and worker is not threading.current_thread() and worker.is_alive():
            worker.join(timeout=2)

    def _enqueue(self, kind, payload, wait):
        ack = threading.Event() if wait else None
        self._inbox.put((kind, payload, ack))
        self._post(WM_APP_RELOAD)
        if ack is None:
            return True
        return ack.wait(2.5)

    def _post(self, message):
        tid = self.thread_id
        if not tid:
            return False
        if user32.PostThreadMessageW(tid, message, 0, 0):
            return True
        log(f"PostThreadMessage {message:#x} failed: {ctypes.get_last_error()}")
        return False

    def _supervise(self):
        while not self._shutdown:
            worker = threading.Thread(target=self._loop, name="hotkey", daemon=True)
            self._worker = worker
            worker.start()
            worker.join()
            if self._shutdown:
                break
            log("hotkey thread exited, restarting")
            time.sleep(0.5)

    def _loop(self):
        self.thread_id = kernel32.GetCurrentThreadId()
        msg = wintypes.MSG()
        # Peek создаёт очередь потока: без неё PostThreadMessage не доходит.
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        try:
            if self._shutdown:
                return
            self._starts += 1
            reason = "start" if self._starts == 1 else "restart"
            self._last_force = time.time()
            self._register_all(reason)
            self.ready.set()
            # hwnd NULL: Windows игнорирует nIDEvent и возвращает свой id. Окно сообщений
            # без HWND не получает WM_POWERBROADCAST, поэтому живость регистрации проверяем сами.
            self._timer_id = user32.SetTimer(None, 0, HOTKEY_TIMER_MS, None)
            if not self._timer_id:
                log(f"hotkey timer failed: {ctypes.get_last_error()}")
            while not self._shutdown:
                result = user32.GetMessageW(ctypes.byref(msg), None, 0, 0)
                if result == 0:
                    break
                if result == -1:
                    log(f"GetMessageW failed: {ctypes.get_last_error()}")
                    continue
                message = int(msg.message)
                if message == WM_HOTKEY:
                    # Право выйти наперед есть только у этого потока и только пока он не вернулся в GetMessage.
                    # Оверлей создаётся позже, на другом потоке.
                    user32.AllowSetForegroundWindow(ASFW_ANY)
                    action = self.actions.get(int(msg.wParam))
                    if action is not None:
                        try:
                            action()
                        except Exception as e:
                            log(f"hotkey action failed: {e}")
                elif message == WM_APP_RELOAD:
                    self._register_all("reload")
                elif message == WM_APP_STOP:
                    break
                elif message == WM_TIMER and self._timer_id and int(msg.wParam) == int(self._timer_id):
                    self._on_timer()
        except Exception as e:
            log(f"hotkey thread failed: {e}")
        finally:
            self.ready.set()
            if self._timer_id:
                user32.KillTimer(None, self._timer_id)
                self._timer_id = 0
            self._unregister_all()
            self.thread_id = 0

    def _on_timer(self):
        try:
            ensure_printscreen_free()
        except Exception as e:
            log(f"snipping key check failed: {e}")
        if not self._inbox.empty():
            self._register_all("reload")
            return
        if self.paused:
            return
        if time.time() - self._last_force >= HOTKEY_FORCE_EVERY:
            self._last_force = time.time()
            self._register_all("force")
            return
        self._probe()

    def _probe(self):
        # Второй id на то же сочетание даёт 1409, пока регистрация наша.
        # Успех значит, что Windows её снял и нажатия больше не приходят.
        lost = False
        for hotkey_id, (text, _action) in enumerate(self.bindings, start=1):
            combo = parse_hotkey(text)
            if combo is None:
                continue
            mods, vk = combo
            probe_id = hotkey_id + 1000
            if user32.RegisterHotKey(None, probe_id, mods | MOD_NOREPEAT, vk):
                user32.UnregisterHotKey(None, probe_id)
                lost = True
                break
            code = ctypes.get_last_error()
            if code != ERROR_HOTKEY_ALREADY_REGISTERED:
                lost = True
                break
        if not lost:
            self._lost_logged = False
            self._restore_logged = False
            return
        if not self._lost_logged:
            log("hotkey registration dropped, restoring")
            self._lost_logged = True
        self._register_all("restore")
        names = [text for text, _action in self.bindings if parse_hotkey(text) is not None]
        if names and len(self.actions) == len(names):
            if not self._restore_logged:
                log("hotkey restored: " + ", ".join(names))
                self._restore_logged = True
        else:
            self._restore_logged = False

    def _unregister_all(self):
        ids = set(self.actions)
        ids.update(range(1, len(self.bindings) + 1))
        for hotkey_id in ids:
            user32.UnregisterHotKey(None, int(hotkey_id))
            user32.UnregisterHotKey(None, int(hotkey_id) + 1000)
        self.actions = {}

    def _register_all(self, reason):
        acks = []
        while True:
            try:
                kind, payload, ack = self._inbox.get_nowait()
            except queue.Empty:
                break
            if kind == "bind" and payload is not None:
                self.bindings = list(payload)
            elif kind == "pause":
                self.paused = True
            elif kind == "resume":
                self.paused = False
            if ack is not None:
                acks.append(ack)
        self._unregister_all()
        try:
            if not self.paused:
                self._install(reason)
        finally:
            for ack in acks:
                ack.set()

    def _install(self, reason):
        ok = []
        fail = []
        for hotkey_id, (text, action) in enumerate(self.bindings, start=1):
            combo = parse_hotkey(text)
            if combo is None:
                log(f"hotkey '{text}' not recognized")
                if reason in ("start", "restart", "reload"):
                    notify(f"Не понял хоткей {text}", important=True)
                continue
            mods, vk = combo
            if user32.RegisterHotKey(None, hotkey_id, mods | MOD_NOREPEAT, vk):
                self.actions[hotkey_id] = action
                ok.append(text)
                continue
            code = ctypes.get_last_error()
            fail.append((text, code))
        signature = (tuple(ok), tuple(fail))
        changed = signature != self._signature
        if ok and not fail:
            if reason == "start":
                log("hotkey on (start): " + ", ".join(ok))
            elif reason == "restart":
                log("hotkey on (restart): " + ", ".join(ok))
            elif reason == "reload" and changed:
                log("hotkey on: " + ", ".join(ok))
            elif reason == "force" and changed:
                log("hotkey re-registered: " + ", ".join(ok))
        if fail and (changed or reason in ("start", "restart", "reload")):
            for text, code in fail:
                log(f"RegisterHotKey '{text}' failed with {code}")
                if reason in ("start", "restart", "reload"):
                    if code == ERROR_HOTKEY_ALREADY_REGISTERED:
                        notify(f"Хоткей {fmt_hotkey(text)} занят другой программой", important=True)
                    else:
                        notify(f"Не удалось назначить {fmt_hotkey(text)}", important=True)
        self._signature = signature


hotkeys = HotkeyManager()


def apply_hotkeys():
    hotkeys.configure([
        (cfg["screenshot_hotkey"], take_screenshot),
        (cfg["record_hotkey"], toggle_recording),
    ])


def refresh_menu():
    if icon is None:
        return
    recording = state["proc"] is not None
    icon.icon = make_icon_image(recording)
    icon.title = f"{APP_NAME} · идёт запись" if recording else APP_NAME
    menu.refresh()


def virtual_screen():
    return (
        user32.GetSystemMetrics(76),
        user32.GetSystemMetrics(77),
        user32.GetSystemMetrics(78),
        user32.GetSystemMetrics(79),
    )


QUNS_RUNNING_D3D_FULL_SCREEN = 3
_minimized_by_us = set()


def fullscreen_game():
    """Экран игры (x, y, w, h), если она держит его монопольно, иначе None.

    Любое окно поверх, даже без фокуса, выбивает её из этого режима, и она сворачивается.
    """
    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return None
    mode = ctypes.c_int()
    ctypes.windll.shell32.SHQueryUserNotificationState(ctypes.byref(mode))
    if mode.value != QUNS_RUNNING_D3D_FULL_SCREEN and hwnd not in _minimized_by_us:
        return None
    info = MONITORINFO(cbSize=ctypes.sizeof(MONITORINFO))
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
        return None
    rect = info.rcMonitor
    w, h = rect.right - rect.left, rect.bottom - rect.top
    return (rect.left, rect.top, w - w % 2, h - h % 2)


def copy_image_to_clipboard(image):
    try:
        buffer = io.BytesIO()
        image.convert("RGB").save(buffer, "BMP")
        data = buffer.getvalue()[14:]  # CF_DIB — это BMP без 14-байтового файлового заголовка
        buffer.close()
    except Exception as e:
        log(f"clipboard encode failed: {e}")
        return False

    for _ in range(5):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        log("clipboard busy")
        return False

    try:
        user32.EmptyClipboard()
        handle = kernel32.GlobalAlloc(0x0002, len(data))  # GMEM_MOVEABLE
        if not handle:
            return False
        pointer = kernel32.GlobalLock(handle)
        ctypes.memmove(pointer, data, len(data))
        kernel32.GlobalUnlock(handle)
        user32.SetClipboardData(8, handle)  # CF_DIB
        return True
    except Exception as e:
        log(f"clipboard copy failed: {e}")
        return False
    finally:
        user32.CloseClipboard()


_grab_gate = threading.Lock()
_open_selection = {"win": None}


def _screen_geometry(vw, vh, vx, vy):
    # Отрицательный x (монитор слева от основного) нельзя писать как "+-100": Tk это не принимает.
    return f"{int(vw)}x{int(vh)}{int(vx):+d}{int(vy):+d}"


def _dim_image(image):
    arr = np.asarray(image.convert("RGB"), dtype=np.uint16)
    arr = (arr * 45) // 100
    return Image.fromarray(arr.astype(np.uint8), "RGB")


class _EarlyGrab:
    """Полный кадр в фоне. Если он не успел до оверлея — выбрасываем: в нём уже может быть сам оверлей."""

    def __init__(self):
        self._lock = threading.Lock()
        self.image = None
        self.discard = False
        self.done = threading.Event()

    def start(self):
        if not _grab_gate.acquire(blocking=False):
            log("grab skipped, previous grab still running")
            self.done.set()
            return

        def work():
            img = None
            try:
                img = ImageGrab.grab(all_screens=True, include_layered_windows=True).convert("RGB")
            except Exception as e:
                log(f"grab failed: {e}")
            finally:
                with self._lock:
                    if img is not None and not self.discard:
                        self.image = img
                _grab_gate.release()
                self.done.set()

        threading.Thread(target=work, daemon=True).start()

    def take_or_discard(self, wait=0.3):
        self.done.wait(wait)
        with self._lock:
            if self.image is not None:
                return self.image
            self.discard = True
            return None


def grab_bbox(bbox, timeout):
    """Один захват за раз. Зависший ImageGrab не держит select_lock: по таймауту отпускаем хоткей."""
    deadline = time.time() + timeout
    if not _grab_gate.acquire(timeout=max(0.05, timeout)):
        log("grab skipped, previous grab still running")
        return None
    remaining = deadline - time.time()
    if remaining <= 0:
        _grab_gate.release()
        log("grab skipped, previous grab still running")
        return None
    box = {}

    def work():
        try:
            box["img"] = ImageGrab.grab(
                bbox=bbox, all_screens=True, include_layered_windows=True
            ).convert("RGB")
        except Exception as e:
            box["error"] = e
        finally:
            _grab_gate.release()

    worker = threading.Thread(target=work, daemon=True)
    worker.start()
    worker.join(remaining)
    if worker.is_alive():
        log("grab timed out")
        return None
    if "error" in box:
        log(f"grab failed: {box['error']}")
        return None
    return box.get("img")


class UiHub:
    """Один Tk на главном потоке.

    Второй Tk() зависает внутри Tcl ещё до окна и не отпускает select_lock: хоткей молчит
    до перезапуска. Интерпретатор с чужого потока ещё и роняет процесс при выходе (Tcl_AsyncDelete).
    Трей живёт в своём цикле, этот крутит mainloop.
    """

    def __init__(self):
        self.root = None
        self.ready = threading.Event()
        self._thread = None
        self._stopped = False

    def start(self):
        if self.root is not None:
            return
        if threading.current_thread() is not threading.main_thread():
            log("ui start ignored off the main thread")
            return
        self._stopped = False
        self.ready.clear()
        tk.NoDefaultRoot()
        root = tk.Tk()
        root.withdraw()
        self.root = root
        self._thread = threading.current_thread()
        self.ready.set()

    def run(self):
        root = self.root
        if root is None:
            return
        try:
            root.mainloop()
        finally:
            self._destroy()

    def _destroy(self):
        root = self.root
        self.root = None
        if root is None:
            return
        try:
            root.destroy()
        except Exception:
            pass

    def stop(self):
        if self._stopped:
            return
        self._stopped = True
        root = self.root
        if root is None:
            return
        try:
            if threading.current_thread() is self._thread:
                root.quit()
            else:
                root.after(0, root.quit)
        except Exception:
            pass

    def call(self, fn, timeout=None):
        # С потока UI wait ждал бы собственный after. Это вечный замок, поэтому fn здесь вызывается сразу.
        if self._thread is not None and threading.current_thread() is self._thread:
            return fn()
        if self.root is None or self._thread is None:
            raise RuntimeError("ui thread is down")
        box = {}
        done = threading.Event()

        def wrapper():
            try:
                box["value"] = fn()
            except Exception as exc:
                box["error"] = exc
            finally:
                done.set()

        try:
            self.root.after(0, wrapper)
        except Exception as exc:
            raise RuntimeError("ui thread is down") from exc

        deadline = None if timeout is None else time.time() + timeout
        while not done.is_set():
            remain = 0.5 if deadline is None else min(0.5, max(0.0, deadline - time.time()))
            if done.wait(remain):
                break
            if self._stopped or self.root is None:
                raise RuntimeError("ui thread is down")
            if deadline is not None and time.time() >= deadline:
                raise TimeoutError("ui call timed out")
        if "error" in box:
            raise box["error"]
        return box.get("value")


ui = UiHub()


def _raise_selection():
    win = _open_selection.get("win")
    if win is None:
        return False
    try:
        if not win.winfo_exists():
            _open_selection["win"] = None
            return False
        user32.SetWindowPos(
            int(win.wm_frame(), 16), HWND_TOPMOST, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOACTIVATE | SWP_SHOWWINDOW,
        )
        return True
    except Exception as e:
        log(f"raise selection failed: {e}")
        return False


class _EscapeKey:
    """Esc, пока открыто выделение. Фокус остаётся у программы под ним, и клавиша ушла бы ей."""

    def __init__(self, action):
        self._action = action
        self._thread_id = 0
        self._ready = threading.Event()
        threading.Thread(target=self._loop, name="escape", daemon=True).start()

    def _loop(self):
        msg = wintypes.MSG()
        user32.PeekMessageW(ctypes.byref(msg), None, 0, 0, 0)
        self._thread_id = kernel32.GetCurrentThreadId()
        registered = user32.RegisterHotKey(None, 1, MOD_NOREPEAT, VK_ESCAPE)
        if not registered:
            log(f"escape hotkey failed with {ctypes.get_last_error()}, right click still cancels")
        self._ready.set()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    self._action()
                elif msg.message == WM_APP_STOP:
                    break
        except Exception as e:
            log(f"escape hotkey loop failed: {e}")
        finally:
            if registered:
                user32.UnregisterHotKey(None, 1)

    def stop(self):
        self._ready.wait(1)
        user32.PostThreadMessageW(self._thread_id, WM_APP_STOP, 0, 0)


def _refuse_click_focus(hwnd):
    """Tk на клик отвечает «активируй меня» даже при WS_EX_NOACTIVATE. Результат держать, пока окно живо."""
    original = user32.GetWindowLongPtrW(hwnd, GWLP_WNDPROC)

    def proc(handle, message, wparam, lparam):
        if message == WM_MOUSEACTIVATE:
            return MA_NOACTIVATE
        return user32.CallWindowProcW(original, handle, message, wparam, lparam)

    callback = WindowProc(proc)
    user32.SetWindowLongPtrW(hwnd, GWLP_WNDPROC, ctypes.cast(callback, ctypes.c_void_p).value)
    return callback


def _remember_minimized(hwnd):
    """Игра всё же свернулась от выделения: в следующий раз снимаем её экран сразу."""
    if hwnd and user32.IsIconic(hwnd) and hwnd not in _minimized_by_us:
        _minimized_by_us.add(hwnd)
        log(f"window {hwnd} minimized by selection, next shots take its whole screen")


def _show_without_focus(top, x, y, w, h):
    """Полноэкранная игра сворачивается, как только теряет фокус, поэтому выделение его не берёт."""
    hwnd = int(top.wm_frame(), 16)
    style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
    user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW)
    user32.SetWindowPos(
        hwnd, HWND_TOPMOST, int(x), int(y), int(w), int(h), SWP_NOACTIVATE | SWP_SHOWWINDOW
    )
    return _refuse_click_focus(hwnd)


def _select_on_ui(hint, need_image):
    vx, vy, vw, vh = virtual_screen()
    if vw < 16 or vh < 16:
        log(f"virtual screen is {vw}x{vh}")
        return None

    focused = user32.GetForegroundWindow()
    frozen = None
    if need_image:
        early = _EarlyGrab()
        early.start()
        frozen = early.take_or_discard(0.3)
        if frozen is not None and frozen.size != (vw, vh):
            log(f"grab size {frozen.size} != screen {(vw, vh)}, will recapture")
            frozen = None

    top = tk.Toplevel(ui.root)
    _open_selection["win"] = top
    top.overrideredirect(True)
    top.geometry(_screen_geometry(vw, vh, vx, vy))
    top.attributes("-topmost", True)
    top.config(cursor="crosshair")
    if frozen is None:
        top.attributes("-alpha", 0.45)
        top.configure(bg="black")

    canvas = tk.Canvas(top, width=vw, height=vh, highlightthickness=0, bd=0, bg="black")
    canvas.pack()
    if frozen is not None:
        try:
            photo = ImageTk.PhotoImage(_dim_image(frozen), master=canvas)
            top._photo = photo
            canvas.create_image(0, 0, image=photo, anchor="nw")
        except Exception as e:
            log(f"dim preview failed: {e}")
            top.attributes("-alpha", 0.45)
    canvas.create_text(
        vw // 2, 40, text=hint + "   (Esc — отмена)", fill="#ffffff", font=("Segoe UI", 16)
    )

    start = {}
    result = {}
    shapes = {"rect": None, "label": None}

    def on_press(event):
        start["x"], start["y"] = event.x, event.y

    def on_drag(event):
        if "x" not in start:
            return
        x0, y0 = start["x"], start["y"]
        x1, y1 = event.x, event.y
        if shapes["rect"] is None:
            shapes["rect"] = canvas.create_rectangle(x0, y0, x1, y1, outline="#ff3b3b", width=2)
            shapes["label"] = canvas.create_text(0, 0, text="", fill="#ffffff", font=("Segoe UI", 11))
        else:
            canvas.coords(shapes["rect"], x0, y0, x1, y1)
        canvas.itemconfig(shapes["label"], text=f"{abs(x1 - x0)} x {abs(y1 - y0)}")
        canvas.coords(shapes["label"], min(x0, x1) + 40, min(y0, y1) - 12)

    def on_release(event):
        if "x" not in start:
            top.destroy()
            return
        x0, y0 = start["x"], start["y"]
        x1, y1 = event.x, event.y
        x, y = min(x0, x1), min(y0, y1)
        w, h = abs(x1 - x0), abs(y1 - y0)
        w -= w % 2
        h -= h % 2
        if w >= 16 and h >= 16:
            result["region"] = (x + vx, y + vy, w, h)
            result["crop"] = (x, y, x + w, y + h)
        top.destroy()

    def cancel(_event=None):
        top.destroy()

    canvas.bind("<ButtonPress-1>", on_press)
    canvas.bind("<B1-Motion>", on_drag)
    canvas.bind("<ButtonRelease-1>", on_release)
    top.bind("<Escape>", cancel)
    canvas.bind("<Escape>", cancel)
    top.bind("<Button-3>", cancel)
    canvas.bind("<Button-3>", cancel)
    top.update_idletasks()
    click_guard = _show_without_focus(top, vx, vy, vw, vh)
    escape = _EscapeKey(lambda: ui.root.after(0, cancel))
    try:
        top.wait_window()
    finally:
        escape.stop()
        if _open_selection.get("win") is top:
            _open_selection["win"] = None
        try:
            if top.winfo_exists():
                top.destroy()
        except Exception:
            pass

    del click_guard
    _remember_minimized(focused)
    if "region" not in result:
        return None
    picked = {"region": result["region"], "crop": result["crop"]}
    if frozen is not None:
        picked["frozen"] = frozen
    return picked


def select_region(hint, need_image=True):
    """Затемняет экран и даёт выделить область мышью. Возвращает {region, image} или None."""
    if ui.root is None:
        log("hotkey ignored: ui is down")
        return None
    if not select_lock.acquire(blocking=False):
        raised = False
        try:
            raised = bool(ui.call(_raise_selection, timeout=1))
        except Exception as e:
            log(f"raise selection failed: {e}")
        if raised:
            log("hotkey: raised open selection")
        else:
            log("hotkey ignored: selection busy")
            notify("Выделение уже открыто")
        return None
    try:
        region = fullscreen_game()
        if region:
            log(f"fullscreen game: whole screen {region[2]}x{region[3]} without selection")
            picked = {"region": region}
        else:
            picked = ui.call(lambda: _select_on_ui(hint, need_image))
        if not picked:
            log("selection cancelled")
            return None
        region = picked["region"]
        if not need_image:
            log(f"selection {region[2]}x{region[3]}")
            return {"region": region, "image": None}
        image = None
        frozen = picked.get("frozen")
        crop = picked.get("crop")
        if frozen is not None and crop is not None:
            try:
                image = frozen.crop(crop)
            except Exception as e:
                log(f"crop failed: {e}")
        if image is None:
            x, y, w, h = region
            image = grab_bbox((x, y, x + w, y + h), timeout=2.5)
        if image is None:
            log("screenshot grab failed")
            notify("Не удалось снять экран, попробуй ещё раз", important=True)
            return None
        log(f"selection {region[2]}x{region[3]}")
        return {"region": region, "image": image}
    except Exception as e:
        log(f"region select failed: {e}")
        return None
    finally:
        select_lock.release()


def take_screenshot(icon_=None, item=None):
    def worker():
        log("hotkey: screenshot")
        selection = select_region("Выдели область для скриншота", need_image=True)
        if selection is None or selection.get("image") is None:
            return
        try:
            os.makedirs(cfg["screenshot_dir"], exist_ok=True)
            path = os.path.join(
                cfg["screenshot_dir"], f"screenshot_{datetime.now():%Y%m%d_%H%M%S}.png"
            )
            selection["image"].save(path)
            copied = copy_image_to_clipboard(selection["image"])
            width, height = selection["image"].size
            log(f"screenshot {width}x{height}{' +clipboard' if copied else ''}: {path}")
            notify(
                f"Скриншот {width}x{height}{' скопирован в буфер' if copied else ''}:\n"
                f"{os.path.basename(path)}"
            )
        except Exception as e:
            log(f"screenshot failed: {e}")
            notify(f"Ошибка скриншота: {e}", important=True)

    threading.Thread(target=worker, daemon=True).start()


def _ddagrab_cmd(path, region):
    x, y, w, h = region
    return [
        FFMPEG, "-y",
        "-f", "lavfi",
        "-i",
        f"ddagrab=framerate={FRAMERATE}:draw_mouse=1:video_size={w}x{h}:offset_x={x}:offset_y={y}"
        ",hwdownload,format=bgra",
        *ENCODE_ARGS,
        path,
    ]


def _gdigrab_cmd(path, region):
    x, y, w, h = region
    return [
        FFMPEG, "-y",
        "-f", "gdigrab",
        "-framerate", FRAMERATE,
        "-draw_mouse", "1",
        "-offset_x", str(x),
        "-offset_y", str(y),
        "-video_size", f"{w}x{h}",
        "-i", "desktop",
        *ENCODE_ARGS,
        path,
    ]


def _spawn(cmd):
    os.makedirs(CONFIG_DIR, exist_ok=True)
    err_file = open(FFMPEG_LOG, "a", encoding="utf-8", errors="replace")
    state["err_files"].append(err_file)
    return subprocess.Popen(
        cmd,
        stdin=subprocess.PIPE,
        stdout=subprocess.DEVNULL,
        stderr=err_file,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )


def warm_up_ffmpeg():
    """Холодный запуск 222-мегабайтного ffmpeg.exe стоит несколько секунд (антивирус + чтение с диска).
    Прогреваем его при старте, чтобы запись начиналась сразу по хоткею."""
    def worker():
        started = time.time()
        try:
            subprocess.run(
                [FFMPEG, "-hide_banner", "-version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                creationflags=subprocess.CREATE_NO_WINDOW,
                timeout=60,
            )
            log(f"ffmpeg warmed up in {time.time() - started:.1f}s")
        except Exception as e:
            log(f"ffmpeg warm-up failed: {e}")

    threading.Thread(target=worker, daemon=True).start()


FFMPEG_READY_MARK = "Press [q] to stop"


def _wait_until_capturing(proc, log_offset, timeout=4.0):
    """Ждём, пока ffmpeg сообщит о готовности (~0.35 с), вместо фиксированной паузы.
    Размер выходного файла для этого не годится: заголовок mkv висит в буфере минутами."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            with open(FFMPEG_LOG, encoding="utf-8", errors="replace") as f:
                f.seek(log_offset)
                if FFMPEG_READY_MARK in f.read():
                    return True
        except OSError:
            pass
        if proc.poll() is not None:
            return False
        time.sleep(0.03)
    return proc.poll() is None


def _close_err_files():
    for err_file in state["err_files"]:
        try:
            err_file.close()
        except Exception:
            pass
    state["err_files"] = []


AUDIO_SAMPLERATE = 44100
AUDIO_CHANNELS = 2


class AudioRecorder:
    def __init__(self, path):
        self.path = path
        self._stop = threading.Event()
        self._thread = None
        self.ok = False

    def start(self):
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self):
        try:
            speaker = sc.default_speaker()
            mic = sc.get_microphone(id=str(speaker.name), include_loopback=True)
        except Exception as e:
            log(f"audio: no loopback device ({e})")
            return
        try:
            with wave.open(self.path, "wb") as wf:
                wf.setnchannels(AUDIO_CHANNELS)
                wf.setsampwidth(2)
                wf.setframerate(AUDIO_SAMPLERATE)
                with mic.recorder(samplerate=AUDIO_SAMPLERATE, channels=AUDIO_CHANNELS) as rec:
                    self.ok = True
                    chunk = AUDIO_SAMPLERATE // 20
                    while not self._stop.is_set():
                        data = rec.record(numframes=chunk)
                        pcm = np.clip(data, -1.0, 1.0)
                        pcm16 = (pcm * 32767.0).astype(np.int16)
                        wf.writeframes(pcm16.tobytes())
        except Exception as e:
            log(f"audio recording failed: {e}")

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)


class RecIndicator:
    """Индикатор записи на общем UI-потоке.

    Свой Tk() со второго потока зависал внутри Tcl и больше не отпускал запись.
    Toplevel скрытого корня сам в панель задач не попадает: отцепляем владельца
    и ставим WS_EX_APPWINDOW, иначе FlashWindowEx моргает кнопке, которой нет.
    """

    def __init__(self):
        self._win = None
        self._hwnd = None
        self._stop_evt = threading.Event()

    def start(self):
        self._stop_evt.clear()
        if fullscreen_game():
            log("fullscreen game: record indicator skipped")
            return
        try:
            ui.call(self._open, timeout=3)
        except Exception as e:
            log(f"record indicator failed: {e}")

    def _taskbar_hwnd(self, win):
        client = wintypes.HWND(int(win.winfo_id()))
        frame = user32.GetParent(client)
        hwnd = frame or client
        # Владелец — скрытый root. Пока он есть, свёрнутое окно не получает кнопку.
        user32.SetWindowLongPtrW(hwnd, GWLP_HWNDPARENT, 0)
        style = int(user32.GetWindowLongPtrW(hwnd, GWL_EXSTYLE))
        style = (style & ~WS_EX_TOOLWINDOW) | WS_EX_APPWINDOW
        user32.SetWindowLongPtrW(hwnd, GWL_EXSTYLE, style)
        user32.SetWindowPos(
            hwnd, None, 0, 0, 0, 0,
            SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED,
        )
        return hwnd

    def _open(self):
        self._close()
        if ui.root is None:
            return
        win = tk.Toplevel(ui.root)
        # Сразу свёрнутое: развёрнутое забрало бы фокус, и полноэкранная игра свернулась бы.
        win.iconify()
        self._win = win
        win.title("Идёт запись экрана")
        try:
            win.iconbitmap(os.path.join(app_dir(), "icon.ico"))
        except Exception:
            pass
        win.geometry("320x90")
        win.resizable(False, False)
        tk.Label(win, text="Идёт запись экрана...", pady=18, font=("Segoe UI", 12)).pack()
        win.protocol("WM_DELETE_WINDOW", win.iconify)
        win.update_idletasks()
        hwnd = self._taskbar_hwnd(win)
        self._hwnd = hwnd
        # Кнопку на панели задач окно получает при показе, уже с новым стилем.
        user32.ShowWindow(hwnd, SW_HIDE)
        user32.ShowWindow(hwnd, SW_SHOWMINNOACTIVE)
        info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_TRAY | FLASHW_TIMER, 0, 500)
        user32.FlashWindowEx(ctypes.byref(info))

        def check_stop():
            if self._win is not win:
                return
            if self._stop_evt.is_set():
                self._close()
                return
            try:
                win.after(200, check_stop)
            except Exception:
                pass

        win.after(200, check_stop)

    def _close(self):
        win = self._win
        hwnd = self._hwnd
        self._win = None
        self._hwnd = None
        if hwnd:
            try:
                stop_info = FLASHWINFO(ctypes.sizeof(FLASHWINFO), hwnd, FLASHW_STOP, 0, 0)
                user32.FlashWindowEx(ctypes.byref(stop_info))
            except Exception:
                pass
        if win is None:
            return
        try:
            if win.winfo_exists():
                win.destroy()
        except Exception:
            pass

    def stop(self):
        self._stop_evt.set()
        if ui.root is None:
            return
        try:
            ui.call(self._close, timeout=2)
        except Exception as e:
            log(f"record indicator stop failed: {e}")


rec_indicator = RecIndicator()


def _mux(video_path, audio_path, final_path):
    cmd = [
        FFMPEG, "-y",
        "-i", video_path,
        "-i", audio_path,
        "-c:v", "copy",
        "-c:a", "aac", "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        final_path,
    ]
    result = subprocess.run(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    return result.returncode == 0


def _remux(video_path, final_path):
    cmd = [
        FFMPEG, "-y",
        "-i", video_path,
        "-c:v", "copy",
        "-movflags", "+faststart",
        final_path,
    ]
    result = subprocess.run(
        cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=subprocess.CREATE_NO_WINDOW
    )
    return result.returncode == 0


def _start_recording(region):
    started = time.time()
    os.makedirs(cfg["video_dir"], exist_ok=True)
    stamp = f"{datetime.now():%Y%m%d_%H%M%S}"
    video_tmp = os.path.join(cfg["video_dir"], f".tmp_video_{stamp}.mkv")
    audio_tmp = os.path.join(cfg["video_dir"], f".tmp_audio_{stamp}.wav")
    final_path = os.path.join(cfg["video_dir"], f"record_{stamp}.mp4")
    try:
        open(FFMPEG_LOG, "w").close()
    except Exception:
        pass

    proc = _spawn(_ddagrab_cmd(video_tmp, region))
    backend = "D3D11"
    if not _wait_until_capturing(proc, 0):
        fallback_offset = os.path.getsize(FFMPEG_LOG)
        proc = _spawn(_gdigrab_cmd(video_tmp, region))
        backend = "GDI"
        if not _wait_until_capturing(proc, fallback_offset):
            _close_err_files()
            tail = ""
            try:
                with open(FFMPEG_LOG, encoding="utf-8", errors="replace") as f:
                    tail = f.read()[-800:]
            except Exception:
                pass
            log(f"record failed: {tail}")
            notify("Не удалось начать запись, смотри app.log", important=True)
            return

    audio = AudioRecorder(audio_tmp)
    audio.start()
    rec_indicator.start()

    state["record_started"] = time.time()
    state["proc"] = proc
    state["backend"] = backend
    state["audio"] = audio
    state["paths"] = (video_tmp, audio_tmp, final_path)
    log(f"record started ({backend}) in {time.time() - started:.2f}s region={region}: {final_path}")
    notify(f"Запись пошла: {region[2]}x{region[3]}, 50 fps ({backend})")
    refresh_menu()


def _stop_recording():
    proc = state["proc"]
    audio = state.get("audio")
    video_tmp, audio_tmp, final_path = state["paths"]

    try:
        proc.stdin.write(b"q")
        proc.stdin.flush()
    except Exception:
        pass
    try:
        proc.wait(timeout=15)
    except subprocess.TimeoutExpired:
        proc.kill()
    _close_err_files()

    if audio is not None:
        audio.stop()
    rec_indicator.stop()

    state["proc"] = None
    state["backend"] = None
    state["audio"] = None
    log("record stopped, muxing...")
    refresh_menu()

    def finalize():
        has_audio = False
        ok = False
        if audio is not None and audio.ok and os.path.exists(audio_tmp) and os.path.getsize(audio_tmp) > 44:
            ok = _mux(video_tmp, audio_tmp, final_path)
            has_audio = ok
        if not ok:
            ok = _remux(video_tmp, final_path)
        if not ok:
            try:
                os.replace(video_tmp, final_path)
            except Exception as e:
                log(f"finalize replace failed: {e}")
        for tmp in (video_tmp, audio_tmp):
            try:
                os.remove(tmp)
            except Exception:
                pass
        log(f"record finalized{'(with audio)' if has_audio else '(video only)'}: {final_path}")
        notify(f"Запись сохранена{' со звуком' if has_audio else ' (без звука)'}:\n{os.path.basename(final_path)}")

    threading.Thread(target=finalize, daemon=True).start()


def toggle_recording(icon_=None, item=None):
    def worker():
        if not toggle_lock.acquire(blocking=False):
            log("hotkey ignored: recording busy")
            return
        try:
            if state["proc"] is None:
                log("hotkey: record")
                # Пиксели записи не нужны. Захват кадра здесь держал lock, пока ImageGrab висел.
                selection = select_region("Выдели область для записи", need_image=False)
                if selection is None:
                    return
                time.sleep(0.25)
                _start_recording(selection["region"])
            else:
                log("hotkey: stop record")
                _stop_recording()
        except Exception as e:
            log(f"toggle failed: {e}")
            notify(f"Ошибка записи: {e}", important=True)
        finally:
            toggle_lock.release()

    threading.Thread(target=worker, daemon=True).start()


def _ask_dir(title, initial):
    top = tk.Toplevel(ui.root)
    top.withdraw()
    try:
        top.attributes("-topmost", True)
        return filedialog.askdirectory(title=title, initialdir=initial, parent=top)
    finally:
        try:
            top.destroy()
        except Exception:
            pass


def choose_dir(cfg_key, title):
    def worker():
        try:
            path = ui.call(lambda: _ask_dir(title, cfg.get(cfg_key, "")))
        except Exception as e:
            log(f"dir dialog failed: {e}")
            return
        if path:
            cfg[cfg_key] = os.path.normpath(path)
            try:
                os.makedirs(cfg[cfg_key], exist_ok=True)
            except Exception as e:
                log(f"mkdir failed: {e}")
            save_config()
            notify(f"Папка изменена:\n{cfg[cfg_key]}")
            refresh_menu()

    threading.Thread(target=worker, daemon=True).start()


def _rebind_dialog(title):
    result = {}
    pressed_mods = []
    root = tk.Toplevel(ui.root)
    try:
        root.title(title)
        root.geometry("400x150")
        root.resizable(False, False)
        root.attributes("-topmost", True)
        root.configure(bg="#202020")
        root.update_idletasks()
        set_dark_titlebar(root.winfo_id())
        tk.Label(
            root, text="Нажми новое сочетание клавиш", font=("Segoe UI", 12), bg="#202020", fg="#f0f0f0"
        ).pack(pady=(34, 8))
        tk.Label(root, text="Esc — отмена", font=("Segoe UI", 9), bg="#202020", fg="#9a9a9a").pack()

        def finish(vk):
            try:
                if not root.winfo_exists():
                    return
            except Exception:
                return
            name = vk_to_name(vk)
            if name is None:
                return
            if name != "esc":
                result["hotkey"] = "+".join(pressed_mods + [name])
            root.destroy()

        def on_press(event):
            mod = MODIFIER_VKS.get(event.keycode)
            if mod is not None:
                if mod not in pressed_mods:
                    pressed_mods.append(mod)
                return
            finish(event.keycode)

        def on_release(event):
            # PrtScn Windows присылает только на отпускании, поэтому ловим и это событие
            mod = MODIFIER_VKS.get(event.keycode)
            if mod is not None:
                return
            finish(event.keycode)

        root.bind("<KeyPress>", on_press)
        root.bind("<KeyRelease>", on_release)
        # Крестик закрывает диалог. Иначе регистрация снята, а вернуть её некому.
        root.protocol("WM_DELETE_WINDOW", root.destroy)
        user32.SetForegroundWindow(int(root.winfo_id()))
        root.lift()
        root.focus_force()
        root.grab_set()
        # Общий mainloop уже крутится. Второй здесь вешает Tcl навсегда.
        root.wait_window()
    finally:
        try:
            if root.winfo_exists():
                root.destroy()
        except Exception:
            pass
    return result.get("hotkey")


def rebind_hotkey(cfg_key, title):
    def worker():
        hotkeys.pause()
        try:
            hotkey = None
            try:
                hotkey = ui.call(lambda: _rebind_dialog(title))
            except Exception as e:
                log(f"rebind dialog failed: {e}")
            if hotkey and parse_hotkey(hotkey) is not None:
                cfg[cfg_key] = hotkey
                save_config()
                notify(f"Новый хоткей: {fmt_hotkey(hotkey)}")
        finally:
            hotkeys.resume()
            apply_hotkeys()
            refresh_menu()

    threading.Thread(target=worker, daemon=True).start()


def version_tuple(text):
    parts = []
    for chunk in str(text).strip().lstrip("vV").split("."):
        digits = "".join(c for c in chunk if c.isdigit())
        parts.append(int(digits) if digits else 0)
    parts += [0, 0, 0]
    return tuple(parts[:3])


def _github_request(url):
    request = urllib.request.Request(
        url, headers={"User-Agent": f"{APP_NAME}/{APP_VERSION}", "Accept": "application/vnd.github+json"}
    )
    return urllib.request.urlopen(request, timeout=20)


def check_updates(manual=False):
    def answer(note, message):
        """Ответ на ручную проверку: строкой в меню, а если его уже закрыли — уведомлением."""
        if not manual:
            return
        state["update_note"] = note
        if menu.is_open():
            menu.refresh()
        else:
            notify(message, important=True)

    def worker():
        try:
            with _github_request(f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest") as response:
                release = json.load(response)
        except Exception as e:
            log(f"update check failed: {e}")
            answer("Нет связи", "Не удалось проверить обновления")
            return

        tag = str(release.get("tag_name", ""))
        if version_tuple(tag) <= version_tuple(APP_VERSION):
            state["update"] = None
            answer("Последняя версия", f"Установлена последняя версия ({APP_VERSION})")
            return

        asset = next(
            (a for a in release.get("assets", []) if str(a.get("name", "")).lower().endswith(".exe")), None
        )
        if asset is None:
            log(f"release {tag} has no installer")
            answer("Ещё не выложено", f"Версия {tag} вышла, но установщик не выложен")
            return

        state["update"] = {
            "version": tag.lstrip("vV"),
            "url": asset["browser_download_url"],
            "name": re.sub(r"[^A-Za-z0-9._-]", "_", os.path.basename(str(asset["name"]))),
        }
        log(f"update available: {tag}")
        message = f"Вышла версия {state['update']['version']} — обновить можно из меню"
        if manual:
            answer("", message)
        else:
            menu.refresh()
            notify(message)

    if manual:
        state["update_note"] = "Проверяю…"
    threading.Thread(target=worker, daemon=True).start()


def _installer_intact(path):
    """Антивирус забирает файл через миг после записи. Проверить надо до выхода из приложения."""
    time.sleep(2)
    try:
        with open(path, "rb") as f:
            return f.read(2) == b"MZ"
    except OSError as e:
        log(f"installer is not readable: {e}")
        return False


def install_update(icon_=None, item=None):
    info = state.get("update")
    if not info:
        check_updates(manual=True)
        return

    def worker():
        notify(f"Качаю версию {info['version']}...", important=True)
        target = os.path.join(tempfile.gettempdir(), info["name"])
        try:
            with _github_request(info["url"]) as response, open(target, "wb") as out:
                shutil.copyfileobj(response, out)
        except Exception as e:
            log(f"update download failed: {e}")
            notify("Не удалось скачать обновление", important=True)
            return
        if not _installer_intact(target):
            notify("Антивирус заблокировал установщик, осталась текущая версия", important=True)
            return

        runner = os.path.join(tempfile.gettempdir(), f"{APP_NAME}-update.bat")
        try:
            with open(runner, "w", encoding="ascii") as f:
                # Приложение поднимаем отсюда, дождавшись конца установки. Из [Run] установщика оно
                # стартует в его контексте и загрузчик PyInstaller падает с ошибкой про Python DLL.
                f.write(
                    "@echo off\r\n"
                    'cd /d "%TEMP%"\r\n'
                    "timeout /t 3 /nobreak >nul\r\n"
                    f'"{target}" /SILENT /NORESTART\r\n'
                    "timeout /t 2 /nobreak >nul\r\n"
                    f'start "" "{get_exe_path()}"\r\n'
                    f'del "{target}"\r\n'
                    'del "%~f0"\r\n'
                )
            subprocess.Popen(
                ["cmd", "/c", runner],
                creationflags=subprocess.CREATE_NO_WINDOW | subprocess.DETACHED_PROCESS,
                close_fds=True,
            )
        except Exception as e:
            log(f"update launch failed: {e}")
            notify("Не удалось запустить установщик", important=True)
            return

        log(f"installing update {info['version']}")
        notify("Ставлю обновление, приложение перезапустится")
        quit_app()

    threading.Thread(target=worker, daemon=True).start()


RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
TASK_NAME = APP_NAME


def get_exe_path():
    if getattr(sys, "frozen", False):
        return sys.executable
    return os.path.abspath(__file__)


def is_admin():
    try:
        return bool(ctypes.windll.shell32.IsUserAnAdmin())
    except Exception:
        return False


def relaunch_as_admin():
    # RegisterHotKey's WM_HOTKEY is silently dropped by UIPI while an elevated window has focus -
    # only a same-or-higher integrity listener keeps receiving it, which is why PrtScn falls
    # through to Windows' own full-screen capture whenever an elevated app (the SSH client, an
    # installer, ...) is in front. Running elevated ourselves is the fix.
    try:
        exe = sys.executable
        params = "" if getattr(sys, "frozen", False) else f'"{os.path.abspath(__file__)}"'
        result = ctypes.windll.shell32.ShellExecuteW(None, "runas", exe, params, None, 1)
        return result > 32
    except Exception as e:
        log(f"self-elevate failed: {e}")
        return False


def is_autostart_enabled():
    try:
        result = subprocess.run(
            ["schtasks", "/Query", "/TN", TASK_NAME],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW,
        )
        return result.returncode == 0
    except Exception:
        return False


def _create_autostart_task():
    subprocess.run(
        ["schtasks", "/Create", "/TN", TASK_NAME, "/TR", f'"{get_exe_path()}"',
         "/SC", "ONLOGON", "/RL", "HIGHEST", "/F"],
        check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
    )


def toggle_autostart(icon_=None, item=None):
    try:
        enable = not is_autostart_enabled()
        if enable:
            _create_autostart_task()
        else:
            subprocess.run(
                ["schtasks", "/Delete", "/TN", TASK_NAME, "/F"],
                check=True, capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW,
            )
        log(f"autostart set to {enable}")
    except Exception as e:
        log(f"autostart toggle failed: {e}")
        notify("Не удалось изменить автозапуск", important=True)
    read_autostart()


def read_autostart():
    # schtasks отвечает до полусекунды, поэтому меню показывает запомненное, а не ждёт его.
    state["autostart"] = is_autostart_enabled()
    menu.refresh()


def toggle_notifications():
    cfg["notifications"] = not cfg["notifications"]
    save_config()
    log(f"notifications set to {cfg['notifications']}")


def migrate_autostart():
    # Autostart used to be a plain registry Run entry, launching the app unelevated - which would
    # then lose the race for RegisterHotKey delivery against any elevated app already up at logon.
    # Replace it with an elevated scheduled task once, silently, preserving the on/off state.
    had_old = False
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_ALL_ACCESS) as key:
            try:
                winreg.QueryValueEx(key, APP_NAME)
                had_old = True
                winreg.DeleteValue(key, APP_NAME)
            except FileNotFoundError:
                pass
    except Exception:
        pass
    if had_old and not is_autostart_enabled():
        try:
            _create_autostart_task()
            log("autostart migrated from registry Run key to scheduled task")
        except Exception as e:
            log(f"autostart migration failed: {e}")


def open_dir(path):
    def action(icon_=None, item=None):
        try:
            os.makedirs(path, exist_ok=True)
            os.startfile(path)
        except Exception as e:
            log(f"open dir failed: {e}")

    return action


def quit_app(icon_=None, item=None):
    if state["proc"] is not None:
        try:
            _stop_recording()
        except Exception:
            pass
    hotkeys.stop()
    ui.stop()
    if icon is not None:
        icon.stop()


def record_clock():
    seconds = max(0, int(time.time() - state["record_started"]))
    hours, rest = divmod(seconds, 3600)
    minutes, seconds = divmod(rest, 60)
    return f"{hours}:{minutes:02}:{seconds:02}" if hours else f"{minutes}:{seconds:02}"


def short_path(path):
    """Последние две папки: по ним место узнаётся, а полный путь растянул бы меню."""
    parts = [part for part in os.path.normpath(path).split(os.sep) if part]
    text = os.sep.join(parts[-2:]) if len(parts) > 1 else path
    return text if len(text) <= 26 else "…" + text[-25:]


def build_menu(page):
    update = state.get("update")
    if page == "settings":
        return [
            Row("Настройки", icon="back", page="main"),
            SEPARATOR,
            Row("Клавиши снимка", lambda: rebind_hotkey("screenshot_hotkey", "Клавиши снимка"),
                icon="keyboard", value=fmt_hotkey(cfg["screenshot_hotkey"])),
            Row("Клавиши записи", lambda: rebind_hotkey("record_hotkey", "Клавиши записи"),
                icon="keyboard", value=fmt_hotkey(cfg["record_hotkey"])),
            SEPARATOR,
            Row("Снимки", lambda: choose_dir("screenshot_dir", "Куда сохранять снимки"),
                icon="pictures", value=short_path(cfg["screenshot_dir"])),
            Row("Записи", lambda: choose_dir("video_dir", "Куда сохранять записи"),
                icon="video", value=short_path(cfg["video_dir"])),
            SEPARATOR,
            Row("Запускать с Windows", toggle_autostart, icon="startup",
                checked=bool(state["autostart"]), stay=True),
            Row(f"Обновить до {update['version']}", install_update, icon="update", accent=True)
            if update else
            Row(state["update_note"] or "Проверить обновления", lambda: check_updates(manual=True),
                icon="check", value=APP_VERSION, stay=True),
        ]

    recording = state["proc"] is not None
    rows = [
        Row("Снимок области", take_screenshot, icon="crop", value=fmt_hotkey(cfg["screenshot_hotkey"])),
        Row(f"Остановить · {record_clock()}" if recording else "Запись области", toggle_recording,
            icon="stop" if recording else "record", value=fmt_hotkey(cfg["record_hotkey"]), accent=recording),
        SEPARATOR,
        Row("Папка снимков", open_dir(cfg["screenshot_dir"]), icon="pictures"),
        Row("Папка записей", open_dir(cfg["video_dir"]), icon="video"),
        SEPARATOR,
        Row("Уведомления", toggle_notifications, icon="bell", checked=cfg["notifications"], stay=True),
        Row("Настройки", icon="settings", page="settings"),
        SEPARATOR,
    ]
    if update:
        rows.append(Row(f"Обновить до {update['version']}", install_update, icon="update", accent=True))
    rows.append(Row("Выход", quit_app, icon="exit"))
    return rows


menu = tray_menu.TrayMenu(lambda: ui.root, build_menu, ("main", "settings"), log)


def open_menu():
    if select_lock.locked():  # поверх выделения меню не нужно
        return
    state["update_note"] = ""
    menu.open()
    threading.Thread(target=read_autostart, daemon=True).start()


def asset_path(name):
    return os.path.join(getattr(sys, "_MEIPASS", app_dir()), name)


def main():
    if not is_admin():
        if relaunch_as_admin():
            return
        log("continuing without elevation (UAC declined or unavailable) - PrtScn may lose to "
            "Windows' own full-screen capture while an elevated window has focus")

    kernel32.CreateMutexW(None, False, "Local\\ScreenCaptureTrayApp")
    if ctypes.get_last_error() == 183:  # ERROR_ALREADY_EXISTS
        return
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            user32.SetProcessDPIAware()
        except Exception:
            pass

    enable_dark_native_ui()

    global icon
    load_config()
    if is_admin():
        migrate_autostart()
    ensure_printscreen_free()
    icon = None
    try:
        if not tray_menu.load_font(asset_path("Geist.ttf")):
            log("Geist.ttf not loaded, menu falls back to Segoe UI")
        ui.start()
        icon = TrayIcon(APP_NAME, make_icon_image(False), APP_NAME)
        hotkeys.start([
            (cfg["screenshot_hotkey"], take_screenshot),
            (cfg["record_hotkey"], toggle_recording),
        ])
        log(f"app started (v{APP_VERSION})")
        warm_up_ffmpeg()
        threading.Thread(target=read_autostart, daemon=True).start()
        updater = threading.Timer(20.0, lambda: check_updates(manual=False))
        updater.daemon = True
        updater.start()
        # Трей в своём цикле. Tk остаётся на главном потоке: так Tcl не паникует при выходе.
        icon.run_detached()
        ui.run()
    finally:
        hotkeys.stop()
        ui.stop()
        if icon is not None:
            try:
                icon.stop()
            except Exception:
                pass


if __name__ == "__main__":
    main()
