"""Opt-in local French voice; no implicit model downloads or fallback."""
import hashlib
import os
import wave
from functools import lru_cache
from pathlib import Path
from .. import config

HASHES = {
    "kokoro-v1.0.onnx": "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}
VOICE = "ff_siwis"
VERSION = "kokoro-fr-v2"

def resource_identity():
    folder = Path(os.getenv("KOKORO_MODELS_DIR", str(config.MODELS / "audio/kokoro")))
    result = []
    for name, digest in HASHES.items():
        path = folder / name
        try:
            st = path.stat()
            stamp = (st.st_size, st.st_mtime_ns, st.st_ino)
        except OSError:
            stamp = None
        result.append((str(path.resolve()), digest, stamp))
    return tuple(result)

@lru_cache(maxsize=1)
def verify_resources(identity):
    for filename, digest, stamp in identity:
        if stamp is None:
            raise ValueError("Kokoro : ressource absente : " + Path(filename).name)
        with open(filename, "rb") as f:
            if hashlib.file_digest(f, "sha256").hexdigest() != digest:
                raise ValueError("Kokoro : empreinte invalide : " + Path(filename).name)

class _SpeedCompatibleSession:
    """Adapt only the speed input to the verified graph's declared dtype.

    kokoro-onnx 0.4.9 can submit int32 speed to a float32 v1.0 graph.
    Other inputs and errors remain untouched.
    """
    def __init__(self, session):
        self._session = session
        self._float_speed = any(
            x.name == "speed" and x.type == "tensor(float)"
            for x in session.get_inputs()
        )

    def __getattr__(self, name):
        return getattr(self._session, name)

    def run(self, output_names, input_feed, *args, **kwargs):
        if self._float_speed and "speed" in input_feed:
            import numpy as np
            speed = np.asarray(input_feed["speed"])
            if speed.dtype == np.int32:
                input_feed = dict(input_feed, speed=speed.astype(np.float32))
        return self._session.run(output_names, input_feed, *args, **kwargs)

@lru_cache(maxsize=1)
def engine(identity):
    verify_resources(identity)
    try:
        from kokoro_onnx import Kokoro
        import onnxruntime as ort
    except ImportError as exc:
        raise ValueError("Kokoro : installer le moteur optionnel avant le rendu.") from exc
    # CPU explicitly, with a bounded thread pool. Use the supported session factory.
    options = ort.SessionOptions()
    options.intra_op_num_threads = config.THREADS
    options.inter_op_num_threads = 1
    session = ort.InferenceSession(identity[0][0], sess_options=options,
                                   providers=["CPUExecutionProvider"])
    return Kokoro.from_session(_SpeedCompatibleSession(session), identity[1][0])

class KokoroFrench:
    def check(self, language):
        if language != "fr":
            raise ValueError("Kokoro : seul le français ff_siwis est configuré.")
        self.identity = resource_identity()
        verify_resources(self.identity)

    def synthesize(self, text, language, speaker, emotion, output):
        self.check(language)
        import numpy as np
        samples, sr = engine(self.identity).create(text, voice=VOICE, speed=1.0, lang="fr-fr")
        samples = np.asarray(samples, dtype=np.float32)
        if (sr != 24000 or samples.ndim != 1 or not 0 < samples.size <= sr*180
                or not np.isfinite(samples).all() or np.max(np.abs(samples)) < .001):
            raise ValueError("Kokoro : audio vide, silencieux ou invalide.")
        tmp = output.with_suffix(".kokoro.tmp.wav")
        try:
            with wave.open(str(tmp), "wb") as w:
                w.setparams((1, 2, sr, 0, "NONE", "not compressed"))
                w.writeframes((np.clip(samples, -1, 1)*32767).astype("<i2").tobytes())
            os.replace(tmp, output)
        finally:
            tmp.unlink(missing_ok=True)

def natural_filter(emotion, strength, pace, part, index):
    # Keep the native pitch/formants. Small timing changes only.
    strength = max(0, min(1, float(strength)))
    delta = {"neutre":0, "heureux":.04, "nerveux":.06, "triste":-.06,
             "en_colere":.03, "tendu":-.04, "sarcastique":-.02}[emotion]
    tempo = max(.90, min(1.10, (1+delta*strength)*float(pace)))
    pause = .16 + (.10*strength if emotion in ("triste", "tendu") else 0)
    return (f"aresample=48000,atempo={tempo:.5f},volume=-4dB,"
            "alimiter=limit=0.92:level=0:latency=1", pause)
