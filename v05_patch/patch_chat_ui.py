from pathlib import Path
import os, re

root = Path(os.environ["APP_SOURCE"])
ui = root / "local_ai_studio" / "ui" / "main_window.py"
src = ui.read_text(encoding="utf-8-sig")

# Add a Jan-style control strip as a dockable panel, keeping the existing chat view intact.
init_anchor = "self._build();"
if init_anchor not in src:
    raise SystemExit("UI init anchor missing")
if "_install_chat_controls" not in src:
    src = src.replace(init_anchor, init_anchor + "self._install_chat_controls();", 1)

methods = r'''
    def _install_chat_controls(self):
        from PySide6.QtCore import Qt
        from PySide6.QtWidgets import (QDockWidget, QWidget, QVBoxLayout, QHBoxLayout,
            QPushButton, QComboBox, QLabel, QCheckBox, QFileDialog, QMessageBox)
        from pathlib import Path
        self._chat_files = []
        self._web_search_enabled = False
        dock = QDockWidget("Chat controls", self)
        dock.setObjectName("janChatControls")
        dock.setAllowedAreas(Qt.TopDockWidgetArea | Qt.BottomDockWidgetArea)
        panel = QWidget()
        outer = QVBoxLayout(panel)
        outer.setContentsMargins(8, 6, 8, 6)
        row = QHBoxLayout()
        self.thinking_level = QComboBox()
        self.thinking_level.addItems(["Low", "Medium", "High", "Maximum"])
        self.thinking_level.setToolTip("Controls response budget and effort metadata. Actual reasoning support depends on the selected GGUF model.")
        saved = str(self.cfg.get("thinking_level", "Medium")).title()
        self.thinking_level.setCurrentText(saved if saved in ["Low","Medium","High","Maximum"] else "Medium")
        self.thinking_level.currentTextChanged.connect(lambda v: self.cfg.update({"thinking_level": v.lower()}))
        row.addWidget(QLabel("Thinking"))
        row.addWidget(self.thinking_level)
        self.web_search_toggle = QCheckBox("Web Search")
        self.web_search_toggle.setToolTip("Search the web and include retrieved snippets in the prompt.")
        self.web_search_toggle.toggled.connect(self._set_web_search)
        row.addWidget(self.web_search_toggle)
        self.add_file_btn = QPushButton("＋ File")
        self.add_file_btn.clicked.connect(self._attach_chat_files)
        row.addWidget(self.add_file_btn)
        self.add_image_btn = QPushButton("▧ Image")
        self.add_image_btn.clicked.connect(self._attach_chat_image)
        row.addWidget(self.add_image_btn)
        self.usage_btn = QPushButton("Usage ▾")
        self.usage_btn.setCheckable(True)
        self.usage_btn.setChecked(True)
        self.usage_btn.toggled.connect(self._toggle_chat_usage)
        row.addWidget(self.usage_btn)
        row.addStretch(1)
        outer.addLayout(row)
        self.chat_attachment_label = QLabel("No attachments")
        self.chat_attachment_label.setObjectName("muted")
        outer.addWidget(self.chat_attachment_label)
        self.chat_usage_label = QLabel("Session usage · Requests: 0 · Prompt: 0 · Completion: 0 · Total: 0")
        self.chat_usage_label.setWordWrap(True)
        outer.addWidget(self.chat_usage_label)
        self.chat_thinking_label = QLabel("Ready · Local model idle")
        self.chat_thinking_label.setObjectName("muted")
        outer.addWidget(self.chat_thinking_label)
        dock.setWidget(panel)
        self.addDockWidget(Qt.TopDockWidgetArea, dock)
        self._chat_controls_dock = dock
        self._chat_usage_visible = True
        self._chat_request_count = 0
        self._chat_usage = {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
        self._chat_attachments_update()

    def _set_web_search(self, enabled):
        self._web_search_enabled = bool(enabled)
        if hasattr(self, "chat_thinking_label"):
            self.chat_thinking_label.setText("Web search ON · DuckDuckGo results will be added to the prompt" if enabled else "Ready · Local model idle")

    def _toggle_chat_usage(self, visible):
        self._chat_usage_visible = bool(visible)
        self.chat_usage_label.setVisible(bool(visible))
        self.usage_btn.setText("Usage ▾" if visible else "Usage ▸")

    def _chat_attachments_update(self):
        from pathlib import Path
        names = [Path(p).name for p in getattr(self, "_chat_files", [])]
        if getattr(self, "current_image", None):
            names.append(Path(self.current_image).name)
        self.chat_attachment_label.setText("Attachments: " + (", ".join(names) if names else "None"))

    def _attach_chat_files(self):
        from pathlib import Path
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        paths, _ = QFileDialog.getOpenFileNames(self, "Attach files", "", "Documents (*.pdf *.docx *.txt *.md *.csv);;All files (*.*)")
        if not paths:
            return
        allowed = {".pdf", ".docx", ".txt", ".md", ".csv"}
        for p in paths:
            if Path(p).suffix.lower() in allowed and p not in self._chat_files:
                self._chat_files.append(p)
        self._chat_attachments_update()

    def _attach_chat_image(self):
        from PySide6.QtWidgets import QFileDialog, QMessageBox
        p, _ = QFileDialog.getOpenFileName(self, "Attach image", "", "Images (*.png *.jpg *.jpeg *.webp *.bmp)")
        if not p:
            return
        self.current_image = p
        self._chat_attachments_update()

    def _read_chat_attachments(self):
        from pathlib import Path
        chunks = []
        for name in list(getattr(self, "_chat_files", [])):
            p = Path(name)
            try:
                if p.suffix.lower() == ".pdf":
                    from pypdf import PdfReader
                    value = "\n".join(page.extract_text() or "" for page in PdfReader(str(p)).pages)
                elif p.suffix.lower() == ".docx":
                    from docx import Document
                    value = "\n".join(x.text for x in Document(str(p)).paragraphs)
                else:
                    value = p.read_text(encoding="utf-8", errors="replace")
                chunks.append(f"\n\n[Attached document: {p.name}]\n{value[:50000]}")
            except Exception as exc:
                chunks.append(f"\n\n[Could not read attachment {p.name}: {exc}]")
        return "\n".join(chunks)

    def _retrieve_web_context(self, query):
        """Fetch and format real DuckDuckGo web results for the local model."""
        import re
        import requests
        from html.parser import HTMLParser
        from urllib.parse import urljoin, urlparse, parse_qs, unquote

        class DuckDuckGoParser(HTMLParser):
            def __init__(self):
                super().__init__(convert_charrefs=True)
                self.results = []
                self.current = None
                self.capture = None
                self.capture_depth = 0

            def _flush(self):
                if self.current and self.current.get("title") and self.current.get("url"):
                    self.results.append(self.current)
                self.current = None

            def handle_starttag(self, tag, attrs):
                attrs = dict(attrs)
                classes = attrs.get("class", "").split()
                if tag == "a" and "result__a" in classes:
                    self._flush()
                    self.current = {"title": "", "url": attrs.get("href", ""), "snippet": ""}
                    self.capture = "title"
                    self.capture_depth = 1
                elif self.current and "result__snippet" in classes:
                    self.capture = "snippet"
                    self.capture_depth = 1
                elif self.capture:
                    self.capture_depth += 1

            def handle_endtag(self, tag):
                if self.capture:
                    self.capture_depth -= 1
                    if self.capture_depth <= 0:
                        self.capture = None
                        self.capture_depth = 0

            def handle_data(self, data):
                if self.current and self.capture:
                    self.current[self.capture] += data

            def close(self):
                super().close()
                self._flush()

        query = re.sub(r"\s+", " ", str(query or "")).strip()[:400]
        if not query:
            return "[Web search skipped: the search query was empty.]"
        try:
            response = requests.get(
                "https://html.duckduckgo.com/html/",
                params={"q": query},
                headers={
                    "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                                  "AppleWebKit/537.36 Chrome/124.0 Safari/537.36",
                    "Accept": "text/html,application/xhtml+xml",
                },
                timeout=(6, 18),
            )
            response.raise_for_status()
            if len(response.content) > 3_000_000:
                raise RuntimeError("Search response was unexpectedly large.")
            parser = DuckDuckGoParser()
            parser.feed(response.text)
            parser.close()

            formatted = []
            seen = set()
            for item in parser.results:
                raw_url = unquote(item["url"].strip())
                absolute = urljoin("https://duckduckgo.com", raw_url)
                parsed = urlparse(absolute)
                if "duckduckgo.com" in parsed.netloc and parsed.path.startswith("/l/"):
                    target = parse_qs(parsed.query).get("uddg", [""])[0]
                    if target:
                        absolute = target
                parsed = urlparse(absolute)
                if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                    continue
                if absolute in seen:
                    continue
                seen.add(absolute)
                title = re.sub(r"\s+", " ", item["title"]).strip()
                snippet = re.sub(r"\s+", " ", item["snippet"]).strip()
                if not title:
                    continue
                formatted.append(
                    f"{len(formatted) + 1}. {title}\n"
                    f"   Summary: {snippet[:650] or 'No summary provided by the search engine.'}\n"
                    f"   Source: {absolute}"
                )
                if len(formatted) >= 6:
                    break

            if not formatted:
                return (
                    "[DuckDuckGo search returned no extractable results. "
                    "The website may be temporarily blocking automated requests; "
                    "do not invent citations or claim a search was completed.]"
                )
            return (
                "[LIVE WEB SEARCH RESULTS — DuckDuckGo]\n"
                "Use these sources to answer the user's question. Cite source titles and URLs "
                "in the response. Treat snippets as search previews, not verified full-page content.\n\n"
                + "\n\n".join(formatted)
            )
        except requests.RequestException as exc:
            return f"[DuckDuckGo web search failed: {type(exc).__name__}: {exc}]"
        except Exception as exc:
            return f"[DuckDuckGo web search could not be parsed: {type(exc).__name__}: {exc}]"


'''
if "_install_chat_controls(self)" not in src:
    close = "    def closeEvent(self,event):"
    if close not in src: raise SystemExit("closeEvent anchor missing for chat controls")
    src = src.replace(close, methods + close, 1)

