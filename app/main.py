from pathlib import Path
import os
import secrets
from typing import Literal
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, db, queueing, voices
from .providers.ambience import LIBRARY, choices, asset, resolve
from .providers.video import preview_mix, MIX_VERSION
from .providers.llm import expressive_levels, google_mode
from .imports import import_text
from .providers.tts import audio_key
from .providers.image import image_key

app=FastAPI(title="Vulnexia Audiobook Studio")
static=Path(__file__).parent/"static"

@app.middleware("http")
async def protection(request:Request,call_next):
    # Optional Basic auth for reverse-proxy/LAN deployments. HTTPS required outside localhost.
    password=os.getenv("STUDIO_PASSWORD","")
    if not password and os.getenv("BIND_IP","0.0.0.0") not in ("127.0.0.1","::1","localhost") and os.getenv("ALLOW_INSECURE_NO_AUTH","0")!="1":
        return JSONResponse({"detail":"Configurer STUDIO_PASSWORD dans .env avant d'exposer le studio, puis recréer les conteneurs."},503)
    if password:
        import base64
        try:
            auth=request.headers.get("authorization","")
            value=base64.b64decode(auth.removeprefix("Basic "),validate=True).decode()
            ok=secrets.compare_digest(value.encode(),(os.getenv("STUDIO_USER","admin")+":"+password).encode())
        except Exception: ok=False
        if not ok: return JSONResponse({"detail":"Authentication required"},401,headers={"WWW-Authenticate":'Basic realm="Audiobook Studio"'})
    # Reject browser cross-site state changes (including Basic auth CSRF).
    if request.method not in ("GET","HEAD","OPTIONS"):
        if request.headers.get("sec-fetch-site") in ("cross-site","same-site"): return JSONResponse({"detail":"Cross-site request rejected"},403)
    return await call_next(request)

@app.exception_handler(KeyError)
async def not_found(request,exc): return JSONResponse({"detail":"Projet ou scène introuvable"},404)
@app.exception_handler(ValueError)
async def bad_request(request,exc): return JSONResponse({"detail":str(exc)},400)

class ProjectInput(BaseModel):
    title:str=Field(min_length=1,max_length=200)
    language:Literal["fr","en","ar"]="fr"
    text:str=Field(min_length=1,max_length=config.MAX_TEXT)

class SceneEdit(BaseModel):
    text:str=Field(min_length=1,max_length=8000)
    speaker:str=Field(min_length=1,max_length=80)
    emotion:Literal["neutre","heureux","nerveux","triste","en_colere","tendu","sarcastique"]
    intensity:float=Field(ge=0,le=1)
    pace:float=Field(ge=.8,le=1.2)
    visual_prompt:str=Field(min_length=1,max_length=1000)
    voice:str|None=Field(default=None,max_length=120)
    ambience:str=Field(default="auto",max_length=40)
    ambience_volume:float=Field(default=.12,ge=0,le=.12)

class VoiceAssignment(BaseModel):
    voice:str|None=Field(default=None,max_length=120)

def validate_voice(voice):
    if voice and voice not in voices.installed(): raise ValueError("Voix non installée.")


@app.get("/")
def index(): return FileResponse(static/"index.html")
app.mount("/static",StaticFiles(directory=static),name="static")

@app.get("/health")
def health():
    return {"ok":True,"queue":bool(queueing.queue().connection.ping()),"llm_provider":google_mode(),"mix_version":MIX_VERSION}

@app.get("/api/voices/installed")
def local_voices():
    return {"items":voices.installed(),"provider":os.getenv("TTS_PROVIDER","piper")}

@app.get("/api/voices")
def voice_catalogue(refresh:bool=False): return voices.catalogue(refresh)

@app.post("/api/voices/{name}/install",status_code=202)
def voice_install(name:str): return voices.enqueue_install(name)

@app.get("/api/voices/{name}/status")
def voice_status(name:str):
    if not voices.valid_name(name): raise ValueError("Nom de voix invalide.")
    return {"id":name,"status":voices.job_status(name)}

@app.get("/api/ambience")
def ambience_list(): return {"items":choices()}

