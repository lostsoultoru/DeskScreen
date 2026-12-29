"""DeskScreen: кот, фразы, игры, тексты песен, звуки, события Windows."""
from i18n import Raw
import json
import queue
import threading
import time
from datetime import datetime
from pathlib import Path

# ---------------------------------------------------------------- маскот
# Серый полосатый пиксельный кот. Спрайт 32x24, левая половина зеркалится, хвост и эмоции накладываются сверху.
PAL = {
    "K": (34, 36, 44), "O": (146, 150, 162), "L": (190, 194, 204), "D": (92, 96, 110),
    "C": (226, 228, 234), "P": (242, 128, 140), "G": (138, 214, 84), "B": (24, 20, 20),
    "W": (255, 255, 255), "H": (48, 52, 70), "A": (90, 200, 255), "R": (255, 132, 120),
}
_HALF = [
    "..K.........",
    "..KK........",
    "..KPK.......",
    "..KPOK......",
    ".KOPPOKKKKKK",
    ".KOOOOOODOOD",
    "KOOOOOOOOOOO",
    "KOLLOOOOOOOO",
    "KOOOWBGOOOOO",
    "KOOOGBGOOOOO",
    "KDDOGBGOOOOO",
    "KOOOOOOOCCCP",
    "KDDOOOOOCKCK",
    ".KOOOOOOCCKC",
    "..KKOOOOOOOO",
    "....KKOOOCCC",
    "....KOOOCCCC",
    "...KOOOOCCCC",
    "...KOODOOCCC",
    "...KOOOOOCCC",
    "...KODOOOCCC",
    "...KOOOKCCCK",
    "...KOOOKCKCK",
    "....KKKKKKKK",
]
OFF = 4                                     # слева место под поднятую лапку
_TAIL = {12: (25, "KK"), 13: (24, "KDDK"), 14: (24, "KOOK"), 15: (25, "KOK"), 16: (25, "KDK"),
         17: (25, "KOK"), 18: (25, "KOK"), 19: (24, "KOK"), 20: (23, "KOOK"), 21: (21, "KOOK"),
         22: (21, "KKK")}
_PAW = {2: (1, "KK"), 3: (0, "KCCK"), 4: (0, "KCCK"), 5: (0, "KKKK"), 6: (0, "KOOK"),
        7: (0, "KOOK"), 8: (0, "KOOK"), 9: (0, "KOOK"), 10: (0, "KOOK"), 11: (0, "KOOK"),
        12: (0, "KOOK"), 13: (0, "KOOK"), 14: (0, "KOOK"), 15: (1, "KOOK"), 16: (2, "KOOK"),
        17: (3, "KOOK")}
# глаза: 3x3 в строках 8-10, столбцы 4-6 (правый глаз зеркальный)
_EYES = {
    "normal": ("WBG", "GBG", "GBG"),
    "blink":  ("OOO", "KKK", "OOO"),
    "sleep":  ("OOO", "KOK", "OKO"),
    "happy":  ("OKO", "KOK", "OOO"),
    "focus":  ("KKK", "GBG", "OOO"),
    "wide":   ("WGG", "GBB", "GBB"),
    "tired":  ("OOO", "KKK", "GBG"),     # веки опущены
    "sad":    ("OOK", "GBG", "OBO"),     # брови домиком, взгляд вниз
    "scared": ("WWW", "WKW", "WWW"),     # глаза-блюдца, крошечный зрачок
    "stretch": ("OOO", "KKK", "OOO"),    # зевает, глаза зажмурены
    "eat":    ("OOO", "OBO", "GBG"),     # смотрит в миску
    "groom":  ("OKO", "KOK", "OOO"),     # довольные закрытые глаза
}
_GROOM = {10: "KCCK", 11: "KCCK", 12: "KOOK", 13: "KOOK", 14: "KOOK", 15: "KOOK", 16: "KOOK"}
_cache = {}


