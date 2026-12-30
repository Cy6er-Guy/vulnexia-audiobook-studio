#!/usr/bin/env python3
"""Configure the isolated Postiz stack; never recreate primary Studio services."""
import getpass
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parents[1]
SECOND = ROOT / ".env.postiz-secondary"
MAIN = ROOT / ".env"
STACK = ROOT / "compose.postiz-secondary.yml"
PROJECT = "vulnexia-postiz-secondary"

def run(args, **kw):
    return subprocess.run(args, check=True, **kw)

def write_secure(path, text):
    fd, tmp = tempfile.mkstemp(prefix=".env.tmp.", dir=path.parent)
    try:
        with os.fdopen(fd, "w") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)

def read_config(path):
    return dict(line.split("=", 1) for line in path.read_text().splitlines()
                if line and not line.startswith("#") and "=" in line)

def compose(*args, **kw):
    # Shell variables must not override secrets in the separate env file.
    env = {k:v for k,v in os.environ.items() if not k.startswith(("POSTIZ_", "YOUTUBE_", "COMPOSE_"))}
    return run(["docker", "compose", "--project-name", PROJECT, "--env-file", str(SECOND),
                "-f", str(STACK), *args], env=env, cwd=ROOT, **kw)

def setup():
    if SECOND.exists():
        SECOND.chmod(0o600)
        print("Configuration secondaire existante conservée.")
        return
    if not MAIN.exists():
        raise SystemExit("Fichier .env principal introuvable.")
    run(["docker", "network", "inspect", "vulnexia-audiobook_default"], stdout=subprocess.DEVNULL)
    docker_root=run(["docker","info","--format","{{.DockerRootDir}}"],capture_output=True,text=True).stdout.strip()
    if shutil.disk_usage(docker_root).free < 5*1024**3:
        raise SystemExit("Espace Docker insuffisant : 5 Gio libres minimum.")
    url = input("URL publique secondaire (HTTPS recommandé, sans / final) : ").strip().rstrip("/")
    u = urlsplit(url)
    if (u.scheme not in {"http","https"} or not u.hostname or u.username or u.password
            or u.query or u.fragment or u.path or not re.fullmatch(r"https?://[A-Za-z0-9.:-]+", url)):
        raise SystemExit("URL invalide.")
    primary = read_config(MAIN)
    if url == primary.get("POSTIZ_PUBLIC_URL","").strip().rstrip("/"):
        raise SystemExit("Utiliser une URL différente de Postiz principal.")
    insecure = u.scheme=="http"
    bind = "127.0.0.1"
    if insecure:
        if input("HTTP expose les identifiants sur le réseau. Confirmer HTTP temporaire ? [oui/N] ").strip().lower()!="oui":
            raise SystemExit("Configurer un reverse proxy HTTPS.")
        bind = "0.0.0.0"
        if u.port != 45679:
            raise SystemExit("Pour HTTP direct, utiliser le port 45679.")
    client = getpass.getpass("NOUVEAU YouTube Client ID : ").strip()
    secret = getpass.getpass("NOUVEAU YouTube Client Secret (renouvelé) : ").strip()
    if not re.fullmatch(r"[A-Za-z0-9._-]+\.apps\.googleusercontent\.com",client) or not re.fullmatch(r"[A-Za-z0-9_-]+",secret):
        raise SystemExit("Identifiants OAuth invalides.")
    if client == primary.get("YOUTUBE_CLIENT_ID","").strip():
        raise SystemExit("Le Client ID secondaire doit être différent du principal.")
    # Use the exact locally running primary image, without pulling latest.
    cid = run(["docker","compose","-f",str(ROOT/"docker-compose.yml"),"ps","-q","postiz"],cwd=ROOT,capture_output=True,text=True).stdout.strip()
    if not cid:
        raise SystemExit("Postiz principal introuvable.")
    image = run(["docker","inspect","--format","{{.Image}}",cid],capture_output=True,text=True).stdout.strip()
    run(["docker","image","tag",image,"vulnexia-postiz-secondary:primary"])
    config = dict(POSTIZ_PORT="45679",POSTIZ_BIND_IP=bind,POSTIZ_PUBLIC_URL=url,
                  POSTIZ_IMAGE="vulnexia-postiz-secondary:primary",POSTIZ_DISABLE_REGISTRATION="false",
                  POSTIZ_NOT_SECURED="true" if insecure else "",YOUTUBE_CLIENT_ID=client,
                  YOUTUBE_CLIENT_SECRET=secret,POSTIZ_JWT=secrets.token_hex(32),
                  POSTIZ_DB_PASSWORD=secrets.token_hex(24),POSTIZ_TEMPORAL_PASSWORD=secrets.token_hex(24))
    write_secure(SECOND, "".join(f"{k}={v}\n" for k,v in config.items()))

