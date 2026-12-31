import json
import os
import unittest
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError

from app.providers.workspace import WorkspaceClient, WorkspaceError
from app.providers.llm import scenes

ENV={"LLM_PROVIDER":"workspace","WORKSPACE_API_URL":"https://workspace.example:55661/api/v1",
     "WORKSPACE_API_KEY":"local-test-token","WORKSPACE_TOKEN_FILE":"","WORKSPACE_CA_FILE":"",
     "WORKSPACE_MIN_INTERVAL":"0","WORKSPACE_ATTEMPTS":"2","WORKSPACE_MAX_REQUESTS":"100"}
ANNOTATION={"speaker":"Layla","emotion":"tendu","intensity":.94,"pace":.85,
            "visual_prompt":"A dark forest","voice":"","ambience":"wind","ambience_volume":.22}

def response(body):
    r=MagicMock()
    r.__enter__.return_value.read.return_value=json.dumps(body).encode()
    return r

class TestWorkspace(unittest.TestCase):
    def test_api_contract_and_provenance(self):
        reply={"reply":json.dumps(ANNOTATION),"meta":{"partial":False,"context_truncated":False}}
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),response(reply),response(reply)]
            result,warnings=scenes("Il pleut.\n\nLa forêt est sombre.")
            self.assertFalse(warnings)
            self.assertEqual([s["annotation_provider"] for s in result],["workspace","workspace"])
            self.assertEqual(result[0]["intensity"],.94)
            requests=[call.args[0] for call in op.open.call_args_list]
            self.assertEqual([r.full_url.split("/")[-1] for r in requests],["conversations","ask","ask"])
            self.assertEqual(requests[1].get_header("Authorization"),"Bearer local-test-token")
            self.assertEqual(requests[1].get_header("X-vulnexia-request"),"1")
            data=json.loads(requests[1].data)
            self.assertEqual(data["conversation_id"],7)
            self.assertIs(data["history"],False)
            self.assertEqual(data["file_ids"],[])
            self.assertIn("Il pleut.",data["prompt"])
    def test_errors_stop_without_direct_google(self):
        for status,code in [(401,"workspace_auth"),(429,"workspace_busy"),(502,"workspace_engine")]:
            with self.subTest(status=status),patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build,patch("app.providers.llm.run_google") as direct:
                op=build.return_value
                op.open.side_effect=[response({"id":7}),HTTPError("https://workspace.example",status,"test",{},None)]
                result,warnings=scenes("Il pleut.\n\nLa forêt est sombre.")
                self.assertEqual(op.open.call_count,2)
                self.assertEqual(result[0]["annotation_error_code"],code)
                self.assertEqual(result[1]["annotation_provider"],"rules")
                self.assertEqual(result[1]["annotation_error_code"],"workspace_suspended")
                self.assertEqual(result[1]["annotation_attempts"],0)
                direct.assert_not_called()
    def test_selector_access_and_http_diagnostics_never_retry(self):
        from io import BytesIO
        for code in ("workspace_selector","workspace_access","workspace_engine_http","workspace_response_missing"):
            with self.subTest(code=code),patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
                error=HTTPError("https://workspace.example",502,"test",{},BytesIO(json.dumps({"reply":"["+code+"]"}).encode()))
                op=build.return_value
                op.open.side_effect=[response({"id":7}),error]
                result,_=scenes("Il pleut.\n\nLa forêt est sombre.")
                self.assertEqual(result[0]["annotation_error_code"],code)
                self.assertEqual(result[1]["annotation_error_code"],"workspace_suspended")
                self.assertEqual(op.open.call_count,2)

    def test_local_engine_diagnostic_codes(self):
        from io import BytesIO
        for marker,code in (("workspace_config","workspace_config"),("workspace_transport","workspace_transport"),("workspace_ollama_unreachable","workspace_unreachable")):
            with self.subTest(code=code),patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
                error=HTTPError("https://workspace.example",502,"test",{},BytesIO(json.dumps({"reply":"["+marker+"]"}).encode()))
                op=build.return_value
                op.open.side_effect=[response({"id":7}),error]
                result,_=scenes("Il pleut.\n\nLa forêt est sombre.")
                self.assertEqual(result[0]["annotation_error_code"],code)
                self.assertEqual(result[1]["annotation_error_code"],"workspace_suspended")
                self.assertEqual(op.open.call_count,2)

    def test_timeout_not_replayed(self):
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),TimeoutError()]
            result,_=scenes("Il pleut.\n\nLa forêt est sombre.")
            self.assertEqual(result[0]["annotation_error_code"],"workspace_transport")
            self.assertEqual(op.open.call_count,2)
    def test_partial_then_valid(self):
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),response({"reply":"partial","meta":{"partial":True}}),response({"reply":json.dumps(ANNOTATION),"meta":{"partial":False}})]
            result,warnings=scenes("Il pleut.")
            self.assertFalse(warnings)
            self.assertEqual(result[0]["annotation_attempts"],2)
    def test_reject_insecure_url(self):
        with patch.dict(os.environ,dict(ENV,WORKSPACE_API_URL="http://workspace.example/api/v1")):
            with self.assertRaises(WorkspaceError) as cm:
                WorkspaceClient()
            self.assertEqual(cm.exception.code,"workspace_config")
    def test_oversize(self):
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            with self.assertRaises(WorkspaceError) as cm:
                WorkspaceClient().ask("a"*4001)
            self.assertEqual(cm.exception.code,"oversized")
            build.return_value.open.assert_not_called()

    def test_markdown_and_french_fields(self):
        reply={"reply":"Voici les annotations :\n- **Personnage :** Layla\n- **Émotion :** tense\n- **Intensité :** 94%\n- **Débit :** 0,85\n- **Prompt visuel :** A dark forest\n- **Ambiance :** wind\n- **Volume ambiance :** 22%","meta":{"partial":False}}
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),response(reply)]
            result,warnings=scenes("Il pleut.")
            self.assertFalse(warnings)
            self.assertEqual(result[0]["annotation_provider"],"workspace")
            self.assertEqual(result[0]["emotion"],"tendu")
            self.assertEqual(result[0]["intensity"],.94)
            self.assertEqual(result[0]["pace"],.85)

    def test_retry_changes_format_and_preserves_input(self):
        reply={"reply":"No structured response", "meta":{"partial":False}}
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),response(reply),response({"reply":json.dumps(ANNOTATION),"meta":{"partial":False}})]
            observed=[]
            result,warnings=scenes("Il pleut.",response_observer=observed.append)
            self.assertFalse(warnings)
            prompts=[json.loads(c.args[0].data)["prompt"] for c in op.open.call_args_list[1:]]
            self.assertIn("eight separate labeled lines",prompts[0])
            self.assertIn("single valid JSON object",prompts[1])
            self.assertTrue(all("Il pleut." in p for p in prompts))
            self.assertEqual(observed,[reply["reply"],json.dumps(ANNOTATION)])

    def test_table_and_escaped_json(self):
        from app.providers.llm import extract_annotation, GoogleAIError
        table="| Field | Value |\n|---|---|\n| speaker | Layla |\n| emotion | tendu |\n| intensity | 0.94 |\n| pace | 0.85 |\n| visual_prompt | A dark forest |"
        self.assertEqual(extract_annotation(table)["visual_prompt"],"A dark forest")
        mangled=json.dumps(ANNOTATION).replace('"',r'\"').replace("{",r"\{").replace("}",r"\}")
        self.assertEqual(extract_annotation(mangled)["speaker"],"Layla")
        with self.assertRaises(GoogleAIError):
            extract_annotation("speaker: Layla\nemotion: tendu\nintensity: 0.9")

    def test_workspace_engine_timeout_distinct(self):
        from io import BytesIO
        error=HTTPError("https://workspace.example",502,"bad gateway",{},
                        BytesIO(json.dumps({"reply":"Le moteur a dépassé le délai imparti."}).encode()))
        with patch.dict(os.environ,ENV),patch("urllib.request.build_opener") as build:
            op=build.return_value
            op.open.side_effect=[response({"id":7}),error]
            result,_=scenes("Il pleut.")
            self.assertEqual(result[0]["annotation_error_code"],"workspace_engine_timeout")
            self.assertEqual(op.open.call_count,2)


    def test_third_attempt_compact_core_fields(self):
        with patch.dict(os.environ,dict(ENV,WORKSPACE_ATTEMPTS="3")),patch("urllib.request.build_opener") as build:
            op=build.return_value
            invalid=response({"reply":"not structured","meta":{}})
            valid=response({"reply":"speaker=Layla\nemotion=tendu\nintensity=0.94\npace=0.85\nvisual_prompt=A forest: fog","meta":{}})
            op.open.side_effect=[response({"id":7}),invalid,invalid,valid]
            result,warnings=scenes("Il pleut.")
            self.assertFalse(warnings)
            self.assertEqual(result[0]["annotation_provider"],"workspace")
            self.assertEqual(result[0]["annotation_attempts"],3)
            self.assertEqual(result[0]["visual_prompt"],"A forest: fog")
            self.assertIn("five separate lines",json.loads(op.open.call_args.args[0].data)["prompt"])

    def test_third_attempt_respects_budget_and_auth_stop(self):
        for limit,expected,status in [("2","budget",None),("100","workspace_auth",401)]:
            with self.subTest(limit=limit),patch.dict(os.environ,dict(ENV,WORKSPACE_ATTEMPTS="3",WORKSPACE_MAX_REQUESTS=limit)),patch("urllib.request.build_opener") as build:
                op=build.return_value
                invalid=response({"reply":"not structured","meta":{}})
                op.open.side_effect=([response({"id":7}),invalid,invalid] if status is None else
                                     [response({"id":7}),HTTPError("https://workspace.example",status,"test",{},None)])
                result,_=scenes("Il pleut.")
                self.assertEqual(result[0]["annotation_error_code"],expected)
                self.assertEqual(op.open.call_count,3 if status is None else 2)
