"""Optional local annotation; never ask an LLM to rewrite source text."""
import json
import os
import re
from abc import ABC, abstractmethod
import urllib.request

EMOTIONS = ["neutre","heureux","nerveux","triste","en_colere","tendu","sarcastique"]
RULES = {
 "heureux": r"heureu|joie|souri|ri[ts]|joy|happy|smil|laugh|فرح|سعيد",
 "nerveux": r"nerveu|trembl|angoiss|nervous|anxious|خائف|قلق",
 "triste": r"trist|pleur|larm|sad|cry|tears|حزين|بكى",
 "en_colere": r"colère|furieu|rage|angry|furious|غاضب",
 "tendu": r"danger|silence|menace|tension|panic|خطر",
 "sarcastique": r"sarcas|ironi|ironically|so much for|ساخر",
}
def split_text(text):
    # Retain paragraphs and dialogue boundaries; hard cap exceptionally long sentences.
    chunks = []
    for para in re.split(r"\n\s*\n|\n(?=\s*[—–-])", text.strip()):
        sentences = re.split(r"(?<=[.!?…؟])\s+", para.strip())
        current = []
        for sentence in sentences:
            words = sentence.split()
            while words:
                take = min(90-len(current), len(words))
                current.extend(words[:take]); words = words[take:]
                if len(current) >= 90 or (len(current) >= 40 and not words):
                    chunks.append(" ".join(current)); current=[]
        if current:
            chunks.append(" ".join(current))
    return chunks

class LLMProvider(ABC):
    @abstractmethod
    def annotate(self, text): ...

class Rules(LLMProvider):
    def annotate(self, text):
        emotion = next((e for e, pattern in RULES.items() if re.search(pattern,text,re.I)), "neutre")
        speaker_match = re.match(r"^([\wÀ-ÿ ]{1,32}):\s+", text)
        speaker = speaker_match[1].strip() if speaker_match else ("personnage" if text.startswith(("—","–","\"","«")) else "narrateur")
        return {"speaker":speaker,"emotion":emotion,"intensity":0.65 if emotion!="neutre" else 0.1,
                "pace":1.0,"visual_prompt":text[:350]}

class Ollama(LLMProvider):
    def annotate(self, text):
        prompt = ("Annotate this passage without rewriting it. Return JSON only with speaker, emotion (one of "
                  + ", ".join(EMOTIONS) + "), intensity 0-1, pace 0.8-1.2, visual_prompt (describe the setting, no text). Passage: "+text)
        payload = json.dumps({"model":os.getenv("OLLAMA_MODEL","qwen2.5:1.5b"),"prompt":prompt,"stream":False,"format":"json",
                              "options":{"num_gpu":0,"num_predict":250,"num_ctx":2048}}).encode()
        req = urllib.request.Request(os.getenv("OLLAMA_URL","http://ollama:11434")+"/api/generate",payload,{"Content-Type":"application/json"})
        with urllib.request.urlopen(req,timeout=int(os.getenv("LLM_TIMEOUT","60"))) as r:
            raw=json.loads(json.load(r)["response"])
        if raw["emotion"] not in EMOTIONS: raise ValueError("Invalid emotion")
        return {"speaker":str(raw["speaker"])[:80],"emotion":raw["emotion"],
                "intensity":max(0,min(1,float(raw["intensity"]))),"pace":max(.8,min(1.2,float(raw["pace"]))),
                "visual_prompt":str(raw["visual_prompt"])[:1000]}

def scenes(text):
    provider = Ollama() if os.getenv("LLM_PROVIDER")=="ollama" else Rules()
    out, warnings = [], []
    for i,chunk in enumerate(split_text(text)):
        try: annotation=provider.annotate(chunk)
        except Exception:
            annotation=Rules().annotate(chunk)
            if not warnings: warnings.append("Ollama indisponible ou annotation invalide : règles locales utilisées.")
            provider=Rules()
        out.append(dict(id=i+1,text=chunk,**annotation))
    return out,warnings