@app.get("/api/ambience/{name}/preview")
def ambience_preview(name:str): return FileResponse(asset(name),media_type="audio/wav")

@app.get("/api/projects")
def projects(offset:int=Query(0,ge=0),limit:int=Query(20,ge=1,le=100)): return db.listing(offset,limit)

@app.post("/api/projects",status_code=201)
def create(body:ProjectInput):
    if not body.text.strip(): raise ValueError("Texte vide.")
    return db.create(body.title,body.language,body.text)

@app.post("/api/import",status_code=201)
async def upload(file:UploadFile=File(...),title:str=Form(...),language:Literal["fr","en","ar"]=Form("fr")):
    data=await file.read(config.MAX_UPLOAD+1)
    if len(data)>config.MAX_UPLOAD: raise HTTPException(413,"Fichier trop volumineux.")
    try: content=import_text(file.filename or "",data)
    except Exception as exc: raise HTTPException(400,"Import impossible : "+str(exc)[:200]) from exc
    return create(ProjectInput(title=title,language=language,text=content))

@app.get("/api/projects/{pid}")
def project(pid:str):
    try: p=queueing.reconcile(pid)
    except KeyError: raise
    except Exception: p=db.get(pid)
    folder=db.root(pid)/"cache"
    for s in p["scenes"]:
        s.setdefault("voice",None);s["ambience_volume"]=resolve(s)[1]
        if "ambience" not in s or (s["ambience"]=="none" and not s.get("ambience_mode")): s["ambience"]="auto"
        s["effective_ambience"]=resolve(s)[0]
        tag=audio_key(s,p["language"]); s["audio_ready"]=(folder/f"{tag}.wav").exists() and (folder/f"{tag}.json").exists()
        s["image_ready"]=(folder/f"{image_key(s)}.png").exists()
    p.pop("text",None)
    if p.get("rendered"):
        try:
            import json
            report=json.loads((db.root(pid)/"output"/"metadata.json").read_text()).get("audio_mix",{})
            p["mix_report"]=report
            if report.get("version")!=MIX_VERSION: p["render_warning"]="Ancien mix audio : relancer le rendu pour bénéficier du mixage v4 (ambiance 12 % maximum)."
        except (OSError,ValueError): p["render_warning"]="Rapport de mix non disponible : relancer le rendu."
    return p

@app.post("/api/projects/{pid}/analyze",status_code=202)
def analyze(pid:str): return queueing.enqueue(pid,"analyze")
@app.post("/api/projects/{pid}/retry-annotation",status_code=202)
def retry_annotation(pid:str):
    if google_mode() not in ("google_ai","workspace"): raise ValueError("Google AI ou Workspace doit être configuré.")
    return queueing.enqueue(pid,"retry_annotation")
@app.post("/api/projects/{pid}/render",status_code=202)
def render(pid:str): return queueing.enqueue(pid,"render")
@app.post("/api/projects/{pid}/retry",status_code=202)
def retry(pid:str):
    p=queueing.reconcile(pid)
    if p["status"]!="failed" or not p["operation"]: raise ValueError("Aucune opération échouée.")
    op=p["operation"]; return queueing.enqueue(pid,op["kind"],op["scene_id"],op["component"])

@app.put("/api/projects/{pid}/scenes/{sid}")
def edit(pid:str,sid:int,body:SceneEdit):
    queueing.reconcile(pid)
    validate_voice(body.voice)
    if body.ambience not in LIBRARY: raise ValueError("Ambiance inconnue.")
    def mutate(p):
        if p["status"] in queueing.ACTIVE: raise ValueError("Traitement en cours.")
        s=next((x for x in p["scenes"] if x["id"]==sid),None)
        if s is None: raise KeyError(sid)
        values=body.model_dump(exclude_unset=True)
        if "ambience" in values: values["ambience_mode"]="manual"
        if any(s.get(k)!=v for k,v in values.items()):
            s.update(values); p["rendered"]=False
    db.change(pid,mutate); return {"ok":True}

