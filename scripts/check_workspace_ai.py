"""Opt-in live diagnostic, never used in automatic CI or on real book content."""
import os
import json
import argparse
import sys
from pathlib import Path
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from app.providers.llm import scenes
from app.providers.workspace import WorkspaceClient, WorkspaceError

if __name__=="__main__":
    parser=argparse.ArgumentParser(description="Live Workspace API diagnostic with synthetic text only.")
    parser.add_argument("--multi",action="store_true",help="Test 3 distinct scenes instead of one")
    parser.add_argument("--health-only",action="store_true",help="Validate HTTPS and API authentication without contacting Google")
    parser.add_argument("--raw",action="store_true",help="Print bounded raw replies for the synthetic test only (no real books or credentials)")
    parser.add_argument("--manuscript",action="store_true",help="Test original fiction writing and editorial validation (no rendering or publication)")
    parser.add_argument("--expect-engine",choices=["ollama","google_ai_search_cli"],help="Fail before inference if the selected Workspace backend differs")
    args=parser.parse_args()
    os.environ["LLM_PROVIDER"]="workspace"
    try:
        health=WorkspaceClient().health()
        print("API Workspace:",health.get("status"),"Version:",health.get("api_version"),"Moteur:",health.get("engine"),flush=True)
        if args.expect_engine and health.get("engine")!=args.expect_engine:
            print("Moteur Workspace inattendu : aucun test lancé.",flush=True)
            sys.exit(1)
    except WorkspaceError as e:
        print("API Workspace:",e.code)
        sys.exit(1)
    if args.health_only:
        sys.exit(0 if health.get("status")=="ok" and health.get("api_version")=="1" else 1)
    if args.manuscript:
        from app.autopilot import Settings, write_script
        try:
            result=write_script(Settings(topic="Mystère fictif dans un château, tout public",language="fr").model_dump(),60,
                                progress=lambda p: print("Manuscrit:",json.dumps(p,ensure_ascii=False),flush=True))
        except (WorkspaceError,ValueError) as e:
            print("Manuscrit : échec",str(e),flush=True)
            sys.exit(1)
        print("Manuscrit : validé,",len(result.split()),"mots",flush=True)
        sys.exit(0)
    text="Layla tremblait de peur en entendant des pas dans le couloir sombre."
    if args.multi:
        text+="\n\nSami se mit à rire en découvrant la surprise.\n\nLa pluie tombait sur les fenêtres du vieux château."
    def show_reply(reply):
        print("Réponse IA brute (test fictif, 4000 caractères max):",json.dumps(reply[:4000],ensure_ascii=False),flush=True)
    result,warnings=scenes(text,"fr",response_observer=show_reply if args.raw else None)
    for s in result:
        print("Scène:",s["id"],"Provider:",s["annotation_provider"],"Requêtes:",s.get("annotation_attempts"))
        print("Emotion:",s["emotion"],"Intensité:",s["intensity"],"Ambiance:",s["ambience"])
        if s.get("annotation_error"): print("Code:",s["annotation_error_code"],"Cause:",s["annotation_error"])
        if s.get("annotation_notes"): print(*s["annotation_notes"])
    if warnings:
        print(*warnings)
        sys.exit(1)
