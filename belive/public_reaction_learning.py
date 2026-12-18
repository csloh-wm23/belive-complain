"""Reviewed feedback from verified customer reactions to confirmed public replies."""
import json
from belive.store import digest,redact,now
from belive.public_followups import PROVENANCE,_identifier,_author,_aware_time

SOURCE_KIND='PUBLIC_PLATFORM_REACTION'


def _same_binding(case,followup):
    binding=case.get('public_collection_binding') or {}
    return bool(case.get('entrypoint')=='PUBLIC_SOURCE' and case.get('platform') in {'FACEBOOK','THREADS'}
        and not case.get('test_only') and followup.get('provenance')==PROVENANCE
        and followup.get('case_id')==case['id'] and followup.get('platform')==case['platform']
        and binding.get('platform')==case['platform'] and binding.get('original_source_id')==case.get('source_id')
        and followup.get('conversation_root_id')==case.get('source_id')
        and followup.get('platform_root_id')==binding.get('platform_root_id')
        and followup.get('collection_source_id')==binding.get('source_id')
        and _author(case['platform'],followup.get('source_author_key'))==binding.get('source_author_key')
        and bool(binding.get('source_author_key')) and _identifier(followup.get('source_id')))


def _verified(service,db,case,followup):
    if not _same_binding(case,followup) or not _aware_time(followup.get('source_created_at')) or followup.get('test_only') or followup.get('source_author_type')=='CONNECTED_ACCOUNT':return False
    binding=case['public_collection_binding'];resource=binding.get('resource','')
    if case['platform']=='FACEBOOK' and resource.endswith('/feed') and binding['source_author_key']=='FACEBOOK:'+resource.split('/')[0]:return False
    source=db.execute('SELECT body FROM objects WHERE kind=? AND id=?',('source',binding['source_id'])).fetchone()
    if case['platform']=='THREADS' and source:
        account=json.loads(source[0]).get('account_name','')
        if account and binding['source_author_key']=='THREADS:'+account.casefold():return False
    row=db.execute('SELECT platform,source_id,body FROM sources WHERE id=?',(followup.get('source_version'),)).fetchone()
    if not row or row[0]!=case['platform'] or row[1]!=followup['source_id']:return False
    try:body=json.loads(row[2])
    except (TypeError,ValueError):return False
    keys=('text','source_author_key','parent_source_id','conversation_root_id','platform_root_id','collection_source_id','source_created_at')
    if body.get('provenance')!=PROVENANCE or any(body.get(k)!=followup.get(k) for k in keys):return False
    versions=service.store.history(db,'public_followup',followup['id'])
    return any(v.get('version')==followup.get('version') and v.get('source_version')==followup.get('source_version')
               and all(v.get(k)==followup.get(k) for k in keys) for v in versions)


def _posts(service,db,case):
    posts={};ambiguous=set();binding=case['public_collection_binding']
    for attempt in service.store.all(db,'public_reply_attempt'):
        result=attempt.get('result') or {};receipt=result.get('receipt_id');snapshot=result.get('public_collection_binding')
        if (attempt.get('case_id')!=case['id'] or result.get('platform')!=case['platform'] or result.get('status')!='POSTED'
            or result.get('target_id')!=case['source_id'] or not _identifier(receipt)
            or not isinstance(result.get('text'),str) or not result['text'].strip()
            or (result.get('attempt_id') and result['attempt_id']!=attempt['id'])):continue
        if snapshot:
            if not isinstance(snapshot,dict):continue
            if any(snapshot.get(k)!=binding.get(k) for k in ('original_source_id','platform_root_id','source_author_key')):continue
            if any(k in snapshot and snapshot[k]!=binding.get(k) for k in ('platform','source_id','resource')):continue
        value={**result,'attempt_id':attempt['id']}
        if receipt in posts and posts[receipt]['text']!=value['text']:ambiguous.add(receipt)
        else:posts[receipt]=value
    return {k:v for k,v in posts.items() if k not in ambiguous}


def _select(case,followup,verified,posts):
    created=_aware_time(followup['source_created_at']);parent=followup.get('parent_source_id');seen=set()
    for _ in range(25):
        if parent in posts:
            post=posts[parent];posted=_aware_time(post.get('posted_at'))
            if 'posted_at' in post and not posted:return None
            # Legacy receipts are usable only when verified ancestry proves a causal reply.
            basis=posted or _aware_time(post.get('at'))
            return (post,'EXPLICIT_PUBLIC_REPLY_PARENT','CONFIRMED_POSTED_AT' if posted else 'CAUSAL_LEGACY_RECEIPT') if basis and created>basis else None
        if parent==case['source_id']:break
        if parent in seen or parent not in verified:return None
        seen.add(parent);ancestor=verified[parent]
        if _aware_time(ancestor['source_created_at'])>created:return None
        parent=ancestor.get('parent_source_id')
    else:return None
    eligible=[p for p in posts.values() if _aware_time(p.get('posted_at')) and created>_aware_time(p['posted_at'])]
    if not eligible:return None
    latest=max(_aware_time(p['posted_at']) for p in eligible)
    newest=[p for p in eligible if _aware_time(p['posted_at'])==latest]
    return (newest[0],'LATEST_CONFIRMED_PUBLIC_REPLY','CONFIRMED_POSTED_AT') if len(newest)==1 else None


