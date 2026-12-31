import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from collections import Counter
from app import autopilot as a, config

class QuotaTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj,k,v in [(config,"DATA",Path(tmp.name))]:
            p=patch.object(obj,k,v); p.start(); self.addCleanup(p.stop)
        for obj,k in [(a.queueing,"queue"),(a,"reconcile")]:
            p=patch.object(obj,k); p.start(); self.addCleanup(p.stop)
        p=patch.dict(a.os.environ,{"AUTOPILOT_QUOTA_ENABLED":"1"})
        p.start(); self.addCleanup(p.stop)
        self.now=dt.datetime(2027,1,1,6,tzinfo=a.UTC)
        self.s=a.Settings(format="quota",topic="Histoires",enabled=True,lookahead_days=7).model_dump()

    def test_exact_weekly_counts_and_dst(self):
        for now in (self.now,dt.datetime(2027,3,26,6,tzinfo=a.UTC),
                    dt.datetime(2027,10,29,6,tzinfo=a.UTC)):
            for long in (4,2):
                s=dict(self.s,long_frequency=long)
                slots=a.upcoming_slots(s,now)
                self.assertEqual(len(slots),7*(long+10))
                self.assertEqual(Counter(k.split(":")[1] for k,t in slots),{"long":long*7,"short":70})
                self.assertEqual(len({t for k,t in slots}),len(slots))
                self.assertEqual([t for k,t in slots],sorted(t for k,t in slots))
        # DST day itself, including the missing/repeated hour before dawn.
        for day in (dt.datetime(2027,3,28,12,tzinfo=a.UTC),dt.datetime(2027,10,31,12,tzinfo=a.UTC)):
            slots=a.slots(dict(self.s,start_hour=0),day)
            self.assertEqual(len({t for k,t in slots}),14)

    def test_enable_gate_and_no_schedule_in_wrong_mode(self):
        slot,t=a.slots(self.s,self.now)[0]
        with patch.dict(a.os.environ,{"AUTOPILOT_QUOTA_ENABLED":"0"}):
            with self.assertRaises(ValueError): a.save(a.Settings.model_validate(self.s))
            self.assertIsNone(a.reserve(self.s,slot,t))
        with self.assertRaises(ValueError):
            a.save(a.Settings.model_validate(dict(self.s,lookahead_days=0)))
        self.assertIsNone(a.reserve(self.s,slot,t+dt.timedelta(seconds=1)))

    def test_independent_reservations_and_freeze(self):
        a.save(a.Settings.model_validate(self.s))
        slots=a.slots(self.s,self.now)
        slot,t=slots[0]
        one=a.reserve(self.s,slot,t)
        self.assertEqual(one["kind"],"long")
        self.assertIsNone(a.reserve(self.s,*slots[1]))
        a.update(one["id"],state="validated")
        self.assertIsNone(a.reserve(self.s,slot,t))
        two=a.reserve(self.s,*slots[1])
        self.assertEqual(two["kind"],"short")
        self.assertIsNone(two["parent"])
        a.update(two["id"],state="validated")
        self.assertIsNone(a.reserve(dict(self.s,long_frequency=2),*a.slots(dict(self.s,long_frequency=2),self.now)[2]))
        self.assertIsNone(a.reserve(dict(self.s,format="long"),self.now.date().isoformat()+":4",t))
        self.assertIsNotNone(a.reserve(self.s,*slots[2]))

    def test_existing_legacy_day_kept_and_other_channel_progresses(self):
        legacy=dict(self.s,format="long")
        slot,t=a.slots(legacy,self.now)[0]
        old=a.reserve(legacy,slot,t)
        a.update(old["id"],state="validated")
        a.save(a.Settings.model_validate(self.s))
        self.assertTrue(all(x["state"]=="protected" for x in a.weekly_plan(self.s,"default",self.now)[:14]))
        other=a.create_campaign("B")["id"]
        a.save(a.Settings.model_validate(dict(self.s,name="B",long_frequency=2)),other)
        a.tick(self.now)
        r=a.history()[0]
        self.assertEqual(r["campaign"],other)
        self.assertEqual(r["kind"],"long")


class PortraitRenderTests(unittest.TestCase):
    def test_native_portrait_mp4_cfr_and_audio_mix(self):
        import math, wave, array
        from PIL import Image, ImageDraw
        from app.providers.video import VideoProvider
        with tempfile.TemporaryDirectory() as tmp, patch.dict(a.os.environ,{"LOUDNESS_LUFS":"-16"}):
            root=Path(tmp)
            voice=root/"voice.wav"; image=root/"portrait.png"
            with wave.open(str(voice),"wb") as w:
                w.setparams((1,2,48000,0,"NONE","not compressed"))
                w.writeframes(array.array("h",(int(4000*math.sin(2*math.pi*220*i/48000)) for i in range(48000))).tobytes())
            im=Image.new("RGB",(448,768),"navy")
            ImageDraw.Draw(im).ellipse((80,170,380,530),fill="gold")
            im.save(image)
            scene={"id":1,"speaker":"narrator","emotion":"neutre","ambience":"none","ambience_mode":"manual","ambience_volume":0}
            out=VideoProvider().render({"title":"Test","visual_orientation":"portrait"},
                    [(scene,voice,image,[{"text":"Une histoire.","start":0,"end":1}])],root/"out")
            report=a.validate(out,1,True)
            self.assertEqual((report["width"],report["height"],report["fps"]),(1080,1920,30))
            self.assertAlmostEqual(report["lufs"],-16,delta=2)
            self.assertEqual(report["decode"],"ok")

if __name__=="__main__": unittest.main()
