#!/usr/bin/env python3
"""
DeskScreen: ПК рисует экран в стиле «жидкого стекла» и отправляет его
на ILI9341 через Arduino Nano.

  python deskscreen.py --port COM5          работа с экраном
  python deskscreen.py --port COM5 --demo   тестовые данные на экран
  python deskscreen.py --preview out.png    только картинки всех страниц, экран не нужен

Сенсорная кнопка: касание = следующая страница, долгое касание = пауза/продолжить трек,
двойное касание = на 2 страницы вперёд, на странице «Работа» долгое касание = дело сделано.
Ночной режим включается сам по часам (night_hours).
"""
import argparse
import asyncio
import io
import json
import os
import struct
import time
from collections import deque
import urllib.request
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageEnhance, ImageFilter, ImageFont, ImageOps

import features as F
import pet as PET
import stats as ST
import tasks as TK
import i18n
from i18n import Raw, tr

HERE = Path(__file__).resolve().parent
W, H, SS = 320, 240, 2          # SS: рендер в 2 раза крупнее, потом сжатие = сглаживание

CONFIG = {
    "home_layout": "clock",
    "port": "auto",             # или COM5; auto = найти Nano самому
    "baud": 2_000_000,
    "lang": "ru",               # язык интерфейса: "ru" или "uk"
    "lat": 50.45,               # Киев. Поменяйте на свой город.
    "lon": 30.52,
    "wallpaper": "wallpaper.jpg",
    "tasks_file": "tasks.md",   # список дел для страницы «Работа»
    "focus_goal_min": 120,      # цель на день в фокусе, минут
    "lhm_url": "http://localhost:8085/data.json",
    "alert_temp": 90,           # гудок, если CPU или GPU горячее. null = выключено
    "beeps": True,
    "click": True,              # короткий щелчок зуммера при касании кнопки
    "brightness_day": 255,      # 0..255, подсветка через транзистор на D6
    "brightness_night": 40,
    "night_hours": "sun",       # ночной режим сам: "sun" = от заката до рассвета, [23, 8] = по часам, null = выключен
    "night_offset_min": 30,     # для "sun": ночь начинается через 30 мин после заката и кончается за 0 мин до рассвета
    "night_warm": 0.6,
    # распорядок кота: [с, до) по часам. Ночью он спит, утром потягивается, в обед ест, вечером умывается
    "cat_day": {"stretch": [7, 10], "eat": [13, 14], "groom": [19, 22], "sleep": [23, 7]},          # насколько тёплый цвет ночью: 0 = без изменений, 1 = очень тёплый
    "soft_dim": False,          # True, если подсветка без транзистора: ночью темнеет сама картинка
    # Трек: из браузеров берём только то, у чего есть альбом (веб-плееры музыки),
    # видео YouTube и прочее без альбома не показываем.
    "browsers": ["chrome", "msedge", "firefox", "opera", "brave", "vivaldi", "browser", "yandex.exe"],
    "music_ignore": [],
    # Сколько пикселей слева закрыто рамкой корпуса: интерфейс сжимается вправо, чтобы ничего не обрезалось.
    "left_inset": 0,
    "name": "",                 # имя для приветствия: «Доброе утро, ...». Пусто = без имени
    "quiet_hours": [23, 8],     # с 23 до 8 зуммер молчит (кроме таймера). null = без тихих часов
    "game_dirs": [],            # свои папки с играми, если игра не находится сама
    "game_ignore": [],          # куски пути программ, которые не считать игрой
    "game_hour_beep": True,     # гудок каждый час в игре
    "lyrics": True,             # текст песни с lrclib.net (уходят название трека и исполнитель)
    "pomodoro_min": [25, 5],    # тройное касание: фокус 25 мин, потом перерыв 5
    "auto_pages": False,        # True = страница сама переключается на «Игру»
    "manual_hold": 60,          # после касания выбранная страница держится 60 с, потом снова авто         # части имён приложений, которые не показывать никогда
}
_cfg = HERE / "config.json"
if _cfg.exists():
    CONFIG.update(json.loads(_cfg.read_text(encoding="utf-8")))
i18n.LANG = CONFIG.get("lang", "ru")

# ---------------------------------------------------------------- сетка
R = 14                          # единый радиус панелей
HIST_LEN = 60                   # точек истории на графиках CPU/GPU/RAM (1 точка = 2 с)
# Страницы переключаются касанием кнопки. Все панели заканчиваются на y=232:
# ниже, на y=236, рисуются точки-индикатор страницы.
PAGES = {
    "home": {
        "clock":   (8, 8, 188, 80),
        "weather": (204, 8, 108, 80),
        "forecast": (8, 96, 304, 64),
        "music":   (8, 168, 200, 64),
        "system":  (216, 168, 96, 64),
    },
    "work": {
        "wtask":  (8, 8, 304, 86),
        "wsteps": (8, 100, 304, 88),
        "wgoal":  (8, 194, 304, 38),
    },
    "game": {
        "gmain": (8, 8, 304, 110),
        "gcpu":  (8, 126, 96, 106),
        "ggpu":  (112, 126, 96, 106),
        "gram":  (216, 126, 96, 106),
    },
    "day": {
        "dsum":   (8, 8, 304, 92),
        "dchart": (8, 106, 304, 126),
    },
    "music": {
        "player": (8, 8, 304, 224),
    },
}
PAGE_ORDER = ["home", "work", "game", "music", "day"]


def _inset_layout(left):
    """Сдвигает и сужает раскладку: левый край панелей на left + 8, правый остаётся на 312."""
    if not left:
        return
    x0, x1 = left + 8, W - 8
    k = (x1 - x0) / (W - 16)
    for page in PAGES.values():
        for name, (x, y, w, h) in page.items():
            nx = round(x0 + (x - 8) * k)
            page[name] = (nx, y, round(x0 + (x + w - 8) * k) - nx, h)


_inset_layout(int(CONFIG.get("left_inset", 0)))
CX = (int(CONFIG.get("left_inset", 0)) + W) / 2      # центр видимой части: точки и подсказки
PANELS = {k: v for page in PAGES.values() for k, v in page.items()}
ACCENT = (242, 145, 92)         # тёплый оранжевый: шкалы и отметки
DANGER = (255, 69, 58)          # перегрев
DONE = (52, 199, 89)            # сделано

DAYS = ["понедельник", "вторник", "среда", "четверг", "пятница", "суббота", "воскресенье"]
DAYS_SHORT = ["пн", "вт", "ср", "чт", "пт", "сб", "вс"]
MONTHS = ["января", "февраля", "марта", "апреля", "мая", "июня", "июля",
          "августа", "сентября", "октября", "ноября", "декабря"]

# ---------------------------------------------------------------- шрифты
FONT_DIRS = [Path(os.environ.get("WINDIR", r"C:\Windows")) / "Fonts",
             HERE / "fonts", Path("/usr/share/fonts/truetype/dejavu")]
FONT_FILES = {"ascii": ["consolab.ttf", "DejaVuSansMono-Bold.ttf", "courbd.ttf"], "regular": ["segoeui.ttf", "DejaVuSans.ttf"],
              "semibold": ["seguisb.ttf", "DejaVuSans-Bold.ttf"]}
_fonts = {}


def font(kind, size):
    key = (kind, size)
    if key not in _fonts:
        for name in FONT_FILES[kind]:
            for d in FONT_DIRS:
                p = d / name
                if p.exists():
                    _fonts[key] = ImageFont.truetype(str(p), size * SS)
                    break
            if key in _fonts:
                break
        else:
            _fonts[key] = ImageFont.load_default(size * SS)
    return _fonts[key]


# ---------------------------------------------------------------- контраст
def rel_lum(rgb):
    c = np.asarray(rgb, dtype=np.float32) / 255.0
    c = np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)
    return 0.2126 * c[..., 0] + 0.7152 * c[..., 1] + 0.0722 * c[..., 2]


def contrast(l1, l2):
    hi, lo = max(l1, l2), min(l1, l2)
    return (hi + 0.05) / (lo + 0.05)


# ---------------------------------------------------------------- фон и стекло
def default_wallpaper():
    w, h = W * SS, H * SS
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u, v = xx / w, yy / h
    navy, teal = np.array([18, 30, 58]), np.array([34, 104, 110])
    t = np.clip(0.55 * u + 0.45 * v, 0, 1)[..., None]
    img = navy * (1 - t) + teal * t
    d = np.exp(-(((u - 0.85) / 0.35) ** 2 + ((v - 0.15) / 0.35) ** 2))[..., None]
    img = img * (1 - 0.75 * d) + np.array([206, 132, 80]) * 0.75 * d
    d2 = np.exp(-(((u - 0.12) / 0.3) ** 2 + ((v - 0.95) / 0.3) ** 2))[..., None]
    img = img * (1 - 0.5 * d2) + np.array([60, 150, 140]) * 0.5 * d2
    return Image.fromarray(np.clip(img, 0, 255).astype(np.uint8))


def build_scene():
    """Готовит статичный слой: обои + стеклянные панели. Возвращает слой и цвета текста."""
    wp = Path(CONFIG["wallpaper"])
    wp = wp if wp.is_absolute() else HERE / wp
    if wp.exists():
        base = ImageOps.fit(Image.open(wp).convert("RGB"), (W * SS, H * SS), Image.LANCZOS)
    else:
        base = default_wallpaper()
    blurred = ImageEnhance.Color(base.filter(ImageFilter.GaussianBlur(12 * SS))).enhance(1.4)

    scene = base.copy()
    styles, report = {}, {}
    for name, (x, y, w, h) in PANELS.items():      # стекло для панелей всех страниц
        X, Y, PW, PH = x * SS, y * SS, w * SS, h * SS
        # «Линза»: фон под панелью слегка увеличен, края искажаются как у стекла.
        k = 1.07
        cx, cy = X + PW / 2, Y + PH / 2
        box = (round(cx - PW / (2 * k)), round(cy - PH / (2 * k)),
               round(cx + PW / (2 * k)), round(cy + PH / (2 * k)))
        g = np.asarray(blurred.crop(box).resize((PW, PH), Image.LANCZOS)).astype(np.float32)
        g = g * 0.86 + 255 * 0.14                              # матовая светлая заливка

        L = rel_lum(g)
        dark_text = float(np.median(L)) > 0.2
        prim = (29, 29, 31) if dark_text else (255, 255, 255)
        Lp = float(rel_lum(prim))
        # Гарантия контраста 4.5:1 по худшему участку панели.
        for _ in range(40):
            L = rel_lum(g)
            worst = float(np.percentile(L, 3 if dark_text else 97))
            if contrast(worst, Lp) >= 4.5:
                break
            g = g * 0.94 + (255 * 0.06 if dark_text else 0)
        flat = g.reshape(-1, 3)
        Lf = L.reshape(-1)
        worst_rgb = flat[np.argsort(Lf)[int(len(Lf) * (0.03 if dark_text else 0.97))]]
        # Вторичный текст: прозрачность подбирается до контраста 4.5:1.
        a = 0.6
        while a < 1.0:
            mix = np.array(prim) * a + worst_rgb * (1 - a)
            if contrast(float(rel_lum(mix)), float(rel_lum(worst_rgb))) >= 4.5:
                break
            a += 0.02
        a = min(a, 1.0)
        sec_mix = np.array(prim) * a + worst_rgb * (1 - a)
        report[name] = (contrast(float(rel_lum(worst_rgb)), Lp),
                        contrast(float(rel_lum(worst_rgb)), float(rel_lum(sec_mix))))

        glass = Image.fromarray(np.clip(g, 0, 255).astype(np.uint8))
        mask = Image.new("L", (PW, PH), 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, PW - 1, PH - 1), radius=R * SS, fill=255)
        scene.paste(glass, (X, Y), mask)

        # Блик по краю: ярче в верхнем левом и нижнем правом углу.
        stroke = Image.new("L", (PW, PH), 0)
        ImageDraw.Draw(stroke).rounded_rectangle((0, 0, PW - 1, PH - 1), radius=R * SS,
                                                 outline=255, width=SS)
        yy, xx = np.mgrid[0:PH, 0:PW]
        amp = 0.12 + 0.5 * np.abs(xx / PW + yy / PH - 1)
        alpha = Image.fromarray((np.asarray(stroke) / 255.0 * amp * 255).astype(np.uint8))
        region = scene.crop((X, Y, X + PW, Y + PH))
        region = Image.composite(Image.new("RGB", (PW, PH), (255, 255, 255)), region, alpha)
        scene.paste(region, (X, Y))

        styles[name] = {"prim": prim + (255,), "sec": prim + (round(a * 255),),
                        "track": prim + (46,), "glass": region}
    scenes = {}
    for page, panels in PAGES.items():
        sc = base.copy()
        for name, (x, y, w, h) in panels.items():
            sc.paste(styles[name].pop("glass"), (x * SS, y * SS),
                     _rmask(w * SS, h * SS))
        scenes[page] = sc.convert("RGBA")
    plain = ImageEnhance.Brightness(blurred).enhance(0.55)
    scenes["_plain"] = plain.convert("RGBA")
    scenes["_base"] = base
    return scenes, styles, report


