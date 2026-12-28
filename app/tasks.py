"""RQ entry point. Every completed artifact is content-addressed and reusable."""
from . import db
from .providers.llm import scenes
from .providers.tts import make_audio
from .providers.image import make_image
from .providers.video import VideoProvider

def execute(pid, token, operation, scene_id=None, component=None):
    def update(**values):
        def mutate(p):
            if p["job_id"]!=token: raise RuntimeError("Superseded job")
            p.update(values)
        return db.change(pid,mutate)
    p=db.get(pid)
    if p["job_id"]!=token: return
    if p["status"]=="ready": return
    update(status="running",error=None)
    try:
        if operation=="analyze":
            result,warnings=scenes(p["text"],p["language"],lambda i,n:update(progress=round(i/n*95)))
            update(scenes=result,warnings=warnings,rendered=False)
        elif operation=="retry_annotation":
            result,warnings=scenes("",p["language"],lambda i,n:update(progress=round(i/n*95)),existing=p["scenes"])
            changed=any(old.get("annotation_provider")=="rules" and new.get("annotation_provider") in ("google_ai","workspace") for old,new in zip(p["scenes"],result))
            update(scenes=result,warnings=warnings,rendered=p["rendered"] and not changed)
        elif operation in ("scene","render"):
            selected=[s for s in p["scenes"] if operation=="render" or s["id"]==scene_id]
            if not selected: raise ValueError("No matching scenes")
            entries=[]
            for i,s in enumerate(selected):
                folder=db.root(pid)/"cache"
                a,cues=make_audio(s,p["language"],folder) if component!="image" else (None,None)
                im=make_image(s,folder) if component!="audio" else None
                if operation=="render": entries.append((s,a,im,cues))
                update(progress=round((i+1)/len(selected)*(65 if operation=="render" else 95)))
            if operation=="render":
                VideoProvider().render(p,entries,db.root(pid)/"output",lambda i:update(progress=65+round(i/len(entries)*28)))
                update(rendered=True)
        else: raise ValueError("Unknown operation")
        update(status="ready",progress=100,error=None)
    except Exception as exc:
        # Keep job reserved while RQ retries; API reconciles terminal failure.
        update(status="retrying",error=str(exc)[:1800])
        raise
