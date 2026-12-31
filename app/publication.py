"""Read-only publication proof and fail-closed reclamation of generated MP4s."""
import datetime as dt
import json
import logging
import os
import re
import stat
import time
import urllib.parse
import urllib.request
from . import config, db, queueing
from .postiz import Postiz
from .providers.workspace import NoRedirect

log = logging.getLogger(__name__)
UTC = dt.timezone.utc
UUID = re.compile(r"[0-9a-f]{32}")
VIDEO = re.compile(r"(?:video|short-[0-9a-f]{32}|[0-9a-f]{24})\.mp4")
YT_ID = re.compile(r"[A-Za-z0-9_-]{11}")

def output_dir(pid):
    if not isinstance(pid,str) or not UUID.fullmatch(pid):
        raise ValueError("Invalid project ID")
    root=config.DATA.resolve()
    folder=root/"projects"/pid/"output"
    if folder.resolve()!=folder or not folder.is_dir():
        raise ValueError("Unsafe or missing output directory")
    return folder

def fingerprint(path):
    s=path.lstat()
    if not stat.S_ISREG(s.st_mode) or s.st_nlink!=1:
        raise ValueError("Not a regular unlinked video")
    return {"size":s.st_size,"mtime_ns":s.st_mtime_ns,"inode":s.st_ino,"dev":s.st_dev}

def snapshot(pid,artifact):
    """Only Studio-generated videos; never backups, other formats or symlinks."""
    folder=output_dir(pid)
    files={}
    for path in folder.iterdir():
        if VIDEO.fullmatch(path.name):
            try: files[path.name]=fingerprint(path)
            except (OSError,ValueError): continue
    if artifact not in files: raise ValueError("Artifact missing from cleanup manifest")
    return files

def youtube_id(url):
    if not isinstance(url,str): return None
    u=urllib.parse.urlsplit(url)
    if u.scheme!="https" or u.username or u.password or u.port is not None: return None
    if u.hostname=="youtu.be": ident=u.path.strip("/")
    elif u.hostname in {"youtube.com","www.youtube.com","m.youtube.com"}:
        if u.path=="/watch":
            values=urllib.parse.parse_qs(u.query).get("v",[])
            ident=values[0] if len(values)==1 else ""
        elif u.path.startswith("/shorts/"): ident=u.path[len("/shorts/"):]
        else: return None
    else: return None
    return ident if YT_ID.fullmatch(ident) else None

def youtube_status(ident,key):
    params=urllib.parse.urlencode({"part":"status,snippet","id":ident,"key":key})
    req=urllib.request.Request("https://www.googleapis.com/youtube/v3/videos?"+params)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(req,timeout=15) as result:
        response=json.loads(result.read(1_000_000))
    matches=[x for x in response.get("items",[]) if x.get("id")==ident]
    return matches[0] if len(matches)==1 else None

def date(value):
    parsed=dt.datetime.fromisoformat(value.replace("Z","+00:00"))
    if parsed.tzinfo is None: raise ValueError("Missing timezone")
    return parsed.astimezone(UTC)

def verify(run,key,now):
    """Exact post + integration + YouTube ID + processed visibility, never a guess."""
    s=run.get("delivery_settings") or run["settings"]
    if s.get("visibility") not in {"public","unlisted"}: return None
    when=date(run["publication_date"])
    if when>now: return None
    client=Postiz(s.get("postiz_instance","primary"))
    query=urllib.parse.urlencode({"startDate":(when-dt.timedelta(days=1)).isoformat(),
                                   "endDate":(when+dt.timedelta(days=1)).isoformat()})
    result=client.request("/posts?"+query)
    posts=[p for p in result["posts"] if p.get("id")==run["post_id"]]
    if len(posts)!=1: return None
    p=posts[0]; channel=p.get("integration") or {}
    if (p.get("state")!="PUBLISHED" or p.get("error") or channel.get("id")!=s["channel"]
        or channel.get("providerIdentifier")!="youtube" or date(p["publishDate"])>now):
        return None
    ident=youtube_id(p.get("releaseURL"))
    if not ident: return None
    v=youtube_status(ident,key)
    if not v: return None
    status=v.get("status",{})
    if status.get("uploadStatus")!="processed" or status.get("privacyStatus")!=s["visibility"]: return None
    if v.get("snippet",{}).get("title")!=run.get("seo",{}).get("title"): return None
    return {"video_id":ident,"url":"https://www.youtube.com/watch?v="+ident,
            "privacy":status["privacyStatus"],"published_at":p["publishDate"],"checked_at":now.timestamp()}

