from pathlib import Path
import os

root = Path(os.environ["APP_SOURCE"])
ui = root / "local_ai_studio" / "ui" / "main_window.py"
src = ui.read_text(encoding="utf-8-sig")

if "from ..services.model_router import ModelRouter" not in src:
    anchor = "from ..services.comfyui_runtime import ComfyUIRuntime"
    if anchor not in src:
        raise SystemExit("ComfyUI runtime import anchor missing")
    src = src.replace(anchor, anchor + "\nfrom ..services.model_router import ModelRouter", 1)

# Install a persistent Jan-style left navigation and model hub action.
if "_install_jan_workspace" not in src:
    anchor = "self._install_image_studio_entry();"
    if anchor not in src:
        raise SystemExit("Image Studio initializer anchor missing")
    src = src.replace(anchor, anchor + "self._install_jan_workspace();", 1)

workspace_methods = r'''
    def _install_jan_workspace(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QDockWidget, QWidget, QVBoxLayout, QPushButton, QLabel, QFrame, QListWidget
        dock = QDockWidget("Workspace", self)
        dock.setObjectName("janWorkspaceSidebar")
        dock.setFeatures(QDockWidget.NoDockWidgetFeatures)
        dock.setAllowedAreas(Qt.LeftDockWidgetArea)
        panel = QWidget()
        panel.setMinimumWidth(190)
        panel.setMaximumWidth(250)
        layout = QVBoxLayout(panel)
        layout.setContentsMargins(10, 12, 10, 12)
        brand = QLabel("LOCAL AI STUDIO")
        brand.setStyleSheet("font-size:14px;font-weight:800;letter-spacing:1px;padding:8px 4px;")
        layout.addWidget(brand)
        self._nav_buttons = {}
        def nav(label, callback, key):
            button = QPushButton(label)
            button.setMinimumHeight(38)
            button.setCursor(Qt.PointingHandCursor)
            button.setStyleSheet("text-align:left;padding:8px 12px;border-radius:8px;")
            button.clicked.connect(callback)
            layout.addWidget(button)
            self._nav_buttons[key] = button
        nav("＋  New chat", self._jan_new_chat, "chat")
        nav("▦  Models", self.open_model_hub, "models")
        nav("▧  Image generation", self.open_image_studio, "image")
        sep = QFrame()
        sep.setFrameShape(QFrame.HLine)
        layout.addWidget(sep)
        history = QLabel("RECENT CHATS")
        history.setStyleSheet("font-size:10px;font-weight:700;color:#8c94a3;padding:8px 4px;")
        layout.addWidget(history)
        self._jan_history_list = QListWidget()
        self._jan_history_list.setObjectName("janRecentChats")
        self._jan_history_list.setMaximumHeight(300)
        self._jan_history_list.itemClicked.connect(self._jan_load_history_item)
        layout.addWidget(self._jan_history_list)
        self._refresh_jan_history()
        layout.addStretch(1)
        nav("⚙  Settings", self._jan_open_settings, "settings")
        dock.setWidget(panel)
        self.addDockWidget(Qt.LeftDockWidgetArea, dock)
        self._jan_workspace_dock = dock
        self.resizeDocks([dock], [215], Qt.Horizontal)

    def _jan_new_chat(self):
        try:
            self.new_chat()
        except Exception:
            try:
                self.messages = []
                self.conversation_id = None
                self.chat_view.clear()
            except Exception:
                pass
        self._refresh_jan_history()

    def _refresh_jan_history(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import QListWidgetItem
        listing = getattr(self, "_jan_history_list", None)
        if listing is None:
            return
        listing.clear()
        store = getattr(self, "store", None)
        rows = None
        for name in ("list_conversations", "get_conversations", "recent_conversations", "list_threads"):
            callback = getattr(store, name, None)
            if not callable(callback):
                continue
            try:
                rows = callback(limit=20)
            except TypeError:
                try:
                    rows = callback()
                except Exception:
                    rows = None
            except Exception:
                rows = None
            if isinstance(rows, (list, tuple)):
                break
        if not rows:
            listing.addItem("No saved conversations yet")
            return
        for row in rows:
            try:
                if isinstance(row, dict):
                    cid = row.get("id", row.get("conversation_id", row.get("thread_id")))
                    title = row.get("title", row.get("name", row.get("preview", "New chat")))
                else:
                    values = list(row) if not isinstance(row, str) else [row]
                    cid = values[0] if values else None
                    title = values[1] if len(values) > 1 else str(cid or "New chat")
                if cid is None:
                    continue
                item = QListWidgetItem(str(title or "New chat")[:70])
                item.setData(Qt.UserRole, cid)
                listing.addItem(item)
            except Exception:
                continue
        if listing.count() == 0:
            listing.addItem("No saved conversations yet")

    def _jan_load_history_item(self, item):
        from PySide6.QtCore import Qt
        cid = item.data(Qt.UserRole)
        if cid is None:
            return
        store = getattr(self, "store", None)
        rows = None
        for name in ("get_messages", "load_messages", "messages_for_conversation", "list_messages"):
            callback = getattr(store, name, None)
            if not callable(callback):
                continue
            try:
                rows = callback(cid)
            except Exception:
                rows = None
            if isinstance(rows, (list, tuple)):
                break
        if rows is None:
            return
        self.conversation_id = cid
        self.messages = []
        self.chat_view.clear()
        for row in rows:
            try:
                message = dict(row) if not isinstance(row, dict) else row
                role = str(message.get("role", "user"))
                content = str(message.get("content", message.get("text", "")))
                self.messages.append({"role": role, "content": content})
                self.append_message(role, content)
            except Exception:
                continue
        self.statusBar().showMessage("Conversation loaded")

    def _jan_open_settings(self):
        # Reuse the application's original Settings dialog instead of creating a second settings store.
        from PySide6.QtWidgets import QMessageBox
        for name in ("open_settings", "show_settings", "settings_dialog", "edit_settings"):
            callback = getattr(self, name, None)
            if callable(callback):
                callback()
                return
        QMessageBox.information(self, "Settings", "Use the existing Settings action in the main application. Model library and automatic routing are available under Models.")

    def open_model_hub(self):
        from PySide6.QtWidgets import QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QListWidget, QFileDialog, QCheckBox, QMessageBox, QLineEdit, QFormLayout, QSpinBox
        from pathlib import Path
        dialog = QDialog(self)
        dialog.setWindowTitle("Model Hub")
        dialog.resize(760, 540)
        layout = QVBoxLayout(dialog)
        heading = QLabel("Local model library")
        heading.setStyleSheet("font-size:21px;font-weight:700;")
        layout.addWidget(heading)
        info = QLabel("Register GGUF models and assign capabilities. Automatic routing selects a matching model from your installed library.")
        info.setWordWrap(True)
        layout.addWidget(info)
        listing = QListWidget()
        profiles = list(self.cfg.get("models", []))
        def label(profile):
            return f"{profile.get('name', 'Local model')}  ·  {', '.join(profile.get('capabilities', ['text']))}  ·  {profile.get('path', '')}"
        for profile in profiles:
            listing.addItem(label(profile))
        layout.addWidget(listing, 1)
        row = QHBoxLayout()
        add = QPushButton("＋ Add GGUF model")
        remove = QPushButton("Remove selected")
        row.addWidget(add)
        row.addWidget(remove)
        row.addStretch(1)
        layout.addLayout(row)
        form = QFormLayout()
        name = QLineEdit()
        form.addRow("Model name", name)
        caps_row = QHBoxLayout()
        cap_checks = {}
        for key in ("text", "code", "reasoning", "vision"):
            check = QCheckBox(key.title())
            check.setChecked(key == "text")
            caps_row.addWidget(check)
            cap_checks[key] = check
        form.addRow("Capabilities", caps_row)
        context = QSpinBox()
        context.setRange(2048, 262144)
        context.setValue(int(self.cfg.get("context_length", 8192)))
        context.setSingleStep(1024)
        form.addRow("Context length", context)
        mmproj = QLineEdit()
        mmproj_btn = QPushButton("Browse…")
        mmproj_row = QHBoxLayout()
        mmproj_row.addWidget(mmproj, 1)
        mmproj_row.addWidget(mmproj_btn)
        form.addRow("Vision projector (optional)", mmproj_row)
        layout.addLayout(form)
        selected_path = {"value": ""}
        def choose_model():
            path, _ = QFileDialog.getOpenFileName(dialog, "Select GGUF model", "", "GGUF models (*.gguf)")
            if path:
                selected_path["value"] = path
                name.setText(Path(path).stem)
        def choose_mmproj():
            path, _ = QFileDialog.getOpenFileName(dialog, "Select vision projector", "", "GGUF projector (*.gguf)")
            if path:
                mmproj.setText(path)
                cap_checks["vision"].setChecked(True)
        add.clicked.connect(choose_model)
        mmproj_btn.clicked.connect(choose_mmproj)
        def add_profile():
            path = selected_path["value"]
            if not path:
                QMessageBox.information(dialog, "Model Hub", "Select a GGUF file first.")
                return
            capabilities = [k for k, box in cap_checks.items() if box.isChecked()]
            if not capabilities:
                QMessageBox.information(dialog, "Model Hub", "Select at least one capability.")
                return
            profile = {"id": Path(path).name.casefold(), "name": name.text().strip() or Path(path).stem,
                       "path": path, "capabilities": capabilities, "context_length": context.value(),
                       "mmproj_path": mmproj.text().strip()}
            existing = [p for p in profiles if p.get("id") != profile["id"]]
            existing.append(profile)
            profiles[:] = existing
            listing.addItem(label(profile))
            selected_path["value"] = ""
            name.clear()
            mmproj.clear()
        add.clicked.disconnect()
        add.clicked.connect(choose_model)
        # The add action is a two-step picker so capability choices remain editable before save.
        save_profile = QPushButton("Save model profile")
        save_profile.clicked.connect(add_profile)
        layout.addWidget(save_profile)
        def remove_profile():
            idx = listing.currentRow()
            if idx >= 0 and idx < len(profiles):
                profiles.pop(idx)
                listing.takeItem(idx)
        remove.clicked.connect(remove_profile)
        footer = QHBoxLayout()
        auto = QCheckBox("Automatic model routing")
        auto.setChecked(str(self.cfg.get("model_routing", "auto")) == "auto")
        footer.addWidget(auto)
        footer.addStretch(1)
        close = QPushButton("Save & close")
        close.clicked.connect(dialog.accept)
        footer.addWidget(close)
        layout.addLayout(footer)
        if dialog.exec():
            self.cfg["models"] = profiles
            self.cfg["model_routing"] = "auto" if auto.isChecked() else "manual"
            if profiles and not self.cfg.get("active_model_id"):
                self.cfg["active_model_id"] = profiles[0]["id"]
            try:
                from ..config import save
                save(self.cfg)
            except Exception:
                pass
            self._refresh_model_picker()

    def _refresh_model_picker(self):
        if not hasattr(self, "model_picker"):
            return
        self.model_picker.blockSignals(True)
        self.model_picker.clear()
        self.model_picker.addItem("Auto · Best model", "auto")
        for profile in self.cfg.get("models", []):
            self.model_picker.addItem(profile.get("name", "Local model"), profile.get("id"))
        self.model_picker.addItem("ComfyUI · FLUX.2 Klein", "comfyui_flux2_klein")
        active = self.cfg.get("active_model_id", "auto")
        idx = self.model_picker.findData(active)
        self.model_picker.setCurrentIndex(max(0, idx))
        self.model_picker.blockSignals(False)

    def _set_active_model(self, index):
        if not hasattr(self, "model_picker"):
            return
        value = self.model_picker.itemData(index)
        if value == "auto":
            self.cfg["model_routing"] = "auto"
        else:
            self.cfg["model_routing"] = "manual"
            self.cfg["active_model_id"] = value
        try:
            from ..config import save
            save(self.cfg)
        except Exception:
            pass

'''
if "_install_jan_workspace(self)" not in src:
    close = "    def closeEvent(self,event):"
    if close not in src:
        raise SystemExit("closeEvent anchor missing for Jan workspace")
    src = src.replace(close, workspace_methods + close, 1)

