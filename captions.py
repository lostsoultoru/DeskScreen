"""Compact, time-synced lyric viewport for a 320 x 240 screen."""
from bisect import bisect_right
from functools import lru_cache
from i18n import Raw

DEMO = [
    (0, "Вечер стелется над крышей"),
    (3, "Город гасит фонари"),
    (6, "У воды всё тише, тише"),
    (9, "Слышишь? Море говорит"),
    (12, "На песке остались следы от наших шагов"),
    (16, "И маяк зажёг огни"),
    (19, "Парус тянется за ветром"),
    (22, "Мы вернёмся до зари"),
    (25, ""),
]


def demo_track(track, seconds=7):
    return dict(track, title=Raw("У воды"), artist=Raw("Horizon"),
                playing=True, pos=seconds, pos_t=None, dur=26,
                lyrics=[(at,Raw(text)) for at,text in DEMO])


@lru_cache(maxsize=256)
def wrap_lyric(font, scale, text):
    """Break on words, falling back to glyphs so no long line gets discarded."""
    max_width = 292*scale
    lines=[]
    rest=" ".join(text.split())
    while rest:
        if font.getlength(rest)<=max_width:
            lines.append(Raw(rest))
            break
        lo,hi=1,len(rest)
        while lo+1<hi:
            middle=(lo+hi)//2
            if font.getlength(rest[:middle])<=max_width:
                lo=middle
            else:
                hi=middle
        end=rest.rfind(" ",0,lo+1)
        if end<=0:
            end=lo
        lines.append(Raw(rest[:end]))
        rest=rest[end:].lstrip()
    return tuple(lines)


def window(rows, t, duration, font, scale):
    """Return context and up to two active rows, including after seeking."""
    i=bisect_right([stamp for stamp,_ in rows],t)-1
    active=rows[i][1] if i>=0 else ""
    before=next((s for _,s in reversed(rows[:max(0,i)]) if s),"")
    after=next((s for _,s in rows[i+1:] if s),"")
    if not active:
        return before,(),after
    lines=wrap_lyric(font,scale,active)
    if len(lines)>2:
        start=rows[i][0]
        end=rows[i+1][0] if i+1<len(rows) else duration or start+len(lines)*2
        count=(len(lines)+1)//2
        step=min(count-1,int(count*(t-start)/max(.01,end-start)))
        k=2*step
        if k:before=lines[k-1]
        if k+2<len(lines):after=lines[k+2]
        lines=lines[k:k+2]
    return before,lines,after


def draw(c, rows, pos, duration, font, accent, playing):
    before,current,after=window(rows,pos,duration,font,c.ss)
    if current:
        lines=list(current)
        if len(lines)==2:
            words=" ".join(lines).split()
            pairs=[(" ".join(words[:i])," ".join(words[i:])) for i in range(1,len(words))]
            valid=[pair for pair in pairs if max(map(font.getlength,pair))<=292*c.ss]
            if valid:
                lines=min(valid,key=lambda pair:abs(font.getlength(pair[0])-font.getlength(pair[1])))
        for index,line in enumerate(lines):
            y=151+index*23-(len(lines)-1)*11.5
            c.text(160,y,Raw(line),"semibold",20,(255,248,232),"mm")
    else:
        for i in range(3):
            c.ellipse(147+13*i,151,3 if playing and int(pos*2)%3==i else 2,accent)
    for y,text,color in ((116,before,(147,149,177)),(188,after,accent)):
        if text:
            c.text(160,y,c.fit(Raw(text),"regular",14,292),"regular",14,color,"mm")