@app.post("/api/projects/{pid}/prosody/auto")
def automatic_prosody(pid:str):
    queueing.reconcile(pid)
    def mutate(p):
        if p["status"] in queueing.ACTIVE: raise ValueError("Traitement en cours.")
        for s in p["scenes"]:
            intensity,pace=expressive_levels(s["text"],s["emotion"])
            s.update(intensity=intensity,pace=pace)
        p["rendered"]=False
    db.change(pid,mutate);return {"ok":True}

@app.post("/api/projects/{pid}/ambience/auto")
def automatic_ambience(pid:str):
    queueing.reconcile(pid)
    def mutate(p):
        if p["status"] in queueing.ACTIVE: raise ValueError("Traitement en cours.")
        for s in p["scenes"]:
            # Explicitly requested bulk action; do not touch text, voice, or emotion.
            s.update(ambience="auto",ambience_mode="manual",ambience_volume=.12)
        p["rendered"]=False
    db.change(pid,mutate);return {"ok":True}

@app.put("/api/projects/{pid}/scenes/{sid}/character-voice")
def character_voice(pid:str,sid:int,body:VoiceAssignment):
    queueing.reconcile(pid);validate_voice(body.voice)
    def mutate(p):
        if p["status"] in queueing.ACTIVE: raise ValueError("Traitement en cours.")
        scene=next((x for x in p["scenes"] if x["id"]==sid),None)
        if scene is None: raise KeyError(sid)
        for s in p["scenes"]:
            if s["speaker"].casefold()==scene["speaker"].casefold():
                if s.get("voice")!=body.voice: s["voice"]=body.voice;p["rendered"]=False
    db.change(pid,mutate);return {"ok":True}

@app.post("/api/projects/{pid}/scenes/{sid}/{component}",status_code=202)
def regenerate(pid:str,sid:int,component:Literal["audio","image","both"]):
    return queueing.enqueue(pid,"scene",sid,component)

@app.get("/api/projects/{pid}/scenes/{sid}/preview/{component}")
def preview(pid:str,sid:int,component:Literal["audio","image","mix"]):
    p=db.get(pid); s=next((x for x in p["scenes"] if x["id"]==sid),None)
    if s is None: raise KeyError(sid)
    name=audio_key(s,p["language"])+".wav" if component in ("audio","mix") else image_key(s)+".png"
    path=db.root(pid)/"cache"/name
    if not path.is_file(): raise HTTPException(404,"Prévisualisation indisponible.")
    if component=="mix": path=preview_mix(s,path,path.parent)
    return FileResponse(path)

@app.get("/api/projects/{pid}/download/{name}")
def download(pid:str,name:Literal["video.mp4","subtitles.srt","chapters.txt","chapters.ffmeta","metadata.json"]):
    p=db.get(pid); path=db.root(pid)/"output"/name
    if not p["rendered"] or not path.is_file(): raise HTTPException(404,"Rendu indisponible ou obsolète.")
    return FileResponse(path,filename=name)

# The existing authentication middleware also protects the autonomous workflows.
from . import autopilot
from .postiz import Postiz, instance_info, instance_options

@app.get("/autopilot")
def autopilot_page(): return FileResponse(static/"autopilot.html")

@app.get("/api/autopilot")
def autopilot_state(campaign:str="default"):
    from .editorial import insight
    rows=autopilot.history(100,campaign)
    current=autopilot.settings(campaign)
    postiz=instance_info(current["postiz_instance"])
    return {"settings":current,"runs":rows,"campaigns":autopilot.campaigns(),
            "plan":autopilot.weekly_plan(current,campaign), "stories":autopilot.stories(campaign),
            "insights":insight([r for r in autopilot.history(1000,campaign) if r["settings"].get("channel")==current["channel"] and r["settings"].get("postiz_instance","primary")==current["postiz_instance"]]),"postiz_configured":postiz["configured"],
            "postiz_instances":instance_options(),"postiz_url":postiz["public_url"],"postiz_port": "45678" if current["postiz_instance"]=="primary" else "45679"}

@app.post("/api/autopilot/stories",status_code=201)
def autopilot_add_story(body:autopilot.StoryInput,campaign:str="default"):
    return autopilot.add_story(campaign,body)

