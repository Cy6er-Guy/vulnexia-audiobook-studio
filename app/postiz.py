"""Postiz public API. Never replay a publication after an ambiguous response."""
import json, os, urllib.request, urllib.parse, uuid
from .providers.workspace import NoRedirect

class Postiz:
    def __init__(self):
        self.base = os.getenv("POSTIZ_API_URL", "").rstrip("/")
        self.token = os.getenv("POSTIZ_API_KEY", "").strip()
        url = urllib.parse.urlsplit(self.base)
        if not self.token or not url.hostname or url.username or url.password or url.query or url.fragment:
            raise ValueError("Configurer POSTIZ_API_URL et POSTIZ_API_KEY.")
        if url.scheme != "https" and not (url.scheme == "http" and url.hostname == "postiz"):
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
        from .editorial import assert_no_production_mentions
        assert_no_production_mentions(title,description,*(tags or []))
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