# Add a model selector to the existing chat control row.
if "self.model_picker = QComboBox()" not in src:
    anchor = '        row.addWidget(self.thinking_level)\n'
    addition = '''        self.model_picker = QComboBox()
        self.model_picker.setMinimumWidth(150)
        self.model_picker.currentIndexChanged.connect(self._set_active_model)
        row.addWidget(QLabel("Model"))
        row.addWidget(self.model_picker)
        self._refresh_model_picker()
'''
    if anchor not in src:
        raise SystemExit("Chat control row anchor missing for model picker")
    src = src.replace(anchor, anchor + addition, 1)

# Route image prompts directly into ComfyUI; route text prompts to the best installed GGUF profile.
send_anchor = "        text=self.prompt.toPlainText().strip()"
route_code = r'''
        route = ModelRouter.choose(
            text, list(self.cfg.get("models", [])),
            active_id=str(self.cfg.get("active_model_id", "")),
            mode=str(self.cfg.get("model_routing", "auto")),
            has_image=bool(getattr(self, "current_image", None)),
        )
        if route.get("task") == "image":
            self.prompt.clear()
            self.open_image_studio()
            self._image_studio_dialog.prompt.setPlainText(text)
            self.chat_thinking_label.setText("Image-generation intent detected · ComfyUI selected")
            if self._image_studio_dialog.runtime.flux2_model_status().get("installed", False):
                self._image_studio_dialog.generate_image()
            else:
                self._image_studio_dialog.status.setText("Install ComfyUI and FLUX.2 Klein models once; this prompt is ready.")
            return
        chosen = route.get("model")
        if route.get("task") == "vision" and not chosen:
            from PySide6.QtWidgets import QMessageBox
            QMessageBox.warning(self, "Vision model required", route.get("reason", "Register a vision-capable GGUF model."))
            return
        if chosen:
            new_path = str(chosen.get("path", ""))
            if new_path and new_path != str(self.cfg.get("text_model_path", "")):
                try:
                    self.text_engine.stop()
                except Exception:
                    pass
                self.cfg["text_model_path"] = new_path
                self.cfg["text_model_name"] = chosen.get("name", "local-model")
                self.cfg["context_length"] = int(chosen.get("context_length", self.cfg.get("context_length", 8192)))
                self.cfg["mmproj_path"] = chosen.get("mmproj_path", "")
                try:
                    from ..config import save
                    save(self.cfg)
                except Exception:
                    pass
        if hasattr(self, "chat_thinking_label"):
            self.chat_thinking_label.setText(f"Auto model routing · {route.get('task')} · {route.get('reason', '')}")
'''
# Refresh the sidebar after a completed assistant turn.
assistant_save = "self.store.save_message(self.conversation_id,'assistant',answer);"
if assistant_save in src and assistant_save + "self._refresh_jan_history();" not in src:
    src = src.replace(assistant_save, assistant_save + "self._refresh_jan_history();", 1)

if "route = ModelRouter.choose(" not in src:
    if send_anchor not in src:
        raise SystemExit("send_chat text anchor missing for automatic routing")
    src = src.replace(send_anchor, send_anchor + route_code, 1)

# Store additional default config keys without overwriting user settings.
config = root / "local_ai_studio" / "config.py"
c = config.read_text(encoding="utf-8-sig")
if "'model_routing':" not in c:
    c = c.replace("'last_text_model':'','last_image_model':'','models':[]",
                  "'last_text_model':'','last_image_model':'','models':[],'model_routing':'auto','active_model_id':'auto'")
config.write_text(c, encoding="utf-8")

ui.write_text(src, encoding="utf-8")
print("Added Jan-style workspace navigation, model hub, model selector and prompt-based local model routing.")
