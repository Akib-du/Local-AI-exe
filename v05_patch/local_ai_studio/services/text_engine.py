from __future__ import annotations

import base64
import mimetypes
import os
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import requests


def _app_roots() -> list[Path]:
    roots = []
    if getattr(sys, "frozen", False):
        roots.append(Path(sys.executable).resolve().parent)
    if getattr(sys, "_MEIPASS", None):
        roots.append(Path(sys._MEIPASS).resolve())
    roots.append(Path(__file__).resolve().parents[2])
    result, seen = [], set()
    for root in roots:
        key = str(root).casefold()
        if key not in seen:
            result.append(root)
            seen.add(key)
    return result


def find_bundled_server(backend: str = "cpu", roots=None):
    names = ["cpu"] if str(backend).lower() != "vulkan" else ["vulkan", "cpu"]
    for root in (roots if roots is not None else _app_roots()):
        for name in names:
            candidate = Path(root) / "runtime" / "llama.cpp" / name / "llama-server.exe"
            if candidate.is_file():
                return candidate
    return None


def has_bundled_backend(backend: str, roots=None) -> bool:
    name = "vulkan" if str(backend).lower() == "vulkan" else "cpu"
    return any(
        (Path(p) / "runtime" / "llama.cpp" / name / "llama-server.exe").is_file()
        for p in (roots if roots is not None else _app_roots())
    )


def bundled_runtime_status() -> str:
    cpu, vulkan = has_bundled_backend("cpu"), has_bundled_backend("vulkan")
    if cpu and vulkan:
        return "Integrated llama.cpp CPU and Vulkan runtimes are included."
    if cpu:
        return "Integrated llama.cpp CPU runtime is ready."
    return "Integrated llama.cpp runtime is missing. Reinstall the complete application folder."


