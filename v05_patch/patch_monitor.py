from pathlib import Path
import os

path = Path(os.environ["APP_SOURCE"]) / "local_ai_studio" / "ui" / "main_window.py"
src = path.read_text(encoding="utf-8-sig")

# Add a dockable live-status and usage panel without changing the main chat layout.
anchor = "self._build();"
if anchor not in src:
    raise SystemExit("MainWindow build anchor not found")
src = src.replace(anchor, anchor + "self._install_runtime_monitor();", 1)

method = r'''
    def _install_runtime_monitor(self):
        import time
        from PySide6.QtCore import Qt, QTimer
        from PySide6.QtWidgets import QDockWidget, QWidget, QVBoxLayout, QHBoxLayout, QLabel, QToolButton, QFrame
        self._monitor_started = None
        self._monitor_requests = 0
        self._monitor_prompt_tokens = 0
        self._monitor_answer_tokens = 0
        self._monitor_status = "Idle · waiting for a prompt"
        dock = QDockWidget("Thinking / Runtime", self)
        dock.setObjectName("runtimeMonitorDock")
        dock.setAllowedAreas(Qt.BottomDockWidgetArea | Qt.RightDockWidgetArea)
        root = QWidget()
        layout = QVBoxLayout(root)
        layout.setContentsMargins(10, 8, 10, 8)
        self._monitor_status_label = QLabel("● " + self._monitor_status)
        self._monitor_status_label.setWordWrap(True)
        self._monitor_status_label.setStyleSheet("font-weight:600;padding:4px;")
        layout.addWidget(self._monitor_status_label)
        self._monitor_detail = QLabel("The activity panel reports engine and generation stages; it does not display private model reasoning.")
        self._monitor_detail.setWordWrap(True)
        self._monitor_detail.setStyleSheet("color:#8b93a1;padding:2px 4px;")
        layout.addWidget(self._monitor_detail)
        bar = QHBoxLayout()
        self._usage_toggle = QToolButton()
        self._usage_toggle.setText("Usage  ▾")
        self._usage_toggle.setCheckable(True)
        self._usage_toggle.setChecked(True)
        self._usage_toggle.setToolButtonStyle(Qt.ToolButtonTextOnly)
        bar.addWidget(self._usage_toggle)
        bar.addStretch(1)
        layout.addLayout(bar)
        self._usage_details = QFrame()
        usage_layout = QHBoxLayout(self._usage_details)
        usage_layout.setContentsMargins(4, 2, 4, 2)
        self._usage_label = QLabel()
        self._usage_label.setWordWrap(True)
        usage_layout.addWidget(self._usage_label)
        layout.addWidget(self._usage_details)
        self._usage_toggle.toggled.connect(self._usage_details.setVisible)
        self._usage_toggle.toggled.connect(lambda checked: self._usage_toggle.setText("Usage  ▾" if checked else "Usage  ▸"))
        dock.setWidget(root)
        self.addDockWidget(Qt.BottomDockWidgetArea, dock)
        self._runtime_monitor_dock = dock
        self._monitor_timer = QTimer(self)
        self._monitor_timer.setInterval(500)
        self._monitor_timer.timeout.connect(self._refresh_runtime_monitor)
        self._monitor_timer.start()
        self._refresh_runtime_monitor()

    def _monitor_set_status(self, status, detail=None):
        self._monitor_status = str(status)
        if detail is not None and hasattr(self, "_monitor_detail"):
            self._monitor_detail.setText(str(detail))
        self._refresh_runtime_monitor()

    def _refresh_runtime_monitor(self):
        import time
        if not hasattr(self, "_monitor_status_label"):
            return
        status = getattr(self, "_monitor_status", "Idle")
        running = getattr(self, "_monitor_started", None)
        elapsed = max(0.0, time.monotonic() - running) if running else 0.0
        self._monitor_status_label.setText("● " + status + (f"  ·  {elapsed:.1f}s" if running else ""))
        req = getattr(self, "_monitor_requests", 0)
        pin = getattr(self, "_monitor_prompt_tokens", 0)
        pout = getattr(self, "_monitor_answer_tokens", 0)
        self._usage_label.setText(
            f"Session requests: {req}     Prompt tokens: ~{pin:,}     Generated tokens: ~{pout:,}     Total: ~{pin+pout:,}"
            "\nToken counts are estimates based on text length, not exact llama.cpp tokenizer usage."
        )

    def _monitor_finish(self, answer="", failed=False):
        import time
        elapsed = max(0.001, time.monotonic() - self._monitor_started) if getattr(self, "_monitor_started", None) else 0.001
        answer = str(answer or "")
        self._monitor_answer_tokens += max(0, round(len(answer) / 4))
        self._monitor_started = None
        if failed:
            self._monitor_set_status("Failed · check the error message and llama-server log", "The request did not complete. The detailed error dialog and runtime log contain the cause.")
        else:
            self._monitor_set_status(f"Completed · {elapsed:.1f}s", "The model returned a response successfully.")
        self._refresh_runtime_monitor()

'''
close_anchor = "    def closeEvent(self,event):"
if close_anchor not in src:
    raise SystemExit("closeEvent anchor not found for monitor methods")
src = src.replace(close_anchor, method + close_anchor, 1)

# Hook lifecycle into the already-patched chat path.
send_anchor = "        if self.chat_busy:\n            return\n"
if send_anchor not in src:
    raise SystemExit("send_chat busy guard not found")
src = src.replace(send_anchor, send_anchor + "        import time\n        self._monitor_started = time.monotonic()\n        self._monitor_requests += 1\n        self._monitor_prompt_tokens += max(0, round(len(self.prompt.toPlainText()) / 4))\n        self._monitor_set_status('Preparing request…', 'Your prompt is queued for the local llama.cpp engine.')\n", 1)

worker_anchor = "        self.worker=Worker(task);self.worker.done.connect(self.text_done);self.worker.failed.connect(self.error);self.worker.start()"
if worker_anchor not in src:
    raise SystemExit("chat worker start anchor not found")
src = src.replace(worker_anchor, "        self._monitor_set_status('Generating response…', 'The request has been sent to llama.cpp. Waiting for generated text.')\n" + worker_anchor, 1)

done_anchor = "        self.chat_busy=False\n        answer=str(answer or '').strip()"
if done_anchor not in src:
    raise SystemExit("text_done completion anchor not found")
src = src.replace(done_anchor, "        self.chat_busy=False\n        answer=str(answer or '').strip()\n        self._monitor_finish(answer, failed=not bool(answer))", 1)

error_anchor = "        self.chat_busy=False\n        self.send_btn.setEnabled(True);"
if error_anchor not in src:
    raise SystemExit("error handler anchor not found")
src = src.replace(error_anchor, "        self.chat_busy=False\n        self._monitor_finish('', failed=True)\n        self.send_btn.setEnabled(True);", 1)

path.write_text(src, encoding="utf-8")
print("Added dockable Thinking / Runtime monitor and expandable session usage counter.")
