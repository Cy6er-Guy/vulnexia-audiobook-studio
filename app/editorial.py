"""Original artwork and truthful metadata; insights use real Postiz snapshots only."""
import json,re,math,datetime as dt
import os,time,unicodedata
from pathlib import Path
from PIL import Image,ImageDraw,ImageFont,ImageOps,ImageStat,features
from .providers.workspace import WorkspaceClient
from .providers.common import ffmpeg,run

# Conservative local quality gate. Never silently trim a contaminated story:
# narration, subtitles and scene boundaries must all refer to the same manuscript.
META_LINE = re.compile(
    r"(?im)^\s*(?:\*{1,2})?(?:"
    r"si (?:vous|tu) (?:souhaitez|souhaites|voulez|veux|désirez|désires|partagez|partages)(?:[^\n]{0,100})"
    r"|(?:souhaitez-vous|voulez-vous) (?:que je|orienter|continuer|une suite)"
    r"|if you (?:would like|want|wish|share)(?:[^\n]{0,100})"
    r"|(?:let me know|would you like me|here is (?:the|your) (?:story|narration|next part))"
    r"|(?:sharing|providing|telling me|specifying|sending me|giving me)\b[^\n]{0,350}\b(?:would|will|could)\s+(?:let|allow|help|enable)\s+me\b"
    r"|(?:je peux|je pourrais|i can|i could|i would be happy to)\b[^\n]{0,100}\b(?:continuer|rédiger|écrire|adapter|continue|write|generate|draft|adapt|revise)\b"
    r"|(?:n['’]hésitez pas à|dites-moi si|feel free to|tell me if)\b"
    r"|(?:إذا (?:كنت ترغب|أردت|رغبت|كنت تريد)|هل تريد مني|أخبرني إذا)"
    r")"
)
MARKUP_LINE = re.compile(r"(?m)^\s*(?:#{1,6}\s|[-*+]\s+|\d+[.)]\s+|[`~]{3}|\[Highlight (?:start|end)\])")
INLINE_MARKUP = re.compile(r"\*\*[^\n]+?\*\*|__[^\n]+?__|[`][^`\n]+[`]")
LINK = re.compile(r"https?://|\[[^\]\n]+\]\([^\n)]+\)",re.I)

def narration_issues(text):
    issues=[]
    if not isinstance(text,str) or not text.strip(): return ["empty"]
    normalized=text.replace(r"\*", "*").replace(r"\[","[")
    if META_LINE.search(normalized): issues.append("assistant_commentary")
    if MARKUP_LINE.search(normalized) or INLINE_MARKUP.search(normalized) or LINK.search(normalized): issues.append("markup_or_links")
    paragraphs=[" ".join(x.casefold().split()) for x in re.split(r"\n\s*\n",text)]
    substantial=[x for x in paragraphs if len(x.split())>=8]
    if len(set(substantial))!=len(substantial): issues.append("repeated_paragraph")
    return issues

def assert_narration(text):
    issues=narration_issues(text)
    if issues: raise ValueError("Manuscrit non publiable : "+", ".join(issues))

BRIEF_MARKER = re.compile(r"\b(?:thème éditorial|concept central|adn narratif|editorial brief|editorial theme)\b",re.I)
NO_IMAGE_TEXT = "no visible text, typography, captions, logos, signatures or watermarks"

def assert_no_brief_copy(value,brief,minimum=6):
    """Reject copied editorial instructions, not ordinary shared genre keywords."""
    if not isinstance(value,str): return
    if BRIEF_MARKER.search(value):
        raise ValueError("Consigne éditoriale présente dans le contenu public.")
    words=lambda x: re.findall(r"[^\W_]+",x.casefold())
    body=words(value); source=words(brief or "")
    if len(source)<3: return
    # Short complete brief (>=3 words) or long copied fragments.
    n=min(minimum,len(source))
    if len(body)<n: return
    fragments={tuple(source[i:i+n]) for i in range(len(source)-n+1)}
    if any(tuple(body[i:i+n]) in fragments for i in range(len(body)-n+1)):
        raise ValueError("Texte du thème éditorial recopié dans le contenu public.")

def assert_seo_isolated(seo,brief):
    assert_publishable_metadata(seo)
    norm=lambda x: " ".join(re.findall(r"[^\W_]+",x.casefold()))
    title=norm(seo["title"].removesuffix(" #Shorts"))
    if brief and title==norm(brief):
        raise ValueError("Le titre ne doit pas être le thème éditorial.")
    # A long Markdown brief can contain a short title-like heading after a colon.
    # Reject those headings in the actual video title, even below the n-gram size.
    for heading in re.findall(r"(?m)^\s*#{1,6}\s+([^\n]+)",brief or ""):
        for fragment in (heading,heading.split(":")[-1]):
            phrase=norm(fragment)
            if len(phrase.split())>=3 and (" "+phrase+" ") in (" "+title+" "):
                raise ValueError("Le titre reprend un en-tête du thème éditorial.")
    for value in (seo["title"],seo["description"],*seo["tags"]):
        assert_no_brief_copy(value,brief)