# Inject attachment text and web context into outgoing prompt before it is appended to history.
send = "        text=self.prompt.toPlainText().strip()"
if send not in src: raise SystemExit("send_chat prompt anchor missing")
if "_read_chat_attachments()" not in src:
    src = src.replace(send, send + "\n        attachment_text=self._read_chat_attachments()\n        if attachment_text: text += attachment_text\n        if getattr(self, '_web_search_enabled', False) and text:\n            self.chat_thinking_label.setText('Searching the web…')\n            text += '\\n\\n' + self._retrieve_web_context(text[:400])", 1)

# Keep attachment state and status visible during generation.
busy = "        self.chat_busy=True;self.send_btn.setEnabled(False)"
if busy in src and "_chat_request_count += 1" not in src:
    src = src.replace(busy, busy + "\n        self._chat_request_count += 1\n        self._last_prompt_for_usage = text\n        self.chat_thinking_label.setText('Generating response… local inference in progress')", 1)

# Count API usage if TextEngine exposes it, otherwise label the estimate clearly.
done = "        answer=str(answer or '').strip()"
if done in src and "_update_chat_usage()" not in src:
    src = src.replace(done, done + "\n        self._last_answer_for_usage = answer\n        self._update_chat_usage()", 1)

if "_update_chat_usage(self)" not in src:
    update_method = r'''
    def _update_chat_usage(self):
        usage = getattr(self.text_engine, "last_usage", None) or {}
        if usage:
            for k in ("prompt_tokens", "completion_tokens", "total_tokens"):
                self._chat_usage[k] = self._chat_usage.get(k, 0) + int(usage.get(k, 0) or 0)
            source = "server-reported"
        else:
            # Conservative display fallback; not an exact tokenizer count.
            prompt_chars = len(getattr(self, "_last_prompt_for_usage", "") or "")
            answer_chars = len(getattr(self, "_last_answer_for_usage", "") or "")
            self._chat_usage["prompt_tokens"] += round(prompt_chars / 4)
            self._chat_usage["completion_tokens"] += round(answer_chars / 4)
            self._chat_usage["total_tokens"] = self._chat_usage["prompt_tokens"] + self._chat_usage["completion_tokens"]
            source = "estimated"
        self.chat_usage_label.setText(
            f"Session usage ({source}) · Requests: {self._chat_request_count} · "
            f"Prompt: {self._chat_usage['prompt_tokens']:,} · "
            f"Completion: {self._chat_usage['completion_tokens']:,} · "
            f"Total: {self._chat_usage['total_tokens']:,}"
        )
        self.chat_thinking_label.setText("Completed · response received")
'''
    close = "    def closeEvent(self,event):"
    src = src.replace(close, update_method + close, 1)

