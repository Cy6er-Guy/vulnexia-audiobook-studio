"""Run against Compose; defaults to real Piper, not a mock."""
import base64
import json
import os
import tempfile
import time
import urllib.request
from pathlib import Path
import subprocess
import shutil

ARTIFACT_DIR=os.getenv("E2E_ARTIFACT_DIR")
BASE=os.getenv("STUDIO_URL","http://127.0.0.1:8080")
headers={"Content-Type":"application/json"}
if os.getenv("STUDIO_PASSWORD"):
    headers["Authorization"]="Basic "+base64.b64encode((os.getenv("STUDIO_USER","admin")+":"+os.environ["STUDIO_PASSWORD"]).encode()).decode()
def req(path,method="GET",body=None,raw=False):
    data=json.dumps(body).encode() if body is not None else (b"" if method=="POST" else None)
    with urllib.request.urlopen(urllib.request.Request(BASE+path,data,headers,method=method),timeout=30) as r:
        return r.read() if raw else json.load(r)
def wait(path):
    until=time.monotonic()+int(os.getenv("E2E_TIMEOUT","1800"))
    while time.monotonic()<until:
        p=req(path); print(p["status"],p["progress"],flush=True)
        if p["status"]=="ready": return p
        if p["status"]=="failed": raise RuntimeError(p["error"])
        time.sleep(3)
    raise TimeoutError("Job timeout")
def main():
    p=req("/api/projects","POST",{"title":"E2E trois émotions","language":"fr","text":"Le lac était calme.\n\nIl tremblait, nerveux !\n\nElle sourit, heureuse."})
    path="/api/projects/"+p["id"];req(path+"/analyze","POST");p=wait(path)
    assert [s["emotion"] for s in p["scenes"]]==["neutre","nerveux","heureux"]
    req(path+"/scenes/2/image","POST");p=wait(path);assert p["scenes"][1]["image_ready"]
    # Regression: analysis alone must assign an audible ambience. Do not manually
    # populate all scenes, which masked the v2 silent-render bug.
    assert all(s["ambience"]!="none" for s in p["scenes"])
    req(path+"/prosody/auto","POST");p=req(path);assert p["scenes"][1]["intensity"]>=.9
    req(path+"/ambience/auto","POST");p=req(path)
    assert all(s["ambience"]=="auto" and s["effective_ambience"]!="none" for s in p["scenes"])
    scene=p["scenes"][0]
    body={k:scene[k] for k in ("text","speaker","emotion","intensity","pace","visual_prompt","voice","ambience","ambience_volume")}
    body.update(ambience="rain",ambience_volume=.12)
    req(path+f"/scenes/{scene['id']}","PUT",body)
    req(path+"/render","POST");p=wait(path);assert p["rendered"]
    report=req(path+"/download/metadata.json")["audio_mix"]
    assert report["version"]==4 and report["ambience_mixed"], report
    assert all(0 < s["volume"] <= .12 for s in report["scenes"]), report
    assert all(s["ambience_dbfs"] is not None and -25<s["relative_db"]<=-18.4 for s in report["scenes"])
    assert req(path+"/scenes/1/preview/mix",raw=True)[:4]==b"RIFF"
    with tempfile.TemporaryDirectory() as d:
        for name in ("video.mp4","subtitles.srt","chapters.txt","chapters.ffmeta","metadata.json"):
            (Path(d)/name).write_bytes(req(path+"/download/"+name,raw=True))
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_chapters","-of","json",str(Path(d)/"video.mp4")]))
        v=next(s for s in probe["streams"] if s["codec_type"]=="video")
        a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
        assert (v["width"],v["height"],v["r_frame_rate"],a["codec_name"])==(1920,1080,"30/1","aac")
        assert len(probe["chapters"])==3
        if ARTIFACT_DIR:
            target=Path(ARTIFACT_DIR)/"french";target.mkdir(parents=True,exist_ok=True)
            for name in ("video.mp4","subtitles.srt","metadata.json"): shutil.copyfile(Path(d)/name,target/name)
    print("E2E OK with ambience",p["id"])
    if os.getenv("TEST_PIPER")=="piper":
        local=req("/api/voices/installed")["items"]
        assert "ar_JO-kareem-medium" in local
        official=req("/api/voices")["items"]
        assert any(v["id"]=="ar_JO-kareem-low" and v["official"] for v in official)
        vid="ar_JO-kareem-low"
        req(f"/api/voices/{vid}/install","POST")
        until=time.monotonic()+900
        while time.monotonic()<until:
            status=req(f"/api/voices/{vid}/status")["status"];print("voice install",status,flush=True)
            if status=="installed": break
            if status in ("failed","stopped","canceled","finished"): raise RuntimeError(status)
            time.sleep(3)
        else: raise TimeoutError("Voice install timeout")
        assert req(f"/api/voices/{vid}/install","POST")["status"]=="installed"
        a=req("/api/projects","POST",{"title":"Arabic E2E","language":"ar","text":"كان الجو هادئاً.\n\nشعر بالقلق ثم ابتسم."})
        ap="/api/projects/"+a["id"];req(ap+"/analyze","POST");a=wait(ap)
        second=a["scenes"][1];body={k:second[k] for k in ("text","speaker","emotion","intensity","pace","visual_prompt","voice","ambience","ambience_volume")}
        body["voice"]=vid;req(ap+"/scenes/2","PUT",body)
        req(ap+"/render","POST");a=wait(ap);assert a["rendered"]
        assert a["scenes"][1]["voice"]==vid
        arabic=req(ap+"/download/video.mp4",raw=True);assert arabic
        if ARTIFACT_DIR:
            target=Path(ARTIFACT_DIR)/"arabic";target.mkdir(parents=True,exist_ok=True)
            (target/"video.mp4").write_bytes(arabic)
            for name in ("subtitles.srt","metadata.json"): (target/name).write_bytes(req(ap+"/download/"+name,raw=True))
        print("ARABIC PIPER AND VOICE INSTALL OK")
if __name__=="__main__": main()
