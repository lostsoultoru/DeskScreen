"""Horizon pixel backdrops. All geometry uses native display coordinates."""
from functools import lru_cache
from math import sin,cos,pi,hypot
from random import Random
from PIL import Image,ImageDraw
from landscape import BASE

PALETTES={
 'work':('171839','c46299','ffc599'),
 'game':('200f36','ed4936','ffb060'),
 'music':('0e2148','7e65df','82defb'),
 'day':('102f3d','61bfab','ffdb87'),
 'greet':('462347','ff996c','ffe69b'),
 'bye':('301c53','e4527c','ffb484'),
 'focus':('142839','359986','90eed1'),
 'lock':('090f2c','3855a1','86f8dd'),
}
def rgb(s):
    return tuple(bytes.fromhex(s))

def blend(a,b,u):
    return tuple(round(x+(y-x)*u) for x,y in zip(a,b))

def hilltop(x):
    # Two broad crests with enough ground on both sides of the foundation.
    left=max(0,1-((x-181)/48)**2)
    right=max(0,1-((x-295)/28)**2)
    return 109-round(16*left+10*right)


def turbines():
    for x,hub,radius in ((181,43,21),(295,65,13)):
        yield x,hub,radius,hilltop(x)


@lru_cache(maxsize=9)
def scene(page,scale):
    rng=Random(8)
    sky,glow,accent=map(rgb,PALETTES[page])
    height=213 if page=='lock' else 151 if page in ('greet','bye') else 109
    im=Image.new('RGB',(320,240),BASE)
    d=ImageDraw.Draw(im)
    rect,poly,line=d.rectangle,d.polygon,d.line
    cx,cy=233,height-53
    for x in range(0,320,2):
        for y in range(0,height+6,2):
            u=max(0,1-hypot(x-cx,y-cy)/163)*.74+.29*(y/height)**2
            col=blend(sky,glow,min(1,u))
            if page=='lock':
                v=(y-32-18*sin(x/39)-10*sin(x/24))
                if 0<v<84:
                    col=blend(col,accent,(v/84)**2*(.48+.18*sin(x/14)+rng.random()*.12))
            rect((x,y,x+1,y+1),col)
    for _ in range(83):
        x,y=rng.randrange(320),rng.randrange(height-6)
        if x>155 or page=='lock':
            d.point((x,y),blend(glow,(255,255,255),rng.random()))
    sun=(255,228,164)
    if page in ('game','music','day','greet','bye','focus','lock'):
        r=31 if page!='lock' else 20
        d.ellipse((cx-r,cy-r,cx+r,cy+r),sun if page not in ('lock','music','focus') else (203,245,245))
    far=blend(glow,sky,.42)
    mid=blend(glow,BASE,.7)
    for layer,col in enumerate((far,mid)):
        for x in range(0,320,2):
            y=height-30+layer*14+round(8*sin(x/27+layer)+5*sin(x/14))
            if page not in ('day','bye'): y-=rng.randrange(4)
            rect((x,y,x+1,height+6),col)
    if page in ('music','bye'):
        sea=height-26
        rect((0,sea,319,height+5),blend(sky,glow,.4))
        for i in range(135):
            x,y=rng.randrange(320),rng.randrange(sea,height)
            line((x,y,x+rng.randrange(2,11),y),sun if abs(cx-x)<rng.randrange(4,24) else mid)
        if page=='music':
            poly([(159,87),(178,75),(196,79),(207,88)],BASE)
            poly([(174,78),(179,45),(186,45),(190,78)],(250,210,177))
            rect((177,55,187,62),(202,58,71))
            rect((176,38,188,46),BASE)
            rect((179,39,185,44),sun)
            poly([(174,38),(182,31),(190,38)],BASE)
            poly([(185,40),(222,29),(222,46),(185,43)],(194,169,226))
        else:
            for x,y,h in [(183,127,30),(292,130,17)]:
                poly([(x-9,y),(x+8,y),(x+4,y+4),(x-6,y+4)],BASE)
                line((x,y,x,y-h),BASE)
                poly([(x-2,y-3),(x-2,y-h+3),(x-10,y-3)],sun)
                poly([(x+2,y-4),(x+2,y-h+9),(x+7,y-4)],accent)
    if page=='work':
        for layer in (0,1):
            for x in range(0,320,15):
                y=rng.randint(47,82)+layer*18
                rect((x,y,x+13,height+4),mid if not layer else BASE)
                for a in range(x+2,x+12,4):
                    for b in range(y+4,104,6):
                        if rng.random()<.32:rect((a,b,a+1,b+2),accent if x>150 else mid)
        rect((186,37,200,103),BASE)
        rect((189,29,197,39),BASE)
        line((193,14,193,33),BASE,2)
        for y in range(40,86,5):line((189,y,197,y),accent)
    if page=='game':
        for x,y,w in [(166,57,12),(185,34,15),(201,52,9),(286,63,11)]:
            rect((x,y,x+w,102),BASE)
            poly([(x-2,y),(x+w//2,y-20),(x+w+3,y)],BASE)
            rect((x+4,y+5,x+6,y+12),sun)
        rect((163,68,212,96),BASE)
        for x in range(163,210,7):rect((x,64,x+3,69),BASE)
        for x in range(160,215,2):
            y=99+int(3*sin(x/9)+rng.randint(0,2))
            rect((x,y,x+1,109),BASE)
            line((x,y,x+1,y),glow)
    if page=='focus':
        for x in (165,202):
            rect((x,40,x+5,94),BASE)
            rect((x,41,x+1,87),(195,88,58))
        poly([(151,29),(182,34),(219,29),(213,37),(157,37)],BASE)
        rect((158,39,213,42),(212,88,52))
        rect((157,50,215,53),BASE)
        rect((183,41,189,51),BASE)
    if page=='greet':
        for x,y,r in [(168,55,14),(286,26,9),(130,94,5)]:
            d.ellipse((x-r,y-r,x+r,y+r), (230,81,70))
            d.ellipse((x-r//2,y-r,x+r//2,y+r),sun)
            line((x-r//2,y+r-2,x-2,y+r+4),BASE)
            line((x+r//2,y+r-2,x+2,y+r+4),BASE)
            rect((x-2,y+r+4,x+2,y+r+7),BASE)
    if page in ('lock','focus','greet','day'):
        for x in range(0,320,4):
            if 208<x<274 or page=="day" and x<307:continue
            h=rng.randrange(7,37) if page!="lock" else rng.randrange(27,61)
            if x<150 and page!='lock':h//=3
            for j in range(3):
                y=height-h+j*h//5
                poly([(x,y),(x-3-j,y+h//2),(x+3+j,y+h//2)],BASE)
    for x in range(320):
        y=height if page=='lock' or 211<x<282 else height+round(4*sin(x/13))
        line((x,y,x,239),BASE)
    if page=="lock":
        # Moonlit snow separates the dark feet from the forest. The lip at
        # height is the same ground plane used by both standing and walking.
        for x in range(320):
            bank=182+round(3*sin(x/29)+2*sin(x/12))
            for y in range(bank,height):
                mix=(y-bank)/(height-bank)
                line((x,y,x,y),blend((47,58,104),(100,136,178),mix))
            line((x,bank,x,bank+1),(93,122,166))
        for _ in range(85):
            x,y=rng.randrange(320),rng.randrange(190,212)
            line((x,y,x+rng.randint(1,8),y),rng.choice([(76,105,149),(132,161,199)]))
        rect((0,height,319,height+1),(54,79,126))
        for y in range(height+2,240):
            line((0,y,319,y),blend((32,50,86),BASE,(y-height)/27))
    if page=="day":
        # Towers and their foothills share a single height profile.
        for x in range(320):
            y=hilltop(x)
            line((x,y,x,115),BASE)
            if 135<x<212 or x>273:
                line((x,y,x,y+1),(26,75,73))
                if x%4==0:
                    line((x,y-rng.randint(0,3),x,y+1),(33,85,74))
        for x,hub,r,foot in turbines():
            poly([(x-1,hub),(x+1,hub),(x+3,foot+2),(x-3,foot+2)],(18,32,45))
            line((x+1,hub+2,x+2,foot-2),(66,101,99))
            rect((x-4,foot-1,x+4,foot+2),BASE)
    # Keep text contrast independent of the skyline.
    if page!='lock':
        for x in range(155):
            for y in range(height):
                im.putpixel((x,y),blend(im.getpixel((x,y)),BASE,.36*(1-x/170)))
    return im.resize((320*scale,240*scale),Image.NEAREST).convert("RGBA")

def details(c,page,t):
    accent=rgb(PALETTES[page][2])
    if page=='day':
        for x,y,r,_ in turbines():
            for j in range(3):
                a=t*(.49 if r>15 else .63)+j*2*pi/3
                dx,dy=cos(a),sin(a)
                c.polygon([(x-dy,y+dx),(x+r*.38*dx-2*dy,y+r*.38*dy+2*dx),
                           (x+r*dx,y+r*dy),(x+dy,y-dx)],BASE)
            c.ellipse(x,y,3,BASE)
            c.ellipse(x,y,1.6,accent)
    elif page=='work':
        c.ellipse(193,14,1.7,(255,86,98) if int(t*2)%2 else BASE)
    elif page in ('music','bye'):
        for i in range(8):
            x=184+(i*31+int(t*5))%126
            y=(86 if page=='music' else 128)+i*7%18
            c.line([(x,y),(x+5,y)],accent,1)
    elif page in ('focus','game','greet'):
        for i in range(13):
            x=158+(i*37+int(4*sin(t+i)))%158
            y=98-(i*19+int(t*(7 if page=='game' else 3)))%82
            c.ellipse(x,y,.9,accent)
    elif page=='lock':
        for i in range(6):
            c.ellipse(25+i*52,13+(i*37)%106,1 if int(t+i)%3 else .4,accent)
    return accent

