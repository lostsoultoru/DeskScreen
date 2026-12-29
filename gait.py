"""One articulated pixel silhouette for sitting, getting up and strolling."""
from functools import lru_cache
from math import sin, cos, pi
from PIL import Image,ImageDraw,ImageOps

WIDTH,HEIGHT=101,60
STRIDE,STEPS=50,40
SETTLE=1.25
RAMP=.62

def smooth(x):
    u=min(1,max(0,x))
    return u*u*(3-2*u)

def step_of(distance):
    return round(distance*STEPS/STRIDE)%STEPS

def foot(phase):
    phase%=1
    stance=.62
    if phase<=stance:
        return STRIDE*(stance/2-phase),0
    u=(phase-stance)/(1-stance)
    # Match the stance velocity at both ends of the swing.
    return STRIDE*(-stance/2-(1-stance)*u+smooth(u)),5*sin(pi*u)**1.6

def journey(elapsed,length,speed):
    """Rise before accelerating. Decelerate before lowering the haunches."""
    ramp=min(RAMP,length/speed)
    move=length/speed+ramp
    duration=move+2*(SETTLE-ramp)
    remaining=duration-elapsed
    t=max(0,min(move,elapsed-SETTLE+ramp))
    if ramp==0:
        return 0,0,True
    if t<ramp:
        distance=speed*t*t/(2*ramp)
    elif t>move-ramp:
        distance=length-speed*(move-t)**2/(2*ramp)
    else:
        distance=speed*(t-ramp/2)
    return distance,smooth(min(elapsed,remaining)/SETTLE),remaining<=0

def bezier(a,b,c,d):
    for i in range(29):
        u=i/28
        yield tuple(round((1-u)**3*a[k]+3*u*(1-u)**2*b[k]+3*u*u*(1-u)*c[k]+u**3*d[k]) for k in range(2))

def walking_tail(root,phase,wave):
    """Integrate tangent angles so the tail bends without stretching."""
    x,y=root
    yield x,y
    for i in range(32):
        u=(i+.5)/32
        # Shallow exit from the pelvis, raised middle and a loose hook.
        angle=(.15+1.63*smooth(u/.48)-.75*smooth((u-.43)/.29)
               +1.62*smooth((u-.69)/.31))
        # Motion travels outwards. Fast movement from the hips fades
        # towards the tip, where the slower curl becomes more visible.
        angle+=.14*(1-u)*sin(phase-3*u)
        angle+=.29*sin(wave-3.6*u)+.53*u**3*sin(2*wave-4*u)
        x-=.91*cos(angle)
        y-=.91*sin(angle)
        yield x,y

def walk_sprite(step,reverse,scale,night=True):
    return cat_frame(step,reverse,scale,night,24,step)

