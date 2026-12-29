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

    def test_oversized_manuscript_rewritten_before_review(self):
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        steps=[]
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.side_effect=[story+" "+story,story,"PASS"]
            self.assertEqual(a.write_script(self.s,60,steps.append),story)
            self.assertEqual(c.return_value.ask.call_count,3)
            self.assertTrue(any(x["code"]=="manuscript_length" for x in steps))

    def test_persistent_length_failure_stops_before_review(self):
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*30)
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.return_value=story
            with self.assertRaisesRegex(ValueError,"Manuscrit hors budget"):
                a.write_script(self.s,60)
            self.assertEqual(c.return_value.ask.call_count,2)

    def test_calibrated_manuscript_can_exceed_preferred_word_count(self):
        first=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        second=" ".join(["Une fenêtre ouverte laissait entrer le vent."]*15)
        steps=[]
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.side_effect=[first,"PASS",second,"PASS"]
            self.assertEqual(a.write_script(self.s,60,steps.append,word_target=182),first+"\n\n"+second)
            self.assertEqual(c.return_value.ask.call_count,4)
            self.assertIn("Part 1/2",c.return_value.ask.call_args_list[0].args[0])
            self.assertIn("Part 2/2",c.return_value.ask.call_args_list[2].args[0])
            self.assertEqual(steps[-1]["words"],210)
            self.assertEqual(steps[-1]["word_target"],182)

    def test_calibrated_manuscript_keeps_hard_resource_limits(self):
        story=" ".join(["Une fenêtre ouverte laissait entrer le vent."]*55)
        steps=[]
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.return_value=story
            with self.assertRaisesRegex(ValueError,"Manuscrit hors budget"):
                a.write_script(self.s,60,steps.append,word_target=182)
            self.assertEqual(c.return_value.ask.call_count,2)
            self.assertEqual(steps[-1]["code"],"manuscript_length")
            self.assertEqual(steps[-1]["words"],385)
            self.assertGreater(steps[-1]["words"],steps[-1]["max_words"])

    def test_manuscript_retries_confirmed_engine_failure_then_reviews(self):
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        steps=[]
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep") as sleep, patch.dict(a.os.environ,{"WORKSPACE_ATTEMPTS":"3","WORKSPACE_MIN_INTERVAL":"5"}):
            c.return_value.ask.side_effect=[a.WorkspaceError("workspace_engine"),story,"**PASS**"]
            self.assertEqual(a.write_script(self.s,60,steps.append),story)
            self.assertEqual(c.return_value.ask.call_count,3)
            self.assertEqual(steps[1]["code"],"workspace_engine")
            self.assertEqual(steps[-1]["stage"],"complete")
            self.assertTrue(any(x.args[0]>=29 for x in sleep.call_args_list))
            self.assertTrue(any(4<=x.args[0]<=5 for x in sleep.call_args_list))

    def test_manuscript_review_failure_preserves_stage(self):
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        steps=[]
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"),patch.dict(a.os.environ,{"WORKSPACE_ATTEMPTS":"3","WORKSPACE_MIN_INTERVAL":"5"}):
            c.return_value.ask.side_effect=[story,a.WorkspaceError("workspace_engine"),a.WorkspaceError("workspace_engine")]
            with self.assertRaisesRegex(ValueError,"review 1/1 : workspace_engine"):
                a.write_script(self.s,60,steps.append)
            self.assertEqual(c.return_value.ask.call_count,3)
            self.assertEqual(steps[-1]["stage"],"review")

    def test_manuscript_does_not_retry_auth_busy_or_ambiguous_transport(self):
        for code in ("workspace_auth","workspace_busy","workspace_transport","workspace_config"):
            with self.subTest(code=code),patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"),patch.dict(a.os.environ,{"WORKSPACE_ATTEMPTS":"3"}):
                c.return_value.ask.side_effect=a.WorkspaceError(code)
                with self.assertRaisesRegex(ValueError,code): a.write_script(self.s,60)
                self.assertEqual(c.return_value.ask.call_count,1)

    def test_editorial_validation_stays_fail_closed(self):
        self.assertEqual(a.editorial_verdict(r"\[Highlight start\] PASS \[Highlight end\]"),"PASS")
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        for verdict in ("FAIL","PASS but needs revision","**FAIL**","PASS\nFAIL"):
            with self.subTest(verdict=verdict),patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
                c.return_value.ask.side_effect=[story,verdict]
                with self.assertRaisesRegex(ValueError,"Validation éditoriale"): a.write_script(self.s,60)

    def test_manuscript_rejects_assistant_commentary_before_review(self):
        story=" ".join(["Un château mystérieux abritait une ancienne horloge."]*15)
        contaminated=story+"\n\nSi vous souhaitez orienter la suite de l'histoire, précisez :\n* Ambiance désirée"
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.side_effect=[contaminated,contaminated]
            with self.assertRaisesRegex(ValueError,"Manuscrit non publiable"):
                a.write_script(self.s,60)
            self.assertEqual(c.return_value.ask.call_count,2)
        with patch.object(a,"WorkspaceClient") as c,patch.object(a.time,"sleep"):
            c.return_value.ask.side_effect=[contaminated,story,"PASS"]
            self.assertEqual(a.write_script(self.s,60),story)
            self.assertEqual(c.return_value.ask.call_count,3)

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

    def test_existing_local_preview_repair_is_fail_closed(self):
        from app import db
        from scripts import repair_autopilot_video as m
        with patch.object(a.queueing,"queue"):
            r=a.reserve(self.s,"repair",dt.datetime.now(a.UTC),preview=True)
            p=db.create("Test","fr","Un matin.")
            db.change(p["id"],lambda q:q.update(status="ready",rendered=True))
            folder=db.root(p["id"])/"output";folder.mkdir(exist_ok=True)
            source=folder/"video.mp4";source.write_bytes(b"old")
            a.update(r["id"],state="review",project=p["id"],artifact="video.mp4",
                     annotation_report={"total":1,"validated":1,"reasons":[]},
                     error="ValueError: Fréquence d'image non conforme")
            with patch.object(m,"probe_video_clock",return_value={"r_frame_rate":"25/1","avg_frame_rate":"25/1"}),patch.object(m,"normalize_video_clock",side_effect=lambda src,dst:dst.write_bytes(b"new")),patch.object(a,"validate",side_effect=ValueError("Durée hors tolérance")),patch.object(m,"metadata") as seo:
                with self.assertRaisesRegex(ValueError,"Durée"):
                    m.repair(r["id"])
                seo.assert_not_called()
            self.assertEqual(source.read_bytes(),b"old")
            self.assertEqual(a.history()[0]["state"],"review")
            with patch.object(m,"probe_video_clock",return_value={"r_frame_rate":"25/1","avg_frame_rate":"25/1"}),patch.object(m,"normalize_video_clock",side_effect=lambda src,dst:dst.write_bytes(b"new")),patch.object(a,"validate",return_value={"fps":30}),patch.object(m,"metadata",return_value={"title":"Test"}),patch.object(m,"thumbnail",side_effect=lambda video,dst,*args:dst.write_bytes(b"jpg")),patch.object(a,"Postiz") as postiz:
                m.repair(r["id"])
                postiz.assert_not_called()
            self.assertEqual(source.read_bytes(),b"new")
            self.assertEqual((folder/("video.before-fps-"+r["id"]+".mp4")).read_bytes(),b"old")
            self.assertEqual(a.history()[0]["state"],"validated")
            self.assertIsNone(a.history()[0].get("post_id"))

if __name__=="__main__": unittest.main()
