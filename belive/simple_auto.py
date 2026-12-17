"""Only newly collected, authorised SIMPLE cases can use a pre-approved public answer."""
from datetime import datetime, timedelta, timezone

from belive import automation, public_followups, public_learning, relevance
from belive.store import digest
from belive.workflow import complaint_level

# Never publish a model draft, private FAQ, writing tip or case example unattended.
CATEGORIES = {'wifi_checks': 'WIFI', 'report_wifi': 'WIFI', 'cleaning_details': 'CLEANING',
              'maintenance_details': 'MAINTENANCE', 'noise_details': 'HOUSE_RULES'}


def _fresh(case, source):
    stamp = public_followups._aware_time
    since = stamp(source.get('auto_reply_since'))
    created = stamp(case.get('source_created_at'))
    received = stamp(case.get('created_at'))
    updated = stamp(case.get('source_updated_at'))
    current = datetime.now(timezone.utc)
    return (source.get('auto_reply_simple') is True and source.get('enabled') is True
            and source.get('authorised') is True and since and created and received
            and since < created <= received <= current and current - created < timedelta(days=1)
            and (not case.get('source_updated_at') or updated == created))


def remember_source(service, db, source, case):
    """Called at initial API intake only. Never arm a historical or manual case on rescan."""
    if (not _fresh(case, source) or relevance.sample_case(case) or case.get('public_test_fixture')
            or case.get('entrypoint') != 'PUBLIC_SOURCE' or case.get('analysis')
            or case.get('status') != 'AWAITING_CONTACT' or len(case.get('source_versions', [])) != 1):
        return
    case['auto_reply_origin'] = {'source_id': source['id'], 'resource': source['resource'],
                                 'since': source['auto_reply_since']}
    case['revision'] += 1
    service.store.put(db, 'case', case)


def approved_text(service, db, case, reservation=None):
    """Re-evaluate permission inside the delivery transaction, including after remote reads."""
    origin = case.get('auto_reply_origin')
    if (not origin or case.get('entrypoint') != 'PUBLIC_SOURCE' or case.get('public_test_fixture')
            or relevance.sample_case(case)):
        return None
    current = case.get('public_reply') or {}
    if reservation:
        if current.get('attempt_id') != reservation or not current.get('automatic'):
            return None
    elif current or case.get('google_reply'):
        return None
    source = public_followups._get(service, db, 'source', origin['source_id'])
    platform = case.get('platform')
    if (not source or source.get('platform') != platform or source['resource'] != origin['resource']
            or source.get('auto_reply_since') != origin['since'] or not _fresh(case, source)):
        return None
    if platform == 'GOOGLE':
        from belive.google_replies import resource
        if not (resource(case) or '').startswith(source['resource'] + '/reviews/'):
            return None
    elif platform in {'FACEBOOK', 'THREADS'}:
        if (not public_followups._bound(case, source)
                or case['public_collection_binding']['platform_root_id'] != case.get('parent_source_id')
                or (platform == 'FACEBOOK' and case.get('public_source_kind') != 'FACEBOOK_COMMENT')):
            return None
    else:
        return None
    preview = case.get('public_reply_preview') or {}
    if (not public_learning.current(service, db, case)
            or preview.get('text') != case.get('draft') or preview.get('agent') != 'Approved SIMPLE guidance'):
        return None
    return template_text(service, db, case)


def template_text(service, db, case):
    """Choose the same safe wording in preview mode. This never authorises delivery."""
    assessment = case.get('analysis') or {}
    if (case.get('status') != 'AWAITING_CONTACT' or case.get('tenant_id') or case.get('owner')
            or case.get('handoff') or case.get('automation_paused') or case.get('review_reason')
            or case.get('entrypoint') != 'PUBLIC_SOURCE'
            or len(case.get('source_versions', [])) != 1 or service.public_followups(db, case['id'])
            or case.get('public_guidance_prepared') is not True or complaint_level(case) != 'SIMPLE'
            or assessment.get('severity') != 'LOW' or assessment.get('report_type') != 'COMPLAINT'
            or assessment.get('relevance') != 'SUPPORT' or assessment.get('requires_human') is not False
            or assessment.get('uncertainty') is not False or assessment.get('category') != case.get('category')
            or automation.exception_reason(case['title'] + ' ' + case['description'])
            or automation.unresolved(case['description'])):
        return None
    topics = case.get('public_guidance_topics') or []
    if len(topics) != 1 or CATEGORIES.get(topics[0]) != case.get('category'):
        return None
    text = automation.PUBLIC_SOURCE_WORDING.get(topics[0])
    writer = case.get('draft_writer') or {}
    if (not text or text != case.get('draft') or writer.get('kind') != 'AI'
            or writer.get('content_hash') != digest(text)):
        return None
    return text


def maybe_send(service, case_id):
    """One attempt per platform item. A rejected or uncertain write stays with staff."""
    from belive import public_replies
    with service.lock, service.store.connect() as db:
        case = service.store.get(db, 'case', case_id)
        text = approved_text(service, db, case)
        if not text:
            return None
        if not public_replies.eligibility(service, case, db)['ready']:
            service.store.event(db, case_id, 'AUTO_REPLY_HELD', 'Check the source and its publishing access. Draft retained.')
            return None
        key = 'simple-' + digest(case['platform'] + ':' + case['source_id'])
        payload = {'id': case_id, 'text': text, 'revision': case['revision'],
                   'platform': case['platform'], 'source_id': case['source_id']}
    return public_replies._publish(service, payload, 'BeLive SIMPLE automation', key, automatic=True)
