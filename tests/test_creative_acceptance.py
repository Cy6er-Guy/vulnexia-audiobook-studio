import os
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import wave
import array
import math
import json
from app import config
from scripts.creative_acceptance import render_samples

def fake_audio(scene,language,folder):
    folder.mkdir(parents=True,exist_ok=True)
    path=folder/(str(scene["id"])+".wav")
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,48000,0,"NONE","not compressed"))
        w.writeframes(array.array("h",(int(4000*math.sin(2*math.pi*220*i/48000)) for i in range(48000))).tobytes())
    return path,[dict(text=scene["text"],start=0,end=1)]

class AcceptanceTest(unittest.TestCase):
    def test_isolated_both_formats_real_video(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(config,"DATA",Path(tmp)/"untouched"), patch.dict(os.environ), patch("app.providers.tts.make_audio",side_effect=fake_audio):
            root=render_samples(Path(tmp)/"recipe","espeak","procedural")
            self.assertFalse((Path(tmp)/"untouched").exists())
            report=json.loads((root/"report.json").read_text())
            self.assertFalse(report["capacity_certified"])
            self.assertEqual([(x["validation"]["width"],x["validation"]["height"]) for x in report["results"]],[(1920,1080),(1080,1920)])
            self.assertTrue(all(x["validation"]["decode"]=="ok" for x in report["results"]))
