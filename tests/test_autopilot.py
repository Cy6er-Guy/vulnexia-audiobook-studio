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

if __name__=="__main__": unittest.main()
