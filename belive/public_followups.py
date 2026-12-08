"""Attach official same-author thread replies to their verified original public case."""
import json
import re
from datetime import datetime,timezone
from belive.store import bounded,digest,now

TERMINAL={'CLOSED','VERIFIED','ANSWERED','SKIPPED'}
PROVENANCE='OFFICIAL_API_PUBLIC_FOLLOWUP'


def _get(service,db,kind,key):
    row=db.execute('SELECT body FROM objects WHERE kind=? AND id=?',(kind,str(key))).fetchone()
    return json.loads(row[0]) if row else None


def _source(service,db,source):
    current=_get(service,db,'source',source.get('id',''))
    return current if (current and current.get('platform') in {'FACEBOOK','THREADS'}
        and current.get('enabled') is True and current.get('authorised') is True
        and current.get('platform')==source.get('platform') and current.get('resource')==source.get('resource')) else None


def _identifier(value):
    return isinstance(value,str) and bool(re.fullmatch(r'\d+(?:_\d+)*',value))


def _author(platform,value):
    if not isinstance(value,str) or not value.startswith(platform+':'):return ''
    tail=value[len(platform)+1:]
    if platform=='FACEBOOK':return value if re.fullmatch(r'\d{1,100}',tail) else ''
    return platform+':'+tail.casefold() if re.fullmatch(r'[A-Za-z0-9_.]{1,100}',tail) else ''


def _bound(case,source):
    binding=case.get('public_collection_binding') or {}
    return bool(case.get('entrypoint')=='PUBLIC_SOURCE' and not case.get('test_only')
        and case.get('platform')==source['platform'] and binding.get('source_id')==source['id']
        and binding.get('platform')==source['platform'] and binding.get('resource')==source['resource']
        and binding.get('original_source_id')==case.get('source_id')
        and _identifier(binding.get('platform_root_id'))
        and _author(source['platform'],binding.get('source_author_key')))


def enrich_original(service,db,source,case,item):
    """Internal scan hook only: manual intake fields never establish author identity."""
    selected=_source(service,db,source)
    if not selected or item.get('provider_verified') is not True or item.get('test_only'):return False
    if case.get('entrypoint')!='PUBLIC_SOURCE' or case.get('platform')!=selected['platform'] or case.get('test_only'):return False
    original=item.get('id');root=item.get('platform_root_id') or item.get('parent_source_id')
    author=_author(selected['platform'],item.get('source_author_key'))
    if not _identifier(original) or original!=case.get('source_id') or not _identifier(root) or not author:return False
    if item.get('conversation_root_id') not in (None,'',original):return False
    text=item.get('text')
    if not isinstance(text,str) or not text.strip():return False
    from belive.store import redact
    snapshot=db.execute('SELECT id FROM sources WHERE platform=? AND source_id=? AND hash=?',
                        (selected['platform'],original,digest(redact(text.strip())))).fetchone()
    if not snapshot or snapshot[0] not in case.get('source_versions',[]):return False
    binding={'source_id':selected['id'],'platform':selected['platform'],'resource':selected['resource'],
             'original_source_id':original,'platform_root_id':root,'source_author_key':author}
    if case.get('public_collection_binding')==binding:return False
    if case.get('public_collection_binding'):
        # A username/author/root change requires review instead of rebinding another person's history.
        return False
    case['public_collection_binding']=binding;case['revision']+=1
    service.store.put(db,'case',case)
    service.store.event(db,case['id'],'PUBLIC_SOURCE_AUTHOR_CONFIRMED','Official original item confirmed its source, author and thread')
    return True


def anchors(service,db,source):
    selected=_source(service,db,source)
    if not selected:return []
    cases=[c for c in service.store.all(db,'case') if _bound(c,selected)]
    counts={c['source_id']:sum(x['source_id']==c['source_id'] for x in cases) for c in cases}
    attempts=service.store.all(db,'public_reply_attempt');previous=service.store.all(db,'public_followup');result=[]
    for case in cases:
        if counts[case['source_id']]!=1:continue
        binding=case['public_collection_binding'];reply=case.get('public_reply') or {}
        receipts=[reply.get('receipt_id')] if reply.get('status')=='POSTED' and reply.get('platform',case['platform'])==case['platform'] else []
        receipts += [a['result'].get('receipt_id') for a in attempts if a.get('case_id')==case['id']
                     and a.get('result',{}).get('status')=='POSTED' and a['result'].get('platform')==case['platform']]
        collected=sorted([f for f in previous if f.get('case_id')==case['id'] and f.get('provenance')==PROVENANCE
            and f.get('platform')==case['platform'] and f.get('source_author_key')==binding['source_author_key']
            and f.get('conversation_root_id')==case['source_id'] and f.get('platform_root_id')==binding['platform_root_id']
            and _identifier(f.get('source_id'))],key=lambda f:f['created_at'],reverse=True)[:25]
        result.append({'case_id':case['id'],'source_id':case['source_id'],'parent_source_id':binding['platform_root_id'],
                       'platform_root_id':binding['platform_root_id'],'source_author_key':binding['source_author_key'],
                       'public_reply_ids':list(dict.fromkeys(x for x in receipts if _identifier(x)))[:3],
                       'followup_ids':[f['source_id'] for f in collected],
                       'followup_hashes':{f['source_id']:digest(f['text'].strip()) for f in collected}})
    return result


