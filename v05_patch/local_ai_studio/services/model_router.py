from __future__ import annotations

import re
from pathlib import Path
from typing import Any


IMAGE_PATTERNS = (
    r"\b(generate|create|make|draw|paint|render|design)\b.{0,50}\b(image|picture|photo|illustration|artwork|wallpaper|logo)\b",
    r"\b(image|picture|photo|illustration|artwork|wallpaper|logo)\b.{0,50}\b(generate|create|make|draw|paint|render)\b",
    r"\b(text[- ]to[- ]image|image generation|ghibli style|anime style image)\b",
)
CODE_WORDS = {"code", "coding", "program", "programming", "debug", "python", "javascript", "typescript", "sql", "html", "css", "java", "rust", "c++", "script", "function", "api"}
REASON_WORDS = {"prove", "derive", "reason", "reasoning", "analyze", "analysis", "solve", "mathematical", "equation", "hypothesis", "compare", "evaluate", "critically"}
VISION_WORDS = {"image", "photo", "picture", "screenshot", "diagram", "chart", "figure"}


class ModelRouter:
    """Small transparent capability router for installed local GGUF models."""

    @staticmethod
    def infer_task(prompt: str, has_image: bool = False) -> str:
        text = str(prompt or "").lower()
        if any(re.search(pattern, text, re.I) for pattern in IMAGE_PATTERNS):
            return "image"
        tokens = set(re.findall(r"[a-zA-Z+#.]{2,}", text))
        if has_image:
            return "vision"
        if tokens & CODE_WORDS:
            return "code"
        if tokens & REASON_WORDS:
            return "reasoning"
        return "text"

    @staticmethod
    def choose(prompt: str, models: list[dict[str, Any]], active_id: str = "",
               mode: str = "auto", has_image: bool = False) -> dict[str, Any]:
        task = ModelRouter.infer_task(prompt, has_image=has_image)
        candidates = [m for m in models if isinstance(m, dict) and m.get("path") and Path(str(m["path"])).is_file()]
        if mode != "auto":
            if str(active_id) == "comfyui_flux2_klein":
                return {"task": "image", "model": None, "reason": "Manual override: FLUX.2 Klein via ComfyUI."}
            selected = next((m for m in candidates if str(m.get("id")) == str(active_id)), None)
            return {"task": "text", "model": selected, "reason": "Manual model selection overrides automatic routing."}
        if task == "image":
            return {"task": task, "model": None, "reason": "Image-generation intent detected; route to ComfyUI."}
        if not candidates:
            return {"task": task, "model": None, "reason": "No registered model profile; use the current default model."}
        if task == "vision" and not any("vision" in {str(x).lower() for x in m.get("capabilities", [])} for m in candidates):
            return {"task": task, "model": None, "reason": "No vision-capable GGUF model is registered. Add a vision model and its mmproj file in Model Hub."}
        capability = {"text": "text", "code": "code", "reasoning": "reasoning", "vision": "vision"}[task]
        ranked = []
        for index, model in enumerate(candidates):
            caps = {str(x).lower() for x in model.get("capabilities", ["text"])}
            score = 5 if capability in caps else 0
            if "text" in caps:
                score += 1
            if str(model.get("id")) == str(active_id):
                score += 0.15
            ranked.append((score, -index, model))
        ranked.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return {"task": task, "model": ranked[0][2], "reason": f"Best installed capability match: {capability}."}
