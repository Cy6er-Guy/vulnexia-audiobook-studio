"""Opt-in live diagnostic, never used in automatic CI or on real book content."""
import os
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.providers.llm import scenes

if __name__=="__main__":
    os.environ["LLM_PROVIDER"]="google_ai"
    result,warnings=scenes("Layla tremblait de peur en entendant des pas dans le couloir sombre.","fr")
    print("Provider:",result[0]["annotation_provider"])
    print("Emotion:",result[0]["emotion"],"Intensité:",result[0]["intensity"],"Ambiance:",result[0]["ambience"])
    if warnings:
        print(*warnings)
        sys.exit(1)
