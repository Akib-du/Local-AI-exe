import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from local_ai_studio.services.model_router import ModelRouter


class ModelRouterTests(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.text = Path(self.temp.name) / "general.gguf"
        self.code = Path(self.temp.name) / "coder.gguf"
        self.reason = Path(self.temp.name) / "reasoner.gguf"
        for p in (self.text, self.code, self.reason):
            p.write_bytes(b"test")
        self.models = [
            {"id": "general", "name": "General", "path": str(self.text), "capabilities": ["text"]},
            {"id": "coder", "name": "Coder", "path": str(self.code), "capabilities": ["text", "code"]},
            {"id": "reasoner", "name": "Reasoner", "path": str(self.reason), "capabilities": ["text", "reasoning"]},
        ]

    def test_image_prompt_routes_to_comfyui(self):
        result = ModelRouter.choose("Create an image of a rainy cyberpunk city", self.models)
        self.assertEqual(result["task"], "image")
        self.assertIsNone(result["model"])

    def test_code_prompt_selects_coding_model(self):
        result = ModelRouter.choose("Debug this Python function", self.models)
        self.assertEqual(result["task"], "code")
        self.assertEqual(result["model"]["id"], "coder")

    def test_reasoning_prompt_selects_reasoning_model(self):
        result = ModelRouter.choose("Prove this theorem and derive the equation", self.models)
        self.assertEqual(result["task"], "reasoning")
        self.assertEqual(result["model"]["id"], "reasoner")

    def test_manual_selection_is_respected(self):
        result = ModelRouter.choose("Write a Python script", self.models, active_id="general", mode="manual")
        self.assertEqual(result["model"]["id"], "general")

    def test_manual_image_model_override_is_respected(self):
        result = ModelRouter.choose("Explain this code", self.models, active_id="comfyui_flux2_klein", mode="manual")
        self.assertEqual(result["task"], "image")

    def test_attached_image_routes_to_vision(self):
        result = ModelRouter.choose("What is in this picture?", self.models, has_image=True)
        self.assertEqual(result["task"], "vision")
        self.assertIsNone(result["model"])

    def test_empty_library_falls_back(self):
        result = ModelRouter.choose("Hello", [])
        self.assertIsNone(result["model"])
        self.assertEqual(result["task"], "text")


if __name__ == "__main__":
    unittest.main()
