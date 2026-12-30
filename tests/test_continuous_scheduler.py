"""One worker, two campaigns: isolate never-published failures, retain safety."""
import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import autopilot as a, config

class ContinuousScheduler(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        for obj,key,val in [(config,"DATA",Path(tmp.name))]:
            p=patch.object(obj,key,val); p.start(); self.addCleanup(p.stop)
        for obj,key in [(a.queueing,"queue"),(a,"reconcile")]:
            p=patch.object(obj,key);p.start();self.addCleanup(p.stop)
        p=patch.dict(a.os.environ,{"WORKSPACE_AUTO_RESUME_ATTEMPTS":"3","WORKSPACE_AUTO_RESUME_MINUTES":"15"})
        p.start();self.addCleanup(p.stop)
        self.now=dt.datetime(2026,12,30,8,tzinfo=a.UTC)
        self.s=a.Settings(name="A",topic="Conte",enabled=True,lookahead_days=7).model_dump()
        a.save(a.Settings.model_validate(self.s))
        self.other=a.create_campaign("B")["id"]
        a.save(a.Settings.model_validate(dict(self.s,name="B")),self.other)
        self.r=a.reserve(self.s,"old",self.now)
    def fail(self,code,**kw):
        a.update(self.r["id"],state="review",project="checkpoint",
                 annotation_report={"provider":"workspace","total":2,"validated":1,"reasons":[{"code":code,"count":1}]},**kw)
    def get(self):
        return next(r for r in a.history(1000) if r["id"]==self.r["id"])
    def test_bad_json_recovery_does_not_block_other_channel(self):
        self.fail("invalid_json")
        a.tick(self.now)
        self.assertGreater(self.get()["resume_after"],self.now.timestamp())
        self.assertEqual(a.history()[0]["campaign"],self.other)
        self.assertEqual(a.history()[0]["state"],"queued")
    def test_exhausted_run_isolated_not_replayed(self):
        self.fail("invalid_json",auto_resumes=3,recovery_exhausted=True)
        a.tick(self.now)
        self.assertTrue(self.get()["quarantined"])
        self.assertEqual(self.get()["state"],"review")
        self.assertEqual(self.get()["slot"],"old")
        self.assertEqual(len([r for r in a.history() if r["state"] in a.ACTIVE]),1)
    def test_ambiguous_publication_not_isolated(self):
        a.update(self.r["id"],state="uncertain")
        a.tick(self.now)
        self.assertFalse(self.get().get("quarantined"))
        self.assertEqual(a.history()[0]["campaign"],self.other)
    def test_real_shared_access_failure_blocks_new_requests(self):
        self.fail("workspace_auth")
        a.tick(self.now)
        self.assertEqual(len(a.history()),1)
    def test_active_run_not_interrupted(self):
        a.tick(self.now)
        self.assertEqual(len(a.history()),1)
        self.assertEqual(self.get()["state"],"queued")
if __name__=="__main__": unittest.main()
