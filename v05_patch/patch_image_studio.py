from pathlib import Path
import os

root = Path(os.environ["APP_SOURCE"])
ui = root / "local_ai_studio" / "ui" / "main_window.py"
src = ui.read_text(encoding="utf-8-sig")

if "from ..services.comfyui_runtime import ComfyUIRuntime" not in src:
    anchor = "from ..services.text_engine import TextEngine, bundled_runtime_status"
    if anchor not in src:
        raise SystemExit("TextEngine import anchor missing for ComfyUI integration")
    src = src.replace(anchor, anchor + "\nfrom ..services.comfyui_runtime import ComfyUIRuntime", 1)

if "_install_image_studio_entry" not in src:
    anchor = "self._install_chat_controls();"
    if anchor not in src:
        raise SystemExit("Chat controls init anchor missing for Image Studio")
    src = src.replace(anchor, anchor + "self._install_image_studio_entry();", 1)

methods = r'''
    def _install_image_studio_entry(self):
        from PySide6.QtGui import QAction
        from PySide6.QtWidgets import QToolBar
        toolbar = QToolBar("AI Workspace", self)
        toolbar.setObjectName("aiWorkspaceToolbar")
        toolbar.setMovable(False)
        action = QAction("Image Studio", self)
        action.setToolTip("Open integrated ComfyUI image generation")
        action.triggered.connect(self.open_image_studio)
        toolbar.addAction(action)
        self.addToolBar(toolbar)
        self._image_studio_toolbar = toolbar

    def open_image_studio(self):
        from PySide6.QtWidgets import QMessageBox
        if not hasattr(self, "_image_studio_dialog") or self._image_studio_dialog is None:
            self._image_studio_dialog = ImageStudioDialog(self.cfg, self)
        self._image_studio_dialog.show()
        self._image_studio_dialog.raise_()
        self._image_studio_dialog.activateWindow()

'''
close_anchor = "    def closeEvent(self,event):"
if "_install_image_studio_entry(self)" not in src:
    if close_anchor not in src:
        raise SystemExit("closeEvent anchor missing for Image Studio methods")
    src = src.replace(close_anchor, methods + close_anchor, 1)

