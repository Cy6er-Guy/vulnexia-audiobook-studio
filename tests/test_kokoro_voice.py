import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch, Mock
import numpy as np
from app.providers import kokoro_voice as k, tts

class KokoroTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder=Path(tmp.name)
        hashes={}
        for name in k.HASHES:
            path=self.folder/name
            path.write_bytes(name.encode())
            hashes[name]=hashlib.sha256(path.read_bytes()).hexdigest()
        p=patch.object(k,"HASHES",hashes);p.start();self.addCleanup(p.stop)
        p=patch.dict(k.os.environ,{"TTS_PROVIDER":"kokoro","KOKORO_MODELS_DIR":tmp.name})
        p.start();self.addCleanup(p.stop)
        k.verify_resources.cache_clear()
        self.addCleanup(k.verify_resources.cache_clear)
        self.scene={"text":"Bonjour. La nuit est douce.","speaker":"narrator","emotion":"triste","intensity":.7,"pace":.95,"voice":"fr_FR-siwis-medium"}

    def test_resources_voice_and_cache_identity(self):
        first=tts.audio_key(self.scene,"fr")
        self.assertEqual(first,tts.audio_key(dict(self.scene,voice="other"),"fr"))
        self.assertNotEqual(first,tts.audio_key(dict(self.scene,audio_revision="new"),"fr"))
        tts.get_provider().check("fr")
        with self.assertRaisesRegex(ValueError,"seul le français"): tts.get_provider().check("ar")
        (self.folder/"voices-v1.0.bin").write_bytes(b"bad")
        self.assertNotEqual(first,tts.audio_key(self.scene,"fr"))
        with self.assertRaisesRegex(ValueError,"empreinte"): tts.make_audio(self.scene,"fr",self.folder)

    def test_real_ffmpeg_mocked_inference_and_cache(self):
        samples=np.sin(np.arange(24000)*.05).astype(np.float32)*.1
        model=Mock()
        model.create.return_value=(samples,24000)
        with patch.object(k,"engine",return_value=model):
            path,cues=tts.make_audio(self.scene,"fr",self.folder)
            self.assertGreater(tts.duration(path),2)
            self.assertEqual(len(cues),2)
            self.assertLess(cues[0]["end"],cues[1]["start"])
            self.assertEqual(model.create.call_args.kwargs["voice"],"ff_siwis")
            self.assertEqual(model.create.call_args.kwargs["lang"],"fr-fr")
            self.assertEqual(tts.make_audio(self.scene,"fr",self.folder),(path,cues))
            self.assertEqual(model.create.call_count,2)
            (self.folder/"voices-v1.0.bin").unlink()
            with self.assertRaisesRegex(ValueError,"absente"):
                tts.make_audio(self.scene,"fr",self.folder)

    def test_reject_silence_nan_stereo_invalid_rate(self):
        for samples,sr in [(np.zeros(24000),24000),(np.array([np.nan]),24000),
                           (np.ones((10,2)),24000),(np.ones(100),22050)]:
            model=Mock();model.create.return_value=(samples,sr)
            with patch.object(k,"engine",return_value=model), self.assertRaisesRegex(ValueError,"invalide"):
                tts.make_audio(self.scene,"fr",self.folder)
        self.assertFalse(list(self.folder.glob("*.wav")))

    def test_speed_dtype_matches_float_graph_only(self):
        session=Mock()
        from types import SimpleNamespace
        session.get_inputs.return_value=[SimpleNamespace(name="speed",type="tensor(float)")]
        feed={"speed":np.array([1],dtype=np.int32),"tokens":np.array([[1]],dtype=np.int64)}
        wrapper=k._SpeedCompatibleSession(session)
        wrapper.run(None,feed)
        passed=session.run.call_args.args[1]
        self.assertEqual(passed["speed"].dtype,np.float32)
        self.assertEqual(passed["speed"].item(),1.)
        self.assertIs(passed["tokens"],feed["tokens"])
        self.assertEqual(feed["speed"].dtype,np.int32)
        session.get_inputs.return_value=[SimpleNamespace(name="speed",type="tensor(int32)")]
        k._SpeedCompatibleSession(session).run(None,feed)
        self.assertIs(session.run.call_args.args[1],feed)
        session.run.side_effect=RuntimeError("inference failed")
        with self.assertRaisesRegex(RuntimeError,"inference failed"):
            wrapper.run(None,feed)

    def test_native_pitch(self):
        filt,pause=k.natural_filter("heureux",1,1.3,"Bonjour",0)
        self.assertIn("atempo=1.10000",filt)
        self.assertNotIn("asetrate",filt)
        self.assertGreater(pause,0)

if __name__=="__main__": unittest.main()