def _sprite(mood, f=0):
    if (mood, f) in _cache:
        return _cache[(mood, f)]
    from PIL import Image
    rows = [list("." * OFF + r + r[::-1] + "....") for r in _HALF]
    put = lambda y, x, ch: rows[y].__setitem__(x + OFF, ch)
    for y, (x, px) in _TAIL.items():
        if f and y <= 14:                       # кадр 2: кончик хвоста отклонён к спине
            x -= 2 if y <= 13 else 1
        for i, ch in enumerate(px):
            if rows[y][x + i + OFF] == ".":
                put(y, x + i, ch)
    eyes = _EYES.get({"wave": "happy", "game": "normal", "game_blink": "blink"}.get(mood, mood),
                     _EYES["normal"])
    for k, line in enumerate(eyes):
        for i, ch in enumerate(line):
            put(8 + k, 4 + i, ch)
            put(8 + k, 19 - i, ch)
    if mood in ("happy", "wave"):                                  # румянец
        put(11, 2, "R"); put(11, 3, "R"); put(11, 20, "R"); put(11, 21, "R")
    if mood == "sad":                                              # рот уголками вниз
        for y, xs, ch in ((12, (9, 10, 11), "CKK"), (13, (9, 10, 11), "KCC")):
            for x, c in zip(xs, ch):
                put(y, x, c); put(y, 23 - x, c)
    if mood == "stretch":                                          # зевок и обе лапы вверх
        for y in (12, 13, 14):
            for x in (10, 11):
                put(y, x, "K" if y == 12 or x == 10 else "P")
                put(y, 23 - x, "K" if y == 12 or x == 10 else "P")
        for y, (x, px) in _PAW.items():
            yy = y - (1 if f else 0)
            if 0 <= yy:
                for i, ch in enumerate(px):
                    rows[yy][x + i] = ch
                    rows[yy][2 * OFF + 23 - (x + i)] = ch          # правая лапа зеркально
    if mood == "eat" and f:                                        # жуёт
        put(13, 11, "K"); put(13, 12, "K")
    if mood == "groom":                                            # лапка у рта, язычок
        put(13, 10, "P")
        for y, px in _GROOM.items():
            yy = y - (1 if f else 0)
            for i, ch in enumerate(px):
                rows[yy][OFF + 6 + i] = ch
    if mood == "scared":                                           # рот «о»
        for y, x in ((12, 11), (12, 12), (13, 11), (13, 12)):
            put(y, x, "K")
    if mood == "wide":                                             # открытый рот
        put(13, 11, "P"); put(13, 12, "P")
    if mood in ("game", "game_blink"):                             # наушники
        for x in range(4, 20):
            put(3, x, "H")
        for x in (1, 22):
            for y in (4, 5, 6):
                put(y, x, "H")
        for x0 in (-1, 21):
            for y in range(7, 13):
                for x in range(x0, x0 + 3):
                    put(y, x, "A" if (x == x0 + 1 and 8 <= y <= 11) else "H")
    if mood == "wave":                                             # поднятая лапка
        for y, (x, px) in _PAW.items():
            if f and y <= 7:                    # кадр 2: лапка качнулась
                x += 1
            for i, ch in enumerate(px):
                rows[y][x + i] = ch
    im = Image.new("RGBA", (len(rows[0]), len(rows)), (0, 0, 0, 0))
    for y, r in enumerate(rows):
        for x, ch in enumerate(r):
            if ch != ".":
                im.putpixel((x, y), PAL[ch] + (255,))
    _cache[(mood, f)] = im
    return im


MOODS = ("normal", "happy", "sleep", "focus", "wide", "game", "wave")


RAIN = False          # за окном дождь: кот сидит под зонтом (ставит основной цикл)
_UMB = {}


def is_rain(wx):
    code = (wx or {}).get("code")
    return code is not None and (51 <= code <= 67 or 80 <= code <= 82 or code >= 95)


