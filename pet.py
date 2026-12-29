"""Ходячий пиксельный кот для экрана блокировки: спрайты сбоку и поведение."""
import math
import random
import time

import numpy as np
from PIL import Image, ImageDraw

from features import PAL

SW, SH = 30, 20                      # размер спрайта в пикселях-«клетках»
_cache = {}


def _col(ch):
    return PAL[ch] + (255,)


def _outline(im):
    """Тёмная обводка вокруг всех непрозрачных клеток."""
    a = np.asarray(im)[..., 3] > 0
    d = a.copy()
    d[1:] |= a[:-1]; d[:-1] |= a[1:]; d[:, 1:] |= a[:, :-1]; d[:, :-1] |= a[:, 1:]
    edge = d & ~a
    arr = np.asarray(im).copy()
    arr[edge] = _col("K")
    return Image.fromarray(arr)


def _head(d, hx, hy, eyes="open"):
    """Голова смотрит вправо; (hx, hy): левый верхний угол."""
    O, C, P, D = _col("O"), _col("C"), _col("P"), _col("D")
    d.polygon([(hx + 1, hy + 3), (hx + 2, hy - 2), (hx + 4, hy + 1)], fill=O)      # уши
    d.polygon([(hx + 5, hy + 1), (hx + 7, hy - 2), (hx + 8, hy + 3)], fill=O)
    d.ellipse((hx, hy, hx + 9, hy + 8), fill=O)
    d.point([(hx + 2, hy), (hx + 7, hy)], fill=P)
    d.point([(hx + 3, hy + 1), (hx + 4, hy + 1)], fill=D)                          # полоски на лбу
    d.ellipse((hx + 5, hy + 4, hx + 10, hy + 8), fill=C)                           # мордочка
    d.point((hx + 10, hy + 5), fill=P)                                             # нос
    if eyes == "open":
        d.point([(hx + 6, hy + 3), (hx + 6, hy + 4)], fill=_col("G"))
        d.point([(hx + 7, hy + 3), (hx + 7, hy + 4)], fill=_col("B"))
    elif eyes == "happy":
        d.point([(hx + 6, hy + 4), (hx + 7, hy + 3), (hx + 8, hy + 4)], fill=_col("K"))
    else:                                                                          # закрыты
        d.point([(hx + 6, hy + 4), (hx + 7, hy + 4)], fill=_col("K"))


def _leg(d, x, y0, y1, far=False):
    d.rectangle((x, y0, x + 1, y1 - 1), fill=_col("D" if far else "O"))
    d.rectangle((x, y1, x + 1, y1), fill=_col("D" if far else "C"))


