import datetime as dt
import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import autopilot as a, config
from app.postiz import Postiz, instance_options

class PostizInstances(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        data=patch.object(config,"DATA",Path(tmp.name));data.start();self.addCleanup(data.stop)
        env=patch.dict(os.environ,{
            "POSTIZ_API_URL":"http://postiz:5000/api/public/v1",
            "POSTIZ_API_KEY":"primary-example",
            "POSTIZ_SECONDARY_API_URL":"http://postiz-secondary:5000/api/public/v1",
            "POSTIZ_SECONDARY_API_KEY":"secondary-example",
        },clear=True)
        env.start();self.addCleanup(env.stop)

    def test_isolated_credentials_and_unknown_instance(self):
        self.assertEqual(Postiz().token,"primary-example")
        self.assertEqual(Postiz("secondary").token,"secondary-example")
        self.assertEqual(Postiz("secondary").base,"http://postiz-secondary:5000/api/public/v1")
        self.assertNotIn("secondary-example",str(instance_options()))
        with self.assertRaises(ValueError): Postiz("arbitrary")
        with patch.dict(os.environ,{"POSTIZ_SECONDARY_API_KEY":""}):
            with self.assertRaises(ValueError): Postiz("secondary")
        with patch.dict(os.environ,{"POSTIZ_SECONDARY_API_URL":"http://postiz:5000/api/public/v1"}):
            with self.assertRaises(ValueError): Postiz("secondary")

    def test_legacy_defaults_and_duplicate_per_instance(self):
        self.assertEqual(a.Settings.model_validate({"name":"Legacy"}).postiz_instance,"primary")
        primary=a.Settings(channel="same",publication="draft",approved=True)
        a.save(primary)
        other=a.create_campaign("Second")["id"]
        with self.assertRaises(ValueError): a.save(primary,other)
        secondary=primary.model_copy(update={"postiz_instance":"secondary"})
        a.save(secondary,other)
        self.assertEqual(a.settings()["postiz_instance"],"primary")
        self.assertEqual(a.settings(other)["postiz_instance"],"secondary")
        third=a.create_campaign("Third")["id"]
        with self.assertRaises(ValueError): a.save(secondary,third)

    def test_metrics_use_original_instance_not_current_campaign(self):
        now=dt.datetime.now(a.UTC)
        with patch.object(a.queueing,"queue"):
            first=a.reserve(a.Settings().model_dump(),"first",now)
            a.update(first["id"],state="scheduled",post_id="post-a")
            other=a.create_campaign("Second")["id"]
            second=a.reserve(a.Settings(postiz_instance="secondary").model_dump(),"second",now,campaign=other)
            a.update(second["id"],state="scheduled",post_id="post-b")
        with patch.object(a,"Postiz") as client:
            a.collect_metrics()
        pairs=[(call.args[0]) for call in client.call_args_list]
        self.assertCountEqual(pairs,["primary","secondary"])

    def test_format_history_does_not_cross_instances(self):
        s=a.Settings(format="derived",postiz_instance="secondary",channel="same").model_dump()
        legacy=dict(s);legacy.pop("postiz_instance")
        row={"state":"validated","kind":"long","settings":legacy,"project":"old"}
        self.assertEqual(a.format_for(s,[row]),("long",None))

if __name__=="__main__": unittest.main()
