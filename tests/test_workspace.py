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
                direct.assert_not_called()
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
