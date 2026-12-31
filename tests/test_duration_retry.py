"""Measured duration errors may rewrite a manuscript, never bypass validation."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from app import autopilot as a, db, config
from app.providers.llm import Rules, split_text

class DurationRetryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data=patch.object(config,"DATA",Path(tmp.name));data.start();self.addCleanup(data.stop)
        q=patch.object(a.queueing,"queue");q.start();self.addCleanup(q.stop)
        self.s=a.Settings(topic="Contes originaux",long_seconds=60).model_dump()
        self.r=a.reserve(self.s,"test",dt.datetime.now(a.UTC),preview=True)
        self.ident=self.r["id"]
        self.story=" ".join(["Une fenêtre ouverte laissait entrer le vent."]*15)
        self.longer=self.story+" "+" ".join(["La rivière brillait sous les étoiles lointaines."]*10)
        self.third=self.longer+" La lune se levait à l'horizon."
        self.p=db.create("Test","fr",self.story)
        self.p=self.annotate(self.ident,self.p,self.s)
        a.update(self.ident,state="review",project=self.p["id"],digest="original",
                 preview=True,annotation_report={"provider":"workspace","total":len(self.p["scenes"]),"validated":len(self.p["scenes"]),"reasons":[]})
        db.change(self.p["id"],lambda p:p.update(status="failed"))
    def annotate(self,ident,p,s,*,job_token=None):
        scenes=[dict(Rules().annotate(t),id=i,text=t,annotation_provider="workspace",annotation_attempts=1)
                for i,t in enumerate(split_text(p["text"]),1)]
        saved=db.change(p["id"],lambda x:x.update(scenes=scenes,status="running",job_id=job_token or ident))
        a.update(ident,annotation_report=a.annotation_report(scenes,"workspace"))
        return saved
    def failure(self):
        return a.NarrationDurationError({"raw_seconds":34.6,"target_seconds":60,"planned_seconds":40.8,"tempo":.85,"status":"rejected"})
    def test_existing_preview_recovers_with_new_calibrated_manuscript(self):
        with patch("app.providers.llm.google_mode",return_value="workspace"):
            # Real resume verifies the old digest and scene layout.
            import hashlib
            a.update(self.ident,digest=hashlib.sha256(" ".join(self.story.lower().split()).encode()).hexdigest())
            r=a.reserve_resume(self.ident)
        def fit(entries,*args):
            if a.history()[0]["project"]==self.p["id"]: raise self.failure()
            return entries,{"raw_seconds":62,"planned_seconds":60,"target_seconds":60,"status":"accepted"}
        with patch.object(a,"annotate_project",side_effect=lambda ident,p,s,*args,**kwargs:self.annotate(ident,p,s,**kwargs)),patch.object(a,"write_script",return_value=self.longer) as write,patch("app.providers.tts.make_audio",return_value=("audio",[])),patch.object(a,"fit_narration_audio",side_effect=fit),patch("app.providers.image.make_image",return_value="image") as image,patch("app.providers.video.VideoProvider") as video,patch.object(a,"probe",return_value={"format":{"duration":60}}),patch.object(a,"validate",return_value={"fps":30,"duration":60}),patch("app.editorial.metadata",return_value={"title":"Les étoiles","description":"Une histoire douce.","tags":["conte","nuit","récit","magie","lune"],"source":"workspace"}),patch("app.editorial.thumbnail"),patch.object(a,"Postiz") as postiz,patch.object(a.shutil,"disk_usage",return_value=MagicMock(free=3*1024**3)):
            video.return_value.render.return_value=Path("video.mp4")
            a.execute(self.ident,r["resume_job"])
            write.assert_called_once()
            self.assertEqual(write.call_args.kwargs["word_target"],a.calibrated_words(len(self.story.split()),34.6,60))
            postiz.assert_not_called()
            video.return_value.render.assert_called_once()
            saved=a.history()[0]
            self.assertEqual(saved["state"],"validated")
            self.assertEqual(saved["duration_revisions"],1)
            self.assertEqual(saved["duration_attempts"][0]["project"],self.p["id"])
            self.assertEqual(db.get(self.p["id"])["text"],self.story)
            self.assertEqual(db.get(self.p["id"])["status"],"failed")
            self.assertEqual(image.call_count,saved["annotation_report"]["total"])
            self.assertEqual(db.get(saved["project"])["job_id"],r["resume_job"])
    def test_persistent_mismatch_is_bounded(self):
        with patch.object(a,"annotate_project",side_effect=self.annotate),patch.object(a,"write_script",side_effect=[self.longer,self.third]) as write,patch("app.providers.tts.make_audio",return_value=("audio",[])),patch.object(a,"fit_narration_audio",side_effect=self.failure()):
            with self.assertRaises(a.NarrationDurationError):
                a.prepare_timed_narration(self.ident,self.p,self.s,60,False)
            saved=a.history()[0]
            self.assertEqual(write.call_count,2)
            self.assertEqual(saved["duration_revisions"],2)
            self.assertEqual(len(saved["duration_attempts"]),3)
            self.assertEqual(saved["duration_report"]["status"],"rejected")

    def test_legacy_length_rejection_recovers_using_real_wav_duration(self):
        import shutil
        import wave
        if not shutil.which("ffmpeg"):
            self.skipTest("FFmpeg required")
        import hashlib
        digest=hashlib.sha256(" ".join(self.story.lower().split()).encode()).hexdigest()
        a.update(self.ident,digest=digest,duration_revisions=1,
                 duration_attempts=[{"project":self.p["id"],"digest":digest,"raw_seconds":34.58}])
        first=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        second=" ".join(["La rivière brillait sous les étoiles lointaines."]*15)
        def audio(scene,lang,cache):
            cache.mkdir(parents=True,exist_ok=True)
            out=cache/(str(scene["id"])+".wav")
            seconds=len(scene["text"].split())*34.58/105
            with wave.open(str(out),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
                w.writeframes(b"\x00\x00"*round(seconds*48000))
            return out,[{"start":0,"end":seconds,"text":scene["text"]}]
        with patch.object(a,"annotate_project",side_effect=self.annotate),patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"),patch("app.providers.tts.make_audio",side_effect=audio):
            c.return_value.ask.side_effect=[first,"PASS",second,"PASS"]
            new,scenes,fitted,cache=a.prepare_timed_narration(self.ident,self.p,self.s,60,False)
            saved=a.history()[0]
            self.assertEqual(c.return_value.ask.call_count,4)
            self.assertNotEqual(new["id"],self.p["id"])
            self.assertEqual(saved["duration_revisions"],2)
            self.assertEqual(len(saved["duration_attempts"]),1)
            self.assertEqual(saved["duration_report"]["status"],"accepted")
            self.assertAlmostEqual(saved["duration_report"]["planned_seconds"],60,delta=.7)
            self.assertEqual(saved["duration_report"]["words"],210)
            self.assertEqual(db.get(self.p["id"])["text"],self.story)
