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
from app.providers.video import VideoProvider, normalize_video_clock, frame_rate_exact, concat_manifest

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
            self.assertTrue(frame_rate_exact(v),v)
            self.assertEqual(v["avg_frame_rate"],"30/1")
            self.assertEqual(len(info["chapters"]),3)
            self.assertLess(abs(float(a["duration"])-float(v["duration"])),.1)
            self.assertIn("She smiled", (folder/"output/subtitles.srt").read_text())
            report=json.loads((folder/"output/metadata.json").read_text())["audio_mix"]
            self.assertTrue(report["ambience_mixed"]);self.assertEqual(len(report["scenes"]),3)
            self.assertTrue(all(-25<x["relative_db"]<=-18.4 for x in report["scenes"]))
            print("Media OK:",v["width"],v["height"],v["r_frame_rate"],a["codec_name"],len(info["chapters"]),"chapters")
    def test_explicit_concat_durations_do_not_accumulate_rounding(self):
        manifest=concat_manifest([(Path("test.mp4"),31)]*1000,30)
        from decimal import Decimal
        total=sum(Decimal(x.split()[1]) for x in manifest.splitlines() if x.startswith("duration "))
        self.assertAlmostEqual(float(total),31000/30,places=6)

    def test_repair_keeps_audio_and_chapters(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d); source=root/"original.mp4"; fixed=root/"fixed.mp4"
            meta=root/"chapters.txt"
            meta.write_text(";FFMETADATA1\n[CHAPTER]\nTIMEBASE=1/1000\nSTART=0\nEND=2000\ntitle=Test\n")
            run(["ffmpeg","-v","error","-y","-f","lavfi","-i","color=size=320x180:rate=25:duration=2",
                 "-f","lavfi","-i","sine=frequency=400:sample_rate=48000:duration=2","-i",meta,
                 "-map","0:v","-map","1:a","-map_chapters","2","-c:v","libx264","-c:a","aac","-threads","2",source])
            def info(p): return json.loads(run(["ffprobe","-v","error","-show_streams","-show_chapters","-of","json",p]).stdout)
            original=source.read_bytes()
            self.assertFalse(frame_rate_exact(info(source)["streams"][0]))
            normalize_video_clock(source,fixed)
            result=info(fixed)
            self.assertTrue(frame_rate_exact(result["streams"][0]))
            self.assertEqual(result["streams"][1]["codec_name"],"aac")
            self.assertEqual(result["chapters"][0]["tags"]["title"],"Test")
            self.assertEqual(source.read_bytes(),original)
            def audio(p):return run(["ffmpeg","-v","error","-i",p,"-map","0:a:0","-c:a","copy","-f","adts","-"]).stdout
            self.assertEqual(audio(source),audio(fixed))

if __name__=="__main__": unittest.main()