def _question(service,db,case,post):
    boundary=_aware_time(post.get('posted_at')) or _aware_time(post.get('at'))
    previous=[]
    for entry in service.public_followups(db,case['id']):
        versions=service.store.history(db,'public_followup',entry['id']) or [entry]
        version=next((v for v in versions if _aware_time(v.get('created_at')) and _aware_time(v['created_at'])<=boundary),None)
        if version and (not _aware_time(version.get('source_created_at')) or _aware_time(version['source_created_at'])<boundary):previous.append(version)
    previous.sort(key=lambda x:x['created_at'])
    text=case['description']
    if previous:text+='\nEarlier observed customer updates:\n'+'\n'.join(x['text'][:1000] for x in previous[-4:])
    return redact(text)[:6000]


def _archive(service,db,item):
    service.store.version(db,'reply_learning',{**item,'version':item['revision']})


def discover(service,db,case):
    """Capture only actual posted wording; analysis and approval remain the existing review workflow."""
    if case.get('entrypoint')!='PUBLIC_SOURCE' or case.get('platform') not in {'FACEBOOK','THREADS'} or not case.get('public_collection_binding') or case.get('test_only'):return 0
    rows=service.public_followups(db,case['id']);verified={f['source_id']:f for f in rows if _verified(service,db,case,f)}
    posts=_posts(service,db,case)
    if not posts:return 0
    from belive import reply_learning
    changed=0
    for followup in verified.values():
        selected=_select(case,followup,verified,posts)
        if not selected:continue
        post,attribution,basis=selected
        reply_id='PUBLIC-REPLY:'+case['platform']+':'+post['receipt_id']
        feedback_id='PUBLIC-REACTION:'+case['platform']+':'+followup['source_id']
        key='RLF-'+digest(case['id']+':'+reply_id+':'+feedback_id)[:18]
        fingerprint=digest(json.dumps({'reply':post['text'],'receipt':post['receipt_id'],'followup_version':followup['version'],
            'source_version':followup['source_version'],'text':followup['text'],'author':followup['source_author_key'],
            'root':followup['conversation_root_id'],'parent':followup['parent_source_id']},sort_keys=True))
        old=next((x for x in service.store.all(db,'reply_learning') if x['id']==key),None)
        if old and old.get('public_reaction_fingerprint')==fingerprint:continue
        question=_question(service,db,case,post);signal=reply_learning.negative(followup['text'])
        if old:
            _archive(service,db,old)
            item={**old,'question':question,'reply':redact(post['text']),'customer_feedback':redact(followup['text']),
                  'status':'PENDING','approved':False,'revision':old['revision']+1,'at':now(),'tip':'','reason':'','cause':'',
                  'reaction':'','tone':'','signal':signal,'preview':None,'preview_status':None,'error':'','supersedes_revision':old['revision']}
            for field in ('reviewed_by','reviewed_at','error_type','reviewed_draft'):item.pop(field,None)
        else:
            reply_learning.add(service,db,case,{'id':reply_id,'text':post['text']},{'id':feedback_id,'text':followup['text']},question,signal=signal)
            item=service.store.get(db,'reply_learning',key)
        item.update(source_kind=SOURCE_KIND,feedback_attribution=attribution,platform=case['platform'],
            public_reply_attempt_id=post['attempt_id'],public_reply_receipt_id=post['receipt_id'],
            public_reply_posted_at=post.get('posted_at'),public_reply_reserved_at=post.get('at'),public_reply_time_basis=basis,
            public_followup_id=followup['id'],public_followup_source_id=followup['source_id'],public_followup_url=followup.get('source_url',''),
            public_followup_version=followup['version'],public_followup_source_version=followup['source_version'],
            source_author_key=followup['source_author_key'],conversation_root_id=followup['conversation_root_id'],
            platform_root_id=followup['platform_root_id'],source_created_at=followup['source_created_at'],
            public_reaction_fingerprint=fingerprint)
        service.store.put(db,'reply_learning',item);_archive(service,db,item);changed+=1
        service.store.event(db,case['id'],'PUBLIC_REACTION_UPDATED' if old else 'PUBLIC_REACTION_CAPTURED',
                            key+': verified customer reaction linked to confirmed posted text; review required before reuse')
    return changed