@lru_cache(maxsize=192)
def cat_frame(step,reverse,scale,night,rise,wind,look=False,turn=0):
    im=Image.new("RGBA",(WIDTH,HEIGHT))
    d=ImageDraw.Draw(im)
    ink=(26,21,40)
    far=(54,46,76) if night else (67,37,60)
    rim=(145,193,236) if night else (255,172,105)
    dim=(74,86,130) if night else (138,66,77)
    s=rise/24
    phase=step/STEPS
    a=phase*2*pi
    wave=wind*pi/24
    def mix(sit,stand):
        return round(sit+(stand-sit)*s)
    def oval(x,y,rx,ry,col=ink):
        d.ellipse((x-rx,y-ry,x+rx,y+ry),col)
    def stroke(path,width,col):
        path=list(path)
        d.line(path,col,width,joint="curve")
        for x,y in path:
            oval(x,y,width//2,width//2,col)
    # Independent body landmarks: the head turns before the shoulders,
    # the rear legs extend last. The paws do not follow the bob of the torso.
    pelvis=smooth((s-.17)/.78)
    reach=smooth((s-.06)/.64)
    glance=smooth(s/.56)
    stride=smooth((s-.42)/.57)
    # E. Muybridge, Animal Locomotion 716, upper row, third exposure.
    # Local coordinates relative to (625,332) on the 1500 x 1190 BPL plate.
    # The source records just the beginning of a walk, followed by a gallop.
    def plate(x,y):
        return 10+.70*x, 59+.70*(y-76)
    def lerp(p,q,f):
        return tuple(round(m+(n-m)*f) for m,n in zip(p,q))
    hip=lerp((50,46),plate(29,39+1.4*sin(2*a)),pelvis)
    chest=lerp((50,35),plate(78,42-1.6*sin(2*a)),reach)
    hx=round(50+7*glance+24*reach)
    hy=round(20+9*reach+.7*stride*sin(2*a))
    side=1-turn/12
    lift=smooth(s/.88)
    root=(hip[0]-3,hip[1]+4-round(6*pelvis))
    tip=(round(50-side*(34+2*sin(wave+.4))),round(49+2*sin(wave-.7)))
    c1=(round(50-side*32),59)
    c2=(round(50-side*27),63)
    path=list(bezier(root,c1,c2,tip))
    if not lift:
        path+=list(bezier(tip,(tip[0],tip[1]-3),(tip[0],tip[1]+3),tip))
    else:
        path=[lerp(path[round(i*28/32)],point,lift)
              for i,point in enumerate(walking_tail(root,a,wave))]
    for j,(x,y) in enumerate(path):
        radius=3 if j<9 else 2
        oval(x,y,radius,radius)

    def leg(hind,back):
        x,y=hip if hind else chest
        col=far if back else ink
        # Four distinct contacts, with the rear paw following the forepaw.
        q=(phase+(.5 if back else 0)-(.24 if not hind else 0))%1
        dx,up=foot(q)
        rest=45 if hind else 57
        anchor=29 if hind else 67
        start = (.36 if hind else .03) + (.16 if back else 0)
        extend=smooth((s-start)/.16)
        toe=round(rest+(anchor-rest)*extend+dx*stride)
        ground=59-round(up*stride+2*sin(pi*extend))
        if hind:
            knee=(round(x+6+.30*dx*stride),round(y+9-1.8*up*stride/5))
            ankle=(round(toe-3-.6*up*stride),ground-7)
        else:
            knee=(round(x-2+.42*dx*stride),round(y+9-.55*up*stride))
            ankle=(round(toe-.9*up*stride),ground-6)
        if stride:
            # Solve thigh/shank or upper arm/forearm separately. The hock
            # points back, the stifle forward; the elbow folds rearward.
            swing=max(0,(q-.62)/.38)
            fold=sin(pi*swing)**2
            if hind:
                target=(toe-5-.21*dx-2*fold,ground-9+2*fold)
                origin=(x+.14*dx,y)
                first,second,bend=12,12,1
            else:
                target=(toe-1-.22*dx+3*fold,ground-6+fold)
                origin=(x+.26*dx,y-1)
                first,second,bend=10,13,-1
            vx,vy=target[0]-origin[0],target[1]-origin[1]
            dist=max(1,(vx*vx+vy*vy)**.5)
            along=(first*first-second*second+dist*dist)/(2*dist)
            offset=bend*max(0,first*first-along*along)**.5
            joint=(origin[0]+(along*vx+offset*vy)/dist,
                   origin[1]+(along*vy-offset*vx)/dist)
            knee=lerp(knee,joint,stride)
            ankle=lerp(ankle,target,stride)
            x,y=lerp((x,y),origin,stride)
        for start,end,ra,rb in (((x,y),knee,8 if hind else 5,4),
                                (knee,ankle,4,2),(ankle,(toe,ground-2),2,2)):
            for n in range(14):
                u=n/13
                radius=round(ra+(rb-ra)*u)
                oval(round(start[0]+(end[0]-start[0])*u),
                     round(start[1]+(end[1]-start[1])*u),radius,radius,col)
        oval(toe+1,ground-2,3,2,col)
    leg(True,True)
    leg(False,True)
    # Hand trace of the back, nape, ears, forehead, chin and abdomen.
    outline_points=((19,38),(21,31),(25,27),(32,26),(43,27),(57,29),
        (69,31),(77,29),(85,29),(94,26),(96,26),(99,26),(106,26),
        (105,27),(108,31),(110,35),(111,36),(109,38),(107,39),(102,38),
        (97,38),(92,38),(88,43),(83,50),(76,53),(67,53),(58,55),
        (47,54),(38,51),(30,51),(23,48),(19,44))
    if s<1:
        stroke(bezier(hip,(hip[0]+3,hip[1]-4),(chest[0]-6,chest[1]-1),chest),16,ink)
        oval(*hip,mix(14,9),mix(13,9))
        oval(*chest,mix(10,9),mix(10,9))
        stroke([chest,(hx-2,hy+4)],14,ink)
        if s<.78:
            turn_head=smooth(s/.78)
            r=round(13-6*turn_head)
            oval(hx,hy,r,round(9-3*turn_head))
            d.polygon([(hx-r+1,hy-1),(hx-r+1,hy-16+round(9*turn_head)),(hx-2,hy-8+round(3*turn_head)),
                       (hx+3,hy-8+round(3*turn_head)),(hx+r,hy-15+round(6*turn_head)),(hx+r-1,hy)],ink)
    if s>.05:
        contour=[]
        for x,y in outline_points:
            px,py=plate(x,y)
            if x>90:
                anchor=(hx,hy)
                point=(hx+(x-101)*.7,hy+(y-33)*.7)
            else:
                u=min(1,max(0,(x-29)/49))
                anchor=lerp(hip,chest,u)
                point=(anchor[0]+(x-29-u*49)*.7,anchor[1]+(y-39-3*u)*.7)
            contour.append(lerp(anchor,point,smooth(s/.8)))
        d.polygon(contour,ink)
    # Keep the nose and chin separate at native LCD resolution.
    if rise>=14:
        profile=[(-9,2),(-8,-4),(-8,-11),(-3,-7),(0,-7),
                 (4,-11),(4,-6),(6,-4),(6,-1),(8,1),(8,3),
                 (7,3),(6,5),(2,5),(-2,6),(-6,6)]
        d.polygon([(hx+x,hy+y) for x,y in profile],ink)
    leg(True,False)
    leg(False,False)
    # A single light edge keeps the quiet silhouette visible against the forest.
    mask=im.getchannel('A')
    from PIL import ImageChops
    upper=ImageChops.subtract(mask,ImageChops.offset(mask,0,1))
    outline=ImageChops.subtract(mask,ImageChops.offset(mask,1,0))
    im.paste(dim,(0,0,WIDTH,HEIGHT),outline)
    im.paste(rim,(0,0,WIDTH,HEIGHT),upper)
    if rise>=15:
        d.polygon([(hx-7,hy-8),(hx-4,hy-5),(hx-6,hy-4)],dim)
        if wind!=33:
            d.line([(hx+3,hy-2),(hx+4,hy-2)],(194,221,235),1)
            if wind not in (32,34):
                d.point((hx+4,hy-1),rim)
        d.line([(hx+6,hy+3),(hx+7,hy+3)],dim)
    # Cloth is built from links of constant length. As the head turns, the
    # free end hangs down before it catches the wind on the other side.
    y=hy+8-round(4*reach)
    neck=hx-round(10*reach)
    knot=neck-round(6*side*(1-reach))
    end=[(knot,y)]
    px,py=knot,y
    for i in range(19):
        u=i/18
        angle=side*(1.67+.15*reach+.31*sin(4*u-2*wave)+.14*sin(wave+u))
        px-=sin(angle)
        py+=cos(angle)
        end.append((round(px),round(py)))
    d.line([(x,k+1) for x,k in end],(146,18,37),4)
    d.line(end,(232,40,48),3)
    d.line([(x,k-1) for x,k in end],(255,103,71),1)
    band=[(neck-8,y-1),(neck,y+1),(neck+8-round(2*s),y)]
    if reach:
        band=[lerp(point,target,s) for point,target in zip(band,[(75,26),(73,33),(69,39)])]
    d.line(band,(179,21,44),5)
    d.line([(x,k-1) for x,k in band],(246,51,52),3)
    oval(knot,y,2,2,(253,69,56))
    if reverse: im=ImageOps.mirror(im)
    return im.resize((WIDTH*scale,HEIGHT*scale),Image.NEAREST)

def moving_cat(distance, rise, direction, scale, t, night, look=False, previous=-1):
    # Only sweep the tail and scarf when changing direction. Hide them behind the
    # torso while the cat turns, before the first planted foot comes up.
    turn=round(24*(1-smooth(rise/.85))) if direction!=previous else 0
    return cat_frame(step_of(distance),direction<0,scale,night,round(24*rise),
                     int(t*10)%48,look,turn)



