"""Backfill reviewed English/Malay/Chinese variants without restarting live Service."""
import json,sys,threading
from pathlib import Path
from types import SimpleNamespace,MethodType
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from belive.service import Service
from belive.store import Store
from belive.settings import load_settings
from belive.workspace import selected_database
from belive import learning_languages as languages

def main():
 database=selected_database();service=SimpleNamespace(store=Store(database),settings=load_settings(database),lock=threading.RLock(),memory_lock=threading.RLock())
 service.public_lessons=MethodType(Service.public_lessons,service)
 service.styles=MethodType(Service.styles,service)
 service.record_native_execution=MethodType(Service.record_native_execution,service)
 assert service.settings.agent_engine=='hermes' and service.settings.llm_provider=='openai'
 ids=languages.pending(service)
 print(json.dumps({'pending':len(ids)}),flush=True)
 for identifier in ids:
  if identifier not in languages.pending(service):continue
  result=languages.execute(service,identifier)
  print(json.dumps({'id':identifier,**result}),flush=True)
 with service.store.connect() as db:
  items=languages.available(service,db)
  print(json.dumps({'approved':len(items),'trilingual_ready':sum(languages.validate(x) for x in items),'needs_review':[x['id'] for x in items if x.get('translation_status')=='NEEDS_REVIEW']}),flush=True)

if __name__=='__main__':main()