@app.delete("/api/autopilot/stories/{ident}")
def autopilot_remove_story(ident:str,campaign:str="default"):
    autopilot.remove_story(campaign,ident)
    return {"ok":True}

@app.post("/api/autopilot/campaigns",status_code=201)
def autopilot_campaign(body:autopilot.Settings):
    return autopilot.create_campaign(body.name)

@app.get("/api/autopilot/trends")
def autopilot_trends(region:str="FR"):
    import re
    from .trends import popular
    if not re.fullmatch("[A-Z]{2}",region): raise HTTPException(400,"Région invalide.")
    try: return popular(region)
    except Exception: raise HTTPException(502,"Tendances YouTube indisponibles.")

@app.put("/api/autopilot")
def autopilot_save(body:autopilot.Settings,campaign:str="default"):
    try: return autopilot.save(body,campaign)
    except (ValueError, KeyError) as exc: raise HTTPException(400,str(exc)[:250])
    except Exception: raise HTTPException(400,"Configuration invalide : thème, fuseau, chaîne, autorisation ou accès Postiz.")

@app.get("/api/autopilot/channels")
def autopilot_channels(campaign:str="default", instance:str|None=None):
    try:
        items=Postiz(instance if instance is not None else autopilot.settings(campaign)["postiz_instance"]).integrations()
        return [{"id":x["id"],"name":x.get("name",x["id"])} for x in items if x.get("identifier")=="youtube" and not x.get("disabled")]
    except Exception: raise HTTPException(502,"Impossible de lire les chaînes Postiz.")

@app.post("/api/autopilot/preview",status_code=202)
def autopilot_preview(campaign:str="default"):
    import uuid, datetime
    s=autopilot.settings(campaign)
    if not s["topic"].strip(): raise ValueError("Enregistrer un thème.")
    r=autopilot.reserve(s,"preview:"+uuid.uuid4().hex,datetime.datetime.now(autopilot.UTC),preview=True,campaign=campaign)
    if not r: raise HTTPException(409,"Un cycle est actif ou attend votre vérification.")
    return r

@app.post("/api/autopilot/{ident}/resume",status_code=202)
def autopilot_resume(ident:str,campaign:str="default"):
    try: return autopilot.reserve_resume(ident,campaign)
    except ValueError as exc: raise HTTPException(409,str(exc)[:250])
    except KeyError: raise HTTPException(404,"Projet ou chaîne introuvable.")

@app.post("/api/autopilot/{ident}/draft",status_code=202)
def autopilot_draft(ident:str,campaign:str="default"):
    try: return autopilot.reserve_draft(ident,campaign)
    except ValueError as exc: raise HTTPException(409,str(exc)[:250])
    except KeyError: raise HTTPException(404,"Chaîne introuvable.")

@app.post("/api/autopilot/{ident}/acknowledge")
def autopilot_acknowledge(ident:str):
    r=next((x for x in autopilot.history(1000) if x["id"]==ident),None)
    if not r or r["state"] not in autopilot.BLOCK: raise HTTPException(409,"Aucun incident à clôturer.")
    return autopilot.update(ident,state="dismissed")

@app.get("/api/autopilot/{ident}/video")
def autopilot_video(ident:str):
    r=next((x for x in autopilot.history(1000) if x["id"]==ident),None)
    if not r or not r.get("artifact"): raise HTTPException(404,"Vidéo indisponible.")
    path=db.root(r["project"])/"output"/r["artifact"]
    if not path.is_file(): raise HTTPException(404,"Vidéo indisponible.")
    return FileResponse(path,filename="short.mp4" if r["kind"]!="long" else "video.mp4")


@app.get("/api/autopilot/{ident}/thumbnail")
def autopilot_thumbnail(ident:str):
    r=next((x for x in autopilot.history(1000) if x["id"]==ident),None)
    if not r or not r.get("thumbnail"): raise HTTPException(404,"Miniature indisponible.")
    path=db.root(r["project"])/"output"/r["thumbnail"]
    if not path.is_file(): raise HTTPException(404,"Miniature indisponible.")
    return FileResponse(path,media_type="image/jpeg")
