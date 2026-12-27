"""Run against Compose; defaults to real Piper, not a mock."""
import base64
import json
import os
import tempfile
import time
import urllib.request
from pathlib import Path
import subprocess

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
    req(path+"/render","POST");p=wait(path);assert p["rendered"]
    with tempfile.TemporaryDirectory() as d:
        for name in ("video.mp4","subtitles.srt","chapters.txt","chapters.ffmeta","metadata.json"):
            (Path(d)/name).write_bytes(req(path+"/download/"+name,raw=True))
        probe=json.loads(subprocess.check_output(["ffprobe","-v","error","-show_streams","-show_chapters","-of","json",str(Path(d)/"video.mp4")]))
        v=next(s for s in probe["streams"] if s["codec_type"]=="video")
        a=next(s for s in probe["streams"] if s["codec_type"]=="audio")
        assert (v["width"],v["height"],v["r_frame_rate"],a["codec_name"])==(1920,1080,"30/1","aac")
        assert len(probe["chapters"])==3
    print("E2E OK",p["id"])
if __name__=="__main__": main()
