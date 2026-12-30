#!/usr/bin/env python3
"""Activate staged source update only while the original Studio is idle."""
from pathlib import Path
import shutil
import hashlib
import subprocess
import sys
import tempfile

SRC=Path(__file__).resolve().parents[1]
FILES=[
    "app/autopilot.py","app/postiz.py","app/main.py","app/static/autopilot.html",
    "app/static/autopilot.js","compose.postiz-secondary.yml",
    "scripts/configure_postiz_secondary.py","scripts/activate_postiz_secondary.py",
    "tests/test_postiz_instances.py",".env.example",".gitignore",".dockerignore","README.md",
]
BASE_HASHES={'app/autopilot.py': '61dcbd208d5cb336b4ac2f43b503291c0711cc59', 'app/postiz.py': 'c2a721df848f9a561f86d1454406b2b27ce9211e', 'app/main.py': 'f08cb0c3ed83242b1421168b1045b98786132119', 'app/static/autopilot.js': 'a310ca6996aee1c888b21460446a7bb6e28fec05', 'app/static/autopilot.html': 'a89bfe29e7cb4fb37b326d583133d00219f31b92', '.env.example': '7401382a887f4c61f33e08ddd5f4735fa474ca4a', '.gitignore': 'a265d3924222f9824a5e334a57515081a3d852e1', '.dockerignore': '6281ed020e651938388f82a02d378e99d4a69006', 'README.md': '2bdd88e5e066e475a42ef1c3e09ef6f0bf2668cf'}

def blob(path):
    data=path.read_bytes()
    return hashlib.sha1(b"blob "+str(len(data)).encode()+b"\0"+data).hexdigest()

CHECK = """
from app import autopilot as a, db, queueing
from rq import Worker
import json
q=queueing.queue()
active=[r["id"] for r in a.history(10000) if r["state"] in a.ACTIVE]
with db.connection() as c:
    active += [p["id"] for p in (json.loads(row[0]) for row in c.execute("SELECT body FROM projects")) if p["status"] in queueing.ACTIVE]
busy=any(w.get_current_job_id() for w in Worker.all(connection=q.connection))
pending=q.count+q.started_job_registry.count+q.scheduled_job_registry.count+q.deferred_job_registry.count
print("Jobs en attente ou démarrés :",pending,"| Cycles/projets actifs :",len(active),"| Worker occupé :",busy)
if active or pending or busy: raise SystemExit(4)
"""

def main():
    if len(sys.argv)!=2: raise SystemExit("Usage: activate_postiz_secondary.py /chemin/studio")
    dst=Path(sys.argv[1]).resolve()
    if dst==SRC or not (dst/"docker-compose.yml").is_file() or not (dst/"compose.source.yml").is_file():
        raise SystemExit("Exécuter depuis l'archive extraite séparément, avec le chemin du Studio installé.")
    for f in FILES:
        if not (SRC/f).is_file(): raise SystemExit("Archive incomplète : "+f)
    for f in FILES:
        if (dst/f).exists() and blob(dst/f) not in {BASE_HASHES.get(f),blob(SRC/f)}:
            raise SystemExit("Fichier local différent de la version prévue, fusion manuelle requise : "+f)
    if not (dst/".env").is_file(): raise SystemExit("Fichier .env absent.")
    compose=["docker","compose","-f",str(dst/"docker-compose.yml"),"-f",str(dst/"compose.source.yml")]
    def run(*args, **kw): return subprocess.run(compose+list(args),cwd=dst,check=True,**kw)
    running=set(run("ps","--services","--filter","status=running",capture_output=True,text=True).stdout.split())
    if not {"web","worker"}.issubset(running):
        raise SystemExit("web et worker doivent être actifs avant cette procédure.")
    # No scheduler enqueue, then check before any interruption of the web service.
    scheduler="autopilot" in running
    web_stopped=False
    copied=False
    backup=None
    absent=[]
    try:
        if scheduler: run("stop","autopilot")
        run("exec","-T","worker","python","-c",CHECK)
        run("stop","web"); web_stopped=True
        run("exec","-T","worker","python","-c",CHECK)
        run("stop","worker")
        backup=Path(tempfile.mkdtemp(prefix="postiz-secondary-source-backup-",dir=dst))
        for f in FILES:
            if (dst/f).exists():
                (backup/f).parent.mkdir(parents=True,exist_ok=True)
                shutil.copy2(dst/f,backup/f)
            else: absent.append(f)
        copied=True
        for f in FILES:
            (dst/f).parent.mkdir(parents=True,exist_ok=True)
            shutil.copy2(SRC/f,dst/f)
        run("up","-d","--no-deps","--no-build","--force-recreate","--wait","web","worker")
        # No publication or changes to configuration while checking imports.
        run("exec","-T","worker","python","-c","from app.postiz import Postiz; from app.autopilot import Settings; assert Settings().postiz_instance=='primary'; print('Routage Postiz : OK')")
        if scheduler: run("up","-d","--no-deps","--no-build","--force-recreate","autopilot")
        print("Activation réussie. Sauvegarde des sources :",backup)
    except (Exception, KeyboardInterrupt) as exc:
        if copied:
            print("Activation interrompue ; restauration des sources.")
            run("stop","web","worker","autopilot")
            for f in FILES:
                if f in absent: (dst/f).unlink(missing_ok=True)
                else: shutil.copy2(backup/f,dst/f)
            run("up","-d","--no-deps","--no-build","--force-recreate","web","worker")
            if scheduler: run("up","-d","--no-deps","--no-build","--force-recreate","autopilot")
        else:
            if web_stopped: run("start","web","worker")
            if scheduler: run("start","autopilot")
        raise SystemExit("Activation non effectuée : attendre la fin des traitements ou vérifier les logs.") from exc

if __name__=="__main__": main()
