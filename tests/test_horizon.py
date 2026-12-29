"""Offline regression tests. Run from DeskScreen with python -m unittest discover -s tests."""
from datetime import datetime
from pathlib import Path
import json
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
from PIL import Image, ImageOps

import captions
import deskscreen as app
import features
import gait
import pet
import stats
import tasks
import vistas
from weather_fx import weather_layer


class SkyTests(unittest.TestCase):
    def test_weather_travels_across_time_digits(self):
        for code in (1, 2, 3, 45, 61, 65, 71, 75, 95):
            with self.subTest(code=code):
                masks=[np.asarray(weather_layer(code,t,5))[:,:,3] for t in range(0,72,4)]
                for x in (0, 70, 148, 173, 175, 176, 177, 216, 310):
                    self.assertTrue(any(mask[:,x].any() for mask in masks),x)
                for region in (slice(0,165),slice(180,320)):
                    self.assertTrue(any(np.any(m[:,region]!=masks[0][:,region]) for m in masks[1:]))

    def test_weather_does_not_cover_the_clock_foreground(self):
        layer=Image.new("RGBA",(320*app.SS,240*app.SS))
        c=app.Canvas(layer)
        from world import atmosphere
        atmosphere(c,75,42,("",0),7)
        self.assertIsNone(layer.crop((0,120*app.SS,320*app.SS,240*app.SS)).getbbox())
        app.draw_clock_home(c,dict(pose="idle"),datetime(2026,12,14,17,36),False)
        self.assertTrue(np.any(np.all(np.asarray(layer)==[255,244,223,255],axis=2)))

    def test_hub_to_hill_continuity(self):
        bg=np.asarray(vistas.scene("day",1))
        for x,y,r,h in vistas.turbines():
            self.assertEqual(h,vistas.hilltop(x))
            self.assertLess(y+r,h)
            self.assertTrue((bg[y:h+1,x,:3].max(axis=1)<70).all())
            self.assertTrue((bg[h+3:115,x,:3].max(axis=1)<70).all())


