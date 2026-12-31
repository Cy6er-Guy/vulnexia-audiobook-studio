"""Frame-aligned per-scene rendering, cached clips, two-pass loudness, chapters and SRT."""
import json
import math
import os
import re
import textwrap
import wave
from pathlib import Path
from fractions import Fraction
from .common import ffmpeg, run, key, atomic_text
from .tts import duration
from .ambience import write_track, speech_rms, resolve, dbfs
from .. import config

def timestamp(seconds, srt=False):
    ms=round(seconds*1000); h,ms=divmod(ms,3600000); m,ms=divmod(ms,60000); s,ms=divmod(ms,1000)
    return f"{h:02}:{m:02}:{s:02}"+(f",{ms:03}" if srt else "")

def make_clip(audio,image,folder,previous=None,*,portrait=False):
    width,height=(1080,1920) if portrait else (config.WIDTH,config.HEIGHT)
    canvas_w,canvas_h=(1440,2560) if portrait else (2560,1440)
    fps=config.FPS; frames=max(1,math.ceil(duration(audio)*fps))
    tag=key("clip-v5",audio.name,image.name,previous.name if previous else "",width,height,fps)
    clip=folder/f"{tag}.mp4"
    if not clip.exists():
        tmp=folder/f"{tag}.tmp.mp4"
        # Separate audio avoids accumulating AAC encoder delay per scene.
        vf=(f"scale={canvas_w}:{canvas_h}:force_original_aspect_ratio=increase,crop={canvas_w}:{canvas_h},"
            f"zoompan=z='1+0.07*on/{max(1,frames-1)}':x='iw/2-iw/zoom/2':y='ih/2-ih/zoom/2':d={frames}:s={width}x{height}:fps={fps},"
            "format=yuv420p")
        try:
            args=["-frames:v",str(frames),"-an","-c:v","libx264","-preset","veryfast","-crf","20","-threads",str(config.THREADS),"-r",str(fps),"-fps_mode","cfr",
                  "-video_track_timescale","90000","-movie_timescale","90000",tmp]
            if previous:
                # Cross-dissolve the previous illustration over the beginning of the next scene.
                # No audio or timeline overlap; the incoming scene keeps its full frame count.
                transition=min(.35,frames/fps/2)
                graph=(f"[0:v]{vf}[current];"
                       f"[1:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},"
                       f"format=yuva420p,fade=t=out:st=0:d={transition:.4f}:alpha=1[prior];"
                       "[current][prior]overlay=shortest=1,format=yuv420p[v]")
                ffmpeg("-i",image,"-loop","1","-framerate",str(fps),"-i",previous,"-filter_complex_threads",str(config.THREADS),"-filter_complex",graph,"-map","[v]",*args)
            else:
                ffmpeg("-i",image,"-vf",vf+",fade=t=in:st=0:d=0.25",*args)
            os.replace(tmp,clip)
        finally: tmp.unlink(missing_ok=True)
    return clip,frames

def frame_rate_exact(stream,fps=None):
    """Both declared rates must represent the intended rational frame rate."""
    fps=config.FPS if fps is None else fps
    try:
        return all(Fraction(stream[k])==fps for k in ("r_frame_rate","avg_frame_rate"))
    except (KeyError,ValueError,TypeError,ZeroDivisionError):
        return False

def probe_video_clock(path):
    result=run(["ffprobe","-v","error","-select_streams","v:0","-show_entries",
                "stream=r_frame_rate,avg_frame_rate","-of","json",path],timeout=30)
    return json.loads(result.stdout)["streams"][0]

def concat_manifest(clips,fps):
    # The concat demuxer works in microseconds. Round cumulative boundaries,
    # not individual durations, to avoid drift across thousands of scenes.
    frame=0; lines=[]
    for path,count in clips:
        start=round(frame*1_000_000/fps)
        frame+=count
        end=round(frame*1_000_000/fps)
        lines.append(f"file '{path.name}'\nduration {(end-start)/1_000_000:.6f}\n")
    return "".join(lines)