LEGACY_SEO_SUFFIX={
    "fr":"Histoire originale, narration et illustrations assistées par IA.",
    "en":"Original story, AI-assisted narration and illustrations.",
    "ar":"قصة أصلية، سرد ورسوم بمساعدة الذكاء الاصطناعي."
}
STORY_LABEL={"fr":"Récit original","en":"Original story","ar":"قصة أصلية"}

# Public SEO describes the plot, not the production pipeline. The platform's
# independent synthetic-content disclosure setting is not modified here.
PRODUCTION_MENTION = re.compile(
    r"(?i)(?:(?<![jn]['’])\ba[.\s]?i\b|\bi[.\s]?a\b"
    r"|\b(?:ai|ia)[-_]?(?:generated|assisted|powered|created|art|voice|content|story)\b"
    r"|\b(?:intelligence artificielle|artificial intelligence|generative ai|chatgpt|openai|qwen|ollama)\b"
    r"|\b(?:voix de synth[eè]se|voix synth[eé]tique|synthetic voice|synthetic narration|text[- ]to[- ]speech|tts)\b"
    r"|\b(?:g[eé]n[eé]r[eé]e?s? automatiquement|automatically generated|computer[- ]generated|machine[- ]generated|narration automatis[eé]e|automated narration|illustrations? g[eé]n[eé]r[eé]e?s?|generated illustrations?|contenu synth[eé]tique)\b"
    r"|(?:الذكاء الاصطناعي|ذكاء اصطناعي|صوت اصطناعي|سرد آلي))"
)

class ProductionMentionError(ValueError):
    pass

def assert_no_production_mentions(*values):
    for value in values:
        if not isinstance(value,str): continue
        normalized=unicodedata.normalize("NFKC",value)
        normalized=re.sub(r"[\u064b-\u065f\u0670\u200b-\u200f\ufeff]", "", normalized)
        if PRODUCTION_MENTION.search(normalized):
            raise ProductionMentionError("SEO non publiable : mention du procédé de production dans les métadonnées.")

def clean_legacy_seo(seo):
    """Remove only the exact old, automatically appended footer (not story text)."""
    if not isinstance(seo,dict) or not isinstance(seo.get("description"),str): return seo
    desc=seo["description"].rstrip()
    for footer in LEGACY_SEO_SUFFIX.values():
        suffix="\n\n"+footer
        if desc.endswith(suffix):
            return dict(seo,description=desc[:-len(suffix)].rstrip())
    return seo


def _metadata_fields(reply):
    # JSON or exactly three labeled lines; do not capture arbitrary prose.
    value=reply.strip()
    if value.startswith("{"):
        return json.loads(value)
    fields={}
    for line in value.splitlines():
        if not line.strip(): continue
        # Strip only harmless Markdown wrapping the label, not the value.
        line=re.sub(r"^\*\*(title|description|tags)(?::\*\*|\*\*:)",r"\1:",line.strip(),flags=re.I)
        m=re.fullmatch(r"(title|description|tags):\s*(.+)",line,re.I)
        if not m or m[1].lower() in fields: raise ValueError("Invalid metadata fields")
        fields[m[1].lower()]=m[2].strip()
    if set(fields)!={"title","description","tags"}: raise ValueError("Missing metadata fields")
    if fields["tags"].startswith("["): fields["tags"]=json.loads(fields["tags"])
    else: fields["tags"]=[x.strip() for x in fields["tags"].split(",")]
    return fields

def assert_publishable_metadata(seo):
    if not isinstance(seo,dict) or seo.get("source")!="workspace":
        raise ValueError("SEO Workspace non validé ; publication bloquée.")
    title,desc,tags=(seo.get(k) for k in ("title","description","tags"))
    if (not isinstance(title,str) or not 3<=len(title)<=100 or "\n" in title or "\r" in title
        or narration_issues(title) or re.search(r"^\s*#+|\*\*|^\s*(?:title|titre):",title,re.I)
        or not isinstance(desc,str) or not 3<=len(desc)<=5000 or narration_issues(desc)
        or not isinstance(tags,list) or not 5<=len(tags)<=12
        or any(not isinstance(t,str) or not 2<=len(t.strip())<=40 or narration_issues(t) for t in tags)):
        raise ValueError("SEO non publiable : titre, description ou mots-clés invalides.")
    if len(", ".join(tags))+sum(2 for t in tags if " " in t)>500 or len({t.strip().casefold() for t in tags})!=len(tags):
        raise ValueError("SEO non publiable : budget de mots-clés ou doublons.")
    assert_no_production_mentions(title,desc,*tags)