dialog = r'''

class _ImageStudioTask(__import__("PySide6.QtCore", fromlist=["QThread"]).QThread):
    from PySide6.QtCore import Signal as _Signal
    progress = _Signal(str)
    done = _Signal(object)
    failed = _Signal(str)

    def __init__(self, operation, parent=None):
        super().__init__(parent)
        self.operation = operation

    def run(self):
        try:
            result = self.operation(lambda message: self.progress.emit(str(message)))
            self.done.emit(result)
        except Exception as exc:
            self.failed.emit(str(exc))


class ImageStudioDialog(__import__("PySide6.QtWidgets", fromlist=["QDialog"]).QDialog):
    def __init__(self, cfg, parent=None):
        from pathlib import Path
        from PySide6.QtCore import Qt
        from PySide6.QtGui import QPixmap
        from PySide6.QtWidgets import (
            QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QPlainTextEdit,
            QComboBox, QSpinBox, QDoubleSpinBox, QFormLayout, QFileDialog,
            QMessageBox, QGroupBox, QScrollArea, QWidget, QLineEdit
        )
        super().__init__(parent)
        self.setWindowTitle("Local AI Studio · Image Studio")
        self.resize(1060, 760)
        self.cfg = cfg
        self.runtime = ComfyUIRuntime(str(cfg.get("data_dir", Path.home() / "Local AI Studio Data")), "auto")
        self._task = None
        self._last_image = None

        outer = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("Image Studio")
        title.setStyleSheet("font-size:22px;font-weight:700;")
        header.addWidget(title)
        header.addStretch(1)
        self.engine_status = QLabel("ComfyUI engine not installed")
        self.engine_status.setObjectName("muted")
        header.addWidget(self.engine_status)
        outer.addLayout(header)

        actions = QHBoxLayout()
        self.install_btn = QPushButton("Install ComfyUI Engine")
        self.install_btn.clicked.connect(self.install_engine)
        actions.addWidget(self.install_btn)
        self.start_btn = QPushButton("Start Engine")
        self.start_btn.clicked.connect(self.start_engine)
        actions.addWidget(self.start_btn)
        self.open_ui_btn = QPushButton("Advanced Workflow ↗")
        self.open_ui_btn.clicked.connect(self.open_workflow_ui)
        actions.addWidget(self.open_ui_btn)
        actions.addStretch(1)
        outer.addLayout(actions)

        body = QHBoxLayout()
        controls = QGroupBox("Generate image")
        controls.setMinimumWidth(360)
        form = QFormLayout(controls)
        self.generation_mode = QComboBox()
        self.generation_mode.addItems(["FLUX.2 Klein 4B", "SD / SDXL checkpoint"])
        self.generation_mode.currentIndexChanged.connect(self._mode_changed)
        form.addRow("Image model", self.generation_mode)
        self.checkpoint = QComboBox()
        self.backend_box = QComboBox()
        self.backend_box.addItems(["AMD GPU (experimental)", "CPU only (fallback)"])
        self.backend_box.currentIndexChanged.connect(
            lambda index: setattr(self.runtime, "backend", "cpu" if index == 1 else "auto"))
        form.addRow("Compute backend", self.backend_box)
        self.refresh_btn = QPushButton("Refresh models")
        self.refresh_btn.clicked.connect(self.refresh_models)
        model_row = QHBoxLayout()
        model_row.addWidget(self.checkpoint, 1)
        model_row.addWidget(self.refresh_btn)
        form.addRow("Checkpoint", model_row)

        self.prompt = QPlainTextEdit()
        self.prompt.setPlaceholderText("Describe the image you want to create…")
        self.prompt.setMinimumHeight(120)
        form.addRow("Prompt", self.prompt)
        self.negative = QPlainTextEdit()
        self.negative.setPlaceholderText("Optional negative prompt")
        self.negative.setMaximumHeight(70)
        form.addRow("Negative prompt", self.negative)

        self.width_box = QSpinBox()
        self.width_box.setRange(256, 1536)
        self.width_box.setSingleStep(64)
        self.width_box.setValue(512)
        self.height_box = QSpinBox()
        self.height_box.setRange(256, 1536)
        self.height_box.setSingleStep(64)
        self.height_box.setValue(512)
        size_row = QHBoxLayout()
        size_row.addWidget(self.width_box)
        size_row.addWidget(QLabel("×"))
        size_row.addWidget(self.height_box)
        form.addRow("Image size", size_row)

        self.steps_box = QSpinBox()
        self.steps_box.setRange(1, 100)
        self.steps_box.setValue(20)
        form.addRow("Steps", self.steps_box)
        self.cfg_box = QDoubleSpinBox()
        self.cfg_box.setRange(1, 20)
        self.cfg_box.setSingleStep(0.5)
        self.cfg_box.setValue(7.0)
        form.addRow("CFG", self.cfg_box)
        self.seed_box = QLineEdit("-1")
        self.seed_box.setPlaceholderText("-1 = random seed")
        form.addRow("Seed", self.seed_box)

        self.generate_btn = QPushButton("Generate image")
        self.generate_btn.setMinimumHeight(42)
        self.generate_btn.clicked.connect(self.generate_image)
        form.addRow(self.generate_btn)
        self.flux2_install_btn = QPushButton("Install FLUX.2 Klein 4B models · ~15 GB")
        self.flux2_install_btn.clicked.connect(self.install_flux2_models)
        form.addRow(self.flux2_install_btn)
        self.import_model_btn = QPushButton("Import checkpoint…")
        self.import_model_btn.clicked.connect(self.import_model)
        form.addRow(self.import_model_btn)
        self.models_hint = QLabel("FLUX.2 Klein downloads about 15 GB of model files. It may exceed the practical memory budget of 16 GB systems with integrated graphics; low-VRAM mode is enabled, but successful inference depends on available shared memory. SD / SDXL checkpoints can also be imported separately.")
        self.models_hint.setWordWrap(True)
        self.models_hint.setObjectName("muted")
        form.addRow(self.models_hint)
        body.addWidget(controls, 0)

        preview_box = QGroupBox("Preview")
        preview_layout = QVBoxLayout(preview_box)
        self.preview = QLabel("Generated images will appear here")
        self.preview.setAlignment(Qt.AlignCenter)
        self.preview.setMinimumSize(480, 420)
        self.preview.setStyleSheet("background:#17191f;border:1px solid #343944;border-radius:10px;color:#9aa3b2;")
        preview_layout.addWidget(self.preview, 1)
        self.image_path_label = QLabel("")
        self.image_path_label.setWordWrap(True)
        preview_layout.addWidget(self.image_path_label)
        preview_actions = QHBoxLayout()
        self.open_image_btn = QPushButton("Open image")
        self.open_image_btn.clicked.connect(self.open_image)
        preview_actions.addWidget(self.open_image_btn)
        self.open_folder_btn = QPushButton("Open gallery folder")
        self.open_folder_btn.clicked.connect(self.open_gallery)
        preview_actions.addWidget(self.open_folder_btn)
        preview_actions.addStretch(1)
        preview_layout.addLayout(preview_actions)
        body.addWidget(preview_box, 1)
        outer.addLayout(body, 1)

        self.status = QLabel("Install the engine, then import a checkpoint model.")
        self.status.setWordWrap(True)
        outer.addWidget(self.status)
        self.refresh_models()
        self._refresh_engine_status()

    def _mode_changed(self, index):
        flux_mode = index == 0
        self.checkpoint.setEnabled(not flux_mode)
        self.refresh_btn.setEnabled(not flux_mode)
        self.import_model_btn.setEnabled(not flux_mode)
        self.flux2_install_btn.setEnabled(flux_mode and not self._busy())
        self.generate_btn.setText("Generate with FLUX.2 Klein" if flux_mode else "Generate image")
        self._refresh_engine_status()

    def install_flux2_models(self):
        self._run_task(lambda progress: self.runtime.install_flux2_klein(progress),
                       lambda _: (self.status.setText("FLUX.2 Klein 4B is ready."),
                                  self._refresh_engine_status()))

    def _refresh_engine_status(self):
        installed = self.runtime.is_installed()
        running = self.runtime.is_running()
        self.engine_status.setText("ComfyUI · Running" if running else ("ComfyUI · Installed" if installed else "ComfyUI · Not installed"))
        self.install_btn.setEnabled(not installed and not self._busy())
        self.start_btn.setEnabled(installed and not running and not self._busy())
        flux_mode = getattr(self, "generation_mode", None) is not None and self.generation_mode.currentIndex() == 0
        flux_ready = self.runtime.flux2_model_status().get("installed", False) if installed else False
        self.generate_btn.setEnabled(running and (flux_ready if flux_mode else bool(self.checkpoint.count())) and not self._busy())
        if hasattr(self, "flux2_install_btn"):
            self.flux2_install_btn.setEnabled(installed and flux_mode and not flux_ready and not self._busy())

    def _busy(self):
        return self._task is not None and self._task.isRunning()

    def _run_task(self, operation, success):
        if self._busy():
            return
        self.install_btn.setEnabled(False)
        self.start_btn.setEnabled(False)
        self.generate_btn.setEnabled(False)
        self.status.setText("Working…")
        task = _ImageStudioTask(operation, self)
        task.progress.connect(self.status.setText)
        task.done.connect(lambda value: self._task_done(value, success))
        task.failed.connect(self._task_failed)
        self._task = task
        task.start()

    def _task_done(self, value, success):
        self._task = None
        success(value)
        self._refresh_engine_status()

    def _task_failed(self, message):
        self._task = None
        self.status.setText("Task failed · " + message)
        self._refresh_engine_status()
        QMessageBox.critical(self, "Image Studio", message)

    def install_engine(self):
        self._run_task(lambda progress: self.runtime.install(progress),
                       lambda _: (self.status.setText("ComfyUI installed. Start the engine to continue."),
                                  self._refresh_engine_status()))

    def start_engine(self):
        self._run_task(lambda progress: self.runtime.start(progress),
                       lambda _: (self.status.setText("ComfyUI is ready. Import or select a model."),
                                  self.refresh_models(), self._refresh_engine_status()))

    def refresh_models(self):
        current = self.checkpoint.currentText() if hasattr(self, "checkpoint") else ""
        self.checkpoint.clear()
        try:
            self.checkpoint.addItems(self.runtime.list_checkpoints())
        except Exception:
            pass
        if current:
            index = self.checkpoint.findText(current)
            if index >= 0:
                self.checkpoint.setCurrentIndex(index)
        self._refresh_engine_status() if hasattr(self, "install_btn") else None

    def import_model(self):
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        runtime = self.runtime._find_runtime()
        if runtime is None:
            QMessageBox.information(self, "Image Studio", "Install ComfyUI first.")
            return
        path, _ = QFileDialog.getOpenFileName(self, "Import checkpoint", "", "Model checkpoints (*.safetensors *.ckpt *.pt)")
        if not path:
            return
        destination = runtime / "ComfyUI" / "models" / "checkpoints" / Path(path).name
        if destination.exists():
            QMessageBox.information(self, "Image Studio", "This model is already in the checkpoints folder.")
            return
        import shutil
        shutil.copy2(path, destination)
        self.refresh_models()
        self.status.setText("Model imported: " + destination.name)

    def generate_image(self):
        from PySide6.QtWidgets import QMessageBox
        prompt = self.prompt.toPlainText().strip()
        if not prompt:
            QMessageBox.information(self, "Image Studio", "Enter an image prompt first.")
            return
        try:
            seed = int(self.seed_box.text().strip() or "-1")
        except ValueError:
            QMessageBox.warning(self, "Image Studio", "Seed must be an integer, or -1 for random.")
            return
        if self.generation_mode.currentIndex() == 0:
            args = dict(prompt=prompt, width=self.width_box.value(), height=self.height_box.value(),
                        steps=min(self.steps_box.value(), 8), cfg=min(self.cfg_box.value(), 2.0), seed=seed)
            self._run_task(lambda progress: self.runtime.generate_flux2_klein(progress=progress, **args),
                           self._show_generated)
            return
        args = dict(prompt=prompt, checkpoint=self.checkpoint.currentText(),
                    negative=self.negative.toPlainText().strip(),
                    width=self.width_box.value(), height=self.height_box.value(),
                    steps=self.steps_box.value(), cfg=self.cfg_box.value(), seed=seed)
        self._run_task(lambda progress: self.runtime.generate(progress=progress, **args),
                       self._show_generated)

    def _show_generated(self, path):
        from PySide6.QtGui import QPixmap
        from PySide6.QtCore import Qt
        self._last_image = str(path)
        pixmap = QPixmap(self._last_image)
        if not pixmap.isNull():
            self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))
        self.image_path_label.setText(self._last_image)
        self.status.setText("Image generated successfully.")

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._last_image:
            from PySide6.QtGui import QPixmap
            from PySide6.QtCore import Qt
            pixmap = QPixmap(self._last_image)
            if not pixmap.isNull():
                self.preview.setPixmap(pixmap.scaled(self.preview.size(), Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def open_workflow_ui(self):
        if self.runtime.is_running():
            self.runtime.open_workflow_ui()
        else:
            self.status.setText("Start ComfyUI first to open the advanced node editor.")

    def open_image(self):
        if self._last_image:
            from PySide6.QtGui import QDesktopServices
            from PySide6.QtCore import QUrl
            QDesktopServices.openUrl(QUrl.fromLocalFile(self._last_image))

    def open_gallery(self):
        from PySide6.QtGui import QDesktopServices
        from PySide6.QtCore import QUrl
        self.runtime.generated_dir.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.runtime.generated_dir)))
'''
if "class ImageStudioDialog(" not in src:
    src += "\n" + dialog + "\n"


# Stop the child ComfyUI process cleanly when the desktop application exits.
close_anchor = "    def closeEvent(self,event):"
if close_anchor in src and "self._image_studio_dialog.runtime.stop()" not in src:
    src = src.replace(close_anchor, close_anchor + "\n        try:\n            if getattr(self, '_image_studio_dialog', None) is not None:\n                self._image_studio_dialog.runtime.stop()\n        except Exception:\n            pass", 1)

ui.write_text(src, encoding="utf-8")
print("Added Image Studio launcher, ComfyUI controls, model import, workflow API generation and gallery preview.")