def _rmask(pw, ph):
    m = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(m).rounded_rectangle((0, 0, pw - 1, ph - 1), radius=R * SS, fill=255)
    return m


# ---------------------------------------------------------------- рисование
class Canvas:
    def __init__(self, img):
        self.img = img
        self.d = ImageDraw.Draw(img)
        self.ss = SS

    def text(self, x, y, s, kind, size, fill, anchor="la"):
        self.d.text((x * SS, y * SS), tr(s), font=font(kind, size), fill=fill, anchor=anchor)

    def length(self, s, kind, size):
        return font(kind, size).getlength(tr(s)) / SS

    def fit(self, s, kind, size, maxw):
        keep = Raw if isinstance(s, Raw) else str
        s = tr(s)
        if self.length(s, kind, size) <= maxw:
            return keep(s)
        while s and self.length(s + "…", kind, size) > maxw:
            s = s[:-1]
        return keep(s.rstrip() + "…")

    def wrap(self, s, kind, size, maxw, lines=2):
        keep = Raw if isinstance(s, Raw) else str
        words, out, cur = tr(s).split(), [], ""
        for wd in words:
            t = (cur + " " + wd).strip()
            if self.length(t, kind, size) <= maxw or not cur:
                cur = t
            else:
                out.append(cur)
                cur = wd
        out.append(cur)
        if len(out) > lines:
            out = out[:lines - 1] + [" ".join(out[lines - 1:])]
        return [self.fit(keep(t), kind, size, maxw) for t in out]

    def rrect(self, x, y, w, h, r, fill):
        self.d.rounded_rectangle((x * SS, y * SS, (x + w) * SS - 1, (y + h) * SS - 1),
                                 radius=r * SS, fill=fill)

    def ellipse(self, cx, cy, r, fill):
        self.d.ellipse(((cx - r) * SS, (cy - r) * SS, (cx + r) * SS, (cy + r) * SS), fill=fill)

    def line(self, pts, fill, width):
        self.d.line([(px * SS, py * SS) for px, py in pts], fill=fill,
                    width=max(1, round(width * SS)), joint="curve")

    def oval(self, cx, cy, rx, ry, fill):
        self.d.ellipse(((cx - rx) * SS, (cy - ry) * SS, (cx + rx) * SS, (cy + ry) * SS), fill=fill)

    def arc(self, x0, y0, x1, y1, start, end, fill, width):
        self.d.arc((x0 * SS, y0 * SS, x1 * SS, y1 * SS), start, end, fill=fill,
                   width=max(1, round(width * SS)))

    def polygon(self, pts, fill):
        self.d.polygon([(px * SS, py * SS) for px, py in pts], fill=fill)

    def image(self, im, x, y, w, h, r):
        im = ImageOps.fit(im.convert("RGBA"), (w * SS, h * SS), Image.LANCZOS)
        mask = Image.new("L", im.size, 0)
        ImageDraw.Draw(mask).rounded_rectangle((0, 0, im.size[0] - 1, im.size[1] - 1),
                                               radius=r * SS, fill=255)
        self.img.paste(im, (x * SS, y * SS), mask)

    def bar(self, x, y, w, h, frac, track, fill):
        self.rrect(x, y, w, h, h / 2, track)
        fw = max(h, w * max(0.0, min(1.0, frac)))
        if frac > 0:
            self.rrect(x, y, fw, h, h / 2, fill)


# Иконки погоды: простые фигуры, чтобы не зависеть от шрифтов с эмодзи.
def icon_cloud(c, cx, cy, s, col):
    c.rrect(cx - 0.42 * s, cy - 0.02 * s, 0.84 * s, 0.28 * s, 0.14 * s, col)
    c.ellipse(cx - 0.17 * s, cy + 0.02 * s, 0.2 * s, col)
    c.ellipse(cx + 0.07 * s, cy - 0.06 * s, 0.26 * s, col)
    c.ellipse(cx + 0.26 * s, cy + 0.06 * s, 0.17 * s, col)


def icon_sun(c, cx, cy, s, col):
    c.ellipse(cx, cy, 0.2 * s, col)
    for i in range(8):
        a = i * np.pi / 4
        c.line([(cx + np.cos(a) * 0.3 * s, cy + np.sin(a) * 0.3 * s),
                (cx + np.cos(a) * 0.42 * s, cy + np.sin(a) * 0.42 * s)], col, 0.07 * s)


def icon_moon(c, cx, cy, s, col):
    c.ellipse(cx, cy, 0.3 * s, col)
    c.ellipse(cx + 0.15 * s, cy - 0.12 * s, 0.26 * s, (0, 0, 0, 0))


def draw_weather_icon(c, kind, x, y, s, col, day=True):
    cx, cy = x + s / 2, y + s / 2
    if kind == "clear":
        (icon_sun if day else icon_moon)(c, cx, cy, s, col)
    elif kind == "partly":
        (icon_sun if day else icon_moon)(c, x + 0.36 * s, y + 0.34 * s, 0.62 * s, col)
        icon_cloud(c, x + 0.56 * s, y + 0.56 * s, 0.72 * s, col)
    elif kind == "fog":
        for i in range(3):
            yy = y + (0.3 + 0.2 * i) * s
            c.line([(x + 0.12 * s, yy), (x + 0.88 * s, yy)], col, 0.07 * s)
    else:
        icon_cloud(c, cx, cy - 0.12 * s, s, col)
        if kind == "rain":
            for i in range(3):
                bx = x + (0.3 + 0.2 * i) * s
                c.line([(bx, y + 0.62 * s), (bx - 0.07 * s, y + 0.86 * s)], col, 0.06 * s)
        elif kind == "snow":
            for i in range(3):
                c.ellipse(x + (0.3 + 0.2 * i) * s, y + 0.76 * s, 0.05 * s, col)
        elif kind == "storm":
            c.polygon([(cx + 0.02 * s, y + 0.58 * s), (cx - 0.12 * s, y + 0.8 * s),
                       (cx, y + 0.8 * s), (cx - 0.06 * s, y + 0.98 * s),
                       (cx + 0.14 * s, y + 0.72 * s), (cx + 0.02 * s, y + 0.72 * s)], col)


WMO = {0: ("Ясно", "clear"), 1: ("Почти ясно", "partly"), 2: ("Переменная облачность", "partly"),
       3: ("Пасмурно", "cloud"), 45: ("Туман", "fog"), 48: ("Изморозь", "fog")}
for _c in (51, 53, 55, 56, 57):
    WMO[_c] = ("Морось", "rain")
for _c in (61, 63, 65, 66, 67, 80, 81, 82):
    WMO[_c] = ("Дождь" if _c < 80 else "Ливень", "rain")
for _c in (71, 73, 75, 77, 85, 86):
    WMO[_c] = ("Снег", "snow")
for _c in (95, 96, 99):
    WMO[_c] = ("Гроза", "storm")


def deg(v):
    v = round(v)
    return f"−{abs(v)}°" if v < 0 else f"{v}°"


def draw_clock(c, st, now, mood=None):
    x, y, w, h = PANELS["clock"]
    if mood:
        F.mascot(c, x + w - 34, y + 36, 44, mood)
    c.text(x + 12, y + 50, now.strftime("%H:%M"), "semibold", 44, st["prim"], "ls")
    c.text(x + 13, y + 70, f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}",
           "regular", 13, st["sec"], "ls")


def cat_activity(now=None):
    """Что кот делает по расписанию сейчас: stretch / eat / groom / sleep / None.
    Днём дело занимает 40 с из каждой минуты, сон всё время."""
    now = now or datetime.now()
    h = now.hour + now.minute / 60
    for act, (a, b) in (CONFIG.get("cat_day") or {}).items():
        inside = (a <= h or h < b) if a > b else (a <= h < b)
        if inside:
            if act == "sleep" or now.second < 40:
                return act
            return None
    return None


def home_mood(state):
    """Кот на главной: спит ночью, в наушниках в игре, сосредоточен во время фокуса."""
    if state.get("hot"):
        return "scared"
    if state.get("game"):
        return "game"
    if (state.get("pomodoro") or {}).get("mode") == "focus":
        return cat_mood("focus")
    act = cat_activity()
    if act:
        return act
    if (state.get("music") or {}).get("playing"):
        return cat_mood("happy")
    return cat_mood("normal")


def draw_weather(c, st, wx):
    x, y, w, h = PANELS["weather"]
    if not wx:
        c.text(x + w / 2, y + h / 2, "нет погоды", "regular", 11, st["sec"], "mm")
        return
    desc, kind = WMO.get(wx["code"], ("н/д", "cloud"))
    draw_weather_icon(c, kind, x + 9, y + 9, 30, st["prim"], wx.get("is_day", 1) == 1)
    c.text(x + w - 10, y + 36, deg(wx["temp"]), "semibold", 24, st["prim"], "rs")
    c.text(x + 10, y + 56, c.fit(desc, "regular", 11, w - 20), "regular", 11, st["sec"], "ls")
    c.text(x + 10, y + 71, f"{deg(wx['max'])} / {deg(wx['min'])}", "regular", 11, st["sec"], "ls")


def upcoming(wx, now, n=6, step=2):
    """Ближайшие часы прогноза: n штук через step часов."""
    now = now.replace(tzinfo=None)
    return [h for h in (wx or {}).get("hours") or () if h["t"] > now][step - 1::step][:n]


def draw_hours(c, x, y, w, wx, now, ink, muted):
    """Прогноз на 12 часов колонками: час, значок, температура."""
    hours = upcoming(wx, now)
    if not hours:
        c.text(x + w / 2, y + 25, "Прогноз появится, когда будет сеть", "regular", 12, muted, "mm")
        return
    cw = w / len(hours)
    for i, h in enumerate(hours):
        mx = x + cw * (i + .5)
        c.text(mx, y + 6, f"{h['t']:%H}:00", "regular", 11, muted, "mm")
        draw_weather_icon(c, WMO.get(h["code"], ("", "cloud"))[1], mx - 10, y + 13, 20, ink, h["is_day"])
        c.text(mx, y + 42, deg(h["temp"]), "semibold", 14, ink, "mm")


def draw_forecast(c, st, wx, now):
    x, y, w, h = PANELS["forecast"]
    draw_hours(c, x + 6, y + 7, w - 12, wx, now, st["prim"], st["sec"])


def draw_music(c, st, m):
    x, y, w, h = PANELS["music"]
    art = (x + 8, y + 8, 48, 48)
    if m and m.get("art") is not None:
        c.image(m["art"], *art, 6)
    else:
        c.rrect(*art, 6, st["track"])
        c.text(art[0] + 24, art[1] + 25, "♪", "regular", 22, st["sec"], "mm")
    tx, tw = x + 66, w - 76
    if not m or not m.get("title"):
        c.text(tx, y + 38, "Ничего не играет", "regular", 12, st["sec"], "lm")
        return
    c.text(tx, y + 22, c.fit(m["title"], "semibold", 13, tw), "semibold", 13, st["prim"], "ls")
    artist = m.get("artist") or ""
    if not m.get("playing"):
        artist = "пауза" + (f" · {artist}" if artist else "")
    c.text(tx, y + 38, c.fit(artist, "regular", 11, tw), "regular", 11, st["sec"], "ls")
    dur, pos = m.get("dur") or 0, m.get("pos") or 0
    if dur > 0:
        c.bar(tx, y + 52, tw, 3, pos / dur, st["track"],
              st["prim"] if m.get("playing") else st["sec"])


def draw_system(c, st, s):
    x, y, w, h = PANELS["system"]

    def val(p, t=None):
        if p is None:
            return "н/д"
        return f"{p:.0f}%" + (f" {t:.0f}°" if t is not None else "")

    rows = (("CPU", val(s.get("cpu"), s.get("cpu_t"))),
            ("GPU", val(s.get("gpu"), s.get("gpu_t"))),
            ("RAM", val(s.get("ram"))))
    for i, (label, v) in enumerate(rows):
        ry = y + 14 + i * 18
        c.text(x + 10, ry, label, "regular", 11, st["sec"], "lm")
        c.text(x + w - 10, ry, v, "semibold", 11, st["prim"], "rm")


