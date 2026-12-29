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
        r=a.reserve_resume(self.ident)
        self.assertEqual(self.queue.return_value.enqueue.call_args.args,("app.autopilot.execute",self.ident,r["resume_job"]))
        with self.assertRaises(ValueError): a.reserve_resume(self.ident)
        result=dict(self.second,annotation_provider="workspace")
        result.pop("annotation_error_code")
        with patch.object(a,"write_script") as script,patch("app.providers.llm.WorkspaceAI.annotate",return_value=result) as annotate,patch.object(a,"Postiz") as postiz,patch("app.providers.tts.make_audio",return_value=("audio",[])),patch("app.providers.image.make_image",return_value="image"),patch("app.providers.video.VideoProvider") as video,patch.object(a,"probe",return_value={"format":{"duration":60}}),patch.object(a,"validate",return_value={"fps":30}),patch("app.editorial.metadata",return_value={"title":"Test"}),patch("app.editorial.thumbnail"),patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
            # An old job may arrive late: it must not claim this reservation.
            a.execute(self.ident)
            self.assertEqual(a.history()[0]["state"],"queued")
            video.return_value.render.return_value=Path("video.mp4")
            a.execute(self.ident,r["resume_job"])
            a.execute(self.ident,r["resume_job"])
            script.assert_not_called();postiz.assert_not_called()
            annotate.assert_called_once_with(self.second["text"])
            video.return_value.render.assert_called_once()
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
    def test_active_campaign_or_modified_manuscript_rejected(self):
        a.save(a.Settings.model_validate(dict(self.s,enabled=True)))
        with self.assertRaisesRegex(ValueError,"pause"): a.reserve_resume(self.ident)
        a.save(a.Settings.model_validate(self.s))
        db.change(self.p["id"],lambda p:p.update(text="Autre texte."))
        with self.assertRaisesRegex(ValueError,"modifiés"): a.reserve_resume(self.ident)

if __name__=="__main__": unittest.main()
