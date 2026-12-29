import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from app import autopilot as a, config

class AutopilotTests(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.data=patch.object(config,"DATA",Path(self.tmp.name)); self.data.start()
        self.addCleanup(self.data.stop);self.addCleanup(self.tmp.cleanup)
        self.s=a.Settings(topic="Contes originaux",frequency=3).model_dump()

    def test_schedule_slots(self):
        now=dt.datetime(2026,12,29,12,tzinfo=a.UTC)
        slots=a.slots(self.s,now)
        self.assertEqual(len(slots),3)
        self.assertEqual(slots[0][1].hour,8)
        self.assertEqual(len(set(x[0] for x in slots)),3)

    def test_queue_and_duplicate(self):
        with patch.object(a.queueing,"queue") as q:
            now=dt.datetime.now(a.UTC)
            r=a.reserve(self.s,"slot",now)
            self.assertTrue(r)
            self.assertEqual(q.return_value.enqueue.call_args.args[0],"app.autopilot.execute")
            self.assertIsNone(a.reserve(self.s,"next",now))
            a.update(r["id"],state="validated")
            self.assertIsNone(a.reserve(self.s,"slot",now))
            self.assertTrue(a.reserve(self.s,"next",now))

    def test_uncertain_blocks(self):
        with patch.object(a.queueing,"queue"):
            r=a.reserve(self.s,"slot",dt.datetime.now(a.UTC))
            a.update(r["id"],state="uncertain")
            self.assertIsNone(a.reserve(self.s,"next",dt.datetime.now(a.UTC)))

    def test_formats(self):
        for fmt, expected in [("both",("short",None)),("derived",("derived","p"))]:
            s=dict(self.s,format=fmt)
            row={"state":"validated","kind":"long","settings":s,"project":"p"}
            self.assertEqual(a.format_for(s,[row]),expected)

    def test_preview_never_uploads(self):
        with patch.object(a.queueing,"queue"):
            r=a.reserve(dict(self.s,publication="automatic"),"test",dt.datetime.now(a.UTC),preview=True)
            self.assertEqual(r["settings"]["publication"],"local")

    def test_reject_incomplete_script(self):
        with patch.object(a,"WorkspaceClient") as c:
            c.return_value.ask.return_value="too short"
            with self.assertRaises(ValueError): a.write_script(self.s,60)

    def test_annotation_failure_persists_diagnostic_and_never_renders(self):
        from app import db
        from app.providers.llm import Rules
        first=dict(Rules().annotate("Un matin."),id=1,text="Un matin.",annotation_provider="workspace",annotation_attempts=1)
        second=dict(Rules().annotate("Il pleut."),id=2,text="Il pleut.",annotation_error_code="invalid_json",annotation_error="Réponse invalide",annotation_attempts=3)
        with patch.object(a.queueing,"queue"),patch.object(a,"write_script",return_value="Un matin.\n\nIl pleut."),patch("app.providers.llm.scenes",return_value=([first,second],["annotation partielle"])),patch("app.providers.llm.google_mode",return_value="workspace"),patch("app.providers.tts.make_audio") as audio,patch.object(a,"Postiz") as postiz,patch("app.autopilot.shutil.disk_usage",return_value=MagicMock(free=3*1024**3)):
            r=a.reserve(dict(self.s,publication="automatic"),"slot",dt.datetime.now(a.UTC))
            a.execute(r["id"])
            result=a.history()[0]
            self.assertEqual(result["state"],"review")
            self.assertEqual(result["annotation_report"]["validated"],1)
            self.assertEqual(result["annotation_report"]["requests"],4)
            self.assertIn("invalid_json",result["error"])
            p=db.get(result["project"])
            self.assertEqual(p["status"],"failed")
            self.assertEqual(p["scenes"],[first,second])
            self.assertEqual(p["warnings"],["annotation partielle"])
            audio.assert_not_called();postiz.assert_not_called()

    def test_complete_annotations_available_for_render(self):
        from app import db
        from app.providers.llm import Rules
        with patch.object(a.queueing,"queue"),patch("app.providers.llm.google_mode",return_value="workspace"):
            r=a.reserve(self.s,"slot",dt.datetime.now(a.UTC))
            p=db.create("Test","fr","Un matin.")
            scene=dict(Rules().annotate(p["text"]),id=1,text=p["text"],annotation_provider="workspace",annotation_attempts=1)
            with patch("app.providers.llm.scenes",return_value=([scene],[])):
                saved=a.annotate_project(r["id"],p,self.s)
            self.assertEqual(saved["status"],"running")
            self.assertEqual(saved["scenes"][0]["visual_style"],self.s["style"])
            self.assertTrue(saved["scenes"][0]["visual_prompt"].startswith(a.STYLES[self.s["style"]]))
            self.assertEqual(a.history()[0]["annotation_report"]["validated"],1)

if __name__=="__main__": unittest.main()