class CatTests(unittest.TestCase):
    def test_ground_contact_and_direction(self):
        states=set()
        for i in range(gait.STEPS):
            cat=gait.walk_sprite(i,False,1)
            self.assertEqual(cat.getbbox()[3],gait.HEIGHT)
            self.assertEqual(ImageOps.mirror(cat).tobytes(),gait.walk_sprite(i,True,1).tobytes())
            states.add(cat.tobytes())
        self.assertEqual(len(states),gait.STEPS)

    def test_rear_view_and_scarf(self):
        for reverse in (True,False):
            for step in range(gait.STEPS):
                pixels=np.asarray(gait.walk_sprite(step,reverse,1))
                red=(pixels[:,:,0]>200)&(pixels[:,:,1]<125)
                self.assertGreater(red.sum(),65)
                yellow=(pixels[:,:,0]>220)&(pixels[:,:,1]>175)&(pixels[:,:,2]<140)
                self.assertFalse(yellow.any())

    def test_scarf_stays_visible_during_turn(self):
        for i in range(25):
            im=gait.moving_cat(0,i/24,1,1,i/20,True,previous=-1)
            rgb=np.asarray(im)
            red=(rgb[:,:,0]>200)&(rgb[:,:,1]<125)
            self.assertGreater(red.sum(),80)

    def test_approach_and_sit(self):
        for length in (32,112,170):
            duration=length/28+2*gait.SETTLE-gait.RAMP
            samples=[gait.journey(duration*j/120,length,28) for j in range(121)]
            self.assertEqual(samples[0][:2],(0,0))
            self.assertAlmostEqual(samples[-1][0],length)
            self.assertAlmostEqual(samples[-1][1],0)
            self.assertTrue(all(a[0]<=b[0] for a,b in zip(samples,samples[1:])))
            self.assertTrue(any(d==length and 0<r<1 for d,r,_ in samples))
            for direction in (-1,1):
                end=gait.moving_cat(length,0,direction,1,0,True,previous=direction)
                rest=gait.moving_cat(0,0,direction,1,0,True,previous=direction)
                self.assertEqual(end.tobytes(),rest.tobytes())

    def test_travel_stops_in_sit(self):
        with patch("time.monotonic",return_value=0) as clock:
            cat=pet.CatPet()
            cat._set("walk",30,target=216)
            for i in range(50):
                clock.return_value=i*.1
                cat.update()
            self.assertEqual(cat.state,"sit")
            self.assertEqual(cat.x,216)
            self.assertEqual(cat.rise,0)

    def test_no_floating_during_transitions(self):
        for rise in range(25):
            for step in range(gait.STEPS):
                cat=gait.cat_frame(step,False,1,True,rise,step%24)
                self.assertEqual(cat.getbbox()[3],gait.HEIGHT,(rise,step))

    def test_tail_length_and_clearance(self):
        from math import pi, dist
        for step in range(gait.STEPS):
            for wind in range(48):
                points=list(gait.walking_tail((27,30),step*2*pi/gait.STEPS,wind*pi/24))
                self.assertGreater(min(y for x,y in points),3)
                self.assertGreater(min(x for x,y in points),3)
                self.assertAlmostEqual(sum(dist(a,b) for a,b in zip(points,points[1:])),29.12)

    def test_paw_does_not_slide_when_planted(self):
        for start in (0.02,0.19,0.45):
            for dx in (1,2,4):
                x,h=gait.foot(start)
                moved,new_h=gait.foot(start+dx/gait.STRIDE)
                self.assertEqual((h,new_h),(0,0))
                self.assertAlmostEqual(x,moved+dx)

    def test_frame_rate_does_not_change_stride(self):
        states=[]
        for fps in (4,8,12,20):
            with patch("time.monotonic",return_value=20) as timer:
                cat=pet.CatPet()
                cat._set("walk",30,target=260)
                for i in range(fps):
                    timer.return_value=20+(i+1)/fps
                    cat.update()
                states.append((round(cat.x),gait.step_of(cat.travel)))
        self.assertEqual(len(set(states)),1)


class LyricsTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.font=app.font("semibold",18)

    def test_seek_and_pause(self):
        for t,index in [(0,0),(8.8,2),(12,4),(18,5),(1,0),(1,0),(25,8)]:
            _,lines,_=captions.window(captions.DEMO,t,26,self.font,app.SS)
            self.assertEqual(" ".join(lines),captions.DEMO[index][1])
            self.assertEqual(app.live_pos(dict(pos=t,playing=False,pos_t=0)),t)

    def test_offset_and_multi_timestamp(self):
        result=features.Lyrics.parse("[offset:+200]\n[00:01.2][00:03.20]A\n[00:02.2]B")
        self.assertEqual(result,[(1,"A"),(2,"B"),(3,"A")])

    def test_breaks_and_long_text(self):
        text="оченьдлинноеслово"*10
        series=[(3,text),(13,""),(15,"Финал")]
        self.assertFalse(captions.window(series,2,18,self.font,app.SS)[1])
        self.assertFalse(captions.window(series,14,18,self.font,app.SS)[1])
        lines=captions.wrap_lyric(self.font,app.SS,text)
        self.assertEqual("".join(lines),text)
        self.assertTrue(all(self.font.getlength(line)<=292*app.SS for line in lines))

    def test_offline_library_response(self):
        with patch("urllib.request.urlopen") as fetch:
            fetch.return_value.read.return_value=b'{"syncedLyrics":"[00:01]First\\n[00:05]Second"}'
            lib=features.Lyrics()
            lib._fetch(("A","B"),"A","B",None,31)
            self.assertEqual(lib.get(dict(title="A",artist="B")),[(1,"First"),(5,"Second")])


