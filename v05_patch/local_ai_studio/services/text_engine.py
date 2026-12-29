from __future__ import annotations

import base64
import mimetypes
import os
import subprocess
import sys
import time
from pathlib import Path

import requests


def _app_roots() -> list[Path]:
    """Return likely application roots for both PyInstaller and source runs."""
    roots: list[Path] = []
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        roots.append(Path(meipass).resolve())
    roots.append(Path(__file__).resolve().parents[2])
    unique: list[Path] = []
    seen: set[str] = set()
    for root in roots:
        key = str(root).casefold()
        if key not in seen:
            seen.add(key)
            unique.append(root)
    return unique


def find_bundled_server(backend: str = "cpu", roots: list[Path] | None = None) -> Path | None:
    """Find bundled llama-server.exe; Vulkan falls back to CPU if unavailable."""
    requested = "vulkan" if str(backend).lower() == "vulkan" else "cpu"
    order = [requested] if requested == "cpu" else ["vulkan", "cpu"]
    for root in roots if roots is not None else _app_roots():
        for name in order:
            candidate = root / "runtime" / "llama.cpp" / name / "llama-server.exe"
            if candidate.is_file():
                return candidate
    return None


def resolve_llama_server(cfg: dict) -> tuple[Path, str]:
    """Resolve a legacy user override or the integrated runtime."""
    configured = str(cfg.get("llama_server", "") or "").strip()
    if configured:
        explicit = Path(configured).expanduser()
        if explicit.is_file():
            backend = "vulkan" if str(cfg.get("llama_backend", "cpu")).lower() == "vulkan" else "cpu"
            return explicit.resolve(), backend

    requested = "vulkan" if str(cfg.get("llama_backend", "cpu")).lower() == "vulkan" else "cpu"
    bundled = find_bundled_server(requested)
    if bundled is None:
        raise RuntimeError(
            "The integrated llama.cpp runtime was not found. Reinstall the complete "
            "Local AI Studio package (do not copy only the EXE), then try again."
        )
    actual_backend = "vulkan" if bundled.parent.name.lower() == "vulkan" else "cpu"
    return bundled.resolve(), actual_backend


def has_bundled_backend(backend: str, roots: list[Path] | None = None) -> bool:
    name = "vulkan" if str(backend).lower() == "vulkan" else "cpu"
    return any(
        (root / "runtime" / "llama.cpp" / name / "llama-server.exe").is_file()
        for root in (roots if roots is not None else _app_roots())
    )


def bundled_runtime_status() -> str:
    cpu = has_bundled_backend("cpu")
    vulkan = has_bundled_backend("vulkan")
    if cpu and vulkan:
        return "Integrated llama.cpp runtime: CPU and Vulkan builds included. No separate server download is required."
    if cpu:
        return "Integrated llama.cpp CPU runtime is ready. Vulkan runtime is not included in this package."
    return "Integrated llama.cpp runtime is missing. Reinstall the complete application folder."


class TextEngine:
    def __init__(self, cfg):
        self.cfg = cfg
        self.proc = None
        self.runtime_backend = "cpu"

    def start(self):
        exe, backend = resolve_llama_server(self.cfg)
        self.runtime_backend = backend
        model = str(self.cfg.get("text_model_path", "") or "").strip()
        if not model or not Path(model).is_file():
            raise RuntimeError("Select a valid GGUF model in Settings / Models.")
        if self.proc and self.proc.poll() is None:
            return

        gpu_layers = int(self.cfg.get("gpu_layers", 0)) if backend == "vulkan" else 0
        cmd = [
            str(exe), "-m", model,
            "--host", "127.0.0.1", "--port", "8080",
            "-c", str(self.cfg.get("context_length", 8192)),
            "-ngl", str(max(0, gpu_layers)),
        ]
        mmproj = str(self.cfg.get("mmproj_path", "") or "").strip()
        if mmproj:
            if not Path(mmproj).is_file():
                raise RuntimeError("The selected vision mmproj file does not exist.")
            cmd.extend(["--mmproj", mmproj])

        env = os.environ.copy()
        env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
        self.proc = subprocess.Popen(
            cmd,
            cwd=str(exe.parent),
            env=env,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        for _ in range(90):
            if self.proc.poll() is not None:
                raise RuntimeError(
                    f"Bundled llama.cpp ({backend}) exited during startup. "
                    "Try CPU backend, reduce context length, or check that the GGUF is supported."
                )
            try:
                if requests.get("http://127.0.0.1:8080/health", timeout=1).ok:
                    return
            except requests.RequestException:
                pass
            time.sleep(0.5)
        raise RuntimeError(
            "llama.cpp did not become ready. Try CPU backend, reduce context length, "
            "or check the selected GGUF and available RAM."
        )

    @staticmethod
    def image_data_url(path):
        mime = mimetypes.guess_type(path)[0] or "image/jpeg"
        with open(path, "rb") as f:
            encoded = base64.b64encode(f.read()).decode("ascii")
        return f"data:{mime};base64,{encoded}"

    def chat(self, messages, stream_callback=None, image_path=None):
        url = self.cfg.get("text_base_url", "http://127.0.0.1:8080/v1").rstrip("/") + "/chat/completions"
        payload_messages = [dict(m) for m in messages]
        if image_path and payload_messages and payload_messages[-1].get("role") == "user":
            last = payload_messages[-1]
            txt = last.get("content", "")
            last["content"] = [
                {"type": "text", "text": txt},
                {"type": "image_url", "image_url": {"url": self.image_data_url(image_path)}},
            ]
        payload = {
            "model": self.cfg.get("text_model_name", "local-model"),
            "messages": payload_messages,
            "temperature": 0.7,
            "stream": bool(stream_callback),
        }
        if stream_callback:
            with requests.post(url, json=payload, stream=True, timeout=900) as r:
                r.raise_for_status()
                import json
                for line in r.iter_lines(decode_unicode=True):
                    if line and line.startswith("data: "):
                        data = line[6:]
                        if data == "[DONE]":
                            break
                        try:
                            part = json.loads(data)["choices"][0]["delta"].get("content", "")
                            if isinstance(part, str) and part:
                                stream_callback(part)
                        except (ValueError, KeyError, IndexError, TypeError):
                            pass
            return ""
        r = requests.post(url, json=payload, timeout=900)
        r.raise_for_status()
        return r.json()["choices"][0]["message"]["content"]