def sprite(pose, frame=0):
    """pose: walk (frame 0-3), sit, groom, sleep, jump, happy."""
    key = (pose, frame)
    if key in _cache:
        return _cache[key]
    im = Image.new("RGBA", (SW, SH), (0, 0, 0, 0))
    d = ImageDraw.Draw(im)
    O, C, D = _col("O"), _col("C"), _col("D")
    g = SH - 1                                                                     # пол
    if pose in ("walk", "jump"):
        bob = 1 if pose == "walk" and frame % 2 else 0
        if pose == "walk":
            ph = [-2, 0, 2, 0][frame]
            up = 1 if frame % 2 else 0                                             # переставляемая лапа поднята
            far = [(9 + ph, g), (19 - ph, g - up)]
            near = [(8 - ph, g - up), (18 + ph, g)]
        else:                                                                      # в прыжке лапы вытянуты
            far, near = [(8, g - 2), (20, g - 2)], [(6, g - 1), (22, g - 1)]
        for lx, ly in far:
            _leg(d, lx, 13 + bob, ly, far=True)
        d.line([(7, 11 + bob), (3, 10 + bob), (1, 6 + bob), (2, 2 + bob)], fill=O, width=2)  # хвост
        d.point([(2, 2 + bob), (3, 2 + bob)], fill=D)
        d.ellipse((5, 7 + bob, 21, 15 + bob), fill=O)                              # туловище
        d.ellipse((9, 12 + bob, 19, 15 + bob), fill=C)
        for sx in (9, 12, 15):
            d.line([(sx, 8 + bob), (sx, 10 + bob)], fill=D)
        for lx, ly in near:
            _leg(d, lx, 13 + bob, ly)
        _head(d, 18, 3 + bob, "happy" if pose == "jump" else "open")
    elif pose in ("sit", "groom", "happy"):
        d.line([(10, g - 1), (4, g - 1), (2, g - 3)], fill=O, width=2)              # хвост по полу
        d.point([(2, g - 3), (2, g - 4)], fill=D)
        d.ellipse((7, 6, 20, g), fill=O)                                           # туловище
        d.ellipse((13, 9, 19, g - 1), fill=C)                                      # грудка
        for sy in (8, 11):
            d.line([(8, sy), (10, sy)], fill=D)
        _leg(d, 16, 12, g)
        _leg(d, 18, 12, g)
        eyes = {"sit": "open", "groom": "closed", "happy": "happy"}[pose]
        _head(d, 14 + (1 if pose == "groom" else 0), 0 + (frame % 2 if pose == "groom" else 0), eyes)
        if pose == "groom":                                                        # лапка у рта
            d.rectangle((22, 7 + frame % 2, 23, 11), fill=O)
            d.rectangle((22, 6 + frame % 2, 23, 6 + frame % 2), fill=C)
    elif pose == "stretch":                                                        # потягивается: «поклон»
        dd = frame % 2                                                             # кадр 2 глубже
        d.line([(6, 7), (4, 3), (5, 0)], fill=O, width=2)                           # хвост трубой
        _leg(d, 6, 9, g, far=True)
        _leg(d, 9, 9, g)
        d.ellipse((4, 4, 15, 12), fill=O)                                          # зад поднят
        d.polygon([(10, 6), (20, 11 + dd), (20, 16), (11, 12)], fill=O)             # спина вниз к груди
        d.ellipse((13, 12 + dd, 21, 17), fill=C)
        for sx in (7, 10):
            d.line([(sx, 5), (sx, 7)], fill=D)
        d.rectangle((15, g - 1, 25 + dd, g), fill=O)                               # передние лапы вытянуты
        d.rectangle((26 + dd, g - 1, 26 + dd, g), fill=C)
        _head(d, 19, 9 + dd, "closed")
    elif pose == "eat":                                                            # ест из миски
        R, F_ = (226, 84, 84, 255), (150, 96, 60, 255)
        d.line([(10, g - 1), (4, g - 1), (2, g - 3)], fill=O, width=2)
        d.point([(2, g - 3), (2, g - 4)], fill=D)
        d.ellipse((6, 6, 19, g), fill=O)
        for sy in (8, 11):
            d.line([(7, sy), (9, sy)], fill=D)
        _leg(d, 15, 12, g)
        _leg(d, 17, 12, g)
        _head(d, 17, 7 + frame % 2, "closed")                                      # голова в миске, жуёт
        d.polygon([(20, g - 3), (29, g - 3), (28, g), (21, g)], fill=R)            # миска
        d.line([(21, g - 4), (28, g - 4)], fill=F_)
    elif pose == "sleep":
        d.line([(6, g - 1), (14, g), (21, g)], fill=O, width=2)                     # хвост обнимает
        d.ellipse((4, 9, 22, g), fill=O)
        for sx in (8, 11, 14):
            d.line([(sx, 10), (sx, 12)], fill=D)
        d.line([(9, g), (20, g)], fill=O, width=1)
        d.point([(19, g), (20, g)], fill=D)
        _head(d, 16, 8 + frame % 2, "closed")                                      # дышит
    im = _outline(im)
    _cache[key] = im
    return im


