"""CPU voice providers and scene/utterance-level prosody."""
from abc import ABC, abstractmethod
import os
import re
import shlex
import wave
from pathlib import Path
from .common import run, ffmpeg, key, atomic_text
from .. import config

PROSODY = {
 "neutre":(1,0,.24,0), "heureux":(1.12,2,.16,2), "nerveux":(1.22,1,.12,3),
 "triste":(.86,-2,.42,-3), "en_colere":(1.12,1,.16,4), "tendu":(.92,-1,.36,1),
 "sarcastique":(.90,1,.35,0)
}
class TTSProvider(ABC):
    @abstractmethod
    def synthesize(self, text, language, speaker, emotion, output): ...

class Piper(TTSProvider):
    def synthesize(self,text,language,speaker,emotion,output):
        base={"fr":"fr_FR-siwis-medium","en":"en_US-ljspeech-medium"}
        model=os.getenv("PIPER_VOICE_"+language.upper(),base.get(language,""))
        # Optional character voice, selected only by administrator.
        if speaker!="narrateur":
            model=os.getenv("PIPER_CHARACTER_"+language.upper(),model)
        path=config.MODELS/(model+".onnx")
        if language=="ar" and not model: return Espeak().synthesize(text,language,speaker,emotion,output)
        if not model or not path.is_file():
            raise RuntimeError("Modèle Piper absent : installer les voix ou sélectionner espeak.")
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
    return {"piper":Piper,"espeak":Espeak,"command":CommandTTS}[name]()

def duration(path):
    with wave.open(str(path),"rb") as w: return w.getnframes()/w.getframerate()

def audio_key(scene, language):
    return key("tts-v2",os.getenv("TTS_PROVIDER","piper"),os.getenv("TTS_CACHE_VERSION","1"),language,scene.get("audio_revision",""),
               {k:scene[k] for k in ("text","speaker","emotion","intensity","pace")})

def make_audio(scene, language, folder):
    import json
    folder.mkdir(parents=True,exist_ok=True)
    tag=audio_key(scene,language); out=folder/f"{tag}.wav"; info=folder/f"{tag}.json"
    if out.exists() and info.exists():
        return out,json.loads(info.read_text())
    provider=get_provider()
    speed,pitch,pause,eq=PROSODY[scene["emotion"]]
    strength=scene["intensity"]; speed=(1+(speed-1)*strength)*scene["pace"]; ratio=2**(pitch*strength/12)
    pieces=[]
    for sentence in re.split(r"(?<=[.!?…؟])\s+|\s+(?=[—–])",scene["text"]):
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
                ffmpeg("-i",raw,"-af",f"aresample=48000,asetrate={round(48000*ratio)},aresample=48000,atempo={speed/ratio:.5f},equalizer=f=2500:t=q:w=1:g={eq*strength:.2f}","-ac","1","-c:a","pcm_s16le",mod)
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
    finally: tmp.unlink(missing_ok=True)
    return out,cues
