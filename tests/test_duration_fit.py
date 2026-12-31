"""Duration limits must preserve narration and keep captions aligned."""
import shutil
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch

from app import autopilot as a
from app.providers.tts import duration

class DurationFitTests(unittest.TestCase):
    def test_gross_mismatch_rejected_before_render(self):
        with patch("app.providers.tts.duration",return_value=118.9),patch.object(a,"ffmpeg") as ffmpeg:
            with self.assertRaisesRegex(ValueError,"Narration hors tolérance"):
                a.fit_narration_audio([({},Path("original.wav"),[])],60,False,Path("."))
            ffmpeg.assert_not_called()

    @unittest.skipUnless(shutil.which("ffmpeg") and shutil.which("ffprobe"),"FFmpeg required")
    def test_mild_fit_preserves_original_and_caption(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp); source=cache/"original.wav"
            with wave.open(str(source),"wb") as w:
                w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
                w.writeframes(b"\x00\x00"*(48000*17))
            before=source.read_bytes()
            fitted,report=a.fit_narration_audio([({},source,[{"start":0,"end":17,"text":"Test"}])],15,False,cache)
            self.assertEqual(source.read_bytes(),before)
            _,out,cues=fitted[0]
            self.assertNotEqual(source,out)
            self.assertAlmostEqual(duration(out),15,delta=.5)
            self.assertAlmostEqual(cues[0]["end"],duration(out),places=3)
            self.assertEqual(cues[0]["text"],"Test")
            self.assertGreater(report["tempo"],1)

    def test_validate_checks_real_duration_and_loudness(self):
        from unittest.mock import MagicMock
        info={"streams":[{"codec_type":"video","codec_name":"h264","width":1920,"height":1080,
                          "r_frame_rate":"30/1","avg_frame_rate":"30/1"},
                         {"codec_type":"audio","codec_name":"aac"}],"format":{"duration":"60"}}
        with patch.object(a,"probe",return_value=info),patch.object(a,"run",return_value=MagicMock(stderr=b'{"input_i":"-16"}')):
            self.assertEqual(a.validate(Path("test.mp4"),60,False)["duration"],60)

    def test_calibration_from_user_observation(self):
        self.assertEqual(a.calibrated_words(100,34.6,60),173)
        self.assertEqual(a.calibrated_words(200,118.9,60),101)


    @unittest.skipUnless(shutil.which("ffmpeg"),"FFmpeg required")
    def test_borderline_long_nine_scene_narration_reuses_audio(self):
        with tempfile.TemporaryDirectory() as tmp:
            cache=Path(tmp); entries=[]
            for i in range(9):
                source=cache/f"scene-{i}.wav"
                seconds=91.247/9
                with wave.open(str(source),"wb") as w:
                    w.setnchannels(1);w.setsampwidth(2);w.setframerate(48000)
                    w.writeframes(b"\x00\x00"*round(seconds*48000))
                entries.append(({"id":i},source,[{"start":0,"end":duration(source),"text":"Test"}]))
            fitted,report=a.fit_narration_audio(entries,60,False,cache)
            self.assertEqual(report["status"],"accepted")
            self.assertEqual(report["tempo"],1.25)
            self.assertAlmostEqual(report["raw_seconds"],91.247,places=2)
            self.assertGreater(report["planned_seconds"],70)
            self.assertLess(report["planned_seconds"],75)
            for original,result in zip(entries,fitted):
                self.assertNotEqual(original[1],result[1])
                self.assertAlmostEqual(result[2][0]["end"],duration(result[1]),places=3)
                self.assertEqual(original[2][0]["text"],result[2][0]["text"])
            self.assertEqual(a.duration_bounds(60,False),(45,75))

    def test_extended_tempo_does_not_allow_oversized_short(self):
        with patch("app.providers.tts.duration",return_value=91.247),patch.object(a,"ffmpeg") as ffmpeg:
            with self.assertRaises(a.NarrationDurationError):
                a.fit_narration_audio([({},Path("original.wav"),[])],60,True,Path("."))
            ffmpeg.assert_not_called()
