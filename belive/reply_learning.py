"""Learn reviewed communication improvements from actual post-reply customer feedback."""
import re
from belive.store import now,bounded,digest,redact
from belive import relevance
from belive.conversations import conversation


def negative(text):
    return bool(re.search(r"still (?:not|unresolved|broken|doesn|happening)|(?:didn.t|doesn.t|not) help|not (?:resolved|fixed|working|helpful)|already (?:told|tried|said)|keep (?:repeating|complaining)|same (?:answer|reply|problem)|wrong answer|answer.{0,15}wrong|not what I asked|don.t understand|you (?:misunderstood|didn.t understand)|why.{0,30}room number|没解决|还没好|一直重复|没帮助|还是不行",text,re.I))


def add(service,db,case,reply,customer,question,*,signal=True,explicit_unresolved=False):
    key='RLF-'+digest(case['id']+':'+reply['id']+':'+customer['id'])[:18]
    if any(x['id']==key for x in service.store.all(db,'reply_learning')):return
    condo=None;sample=relevance.sample_case(case)
    if case.get('tenant_id'):
        tenant=service.store.get(db,'tenant',case['tenant_id']);condo=tenant['condo_id'];sample=sample or tenant.get('demo_only',False)
    item=dict(id=key,case_id=case['id'],question=redact(question),reply=redact(reply['text']),
              customer_feedback=redact(customer['text']),reply_id=reply['id'],feedback_id=customer['id'],
              category=case['category'],scope_condo=condo,sample_data=sample,status='PENDING',approved=False,
              revision=1,at=now(),tip='',reason='',cause='',preview=None,
              signal=signal,explicit_unresolved=explicit_unresolved,reaction='',tone='')
    service.store.put(db,'reply_learning',item)
    action = 'REPLY_FEEDBACK_CAPTURED' if signal else 'CUSTOMER_REACTION_QUEUED'
    service.store.event(db,case['id'],action,key+': reply and customer follow-up saved for review')


def discover(service,db,case_id=None):
    for case in service.store.all(db,'case'):
        if case_id and case['id']!=case_id:continue
        if case.get('entrypoint')=='PUBLIC_SOURCE' and case.get('platform') in {'FACEBOOK','THREADS'}:
            from belive.public_reaction_learning import discover as discover_public
            discover_public(service,db,case)
        if case.get('whatsapp_thread_id'):
            discover_whatsapp(service,db,case,inspect_reaction=case_id is not None and getattr(service.ai,'checks_feedback_reactions',False))
            continue
        last_reply=None;question=case['description'];before_reply=question
        for message in conversation(service.store,db,case):
            if message['sender'] in {'SUPPORT','AI_SUPPORT'}:
                last_reply=message;before_reply=question
            elif message['sender']=='TENANT':
                explicitly_unresolved=case.get('tenant_resolution',{}).get('resolved') is False and case['tenant_resolution'].get('note')==message['text']
                signal = negative(message['text']) or explicitly_unresolved
                inspect_reaction = case_id is not None and getattr(service.ai,'checks_feedback_reactions',False)
                if last_reply and (signal or inspect_reaction):
                    add(service,db,case,last_reply,message,before_reply,
                        signal=signal,explicit_unresolved=explicitly_unresolved)
                question=message['text']

def discover_whatsapp(service,db,case,inspect_reaction=False):
    messages=[m for m in reversed(service.store.all(db,'wa_message')) if m['case_id']==case['id'] and m['thread_id']==case['whatsapp_thread_id']]
    outputs={('WAM-'+digest(o['id'])[:24]):o for o in service.store.all(db,'wa_outgoing') if o['case_id']==case['id']}
    seen={};latest=None
    for message in messages:
        if message['direction']=='AI':latest=message
        if message['direction']=='CUSTOMER' and not message.get('unresolved_quote') and (negative(message['text']) or inspect_reaction):
            quoted=message.get('reply_to_message_id')
            reply=seen.get(quoted) if quoted else latest
            if reply and reply['direction']=='AI' and reply['id'] in outputs:
                origin=seen.get(reply.get('reply_to_message_id'))
                published_id='CHAT-'+digest(case['id']+':wa-out-'+outputs[reply['id']]['id'])[:24]
                feedback_id='CHAT-'+digest(case['id']+':wa-in-'+message['id'])[:24]
                add(service,db,case,{'id':published_id,'text':reply['text']},{'id':feedback_id,'text':message['text']},
                    origin['text'] if origin else case['description'],signal=negative(message['text']))
                key='RLF-'+digest(case['id']+':'+published_id+':'+feedback_id)[:18]
                item=service.store.get(db,'reply_learning',key)
                item.update(feedback_attribution='EXPLICIT_WHATSAPP_QUOTE' if quoted else 'LATEST_WHATSAPP_REPLY',whatsapp_reply_id=reply['id'],whatsapp_feedback_id=message['id'])
                service.store.put(db,'reply_learning',item)
        seen[message['id']]=message