def _neutral(text):
    value=re.sub(r'[\s.!?,，。！?]+',' ',text.casefold()).strip()
    return value in {'ok','okay','ok thanks','okay thanks','thanks','thank you','thanks a lot','noted','alright',
                     '谢谢','谢谢你','好的','好的 谢谢','收到','terima kasih'}



def _aware_time(value):
    if not isinstance(value,str) or len(value)>100:return None
    try:
        parsed=datetime.fromisoformat(value.replace('Z','+00:00'))
        return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None and parsed.utcoffset() is not None else None
    except (ValueError,OverflowError):return None


def _after_terminal(case,item):
    # Unknown/old reply times are history, not proof of a new unresolved outcome.
    closed=_aware_time(case['closed_at'] if 'closed_at' in case else case.get('updated_at'))
    created=_aware_time(item.get('source_created_at'))
    return bool(closed and created and created>closed)


def _staff_request(text):
    from belive.whatsapp_ai import explicit_staff_request
    short=re.sub(r'[.!?。！？]+$','',text.strip().casefold()).strip()
    return bool(re.fullmatch(r'(?:(?:i )?(?:want|need) )?(?:staff|human|agent)(?: please)?|人工|要人工|找员工',short)) or explicit_staff_request(text)


def _escalate(service,db,case,reason,danger=False):
    from belive.routing import destination
    preserved={k:case[k] for k in ('owner','status','ack_due','followup_due','action_due','next_action') if k in case}
    active_staff=bool(case.get('owner') or case.get('handoff')) and case['status'] not in TERMINAL
    if danger:case['severity']='CRITICAL'
    if not case.get('handoff') or case['status'] in TERMINAL:
        service.handoff(db,case,reason)
    elif danger:
        service.enqueue(db,case['id'],'STAFF_ALERT',reason,case.get('staff_destination') or destination(service.store,db,case['category']))
        case['review_reason']=reason
    if active_staff:
        case.update(preserved)
        case['handoff']=True