def _umbrella_sprite():
    """Пиксельный купол зонта 31×8 с полосками и волнистым краем."""
    if "u" in _UMB:
        return _UMB["u"]
    from PIL import Image
    import math
    W_, H_ = 31, 8
    im = Image.new("RGBA", (W_, H_), (0, 0, 0, 0))
    c1, c2, kk = (88, 140, 255, 255), (150, 190, 255, 255), PAL["K"] + (255,)
    for y in range(H_):
        hw = 15 * math.sqrt(max(0.0, 1 - ((H_ - 1 - y) / H_) ** 2))
        for x in range(W_):
            dx = abs(x - 15)
            if dx > hw + 0.3:
                continue
            if y == H_ - 1 and (x % 5) in (2, 3) and 0 < x < W_ - 1:
                continue                                   # волнистый край
            edge = dx > hw - 1.1 or y == 0
            col = kk if edge else (c1 if (x // 5) % 2 == 0 else c2)
            im.putpixel((x, y), col)
    for x in range(W_):                                    # нижняя кромка тёмная
        if im.getpixel((x, H_ - 1))[3] and im.getpixel((x, H_ - 2))[3]:
            im.putpixel((x, H_ - 2), kk) if (x % 5) in (2, 3) else None
    _UMB["u"] = im
    return im


def umbrella(c, cx, bottom, k, t=None, stick_to=None):
    """Зонт с центром cx, нижний край купола на bottom (экранные пиксели), k: масштаб клетки.
    stick_to: до какой высоты рисовать ручку (её потом закрывает кот)."""
    from PIL import Image
    t = time.time() if t is None else t
    sp = _umbrella_sprite()
    ss = c.ss
    kk = PAL["K"] + (255,)
    if stick_to is not None:
        c.rrect(cx - k / 2, bottom - k, k, stick_to - bottom + k, 0, kk)
    x0, y0 = round(cx - sp.width * k / 2), round(bottom - sp.height * k)
    c.rrect(cx - k / 2, y0 - 2 * k, k, 2 * k, 0, kk)               # шпиль
    big = sp.resize((sp.width * k * ss, sp.height * k * ss), Image.NEAREST)
    c.img.paste(big, (x0 * ss, y0 * ss), big)
    # капли сбоку от купола
    ph = (t * 1.0) % 1
    for i, dx in enumerate((-17, -19, 17, 19)):
        q = (ph + i * 0.37) % 1
        yy = y0 + (q * 26 - 2) * k
        c.rrect(cx + dx * k, yy, max(1, k * 0.6), 2 * k, 0, (150, 200, 255, int(200 * (1 - q * 0.6))))


def mascot(c, cx, cy, s, mood="normal", t=None):
    """Пиксельный кот с центром тела (cx, cy); s: примерная высота в пикселях экрана."""
    from PIL import Image
    t = time.time() if t is None else t
    if int(t) % 6 == 2:                                            # моргает раз в 6 с
        mood = {"normal": "blink", "game": "game_blink"}.get(mood, mood)
    k = max(1, round(s * 1.05 / 24))                               # целый масштаб: пиксели чёткие
    f = int(t * 2) % 2 if mood in ("wave", "happy", "normal", "game", "wide", "focus", "eat",
                                   "groom") else int(t) % 2
    if mood == "sleep":
        f = int(t / 1.5) % 2                   # во сне хвост шевелится медленно
    if mood == "scared":
        f = 0
        cx += (k if int(t * 6) % 2 else -k) / 2                    # дрожит
    sp = _sprite(mood, f)
    ss = c.ss                                                      # суперсэмплинг холста
    x0, y0 = round(cx - (OFF + 12) * k), round(cy - 12 * k)
    rain = RAIN
    if rain:                                                       # ручка зонта за котом
        c.rrect(cx - k / 2, y0 + 2 * k, k, 20 * k, 0, PAL["K"] + (255,))
    c.oval(cx + 2 * k, y0 + 23.6 * k, 12 * k, 1.4 * k, (0, 0, 0, 70))
    big = sp.resize((sp.width * k * ss, sp.height * k * ss), Image.NEAREST)
    c.img.paste(big, (x0 * ss, y0 * ss), big)
    if mood == "eat":                                              # миска перед котом
        bx, by = cx, y0 + 21 * k
        c.oval(bx, by - 0.2 * k, 6 * k, 1.6 * k, (150, 96, 60, 255))                 # корм
        c.polygon([(bx - 8 * k, by), (bx + 8 * k, by), (bx + 6 * k, by + 3.5 * k),
                   (bx - 6 * k, by + 3.5 * k)], (226, 84, 84, 255))
        c.rrect(bx - 8 * k, by - 0.5 * k, 16 * k, 1.2 * k, 0.5 * k, (246, 120, 120, 255))
    if rain:
        umbrella(c, cx, y0 + 2 * k, k, t)
    if mood == "scared":                                           # «!» над головой
        c.text(x0 + (OFF + 24) * k, y0 - 1 * k, "!", "semibold", max(10, int(s * 0.32)),
               (255, 214, 10, 255), "mm")
    if mood == "sleep":
        ph = (t / 3) % 1                       # «z» всплывают и тают
        for i, kk in enumerate((0.14, 0.19)):
            q = (ph + i * 0.5) % 1
            a = int(230 * (1 - q))
            c.text(x0 + (OFF + 24 + i * 2 + q * 3) * k, y0 + (3 - q * 6) * k, "z", "semibold",
                   max(8, int(s * kk * 1.3)), (255, 255, 255, a), "mm")


# ---------------------------------------------------------------- фразы
PHRASES_HELLO = {
    "morning": [
        "Создай сегодня что-то великое",
        "Кофе налит? Поехали",
        "Сначала самое сложное, потом приятное",
        "Новый день, чистый лист",
        "Пара задач до обеда, и день удался",
        "Сложные мысли лучше думать утром",
        "Потянись, выпей воды, и вперёд",
        "Сегодня отличный день, чтобы что-то починить",
    ],
    "day": [
        "Хороший день, чтобы закрыть пару задач",
        "Маленькие шаги тоже двигают вперёд",
        "Половина дня позади, вторая твоя",
        "Не забудь пообедать",
        "Глаза боятся, а руки делают",
        "Сделай то, за что завтра скажешь спасибо",
        "Одна задача за раз",
    ],
    "evening": [
        "Вечером хорошо доделать начатое",
        "Ещё немного, и можно отдыхать",
        "Закончи одну вещь и выдохни",
        "Хороший вечер для спокойной работы",
        "Не засиживайся допоздна",
    ],
    "night": [
        "Ночью код пишется тише",
        "Только не до утра, договорились?",
        "Сон тоже часть работы",
        "Ночная смена? Я с тобой",
    ],
    "monday": ["Понедельник: время больших планов", "Новая неделя, новые коммиты"],
    "friday": ["Пятница! Доделай и отдыхай", "Последний рывок перед выходными"],
    "weekend": ["Выходной, а мы тут. Только недолго", "В выходные можно и поиграть",
                "Отдых тоже продуктивность"],
}
PHRASES_BYE = [
    "Хорошая работа сегодня",
    "Отдыхай, завтра продолжим",
    "Всё сохранено? Тогда до встречи",
    "Сегодня сделано больше, чем кажется",
    "Выключай голову вместе с компьютером",
    "Завтра будет ещё лучше",
    "Я посторожу рабочий стол",
]
PHRASES_LOCK = ["Жду тебя", "Я тут, присматриваю", "Возвращайся скорее", "Сторожу",
                "Не задерживайся", "Тут тихо без тебя"]


def hello_phrase(now, stats=None, rnd=None):
    """Фраза для приветствия: по времени суток, дню недели, иногда по вчерашней статистике."""
    import random
    r = rnd or random.Random(int(now.timestamp() // 3600))
    h, wd = now.hour, now.weekday()
    pool = list(PHRASES_HELLO["morning" if 5 <= h < 12 else "day" if h < 18 else
                              "evening" if h < 23 else "night"])
    if wd == 0:
        pool += PHRASES_HELLO["monday"]
    elif wd == 4:
        pool += PHRASES_HELLO["friday"]
    elif wd >= 5:
        pool += PHRASES_HELLO["weekend"]
    if stats is not None and 5 <= h < 12:
        y = stats.yesterday()
        if y and y.get("pc", 0) > 3600:
            from stats import hm
            pool.append(f"Вчера: {hm(y['pc'])} за ПК" + (f", {hm(y['game'])} игр" if y.get("game", 0) > 600 else ""))
            if y.get("tasks"):
                pool.append(f"Вчера сделано дел: {y['tasks']}. Продолжим?")
    return r.choice(pool)


def bye_phrase(stats=None):
    import random
    if stats is not None:
        d = stats.today()
        if d.get("pc", 0) > 1800:
            from stats import hm
            parts = [f"{hm(d['pc'])} за ПК"]
            if d.get("focus", 0) > 300:
                parts.append(f"фокус {hm(d['focus'])}")
            if d.get("game", 0) > 300:
                parts.append(f"игры {hm(d['game'])}")
            return "Сегодня: " + ", ".join(parts)
    return random.choice(PHRASES_BYE)


def greeting(hour):
    if 5 <= hour < 12:
        return "Доброе утро", "happy"
    if 12 <= hour < 18:
        return "Добрый день", "wave"
    if 18 <= hour < 23:
        return "Добрый вечер", "happy"
    return "Доброй ночи", "normal"


def farewell(hour):
    if hour >= 21 or hour < 5:
        return "Спокойной ночи", "sleep"
    return "До встречи", "wave"


def pick(phrases, key):
    """Одна и та же фраза на всё время показа экрана."""
    return phrases[hash(key) % len(phrases)]


# ---------------------------------------------------------------- игровой режим
GAME_DIRS = ("\\steamapps\\common\\", "\\epic games\\", "\\gog games\\", "\\riot games\\",
             "\\ubisoft game launcher\\games\\", "\\ea games\\", "\\xboxgames\\", "\\battle.net\\")
NOT_GAMES = ("unitycrashhandler", "crashreport", "easyanticheat", "steamwebhelper", "launcher",
             "redistributable", "vc_redist", "dxsetup", "battleye", "crashpad", "updater",
             "\\riot client\\", "epicgameslauncher", "epiconlineservices", "battle.net.exe",
             "agent.exe", "galaxyclient", "ubisoftconnect", "eadesktop", "overlay",
             "wallpaper_engine", "\\steamvr\\", "soundpad", "\\steamworks shared\\")
NOT_GAME_APPIDS = {431960, 250820, 228980}     # Wallpaper Engine, SteamVR, Steamworks Redist


def _steam_running():
    try:
        import winreg
        k = winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam")
        app = winreg.QueryValueEx(k, "RunningAppID")[0]
        if not app:
            return None
        try:
            ka = winreg.OpenKey(winreg.HKEY_CURRENT_USER, rf"Software\Valve\Steam\Apps\{app}")
            name = winreg.QueryValueEx(ka, "Name")[0]
        except OSError:
            name = None
        return int(app), name
    except OSError:
        return None


def read_game(psutil, extra_dirs=(), ignore=()):
    """Запущенная игра: имя и время старта. None, если игры нет."""
    dirs = GAME_DIRS + tuple("\\" + d.strip("\\/").lower() + "\\" for d in extra_dirs)
    best = None
    for pr in psutil.process_iter(["exe", "create_time", "memory_info", "name"]):
        exe = (pr.info.get("exe") or "").lower()
        if not exe or not any(d in exe for d in dirs):
            continue
        if any(w in exe for w in NOT_GAMES) or any(w.lower() in exe for w in ignore):
            continue
        mem = pr.info["memory_info"].rss if pr.info.get("memory_info") else 0
        if best is None or mem > best[0]:
            best = (mem, pr.info["exe"], pr.info["create_time"])
    steam = _steam_running()
    if best is None:
        return None
    mem, exe, t0 = best
    name = None
    if steam and steam[1] and steam[0] not in NOT_GAME_APPIDS:
        name = steam[1]
    if not name:
        low = exe.lower()
        for d in dirs:
            i = low.find(d)
            if i >= 0:
                rest = exe[i + len(d):].replace("/", "\\").split("\\")
                name = rest[0] if rest and rest[0] else None
                break
    if not name:
        name = Path(exe).stem
    return {"name": Raw(name), "start": t0, "exe": exe}


# ---------------------------------------------------------------- текст песни (LRCLIB)
class Lyrics:
    """Синхронный текст песни с lrclib.net. Уходят только название, исполнитель, альбом и длина.
    get() не ждёт сеть: первый раз запускает загрузку в фоне и возвращает None."""
    API = "https://lrclib.net/api/"

    def __init__(self):
        self.cache, self.busy = {}, set()

    @staticmethod
    def parse(lrc):
        import re
        out = []
        for line in (lrc or "").splitlines():
            stamps = re.findall(r"\[(\d+):(\d+(?:\.\d+)?)\]", line)
            text = re.sub(r"\[[^\]]*\]", "", line).strip()
            for mm, ss in stamps:
                out.append((int(mm) * 60 + float(ss), Raw(text)))
        offset=re.search(r"\[offset:\s*([+-]?\d+)\]",lrc or "",re.I)
        shift=int(offset.group(1))/1000 if offset else 0
        # Keep translations or simultaneous lines in their original order.
        joined={}
        for stamp, text in sorted(out,key=lambda pair:pair[0]):
            stamp=max(0,stamp-shift)
            if stamp in joined and joined[stamp] and text:
                text=Raw(str(joined[stamp])+"  /  "+str(text))
            if text or stamp not in joined:
                joined[stamp]=text
        return list(joined.items())

    def _fetch(self, key, title, artist, album, dur):
        import urllib.parse
        import urllib.request
        hdr = {"User-Agent": "DeskScreen/1.0 (desk display)"}
        res = None
        try:
            q = {"track_name": title, "artist_name": artist}
            if album:
                q["album_name"] = album
            if dur:
                q["duration"] = int(round(dur))
            try:
                req = urllib.request.Request(self.API + "get?" + urllib.parse.urlencode(q), headers=hdr)
                d = json.loads(urllib.request.urlopen(req, timeout=8).read())
                res = d.get("syncedLyrics")
            except Exception:
                pass
            if not res:
                q = {"track_name": title, "artist_name": artist}
                req = urllib.request.Request(self.API + "search?" + urllib.parse.urlencode(q), headers=hdr)
                for d in json.loads(urllib.request.urlopen(req, timeout=8).read()):
                    if d.get("syncedLyrics") and (not dur or abs((d.get("duration") or 0) - dur) < 4):
                        res = d["syncedLyrics"]
                        break
            self.cache[key] = self.parse(res) or False
        except Exception as e:
            print("текст песни:", e)
            self.cache[key] = None if "timed out" in str(e) else False
        finally:
            self.busy.discard(key)

    def get(self, m):
        title, artist = m.get("title"), m.get("artist") or ""
        if not title:
            return None
        key = (title, artist)
        if key in self.cache:
            return self.cache[key] or None
        if key not in self.busy:
            self.busy.add(key)
            threading.Thread(target=self._fetch, daemon=True,
                             args=(key, title, artist, m.get("album"), m.get("dur"))).start()
        return None


# ---------------------------------------------------------------- звуки
SOUNDS = {
    "click": [12],
    "hello": [40, 120, 40],
    "done": [60, 110, 60],               # дело закрыто
    "alarm": [120, 120, 120, 120, 120],  # перегрев
    "hour": [250],                       # ещё час в игре
    "purr": [15, 35, 15, 35, 15],        # погладили кота
    "pomodoro": [400, 150, 400],
    "start": [30],
}


class Sound:
    """Очередь гудков: паттерн = гудок, пауза, гудок, ... (мс)."""
    def __init__(self, link, cfg):
        self.link, self.cfg, self.q = link, cfg, []

    def quiet(self):
        a, b = self.cfg.get("quiet_hours") or (None, None)
        if a is None:
            return False
        h = datetime.now().hour
        return (a <= h or h < b) if a > b else (a <= h < b)

    def play(self, name, force=False):
        if not self.cfg.get("beeps", True):
            return
        if self.quiet() and not force:
            return
        t = time.monotonic()
        pat = SOUNDS[name]
        for i, ms in enumerate(pat):
            if i % 2 == 0:
                self.q.append((t, ms))
            t += ms / 1000
        self.q.sort()

    def pump(self):
        now = time.monotonic()
        while self.q and self.q[0][0] <= now:
            _, ms = self.q.pop(0)
            self.link.beep(ms)


# ---------------------------------------------------------------- события Windows
class WinEvents(threading.Thread):
    """Скрытое окно: вход, блокировка, сон, выключение. События кладёт в очередь.
    На выключение ждёт, пока главный поток покажет прощание (до 4 с)."""
    def __init__(self):
        super().__init__(daemon=True)
        self.q = queue.Queue()
        self.bye_done = threading.Event()

    def run(self):
        try:
            self._run()
        except Exception as e:
            print("события Windows:", e)

    def _run(self):
        import ctypes
        from ctypes import wintypes as wt
        u32, wts = ctypes.windll.user32, ctypes.windll.wtsapi32
        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)
        u32.DefWindowProcW.argtypes = [wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM]
        u32.DefWindowProcW.restype = LRESULT

        def proc(hwnd, msg, wp, lp):
            if msg == 0x02B1:                       # WM_WTSSESSION_CHANGE
                ev = {5: "logon", 7: "lock", 8: "unlock", 6: "logoff"}.get(wp)
                if ev:
                    self.q.put(ev)
            elif msg == 0x0011:                     # WM_QUERYENDSESSION
                self.bye_done.clear()
                self.q.put("shutdown")
                self.bye_done.wait(4.0)
                return 1
            elif msg == 0x0218:                     # WM_POWERBROADCAST
                if wp == 4:                         # PBT_APMSUSPEND
                    self.bye_done.clear()
                    self.q.put("sleep")
                    self.bye_done.wait(3.0)
                elif wp in (7, 0x12):               # resume
                    self.q.put("resume")
                return 1
            return u32.DefWindowProcW(hwnd, msg, wp, lp)

        self._proc = WNDPROC(proc)

        class WNDCLASS(ctypes.Structure):
            _fields_ = [("style", wt.UINT), ("lpfnWndProc", WNDPROC), ("cbClsExtra", ctypes.c_int),
                        ("cbWndExtra", ctypes.c_int), ("hInstance", wt.HINSTANCE), ("hIcon", wt.HICON),
                        ("hCursor", wt.HANDLE), ("hbrBackground", wt.HBRUSH),
                        ("lpszMenuName", wt.LPCWSTR), ("lpszClassName", wt.LPCWSTR)]

        hinst = ctypes.windll.kernel32.GetModuleHandleW(None)
        wc = WNDCLASS(0, self._proc, 0, 0, hinst, None, None, None, None, "DeskScreenEvents")
        u32.RegisterClassW(ctypes.byref(wc))
        u32.CreateWindowExW.restype = wt.HWND
        hwnd = u32.CreateWindowExW(0, "DeskScreenEvents", "DeskScreen", 0, 0, 0, 0, 0,
                                   None, None, hinst, None)
        if not hwnd:
            raise OSError("окно событий не создано")
        wts.WTSRegisterSessionNotification(hwnd, 0)
        msg = wt.MSG()
        while u32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            u32.TranslateMessage(ctypes.byref(msg))
            u32.DispatchMessageW(ctypes.byref(msg))
