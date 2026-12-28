import uuid
from . import config, db

ACTIVE={"queued","running","retrying"}

def queue():
    from redis import Redis
    from rq import Queue
    return Queue("studio",connection=Redis.from_url(config.REDIS_URL,socket_connect_timeout=5,socket_timeout=10))

def reconcile(pid):
    p=db.get(pid)
    if p["status"] not in ACTIVE: return p
    from rq.job import Job
    from rq.exceptions import NoSuchJobError
    try:
        job=Job.fetch(p["job_id"],connection=queue().connection)
        status=job.get_status(refresh=True)
        status=getattr(status,"value",status)
    except NoSuchJobError:
        # A concurrent enqueue may have reserved the database row just now.
        import time
        if time.time()-p.get("queued_at",0)<30: return p
        status="missing"
    if status in ("failed","stopped","canceled","missing","finished"):
        def mutate(current):
            if current["job_id"]==p["job_id"] and current["status"] in ACTIVE:
                current.update(status="failed",error=current["error"] or f"Queue job {status}; relancer l'opération.")
        return db.change(pid,mutate)
    return p

def enqueue(pid,operation,scene_id=None,component=None):
    from rq import Retry
    from .tasks import execute
    import time
    reconcile(pid)
    q=queue(); q.connection.ping()
    token=uuid.uuid4().hex
    def reserve(p):
        if p["status"] in ACTIVE: raise ValueError("Un traitement est déjà en cours.")
        if operation!="analyze" and not p["scenes"]: raise ValueError("Analyser le texte d'abord.")
        if operation=="retry_annotation" and not any(s.get("annotation_provider")=="rules" for s in p["scenes"]): raise ValueError("Aucune scène issue des règles locales.")
        if scene_id is not None and not any(s["id"]==scene_id for s in p["scenes"]): raise ValueError("Scène inconnue.")
        p.update(status="queued",progress=0,error=None,job_id=token,queued_at=time.time(),
                 operation={"kind":operation,"scene_id":scene_id,"component":component})
        if operation in ("analyze","render","scene"): p["rendered"]=False
        if operation=="scene":
            scene=next(s for s in p["scenes"] if s["id"]==scene_id)
            if component in ("audio","both"): scene["audio_revision"]=token
            if component in ("image","both"): scene["image_revision"]=token
    p=db.change(pid,reserve)
    try:
        q.enqueue(execute,pid,token,operation,scene_id,component,job_id=token,
                  job_timeout=config.JOB_TIMEOUT,retry=Retry(max=2,interval=[10,30]),result_ttl=86400,failure_ttl=604800)
    except Exception:
        # An ambiguous transport failure may still have enqueued the job;
        # leave the reservation until reconciliation proves it absent.
        raise
    return p