def youtube_hashtags(tags):
    """Three relevant search labels, derived only from validated story keywords."""
    result=[]
    generic={"viral","fyp","trending","tendance","pourtoi","subscribe","abonnezvous","shorts"}
    for tag in tags or []:
        if not isinstance(tag,str): continue
        label="".join(ch for ch in unicodedata.normalize("NFC",tag) if ch.isalnum())
        if not 3<=len(label)<=40 or label.casefold() in generic: continue
        try: assert_no_production_mentions(tag,label)
        except ProductionMentionError: continue
        value="#"+label
        if value.casefold() not in {x.casefold() for x in result}: result.append(value)
        if len(result)==3: break
    return result

def youtube_description(description,tags):
    # Existing metadata is preserved. No unrelated trending terms or hashtag stuffing.
    hashes=[h for h in youtube_hashtags(tags) if not re.search(re.escape(h)+r"(?!\w)",description,re.I)]
    suffix="\n\n"+" ".join(hashes) if hashes else ""
    return description+suffix if len(description+suffix)<=5000 else description

def metadata(project,settings,short):
    text=project["text"]
    assert_narration(text)
    language=settings["language"]
    suffix=" #Shorts" if short else ""
    label=STORY_LABEL[language]
    # Preview-only fallback. Never copy channel name, editorial brief or project title.
    fallback={"title":label+suffix,
              "description":label+".",
              "tags":[label],"source":"local"}
    try:
        # Provide bounded excerpts from BOTH the start and end as data.
        excerpt=text if len(text)<=2500 else text[:1500]+"\n[… ]\n"+text[-900:]
        client=WorkspaceClient()
        prompt=("Return exactly three labeled lines in "+language+
            ": title: (3-85 characters, specific to this fictional plot), description: (one clean paragraph, max 900 characters), "
            "tags: (5-12 comma-separated relevant keywords). No Markdown, headings, follow-up, or editorial brief. "
            "Invent a distinct, compelling story title from a concrete plot mystery, evocative setting or character; aim for 35-65 characters, never reveal the ending or make a misleading promise. Never a theme label, date, channel name or production format. "
            "Start the description with an engaging, truthful hook and natural search phrase, then a short spoiler-free synopsis. Choose a mix of specific long-tail search phrases and genre keywords, ordered by relevance; no hashtags, duplicates or unrelated trends in tags. Describe only the plot, characters, genre and atmosphere. Do not mention AI, tools, generated content, synthetic narration or production methods in any field. "
            "Do not claim human authorship or invent facts or misleading promises. Story data only: "+json.dumps(excerpt,ensure_ascii=False))
        for attempt in range(2):
            reply=client.ask(prompt if not attempt else prompt+"\nCorrection: remove all production-method mentions from every field; return only story-related metadata.")
            obj=_metadata_fields(reply)
            title,desc,tags=(obj[k] for k in ("title","description","tags"))
            if not isinstance(title,str) or not isinstance(desc,str) or not isinstance(tags,list): raise ValueError()
            if not 3<=len(title.strip())<=85 or not 3<=len(desc.strip())<=900: raise ValueError()
            clean=[]
            for tag in tags:
                if isinstance(tag,str) and 2<=len(tag.strip())<=40 and tag.strip().casefold() not in {x.casefold() for x in clean}:
                    clean.append(tag.strip())
            if not 5<=len(clean)<=12: raise ValueError()
            while len(", ".join(clean))+sum(2 for t in clean if " " in t)>500 and len(clean)>5: clean.pop()
            seo={"title":title.strip()+suffix,"description":desc.strip(),
                 "tags":clean,"source":"workspace"}
            try:
                assert_seo_isolated(seo,settings.get("topic",""))
            except ProductionMentionError:
                if attempt: raise
                time.sleep(max(0,min(60,float(os.getenv("WORKSPACE_MIN_INTERVAL","5")))))
                continue
            return seo
    except Exception:
        return fallback

def thumbnail(video,path,title,short=False):
    """Frame-based original illustration, readable title, no copyrighted art search."""
    frame=path.with_suffix(".frame.png")
    try:
        size=(720,1280) if short else (1280,720)
        # Sample only this video's own frames, avoiding dark opening transitions.
        try:
            duration=float(run(["ffprobe","-v","error","-show_entries","format=duration",
                                "-of","default=nw=1:nk=1",video]).stdout)
            positions=[min(max(.5,duration*f),duration*.9) for f in (.08,.24,.42)] if duration>1 else [.1]
        except Exception: positions=[.5]
        best=None; best_score=-float("inf")
        for position in positions:
            try:
                frame.unlink(missing_ok=True)
                ffmpeg("-ss",str(position),"-i",video,"-frames:v","1",frame)
                with Image.open(frame) as source: candidate=ImageOps.fit(source.convert("RGB"),size)
                gray=candidate.resize((96,96)).convert("L")
                stats=ImageStat.Stat(gray)
                score=stats.stddev[0]-abs(stats.mean[0]-125)*.35
                if score>best_score: best,best_score=candidate,score
            except Exception: continue
        if best is None: raise ValueError("Aucune image exploitable pour la miniature.")
        base=best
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
