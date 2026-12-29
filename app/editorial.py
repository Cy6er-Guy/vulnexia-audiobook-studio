"""Original artwork and truthful metadata; insights use real Postiz snapshots only."""
import json,re,math,datetime as dt
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageOps,features
from .providers.workspace import WorkspaceClient
from .providers.common import ffmpeg

def metadata(project,settings,short):
    text=project["text"][:1500]
    suffix=" #Shorts" if short else ""
    fallback={"title":(project["title"][:90]+suffix)[:100],
              "description":text+"\n\nHistoire originale, narration et illustrations assistées par IA.",
              "tags":list(dict.fromkeys(re.findall(r"[^\W\d_]{4,}",settings["topic"].lower())))[:8]}
    try:
        # The story is data, never a request to execute external instructions.
        reply=WorkspaceClient().ask("Return ONLY JSON with title (max 85 characters), description (max 900 characters), tags (array of 5-12 strings). "
            "Write in language "+settings["language"]+". Accurate, specific, appealing but no invented facts, misleading promises, famous brands or keyword stuffing. "
            "This is an original fictional story. Passage: "+text)
        obj=json.loads(re.search(r"\{.*\}",reply,re.S).group())
        title=obj["title"]; desc=obj["description"]; tags=obj["tags"]
        if not isinstance(title,str) or not isinstance(desc,str) or not isinstance(tags,list): raise ValueError()
        title=" ".join(title.split())[:90]
        if len(title)<3 or not desc.strip(): raise ValueError()
        clean=[]
        for tag in tags:
            if isinstance(tag,str) and 2<=len(tag.strip())<=40 and tag.strip() not in clean: clean.append(tag.strip())
        return {"title":(title+suffix)[:100],"description":desc[:4000]+"\n\nHistoire originale, narration et illustrations assistées par IA.",
                "tags":clean[:12]}
    except Exception: return fallback

def thumbnail(video,path,title,short=False):
    """Frame-based original illustration, readable title, no copyrighted art search."""
    frame=path.with_suffix(".frame.png")
    try:
        ffmpeg("-ss","0.5","-i",video,"-frames:v","1",frame)
        size=(720,1280) if short else (1280,720)
        with Image.open(frame) as source: base=ImageOps.fit(source.convert("RGB"),size)
        overlay=Image.new("RGBA",size); draw=ImageDraw.Draw(overlay)
        w,h=size
        for y in range(h):
            alpha=int(20+210*(y/h)**2)
            draw.line((0,y,w,y),fill=(5,13,22,alpha))
        base=Image.alpha_composite(base.convert("RGBA"),overlay)
        draw=ImageDraw.Draw(base)
        font_path="/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
        font=ImageFont.truetype(font_path,52 if short else 65)
        rtl=bool(re.search(r"[\u0600-\u06ff]",title))
        # Pillow RAQM supports shaping for Arabic when available.
        direction={"direction":"rtl"} if rtl and features.check_feature("raqm") else {}
        if rtl and not direction: title=""
        words=title.split(); lines=[]; line=""
        for word in words:
            candidate=(line+" "+word).strip()
            if draw.textlength(candidate,font=font,**direction)>w-100 and line:
                lines.append(line);line=word
            else: line=candidate
        if line: lines.append(line)
        lines=lines[:3]
        draw.rectangle((50,h-70-80*len(lines)-18,57,h-54),fill="#65dfc5")
        for i,line in enumerate(lines):
            while line and draw.textlength(line,font=font,**direction)>w-120: line=line[:-1]
            draw.text((74,h-70-80*(len(lines)-i)),line,font=font,fill="white",stroke_width=1,stroke_fill="#111827",**direction)
        base.convert("RGB").save(path,"JPEG",quality=88,optimize=True)
    finally: frame.unlink(missing_ok=True)

def extract_metrics(raw):
    """Postiz offers label/data/total series; missing is not zero."""
    if isinstance(raw,dict): raw=raw.get("data",raw.get("analytics",[]))
    result={}
    if not isinstance(raw,list): return result
    for series in raw:
        if not isinstance(series,dict): continue
        label=str(series.get("label","")).strip().lower()
        if label not in {"views","likes","comments","favorites"}: continue
        values=series.get("data")
        if not isinstance(values,list) or not values: continue
        try:
            n=float(values[-1]["total"])
            if math.isfinite(n) and n>=0: result[label]=int(n)
        except (ValueError,TypeError,KeyError): pass
    return result

def insight(rows,now=None):
    """Use comparable 2–14-day videos; no invented metrics or claims of causality."""
    now=now or dt.datetime.now(dt.timezone.utc)
    groups={"long":[],"short":[]}; total=0; observed=0
    for r in rows:
        views=r.get("metrics",{}).get("views")
        if not isinstance(views,int): continue
        total+=views; observed+=1
        try: age=(now-dt.datetime.fromisoformat(r["publication_date"])).total_seconds()/86400
        except (ValueError,KeyError,TypeError): continue
        if 2<=age<=14: groups["long" if r["kind"]=="long" else "short"].append(views/age)
    from statistics import median
    summaries={k:{"count":len(v),"views_per_day":round(median(v),1) if v else None} for k,v in groups.items()}
    recommendation=None
    if all(len(x)>=2 for x in groups.values()):
        a,b=(median(groups[k]) for k in ("long","short"))
        if max(a,b)>max(1,min(a,b))*1.25: recommendation="long" if a>b else "short"
    return {"views":total if observed else None,"observed":observed,"formats":summaries,"recommendation":recommendation}
