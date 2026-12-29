"""Full-width pixel weather. Built in native LCD coordinates, behind all text."""
from functools import lru_cache
from math import sin, cos, pi
from random import Random

import numpy as np
from PIL import Image, ImageDraw

W, H = 320, 120


@lru_cache(maxsize=24)
def cloud(kind, index):
    """A stamp includes its entire silhouette. Only the display edges clip it."""
    rng = Random(791 + index)
    w = rng.randrange(36, 61)
    cloud = Image.new("RGBA", (w, 15))
    pen = ImageDraw.Draw(cloud)
    light, mid, dim = (
        ((255, 244, 223, 165), (251, 217, 206, 117), (175, 172, 205, 92)),
        ((214, 224, 245, 141), (178, 195, 216, 105), (85, 102, 153, 85)),
        ((117, 138, 171, 155), (69, 84, 119, 145), (42, 54, 90, 150))
    )[kind]
    # Build a varied bank of overlapping round lobes with a flat lower shelf.
    center = rng.uniform(.36,.7)*w
    lobes = [(center, rng.uniform(6,10))]
    for k in range(6):
        lobes.append((rng.uniform(.15,.85)*w,rng.uniform(2,5)))
    for x in range(w):
        edge = min(1, x/7,(w-1-x)/7)
        h=max(max(0,r*r-((x-cx)*.83)**2)**.5 for cx,r in lobes)
        top = 11 - round((1.4+h)*edge)
        pen.line((x,top,x,11), mid)
        if top < 10:
            pen.line((x,top,x,top+int(top<7)), light)
        if x>5 and x<w-4:
            pen.line((x,10,x,11+int(h>5)), dim)
    pen.line((w//3,14,w-2,14),dim)
    return cloud.resize((2*w,30) if index%3==0 else (w+12,19),Image.NEAREST)


@lru_cache(maxsize=1)
def sky_mask():
    # An uninterrupted fade keeps the clock legible while the sky moves under it.
    x = np.arange(W)[None,:]
    y = np.arange(H)[:,None]
    k = np.clip((x-85)/130,0,1)
    readability = .42 + .58*k*k*(3-2*k)
    ground = np.clip((117-y)/10,0,1)
    header = .47+.53*np.clip((y-13)/18,0,1)
    return Image.fromarray(np.rint(255 * readability*ground*header).astype('uint8'))


@lru_cache(maxsize=1)
def particles():
    rng = Random(208)
    return tuple((rng.uniform(0,1),rng.uniform(0,1),i%3,rng.uniform(.84,1.16))
                 for i in range(132))


def fog_bank(t):
    # Overlapping waves have no tile edges even when the wind reverses.
    y,x = np.ogrid[0:H,0:W]
    alpha = np.zeros((H,W),dtype=np.float32)
    for i in range(4):
        u = x + (3+i)*t
        center = 51 + 14*i + 5*np.sin(u/31+i) + 3*np.sin(u/16)
        density = .64+.28*np.cos(u/47+1.3*i)
        alpha += np.maximum(0,1-abs(y-center)/(10+i*2))*density*154
    fog = Image.new("RGBA",(W,H),(208,219,242))
    fog.putalpha(Image.fromarray((np.minimum(alpha,180)//6*6).astype("uint8")))
    return fog


def weather_layer(code,t,wind):
    from PIL import ImageChops
    im = Image.new("RGBA",(W,H))
    breeze = min(14,max(0,wind or 0))
    cloudy = 0 if code in (1,2) else 2 if code in (65,82,95,96,99) else 1
    for layer in range(1 if code==1 else 2 if code==2 else 3):
        speed = (1.4+breeze*.25)*(1+layer*.63)
        separation = 158 if code<=2 else 118
        for j in range(4):
            stamp = cloud(cloudy,(j+3*layer)%8)
            # Four stamps per loop. Wrap outside both display boundaries.
            x = int((j*separation+77*layer-t*speed)%(4*separation))-120
            y = 1+layer*14+(j*5+layer*3)%11
            im.alpha_composite(stamp,(x,y))
    if code in (45,48):
        im.alpha_composite(fog_bank(t))
    elif code>=51:
        snow = code in (71,73,75,77,85,86)
        amount = 130 if code in (55,65,67,75,82,86,95,96,99) else 86 if code in (53,63,73,81) else 51
        pen=ImageDraw.Draw(im)
        for a,b,z,variation in particles()[:amount]:
            speed = ((7+z*6) if snow else (34+z*17))*variation
            y = (b*130+t*speed)%130-12
            shift = (3+breeze)*(1+.43*z)*variation*t
            sway = 5*sin(t*.85+6*a)+2*cos(t*1.6+8*b) if snow else 0
            x = (a*336-shift+sway)%336-8
            if snow:
                x,y=round(x),round(y)
                tint=(245,250,255,135+55*z)
                if z==0:
                    pen.point((x,y),tint)
                elif z==1:
                    pen.rectangle((x,y,x+1,y+1),tint)
                else:
                    pen.line((x-1,y,x+1,y),tint)
                    pen.line((x,y-1,x,y+1),tint)
            else:
                length=(3+z*2)*(.5 if code<60 else 1)
                pen.line((x,y,x-length*(.15+.04*breeze),y+length),
                         (190,225,255,98+60*z))
        if snow:
            for x in range(0,W,3):
                y=109+round(sin(x/12)*2) if not 213<x<282 else 109
                if sin(x*.49)+sin(x*.11)>.1:
                    pen.line((x,y,x+2,y), (215,233,255,190))
        else:
            for i in range(10):
                age = (t*1.5+i*.13)%1
                if age>.68:
                    continue
                x=(i*97+int(t*1.5+i*.13)*61)%W
                y=108+int(2*sin(x/17))
                r=1+round(3*age)
                pen.line([(x-r,y-1),(x,y+1),(x+r,y-1)],(184,221,255,int(196*(1-age))))
        if code>=95 and round(t*3)%39 in (0,1):
            pen.line([(300,24),(282,46),(290,45),(275,66)],(230,233,255),2)
            pen.line([(285,44),(273,48),(267,57)],(216,225,255),1)
    im.putalpha(ImageChops.multiply(im.getchannel("A"),sky_mask()))
    return im
