"""Non-musical, original procedural ambience. No third-party recordings or APIs."""
import array
import math
import os
import wave
from pathlib import Path
from .common import ffmpeg
from .. import config

# All sounds are synthesized locally from seeded noise, not sampled music.
LIBRARY={
    "none":("Aucune",""),
    "rain":("Pluie","highpass=f=420,lowpass=f=6500,volume=0.36"),
    "thunder":("Orage lointain","lowpass=f=145,tremolo=f=0.31:d=0.85,volume=0.65"),
    "night_forest":("Forêt nocturne","highpass=f=800,lowpass=f=4200,tremolo=f=3.1:d=0.75,volume=0.25"),
    "fireplace":("Feu de cheminée","highpass=f=190,lowpass=f=3400,tremolo=f=7.3:d=0.75,volume=0.30"),
    "desert_wind":("Vent du désert","lowpass=f=520,tremolo=f=0.24:d=0.65,volume=0.48"),
    "suspense":("Souffle sombre (sans musique)","lowpass=f=90,tremolo=f=0.45:d=0.65,volume=0.60"),
    "footsteps":("Pas stylisés","lowpass=f=350,tremolo=f=1.65:d=1,volume=0.55"),
}
RATE=48000

def choices(): return [{"id":k,"label":v[0]} for k,v in LIBRARY.items()]

def asset(name):
    if name not in LIBRARY or name=="none": raise ValueError("Ambiance inconnue")
    folder=config.DATA/"assets"/"ambience"; folder.mkdir(parents=True,exist_ok=True)
    path=folder/(name+".wav")
    if not path.exists():
        # Noise beds are intentionally stylized; administrators may replace with own licensed WAVs.
        import tempfile
        fd,filename=tempfile.mkstemp(prefix=name+"-",suffix=".wav",dir=folder);os.close(fd);tmp=Path(filename)
        try:
            seed=list(LIBRARY).index(name)*71+17
            ffmpeg("-f","lavfi","-i",f"anoisesrc=color=pink:amplitude=0.8:sample_rate={RATE}:duration=12:seed={seed}",
                   "-af",LIBRARY[name][1]+",afade=t=in:d=0.03,afade=t=out:st=11.97:d=0.03","-ac","1","-ar",str(RATE),"-c:a","pcm_s16le",tmp)
            os.replace(tmp,path)
        finally: tmp.unlink(missing_ok=True)
    return path

def samples(name):
    if name=="none": return array.array("h",[0])
    path=asset(name)
    with wave.open(str(path),"rb") as w:
        if (w.getframerate(),w.getnchannels(),w.getsampwidth())!=(RATE,1,2):
            raise ValueError("Ambiance WAV requise : PCM 16 bits mono 48 kHz.")
        if not 0<w.getnframes()<=RATE*600: raise ValueError("Durée ambiance invalide (10 minutes maximum).")
        result=array.array("h"); result.frombytes(w.readframes(w.getnframes()))
    return result

def write_track(path,timeline):
    """Fixed sample count; transition happens in incoming scene, not narration.
    Each bed loops; only transition samples need individual interpolation.
    """
    cache={}; prev_name="none"; prev_volume=0; prev_phase=0
    fade=max(0,min(2,float(os.getenv("AMBIENCE_CROSSFADE","0.6"))))
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,RATE,0,"NONE","not compressed"))
        for index,(scene,count) in enumerate(timeline):
            name=scene.get("ambience","none"); volume=float(scene.get("ambience_volume",.2))
            if name not in LIBRARY or not math.isfinite(volume) or not 0<=volume<=.5: raise ValueError("Ambiance invalide")
            if name not in cache: cache[name]=samples(name)
            if prev_name not in cache: cache[prev_name]=samples(prev_name)
            current=cache[name]; prior=cache[prev_name]
            phase=prev_phase if name==prev_name else 0
            n=min(count,round(RATE*fade)) if name!=prev_name or volume!=prev_volume else 0
            if n:
                values=array.array("h",(round(prior[(prev_phase+i)%len(prior)]*prev_volume*(1-(i+1)/n)
                                                +current[(phase+i)%len(current)]*volume*((i+1)/n)) for i in range(n)))
                w.writeframes(values.tobytes())
                phase+=n
            # Serialize looped PCM in blocks. Scale a bounded chunk instead of holding a full book in RAM.
            # Pre-scale one loop per name/volume and reuse it across the scene.
            scaled=array.array("h",(round(v*volume) for v in current)).tobytes() if volume else b"\0\0"
            length=len(scaled)//2
            remaining=count-n
            while remaining:
                pos=phase%length; take=min(remaining,length-pos, RATE*4)
                # Silence is represented by a one-sample loop; batch it to avoid tiny writes.
                if length==1:
                    take=min(remaining,RATE*4); w.writeframes(scaled*take)
                else: w.writeframes(scaled[pos*2:(pos+take)*2])
                phase+=take; remaining-=take
            prev_name,prev_volume,prev_phase=name,volume,phase