class TaskTests(unittest.TestCase):
    def setUp(self):
        self.dir=tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        self.path=Path(self.dir.name)/"tasks.md"

    def test_missing_file(self):
        plan=tasks.Tasks(self.path)
        self.assertIsNone(plan.read())
        self.assertIsNone(plan.complete())

    def test_complete_keeps_the_rest_of_the_file(self):
        self.path.write_text("# План\n\nзаметка\n- [x] A\n- [ ] B\n  - C\n",encoding="utf-8")
        plan=tasks.Tasks(self.path)
        data=plan.read()
        self.assertEqual((data["title"],data["closed"]),("План",[]))
        self.assertEqual([(i["text"],i["done"]) for i in data["items"]],[("A",True),("B",False),("C",False)])
        self.assertEqual(plan.complete(),"B")
        self.assertEqual(plan.read()["closed"],["B"])
        self.assertEqual(plan.read()["closed"],[])
        self.assertEqual(plan.complete(),"C")
        self.assertIsNone(plan.complete())
        self.assertEqual(self.path.read_text(encoding="utf-8"),"# План\n\nзаметка\n- [x] A\n- [x] B\n  - [x] C\n")

    def test_removed_task_is_not_counted_as_done(self):
        self.path.write_text("- A\n- B\n",encoding="utf-8")
        plan=tasks.Tasks(self.path)
        plan.read()
        self.path.write_text("- B\n",encoding="utf-8")
        self.assertEqual(plan.read()["closed"],[])


class DataTests(unittest.TestCase):
    def test_hourly_forecast(self):
        reply={"current":{"temperature_2m":1,"weather_code":3,"is_day":1},
               "hourly":{"time":[f"2026-12-14T{h:02}:00" for h in range(24)]+[f"2026-12-15T{h:02}:00" for h in range(24)],
                         "temperature_2m":list(range(48)),"weather_code":[0]*48,"is_day":[1]*48},
               "daily":{"temperature_2m_max":[2,3],"temperature_2m_min":[0,1],
                        "sunrise":["2026-12-14T07:50"]*2,"sunset":["2026-12-14T15:54"]*2}}
        with patch("urllib.request.urlopen") as fetch:
            fetch.return_value.__enter__.return_value.read.return_value=json.dumps(reply)
            wx=app.read_weather()
        hours=app.upcoming(wx,datetime(2026,12,14,17,36))
        self.assertEqual([h["temp"] for h in hours],[19,21,23,25,27,29])
        self.assertEqual(app.upcoming(None,datetime.now()),[])

    def test_focus_time_and_old_stats_file(self):
        with tempfile.TemporaryDirectory() as folder:
            path=Path(folder)/"stats.json"
            key=datetime.now().date().isoformat()
            path.write_text(json.dumps({"days":{key:{"pc":5,"hours":{"pc":[0]*24,"game":[0]*24}}}}),encoding="utf-8")
            data=stats.Stats(path)
            data.t-=4
            data.tick({},True,focus=True)
            self.assertAlmostEqual(data.today()["focus"],4,delta=.5)
            self.assertEqual(data.week("focus"),data.today()["focus"])

    def test_overheat_alert_fires_once(self):
        said,played=[],[]
        snd=type("S",(),{"play":lambda self,name:played.append(name)})()
        alerts=app.Alerts()
        states=[alerts.check({"cpu_t":t},snd,lambda text,sec:said.append(text)) for t in (70,91,88,92,None,91)]
        self.assertEqual(states,[False,True,True,True,False,True])
        self.assertEqual((len(said),played),(2,["alarm"]*2))


class RenderTests(unittest.TestCase):
    def test_modes_and_fallback(self):
        a,b,_=app.build_scene()
        sample=app.demo_state()
        dense=dict(sample,music=captions.demo_track(sample["music"],13))
        for layout in ("classic","clock"):
            with patch.dict(app.CONFIG,home_layout=layout):
                for data in ({},sample,dense):
                    for mode in app.PAGE_ORDER+list(app.SPECIAL):
                        with self.subTest(mode=mode,layout=layout):
                            im=app.render(data,a,b,mode,night=True)
                            self.assertEqual(app.to565(im).shape,(240,320))


if __name__=="__main__":
    unittest.main()
