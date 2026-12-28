import array
import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from app import config, voices
from app.providers.llm import scenes, Gemini
from app.providers.tts import PROSODY, audio_key
from app.providers.ambience import write_track, asset, RATE

class V2(unittest.TestCase):
    def test_voice_catalogue_and_install(self):
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)/"data"),patch.object(config,"MODELS",Path(d)/"models"):
            name="ar_JO-kareem-low"
            meta={name:{"language":{"family":"ar","name_english":"Arabic"},"quality":"low","files":{}}}
            with patch("urllib.request.urlopen",return_value=io.BytesIO(json.dumps(meta).encode())):
                self.assertTrue(any(x["id"]==name and x["official"] for x in voices.catalogue()["items"]))
            def fake_run(args,**kw):
                tmp=Path(args[args.index("--data-dir")+1]);(tmp/(name+".onnx")).write_bytes(b"fixture");(tmp/(name+".onnx.json")).write_text("{}")
            with patch.object(voices,"run",side_effect=fake_run) as mock:
                voices.install(name);voices.install(name);self.assertEqual(mock.call_count,1)
            self.assertEqual(voices.installed(),[name])
            self.assertEqual(voices.default_voice("ar","narrateur"),"ar_JO-kareem-medium")
            with self.assertRaises(ValueError): voices.install("../escape")
    def test_gemini(self):
        payload={"speaker":"Layla","voice":"ar_JO-kareem-medium","emotion":"tendu","intensity":.9,"pace":.85,"visual_prompt":"Desert at dusk","ambience":"desert_wind","ambience_volume":.2}
        def response(p):
            return io.BytesIO(json.dumps({"candidates":[{"content":{"parts":[{"text":json.dumps(p)}]}}]}).encode())
        def fake(req,timeout):
            self.assertEqual(req.get_header("X-goog-api-key"),"test-key")
            self.assertNotIn("test-key",req.full_url)
            return response(payload)
        with patch.dict(os.environ,{"LLM_PROVIDER":"gemini","GEMINI_API_KEY":"test-key","GEMINI_MIN_INTERVAL":"0"}),patch.object(voices,"installed",return_value=["ar_JO-kareem-medium"]),patch("urllib.request.urlopen",side_effect=fake):
            ss,w=scenes("مرحبا.\n\nأهلا.","ar")
            self.assertFalse(w);self.assertEqual(ss[0]["text"],"مرحبا.")
            self.assertEqual(ss[1]["voice"],"ar_JO-kareem-medium");self.assertEqual(ss[0]["ambience"],"desert_wind")
        with patch.dict(os.environ,{"LLM_PROVIDER":"gemini","GEMINI_API_KEY":""}):
            ss,w=scenes("Bonjour.");self.assertTrue(w);self.assertEqual(ss[0]["ambience"],"room_tone")
    def test_cache(self):
        s=scenes("Bonjour.")[0][0]; original=audio_key(s,"fr")
        s["ambience"]="rain";self.assertEqual(original,audio_key(s,"fr"))
        s["voice"]="fr_FR-other-medium";self.assertNotEqual(original,audio_key(s,"fr"))
        self.assertEqual(PROSODY["triste"],(.72,-4.5,.85,-6))
    def test_ambience(self):
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)):
            out=Path(d)/"track.wav"
            write_track(out,[({"ambience":"rain","ambience_volume":.25},RATE),({"ambience":"desert_wind","ambience_volume":.2},RATE),({"ambience":"none","ambience_mode":"manual"},RATE)])
            with wave.open(str(out),"rb") as w:
                self.assertEqual(w.getnframes(),RATE*3);values=array.array("h");values.frombytes(w.readframes(RATE*3))
            self.assertGreater(max(abs(v) for v in values[:RATE]),0)
            self.assertEqual(max(abs(v) for v in values[-1000:]),0)
            self.assertTrue(asset("rain").exists())
if __name__=="__main__": unittest.main()