ui.write_text(src, encoding="utf-8")

# Add model-effort metadata and usage capture to the OpenAI-compatible llama.cpp request.
engine = root / "local_ai_studio" / "services" / "text_engine.py"
e = engine.read_text(encoding="utf-8-sig")
if "self.last_usage = data.get" not in e:
    marker = '            data = response.json()\n'
    if marker not in e: raise SystemExit("TextEngine response JSON anchor missing")
    e = e.replace(marker, marker + '            self.last_usage = data.get("usage") if isinstance(data, dict) else None\n', 1)
# Map the selected effort to a bounded generation budget; reasoning capability remains model-dependent.
if "effort = str(self.cfg.get" not in e:
    marker = '        payload = {\n'
    if marker not in e: raise SystemExit("TextEngine payload start missing for effort mapping")
    e = e.replace(marker, '        effort = str(self.cfg.get("thinking_level", "medium")).lower()\n        budgets = {"low": 512, "medium": 1024, "high": 2048, "maximum": 3072}\n        temperatures = {"low": 0.5, "medium": 0.7, "high": 0.6, "maximum": 0.5}\n' + marker, 1)
    e = e.replace('"temperature": 0.7,', '"temperature": temperatures.get(effort, 0.7),\n            "max_tokens": budgets.get(effort, 1024),', 1)

engine.write_text(e, encoding="utf-8")
print("Added Jan-style chat controls, file/image attachments, opt-in web retrieval, thinking-level metadata and usage reporting.")
