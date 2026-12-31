"""Offline-only opt-in measurements; no Studio DB, queue, or publishing."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import tempfile
import time
import wave

TEXT = "La nuit s'étendait sur les toits. Élise ouvrit doucement la fenêtre. « Tu entends ? » murmura-t-elle. Au loin, une cloche sonnait, puis le silence revint."

KOKORO_HASHES = {
    "kokoro-v1.0.onnx": "beb0d1848dee9a49da392cc3df26958d46cfa35d321edf434f52949153f0df3a",
    "voices-v1.0.bin": "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d",
}

def verify(path, expected):
    with path.open("rb") as f:
        if hashlib.file_digest(f, "sha256").hexdigest() != expected:
            raise ValueError(f"Empreinte invalide : {path.name}")

def image_benchmark(folder):
    from app.providers.image import make_image
    os.environ["IMAGE_PROVIDER"] = "stable_diffusion"
    for i, orientation in enumerate(("landscape", "portrait"), 1):
        scene = {"id":i, "emotion":"neutre", "visual_prompt":"An old lantern beside a moonlit garden path, mysterious luminous flowers", "visual_style":"cinematic", "visual_orientation":orientation}
        start = time.monotonic()
        path = make_image(scene, folder)
        print(json.dumps({"orientation":orientation, "seconds":round(time.monotonic()-start,2), "file":path.name}))

def wav_report(path, start):
    with wave.open(str(path),"rb") as f:
        duration = f.getnframes()/f.getframerate()
    print(json.dumps({"file":path.name, "seconds":round(time.monotonic()-start,2),
                      "audio_seconds":round(duration,2), "real_time_factor":round((time.monotonic()-start)/duration,3)}))

def voice_benchmark(folder, models):
    from app.providers.tts import Piper
    import numpy as np
    # CPU-only ONNX in a separately provisioned test environment.
    os.environ["CUDA_VISIBLE_DEVICES"] = ""
    from kokoro_onnx import Kokoro
    for name, digest in KOKORO_HASHES.items():
        verify(models/name,digest)
    start = time.monotonic()
    piper_path=folder/"piper-fr.wav"
    Piper().synthesize(TEXT,"fr","narrator","neutre",piper_path)
    wav_report(piper_path,start)
    start=time.monotonic()
    model=Kokoro(str(models/"kokoro-v1.0.onnx"),str(models/"voices-v1.0.bin"))
    samples,sr=model.create(TEXT,voice="ff_siwis",speed=1.0,lang="fr-fr")
    samples=np.asarray(samples,dtype=np.float32).reshape(-1)
    if not samples.size or not np.isfinite(samples).all() or np.max(np.abs(samples))<.001:
        raise ValueError("Kokoro : audio absent ou invalide")
    path=folder/"kokoro-fr.wav"
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,int(sr),0,"NONE","not compressed"))
        w.writeframes((np.clip(samples,-1,1)*32767).astype("<i2").tobytes())
    wav_report(path,start)

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("image","voice"))
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--kokoro-models",type=Path,default=Path("/models/audio/kokoro"))
    args=parser.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    # Unique fresh directory prevents cached images from distorting the measure.
    folder=Path(tempfile.mkdtemp(prefix="creative-",dir=args.output))
    if args.mode=="image":
        image_benchmark(folder)
    else:
        voice_benchmark(folder,args.kokoro_models)
    print("Résultats locaux :",folder)

if __name__=="__main__":
    main()
