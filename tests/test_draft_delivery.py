"""Private draft promotion from an already approved local rendition."""
import datetime as dt
import json
import tempfile
import sys
from types import ModuleType
import unittest
from pathlib import Path
from unittest.mock import patch, MagicMock
from app import autopilot as a, db, config

class DraftDelivery(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        data=patch.object(config,"DATA",Path(self.temp.name));data.start();self.addCleanup(data.stop)
        self.s=a.Settings(topic="Test original",long_seconds=60,publication="draft",visibility="private",channel="yt",approved=True)
        self.postiz=patch.object(a,"Postiz");self.client=self.postiz.start();self.addCleanup(self.postiz.stop)
        a.save(self.s)
        self.client.return_value.integrations.return_value=[{"id":"yt","identifier":"youtube"}]
        self.client.return_value.upload.side_effect=[{"id":"v","path":"/v"},{"id":"t","path":"/t"}]
        self.client.return_value.publish.return_value="draft-id"
        q=patch.object(a.queueing,"queue");self.q=q.start();self.addCleanup(q.stop)
        r=a.reserve(self.s.model_dump(),"local-test",dt.datetime.now(a.UTC),preview=True)
        self.ident=r["id"]
        p=db.create("Test","fr","Une histoire.")
        db.change(p["id"],lambda p:p.update(status="ready",rendered=True,scenes=[{"annotation_provider":"workspace"}]))
        folder=db.root(p["id"])/"output";folder.mkdir()
        (folder/"video.mp4").write_bytes(b"mp4")
        (folder/"thumb.jpg").write_bytes(b"jpg")
        a.update(self.ident,state="validated",project=p["id"],artifact="video.mp4",thumbnail="thumb.jpg",
                 report={"fps":30},seo={"title":"Test","description":"Une histoire","tags":["conte","nuit","récit","magie","château"],"source":"workspace"},
                 annotation_report={"total":1,"validated":1,"reasons":[]})
        validate=patch.object(a,"validate",return_value={"fps":30});self.validate=validate.start();self.addCleanup(validate.stop)
    def row(self): return a.history()[0]

    def test_existing_preview_goes_to_private_draft_exactly_once(self):
        r=a.reserve_draft(self.ident)
        token=r["delivery_job"]
        self.assertNotEqual(token,self.ident)
        self.assertEqual(self.q.return_value.enqueue.call_args.args,("app.autopilot.execute_draft",self.ident,token))
        with self.assertRaises(ValueError): a.reserve_draft(self.ident)
        with patch.object(a,"write_script") as script:
            a.execute_draft(self.ident,token)
            a.execute_draft(self.ident,token)
            script.assert_not_called()
        self.assertEqual(self.row()["state"],"draft")
        self.assertEqual(self.row()["post_id"],"draft-id")
        self.assertEqual(self.client.return_value.upload.call_count,2)
        publish=self.client.return_value.publish
        publish.assert_called_once()
        self.assertEqual(publish.call_args.args[0]["publication"],"draft")
        self.assertEqual(publish.call_args.args[0]["visibility"],"private")
        self.validate.assert_called_once()
        with self.assertRaises(ValueError): a.reserve_draft(self.ident)

    def test_legacy_footer_removed_without_rerender(self):
        from app.editorial import LEGACY_SEO_SUFFIX
        seo=dict(self.row()["seo"])
        seo["description"]+="\n\n"+LEGACY_SEO_SUFFIX["fr"]
        a.update(self.ident,seo=seo)
        r=a.reserve_draft(self.ident)
        self.assertEqual(r["seo"]["description"],"Une histoire")
        a.execute_draft(self.ident,r["delivery_job"])
        self.assertEqual(self.row()["state"],"draft")
        self.assertEqual(self.client.return_value.publish.call_args.args[3],"Une histoire")

    def test_existing_contaminated_manuscript_cannot_be_promoted(self):
        db.change(self.row()["project"],lambda p:p.update(text="Une histoire.\n\nSi vous souhaitez orienter la suite, précisez :"))
        with self.assertRaisesRegex(ValueError,"Manuscrit non publiable"):
            a.reserve_draft(self.ident)
        self.client.return_value.upload.assert_not_called()

    def test_fallback_seo_cannot_be_promoted(self):
        a.update(self.ident,seo=dict(self.row()["seo"],source="local"))
        with self.assertRaisesRegex(ValueError,"SEO Workspace"):
            a.reserve_draft(self.ident)
        self.client.return_value.upload.assert_not_called()

    def test_legacy_seo_without_provenance_cannot_be_promoted(self):
        seo=dict(self.row()["seo"]);del seo["source"]
        a.update(self.ident,seo=seo)
        with self.assertRaisesRegex(ValueError,"SEO Workspace"):
            a.reserve_draft(self.ident)
        self.client.return_value.upload.assert_not_called()

    def test_public_or_enabled_campaign_rejected(self):
        for config_change in ({"visibility":"public"},{"enabled":True},{"publication":"local"}):
            a.save(a.Settings.model_validate(dict(self.s.model_dump(),**config_change)))
            with self.assertRaises(ValueError): a.reserve_draft(self.ident)
        self.client.return_value.publish.assert_not_called()

    def test_uncertain_post_never_replayed(self):
        r=a.reserve_draft(self.ident)
        self.client.return_value.publish.side_effect=TimeoutError()
        a.execute_draft(self.ident,r["delivery_job"])
        self.assertEqual(self.row()["state"],"uncertain")
        self.assertFalse(self.row()["delivery_retryable"])
        a.execute_draft(self.ident,r["delivery_job"])
        with self.assertRaises(ValueError): a.reserve_draft(self.ident)
        self.client.return_value.publish.assert_called_once()

    def test_pre_post_validation_failure_can_be_retried_explicitly(self):
        r=a.reserve_draft(self.ident)
        self.validate.side_effect=ValueError("Invalid media")
        a.execute_draft(self.ident,r["delivery_job"])
        self.assertEqual(self.row()["state"],"review")
        self.assertTrue(self.row()["delivery_retryable"])
        self.client.return_value.upload.assert_not_called()
        self.client.return_value.publish.assert_not_called()
        self.validate.side_effect=None
        again=a.reserve_draft(self.ident)
        self.assertNotEqual(r["delivery_job"],again["delivery_job"])
        a.execute_draft(self.ident,again["delivery_job"])
        self.assertEqual(self.row()["state"],"draft")

    def test_configuration_change_stops_before_upload(self):
        r=a.reserve_draft(self.ident)
        a.save(a.Settings.model_validate(dict(self.s.model_dump(),channel="other")))
        a.execute_draft(self.ident,r["delivery_job"])
        self.assertEqual(self.row()["state"],"review")
        self.client.return_value.upload.assert_not_called()
        self.client.return_value.publish.assert_not_called()

    def test_postiz_wire_payload_is_draft_not_schedule(self):
        from app.postiz import Postiz
        c=object.__new__(Postiz);c.request=MagicMock(return_value=[{"postId":"draft-id"}])
        c.publish(self.s.model_dump(),{"id":"video","path":"/v"},"Title","Description","date",
                  tags=["conte"],thumbnail={"id":"cover","path":"/cover"})
        body=json.loads(c.request.call_args.args[1])
        self.assertEqual(body["type"],"draft")
        self.assertEqual(body["posts"][0]["settings"]["type"],"private")
        self.assertEqual(body["posts"][0]["integration"]["id"],"yt")

    def test_interrupted_delivery_reconciles_using_new_job(self):
        r=a.reserve_draft(self.ident)
        job=ModuleType("rq.job");job.Job=MagicMock()
        exceptions=ModuleType("rq.exceptions");exceptions.NoSuchJobError=type("NoSuchJobError",(Exception,),{})
        job.Job.fetch.return_value.get_status.return_value="failed"
        with patch.dict(sys.modules,{"rq":ModuleType("rq"),"rq.job":job,"rq.exceptions":exceptions}):
            a.reconcile()
        job.Job.fetch.assert_called_once_with(r["delivery_job"],connection=self.q.return_value.connection)
        self.assertEqual(self.row()["state"],"review")
        self.assertTrue(self.row()["delivery_retryable"])

    def test_upload_multipart_disables_adjustment(self):
        from app.postiz import Postiz
        c=object.__new__(Postiz);c.base="http://postiz:5000/api/public/v1";c.token="test"
        c.opener=MagicMock()
        def open_request(req, timeout):
            data=b"".join(req.data)
            self.assertEqual(len(data),int(req.get_header("Content-length")))
            self.assertIn(b'name="adjust"\r\n\r\nfalse',data)
            self.assertIn(b"video-data",data)
            response=MagicMock()
            response.__enter__.return_value.read.return_value=b'{"id":"v","path":"/v"}'
            return response
        c.opener.open.side_effect=open_request
        video=Path(self.temp.name)/"video.mp4";video.write_bytes(b"video-data")
        self.assertEqual(c.upload(video),{"id":"v","path":"/v"})

if __name__=="__main__": unittest.main()
