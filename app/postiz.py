"""Postiz public API. Never replay a publication after an ambiguous response."""
import json, os, urllib.request, urllib.parse, uuid
from .providers.workspace import NoRedirect

INSTANCE_NAMES = ("primary", "secondary")

def instance_info(instance="primary"):
    if instance not in INSTANCE_NAMES:
        raise ValueError("Instance Postiz inconnue.")
    prefix = "POSTIZ_" if instance == "primary" else "POSTIZ_SECONDARY_"
    default_url = "" if instance == "primary" else "http://postiz-secondary:5000/api/public/v1"
    return {
        "id": instance,
        "label": "Postiz principal" if instance == "primary" else "Postiz secondaire",
        "configured": bool(os.getenv(prefix+"API_KEY", "").strip()),
        "public_url": os.getenv(prefix+"PUBLIC_URL", "http://localhost:"+("45678" if instance=="primary" else "45679")),
        "api_url": os.getenv(prefix+"API_URL", default_url),
    }

def instance_options():
    return [{k:v for k,v in instance_info(i).items() if k != "api_url"} for i in INSTANCE_NAMES]

class Postiz:
    def __init__(self, instance="primary"):
        info = instance_info(instance)
        self.instance = instance
        self.base = info["api_url"].rstrip("/")
        prefix = "POSTIZ_" if instance == "primary" else "POSTIZ_SECONDARY_"
        self.token = os.getenv(prefix+"API_KEY", "").strip()
        url = urllib.parse.urlsplit(self.base)
        if not self.token or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Configurer la clé et l’adresse de cette instance Postiz.")
        if url.scheme != "https" and not (url.scheme == "http" and url.hostname == ("postiz" if instance == "primary" else "postiz-secondary") and (instance == "primary" or url.port == 5000)):
            raise ValueError("Postiz requiert HTTPS ou le réseau Docker privé postiz.")
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    def request(self, route, body=None, content_type="application/json", timeout=30):
        req = urllib.request.Request(self.base+route, data=body, headers={
            "Authorization": self.token, "Content-Type": content_type, "Accept": "application/json"})
        with self.opener.open(req, timeout=timeout) as r:
            return json.loads(r.read(2_000_000))

    def integrations(self):
        return self.request("/integrations")

    def analytics(self, post_id):
        return self.request("/analytics/post/"+urllib.parse.quote(str(post_id),safe="")+"?date=30",timeout=15)

    def upload(self, path):
        # Stream from disk via http.client through urllib; no multi-GB RAM allocation.
        boundary = uuid.uuid4().hex
        prefix = (f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{path.name}\"\r\n"
                  f"Content-Type: {'image/jpeg' if path.suffix=='.jpg' else 'video/mp4'}\r\n\r\n").encode()
        suffix = (f"\r\n--{boundary}\r\nContent-Disposition: form-data; name=\"adjust\"\r\n\r\n"
                  f"false\r\n--{boundary}--\r\n").encode()
        def chunks():
            yield prefix
            with path.open("rb") as f:
                while data := f.read(1024*1024): yield data
            yield suffix
        req = urllib.request.Request(self.base+"/upload?adjust=false", data=chunks(), headers={
            "Authorization": self.token, "Content-Type": "multipart/form-data; boundary="+boundary,
            "Content-Length": str(len(prefix)+path.stat().st_size+len(suffix))})
        with self.opener.open(req, timeout=900) as r:
            result = json.loads(r.read(2_000_000))
        if not result.get("id") or not result.get("path"): raise ValueError("Réponse upload invalide")
        return {"id":result["id"], "path":result["path"]}

    def publish(self, settings, media, title, description, date, tags=None, thumbnail=None):
        from .editorial import assert_no_production_mentions, youtube_description
        assert_no_production_mentions(title,description,*(tags or []))
        description=youtube_description(description,tags)
        assert_no_production_mentions(description)
        payload = {"type":"draft" if settings["publication"]=="draft" else "schedule",
                   "date":date,"shortLink":False,"tags":[],
                   "posts":[{"integration":{"id":settings["channel"]},
                   "value":[{"content":description,"image":[media]}],
                   "settings":{"__type":"youtube","title":title[:100],
                               "type":settings["visibility"], "selfDeclaredMadeForKids":settings["kids"],
                               "made_with_ai":True,"tags":[{"value":t,"label":t} for t in (tags or [])]}}]}
        if thumbnail: payload["posts"][0]["settings"]["thumbnail"]=thumbnail
        result = self.request("/posts", json.dumps(payload).encode())
        if not isinstance(result,list) or len(result)!=1 or not result[0].get("postId"):
            raise ValueError("Réponse publication non confirmée")
        return result[0]["postId"]
