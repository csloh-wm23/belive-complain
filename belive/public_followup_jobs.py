"""Reassess collected customer replies before preparing another public draft."""
from copy import deepcopy
import json
import os
import secrets
import threading

from belive.ai import FAILURE_MESSAGES, failure_code
from belive.store import digest, now

_ACTIVE = set()
_LOCK = threading.Lock()
_RANK = {'UNASSESSED': 0, 'LOW': 1, 'MEDIUM': 2, 'HIGH': 3, 'CRITICAL': 4}
_TERMINAL = {'CLOSED','VERIFIED','ANSWERED','SKIPPED'}


def blocked(case):
    return bool(case.get('public_followup_assessment_pending'))


def _running(state):
    if state.get('status') != 'RUNNING':
        return False
    with _LOCK:
        if state.get('job_id') in _ACTIVE:
            return True
    if state.get('owner_pid') and state['owner_pid'] != os.getpid():
        from belive.public_draft_jobs import _owner_alive
        return _owner_alive(state)
    return False


def _inputs(service, db, case):
    replies = service.public_followups(db, case['id'])[-8:]
    value = [{'id': x['id'], 'text': x['text'], 'source_id': x.get('source_id'),
              'source_version': x.get('source_version')} for x in replies]
    return digest(json.dumps(value, sort_keys=True)), replies


def ready(service, db, case):
    if not blocked(case) or case.get('automation_paused') or case['status'] in _TERMINAL:
        return False
    fingerprint, _ = _inputs(service, db, case)
    previous = case.get('public_followup_assessment') or {}
    if previous.get('input_fingerprint') != fingerprint:
        return True
    if previous.get('status') == 'FAILED':
        return False
    if _running(previous):
        return False
    return True


def _context(service, db, case, replies):
    context = service.context(db, case)
    latest = replies[-1]
    context['original_public_report'] = {key: case[key] for key in ('title','description','category','severity')}
    context['case'] = {**context['case'], 'description': latest['text']}
    context['public_followups'] = [{'id': x['id'], 'text': x['text']} for x in replies]
    context['public_continuation'] = True
    return context


def _retain_staff(service, db, case, reason):
    if case.get('handoff') or case.get('owner') or case['status'] in {'IN_PROGRESS', 'FOLLOW_UP'}:
        case.update(handoff=True, review_reason=reason)
        from belive.routing import destination
        case['staff_destination'] = destination(service.store, db, case['category'])
    else:
        service.handoff(db, case, reason)


