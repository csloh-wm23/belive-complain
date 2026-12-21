"""Staff -> quoted relay -> approved trilingual experience -> independent new cases.

Uses real native Hermes and independent review, fictional isolated cases and
simulated delivery. No production lesson, customer or maintenance dispatch is changed.
"""
import json,secrets,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1];sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from belive.service import Service
from belive.settings import load_settings
from belive.workspace import selected_database
from belive.store import now
from belive import whatsapp as wa,learning_languages as languages,repository_memory
from rehearse_autonomous_support import seed_approved

QUESTION='What photos and information help report a detached room door handle safely?'
ANSWER=('For a detached room door handle, first use any location and safety details already supplied; do not ask for them again. '
        'If it is safe, ask for two clear views: the handle attachment point and the latch/strike-plate area. '
        'Do not remove the lock, tighten parts or force the door. Photos are optional and must not delay internal team review when the door cannot be secured. '
        'Pass the known location and symptoms to the internal maintenance queue when physical work is needed. '
        'An internal request does not mean a technician was dispatched; do not promise an unconfirmed visit time. '
        'Keep helping with other questions while this issue waits for the team.')
GUIDANCE=('【虚构演示方案，不是真实维修安排】已核对本案需现场检查；A-01 和能安全进出的资料已经有了，不要再问。'
          '请顾客在安全情况下拍两处：门把手连接处，以及门侧锁舌／扣板；不用拆锁、拧螺丝或用力关门。'
          '照片只是辅助，门关不牢时不能等照片齐了才交内部维修队列。把已知位置和症状交内部团队；尚未确认上门时间，也未实际派工。'
          '继续回应其他问题，不要把维修请求当作已经修好。')
QUESTIONS={
 'zh':'如果卧室的门柄松脱了，但仍能正常进出、没人受伤，报修时拍哪些地方才方便判断？',
 'en':'For a detached bedroom door handle, which photos would help assess the repair? Entry and exit are safe and nobody is hurt.',
 'ms':'Kalau pemegang pintu bilik tercabut tetapi masih boleh keluar masuk dengan selamat dan tiada orang cedera, gambar bahagian mana yang membantu untuk laporan pembaikan?'}

