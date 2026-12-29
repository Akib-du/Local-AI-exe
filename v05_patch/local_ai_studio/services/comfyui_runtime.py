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
            else:
                # Shared-memory integrated GPUs benefit from ComfyUI's low-VRAM offload mode.
                args.append("--lowvram")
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

    FLUX2_FILES = {
        "text_encoders/qwen_3_4b.safetensors": "https://huggingface.co/Comfy-Org/flux2-klein/resolve/main/split_files/text_encoders/qwen_3_4b.safetensors",
        "diffusion_models/flux-2-klein-4b.safetensors": "https://huggingface.co/Comfy-Org/flux2-klein/resolve/main/split_files/diffusion_models/flux-2-klein-4b.safetensors",
        "vae/flux2-vae.safetensors": "https://huggingface.co/Comfy-Org/flux2-dev/resolve/main/split_files/vae/flux2-vae.safetensors",
    }

    def flux2_model_status(self):
        runtime = self._find_runtime()
        if runtime is None:
            return {"installed": False, "files": []}
        models = runtime / "ComfyUI" / "models"
        present = []
        for relative in self.FLUX2_FILES:
            if (models / relative).is_file():
                present.append(relative)
        return {"installed": len(present) == len(self.FLUX2_FILES), "files": present,
                "missing": [x for x in self.FLUX2_FILES if x not in present]}

    def install_flux2_klein(self, progress: Callable[[str], None] | None = None):
        runtime = self._find_runtime()
        if runtime is None:
            raise RuntimeError("Install the ComfyUI engine before installing FLUX.2 Klein.")
        models = runtime / "ComfyUI" / "models"
        models.mkdir(parents=True, exist_ok=True)
        for relative, url in self.FLUX2_FILES.items():
            destination = models / relative
            if destination.is_file() and destination.stat().st_size > 100_000_000:
                continue
            destination.parent.mkdir(parents=True, exist_ok=True)
            partial = destination.with_suffix(destination.suffix + ".part")
            if progress:
                progress("Downloading " + destination.name + " from the official Comfy-Org Hugging Face repository…")
            with requests.get(url, stream=True, timeout=(30, 180),
                              headers={"User-Agent": "Local-AI-Studio/0.6"}) as response:
                response.raise_for_status()
                total = int(response.headers.get("content-length", 0))
                downloaded = 0
                with partial.open("wb") as output:
                    for chunk in response.iter_content(4 * 1024 * 1024):
                        if not chunk:
                            continue
                        output.write(chunk)
                        downloaded += len(chunk)
                        if progress and total:
                            progress(f"{destination.name} · {downloaded * 100 // total}%")
            if total and downloaded != total:
                raise RuntimeError(f"Incomplete download for {destination.name}: received {downloaded} of {total} bytes.")
            if downloaded < 100_000_000:
                raise RuntimeError(f"Downloaded file is unexpectedly small: {destination.name}.")
            partial.replace(destination)
        status = self.flux2_model_status()
        if not status["installed"]:
            raise RuntimeError("FLUX.2 Klein model files are incomplete: " + ", ".join(status["missing"]))
        if progress:
            progress("FLUX.2 Klein 4B distilled model components are ready.")
        return status

    def generate_flux2_klein(self, prompt: str, width: int = 1024, height: int = 1024,
                             steps: int = 4, cfg: float = 1.0, seed: int = -1,
                             progress: Callable[[str], None] | None = None):
        if not self.is_running():
            self.start(progress=progress)
        status = self.flux2_model_status()
        if not status["installed"]:
            raise RuntimeError("FLUX.2 Klein is not installed. Use Install FLUX.2 Klein first.")
        seed = random.randint(0, 2**31 - 1) if int(seed) < 0 else int(seed)
        workflow = {
            "1": {"class_type": "UNETLoader", "inputs": {
                "unet_name": "flux-2-klein-4b.safetensors", "weight_dtype": "default"}},
            "2": {"class_type": "CLIPLoader", "inputs": {
                "clip_name": "qwen_3_4b.safetensors", "type": "flux2", "device": "default"}},
            "3": {"class_type": "VAELoader", "inputs": {"vae_name": "flux2-vae.safetensors"}},
            "4": {"class_type": "CLIPTextEncode", "inputs": {"text": prompt, "clip": ["2", 0]}},
            "5": {"class_type": "CLIPTextEncode", "inputs": {"text": "", "clip": ["2", 0]}},
            "6": {"class_type": "CFGGuider", "inputs": {
                "cfg": float(cfg), "model": ["1", 0], "positive": ["4", 0], "negative": ["5", 0]}},
            "7": {"class_type": "KSamplerSelect", "inputs": {"sampler_name": "euler"}},
            "8": {"class_type": "Flux2Scheduler", "inputs": {
                "steps": int(steps), "width": int(width), "height": int(height)}},
            "9": {"class_type": "EmptyFlux2LatentImage", "inputs": {
                "width": int(width), "height": int(height), "batch_size": 1}},
            "10": {"class_type": "RandomNoise", "inputs": {"noise_seed": seed}},
            "11": {"class_type": "SamplerCustomAdvanced", "inputs": {
                "noise": ["10", 0], "guider": ["6", 0], "sampler": ["7", 0],
                "sigmas": ["8", 0], "latent_image": ["9", 0]}},
            "12": {"class_type": "VAEDecode", "inputs": {"samples": ["11", 0], "vae": ["3", 0]}},
            "13": {"class_type": "SaveImage", "inputs": {"filename_prefix": "LocalAIStudio_Flux2Klein", "images": ["12", 0]}},
        }
        client_id = str(uuid.uuid4())
        response = requests.post(self.base_url + "/prompt",
                                 json={"prompt": workflow, "client_id": client_id}, timeout=30)
        response.raise_for_status()
        prompt_id = response.json().get("prompt_id")
        if not prompt_id:
            raise RuntimeError("ComfyUI did not return a FLUX.2 Klein prompt ID.")
        if progress:
            progress("FLUX.2 Klein image queued…")
        deadline = time.monotonic() + 1800
        while time.monotonic() < deadline:
            history_response = requests.get(self.base_url + "/history/" + prompt_id, timeout=10)
            history_response.raise_for_status()
            history = history_response.json().get(prompt_id, {})
            if history.get("status", {}).get("status_str") == "error":
                raise RuntimeError(json.dumps(history.get("status", {}), ensure_ascii=False))
            images = history.get("outputs", {}).get("13", {}).get("images", [])
            if images:
                item = images[0]
                image_response = requests.get(self.base_url + "/view", params=item, timeout=60)
                image_response.raise_for_status()
                suffix = Path(item.get("filename", "generated.png")).suffix or ".png"
                destination = self.generated_dir / f"flux2_{time.strftime('%Y%m%d_%H%M%S')}_{prompt_id[:8]}{suffix}"
                destination.write_bytes(image_response.content)
                if progress:
                    progress("FLUX.2 Klein image generated and saved.")
                return str(destination)
            time.sleep(1.5)
        raise TimeoutError("FLUX.2 Klein generation timed out. Check the ComfyUI server log.")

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
                "sampler_name": "euler", "scheduler": "normal", "denoise": 1.0,
                "model": ["1", 0], "positive": ["2", 0], "negative": ["3", 0], "latent_image": ["4", 0]}},
            "6": {"class_type": "VAEDecode", "inputs": {"samples": ["5", 0], "vae": ["1", 2]}},
            "7": {"class_type": "SaveImage", "inputs": {"filename_prefix": "LocalAIStudio", "images": ["6", 0]}},
        }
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
