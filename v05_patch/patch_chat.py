from pathlib import Path
import os

path = Path(os.environ["APP_SOURCE"]) / "local_ai_studio" / "ui" / "main_window.py"
text = path.read_text(encoding="utf-8-sig")

old = "self.store=LocalStore(str(self.data));self.flux=FluxKleinRuntime(str(self.data));self.messages=[];self.conversation_id=None;self.current_image=None;self.current_document=False;self.worker=None;self._build();"
new = "self.store=LocalStore(str(self.data));self.flux=FluxKleinRuntime(str(self.data));self.text_engine=TextEngine(cfg);self.chat_busy=False;self.messages=[];self.conversation_id=None;self.current_image=None;self.current_document=False;self.worker=None;self._build();"
if old not in text:
    raise SystemExit("Could not locate MainWindow initializer anchor")
text = text.replace(old, new, 1)

old = "    def send_chat(self):\n        text=self.prompt.toPlainText().strip()"
new = "    def send_chat(self):\n        if self.chat_busy:\n            return\n        text=self.prompt.toPlainText().strip()"
if old not in text:
    raise SystemExit("Could not locate send_chat function start")
text = text.replace(old, new, 1)

old = "        self.messages.append({'role':'user','content':text});self.store.save_message(self.conversation_id,'user',text);self.append_message('user',text)"
new = "        self.chat_busy=True;self.send_btn.setEnabled(False)\n        self.messages.append({'role':'user','content':text});self.store.save_message(self.conversation_id,'user',text);self.append_message('user',text)"
if old not in text:
    raise SystemExit("Could not locate user-message append anchor")
text = text.replace(old, new, 1)

old = "        self.chat_view.append('<p style=\"color:#9ed8ad;font-weight:700\">Assistant</p>')\n        self.stream_buffer=[];self.send_btn.setEnabled(False);self.statusBar().showMessage('Running local model…')"
new = "        self.statusBar().showMessage('Starting local model…')"
if old not in text:
    raise SystemExit("Could not locate assistant placeholder anchor")
text = text.replace(old, new, 1)

old = "        def task(emit):\n            engine=TextEngine(self.cfg);engine.start();return engine.chat(outbound,stream_callback=emit,image_path=image)\n        self.worker=Worker(task,streaming=True);self.worker.chunk.connect(self.append_stream);self.worker.done.connect(self.text_done);self.worker.failed.connect(self.error);self.worker.start()"
new = "        def task():\n            self.text_engine.start()\n            return self.text_engine.chat(outbound,image_path=image)\n        self.worker=Worker(task);self.worker.done.connect(self.text_done);self.worker.failed.connect(self.error);self.worker.start()"
if old not in text:
    raise SystemExit("Could not locate chat worker block")
text = text.replace(old, new, 1)

old = "    def text_done(self,_):\n        answer=''.join(self.stream_buffer);self.messages.append({'role':'assistant','content':answer});self.store.save_message(self.conversation_id,'assistant',answer);self.chat_view.append('');self.send_btn.setEnabled(True);self.statusBar().showMessage('Ready · Local inference')"
new = "    def text_done(self,answer):\n        self.chat_busy=False\n        answer=str(answer or '').strip()\n        if not answer:\n            self.send_btn.setEnabled(True)\n            self.statusBar().showMessage('No response received')\n            QMessageBox.warning(self,'Local AI Studio','The local model returned an empty response. Check the selected GGUF and the llama-server log in your data folder.')\n            return\n        self.messages.append({'role':'assistant','content':answer});self.store.save_message(self.conversation_id,'assistant',answer);self.append_message('assistant',answer);self.send_btn.setEnabled(True);self.statusBar().showMessage('Ready · Local inference')"
if old not in text:
    raise SystemExit("Could not locate text_done handler")
text = text.replace(old, new, 1)

old = "    def error(self,msg):\n        self.send_btn.setEnabled(True);self.generate_btn.setEnabled(True);self.statusBar().showMessage('Task failed');QMessageBox.critical(self,'Local AI Studio',msg)"
new = "    def error(self,msg):\n        self.chat_busy=False\n        self.send_btn.setEnabled(True);self.generate_btn.setEnabled(True);self.statusBar().showMessage('Task failed');QMessageBox.critical(self,'Local AI Studio',msg)"
if old not in text:
    raise SystemExit("Could not locate error handler")
text = text.replace(old, new, 1)

old = "    def closeEvent(self,event):\n        super().closeEvent(event)"
new = "    def closeEvent(self,event):\n        try:\n            self.text_engine.stop()\n        except Exception:\n            pass\n        super().closeEvent(event)"
if old not in text:
    raise SystemExit("Could not locate closeEvent handler")
text = text.replace(old, new, 1)

path.write_text(text, encoding="utf-8")
print("Patched persistent llama.cpp server, duplicate-send guard and reliable response display.")
