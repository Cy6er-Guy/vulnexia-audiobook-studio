"""Offline tests of the local text backend; no real inference or network traffic."""
import json
import os
import sys
import unittest
from io import BytesIO
from unittest.mock import patch, MagicMock
from urllib.error import HTTPError, URLError

from scripts import workspace_ollama as o


class LocalEngineTests(unittest.TestCase):
    def setUp(self):
        env = patch.dict(os.environ, {"WORKSPACE_OLLAMA_MODEL":"qwen2.5:7b",
                                      "WORKSPACE_OLLAMA_THREADS":"4",
                                      "WORKSPACE_OLLAMA_TIMEOUT":"600"})
        env.start()
        self.addCleanup(env.stop)
        opener = patch.object(o.urllib.request, "build_opener")
        self.builder = opener.start()
        self.addCleanup(opener.stop)
        self.open = self.builder.return_value.open

    def reply(self, **fields):
        response = dict(response="Un récit original.", done=True, done_reason="stop")
        response.update(fields)
        self.open.return_value.__enter__.return_value.read.return_value = json.dumps(response).encode()

    def test_text_only_cpu_request_and_complete_response(self):
        self.reply()
        self.assertEqual(o.generate_ollama("Un conte.", RuntimeError), ("Un récit original.", False))
        request = self.open.call_args.args[0]
        self.assertEqual(request.full_url,"http://workspace-ollama:11434/api/generate")
        self.assertEqual(self.open.call_args.kwargs["timeout"],600)
        data = json.loads(request.data)
        self.assertEqual(data["model"],"qwen2.5:7b")
        self.assertFalse(data["stream"])
        self.assertEqual(data["options"]["num_gpu"],0)
        self.assertEqual(data["options"]["num_thread"],4)
        self.assertNotIn("images",data)
        self.assertNotIn("Authorization",request.headers)
        self.open.assert_called_once()

    def test_truncated_output_is_not_complete(self):
        self.reply(done_reason="length")
        self.assertEqual(o.generate_ollama("Test",RuntimeError),("Un récit original.",True))

    def test_incomplete_or_invalid_response_rejected(self):
        for fields in ({"done":False},{"response":""},{"response":None},
                       {"done_reason":"unknown"},{"error":"internal detail"}):
            self.reply(**fields)
            with self.assertRaisesRegex(RuntimeError,"workspace_engine_http"):
                o.generate_ollama("Test",RuntimeError)

    def test_errors_are_classified_without_replay(self):
        for exc,code in [
            (HTTPError(o.URL,404,"missing",{},BytesIO()),"workspace_config"),
            (HTTPError(o.URL,503,"busy",{},BytesIO()),"workspace_busy"),
            (HTTPError(o.URL,500,"failure",{},BytesIO()),"workspace_engine_http"),
            (URLError(ConnectionRefusedError()),"workspace_ollama_unreachable"),
            (TimeoutError(),"workspace_transport"),
        ]:
            with self.subTest(code=code):
                self.open.reset_mock()
                self.open.side_effect=exc
                with self.assertRaisesRegex(RuntimeError,code):
                    o.generate_ollama("Test",RuntimeError)
                self.open.assert_called_once()

    def test_invalid_configuration_does_not_make_request(self):
        with patch.dict(os.environ,{"WORKSPACE_OLLAMA_TIMEOUT":"9999"}):
            with self.assertRaisesRegex(RuntimeError,"workspace_config"):
                o.generate_ollama("Test",RuntimeError)
        self.open.assert_not_called()


if __name__=="__main__":
    unittest.main()
