#!/usr/bin/env python3
"""Activate staged source update only while the original Studio is idle."""
from pathlib import Path
import shutil
import hashlib
import subprocess
import sys
import tempfile
import time

SRC=Path(__file__).resolve().parents[1]
FILES=["app/autopilot.py","app/editorial.py","app/postiz.py","app/static/autopilot.js","README.md",".env.example","app/publication.py","tests/test_publication_cleanup.py","scripts/configure_youtube_cleanup.py","scripts/activate_youtube_lifecycle.py"]
BASE_HASHES={"app/autopilot.py":"09852cc79df1135ee774e0c4825c6268dc3989de","app/editorial.py":"17834f889ca4f208d9dbe07ac9fa10161f7850ed","app/postiz.py":"f7200a5d920ad9319b107e6985f6730ee5e78597","app/static/autopilot.js":"0d5f4de99f7e51c18ff00d217fd88e55a9670ab2","README.md":"e5ad49143f2eb97a4b7ec59bc165ed9c94cf5026",".env.example":"59f6efa80981a5eb42190e1cb2e8e8557e0ea368"}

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
    if len(sys.argv)!=2: raise SystemExit("Usage: activate_youtube_lifecycle.py /chemin/studio")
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
        deadline=time.monotonic()+3*3600
        while True:
            result=subprocess.run(
                compose+["exec","-T","worker","python","-c",CHECK],cwd=dst)
            if result.returncode==0: break
            if result.returncode!=4 or time.monotonic()>=deadline:
                raise RuntimeError("Attente des traitements impossible ou délai dépassé.")
            print("Traitement préservé ; nouvel essai dans 15 secondes.",flush=True)
            time.sleep(15)
        run("stop","web"); web_stopped=True
        run("exec","-T","worker","python","-c",CHECK)
        run("stop","worker")
        backup=Path(tempfile.mkdtemp(prefix="youtube-lifecycle-source-backup-",dir=dst))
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
        run("exec","-T","worker","python","-c","from app.postiz import Postiz; from app.autopilot import Settings, blocks_campaign; assert Settings().postiz_instance=='primary'; assert not blocks_campaign({'state':'review','quarantined':True}); from app.publication import check_publications; from app.editorial import youtube_hashtags; assert youtube_hashtags(['conte'])==['#conte']; print('Publication et nettoyage : OK')")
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