class CatPet:
    """Гуляет по полу, садится, умывается, засыпает; на касание прыгает и радуется."""
    SPEED = 28                                                                     # пикселей экрана в секунду

    def __init__(self, xmin=50, xmax=270):
        self.xmin, self.xmax = xmin, xmax
        self.rest_direction = -1
        self.travel = self.rise = 0.0
        self.x, self.dir = (xmin + xmax) / 2, 1
        self.t = time.monotonic()
        self._set("sit", 3)

    def _set(self, st, dur, **kw):
        self.state, self.until, self.t0 = st, time.monotonic() + dur, time.monotonic()
        self.target = kw.get("target")
        if self.target is not None:
            self.travel = self.rise = 0.0
            self.origin = self.x
            self.dir = 1 if self.target > self.x else -1

    def _next(self, night, act=None):
        r = random.random()
        if act == "sleep":
            self._set("sleep", random.uniform(40, 90))
            return
        if act in ("stretch", "eat", "groom") and r < 0.6:                         # дело по расписанию
            self._set(act, {"stretch": 4, "eat": 12, "groom": 8}[act] * random.uniform(0.8, 1.4))
            return
        r = random.random()
        if night and r < 0.6 or r < 0.12:
            self._set("sleep", random.uniform(25, 70))
        elif r < 0.55:
            tgt = random.uniform(self.xmin, self.xmax)
            if abs(tgt - self.x) < 30:
                tgt = self.xmin if self.x > (self.xmin + self.xmax) / 2 else self.xmax
            self._set("walk", 30, target=tgt)
        elif r < 0.8:
            self._set("sit", random.uniform(3, 8))
        else:
            self._set("groom", random.uniform(3, 5))

    def react(self, why="pet"):
        if self.state=="walk":
            # Shorten the current path only where there is room to brake.
            # The existing time origin keeps the current stride continuous.
            from gait import RAMP
            length=max(self.SPEED*RAMP,self.travel+self.SPEED*RAMP/2)
            if length<abs(self.target-self.origin):
                self.target=self.origin+self.dir*length
            return
        if self.state == "sleep" and why == "pet":
            self._set("happy", 2.5)                                                # проснулся довольный
        else:
            self._set("jump", 0.7)

    def update(self, night=False, act=None):
        now = time.monotonic()
        dt, self.t = min(0.5, now - self.t), now
        if self.state == "walk":
            from gait import journey
            self.travel,self.rise,arrived=journey(now-self.t0,abs(self.target-self.origin),self.SPEED)
            self.x=self.origin+self.dir*self.travel
            if arrived:
                self.rest_direction=self.dir
                self.x=self.target
                self._set("sit",random.uniform(2,5))
        elif self.state == "jump" and now >= self.until:
            self._set("happy", 2)
        elif now >= self.until:
            self._next(night, act)

    def previous_direction(self):
        if self.state=="walk" and self.travel<abs(self.target-self.origin)/2:
            return self.rest_direction
        return self.dir

    def pose(self):
        """(поза, кадр, подъём над полом в клетках)."""
        now = time.monotonic()
        if self.state == "walk":
            return "walk", int((now - self.t0) * 8) % 4, 0
        if self.state == "jump":
            q = min(1.0, (now - self.t0) / 0.7)
            return "jump", 0, 6 * math.sin(math.pi * q)
        if self.state == "groom":
            return "groom", int((now - self.t0) * 3) % 2, 0
        if self.state == "sleep":
            return "sleep", int((now - self.t0) / 1.2) % 2, 0
        if self.state == "stretch":
            return "stretch", int((now - self.t0) / 1.3) % 2, 0
        if self.state == "eat":
            return "eat", int((now - self.t0) * 3) % 2, 0
        return self.state, 0, 0


def draw_pet(c, pet, floor_y, k=3):
    """Рисует кота на холсте Canvas: пол на floor_y, k: экранных пикселей в клетке."""
    pose, fr, up = pet.pose()
    im = sprite(pose, fr)
    if pet.dir < 0:
        im = im.transpose(Image.FLIP_LEFT_RIGHT)
    ss = c.ss
    x0 = round(pet.x - SW * k / 2)
    y0 = round(floor_y - SH * k - up * k)
    c.oval(pet.x, floor_y + 1, 11 * k * (1 - up / 14), 1.3 * k, (0, 0, 0, 70))       # тень
    big = im.resize((SW * k * ss, SH * k * ss), Image.NEAREST)
    c.img.paste(big, (x0 * ss, y0 * ss), big)
    if pose == "sleep":
        ph = (int(time.time() * 2) / 6) % 1           # «z» сдвигаются 2 раза в секунду, не каждый кадр
        for i in range(2):
            q = (ph + i * 0.5) % 1
            hx = pet.x + (8 if pet.dir > 0 else -8) * k
            c.text(hx + q * 3 * k, y0 + (6 - q * 6) * k, "z", "semibold", 10 + 4 * i,
                   (255, 255, 255, int(230 * (1 - q))), "mm")
