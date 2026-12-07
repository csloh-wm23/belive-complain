"""Real native Hermes + independent review; isolated DB and simulated transport only."""
import json,secrets,sys
from pathlib import Path
ROOT=Path(__file__).resolve().parents[1]
sys.path[:0]=[str(ROOT),str(ROOT/'tests')]
from belive.service import Service
from belive.settings import load_settings
from belive.workspace import selected_database
from belive.store import now
from belive import whatsapp as wa
from rehearse_autonomous_support import seed_approved


def main():
    source=selected_database();settings=load_settings(source)
    assert settings.agent_engine=='hermes' and settings.llm_provider=='openai'
    folder=ROOT/'data/learning-progress-native'/secrets.token_hex(4);folder.mkdir(parents=True)
    service=Service(folder/'qa.db');service.settings=settings;service.ai.settings=settings
    result={'type':'REAL_NATIVE_HERMES_SIMULATED_WHATSAPP','at':now(),
            'approved_snapshot':seed_approved(service,source),'rounds':[]}
    def run(name,text,customer='learning-progress-qa'):
        intake=service.command('wa_simulate',{'customer':customer,'text':text},secrets.token_hex(16))
        wa.process_thread(service,intake['thread_id'])
        with service.store.connect() as db:
            out=next(o for o in service.store.all(db,'wa_outgoing') if o['thread_id']==intake['thread_id'])
            executions={e['id']:e for e in service.store.all(db,'native_execution')}
            requests=[r for r in service.store.all(db,'wa_staff') if r['thread_id']==intake['thread_id']]
        row={'round':name,'customer':text,**{k:out.get(k) for k in ['id','status','text','handling','sources','experience_ids','tip_ids','learning_provided','support_progress_message_ids','native_reply_verified','native_tools','decision_trace']},
             'executions':[{k:executions[i].get(k) for k in ['engine','agent_class','role','api_calls','executed_tools']} for i in out['native_execution_ids']],
             'staff_requests':len(requests)}
        result['rounds'].append(row);(folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
        print(json.dumps(row,ensure_ascii=True),flush=True)
        assert out['status']=='SIMULATED'
        assert out['native_reply_verified']
        assert any(e['role']=='WhatsApp Reply Safety Agent' and e['agent_class']=='run_agent.AIAgent' for e in row['executions'])
        return intake,out
    intake,out=run('approved_experience','Our shared study room Wi-Fi cuts out most evenings. What details should I record so the team can investigate?')
    assert out['experience_ids'],'Native reply did not cite any approved experience; inspect observed result.'
    run('already_provided','It happens in the shared study room around 8 pm on both my phone and laptop. I already switched Wi-Fi off/on and tried airplane mode. What else should I record?')
    # Push the supplied facts outside the old 20-message window without invented customer facts.
    with service.store.connect() as db:
        for i in range(24):
            service.store.put(db,'wa_message',dict(id='QA-INTERVENING-'+str(i),thread_id=intake['thread_id'],case_id=intake['case_id'],direction='AI',kind='text',text='Test-only intervening acknowledgement; contains no new device facts.',at=now()))
    _,older=run('older_facts','It is still happening. What else can I do?')
    assert older['support_progress_message_ids'],'The older facts were not retrieved.'
    _,unrelated=run('unrelated_question','Can you explain how I can ask a general support question?')
    assert not unrelated['experience_ids'],'Unrelated question should not cite Wi-Fi experience.'
    # Revoke only the isolated copied Wi-Fi experience, then ask a new customer.
    used=set(out['experience_ids'])
    with service.store.connect() as db:
        for feedback in service.store.all(db,'feedback'):
            if feedback['id'] in used:
                feedback['verdict']='REJECTED';service.store.put(db,'feedback',feedback)
    _,revoked=run('revoked_experience','The Wi-Fi in our shared lounge drops each evening. What should I write down?','revoked-qa')
    assert not used.intersection(revoked.get('learning_provided',{}).get('experience_ids',[]))
    assert not used.intersection(revoked['sources'])
    with service.store.connect() as db:
        result['usage']=service.store.all(db,'wa_learning_usage')
        # Close only isolated rehearsal requests; no external maintenance or live queue.
        for req in service.store.all(db,'wa_staff'):
            req.update(status='CLOSED',progress='CLOSED',closure_reason='TEST_COMPLETED',closed_at=now())
            service.store.put(db,'wa_staff',req)
    result['completed_at']=now();(folder/'results.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print('COMPLETE '+str(folder/'results.json'),flush=True)


if __name__=='__main__':main()