def applicable(item, text):
    # A follow-up lesson must not displace the usual first-contact advice.
    if not (item.get('reviewed_draft') or item.get('after_failed_check')):
        return True
    text = (text or '').casefold().replace('’', "'")
    tried = re.search(
        r"\b(?:tried|attempted|reconnected|restarted|reset it|rebooted|rejoined|joined again|"
        r"followed (?:the|your) (?:advice|steps)|after (?:trying|reconnecting|restarting|resetting|rebooting))\b"
        r"|试过|试了|重启过|重新连接过|(?:dah|sudah) cuba", text)
    failed = re.search(
        r"\b(?:still|again|keeps?|continues?|persist\w*|same (?:issue|problem)|no (?:change|luck)|"
        r"(?:didn't|did not|doesn't|does not|not) (?:work\w*|help\w*))\b"
        r"|还是|仍然|没用|没好|masih|tak berjaya", text)
    return bool(tried and failed)


def matching(service,db,question,condo_id=None,*,allow_sample=True):
    from belive import automation
    from belive import shared_memory
    results=[]
    common=shared_memory.enabled(service,db)
    items=shared_memory.tips(service,db) if common else service.store.all(db,'reply_learning')
    for item in items:
        if item.get('sample_data') and not allow_sample:continue
        if not item.get('approved') or item['status']!='APPROVED' or (not common and item.get('scope_condo')!=condo_id):continue
        if not applicable(item,question):continue
        score=relevance.match_score(question,item['question'])
        general=not relevance.domains(item['question']) and item['category']=='OTHER' and not relevance.domains(question) and not automation.exception_reason(item['question']) and relevance.location_scope(item['question'])=='NONE'
        if score>0 or general:results.append(item)
    return results[:3]


def reviewable_draft(item, case, followups):
    # A calm response can still report a failed check. Keep tone and outcome separate.
    from belive.automation import unresolved
    if (item.get('status') != 'OBSERVED' or item.get('reaction') not in {'NEUTRAL', 'UNCLEAR'}
            or item.get('source_kind') != 'PUBLIC_PLATFORM_REACTION'
            or item.get('feedback_attribution') != 'EXPLICIT_PUBLIC_REPLY_PARENT'
            or item.get('cause') not in {'COMMUNICATION', 'UNCLEAR'}
            or not unresolved(item.get('customer_feedback', ''))
            or not case or case.get('id') != item['case_id'] or not followups
            or case.get('status') not in {'HUMAN_REVIEW', 'IN_PROGRESS'}
            or case.get('severity') in {'HIGH', 'CRITICAL'}):
        return None
    latest = followups[-1]
    check = case.get('public_followup_assessment') or {}
    draft = (case.get('public_reply_preview') or {}).get('text')
    if (latest['id'] == item.get('public_followup_id')
            and latest.get('version') == item.get('public_followup_version')
            and latest.get('source_version') == item.get('public_followup_source_version')
            and check.get('status') == 'COMPLETED' and check.get('followup_id') == latest['id']
            and draft):
        return draft
    return None


def command(service,db,name,p):
    from belive.service import require
    if name=='reply_learning_scan':
        discover(service,db)
        return {'captured':len(service.store.all(db,'reply_learning'))}
    item=service.store.get(db,'reply_learning',p.get('id'))
    require(item['revision']==p.get('revision'),'Feedback changed; refresh before acting')
    action=p.get('action')
    if action=='analyse':
        require(not item.get('approved'),'Revoke an approved tip before reanalysing it')
        item.pop('reviewed_draft', None)
        item.update(status='PENDING',error='')
    elif action in {'approve', 'approve_draft_tip'}:
        if action == 'approve_draft_tip':
            from belive import public_learning
            case = service.store.get(db, 'case', item['case_id'])
            followups = service.public_followups(db, case['id'])
            draft = reviewable_draft(item, case, followups)
            require(draft and digest(draft) == p.get('draft_hash')
                    and public_learning.current(service, db, case, followups),
                    'Refresh and review the current draft for this unresolved follow-up.')
            # Keep the approved example local. Only the reviewed general tip can be reused.
            item['reviewed_draft'] = draft
        else:
            require(item['status']=='PROPOSED','Analyse the customer feedback before approving a tip')
        require(p.get('confirmed') is True,'Review this as reusable writing advice with no private facts or unverified promises')
        tip=bounded(p.get('tip'),8,1000)
        require(not re.search(r'\[(?:email|number) removed\]|password|\botp\b|bank account|guarantee|we (?:have |will )(?:repaired|refunded)|密码',tip,re.I),'Use general writing advice; exclude private facts, secrets and promises')
        item.update(tip=tip,status='APPROVAL_QUEUED',approved=False,reviewed_by=p.get('_actor','operator'),reviewed_at=now(),error='')
    elif action=='revoke':item.update(status='REJECTED',approved=False,preview_status=None)
    elif action=='test':
        require(item.get('approved') and item['status']=='APPROVED','Approve the improvement tip before testing it')
        item.update(preview_status='QUEUED',preview=None,error='')
    else:raise ValueError('Choose analyse, approve, test or revoke')
    item['revision']+=1;service.store.put(db,'reply_learning',item)
    service.store.event(db,item['case_id'],'REPLY_LEARNING_'+action.upper(),item['id'])
    return item