def link():
    key = getpass.getpass("Clé API Postiz secondaire (pas le secret Google) : ").strip()
    if not re.fullmatch(r"[A-Za-z0-9_.-]{10,512}", key):
        raise SystemExit("Clé API invalide.")
    # Test the secondary API from its own container, never pass key in argv.
    js = """const fs=require('fs');const key=fs.readFileSync(0,'utf8').trim();
    fetch('http://127.0.0.1:5000/api/public/v1/integrations',{headers:{Authorization:key}})
      .then(async r=>{if(!r.ok)throw Error('HTTP '+r.status);const a=await r.json();
      if(!Array.isArray(a))throw Error('Réponse inattendue');
      const channels=a.filter(x=>x.identifier==='youtube'&&!x.disabled);
      console.log(JSON.stringify(channels.map(x=>({id:x.id,name:x.name}))));
      if(!channels.length)process.exitCode=2;}).catch(e=>{console.error(e.message);process.exitCode=1;});"""
    compose("exec","-T","postiz-secondary","node","-e",js,input=key+"\n",text=True)
    desired = {"POSTIZ_SECONDARY_API_URL":"http://postiz-secondary:5000/api/public/v1",
               "POSTIZ_SECONDARY_API_KEY":key,
               "POSTIZ_SECONDARY_PUBLIC_URL":read_config(SECOND)["POSTIZ_PUBLIC_URL"]}
    original = MAIN.read_text()
    current = read_config(MAIN)
    if any(current.get(k) and current[k]!=v for k,v in desired.items()):
        raise SystemExit("Configuration secondaire différente déjà présente ; aucune modification.")
    if all(current.get(k)==v for k,v in desired.items()):
        print("Configuration Studio déjà présente.")
        return
    updated = original
    for k,v in desired.items():
        updated=re.sub(r"(?m)^[ \t]*"+k+r"[ \t]*=.*(?:\n|$)", "", updated)
    backup=ROOT/(".env.before-secondary."+secrets.token_hex(6))
    write_secure(backup,original)
    write_secure(MAIN,updated.rstrip()+"\n\n"+"".join(f"{k}={v}\n" for k,v in desired.items()))
    print("Clé enregistrée. Aucun service Studio redémarré.")
    print("Sauvegarde :", backup.name)
    print("Recréer web/worker/autopilot uniquement pendant une fenêtre sans job.")

def main():
    action=sys.argv[1] if len(sys.argv)>1 else "init"
    if action=="init":
        setup()
        compose("up","-d","--pull","never","--wait","--wait-timeout","600")
        print("URL :", read_config(SECOND)["POSTIZ_PUBLIC_URL"])
        print("URI OAuth :", read_config(SECOND)["POSTIZ_PUBLIC_URL"]+"/integrations/social/youtube")
        print("Créer le compte local, connecter YouTube et générer la clé API secondaire.")
    elif action=="status":
        compose("ps")
    elif action=="lock":
        config=read_config(SECOND); config["POSTIZ_DISABLE_REGISTRATION"]="true"
        write_secure(SECOND,"".join(f"{k}={v}\n" for k,v in config.items()))
        compose("up","-d","--no-deps","--force-recreate","--pull","never","--wait","postiz-secondary")
    elif action=="link":
        link()
    else:
        raise SystemExit("Usage : configure_postiz_secondary.py [init|status|lock|link]")

if __name__=="__main__":
    try:
        main()
    except subprocess.CalledProcessError:
        raise SystemExit("Commande Docker/API échouée. Configuration primaire non modifiée.")
