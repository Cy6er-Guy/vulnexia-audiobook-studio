import datetime as dt
import json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch,MagicMock
from app import autopilot as a,config,editorial
from app.postiz import Postiz

class FactoryTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory()
        self.p=patch.object(config,"DATA",Path(self.temp.name));self.p.start()
        self.addCleanup(self.p.stop);self.addCleanup(self.temp.cleanup)
    def test_campaign_isolation(self):
        one=a.create_campaign("Deuxième")
        a.save(a.Settings(name="Deuxième",topic="Original",enabled=True),one["id"])
        self.assertFalse(a.settings()["enabled"])
        self.assertTrue(a.settings(one["id"])["enabled"])
        with patch.object(a.queueing,"queue"):
            now=dt.datetime.now(a.UTC)
            r=a.reserve(a.settings(),"same",now)
            a.update(r["id"],state="review")
            second=a.reserve(a.settings(one["id"]),"same",now,campaign=one["id"])
            self.assertTrue(second)
            self.assertEqual(len(a.history(campaign=one["id"])),1)
    def test_metrics_and_strategy(self):
        now=dt.datetime.now(a.UTC)
        rows=[{"kind":kind,"publication_date":(now-dt.timedelta(days=3)).isoformat(),"metrics":{"views":v}} for kind,v in [("long",300),("long",300),("short",30),("short",45)]]
        self.assertEqual(editorial.insight(rows,now)["recommendation"],"long")
        self.assertIsNone(editorial.insight([])["views"])
        self.assertEqual(editorial.extract_metrics([{"label":"Views","data":[{"total":"145"}]}]),{"views":145})
    def test_seo_fallback(self):
        with patch.object(editorial,"WorkspaceClient",side_effect=RuntimeError):
            data=editorial.metadata({"title":"Histoire","text":"Un conte."},a.Settings(topic="histoires originales").model_dump(),True)
        self.assertTrue(data["title"].endswith("#Shorts"));self.assertIn("conte",data["description"])
    def test_postiz_payload(self):
        client=object.__new__(Postiz);client.request=MagicMock(return_value=[{"postId":"p"}])
        client.publish(a.Settings(channel="id",publication="automatic").model_dump(),{"id":"video","path":"/v"},"Title","Description","date",tags=["conte"],thumbnail={"id":"image","path":"/i"})
        body=json.loads(client.request.call_args.args[1])
        self.assertEqual(body["posts"][0]["settings"]["thumbnail"]["id"],"image")
        self.assertEqual(body["posts"][0]["settings"]["tags"][0]["value"],"conte")
if __name__=="__main__":unittest.main()