def run(service, case_id, manual=False):
    from belive.service import risk
    from belive import automation
    with service.lock, service.store.connect() as db:
        db.execute('BEGIN IMMEDIATE')
        case = service.store.get(db, 'case', case_id)
        if (not blocked(case) or case['status'] in _TERMINAL
                or _running(case.get('public_followup_assessment') or {})
                or (not manual and not ready(service, db, case))):
            return None
        fingerprint, replies = _inputs(service, db, case)
        if not replies:
            return None
        context = _context(service, db, case, replies)
        examples = service.styles(db, target=case)
        job = {'id': 'PFA-' + secrets.token_hex(12), 'case_id': case_id,
               'status': 'RUNNING', 'at': now(), 'kind': 'PUBLIC_FOLLOWUP_ASSESSMENT'}
        state = {'job_id': job['id'], 'status': 'RUNNING', 'at': now(),
                 'input_fingerprint': fingerprint, 'followup_id': replies[-1]['id'], 'owner_pid': os.getpid()}
        case['public_followup_assessment'] = state
        case['revision'] += 1
        revision = case['revision']
        service.store.put(db, 'job', job)
        service.store.put(db, 'case', case)
        with _LOCK:
            _ACTIVE.add(job['id'])
    try:
        result = None
        error = ''
        staff_only = case['severity'] in {'HIGH', 'CRITICAL'} or risk(replies[-1]['text'])
        try:
            if not staff_only:
                result = service.ai.analyse(context, examples)
                from belive.ai import CATEGORIES
                if (not isinstance(result,dict) or result.get('category') not in CATEGORIES
                        or result.get('severity') not in {'LOW','MEDIUM','HIGH','CRITICAL'}
                        or result.get('report_type') not in {'COMPLAINT','ENQUIRY','NON_SUPPORT'}
                        or result.get('relevance') not in {'SUPPORT','UNCERTAIN','NON_SUPPORT'}):
                    raise ValueError('AI_INVALID_VALUES')
                evidence=result.get('evidence')
                evidence_source=context['case']['title'] if result.get('evidence_field')=='title' else replies[-1]['text']
                if not isinstance(evidence,str) or not evidence or evidence not in evidence_source:
                    raise ValueError('AI_UNGROUNDED_EVIDENCE')
        except Exception as exc:
            error = failure_code(exc)
            job['agent_trace'] = getattr(exc, 'agent_trace', [])
        with service.lock, service.store.connect() as db:
            db.execute('BEGIN IMMEDIATE')
            current = service.store.get(db, 'case', case_id)
            current_fingerprint, _ = _inputs(service, db, current)
            if current['revision'] != revision or current_fingerprint != fingerprint or service.styles(db, target=current) != examples:
                job.update(status='STALE', error='The case or approved guidance changed; the latest customer reply will be checked again.')
                if (current.get('public_followup_assessment') or {}).get('job_id') == job['id']:
                    current['public_followup_assessment'] = {**state, 'status': 'STALE', 'error': job['error']}
                    current['revision'] += 1
                    service.store.put(db, 'case', current)
            elif error:
                message = FAILURE_MESSAGES.get(error, 'AI assessment failed. Staff should review the latest reply.')
                _retain_staff(service, db, current, message)
                current['public_followup_assessment'] = {**state, 'status': 'FAILED', 'error': message}
                current['revision'] += 1
                current['updated_at'] = now()
                service.store.put(db, 'case', current)
                job.update(status='FAILED', error=error)
            else:
                if staff_only:
                    _retain_staff(service, db, current, 'Latest public customer reply retained for priority staff handling')
                    state['status'] = 'STAFF_REQUIRED'
                else:
                    job['assessment'] = deepcopy(result)
                    prior = current.get('analysis') or {}
                    assessment = deepcopy(result)
                    # The customer is continuing an existing complaint, even when this turn is only a device code.
                    if prior.get('report_type') == 'COMPLAINT' and assessment['report_type'] != 'COMPLAINT':
                        assessment.update(followup_report_type=assessment['report_type'], report_type='COMPLAINT', relevance='SUPPORT')
                        if assessment['category'] == 'OTHER':
                            assessment['category'] = current['category']
                    if _RANK.get(current['severity'], 0) > _RANK.get(assessment['severity'], 0):
                        assessment['severity'] = current['severity']
                    if assessment.get('evidence_field') == 'title':
                        assessment['evidence_origin'] = 'ORIGINAL_PUBLIC_TITLE'
                        assessment['evidence_source_version'] = current['source_versions'][-1]
                    else:
                        assessment['evidence_followup_id'] = replies[-1]['id']
                        assessment['evidence_origin'] = 'PUBLIC_FOLLOWUP'
                    assessment['complaint_level'] = {'LOW':'SIMPLE', 'MEDIUM':'MODERATE', 'HIGH':'HIGH', 'CRITICAL':'HIGH'}[assessment['severity']]
                    current.update(analysis=assessment, category=assessment['category'], severity=assessment['severity'])
                    exception = automation.exception_reason(replies[-1]['text'])
                    if (current.get('handoff') or current.get('owner') or assessment.get('uncertainty')
                            or assessment.get('requires_human') or assessment['severity'] in {'MEDIUM','HIGH','CRITICAL'} or exception):
                        _retain_staff(service, db, current, exception or 'Latest public customer reply assessed; staff handling remains open')
                    elif current['status'] not in {'IN_PROGRESS', 'FOLLOW_UP'}:
                        current['status'] = 'AWAITING_CONTACT'
                    state['status'] = 'COMPLETED'
                    job['agent_trace'] = result.get('agent_trace', [])
                current['public_followup_assessment_pending'] = False
                current['public_followup_assessment'] = {**state, 'finished_at': now()}
                current['revision'] += 1
                current['updated_at'] = now()
                service.store.put(db, 'case', current)
                job.update(status='COMPLETED', error='', staff_only=bool(staff_only))
            job['finished_at'] = now()
            service.store.put(db, 'job', job)
            service.store.event(db, case_id, 'PUBLIC_FOLLOWUP_ASSESSMENT_' + job['status'],
                                job.get('error') or 'Latest customer reply checked before preparing a new local draft')
        return job
    finally:
        with _LOCK:
            _ACTIVE.discard(job['id'])
