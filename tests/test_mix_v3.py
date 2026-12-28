"""Regression tests for the actual regression: quiet stems and missing automatic ambience."""
import array
import json
import math
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest.mock import patch
from app import config
from app.providers.ambience import RATE, choose_ambience, resolve, rms, write_track
from app.providers.common import run
from app.providers.llm import scenes
from app.providers.tts import expressive_filter
from app.providers.video import VideoProvider, preview_mix
from app.providers.image import make_image

def read_pcm(path):
    data=array.array("h")
    with wave.open(str(path),"rb") as w: data.frombytes(w.readframes(w.getnframes()))
    return data

class MixV3(unittest.TestCase):
    def test_auto_and_legacy_silence(self):
        with patch.dict(os.environ,{"LLM_PROVIDER":"rules"}):
            result,_=scenes("Il pleuvait.\n\nIl avait très peur !\n\nLe soleil se levait.")
        self.assertEqual(result[0]["ambience"],"rain")
        self.assertEqual(result[1]["ambience"],"suspense")
        self.assertGreaterEqual(result[1]["intensity"],.9)
        self.assertEqual(resolve({"ambience":"none","text":"مطر"})[0],"rain")
        self.assertEqual(resolve({"ambience":"none","ambience_mode":"manual","text":"pluie"})[0],"none")
        self.assertEqual(resolve({"ambience":"none","ambience_mode":"ai","text":"pluie"})[0],"none")
        self.assertEqual(choose_ambience("كان يسمع خطوات في الممر","tendu"),"footsteps")

    def test_gain_is_relative_and_not_source_level(self):
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)),patch.dict(os.environ,{"AMBIENCE_CROSSFADE":"0"}):
            folder=Path(d)/"assets/ambience";folder.mkdir(parents=True)
            # Quiet custom wave (RMS ~= 35) previously became nearly silent at 20%.
            with wave.open(str(folder/"rain.wav"),"wb") as w:
                w.setparams((1,2,RATE,0,"NONE","not compressed"))
                w.writeframes(array.array("h",(round(50*math.sin(2*math.pi*550*i/RATE)) for i in range(RATE))).tobytes())
            out=Path(d)/"bed.wav"
            report=write_track(out,[({"ambience":"rain","ambience_volume":.2},RATE,6000)])
            self.assertAlmostEqual(rms(read_pcm(out)),1200,delta=20)
            self.assertAlmostEqual(report[0]["relative_db"],-13.98,delta=.1)

    def test_dramatic_profiles(self):
        anger,ap=expressive_filter("en_colere",1,1,"Stop !",0)
        sadness,sp=expressive_filter("triste",1,1,"Adieu…",0)
        self.assertGreater(sp,ap+.35)
        self.assertNotEqual(anger,sadness)
        self.assertIn("g=7.00",anger)
        self.assertIn("g=-5.00",sadness)

    def test_actual_pitch_and_speed(self):
        # A non-musical sine test signal makes the independent pitch/tempo DSP measurable.
        with tempfile.TemporaryDirectory() as d:
            root=Path(d);src=root/"tone.wav"
            run(["ffmpeg","-v","error","-y","-f","lavfi","-i","sine=frequency=400:sample_rate=48000:duration=2",src])
            results={}
            for emotion in ("heureux","triste"):
                dst=root/(emotion+".wav");filt,_=expressive_filter(emotion,1,1,"phrase",0)
                run(["ffmpeg","-v","error","-y","-i",src,"-af",filt,"-c:a","pcm_s16le",dst])
                pcm=read_pcm(dst);window=pcm[RATE//4:RATE*3//4]
                hz=sum(a<=0<b for a,b in zip(window,window[1:]))*2
                results[emotion]=(len(pcm)/RATE,hz)
            self.assertGreater(results["triste"][0],results["heureux"][0]*1.3)
            self.assertGreater(results["heureux"][1],results["triste"][1]*1.35)
            print("Measured pitch/tempo:",results)

    def test_decoded_mp4_pause_contains_ambience(self):
        # Synthetic speech fixture with a deliberately silent middle second.
        # Decode the FINAL AAC stream and compare silence vs. ambience, not just file existence.
        with tempfile.TemporaryDirectory() as d,patch.object(config,"DATA",Path(d)):
            root=Path(d);voice=root/"voice.wav"
            a=array.array("h",(round(7000*math.sin(2*math.pi*400*i/RATE)) if i<RATE or i>=2*RATE else 0 for i in range(3*RATE)))
            with wave.open(str(voice),"wb") as w:
                w.setparams((1,2,RATE,0,"NONE","not compressed"));w.writeframes(a.tobytes())
            scene={"id":1,"speaker":"narrateur","emotion":"tendu","text":"La pluie tombait.","visual_prompt":"rain","ambience":"rain","ambience_mode":"manual","ambience_volume":.25}
            image=make_image(scene,root);cue=[{"text":scene["text"],"start":0,"end":3}]
            def render(s,name):
                out=VideoProvider().render({"title":"Regression"},[(s,voice,image,cue)],root/name)
                wav=root/(name+".wav")
                run(["ffmpeg","-v","error","-y","-i",out,"-vn","-ac","1","-ar",str(RATE),wav])
                pcm=read_pcm(wav)
                return rms(pcm[int(1.25*RATE):int(1.75*RATE)])
            audible=render(scene,"audible")
            silent=render(dict(scene,ambience="none"),"silent")
            self.assertGreater(audible,100)
            self.assertGreater(audible, max(silent*8,100))
            mix=preview_mix(scene,voice,root)
            self.assertGreater(rms(read_pcm(mix)[int(1.25*RATE):int(1.75*RATE)]),100)
            print(f"FINAL AAC ambience in narration pause: {audible:.1f} RMS vs silence {silent:.1f}")
if __name__=="__main__": unittest.main()