def normalize_video_clock(source,destination):
    """Repair video timing only; keep AAC, chapter metadata and source intact."""
    if Path(source).resolve()==Path(destination).resolve():
        raise ValueError("Source et destination doivent être distinctes.")
    run(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-i",source,
         "-map","0:v:0","-map","0:a:0","-map_metadata","0","-map_chapters","0",
         "-vf",f"fps={config.FPS}","-fps_mode","cfr","-c:v","libx264",
         "-preset","veryfast","-crf","20","-threads",str(config.THREADS),
         "-video_track_timescale","90000","-movie_timescale","90000",
         "-c:a","copy","-movflags","+faststart",destination],timeout=config.JOB_TIMEOUT)
    if not frame_rate_exact(probe_video_clock(destination)):
        raise ValueError("Fréquence d'image non conforme après normalisation.")


def meta_escape(s):
    return str(s).replace("\\","\\\\").replace("=","\\=").replace(";","\\;").replace("#","\\#").replace("\n"," ").replace("\r"," ")

MIX_VERSION=4

def mix_tracks(narration,ambience,output,timeout=None):
    run(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-i",narration,"-i",ambience,
         "-filter_complex","[0:a][1:a]amix=inputs=2:duration=first:normalize=0,alimiter=limit=0.95:level=0:latency=1[a]",
         "-map","[a]","-c:a","pcm_s16le",output],timeout=timeout or config.COMMAND_TIMEOUT)

