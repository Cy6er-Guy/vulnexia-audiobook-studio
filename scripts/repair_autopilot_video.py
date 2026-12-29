"""Repair the timing of an existing local preview, never publish or re-write its story."""
import argparse
import os
import shutil
import sys
import tempfile
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))

from app import autopilot as a, db
from app.editorial import metadata, thumbnail
from app.providers.video import frame_rate_exact, normalize_video_clock, probe_video_clock

def repair(ident):
    if any(c["settings"]["enabled"] for c in a.campaigns()):
        raise ValueError("Mettre toutes les chaînes en pause.")
    rows=a.history(1000)
    if any(r["state"] in a.ACTIVE for r in rows):
        raise ValueError("Attendre la fin des cycles actifs.")
    r=next((x for x in rows if x["id"]==ident),None)
    if (not r or r["state"]!="review" or not r.get("preview") or r.get("post_id")
        or r["settings"]["publication"]!="local" or r.get("kind")!="long"
        or r.get("artifact")!="video.mp4" or not r.get("project")
        or not (r.get("error") or "").startswith("ValueError: Fréquence d'image non conforme")):
        raise ValueError("Seul un test local classique bloqué sur la fréquence d'image est réparable.")
    annotations=r.get("annotation_report") or {}
    if not annotations.get("total") or annotations["total"]!=annotations.get("validated") or annotations.get("reasons"):
        raise ValueError("Annotations IA non validées.")
    p=db.get(r["project"])
    if p["status"]!="ready" or not p.get("rendered"):
        raise ValueError("Le projet doit être rendu et disponible.")
    folder=db.root(p["id"])/"output"
    source=folder/"video.mp4"
    if not source.is_file(): raise ValueError("Vidéo d'origine introuvable.")
    print("Fréquence d'origine :",probe_video_clock(source),flush=True)
    s=r["settings"]
    with tempfile.TemporaryDirectory(dir=folder,prefix=".repair-fps-") as directory:
        fixed=Path(directory)/"video.mp4"
        if frame_rate_exact(probe_video_clock(source)):
            shutil.copy2(source,fixed)
        else:
            normalize_video_clock(source,fixed)
        report=a.validate(fixed,s["long_seconds"],False)
        print("Contrôles techniques :",report,flush=True)
        seo=metadata(p,s,False)
        cover=Path(directory)/"thumbnail.jpg"
        thumbnail(fixed,cover,seo["title"],False)
        thumb=folder/("thumbnail-"+ident+".jpg")
        backup=folder/("video.before-fps-"+ident+".mp4")
        if not backup.exists(): shutil.copy2(source,backup)
        os.replace(fixed,source)
        os.replace(cover,thumb)
        a.update(ident,state="validated",report=report,seo=seo,thumbnail=thumb.name,error=None)
    print("Test local validé. Vidéo d'origine conservée :",backup.name,flush=True)

if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("run_id")
    args=parser.parse_args()
    try: repair(args.run_id)
    except Exception as e:
        print("Réparation interrompue :",type(e).__name__,str(e)[:400],file=sys.stderr)
        sys.exit(1)
