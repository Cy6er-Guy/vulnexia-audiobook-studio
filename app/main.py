from pathlib import Path
import os
import secrets
from typing import Literal
from fastapi import FastAPI, File, Form, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field
from . import config, db, queueing
from .imports import import_text
from .providers.tts import audio_key
from .providers.image import image_key

app=FastAPI(title="Vulnexia Audiobook Studio")
static=Path(__file__).parent/"static"

@app.middleware("http")
async def protection(request:Request,call_next):
    # Optional Basic auth for reverse-proxy/LAN deployments. HTTPS required outside localhost.
    password=os.getenv("STUDIO_PASSWORD","")
    if password:
        import base64
        try:
            auth=request.headers.get("authorization","")
            value=base64.b64decode(auth.removeprefix("Basic "),validate=True).decode()
            ok=secrets.compare_digest(value,os.getenv("STUDIO_USER","admin")+":"+password)
        except Exception: ok=False
        if not ok: return JSONResponse({"detail":"Authentication required"},401,headers={"WWW-Authenticate":'Basic realm="Audiobook Studio"'})
    # Reject browser cross-site state changes (including Basic auth CSRF).
    if request.method not in ("GET","HEAD","OPTIONS"):
        if request.headers.get("sec-fetch-site")=="cross-site": return JSONResponse({"detail":"Cross-site request rejected"},403)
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

@app.get("/")
def index(): return FileResponse(static/"index.html")
app.mount("/static",StaticFiles(directory=static),name="static")

@app.get("/health")
def health():
    return {"ok":True,"queue":bool(queueing.queue().connection.ping())}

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
        tag=audio_key(s,p["language"]); s["audio_ready"]=(folder/f"{tag}.wav").exists() and (folder/f"{tag}.json").exists()
        s["image_ready"]=(folder/f"{image_key(s)}.png").exists()
    p.pop("text",None)
    return p

@app.post("/api/projects/{pid}/analyze",status_code=202)
def analyze(pid:str): return queueing.enqueue(pid,"analyze")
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
    def mutate(p):
        if p["status"] in queueing.ACTIVE: raise ValueError("Traitement en cours.")
        s=next((x for x in p["scenes"] if x["id"]==sid),None)
        if s is None: raise KeyError(sid)
        if any(s.get(k)!=v for k,v in body.model_dump().items()):
            s.update(body.model_dump()); p["rendered"]=False
    db.change(pid,mutate); return {"ok":True}

@app.post("/api/projects/{pid}/scenes/{sid}/{component}",status_code=202)
def regenerate(pid:str,sid:int,component:Literal["audio","image","both"]):
    return queueing.enqueue(pid,"scene",sid,component)

@app.get("/api/projects/{pid}/scenes/{sid}/preview/{component}")
def preview(pid:str,sid:int,component:Literal["audio","image"]):
    p=db.get(pid); s=next((x for x in p["scenes"] if x["id"]==sid),None)
    if s is None: raise KeyError(sid)
    name=audio_key(s,p["language"])+".wav" if component=="audio" else image_key(s)+".png"
    path=db.root(pid)/"cache"/name
    if not path.is_file(): raise HTTPException(404,"Prévisualisation indisponible.")
    return FileResponse(path)

@app.get("/api/projects/{pid}/download/{name}")
def download(pid:str,name:Literal["video.mp4","subtitles.srt","chapters.txt","chapters.ffmeta","metadata.json"]):
    p=db.get(pid); path=db.root(pid)/"output"/name
    if not p["rendered"] or not path.is_file(): raise HTTPException(404,"Rendu indisponible ou obsolète.")
    return FileResponse(path,filename=name)