def reclaim(run,proof,now):
    """Serialize with project reservations and only unlink a matching manifest."""
    from . import autopilot as a
    pid=run["project"]; folder=output_dir(pid)
    with db.connection() as c:
        a.tables(c); c.execute("BEGIN IMMEDIATE")
        row=c.execute("SELECT body FROM auto_runs WHERE id=?",(run["id"],)).fetchone()
        if not row: return False
        r=json.loads(row[0])
        if (r["state"]!="scheduled" or r.get("post_id")!=run["post_id"] or r.get("local_media_removed")
            or r.get("project")!=pid or r.get("media_manifest")!=run.get("media_manifest")
            or not r.get("media_manifest") or r["settings"].get("format")=="derived"): return False
        # A project may feed future derived Shorts: never delete their source.
        rows=[json.loads(x[0]) for x in c.execute("SELECT body FROM auto_runs WHERE json_extract(body,'$.project')=? OR json_extract(body,'$.parent')=?",(pid,pid))]
        if any(x["id"]!=r["id"] for x in rows): return False
        cfg=(c.execute("SELECT body FROM auto_settings WHERE id=1").fetchone() if r.get("campaign","default")=="default"
             else c.execute("SELECT body FROM auto_campaigns WHERE id=?",(r["campaign"],)).fetchone())
        if cfg and json.loads(cfg[0]).get("format")=="derived": return False
        project=c.execute("SELECT body FROM projects WHERE id=?",(pid,)).fetchone()
        if not project: return False
        p=json.loads(project[0])
        if p["status"]!="ready" or p.get("status") in queueing.ACTIVE or not p.get("rendered"): return False
        stored=r.get("publication_proof") or {}
        if (stored!=proof or not stored.get("first_seen")
            or now.timestamp()-stored["first_seen"]<900
            or now-date(proof["published_at"])<dt.timedelta(hours=24)
            or now.timestamp()-proof["checked_at"]>60
            or os.getenv("PUBLISHED_VIDEO_CLEANUP","1")!="1"): return False
        manifest=r["media_manifest"]
        if r.get("artifact") not in manifest or any(not VIDEO.fullmatch(n) for n in manifest): return False
        # Preflight all existing entries; a changed file prevents ANY deletion.
        for n,expected in manifest.items():
            path=folder/n
            if path.exists() or path.is_symlink():
                if fingerprint(path)!=expected: return False
        removed=0
        for n,expected in manifest.items():
            path=folder/n
            if path.exists():
                if fingerprint(path)!=expected: raise ValueError("Video changed during cleanup")
                path.unlink(); removed+=expected["size"]
        # Keep manuscript, subtitles, thumbnail, metadata, history and remote URL.
        p.update(rendered=False,local_media_removed=True)
        r.update(local_media_removed=True,cleanup_at=now.timestamp(),cleanup_bytes=removed,
                 publication_proof=proof,cleanup_status="removed")
        c.execute("UPDATE projects SET updated=?,body=? WHERE id=?",(time.time(),json.dumps(p),pid))
        c.execute("UPDATE auto_runs SET updated=?,body=? WHERE id=?",(time.time(),json.dumps(r),r["id"]))
    return True

def check_publications(limit=4,now=None):
    """Bounded polling over all history, independent of the 1000-row GUI cap."""
    from . import autopilot as a
    now=now or dt.datetime.now(UTC)
    with db.connection() as c:
        a.tables(c)
        rows=[json.loads(x[0]) for x in c.execute("""
            SELECT body FROM auto_runs
            WHERE json_extract(body,'$.state')='scheduled'
            AND json_extract(body,'$.post_id') IS NOT NULL
            AND COALESCE(json_extract(body,'$.local_media_removed'),0)=0
            AND COALESCE(json_extract(body,'$.publication_checked'),0) <= ?
            AND (json_extract(body,'$.publication_proof') IS NULL OR json_extract(body,'$.media_manifest') IS NOT NULL)
            ORDER BY COALESCE(json_extract(body,'$.publication_checked'),0) ASC LIMIT 100
            """,(now.timestamp()-900,))]
    checked=0
    for r in rows:
        try:
            if date(r["publication_date"])>now: 
                a.update(r["id"],publication_checked=now.timestamp()); continue
        except (ValueError,TypeError,KeyError): 
            a.update(r["id"],publication_checked=now.timestamp(),cleanup_status="date_unavailable"); continue
        if checked>=limit: break
        checked+=1
        s=r.get("delivery_settings") or r["settings"]
        key=(os.getenv("YOUTUBE_SECONDARY_DATA_API_KEY","").strip() if s.get("postiz_instance")=="secondary" else "") or os.getenv("YOUTUBE_DATA_API_KEY","").strip()
        info={"publication_checked":now.timestamp()}
        if not key:
            a.update(r["id"],**info,cleanup_status="api_key_required"); continue
        try:
            proof=verify(r,key,now)
            if not proof:
                a.update(r["id"],**info,publication_proof=None,cleanup_status="waiting_confirmation"); continue
            old=r.get("publication_proof") or {}
            same=all(old.get(k)==proof[k] for k in ("video_id","privacy","published_at"))
            first=old.get("first_seen",now.timestamp()) if same else now.timestamp()
            proof["first_seen"]=first
            a.update(r["id"],**info,publication_proof=proof,
                     cleanup_status="waiting_retention" if r.get("media_manifest") else "legacy_preserved")
            # At least 24h after publication AND 15 minutes between positive checks.
            if (r.get("media_manifest") and os.getenv("PUBLISHED_VIDEO_CLEANUP","1")=="1"
                and now-date(proof["published_at"])>=dt.timedelta(hours=24)
                and same and now.timestamp()-first>=900):
                if not reclaim(r,proof,now): a.update(r["id"],cleanup_status="protected")
        except Exception as exc:
            # No API key, HTTP body or location is printed.
            a.update(r["id"],**info,publication_proof=None,cleanup_status="verification_unavailable")
            log.warning("Publication verification %s: %s",r["id"],type(exc).__name__)