def left_str(sec):
    sec = max(0, int(sec))
    d, h, m = sec // 86400, sec % 86400 // 3600, sec % 3600 // 60
    if d:
        return f"через {d} д {h} ч"
    if h:
        return f"через {h} ч {m} мин"
    return f"через {m} мин"


def mmss(v):
    v = int(max(0, v))
    return f"{v // 3600}:{v % 3600 // 60:02d}:{v % 60:02d}" if v >= 3600 else f"{v // 60}:{v % 60:02d}"


def draw_player(c, st, m):
    x, y, w, h = PANELS["player"]
    art = (x + 14, y + 14, 112, 112)
    if m and m.get("art") is not None:
        c.image(m["art"], *art, 12)
    else:
        c.rrect(*art, 12, st["track"])
        c.text(art[0] + 56, art[1] + 58, "♪", "regular", 48, st["sec"], "mm")
    tx, tw = x + 140, w - 154
    if not m or not m.get("title"):
        c.text(tx, y + 70, "Ничего не играет", "regular", 14, st["sec"], "lm")
        return
    ty = y + 36
    for ln in c.wrap(m["title"], "semibold", 16, tw, 3):
        c.text(tx, ty, ln, "semibold", 16, st["prim"], "ls")
        ty += 21
    c.text(tx, ty + 2, c.fit(m.get("artist") or "", "regular", 13, tw), "regular", 13,
           st["sec"], "ls")
    iy = y + 112
    if m.get("playing"):
        c.polygon([(tx, iy), (tx, iy + 10), (tx + 9, iy + 5)], st["sec"])
    else:
        c.rrect(tx, iy, 3, 10, 1, st["sec"])
        c.rrect(tx + 6, iy, 3, 10, 1, st["sec"])
    c.text(tx + 15, iy + 5, "играет" if m.get("playing") else "пауза", "regular", 12,
           st["sec"], "lm")
    dur, pos = m.get("dur") or 0, m.get("pos") or 0
    by = y + h - 56
    if dur > 0:
        c.bar(x + 14, by, w - 28, 5, pos / dur, st["track"],
              st["prim"] if m.get("playing") else st["sec"])
        c.text(x + 14, by + 22, mmss(pos), "regular", 12, st["sec"], "ls")
        c.text(x + w - 14, by + 22, "−" + mmss(dur - pos), "regular", 12, st["sec"], "rs")
    c.text(x + w / 2, y + h - 12, "долгое касание: пауза", "regular", 10, st["sec"], "ms")


def draw_dots(c, page):
    n = len(PAGE_ORDER)
    i0 = PAGE_ORDER.index(page)
    for i in range(n):
        cx = CX + (i - (n - 1) / 2) * 9
        c.ellipse(cx, 236, 2, (255, 255, 255, 235 if i == i0 else 90))


PAGE_TITLES = {"home": "Главная", "work": "Работа", "game": "Игра", "music": "Музыка",
               "day": "День"}


def draw_toast(c, text):
    """Подсказка внизу экрана: тёмная «таблетка» поверх панелей."""
    tw = c.length(text, "semibold", 12)
    bw, bh = tw + 28, 26
    bx, by = CX - bw / 2, 198
    c.rrect(bx, by, bw, bh, bh / 2, (16, 16, 20, 215))
    c.text(CX, by + bh / 2, text, "semibold", 12, (255, 255, 255, 255), "mm")


def warm(frame, k):
    """Тёплый ночной оттенок: синий и немного зелёный приглушены."""
    r, g, b = frame.split()
    g = g.point(lambda v: int(v * (1 - 0.15 * k)))
    b = b.point(lambda v: int(v * (1 - 0.55 * k)))
    return Image.merge("RGB", (r, g, b))


def _tod(iso):
    """'2026-12-10T07:52' → минуты от полуночи."""
    try:
        t = datetime.fromisoformat(iso)
        return t.hour * 60 + t.minute
    except Exception:
        return None


def night_now(hour=None, wx=None):
    nh = CONFIG.get("night_hours")
    if not nh:
        return False
    now = datetime.now()
    if nh == "sun":
        rise, sset = _tod((wx or {}).get("sunrise")), _tod((wx or {}).get("sunset"))
        if rise is None or sset is None:
            nh = [23, 8]                            # погоды ещё нет
        else:
            m = now.hour * 60 + now.minute if hour is None else hour * 60
            return m < rise or m >= sset + CONFIG.get("night_offset_min", 30)
    h = now.hour if hour is None else hour
    a, b = nh
    return (a <= h or h < b) if a > b else (a <= h < b)


from landscape import BASE

INK=(255,245,226)
SOFT=(195,193,215)
TRACK=(52,49,74)

def render_horizon(state,page,night):
    from vistas import scene,details
    from landscape import lookout
    from gait import moving_cat,HEIGHT
    now=state.get("preview_time") or datetime.now()
    t=now.timestamp()
    ts=state.get("preview_ts",time.time())
    bg=scene(page,SS)
    ov=Image.new("RGBA",bg.size)
    c=Canvas(ov)
    accent=details(c,page,t)
    def txt(x,y,s,size=14,color=INK,width=None,anchor="lm",kind="semibold"):
        if width:
            s=c.fit(s,kind,size,width)
        c.text(x,y,s,kind,size,color,anchor)
    def lines(x,y,text,size,width,n,color=INK):
        for i,line in enumerate(c.wrap(text,"semibold",size,width,n)):
            txt(x,y+i*(size+4),line,size,color,width)
    if page=="music" and (state.get("music") or {}).get("lyrics"):
        return render_music(state,{})
    pose="done" if state.get("completed") else state.get("pose","idle")
    if page=="lock":
        pet=state.get("pet")
        x=pet.x if pet else 160
        up=0
        if pet:
            pose,frame,up=pet.pose()
        if pose in ("happy","jump"):pose="turn"
        if pose=="walk":
            sprite=moving_cat(pet.travel,pet.rise,pet.dir,SS,t,True,previous=pet.previous_direction())
        elif pose in ("sleep","stretch","eat","groom"):
            sprite=lookout(pose,int(t*3)%8,SS,True)
        else:
            facing=pet.rest_direction if pet else -1
            sprite=moving_cat(0,0,facing,SS,t,True,pose in ("turn","done"),previous=facing)
        left=round(x-sprite.width/SS/2)
        top=213-(HEIGHT if sprite.height==HEIGHT*SS else 61)-round(3*up)
        c.oval(x,213,18+6*(pet.rise if pose=="walk" else 0),2,(6,6,17,168))
        ov.paste(sprite,(left*SS,top*SS),sprite)
        txt(160,66,now.strftime("%H:%M"),57,INK,None,"mm")
        txt(160,109,f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month-1]}",15,INK,280,"mm")
    elif page in ("greet","bye"):
        greeting=page=="greet"
        title=(F.greeting if greeting else F.farewell)(now.hour)[0]
        if greeting and CONFIG.get("name"):
            title+=", "+CONFIG["name"]
        lines(13,36,title,23,151,3)
        txt(14,111,now.strftime("%H:%M"),17,INK)
        txt(14,171,f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month-1]}",13,accent)
        lines(14,195,(state.get("special") or {}).get("phrase") or "",14,294,3)
        sprite=lookout("turn" if greeting else "sleep",int(t*3)%8,SS,night)
        ov.paste(sprite,(213*SS,91*SS),sprite)
    else:
        if page!="work" and CONFIG.get("lookout",True):draw_lookout(c,pose,t,night)
        if page=="game":
            gm=state.get("game") or {}
            txt(13,18,"В игре" if gm else "Игры",14,accent)
            txt(12,54,mmss(ts-gm.get("start",ts)) if gm else "Пауза",32,INK,164)
            lines(13,76,Raw(gm.get("name") or "Игра не запущена"),13,154,2)
            sysd=state.get("sys") or {}
            for x,key,color in zip((13,115,217),("cpu","gpu","ram"),(accent,(111,224,203),(188,167,255))):
                val=sysd.get(key)
                temp=sysd.get(key+"_t")
                mem=sysd.get("ram_used")
                extra=(f"{mem:.1f} ГБ" if mem is not None else "") if key=="ram" else (deg(temp) if temp is not None else "")
                txt(x,129,key.upper(),13,color)
                txt(x+88,129,extra,12,SOFT,None,"rm")
                txt(x,157,"н/д" if val is None else f"{val:.0f}%",24)
                spark(c,x,178,88,39,(state.get("hist") or {}).get(key,[]),color,TRACK)
        elif page=="day":
            stats=state.get("stats")
            today=stats.today() if stats else {}
            yesterday=(stats.yesterday() or {}) if stats else {}
            txt(13,18,"Сегодня за ПК",14,accent)
            txt(12,54,dur_str(today.get("pc",0)),28,INK,157)
            txt(13,87,f"Сделано дел: {today.get('tasks',0)}",13)
            for x,key,title,color in ((13,"focus","Фокус",(249,167,113)),(115,"game","Игры",(150,209,255)),(217,"music","Музыка",accent)):
                txt(x,125,title,13,color)
                txt(x,145,dur_str(today.get(key,0)),15,INK,92)
                if yesterday:txt(x,162,"Вчера "+dur_str(yesterday.get(key,0)),10,SOFT,95)
            hrs=today.get("hours") or {}
            for h in range(24):
                x=14+h*12.3
                c.rrect(x,174,9,34,2,TRACK)
                for key,col in (("pc",(97,97,129)),("focus",(249,167,113)),("game",(150,209,255))):
                    amount=(hrs.get(key) or [0]*24)[h]
                    if amount:
                        height=max(2,min(34,int(amount*34/3600)))
                        c.rrect(x,208-height,9,height,1,col)
            for h in (0,6,12,18,24):
                txt(14+h*12.3,219,f"{h:02}",11,SOFT,None,"mm")
        elif page=="focus":
            pm=state.get("pomodoro") or {}
            left=max(0,pm.get("end",ts)-ts)
            brk=pm.get("mode")=="break"
            txt(13,20,"Перерыв" if brk else "Фокус",15,accent)
            txt(10,63,mmss(left),48,INK,156)
            total=pm.get("total") or 1500
            txt(14,133,"Прошло",14,SOFT)
            txt(306,133,mmss(total-left)+" / "+mmss(total),15,INK,None,"rm")
            c.bar(14,155,292,7,1-left/total,TRACK,accent)
            txt(160,200,"Три касания: стоп",14,SOFT,292,"mm")
        elif page=="music":
            m=state.get("music") or {}
            title=m.get("title")
            pos=live_pos(m)
            dur=m.get("dur") or 0
            txt(13,18,"Музыка",13,accent)
            for i in range(9):
                h=3+int(9*abs(np.sin(t*3+i*.7))) if m.get("playing") else 2
                c.rrect(79+i*4,19-h/2,2,h,1,accent)
            lines(13,46,Raw(title or "Тишина"),18,150,2)
            txt(13,91,Raw(m.get("artist") or ""),13,INK,180)
            if title:
                if m.get("art") is not None:
                    c.image(m["art"],14,126,62,62,7)
                else:
                    c.rrect(14,126,62,62,9,TRACK)
                    c.ellipse(45,157,22,accent)
                    c.ellipse(45,157,7,BASE)
                txt(88,145,"Воспроизведение" if m.get("playing") else "На паузе",16,INK,217)
                txt(88,174,"Удерживай для паузы" if m.get("playing") else "Удерживай для продолжения",13,SOFT,220)
            else:
                txt(160,157,"Ничего не играет",18,INK,None,"mm")
                txt(160,183,"Включи музыку на компьютере",13,SOFT,None,"mm")
            if dur:
                frac=max(0,min(1,pos/dur))
                txt(14,215,mmss(pos),12,INK)
                txt(306,215,mmss(dur),12,SOFT,None,"rm")
                c.bar(61,213,198,4,frac,TRACK,accent)
                c.ellipse(61+198*frac,215,3,INK)
        elif page=="work":
            styles={}
            for key in ("wtask","wsteps","wgoal"):
                x,y,w,h=PANELS[key]
                c.rrect(x,y,w,h,12,(27,24,46,216 if key=="wtask" else 245))
                styles[key]=dict(prim=INK,sec=(199,196,217),track=(68,63,88))
            sprite=moving_cat(0,0,1,SS,t,True,previous=1)
            ov.alpha_composite(sprite,(0,21*SS))
            draw_work(c,styles,state,ts,mascot=False)
    if page in PAGE_ORDER:draw_dots(c,page)
    toast=state.get("toast")
    if toast and toast!=PAGE_TITLES.get(page):
        draw_toast(c,c.fit(toast,"semibold",12,280))
    return Image.alpha_composite(bg,ov).convert("RGB").resize((W,H),Image.LANCZOS)


