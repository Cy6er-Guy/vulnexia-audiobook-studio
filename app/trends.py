"""Optional public YouTube trend data (official Data API, never scrape)."""
import json,os,urllib.request,urllib.parse
from .providers.workspace import NoRedirect

def popular(region):
    key=os.getenv("YOUTUBE_DATA_API_KEY","").strip()
    if not key: return {"configured":False,"items":[]}
    params=urllib.parse.urlencode({"part":"snippet,statistics","chart":"mostPopular","regionCode":region,"maxResults":12,"key":key})
    req=urllib.request.Request("https://www.googleapis.com/youtube/v3/videos?"+params)
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}),NoRedirect())
    with opener.open(req,timeout=15) as r: data=json.loads(r.read(1_000_000))
    return {"configured":True,"items":[{"title":x["snippet"]["title"],"channel":x["snippet"]["channelTitle"],"views":x.get("statistics",{}).get("viewCount")} for x in data.get("items",[])]}
