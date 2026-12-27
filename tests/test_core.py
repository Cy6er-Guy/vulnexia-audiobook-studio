import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app import config, db
from app.imports import import_text
from app.providers.llm import scenes
from app.providers.tts import audio_key
from app.providers.image import image_key
from app.providers.video import timestamp

class Core(unittest.TestCase):
    def test_analysis(self):
        result,warnings=scenes("Il marche dans la forêt.\n\nIl tremble, nerveux.\n\nElle sourit, heureuse.")
        self.assertEqual([x["emotion"] for x in result],["neutre","nerveux","heureux"])
        self.assertFalse(warnings)
    def test_import(self):
        self.assertEqual(import_text("a.txt",b"Hello"),"Hello")
        import io,zipfile
        f=io.BytesIO()
        with zipfile.ZipFile(f,"w") as z:
            z.writestr("META-INF/container.xml",'<container><rootfiles><rootfile full-path="book.opf"/></rootfiles></container>')
            z.writestr("book.opf",'<package><manifest><item id="b" href="b.xhtml"/><item id="a" href="a.xhtml"/></manifest><spine><itemref idref="a"/><itemref idref="b"/></spine></package>')
            z.writestr("a.xhtml","<p>First</p>");z.writestr("b.xhtml","<p>Second</p>")
        self.assertLess(import_text("x.epub",f.getvalue()).index("First"),import_text("x.epub",f.getvalue()).index("Second"))
    def test_keys(self):
        s=scenes("Bonjour.")[0][0]; a=audio_key(s,"fr"); i=image_key(s)
        s["visual_prompt"]="Une ville"; self.assertEqual(a,audio_key(s,"fr")); self.assertNotEqual(i,image_key(s))
    def test_db(self):
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)):
            p=db.create("A","fr","hello");db.change(p["id"],lambda x:x.update(status="ready"))
            self.assertEqual(db.get(p["id"])["status"],"ready"); self.assertEqual(db.listing(0,1)["total"],1)
    def test_time(self): self.assertEqual(timestamp(3661.123,True),"01:01:01,123")

if __name__=="__main__": unittest.main()
