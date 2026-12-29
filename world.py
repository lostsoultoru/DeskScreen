"""Local sky clock, seasonal palettes and small weather animations."""
from math import sin, pi
from datetime import datetime
from random import Random

# Sky, horizon, sun/moon, distant peaks and near peaks.
PALETTES = {
    'dawn': ((54,44,103),(251,143,140),(255,230,175),(160,95,144),(77,57,108)),
    'day': ((24,54,103),(98,192,219),(255,239,187),(66,130,169),(38,76,120)),
    'sunset': ((36,21,65),(255,104,95),(255,223,142),(143,60,116),(69,39,93)),
    'dusk': ((31,24,74),(188,93,165),(255,189,141),(97,68,141),(55,42,102)),
    'night': ((15,18,52),(87,141,216),(222,249,255),(55,74,150),(32,40,90))
}
LEAVES = [(244,169,189),(53,145,115),(238,127,58),(206,233,255)]

def sky_time(now, wx, south=False):
    try:
        a,b = [datetime.fromisoformat(wx[k]) for k in ('sunrise','sunset')]
        rise, setting = a.hour*60+a.minute,b.hour*60+b.minute
    except (KeyError,TypeError,ValueError):
        rise,setting=420,1080
    if setting <= rise:
        rise,setting=420,1080
    m=now.hour*60+now.minute
    season=((now.month%12)//3+3+2*int(south))%4
    if rise-35 <= m < rise+60:
        phase='dawn'
        y=round(102-40*(m-rise+35)/95)
    elif rise+60 <= m < setting-90:
        phase='day'
        y=62-round(10*sin(pi*(m-rise-60)/max(1,setting-rise-150)))
    elif setting-90 <= m < setting:
        phase='sunset'
        y=62+round(26*((m-setting+90)/90)**2)
    elif setting <= m < setting+35:
        phase='dusk'
        y=88+round((m-setting)*.7)
    else:
        phase='night'
        y=66
    return phase,season,y

def trees(d,season):
    rng=Random(82)
    for x,y,h in [(197,110,12),(290,106,17),(304,104,26),(316,98,33)]:
        d.rectangle((x-1,y-h,x+1,y+5),(22,20,43))
        for j in range(3):
            top=y-h+j*h//5
            w=3+j*2
            d.polygon([(x,top),(x-w,top+9),(x+w,top+9)],(31,33,57))
            if season==3:
                d.line((x-w,top+9,x,top),LEAVES[season],1)
            elif season in (0,2):
                for _ in range(5):
                    u=rng.randrange(-w,w+1)
                    v=top+round(abs(u)*7/w)+rng.randrange(3)
                    d.rectangle((x+u,v,x+u+1,v+1),LEAVES[season])
            for i in range(4):
                dx=rng.randint(1,w)
                yy=top+round(dx*8/w)
                d.line((x-dx,yy,x-dx+1,yy),LEAVES[season])

def passing(t,phase):
    slot=int(t//100)
    rng=Random(slot)
    age=t%100-rng.randrange(8,80)
    kind=rng.choice(('meteor','plane')) if phase in ('night','dusk') else rng.choice(('birds','birds','plane'))
    duration={'birds':9,'plane':13,'meteor':2.8}[kind]
    return (kind,age/duration) if 0<=age<duration else ('',0)

def atmosphere(c,code,t,event,wind=3):
    """Draw the whole sky before placing the foreground clock and mascot."""
    from weather_fx import weather_layer
    tick=int(t*3+.001)
    if code:
        from PIL import Image
        layer=weather_layer(code,tick/3,wind)
        c.img.alpha_composite(layer.resize((320*c.ss,120*c.ss),Image.NEAREST))
    if code>=45:
        return
    kind,u=event
    x=184+124*u
    if kind=='birds':
        for i in range(3):
            a=x-i*9
            y=49-16*u+abs(i-1)*5
            dy=2 if (tick+i)%2 else -2
            c.line([(a-3,y+dy),(a,y),(a+3,y+dy)],(36,26,51),1.4)
    elif kind=='meteor':
        c.line([(x-15,26+38*u),(x,34+38*u)],(224,227,255,160),1)
        c.ellipse(x,34+38*u,1.4,(255,250,211))
    elif kind=='plane':
        c.line([(x-11,38),(x+3,38)],(233,237,255,185),1)
        c.line([(x-3,35),(x,38),(x-3,41)],(238,238,248),1)
        if tick%4==0:
            c.ellipse(x+3,38,1,(255,90,74))
