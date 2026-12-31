"""Generate two independent offline media samples with real selected providers."""
import argparse
import json
import os
from pathlib import Path
import resource
import tempfile
import time

STORIES = {
    "landscape": ("La lanterne du jardin", [
        ("Élise avançait doucement dans le jardin. Une lanterne éclairait les feuilles mouillées.",
         "A warm lantern illuminating wet leaves on a quiet moonlit garden path", "rain"),
        ("Elle posa la lanterne près du banc. Pour la première fois de la journée, elle écouta le silence.",
         "A wooden bench beside a lantern in a peaceful botanical garden before dawn", "night_forest"),
    ]),
    "portrait": ("La lettre oubliée", [
        ("Au fond du grenier, Noé découvrit une enveloppe scellée. À qui était-elle destinée ?",
         "A sealed ancient envelope on a wooden table in a mysterious dusty attic, centered composition", "room_tone"),
        ("Il reconnut son propre prénom. À l'intérieur, un dessin indiquait le chemin vers un coffre oublié.",
         "A small antique chest beneath a narrow attic window with moonlight, centered composition", "footsteps"),
    ]),
}

def bytes_used(folder):
    return sum(p.stat().st_size for p in folder.rglob("*") if p.is_file())

def render_samples(output, tts, images):
    from app import config
    from app.autopilot import validate
    from app.providers.image import make_image
    from app.providers.tts import make_audio, duration
    from app.providers.video import VideoProvider
    output.mkdir(parents=True, exist_ok=True)
    root = Path(tempfile.mkdtemp(prefix="acceptance-", dir=output))
    # No production data paths or queue; only files in this new run directory.
    config.DATA = root / "data"
    os.environ.update(TTS_PROVIDER=tts, IMAGE_PROVIDER=images, LOUDNESS_LUFS="-16")
    print("Résultats de recette :",root,flush=True)
    results = []
    for orientation,(title,story) in STORIES.items():
        started=time.monotonic()
        folder=root/orientation
        cache=folder/"cache"
        entries=[]
        audio_time=image_time=0.
        for i,(text,prompt,ambience) in enumerate(story,1):
            scene=dict(id=i,text=text,speaker="narrator",emotion="neutre",intensity=.5,pace=1.,
                       visual_prompt=prompt,visual_style="cinematic",visual_orientation=orientation,
                       ambience=ambience,ambience_mode="manual",ambience_volume=.12)
            start=time.monotonic()
            audio,cues=make_audio(scene,"fr",cache)
            audio_time+=time.monotonic()-start
            start=time.monotonic()
            image=make_image(scene,cache)
            image_time+=time.monotonic()-start
            entries.append((scene,audio,image,cues))
        start=time.monotonic()
        path=VideoProvider().render(dict(title=title,visual_orientation=orientation),entries,folder/"output")
        render_time=time.monotonic()-start
        target=sum(duration(row[1]) for row in entries)
        report=validate(path,target,orientation=="portrait")
        metadata=json.loads((path.parent/"metadata.json").read_text())
        if abs(report["lufs"]+16)>2:
            raise ValueError("Recette : loudness à plus de 2 LUFS de la cible.")
        if any(x["volume"]>.12 for x in metadata["audio_mix"]["scenes"]):
            raise ValueError("Recette : ambiance supérieure à 12%.")
        if not (path.parent/"subtitles.srt").stat().st_size:
            raise ValueError("Recette : sous-titres absents.")
        result=dict(orientation=orientation,title=title,tts=tts,images=images,scenes=len(entries),
                    speech_seconds=round(target,2),audio_wall_seconds=round(audio_time,2),
                    image_wall_seconds=round(image_time,2),render_wall_seconds=round(render_time,2),
                    total_wall_seconds=round(time.monotonic()-started,2),bytes_retained=bytes_used(folder),
                    validation=report)
        results.append(result)
        print(json.dumps(result,ensure_ascii=False),flush=True)
    # Linux RSS maxima are per-process maxima, not aggregate peak of the entire container.
    report=dict(results=results,python_peak_rss_kib=resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
                children_peak_rss_kib=resource.getrusage(resource.RUSAGE_CHILDREN).ru_maxrss,
                total_bytes_retained=bytes_used(root),capacity_certified=False,
                note="Samples only: no LLM, upload, full-length jobs or publication; measure these separately.")
    (root/"report.json").write_text(json.dumps(report,ensure_ascii=False,indent=2)+"\n")
    return root

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output",type=Path,required=True)
    parser.add_argument("--tts",choices=("kokoro","piper","espeak"),default="kokoro")
    parser.add_argument("--images",choices=("stable_diffusion","procedural"),default="stable_diffusion")
    args=parser.parse_args()
    render_samples(args.output,args.tts,args.images)

if __name__=="__main__":
    main()
