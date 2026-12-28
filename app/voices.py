"""Official Piper catalogue, installed model discovery and asynchronous installation."""
import json
import os
import re
import sys
import time
import tempfile
import urllib.request
from . import config
from .providers.common import run, atomic_text

INDEX="https://huggingface.co/rhasspy/piper-voices/resolve/main/voices.json"
DEFAULTS={"fr":"fr_FR-siwis-medium","en":"en_US-ljspeech-medium","ar":"ar_JO-kareem-medium"}
NAME=re.compile(r"^[a-z]{2,3}_[A-Z]{2,4}-[A-Za-z0-9_-]+-(?:x_low|low|medium|high)$")

def valid_name(name):
    return isinstance(name,str) and NAME.fullmatch(name) is not None

def installed():
    if not config.MODELS.exists(): return []
    return sorted(p.stem for p in config.MODELS.glob("*.onnx")
                  if valid_name(p.stem) and p.is_file() and p.stat().st_size>0
                  and p.with_suffix(".onnx.json").is_file() and p.with_suffix(".onnx.json").stat().st_size>0)

def default_voice(language,speaker):
    name=os.getenv("PIPER_VOICE_"+language.upper()) or DEFAULTS.get(language,"")
    if speaker.casefold() not in ("narrateur","narrator","الراوي"):
        name=os.getenv("PIPER_CHARACTER_"+language.upper()) or name
    return name

def catalogue(refresh=False):
    config.DATA.mkdir(parents=True,exist_ok=True)
    cache=config.DATA/"piper-voices.json"; raw=None; stale=False
    if cache.exists():
        try: raw=json.loads(cache.read_text())
        except (ValueError,OSError): pass
    if refresh or raw is None or time.time()-cache.stat().st_mtime>86400:
        try:
            with urllib.request.urlopen(INDEX,timeout=12) as response:
                data=response.read(5_000_001)
            if len(data)>5_000_000: raise ValueError("Oversized catalogue")
            fresh=json.loads(data)
            if not isinstance(fresh,dict) or not fresh: raise ValueError("Invalid catalogue")
            atomic_text(cache,json.dumps(fresh));raw=fresh
        except Exception: stale=True
    if not isinstance(raw,dict): raw={}
    local=set(installed()); items=[]
    for name in sorted(set(raw)|local|set(DEFAULTS.values())):
        if not valid_name(name): continue
        metadata=raw.get(name,{})
        if not isinstance(metadata,dict): metadata={}
        lang=metadata.get("language",{})
        if not isinstance(lang,dict): lang={}
        filedata=metadata.get("files",{})
        size=sum(v.get("size_bytes",0) for k,v in filedata.items() if isinstance(v,dict) and k.endswith(".onnx")) if isinstance(filedata,dict) else 0
        items.append({"id":name,"language":lang.get("family",name.split("_")[0]),"language_name":lang.get("name_english",name.split("_")[0]),
                      "quality":metadata.get("quality",name.rsplit("-",1)[-1]),"installed":name in local,
                      "size_bytes":size,"official":name in raw or name in DEFAULTS.values()})
    return {"items":items,"stale":stale,"source":INDEX}

def install(name):
    """Stage downloads on same filesystem; only a complete pair becomes visible."""
    if not valid_name(name): raise ValueError("Nom de voix invalide.")
    if name in installed(): return
    config.MODELS.mkdir(parents=True,exist_ok=True)
    import fcntl
    with (config.MODELS/("."+name+".lock")).open("a") as lock:
        fcntl.flock(lock,fcntl.LOCK_EX)
        if name in installed(): return
        with tempfile.TemporaryDirectory(prefix=".download-",dir=config.MODELS) as tmp:
            from pathlib import Path
            run([sys.executable,"-m","piper_tts.download_voices","--data-dir",tmp,name],timeout=int(os.getenv("VOICE_INSTALL_TIMEOUT","900")))
            src=Path(tmp)/f"{name}.onnx"; cfg=Path(tmp)/f"{name}.onnx.json"
            if not src.is_file() or src.stat().st_size==0 or not cfg.is_file(): raise RuntimeError("Téléchargement Piper incomplet.")
            json.loads(cfg.read_text())
            os.replace(cfg,config.MODELS/cfg.name);os.replace(src,config.MODELS/src.name)

def job_id(name): return "voice-"+name
def job_status(name):
    if name in installed(): return "installed"
    from .queueing import queue
    from rq.job import Job
    from rq.exceptions import NoSuchJobError
    try:
        job=Job.fetch(job_id(name),connection=queue().connection); status=job.get_status(refresh=True)
        return getattr(status,"value",status)
    except NoSuchJobError: return "available"

def enqueue_install(name):
    if not valid_name(name): raise ValueError("Nom de voix invalide.")
    if name in installed(): return {"id":name,"status":"installed"}
    if not any(x["id"]==name and x["official"] for x in catalogue()["items"]): raise ValueError("Voix absente du catalogue officiel.")
    from .queueing import queue
    from rq.job import Job
    from rq.exceptions import NoSuchJobError
    q=queue()
    with q.connection.lock("install:"+name,timeout=15,blocking_timeout=5):
        try:
            j=Job.fetch(job_id(name),connection=q.connection)
            status=j.get_status(refresh=True); status=getattr(status,"value",status)
            if status in ("queued","started","deferred","scheduled"): return {"id":name,"status":status}
            j.delete()
        except NoSuchJobError: pass
        q.enqueue(install,name,job_id=job_id(name),job_timeout=int(os.getenv("VOICE_INSTALL_TIMEOUT","900"))+60,result_ttl=86400,failure_ttl=604800)
    return {"id":name,"status":"queued"}

if __name__=="__main__":
    for name in sys.argv[1:]:
        if name: install(name)
