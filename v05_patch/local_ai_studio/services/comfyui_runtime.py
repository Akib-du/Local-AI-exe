from __future__ import annotations

import json
import os
import random
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path
from typing import Callable

import requests

AMD_PORTABLE_URL = "https://github.com/Comfy-Org/ComfyUI/releases/latest/download/ComfyUI_windows_portable_amd.7z"
BASE_URL = "http://127.0.0.1:8188"


class ComfyUIRuntime:
    """Owns a private ComfyUI portable runtime inside the user's selected data drive."""

    def __init__(self, data_dir: str, backend: str = "auto"):
        self.data_dir = Path(data_dir).expanduser().resolve()
        self.root = self.data_dir / "comfyui"
        self.install_dir = self.root / "runtime"
        self.generated_dir = self.root / "generated"
        self.backend = backend
        self.proc = None
        self.log_handle = None
        self.lock = threading.RLock()
        self.base_url = BASE_URL
        self.generated_dir.mkdir(parents=True, exist_ok=True)

    def _find_runtime(self):
        if not self.install_dir.exists():
            return None
        for main in self.install_dir.glob("**/ComfyUI/main.py"):
            parent = main.parent.parent
            py = parent / "python_embeded" / "python.exe"
            if py.is_file():
                return parent
        return None

    def is_installed(self):
        return self._find_runtime() is not None

    def is_running(self):
        try:
            return requests.get(self.base_url + "/system_stats", timeout=1.5).ok
        except requests.RequestException:
            return False

    def install(self, progress: Callable[[str], None] | None = None):
        """Download the official AMD portable package and extract it into app data."""
        with self.lock:
            if self.is_installed():
                if progress:
                    progress("ComfyUI portable runtime is already installed.")
                return str(self._find_runtime())
            try:
                import py7zr
            except ImportError as exc:
                raise RuntimeError("The bundled 7z extractor is missing. Reinstall Local AI Studio.") from exc

            self.root.mkdir(parents=True, exist_ok=True)
            archive = self.root / "comfyui-amd-portable.7z"
            staging = self.root / "runtime_staging"
            if staging.exists():
                import shutil
                shutil.rmtree(staging, ignore_errors=True)
            staging.mkdir(parents=True, exist_ok=True)

            if progress:
                progress("Downloading official ComfyUI AMD portable runtime…")
            with requests.get(AMD_PORTABLE_URL, stream=True, timeout=(20, 120),
                              headers={"User-Agent": "Local-AI-Studio/0.6"}) as response:
                response.raise_for_status()
                total = int(response.headers.get("content-length", 0))
                downloaded = 0
                with archive.open("wb") as output:
                    for chunk in response.iter_content(1024 * 1024):
                        if not chunk:
                            continue
                        output.write(chunk)
                        downloaded += len(chunk)
                        if progress and total:
                            progress(f"Downloading ComfyUI runtime… {downloaded * 100 // total}%")
            if progress:
                progress("Extracting portable Python and ComfyUI…")
            with py7zr.SevenZipFile(archive, mode="r") as bundle:
                bundle.extractall(path=staging)

            candidates = list(staging.glob("**/ComfyUI/main.py"))
            if not candidates:
                raise RuntimeError("The downloaded archive did not contain ComfyUI/main.py.")
            portable_root = candidates[0].parent.parent
            if not (portable_root / "python_embeded" / "python.exe").is_file():
                raise RuntimeError("The portable archive is missing its embedded Python runtime.")

            import shutil
            if self.install_dir.exists():
                shutil.rmtree(self.install_dir, ignore_errors=True)
            self.install_dir.mkdir(parents=True, exist_ok=True)
            # Keep the original portable folder layout below runtime/.
            for child in portable_root.parent.iterdir():
                target = self.install_dir / child.name
                if child.is_dir():
                    shutil.copytree(child, target, dirs_exist_ok=True)
                else:
                    shutil.copy2(child, target)
            shutil.rmtree(staging, ignore_errors=True)
            archive.unlink(missing_ok=True)
            if not self.is_installed():
                raise RuntimeError("ComfyUI extraction completed but runtime validation failed.")
            if progress:
                progress("ComfyUI portable runtime installed successfully.")
            return str(self._find_runtime())

    def start(self, progress: Callable[[str], None] | None = None, force_cpu: bool = False):
        with self.lock:
            if self.is_running():
                if progress:
                    progress("ComfyUI is already running.")
                return self.base_url
            runtime = self._find_runtime()
            if runtime is None:
                raise RuntimeError("ComfyUI is not installed. Use Install Engine first.")
            python = runtime / "python_embeded" / "python.exe"
            main = runtime / "ComfyUI" / "main.py"
            args = [str(python), "-s", str(main), "--windows-standalone-build",
                    "--listen", "127.0.0.1", "--port", "8188", "--disable-auto-launch"]
            if force_cpu or self.backend == "cpu":
                args.append("--cpu")
            self.root.mkdir(parents=True, exist_ok=True)
            log_path = self.root / "comfyui-server.log"
            self.log_handle = log_path.open("a", encoding="utf-8", errors="replace")
            self.proc = subprocess.Popen(
                args, cwd=str(runtime), stdin=subprocess.DEVNULL,
                stdout=self.log_handle, stderr=subprocess.STDOUT,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            if progress:
                progress("Starting ComfyUI image engine…")
            deadline = time.monotonic() + 240
            while time.monotonic() < deadline:
                if self.proc.poll() is not None:
                    raise RuntimeError("ComfyUI stopped during startup. See " + str(log_path))
                if self.is_running():
                    if progress:
                        progress("ComfyUI image engine is ready.")
                    return self.base_url
                time.sleep(1)
            raise TimeoutError("ComfyUI did not become ready within 4 minutes. See " + str(log_path))

    def list_checkpoints(self):
        runtime = self._find_runtime()
        if runtime is None:
            return []
        folder = runtime / "ComfyUI" / "models" / "checkpoints"
        folder.mkdir(parents=True, exist_ok=True)
        return sorted(p.name for p in folder.iterdir()
                      if p.is_file() and p.suffix.lower() in {".safetensors", ".ckpt", ".pt"})

    def generate(self, prompt: str, checkpoint: str, negative: str = "",
                 width: int = 768, height: int = 768, steps: int = 20,
                 cfg: float = 7.0, seed: int = -1,
                 progress: Callable[[str], None] | None = None):
        if not self.is_running():
            self.start(progress=progress)
        if not checkpoint:
            raise ValueError("Choose a checkpoint model in ComfyUI/models/checkpoints first.")
        if checkpoint not in self.list_checkpoints():
            raise ValueError("Selected checkpoint was not found in ComfyUI/models/checkpoints.")

        seed = random.randint(0, 2**31 - 1) if int(seed) < 0 else int(seed)
        workflow = {
            "1": {"class_type": "CheckpointLoaderSimple", "inputs": {"ckpt_name": checkpoint}},
            "2": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["1", 1]}},
            "3": {"class_type": "CLIPTextEncode", "inputs": {"text": negative, "clip": ["1", 1]}},
            "4": {"class_type": "EmptyLatentImage", "inputs": {"width": int(width), "height": int(height), "batch_size": 1}},
            "5": {"class_type": "KSampler", "inputs": {
                "seed": seed, "steps": int(steps), "cfg": float(cfg),
                "sampler_name": "euler", "scheduler": "normal", " denoise": 1.0,
                "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "LocalAIStudio", "images": ["6", 0]}},
        }
        workflow["5"]["inputs"].pop(" denoise", None)
        client_id = str(uuid.uuid4())
        response = requests.post(self.base_url + "/prompt",
                                 json={"prompt": workflow, "client_id": client_id}, timeout=30)
        response.raise_for_status()
        prompt_id = response.json().get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI did not return a prompt ID.")
        if progress:
            progress("Image queued · generating…")
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            history_response = requests.get(self.base_url + "/history/" + prompt_id, timeout=10)
            history_response.raise_for_status()
            history = history_response.json().get(prompt_id, {})
            if history.get("status", {}).get("status_str") == "error":
                raise RuntimeError(json.dumps(history.get("status", {}), ensure_ascii=False))
            outputs = history.get("outputs", {})
            images = outputs.get("7", {}).get("images", [])
            if images:
                item = images[0]
                image_response = requests.get(self.base_url + "/view", params=item, timeout=60)
                image_response.raise_for_status()
                suffix = Path(item.get("filename", "generated.png")).suffix or ".png"
                destination = self.generated_dir / f"image_{time.strftime('%Y%m%d_%H%M%S')}_{prompt_id[:8]}{suffix}"
                destination.write_bytes(image_response.content)
                if progress:
                    progress("Image generated and saved.")
                return str(destination)
            time.sleep(1.5)
        raise TimeoutError("Image generation timed out. Check ComfyUI server log.")

    def open_workflow_ui(self):
        import webbrowser
        webbrowser.open(self.base_url)

    def stop(self):
        with self.lock:
            if self.proc and self.proc.poll() is None:
                self.proc.terminate()
                try:
                    self.proc.wait(timeout=8)
                except subprocess.TimeoutExpired:
                    self.proc.kill()
            self.proc = None
            if self.log_handle:
                try:
                    self.log_handle.close()
                except Exception:
                    pass
                self.log_handle = None