def render(state, scenes, styles, page="home", dim=1.0, night=False):
    if page!="home" and CONFIG.get("home_layout")=="clock":
        frame = render_horizon(state,page,night)
    elif page in SPECIAL:
        frame = render_special(page,state,scenes)
    elif page=="music":
        frame = render_music(state,scenes)
    else:
        frame = render_panels(state,scenes,styles,page,night)
    if dim < 1.0:
        frame = ImageEnhance.Brightness(frame).enhance(dim)
    if night and CONFIG.get("night_warm"):
        frame = warm(frame, CONFIG["night_warm"])
    return frame


def draw_lookout(c, mood, t, night):
    from landscape import lookout
    if mood in ("walk","idle","sit","normal","left","right","turn","done"):
        from gait import moving_cat,journey,HEIGHT
        elapsed=t%600-300
        if mood=="walk" and 0<=elapsed<16:
            returning=elapsed>=8
            distance,rise,_=journey(elapsed%8,134,24)
            x=374-distance if returning else 240+distance
            direction=-1 if returning else 1
        else:
            x,distance,rise,direction=240,0,0,-1
        if x<371:
            cat=moving_cat(distance,rise,direction,SS,t,night)
            c.img.paste(cat,(round((x-50)*SS),(110-HEIGHT)*SS),cat)
        return
    frame = int(t / 0.35) % 8
    cat = lookout(mood, frame, SS, night)
    c.img.paste(cat, (213 * SS, 50 * SS), cat)


def weather_sky(now, wx, size):
    from world import sky_time
    from landscape import skyline
    phase, season, altitude = sky_time(now,wx,CONFIG.get("lat",0)<0)
    code = wx.get("code") or 0
    cover = 2 if code>=3 else int(code==2)
    return phase,skyline(phase,season,altitude,size,cover)