def record(service,db,source,item):
    """Called under the collector's transaction; never performs AI or external delivery."""
    skipped={'handled':False,'changed':False,'case_id':None,'followup_id':None,'needs_assessment':False}
    selected=_source(service,db,source)
    if not selected or item.get('provider_verified') is not True or item.get('platform')!=selected['platform']:return skipped
    case=_get(service,db,'case',item.get('case_id',''))
    if not case or not _bound(case,selected):return skipped
    binding=case['public_collection_binding'];platform=selected['platform'];original=case['source_id']
    author=_author(platform,item.get('source_author_key'));identifier=item.get('id')
    if (not _identifier(identifier) or identifier==original or not _identifier(item.get('parent_source_id'))
        or item.get('conversation_root_id')!=original or item.get('platform_root_id')!=binding['platform_root_id']
        or author!=binding['source_author_key']):return skipped
    possible=[c for c in service.store.all(db,'case') if _bound(c,selected) and c['source_id']==original]
    if len(possible)!=1:return skipped
    trusted_parents={original}
    for anchor in anchors(service,db,selected):
        if anchor['case_id']==case['id']:trusted_parents.update(anchor['public_reply_ids'])
    trusted_parents.update(f['source_id'] for f in service.store.all(db,'public_followup')
        if f.get('case_id')==case['id'] and f.get('provenance')==PROVENANCE and f.get('platform')==platform
        and f.get('source_author_key')==author and f.get('conversation_root_id')==original
        and f.get('platform_root_id')==binding['platform_root_id'])
    if item['parent_source_id'] not in trusted_parents:return skipped
    # Preserve older standalone cases for manual review; never silently merge case ownership/history.
    if any(c.get('platform')==platform and c.get('source_id')==identifier for c in service.store.all(db,'case')):return skipped
    raw=item.get('text')
    if not isinstance(raw,str) or not 1<=len(raw.strip())<=6000:return skipped
    text=bounded(raw,1,6000)
    source_url=item.get('public_url') or ''
    if source_url:
        from belive.connectors import public_link_platform
        if not isinstance(source_url,str) or len(source_url)>2000:return skipped
        try:
            if public_link_platform(source_url)!=platform:return skipped
        except ValueError:return skipped
    stable='PUBAUTO-'+digest(platform+':'+identifier)[:24];previous=_get(service,db,'public_followup',stable)
    if previous and (previous.get('case_id')!=case['id'] or previous.get('source_author_key')!=author
                     or previous.get('conversation_root_id')!=original or previous.get('platform_root_id')!=binding['platform_root_id']
                     or previous.get('parent_source_id')!=item['parent_source_id']):return skipped
    unchanged={'handled':True,'changed':False,'case_id':case['id'],'followup_id':stable,'needs_assessment':False}
    if previous and previous['text']==text:return unchanged
    observed=now();version=(previous.get('version',1)+1) if previous else 1
    evidence={'text':text,'provenance':PROVENANCE,'source_author_key':author,'parent_source_id':item['parent_source_id'],
              'conversation_root_id':original,'platform_root_id':binding['platform_root_id'],'source_url':source_url,
              'source_created_at':item.get('source_created_at'),'collection_source_id':selected['id']}
    fingerprint=digest(json.dumps(evidence,sort_keys=True))
    known=db.execute('SELECT id FROM sources WHERE platform=? AND source_id=? AND hash=?',(platform,identifier,fingerprint)).fetchone()
    snapshot=known[0] if known else db.execute('INSERT INTO sources(platform,source_id,hash,body,created_at) VALUES(?,?,?,?,?)',
              (platform,identifier,fingerprint,json.dumps(evidence),observed)).lastrowid
    entry={'id':stable,'case_id':case['id'],'platform':platform,'source_id':identifier,'text':text,'source_url':source_url,
           'recorded_by':'Official platform collector','created_at':observed,'first_observed_at':previous.get('first_observed_at',previous['created_at']) if previous else observed,
           'provenance':PROVENANCE,'source_author_key':author,'parent_source_id':item['parent_source_id'],
           'conversation_root_id':original,'platform_root_id':binding['platform_root_id'],
           'collection_source_id':selected['id'],'source_created_at':item.get('source_created_at'),'source_version':snapshot,'version':version}
    service.store.version(db,'public_followup',entry);service.store.put(db,'public_followup',entry)
    # Record the prior operational state before reopening or refreshing assessment.
    service.store.version(db,'public_followup_case_state',{'id':case['id'],'version':case['revision'],
        **{k:case.get(k) for k in ('status','analysis','severity','category','owner','handoff','closure_reason','verification','closed_at','updated_at')}})
    from belive.service import risk,uid
    danger=risk(text);terminal=case['status'] in TERMINAL
    needs_assessment=not terminal or (_after_terminal(case,item) and not _neutral(text))
    if terminal and needs_assessment:
        service.record_reopen(db,case)
        case.pop('closed_at',None);case.pop('closure_reason',None);case.pop('waiting_since',None);case['verification']=''
        _escalate(service,db,case,'A new customer reply reopens this public complaint for staff review',danger)
        service.store.put(db,'feedback',{'id':uid('STYLE'),'case_id':case['id'],'text':'','verdict':'REJECTED','share':False,'at':observed})
        service.store.event(db,case['id'],'PUBLIC_FOLLOWUP_REOPENED','New customer reply requires fresh review; earlier lessons are revoked')
    elif not terminal and (danger or _staff_request(text)):
        _escalate(service,db,case,'Customer follow-up reports immediate danger' if danger else 'Customer explicitly requests staff assistance',danger)
    if needs_assessment:case['public_followup_assessment_pending']=True
    elif terminal:
        case['public_followup_assessment_pending']=False
        service.store.event(db,case['id'],'PUBLIC_FOLLOWUP_RETAINED_CLOSED',
                            'Historical, unknown-time or acknowledgement-only reply retained without reopening the checked outcome')
    case['public_followup_latest_id']=stable;case['revision']+=1
    if not terminal or needs_assessment:case['updated_at']=observed
    service.store.put(db,'case',case)
    from belive.public_reaction_learning import discover as capture_reaction
    capture_reaction(service,db,case)
    service.store.event(db,case['id'],'PUBLIC_FOLLOWUP_UPDATED' if previous else 'PUBLIC_FOLLOWUP_COLLECTED',
                        'Official same-author thread reply saved as immutable evidence; no external reply sent')
    return {'handled':True,'changed':True,'case_id':case['id'],'followup_id':stable,'needs_assessment':needs_assessment}
