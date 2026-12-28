"""Local pipeline smoke test using FFmpeg's open-source flite speech fixture.
The Docker E2E separately exercises Piper/real queue over HTTP.
"""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from app.providers import tts
from app import config
from app.providers.common import run
from app.providers.llm import scenes
from app.providers.image import make_image
from app.providers.video import VideoProvider

class FliteFixture(tts.TTSProvider):
    def synthesize(self,text,language,speaker,emotion,output):
        src=output.with_suffix(".txt");src.write_text(text)
        try: run(["ffmpeg","-v","error","-y","-f","lavfi","-i",f"flite=textfile={src}:voice=slt",output])
        finally: src.unlink(missing_ok=True)

class Render(unittest.TestCase):
    def test_full_media(self):
        with tempfile.TemporaryDirectory() as d,patch.object(tts,"get_provider",return_value=FliteFixture()):
            folder=Path(d); ss,_=scenes("The lake was calm.\n\nI am nervous!\n\nShe smiled happily.")
            entries=[]
            for s in ss:
                s.update(ambience=["rain","suspense","fireplace"][s["id"]-1],ambience_volume=.25)
                a,c=tts.make_audio(s,"en",folder); im=make_image(s,folder)
                self.assertEqual(tts.make_audio(s,"en",folder)[0],a)
                entries.append((s,a,im,c))
            with patch.object(config,"DATA",folder):
                output=VideoProvider().render({"title":"Test"},entries,folder/"output")
            info=json.loads(run(["ffprobe","-v","error","-show_streams","-show_chapters","-of","json",output]).stdout)
            v=next(x for x in info["streams"] if x["codec_type"]=="video")
            a=next(x for x in info["streams"] if x["codec_type"]=="audio")
            self.assertEqual((v["width"],v["height"],v["r_frame_rate"]),(1920,1080,"30/1"))
            self.assertEqual(a["codec_name"],"aac")
            self.assertEqual(len(info["chapters"]),3)
            self.assertLess(abs(float(a["duration"])-float(v["duration"])),.1)
            self.assertIn("She smiled", (folder/"output/subtitles.srt").read_text())
            report=json.loads((folder/"output/metadata.json").read_text())["audio_mix"]
            self.assertTrue(report["ambience_mixed"]);self.assertEqual(len(report["scenes"]),3)
            self.assertTrue(all(-16<x["relative_db"]<-8 for x in report["scenes"]))
            print("Media OK:",v["width"],v["height"],v["r_frame_rate"],a["codec_name"],len(info["chapters"]),"chapters")
if __name__=="__main__": unittest.main()