def draw_clock_home(c, state, now, night):
    ink, muted = (255, 244, 223), (190, 183, 209)
    accent = (132, 209, 255) if night else (255, 165, 113)
    date = f"{DAYS_SHORT[now.weekday()]}  /  {now.day} {MONTHS[now.month - 1]}"
    c.text(13, 22, date, "semibold", 14, ink, "ls")
    c.text(9, 81, now.strftime("%H:%M"), "semibold", 66, ink, "ls")
    if CONFIG.get("lookout", True):
        pose = state.get("pose") or home_mood(state)
        draw_lookout(c, pose, now.timestamp(), night)
    wx = state.get("weather")
    if wx:
        desc,kind = WMO.get(wx["code"], ("", "cloud"))
        if wx["code"]==2:
            desc="Облачно"
        span=f"{deg(wx['min'])} … {deg(wx['max'])}"
        width=round(c.length(span,"semibold",12))
        c.rrect(10,86,172,21,6,(21,19,38,210))
        c.text(16,96,c.fit(desc,"semibold",12,151-width),"semibold",12,ink,"lm")
        c.text(176,96,span,"semibold",12,ink,"rm")
        draw_weather_icon(c, kind, 237, 5, 21, ink, wx.get("is_day", 1)==1)
        c.text(307, 23, deg(wx["temp"]), "semibold", 18, ink, "rs")

    m = state.get("music") or {}
    title = m.get("title")
    if state.get("toast"):
        if state.get("completed"):
            c.line([(14,134),(18,138),(26,129)], (114,221,194), 2)
        else:
            c.ellipse(20,134,3,accent)
        c.text(33,134,c.fit(state["toast"],"semibold",14,271),"semibold",14,ink,"lm")
    elif title:
        for i,h in enumerate((6,14,10,18,8) if m.get("playing") else (4,)*5):
            c.rrect(14+i*4, 134-h//2, 2, h, 1, accent)
        artist = c.fit(Raw(m.get("artist") or ""), "regular", 13, 90)
        avail = 260-c.length(artist,"regular",13)-8
        c.text(43,134,c.fit(Raw(title),"semibold",15,avail),"semibold",15,ink,"lm")
        c.text(306,134,artist,"regular",13,muted,"rm")
    elif wx:
        if wx.get("feel") is not None:
            c.text(14,134,"Ощущается "+deg(wx["feel"]),"semibold",14,ink,"lm")
        if wx.get("wind") is not None:
            c.text(306,134,f"Ветер {wx['wind']:.0f} м/с","semibold",14,accent,"rm")
    else:
        c.text(14,134,DAYS[now.weekday()],"semibold",14,ink,"lm")
    rule = (58, 52, 76)
    c.line([(14,153),(306,153)],rule,1)
    draw_hours(c, 8, 157, 304, wx, now, ink, muted)
    draw_system_strip(c, state.get("sys") or {}, state.get("hist") or {}, ink)


def draw_system_strip(c, metrics, history, ink):
    # Fade each trace into the same horizon at the boundaries between metrics.
    base = (16,15,30)
    for x,key,color in zip((0,107,214), ("cpu","gpu","ram"),
                           ((255,161,102),(95,222,201),(177,156,255))):
        value = metrics.get(key)
        label = "н/д" if value is None else f"{value:.0f}%"
        samples = list(history.get(key, ()))[-HIST_LEN:] if value is not None else []
        if samples:
            samples[-1] = value
        run = []
        for i,level in enumerate(samples+[None]):
            if level is not None:
                u = 1-(len(samples)-1-i)/(HIST_LEN-1)
                run.append((x+106*u,231-(3+16*max(0,min(100,level))/100)))
                continue
            if len(run)>1:
                for fraction,opacity in ((1,.27),(.68,.18),(.32,.09)):
                    fill=tuple(round(a+(b-a)*opacity) for a,b in zip(base,color))
                    ridge=[(px,231-(231-py)*fraction) for px,py in run]
                    c.polygon(ridge+[(run[-1][0],231),(run[0][0],231)],fill)
                c.line(run,tuple(round(a+(b-a)*.66) for a,b in zip(base,color)),1)
            run=[]
        # Only fade the colour, keeping the measured heights intact.
        for j in range(10):
            for edge in (x+j, x+106-j):
                if edge >= W:
                    continue
                c.img.paste(base+(255,), (edge*SS,210*SS,(edge+1)*SS,232*SS),
                            Image.new("L",(SS,22*SS),round(255*(1-j/10))))
        for pos,text,size,col,anchor in ((14,key.upper(),12,(217,214,230),"lm"),
                                         (92,label,14,ink,"rm")):
            c.d.text(((x+pos)*SS,220*SS),text,font=font("semibold",size),fill=col,
                     anchor=anchor,stroke_width=SS,stroke_fill=base)


def render_panels(state, scenes, styles, page, night=False):
    ov = Image.new("RGBA", scenes[page].size, (0, 0, 0, 0))
    c = Canvas(ov)
    now = datetime.now()
    now_ts = time.time()
    sysd = state.get("sys") or {}
    hist = state.get("hist") or {}
    background = scenes[page]
    if page == "home" and CONFIG.get("home_layout") == "clock":
        from world import atmosphere, passing
        now = state.get("preview_time") or now
        wx = state.get("weather") or {}
        phase,background = weather_sky(now,wx,ov.size)
        t = now.timestamp()
        event = state.get("preview_event") or passing(t,phase)
        atmosphere(c,wx.get("code") or 0,t,event,wx.get("wind",3))
        pose = state.get("pose") or cat_activity(now) or "idle"
        if state.get("completed"):
            pose="done"
        elif pose!="sleep":
            if 300 <= t%600 < 316 and pose=="idle":
                pose="walk"
            elif event[0]=="birds":
                pose="left" if event[1]<.5 else "right"
            elif 40 <= int(t)%90 < 44:
                pose="turn"
            elif int(t)%150 in (10,11,12):
                pose="stretch"
            elif 20 <= int(t)%180 < 25:
                pose="groom"
        draw_clock_home(c, dict(state,pose=pose), now, night)
    elif page == "home":
        draw_clock(c, styles["clock"], now, home_mood(state))
        draw_weather(c, styles["weather"], state.get("weather"))
        draw_forecast(c, styles["forecast"], state.get("weather"), now)
        draw_music(c, styles["music"], state.get("music"))
        draw_system(c, styles["system"], sysd)
    elif page == "work":
        draw_work(c, styles, state, now_ts)
    elif page == "day":
        draw_day(c, styles, state.get("stats"), now)
    elif page == "game":
        draw_game(c, styles, state.get("game"), sysd, hist, now_ts)
    draw_dots(c, page)
    if state.get("toast") and not (page=="home" and CONFIG.get("home_layout")=="clock"):
        draw_toast(c, state["toast"])
    frame = Image.alpha_composite(background, ov).convert("RGB")
    return frame.resize((W, H), Image.LANCZOS)


# ---------------------------------------------------------------- характер кота
CAT = {"tired": False}


def cat_mood(base):
    """Подмешивает настроение кота: погладили: радуется, долго без перерыва: устал,
    давно не гладили: грустит. Сон и игра не перебиваются."""
    if base in ("sleep", "game"):
        return base
    if CAT["tired"] and base in ("normal", "focus", "wide", "happy"):
        return "tired"
    return base


# ---------------------------------------------------------------- рабочий режим
def ago(sec):
    sec = int(max(0, sec))
    if sec < 60:
        return "только что"
    if sec < 3600:
        return f"{sec // 60} мин назад"
    return f"{sec // 3600} ч назад"


def dur_str(sec):
    m = int(max(0, sec) // 60)
    if sec<=0:return "0 мин"
    return f"{m // 60} ч {m % 60} мин" if m >= 60 else f"{max(1, m)} мин"


def draw_work(c, styles, state, now_ts, mascot=True):
    """Список дел: текущее дело крупно, ниже ближайшие, внизу цель по фокусу."""
    data, pm = state.get("tasks"), state.get("pomodoro") or {}
    items = (data or {}).get("items") or []
    done_n = sum(i["done"] for i in items)
    cur = next((k for k, i in enumerate(items) if not i["done"]), None)
    focus = pm.get("mode") == "focus"
    st = styles["wtask"]
    x, y, w, h = PANELS["wtask"]
    tx, tw = x + 76, w - 88
    if mascot:
        F.mascot(c, x + 36, y + 38, 40, cat_mood("focus" if focus else "sleep" if not items else
                                                 "happy" if cur is None else "normal"))
    if not items:
        c.text(tx, y + 32, "Список дел пуст", "semibold", 15, st["prim"], "ls")
        c.text(tx, y + 54, "Запиши дела в tasks.md", "regular", 12, st["sec"], "ls")
    else:
        status, pill = (("Всё сделано", DONE) if cur is None else
                        ("Фокус", ACCENT) if focus else ("Сейчас", (94, 122, 214)))
        c.rrect(tx, y + 9, c.length(status, "semibold", 11) + 16, 18, 9, pill + (255,))
        c.text(tx + 8, y + 18, status, "semibold", 11, (255, 255, 255, 255), "lm")
        if focus:
            c.text(x + w - 12, y + 18, "ещё " + mmss(max(0, pm.get("end", now_ts) - now_ts)),
                   "semibold", 12, st["prim"], "rm")
        elif data.get("title"):
            room = tw - c.length(status, "semibold", 11) - 28
            c.text(x + w - 12, y + 18, c.fit(data["title"], "regular", 11, room), "regular", 11, st["sec"], "rm")
        head = "Можно отдохнуть" if cur is None else items[cur]["text"]
        ly = y + 47
        for ln in c.wrap(head, "semibold", 15, tw, 2):
            c.text(tx, ly, ln, "semibold", 15, st["prim"], "ls")
            ly += 18
        if ly < y + 80:
            hint = "Список закрыт целиком" if cur is None else "Удерживай, когда сделаешь"
            c.text(tx, ly, hint, "regular", 12, st["sec"], "ls")
    st = styles["wsteps"]
    x, y, w, h = PANELS["wsteps"]
    c.text(x + 14, y + 20, "Дела", "semibold", 13, st["prim"], "ls")
    if not items:
        c.text(x + 14, y + 48, "Каждое дело с новой строки:", "regular", 12, st["sec"], "ls")
        c.text(x + 14, y + 66, Raw("- [ ] ") + tr("полить цветы"), "semibold", 12, st["prim"], "ls")
    else:
        c.text(x + w - 14, y + 20, f"{done_n} / {len(items)}", "semibold", 13, st["sec"], "rs")
        c.bar(x + 72, y + 14, w - 132, 4, done_n / len(items), st["track"], ACCENT + (255,))
        rows = 4
        first = max(0, min((len(items) if cur is None else cur) - 1, len(items) - rows))
        for k, it in enumerate(items[first:first + rows]):
            ry, cx_, active = y + 33 + k * 15, x + 22, first + k == cur
            if it["done"]:
                c.ellipse(cx_, ry, 6, DONE + (255,))
                c.line([(cx_ - 3, ry), (cx_ - 1, ry + 2.5), (cx_ + 3.2, ry - 2.5)], (255, 255, 255, 255), 1.6)
            else:
                c.ellipse(cx_, ry, 6, ACCENT + (255,) if active else st["track"])
                if active:
                    c.ellipse(cx_, ry, 2.5, (255, 255, 255, 255))
            kind = "semibold" if active else "regular"
            c.text(x + 36, ry, c.fit(it["text"], kind, 12, w - 50), kind, 12,
                   st["prim"] if active else st["sec"], "lm")
    draw_goal(c, styles["wgoal"], state.get("stats"))


def draw_goal(c, st, stats):
    """Нижняя полоса: фокус за сегодня и за неделю относительно цели."""
    x, y, w, h = PANELS["wgoal"]
    goal = max(1, CONFIG.get("focus_goal_min") or 120) * 60
    today = stats.today().get("focus", 0) if stats else 0
    week = stats.week("focus") if stats else 0
    for hx, hw, label, val, aim in ((x + 12, 134, "Фокус сегодня", today, goal),
                                    (x + 158, w - 170, "За неделю", week, goal * 5)):
        full = val >= aim
        c.text(hx, y + 13, label, "semibold", 11, st["prim"], "ls")
        c.text(hx + hw, y + 13, f"{val / aim * 100:.0f}%", "semibold", 11, st["prim"], "rs")
        c.bar(hx, y + 18, hw, 4, min(1, val / aim), st["track"], (DONE if full else ACCENT) + (255,))
        note = "цель выполнена" if full else f"{ST.hm(val)} из {ST.hm(aim)}"
        c.text(hx, y + 33, c.fit(note, "regular", 10, hw), "regular", 10, st["sec"], "ls")


# ---------------------------------------------------------------- статистика дня
GAME_COL = (175, 82, 222)


def draw_day(c, styles, stt, now):
    st = styles["dsum"]
    x, y, w, h = PANELS["dsum"]
    d = stt.today() if stt else {}
    yd = (stt.yesterday() if stt else None) or {}
    c.text(x + 14, y + 20, f"Сегодня, {DAYS[now.weekday()]}", "semibold", 13, st["prim"], "ls")
    tasks = d.get("tasks", 0)
    c.text(x + w - 14, y + 20, f"сделано дел: {tasks}", "regular", 11, st["sec"], "rs")
    cols = (("За ПК", "pc", st["prim"]), ("Фокус", "focus", ACCENT + (255,)),
            ("Игры", "game", GAME_COL + (255,)), ("Музыка", "music", st["prim"]))
    cw = (w - 28) / 4
    for i, (lab, k, col) in enumerate(cols):
        cx_ = x + 14 + i * cw
        c.text(cx_, y + 42, lab, "regular", 11, st["sec"], "ls")
        v = d.get(k, 0)
        m = int(v // 60)
        val = f"{m // 60} ч {m % 60:02d}" if m >= 60 else f"{m} мин"
        c.text(cx_, y + 64, val, "semibold", 16, col if k in ("focus", "game") else st["prim"], "ls")
        if yd:
            ym = int(yd.get(k, 0) // 60)
            c.text(cx_, y + 82, f"вчера {ym // 60}:{ym % 60:02d}", "regular", 10, st["sec"], "ls")
    # ---- по часам
    st = styles["dchart"]
    x, y, w, h = PANELS["dchart"]
    c.text(x + 14, y + 20, "По часам", "semibold", 13, st["prim"], "ls")
    lx = x + w - 14
    for lab, col in (("игры", GAME_COL), ("фокус", ACCENT), ("за ПК", None)):
        lw_ = c.length(lab, "regular", 10)
        c.text(lx, y + 20, lab, "regular", 10, st["sec"], "rs")
        lx -= lw_ + 6
        c.rrect(lx - 7, y + 13, 7, 7, 2, (col + (255,)) if col else st["track"])
        lx -= 16
    hrs = (d.get("hours") or {})
    gx, gy, gw, gh = x + 14, y + 32, w - 28, h - 56
    bw = gw / 24
    for i in range(24):
        bx = gx + i * bw + 1
        pc = (hrs.get("pc") or [0] * 24)[i] / 3600
        fc = (hrs.get("focus") or [0] * 24)[i] / 3600
        gm = (hrs.get("game") or [0] * 24)[i] / 3600
        c.rrect(bx, gy, bw - 2, gh, 2, st["track"][:3] + (22,))
        if pc > 0:
            hh = max(2, gh * min(1, pc))
            c.rrect(bx, gy + gh - hh, bw - 2, hh, 2, st["track"])
        stack = 0
        for v, col in ((fc, ACCENT), (gm, GAME_COL)):
            if v > 0:
                hh = max(2, gh * min(1, v))
                c.rrect(bx, gy + gh - stack - hh, bw - 2, hh, 2, col + (255,))
                stack += hh
        if i == now.hour:
            c.polygon([(bx + bw / 2 - 1 - 3, gy + gh + 4), (bx + bw / 2 - 1 + 3, gy + gh + 4),
                       (bx + bw / 2 - 1, gy + gh + 1)], st["prim"])
    for i in (0, 6, 12, 18):
        c.text(gx + i * bw, y + h - 8, f"{i}:00", "regular", 10, st["sec"], "ls")
    c.text(gx + gw, y + h - 8, "24:00", "regular", 10, st["sec"], "rs")


# ---------------------------------------------------------------- игровой режим
def spark(c, x, y, w, h, hist, col, track):
    """Мини-график последних 2 минут (0-100 %)."""
    c.rrect(x, y + h - 1, w, 1, 0, track)
    pts = [v for v in hist if v is not None]
    if len(pts) < 2:
        return
    n = len(pts)
    line = [(x + w * (HIST_LEN - n + i) / (HIST_LEN - 1),
             y + h - h * max(0.0, min(100.0, v)) / 100) for i, v in enumerate(pts)]
    c.polygon(line + [(line[-1][0], y + h), (line[0][0], y + h)], col[:3] + (55,))
    c.line(line, col[:3] + (235,), 1.4)


def draw_game(c, styles, gm, sysd, hist, now_ts):
    st = styles["gmain"]
    x, y, w, h = PANELS["gmain"]
    if not gm:
        F.mascot(c, x + 58, y + 56, 58, cat_mood("sleep"))
        c.text(x + 120, y + 50, "Игра не запущена", "semibold", 16, st["prim"], "ls")
        c.text(x + 120, y + 72, "Запусти игру, я засеку время", "regular", 12, st["sec"], "ls")
    else:
        F.mascot(c, x + 58, y + 56, 58, cat_mood("game"))
        tx, tw = x + 122, w - 134
        c.text(tx, y + 24, "В игре", "regular", 12, st["sec"], "ls")
        c.text(tx, y + 48, c.fit(gm["name"], "semibold", 16, tw), "semibold", 16, st["prim"], "ls")
        c.text(tx, y + 92, mmss(now_ts - gm["start"]), "semibold", 32, st["prim"], "ls")
    for name, label, pk, tk in (("gcpu", "CPU", "cpu", "cpu_t"), ("ggpu", "GPU", "gpu", "gpu_t"),
                                ("gram", "RAM", "ram", None)):
        st = styles[name]
        x, y, w, h = PANELS[name]
        pct = sysd.get(pk)
        c.text(x + 12, y + 20, label, "semibold", 13, st["prim"], "ls")
        if tk:
            t = sysd.get(tk)
            extra = None if t is None else f"{t:.0f}°"
            hot = (t or 0) >= 85
        else:                                   # RAM: занято ГБ
            used = sysd.get("ram_used")
            extra = None if used is None else f"{used:.0f} ГБ"
            hot = (pct or 0) >= 90
        if extra:
            c.text(x + w - 12, y + 20, extra, "regular", 12, st["sec"], "rs")
        c.text(x + 12, y + 50, "н/д" if pct is None else f"{pct:.0f}%", "semibold", 22, st["prim"], "ls")
        spark(c, x + 10, y + 60, w - 20, h - 70, hist.get(pk, ()),
              (DANGER if hot else ACCENT) + (255,), st["track"])


# ---------------------------------------------------------------- экран треков
_music_bg = {}


def _accent_from(art):
    """Самый живой цвет обложки, осветлённый для тёмного фона."""
    small = np.asarray(art.convert("RGB").resize((24, 24), Image.LANCZOS)).reshape(-1, 3).astype(float)
    mx, mn = small.max(1), small.min(1)
    sat = (mx - mn) / np.maximum(mx, 1)
    score = sat * (mx / 255) ** 0.5
    col = small[int(np.argmax(score))]
    if sat.max() < 0.25:
        return (235, 235, 240)
    while rel_lum(col) < 0.35:
        col = col * 0.8 + 255 * 0.2
    return tuple(int(v) for v in col)


def live_pos(m):
    """Позиция трека сейчас: между опросами плеера досчитываем по часам."""
    pos, dur = m.get("pos") or 0, m.get("dur") or 0
    if m.get("playing") and m.get("pos_t"):
        pos += time.time() - m["pos_t"]
    return min(pos, dur) if dur else pos


_lyr_pages = {}
LYR_TOP, LYR_BOTTOM, LYR_LH, LYR_GAP, LYR_SIZE = 88, 206, 21, 6, 16


def _paginate(c, lines):
    """Делит текст на страницы, которые целиком помещаются на экран. Пустые строки пропускает."""
    pages, cur, y = [], [], LYR_TOP
    for k, (_, txt) in enumerate(lines):
        if not txt:
            continue
        from captions import wrap_lyric
        wr = wrap_lyric(font("semibold",LYR_SIZE),SS,txt)
        if len(wr)>6:
            if cur:
                pages.append(cur)
                cur,y=[],LYR_TOP
            for start in range(0,len(wr),6):
                pages.append([(k,wr[start:start+6],LYR_TOP)])
            continue
        hgt = LYR_LH * (len(wr) - 1)
        if cur and y + hgt > LYR_BOTTOM:
            pages.append(cur)
            cur, y = [], LYR_TOP
        cur.append((k, wr, y))
        y += hgt + LYR_LH + LYR_GAP
    if cur:
        pages.append(cur)
    return pages


def draw_lyrics(c, m, pos, acc, art):
    """Как караоке: страница из нескольких строк стоит на месте, подсветка идёт вниз.
    При смене строки меняется только цвет букв, страница перерисовывается раз в 4-5 строк."""
    white = (255, 255, 255, 255)
    if art is not None:
        c.image(art, 16, 14, 44, 44, 8)
    else:
        c.rrect(16, 14, 44, 44, 8, (255, 255, 255, 40))
    tw = W - 88
    c.text(70, 32, c.fit(m.get("title") or "Музыка", "semibold", 14, tw), "semibold", 14, white, "ls")
    c.text(70, 50, c.fit(m.get("artist") or "", "regular", 12, tw), "regular", 12,
           (255, 255, 255, 170), "ls")
    lines = m["lyrics"]
    key = tuple((stamp,str(text)) for stamp,text in lines)
    if key not in _lyr_pages:
        _lyr_pages.clear()
        _lyr_pages[key] = _paginate(c, lines)
    pages = _lyr_pages[key]
    i = -1
    for k, (t, _) in enumerate(lines):
        if t <= pos + 0.25:
            i = k
        else:
            break
    if pages:
        # страница с текущей строкой; в паузе между строками страница со следующей
        if i >= 0 and lines[i][1]:
            target = i
        else:
            target = next((k for k in range(i + 1, len(lines)) if lines[k][1]), len(lines))
        pg = pages[0]
        for p_ in pages:
            if p_[0][0] <= target:
                pg = p_
        if i>=0 and lines[i][1]:
            chunks=[p for p in pages if p[0][0]==i]
            if len(chunks)>1:
                start=lines[i][0]
                end=lines[i+1][0] if i+1<len(lines) else m.get("dur") or start+12*len(chunks)
                fraction=max(0,(pos-start)/max(.01,end-start))
                pg=chunks[min(len(chunks)-1,int(fraction*len(chunks)))]
        for k, wr, y in pg:
            if k == i:
                col = white
            elif k < i:
                col = (255, 255, 255, 110)
            else:
                col = tuple(round(v*.68+81) for v in acc) + (224,)
            for ln in wr:
                c.text(16, y, ln, "semibold", LYR_SIZE, col, "ls")
                y += LYR_LH
    dur = m.get("dur") or 0
    if dur > 0:
        c.bar(16, 220, W - 32, 3, pos / dur, (255, 255, 255, 50), acc + (255,))


def render_music(state, scenes):
    m = state.get("music") or {}
    art = m.get("art")
    key = (m.get("title"), m.get("artist"), art is not None, bool(m.get("lyrics")))
    if _music_bg.get("key") != key:
        if m.get("lyrics"):                      # как в Spotify: однотонный фон цвета обложки
            acc = _accent_from(art) if art is not None else ACCENT
            dark = np.array(acc, float) * 0.16 + [12,12,25]
            q = [round(dark[0] * 31 / 255), round(dark[1] * 63 / 255), round(dark[2] * 31 / 255)]
            flat = (round(q[0] * 255 / 31), round(q[1] * 255 / 63), round(q[2] * 255 / 31))
            bg = Image.new("RGB", (W * SS, H * SS), flat)
        elif art is not None:
            bg = ImageOps.fit(art.convert("RGB"), (W * SS, H * SS), Image.LANCZOS)
            bg = bg.filter(ImageFilter.GaussianBlur(18 * SS))
            bg = ImageEnhance.Color(bg).enhance(1.3)
            bg = ImageEnhance.Brightness(bg).enhance(0.42)
            acc = _accent_from(art)
        else:
            bg = scenes["_plain"].convert("RGB")
            acc = ACCENT
        _music_bg.update(key=key, bg=bg.convert("RGBA"), acc=acc)
    acc = _music_bg["acc"]
    ov = Image.new("RGBA", _music_bg["bg"].size, (0, 0, 0, 0))
    c = Canvas(ov)
    white, soft = (255, 255, 255, 255), (255, 255, 255, 190)
    ax, ay, asz = 16, 16, 128
    pos = live_pos(m)
    if not m.get("title") and not m.get("lyrics"):
        F.mascot(c, W / 2, 92, 70, cat_mood("sleep"))
        c.text(W / 2, 168, "Ничего не играет", "semibold", 16, white, "mm")
        c.text(W / 2, 190, "Включи музыку, я покажу трек", "regular", 12, soft, "mm")
    elif m.get("lyrics"):
        draw_lyrics(c, m, pos, acc, art)
    else:
        c.rrect(ax + 3, ay + 5, asz, asz, 14, (0, 0, 0, 90))
        if art is not None:
            c.image(art, ax, ay, asz, asz, 14)
        else:
            c.rrect(ax, ay, asz, asz, 14, (255, 255, 255, 40))
            c.text(ax + asz / 2, ay + asz / 2 + 4, "♪", "regular", 56, soft, "mm")
        tx, tw = ax + asz + 16, W - (ax + asz + 16) - 14
        playing = m.get("playing")
        lab = "СЕЙЧАС ИГРАЕТ" if playing else "НА ПАУЗЕ"
        c.text(tx, ay + 12, lab, "semibold", 10, acc + (255,), "ls")
        ty = ay + 38
        for ln in c.wrap(m["title"], "semibold", 18, tw, 3):
            c.text(tx, ty, ln, "semibold", 18, white, "ls")
            ty += 23
        c.text(tx, ty + 2, c.fit(m.get("artist") or "", "regular", 13, tw), "regular", 13, soft, "ls")
        dur = m.get("dur") or 0
        by = 170
        if dur > 0:
            c.bar(16, by, W - 32, 6, pos / dur, (255, 255, 255, 50), acc + (255,))
            c.ellipse(16 + (W - 32) * min(1, pos / dur), by + 3, 6, white)
            c.text(16, by + 26, mmss(pos), "regular", 12, soft, "ls")
            c.text(W - 16, by + 26, "−" + mmss(dur - pos), "regular", 12, soft, "rs")
        # кнопка-статус по центру
        cxp, cyp = W / 2, by + 20
        if playing:
            c.rrect(cxp - 6, cyp - 7, 4, 14, 1.5, white)
            c.rrect(cxp + 2, cyp - 7, 4, 14, 1.5, white)
        else:
            c.polygon([(cxp - 5, cyp - 8), (cxp - 5, cyp + 8), (cxp + 8, cyp)], white)
        c.text(W / 2, 222, "удерживай кнопку: пауза", "regular", 10, (255, 255, 255, 130), "mm")
    draw_dots(c, "music")
    if state.get("toast"):
        draw_toast(c, state["toast"])
    frame = Image.alpha_composite(_music_bg["bg"], ov).convert("RGB")
    return frame.resize((W, H), Image.LANCZOS)


# ---------------------------------------------------------------- особые экраны
SPECIAL = ("greet", "bye", "lock", "focus")


def render_special(kind, state, scenes):
    ov = Image.new("RGBA", scenes["_plain"].size, (0, 0, 0, 0))
    c = Canvas(ov)
    now = datetime.now()
    white, soft = (255, 255, 255, 255), (255, 255, 255, 190)
    name = CONFIG.get("name") or ""
    sp = state.get("special") or {}
    tx, tw = 150, W - 164
    if kind in ("greet", "bye"):
        head, mood = (F.greeting if kind == "greet" else F.farewell)(now.hour)
        phrase = sp.get("phrase") or ""
        F.mascot(c, 80, 112, 66, cat_mood(mood) if kind == "greet" else mood)
        tx, tw = 164, W - 176
        lines = c.wrap(head + ("," if name else ""), "semibold", 24, tw, 2) + ([name] if name else [])
        ty = 92 - 15 * (len(lines) - 1)
        for ln in lines:
            c.text(tx, ty, c.fit(ln, "semibold", 24, tw), "semibold", 24, white, "ls")
            ty += 30
        for ln in c.wrap(phrase, "regular", 13, tw, 3):
            c.text(tx, ty + 4, ln, "regular", 13, soft, "ls")
            ty += 18
        c.text(W / 2, 214, f"{now:%H:%M}  ·  {DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}",
               "regular", 12, (255, 255, 255, 150), "mm")
    elif kind == "lock":                        # комната кота: часы сверху, кот гуляет по полу
        c.text(W / 2, 84, f"{now:%H:%M}", "semibold", 56, white, "ms")
        c.text(W / 2, 110, f"{DAYS[now.weekday()]}, {now.day} {MONTHS[now.month - 1]}", "regular", 13,
               soft, "ms")
        c.rrect(16, 213, W - 32, 1, 0.5, (255, 255, 255, 34))
        pet = state.get("pet")
        if pet is not None:
            PET.draw_pet(c, pet, 212)
        else:
            F.mascot(c, W / 2, 176, 56, "sleep")
    elif kind == "focus":
        pm = state.get("pomodoro") or {}
        left = max(0, pm.get("end", 0) - time.time())
        total = max(1, pm.get("total", 1))
        brk = pm.get("mode") == "break"
        F.mascot(c, 74, 104, 76, cat_mood("happy" if brk else "focus"))
        c.text(tx, 66, "Перерыв" if brk else "Фокус", "semibold", 16, soft, "ls")
        c.text(tx, 118, mmss(left), "semibold", 44, white, "ls")
        col = (52, 199, 89) if brk else ACCENT
        c.bar(tx, 134, tw, 6, 1 - left / total, (255, 255, 255, 50), col + (255,))
        c.text(tx, 164, "3 касания: остановить", "regular", 11, (255, 255, 255, 140), "ls")
        if state.get("toast"):
            draw_toast(c, state["toast"])
    if kind != "focus" and state.get("completed") and state.get("toast"):
        draw_toast(c, state["toast"])
    frame = Image.alpha_composite(scenes["_plain"], ov).convert("RGB")
    return frame.resize((W, H), Image.LANCZOS)


# ---------------------------------------------------------------- RGB565 с дизерингом
_BAYER = (np.array([[0, 8, 2, 10], [12, 4, 14, 6], [3, 11, 1, 9], [15, 7, 13, 5]]) + 0.5) / 16 - 0.5
_T = np.tile(_BAYER, (H // 4, W // 4)) * 0.85


def rle565(arr):
    """Сжатие для прошивки: сплошной поток токенов.
    Токен c<128: повтор c+1 раз цвета (hi, lo). c>=128: c-127 пикселей как есть."""
    v = arr.reshape(-1).astype(np.uint16)
    cut = np.flatnonzero(v[1:] != v[:-1]) + 1
    starts = np.concatenate(([0], cut)).tolist()
    lens = np.diff(np.concatenate((starts, [v.size]))).tolist()
    be = v.astype(">u2").tobytes()
    toks, lit = [], []

    def flush():
        i = 0
        while i < len(lit):
            ch = lit[i:i + 128]
            toks.append(bytes([127 + len(ch)]) + b"".join(be[2 * p:2 * p + 2] for p in ch))
            i += 128
        lit.clear()

    for st, ln in zip(starts, lens):
        if ln < 3:                              # 1-2 пикселя выгоднее как есть
            lit.extend(range(st, st + ln))
            continue
        flush()
        col = be[2 * st:2 * st + 2]
        while ln > 0:
            n = min(ln, 128)
            toks.append(bytes([n - 1]) + col)
            ln -= n
    flush()
    return b"".join(toks)


def to565(img, dither=True):
    a = np.asarray(img).astype(np.float32)
    if not dither:
        r = np.clip(np.round(a[..., 0] * 31 / 255), 0, 31).astype(np.uint16)
        g = np.clip(np.round(a[..., 1] * 63 / 255), 0, 63).astype(np.uint16)
        b = np.clip(np.round(a[..., 2] * 31 / 255), 0, 31).astype(np.uint16)
        return (r << 11) | (g << 5) | b
    r = np.clip(np.round(a[..., 0] * 31 / 255 + _T), 0, 31).astype(np.uint16)
    g = np.clip(np.round(a[..., 1] * 63 / 255 + _T), 0, 63).astype(np.uint16)
    b = np.clip(np.round(a[..., 2] * 31 / 255 + _T), 0, 31).astype(np.uint16)
    return (r << 11) | (g << 5) | b


# ---------------------------------------------------------------- связь с Nano
class Link:
    def __init__(self, port, baud):
        self.rle_ok = True
        self.port, self.baud, self.ser = port, baud, None

    @staticmethod
    def find_port(want):
        """Порт Nano: заданный, если он есть; иначе первый CH340/FTDI/Arduino."""
        from serial.tools import list_ports
        ports = list(list_ports.comports())
        names = [p.device for p in ports]
        if want and want.lower() != "auto" and want in names:
            return want
        for p in ports:
            if p.vid in (0x1A86, 0x0403, 0x2341, 0x10C4):   # CH340, FTDI, Arduino, CP210x
                return p.device
        raise IOError("Nano не найдена: проверь USB-кабель")

    def open(self):
        import serial
        port = self.find_port(self.port)
        self.ser = serial.Serial(port, self.baud, timeout=0.2)
        # Открытие порта перезагружает Nano. Готовая прошивка сама присылает 'H'.
        # Ждём его, а не фиксированную паузу: старый загрузчик может работать дольше 2 с.
        t_end = time.monotonic() + 10
        while time.monotonic() < t_end:
            if self.ser.read(1) == b"H":
                break
        else:
            self.ser.reset_input_buffer()     # плата без автосброса: спрашиваем сами
            self.ser.write(b"\xA5\x5A\x03")
            self._expect(b"H")
        print(f"Экран на {port} подключён")

    def close(self):
        try:
            if self.ser:
                self.ser.close()
        finally:
            self.ser = None

    def _read1(self, timeout):
        self.ser.timeout = timeout
        return self.ser.read(1)

    def _expect(self, ch, timeout=3.0):
        got = self._read1(timeout)
        if got != ch:
            raise IOError(f"ожидался {ch!r}, получено {got!r}")

    def rect(self, x, y, arr):
        h, w = arr.shape
        if self.rle_ok:
            runs = rle565(arr)
            if len(runs) < arr.size * 2 * 0.8:      # сжатие окупается: однотонный фон, текст
                try:
                    return self._rect_rle(x, y, w, h, runs)
                except IOError as e:
                    print("сжатие не принято прошивкой, шлю как раньше:", e)
                    self.rle_ok = False
                    raise
        self.ser.write(b"\xA5\x5A\x01" + struct.pack("<HHHH", x, y, w, h))
        self._expect(b"R")
        self._stream(arr.astype(">u2").tobytes())

    def _rect_rle(self, x, y, w, h, runs):
        self.ser.write(b"\xA5\x5A\x06" + struct.pack("<HHHH", x, y, w, h))
        self._expect(b"R")
        self._stream(runs)

    def _stream(self, runs):
        """Nano шлёт A на каждые 256 принятых байт; в пути держим не больше 1,5 КБ (её кольцо)."""
        sent, acked, done = 0, 0, False
        deadline = time.monotonic() + 3 + len(runs) / 20_000
        while not done:
            while sent < len(runs) and sent - acked * 256 <= 1536 - 256:
                self.ser.write(runs[sent:sent + 256])
                sent += 256
            got = self.ser.read(max(1, self.ser.in_waiting))
            for ch in got:
                if ch == 0x41:
                    acked += 1
                elif ch == 0x4B:
                    done = True
                else:
                    raise IOError(f"пиксели: ответ {bytes([ch])!r}")
            if time.monotonic() > deadline:
                raise IOError("пиксели: нет ответа")

    def beep(self, ms):
        self.ser.write(b"\xA5\x5A\x02" + struct.pack("<HH", 0, ms))
        self._expect(b"K")

    def brightness(self, v):
        self.ser.write(b"\xA5\x5A\x05" + bytes([max(0, min(255, int(v)))]))
        self._expect(b"K")

    def events(self):
        """Забирает все накопленные события кнопки: 'T', 'D', 'L'."""
        out = []
        for _ in range(8):
            self.ser.write(b"\xA5\x5A\x04")
            got = self._read1(1.0)
            if got in (b"T", b"D", b"L", b"P"):
                out.append(got.decode())
            elif got == b"0":
                break
            else:
                raise IOError(f"кнопка: ответ {got!r}")
        return out


BAND = 48              # смена страницы идёт полосами по 48 строк: между ними можно прервать


def send_diff(link, new, last, stop=None):
    """Шлёт только изменившиеся участки. Возвращает то, что теперь на экране.
    stop(): проверка между полосами большого кадра: True = бросить кадр (новое касание)."""
    if last is None or (new != last).mean() > 0.3:      # первый кадр или смена страницы
        screen = np.zeros_like(new) if last is None else last.copy()
        changed = np.ones(new.shape, bool) if last is None else new != last
        rows = np.where(changed.any(1))[0]
        cols = np.where(changed.any(0))[0]
        y0, y1, x0, x1 = rows[0], rows[-1] + 1, cols[0], cols[-1] + 1
        for b0 in range(y0, y1, BAND):
            b1 = min(y1, b0 + BAND)
            link.rect(int(x0), int(b0), new[b0:b1, x0:x1])
            screen[b0:b1, x0:x1] = new[b0:b1, x0:x1]
            if stop is not None and b1 < y1 and stop():
                return screen                           # недорисовано: следующий кадр дошлёт разницу
        return screen
    changed = new != last
    rows = np.where(changed.any(1))[0]
    if not len(rows):
        return new
    boxes = []
    for b0 in range(0, H, 16):
        band = changed[b0:b0 + 16]
        if not band.any():
            continue
        r = np.where(band.any(1))[0]
        cl = np.where(band.any(0))[0]
        box = [b0 + r[0], b0 + r[-1] + 1, cl[0], cl[-1] + 1]
        if boxes:                               # склеиваем: одно ожидание ответа ~16 мс дороже
            p = boxes[-1]                       # нескольких тысяч лишних пикселей
            m = [p[0], box[1], min(p[2], box[2]), max(p[3], box[3])]
            area = lambda q: (q[1] - q[0]) * (q[3] - q[2])
            if area(m) - area(p) - area(box) < 5000:
                boxes[-1] = m
                continue
        boxes.append(box)
    for y0, y1, x0, x1 in boxes:
        link.rect(int(x0), int(y0), new[y0:y1, x0:x1])
    return new


# ---------------------------------------------------------------- данные
def read_weather():
    url = ("https://api.open-meteo.com/v1/forecast"
           f"?latitude={CONFIG['lat']}&longitude={CONFIG['lon']}"
           "&current=temperature_2m,weather_code,is_day,relative_humidity_2m,apparent_temperature,wind_speed_10m"
           "&wind_speed_unit=ms"
           "&hourly=temperature_2m,weather_code,is_day"
           "&daily=temperature_2m_max,temperature_2m_min,sunrise,sunset&timezone=auto&forecast_days=2")
    with urllib.request.urlopen(url, timeout=5) as r:
        d = json.load(r)
    cur, day = d["current"], d["daily"]
    if any(cur.get(k) is None for k in ("temperature_2m","weather_code","is_day")):
        raise ValueError("Incomplete current weather")
    hr = d.get("hourly") or {}
    hours = [{"t": datetime.fromisoformat(t), "temp": temp, "code": code, "is_day": day_ == 1}
             for t, temp, code, day_ in zip(*(hr.get(k) or () for k in
                                              ("time", "temperature_2m", "weather_code", "is_day")))
             if temp is not None and code is not None]
    return {"hours": hours, "temp": cur["temperature_2m"], "code": cur["weather_code"], "is_day": cur["is_day"],
            "feel":cur.get("apparent_temperature"),"humidity":cur.get("relative_humidity_2m"),
            "wind":cur.get("wind_speed_10m"),
            "max": day["temperature_2m_max"][0], "min": day["temperature_2m_min"][0],
            "sunrise": (day.get("sunrise") or [None])[0], "sunset": (day.get("sunset") or [None])[0]}


def read_weather_cached():
    try:
        return read_weather()
    except Exception:
        return None


_nvml = None


def read_nvidia():
    global _nvml
    try:
        import pynvml
        if _nvml is None:
            pynvml.nvmlInit()
            _nvml = pynvml.nvmlDeviceGetHandleByIndex(0)
        return (float(pynvml.nvmlDeviceGetUtilizationRates(_nvml).gpu),
                float(pynvml.nvmlDeviceGetTemperature(_nvml, pynvml.NVML_TEMPERATURE_GPU)))
    except Exception:
        _nvml = False if _nvml is None else _nvml
        return None, None


GPU_WORDS = ("geforce", "radeon", "nvidia", "graphics", " arc", "gpu")
CPU_TEMP_NAMES = ("CPU Package", "Core (Tctl/Tdie)", "Core Average", "Tdie", "Tctl")


def read_lhm():
    """Температуры и нагрузка из LibreHardwareMonitor (веб-сервер на порту 8085)."""
    with urllib.request.urlopen(CONFIG["lhm_url"], timeout=1) as r:
        root = json.load(r)
    found = {}

    def num(v):
        try:
            return float(v.split()[0].replace(",", "."))
        except Exception:
            return None

    def walk(n, path):
        t, v = n.get("Text", ""), n.get("Value", "")
        if v and len(path) >= 2:
            group, hw = path[-1], path[-2].lower()
            is_gpu = any(wd in hw for wd in GPU_WORDS)
            discrete = any(wd in hw for wd in ("geforce", "radeon", "nvidia"))
            if group == "Temperatures" and "°C" in v:
                if is_gpu and t in ("GPU Core", "GPU Temperature"):
                    if discrete or "gpu_t" not in found:
                        found["gpu_t"] = num(v)
                elif not is_gpu and t in CPU_TEMP_NAMES and "cpu_t" not in found:
                    found["cpu_t"] = num(v)
            if group == "Load" and "%" in v and is_gpu and t == "GPU Core":
                if discrete or "gpu" not in found:
                    found["gpu"] = num(v)
        for ch in n.get("Children", []):
            walk(ch, path + [t])

    walk(root, [])
    return found


async def _pick_session():
    """Выбирает сессию с музыкой: плееры всегда, браузеры только с альбомом (не видео)."""
    from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
    mgr = await Manager.request_async()
    best = None
    for s in mgr.get_sessions():
        app = (s.source_app_user_model_id or "").lower()
        if any(w.lower() in app for w in CONFIG["music_ignore"]):
            continue
        try:
            props = await s.try_get_media_properties_async()
        except Exception:
            continue
        if not props.title:
            continue
        if any(w in app for w in CONFIG["browsers"]) and not props.album_title:
            continue                         # видео из браузера (YouTube и т.п.)
        playing = int(s.get_playback_info().playback_status) == 4
        rank = 2 if playing else 1
        if best is None or rank > best[0]:
            best = (rank, s, props, playing)
    return best


async def _music_async(cache):
    best = await _pick_session()
    if best is None:
        return None
    _, s, props, playing = best
    tl = s.get_timeline_properties()
    pos, dur = tl.position.total_seconds(), tl.end_time.total_seconds()
    try:
        if playing:
            pos += (datetime.now(tl.last_updated_time.tzinfo) - tl.last_updated_time).total_seconds()
    except Exception:
        pass
    key = (props.title, props.artist)
    if cache.get("key") != key:
        cache["key"], cache["art"] = key, None
        try:
            from winrt.windows.storage.streams import Buffer, InputStreamOptions
            if props.thumbnail is not None:
                stream = await props.thumbnail.open_read_async()
                buf = Buffer(stream.size)
                await stream.read_async(buf, buf.capacity, InputStreamOptions.READ_AHEAD)
                cache["art"] = Image.open(io.BytesIO(bytes(buf))).convert("RGB")
        except Exception as e:
            print("обложка не прочитана:", e)
    return {"title": Raw(props.title or ""), "artist": Raw(props.artist or ""), "playing": playing,
            "pos": min(pos, dur) if dur else pos, "dur": dur, "art": cache["art"],
            "album": Raw(props.album_title or ""), "pos_t": time.time()}


async def _toggle_async():
    best = await _pick_session()             # пауза именно у музыки, а не у видео
    if best is not None:
        await best[1].try_toggle_play_pause_async()


def toggle_music():
    try:
        asyncio.run(_toggle_async())
    except Exception as e:
        print("пауза трека:", e)


class Collector:
    def __init__(self):
        import psutil
        self.psutil = psutil
        psutil.cpu_percent(None)
        self.state = {"weather": None, "music": None, "sys": {}, "tasks": None, "game": None,
                      "hist": {k: deque(maxlen=HIST_LEN) for k in ("cpu", "gpu", "ram")}}
        self._t, self._art = {}, {}
        self.lyr = F.Lyrics()
        self.tasks = TK.Tasks(HERE / CONFIG["tasks_file"])
        self.closed = []                                # только что закрытые дела

    def due(self, key, every):
        now = time.monotonic()
        if now - self._t.get(key, -1e9) >= every:
            self._t[key] = now
            return True
        return False

    def refresh_music(self):
        self._t.pop("music", None)

    def update(self):
        if self.due("sys", 2):
            vm = self.psutil.virtual_memory()
            s = {"cpu": self.psutil.cpu_percent(None), "ram": vm.percent,
                 "ram_used": (vm.total - vm.available) / 2**30, "ram_total": vm.total / 2**30}
            s["gpu"], s["gpu_t"] = read_nvidia()
            if self._t.get("lhm_fail", -1e9) < time.monotonic() - 30:
                try:
                    for k, v in read_lhm().items():
                        if s.get(k) is None:
                            s[k] = v
                except Exception:
                    self._t["lhm_fail"] = time.monotonic()
            self.state["sys"] = s
            for k in ("cpu", "gpu", "ram"):
                self.state["hist"][k].append(s.get(k))
        if self.due("music", 1):
            try:
                self.state["music"] = asyncio.run(_music_async(self._art))
                m = self.state["music"]
                if m and CONFIG.get("lyrics", True):
                    m["lyrics"] = self.lyr.get(m)
            except ImportError:
                self.state["music"] = None
            except Exception as e:
                print("музыка:", e)
        if self.due("tasks", 2):
            self.state["tasks"] = self.tasks.read()
            self.closed += (self.state["tasks"] or {}).get("closed", [])
        if self.due("game", 5):
            try:
                self.state["game"] = F.read_game(self.psutil, CONFIG.get("game_dirs") or (),
                                                 CONFIG.get("game_ignore") or ())
            except Exception as e:
                print("игра:", e)
        if self.due("weather", 600):
            try:
                self.state["weather"] = read_weather()
            except Exception as e:
                print("погода:", e)
                self._t["weather"] = time.monotonic() - 540      # повтор через минуту


class Alerts:
    """Гудок и подпись, когда CPU или GPU горячее alert_temp. Повтор после остывания на 8°."""
    def __init__(self):
        self.hot = set()

    def check(self, sysd, snd, say):
        limit = CONFIG.get("alert_temp")
        for key in ("cpu", "gpu"):
            temp = (sysd or {}).get(key + "_t")
            if not limit or temp is None or temp < limit - 8:
                self.hot.discard(key)
            elif temp >= limit and key not in self.hot:
                self.hot.add(key)
                if CONFIG["beeps"]:
                    snd.play("alarm")
                say(f"{key.upper()} перегрелся: {deg(temp)}", 5)
        return bool(self.hot)


def demo_state():
    now = time.time()
    from vistas import scene
    art = scene("music",1).crop((150,0,259,109)).convert("RGB")
    demo_stats = ST.Stats(Path(os.environ.get("TEMP", ".")) / "deskscreen_demo_stats.json")
    dd = demo_stats.today()
    dd.update(pc=6.3 * 3600, focus=1.4 * 3600, game=1.1 * 3600, music=3 * 3600, tasks=7)
    for hh_, (p_, c_, g_) in {9: (50, 20, 0), 10: (58, 40, 0), 11: (55, 35, 0), 12: (30, 10, 0),
                              14: (60, 45, 0), 15: (58, 30, 0), 16: (40, 10, 0), 19: (50, 0, 35),
                              20: (60, 0, 31)}.items():
        dd["hours"]["pc"][hh_], dd["hours"]["focus"][hh_], dd["hours"]["game"][hh_] = \
            p_ * 60, c_ * 60, g_ * 60
    start = datetime.now().replace(minute=0, second=0, microsecond=0)
    hours = [{"t": start + timedelta(hours=i), "temp": -3 + 4 * np.sin(i / 4), "code": code,
              "is_day": 8 <= (start + timedelta(hours=i)).hour < 16}
             for i, code in enumerate((3, 3, 3, 3, 71, 71, 71, 3, 3, 2, 2, 0, 0, 0))]
    plan = TK.Tasks.parse(["# План на сегодня", "- [x] Разобрать почту", "- [x] Заказать резисторы",
                           "- [ ] Спаять новую плату", "- [ ] Дописать прошивку", "- [ ] Прогулка"])
    return {"stats": demo_stats, "tasks": plan,
            "weather": {"temp": -3.4, "code": 3, "is_day": 0, "max": 1, "min": -5,
                        "feel":-7, "wind":4, "humidity":82, "hours": hours},
            "music": {"title": "Название трека очень длинное для панели", "artist": "Исполнитель",
                      "playing": True, "pos": 75, "dur": 210, "art": art},
            "game": {"name": "Hollow Knight: Silksong", "start": now - 4980},
            "pomodoro": {"mode": "focus", "end": now + 1122, "total": 1500},
            "special": {"phrase": "Создай сегодня что-то великое"},
            "sys": {"cpu": 23, "cpu_t": 54, "gpu": 12, "gpu_t": 48, "ram": 61,
                    "ram_used": 19.5, "ram_total": 32},
            "hist": {"cpu": [18 + 14 * np.sin(i / 5) ** 2 + (i % 7) for i in range(60)],
                     "gpu": [6 + 40 * (20 < i < 34) + (i % 5) for i in range(60)],
                     "ram": [55 + i / 10 for i in range(60)]}}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", default=CONFIG["port"])
    ap.add_argument("--preview", metavar="PNG")
    ap.add_argument("--demo", action="store_true")
    ap.add_argument("--demo-lyrics", action="store_true",
                    help="Показать на устройстве демонстрацию синхронного текста")

    args = ap.parse_args()
    if args.demo_lyrics: args.demo=True
    demo_start=None

    scenes, styles, report = build_scene()
    if args.preview:
        p = Path(args.preview)
        state = demo_state()
        allp = PAGE_ORDER + ["lyrics"] + list(SPECIAL)
        rows = (len(allp) + 1) // 2
        sheet = Image.new("RGB", (W * 2 + 12, H * rows + 12 * (rows - 1)), (24, 24, 28))
        for i, page in enumerate(allp):
            if page=="lyrics":
                from captions import demo_track
                img=render(dict(state,music=demo_track(state['music'])),scenes,styles,"music")
            else:
                img = render(state, scenes, styles, page)
            out = p.with_name(f"{p.stem}_{i + 1}_{page}.png")
            img.resize((W * 3, H * 3), Image.NEAREST).save(out)
            sheet.paste(img, ((i % 2) * (W + 12), (i // 2) * (H + 12)))
        sheet.save(p)
        for k, (cp, cs) in report.items():
            print(f"{k:8s} контраст: основной {cp:.1f}:1, вторичный {cs:.1f}:1")
        return

    link, col, alerts = Link(args.port, CONFIG["baud"]), Collector(), Alerts()
    snd = F.Sound(link, CONFIG)
    ev_thread = F.WinEvents()
    ev_thread.start()
    stats = ST.Stats(Path(__file__).with_name("stats.json"))
    last, next_frame = None, 0.0
    night = False if args.demo else night_now(wx=read_weather_cached())
    manual, manual_until = None, 0.0            # страница, выбранная касанием
    special = {"kind": "greet", "until": time.monotonic() + 8,
               "phrase": F.hello_phrase(datetime.now(), stats)}
    locked, dark, pomodoro = False, False, None
    cat = PET.CatPet()
    toast, toast_until = "Кружок сверху: следующая страница", time.monotonic() + 20
    prev = {"auto": None, "game_h": None, "brk": 0}
    completed_until = touched_until = 0
    if args.demo_lyrics:
        special,toast=None,None
    need_light = True
    pending = []                                # касания, пойманные посреди кадра

    def apply_brightness():
        link.brightness(0 if dark else (CONFIG["brightness_night"] if night else CONFIG["brightness_day"]))

    def say(text, sec=2.0):
        nonlocal toast, toast_until
        toast, toast_until = text, time.monotonic() + sec

    def auto_page(state):
        if pomodoro:
            return "focus"
        if state.get("game"):
            return "game"
        return "home"

    def show_bye():
        """Прощание: картинка, 2,5 с, плавное гашение подсветки."""
        nonlocal last, dark
        if link.ser is None:
            return
        stats.save()
        st = dict(col.state, special={"phrase": F.bye_phrase(stats)})
        arr = to565(render(st, scenes, styles, "bye", night=night))
        last = send_diff(link, arr, last)
        time.sleep(2.5)
        dark = True
        apply_brightness()
        time.sleep(0.6)

    while True:
        try:
            if link.ser is None:
                link.open()
                last, need_light = None, True
            # события Windows
            while not ev_thread.q.empty():
                ev = ev_thread.q.get()
                if ev in ("shutdown", "logoff", "sleep"):
                    try:
                        show_bye()
                    finally:
                        ev_thread.bye_done.set()
                elif ev in ("logon", "unlock", "resume"):
                    locked, dark = False, False
                    special = {"kind": "greet", "until": time.monotonic() + 8,
                               "phrase": F.hello_phrase(datetime.now(), stats)}
                    apply_brightness()
                    snd.play("hello")
                    next_frame = 0.0
                elif ev == "lock":
                    locked = True
                    special = {"kind": "lock", "until": 1e18,
                               "phrase": F.pick(F.PHRASES_LOCK, time.time() // 600)}
                    next_frame = 0.0
            # кнопка
            evs, pending[:] = pending + link.events(), []
            for ev in evs:
                touched_until = time.monotonic()+3
                if CONFIG["click"]:
                    link.beep(12)
                if special and special["kind"] == "lock" and ev in ("T", "D"):
                    cat.react("pet")                    # погладили
                    snd.play("purr", force=True)
                elif special and special["kind"] in ("greet", "bye") and ev == "T":
                    special = None                      # касание убирает приветствие
                elif ev in ("T", "D"):                   # касание: вперёд; два быстрых: на 2 вперёд
                    cur = manual or prev["auto"] or "home"
                    i = PAGE_ORDER.index(cur) if cur in PAGE_ORDER else -1
                    manual = PAGE_ORDER[(i + (2 if ev == "D" else 1)) % len(PAGE_ORDER)]
                    manual_until = (time.monotonic() + CONFIG.get("manual_hold", 60)
                                    if CONFIG.get("auto_pages") else float("inf"))
                    say(PAGE_TITLES[manual], 1.5)
                elif ev == "P":
                    if pomodoro:
                        pomodoro = None
                        say("Таймер остановлен")
                    else:
                        mins = CONFIG.get("pomodoro_min", [25, 5])[0]
                        pomodoro = {"mode": "focus", "end": time.time() + mins * 60, "total": mins * 60}
                        manual = None
                        say(f"Фокус {mins} минут")
                        snd.play("start", force=True)
                elif ev == "L" and not args.demo and not special and manual == "work" and col.tasks.complete():
                    col._t.pop("tasks", None)           # дело отмечено: перечитать список сразу
                elif ev == "L" and not args.demo:
                    toggle_music()
                    col.refresh_music()
                    say("Пауза / продолжить", 1.5)
                next_frame = 0.0
            snd.pump()
            now = time.monotonic()
            if now >= next_frame and not dark:
                if args.demo:
                    state = demo_state()
                    if args.demo_lyrics:
                        from captions import demo_track
                        if demo_start is None: demo_start=now
                        state["music"]=demo_track(state["music"],(now-demo_start)%26)
                else:
                    col.update()
                    state = dict(col.state)
                # помодоро
                if pomodoro and time.time() >= pomodoro["end"]:
                    snd.play("pomodoro", force=True)
                    if pomodoro["mode"] == "focus":
                        mins = CONFIG.get("pomodoro_min", [25, 5])[1]
                        pomodoro = {"mode": "break", "end": time.time() + mins * 60, "total": mins * 60}
                        say(f"Перерыв {mins} минут", 4)
                    else:
                        pomodoro = None
                        say("Перерыв окончен", 4)
                # закрытые дела (кнопкой или в самом файле)
                closed, col.closed = col.closed, []
                for text in closed:
                    stats.task_done()
                if closed:
                    snd.play("done")
                    completed_until = now + 5
                    if locked:
                        cat.react("happy")
                    say(Raw(tr("Готово") + ": " + closed[-1]), 4)
                state["completed"] = now < completed_until
                if now < touched_until:
                    state["pose"]="turn"
                # часы в игре
                gm = state.get("game")
                if gm:
                    hrs = int((time.time() - gm["start"]) // 3600)
                    if prev["game_h"] is not None and hrs > prev["game_h"] and CONFIG.get("game_hour_beep", True):
                        snd.play("hour")
                        say(f"Ты играешь уже {hrs} ч", 5)
                    prev["game_h"] = hrs
                else:
                    prev["game_h"] = None
                # статистика и настроение кота
                if not args.demo:
                    stats.tick(state, locked, bool(pomodoro) and pomodoro["mode"] == "focus")
                streak = stats.streak()
                CAT["tired"] = streak > 2 * 3600 or (6 > datetime.now().hour >= 1)
                state["stats"] = stats
                # какая страница
                if CONFIG.get("auto_pages"):
                    ap = auto_page(state)
                else:                                   # без автопереключения: только таймер фокуса
                    ap = "focus" if pomodoro else "home"
                if not state["completed"] and ap != prev["auto"] and prev["auto"] is not None and not manual and ap != "home":
                    say(PAGE_TITLES.get(ap, "Фокус"), 2)
                prev["auto"] = ap
                if manual and now > manual_until:
                    manual = None
                if special and now > special["until"]:
                    special = None
                page = special["kind"] if special else (manual or ap)
                if args.demo_lyrics and not special and not manual and not pomodoro:
                    page="music"
                if toast and now >= toast_until:
                    toast = None
                if page == "lock":
                    cat.update(night=snd.quiet(), act=cat_activity())
                state.update(toast=toast, pomodoro=pomodoro, pet=cat, night=night,
                             special=special or {})
                if night_now(wx=state.get("weather")) != night:    # ночной режим по солнцу
                    night = not night
                    apply_brightness()
                F.RAIN = F.is_rain(state.get("weather"))
                state["hot"] = alerts.check(state.get("sys"), snd, say)
                dim = 0.35 if (night and CONFIG["soft_dim"]) else 1.0
                # Full-width moving skies compress well only without Bayer noise.
                flat = (page=="home" and CONFIG.get("home_layout")=="clock") or (
                    page=="music" and bool((state.get("music") or {}).get("lyrics")))
                arr = to565(render(state, scenes, styles, page, dim, night), dither=not flat)
                def touched():                  # касание во время большого кадра: бросаем его
                    pending.extend(link.events())
                    return bool(pending)
                last = send_diff(link, arr, last, touched)
                if need_light:                      # подсветка только с готовой картинкой
                    apply_brightness()
                    need_light = False
                anim = page in SPECIAL or page in ("work", "game") or (
                    page == "music" and (state.get("music") or {}).get("lyrics")) or (
                    page == "music" and not (state.get("music") or {}).get("title"))
                step = 0.5 if anim else 1.0
                if CONFIG.get("home_layout") == "clock":
                    step = 0.33
                if page=="day" and CONFIG.get("home_layout")=="clock":
                    step=.125
                if page=="home" and 300<=time.time()%600<316 and CONFIG.get("home_layout")=="clock":
                    step=.09
                if page == "lock":
                    step = 0.05                         # кот ходит: кадр с движением ~0,1 с, без движения почти бесплатен
                next_frame = min(now + step, toast_until if toast else now + step)
                if pending:                             # было касание: сразу следующий кадр
                    next_frame = 0.0
            time.sleep(0.05)
        except KeyboardInterrupt:
            break
        except Exception as e:
            print("связь с экраном:", e)
            link.close()
            last = None
            time.sleep(3)


if __name__ == "__main__":
    main()
