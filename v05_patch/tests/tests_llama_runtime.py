from pathlib import Path
from tempfile import TemporaryDirectory

from local_ai_studio.services.text_engine import find_bundled_server, has_bundled_backend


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
    assert has_bundled_backend("cpu", [root])
    assert has_bundled_backend("vulkan", [root])
    vulkan.unlink()
    assert find_bundled_server("vulkan", [root]) == cpu  # CPU fallback
    assert not has_bundled_backend("vulkan", [root])    # But never report Vulkan as installed.
    assert has_bundled_backend("cpu", [root])

print("bundled llama.cpp runtime discovery tests passed")