class TextEngine:
    """Owns one llama.cpp server for the lifetime of the desktop app."""

    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.proc = None
        self.log_path = None
        self.log_handle = None
        self.lock = threading.RLock()
        self.base_url = str(cfg.get("text_base_url", "http://127.0.0.1:8080/v1")).rstrip("/")
        self.backend = "cpu"

    @classmethod
    def find_bundled_server(cls, backend="cpu"):
        return find_bundled_server(backend)

    def _resolve_server(self):
        configured = str(self.cfg.get("llama_server", "") or "").strip()
        if configured and Path(configured).is_file():
            b = "vulkan" if str(self.cfg.get("llama_backend", "cpu")).lower() == "vulkan" else "cpu"
            return Path(configured).resolve(), b
        requested = "vulkan" if str(self.cfg.get("llama_backend", "cpu")).lower() == "vulkan" else "cpu"
        exe = self.find_bundled_server(requested)
        if not exe:
            raise RuntimeError("Bundled llama.cpp was not found. Reinstall the complete Local AI Studio folder.")
        return exe.resolve(), ("vulkan" if exe.parent.name.lower() == "vulkan" else "cpu")

    def _healthy(self):
        try:
            root = self.base_url.rsplit("/v1", 1)[0]
            if not requests.get(root + "/health", timeout=1.5).ok:
                return False
            return requests.get(self.base_url + "/models", timeout=2).ok
        except requests.RequestException:
            return False

    def _log_tail(self):
        try:
            return self.log_path.read_text(encoding="utf-8", errors="replace")[-4500:].strip()
        except (OSError, AttributeError):
            return "No llama.cpp log was created."

    def start(self):
        with self.lock:
            model = str(self.cfg.get("text_model_path", "") or "").strip()
            if not model or not Path(model).is_file():
                raise RuntimeError("No valid GGUF model is selected. Open Settings and choose your model file.")

            # The same TextEngine object is reused by MainWindow, so later chat turns
            # must reuse this server instead of launching another process on port 8080.
            if self.proc is not None and self.proc.poll() is None:
                if self._healthy():
                    return
                raise RuntimeError(f"llama.cpp is running but its API is unavailable.\n{self._log_tail()}")

            # Reuse a compatible local llama.cpp server if one is already running.
            if self._healthy():
                return

            exe, self.backend = self._resolve_server()
            ngl = int(self.cfg.get("gpu_layers", 0)) if self.backend == "vulkan" else 0
            cmd = [str(exe), "-m", model, "--host", "127.0.0.1", "--port", "8080",
                   "-c", str(self.cfg.get("context_length", 8192)), "-ngl", str(max(0, ngl))]
            mmproj = str(self.cfg.get("mmproj_path", "") or "").strip()
            if mmproj:
                if not Path(mmproj).is_file():
                    raise RuntimeError(f"Vision projector file does not exist:\n{mmproj}")
                cmd += ["--mmproj", mmproj]

            data_dir = Path(str(self.cfg.get("data_dir") or Path.home() / "Local AI Studio Data"))
            log_dir = data_dir / "logs"
            log_dir.mkdir(parents=True, exist_ok=True)
            self.log_path = log_dir / "llama-server.log"
            if self.log_handle and not self.log_handle.closed:
                self.log_handle.close()
            self.log_handle = self.log_path.open("w", encoding="utf-8", errors="replace")
            env = os.environ.copy()
            env["PATH"] = str(exe.parent) + os.pathsep + env.get("PATH", "")
            try:
                self.proc = subprocess.Popen(
                    cmd, cwd=str(exe.parent), env=env,
                    stdout=self.log_handle, stderr=subprocess.STDOUT,
                    creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
                )
            except OSError as exc:
                raise RuntimeError(f"Could not launch bundled llama.cpp:\n{exc}") from exc

            deadline = time.monotonic() + 90
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise RuntimeError(
                        f"llama.cpp ({self.backend}) exited during startup.\n"
                        f"Model: {model}\nLog: {self.log_path}\n\n{self._log_tail()}"
                    )
                if self._healthy():
                    return
                time.sleep(0.5)
            raise RuntimeError(f"llama.cpp did not become ready after 90 seconds.\nLog: {self.log_path}\n\n{self._log_tail()}")

    @staticmethod
    def image_data_url(path):
        mime = mimetypes.guess_type(str(path))[0] or "image/jpeg"
        with open(path, "rb") as f:
            return f"data:{mime};base64,{base64.b64encode(f.read()).decode('ascii')}"

    @staticmethod
    def _content_text(content):
        if isinstance(content, str):
            return content.strip()
        if isinstance(content, list):
            return "\n".join(
                item.get("text", "") for item in content
                if isinstance(item, dict) and item.get("type") in {"text", "output_text"}
                and isinstance(item.get("text"), str)
            ).strip()
        return ""

    def chat(self, messages, stream_callback=None, image_path=None):
        items = [dict(m) for m in messages]
        if image_path and items and items[-1].get("role") == "user":
            items[-1]["content"] = [
                {"type": "text", "text": items[-1].get("content", "")},
                {"type": "image_url", "image_url": {"url": self.image_data_url(image_path)}},
            ]
        payload = {
            "model": self.cfg.get("text_model_name", "local-model"),
            "messages": items,
            "temperature": 0.7,
            # Normal JSON responses avoid brittle SSE parsing across llama.cpp builds.
            "stream": False,
        }
        url = self.base_url + "/chat/completions"
        try:
            response = requests.post(url, json=payload, timeout=(20, 900))
            if not response.ok:
                raise RuntimeError(f"llama.cpp API error HTTP {response.status_code}:\n{response.text[:3500]}")
            data = response.json()
        except requests.Timeout as exc:
            raise RuntimeError("The local model timed out. Try CPU mode or reduce the context length.") from exc
        except requests.ConnectionError as exc:
            raise RuntimeError(f"Cannot connect to the local model API at {url}.\n{exc}") from exc
        except ValueError as exc:
            raise RuntimeError("llama.cpp returned invalid JSON instead of a chat response.") from exc

        choices = data.get("choices") if isinstance(data, dict) else None
        if not isinstance(choices, list) or not choices:
            raise RuntimeError(f"llama.cpp returned no completion choices:\n{str(data)[:3500]}")
        choice = choices[0] if isinstance(choices[0], dict) else {}
        msg = choice.get("message") if isinstance(choice.get("message"), dict) else {}
        answer = self._content_text(msg.get("content")) or self._content_text(msg.get("reasoning_content"))
        if not answer:
            raise RuntimeError(
                "The local server returned an empty answer. "
                f"Finish reason: {choice.get('finish_reason', 'unknown')}. "
                "Check model compatibility and the llama-server log."
            )
        if stream_callback:
            stream_callback(answer)
        return answer

    def stop(self):
        with self.lock:
            if self.proc is not None and self.proc.poll() is None:
                try:
                    self.proc.terminate()
                    self.proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
                    self.proc.wait(timeout=3)
                except OSError:
                    pass
            self.proc = None
            if self.log_handle and not self.log_handle.closed:
                try:
                    self.log_handle.close()
                except OSError:
                    pass
                self.log_handle = None
