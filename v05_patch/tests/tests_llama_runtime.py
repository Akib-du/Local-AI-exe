from pathlib import Path
from tempfile import TemporaryDirectory

from local_ai_studio.services.text_engine import find_bundled_server


with TemporaryDirectory() as tmp:
    root = Path(tmp)
    cpu = root / "runtime" / "llama.cpp" / "cpu" / "llama-server.exe"
    vulkan = root / "runtime" / "llama.cpp" / "vulkan" / "llama-server.exe"
    cpu.parent.mkdir(parents=True)
    cpu.write_bytes(b"cpu")
    vulkan.parent.mkdir(parents=True)
    vulkan.write_bytes(b"vulkan")

    assert find_bundled_server("cpu", [root]) == cpu
    assert find_bundled_server("vulkan", [root]) == vulkan
    vulkan.unlink()
    assert find_bundled_server("vulkan", [root]) == cpu
    assert find_bundled_server("cpu", [root]) == cpu

print("bundled llama.cpp runtime discovery tests passed")
