"""Original, non-musical sound beds and sample-accurate, level-calibrated mixing."""
import array
import math
import os
import re
import wave
from pathlib import Path
from .common import ffmpeg
from .. import config

# Built-in synthesized sound effects, not recordings or music.
LIBRARY={
    "none":("Silence volontaire",""),
    "auto":("Automatique (selon la scène)",""),
    "room_tone":("Atmosphère de pièce","highpass=f=90,lowpass=f=1300,tremolo=f=0.17:d=0.25"),
    "rain":("Pluie","highpass=f=350,lowpass=f=7000,tremolo=f=0.7:d=0.12"),
    "thunder":("Orage lointain","highpass=f=45,lowpass=f=440,tremolo=f=0.31:d=0.8"),
    "night_forest":("Forêt nocturne","highpass=f=700,lowpass=f=4700,tremolo=f=3.1:d=0.68"),
    "fireplace":("Feu de cheminée","highpass=f=190,lowpass=f=4200,tremolo=f=7.3:d=0.65"),
    "desert_wind":("Vent du désert","highpass=f=75,lowpass=f=1800,tremolo=f=0.24:d=0.65"),
    "suspense":("Souffle sombre (sans musique)","highpass=f=65,lowpass=f=800,tremolo=f=0.45:d=0.55"),
    "footsteps":("Pas stylisés","highpass=f=75,lowpass=f=900,tremolo=f=1.65:d=1"),
}
RATE=48000
# Rule-based environmental interpretation for offline and failed-LLM operation.
ENVIRONMENT=[
 ("thunder",r"orage|tonnerre|thunder|lightning|عاصفة|رعد|برق"),
 ("rain",r"pluie|pleuv|rain|downpour|مطر|تمطر"),
 ("fireplace",r"cheminée|feu de bois|fireplace|campfire|مدفأة|نار الحطب"),
 ("desert_wind",r"désert|vent|desert|wind|صحراء|رياح|ريح"),
 ("night_forest",r"forêt|bois sombre|forest|woods|غابة|الغابة"),
 ("footsteps",r"pas réson|bruit de pas|couloir|footstep|corridor|خطوات|ممر"),
 ("suspense",r"horreur|terreur|suspense|ombre|cauchemar|horror|terror|nightmare|shadow|رعب|ظلام|كابوس"),
]

def choose_ambience(text,emotion="neutre"):
    for name,pattern in ENVIRONMENT:
        if re.search(pattern,text,re.I): return name
    return "suspense" if emotion in ("nerveux","tendu","en_colere") else "room_tone"

def resolve(scene):
    """Legacy 'none' without provenance was the old default. Explicit silence remains silent."""
    name=scene.get("ambience","auto")
    if name=="auto" or (name=="none" and not scene.get("ambience_mode")):
        name=choose_ambience(scene.get("text",""),scene.get("emotion","neutre"))
    if name not in LIBRARY or name=="auto": raise ValueError("Ambiance inconnue.")
    volume=float(scene.get("ambience_volume",.12))
    if not math.isfinite(volume) or not 0<=volume<=.5: raise ValueError("Volume ambiance invalide.")
    return name,min(volume,.12)

def choices(): return [{"id":k,"label":v[0]} for k,v in LIBRARY.items()]

def asset(name):
    if name not in LIBRARY or name in ("none","auto"): raise ValueError("Ambiance inconnue")
    folder=config.DATA/"assets"/"ambience"; folder.mkdir(parents=True,exist_ok=True)
    override=folder/(name+".wav")
    if override.exists(): return override
    generated=folder/".generated-v3";generated.mkdir(exist_ok=True)
    path=generated/(name+".wav")
    if not path.exists():
        import tempfile
        fd,filename=tempfile.mkstemp(prefix=name+"-",suffix=".wav",dir=generated);os.close(fd);tmp=Path(filename)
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

def rms(values):
    return math.sqrt(sum(v*v for v in values)/len(values)) if values else 0.

def speech_rms(raw):
    """Estimate active speech loudness in 40 ms windows, ignore long dramatic silences."""
    values=array.array("h"); values.frombytes(raw)
    block=RATE//25
    levels=[rms(values[i:i+block:4]) for i in range(0,len(values),block)]
    peak=max(levels,default=0)
    active=[v for v in levels if v>=max(100,peak*.10)]
    return math.sqrt(sum(v*v for v in active)/len(active)) if active else 0.

def dbfs(level):
    return round(20*math.log10(level/32768),2) if level>0 else None

def write_track(path,timeline):
    """Calibrate ambient RMS against active voice RMS, not arbitrary source amplitudes.
    timeline uses (scene, samples, speech_rms); old 2-tuples work for standalone preview.
    Preserve exact sample length and make crossfades on the ambient stem only.
    """
    cache={}; prev_name="none"; prev_gain=0.; prev_phase=0; report=[]
    fade=max(0,min(2,float(os.getenv("AMBIENCE_CROSSFADE","0.6"))))
    with wave.open(str(path),"wb") as w:
        w.setparams((1,2,RATE,0,"NONE","not compressed"))
        for index,item in enumerate(timeline):
            scene,count=item[:2]; voice=float(item[2]) if len(item)>2 else 6000.
            name,volume=resolve(scene)
            if name not in cache:
                data=samples(name); cache[name]=(data,rms(data),max(abs(v) for v in data))
            if prev_name not in cache: cache[prev_name]=(array.array("h",[0]),0.,0)
            current,level,peak=cache[name]; prior=cache[prev_name][0]
            if name!="none" and volume>0 and level<1:
                raise ValueError(f"Ambiance {name} silencieuse : vérifier le fichier WAV.")
            # Volume is a ratio to voice (20% = approx -14 dB); cap peaks for headroom.
            target=voice*volume
            gain=min(target/level,24000/peak) if level and peak and volume else 0.
            phase=prev_phase if name==prev_name else 0
            n=min(count,round(RATE*fade)) if name!=prev_name or abs(gain-prev_gain)>1e-6 else 0
            if n:
                values=array.array("h",(round(prior[(prev_phase+i)%len(prior)]*min(prev_gain,voice*.12/cache[prev_name][1] if cache[prev_name][1] else 0.)*(1-(i+1)/n)
                                                +current[(phase+i)%len(current)]*gain*((i+1)/n)) for i in range(n)))
                w.writeframes(values.tobytes());phase+=n
            scaled=array.array("h",(round(v*gain) for v in current)).tobytes() if gain else b"\0\0"
            length=len(scaled)//2
            remaining=count-n
            while remaining:
                pos=phase%length; take=min(remaining,length-pos,RATE*4)
                if length==1:
                    take=min(remaining,RATE*4);w.writeframes(scaled*take)
                else: w.writeframes(scaled[pos*2:(pos+take)*2])
                phase+=take;remaining-=take
            prev_name,prev_gain,prev_phase=name,gain,phase
            report.append({"scene_id":scene.get("id",index+1),"ambience":name,"volume":volume,
                           "voice_dbfs":dbfs(voice),"ambience_dbfs":dbfs(level*gain),
                           "relative_db":round(20*math.log10(level*gain/voice),2) if gain and voice else None})
    return report
