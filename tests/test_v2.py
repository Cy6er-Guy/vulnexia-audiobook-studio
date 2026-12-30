import array
import io
import json
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from app import config, voices, db
from app.providers.llm import scenes, GoogleAI, GoogleAIError, extract_annotation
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
    def test_google_ai(self):
        payload={"speaker":"Layla","voice":"ar_JO-kareem-medium","emotion":"tendu","intensity":.9,"pace":.85,"visual_prompt":"Desert at dusk","ambience":"desert_wind","ambience_volume":.2}
        response="Here is the result:\n```json\n"+json.dumps(payload)+"\n```"
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0"}),patch.object(voices,"installed",return_value=["ar_JO-kareem-medium","ar_JO-kareem-low"]),patch("app.providers.llm.run_google",side_effect=[response,json.dumps(dict(payload,voice="ar_JO-kareem-low"))]) as mock:
            ss,w=scenes("مرحبا.\n\nأهلا.","ar")
            self.assertFalse(w);self.assertEqual(ss[0]["text"],"مرحبا.")
            self.assertEqual(ss[1]["voice"],"ar_JO-kareem-medium");self.assertEqual(ss[0]["ambience"],"desert_wind")
            self.assertEqual(ss[0]["annotation_provider"],"google_ai")
            self.assertIn("ar_JO-kareem-medium",mock.call_args.args[0])
            self.assertIn("previous_characters",mock.call_args.args[0])
        # Two failed attempts affect only that scene; a later scene can recover.
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0","GOOGLE_AI_ATTEMPTS":"2","GOOGLE_AI_FAILURE_LIMIT":"3"}),patch("app.providers.llm.run_google",side_effect=[TimeoutError(),TimeoutError(),response]) as mock:
            ss,w=scenes("Bonjour.\n\nIl pleuvait.");self.assertTrue(w)
            self.assertEqual(ss[0]["annotation_provider"],"rules");self.assertEqual(ss[0]["annotation_error_code"],"timeout")
            self.assertEqual(ss[0]["annotation_attempts"],2);self.assertEqual(ss[1]["annotation_provider"],"google_ai")
            self.assertEqual(ss[1]["annotation_attempts"],1);self.assertEqual(mock.call_count,3)
        # Explicit access restrictions are not retried.
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0"}),patch("app.providers.llm.run_google",side_effect=GoogleAIError("access")) as mock:
            ss,w=scenes("Bonjour.\n\nIl pleuvait.");self.assertTrue(w)
            self.assertEqual(ss[0]["annotation_error_code"],"access");self.assertEqual(ss[1]["annotation_attempts"],0);self.assertEqual(mock.call_count,1)
        # A missing optional audio key and Markdown-escaped underscore are recoverable.
        optional=dict(payload);optional.pop("ambience");optional.pop("ambience_volume")
        optional.update(emotion="en colère",intensity="90%",pace="0,85")
        escaped=json.dumps(optional,ensure_ascii=False).replace("visual_prompt",r"visual\_prompt")
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0"}),patch("app.providers.llm.run_google",return_value=escaped):
            ss,w=scenes("Bonjour.");self.assertFalse(w);self.assertEqual(ss[0]["emotion"],"en_colere")
            self.assertEqual(ss[0]["ambience"],"auto");self.assertEqual(ss[0]["intensity"],.9);self.assertTrue(ss[0]["annotation_notes"])
        # Circuit breaker and local request budget prevent unbounded calls.
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0","GOOGLE_AI_ATTEMPTS":"1","GOOGLE_AI_FAILURE_LIMIT":"2"}),patch("app.providers.llm.run_google",return_value="not json") as mock:
            ss,w=scenes("Bonjour.\n\nIl pleuvait.\n\nSalut.");self.assertEqual(mock.call_count,2);self.assertEqual(ss[2]["annotation_error_code"],"circuit")
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0","GOOGLE_AI_ATTEMPTS":"2"}),patch("app.providers.llm.run_google",side_effect=["not json",response]) as mock:
            ss,w=scenes("Bonjour.");self.assertFalse(w);self.assertEqual(ss[0]["annotation_attempts"],2);self.assertEqual(mock.call_count,2)
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MAX_REQUESTS":"0"}),patch("app.providers.llm.run_google") as mock:
            ss,w=scenes("Bonjour.");self.assertTrue(w);mock.assert_not_called()
        with patch.dict(os.environ,{"LLM_PROVIDER":"gemini","GEMINI_API_KEY":"old-key"}),patch("app.providers.llm.run_google") as mock:
            ss,w=scenes("Bonjour.");self.assertEqual(ss[0]["annotation_provider"],"rules");mock.assert_not_called()
        with self.assertRaises(ValueError): extract_annotation('partial {"speaker": "Layla"}')
        with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai"}),patch.object(voices,"installed",return_value=[]),patch("app.providers.llm.run_google",return_value=json.dumps(dict(payload,intensity=4,pace=0,ambience_volume=2))):
            ss,w=scenes("Bonjour.");self.assertFalse(w);self.assertEqual((ss[0]["intensity"],ss[0]["pace"],ss[0]["voice"],ss[0]["ambience_volume"]),(1,.8,None,.12))
    def test_retry_local_annotations(self):
        from app import tasks
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)),patch.dict(os.environ,{"LLM_PROVIDER":"rules"}):
            original,_=scenes("Bonjour.\n\nIl pleuvait.\n\nSalut.")
            original[0].update(annotation_provider="google_ai",speaker="Layla",voice=None,visual_prompt="Manual visual")
            original[1].update(text="Edited text.",speaker="Layla",visual_prompt="Edited visual")
            original[2].update(speaker="Manual",visual_prompt="Preserve me")
            p=db.create("Test","fr","unused")
            db.change(p["id"],lambda x:x.update(scenes=original,status="queued",job_id="token",rendered=True))
            response=json.dumps({"speaker":"Layla","voice":"","emotion":"tendu","intensity":.7,"pace":.9,"visual_prompt":"New visual","ambience":"rain","ambience_volume":.2})
            with patch.dict(os.environ,{"LLM_PROVIDER":"google_ai","GOOGLE_AI_MIN_INTERVAL":"0","GOOGLE_AI_ATTEMPTS":"1"}),patch("app.providers.llm.run_google",side_effect=[response,"invalid"]) as mock:
                tasks.execute(p["id"],"token","retry_annotation")
                updated=db.get(p["id"])
                self.assertEqual(mock.call_count,2);self.assertEqual(updated["status"],"ready");self.assertFalse(updated["rendered"])
                self.assertEqual(updated["scenes"][0],original[0])
                self.assertEqual(updated["scenes"][1]["text"],"Edited text.");self.assertEqual(updated["scenes"][1]["id"],original[1]["id"])
                self.assertEqual(updated["scenes"][1]["annotation_provider"],"google_ai")
                self.assertEqual(updated["scenes"][2]["visual_prompt"],"Preserve me")
                self.assertEqual(updated["scenes"][2]["annotation_error_code"],"invalid_json")
    def test_cache(self):
        with patch.dict(os.environ,{"LLM_PROVIDER":"rules"}): s=scenes("Bonjour.")[0][0]
        original=audio_key(s,"fr")
        s["ambience"]="rain";self.assertEqual(original,audio_key(s,"fr"))
        s["voice"]="fr_FR-other-medium";self.assertNotEqual(original,audio_key(s,"fr"))
        self.assertEqual(PROSODY["triste"],(.80,-3.5,.55,-5))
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
