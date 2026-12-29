import json, os
from pathlib import Path
APP_DIR=Path(os.environ.get('LOCALAPPDATA',str(Path.home())))/'Local AI Studio'
APP_DIR.mkdir(parents=True,exist_ok=True)
CONFIG_FILE=APP_DIR/'config.json'
DEFAULTS={
 'data_dir':str(Path.home()/'Local AI Studio Data'),'theme':'dark','mode':'auto',
 'text_base_url':'http://127.0.0.1:8080/v1','text_model_name':'local-model','llama_server':'','llama_backend':'cpu',
 'text_model_path':'','mmproj_path':'','context_length':8192,'gpu_layers':0,
 'image_engine':'flux_klein','image_model_id':'black-forest-labs/FLUX.2-klein-4B',
 'last_text_model':'','last_image_model':'','models':[]
}
def load():
 try:data=json.loads(CONFIG_FILE.read_text(encoding='utf-8'))
 except Exception:data={}
 out=DEFAULTS.copy();out.update(data);Path(out['data_dir']).mkdir(parents=True,exist_ok=True);return out
def save(data):
 CONFIG_FILE.parent.mkdir(parents=True,exist_ok=True)
 CONFIG_FILE.write_text(json.dumps(data,indent=2),encoding='utf-8')
