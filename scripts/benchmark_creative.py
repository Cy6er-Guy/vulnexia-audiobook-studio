"""Offline-only opt-in measurements; no Studio DB, queue, or publishing."""
import argparse
import json
import os
from pathlib import Path
import tempfile
import time
import wave

TEXT = "La nuit s'étendait sur les toits. Élise ouvrit doucement la fenêtre. « Tu entends ? » murmura-t-elle. Au loin, une cloche sonnait, puis le silence revint."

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
    from app.providers.kokoro_voice import KokoroFrench
    os.environ["KOKORO_MODELS_DIR"] = str(models)
    start=time.monotonic()
    piper_path=folder/"piper-fr.wav"
    Piper().synthesize(TEXT,"fr","narrator","neutre",piper_path)
    wav_report(piper_path,start)
    start=time.monotonic()
    path=folder/"kokoro-fr.wav"
    KokoroFrench().synthesize(TEXT,"fr","narrator","neutre",path)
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