def preview_mix(scene,audio,folder):
    """Bounded 30s voice+ambience preview; shared gain calculation and mixer."""
    import tempfile
    from .ambience import asset
    name,volume=resolve(scene)
    stamp=asset(name).stat().st_mtime_ns if name!="none" and volume else 0
    tag=key("mix-preview-v4",audio.name,name,volume,stamp,os.getenv("AMBIENCE_CROSSFADE","0.6"),os.getenv("LOUDNESS_LUFS","-16"))
    out=folder/f"{tag}.wav"
    if out.exists(): return out
    with tempfile.TemporaryDirectory(dir=folder,prefix=".mix-preview-") as d:
        d=Path(d);voice=d/"voice.wav";bed=d/"bed.wav";mixed=d/"mixed.wav";preview=d/"preview.wav"
        with wave.open(str(audio),"rb") as a: raw=a.readframes(min(a.getnframes(),48000*30))
        with wave.open(str(voice),"wb") as w:
            w.setparams((1,2,48000,0,"NONE","not compressed"));w.writeframes(raw)
        write_track(bed,[(scene,len(raw)//2,speech_rms(raw))])
        mix_tracks(voice,bed,mixed)
        ffmpeg("-i",mixed,"-af",f"loudnorm=I={float(os.getenv('LOUDNESS_LUFS','-16'))}:TP=-1.5:LRA=11","-ar","48000","-ac","1","-c:a","pcm_s16le",preview)
        os.replace(preview,out)
    return out

class VideoProvider:
    def render(self,project,entries,folder,progress=lambda i:None):
        folder.mkdir(parents=True,exist_ok=True)
        clips=[]; cues=[]; chapters=[]; timeline=[]; cursor=0; previous=None
        combined=folder/"combined.tmp.wav"; concat=folder/"concat.tmp.txt"; metadata=folder/"chapters.tmp.ffmeta"
        final=folder/"video.mp4"; temporary=folder/"video.tmp.mp4"
        ambience=folder/"ambience.tmp.wav"; mixed=folder/"mixed.tmp.wav"; corrected=folder/"video.cfr.tmp.mp4"
        try:
            with wave.open(str(combined),"wb") as w:
                w.setparams((1,2,48000,0,"NONE","not compressed"))
                for i,(scene,audio,image,scene_cues) in enumerate(entries):
                    clip,frames=make_clip(audio,image,folder,previous,portrait=project.get("visual_orientation")=="portrait"); clips.append((clip,frames)); previous=image
                    samples=round(frames/config.FPS*48000)
                    with wave.open(str(audio),"rb") as a: raw=a.readframes(a.getnframes())
                    timeline.append((scene,samples,speech_rms(raw)))
                    w.writeframes(raw+b"\0\0"*max(0,samples-len(raw)//2))
                    start=cursor/48000; cursor+=samples; end=cursor/48000
                    cues.extend(dict(text=c["text"],start=start+c["start"],end=start+c["end"]) for c in scene_cues)
                    chapters.append({"title":f"Scène {scene['id']} – {scene['speaker']}","start":start,"end":end})
                    progress(i+1)
            # Narration remains frame aligned. Only background ambience crossfades.
            source=combined
            # Always resolve the actual scene policy, even for a pre-v3 project.
            has_ambience=any(name!="none" and volume>0 for name,volume in (resolve(s) for s,_,_ in timeline))
            mix_report=write_track(ambience,timeline) if has_ambience else [
                {"scene_id":s["id"],"ambience":resolve(s)[0],"volume":resolve(s)[1],"voice_dbfs":dbfs(v),
                 "ambience_dbfs":None,"relative_db":None} for s,_,v in timeline]
            if has_ambience:
                mix_tracks(combined,ambience,mixed,config.JOB_TIMEOUT)
                source=mixed
            concat.write_text(concat_manifest(clips,config.FPS))
            metadata.write_text(";FFMETADATA1\n"+"title="+meta_escape(project["title"])+"\n"+"".join(
                f"[CHAPTER]\nTIMEBASE=1/1000\nSTART={round(c['start']*1000)}\nEND={round(c['end']*1000)}\ntitle={meta_escape(c['title'])}\n" for c in chapters))
            target=float(os.getenv("LOUDNESS_LUFS","-16"))
            baseline=f"loudnorm=I={target}:TP=-1.5:LRA=11"
            measure=run(["ffmpeg","-hide_banner","-nostdin","-i",source,"-af",baseline+":print_format=json","-f","null","-"],timeout=config.JOB_TIMEOUT)
            report=json.loads(re.findall(r'\{[^{}]+\}',measure.stderr.decode())[-1])
            af=baseline
            if all(math.isfinite(float(report[k])) for k in ("input_i","input_tp","input_lra","input_thresh","target_offset")):
                af+=f":measured_I={report['input_i']}:measured_TP={report['input_tp']}:measured_LRA={report['input_lra']}:measured_thresh={report['input_thresh']}:offset={report['target_offset']}:linear=true"
            run(["ffmpeg","-hide_banner","-loglevel","error","-nostdin","-y","-f","concat","-safe","1","-i",concat,"-i",source,"-i",metadata,
                 "-map","0:v:0","-map","1:a:0","-map_metadata","2","-map_chapters","2","-c:v","copy","-af",af,"-ar","48000","-ac","2","-c:a","aac","-b:a","192k","-video_track_timescale","90000","-movie_timescale","90000","-movflags","+faststart",temporary],timeout=config.JOB_TIMEOUT)
            if not frame_rate_exact(probe_video_clock(temporary)):
                normalize_video_clock(temporary,corrected)
                os.replace(corrected,temporary)
            srt="\n".join(f"{i}\n{timestamp(c['start'],True)} --> {timestamp(c['end'],True)}\n{chr(10).join(textwrap.wrap(c['text'],width=28 if project.get("visual_orientation")=="portrait" else 44))}\n" for i,c in enumerate(cues,1))
            atomic_text(folder/"subtitles.srt",srt)
            chapter_text="\n".join(f"{timestamp(c['start'])} {c['title']}" for c in chapters)
            atomic_text(folder/"chapters.txt",chapter_text+"\n")
            atomic_text(folder/"chapters.ffmeta",metadata.read_text())
            atomic_text(folder/"metadata.json",json.dumps({"title":project["title"],"description":project["title"]+"\n\n"+chapter_text,"chapters":chapters,"duration_seconds":cursor/48000,"loudness_target":target,"audio_mix":{"version":MIX_VERSION,"ambience_mixed":has_ambience,"scenes":mix_report}},ensure_ascii=False,indent=2))
            os.replace(temporary,final)
        finally:
            for p in (combined,concat,metadata,temporary,ambience,mixed,corrected): p.unlink(missing_ok=True)
        return final