def execute(service,item_id):
    from belive.ai import failure_code,SupportAI
    with service.lock,service.store.connect() as db:
        item=service.store.get(db,'reply_learning',item_id)
        testing=item.get('preview_status')=='QUEUED' and item.get('approved')
        approving=item['status']=='APPROVAL_QUEUED'
        if not testing and not approving and item['status']!='PENDING':return
        if testing:item['preview_status']='RUNNING'
        else:item['status']='REVIEWING' if approving else 'ANALYSING'
        item['revision']+=1;revision=item['revision'];service.store.put(db,'reply_learning',item)
        from belive.experience_learning import experiences
        relevant=[x for x in experiences(service,db) if relevance.match_score(item['question'],x['question'])>0]
        experience=relevant[0] if relevant else {'question':item['question'],'answer':''}
    error='';error_type='';value=None
    ai=SupportAI(service.settings,service.store.path.parent/'hermes_memory/reply-feedback'/item_id) if isinstance(service.ai,SupportAI) else service.ai
    if isinstance(ai,SupportAI):ai.execution_observer=service.record_native_execution
    try:
        if testing:
            value=ai.experience_reply(item['question'],{**experience,'writing_tip':item['tip'],
                'conversation_feedback':{'previous_reply':item['reply'],'customer_followup':item['customer_feedback']}})
        elif approving:
            if not ai.review_writing_tip(item['tip']):raise ValueError('AI_UNSAFE_TIP')
            value=True
        else:
            value=ai.reply_improvement(item['question'],item['reply'],item['customer_feedback'])
            if value.get('cause') not in {'COMMUNICATION','SERVICE_ACTION','UNCLEAR'}:raise ValueError('Invalid feedback diagnosis')
            reaction = value.get('reaction','DISSATISFIED')
            tone = value.get('tone','UNCLEAR')
            if (reaction not in {'DISSATISFIED','POSITIVE','NEUTRAL','UNCLEAR'}
                    or tone not in {'ANGRY','FRUSTRATED','CALM','UNCLEAR'}):
                raise ValueError('Invalid customer reaction')
            if item.get('explicit_unresolved'):
                reaction = 'DISSATISFIED'
            value={'cause':value['cause'],'reason':bounded(value.get('reason'),8,1500),
                   'reaction':reaction,'tone':tone,
                   'tip':bounded(value.get('tip'),8,1000) if reaction=='DISSATISFIED' and value.get('tip') else ''}
    except Exception as exc:
        error=failure_code(exc)
        error_type=type(exc).__name__
    with service.lock,service.store.connect() as db:
        current=service.store.get(db,'reply_learning',item_id)
        if current['revision']!=revision:return
        current.pop('error_type',None)
        if error:
            if testing:current['preview_status']='FAILED'
            elif approving and current.pop('reviewed_draft', None):
                current.update(status='OBSERVED', approved=False, tip='')
            else:current.update(status='PROPOSED' if approving else 'FAILED',approved=False)
            current['error']=error
            current['error_type']=error_type
        elif testing:
            current.update(preview_status='READY',preview=value,preview_at=now(),comparison_note='Original published reply versus a new draft using reviewed feedback. This test does not prove resolution or improvement; compare helpfulness and observe later customer feedback.')
        elif approving:current.update(status='APPROVED',approved=True,error='')
        else:
            dissatisfied = value['reaction']=='DISSATISFIED'
            if current.get('source_kind')=='PUBLIC_PLATFORM_REACTION' and value['cause']=='SERVICE_ACTION':
                value['tip']=''  # Unfinished service work is not repaired by changing wording.
            status = 'PROPOSED' if dissatisfied and value['tip'] else 'OBSERVED'
            current.update(status=status,signal=dissatisfied,**value,error='')
        current['revision']+=1;service.store.put(db,'reply_learning',current)
        service.store.event(db,current['case_id'],'REPLY_LEARNING_'+current['status'],current['id']+': reviewed communication feedback; not a repair claim')


def usage(service,db,case,reply_id,tips):
    if not tips or not reply_id:return
    key='USE-'+digest(case['id']+':'+reply_id)[:18]
    if any(x['id']==key for x in service.store.all(db,'reply_tip_usage')):return
    service.store.put(db,'reply_tip_usage',dict(id=key,case_id=case['id'],reply_id=reply_id,tip_ids=[x['id'] for x in tips],at=now()))
