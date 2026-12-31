import datetime as dt
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import autopilot as a, config, db, publication as p, editorial

class CleanupTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory();self.addCleanup(tmp.cleanup)
        for obj,key,value in [(config,"DATA",Path(tmp.name))]:
            m=patch.object(obj,key,value);m.start();self.addCleanup(m.stop)
        m=patch.object(a.queueing,"queue");m.start();self.addCleanup(m.stop)
        m=patch.dict(p.os.environ,{"YOUTUBE_DATA_API_KEY":"test","PUBLISHED_VIDEO_CLEANUP":"1"});m.start();self.addCleanup(m.stop)
        self.now=dt.datetime(2027,1,1,12,tzinfo=a.UTC)
        self.when=self.now-dt.timedelta(days=2)
        self.s=a.Settings(channel="channel",visibility="public",publication="automatic",approved=True).model_dump()
        self.r=a.reserve(self.s,"slot",self.when)
        self.project=db.create("Test","fr","Une histoire.")
        db.change(self.project["id"],lambda x:x.update(status="ready",rendered=True))
        self.folder=db.root(self.project["id"])/"output";self.folder.mkdir()
        (self.folder/"video.mp4").write_bytes(b"video")
        (self.folder/("a"*24+".mp4")).write_bytes(b"clip")
        (self.folder/"video.before-fps-backup.mp4").write_bytes(b"backup")
        (self.folder/"subtitles.srt").write_text("subtitles")
        self.r=a.update(self.r["id"],state="scheduled",project=self.project["id"],artifact="video.mp4",publication_date=self.when.isoformat(),post_id="post",seo={"title":"Test"},media_manifest=p.snapshot(self.project["id"],"video.mp4"))
        self.post={"id":"post","state":"PUBLISHED","releaseURL":"https://www.youtube.com/watch?v=abcdefghijk","publishDate":self.when.isoformat(),"integration":{"id":"channel","providerIdentifier":"youtube"}}
        self.video={"id":"abcdefghijk","status":{"uploadStatus":"processed","privacyStatus":"public"},"snippet":{"title":"Test"}}
        postiz=patch.object(p,"Postiz");self.postiz=postiz.start();self.addCleanup(postiz.stop)
        self.postiz.return_value.request.return_value={"posts":[self.post]}
        y=patch.object(p,"youtube_status",return_value=self.video);self.y=y.start();self.addCleanup(y.stop)
    def row(self): return a.history()[0]
    def test_double_confirmation_then_cleanup(self):
        p.check_publications(now=self.now)
        self.assertTrue((self.folder/"video.mp4").exists())
        self.assertEqual(self.row()["cleanup_status"],"waiting_retention")
        p.check_publications(now=self.now+dt.timedelta(minutes=16))
        self.assertFalse((self.folder/"video.mp4").exists())
        self.assertFalse((self.folder/("a"*24+".mp4")).exists())
        self.assertTrue((self.folder/"video.before-fps-backup.mp4").exists())
        self.assertTrue((self.folder/"subtitles.srt").exists())
        self.assertTrue(self.row()["local_media_removed"])
        self.assertEqual(self.row()["cleanup_bytes"],9)
        self.assertFalse(db.get(self.project["id"])["rendered"])
        self.assertEqual(self.row()["post_id"],"post")
    def test_postiz_queue_wrong_channel_or_error_never_deletes(self):
        for changes in ({"state":"QUEUE"},{"integration":{"id":"other","providerIdentifier":"youtube"}},{"error":"error"},{"releaseURL":"https://evil.example/watch?v=abcdefghijk"}):
            with self.subTest(changes=changes):
                self.postiz.return_value.request.return_value={"posts":[dict(self.post,**changes)]}
                self.assertIsNone(p.verify(self.r,"test",self.now))
        self.y.assert_not_called()
        self.assertTrue((self.folder/"video.mp4").exists())
    def test_unprocessed_wrong_visibility_title_or_missing_never_confirms(self):
        for video in (None,dict(self.video,status={"uploadStatus":"uploaded","privacyStatus":"public"}),dict(self.video,status={"uploadStatus":"processed","privacyStatus":"private"}),dict(self.video,snippet={"title":"Other"})):
            self.y.return_value=video
            self.assertIsNone(p.verify(self.r,"test",self.now))
    def test_missing_key_and_legacy_preserved(self):
        with patch.dict(p.os.environ,{"YOUTUBE_DATA_API_KEY":"","YOUTUBE_SECONDARY_DATA_API_KEY":""}):
            p.check_publications(now=self.now)
            self.assertEqual(self.row()["cleanup_status"],"api_key_required")
        a.update(self.r["id"],media_manifest=None)
        p.check_publications(now=self.now+dt.timedelta(minutes=16))
        self.assertEqual(self.row()["cleanup_status"],"legacy_preserved")
        self.assertTrue((self.folder/"video.mp4").exists())
    def test_changed_file_blocks_every_unlink(self):
        p.check_publications(now=self.now)
        (self.folder/"video.mp4").write_bytes(b"new video")
        p.check_publications(now=self.now+dt.timedelta(minutes=16))
        self.assertEqual(self.row()["cleanup_status"],"protected")
        self.assertTrue((self.folder/("a"*24+".mp4")).exists())
    def test_active_project_and_shared_source_protected(self):
        proof=p.verify(self.r,"test",self.now)
        db.change(self.project["id"],lambda x:x.update(status="queued"))
        self.assertFalse(p.reclaim(self.r,proof,self.now))
        db.change(self.project["id"],lambda x:x.update(status="ready"))
        other=a.reserve(self.s,"another",self.now)
        a.update(other["id"],state="review",parent=self.project["id"])
        self.assertFalse(p.reclaim(self.r,proof,self.now))
        self.assertTrue((self.folder/"video.mp4").exists())
    def test_failure_between_checks_resets_proof(self):
        p.check_publications(now=self.now)
        self.y.return_value=None
        p.check_publications(now=self.now+dt.timedelta(minutes=16))
        self.assertIsNone(self.row()["publication_proof"])
        self.y.return_value=self.video
        p.check_publications(now=self.now+dt.timedelta(minutes=32))
        self.assertTrue((self.folder/"video.mp4").exists())
    def test_secondary_routes_original_instance(self):
        self.r["settings"]["postiz_instance"]="secondary"
        self.assertIsNotNone(p.verify(self.r,"test",self.now))
        self.postiz.assert_called_with("secondary")
    def test_retention_and_disabled_cleanup(self):
        self.post["publishDate"]=(self.now-dt.timedelta(hours=1)).isoformat()
        p.check_publications(now=self.now)
        p.check_publications(now=self.now+dt.timedelta(minutes=16))
        self.assertTrue((self.folder/"video.mp4").exists())
        with patch.dict(p.os.environ,{"PUBLISHED_VIDEO_CLEANUP":"0"}):
            p.check_publications(now=self.now+dt.timedelta(days=2))
        self.assertTrue((self.folder/"video.mp4").exists())

class SEOTests(unittest.TestCase):
    def test_relevant_bounded_hashtags(self):
        tags=["mystère nocturne","viral","#mystère nocturne","château","histoire générée par IA","conte","nuit"]
        self.assertEqual(editorial.youtube_hashtags(tags),["#mystèrenocturne","#château","#conte"])
        self.assertEqual(editorial.youtube_description("Une histoire.",tags),"Une histoire.\n\n#mystèrenocturne #château #conte")
        self.assertEqual(editorial.youtube_description("x"*5000,tags),"x"*5000)
    def test_video_url_strict(self):
        for url in ["https://www.youtube.com/watch?v=abcdefghijk","https://youtu.be/abcdefghijk","https://www.youtube.com/shorts/abcdefghijk"]:
            self.assertEqual(p.youtube_id(url),"abcdefghijk")
        for url in ["http://youtube.com/watch?v=abcdefghijk","https://youtube.com.evil.example/watch?v=abcdefghijk","https://youtube.com/watch?v=abcdefghijk&v=zzzzzzzzzzz"]:
            self.assertIsNone(p.youtube_id(url))
if __name__=="__main__": unittest.main()
