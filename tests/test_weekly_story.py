import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import autopilot as a, config
from app.providers.ambience import resolve

class WeeklyStoryTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        p=patch.object(config,"DATA",Path(tmp.name));p.start();self.addCleanup(p.stop)
        self.s=a.Settings(topic="Contes originaux",lookahead_days=7,frequency=2).model_dump()
        self.now=dt.datetime(2026,12,30,7,tzinfo=a.UTC)

    def test_week_and_dst(self):
        self.assertEqual(len(a.upcoming_slots(self.s,self.now)),14)
        self.assertEqual(len({x[0] for x in a.upcoming_slots(self.s,self.now)}),14)
        spring=dt.datetime(2027,3,26,6,tzinfo=a.UTC)
        slots=a.upcoming_slots(self.s,spring)
        self.assertEqual(slots[0][1].hour,8)
        self.assertEqual(slots[-2][1].hour,7)

    def test_story_fifo_no_duplicates(self):
        s=dict(self.s,source_mode="manual",topic="")
        text="Clara traverse le jardin silencieux. Elle découvre une petite lumière."
        first=a.add_story("default",a.StoryInput(subject="Sujet interne",text=text))
        second=a.add_story("default",a.StoryInput(subject="Deuxième sujet",text="La lune se reflète dans la rivière tranquille."))
        with patch.object(a.queueing,"queue"):
            r=a.reserve(s,"first",self.now)
            self.assertEqual(r["story_id"],first["id"])
            self.assertEqual(a.story_text(r["id"]),text)
            self.assertIsNone(a.reserve(s,"next",self.now))
            with self.assertRaises(ValueError): a.remove_story("default",first["id"])
            a.update(r["id"],state="validated")
            r2=a.reserve(s,"next",self.now)
            self.assertEqual(r2["story_id"],second["id"])
            a.update(r2["id"],state="validated")
            self.assertIsNone(a.reserve(s,"third",self.now))
            self.assertIsNone(a.reserve(s,"first",self.now))

    def test_tick_prepares_future_once(self):
        a.save(a.Settings.model_validate(dict(self.s,enabled=True)))
        with patch.object(a,"reconcile"),patch.object(a.queueing,"queue"):
            a.tick(self.now)
            r=a.history()[0]
            self.assertGreater(dt.datetime.fromisoformat(r["date"]),self.now)
            a.tick(self.now)
            self.assertEqual(len(a.history()),1)
            a.update(r["id"],state="validated")
            a.tick(self.now)
            self.assertEqual(len(a.history()),2)
            self.assertNotEqual(a.history()[0]["slot"],r["slot"])

    def test_cap_legacy(self):
        self.assertEqual(resolve({"ambience":"rain","ambience_volume":.5})[1],.12)
        self.assertEqual(resolve({"ambience":"rain","ambience_volume":.04})[1],.04)

    def test_raw_text_bypasses_writing(self):
        story="Clara traverse le jardin silencieux. Elle découvre une petite lumière."
        a.add_story("default",a.StoryInput(subject="Sujet interne",text=story))
        with patch.object(a.queueing,"queue"):
            r=a.reserve(self.s,"raw",self.now)
        with patch.object(a,"WorkspaceClient") as client, patch.object(a,"write_script") as writer, patch.object(a,"annotate_project",side_effect=lambda ident,p,s,**kw:p):
            client.return_value.ask.return_value="PASS"
            project=a.create_timed_project(r["id"],self.s,60)
            self.assertEqual(project["text"],story)
            writer.assert_not_called()
            self.assertNotIn("Sujet interne",project["text"])
