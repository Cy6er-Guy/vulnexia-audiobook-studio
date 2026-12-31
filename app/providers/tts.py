"""CPU voice providers and scene/utterance-level prosody."""
from abc import ABC, abstractmethod
import os
import re
import shlex
import wave
from pathlib import Path
from .common import run, ffmpeg, key, atomic_text
from .. import config, voices
from .kokoro_voice import KokoroFrench, natural_filter, resource_identity, VERSION, VOICE

# Speed multiplier, semitones, inter-phrase silence seconds, presence EQ dB.
# These intentionally separate the dramatic profiles; no claim of neural emotion support.
PROSODY = {
 "neutre":      (1.00,  0.0, 0.24,  0),
 "heureux":     (1.15,  3.5, 0.14,  4),
 "nerveux":     (1.28,  2.5, 0.08,  5),
 "triste":      (0.80, -3.5, 0.55, -5),
 "en_colere":   (1.18, -2.0, 0.12,  7),
 "tendu":       (0.88, -2.5, 0.45,  2),
 "sarcastique": (0.85,  2.0, 0.40,  3)
}
def tempo_filters(value):
    # FFmpeg atempo accepts 0.5–100, but chaining <=2 avoids dropped samples.
    factors=[]
    while value<.5: factors.append(.5);value/=.5
    while value>2: factors.append(2);value/=2
    factors.append(value)
    return ",".join(f"atempo={f:.5f}" for f in factors)

def expressive_filter(emotion,strength,pace,part,index):
    speed,pitch,pause,eq=PROSODY[emotion]
    strength=max(0,min(1,float(strength)))
    # Small phrase contour variation (not random; reproducible with cache).
    punctuation=part.rstrip().endswith(("!","?","؟"))
    accent=(.7 if punctuation else (-.35 if index%2 else .25))*strength if emotion!="neutre" else 0
    ratio=2**((pitch*strength+accent)/12)
    tempo=max(.58,min(1.62,(1+(speed-1)*strength)*pace))
    # Preserve headroom before EQ; shape presence and reported emotion.
    gain={"heureux":1.5,"nerveux":1.0,"triste":-2.0,"en_colere":3.0,"tendu":-1.0,"sarcastique":.5,"neutre":0}[emotion]*strength
    filt=f"aresample=48000,asetrate={round(48000*ratio)},aresample=48000,{tempo_filters(tempo/ratio)},volume=-4dB,equalizer=f=2500:t=q:w=1:g={eq*strength:.2f},volume={gain:.2f}dB,alimiter=limit=0.92:level=0:latency=1"
    silence=.24+(pause-.24)*strength
    if part.rstrip().endswith(("…","...","؟","?")): silence+=.16*strength
    return filt,silence

class TTSProvider(ABC):
    @abstractmethod
    def synthesize(self, text, language, speaker, emotion, output): ...

class Piper(TTSProvider):
    def __init__(self,voice=None): self.voice=voice
    def synthesize(self,text,language,speaker,emotion,output):
        model=self.voice or voices.default_voice(language,speaker)
        if model not in voices.installed():
            raise RuntimeError("Modèle Piper absent : installer "+model+" avant le rendu.")
        path=config.MODELS/(model+".onnx")
        input_file=output.with_suffix(".txt")
        input_file.write_text(text,encoding="utf-8")
        try: run(["python","-m","piper_tts","-m",path,"-f",output,"--input-file",input_file],timeout=config.COMMAND_TIMEOUT)
        finally: input_file.unlink(missing_ok=True)

class Espeak(TTSProvider):
    def synthesize(self,text,language,speaker,emotion,output):
        run(["espeak-ng","-v",language,"-s","155","-w",output,"--stdin"],input=text.encode())

class CommandTTS(TTSProvider):
    def synthesize(self,text,language,speaker,emotion,output):
        src=output.with_suffix(".txt"); src.write_text(text,encoding="utf-8")
        try:
            values={"text_file":str(src),"output":str(output),"language":language,"speaker":speaker,"emotion":emotion}
            run([x.format(**values) for x in shlex.split(os.environ["TTS_COMMAND"])])
        finally: src.unlink(missing_ok=True)

def get_provider():
    name=os.getenv("TTS_PROVIDER","piper")
    return {"piper":Piper,"espeak":Espeak,"command":CommandTTS,"kokoro":KokoroFrench}[name]()

def duration(path):
    with wave.open(str(path),"rb") as w: return w.getnframes()/w.getframerate()

def audio_key(scene, language):
    if os.getenv("TTS_PROVIDER","piper")=="kokoro":
        return key(VERSION, VOICE, resource_identity(), os.getenv("TTS_CACHE_VERSION","1"), language, scene.get("audio_revision",""),
                   {k:scene[k] for k in ("text","speaker","emotion","intensity","pace")})
    selected=scene.get("voice") or voices.default_voice(language,scene["speaker"])
    return key("tts-v5-user-profiles",os.getenv("TTS_PROVIDER","piper"),os.getenv("TTS_CACHE_VERSION","1"),language,selected,scene.get("audio_revision",""),
               {k:scene[k] for k in ("text","speaker","emotion","intensity","pace")})

def make_audio(scene, language, folder):
    import json
    folder.mkdir(parents=True,exist_ok=True)
    tag=audio_key(scene,language); out=folder/f"{tag}.wav"; info=folder/f"{tag}.json"
    provider=get_provider()
    if isinstance(provider,KokoroFrench): provider.check(language)
    if out.exists() and info.exists():
        return out,json.loads(info.read_text())
    if isinstance(provider,Piper): provider.voice=scene.get("voice") or None
    pieces=[]
    for sentence in re.split(r"(?<=[.!?…؟؛;:])\s+|\s+(?=[—–])",scene["text"]):
        words=sentence.split()
        pieces.extend(" ".join(words[i:i+35]) for i in range(0,len(words),35))
    tmp=folder/f"{tag}.tmp.wav"; cues=[]
    try:
        with wave.open(str(tmp),"wb") as dest:
            dest.setparams((1,2,48000,0,"NONE","not compressed"))
            cursor=0
            for i,part in enumerate(pieces):
                raw=folder/f"{tag}-raw.wav"; mod=folder/f"{tag}-mod.wav"
                provider.synthesize(part,language,scene["speaker"],scene["emotion"],raw)
                # Change pitch independently of tempo, then shape presence and pauses.
                filt,pause=(natural_filter if isinstance(provider,KokoroFrench) else expressive_filter)(scene["emotion"],scene["intensity"],scene["pace"],part,i)
                ffmpeg("-i",raw,"-af",filt,"-ac","1","-c:a","pcm_s16le",mod)
                with wave.open(str(mod),"rb") as source:
                    frames=source.readframes(source.getnframes())
                start=cursor; cursor+=len(frames)//2; dest.writeframes(frames)
                cues.append({"start":start/48000,"end":cursor/48000,"text":part})
                if i<len(pieces)-1:
                    n=round(pause*48000); dest.writeframes(b"\0\0"*n); cursor+=n
                raw.unlink(missing_ok=True); mod.unlink(missing_ok=True)
        if not cues: raise RuntimeError("No audio cues")
        os.replace(tmp,out)
        atomic_text(info,json.dumps(cues,ensure_ascii=False))
    finally:
        tmp.unlink(missing_ok=True)
        for suffix in ("-raw.wav","-mod.wav"):
            (folder/f"{tag}{suffix}").unlink(missing_ok=True)
    return out,cues

