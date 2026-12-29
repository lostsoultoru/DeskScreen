"""Cached pixel landscape for the 320 x 240 clock face."""
from functools import lru_cache
from math import hypot, sin
from random import Random
from PIL import Image, ImageDraw

BASE = (16, 15, 30)

@lru_cache(maxsize=4)
def skyline(phase, season, altitude, size, cover=0):
    rng = Random(28)
    im = Image.new("RGB", (320, 240), BASE)
    d = ImageDraw.Draw(im)
    from world import PALETTES, trees
    sky, glow, sun, far, mid = PALETTES[phase]
    night = phase == "night"
    if cover==2:
        sky,glow=((17,23,52),(83,112,154)) if night else ((37,49,81),(135,165,191))
        far,mid=(68,86,123),(43,51,86)
    elif cover:
        sun=tuple((a+b)//2 for a,b in zip(sun,glow))
    for y in range(0, 128, 2):
        for x in range(0, 320, 2):
            r = hypot(x-231, y-altitude)
            t = min(1, max(0, 1-r/150)*.82 + (y/128)**4*.7)
            col = tuple(round(a+(b-a)*t) for a,b in zip(sky,glow))
            if cover<2 and r < 37 and (phase not in ("sunset","dawn") or y < altitude+6 or y % 8 != 0):
                col = sun
            d.rectangle((x,y,x+1,y+1), col)
    for _ in range(0 if phase=="day" or cover else 64):
        x,y = rng.randrange(320),rng.randrange(76)
        if (x>175 or y<8) and hypot(x-231,y-altitude)>41:
            d.point((x,y),sun)
    for x,y in [] if cover else [(189,36),(292,49),(166,11),(200,65)]:
        d.line((x-2,y,x+2,y),sun)
        d.line((x,y-2,x,y+2),sun)
    for layer, color in enumerate((far, mid, BASE)):
        for x in range(0,320,2):
            y = int(97+layer*9+sin(x/20+layer*3)*7+sin(x/9)*3-21*max(0,(x-270)/50)+rng.randrange(3))
            if layer==2 and x>210:
                y=110 if x>222 else min(y,116)
            d.rectangle((x,y,x+1,145), color)
            if x>190 and rng.random()<.19 and not (208<x<289):
                h=rng.randint(6,18)+(12 if x>290 else 0)
                for j in range(h):
                    w=int(j*.21*(.7+.3*sin(j)))
                    d.line((x-w,y-h+j,x+w,y-h+j),color)
    trees(d,season)
    return im.resize(size, Image.NEAREST).convert("RGBA")




@lru_cache(maxsize=160)
def lookout(pose, frame, scale, night):
    asleep = pose == "sleep"
    im=Image.new("RGBA",(60,48))
    d=ImageDraw.Draw(im)
    k=(24, 24, 49) if night else (34, 20, 43)
    if asleep:
        d.ellipse((5,27,37,46),k)
        d.ellipse((0,28,17,43),k)
        d.polygon([(0,35),(0,22),(7,29),(15,23),(15,35)],k)
    else:
        d.ellipse((8,9,27,23),k)
        d.polygon([(8,16),(8,4),(15,10),(21,10),(27,3),(27,16)],k)
        d.polygon([(13,18),(23,18),(28,28),(31,42),(8,42),(11,27)],k)
        d.ellipse((9,25,31,45),k)
        d.ellipse((6,34,17,44),k)
        d.line([(9,6),(9,11)],(138,81,84))
    y=30 if asleep else (29,26,23,26)[frame//2]
    d.line([(26,40),(37,40),(42,37),(45,min(y+3,36)),(46,y),(49,y-2)],k,4,joint="curve")
    d.ellipse((47,y-4,51,y),k)
    light = (156,210,255) if night else (255,165,99)
    half = (74,93,154) if night else (145,69,91)
    mask = im.getchannel("A")
    for y in range(2,40):
        for x in range(53):
            if not mask.getpixel((x,y)):
                continue
            if not mask.getpixel((x,y-1)) or not x or not mask.getpixel((x-1,y)):
                im.putpixel((x,y), light)
            elif not mask.getpixel((x+1,y)) or not mask.getpixel((x,y-2)):
                im.putpixel((x,y), half)
    if pose in ("turn","groom","left","right","done","eat"):
        direction=-1 if pose in ("left","groom","eat") else 1
        x=18+direction*2
        eye=(255,222,139)
        # The mascot watches the scenery. Keep the face turned away.
        if pose in ("groom","eat"):
            y=16+frame%3
            d.line([(10,31),(6,23),(10,y)],k,4)
            d.ellipse((8,y-1,12,y+2),light)
    if pose=="stretch":
        d.line([(14,33),(3,40)],k,5)
        d.line([(14,30),(2,38)],light,1)
        d.line([(25,32),(36,40)],k,5)
        d.line([(25,30),(36,38)],light,1)
        im=im.resize((60,36+frame%4),Image.NEAREST)
        pad=Image.new("RGBA",(60,48))
        pad.paste(im,(0,48-im.height))
        im=pad
        d=ImageDraw.Draw(im)
    d.rectangle((0,44,59,47), (0,0,0,0))
    # Two folds travel away from the knot. Keep the scarf tucked in during sleep.
    red, edge, fold = (235,42,57), (255,109,82), (143,20,48)
    if asleep:
        d.line([(13,32),(16,35),(17,39)],fold,3)
        d.line([(13,31),(16,34),(17,38)],red,2)
    else:
        for x in range(24,46):
            u=(x-24)/21
            y=21-round(u*(4+4*sin(frame*.7854-u*5)))
            d.line((x,y,x,y+3),fold)
            d.line((x,y,x,y+2),red)
            d.point((x,y),edge)
        d.line([(11,20),(17,21),(25,19)],fold,4)
        d.line([(11,19),(17,20),(25,18)],red,3)
        d.line([(11,18),(17,19),(24,17)],edge)
        d.ellipse((22,17,26,21),red)
        d.point((24,18),edge)
    return im.resize((84*scale,67*scale),Image.NEAREST)
