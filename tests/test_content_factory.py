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
        self.assertTrue(data["title"].endswith("#Shorts"))
        self.assertEqual(data["source"],"local")
        self.assertNotIn("histoires originales",data["title"])
        with self.assertRaises(ValueError): editorial.assert_publishable_metadata(data)

    def test_workspace_labeled_seo(self):
        reply="**title:** La papeterie des étoiles\n**description:** Clara découvre un carnet mystérieux.\n**tags:** conte, nuit, carnet, magie, sommeil"
        with patch.object(editorial,"WorkspaceClient") as c:
            c.return_value.ask.return_value=reply
            data=editorial.metadata({"title":"# THÈME ÉDITORIAL","text":"Clara découvre un carnet mystérieux."},a.Settings(topic="brief").model_dump(),False)
            self.assertEqual(data["source"],"workspace")
            self.assertEqual(data["title"],"La papeterie des étoiles")
            self.assertEqual(data["description"],"Clara découvre un carnet mystérieux.")
            editorial.assert_publishable_metadata(data)
            self.assertNotIn("THÈME",data["title"])

    def test_contaminated_narration(self):
        story="Clara entre.\n\nSi vous souhaitez orienter la suite de l'histoire, précisez:\n\n* **Ambiance désirée**"
        self.assertIn("assistant_commentary",editorial.narration_issues(story))
        with patch.object(editorial,"WorkspaceClient") as c:
            with self.assertRaisesRegex(ValueError,"Manuscrit non publiable"):
                editorial.metadata({"title":"Test","text":story},a.Settings(topic="brief").model_dump(),False)
            c.assert_not_called()
        self.assertEqual(editorial.narration_issues("— Si vous souhaitez entrer, dit Clara, la porte est ouverte."),[])
        for text in ("If you share the next passage, I can continue.","إذا أردت متابعة القصة، أخبرني."):
            self.assertIn("assistant_commentary",editorial.narration_issues(text))

    def test_legacy_broken_seo_and_duplicate_paragraph(self):
        broken={"title":"# THÈME ÉDITORIAL : LES NUITS LUMINEUSES\n\n## Concept","description":"Une histoire.","tags":["conte","nuit","récit","magie","château"],"source":"workspace"}
        with self.assertRaises(ValueError): editorial.assert_publishable_metadata(broken)
        paragraph="Clara ferme le carnet et regarde la lampe par la fenêtre."
        self.assertIn("repeated_paragraph",editorial.narration_issues(paragraph+"\n\n"+paragraph))

    def test_observed_sharing_followup_is_rejected(self):
        text="Sharing **who commissioned the portrait** or **what clue lies inside the mirror** would let me write a follow-up scene that matches your mystery."
        self.assertIn("assistant_commentary",editorial.narration_issues(text))
        self.assertIn("markup_or_links",editorial.narration_issues(text))
        self.assertIn("assistant_commentary",editorial.narration_issues(text.replace("**","")))
        self.assertIn("markup_or_links",editorial.narration_issues("Clara ouvre **le carnet**."))
        seo={"title":"Le portrait","description":"Une histoire.\n\n"+text,
             "tags":["conte","nuit","récit","magie","château"],"source":"workspace"}
        with self.assertRaises(ValueError): editorial.assert_publishable_metadata(seo)
        self.assertEqual(editorial.narration_issues("Sharing the bread, Clara smiled."),[])
        del seo["source"]
        with self.assertRaisesRegex(ValueError,"SEO Workspace"): editorial.assert_publishable_metadata(seo)
        
    def test_seo_trailing_reply_is_not_accepted(self):
        reply="title: Le carnet\ndescription: Une histoire.\ntags: conte, nuit, carnet, magie, sommeil\nIf you want, I can continue."
        with patch.object(editorial,"WorkspaceClient") as c:
            c.return_value.ask.return_value=reply
            data=editorial.metadata({"title":"Test","text":"Une histoire."},a.Settings().model_dump(),False)
        self.assertEqual(data["source"],"local")
    def test_private_brief_is_not_used_as_public_title(self):
        brief="# THÈME ÉDITORIAL : une anthologie de récits originaux doux et contemplatifs"
        seo={"title":"Une anthologie de récits originaux doux et contemplatifs",
             "description":"Un récit original.","tags":["conte","nuit","récit","magie","château"],"source":"workspace"}
        with self.assertRaisesRegex(ValueError,"thème éditorial"):
            editorial.assert_seo_isolated(seo,brief)
        seo["title"]="Les Nuits Lumineuses — Conte du soir"
        with self.assertRaisesRegex(ValueError,"en-tête"):
            editorial.assert_seo_isolated(seo,"# THÈME ÉDITORIAL : LES NUITS LUMINEUSES\n\n"+brief)
        seo["title"]="Le secret de la lanterne"
        editorial.assert_seo_isolated(seo,brief)
        with self.assertRaises(ValueError):
            editorial.assert_no_brief_copy("A scene, une anthologie de récits originaux doux et contemplatifs",brief)
        with patch.object(editorial,"WorkspaceClient") as c:
            c.return_value.ask.return_value="title: Le secret de la lanterne\ndescription: Une enfant trouve une lanterne mystérieuse.\ntags: conte, nuit, récit, magie, lanterne"
            data=editorial.metadata({"title":brief,"text":"Une enfant trouve une lanterne mystérieuse."},a.Settings(topic=brief).model_dump(),False)
            self.assertEqual(data["title"],"Le secret de la lanterne")
            self.assertNotIn(brief,c.return_value.ask.call_args.args[0])
            self.assertNotIn("THÈME ÉDITORIAL",c.return_value.ask.call_args.args[0])

    def test_fallback_does_not_use_channel_or_brief(self):
        with patch.object(editorial,"WorkspaceClient",side_effect=RuntimeError):
            data=editorial.metadata({"title":"Internal brief","text":"Une histoire."},a.Settings(name="Les Nuits Lumineuses",topic="Thème secret").model_dump(),False)
        self.assertEqual(data["title"],"Récit original")
        self.assertEqual(data["source"],"local")

    def test_metadata_rejects_production_markers_in_all_fields(self):
        clean={"title":"Le jardin secret","description":"Une histoire nocturne.","tags":["conte","nuit","récit","magie","jardin"],"source":"workspace"}
        for field,value in (("title","Conte généré par I.A."),("description","Original story, AI-assisted narration."),("description","قصة بمساعدة الذكاء الاصطناعي"),("tags",["conte","nuit","récit","magie","AIgenerated"]),("tags",["conte","nuit","récit","magie","IA"])):
            with self.subTest(field=field,value=value),self.assertRaises(editorial.ProductionMentionError):
                editorial.assert_publishable_metadata(dict(clean,**{field:value}))
        editorial.assert_publishable_metadata(clean)
        # Ordinary French verbs such as « j'ai » must not be detected as AI.
        editorial.assert_publishable_metadata(dict(clean,description="J’ai trouvé le chemin, mais je n'ai rien vu."))

    def test_metadata_retry_and_block(self):
        bad="title: Le jardin\ndescription: Une histoire assistée par IA.\ntags: conte, nuit, jardin, magie, sommeil"
        good="title: Le jardin\ndescription: Une promenade nocturne.\ntags: conte, nuit, jardin, magie, sommeil"
        with patch.object(editorial,"WorkspaceClient") as c,patch.object(editorial.time,"sleep"):
            c.return_value.ask.side_effect=[bad,good]
            result=editorial.metadata({"text":"Clara ouvre la porte."},a.Settings().model_dump(),False)
            self.assertEqual(result["description"],"Une promenade nocturne.")
            c.return_value.ask.side_effect=[bad,bad]
            result=editorial.metadata({"text":"Clara ouvre la porte."},a.Settings().model_dump(),False)
            self.assertEqual(result["source"],"local")
            self.assertEqual(result["description"],"Récit original.")

    def test_legacy_footer_only_and_postiz_guard(self):
        for footer in editorial.LEGACY_SEO_SUFFIX.values():
            old={"description":"Une histoire.\n\n"+footer}
            self.assertEqual(editorial.clean_legacy_seo(old)["description"],"Une histoire.")
            self.assertTrue(old["description"].endswith(footer))
        client=object.__new__(Postiz);client.request=MagicMock()
        with self.assertRaises(editorial.ProductionMentionError):
            client.publish(a.Settings().model_dump(),{},"Conte IA","Description","date")
        client.request.assert_not_called()

    def test_postiz_payload(self):
        client=object.__new__(Postiz);client.request=MagicMock(return_value=[{"postId":"p"}])
        client.publish(a.Settings(channel="id",publication="automatic").model_dump(),{"id":"video","path":"/v"},"Title","Description","date",tags=["conte"],thumbnail={"id":"image","path":"/i"})
        body=json.loads(client.request.call_args.args[1])
        self.assertEqual(body["posts"][0]["settings"]["thumbnail"]["id"],"image")
        self.assertTrue(body["posts"][0]["settings"]["made_with_ai"])
        self.assertEqual(body["posts"][0]["settings"]["tags"][0]["value"],"conte")
if __name__=="__main__":unittest.main()
