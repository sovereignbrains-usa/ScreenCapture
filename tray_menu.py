"""Меню значка в трее.

Системное меню Windows не умеет тумблеры, своё сочетание клавиш справа и обновление на месте,
поэтому меню рисуется само: окно без рамки на общем Tk, скругление и тень даёт DWM.
"""

import ctypes
import threading
import tkinter as tk
from ctypes import wintypes
from dataclasses import dataclass
from tkinter import font as tkfont
from typing import Callable, Optional

from PIL import Image, ImageDraw, ImageTk

BG = "#1f1f21"
HOVER = "#2f2f32"
PRESSED = "#3a3a3e"
LINE = "#333336"
TEXT = "#e8e8ea"
MUTED = "#98989e"
ACCENT = "#ff5a52"
BORDER = "#3a3a3e"

ROW_H = 32
SEP_H = 9
PAD = 4
RADIUS = 6
ICON_X = 24
TEXT_X = 44
RIGHT = 16
GAP = 28
MIN_W = 248
MAX_W = 360
POLL_MS = 40

GLYPHS = {
    "crop": "\uE7A8",
    "record": "\uE7C8",
    "stop": "\uE71A",
    "pictures": "\uE8B9",
    "video": "\uE714",
    "bell": "\uEA8F",
    "settings": "\uE713",
    "update": "\uE896",
    "check": "\uE895",
    "exit": "\uE7E8",
    "back": "\uE76B",
    "next": "\uE76C",
    "keyboard": "\uE765",
    "startup": "\uE945",
}

user32 = ctypes.WinDLL("user32", use_last_error=True)
gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)


class _MonitorInfo(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("rcMonitor", wintypes.RECT),
        ("rcWork", wintypes.RECT),
        ("dwFlags", wintypes.DWORD),
    ]


user32.GetForegroundWindow.restype = wintypes.HWND
user32.SetForegroundWindow.argtypes = [wintypes.HWND]
user32.GetAsyncKeyState.argtypes = [ctypes.c_int]
user32.GetAsyncKeyState.restype = ctypes.c_short
user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
user32.MonitorFromPoint.argtypes = [wintypes.POINT, wintypes.DWORD]
user32.MonitorFromPoint.restype = wintypes.HMONITOR
user32.GetMonitorInfoW.argtypes = [wintypes.HMONITOR, ctypes.POINTER(_MonitorInfo)]
gdi32.AddFontResourceExW.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, ctypes.c_void_p]


def load_font(path):
    """Шрифт виден только этому процессу (FR_PRIVATE), в систему не ставится."""
    return gdi32.AddFontResourceExW(path, 0x10, None) > 0


@dataclass
class Row:
    label: str = ""
    action: Optional[Callable] = None
    icon: str = ""
    value: str = ""
    checked: Optional[bool] = None  # не None — справа тумблер
    page: str = ""                  # открыть другую страницу меню
    stay: bool = False              # не закрывать меню после нажатия
    accent: bool = False
    separator: bool = False

    def key(self):
        return self.label, self.icon, self.value, self.checked, self.page, self.accent, self.separator


SEPARATOR = Row(separator=True)


def cursor_pos():
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    return point.x, point.y


def work_area(x, y):
    info = _MonitorInfo(cbSize=ctypes.sizeof(_MonitorInfo))
    user32.GetMonitorInfoW(user32.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info))
    r = info.rcWork
    return r.left, r.top, r.right, r.bottom


def place(x, y, w, h, area, margin=8):
    """Угол меню у курсора; не помещается — зеркалим, затем прижимаем к рабочей области."""
    left, top, right, bottom = area
    px = x - w if x - w >= left + margin else x
    py = y - h if y - h >= top + margin else y
    px = max(left + margin, min(px, right - margin - w))
    py = max(top + margin, min(py, bottom - margin - h))
    return px, py


