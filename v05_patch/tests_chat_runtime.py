from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest import mock

from local_ai_studio.services.text_engine import TextEngine


class FakeResponse:
    ok = True
    status_code = 200
    text = ""

    def __init__(self, payload):
        self.payload = payload

    def json(self):
        return self.payload


class FakeProcess:
    def __init__(self):
        self.terminated = False

    def poll(self):
        return None

    def terminate(self):
        self.terminated = True

    def wait(self, timeout=None):
        return 0

    def kill(self):
        raise AssertionError("Unexpected forced kill")


class TextEngineTests(unittest.TestCase):
    def make_engine(self, root):
        model = root / "test.gguf"
        model.write_bytes(b"fake model")
        return TextEngine({
            "data_dir": str(root / "data"),
            "text_model_path": str(model),
            "text_base_url": "http://127.0.0.1:8080/v1",
            "text_model_name": "local-model",
            "context_length": 4096,
            "gpu_layers": 0,
            "llama_backend": "cpu",
        })

    def test_json_chat_response_is_returned_and_display_callback_called(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = self.make_engine(Path(tmp))
            callback = mock.Mock()
            response = FakeResponse({"choices": [{
                "message": {"role": "assistant", "content": "Hello from local model."},
                "finish_reason": "stop"
            }]})
            with mock.patch("local_ai_studio.services.text_engine.requests.post", return_value=response) as post:
                answer = engine.chat([{"role": "user", "content": "hi"}], stream_callback=callback)
            self.assertEqual(answer, "Hello from local model.")
            callback.assert_called_once_with(answer)
            self.assertFalse(post.call_args.kwargs["json"]["stream"])

    def test_content_blocks_are_joined(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = self.make_engine(Path(tmp))
            response = FakeResponse({"choices": [{"message": {"content": [
                {"type": "text", "text": "Part one."},
                {"type": "text", "text": "Part two."}
            ]}}]})
            with mock.patch("local_ai_studio.services.text_engine.requests.post", return_value=response):
                answer = engine.chat([{"role": "user", "content": "hi"}])
            self.assertEqual(answer, "Part one.\nPart two.")

    def test_empty_completion_is_reported_not_saved_as_blank(self):
        with tempfile.TemporaryDirectory() as tmp:
            engine = self.make_engine(Path(tmp))
            response = FakeResponse({"choices": [{"message": {"content": ""}, "finish_reason": "stop"}]})
            with mock.patch("local_ai_studio.services.text_engine.requests.post", return_value=response):
                with self.assertRaisesRegex(RuntimeError, "empty answer"):
                    engine.chat([{"role": "user", "content": "hi"}])

    def test_server_process_is_reused_between_chat_turns(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            engine = self.make_engine(root)
            exe = root / "llama-server.exe"
            exe.write_bytes(b"fake executable")
            proc = FakeProcess()
            with mock.patch.object(engine, "_resolve_server", return_value=(exe, "cpu")), \
                 mock.patch.object(engine, "_healthy", side_effect=[False, True, True]), \
                 mock.patch("local_ai_studio.services.text_engine.subprocess.Popen", return_value=proc) as popen:
                engine.start()
                engine.start()
            popen.assert_called_once()
            engine.stop()
            self.assertTrue(proc.terminated)


if __name__ == "__main__":
    unittest.main(verbosity=2)
