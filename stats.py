"""DeskScreen: статистика дня и характер кота. Всё хранится в stats.json рядом со скриптом."""
import ctypes
import json
import time
from datetime import date, datetime, timedelta
from pathlib import Path

IDLE_BREAK = 5 * 60          # столько без мыши и клавиатуры = перерыв
KEEP_DAYS = 31


def idle_seconds():
    """Сколько секунд не трогали мышь и клавиатуру (Windows)."""
    class LII(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    li = LII(ctypes.sizeof(LII), 0)
    try:
        if ctypes.windll.user32.GetLastInputInfo(ctypes.byref(li)):
            return (ctypes.windll.kernel32.GetTickCount() - li.dwTime) / 1000.0
    except Exception:
        pass
    return 0.0


def _blank():
    return {"pc": 0.0, "focus": 0.0, "game": 0.0, "music": 0.0, "tasks": 0, "pets": 0,
            "hours": {"pc": [0.0] * 24, "focus": [0.0] * 24, "game": [0.0] * 24},
            "games": {}}


def hm(sec):
    """3 ч 20 мин / 45 мин / 0 мин."""
    m = int(sec // 60)
    if m >= 60:
        return f"{m // 60} ч {m % 60:02d} мин" if m % 60 else f"{m // 60} ч"
    return f"{m} мин"


def hm_short(sec):
    m = int(sec // 60)
    return f"{m // 60}:{m % 60:02d}"


class Stats:
    def __init__(self, path):
        self.path = Path(path)
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except Exception:
            self.data = {}
        self.data.setdefault("days", {})
        self.data.setdefault("cat", {"happy": 70.0, "t": time.time(), "last_pet": 0})
        self.t = time.monotonic()
        self.saved = time.monotonic()
        self.streak_start = None          # начало работы без перерыва
        self.idle = 0.0

    # ---------- дни
    def day(self, d=None):
        k = (d or date.today()).isoformat()
        days = self.data["days"]
        if k not in days:
            days[k] = _blank()
            for old in sorted(days)[:-KEEP_DAYS]:
                del days[old]
        d = days[k]
        for key, val in _blank().items():       # файл от старой версии
            d.setdefault(key, val)
        d["hours"].setdefault("focus", [0.0] * 24)
        return d

    def today(self):
        return self.day()

    def yesterday(self):
        k = (date.today() - timedelta(days=1)).isoformat()
        return self.data["days"].get(k)

    def week(self, key):
        """Сумма за последние 7 дней вместе с сегодняшним."""
        days = ((date.today() - timedelta(days=i)).isoformat() for i in range(7))
        return sum(self.data["days"].get(d, {}).get(key, 0) for d in days)

    # ---------- учёт
    def tick(self, state, locked, focus=False):
        now = time.monotonic()
        dt, self.t = min(10.0, now - self.t), now
        self.idle = idle_seconds()
        active = not locked and self.idle < IDLE_BREAK
        d, h = self.today(), datetime.now().hour
        if active:
            d["pc"] += dt
            d["hours"]["pc"][h] += dt
            if self.streak_start is None:
                self.streak_start = time.time() - self.idle
        else:
            self.streak_start = None
        if focus:
            d["focus"] += dt
            d["hours"]["focus"][h] += dt
        gm = state.get("game")
        if gm:
            d["game"] += dt
            d["hours"]["game"][h] += dt
            d["games"][gm["name"]] = d["games"].get(gm["name"], 0.0) + dt
        m = state.get("music") or {}
        if m.get("playing"):
            d["music"] += dt
        self._cat_decay()
        if now - self.saved > 60:
            self.save()

    def streak(self):
        """Сколько секунд за ПК без перерыва."""
        return 0.0 if self.streak_start is None else time.time() - self.streak_start

    def task_done(self):
        self.today()["tasks"] += 1
        self.cat_add(3)

    def save(self):
        self.saved = time.monotonic()
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False), encoding="utf-8")
            tmp.replace(self.path)
        except Exception as e:
            print("статистика:", e)

    # ---------- кот
    def _cat_decay(self):
        cat = self.data["cat"]
        now = time.time()
        cat["happy"] = max(0.0, cat["happy"] - 3.0 * (now - cat["t"]) / 3600)    # -3 в час
        cat["t"] = now

    def cat_add(self, v):
        cat = self.data["cat"]
        cat["happy"] = max(0.0, min(100.0, cat["happy"] + v))

    def pet(self):
        self.today()["pets"] += 1
        self.data["cat"]["last_pet"] = time.time()
        self.cat_add(12)

    def happy(self):
        return self.data["cat"]["happy"]