class TrayMenu:
    """build(page) -> list[Row]. Всё, кроме open/refresh/is_open, живёт на потоке Tk."""

    def __init__(self, get_root, build, pages, log=lambda text: None):
        self._get_root = get_root
        self._build = build
        self._pages = pages
        self._log = log
        self._top = None
        self._family = None

    # --- можно звать с любого потока ---

    def open(self):
        self._post(self._open)

    def refresh(self):
        if self._top is not None:
            self._post(self._refresh)

    def is_open(self):
        return self._top is not None

    def _post(self, fn):
        root = self._get_root()
        if root is None:
            return

        def safe():
            try:
                fn()
            except Exception as e:
                self._log(f"tray menu failed: {e}")
                self.close()

        try:
            root.after(0, safe)
        except Exception as e:
            self._log(f"tray menu post failed: {e}")

    # --- поток Tk ---

    def _setup(self, root):
        self._s = root.winfo_fpixels("1i") / 96.0
        if self._family is None:
            families = set(tkfont.families(root))
            self._family = "Geist" if "Geist" in families else "Segoe UI"
            icons = "Segoe Fluent Icons" if "Segoe Fluent Icons" in families else "Segoe MDL2 Assets"
            self._font = tkfont.Font(root=root, family=self._family, size=-self._px(13))
            self._icon_font = tkfont.Font(root=root, family=icons, size=-self._px(16))
            self._small_icon_font = tkfont.Font(root=root, family=icons, size=-self._px(10))
        self._images = {}

    def _px(self, value):
        return max(1, round(value * self._s))

    def _open(self, activate=True, at=None):
        self.close()
        root = self._get_root()
        if root is None:
            return
        self._setup(root)
        self._page = "main"
        self._hot = None
        self._down = None
        self._width = 0
        self._anchor = at or cursor_pos()
        self._area = work_area(*self._anchor)
        self._was_foreground = False
        self._ticks = 0
        self._activate = activate

        top = tk.Toplevel(root)
        self._top = top
        top.withdraw()
        top.overrideredirect(True)
        top.attributes("-topmost", True)
        top.configure(bg=BG)
        self._canvas = canvas = tk.Canvas(top, bg=BG, highlightthickness=0, bd=0)
        canvas.pack()
        canvas.bind("<Motion>", self._on_motion)
        canvas.bind("<Leave>", lambda e: self._set_hot(None))
        canvas.bind("<ButtonPress-1>", self._on_press)
        canvas.bind("<ButtonRelease-1>", self._on_release)
        top.bind("<Escape>", lambda e: self._go_back())
        top.bind("<Left>", lambda e: self._page != "main" and self._go_back())
        top.bind("<BackSpace>", lambda e: self._page != "main" and self._go_back())
        top.bind("<Right>", lambda e: self._hot is not None and self._rows[self._hot].page and self._fire(self._hot))
        top.bind("<Up>", lambda e: self._step(-1))
        top.bind("<Down>", lambda e: self._step(1))
        top.bind("<Return>", lambda e: self._fire(self._hot))
        top.bind("<space>", lambda e: self._fire(self._hot))

        self._load(self._page)
        self._layout()
        top.update_idletasks()
        self._hwnd = int(top.wm_frame(), 16)
        self._style_window()
        top.deiconify()
        if activate:
            user32.SetForegroundWindow(self._hwnd)
            top.focus_force()
            for vk in (1, 2, 4):  # сбросить клик, которым меню открыли
                user32.GetAsyncKeyState(vk)
            top.after(POLL_MS, lambda: self._poll(top))

    def close(self):
        top = self._top
        self._top = None
        if top is None:
            return
        try:
            top.destroy()
        except Exception:
            pass

    def _style_window(self):
        def attribute(code, value):
            data = ctypes.c_int(value)
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(self._hwnd), code, ctypes.byref(data), ctypes.sizeof(data)
            )

        try:
            r, g, b = (int(BORDER[i:i + 2], 16) for i in (1, 3, 5))
            attribute(33, 2)                       # скруглённые углы и тень
            attribute(34, r | g << 8 | b << 16)    # цвет рамки, COLORREF
        except Exception as e:
            self._log(f"menu window style failed: {e}")

    def _poll(self, top):
        # FocusOut у окна без рамки приходит не всегда, поэтому смотрим сами. Таймер живёт, пока меню открыто.
        if self._top is not top:
            return
        foreground = user32.GetForegroundWindow()
        if foreground == self._hwnd:
            self._was_foreground = True
        elif self._was_foreground:
            self.close()
            return
        pressed = [user32.GetAsyncKeyState(vk) & 0x8001 for vk in (1, 2, 4)]
        if any(pressed):
            x, y = cursor_pos()
            left, up = top.winfo_rootx(), top.winfo_rooty()
            if not (left <= x < left + top.winfo_width() and up <= y < up + top.winfo_height()):
                self.close()
                return
        self._ticks += 1
        if self._ticks % 12 == 0:
            self._refresh()
        top.after(POLL_MS, lambda: self._poll(top))

    # --- содержимое ---

    def _load(self, page):
        self._page = page
        self._rows = self._build(page)
        # Ширина общая для всех страниц: при переходе меню не прыгает вбок.
        for name in self._pages:
            rows = self._rows if name == page else self._build(name)
            self._width = max(self._width, max(self._row_width(row) for row in rows))
        self._width = min(self._px(MAX_W), max(self._px(MIN_W), self._width))

    def _row_width(self, row):
        if row.separator:
            return 0
        width = self._px(TEXT_X) + self._font.measure(row.label) + self._px(RIGHT)
        right = self._right_width(row)
        return width + (right + self._px(GAP) if right else 0)

    def _right_width(self, row):
        if row.checked is not None:
            return self._px(30)
        if row.page and row.icon != "back":
            return self._px(10)
        return self._font.measure(row.value) if row.value else 0

    def _refresh(self):
        if self._top is None:
            return
        before = [row.key() for row in self._rows]
        self._load(self._page)
        if [row.key() for row in self._rows] == before:
            return
        if self._hot is not None and (self._hot >= len(self._rows) or not self._active(self._hot)):
            self._hot = None
        self._layout()

    def _layout(self):
        y = self._px(PAD)
        self._spans = []
        for row in self._rows:
            height = self._px(SEP_H if row.separator else ROW_H)
            self._spans.append((y, y + height))
            y += height
        height = y + self._px(PAD)
        self._canvas.configure(width=self._width, height=height)
        px, py = place(*self._anchor, self._width, height, self._area)
        self._top.geometry(f"{self._width}x{height}{px:+d}{py:+d}")
        self._draw()

    def _draw(self):
        c = self._canvas
        c.delete("all")
        for index, row in enumerate(self._rows):
            y0, y1 = self._spans[index]
            mid = (y0 + y1) // 2
            if row.separator:
                c.create_line(self._px(12), mid, self._width - self._px(12), mid, fill=LINE)
                continue
            if index == self._hot and self._active(index):
                color = PRESSED if index == self._down else HOVER
                c.create_image(self._px(PAD), y0, anchor="nw", image=self._pill(color, y1 - y0))
            main = ACCENT if row.accent else TEXT
            c.create_text(self._px(ICON_X), mid, text=GLYPHS.get(row.icon, ""), font=self._icon_font,
                          fill=ACCENT if row.accent else MUTED)
            right_edge = self._width - self._px(RIGHT)
            right = self._right_width(row)
            room = right_edge - self._px(TEXT_X) - (right + self._px(12) if right else 0)
            c.create_text(self._px(TEXT_X), mid, text=self._fit(row.label, room), anchor="w",
                          font=self._font, fill=main if row.action or row.page else MUTED)
            if row.checked is not None:
                c.create_image(right_edge, mid, anchor="e", image=self._toggle(row.checked))
            elif row.page and row.icon != "back":
                c.create_text(right_edge, mid, text=GLYPHS["next"], anchor="e",
                              font=self._small_icon_font, fill=MUTED)
            elif row.value:
                c.create_text(right_edge, mid, text=row.value, anchor="e", font=self._font, fill=MUTED)

    def _fit(self, text, room):
        if self._font.measure(text) <= room:
            return text
        while text and self._font.measure(text + "…") > room:
            text = text[:-1]
        return text.rstrip() + "…"

    def _picture(self, key, width, height, paint):
        # Canvas рисует без сглаживания, поэтому скругления — картинкой, уменьшенной вчетверо.
        if key not in self._images:
            image = Image.new("RGBA", (width * 4, height * 4), (0, 0, 0, 0))
            paint(ImageDraw.Draw(image))
            image = image.resize((width, height), Image.LANCZOS)
            self._images[key] = ImageTk.PhotoImage(image, master=self._canvas)
        return self._images[key]

    def _pill(self, color, height):
        width = self._width - 2 * self._px(PAD)

        def paint(draw):
            draw.rounded_rectangle((0, 0, width * 4 - 1, height * 4 - 1), self._px(RADIUS) * 4, fill=color)

        return self._picture(("pill", color, width, height), width, height, paint)

    def _toggle(self, on):
        width, height = self._px(30), self._px(16)

        def paint(draw):
            w, h = width * 4, height * 4
            inset = self._px(3) * 4
            track, knob = ("#e8e8ea", "#1f1f21") if on else ("#48484d", "#a8a8ae")
            draw.rounded_rectangle((0, 0, w - 1, h - 1), h // 2, fill=track)
            size = h - 2 * inset
            x = w - inset - size if on else inset
            draw.ellipse((x, inset, x + size - 1, inset + size - 1), fill=knob)

        return self._picture(("toggle", on), width, height, paint)

    # --- ввод ---

    def _active(self, index):
        row = self._rows[index]
        return not row.separator and bool(row.action or row.page)

    def _row_at(self, x, y):
        if not 0 <= x < self._width:
            return None
        for index, (y0, y1) in enumerate(self._spans):
            if y0 <= y < y1:
                return index if self._active(index) else None
        return None

    def _set_hot(self, index):
        if self._top is not None and index != self._hot:
            self._hot = index
            self._draw()

    def _on_motion(self, event):
        self._set_hot(self._row_at(event.x, event.y))

    def _on_press(self, event):
        self._hot = self._down = self._row_at(event.x, event.y)
        self._draw()

    def _on_release(self, event):
        index, self._down = self._down, None
        if index is not None and index == self._row_at(event.x, event.y):
            self._fire(index)
        elif self._top is not None:
            self._draw()

    def _step(self, delta):
        count = len(self._rows)
        index = self._hot if self._hot is not None else (-1 if delta > 0 else count)
        for _ in range(count):
            index = (index + delta) % count
            if self._active(index):
                self._set_hot(index)
                return

    def _go_back(self):
        if self._page == "main":
            self.close()
        else:
            self._show_page("main")

    def _show_page(self, page):
        self._load(page)
        self._hot = None
        self._layout()

    def _fire(self, index):
        if self._top is None or index is None or index >= len(self._rows) or not self._active(index):
            return
        row = self._rows[index]
        if row.page:
            self._show_page(row.page)
            return
        if row.stay:
            self._draw()
            self._run(row.action, then_refresh=True)
            return
        self.close()
        # Меню должно успеть исчезнуть с экрана, иначе попадёт в снимок.
        self._get_root().after(80, lambda: self._run(row.action))

    def _run(self, action, then_refresh=False):
        def work():
            try:
                action()
            except Exception as e:
                self._log(f"menu action failed: {e}")
            if then_refresh:
                self.refresh()

        threading.Thread(target=work, daemon=True).start()
