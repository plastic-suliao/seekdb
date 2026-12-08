import os,sys,json,inspect,platform,traceback
from pathlib import Path
sys.stdout.reconfigure(encoding='utf-8')
root=Path(__file__).resolve().parent
out={'platform':platform.platform(),'python':sys.executable,'home':str(Path.home())}
try:
 import pyseekdb
 out['pyseekdb']=str(pyseekdb.__file__)
 out['client_source']=inspect.getsource(pyseekdb.Client)
 import pylibseekdb
 out['native_api']={x:str(getattr(pylibseekdb,x).__doc__)[:2000] for x in dir(pylibseekdb) if not x.startswith('_')}
 for f in Path(pyseekdb.__file__).parent.rglob('*.py'):
  t=f.read_text(encoding='utf-8',errors='replace')
  if ('class Embedded' in t or 'pylibseekdb.connect' in t or 'def execute' in t or 'def _execute' in t):out[str(f.relative_to(Path(pyseekdb.__file__).parent))]=t[:150000]
except Exception:out['error']=traceback.format_exc()
(root/'env-diagnostics.json').write_text(json.dumps(out,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps({k:v for k,v in out.items() if k in ['platform','python','home','error','pyseekdb','native_api']},ensure_ascii=False,indent=2))
print('环境信息已保存到 env-diagnostics.json')
