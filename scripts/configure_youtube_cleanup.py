#!/usr/bin/env python3
"""Configure the public Data API key, preserving unrelated secrets and active jobs."""
import getpass
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time

def main():
    root=Path(__file__).resolve().parents[1]
    path=root/".env"
    if not path.is_file() or path.is_symlink(): raise SystemExit(".env absent ou non régulier.")
    key=getpass.getpass("Clé YouTube Data API v3 (masquée) : ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{20,100}",key): raise SystemExit("Clé invalide.")
    enabled=input("Supprimer les MP4 après confirmation et 24h ? [oui/N] ").strip().lower()=="oui"
    old=path.read_text()
    values={"YOUTUBE_DATA_API_KEY":key,"PUBLISHED_VIDEO_CLEANUP":"1" if enabled else "0"}
    body="\n".join(line for line in old.splitlines() if not any(re.match(r"^\s*(?:export\s+)?"+k+r"\s*=",line) for k in values))
    body+="\n"+"\n".join(k+"="+v for k,v in values.items())+"\n"
    backup=root/(".env.before-youtube-cleanup."+str(time.time_ns()))
    with os.fdopen(os.open(backup,os.O_WRONLY|os.O_CREAT|os.O_EXCL,0o600),"w") as f: f.write(old)
    fd,tmp=tempfile.mkstemp(prefix=".env.cleanup-",dir=root)
    try:
        with os.fdopen(fd,"w") as f: f.write(body)
        os.replace(tmp,path)
    finally:
        if os.path.exists(tmp): os.unlink(tmp)
    print("Clé enregistrée (non affichée). Sauvegarde :",backup.name,flush=True)
    subprocess.run(["docker","compose","-f","docker-compose.yml","-f","compose.source.yml",
                    "up","-d","--no-deps","--no-build","--force-recreate","autopilot"],cwd=root,check=True)
    print("Planificateur recréé ; worker et Postiz non redémarrés. La clé sera vérifiée au prochain contrôle.")
if __name__=="__main__": main()
