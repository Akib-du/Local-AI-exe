$path = Join-Path $env:APP_SOURCE 'local_ai_studio/ui/main_window.py'
$content = Get-Content $path -Raw

$oldImport = 'from ..services.text_engine import TextEngine'
$newImport = 'from ..services.text_engine import TextEngine, bundled_runtime_status'
if (-not $content.Contains($oldImport)) { throw 'Could not locate TextEngine import in main_window.py' }
$content = $content.Replace($oldImport, $newImport)

$oldRuntimeRow = @'
        self.llama_edit=QLineEdit(self.cfg.get('llama_server',''));b=QPushButton('Browse');b.clicked.connect(lambda:self.pick_file(self.llama_edit,'Executable (*.exe)'));r=QHBoxLayout();r.addWidget(self.llama_edit,1);r.addWidget(b);form.addRow('llama-server.exe',r)
'@.Trim([char]13, [char]10)
$newRuntimeRow = @'
        self.llama_backend=QComboBox();self.llama_backend.addItem('CPU (recommended)', 'cpu');self.llama_backend.addItem('Vulkan (AMD GPU, experimental)', 'vulkan');self.llama_backend.setCurrentIndex(max(0,self.llama_backend.findData(self.cfg.get('llama_backend','cpu'))));form.addRow('Integrated llama.cpp',self.llama_backend)
        self.llama_runtime_info=QLabel(bundled_runtime_status());self.llama_runtime_info.setWordWrap(True);self.llama_runtime_info.setObjectName('muted');form.addRow('',self.llama_runtime_info)
'@.Trim([char]13, [char]10)
if (-not $content.Contains($oldRuntimeRow)) { throw 'Could not locate llama-server Settings row in main_window.py' }
$content = $content.Replace($oldRuntimeRow, $newRuntimeRow)

$oldSave = "self.cfg.update({'data_dir':self.data_edit.text(),'llama_server':self.llama_edit.text(),'text_model_path':self.gguf_edit.text(),'mmproj_path':self.mmproj_edit.text(),'context_length':self.ctx.value(),'gpu_layers':self.gpu.value()})"
$newSave = "self.cfg.update({'data_dir':self.data_edit.text(),'llama_server':'','llama_backend':self.llama_backend.currentData(),'text_model_path':self.gguf_edit.text(),'mmproj_path':self.mmproj_edit.text(),'context_length':self.ctx.value(),'gpu_layers':self.gpu.value()})"
if (-not $content.Contains($oldSave)) { throw 'Could not locate save_settings configuration update' }
$content = $content.Replace($oldSave, $newSave)

$oldHardware = 'FLUX.2 Klein 4B is integrated with a CPU fallback. Your Radeon integrated GPU is not treated as CUDA; reliable AMD acceleration on Windows is not claimed. The 4B model is memory-intensive and may exceed 16 GB system RAM.'
$newHardware = 'llama.cpp is bundled with this application. CPU mode is the recommended default. Vulkan mode can use a compatible AMD GPU driver, but performance and compatibility vary by driver/model. FLUX.2 Klein 4B is memory-intensive and may exceed 16 GB system RAM.'
if (-not $content.Contains($oldHardware)) { throw 'Could not locate hardware compatibility text' }
$content = $content.Replace($oldHardware, $newHardware)

Set-Content -Path $path -Value $content -Encoding utf8
Write-Host 'Patched Settings to use integrated llama.cpp runtime.'
