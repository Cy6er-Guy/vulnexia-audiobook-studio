"""Recover a partially annotated manuscript without publishing it."""
import datetime as dt
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock

from app import autopilot as a, db, config
from app.providers.llm import Rules

class ResumeTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        for obj,key,value in [(config,"DATA",Path(tmp.name))]:
            m=patch.object(obj,key,value);m.start();self.addCleanup(m.stop)
        self.s=a.Settings(topic="Test",long_seconds=60).model_dump()
        self.q=patch.object(a.queueing,"queue");self.queue=self.q.start();self.addCleanup(self.q.stop)
        mode=patch.dict(a.os.environ,{"LLM_PROVIDER":"workspace","WORKSPACE_MIN_INTERVAL":"0"});mode.start();self.addCleanup(mode.stop)
        self.r=a.reserve(self.s,"test",dt.datetime.now(a.UTC),preview=True)
        self.ident=self.r["id"]
        text="La nuit tombe.\n\nUn chat regarde la lune."
        self.p=db.create("Test","fr",text)
        self.first=dict(Rules().annotate("La nuit tombe."),id=1,text="La nuit tombe.",annotation_provider="workspace",annotation_attempts=1)
        self.second=dict(Rules().annotate("Un chat regarde la lune."),id=2,text="Un chat regarde la lune.",annotation_attempts=0,annotation_error_code="workspace_engine")
        db.change(self.p["id"],lambda p:p.update(status="failed",scenes=[self.first,self.second]))
        a.update(self.ident,state="review",project=self.p["id"],digest=hashlib.sha256(" ".join(text.lower().split()).encode()).hexdigest(),
                 annotation_report={"provider":"workspace","total":2,"validated":1,"requests":1,"reasons":[{"code":"workspace_engine","count":1}]})
    def test_resume_only_missing_scene_and_never_publish(self):
        self.check_successful_resume(False)

    def test_automatic_preview_resume_only_missing_scene_and_never_publish(self):
        self.check_successful_resume(True)

    def check_successful_resume(self,automatic):
        if automatic:
            report=dict(a.history()[0]["annotation_report"],reasons=[{"code":"workspace_response_missing","count":1}])
            a.update(self.ident,annotation_report=report,resume_after=100)
        r=a.reserve_resume(self.ident,automatic=automatic,now=100 if automatic else None)
        self.assertEqual(self.queue.return_value.enqueue.call_args.args,("app.autopilot.execute",self.ident,r["resume_job"]))
        with self.assertRaises(ValueError): a.reserve_resume(self.ident)
        result=dict(self.second,annotation_provider="workspace")
        result.pop("annotation_error_code")
        with patch.object(a,"write_script") as script,patch("app.providers.llm.WorkspaceAI.annotate",return_value=result) as annotate,patch.object(a,"Postiz") as postiz,patch("app.providers.tts.make_audio",return_value=("audio",[])),patch.object(a,"fit_narration_audio",side_effect=lambda entries,target,short,cache:(entries,{"target_seconds":target})),patch("app.providers.image.make_image",return_value="image"),patch("app.providers.video.VideoProvider") as video,patch.object(a,"probe",return_value={"format":{"duration":60}}),patch.object(a,"validate",return_value={"fps":30}),patch("app.editorial.metadata",return_value={"title":"Le chat et la lune","description":"Une nuit mystérieuse.","tags":["conte","nuit","récit","magie","lune"],"source":"workspace"}),patch("app.editorial.thumbnail"),patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
            # An old job may arrive late: it must not claim this reservation.
            a.execute(self.ident)
            self.assertEqual(a.history()[0]["state"],"queued")
            video.return_value.render.return_value=Path("video.mp4")
            a.execute(self.ident,r["resume_job"])
            a.execute(self.ident,r["resume_job"])
            script.assert_not_called();postiz.assert_not_called()
            annotate.assert_called_once_with(self.second["text"])
            video.return_value.render.assert_called_once()
            self.assertEqual(video.return_value.render.call_args.args[0]["title"],"Le chat et la lune")
            self.assertTrue(all(a.NO_IMAGE_TEXT in entry[0]["visual_prompt"] for entry in video.return_value.render.call_args.args[1]))
        saved=a.history()[0]
        self.assertEqual(saved["state"],"validated")
        self.assertEqual(saved["annotation_report"]["validated"],2)
        self.assertEqual(db.get(self.p["id"])["scenes"][0]["emotion"],self.first["emotion"])
    def test_engine_still_down_preserves_success_and_allows_later_resume(self):
        from app.providers.llm import GoogleAIError
        r=a.reserve_resume(self.ident)
        with patch("app.providers.llm.WorkspaceAI.annotate",side_effect=GoogleAIError("workspace_engine")),patch("app.providers.tts.make_audio") as audio,patch.object(a,"Postiz") as postiz,patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
            a.execute(self.ident,r["resume_job"])
            audio.assert_not_called();postiz.assert_not_called()
        self.assertEqual(a.history()[0]["state"],"review")
        self.assertEqual(db.get(self.p["id"])["scenes"][0],self.first)
        self.assertNotEqual(a.reserve_resume(self.ident)["resume_job"],r["resume_job"])
    def test_dismissed_incident_can_be_explicitly_resumed(self):
        a.update(self.ident,state="dismissed")
        self.assertEqual(a.reserve_resume(self.ident)["state"],"queued")

    def test_checkpoint_survives_interruption(self):
        from app.providers.llm import GoogleAIError
        r=a.reserve_resume(self.ident)
        def interruption(text,lang,progress,existing=None,checkpoint=None):
            scene=dict(self.second,annotation_provider="workspace",annotation_attempts=1)
            scene.pop("annotation_error_code")
            checkpoint(1,scene)
            raise RuntimeError("interrupted")
        with patch("app.providers.llm.scenes",side_effect=interruption),patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
            a.execute(self.ident,r["resume_job"])
        self.assertEqual(a.history()[0]["annotation_report"]["validated"],2)
        self.assertEqual(db.get(self.p["id"])["scenes"][1]["annotation_provider"],"workspace")
        self.assertEqual(a.reserve_resume(self.ident)["state"],"queued")

    def test_deferred_recovery_requires_unchanged_active_nonpreview_and_transient_code(self):
        s=dict(self.s,enabled=True)
        a.save(a.Settings.model_validate(s))
        report=dict(a.history()[0]["annotation_report"],reasons=[{"code":"workspace_engine_timeout","count":1}])
        a.update(self.ident,preview=False,settings=s,annotation_report=report,resume_after=100)
        with self.assertRaises(ValueError): a.reserve_resume(self.ident,automatic=True,now=99)
        for code in ("workspace_access","workspace_selector","workspace_engine","workspace_busy","workspace_transport"):
            a.update(self.ident,annotation_report=dict(report,reasons=[{"code":code,"count":1}]))
            with self.assertRaises(ValueError): a.reserve_resume(self.ident,automatic=True,now=100)
        a.update(self.ident,annotation_report=report)
        a.save(a.Settings.model_validate(dict(s,enabled=False)))
        with self.assertRaises(ValueError): a.reserve_resume(self.ident,automatic=True,now=100)
        a.save(a.Settings.model_validate(s))
        with patch.dict(a.os.environ,{"WORKSPACE_AUTO_RESUME_ATTEMPTS":"2"}):
            self.assertTrue(a.reserve_resume(self.ident,automatic=True,now=100)["resume_automatic"])
        self.assertEqual(a.history()[0]["auto_resumes"],1)

    def test_scheduler_stops_shared_engine_on_access_or_selector_block(self):
        for code in ("workspace_access","workspace_selector"):
            a.update(self.ident,annotation_report=dict(a.history()[0]["annotation_report"],reasons=[{"code":code,"count":1}]))
            with patch.object(a,"reconcile"),patch.object(a,"reserve") as reserve,patch.object(a,"reserve_resume") as resume:
                a.tick()
                reserve.assert_not_called();resume.assert_not_called()

    def test_preview_automatic_recovery_is_delayed_and_bounded(self):
        from app.providers.llm import GoogleAIError
        with patch.dict(a.os.environ,{"WORKSPACE_AUTO_RESUME_ATTEMPTS":"1","WORKSPACE_AUTO_RESUME_MINUTES":"15"}):
            r=a.reserve_resume(self.ident)
            with patch("app.providers.llm.WorkspaceAI.annotate",side_effect=GoogleAIError("workspace_response_missing")),patch.object(a,"Postiz") as postiz,patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
                a.execute(self.ident,r["resume_job"])
                saved=a.history()[0]
                self.assertEqual(saved["state"],"review")
                self.assertEqual(saved["annotation_report"]["validated"],1)
                self.assertTrue(saved["resume_local_only"])
                due=saved["resume_after"]
                self.assertGreater(due,a.time.time()+890)
                with patch.object(a,"reconcile"):
                    a.tick(dt.datetime.fromtimestamp(due-1,a.UTC))
                    self.assertEqual(a.history()[0]["state"],"review")
                    a.tick(dt.datetime.fromtimestamp(due+1,a.UTC))
                    queued=a.history()[0]
                    self.assertEqual(queued["state"],"queued")
                    self.assertEqual(queued["auto_resumes"],1)
                    self.assertTrue(queued["resume_local_only"])
                    a.execute(self.ident,queued["resume_job"])
                    exhausted=a.history()[0]
                    self.assertEqual(exhausted["state"],"review")
                    self.assertIsNone(exhausted["resume_after"])
                    self.assertTrue(exhausted["recovery_exhausted"])
                    a.tick(dt.datetime.fromtimestamp(due+3600,a.UTC))
                    self.assertEqual(a.history()[0]["state"],"review")
                postiz.assert_not_called()
            self.assertEqual(db.get(self.p["id"])["scenes"][0],self.first)

    def test_manual_scheduled_recovery_never_reacquires_publication(self):
        s=dict(self.s,enabled=False,publication="automatic")
        a.update(self.ident,preview=False,settings=s)
        a.reserve_resume(self.ident)
        report=dict(a.history()[0]["annotation_report"],reasons=[{"code":"workspace_response_missing","count":1}])
        a.update(self.ident,state="review",annotation_report=report,resume_after=100)
        db.change(self.p["id"],lambda p:p.update(status="failed"))
        r=a.reserve_resume(self.ident,automatic=True,now=100)
        self.assertTrue(r["resume_local_only"])
        self.assertTrue(a.local_recovery(r))

    def test_manual_recovery_without_pausing_other_campaigns(self):
        a.save(a.Settings.model_validate(dict(self.s,enabled=True)))
        r=a.reserve_resume(self.ident)
        self.assertTrue(r["resume_local_only"])
        self.assertTrue(a.settings()["enabled"])
        with self.assertRaises(ValueError): a.reserve_resume(self.ident)

    def test_modified_manuscript_rejected_even_when_active(self):
        a.save(a.Settings.model_validate(dict(self.s,enabled=True)))
        db.change(self.p["id"],lambda p:p.update(text="Autre texte."))
        with self.assertRaisesRegex(ValueError,"modifiés"): a.reserve_resume(self.ident)

if __name__=="__main__": unittest.main()