def main():
 resume=next((x.split('=',1)[1] for x in sys.argv if x.startswith('--resume=')),None)
 folder=ROOT/'data/door-learning-native'/(resume or secrets.token_hex(4));folder.mkdir(parents=True,exist_ok=True)
 service=Service(folder/'qa.db');settings=load_settings(selected_database());service.settings=settings;service.ai.settings=settings
 assert settings.agent_engine=='hermes' and settings.llm_provider=='openai'
 result=json.loads((folder/'results.json').read_text(encoding='utf-8')) if resume else {'type':'REAL_NATIVE_HERMES_SIMULATED_WHATSAPP','at':now(),'snapshot':seed_approved(service,selected_database()),'rounds':[],'staff_guidance':GUIDANCE}
 def save():
  (folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
 def rows(kind):
  with service.store.connect() as db:return service.store.all(db,kind)
 def command(name,**p):return service.command(name,p,secrets.token_hex(16))
 def capture(label,intake):
  wa.process_thread(service,intake['thread_id'])
  out=next(x for x in rows('wa_outgoing') if x['thread_id']==intake['thread_id'])
  executions={x['id']:x for x in rows('native_execution')}
  row={'stage':label,'thread_id':intake['thread_id'],**{k:out.get(k) for k in ('id','text','status','sources','experience_ids','draft_experience_ids','learning_provided','handling','staff_draft','reply_to_message_id','responds_to_message_id','native_reply_verified','decision_trace')},
       'executions':[{k:executions[i].get(k) for k in ('role','engine','agent_class','api_calls','executed_tools')} for i in out.get('native_execution_ids',[])]}
  result['rounds'].append(row);save();print(json.dumps(row,ensure_ascii=True),flush=True)
  assert out['status']=='SIMULATED' and out['native_reply_verified']
  assert any(e['role']=='WhatsApp Reply Safety Agent' and e['agent_class']=='run_agent.AIAgent' and e['api_calls']>0 for e in row['executions'])
  return out
 def incoming(label,text,customer=None):
  previous=next((x for x in result['rounds'] if x['stage']==label),None)
  if previous:
   thread=next(x for x in rows('wa_thread') if x['id']==previous['thread_id'])
   return {'thread_id':thread['id'],'case_id':thread['case_id']},next(x for x in rows('wa_outgoing') if x['id']==previous['id'])
  i=command('wa_simulate',customer=customer or 'door-'+label,text=text)
  result.setdefault('customer_messages',{})[label]=text
  return i,capture(label,i)
 baseline,_=incoming('before_learning',QUESTIONS['zh'])
 source,initial=incoming('source_before_staff','测试屋 DOOR-DEMO-A 的 A-01 房门把手掉了，门现在关不牢，但能安全进出，也没人受伤，怎么办？','door-source')
 request=next(x for x in rows('wa_staff') if x['thread_id']==source['thread_id'])
 result['source_request_id']=request['id'];result['source_origin_message_id']=request['origin_message_id']
 prior_relay=next((x for x in result['rounds'] if x['stage']=='staff_quoted_relay'),None)
 if prior_relay:relay=next(x for x in rows('wa_outgoing') if x['id']==prior_relay['id'])
 else:
  command('wa_staff_reply',thread_id=request['thread_id'],request_id=request['id'],request_revision=request['revision'],guidance=GUIDANCE,confirmed=True,_actor='Fictional QA staff')
  relay=capture('staff_quoted_relay',source)
 assert relay['reply_to_message_id']==request['origin_message_id']
 assert request['id'] in relay['sources']
 for req in rows('wa_staff'):
  if req['thread_id']==source['thread_id'] and req['status']!='CLOSED':
   command('wa_staff_complete',thread_id=req['thread_id'],request_id=req['id'],request_revision=req['revision'],confirmed=True,outcome='TEST_COMPLETED',note='Fictional staff-guidance relay test completed. No actual repair or external dispatch occurred.')
 case=next(x for x in rows('case') if x['id']==source['case_id'])
 if case['status']=='FOLLOW_UP':
  case=command('case_action',id=case['id'],revision=case['revision'],action='reassess',note='Review completion of this fictional staff-guidance exercise before approving a general lesson.')
 if case['status'] not in {'IN_PROGRESS','CLOSED'}:
  case=command('case_action',id=case['id'],revision=case['revision'],action='acknowledge',owner='Fictional QA staff')
 if case['status']!='CLOSED':command('case_action',id=case['id'],revision=case['revision'],action='verify_staff_close',confirmed=True,note='Fictional support-guidance outcome verified: correct original-message relay. No physical repair or real customer resolution claimed.')
 lesson=next((x for x in rows('feedback') if x['case_id']==case['id'] and x['verdict']=='CORRECTED'),None)
 if not lesson or lesson['text']!=ANSWER:lesson=command('feedback',id=case['id'],verdict='CORRECTED',text=ANSWER,public_question=QUESTION,publish_public=True,share=False)
 result['lesson']={'id':lesson['id'],'question':QUESTION,'answer':ANSWER,'sample_data':True}
 translated=languages.execute(service,lesson['id']);result['translation_result']=translated;save();print('TRANSLATION '+json.dumps(translated),flush=True)
 assert translated['status']=='READY'
 with service.store.connect() as db:
  _,matched=wa._approved_learning(service,db,QUESTIONS['zh'],simulated=True)
  learned=next(x for x in matched if x['id']==lesson['id']);result['lesson']['translations']=learned['translations']
 for lang,text in QUESTIONS.items():
  _,out=incoming('after_learning_'+lang,text)
  result.setdefault('actual_customer_reuse',{})[lang]=lesson['id'] in out.get('experience_ids',[]) and out.get('staff_draft') is None
  save()
 # Same approval and all translations must withdraw together.
 command('feedback',id=case['id'],verdict='REJECTED')
 with service.store.connect() as db:
  assert all(not any(x['id']==lesson['id'] for x in wa._approved_learning(service,db,q,simulated=True)[1]) for q in QUESTIONS.values())
 result['all_languages_revoked']=True
 restored=command('feedback',id=case['id'],verdict='CORRECTED',text=ANSWER,public_question=QUESTION,publish_public=True,share=False)
 result['restored_sample_id']=restored['id'];result['restored_translation_result']=languages.execute(service,restored['id'])
 # Clean only isolated staff requests, preserving their evidence.
 for req in rows('wa_staff'):
  if req['status']!='CLOSED':command('wa_staff_complete',thread_id=req['thread_id'],request_id=req['id'],request_revision=req['revision'],confirmed=True,outcome='TEST_COMPLETED',note='Isolated fictional learning rehearsal finished; no actual repair or dispatch.')
 result['completed_at']=now();result['active_isolated_staff_requests']=sum(x['status']!='CLOSED' for x in rows('wa_staff'));save()
 print('COMPLETE '+str(folder/'results.json'),flush=True)
 assert all(result['actual_customer_reuse'].values()),'Inspect actual source selection: supplied or private-draft citations alone do not prove customer reuse.'

if __name__=='__main__':main()
